/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <stdlib.h>
#ifdef SL_VK_LOADER
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>
#include "GS/Renderers/Vulkan/VKEntryPoints.h"
#endif
#include "soliz_vk.h"
#include "soliz.h"
#include "soliz_spv.h"

#define CHECK_VK(call) do { VkResult result_ = (call); if (result_ != VK_SUCCESS) return result_; } while (0)
#define NSTAGE SL_COUNT_OF(sl_pass)
_Static_assert(SL_COUNT_OF(sl_spv) == NSTAGE + 1 && SL_SPV_OWNED == NSTAGE, "missing SOLIZ shader");
struct sl_vk {
  VkDevice dev;
  VkPhysicalDeviceMemoryProperties mem;
  VkQueue queue;
  VkCommandPool pool;
  VkCommandBuffer cmd;
  VkFence fence;
  VkDescriptorPool descriptors;
  VkSampler sampler;
  VkDescriptorSetLayout sets[NSTAGE];
  VkPipelineLayout layouts[NSTAGE];
  VkPipeline pipes[NSTAGE];
  VkDescriptorSet bindings[NSTAGE];
  VkImage image[SL_COUNT];
  VkImageView view[SL_COUNT];
  VkDeviceMemory memory[SL_COUNT];
  VkBuffer buffer[SL_COUNT];
  void *uniform;
  struct sl_history history;
  int pending, initialized, owned;
};

static VkResult reserve(struct sl_vk *s, int id, VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
  for (uint32_t i = 0; i < s->mem.memoryTypeCount; ++i) {
    if (!(req.memoryTypeBits & (1u << i)) || (s->mem.memoryTypes[i].propertyFlags & flags) != flags) continue;
    VkMemoryAllocateInfo ai = {.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                .allocationSize=req.size, .memoryTypeIndex=i};
    return vkAllocateMemory(s->dev, &ai, NULL, &s->memory[id]);
  }
  return VK_ERROR_FEATURE_NOT_PRESENT;
}

static VkResult image_buffer(struct sl_vk *s, int id, VkFormat fmt, uint32_t w, uint32_t h) {
  VkImageCreateInfo ci = {.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType=VK_IMAGE_TYPE_2D,
    .format=fmt, .extent={w,h,1}, .mipLevels=1, .arrayLayers=1, .samples=VK_SAMPLE_COUNT_1_BIT,
    .usage=VK_IMAGE_USAGE_STORAGE_BIT|VK_IMAGE_USAGE_SAMPLED_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT};
  CHECK_VK(vkCreateImage(s->dev, &ci, NULL, &s->image[id]));
  VkMemoryRequirements req;
  vkGetImageMemoryRequirements(s->dev, s->image[id], &req);
  CHECK_VK(reserve(s, id, req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT));
  CHECK_VK(vkBindImageMemory(s->dev, s->image[id], s->memory[id], 0));
  VkImageViewCreateInfo vi = {.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
    .image=s->image[id], .viewType=VK_IMAGE_VIEW_TYPE_2D, .format=fmt,
    .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
  return vkCreateImageView(s->dev, &vi, NULL, &s->view[id]);
}

static VkResult data_buffer(struct sl_vk *s, int id, size_t size) {
  VkBufferCreateInfo ci = {.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size=size,
    .usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | (id == SL_CB0 ? VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT : 0)};
  CHECK_VK(vkCreateBuffer(s->dev, &ci, NULL, &s->buffer[id]));
  VkMemoryRequirements req;
  vkGetBufferMemoryRequirements(s->dev, s->buffer[id], &req);
  CHECK_VK(reserve(s, id, req, id == SL_SCRATCH ? VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT :
                   VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT));
  CHECK_VK(vkBindBufferMemory(s->dev, s->buffer[id], s->memory[id], 0));
  if (id != SL_SCRATCH) {
    void *ptr = NULL;
    CHECK_VK(vkMapMemory(s->dev, s->memory[id], 0, size, 0, &ptr));
    if (id == SL_CB0) s->uniform = ptr;
    else {
      memcpy(ptr, sl_asset, sizeof sl_asset);
      vkUnmapMemory(s->dev, s->memory[id]);
    }
  }
  return VK_SUCCESS;
}

static VkDescriptorType descriptor(char type) {
  switch (type) {
    case 'T': return VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE;
    case 'I': return VK_DESCRIPTOR_TYPE_STORAGE_IMAGE;
    case 'P': return VK_DESCRIPTOR_TYPE_SAMPLER;
    case 'U': return VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
    default: return VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
  }
}

static VkResult pipeline(struct sl_vk *s, unsigned i) {
  const struct lp_pass *p = &sl_pass[i];
  VkDescriptorSetLayoutBinding bindings[16];
  for (unsigned j = 0; j < p->nbind; j++)
    bindings[j] = (VkDescriptorSetLayoutBinding){j,descriptor(p->type[j]),1,VK_SHADER_STAGE_COMPUTE_BIT,NULL};
  VkDescriptorSetLayoutCreateInfo li = {.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
    .bindingCount=p->nbind, .pBindings=bindings};
  CHECK_VK(vkCreateDescriptorSetLayout(s->dev, &li, NULL, &s->sets[i]));
  VkPipelineLayoutCreateInfo pi = {.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
    .setLayoutCount=1, .pSetLayouts=&s->sets[i]};
  CHECK_VK(vkCreatePipelineLayout(s->dev, &pi, NULL, &s->layouts[i]));
  unsigned shader = (s->owned && i == 13) ? SL_SPV_OWNED : i;
  VkShaderModuleCreateInfo mi = {.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
    .codeSize=sl_spv[shader].size, .pCode=sl_spv[shader].words};
  VkShaderModule module;
  CHECK_VK(vkCreateShaderModule(s->dev, &mi, NULL, &module));
  VkComputePipelineCreateInfo ci = {.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
    .stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, .stage=VK_SHADER_STAGE_COMPUTE_BIT,
            .module=module, .pName="main"}, .layout=s->layouts[i]};
  VkResult r = vkCreateComputePipelines(s->dev, VK_NULL_HANDLE, 1, &ci, NULL, &s->pipes[i]);
  vkDestroyShaderModule(s->dev, module, NULL);
  return r;
}

static void bind_views(struct sl_vk *s, int external) {
  for (unsigned i = 0; i < NSTAGE; i++) {
    const struct lp_pass *p = &sl_pass[i];
    for (unsigned j = 0; j < p->nbind; j++) {
      int id = p->ref[j];
      if ((id <= SL_OUTPUT) != external) continue;
      VkDescriptorImageInfo image = {.imageView=s->view[id], .imageLayout=VK_IMAGE_LAYOUT_GENERAL};
      if (id == SL_SAMPLER) image.sampler = s->sampler;
      VkDescriptorBufferInfo buf = {.buffer=s->buffer[id], .range=VK_WHOLE_SIZE};
      if (id == SL_WEIGHT) {
        buf.offset = sl_weight[i].off;
        buf.range = sl_weight[i].size;
      }
      VkWriteDescriptorSet write = {.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
        .dstSet=s->bindings[i], .dstBinding=j, .descriptorCount=1, .descriptorType=descriptor(p->type[j]),
        .pImageInfo=&image, .pBufferInfo=&buf};
      vkUpdateDescriptorSets(s->dev, 1, &write, 0, NULL);
    }
  }
}

static VkResult initialize(struct sl_vk *s, VkPhysicalDevice physical, uint32_t family) {
  vkGetPhysicalDeviceMemoryProperties(physical, &s->mem);
  VkCommandPoolCreateInfo pool = {.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
    .flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, .queueFamilyIndex=family};
  CHECK_VK(vkCreateCommandPool(s->dev, &pool, NULL, &s->pool));
  VkCommandBufferAllocateInfo cmd = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
    .commandPool=s->pool, .level=VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount=1};
  CHECK_VK(vkAllocateCommandBuffers(s->dev, &cmd, &s->cmd));
  VkFenceCreateInfo fence = {.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
  CHECK_VK(vkCreateFence(s->dev, &fence, NULL, &s->fence));
  VkSamplerCreateInfo sampler = {.sType=VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
    .magFilter=VK_FILTER_LINEAR, .minFilter=VK_FILTER_LINEAR, .mipmapMode=VK_SAMPLER_MIPMAP_MODE_LINEAR,
    .addressModeU=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE, .addressModeV=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
    .addressModeW=VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE, .maxLod=VK_LOD_CLAMP_NONE};
  CHECK_VK(vkCreateSampler(s->dev, &sampler, NULL, &s->sampler));
  CHECK_VK(image_buffer(s, SL_HISTORY, VK_FORMAT_R16G16B16A16_SFLOAT, 2560, 1440));
  CHECK_VK(image_buffer(s, SL_REPROJECT, VK_FORMAT_R16G16B16A16_SFLOAT, 2560, 1440));
  CHECK_VK(image_buffer(s, SL_RECURRENT, VK_FORMAT_R8G8B8A8_UNORM, 2560, 1440));
  CHECK_VK(image_buffer(s, SL_EXPOSURE, VK_FORMAT_R32_SFLOAT, 4, 1));
  CHECK_VK(data_buffer(s, SL_WEIGHT, sizeof sl_asset));
  CHECK_VK(data_buffer(s, SL_CB0, sizeof sl_constants));
  CHECK_VK(data_buffer(s, SL_SCRATCH, SL_SCRATCH_BYTES));
  VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,16},
    {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,8}, {VK_DESCRIPTOR_TYPE_SAMPLER,1},
    {VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,4}, {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,32}};
  VkDescriptorPoolCreateInfo dp = {.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
    .maxSets=NSTAGE, .poolSizeCount=SL_COUNT_OF(sizes), .pPoolSizes=sizes};
  CHECK_VK(vkCreateDescriptorPool(s->dev, &dp, NULL, &s->descriptors));
  for (unsigned i = 0; i < NSTAGE; i++) CHECK_VK(pipeline(s, i));
  VkDescriptorSetAllocateInfo alloc = {.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
    .descriptorPool=s->descriptors, .descriptorSetCount=NSTAGE, .pSetLayouts=s->sets};
  CHECK_VK(vkAllocateDescriptorSets(s->dev, &alloc, s->bindings));
  bind_views(s, 0);
  return VK_SUCCESS;
}

static VkResult create_renderer(struct sl_vk **out, VkPhysicalDevice physical, VkDevice dev,
                                VkQueue queue, uint32_t family, int owned) {
  if (!out || !physical || !dev || !queue || !sl_validate()) return VK_ERROR_INITIALIZATION_FAILED;
  *out = NULL;
  struct sl_vk *s = calloc(1, sizeof *s);
  if (!s) return VK_ERROR_OUT_OF_HOST_MEMORY;
  s->owned = owned;
  s->dev = dev;
  s->queue = queue;
  VkResult r = initialize(s, physical, family);
  if (r != VK_SUCCESS) sl_vk_destroy(s);
  else *out = s;
  return r;
}

VkResult sl_vk_create(struct sl_vk **out, VkPhysicalDevice physical, VkDevice dev,
                      VkQueue queue, uint32_t family) {
  return create_renderer(out, physical, dev, queue, family, 0);
}

VkResult sl_vk_create_scene(struct sl_vk **out, VkPhysicalDevice physical, VkDevice dev,
                            VkQueue queue, uint32_t family, struct sl_vk_view *output) {
  if (!output) return VK_ERROR_INITIALIZATION_FAILED;
  *output = (struct sl_vk_view){0};
  CHECK_VK(create_renderer(out, physical, dev, queue, family, 1));
  *output = (struct sl_vk_view){(*out)->image[SL_REPROJECT], (*out)->view[SL_REPROJECT],
                                VK_FORMAT_R16G16B16A16_SFLOAT, 2560, 1440};
  return VK_SUCCESS;
}

VkResult sl_vk_complete(struct sl_vk *s, uint64_t timeout_ns) {
  if (!s) return VK_ERROR_INITIALIZATION_FAILED;
  if (!s->pending) return VK_SUCCESS;
  VkResult r = timeout_ns ? vkWaitForFences(s->dev, 1, &s->fence, VK_TRUE, timeout_ns)
                          : vkGetFenceStatus(s->dev, s->fence);
  if (r == VK_SUCCESS) s->pending = 0;
  return r;
}

static void clear_history(struct sl_vk *s) {
  VkClearColorValue zero = {0};
  for (int id = SL_HISTORY; id <= SL_EXPOSURE; ++id) {
    VkImageMemoryBarrier bar = {.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
      .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED, .dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
      .oldLayout=VK_IMAGE_LAYOUT_UNDEFINED, .newLayout=VK_IMAGE_LAYOUT_GENERAL,
      .dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT, .image=s->image[id],
      .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    vkCmdPipelineBarrier(s->cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0,0,NULL,0,NULL,1,&bar);
    vkCmdClearColorImage(s->cmd, s->image[id], VK_IMAGE_LAYOUT_GENERAL, &zero, 1, &bar.subresourceRange);
  }
}

static void dependency(VkCommandBuffer cmd, VkPipelineStageFlags src, VkPipelineStageFlags dst) {
  VkMemoryBarrier bar = {.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,
    .srcAccessMask=VK_ACCESS_MEMORY_WRITE_BIT, .dstAccessMask=VK_ACCESS_MEMORY_READ_BIT|VK_ACCESS_MEMORY_WRITE_BIT};
  vkCmdPipelineBarrier(cmd, src, dst, 0, 1, &bar, 0, NULL, 0, NULL);
}

VkResult sl_vk_submit(struct sl_vk *s, const struct sl_vk_frame *frame) {
  if (!s || !frame) return VK_ERROR_INITIALIZATION_FAILED;
  if (s->owned && (frame->output.image != s->image[SL_REPROJECT] ||
                   frame->output.view != s->view[SL_REPROJECT])) return VK_ERROR_VALIDATION_FAILED_EXT;
  CHECK_VK(sl_vk_complete(s, 0));
  struct sl_frame f = {frame->frame, frame->surface, frame->color.width, frame->color.height,
                      frame->output.width, frame->output.height, frame->jitter_x, frame->jitter_y,
                      frame->sharpness, frame->cut};
  struct sl_work work;
  if (!sl_prepare(&s->history, &f, &work)) return VK_ERROR_VALIDATION_FAILED_EXT;
  const struct sl_vk_view *v[] = {&frame->color, &frame->velocity, &frame->depth, &frame->output};
  const VkFormat fmt[] = {VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R16G16_SFLOAT,
                          VK_FORMAT_R32_SFLOAT, VK_FORMAT_R16G16B16A16_SFLOAT};
  int changed = 0;
  for (unsigned i = 0; i <= SL_OUTPUT; ++i) {
    if (!v[i]->image || !v[i]->view || v[i]->format != fmt[i] ||
        v[i]->width != (i == SL_OUTPUT ? f.ow : f.iw) ||
        v[i]->height != (i == SL_OUTPUT ? f.oh : f.ih)) return VK_ERROR_FORMAT_NOT_SUPPORTED;
    for (unsigned j = 0; j < i; ++j)
      if (v[i]->image == v[j]->image || v[i]->view == v[j]->view) return VK_ERROR_VALIDATION_FAILED_EXT;
    changed |= s->view[i] != v[i]->view;
  }
  CHECK_VK(vkResetCommandBuffer(s->cmd, 0));
  if (changed) {
    for (unsigned i = 0; i <= SL_OUTPUT; ++i) s->view[i] = v[i]->view;
    bind_views(s, 1);
  }
  memcpy(s->uniform, work.cb, sizeof work.cb);
  VkCommandBufferBeginInfo begin = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
                                     .flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
  CHECK_VK(vkBeginCommandBuffer(s->cmd, &begin));
  if (!s->initialized) clear_history(s);
  for (unsigned i = 0; i < work.passes; ++i) {
    dependency(s->cmd, i ? VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT : VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
               VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT);
    vkCmdBindPipeline(s->cmd, VK_PIPELINE_BIND_POINT_COMPUTE, s->pipes[i]);
    vkCmdBindDescriptorSets(s->cmd, VK_PIPELINE_BIND_POINT_COMPUTE, s->layouts[i], 0, 1, &s->bindings[i], 0, NULL);
    vkCmdDispatch(s->cmd, sl_pass[i].gx, sl_pass[i].gy, 1);
  }
  dependency(s->cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);
  CHECK_VK(vkEndCommandBuffer(s->cmd));
  CHECK_VK(vkResetFences(s->dev, 1, &s->fence));
  VkSubmitInfo submit = {.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount=1, .pCommandBuffers=&s->cmd};
  CHECK_VK(vkQueueSubmit(s->queue, 1, &submit, s->fence));
  s->pending = s->initialized = 1;
  s->history = work.next;
  return VK_SUCCESS;
}

void sl_vk_destroy(struct sl_vk *s) {
  if (!s) return;
  VkDevice d = s->dev;
  sl_vk_complete(s, UINT64_MAX);
  vkDestroyCommandPool(d, s->pool, NULL);
  vkDestroyFence(d, s->fence, NULL);
  vkDestroyDescriptorPool(d, s->descriptors, NULL);
  for (unsigned i = 0; i < NSTAGE; ++i) {
    vkDestroyPipeline(d, s->pipes[i], NULL);
    vkDestroyPipelineLayout(d, s->layouts[i], NULL);
    vkDestroyDescriptorSetLayout(d, s->sets[i], NULL);
  }
  vkDestroySampler(d, s->sampler, NULL);
  if (s->uniform) vkUnmapMemory(d, s->memory[SL_CB0]);
  for (int id = SL_HISTORY; id < SL_COUNT; ++id) {
    vkDestroyImageView(d, s->view[id], NULL);
    vkDestroyImage(d, s->image[id], NULL);
    vkDestroyBuffer(d, s->buffer[id], NULL);
    vkFreeMemory(d, s->memory[id], NULL);
  }
  free(s);
}

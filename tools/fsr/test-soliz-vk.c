/* SPDX-License-Identifier: GPL-3.0-or-later
 * Vulkan integration test. Reuse fsrref's staging helpers, but render through
 * the public LPZ interface on a single device with persistent resources. */
#define main fsrref_job_main
#include "fsrref.c"
#undef main
#include "soliz_vk.h"
#include <assert.h>

static VkQueue queue;
static VkCommandBuffer cmd;
static VkBuffer download;
static void *pixels;
static VkBufferImageCopy region(const struct image *im) {
  return (VkBufferImageCopy){.imageSubresource={VK_IMAGE_ASPECT_COLOR_BIT,0,0,1},
                             .imageExtent={im->w,im->h,1}};
}
static void begin(void) {
  VkCommandBufferBeginInfo ci = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
  CHECK(vkBeginCommandBuffer(cmd, &ci));
}
static void finish(void) {
  CHECK(vkEndCommandBuffer(cmd));
  VkSubmitInfo si = {.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&cmd};
  CHECK(vkQueueSubmit(queue,1,&si,VK_NULL_HANDLE));
}

static struct sl_vk_view make_image(int index, VkFormat fmt, unsigned bytes) {
  struct image *im = images + index;
  im->w = index == 3 ? 2560 : 1920;
  im->h = index == 3 ? 1440 : 1080;
  im->fmt = fmt; im->bytes = bytes; im->mips = 1;
  VkImageCreateInfo ci = {.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.imageType=VK_IMAGE_TYPE_2D,
    .format=fmt,.extent={im->w,im->h,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,
    .usage=VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT |
           VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_SAMPLED_BIT};
  CHECK(vkCreateImage(dev,&ci,NULL,&im->img));
  VkMemoryRequirements req;
  vkGetImageMemoryRequirements(dev,im->img,&req);
  CHECK(vkBindImageMemory(dev,im->img,alloc(req,0),0));
  im->all = view(im,0,1);
  im->up = mkbuf(level_bytes(im,0), VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &im->upmap);
  return (struct sl_vk_view){im->img,im->all,fmt,im->w,im->h};
}

static void upload(int step, int owned) {
  static const char *names[] = {"color","velocity","depth","output"};
  begin();
  for (int i = 0; i < (owned ? 3 : 4); ++i) {
    struct image *im = images+i;
    char path[64];
    snprintf(path,sizeof path,"%d-%s.bin",step,names[i]);
    load(path,im->upmap,level_bytes(im,0));
    VkImageMemoryBarrier bar = {.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
      .srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
      .oldLayout=VK_IMAGE_LAYOUT_UNDEFINED,.newLayout=VK_IMAGE_LAYOUT_GENERAL,
      .dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,.image=im->img,
      .subresourceRange={VK_IMAGE_ASPECT_COLOR_BIT,0,1,0,1}};
    vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,
                         0,0,NULL,0,NULL,1,&bar);
    VkBufferImageCopy rg = region(im);
    vkCmdCopyBufferToImage(cmd,im->up,im->img,VK_IMAGE_LAYOUT_GENERAL,1,&rg);
  }
  finish();
}

int main(int argc, char **argv) {
  int chain = argc == 2 && !strcmp(argv[1], "chain");
  int owned = chain || (argc == 2 && !strcmp(argv[1], "owned"));
  VkApplicationInfo app = {.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.apiVersion=VK_API_VERSION_1_3};
  VkInstanceCreateInfo ici = {.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
  VkInstance inst; CHECK(vkCreateInstance(&ici,NULL,&inst));
  uint32_t n=1; CHECK(vkEnumeratePhysicalDevices(inst,&n,&phys));
  float priority=1;
  VkDeviceQueueCreateInfo qci = {.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
    .queueCount=1,.pQueuePriorities=&priority};
  VkPhysicalDeviceShaderFloat16Int8Features half = {
    .sType=VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_FLOAT16_INT8_FEATURES,.shaderFloat16=VK_TRUE};
  VkDeviceCreateInfo dci = {.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.pNext=&half,
    .queueCreateInfoCount=1,.pQueueCreateInfos=&qci};
  CHECK(vkCreateDevice(phys,&dci,NULL,&dev));
  vkGetDeviceQueue(dev,0,0,&queue);
  VkCommandPoolCreateInfo pci = {.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
    .flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT};
  VkCommandPool pool; CHECK(vkCreateCommandPool(dev,&pci,NULL,&pool));
  VkCommandBufferAllocateInfo ai = {.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
    .commandPool=pool,.commandBufferCount=1};
  CHECK(vkAllocateCommandBuffers(dev,&ai,&cmd));
  struct sl_vk_frame frame = {.surface=1};
  frame.color=make_image(0,VK_FORMAT_R16G16B16A16_SFLOAT,8);
  frame.velocity=make_image(1,VK_FORMAT_R16G16_SFLOAT,4);
  frame.depth=make_image(2,VK_FORMAT_R32_SFLOAT,4);
  if (!owned) frame.output=make_image(3,VK_FORMAT_R16G16B16A16_SFLOAT,8);
  else {
    images[3].w=2560; images[3].h=1440; images[3].mips=1; images[3].bytes=8;
  }
  download=mkbuf(level_bytes(images+3,0),VK_BUFFER_USAGE_TRANSFER_DST_BIT,&pixels);
  struct sl_vk *renderer;
  if (owned) {
    CHECK(sl_vk_create_scene(&renderer,phys,dev,queue,0,&frame.output));
  } else {
    CHECK(sl_vk_create(&renderer,phys,dev,queue,0));
  }
  for (int i=0; i<(chain ? 2 : 3); ++i) {
    frame.frame=i+1;
    frame.cut=i==2;
    frame.jitter_x=!chain && i==1 ? .25f : 0;
    frame.jitter_y=-frame.jitter_x;
    frame.sharpness=chain || i==1 ? .35f : 0;
    struct sl_vk_frame invalid=frame;
    invalid.output.image=frame.color.image;
    assert(sl_vk_submit(renderer,&invalid)==VK_ERROR_VALIDATION_FAILED_EXT);
    invalid=frame;
    invalid.velocity.format=VK_FORMAT_R32_UINT;
    assert(sl_vk_submit(renderer,&invalid)==VK_ERROR_FORMAT_NOT_SUPPORTED);
    upload(i, owned);
    CHECK(sl_vk_submit(renderer,&frame));
    VkResult poll=sl_vk_complete(renderer,0);
    assert(poll==VK_SUCCESS || poll==VK_NOT_READY);
    CHECK(sl_vk_complete(renderer,UINT64_MAX));
    assert(sl_vk_submit(renderer,&frame)==VK_ERROR_VALIDATION_FAILED_EXT);
    begin();
    VkBufferImageCopy rg=region(images+3);
    vkCmdCopyImageToBuffer(cmd,frame.output.image,VK_IMAGE_LAYOUT_GENERAL,download,1,&rg);
    finish();
    CHECK(vkQueueWaitIdle(queue));
    char path[64]; snprintf(path,sizeof path,"%d-%s.bin",i,owned ? "owned" : "rendered");
    save(path,pixels,level_bytes(images+3,0));
  }
  sl_vk_destroy(renderer);
  return 0;
}

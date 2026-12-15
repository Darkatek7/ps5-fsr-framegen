// SPDX-License-Identifier: GPL-3.0-or-later
// Runs an ordered group of compute shaders on whatever Vulkan device is there (in tools/fsr's container: lavapipe, on the CPU),
// with images and buffers read from files, and writes chosen results back to files. tools/fsr/ref.py drives it to
// get, on the PC, what a pass of FSR's computes from the inputs the console had: the same SPIR-V that RADV compiled
// for the console, so a difference is the console's doing (or the float arithmetic's), not a reading of the shader.
//
//   fsrref <job file>      one statement a line:
//     spv <file>                                   the shader (entry point "main")
//     dispatch <x> <y> <z>
//     next     start another shader in the same submission, sharing resources
//     image <name> <w> <h> <format> <mips> <file|->   raw texels, level 0 first; "-": zeros
//     buffer <name> <bytes> <file|->
//     bind <n> texture <image>                     sampled image, all levels
//     bind <n> storage <image> <level>
//     bind <n> uniform <buffer>
//     bind <n> ssbo <buffer>
//     bind <n> sampler                             linear, clamp to edge
//     out <image> <level> <file>
//     outbuf <buffer> <file>
//     push <n> <dword> ...                         n push-constant dwords (decimal or 0x hex), at offset 0
#include <vulkan/vulkan.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { VkResult r_ = (x); if (r_) { fprintf(stderr, "fsrref: %s = %d\n", #x, (int)r_); exit(1); } } while (0)
#define DIE(...) do { fprintf(stderr, "fsrref: " __VA_ARGS__); fprintf(stderr, "\n"); exit(1); } while (0)
#define MAXN 64

static const struct { const char *name; VkFormat f; uint32_t bytes; } FORMATS[] = {
  {"r8", VK_FORMAT_R8_UNORM, 1}, {"r8ui", VK_FORMAT_R8_UINT, 1}, {"rg8", VK_FORMAT_R8G8_UNORM, 2},
  {"rg16i", VK_FORMAT_R16G16_SINT, 4}, {"rg16f", VK_FORMAT_R16G16_SFLOAT, 4}, {"r32ui", VK_FORMAT_R32_UINT, 4},
  {"r32f", VK_FORMAT_R32_SFLOAT, 4}, {"rgba8", VK_FORMAT_R8G8B8A8_UNORM, 4},
  {"rgb10a2", VK_FORMAT_A2B10G10R10_UNORM_PACK32, 4}, {"rgba16f", VK_FORMAT_R16G16B16A16_SFLOAT, 8},
};
struct image { char name[32], file[512]; uint32_t w, h, mips, bytes; VkFormat fmt; VkImage img; VkImageView all; VkBuffer up; void *upmap; };
struct buffer { char name[32], file[512]; VkDeviceSize size; VkBuffer buf; void *map; };
struct bind { uint32_t n, kind, level; int res; };           // kind: 0 texture, 1 storage, 2 uniform, 3 ssbo, 4 sampler
struct out { int res, isbuf; uint32_t level; char file[512]; VkBuffer buf; void *map; VkDeviceSize size; };

static VkDevice dev; static VkPhysicalDevice phys;
static struct image images[MAXN]; static struct buffer buffers[MAXN]; static struct bind binds[MAXN]; static struct out outs[MAXN];
static int nimages, nbuffers, nbinds, nouts;
static uint32_t push[32], npush;
struct stage {
  char file[512];
  uint32_t x, y, z, count, data[32];
  int n;
  struct bind bindings[MAXN];
};
static struct stage stages[MAXN];
static int nstages;
static void finish_stage(const char *file, uint32_t x, uint32_t y, uint32_t z) {
  if (!file[0] || !x || !y || !z || nstages == MAXN) DIE("invalid stage");
  struct stage *s = &stages[nstages++];
  strcpy(s->file, file);
  s->x = x; s->y = y; s->z = z; s->count = npush; s->n = nbinds;
  memcpy(s->data, push, npush * sizeof *push);
  memcpy(s->bindings, binds, nbinds * sizeof *binds);
  nbinds = npush = 0;
}

static VkDeviceMemory alloc(VkMemoryRequirements rq, VkMemoryPropertyFlags want) {
  VkPhysicalDeviceMemoryProperties mp; vkGetPhysicalDeviceMemoryProperties(phys, &mp);
  for (uint32_t i = 0; i < mp.memoryTypeCount; i++)
    if ((rq.memoryTypeBits >> i & 1) && (mp.memoryTypes[i].propertyFlags & want) == want) {
      VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, rq.size, i};
      VkDeviceMemory m; CHECK(vkAllocateMemory(dev, &ai, 0, &m)); return m;
    }
  DIE("no memory type"); return 0;
}
static VkBuffer mkbuf(VkDeviceSize size, VkBufferUsageFlags usage, void **map) {
  VkBufferCreateInfo ci = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, 0, 0, size ? size : 4, usage, VK_SHARING_MODE_EXCLUSIVE};
  VkBuffer b; CHECK(vkCreateBuffer(dev, &ci, 0, &b));
  VkMemoryRequirements rq; vkGetBufferMemoryRequirements(dev, b, &rq);
  VkDeviceMemory m = alloc(rq, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
  CHECK(vkBindBufferMemory(dev, b, m, 0)); CHECK(vkMapMemory(dev, m, 0, VK_WHOLE_SIZE, 0, map));
  memset(*map, 0, size ? size : 4); return b;
}
static void load(const char *file, void *to, size_t n) {
  if (!strcmp(file, "-")) return;
  FILE *f = fopen(file, "rb"); if (!f) DIE("cannot read %s", file);
  size_t got = fread(to, 1, n, f); fclose(f);
  if (got != n) DIE("%s: %zu bytes, expected %zu", file, got, n);
}
static void save(const char *file, const void *from, size_t n) {
  FILE *f = fopen(file, "wb"); if (!f || fwrite(from, 1, n, f) != n) DIE("cannot write %s", file); fclose(f);
}
static uint32_t lv(uint32_t x, uint32_t l) { x >>= l; return x ? x : 1; }
static VkDeviceSize level_bytes(const struct image *im, uint32_t l) { return (VkDeviceSize)lv(im->w, l) * lv(im->h, l) * im->bytes; }
static int find(const char *name, int buf) {
  for (int i = 0; i < (buf ? nbuffers : nimages); i++) if (!strcmp(buf ? buffers[i].name : images[i].name, name)) return i;
  DIE("no %s named %s", buf ? "buffer" : "image", name); return -1;
}
static VkImageView view(const struct image *im, uint32_t base, uint32_t count) {
  VkImageViewCreateInfo ci = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, 0, 0, im->img, VK_IMAGE_VIEW_TYPE_2D, im->fmt, {0},
                              {VK_IMAGE_ASPECT_COLOR_BIT, base, count, 0, 1}};
  VkImageView v; CHECK(vkCreateImageView(dev, &ci, 0, &v)); return v;
}

int main(int argc, char **argv) {
  if (argc != 2) DIE("usage: fsrref <job file>");
  FILE *job = fopen(argv[1], "r"); if (!job) DIE("cannot read %s", argv[1]);
  char spv[512] = "", word[64], a[64], b[64]; uint32_t gx = 1, gy = 1, gz = 1;
  while (fscanf(job, "%63s", word) == 1) {
    if (!strcmp(word, "spv")) { if (fscanf(job, "%511s", spv) != 1) DIE("spv"); }
    else if (!strcmp(word, "dispatch")) { if (fscanf(job, "%u %u %u", &gx, &gy, &gz) != 3) DIE("dispatch"); }
    else if (!strcmp(word, "next")) {
      finish_stage(spv, gx, gy, gz);
      spv[0] = 0; gx = gy = gz = 1;
    } else if (!strcmp(word, "image")) {
      if (nimages == MAXN) DIE("too many images");
      struct image *im = &images[nimages++];
      if (fscanf(job, "%31s %u %u %63s %u %511s", im->name, &im->w, &im->h, a, &im->mips, im->file) != 6) DIE("image");
      for (size_t i = 0; i < sizeof FORMATS / sizeof *FORMATS; i++) if (!strcmp(FORMATS[i].name, a)) { im->fmt = FORMATS[i].f; im->bytes = FORMATS[i].bytes; }
      if (!im->bytes) DIE("format %s", a);
    } else if (!strcmp(word, "buffer")) {
      if (nbuffers == MAXN) DIE("too many buffers");
      struct buffer *bf = &buffers[nbuffers++]; unsigned long long n;
      if (fscanf(job, "%31s %llu %511s", bf->name, &n, bf->file) != 3) DIE("buffer"); bf->size = n;
    } else if (!strcmp(word, "bind")) {
      if (nbinds == MAXN) DIE("too many binds");
      struct bind *bd = &binds[nbinds++];
      if (fscanf(job, "%u %63s", &bd->n, a) != 2) DIE("bind");
      static const char *kinds[] = {"texture", "storage", "uniform", "ssbo", "sampler"};
      bd->kind = 99; for (uint32_t i = 0; i < 5; i++) if (!strcmp(kinds[i], a)) bd->kind = i;
      if (bd->kind == 99) DIE("bind %s", a);
      if (bd->kind < 4) { if (fscanf(job, "%63s", b) != 1) DIE("bind"); bd->res = find(b, bd->kind >= 2); }
      if (bd->kind == 1 && fscanf(job, "%u", &bd->level) != 1) DIE("bind storage");
    } else if (!strcmp(word, "out")) {
      if (nouts == MAXN) DIE("too many outs");
      struct out *o = &outs[nouts++];
      if (fscanf(job, "%63s %u %511s", a, &o->level, o->file) != 3) DIE("out"); o->res = find(a, 0);
    } else if (!strcmp(word, "outbuf")) {
      if (nouts == MAXN) DIE("too many outs");
      struct out *o = &outs[nouts++];
      if (fscanf(job, "%63s %511s", a, o->file) != 2) DIE("outbuf"); o->res = find(a, 1); o->isbuf = 1;
    } else if (!strcmp(word, "push")) {
      if (fscanf(job, "%u", &npush) != 1 || npush > 32) DIE("push");
      for (uint32_t i = 0; i < npush; i++) { if (fscanf(job, "%63s", a) != 1) DIE("push"); push[i] = (uint32_t)strtoul(a, 0, 0); }
    } else DIE("statement %s", word);
  }
  finish_stage(spv, gx, gy, gz);
  fclose(job);

  VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO, 0, "fsrref", 0, 0, 0, VK_API_VERSION_1_1};
  const int fp16 = getenv("FSR_REF_FP16") != NULL;
  if (fp16) app.apiVersion = VK_API_VERSION_1_3; /* S3 uses SPIR-V 1.6 */
  VkInstanceCreateInfo ici = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, 0, 0, &app};
  VkInstance inst; CHECK(vkCreateInstance(&ici, 0, &inst));
  uint32_t n = 1; vkEnumeratePhysicalDevices(inst, &n, &phys); if (!n) DIE("no Vulkan device");
  float prio = 1; VkDeviceQueueCreateInfo qci = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &prio};
  VkDeviceCreateInfo dci = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, 0, 0, 1, &qci};
  VkPhysicalDeviceShaderFloat16Int8Features half = {
    .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_FLOAT16_INT8_FEATURES, .shaderFloat16 = VK_TRUE};
  if (fp16) dci.pNext = &half;
  CHECK(vkCreateDevice(phys, &dci, 0, &dev));
  VkQueue queue; vkGetDeviceQueue(dev, 0, 0, &queue);
  VkCommandPoolCreateInfo cpi = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
  VkCommandPool pool; CHECK(vkCreateCommandPool(dev, &cpi, 0, &pool));
  VkCommandBufferAllocateInfo cai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
  VkCommandBuffer cmd; CHECK(vkAllocateCommandBuffers(dev, &cai, &cmd));
  VkCommandBufferBeginInfo cbi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
  CHECK(vkBeginCommandBuffer(cmd, &cbi));

  for (int i = 0; i < nimages; i++) {
    struct image *im = &images[i];
    VkImageCreateInfo ci = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, 0, 0, VK_IMAGE_TYPE_2D, im->fmt, {im->w, im->h, 1}, im->mips, 1,
      VK_SAMPLE_COUNT_1_BIT, VK_IMAGE_TILING_OPTIMAL,
      VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT,
      VK_SHARING_MODE_EXCLUSIVE, 0, 0, VK_IMAGE_LAYOUT_UNDEFINED};
    CHECK(vkCreateImage(dev, &ci, 0, &im->img));
    VkMemoryRequirements rq; vkGetImageMemoryRequirements(dev, im->img, &rq);
    CHECK(vkBindImageMemory(dev, im->img, alloc(rq, 0), 0));
    im->all = view(im, 0, im->mips);
    VkDeviceSize total = 0; for (uint32_t l = 0; l < im->mips; l++) total += level_bytes(im, l);
    im->up = mkbuf(total, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, &im->upmap);
    load(im->file, im->upmap, total);
    VkImageMemoryBarrier bar = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_TRANSFER_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED,
      VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, im->img, {VK_IMAGE_ASPECT_COLOR_BIT, 0, im->mips, 0, 1}};
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, 0, 0, 0, 1, &bar);
    VkDeviceSize at = 0;
    for (uint32_t l = 0; l < im->mips; l++) {
      VkBufferImageCopy rg = {at, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, l, 0, 1}, {0, 0, 0}, {lv(im->w, l), lv(im->h, l), 1}};
      vkCmdCopyBufferToImage(cmd, im->up, im->img, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &rg); at += level_bytes(im, l);
    }
    bar.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT; bar.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
    bar.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL; bar.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, 0, 0, 0, 1, &bar);
  }
  for (int i = 0; i < nbuffers; i++) {
    struct buffer *bf = &buffers[i];
    bf->buf = mkbuf(bf->size, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, &bf->map);
    load(bf->file, bf->map, bf->size);
  }

  static const VkDescriptorType TYPES[] = {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,
                                           VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, VK_DESCRIPTOR_TYPE_SAMPLER};
  for (int step = 0; step < nstages; ++step) {
    const struct stage *stage = &stages[step];
    const struct bind *binds = stage->bindings;
    const char *spv = stage->file;
    const uint32_t *push = stage->data;
    uint32_t npush = stage->count;
    int nbinds = stage->n;
    if (step) {
      VkMemoryBarrier dep = {VK_STRUCTURE_TYPE_MEMORY_BARRIER, 0, VK_ACCESS_SHADER_WRITE_BIT,
          VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_UNIFORM_READ_BIT};
      vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                           0, 1, &dep, 0, 0, 0, 0);
    }
    VkDescriptorSetLayoutBinding lb[MAXN]; VkDescriptorPoolSize ps[MAXN];
    for (int i = 0; i < nbinds; i++) {
      lb[i] = (VkDescriptorSetLayoutBinding){binds[i].n, TYPES[binds[i].kind], 1, VK_SHADER_STAGE_COMPUTE_BIT, 0};
      ps[i] = (VkDescriptorPoolSize){TYPES[binds[i].kind], 1};
    }
    VkDescriptorSetLayoutCreateInfo lci = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, 0, 0, nbinds, lb};
    VkDescriptorSetLayout dsl; CHECK(vkCreateDescriptorSetLayout(dev, &lci, 0, &dsl));
    VkPushConstantRange pcr = {VK_SHADER_STAGE_COMPUTE_BIT, 0, 4 * npush};
    VkPipelineLayoutCreateInfo pli = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, 0, 0, 1, &dsl, npush ? 1 : 0, npush ? &pcr : 0};
    VkPipelineLayout pl; CHECK(vkCreatePipelineLayout(dev, &pli, 0, &pl));
    FILE *sf = fopen(spv, "rb"); if (!sf) DIE("cannot read %s", spv);
    fseek(sf, 0, SEEK_END); long slen = ftell(sf); fseek(sf, 0, SEEK_SET);
    uint32_t *code = malloc(slen); if (fread(code, 1, slen, sf) != (size_t)slen) DIE("spv"); fclose(sf);
    VkShaderModuleCreateInfo smi = {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, slen, code};
    VkShaderModule sm; CHECK(vkCreateShaderModule(dev, &smi, 0, &sm)); free(code);
    VkComputePipelineCreateInfo pci = {VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO, 0, 0,
      {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_COMPUTE_BIT, sm, "main"}, pl};
    VkPipeline pipe; CHECK(vkCreateComputePipelines(dev, 0, 1, &pci, 0, &pipe));
    VkDescriptorPoolCreateInfo dpi = {VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, 0, 0, 1, nbinds, ps};
    VkDescriptorPool dp; CHECK(vkCreateDescriptorPool(dev, &dpi, 0, &dp));
    VkDescriptorSetAllocateInfo dai = {VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, 0, dp, 1, &dsl};
    VkDescriptorSet ds; CHECK(vkAllocateDescriptorSets(dev, &dai, &ds));
    VkSamplerCreateInfo sci = {VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO, 0, 0, VK_FILTER_LINEAR, VK_FILTER_LINEAR, VK_SAMPLER_MIPMAP_MODE_LINEAR,
      VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE, VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE, VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE};
    sci.maxLod = VK_LOD_CLAMP_NONE;
    VkSampler smp; CHECK(vkCreateSampler(dev, &sci, 0, &smp));
    for (int i = 0; i < nbinds; i++) {
      const struct bind *bd = &binds[i];
      VkDescriptorImageInfo ii = {smp, 0, VK_IMAGE_LAYOUT_GENERAL}; VkDescriptorBufferInfo bi = {0, 0, VK_WHOLE_SIZE};
      if (bd->kind == 0) ii.imageView = images[bd->res].all;
      else if (bd->kind == 1) ii.imageView = view(&images[bd->res], bd->level, 1);
      else if (bd->kind < 4) bi.buffer = buffers[bd->res].buf;
      VkWriteDescriptorSet w = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, 0, ds, bd->n, 0, 1, TYPES[bd->kind], &ii, &bi, 0};
      vkUpdateDescriptorSets(dev, 1, &w, 0, 0);
    }
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
    vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, pl, 0, 1, &ds, 0, 0);
    if (npush) vkCmdPushConstants(cmd, pl, VK_SHADER_STAGE_COMPUTE_BIT, 0, 4 * npush, push);
    vkCmdDispatch(cmd, stage->x, stage->y, stage->z);
  }
  VkMemoryBarrier mb = {VK_STRUCTURE_TYPE_MEMORY_BARRIER, 0, VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT};
  vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 1, &mb, 0, 0, 0, 0);
  for (int i = 0; i < nouts; i++) {
    struct out *o = &outs[i]; if (o->isbuf) continue;
    struct image *im = &images[o->res];
    o->size = level_bytes(im, o->level); o->buf = mkbuf(o->size, VK_BUFFER_USAGE_TRANSFER_DST_BIT, &o->map);
    VkBufferImageCopy rg = {0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, o->level, 0, 1}, {0, 0, 0}, {lv(im->w, o->level), lv(im->h, o->level), 1}};
    vkCmdCopyImageToBuffer(cmd, im->img, VK_IMAGE_LAYOUT_GENERAL, o->buf, 1, &rg);
  }
  CHECK(vkEndCommandBuffer(cmd));
  VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, 0, 0, 0, 0, 1, &cmd};
  CHECK(vkQueueSubmit(queue, 1, &si, 0)); CHECK(vkQueueWaitIdle(queue));
  for (int i = 0; i < nouts; i++) {
    struct out *o = &outs[i];
    if (o->isbuf) save(o->file, buffers[o->res].map, buffers[o->res].size); else save(o->file, o->map, o->size);
  }
  return 0;
}

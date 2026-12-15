/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include <vulkan/vulkan.h>

#ifdef __cplusplus
extern "C" {
#endif

struct sl_vk;
struct sl_vk_view {
  VkImage image;
  VkImageView view;
  VkFormat format;
  uint32_t width, height;
};
struct sl_vk_frame {
  uint64_t frame, surface; /* consecutive real frames, stable camera stream ID */
  float jitter_x, jitter_y, sharpness;
  int cut;
  struct sl_vk_view color, velocity, depth, output;
};

/* Vulkan 1.3, FP16 enabled, one compute-capable queue. Serialize host calls.
 * All views must be disjoint, in GENERAL and owned by this queue. Supply a
 * scene-linear output with valid alpha. Keep resources alive through completion.
 * Submit between the real scene and tone mapping. No generated frames here. */
VkResult sl_vk_create(struct sl_vk **out, VkPhysicalDevice physical, VkDevice device,
                      VkQueue queue, uint32_t family);
/* Creates an opaque scene target in the renderer's own reprojection image.
 * Use the returned handle as frame.output. Never initialize or destroy it.
 * Consume in GENERAL on the same queue before the next real frame. */
VkResult sl_vk_create_scene(struct sl_vk **out, VkPhysicalDevice physical, VkDevice device,
                            VkQueue queue, uint32_t family, struct sl_vk_view *output);
VkResult sl_vk_submit(struct sl_vk *s, const struct sl_vk_frame *frame);
VkResult sl_vk_complete(struct sl_vk *s, uint64_t timeout_ns);
void sl_vk_destroy(struct sl_vk *s);
#ifdef __cplusplus
}
#endif

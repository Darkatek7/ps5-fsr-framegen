/* SPDX-License-Identifier: GPL-3.0-or-later
 * The renderer supplies current views and their actual backing ranges.
 * Keep the original depth / motion metadata. Only LPZ-owned views are built
 * here. A matching size alone cannot identify the pre-tonemap target. */
#pragma once
#include "soliz.h"

struct sl_image_view {
  uint64_t frame, surface, bytes;
  uint32_t words[8];
};
struct sl_views {
  uint64_t scratch;
  struct sl_image_view game[SL_OUTPUT + 1];
  /* Set by the renderer only after TAA has populated the target alpha and
   * the transition to uncompressed storage access has completed. */
  int target_ready;
  /* Set internally for the opaque in-place head. No fourth view is read. */
  int own_output;
};

static inline uint64_t sl_image_address(const uint32_t *d) {
  return ((uint64_t)d[0] << 8) | ((uint64_t)(d[1] & 255) << 40);
}

static inline int sl_views_valid(const struct sl_views *v, const struct sl_batch *b,
                                 uint64_t base) {
  static const uint32_t formats[] = {71, 29, 22, 71};
  static const uint32_t layout[] = {0x91b00fac, 0x91b0022c, 0x91800204, 0x91b00fac};
  if (!v->own_output && !v->target_ready) return 0;
  unsigned count = v->own_output ? SL_OUTPUT : SL_OUTPUT + 1;
  for (unsigned i = 0; i < count; ++i) {
    const struct sl_image_view *im = v->game + i;
    const uint32_t *d = im->words;
    uint64_t start = sl_image_address(d);
    uint32_t width = (((d[2] & 0x3fff) << 2) | (d[1] >> 30)) + 1;
    uint32_t height = ((d[2] >> 14) & 0x3fff) + 1;
    if (im->frame != b->work.next.frame || im->surface != b->work.next.surface ||
        !start || (start & 65535) || im->bytes > (1ull << 48) - start ||
        width != (i == SL_OUTPUT ? 2560u : 1920u) || height != (i == SL_OUTPUT ? 1440u : 1080u) ||
        ((d[1] >> 20) & 511) != formats[i] || d[3] != layout[i] || d[4] ||
        (i == SL_OUTPUT && (d[6] || d[7]))) return 0;
    /* Lower bound only. The caller must pass the complete allocation,
     * including padding. Colour and output use 128x64 tiled RGBA16F. */
    uint64_t minimum = formats[i] == 71 ? width * ((height + 63) & ~63u) * 8u : width * height * 4u;
    if (im->bytes < minimum) return 0;
    uint64_t end = start + im->bytes;
    if ((start < base + b->layout.size && base < end) ||
        (b->layout.transient && start < v->scratch + b->layout.transient && v->scratch < end)) return 0;
    for (unsigned j = 0; j < i; ++j) {
      uint64_t other = sl_image_address(v->game[j].words);
      if (start < other + v->game[j].bytes && other < end) return 0;
    }
  }
  return 1;
}

/* Same single-level 2D format as LPZ tdesc. Recurrent state is RGBA8,
 * exposure is four R32F texels and both history surfaces are RGBA16F. */
static inline void sl_owned_view(uint32_t *d, uint64_t addr, unsigned id) {
  unsigned w = id == SL_EXPOSURE ? 4 : 2560;
  unsigned h = id == SL_EXPOSURE ? 1 : 1440;
  unsigned fmt = id == SL_RECURRENT ? 56 : id == SL_EXPOSURE ? 22 : 71;
  d[0] = (uint32_t)(addr >> 8);
  d[1] = (uint32_t)(addr >> 40) | (fmt << 20) | (((w - 1) & 3u) << 30);
  d[2] = ((w - 1) >> 2) | ((h - 1) << 14) | 0x80000000u;
  d[3] = 0x91b00facu;
  d[4] = d[6] = d[7] = 0;
  d[5] = 0x00400000u;
}

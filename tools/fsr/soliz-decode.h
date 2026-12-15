/* SPDX-License-Identifier: GPL-3.0-or-later
 * CPU verification of the native queue input. Accept only the LPZ SOLIZ
 * packet subset. Check every dispatch against the graph before replay. */
#pragma once
#include "soliz_native.h"
struct sl_decoded { uint32_t gx, gy; };

static int sl_decode(struct sl_decoded *d, const struct sl_native *n, const struct sl_graph *g,
                     const uint32_t *words, uint32_t count, unsigned passes) {
  uint64_t cb = n->arena.persistent + g->storage[SL_CB0].off;
  uint64_t asset = n->arena.persistent + g->storage[SL_WEIGHT].off;
  unsigned dispatch = 0, release = 0, waits = 0, flush = 0, acquire = 0, mask = 0;
  if (passes < 14 || passes > 15 || count > SL_LIST_WORDS) return 0;
  for (uint32_t at = 0; at < count;) {
    const uint32_t *p = words + at;
    unsigned len = ((p[0] >> 16) & 0x3fff) + 2;
    if (len > count - at || (p[0] >> 30) != 3) return 0;
    switch ((p[0] >> 8) & 255) {
    case 0x49:
      if (len != 8 || release > 1 || dispatch != release * passes ||
          ((uint64_t)p[4] << 32 | p[3]) != cb + SL_MARK || p[5] != 0x1000 + release) return 0;
      ++release;
      break;
    case 0x3c:
      if (len != 7 || release != waits+1 || ((uint64_t)p[3] << 32 | p[2]) != cb + SL_MARK ||
          p[4] != 0x1000 + waits) return 0;
      ++waits;
      break;
    case 0x58:
      if (len != 8 || !waits || acquire != flush || p[7] != 0x380) return 0;
      ++acquire;
      break;
    case 0x76: {
      if (dispatch >= passes || acquire != dispatch + 1) return 0;
      const struct lp_kernel *k = sl_kernel +
          (n->own_output && dispatch == 13 ? SL_OWNED_KERNEL : sl_pass[dispatch].k);
#ifdef FSR_SOLIZ_SHARED
      if (!n->own_output && passes == 15 && dispatch == 13) k = sl_kernel + SL_HISTORY_KERNEL;
      if (!n->own_output && dispatch == 14) k = sl_kernel + SL_GUARD_KERNEL;
#endif
      switch (0xb000 + 4 * p[1]) {
      case 0xb81c:
        if (len != 5 || p[2] != k->lx || p[3] != k->ly || p[4] != k->lz) return 0;
        mask |= 1;
        break;
      case 0xb830:
        if (len != 4 || ((uint64_t)p[3] << 40 | (uint64_t)p[2] << 8) != asset + k->off) return 0;
        mask |= 2;
        break;
      case 0xb848:
        if (len != 4 || p[2] != k->rsrc1 || p[3] != k->rsrc2) return 0;
        mask |= 4;
        break;
      case 0xb900:
        if (len != 5 || p[2] || p[3] || p[4] != (uint32_t)(cb + SL_TABLES + dispatch * SL_TABLE_BYTES)) return 0;
        mask |= 8;
        break;
      case 0xb810: case 0xb854: case 0xb8a0: case 0xb858: case 0xb864: case 0xb890:
        if (dispatch || mask) return 0;
        break;
      default: return 0;
      }
      break;
    }
    case 0x15:
      if (len != 5 || mask != 15 || dispatch >= passes || p[1] != sl_pass[dispatch].gx ||
          p[2] != sl_pass[dispatch].gy || p[3] != 1 || p[4] != 0x8041) return 0;
      d[dispatch++] = (struct sl_decoded){p[1], p[2]};
      mask = 0;
      break;
    case 0x46:
      if (len != 2 || p[1] != 0x407 || dispatch != flush+1) return 0;
      ++flush;
      break;
    default: return 0;
    }
    at += len;
  }
  return dispatch == passes && flush == passes && acquire == passes+1 && waits == 2;
}

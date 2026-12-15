/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host fixtures only. 1080p layouts from LPZ run 99, with synthetic backing
 * addresses. The 1440p output is a model of the expected uncompressed view. */
#pragma once
#include "soliz_views.h"

static inline struct sl_views sl_fixture(const struct sl_batch *b) {
  struct sl_views v = {.target_ready = 1, .game = {
    [SL_COLOR] = {.bytes = 0xff0000, .words = {0x4000000, 0xc4700000, 0x010dc1df, 0x91b00fac, 0, 0x00700000}},
    [SL_VELOCITY] = {.bytes = 0x870000, .words = {0x4100000, 0xc1d00000, 0x010dc1df, 0x91b0022c, 0, 0x00700000, 0x006b0000, 0x41087}},
    [SL_DEPTH] = {.bytes = 0x870000, .words = {0x4200000, 0xc1600000, 0x010dc1df, 0x91800204, 0, 0x00700000, 0x00280000, 0x42087}},
    [SL_OUTPUT] = {.bytes = 0x1cc0000, .words = {0x4300000, 0xc4700000, 0x0167c27f, 0x91b00fac, 0, 0x00700000}}
  }};
  for (unsigned i = 0; i <= SL_OUTPUT; ++i) {
    v.game[i].frame = b->work.next.frame;
    v.game[i].surface = b->work.next.surface;
  }
  return v;
}

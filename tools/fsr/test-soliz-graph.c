/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <math.h>
#include "soliz_tables.h"
#include "soliz-fixture.h"

static int record(void *ctx, const struct sl_batch *batch) {
  struct sl_tables tables;
  struct sl_views views = sl_fixture(batch);
  uint64_t base = 1ull << 32;
  assert(!sl_tables_build(&tables, batch, &views, base + 1));
  views.game[SL_DEPTH].frame--;
  assert(!sl_tables_build(&tables, batch, &views, base));
  views.game[SL_DEPTH].frame++;
  if (batch->layout.transient) {
    assert(!sl_tables_build(&tables, batch, &views, base));
    views.scratch = base + 65536;
    assert(!sl_tables_build(&tables, batch, &views, base));
    views.scratch = 2 * base;
  }
  assert(sl_tables_build(&tables, batch, &views, base));
  assert(!memcmp(tables.words[0], views.game[SL_COLOR].words, 32));
  assert(sl_image_address(tables.words[0]+16) == base + batch->layout.storage[SL_EXPOSURE].off);
  assert(!memcmp(tables.words[1]+16, views.game[SL_VELOCITY].words, 32));
  assert(!memcmp(tables.words[1]+32, views.game[SL_DEPTH].words, 32));
  assert(sl_image_address(tables.words[1]) == base + batch->layout.storage[SL_HISTORY].off);
  assert(sl_image_address(tables.words[1]+64) == base + batch->layout.storage[SL_RECURRENT].off);
  assert(sl_image_address(tables.words[1]+96) == base + batch->layout.storage[SL_REPROJECT].off);
  assert(tables.words[0][24] == batch->layout.storage[SL_CB0].off);
  assert(tables.words[0][25] == 1 && tables.words[0][26] == 112);
  assert(tables.words[1][108] == tables.words[0][24]);
  assert(tables.words[1][112] == 0x92u);
  for (unsigned i = 2; i < 13; ++i) {
    assert(tables.words[i][1] == (batch->layout.transient ? 2u : 1u));
    assert(tables.words[i][2] == SL_SCRATCH_BYTES);
    assert(tables.words[i][4] == batch->layout.storage[SL_WEIGHT].off + batch->weights[i].off);
    assert(tables.words[i][6] == batch->weights[i].size);
  }
  assert(!memcmp(tables.words[13]+56, views.game[SL_OUTPUT].words, 32));
  assert(!!tables.words[14][3] == (batch->work.passes == 15));
  if (batch->layout.transient) {
    struct sl_table_cache cache = {0};
    const struct sl_tables *hit = sl_tables_cached(&cache, batch, &views, base);
    assert(hit && !memcmp(hit, &tables, sizeof tables));
    assert(sl_tables_cached(&cache, batch, &views, base) == hit);
    views.target_ready = 0;
    assert(!sl_tables_cached(&cache, batch, &views, base));
    views.target_ready = 1;
    views.game[SL_DEPTH].frame--;
    assert(!sl_tables_cached(&cache, batch, &views, base));
    views.game[SL_DEPTH].frame++;
    views.game[SL_VELOCITY].words[0] += 65536;
    hit = sl_tables_cached(&cache, batch, &views, base);
    assert(hit && hit->words[1][16] == views.game[SL_VELOCITY].words[0]);
    views.game[SL_VELOCITY].words[0] -= 65536;
  }
  struct sl_views good = views;
  for (unsigned i = 0; i <= SL_OUTPUT; ++i) {
    views = good;
    views.game[i].frame--;
    assert(!sl_tables_build(&tables, batch, &views, base));
    views = good;
    views.game[i].surface++;
    assert(!sl_tables_build(&tables, batch, &views, base));
    views = good;
    views.game[i].words[1] ^= 1u << 20;
    assert(!sl_tables_build(&tables, batch, &views, base));
  }
  views = good;
  views.game[SL_OUTPUT].words[0] = views.game[SL_COLOR].words[0] + 256;
  assert(!sl_tables_build(&tables, batch, &views, base));
  views = good;
  views.game[SL_OUTPUT].words[0] = base >> 8;
  assert(!sl_tables_build(&tables, batch, &views, base));
  views = good;
  views.game[SL_OUTPUT].bytes--;
  assert(!sl_tables_build(&tables, batch, &views, base));
  views = good;
  views.game[SL_OUTPUT].words[6] = 1;
  assert(!sl_tables_build(&tables, batch, &views, base));
  views = good;
  views.target_ready = 0;
  assert(!sl_tables_build(&tables, batch, &views, base));
  return *(int *)ctx;
}

int main(void) {
  struct sl_graph g;
  assert(sl_validate());
  assert(!sl_layout(&g, 0));
  const uint32_t need = g.size;
  assert(need && !sl_layout(&g, need - 1) && sl_layout(&g, need));
  for (int i = SL_HISTORY + 1; i <= SL_WEIGHT; ++i)
    assert(g.storage[i].off >= g.storage[i-1].off + g.storage[i-1].size);
  struct sl_history h = {0};
  struct sl_frame f = {1, 21, 1920, 1080, 2560, 1440, 0.25f, -0.5f, 0.7f, 0};
  struct sl_work w;
  assert(sl_prepare(&h, &f, &w) && w.passes == 15 && w.cb[18] == 1);
  assert(w.cb[6] == 0xbe800000 && w.cb[7] == 0x3f000000 && w.cb[24] == 0x3f333333);
  h = w.next;
  assert(!sl_prepare(&h, &f, &w) && !w.passes);
  f.frame++;
  f.sharpness = 0;
  assert(sl_prepare(&h, &f, &w) && w.passes == 14 && !w.cb[18]);
  f.cut = 1;
  assert(sl_prepare(&h, &f, &w) && w.cb[18]);
  f.cut = 0;
  f.surface++;
  assert(sl_prepare(&h, &f, &w) && w.cb[18]);
  f.surface--;
  f.frame++;
  assert(sl_prepare(&h, &f, &w) && w.cb[18]);
  int ok = 1;
  assert(!sl_render(&h, &f, need, NULL, NULL));
  assert(!sl_render(&h, &f, need-1, record, &ok));
  assert(sl_render(&h, &f, need, record, &ok));
  assert(!sl_render(&h, &f, need, record, &ok));
  f.frame++;
  f.sharpness = 0.7f;
  ok = 0;
  assert(!sl_render(&h, &f, need, record, &ok) && !h.valid);
  assert(sl_prepare(&h, &f, &w) && w.cb[18]);
  ok = 1;
  assert(!sl_plan(&g, 74ull << 20, SL_SCRATCH_BYTES - 1));
  assert(sl_plan(&g, 74ull << 20, SL_SCRATCH_BYTES));
  assert(sl_render_split(&h, &f, g.size, SL_SCRATCH_BYTES, record, &ok));
  f.frame++;
  f.ow = 3840;
  assert(!sl_prepare(&h, &f, &w) && !w.passes);
  f.ow = 2560;
  f.jitter_y = NAN;
  assert(!sl_prepare(&h, &f, &w) && !w.passes);
  printf("LPZ SOLIZ graph verified, %u bytes, %zu kernels, %zu passes\n", need,
         SL_COUNT_OF(sl_kernel), SL_COUNT_OF(sl_pass));
}

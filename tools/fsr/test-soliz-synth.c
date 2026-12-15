/* SPDX-License-Identifier: GPL-3.0-or-later
 * FSR_SOLIZ_SYNTH=1 host test (build-test.sh builds and runs it in synth builds only). The lists are the normal ones with
 * the generated sky's dispatch first: cut that dispatch out and soliz-decode.h accepts the rest as the 14- and 15-pass
 * lists it accepts without the define. The span lies behind the second uniform page, inside the allocation main.c asks
 * for under the pool cut, outside the plan; views of it pass sl_views_valid, views inside the plan do not. And the copy
 * block (upinject.h's stage c: 456 words around the list, from the SOLIZ runs' "1014 words a block" with the 558-word
 * list) stays within FSR_CP_MAXW. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "soliz-decode.h"
#include "soliz-fixture.h"
#include "r50/lsfg_pipe_ft.h"
#include "fsr_pool.h"

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "test-soliz-synth: %s:%d: %s\n", __FILE__, __LINE__, #c); return 1; } } while (0)

static struct sl_native renderer;
static struct sl_decoded decoded[15];

int main(void) {
  CHECK(sl_validate());
  uint64_t base = (1ull << 32) - FT.total;
  uint64_t cap = FSR_POOL_CUT - (32ull << 20);
  struct sl_graph g;
  CHECK(sl_plan(&g, cap - FT.total, SL_FG_BYTES));
  /* main.c's allocation: the sequence, the plan, the second uniform page and the span, in 2 MiB, within the cut */
  uint64_t need = (FT.total + SL_SYNTH_SPAN_OFF(g) + SL_SYNTH_BYTES + 0x1fffffu) & ~0x1fffffull;
  CHECK(need <= cap);
  unsigned char *mapped = calloc(1, g.size);
  CHECK(mapped);
  CHECK(sl_native_init(&renderer, &FT, base, need, mapped, g.size));
  const struct sl_arena *a = &renderer.arena;
  uint64_t cb = a->persistent + g.storage[SL_CB0].off, span = a->persistent + SL_SYNTH_SPAN_OFF(g);
  CHECK(!(span & 0xffff) && span + SL_SYNTH_BYTES <= base + need && span >= a->persistent + g.size + 0x10000);
  CHECK((cb >> 32) == ((cb + SL_SYNTH_TABLE + 127) >> 32));
  for (unsigned rcas = 0; rcas <= 1; rcas++) {
    const struct sl_list *l = renderer.program.variant + rcas;
    const uint32_t *w = l->words + 48;                       /* behind the start: barrier 15, invalidate 8, setup 25 */
    static const uint32_t head[] = {0xc0037600u, (0xb81cu - 0xb000u) / 4};
    CHECK(!memcmp(w, head, sizeof head) && w[2] == 8 && w[3] == 8 && w[4] == 1);
    CHECK(w[5] == 0xc0027600u && w[6] == (0xb830u - 0xb000u) / 4 &&
          ((uint64_t)w[8] << 40 | (uint64_t)w[7] << 8) == span + SL_SYNTH_CODE);
    CHECK(w[9] == 0xc0027600u && w[11] == sl_synth_kernel.rsrc1 && w[12] == sl_synth_kernel.rsrc2);
    CHECK(w[13] == 0xc0037600u && w[14] == (0xb900u - 0xb000u) / 4 && !w[15] && !w[16] && w[17] == (uint32_t)(cb + SL_SYNTH_TABLE));
    CHECK(w[18] == 0xc0031500u && w[19] == 240 && w[20] == 135 && w[21] == 1 && w[22] == 0x8041u);
    CHECK(w[23] == 0xc0004600u && w[24] == 0x407u && w[25] == 0xc0065800u && w[32] == 0x380u);
    /* without those 33 words: the normal list, word for word as the decoder checks it */
    static uint32_t cut[SL_LIST_WORDS];
    CHECK(l->count > 48 + 33 && l->count <= SL_LIST_WORDS);
    memcpy(cut, l->words, 48 * 4);
    memcpy(cut + 48, l->words + 48 + 33, (l->count - 48 - 33) * 4);
    CHECK(sl_decode(decoded, &renderer, &g, cut, l->count - 33, 14 + rcas));
    CHECK(!sl_decode(decoded, &renderer, &g, l->words, l->count, 14 + rcas));
  }
  CHECK(456 + renderer.program.variant[0].count <= 1024);
  fprintf(stderr, "test-soliz-synth: lists %u/%u words (synth dispatch first), copy block %u of 1024 words, span %u bytes at "
          "persistent + %#llx, allocation %llu of %llu\n", renderer.program.variant[0].count, renderer.program.variant[1].count,
          456 + renderer.program.variant[0].count, SL_SYNTH_BYTES, (unsigned long long)SL_SYNTH_SPAN_OFF(g),
          (unsigned long long)need, (unsigned long long)cap);

  /* the injector's views: the game's words on the span's images (bytes 6 and 7 cleared), the game's target */
  struct sl_batch b = {.kernels = sl_kernel, .passes = sl_pass, .weights = sl_weight, .asset = sl_asset};
  struct sl_history h = {0};
  struct sl_frame fr = {1, 1, 1920, 1080, 2560, 1440, 0, 0, 0, 0};
  CHECK(sl_plan(&b.layout, a->capacity, SL_FG_BYTES) && sl_prepare(&h, &fr, &b.work) && b.work.passes == 14);
  struct sl_views v = sl_fixture(&b);
  v.scratch = a->scratch;
  static const uint32_t off[3] = {SL_SYNTH_COLOR, SL_SYNTH_VEL, SL_SYNTH_DEPTH}, bytes[3] = {0xff0000u, 0x870000u, 0x870000u};
  for (int i = 0; i < 3; i++) {
    uint32_t *d = v.game[i].words;
    uint64_t at = span + off[i];
    d[0] = (uint32_t)(at >> 8); d[1] = (d[1] & ~0xffu) | (uint32_t)((at >> 40) & 0xff); d[6] = d[7] = 0;
    v.game[i].bytes = bytes[i];
    CHECK(sl_image_address(d) == at);
  }
  CHECK(span + SL_SYNTH_DEPTH + 0x870000u == span + SL_SYNTH_BYTES);
  struct sl_tables t;
  CHECK(sl_tables_build(&t, &b, &v, a->persistent));
  CHECK(!memcmp(t.words[0], v.game[SL_COLOR].words, 32) && !memcmp(t.words[1] + 16, v.game[SL_VELOCITY].words, 32) &&
        !memcmp(t.words[1] + 32, v.game[SL_DEPTH].words, 32) && !memcmp(t.words[13] + 56, v.game[SL_OUTPUT].words, 32));
  struct sl_views in = v;                                     /* the same images inside the plan: refused */
  in.game[SL_COLOR].words[0] = (uint32_t)((a->persistent + g.storage[SL_HISTORY].off) >> 8);
  CHECK(!sl_tables_build(&t, &b, &in, a->persistent));
  fprintf(stderr, "test-soliz-synth: passed\n");
  free(mapped);
  return 0;
}

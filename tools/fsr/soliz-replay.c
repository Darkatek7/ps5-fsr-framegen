/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host adapter for the LPZ frame graph. Export the exact per-frame constants,
 * dispatches, bindings and model bytes the LPZ recorder receives. */
#include <stdio.h>
#include "soliz_tables.h"
#include "soliz-fixture.h"
#ifdef SL_SHARED_TEST
#include <stdlib.h>
#include "soliz-decode.h"
#include "r50/lsfg_pipe_ft.h"
#include "fsr_pool.h"
static struct sl_native renderer;
static struct sl_decoded decoded[15];
static struct sl_batch expected;
static unsigned char *mapped;
static int unexpected(void *ctx, const uint32_t *words, uint32_t count, uint64_t signal) {
  (void)ctx; (void)words; (void)count; (void)signal;
  abort();
}
static int reject(void *ctx, const uint32_t *words, uint32_t count, uint64_t signal) {
  (void)words; (void)count; (void)signal;
  ++*(unsigned *)ctx;
  return 0;
}
#endif

static int emit(void *context, const struct sl_batch *batch) {
  FILE *out = context;
  struct sl_tables tables;
  struct sl_views views = sl_fixture(batch);
  views.scratch = 2ull << 32;
#ifdef SL_SHARED_TEST
  const struct sl_arena *a = &renderer.arena;
  if (!sl_arena_tables(a, &tables, batch, views) ||
      memcmp(renderer.uniform + SL_TABLES, &tables, sizeof tables) ||
      memcmp(renderer.uniform, batch->work.cb, sizeof batch->work.cb)) return 0;
  if (tables.words[2][0] != (uint32_t)a->scratch || tables.words[2][1] != a->scratch >> 32) return 0;
  memcpy(&tables, renderer.uniform + SL_TABLES, sizeof tables);
  const unsigned char *constants = renderer.uniform;
  const unsigned char *asset = mapped + batch->layout.storage[SL_WEIGHT].off;
#else
  const unsigned char *constants = (const unsigned char *)batch->work.cb;
  const unsigned char *asset = batch->asset;
  if (!sl_tables_build(&tables, batch, &views, 1ull << 32)) return 0;
#endif
  const struct sl_work *w = &batch->work;
  if (fwrite(constants, 1, sizeof w->cb, out) != sizeof w->cb) return 0;
  for (unsigned i = 0; i < w->passes; ++i) {
    const struct lp_pass *p = batch->passes + i;
    struct sl_span weight = {0};
    if (i >= 2 && i <= 13) {
      const uint32_t *buffer = tables.words[i] + (i == 13 ? 80 : 4);
      if (buffer[1] != 1 || buffer[0] < batch->layout.storage[SL_WEIGHT].off) return 0;
      weight.off = buffer[0] - batch->layout.storage[SL_WEIGHT].off;
      weight.size = buffer[2];
      if (weight.off > sizeof sl_asset || weight.size > sizeof sl_asset - weight.off) return 0;
    }
    uint32_t record[] = {p->gx, p->gy, p->nbind, weight.size};
#ifdef SL_SHARED_TEST
    record[0] = decoded[i].gx;
    record[1] = decoded[i].gy;
#endif
    if (fwrite(record, sizeof record, 1, out) != 1 ||
        fwrite(p->ref, sizeof p->ref[0], p->nbind, out) != p->nbind ||
        fwrite(asset + weight.off, 1, weight.size, out) != weight.size) return 0;
  }
  return 1;
}

#ifdef SL_SHARED_TEST
static int replay(void *ctx, const uint32_t *words, uint32_t count, uint64_t signal) {
  if (signal != renderer.arena.pending ||
      !sl_decode(decoded, &renderer, &expected.layout, words, count, expected.work.passes)) return 0;
  return emit(ctx, &expected);
}

/* Exercise a different crossing: tables in the last page before 8 GiB,
 * shaders in the next window. Alternate lagging fences and rotating targets.
 * The queue never runs GPU code in this test. */
static int inspect(void *ctx, const uint32_t *words, uint32_t count, uint64_t signal) {
  const struct sl_views *v = ctx;
  struct sl_tables tables;
  return signal == renderer.arena.pending &&
         sl_decode(decoded, &renderer, &expected.layout, words, count, expected.work.passes) &&
         sl_arena_tables(&renderer.arena, &tables, &expected, *v) &&
         !memcmp(renderer.uniform + SL_TABLES, &tables, sizeof tables) &&
         !memcmp(renderer.uniform, expected.work.cb, sizeof expected.work.cb);
}

static int rotate(uint64_t capacity, size_t size) {
  uint64_t offset = expected.layout.storage[SL_WEIGHT].off;
  uint64_t base = (2ull << 32) - FT.total - offset;
  if (!sl_native_init(&renderer, &FT, base, capacity, mapped, size)) return 0;
  for (unsigned i = 0; i < SL_COUNT_OF(sl_reloc); ++i) {
    uint32_t word;
    memcpy(&word, mapped + offset + 4*sl_reloc[i], 4);
    if ((word & 65535) != 1) return 0;
  }
  for (unsigned i = 0; i < 1200; ++i) {
    uint64_t done = i * 2;
    struct sl_frame f = {i+1, 1+i/400, 1920, 1080, 2560, 1440, 0, 0, (i/20)%2 ? 0.35f : 0, i%60 == 2};
    if (!sl_prepare(&renderer.history, &f, &expected.work) ||
        expected.work.cb[18] != (unsigned)(i%400 == 0 || f.cut)) return 0;
    struct sl_views v = sl_fixture(&expected);
    v.game[SL_OUTPUT].words[0] += (i/3 % 3) * 0x20000;
    if ((i && sl_native_submit(&renderer, &f, &v, done-1, done+1, unexpected, NULL)) ||
        !sl_native_submit(&renderer, &f, &v, done, done+1, inspect, &v) ||
        sl_native_submit(&renderer, &f, &v, done+1, done+2, unexpected, NULL) ||
        !sl_acquire(&renderer.arena, SL_FRAMEGEN, done+1, done+2) ||
        !sl_release(&renderer.arena, SL_FRAMEGEN)) return 0;
  }
  fprintf(stderr, "1200 native submissions with rotating targets and simulated FG fences passed\n");
  return 1;
}

/* Capture the actual command trailer. Only completion() advances the
 * simulated coherent label. Submission itself must not make output ready. */
static uint32_t ticket[8];
static int issue(void *ctx, const uint32_t *words, uint32_t count, uint64_t signal) {
  if (count < 8 || signal != renderer.arena.pending) return 0;
  memcpy(ticket, words + count-8, sizeof ticket);
  uint64_t label = renderer.arena.persistent + expected.layout.storage[SL_CB0].off + SL_DONE;
  if (ticket[0] != 0xc0064900u || ticket[2] != 0x20000000u ||
      ((uint64_t)ticket[4] << 32 | ticket[3]) != label || ticket[5] != (uint32_t)signal) return 0;
  if (!(signal & 1)) return count == 8;
  struct sl_views v = *(const struct sl_views *)ctx;
  v.own_output = 1;
  if (!inspect(&v, words, count-8, signal)) return 0;
  const struct sl_tables *t = &renderer.cache.tables;
  return !memcmp(t->words[13]+56, renderer.scene.words, 32) &&
         !memcmp(t->words[13]+32, renderer.scene.words, 32);
}

static void completion(void) {
  __atomic_store_n((uint32_t *)(renderer.uniform + SL_DONE), ticket[5], __ATOMIC_RELEASE);
}

static int scenes(uint64_t capacity, size_t size) {
  if (!sl_scene_init(&renderer, &FT, (1ull<<32)-FT.total, capacity, mapped, size)) return 0;
  /* Cross a 32-bit ticket rollover and exercise both list lengths. */
  renderer.arena.last_signal = UINT32_MAX-1;
  ticket[5] = UINT32_MAX-1;
  completion();
  for (unsigned i = 1; i <= 1200; ++i) {
    struct sl_frame f = {i, 42, 1920, 1080, 2560, 1440, 0, 0, i%4 < 2 ? 0 : .35f, i%31 == 0};
    if (!sl_prepare(&renderer.history, &f, &expected.work)) return 0;
    struct sl_views v = sl_fixture(&expected);
    memset(&v.game[SL_OUTPUT], 0, sizeof v.game[SL_OUTPUT]);
    v.target_ready = 0;
    if (!sl_scene_idle(&renderer) || !sl_scene_submit(&renderer, &f, v.game, issue, &v) ||
        sl_scene_idle(&renderer) || sl_scene_output(&renderer, i, 42) ||
        sl_scene_retire(&renderer, i, 42, unexpected, NULL)) return 0;
    completion();
    const struct sl_image_view *im = sl_scene_output(&renderer, i, 42);
    if (!im || im->bytes != 20*23*65536 || sl_image_address(im->words) !=
        renderer.arena.persistent + expected.layout.storage[SL_REPROJECT].off ||
        sl_scene_output(&renderer, i-1, 42) || sl_scene_output(&renderer, i, 43) ||
        sl_scene_submit(&renderer, &f, v.game, unexpected, NULL)) return 0;
    unsigned rejected = 0;
    if (sl_scene_retire(&renderer, i, 42, reject, &rejected) || rejected != 1 ||
        !sl_scene_output(&renderer, i, 42) || !sl_scene_retire(&renderer, i, 42, issue, &v) ||
        sl_scene_idle(&renderer) || sl_scene_output(&renderer, i, 42) ||
        sl_scene_submit(&renderer, &f, v.game, unexpected, NULL)) return 0;
    completion();
    if (!sl_scene_idle(&renderer) || sl_scene_output(&renderer, i, 42)) return 0;
  }
  fprintf(stderr, "1200 owned scenes with simulated GPU release, retirement and rollover passed\n");
  return 1;
}
#endif

int main(void) {
  if (!sl_validate()) return 1;
#ifdef SL_SHARED_TEST
  /* Put persistent data exactly at 4 GiB so the scratch descriptor uses
   * a different high word and the model descriptor retains the same base. */
  uint64_t base = (1ull << 32) - FT.total;
  uint64_t capacity = FSR_POOL_CUT - (32ull << 20);
  expected = (struct sl_batch){.passes=sl_pass, .weights=sl_weight};
  if (!sl_plan(&expected.layout, capacity - FT.total, SL_FG_BYTES)) return 1;
  size_t size = expected.layout.size;
  mapped = malloc(size + 1);
  if (!mapped) return 1;
  mapped[0] = mapped[size] = 123;
  if (sl_native_init(&renderer, &FT, base, FT.total, mapped, size) ||
      sl_native_init(&renderer, &FT, base, capacity, mapped, size-1) || mapped[0] != 123 ||
      !sl_native_init(&renderer, &FT, base, capacity, mapped, size) || mapped[size] != 123) return 1;
  struct sl_arena *a = &renderer.arena;
  uint64_t cb = a->persistent + expected.layout.storage[SL_CB0].off;
  for (unsigned i = 0; i < SL_COUNT_OF(sl_reloc); ++i) {
    uint32_t word;
    memcpy(&word, mapped + expected.layout.storage[SL_WEIGHT].off + 4*sl_reloc[i], 4);
    if ((word & 65535) != (cb >> 32)) return 1;
  }
  fprintf(stderr, "LPZ native lists %u/%u words, %u transient bytes within %u, %llu persistent bytes available\n",
          renderer.program.variant[0].count, renderer.program.variant[1].count, SL_SCRATCH_BYTES,
          SL_FG_BYTES, (unsigned long long)a->capacity);
#else
  struct sl_history history = {0};
#endif
  for (unsigned i = 0; i < 3; ++i) {
    int moving = i == 1;
    struct sl_frame frame = {i + 1, 1, 1920, 1080, 2560, 1440,
                             moving ? 0.25f : 0, moving ? -0.25f : 0, moving ? 0.35f : 0, i == 2};
#ifdef SL_SHARED_TEST
    unsigned done = 2*i;
    if (!sl_prepare(&renderer.history, &frame, &expected.work)) return 1;
    struct sl_views v = sl_fixture(&expected);
    if (!i) {
      unsigned rejected = 0;
      struct sl_views bad = v;
      bad.game[SL_COLOR].words[0] = (uint32_t)(base >> 8);
      if (sl_native_submit(&renderer, &frame, &bad, done, done+1, unexpected, NULL) ||
          sl_native_submit(&renderer, &frame, &v, done, done+1, reject, &rejected) || rejected != 1 ||
          !sl_arena_idle(a, done) || renderer.history.valid) return 1;
    }
    if (!sl_native_submit(&renderer, &frame, &v, done, done+1, replay, stdout) ||
        sl_cancel(a, SL_UPSCALE) || sl_acquire(a, SL_FRAMEGEN, done, done+2) ||
        !sl_acquire(a, SL_FRAMEGEN, done+1, done+2) ||
        !sl_release(a, SL_FRAMEGEN) || sl_arena_idle(a, done+1) ||
        sl_acquire(a, SL_UPSCALE, done+1, done+3)) return 1;
#else
    if (!sl_render_split(&history, &frame, 74ull << 20, SL_SCRATCH_BYTES, emit, stdout)) return 1;
#endif
  }
#ifdef SL_SHARED_TEST
  if (mapped[size] != 123 || !rotate(capacity, size) || !scenes(capacity, size) || mapped[size] != 123) return 1;
  free(mapped);
#endif
  return fflush(stdout) == 0 ? 0 : 1;
}

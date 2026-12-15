/* SPDX-License-Identifier: GPL-3.0-or-later
 * Renderer-side ownership for the verified 1080p FG workspace. The queue
 * owner serializes these calls, including any DRS or teardown request.
 * A completion value means the GPU has finished and made writes visible.
 * CPU submission counters and elapsed time are NOT completion values. */
#pragma once
#include "soliz_tables.h"
#include "soliz_fg_layout.h"

struct sl_arena {
  uint64_t persistent, scratch, capacity;
  uint64_t last_signal, pending;
  unsigned recording;
};

/* base starts at the FG sequence, excluding the third display buffer.
 * capacity must be the actual contiguous allocation, not pool headroom. */
static inline int sl_arena_init(struct sl_arena *a, const struct lp_pipe *fg,
                                uint64_t base, uint64_t capacity) {
  struct sl_graph layout;
  if (!a || !fg || !fg->images || fg->nimages < SL_FG_FIRST + 6 ||
      !base || (base & 65535) || base >= (1ull << 48) || capacity > (1ull << 48) - base ||
      fg->total > capacity || (fg->total & 65535) || fg->off_images > fg->total ||
      SL_FG_OFF + SL_FG_BYTES > fg->total - fg->off_images ||
      SL_FG_BYTES < SL_SCRATCH_BYTES ||
      !sl_plan(&layout, capacity - fg->total, SL_FG_BYTES)) return 0;
  for (unsigned i = 0; i < 6; ++i) {
    const struct lp_image *im = fg->images + SL_FG_FIRST + i;
    if (im->w != 1920 || im->h != 1080 || im->sw != 27 ||
        im->fmt != (i == 0 ? 22u : i == 1 ? 29u : 20u) ||
        im->size != SL_FG_BYTES / 6 || im->off != SL_FG_OFF + i * im->size) return 0;
  }
  *a = (struct sl_arena){base + fg->total, base + fg->off_images + SL_FG_OFF,
                         capacity - fg->total, 0, 0, 0};
  return 1;
}

enum sl_owner { SL_IDLE, SL_UPSCALE, SL_FRAMEGEN };
static inline int sl_arena_idle(const struct sl_arena *a, uint64_t complete) {
  return a->persistent && a->recording == SL_IDLE && complete >= a->last_signal;
}
static inline int sl_acquire(struct sl_arena *a, enum sl_owner owner, uint64_t complete, uint64_t signal) {
  if ((owner != SL_UPSCALE && owner != SL_FRAMEGEN) || !sl_arena_idle(a, complete) ||
      signal <= complete) return 0;
  a->recording = owner;
  a->pending = signal;
  return 1;
}
static inline int sl_release(struct sl_arena *a, enum sl_owner owner) {
  if (owner == SL_IDLE || a->recording != (unsigned)owner) return 0;
  a->last_signal = a->pending;
  a->pending = 0;
  a->recording = SL_IDLE; /* still busy until last_signal completes */
  return 1;
}

static inline int sl_arena_tables(const struct sl_arena *a, struct sl_tables *tables,
                                  const struct sl_batch *batch, struct sl_views views) {
  if (a->recording != SL_UPSCALE || !batch || batch->layout.size > a->capacity ||
      batch->layout.transient != SL_SCRATCH_BYTES) return 0;
  views.scratch = a->scratch;
  return sl_tables_build(tables, batch, &views, a->persistent);
}

/* Only for a rejected batch that was never submitted. Do not wait on a
 * signal the GPU will never produce. The preceding fence remains in force. */
static inline int sl_cancel(struct sl_arena *a, enum sl_owner owner) {
  if (owner == SL_IDLE || a->recording != (unsigned)owner) return 0;
  a->pending = 0;
  a->recording = SL_IDLE;
  return 1;
}

/* Nonblocking handoff. submit must either enqueue the whole batch with
 * signal or return zero without touching the queue or game target. */
static inline int sl_try_frame(struct sl_arena *a, struct sl_history *history,
                               const struct sl_frame *frame, uint64_t complete,
                               uint64_t signal, sl_submit submit, void *ctx) {
  if (!sl_acquire(a, SL_UPSCALE, complete, signal)) return 0;
  if (!sl_render_split(history, frame, a->capacity, SL_FG_BYTES, submit, ctx)) {
    sl_cancel(a, SL_UPSCALE);
    return 0;
  }
  return sl_release(a, SL_UPSCALE);
}

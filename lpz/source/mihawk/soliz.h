/* SPDX-License-Identifier: GPL-3.0-or-later
 * LPZ's SOLIZ Lite render graph. Each invocation belongs to one real
 * pre-tonemap frame. Interpolated frames must never advance its history. */
#pragma once
#include <stdint.h>
#include <string.h>
#include "../lsfg/lsfg_types.h"

enum sl_resource {
  SL_COLOR, SL_VELOCITY, SL_DEPTH, SL_OUTPUT, SL_HISTORY, SL_RECURRENT,
  SL_REPROJECT, SL_EXPOSURE, SL_SCRATCH, SL_CB0, SL_WEIGHT, SL_SAMPLER, SL_COUNT
};
struct sl_span { uint32_t off, size; };
#include "soliz_graph.h"
#define SL_COUNT_OF(a) (sizeof(a) / sizeof((a)[0]))
_Static_assert(SL_COUNT_OF(sl_pass) == 15 && SL_COUNT_OF(sl_weight) == 15, "Lite graph");
_Static_assert(sizeof sl_constants == 112, "SOLIZ uniform layout");

struct sl_graph {
  struct sl_span storage[SL_COUNT];
  uint32_t size, transient;
};
struct sl_history { uint64_t frame, surface; int valid; };
struct sl_frame {
  uint64_t frame, surface;
  uint32_t iw, ih, ow, oh;
  float jitter_x, jitter_y, sharpness;
  int cut;
};
struct sl_work {
  uint32_t cb[28];
  uint32_t passes;
  struct sl_history next;
};

/* 128x64 blocks for RGBA16F and 128x128 for RGBA8 on the LPZ tiled path.
 * No aliasing with FG. The game owns the colour, velocity, depth and output.
 * Table and constants live separately from persistent history. */
/* Scratch is written afresh per invocation. A renderer with a separate
 * transient arena can supply it for the duration of all 15 dispatches. */
static inline int sl_plan(struct sl_graph *g, uint64_t available, uint64_t transient) {
  memset(g, 0, sizeof *g);
  uint32_t at = 0;
  const uint32_t sizes[SL_COUNT] = {
    [SL_HISTORY] = 20 * 23 * 65536, [SL_RECURRENT] = 20 * 12 * 65536,
    [SL_REPROJECT] = 20 * 23 * 65536, [SL_EXPOSURE] = 65536,
    [SL_SCRATCH] = SL_SCRATCH_BYTES, [SL_CB0] = 65536,
    [SL_WEIGHT] = sizeof sl_asset
  };
  for (unsigned i = SL_HISTORY; i <= SL_WEIGHT; ++i) {
    if (i == SL_SCRATCH && transient >= sizes[i]) {
      g->transient = sizes[i];
      g->storage[i] = (struct sl_span){0, sizes[i]};
      continue;
    }
    g->storage[i] = (struct sl_span){at, sizes[i]};
    at += (sizes[i] + 65535u) & ~65535u;
  }
  g->size = at;
  return at <= available;
}

static inline int sl_layout(struct sl_graph *g, uint64_t available) {
  return sl_plan(g, available, 0);
}

/* Return zero to leave the game's result untouched. Commit next only when
 * every pass was recorded. A missed frame forces a cold start on resumption. */
static inline int sl_prepare(const struct sl_history *history, const struct sl_frame *f, struct sl_work *w) {
  memset(w, 0, sizeof *w);
  if (!f->surface || f->iw != 1920 || f->ih != 1080 || f->ow != 2560 || f->oh != 1440 ||
      !(f->jitter_x >= -1 && f->jitter_x <= 1 && f->jitter_y >= -1 && f->jitter_y <= 1 &&
        f->sharpness >= 0 && f->sharpness <= 1) ||
      (history->valid && history->surface == f->surface && history->frame == f->frame)) return 0;
  memcpy(w->cb, sl_constants, sizeof w->cb);
  float jitter[] = {f->jitter_x == 0 ? 0 : -f->jitter_x, f->jitter_y == 0 ? 0 : -f->jitter_y};
  memcpy(w->cb + 6, jitter, sizeof jitter);
  w->cb[18] = !history->valid || f->cut || history->surface != f->surface || history->frame + 1 != f->frame;
  memcpy(w->cb + 24, &f->sharpness, sizeof(float));
  w->passes = f->sharpness > 0 ? 15 : 14;
  w->next = (struct sl_history){f->frame, f->surface, 1};
  return 1;
}

static inline uint32_t sl_hash(uint32_t hash, const volatile unsigned char *p, size_t n) {
  while (n--) hash = (hash ^ *p++) * 16777619u;
  return hash;
}

static inline int sl_validate(void) {
  uint32_t hash = sl_hash(2166136261u, sl_asset, sizeof sl_asset);
  if (sl_hash(hash, sl_constants, sizeof sl_constants) != SL_CHECKSUM) return 0;
  if (SL_OWNED_KERNEL >= SL_COUNT_OF(sl_kernel)) return 0;
#ifdef FSR_SOLIZ_SHARED
  if (SL_HISTORY_KERNEL >= SL_COUNT_OF(sl_kernel) || SL_HISTORY_KERNEL == sl_pass[13].k ||
      SL_GUARD_KERNEL >= SL_COUNT_OF(sl_kernel) || SL_GUARD_KERNEL == sl_pass[14].k) return 0;
#endif
  for (unsigned i = 0; i < SL_COUNT_OF(sl_kernel); ++i) {
    const struct lp_kernel *k = sl_kernel + i;
    if ((k->off & 255) || k->off >= sizeof sl_asset || !k->lx || !k->ly ||
        k->lz != 1 || k->scratch || k->npush) return 0;
  }
  for (unsigned i = 0; i < SL_COUNT_OF(sl_pass); ++i) {
    const struct lp_pass *p = sl_pass + i;
    if (p->k >= SL_COUNT_OF(sl_kernel) || !p->gx || !p->gy || !p->nbind || p->nbind > 16) return 0;
    unsigned weights = 0;
    for (unsigned j = 0; j < p->nbind; ++j) {
      if ((unsigned)p->ref[j] >= SL_COUNT) return 0;
      weights += p->ref[j] == SL_WEIGHT;
    }
    const struct sl_span s = sl_weight[i];
    if (weights != (unsigned)(i >= 2 && i <= 13) || !!s.size != weights ||
        (s.off & 255) || s.off > sizeof sl_asset || s.size > sizeof sl_asset - s.off) return 0;
  }
  for (unsigned i = 0; i < SL_COUNT_OF(sl_reloc); ++i) {
    uint32_t word;
    if (sl_reloc[i] >= sizeof sl_asset / 4) return 0;
    memcpy(&word, sl_asset + 4 * sl_reloc[i], 4);
    if ((word & 0xff80ffffu) != 0xb0008000u) return 0;
  }
  return 1;
}

/* The recorder owns the GPU queue. A submission is atomic: a failed batch
 * must leave the game's original RGBA target intact. Exposure updates the
 * same constants consumed by pre/head/RCAS. Dispatches are ordered, with a
 * shader write -> read dependency before the next dispatch. */
struct sl_batch {
  const struct lp_kernel *kernels;
  const struct lp_pass *passes;
  const struct sl_span *weights;
  const unsigned char *asset;
  const uint32_t *relocations;
  uint32_t nreloc;
  struct sl_graph layout;
  struct sl_work work;
};
typedef int (*sl_submit)(void *, const struct sl_batch *);

static inline int sl_render_split(struct sl_history *history, const struct sl_frame *frame,
                            uint64_t available, uint64_t transient, sl_submit submit, void *ctx) {
  struct sl_batch batch = {
    .kernels = sl_kernel, .passes = sl_pass, .weights = sl_weight, .asset = sl_asset,
    .relocations = sl_reloc, .nreloc = SL_COUNT_OF(sl_reloc)
  };
  if (!submit || !sl_plan(&batch.layout, available, transient) || !sl_prepare(history, frame, &batch.work))
    return 0;
  if (!submit(ctx, &batch)) {
    history->valid = 0;
    return 0;
  }
  *history = batch.work.next;
  return 1;
}

static inline int sl_render(struct sl_history *history, const struct sl_frame *frame,
                            uint64_t available, sl_submit submit, void *ctx) {
  return sl_render_split(history, frame, available, 0, submit, ctx);
}

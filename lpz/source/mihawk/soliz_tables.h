/* SPDX-License-Identifier: GPL-3.0-or-later
 * Native LPZ bindings for the SOLIZ recorder. The renderer supplies validated
 * texture views and either a target with its original alpha or the owned head.
 * Never infer an output image from the last frame's input handles. */
#pragma once
#include "soliz_views.h"

#define SL_TABLE_BYTES 512u
struct sl_tables {
  uint32_t words[15][SL_TABLE_BYTES / 4];
};

/* Each descriptor set follows the same two alignment classes as lp_build_table.
 * The exposure pass writes the very buffer read as a uniform by the next pass. */
static inline int sl_tables_build(struct sl_tables *tables, const struct sl_batch *b,
                                  const struct sl_views *views, uint64_t base) {
  if (!views || !tables || !b || !base || (base & 65535) ||
      base > (1ull << 48) - b->layout.size ||
      !b->work.next.valid || b->work.passes < 14 || b->work.passes > 15) return 0;
  if (b->layout.transient && (!views->scratch || (views->scratch & 255) ||
      views->scratch > (1ull << 48) - b->layout.transient ||
      (views->scratch < base + b->layout.size && base < views->scratch + b->layout.transient))) return 0;
  if (!sl_views_valid(views, b, base)) return 0;
  memset(tables, 0, sizeof *tables);
  for (unsigned index = 0; index < b->work.passes; ++index) {
    const struct lp_pass *p = b->passes + index;
    if (!p->nbind || p->nbind > 16) return 0;
    char last = p->type[p->nbind-1];
    unsigned at = 0;
    for (int group = 0; group < 2; ++group) {
      int images = (last == 'T' || last == 'I') == group;
      for (unsigned i = 0; i < p->nbind; ++i) {
        char type = p->type[i];
        unsigned id = p->ref[i];
        if ((type == 'T' || type == 'I') != images) continue;
        if (images) at = (at + 31) & ~31u;
        unsigned bytes = type == 'T' ? 64 : images ? 32 : 16;
        if (at + bytes > SL_TABLE_BYTES) return 0;
        uint32_t *d = tables->words[index] + at / 4;
        if (images) {
          if (id == SL_OUTPUT && views->own_output) id = SL_REPROJECT;
          if (id > SL_EXPOSURE) return 0;
          if (id <= SL_OUTPUT) memcpy(d, views->game[id].words, 32);
          else sl_owned_view(d, base + b->layout.storage[id].off, id);
        } else if (type == 'P' && id == SL_SAMPLER) {
          d[0] = 0x92u; d[1] = 0x00fff000u; d[2] = 0x09500000u;
        } else if ((type == 'B' || type == 'U') && id >= SL_SCRATCH && id <= SL_WEIGHT) {
          struct sl_span span = b->layout.storage[id];
          if (id == SL_WEIGHT) {
            span.off += b->weights[index].off;
            span.size = b->weights[index].size;
          } else if (id == SL_CB0) span.size = sizeof b->work.cb;
          int external = id == SL_SCRATCH && b->layout.transient;
          uint32_t limit = external ? b->layout.transient : b->layout.size;
          if (!span.size || span.off > limit || span.size > limit - span.off) return 0;
          uint64_t address = (external ? views->scratch : base) + span.off;
          d[0] = (uint32_t)address; d[1] = address >> 32;
          d[2] = span.size; d[3] = 0x31016facu;
        } else return 0;
        at += bytes;
      }
    }
  }
  return 1;
}

/* One CPU cache per recorder. Frame constants are submitted separately.
 * Revalidate ownership every frame, even when the descriptor bytes match. */
struct sl_table_cache {
  struct sl_tables tables;
  uint64_t base, scratch;
  uint32_t passes, dirty;
  int own_output;
  uint32_t game[SL_OUTPUT + 1][8];
};

static inline const struct sl_tables *sl_tables_cached(struct sl_table_cache *c,
    const struct sl_batch *b, const struct sl_views *v, uint64_t base) {
  if (!c || !b || !v || !base || !b->work.next.valid) return NULL;
  /* Only the immutable generated graph has a stable layout for a given
   * scratch mode. The same cache works with RCAS enabled or skipped. */
  if (b->passes != sl_pass || b->weights != sl_weight ||
      b->layout.transient != SL_SCRATCH_BYTES) return NULL;
  if (c->own_output == v->own_output && c->base == base && c->scratch == v->scratch && c->passes == b->work.passes) {
    unsigned i = 0;
    for (; i <= SL_OUTPUT; ++i)
      if (memcmp(c->game[i], v->game[i].words, sizeof c->game[i])) break;
    if (i > SL_OUTPUT) return sl_views_valid(v, b, base) ? &c->tables : NULL;
  }
  c->base = 0;
  if (!sl_tables_build(&c->tables, b, v, base)) return NULL;
  for (unsigned i = 0; i <= SL_OUTPUT; ++i)
    memcpy(c->game[i], v->game[i].words, sizeof c->game[i]);
  c->scratch = v->scratch;
  c->passes = b->work.passes;
  c->own_output = v->own_output;
  c->base = base;
  c->dirty = 1;
  return &c->tables;
}

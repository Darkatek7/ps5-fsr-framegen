/* SPDX-License-Identifier: GPL-3.0-or-later
 * Native LPZ compute renderer for a host that owns the images and queue.
 * All addresses refer to that host's allocations. Serialize CPU access to
 * each instance and wait for its last queue signal before freeing resources. */
#pragma once
#include "lp_dispatch.h"
#include "soliz_arena.h"

/* Reuse the unused tail of the 64 KiB uniform allocation. Keep the GPU
 * marker and descriptors out of cache lines written by exposure. */
enum { SL_MARK = 128, SL_DONE = 192, SL_TABLES = 256, SL_LIST_WORDS = 640 };
_Static_assert(sizeof sl_constants <= SL_MARK && SL_MARK + 4 <= SL_DONE && SL_DONE + 4 <= SL_TABLES &&
               SL_TABLES + sizeof(struct sl_tables) <= 65536, "uniform page");
struct sl_list { uint32_t words[SL_LIST_WORDS], count; };
#ifdef FSR_SOLIZ_SYNTH
/* FSR_SOLIZ_SYNTH=1 (a test of the console's execution): a generated panning sky replaces the game's colour, velocity and
 * depth (tools/fsr/soliz_synth.comp, the PC harness's scene). Its kernel runs as one more dispatch before exposure. All of
 * it lies outside the plan, so that sl_views_valid's overlap checks hold unchanged: the span starts 64 KiB behind the
 * plan (after the injector's second uniform page) and holds the code, then the three images at the game's own sizes and
 * tilings (64 KiB blocks: RGBA16F 15 x 17, RG16F / R32F 15 x 9). The pass's table sits in each uniform page at
 * SL_SYNTH_TABLE, between the 15 tables and the injector's list copy; its uniform covers 128 bytes: the model's 112, then
 * the frame (the copy hook's n, written per call) and the pan (written by the injector). */
#include "soliz_synth.h"
#define SL_SYNTH_TABLE    0x1f00u
#define SL_SYNTH_WORD_T   112u
#define SL_SYNTH_WORD_PAN 116u
#define SL_SYNTH_CB_BYTES 128u
#define SL_SYNTH_SPAN_OFF(g)  ((uint64_t)(g).size + 0x10000u)   /* from the persistent base */
#define SL_SYNTH_CODE   0u
#define SL_SYNTH_COLOR  0x10000u
#define SL_SYNTH_VEL    (SL_SYNTH_COLOR + 0xff0000u)
#define SL_SYNTH_DEPTH  (SL_SYNTH_VEL + 0x870000u)
#define SL_SYNTH_BYTES  (SL_SYNTH_DEPTH + 0x870000u)
_Static_assert(SL_SYNTH_CODE_BYTES <= SL_SYNTH_COLOR && (unsigned)SL_TABLES + 15 * SL_TABLE_BYTES <= SL_SYNTH_TABLE &&
               SL_SYNTH_TABLE + 128 <= 0x2000 && sizeof sl_constants == SL_SYNTH_WORD_T &&
               SL_SYNTH_WORD_PAN + 4 <= SL_SYNTH_CB_BYTES && SL_SYNTH_CB_BYTES <= (unsigned)SL_MARK, "synth layout");
#endif
struct sl_program { struct sl_list variant[2]; };

static inline int sl_compile(struct sl_program *program, const struct sl_arena *a, int own_output) {
  struct sl_graph g;
  if (!program || !a || !a->persistent || (a->persistent & 65535) ||
      !sl_plan(&g, a->capacity, SL_FG_BYTES) || a->persistent > (1ull << 48) - g.size ||
      !sl_validate()) return 0;
  uint64_t cb = a->persistent + g.storage[SL_CB0].off;
  uint64_t code = a->persistent + g.storage[SL_WEIGHT].off;
  for (unsigned rcas = 0; rcas <= 1; ++rcas) {
    struct sl_list *list = program->variant + rcas;
    uint32_t *at = barrier(list->words, cb + SL_MARK, 0x1000);
    at = lp_compute_setup(lp_invalidate_compute(at));
    /* Start 15+8+25, each dispatch 23+2+8, end 15. No spill or push. */
    _Static_assert(48 + 15 * 33 + 15 + 8 <= SL_LIST_WORDS, "SOLIZ stream too large");
#ifdef FSR_SOLIZ_SYNTH
    _Static_assert(48 + 16 * 33 + 15 + 8 <= SL_LIST_WORDS, "SOLIZ stream too large");
    if (sl_synth_kernel.npush || sl_synth_kernel.scratch) return 0;
    at = lp_dispatch(at, &sl_synth_pass, &sl_synth_kernel, a->persistent + SL_SYNTH_SPAN_OFF(g) + SL_SYNTH_CODE,
                     cb + SL_SYNTH_TABLE, 0, NULL, 0, NULL);
    *at++ = 0xc0004600u;
    *at++ = 0x407u;
    at = lp_invalidate_compute(at);
#endif
    for (unsigned i = 0; i < 14 + rcas; ++i) {
      const struct lp_pass *p = sl_pass + i;
      const struct lp_kernel *k = sl_kernel + (own_output && i == 13 ? SL_OWNED_KERNEL : p->k);
#ifdef FSR_SOLIZ_SHARED
      if (!own_output && rcas && i == 13) k = sl_kernel + SL_HISTORY_KERNEL;
      if (!own_output && i == 14) k = sl_kernel + SL_GUARD_KERNEL;
#endif
      if (k->npush || k->scratch) return 0;
#ifdef FSR_SOLIZ_CU
      /* CU mode: a workgroup's waves share one CU and its L0 cache (RADV sets WGP_MODE, bit 29). */
      struct lp_kernel cu = *k;
      cu.rsrc1 &= ~(1u << 29);
      k = &cu;
#endif
      at = lp_dispatch(at, p, k, code + k->off, cb + SL_TABLES + i * SL_TABLE_BYTES,
                       0, NULL, 0, NULL);
      *at++ = 0xc0004600u;
      *at++ = 0x407u;
      if (i + 1 == 14 + rcas) at = barrier(at, cb + SL_MARK, 0x1001);
      at = lp_invalidate_compute(at);
    }
    list->count = (uint32_t)(at - list->words);
  }
  return 1;
}

/* The host copies the complete list into its compute queue and signals
 * only after GPU completion. Zero means no commands were accepted. The
 * internal marker is for shader ordering and is never a completion fence. */
typedef int (*sl_enqueue)(void *, const uint32_t *, uint32_t, uint64_t);
struct sl_native {
  struct sl_arena arena;
  struct sl_history history;
  struct sl_program program;
  struct sl_table_cache cache;
  uint64_t base;
  unsigned char *uniform;
  int own_output;
  uint64_t completion_va;
  struct sl_image_view scene;
};

/* The LPZ build emits both public renderer entry points once. Standalone
 * host tests can also compile the entire renderer in a single translation unit. */
#ifdef SL_NATIVE_IMPLEMENTATION
#define SL_NATIVE_API
#else
#define SL_NATIVE_API static inline
#endif

/* mapping covers the persistent suffix starting at base + fg->total.
 * The queue owner supplies coherent CPU/GPU memory, or flushes host writes
 * before enqueue. No access to FG images is needed during initialization. */
static inline int sl_init_mode(struct sl_native *n, const struct lp_pipe *fg,
    uint64_t base, uint64_t capacity, void *mapping, size_t mapped_bytes, int own_output) {
  struct sl_arena a;
  struct sl_graph g;
  if (!n || !mapping || (own_output && ((uintptr_t)mapping & 3)) || !sl_arena_init(&a, fg, base, capacity) ||
      !sl_plan(&g, a.capacity, SL_FG_BYTES) || mapped_bytes < g.size) return 0;
  memset(n, 0, sizeof *n);
  if (!sl_compile(&n->program, &a, own_output)) return 0;
  unsigned char *memory = mapping;
  unsigned char *asset = memory + g.storage[SL_WEIGHT].off;
  memset(memory, 0, g.storage[SL_WEIGHT].off);
  memcpy(asset, sl_asset, sizeof sl_asset);
  /* The shader loads the descriptor address low word from USER_DATA_2.
   * All tables are on one aligned page. Its high word may differ from
   * both the allocation base and the code address. */
  uint32_t hi = (uint32_t)((a.persistent + g.storage[SL_CB0].off) >> 32);
  for (unsigned i = 0; i < SL_COUNT_OF(sl_reloc); ++i) {
    unsigned char *location = asset + 4 * sl_reloc[i];
    uint32_t word;
    memcpy(&word, location, sizeof word);
    word = (word & 0xffff0000u) | hi;
    memcpy(location, &word, sizeof word);
  }
  n->own_output = own_output;
  if (own_output) {
    n->completion_va = a.persistent + g.storage[SL_CB0].off + SL_DONE;
    n->scene.bytes = g.storage[SL_REPROJECT].size;
    sl_owned_view(n->scene.words, a.persistent + g.storage[SL_REPROJECT].off, SL_REPROJECT);
  }
  n->arena = a;
  n->base = base;
  n->uniform = memory + g.storage[SL_CB0].off;
  return 1;
}

SL_NATIVE_API int sl_native_init(struct sl_native *n, const struct lp_pipe *fg,
    uint64_t base, uint64_t capacity, void *mapping, size_t mapped_bytes) {
  return sl_init_mode(n, fg, base, capacity, mapping, mapped_bytes, 0);
}

struct sl_record {
  struct sl_native *native;
  const struct sl_views *views;
  sl_enqueue enqueue;
  void *context;
};

static inline int sl_record_native(void *arg, const struct sl_batch *b) {
  struct sl_record *rec = arg;
  struct sl_native *n = rec->native;
  struct sl_views v = *rec->views;
  v.scratch = n->arena.scratch;
  v.own_output = n->own_output;
  /* Disallow aliases with the entire FG sequence, including non-scratch
   * resources. sl_views_valid also checks sizes, wrap and image aliases. */
  for (unsigned i = 0; i <= SL_OUTPUT; ++i) {
    uint64_t addr = sl_image_address(v.game[i].words);
    if (addr < n->arena.persistent && (addr >= n->base || v.game[i].bytes > n->base - addr))
      return 0;
  }
  const struct sl_tables *tables = sl_tables_cached(&n->cache, b, &v, n->arena.persistent);
  if (!tables) return 0;
  if (n->cache.dirty) {
    memcpy(n->uniform + SL_TABLES, tables, sizeof *tables);
    n->cache.dirty = 0;
  }
  memcpy(n->uniform, b->work.cb, sizeof b->work.cb);
  struct sl_list *list = n->program.variant + (b->work.passes - 14);
  uint32_t count = list->count;
  if (n->own_output) {
    lp_release(list->words + count, n->completion_va, (uint32_t)n->arena.pending);
    count += 8;
  }
  return rec->enqueue(rec->context, list->words, count, n->arena.pending);
}

SL_NATIVE_API int sl_native_submit(struct sl_native *n, const struct sl_frame *frame,
    const struct sl_views *views, uint64_t complete, uint64_t signal,
    sl_enqueue enqueue, void *context) {
  if (!n || n->own_output || !n->uniform || !frame || !views || !enqueue) return 0;
  struct sl_record record = {n, views, enqueue, context};
  return sl_try_frame(&n->arena, &n->history, frame, complete, signal, sl_record_native, &record);
}

/* Opaque scene mode. The renderer owns the final image. The queue host
 * provides a coherent, CPU-readable persistent mapping and enqueues the
 * supplied packets in order. Never mix this API with external fence values.
 * Odd tickets publish a scene, even tickets retire its readers including FG.
 * One outstanding ticket at a time makes low-word rollover unambiguous. */
SL_NATIVE_API int sl_scene_init(struct sl_native *n, const struct lp_pipe *fg,
    uint64_t base, uint64_t capacity, void *mapping, size_t mapped_bytes) {
  return sl_init_mode(n, fg, base, capacity, mapping, mapped_bytes, 1);
}

static inline int sl_ticket_done(const struct sl_native *n) {
  if (!n || !n->own_output || !n->uniform || n->arena.recording != SL_IDLE) return 0;
  const uint32_t *done = (const uint32_t *)(n->uniform + SL_DONE);
  return __atomic_load_n(done, __ATOMIC_ACQUIRE) == (uint32_t)n->arena.last_signal;
}

SL_NATIVE_API int sl_scene_idle(const struct sl_native *n) {
  return sl_ticket_done(n) && !(n->arena.last_signal & 1);
}

SL_NATIVE_API int sl_scene_submit(struct sl_native *n, const struct sl_frame *frame,
    const struct sl_image_view inputs[SL_OUTPUT], sl_enqueue enqueue, void *context) {
  if (!frame || !inputs || !enqueue || !sl_scene_idle(n)) return 0;
  uint64_t last = n->arena.last_signal;
  if (last > UINT64_MAX - 2) return 0;
  struct sl_views v = {0};
  memcpy(v.game, inputs, SL_OUTPUT * sizeof *inputs);
  struct sl_record record = {n, &v, enqueue, context};
  if (!sl_try_frame(&n->arena, &n->history, frame, last, last+1, sl_record_native, &record))
    return 0;
  n->scene.frame = frame->frame;
  n->scene.surface = frame->surface;
  return 1;
}

/* Return the texture only after the actual end-of-pipe write for this frame.
 * Its contents remain valid until the consumer releases the scene. */
SL_NATIVE_API const struct sl_image_view *sl_scene_output(const struct sl_native *n,
    uint64_t frame, uint64_t surface) {
  if (!sl_ticket_done(n) || !(n->arena.last_signal & 1) ||
      n->scene.frame != frame || n->scene.surface != surface) return NULL;
  return &n->scene;
}

/* Enqueue this release AFTER all consumers, including tone mapping and FG,
 * on the same queue. The callback copies the packet before returning.
 * A rejected release keeps the scene alive for retry. */
SL_NATIVE_API int sl_scene_retire(struct sl_native *n, uint64_t frame, uint64_t surface,
                                sl_enqueue enqueue, void *context) {
  if (!enqueue || !sl_scene_output(n, frame, surface)) return 0;
  uint64_t last = n->arena.last_signal;
  if (!sl_acquire(&n->arena, SL_FRAMEGEN, last, last+1)) return 0;
  uint32_t packet[8];
  lp_release(packet, n->completion_va, (uint32_t)(last+1));
  if (!enqueue(context, packet, 8, last+1)) {
    sl_cancel(&n->arena, SL_FRAMEGEN);
    return 0;
  }
  return sl_release(&n->arena, SL_FRAMEGEN);
}

#undef SL_NATIVE_API

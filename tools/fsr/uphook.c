/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR test build: a pass-through hook on the game's upscaler call, which tells the injector, every frame, which
 * textures the game itself hands its upscaler: motion vectors, depth and the colour before upscaling, and the
 * numbers that go with them (frame time, near, far, field of view, jitter).
 *
 * The call, its place in the upscaler's table and the layout of its input are those found by ps5-mvfg
 * (github.com/Swordpdf/ps5-mvfg, native/m3b3/mvview.inc, GPL-3.0), and this routine does what its mv_apply_hook
 * does: copy, then forward the call unchanged. PPSA38500 01.002.001 only; the injector compares the table's entry
 * with the original before it writes (tools/fsr/upinject.h).
 *
 * The call goes on to the game's routine at its fixed address, not through anything stored in memory: the table's
 * entry is only changed when it held exactly that address, and so nothing that happens to this routine's block
 * (the game writing there, the injector gone) can send the game's render thread anywhere else.
 *
 * The game's code pages are execute-only. Keep constants in instructions: reading a constant table from this
 * blob would fault on the first call that publishes inputs.
 *
 * FSR_HOOK=measure samples the game's command buffer before and after apply. The injector verifies the
 * context and reads the appended words from outside the game.
 *
 * FSR_HOOK=marker publishes like the default and, only while the injector has armed it, calls apply instead of
 * jumping to it and then appends three RELEASE_MEM packets to the command buffer apply has just recorded into
 * (tools/fsr/stream-measure.md, step 2). Unarmed or killed it is the default's pass-through jump.
 *
 * FSR_HOOK=acb publishes like the marker and, only while armed, calls apply and then submits a label-only ACB the
 * injector wrote into LPZ's allocation to an idle compute queue, through the driver's sceAgcDriverSubmitAcb ("Async
 * compute: a label-only ACB" in tools/fsr/stream-measure.md). That call is the one call here not to a fixed address: it
 * goes through the game's own import slot of that function, which the game calls through itself, and only when the slot
 * holds the address the injector checked and wrote into the block. Nothing goes into the game's command buffers.
 *
 * Flat code for the free bytes behind LPZ's own routine (tools/fsr/uphook.ld), built like lpz/source/mihawk/blob.c.
 * It writes its own block (struct fsr_pub). */
#include "uphook.h"

static inline int plausible(uint64_t p) { return p >= 0x10000ull && (p & 7ull) == 0 && p < 0x0000800000000000ull; }

#if !defined(FSR_HOOK_MEASURE) && !defined(FSR_HOOK_MARKER) && !defined(FSR_HOOK_COPY) && !defined(FSR_HOOK_ACB)
static inline uint64_t ld(uint64_t p, uint64_t off) { return plausible(p) ? *(const volatile uint64_t *)(p + off) : 0; }
typedef uint64_t (*fn6_t)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
/* in place of apply(result, upscaler, inputs, ...): it takes no float arguments, so the six integer registers are
 * the whole call (ps5-mvfg), and this file is built without vector registers */
__attribute__((section(".text.entry")))
uint64_t fsr_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  if (p->magic == FSR_PUB_MAGIC && plausible(c)) {
    const volatile uint64_t *q = (const volatile uint64_t *)c;
    p->seq++;                                              /* odd while writing */
    for (int i = 0; i < 22; i++) p->in[i] = q[i];
    for (int t = 0; t < 3; t++) {                          /* motion +0x28, depth +0x08, colour +0x00 */
      uint64_t obj = p->in[t == 0 ? 5 : t == 1 ? 1 : 0];
      uint64_t desc = ld(ld(ld(obj, 8), 0x28), 0x18);      /* the image descriptor, as the game reads it */
      p->desc[t] = desc;
      for (int j = 0; j < 4; j++) { uint64_t w = ld(desc, (uint64_t)j * 8); p->words[t][2 * j] = (uint32_t)w; p->words[t][2 * j + 1] = (uint32_t)(w >> 32); }
    }
    p->arg[0] = a; p->arg[1] = b; p->arg[2] = c; p->arg[3] = d; p->arg[4] = e; p->arg[5] = f;
    p->calls++;
    p->seq++;
  }
  __attribute__((musttail)) return ((fn6_t)FSR_UP_APPLY)(a, b, c, d, e, f);
}
#elif defined(FSR_HOOK_MEASURE)
typedef uint64_t __attribute__((may_alias)) u64a;
struct ret2 { uint64_t a, d; };          /* RAX and RDX */
typedef struct ret2 (*apply_t)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

/* Apply may initialize the TLS slot on entry. Keep each raw value and only follow an address in the
 * injector's current list. A first call can have a usable after snapshot and no before snapshot. */
static __attribute__((noinline)) void snap(struct fsr_side *o, const volatile struct fsr_pub *p) {
  uint64_t tp;
  __asm__ volatile("mov %%fs:0, %0" : "=r"(tp));
  o->ctx = plausible(tp) ? *(const volatile uint64_t *)(tp - FSR_CTX_TLS) : 0;
  o->owner = 0; o->kr = 0; o->flags = 0;
  for (int i = 0; i < 4; i++) o->cb[i] = 0;
  uint64_t ctx = o->ctx, epoch = p->stream_epoch;
  if (!ctx || !epoch) return;
  unsigned i = 0;
  while (i < FSR_CTX_MAX && p->allowed[i] != ctx) i++;
  if (i == FSR_CTX_MAX || p->stream_epoch != epoch) return;
  const volatile uint64_t *c = (const volatile uint64_t *)(ctx + FSR_CTX_CB);
  if (c[4] != FSR_CTX_GROW) return;
  o->owner = c[5];
  if (o->owner != ctx) return;
  for (int i = 0; i < 4; i++) o->cb[i] = c[i];
  o->kr = *(const volatile uint32_t *)(ctx + FSR_CTX_KICKS) | (uint64_t)*(const volatile uint32_t *)(ctx + FSR_CTX_CB + 0x30) << 32;
  o->flags = *(const volatile uint64_t *)(ctx + FSR_CTX_FLAGS);
}

/* in place of apply(result, upscaler, inputs): it takes no float arguments and nothing on the stack (ps5-mvfg; its
 * code reads only RDI, RSI and RDX), and this file is built without vector registers */
__attribute__((section(".text.entry")))
struct ret2 fsr_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  __asm__("" : "+r"(p));
  int on = p->magic == FSR_PUB_MAGIC;
  if (on && plausible(c)) {
    uint64_t seq = p->seq;
    if (!(seq & 1) && __atomic_compare_exchange_n(&p->seq, &seq, seq + 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
      const volatile uint64_t *q = (const volatile uint64_t *)c;
      /* Apply itself copies these 0xb0 bytes. The injector follows the descriptor pointers with copyout. */
      for (int i = 0; i < 22; i++) p->in[i] = q[i];
      p->arg[0] = a; p->arg[1] = b; p->arg[2] = c; p->arg[3] = d; p->arg[4] = e; p->arg[5] = f;
      p->calls++;
      __atomic_store_n(&p->seq, seq + 2, __ATOMIC_RELEASE);
    }
  }
  struct fsr_call k;
  if (on) snap(&k.s[0], p);
  __asm__("" : "+r"(on));                /* one path through the call, not two */
  struct ret2 r = ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
  if (on) {
    snap(&k.s[1], p);
    uint32_t seq = p->seq2;
    if (!(seq & 1) && __atomic_compare_exchange_n(&p->seq2, &seq, seq + 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
      const u64a *kq = (const u64a *)&k; volatile u64a *lq = (volatile u64a *)&p->last;
      for (unsigned i = 0; i < sizeof k / 8; i++) lq[i] = kq[i];
      __atomic_store_n(&p->seq2, seq + 2, __ATOMIC_RELEASE);
    }
  }
  return r;
}
#elif defined(FSR_HOOK_MARKER)
/* FSR_HOOK=marker. The input block is published as by FSR_HOOK=measure (the injector follows the descriptor
 * pointers), and while the injector has armed it the routine calls apply instead of jumping to it, then appends
 * three RELEASE_MEM packets to the command buffer apply has just recorded into (stream-measure.md, step 2). */
#include "../../lpz/source/mihawk/state.h"
struct ret2 { uint64_t a, d; };          /* RAX and RDX */
typedef struct ret2 (*apply_t)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

/* The thread's context, read as apply reads it: unconditionally, on its entry (0x66eaeb9), [fs:0 - 0x28]. */
static inline uint64_t tls_ctx(void) {
  uint64_t tp;
  __asm__ volatile("mov %%fs:0, %0" : "=r"(tp));
  return *(const volatile uint64_t *)(tp - FSR_CTX_TLS);
}

/* RELEASE_MEM as the game writes it in this stream (BOTTOM_OF_PIPE_TS, EOP, no cache actions), to memory: when
 * the work before it is done, the GPU writes the 64-bit value (sel 2 << 29) or its clock (sel 3 << 29) */
static __attribute__((noinline)) volatile uint32_t *rm(volatile uint32_t *w, uint32_t sel, uint64_t addr, uint64_t data) {
  w[0] = 0xc0064900u; w[1] = 0x528u; w[2] = sel; w[3] = (uint32_t)addr; w[4] = (uint32_t)(addr >> 32);
  w[5] = (uint32_t)data; w[6] = (uint32_t)(data >> 32); w[7] = 0;
  return w + 8;
}

/* After apply, on its thread: the context apply has just used, read only now (before the call the slot may not
 * have been set up, and nothing shows that apply dereferences it on every path). ctx0 is the slot's raw value
 * before the call, compared, never followed. Returns why nothing was appended, or FSR_MK_NREASON. Nothing is
 * written into the game's buffer unless every check passed, and `up` moves only once the packets are complete. */
static __attribute__((noinline)) int mark(volatile struct fsr_pub *p, uint64_t ctx0) {
  uint64_t ctx = tls_ctx();
  if (ctx != ctx0 || ctx < 0x10000 || (ctx >> 47) || (ctx & 7)) return FSR_MK_CTX;
  volatile uint64_t *cb = (volatile uint64_t *)(ctx + FSR_CTX_CB);
  uint64_t bottom = cb[0], top = cb[1], up = cb[2], down = cb[3];
  uint32_t flags = *(const volatile uint32_t *)(ctx + FSR_CTX_FLAGS);
  if (cb[4] != FSR_CTX_GROW || cb[5] != ctx || !(flags & 1) ||
      ((bottom | up) & 3) || bottom < 0x10000 || bottom > up || up > down || down > top) return FSR_MK_LIVE;
  if ((down - up) / 4 < FSR_MK_WORDS + FSR_MK_MARGIN + (uint32_t)cb[6]) return FSR_MK_SPACE;
  /* LPZ's allocation is mapped and holds the FSR test sequence the area was computed for, and stays so for at
   * least 8 more flips (its teardown waits that long after req_stop) */
  const volatile struct mh_state *st = (const volatile struct mh_state *)MH_STATE_ADDR;
  uint64_t va = p->mk.va, area = p->mk.area;
  if (st->magic != MH_MAGIC || st->stage != 5 || st->req_stop || st->pipe_kind != FSR_MK_PIPE || !va || st->va != va || (area & 7))
    return FSR_MK_STATE;
  uint32_t armed = p->mk.armed;
  if (!armed || p->mk.kill) return FSR_MK_NREASON;            /* used up or switched off meanwhile */
  if (armed != FSR_MK_RUN && !__atomic_compare_exchange_n(&p->mk.armed, &armed, armed - 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
    return FSR_MK_RACE;
  uint32_t n = __atomic_add_fetch(&p->mk.n, 1, __ATOMIC_RELAXED), hist = st->hist;
  uint64_t tag = FSR_MK_TAG | (uint64_t)(hist & 0xffff) << 32 | n;
  uint64_t slot = area + FSR_MK_GPU + (uint64_t)(n % FSR_MK_SLOTS) * 16;
  volatile uint32_t *w = rm((volatile uint32_t *)up, 0x60000000u, slot, 0);   /* the clock, once apply's work is done */
  w = rm(w, 0x40000000u, slot + 8, tag);                                       /* the tag beside it */
  rm(w, 0x40000000u, area + FSR_MK_LAST, tag);                                 /* and as the newest */
  __atomic_signal_fence(__ATOMIC_SEQ_CST);
  cb[2] = up + 4 * FSR_MK_WORDS;         /* complete: from here on the packets are part of the buffer */
  volatile struct fsr_mk_rec *r = (volatile struct fsr_mk_rec *)(area + FSR_MK_REC + (uint64_t)(n % FSR_MK_SLOTS) * 32);
  r->n = 0; r->hist = hist; r->flips = st->calls; r->ctx = ctx;
  r->at = (uint32_t)((up - bottom) / 4); r->flags = flags;
  __atomic_store_n(&r->n, n, __ATOMIC_RELEASE);
  return FSR_MK_NREASON;
}

/* armed: call apply (nothing on the stack, RAX:RDX returned; FSR_HOOK=measure ran so), then mark */
static __attribute__((noinline)) struct ret2 marked(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  __asm__("" : "+r"(p));
  uint64_t ctx0 = tls_ctx();
  p->mk.ret = (uint64_t)__builtin_return_address(0);   /* reached by a jump from the entry: the game's call site */
  struct ret2 r = ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
  int why = mark(p, ctx0);
  if (why < FSR_MK_NREASON) __atomic_fetch_add(&p->mk.refused[why], 1, __ATOMIC_RELAXED);
  return r;
}

/* in place of apply(result, upscaler, inputs): see the default above; unarmed or killed this is its jump */
__attribute__((section(".text.entry")))
struct ret2 fsr_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  if (p->magic == FSR_PUB_MAGIC) {
    if (plausible(c)) {
      const volatile uint64_t *q = (const volatile uint64_t *)c;
      p->seq++;                                            /* odd while writing */
      for (int i = 0; i < 22; i++) p->in[i] = q[i];
      p->arg[0] = a; p->arg[1] = b; p->arg[2] = c; p->arg[3] = d; p->arg[4] = e; p->arg[5] = f;
      p->calls++;
      p->seq++;
    }
    if (p->mk.armed && !p->mk.kill) __attribute__((musttail)) return marked(a, b, c, d, e, f);
  }
  __attribute__((musttail)) return ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
}
#elif defined(FSR_HOOK_ACB)
/* FSR_HOOK=acb (uphook.h). The input block is published as by FSR_HOOK=marker (the injector follows the descriptor
 * pointers), and while the injector has armed it the routine calls apply instead of jumping to it, then submits the ACB
 * the injector prepared in LPZ's allocation to an idle compute queue through the driver's sceAgcDriverSubmitAcb, at most
 * once an arm. Nothing is written into the game's command buffers; the routine reads no context of the game's. */
#include "../../lpz/source/mihawk/state.h"
struct ret2 { uint64_t a, d; };          /* RAX and RDX */
typedef struct ret2 (*apply_t)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
struct fsr_ac_pkt { uint64_t addr; uint32_t dwords; uint8_t flag, pad[3]; };   /* blob.c's struct agc_submit, as the game fills it */
typedef int (*submit_t)(uint32_t, const struct fsr_ac_pkt *);
static inline uint64_t tsc(void) { uint32_t lo, hi; __asm__ volatile("rdtsc" : "=a"(lo), "=d"(hi)); return (uint64_t)hi << 32 | lo; }

/* The driver may use the vector registers, which the System V ABI leaves to the callee; apply's caller may read a
 * result from XMM0 and XMM1 (nothing shows it does: the earlier variants assumed RAX:RDX only, and never touched them).
 * So both are kept around the call. This file is built without vector registers: the compiler itself never uses them,
 * and these two moves are the only instructions here that touch them. */
static __attribute__((noinline)) int submit(uint64_t fn, uint32_t q, const struct fsr_ac_pkt *k) {
  uint64_t x[4];
  __asm__ volatile("movdqu %%xmm0, (%0)\n\tmovdqu %%xmm1, 16(%0)" :: "r"(x) : "memory");
  int rc = ((submit_t)fn)(q, k);
  __asm__ volatile("movdqu (%0), %%xmm0\n\tmovdqu 16(%0), %%xmm1" :: "r"(x) : "memory");
  return rc;
}

/* After apply, on its thread. The arm is used up first (a compare-and-swap: apply runs on four worker threads in
 * turn), so each arm gives one outcome, a call or one refusal by reason. Returns why nothing was submitted, or
 * FSR_AC_NREASON (submitted, or the arm was gone). */
static __attribute__((noinline)) int acb(volatile struct fsr_pub *p) {
  uint32_t armed = p->ac.armed;
  if (!armed || !__atomic_compare_exchange_n(&p->ac.armed, &armed, armed - 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
    return FSR_AC_NREASON;                                     /* used up by another call, or disarmed meanwhile */
  if (p->magic != FSR_PUB_MAGIC) return FSR_AC_MAGIC;
  if (p->ac.kill) return FSR_AC_KILL;
  uint64_t fn = *(const volatile uint64_t *)FSR_AC_IMPORT;    /* the game's own import of SubmitAcb, as the injector found it */
  if (fn != p->ac.fn || fn < 0x10000 || fn >= 0x800000000000ull) return FSR_AC_FN;
  uint32_t q = p->ac.queue;
  if (!FSR_AC_QOK(q)) return FSR_AC_QUEUE;
  /* LPZ's allocation is mapped and holds the FSR test sequence the ACB was written into, and stays so for at least 8
   * more flips (its teardown waits that long after req_stop) */
  const volatile struct mh_state *st = (const volatile struct mh_state *)MH_STATE_ADDR;
  if (st->magic != MH_MAGIC || st->stage != 5 || st->req_stop || st->pipe_kind != FSR_MK_PIPE) return FSR_AC_STATE;
  uint64_t va = p->ac.va, ib = p->ac.ib, size = st->size;
  if (!va || st->va != va) return FSR_AC_ALLOC;
  uint32_t nw = p->ac.nwords;
  if (!nw || nw > FSR_AC_MAXW || (ib & 0x7f) || ib < va || ib - va >= size || 4ull * nw > size - (ib - va)) return FSR_AC_IB;
  uint32_t n = __atomic_add_fetch(&p->ac.n, 1, __ATOMIC_RELAXED);
  volatile uint32_t *w = (volatile uint32_t *)ib;
  for (unsigned i = 0; i < FSR_AC_NPATCH; i++) { uint32_t at = p->ac.patch[i]; if (at < nw) w[at] = n; }
  __asm__ volatile("sfence" ::: "memory");                     /* as blob.c before the GPU reads list words written here */
  p->ac.n_out = 0; p->ac.rc = -1; p->ac.flips = st->calls; p->ac.tsc0 = tsc();
  __atomic_store_n(&p->ac.n_in, n, __ATOMIC_RELEASE);         /* entered: what follows is the call */
  struct fsr_ac_pkt k = {ib, nw, 0, {0, 0, 0}};
  int rc = submit(fn, q, &k);
  p->ac.tsc1 = tsc(); p->ac.rc = rc;
  __atomic_store_n(&p->ac.n_out, n, __ATOMIC_RELEASE);        /* returned */
  return FSR_AC_NREASON;
}

/* armed: call apply (nothing on the stack, RAX:RDX returned; FSR_HOOK=measure ran so), then acb */
static __attribute__((noinline)) struct ret2 submitted(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  __asm__("" : "+r"(p));
  p->ac.ret = (uint64_t)__builtin_return_address(0);   /* reached by a jump from the entry: the game's call site */
  struct ret2 r = ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
  int why = acb(p);
  if (why < FSR_AC_NREASON) __atomic_fetch_add(&p->ac.refused[why], 1, __ATOMIC_RELAXED);
  return r;
}

/* in place of apply(result, upscaler, inputs): see the default above; unarmed or killed this is its jump */
__attribute__((section(".text.entry")))
struct ret2 fsr_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  if (p->magic == FSR_PUB_MAGIC) {
    if (plausible(c)) {
      const volatile uint64_t *q = (const volatile uint64_t *)c;
      p->seq++;                                            /* odd while writing */
      for (int i = 0; i < 22; i++) p->in[i] = q[i];
      p->arg[0] = a; p->arg[1] = b; p->arg[2] = c; p->arg[3] = d; p->arg[4] = e; p->arg[5] = f;
      p->calls++;
      p->seq++;
    }
    if (p->ac.armed && !p->ac.kill) __attribute__((musttail)) return submitted(a, b, c, d, e, f);
  }
  __attribute__((musttail)) return ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
}
#else
/* FSR_HOOK=copy. As the marker: the input block is published, and only while the injector has armed it the routine
 * calls apply instead of jumping to it. Then, with the checks of the marker and one more (apply was handed the motion
 * vector descriptor the copy's table holds), it copies the block the injector prepared for slot n % 2 behind apply's
 * words, puts n into the block's patch positions, moves `up` past it in one store, and keeps a record in the control
 * area (stream-measure.md, step 3). */
#include "../../lpz/source/mihawk/state.h"
struct ret2 { uint64_t a, d; };          /* RAX and RDX */
typedef struct ret2 (*apply_t)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
static __attribute__((noinline)) uint64_t ld(uint64_t p, uint64_t off) { return plausible(p) ? *(const volatile uint64_t *)(p + off) : 0; }

/* The thread's context, read as apply reads it: unconditionally, on its entry (0x66eaeb9), [fs:0 - 0x28]. */
static inline uint64_t tls_ctx(void) {
  uint64_t tp;
  __asm__ volatile("mov %%fs:0, %0" : "=r"(tp));
  return *(const volatile uint64_t *)(tp - FSR_CTX_TLS);
}

/* SOLIZ: the block slot's uniform page gets this call's jitter and reset word before the block goes in. The page is
 * written on this thread right after apply, so the GPU never sees a later call's constants in it. Flat code: the
 * C version was >200 bytes larger. Offsets checked below. */
_Static_assert(__builtin_offsetof(struct fsr_pub, cp) + __builtin_offsetof(struct fsr_cp, soliz_cb) == 472 &&
               __builtin_offsetof(struct fsr_pub, cp) + __builtin_offsetof(struct fsr_cp, soliz_reset) == 488 &&
               __builtin_offsetof(struct fsr_pub, in) + 7 * 8 == 128, "soliz_constants offsets");
#ifdef FSR_SOLIZ_SYNTH
/* FSR_SOLIZ_SYNTH=1: no jitter (the page keeps the 0 the injector wrote: the generated sky has none), and n, the frame of
 * the generated sky, at +112, behind the model's 112 bytes (soliz_native.h, SL_SYNTH_WORD_T). The reset word as below. */
static __attribute__((naked, noinline)) void soliz_constants(volatile struct fsr_pub *p, uint32_t n) {
  __asm__("movl %esi, %r8d\n\tandl $1, %esi\n\tmovq 472(%rdi,%rsi,8), %rcx\n\ttestq %rcx, %rcx\n\tjz 1f\n\t"
          "movl %r8d, 112(%rcx)\n\t"
          "movzbl 488(%rdi), %edx\n\tmovb $0, 488(%rdi)\n\tmovl %edx, 72(%rcx)\n"
          "1:\tret\n");
}
#else
static __attribute__((naked, noinline)) void soliz_constants(volatile struct fsr_pub *p, uint32_t n) {
  __asm__("andl $1, %esi\n\tmovq 472(%rdi,%rsi,8), %rcx\n\ttestq %rcx, %rcx\n\tjz 1f\n\t"
          "movq 32(%rdi), %rsi\n\tmovl 0xf8(%rsi), %eax\n\tmovl 0xfc(%rsi), %edx\n\tbtcl $31, %eax\n\tbtcl $31, %edx\n\t"
          "movl %eax, 24(%rcx)\n\tmovl %edx, 28(%rcx)\n\t"
          "movzbl 488(%rdi), %edx\n\tmovb $0, 488(%rdi)\n\tmovl %edx, 72(%rcx)\n"
          "1:\tret\n");
}
#endif

/* After apply, on its thread. ctx0 is the slot's raw value before the call (compared, never followed); same says
 * that apply was handed the descriptor of cp.desc. Returns why nothing was appended, or FSR_CP_NREASON. */
static __attribute__((noinline)) int ins(volatile struct fsr_pub *p, uint64_t ctx0, int same) {
  uint64_t ctx = tls_ctx();
  if (ctx != ctx0 || ctx < 0x10000 || (ctx >> 47) || (ctx & 7)) return FSR_CP_CTX;
  volatile uint64_t *cb = (volatile uint64_t *)(ctx + FSR_CTX_CB);
  uint64_t bottom = cb[0], top = cb[1], up = cb[2], down = cb[3];
  uint32_t flags = *(const volatile uint32_t *)(ctx + FSR_CTX_FLAGS);
  if (cb[4] != FSR_CTX_GROW || cb[5] != ctx || !(flags & 1) ||
      ((bottom | up) & 3) || bottom < 0x10000 || bottom > up || up > down || down > top) return FSR_CP_LIVE;
  uint32_t nw = p->cp.nwords;
  if ((down - up) / 4 < (uint64_t)nw + FSR_CP_MARGIN + (uint32_t)cb[6]) return FSR_CP_SPACE;
  /* LPZ's allocation is mapped and holds the FSR test sequence the control area was computed for, and stays so for
   * at least 8 more flips (its teardown waits that long after req_stop); the block lies inside it */
  const volatile struct mh_state *st = (const volatile struct mh_state *)MH_STATE_ADDR;
  uint64_t va = p->cp.va, ctl = p->cp.ctl;
  if (st->magic != MH_MAGIC || st->stage != 5 || st->req_stop || st->pipe_kind != FSR_MK_PIPE || !va || st->va != va ||
      (ctl & 0xffff) || ctl < va || ctl - va + FSR_CP_END > st->size || !nw || nw > FSR_CP_MAXW) return FSR_CP_STATE;
  if (!same) return FSR_CP_DESC;
  uint32_t armed = p->cp.armed;
  if (!armed || p->cp.kill) return FSR_CP_NREASON;            /* used up or switched off meanwhile */
  if (armed != FSR_MK_RUN && !__atomic_compare_exchange_n(&p->cp.armed, &armed, armed - 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED))
    return FSR_CP_RACE;
  uint32_t n = __atomic_add_fetch(&p->cp.n, 1, __ATOMIC_RELAXED), hist = st->hist;
  const volatile uint32_t *b = (const volatile uint32_t *)(ctl + FSR_CP_BLK + (uint64_t)(n % FSR_CP_NSLOT) * FSR_CP_BLK_SZ);
  volatile uint32_t *w = (volatile uint32_t *)up;
  for (uint32_t i = 0; i < nw; i++) w[i] = b[i];
  for (unsigned i = 0; i < FSR_CP_NPATCH; i++) { uint32_t at = p->cp.patch[i]; if (at < nw) w[at] = n; }
  __atomic_signal_fence(__ATOMIC_SEQ_CST);
  cb[2] = up + 4 * (uint64_t)nw;         /* complete: from here on the words are part of the buffer */
  volatile struct fsr_cp_rec *r = (volatile struct fsr_cp_rec *)(ctl + FSR_CP_REC + (uint64_t)(n % FSR_CP_NREC) * sizeof *r);
  r->n = 0; r->hist = hist; r->flips = st->calls; r->ctx = ctx; r->up = up;
  r->at = (uint32_t)((up - bottom) / 4); r->flags = flags;
  if (p->cp.cap) { p->cp.cap = 0; ((volatile struct mh_state *)st)->cap_req = 1; }   /* LPZ's next flip list captures */
#ifdef FSR_CUT
  /* FSR_CUT=1: the input's qword +0x38 (its byte +0x3d is the game's reset, set at a camera cut) for the gate pass of LPZ's
   * list (tools/fsr/gate_copy.comp), from the copy fsr_apply published for this call right before it (reading the input
   * itself again here does not fit the routine's bytes). The record, n last, is complete before the routine returns to the
   * game, and so before the game can hand the buffer to the GPU, whose tag for this append comes after the copy. The
   * sfence: LPZ's allocation is written like the list words blob.c fences before the GPU reads them. */
  r->pad[0] = p->in[7];
  __asm__ volatile("sfence" ::: "memory");
#endif
  soliz_constants(p, n);
  __atomic_store_n(&r->n, n, __ATOMIC_RELEASE);
  return FSR_CP_NREASON;
}

/* armed: call apply (nothing on the stack, RAX:RDX returned; FSR_HOOK=measure ran so), then ins */
static __attribute__((noinline)) struct ret2 copied(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  __asm__("" : "+r"(p));
  uint64_t ctx0 = tls_ctx();
  p->cp.ret = (uint64_t)__builtin_return_address(0);   /* reached by a jump from the entry: the game's call site */
  /* the motion vector descriptor apply is handed (+0x28 of its input, then as the default hook follows it) */
  uint64_t q = ld(ld(ld(ld(c, 0x28), 8), 0x28), 0x18);
  int same = q != 0;
  for (int i = 0; i < 4; i++) same &= ld(q, 8 * (uint64_t)i) == ((volatile uint64_t *)p->cp.desc)[i];
  struct ret2 r = ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
  int why = ins(p, ctx0, same);
  if (why < FSR_CP_NREASON) __atomic_fetch_add(&p->cp.refused[why], 1, __ATOMIC_RELAXED);
  return r;
}

/* in place of apply(result, upscaler, inputs): see the default above; unarmed or killed this is its jump */
__attribute__((section(".text.entry")))
struct ret2 fsr_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  volatile struct fsr_pub *p = (volatile struct fsr_pub *)FSR_PUB_ADDR;
  if (p->magic == FSR_PUB_MAGIC) {
    if (plausible(c)) {
      const volatile uint64_t *q = (const volatile uint64_t *)c;
      p->seq++;                                            /* odd while writing */
      for (int i = 0; i < 22; i++) p->in[i] = q[i];
      p->arg[0] = a; p->arg[1] = b;
      p->calls++;
      p->seq++;
    }
    if (p->cp.armed && !p->cp.kill) __attribute__((musttail)) return copied(a, b, c, d, e, f);
  }
  __attribute__((musttail)) return ((apply_t)FSR_UP_APPLY)(a, b, c, d, e, f);
}
#endif

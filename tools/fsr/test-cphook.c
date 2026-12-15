/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux x86-64 host test for FSR_HOOK=copy: the real flat routine in an execute-only mapping at its address, a fake
 * apply, fake worker contexts and command buffer chunks, LPZ's state and allocation, and the injector's side
 * (upinject.h) preparing the blocks, arming them stage by stage and judging what a simulated GPU did. The GPU is a
 * small PM4 interpreter of the packets the game's apply and the blocks hold: it keeps the compute registers, runs the
 * copy (64 bytes of the game's texture into the copy image its table names) and refuses anything it does not know.
 * cc -O2 -Wall -Wextra -Werror -fno-stack-protector -DFSR_HOOK_COPY -I<dir with the copy variant's uphook_bin.h> \
 *    -Ilpz/source/lsfg tools/fsr/test-cphook.c -o /tmp/test-cphook && /tmp/test-cphook copy.bin [default.bin]
 * With -DTEST_FEED the sequence is c4's (FSR_MV=copy): both slots' blocks copy into image 0 through pass 0's table,
 * and c6's injector (stream-measure.md, step 6): the automatic arming (fsr_copy_tick) through a menu wait, a pause
 * inside the ladder, the guard file, the kill switch and a pause after arming; the stale-vector count against the
 * records lsfg_build.h makes its lists write (emulated in flip_list); appends that did not run at a window's end.
 * With -DFSR_FG_WAIT as well: FSR_WAIT=1 and FSR_GATE's report (gateinject.h): frame generation held off from the
 * sequence's publication until the copy is armed, the whole ladder on LPZ's "game only" lists, a mode change away and
 * back, the kill switch and the guard file (held for good), fsr_copy_noauto (not held); the gate's counters and the
 * read-only cut probe.
 * With -DFSR_CUT (and the routine built with it): FSR_CUT=1, each append's record holds the input's qword +0x38 (pad[0]),
 * the reset byte where the call had it and 32 appends later, in the same record, not; without it pad stays 0. In every
 * build: when the simulated GPU writes a block's tag, record n % 32 already holds that n (with FSR_CUT: and the qword),
 * the order the gate (gate_copy_cut) relies on. With -DFSR_FG_WAIT too: the gate's third counter in the report.
 * With -DFSR_MVCHECK as well (FSR_MVCHECK=1, the sequence and the injector only): its report line ("fsr: mvcheck:").
 * With -DFSR_RES_TOGGLE as well (FSR_RES_PCT=toggle, the injector with both sequences; stand-ins of their two sizes): the
 * render resolution not known (boot3's fix not found) keeps the copy unarmed and frame generation off for the session;
 * the 50% sequence chosen while the game hands vectors of 60% never arms either (said once, a toast); 60% arms as before.
 * The watch windows run in real time: a few minutes.
 * (tools/fsr/test-mkhook.c covers FSR_HOOK=marker, test-uphook.c FSR_HOOK=measure.)
 */
#define _GNU_SOURCE
#ifndef FSR_HOOK_COPY
#error "build with -DFSR_HOOK_COPY"
#endif
#include <asm/prctl.h>
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "uphook.h"
#include "../../lpz/source/mihawk/state.h"
#include "lsfg_types.h"

#define PAGE 0x1000
#define CTX_SIZE 0x20000
#define CHUNK 0x10000                    /* bytes */
#define ALLOC 0x200000                   /* LPZ's allocation */
#define WORKERS 4
static uint8_t *workers[WORKERS], *chunks[WORKERS], *alloc;
static uint8_t *ctx, *chunk;
static uint64_t *cb;
static uint64_t in[22];                  /* apply's input block */
static struct fsr_pub *const pub = (void *)FSR_PUB_ADDR;
static struct mh_state *const st = (void *)MH_STATE_ADDR;
static int sim;                          /* 1: the injector's reads drive game frames, the GPU and LPZ's flip list */

static int mapped(uint64_t addr, size_t size, const void *base, size_t len) {
  return addr >= (uintptr_t)base && addr - (uintptr_t)base <= len && size <= len - (addr - (uintptr_t)base);
}
static int in_chunks(uint64_t addr, size_t size) { for (int i = 0; i < WORKERS; i++) if (mapped(addr, size, chunks[i], CHUNK)) return 1; return 0; }
static void sim_step(void);
static void gpu_resume(void);
static int gpu_paused;
static uint64_t gpu_slots;               /* the control area's GPU slots (fsr_cp_gpu): a read of them sees a paused block */
static unsigned paused_seen;
static int kernel_proc_copyout(pid_t pid, uint64_t addr, void *dst, size_t size) {
  (void)pid;
  assert((addr & (PAGE - 1)) + size <= PAGE);
  if (!mapped(addr, size, (void *)MH_STATE_ADDR, PAGE) && !mapped(addr, size, alloc, ALLOC) && !in_chunks(addr, size)) return -1;
  if (sim && mapped(addr, size, alloc, ALLOC) && size > 64) sim_step();
  memcpy(dst, (const void *)addr, size);
  if (gpu_paused && gpu_slots && addr <= gpu_slots && addr + size > gpu_slots) { paused_seen++; gpu_resume(); }   /* seen once, then it ends */
  return 0;
}
static int kernel_proc_copyin(pid_t pid, const void *src, uint64_t addr, size_t size) {
  (void)pid;
  assert(mapped(addr, size, pub, sizeof *pub));   /* the injector writes only the routine's block (the rest goes through upload) */
  memcpy((void *)addr, src, size);
  return 0;
}
static uint64_t kernel_proc_getlong(pid_t pid, uint64_t addr) { uint64_t v = 0; kernel_proc_copyout(pid, addr, &v, sizeof v); return v; }
static int write_code(pid_t pid, uint64_t addr, const void *src, size_t size) { (void)pid; (void)addr; (void)src; (void)size; return -1; }

/* ---- what the injector takes from LPZ (main.c, lsfg_build.h): the FT sequence reduced to the copy's part ---- */
static const uint8_t BLOB[0x1149];                       /* LPZ's routine: 4425 bytes, as upinject.h asserts */
#define FSR_CP_IMG0 1
#define FSR_CP_CTL_IMG 3
#define FSR_CP_PASS0 0
#ifdef TEST_FEED                                         /* as sequence.py writes fsr_copy.h for FSR_MV=copy */
#define FSR_CP_FEED 1
#define FSR_CP_CLEAR 1                                   /* FSR_CLEAR=1 (the default): the clear and the fresh records */
#define FSR_CP_SELFARM 1                                 /* FSR_AUTO=1 (the default): fsr_copy_tick */
#define FSR_CP_IMG1 FSR_CP_IMG0
#define FSR_CP_PASS1 FSR_CP_PASS0
#else
#define FSR_CP_IMG1 2
#define FSR_CP_PASS1 1
#endif
#define FSR_CP_AUTO_WAIT_US 20000                        /* fsr_copy_auto's pause before it asks a stage again */
#ifdef TEST_FEED                                         /* c6's automatic arming: files of the test's own, one call a frame is enough */
static char ca_guard[64], ca_noauto[64], ca_auto[64];
#define FSR_CA_GUARD ca_guard
#define FSR_CA_NOAUTO ca_noauto
#define FSR_CA_AUTO ca_auto
#define FSR_CA_RATE 1u
#define FSR_PROF 1                                       /* and the profile's reader (lsfg_build.h writes the clocks) */
#define FSR_PROF_AREA 0x400ULL
static char prof_trigger[64], prof_out[64];
#define FSR_PROF_TRIGGER prof_trigger
#define FSR_PROF_OUT prof_out
#endif
#define FSR_CP_W 2304
#define FSR_CP_H 1296
#define LP_NPIPES 10
#define LP_NVAR 3
#define TEX_OFF 0x1f0000ULL                              /* the game's motion vector texture (its first bytes) */
static const struct lp_kernel KERNELS[] = {{0x10600, 0x602c0001, 0x98a, 8, 8, 1, 2, 0}};
static const struct lp_image IMAGES[] = {{0, 0x10000, 1, 1, 56, 27}, {0x10000, 0x10000, 2304, 1296, 56, 0}, {0x20000, 0x10000, 2304, 1296, 56, 0},
                                         {0x30000, 0x10000, 1024, 16, 56, 0}};
static const struct lp_pass PASSES[] = {{0, 11, 2, 0, 288, 162, "TI", {-44, 1}, {2304, 1296}}, {0, 11, 2, 0, 288, 162, "TI", {-44, 2}, {2304, 1296}}};
static struct lp_pipe FT = {.kernels = KERNELS, .images = IMAGES, .passes = PASSES, .nkernels = 1, .nimages = 4, .npasses = 2,
                            .off_tables = 0x20000, .off_mark = 0x80000, .off_images = 0x100000, .table_sz = 128, .null_img = 0};
static const struct lp_pipe *g_lp = &FT, *const LP_PIPES[LP_NPIPES] = {[9] = &FT};
static uint64_t g_va;
static uint32_t g_fsr_hook[4][8];
static int rebuilds, dumps, uploads;
static uint64_t lp_img_addr(int i) { return g_va + g_lp->off_images + g_lp->images[i].off; }
/* a stand-in table: the source descriptor (-44: g_fsr_hook[0]) at dword 0, the target image's address at dword 16 */
static void lp_build_table(uint32_t *t, const struct lp_pass *p, int k) {
  (void)k; memset(t, 0, g_lp->table_sz);
  memcpy(t, g_fsr_hook[0], 32);
  uint64_t a = lp_img_addr(p->ref[1]); t[16] = (uint32_t)a; t[17] = (uint32_t)(a >> 32);
}
static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  (void)pid; (void)f; (void)what;
  assert(mapped(va, len, alloc, ALLOC)); memcpy((void *)va, src, len); uploads++; return 0;
}
static int lsfg_rebuild(pid_t pid, FILE *f, struct mh_state *s) {
  (void)pid; (void)f; (void)s; rebuilds++;
  for (int k = 0; k < 2; k++) for (int h = 0; h < LP_NVAR; h++) for (uint32_t p = 0; p < g_lp->npasses; p++)
    lp_build_table((uint32_t *)(g_va + g_lp->off_tables + ((uint64_t)(k * LP_NVAR + h) * g_lp->npasses + p) * g_lp->table_sz), &g_lp->passes[p], k);
  return 1;
}
static void fsr_dump(pid_t pid, FILE *f, struct mh_state *s, const struct lp_pipe *lp) { (void)pid; (void)f; (void)s; (void)lp; dumps++; }
/* as in main.c and lsfg_build.h */
static uint32_t *sh(uint32_t *at, uint32_t reg, int n, const uint32_t *v) {
  at[0] = 0xc0007600u | ((uint32_t)n << 16); at[1] = (reg - 0xb000u) / 4u;
  for (int i = 0; i < n; i++) at[2 + i] = v[i];
  return at + 2 + n;
}
static uint32_t *barrier(uint32_t *at, uint64_t mk, uint32_t val) {
  at[0] = 0xc0000000u | (6u << 16) | (0x49u << 8); at[1] = (0x30cu << 12) | (5u << 8) | 20u;
  at[2] = 0x20000000u; at[3] = (uint32_t)mk; at[4] = (uint32_t)(mk >> 32); at[5] = val; at[6] = 0; at[7] = 0; at += 8;
  at[0] = 0xc0053c00u; at[1] = 3u | (1u << 4); at[2] = (uint32_t)mk; at[3] = (uint32_t)(mk >> 32); at[4] = val; at[5] = 0xffffffffu; at[6] = 4;
  return at + 7;
}
static uint32_t *gpu_ts(uint32_t *at, uint64_t a) {
  at[0] = 0xc0000000u | (6u << 16) | (0x49u << 8); at[1] = (5u << 8) | 20u;
  at[2] = 0x60000000u; at[3] = (uint32_t)a; at[4] = (uint32_t)(a >> 32); at[5] = 0; at[6] = 0; at[7] = 0;
  return at + 8;
}
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: lsfg_build.h's selection (lsfg_pipe_ft_res.h) with stand-ins of the two sizes */
#if !defined(TEST_FEED) || !defined(FSR_FG_WAIT)
#error "-DFSR_RES_TOGGLE needs -DTEST_FEED -DFSR_FG_WAIT (FSR_RES_PCT=toggle needs FSR_WAIT=1)"
#endif
#include "resseq.h"
#define FSR_RES_W60 2304
#define FSR_RES_H60 1296
#define FSR_RES_W55 2112
#define FSR_RES_H55 1188
#define FSR_RES_W50 1920
#define FSR_RES_H50 1080
static const struct fsr_res_seq FSR_RES_SEQ[] = {{60, 2304, 1296, 52, 46656, &FT}, {50, 1920, 1080, 36, 32400, &FT}, {55, 2112, 1188, 43, 39072, &FT}};
static const struct fsr_res_seq *g_fsr_res = &FSR_RES_SEQ[0];
static int g_fsr_res_known = 1;
#define FG_NAME "FSR Framegen"
static void notify(const char *m);
__attribute__((unused)) static const char *fsr_res_toast(void) { return FG_NAME ": render resolution 50% from the next game start"; }   /* fsr_menu_pay's, AUTO only */
#endif
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wunused-parameter"
#include "upinject.h"
#pragma GCC diagnostic pop
#if defined(TEST_FEED) && defined(FSR_FG_WAIT)  /* FSR_WAIT=1 and FSR_GATE=1 (gateinject.h): what it takes from LPZ's menu code */
#define FSR_SEQ_GATE 1
#ifdef FSR_CUT
#define FSR_SEQ_CUT 1                            /* as sequence.py writes fsr_copy.h for FSR_CUT=1 */
#endif
#ifdef FSR_MVCHECK
#define FSR_SEQ_MVCHECK 1                        /* as sequence.py writes fsr_copy.h for FSR_MVCHECK=1 */
#define FSR_MV_MIN 52u
#define FSR_MV_SAMPLES 46656u
#endif
static struct { int fg; } g_set = {1};
#define FG_NAME "FSR Framegen"
static char toast[256]; static unsigned toasts, applies;
static void notify(const char *m) { snprintf(toast, sizeof toast, "%s", m); toasts++; }
static int fsr_fg_held(pid_t pid);
static void apply_live(pid_t pid) { st->fg_on = g_set.fg && !fsr_fg_held(pid); applies++; }   /* menu_logic.h's term for fg_on */
#include "gateinject.h"
#endif

/* ---- the game ---- */
static struct { uint64_t slot, padding[4], self; } fake_tls;
_Static_assert(__builtin_offsetof(__typeof__(fake_tls), self) == FSR_CTX_TLS, "fake TLS layout");
/* apply's words: user data 0..3 and a dispatch, then user data 2..3 and a dispatch that relies on 0..1 (m2's dump) */
static const uint32_t packets[] = {0xc0047600, 0x240, 0x07f39790, 0x10, 0x4b19e998, 0x10, 0xc0031500, 288, 162, 1, 0x41,
                                   0xc0027600, 0x242, 0x4b19e6f8, 0x10, 0xc0031500, 288, 162, 1, 0x8041};
#define APPLY_WORDS (sizeof packets / 4)
static uint64_t args[6];
static int swap_tls, kick_on_apply;
static uint32_t *desc_now;               /* the descriptor apply is handed (the pointer chain from its input block) */
struct return_regs { uint64_t rax, rdx; };
typedef struct return_regs (*apply_fn)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
static struct return_regs fake_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  args[0] = a; args[1] = b; args[2] = c; args[3] = d; args[4] = e; args[5] = f;
  uint32_t *up = (void *)cb[2];
  for (size_t i = 0; i < APPLY_WORDS; i++) *up++ = packets[i];
  cb[2] = (uintptr_t)up;
  cb[3] -= 0x40;
  if (kick_on_apply) { cb[0] = cb[1] = cb[2] = cb[3] = 0; cb[4] = 0x6546c0; cb[5] = 0; }
  if (swap_tls) fake_tls.slot = (uintptr_t)workers[(swap_tls - 1) % WORKERS];
  return (struct return_regs){0x1234, 0x5678};
}
static long fs_base(unsigned long op, unsigned long arg) {
  long ret;
  __asm__ volatile("syscall" : "=a"(ret) : "0"(SYS_arch_prctl), "D"(op), "S"(arg) : "rcx", "r11", "memory");
  return ret;
}
static void call_hook(void) {
  unsigned long old_fs = 0;
  assert(fs_base(ARCH_GET_FS, (uintptr_t)&old_fs) == 0);
  assert(fs_base(ARCH_SET_FS, (uintptr_t)&fake_tls.self) == 0);
  struct return_regs result = ((apply_fn)FSR_HOOK_ADDR)(1, 2, (uintptr_t)in, 4, 5, 6);
  assert(fs_base(ARCH_SET_FS, old_fs) == 0);
  const uint64_t expected[] = {1, 2, (uintptr_t)in, 4, 5, 6};
  assert(result.rax == 0x1234 && result.rdx == 0x5678);
  assert(!memcmp(args, expected, sizeof args));
}
static void *map_at(uint64_t addr) {
  void *page = (void *)(addr & ~(uint64_t)(PAGE - 1));
  assert(mmap(page, PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) == page);
  return page;
}
static void install(const char *file, void *page, uint64_t at, size_t max) {
  assert(mprotect(page, PAGE, PROT_READ | PROT_WRITE) == 0);
  FILE *f = fopen(file, "rb");
  assert(f);
  unsigned char bytes[0x1000];
  size_t n = fread(bytes, 1, sizeof bytes, f);
  assert(n && n <= max && feof(f) && !ferror(f));
  fclose(f);
  memset((void *)(FSR_HOOK_ADDR & ~0xfULL), 0xcc, 0x936BC00ULL - (FSR_HOOK_ADDR & ~0xfULL));
  memcpy((void *)at, bytes, n);
  assert(mprotect(page, PAGE, PROT_EXEC) == 0);
  memset(pub, 0, sizeof *pub);
  pub->magic = FSR_PUB_MAGIC;
}
static void check_xom(void) {
  const struct rlimit limits = {0, 0};
  assert(setrlimit(RLIMIT_CORE, &limits) == 0);
  pid_t child = fork();
  assert(child >= 0);
  if (!child) _exit(*(const volatile uint8_t *)FSR_HOOK_ADDR);
  int status;
  assert(waitpid(child, &status, 0) == child);
  assert(WIFSIGNALED(status) && WTERMSIG(status) == SIGSEGV);
}
static void select_worker(int i) {
  ctx = workers[i]; chunk = chunks[i];
  cb = (void *)(ctx + FSR_CTX_CB);
  fake_tls.slot = (uintptr_t)ctx;
}
static void reset_chunk(void) {
  memset(chunk, 0, CHUNK);
  cb[0] = (uintptr_t)chunk; cb[1] = cb[3] = (uintptr_t)(chunk + CHUNK);
  cb[2] = (uintptr_t)(chunk + 0x198);
  cb[4] = FSR_CTX_GROW; cb[5] = (uintptr_t)ctx; cb[6] = 4;
  *(uint64_t *)(ctx + FSR_CTX_FLAGS) = 1;
}
static long one_call(void) {             /* the dwords appended after apply's own, -1 if the buffer was closed */
  uint64_t up0 = cb[2];
  call_hook();
  return cb[2] ? (long)((cb[2] - up0) / 4) - (long)APPLY_WORDS : -1;
}
static uint32_t refused_total(void) { uint32_t t = 0; for (int i = 0; i < FSR_CP_NREASON; i++) t += pub->cp.refused[i]; return t; }

/* ---- the GPU: compute registers 0xb000..0xbffc, memory = LPZ's allocation ---- */
static uint32_t reg[0x400], clock_now = 1000000;
static int gpu_no_restore, gpu_mask_reg;             /* faults: the restore's loads ignored; one register reads back as 0 */
static int gpu_count_pairs;                          /* LOAD_SH_REG_INDEX counts pairs, not dwords (not known which) */
static int gpu_split;                                /* a block stops after its second clock until a read of the GPU slots (run 34's race) */
static uint32_t dispatches, ours_dispatched, foreign, at_dispatch[0x400];   /* foreign: a game dispatch found our program */
static uint32_t tags_written, tags_rec_bad;          /* a block's tag written; and record n % 32 did not hold n (FSR_CUT: or the qword) then */
static void tag_check(uint64_t a, uint64_t v) {      /* the gate's order: the routine's record is complete before the GPU writes the tag */
  if (!gpu_slots || a < gpu_slots || a >= gpu_slots + FSR_CP_NSLOT * sizeof(struct fsr_cp_gpu)) return;
  uint32_t s = (uint32_t)((a - gpu_slots) / sizeof(struct fsr_cp_gpu)), n = (uint32_t)v;
  if ((a - gpu_slots) % sizeof(struct fsr_cp_gpu) != __builtin_offsetof(struct fsr_cp_gpu, tag) || (uint32_t)(v >> 32) != (FSR_CP_TAG | s)) return;
  const struct fsr_cp_rec *r = (const void *)(gpu_slots - FSR_CP_GPU + FSR_CP_REC + (uint64_t)(n % FSR_CP_NREC) * sizeof *r);
  tags_written++;
#ifdef FSR_CUT
  if (r->n != n || r->pad[0] != in[7]) tags_rec_bad++;
#else
  if (r->n != n || r->pad[0]) tags_rec_bad++;
#endif
}
static uint32_t *R(uint32_t r) { assert(r >= 0xb000 && r < 0xc000); return &reg[(r - 0xb000) >> 2]; }
static void *M(uint64_t a, size_t n) { if (!mapped(a, n, alloc, ALLOC)) { fprintf(stderr, "GPU access outside LPZ's allocation: %#lx\n", a); abort(); } return (void *)a; }
static const uint32_t *gpu_exec(const uint32_t *w, const uint32_t *end, int split) {   /* returns where it stopped */
  while (w < end) {
    assert(w[0] >> 30 == 3);
    uint32_t op = (w[0] >> 8) & 0xff, len = ((w[0] >> 16) & 0x3fff) + 2;
    uint64_t a;
    switch (op) {
    case 0x46: assert(len == 2 && w[1] == 0x407); break;                  /* CS_PARTIAL_FLUSH */
    case 0x58: assert(len == 8); break;                                   /* ACQUIRE_MEM */
    case 0x42: assert(len == 2); break;                                   /* PFP_SYNC_ME */
    case 0x49:                                                            /* RELEASE_MEM */
      assert(len == 8); a = (uint64_t)w[3] | (uint64_t)w[4] << 32;
      switch (w[2] >> 29) { case 1: *(uint32_t *)M(a, 4) = w[5]; break;
                            case 2: tag_check(a, (uint64_t)w[5] | (uint64_t)w[6] << 32); *(uint64_t *)M(a, 8) = (uint64_t)w[5] | (uint64_t)w[6] << 32; break;
                            case 3: *(uint64_t *)M(a, 8) = clock_now++; break; default: abort(); }
      if (split && w[2] >> 29 == 3 && a >= gpu_slots && a < gpu_slots + FSR_CP_NSLOT * sizeof(struct fsr_cp_gpu) &&
          (a - gpu_slots) % sizeof(struct fsr_cp_gpu) == __builtin_offsetof(struct fsr_cp_gpu, c1)) return w + len;   /* c1 written; sync and tag not */
      break;
    case 0x3c:                                                            /* WAIT_REG_MEM: equal, memory; anything else would hang */
      assert(len == 7 && w[1] == (3u | 1u << 4)); a = (uint64_t)w[2] | (uint64_t)w[3] << 32;
      if (*(uint32_t *)M(a, 4) != w[4]) { fprintf(stderr, "WAIT_REG_MEM would wait forever\n"); abort(); }
      break;
    case 0x40:                                                            /* COPY_DATA */
      assert(len == 6);
      if ((w[1] & 0xf) == 0 && ((w[1] >> 8) & 0xf) == 5 && !(w[1] & (1u << 16))) {
        uint32_t r = w[2] << 2; a = (uint64_t)w[4] | (uint64_t)w[5] << 32;
        *(uint32_t *)M(a, 4) = r == (uint32_t)gpu_mask_reg ? 0 : *R(r);
      } else abort();
      break;
    case 0x76: for (uint32_t i = 0; i + 2 < len; i++) *R(0xb000 + 4 * (w[1] + i)) = w[2 + i]; break;   /* SET_SH_REG */
    case 0x5f: fprintf(stderr, "GPU: LOAD_SH_REG moves the CP's register shadow into the control area\n"); abort();
    case 0x63:                                                            /* LOAD_SH_REG_INDEX as the game's: index 0, pairs */
      assert(len == 5 && !(w[1] & 3) && w[3] == 0x80000000u && w[4] == 2); a = (uint64_t)w[1] | (uint64_t)w[2] << 32;
      for (uint32_t i = 0, np = gpu_count_pairs ? w[4] : w[4] / 2; i < np && !gpu_no_restore; i++) {
        const uint32_t *t = M(a + 8ull * i, 8);
        assert(t[0] >= 0x200 && t[0] < 0x400); *R(0xb000 + 4 * t[0]) = t[1];
      }
      break;
    case 0x15:                                                            /* DISPATCH_DIRECT */
      assert(len == 5); dispatches++; memcpy(at_dispatch, reg, sizeof reg);
      if (*R(0xb830) == (uint32_t)((g_va + KERNELS[0].off) >> 8) && !mapped((g_va & ~0xffffffffULL) | *R(0xb908), 128, alloc, ALLOC)) foreign++;
      else if (*R(0xb830) == (uint32_t)((g_va + KERNELS[0].off) >> 8)) {  /* rawmvf: the texture's first bytes into the image */
        uint64_t t = (g_va & ~0xffffffffULL) | *R(0xb908);
        const uint32_t *tab = M(t, 128), *d = tab;
        assert(*R(0xb81c) == 8 && *R(0xb820) == 8 && *R(0xb824) == 1 && *R(0xb848) == KERNELS[0].rsrc1 && *R(0xb84c) == KERNELS[0].rsrc2);
        assert(*R(0xb90c) == 2304 && *R(0xb910) == 1296 && w[1] == 288 && w[2] == 162 && w[3] == 1 && w[4] == 0x8041);
        memcpy(M((uint64_t)tab[16] | (uint64_t)tab[17] << 32, 64), M(fsr_dbase(d), 64), 64);
        ours_dispatched++;
      }
      break;
    default: fprintf(stderr, "GPU: unknown packet %#x\n", op); abort();
    }
    w += len;
  }
  return w;
}

/* ---- frames: a worker's apply (and the routine), the GPU running that worker's words, LPZ's flip list ---- */
static uint64_t gpu_at[WORKERS];
static unsigned frame, reads;
static int sim_replay, sim_drop, sim_menu, sim_state_check = 1;
static int sim_late, sim_scribble;       /* the chunk reused two flips on before the injector reads it; one inserted word changed after the GPU ran it */
static int sim_lag, sim_calls = -1;      /* the GPU runs a worker's words that many frames late; apply is called that many armed times more (-1: always) */
static uint32_t state_bad;
static uint32_t before[0x400];
static int paused_worker; static const uint32_t *paused_at, *paused_end;
static void gpu_done(int i, const uint32_t *end) {
  if (sim_state_check && memcmp(before, reg, sizeof reg)) state_bad++;
  gpu_at[i] = (uintptr_t)end;
}
static void gpu_run(int i) {                 /* worker i's chunk from where it stopped to `up`; the registers must survive the insert */
  uint64_t *c = (uint64_t *)(workers[i] + FSR_CTX_CB);
  assert(!gpu_paused && gpu_at[i] >= c[0] && gpu_at[i] <= c[2]);
  if (c[2] == gpu_at[i]) return;
  uint64_t apply_end = gpu_at[i] + 4 * APPLY_WORDS;
  gpu_exec((const uint32_t *)gpu_at[i], (const uint32_t *)apply_end, 0);
  memcpy(before, reg, sizeof reg);
  const uint32_t *stop = gpu_exec((const uint32_t *)apply_end, (const uint32_t *)c[2], gpu_split);
  if (stop != (const uint32_t *)c[2]) { gpu_paused = 1; paused_worker = i; paused_at = stop; paused_end = (const uint32_t *)c[2]; return; }
  gpu_done(i, stop);
}
static void gpu_resume(void) {               /* the rest of a paused block: its sync, restore, S3, tag */
  gpu_paused = 0;
  gpu_done(paused_worker, gpu_exec(paused_at, paused_end, 0));
}
static int sim_solo; static unsigned ft_lists, solo_lists;   /* FSR_WAIT: frame generation off runs the "game only" list */
static void flip_list(void) {                /* what lsfg_build.h emits: both slots' tags into list k * 3 + h; the capture section */
  if (sim_solo && !st->fg_on) { st->calls++; st->solo_frames++; solo_lists++; return; }   /* blob.c: no records, no clear, no hist, no capture */
  ft_lists++;
  uint64_t ctl = lp_img_addr(FSR_CP_CTL_IMG);
  unsigned k = frame & 1, h = st->hist % LP_NVAR;
  struct fsr_cp_flip *r = (void *)(ctl + FSR_CP_FLIP + (k * LP_NVAR + h) * sizeof *r);
  const struct fsr_cp_gpu *g = (const void *)(ctl + FSR_CP_GPU);
  for (unsigned s = 0; s < FSR_CP_NSLOT; s++) r->tag[s] = g[s].tag;
  r->clock = clock_now++;
#ifdef FSR_CP_FEED                           /* c6: the fresh record at the list's start, the tags after its clear at its end */
  struct fsr_cp_fresh *fr = (void *)(ctl + FSR_CP_FRESH + (k * LP_NVAR + h) * sizeof *fr);
  uint64_t *cleared = (uint64_t *)(ctl + FSR_CP_CLEARED);
  for (unsigned s = 0; s < FSR_CP_NSLOT; s++) { fr->cleared[s] = cleared[s]; fr->now[s] = g[s].tag; }
  fr->clock = r->clock;
  for (unsigned s = 0; s < FSR_CP_NSLOT; s++) cleared[s] = g[s].tag;
#endif
  if (st->cap_req) { struct fsr_cp_flip *c = (void *)(ctl + FSR_CP_CAPREC); *c = *r; st->cap_req = 0; st->cap_done++; }
  st->hist++; st->calls++;
}
static void sim_step(void) {                 /* every 20 reads of LPZ's allocation: one game frame */
  if (++reads % 20) return;
  if (gpu_paused) gpu_resume();
  int i = frame % WORKERS;
  select_worker(i);
  if (!gpu_at[i] || cb[2] > cb[0] + CHUNK / 2) { reset_chunk(); gpu_at[i] = cb[2]; }
  ((uint32_t *)(alloc + TEX_OFF))[0] = 0x3c003c00u + frame;                  /* this frame's vectors */
  uint64_t from = cb[2];
  if (!sim_menu && sim_calls) { int armed = pub->cp.armed != 0; call_hook(); if (sim_calls > 0 && armed) sim_calls--; }
  if (sim_drop == 2 && cb[2] == from + 4 * APPLY_WORDS) gpu_run(i);      /* 2: only the next append is dropped */
  else if (sim_drop) { gpu_at[i] = cb[2]; if (sim_drop == 2) sim_drop = 0; }
  else if (sim_lag) { int j = (int)((frame + WORKERS - (unsigned)sim_lag) % WORKERS); if (frame >= (unsigned)sim_lag && gpu_at[j]) gpu_run(j); }
  else gpu_run(i);
  flip_list();
  uint64_t ins = from + 4 * APPLY_WORDS;
  if (sim_scribble && cb[2] > ins) ((uint32_t *)ins)[7] ^= 0x100;
  if (sim_late && cb[2] > ins) { for (uint32_t *w = (uint32_t *)cb[0]; w < (uint32_t *)cb[2]; w++) *w = 2; flip_list(); flip_list(); }
  static int rep = -1; static uint64_t rep_from;
  if (sim_replay && rep >= 0) { gpu_at[rep] = rep_from; gpu_run(rep); }
  rep = sim_replay ? i : -1; rep_from = from;
  frame++;
}

static char text[1 << 18];
static const char *run_req(const char *name) {    /* one trigger through the injector, frames driven by its reads */
  FILE *log = tmpfile(); assert(log);
  const struct fsr_cp_req *q = 0;
  for (unsigned i = 0; i < sizeof FSR_CP_REQS / sizeof FSR_CP_REQS[0]; i++) if (!strcmp(FSR_CP_REQS[i].name, name)) q = &FSR_CP_REQS[i];
  assert(q);
  struct mh_state s = *st;
  sim = 1; fsr_copy(1, log, &s, q); sim = 0;
  rewind(log); size_t len = fread(text, 1, sizeof text - 1, log); text[len] = 0; fclose(log);
  if (getenv("SHOW_LOG")) fputs(text, stdout);
  return text;
}
static const char *run_auto(void) {           /* /data/lpz/fsr_copy_auto */
  FILE *log = tmpfile(); assert(log);
  struct mh_state s = *st;
  sim = 1; fsr_copy_auto(1, log, &s); sim = 0;
  rewind(log); size_t len = fread(text, 1, sizeof text - 1, log); text[len] = 0; fclose(log);
  if (getenv("SHOW_LOG")) fputs(text, stdout);
  return text;
}
#define HAS(s) (strstr(text, s) != NULL)
#define MUST(s) do { if (!HAS(s)) { fputs(text, stderr); fprintf(stderr, "missing: %s\n", s); abort(); } } while (0)

#ifdef TEST_FEED
/* ---- c6: the automatic arming, a second of the injector's main loop at a time ---- */
static void frames(unsigned n) { while (n--) { reads = 19; sim_step(); } }
static int tick_t, menu_in_stage;
static const char *tick(unsigned nframes, int guard_ok) {   /* nframes game frames, then one main-loop second */
  frames(nframes); usleep(3000);
  FILE *log = tmpfile(); assert(log);
  struct mh_state s = *st;
  int menu = sim_menu; if (menu_in_stage) sim_menu = 1;     /* the game pauses right after the steady seconds */
  sim = 1; fsr_copy_tick(1, log, &s, tick_t++, guard_ok); sim = 0;
  sim_menu = menu;
  rewind(log); size_t len = fread(text, 1, sizeof text - 1, log); text[len] = 0; fclose(log);
  if (getenv("SHOW_LOG")) fputs(text, stdout);
  return text;
}
static char all[1 << 20];
static const char *ticks(int n, unsigned nframes, int guard_ok) {   /* n seconds; text: all their lines */
  all[0] = 0;
  for (int i = 0; i < n; i++) { tick(nframes, guard_ok); strncat(all, text, sizeof all - strlen(all) - 1); }
  memcpy(text, all, strlen(all) + 1);
  return text;
}
static int exists(const char *p) { return !access(p, F_OK); }
static void touch(const char *p) { FILE *x = fopen(p, "w"); assert(x); fclose(x); }
static void test_auto(void) {
  snprintf(ca_guard, sizeof ca_guard, "/tmp/test-cphook-%d-guard", (int)getpid());
  snprintf(ca_noauto, sizeof ca_noauto, "/tmp/test-cphook-%d-noauto", (int)getpid());
  snprintf(ca_auto, sizeof ca_auto, "/tmp/test-cphook-%d-auto", (int)getpid());
  pub->cp.kill = 0; pub->cp.armed = 0; g_cp_level = 0; sim_menu = 0;
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  /* the guard file of an attempt that did not finish: no arming, said with the file's name */
  touch(ca_guard);
  tick(2, 1); MUST("NOT arming:"); MUST(ca_guard); assert(g_ca.st == FSR_CA_OFF);
  ticks(5, 2, 1); assert(!HAS("auto: s1") && !pub->cp.armed);
  /* fsr_copy_auto: a new attempt, the guard file goes; LPZ's mode guard not passed yet: nothing */
  touch(ca_auto);
  tick(2, 0); MUST("a new attempt"); MUST("removed"); assert(!exists(ca_guard) && !exists(ca_auto) && g_ca.st == FSR_CA_WAIT);
  ticks(5, 2, 0); assert(!HAS("auto: s1"));
  /* a menu: no calls of the upscaler, so never steady, for as long as it lasts */
  sim_menu = 1; tick_t = 29; ticks(6, 2, 1); sim_menu = 0;
  MUST("waiting: 0 calls of the upscaler"); assert(!HAS("auto: s1") && !exists(ca_guard) && !pub->cp.armed);
  /* calls: after three steady seconds s1, guard file created first; one stage per second at most */
  ticks(2, 2, 1); assert(!HAS("auto: s1"));
  tick(2, 1); MUST("created"); MUST("auto: s1 (t="); MUST("s1 armed: stage s"); MUST("auto: s1 passed"); assert(exists(ca_guard));
  ticks(4, 2, 1); MUST("auto: s10 passed");
  /* a pause inside the ladder: r1 armed, but the game no longer calls the upscaler: incomplete, no kill, asked again
   * after steady calls */
  tick(2, 1); assert(!HAS("auto: r1"));
  menu_in_stage = 1; tick(2, 1); menu_in_stage = 0;
  MUST("auto: r1 (t="); MUST("auto: r1 incomplete: asked again"); assert(!pub->cp.kill && !pub->cp.armed && g_cp_level == 2);
  ticks(2, 5, 1); assert(!HAS("auto: r1"));
  tick(5, 1); MUST("auto: r1 passed");      /* the seconds since the incomplete r1 count: its calls were too few */
  for (int i = 0; i < 60 && g_ca.st != FSR_CA_ARMED; i++) tick(2, 1);
  assert(g_ca.st == FSR_CA_ARMED && pub->cp.armed == FSR_MK_RUN && !pub->cp.kill && g_cp_level == 6 && exists(ca_guard));
  puts("PASS c6 arming: the guard file blocks it (named in the log) until fsr_copy_auto, which removes it; nothing before");
  puts("     LPZ's mode guard passed or while the upscaler is not called (a menu); then s1 s10 r1 r10 c1 c10 run, a stage");
  puts("     after three steady seconds each, the guard file created before s1; r1 in a pause incomplete (no kill), asked");
  puts("     again after steady calls; ARMED");
  /* healthy: 20 s and 300 appends later the guard file goes; a pause (no calls) changes nothing; the copy continues */
  uint32_t n0 = pub->cp.n;
  ticks(10, 30, 1); assert(g_ca.st == FSR_CA_ARMED && exists(ca_guard));
  sim_menu = 1; ticks(5, 30, 1); sim_menu = 0; assert(pub->cp.n - n0 == 300 && g_ca.st == FSR_CA_ARMED && !pub->cp.kill);
  ticks(6, 30, 1); MUST("armed and healthy"); MUST("removed"); assert(g_ca.st == FSR_CA_HEALTHY && !exists(ca_guard));
  sim_menu = 1; ticks(5, 30, 1); sim_menu = 0; uint32_t n1 = pub->cp.n;
  ticks(2, 10, 1); assert(pub->cp.n == n1 + 20 && pub->cp.armed == FSR_MK_RUN && g_ca.st == FSR_CA_HEALTHY);
  puts("PASS c6 armed: a pause of five seconds without calls changes nothing and the copy goes on after it; healthy after");
  puts("     20 s and 300 appends: the guard file removed");
  /* the stale-vector count: every list with a fresh copy, then a pause: every list without */
  FILE *lg = tmpfile(); assert(lg);
  memset(&g_cf, 0, sizeof g_cf); for (int i = 0; i < 6; i++) fsr_cp_fresh_sample(1);   /* the records there before the count */
  g_cf.flips0 = st->calls;
  for (int i = 0; i < 30; i++) { frames(1); fsr_cp_fresh_sample(1); }
  sim_menu = 1; for (int i = 0; i < 9; i++) { frames(1); fsr_cp_fresh_sample(1); } sim_menu = 0;
  frames(1); fsr_cp_fresh_sample(1);
  frames(3);                                                 /* three lists the sampler does not see */
  fsr_cp_fresh_report(1, lg);
  rewind(lg); size_t len = fread(text, 1, sizeof text - 1, lg); text[len] = 0; fclose(lg);
  if (getenv("SHOW_LOG")) fputs(text, stdout);
  MUST("in 43 flips 40 lists seen: 31 with a fresh copy, 9 without (zero vectors), 0 before any copy; 3 flips not seen");
  puts("PASS c6 count: 30 lists with a copy and the first after a pause fresh, the 9 in the pause without; 3 unseen counted");
  /* the kill switch (fsr_copy_off, or a failed check): off for good; fsr_copy_auto refused */
  run_req("off"); tick(2, 1); MUST("the kill switch is set: off"); assert(g_ca.st == FSR_CA_OFF);
  touch(ca_auto); tick(2, 1); MUST("fsr_copy_auto refused: the kill switch is set"); assert(g_ca.st == FSR_CA_OFF && !pub->cp.armed);
  /* a failed check in the ladder: kill switch, guard file kept */
  pub->cp.kill = 0; g_cp_level = 2; g_ca.st = FSR_CA_OFF; remove(ca_guard);
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  touch(ca_auto); tick(2, 1); MUST("a new attempt");
  gpu_no_restore = 1; sim_state_check = 0;
  for (int i = 0; i < 10 && g_ca.st != FSR_CA_OFF; i++) tick(2, 1);
  gpu_no_restore = 0; sim_state_check = 1;
  MUST("auto: r1 FAILED: off, the kill switch is set"); assert(pub->cp.kill == 1 && exists(ca_guard));
  for (unsigned i = 0; i < 0x400; i++) reg[i] = 0x9e3779b9u * (i + 1);
  puts("PASS c6 off: fsr_copy_off ends it and fsr_copy_auto is refused while the kill switch is set; a failed r1 sets the");
  puts("     kill switch and keeps the guard file");
  /* /data/lpz/fsr_copy_noauto: the trigger files alone, as c5 */
  g_ca.st = -1; touch(ca_noauto); tick(2, 1); MUST("off ("); MUST("the trigger files only"); assert(g_ca_manual);
  g_ca_manual = 0;
  remove(ca_guard); remove(ca_noauto); remove(ca_auto);
  puts("PASS c6 noauto: the old behaviour");
}
#endif

#if defined(TEST_FEED) && defined(FSR_FG_WAIT)
/* ---- FSR_WAIT=1: frame generation held off until the copy is armed (gateinject.h). With frame generation off the
 * routine runs LPZ's "game only" list: the ladder must still pass on what its own blocks write. ---- */
static char htext[4096], acc[1 << 20];
static const char *hold_tick(void) {
  FILE *log = tmpfile(); assert(log);
  fsr_fg_hold_tick(1, log, tick_t);
  rewind(log); size_t len = fread(htext, 1, sizeof htext - 1, log); htext[len] = 0; fclose(log);
  if (getenv("SHOW_LOG")) fputs(htext, stdout);
  return htext;
}
#define HMUST(s) do { if (!strstr(htext, s)) { fputs(htext, stderr); fprintf(stderr, "missing: %s\n", s); abort(); } } while (0)
static void ca_reset(void) {
  memset(&g_ca, 0, sizeof g_ca); g_ca.st = -1; g_ca_manual = 0;
  pub->cp.kill = 0; pub->cp.armed = 0; g_cp_level = 0; sim_menu = 0;
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  remove(ca_guard); remove(ca_noauto); remove(ca_auto);
}
static void until_armed(int max) {          /* seconds of steady calls; hold_tick after each, held until ARMED; acc: the log */
  acc[0] = 0;
  for (int i = 0; i < max && g_ca.st != FSR_CA_ARMED; i++) {
    tick(2, 1); strncat(acc, text, sizeof acc - strlen(acc) - 1);
    if (g_ca.st != FSR_CA_ARMED) { hold_tick(); assert(!htext[0] && st->fg_on == 0); }
  }
  assert(g_ca.st == FSR_CA_ARMED && pub->cp.armed == FSR_MK_RUN && !pub->cp.kill);
  memcpy(text, acc, strlen(acc) + 1);
}
static void test_wait(void) {
  sim_solo = 1; g_set.fg = 1; ca_reset(); g_fg_hold = -1; toasts = 0;
  /* pipe_publish writes pipe_kind, then calls apply_live: held before the copy's first tick */
  st->pipe_kind = FSR_MK_PIPE; st->fg_on = 1; apply_live(1); assert(st->fg_on == 0);
  tick(2, 0); MUST("auto: on; waiting for LPZ's mode guard");
  hold_tick(); HMUST("fsr: wait: t="); HMUST(": frame generation held off until the copy of the game's vectors is armed (the copy: waiting)");
  assert(st->fg_on == 0 && toasts == 1 && strstr(toast, "FSR Framegen: waiting for the game's motion vectors"));
  hold_tick(); assert(!htext[0] && toasts == 1);
  /* the whole ladder on "game only" lists: no FSR list, no history step */
  unsigned ft0 = ft_lists, so0 = solo_lists; uint32_t hist0 = st->hist;
  until_armed(80);
  MUST("auto: s1 passed"); MUST("auto: s10 passed"); MUST("auto: r1 passed"); MUST("auto: r10 passed"); MUST("auto: c1 passed");
  MUST("auto: c10 passed"); MUST("ARMED (continuous)"); assert(!HAS("FAIL") && !HAS("INCOMPLETE") && g_cp_level == 6);
  assert(ft_lists == ft0 && solo_lists > so0 + 100 && st->hist == hist0);
  printf("PASS FSR_WAIT ladder: s1 s10 r1 r10 c1 c10 run passed with frame generation held off: %u \"game only\" lists, no FSR list\n",
         solo_lists - so0);
  hold_tick(); HMUST(": frame generation on: the copy is armed");
  assert(st->fg_on == 1 && toasts == 2 && strstr(toast, "FSR Framegen: motion vectors ready - frame generation ON"));
  unsigned so1 = solo_lists; frames(10); assert(ft_lists == ft0 + 10 && solo_lists == so1);
  /* a pause after arming (no upscaler calls): still armed, frame generation stays on (FSR_GATE shows the current frame) */
  sim_menu = 1; ticks(3, 5, 1); sim_menu = 0; hold_tick(); assert(!htext[0] && st->fg_on == 1 && g_ca.st == FSR_CA_ARMED);
  puts("PASS FSR_WAIT: held (log line, toast) from the sequence's publication until ARMED, then on (line, toast); FSR lists");
  puts("     only from then on; a pause after arming changes nothing");
  /* another mode and back: never held there; held again at once by the publication's apply_live, until armed again */
  { FILE *lg = tmpfile(); assert(lg); fsr_copy_leave(1, lg, tick_t); fclose(lg); }
  assert(g_ca.st == FSR_CA_WAIT);
  st->pipe_kind = 9; apply_live(1); assert(st->fg_on == 1);
  tick(2, 1); hold_tick(); assert(!htext[0] && st->fg_on == 1);
  st->pipe_kind = FSR_MK_PIPE; apply_live(1); assert(st->fg_on == 0);
  hold_tick(); HMUST("held off until the copy of the game's vectors is armed (the copy: waiting)"); assert(st->fg_on == 0 && toasts == 3);
  ft0 = ft_lists; until_armed(80); assert(ft_lists == ft0 && !HAS("FAIL"));
  hold_tick(); HMUST(": frame generation on: the copy is armed"); assert(st->fg_on == 1 && toasts == 4);
  puts("PASS FSR_WAIT mode change: another mode is never held; back in FSR held at once, armed again, then on");
  /* the kill switch: off for good, frame generation stays off in this mode */
  run_req("off"); tick(2, 1); MUST("the kill switch is set: off"); assert(g_ca.st == FSR_CA_OFF);
  hold_tick(); HMUST("the copy of the game's vectors is off: frame generation stays off in this mode");
  assert(st->fg_on == 0 && toasts == 5 && strstr(toast, "the copy of the motion vectors is off - frame generation stays off"));
  ft0 = ft_lists; frames(10); assert(ft_lists == ft0);
  /* the guard file of an attempt that did not finish: never armed, never on */
  ca_reset(); g_fg_hold = -1; touch(ca_guard); apply_live(1); assert(st->fg_on == 0);
  tick(2, 1); MUST("NOT arming:"); hold_tick(); HMUST("frame generation stays off in this mode"); assert(st->fg_on == 0);
  ticks(6, 2, 1); hold_tick(); assert(!htext[0] && st->fg_on == 0 && g_ca.st == FSR_CA_OFF);
  /* the upscaler hook not installed: nothing will ever arm the copy, so off, not waiting */
  ca_reset(); g_fg_hold = -1; g_fsr_up = 0; apply_live(1); assert(st->fg_on == 0);
  tick(2, 1); hold_tick(); HMUST("the upscaler hook is not installed (its line above says why)"); assert(st->fg_on == 0 && g_fg_hold == 2);
  g_fsr_up = 1;
  /* the user's frame generation off: lines, no toast */
  ca_reset(); g_fg_hold = -1; g_set.fg = 0; unsigned t0 = toasts;
  apply_live(1); tick(2, 0); hold_tick(); HMUST("held off until"); assert(st->fg_on == 0 && toasts == t0); g_set.fg = 1;
  /* fsr_copy_noauto: the trigger files alone, nothing waited for (as before FSR_WAIT) */
  ca_reset(); g_fg_hold = -1; touch(ca_noauto); tick(2, 1); MUST("the trigger files only"); assert(g_ca_manual);
  apply_live(1); assert(st->fg_on == 1); hold_tick(); assert(!htext[0] && st->fg_on == 1);
  puts("PASS FSR_WAIT off: the kill switch, the guard file and a hook not installed keep frame generation off (line, toast); the user's own");
  puts("     setting off: no toast; fsr_copy_noauto: not held");
  /* FSR_GATE's report: differences of the GPU's counters, from whatever the memory held, across a wrap */
  { uint32_t *c = (uint32_t *)(lp_img_addr(FSR_CP_CTL_IMG) + FSR_CP_GATE); c[0] = 0xfffffff0u; c[1] = 7; c[2] = 0xfffffffeu;
    FILE *lg = tmpfile(); assert(lg);
    fsr_gate_report(1, lg); c[0] += 300; c[1] += 25; c[2] += 4; fsr_gate_report(1, lg);
    rewind(lg); size_t len = fread(text, 1, sizeof text - 1, lg); text[len] = 0; fclose(lg);
#ifdef FSR_CUT
    MUST("fsr: gate: 300 lists ran the gate, 25 of them without a fresh copy: the current frame shown there; "
         "4 at a camera cut (the newest copy's reset byte): the current frame shown there too\n");
#else
    MUST("fsr: gate: 300 lists ran the gate, 25 of them without a fresh copy: the current frame shown there\n");
#endif
    const char *p = strstr(text, "fsr: gate:"); assert(p && !strstr(p + 1, "fsr: gate:")); }
#ifdef FSR_MVCHECK
  /* FSR_MVCHECK's line: the invalid lists as a difference (across the wrap), the largest count only with its tag, never
   * written by the injector */
  { uint32_t *c = (uint32_t *)(lp_img_addr(FSR_CP_CTL_IMG) + FSR_CP_GATE), keep[6];
    memset(&g_gate, 0, sizeof g_gate);                                    /* a first read again: it sets the base */
    c[3] = 0xfffffffeu; c[4] = 0xffffffffu; c[5] = 0x12345678u;          /* what the memory held: no tag */
    FILE *lg = tmpfile(); assert(lg);
    fsr_gate_report(1, lg); c[3] += 3; memcpy(keep, c, sizeof keep); fsr_gate_report(1, lg);
    assert(!memcmp(keep, c, sizeof keep));                                /* read only */
    c[4] = 70u | FSR_CP_MVTAG << 16; c[5] = 52u | 18u << 16; fsr_gate_report(1, lg);
    rewind(lg); size_t len = fread(text, 1, sizeof text - 1, lg); text[len] = 0; fclose(lg);
    MUST("fsr: mvcheck: 3 lists with invalid game vectors (52 or more of the copy's 46656 samples NaN, Inf or longer than "
         "4000 render px): the current frame shown there; the largest count of a list so far: none\n");
    MUST("fsr: mvcheck: 0 lists with invalid game vectors (52 or more of the copy's 46656 samples NaN, Inf or longer than "
         "4000 render px): the current frame shown there; the largest count of a list so far: 70 (52 NaN or Inf, 18 longer)\n");
    const char *p = strstr(text, "fsr: mvcheck:"); assert(p && strstr(p + 1, "fsr: mvcheck:") && !strstr(strstr(p + 1, "fsr: mvcheck:") + 1, "fsr: mvcheck:")); }
  puts("PASS FSR_MVCHECK report: the invalid lists as a difference from the first read on (across the wrap), the largest count");
  puts("     only with its tag (\"none\" before), the control area only read");
#endif
#ifdef FSR_CUT
  puts("PASS FSR_GATE report: the first read sets the base, the next one says the differences (across the counters' wrap),");
  puts("     FSR_CUT's third counter (the lists at a camera cut) in the same line");
#else
  puts("PASS FSR_GATE report: the first read sets the base, the next one says the differences (across the counters' wrap)");
#endif
  /* the cut probe (read-only): the reset byte (+0x3d) and field-of-view jumps (+0x48) of the published input blocks */
  { memset(&g_cut, 0, sizeof g_cut); pub->seq = 2;
    const float fv[] = {0.80f, 0.81f, 0.81f, 0.50f, 0.50f}; const uint8_t rb[] = {0, 0, 1, 0, 0}; uint32_t b;
    FILE *lg = tmpfile(); assert(lg);
    pub->calls = 100; pub->in[7] = 0; memcpy(&b, &fv[0], 4); pub->in[9] = b; fsr_cut_sample(1); fsr_cut_report(lg);   /* the base */
    for (int i = 0; i < 5; i++) {
      pub->calls = 101 + (uint64_t)i; pub->in[7] = (uint64_t)rb[i] << 40 | 0xff; memcpy(&b, &fv[i], 4); pub->in[9] = 0x3f000000ull << 32 | b;
      fsr_cut_sample(1); fsr_cut_sample(1);                                   /* read twice: one call */
    }
    pub->seq = 3; pub->calls = 106; pub->in[7] = 1ull << 40; fsr_cut_sample(1); pub->seq = 4;   /* the routine writing: not read */
    pub->calls = 110; pub->in[7] = 0; b = 0x3f666666u; pub->in[9] = b; fsr_cut_sample(1);   /* 0.9 after a gap: no jump judged */
    fsr_cut_report(lg);
    rewind(lg); size_t len = fread(text, 1, sizeof text - 1, lg); text[len] = 0; fclose(lg);
    if (getenv("SHOW_LOG")) fputs(text, stdout);
    MUST("fsr: cut: 10 upscaler calls, 6 seen: 1 with the reset byte (+0x3d) set, 1 field-of-view jumps over 0.05 rad (the largest change 0.310)\n");
    MUST("fsr: cut:   call 103: reset byte 0x1, field of view 0.810 -> 0.810\n");
    MUST("fsr: cut:   call 104: reset byte 0, field of view 0.810 -> 0.500\n");
    assert(!strstr(text, "call 106") && !strstr(text, "call 110")); }
  puts("PASS FSR_GATE cut probe: calls with the reset byte and field-of-view jumps between consecutive calls counted and named;");
  puts("     a call read twice counts once, one read while the routine writes not at all, a jump across a gap not judged");
  ca_reset(); sim_solo = 0; st->pipe_kind = FSR_MK_PIPE; st->fg_on = 0;
}
#endif

#ifdef FSR_RES_TOGGLE
static int count(const char *hay, const char *needle) { int n = 0; for (const char *p = hay; (p = strstr(p, needle)); p++) n++; return n; }
static void test_res(void) {
  sim_solo = 1; g_set.fg = 1; st->pipe_kind = FSR_MK_PIPE;
  /* boot3's fix not found (resinject.h, fsr_res_choose): the copy never arms, frame generation stays off, fsr_copy_auto refused */
  ca_reset(); g_fg_hold = -1; g_fsr_res_known = 0; g_fsr_res = &FSR_RES_SEQ[0];
  apply_live(1); assert(st->fg_on == 0);
  tick(2, 1); MUST("fsr: copy: auto: NOT arming: the game's render resolution is not known"); assert(g_ca.st == FSR_CA_OFF);
  hold_tick(); HMUST("frame generation stays off in this mode"); assert(st->fg_on == 0);
  ticks(8, 2, 1); assert(!HAS("auto: s1") && !pub->cp.armed && g_ca.st == FSR_CA_OFF);
  touch(ca_auto); tick(2, 1); MUST("fsr_copy_auto refused: the game's render resolution is not known");
  assert(!exists(ca_auto) && !pub->cp.armed && g_ca.st == FSR_CA_OFF);
  hold_tick(); assert(st->fg_on == 0);
  puts("PASS FSR_RES_PCT=toggle unknown: the copy never arms (said), fsr_copy_auto refused, frame generation off");
  /* boot3 set 50%, the game hands vectors of 2304x1296: never steady, said once with a toast, frame generation held */
  ca_reset(); g_fg_hold = -1; g_fsr_res_known = 1; g_fsr_res = &FSR_RES_SEQ[1];
  apply_live(1); assert(st->fg_on == 0);
  unsigned t0 = toasts;
  ticks(4, 2, 1); assert(!HAS("fsr: res:") && toasts == t0);          /* not before five seconds of such calls */
  sim_menu = 1; ticks(3, 2, 1); sim_menu = 0;                           /* a pause in between: no calls, the count kept */
  ticks(8, 2, 1);
  MUST("fsr: res: the game hands its upscaler motion vectors of 2304x1296, this session runs the 50% sequence (1920x1080, chosen by "
       "boot3's TAA2U fix): frame generation stays off until the game is started again");
  assert(count(text, "fsr: res:") == 1 && !HAS("auto: s1") && !pub->cp.armed && g_ca.st != FSR_CA_ARMED);
  assert(toasts == t0 + 1 && strstr(toast, "the game renders at another size than this session was set up for"));
  ticks(5, 2, 1); assert(!HAS("fsr: res:") && !pub->cp.armed);
  hold_tick(); assert(st->fg_on == 0);
  /* the copy pass' own check refuses that descriptor too (the ladder's manual trigger) */
  { FILE *lg = tmpfile(); assert(lg); struct mh_state s = *st; sim = 1; int d = fsr_cp_desc(1, lg, &s); sim = 0;
    rewind(lg); size_t len = fread(text, 1, sizeof text - 1, lg); text[len] = 0; fclose(lg);
    assert(d == -1); MUST("fsr: copy: refused: the motion vector texture is 2304x1296 format 29, this session's sequence copies "
                          "1920x1080 format 29 (res_pct=50)"); }
  puts("PASS FSR_RES_PCT=toggle 50% chosen, 60% handed: never armed, said once (a toast) after 5 s of such calls (a pause");
  puts("     in between does not reset the count), the copy's check refuses it,");
  puts("     frame generation held");
  /* 60% chosen and handed: armed as in every build */
  ca_reset(); g_fg_hold = -1; g_fsr_res = &FSR_RES_SEQ[0]; apply_live(1); assert(st->fg_on == 0);
  tick(2, 0); hold_tick(); HMUST("held off until the copy of the game's vectors is armed (the copy: waiting)");
  until_armed(80); MUST("ARMED (continuous)"); assert(!HAS("FAIL") && !HAS("fsr: res:"));
  hold_tick(); HMUST(": frame generation on: the copy is armed"); assert(st->fg_on == 1);
  puts("PASS FSR_RES_PCT=toggle 60% chosen and handed: the ladder passes, ARMED, frame generation on");
  ca_reset(); sim_solo = 0; st->pipe_kind = FSR_MK_PIPE; st->fg_on = 0;
}
#endif

#ifdef TEST_FEED
/* FSR_PROF's record layout: lsfg_build.h writes the GPU clock after pass i at mark + 0x400 + 8 i, LPZ the list's start
 * at mark + 0x200 and its end at mark + 0x210. Lists made here by hand: a pass of another history variant keeps a clock
 * of an earlier list (not counted), a list read twice counts once, a list torn by the next one is not counted. */
static struct lp_pass PROF_PASSES[5];
static void prof_list(uint64_t start, const uint64_t *c, int n, uint64_t end) {
  uint64_t mk = g_va + 0x80000;
  for (int i = 0; i < n; i++) if (c[i]) *(uint64_t *)(mk + 0x400 + 8 * i) = c[i];
  *(uint64_t *)(mk + 0x200) = start; *(uint64_t *)(mk + 0x210) = end;
}
static void test_prof(void) {
  snprintf(prof_trigger, sizeof prof_trigger, "/tmp/test-cphook-%d-prof", (int)getpid());
  snprintf(prof_out, sizeof prof_out, "/tmp/test-cphook-%d-prof.txt", (int)getpid());
  struct lp_pipe pf = FT; pf.passes = PROF_PASSES; pf.npasses = 5;
  const struct lp_pipe *was = g_lp; g_lp = &pf;
  int sim0 = sim; sim = 0;
  struct mh_state s = *st;
  char text[4096] = {0}; FILE *f = fmemopen(text, sizeof text - 1, "w"); setvbuf(f, NULL, _IONBF, 0);
  fsr_prof_tick(f); assert(!g_fsr_prof_state.on);                            /* no trigger: nothing */
  touch(prof_trigger); fsr_prof_tick(f); assert(g_fsr_prof_state.on && !exists(prof_trigger));
  MUST("fsr: prof: started (200 lists, 5 passes in the sequence)");
  uint64_t c0[5] = {1100, 1300, 0, 0, 0}; prof_list(1000, c0, 5, 2000);
  uint64_t c[5] = {0};
  for (unsigned l = 0; l < 200; l++) {                           /* 100 MHz: 100000 ticks a millisecond */
    uint64_t b = 1000000ull * (l + 1), x = l == 7 ? 20000 : 0;
    c[0] = b + 10000; c[1] = b + 30000; c[2] = l % 3 == 0 ? b + 40000 : 0; c[3] = b + 60000; c[4] = b + 90000 + x;
    if (l % 3) *(uint64_t *)(g_va + 0x80000 + 0x400 + 16) = b - 500000;   /* pass 2 ran in an earlier list only */
    prof_list(b, c, 5, b + 100000 + x);
    fsr_prof_sample(0, &s);
    if (l == 3) { fsr_prof_sample(0, &s); assert(g_fsr_prof_state.lists == 4); }   /* read twice: once */
    if (l == 5) {                                                       /* torn: the end older than the start */
      prof_list(b + 500000, c, 5, b + 400000); fsr_prof_sample(0, &s); assert(g_fsr_prof_state.lists == 6); prof_list(b, c, 5, b + 100000);
    }
  }
  assert(g_fsr_prof_state.lists == 200); fsr_prof_tick(f); assert(!g_fsr_prof_state.on);
  MUST("fsr: prof: "); MUST(prof_out); MUST(": 200 lists, list 1.001 ms mean (1.200 max), the passes' share 0.901 ms");
  char out[2048] = {0}; FILE *o = fopen(prof_out, "r"); assert(o); size_t got = fread(out, 1, sizeof out - 1, o); fclose(o); (void)got;
  /* pass 3's time is from pass 2's clock where pass 2 ran in the list, else from pass 1's */
  const char *want[] = {"\npass 0 200 0.1000 0.1000\n", "\npass 1 200 0.2000 0.2000\n", "\npass 2 67 0.1000 0.1000\n",
                        "\npass 3 200 0.2665 0.3000\n", "\npass 4 200 0.3010 0.5000\n", "\ntotal 200 1.0010 1.2000\n",
                        "\nsum_of_passes_per_list 0.9010\n"};
  for (unsigned k = 0; k < sizeof want / sizeof *want; k++) if (!strstr(out, want[k])) { fputs(out, stderr); fprintf(stderr, "missing: %s", want[k] + 1); abort(); }
  printf("%s", out);
  puts("PASS c6 profile: clocks at mark + 0x400 + 8 i between the list's start (+0x200) and end (+0x210); a pass of another history");
  puts("     variant (an older clock) not counted, a list read twice counted once, a torn list not counted; the file as above");
  remove(prof_out);
  fclose(f); g_lp = was; sim = sim0;
}
#endif

int main(int argc, char **argv) {
  assert(argc == 2 || argc == 3);
  assert(sysconf(_SC_PAGESIZE) == PAGE);
  setvbuf(stdout, NULL, _IONBF, 0);
  void *hook_page = map_at(FSR_HOOK_ADDR), *apply_page = map_at(FSR_UP_APPLY);
  assert(FSR_PUB_ADDR / PAGE == MH_STATE_ADDR / PAGE && (FSR_HOOK_ADDR + FSR_HOOK_MAX - 1) / PAGE == FSR_HOOK_ADDR / PAGE);
  map_at(MH_STATE_ADDR);
  const uint8_t jmp[] = {0xff, 0x25, 0, 0, 0, 0};
  const apply_fn target = fake_apply;
  memcpy((void *)FSR_UP_APPLY, jmp, sizeof jmp);
  memcpy((void *)(FSR_UP_APPLY + sizeof jmp), &target, sizeof target);
  assert(mprotect(apply_page, PAGE, PROT_READ | PROT_EXEC) == 0);
  /* LPZ's allocation: 2 MiB aligned, below 4 GiB of its own high bits (the tables' 32-bit pointers) */
  alloc = mmap((void *)0x300000000ULL, ALLOC, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
  assert(alloc == (void *)0x300000000ULL);
  g_va = (uintptr_t)alloc;
  for (int i = 0; i < WORKERS; i++) {
    workers[i] = mmap(NULL, CTX_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    chunks[i] = mmap(NULL, CHUNK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(workers[i] != MAP_FAILED && chunks[i] != MAP_FAILED);
    select_worker(i); reset_chunk();
  }
  fake_tls.self = (uintptr_t)&fake_tls.self;
  /* apply's input: +0x28 the motion vector object, then +8, +0x28, +0x18 to the descriptor (as the default hook reads) */
  uint64_t *chain = (uint64_t *)(alloc + 0x1e0000);
  desc_now = (uint32_t *)(alloc + 0x1e0100);
  uint64_t tex = (uint64_t)alloc + TEX_OFF;
  const uint32_t D[8] = {(uint32_t)(tex >> 8), (uint32_t)((tex >> 40) & 0xff) | (29u << 20) | (3u << 30), 0x23fu | (1295u << 14), 0x90000000u, 0, 0, 0, 0};
  memcpy(desc_now, D, 32);
  chain[1] = (uintptr_t)(chain + 8); chain[8 + 5] = (uintptr_t)(chain + 16); chain[16 + 3] = (uintptr_t)desc_now;
  for (int i = 0; i < 22; i++) in[i] = 0x1000 * (uint64_t)i + 7;
  in[5] = (uintptr_t)chain;
  st->magic = MH_MAGIC; st->stage = 5; st->va = g_va; st->size = ALLOC; st->pipe_kind = FSR_MK_PIPE; st->hist = 0x10001; st->calls = 500;
  for (unsigned i = 0; i < 0x400; i++) reg[i] = 0x9e3779b9u * (i + 1);       /* the game's compute state */

  assert(sizeof BLOB == 4425 && FSR_HOOK_ADDR == 0x936B749ULL && FSR_HOOK_MAX == 0x4B7ULL);
  install(argv[1], hook_page, FSR_HOOK_ADDR, FSR_HOOK_MAX);
  check_xom();
  select_worker(0); reset_chunk();
  assert(one_call() == 0 && pub->calls == 1 && pub->seq == 2 && !memcmp((const void *)pub->in, in, sizeof in));
  assert(!pub->cp.n && !refused_total());
  puts("PASS execute-only routine at 0x936b750, six arguments and RAX/RDX, input block published, unarmed: apply's words only");

  /* the injector's preparation without arming: the c blocks, published as fsr_copy publishes them */
  g_fsr_up = 1;
  struct mh_state s0 = *st;
  FILE *log = tmpfile(); assert(log);
  memcpy(g_fsr_hook[0], D, 32);
  assert(fsr_cp_desc(1, log, &s0) && rebuilds == 1);
  static uint32_t blk[FSR_CP_NSLOT][FSR_CP_MAXW]; uint16_t patch[FSR_CP_NSLOT][FSR_CP_NPATCH]; uint32_t nw = 0;
  for (int s = 0; s < (int)FSR_CP_NSLOT; s++) {
    nw = fsr_cp_build(blk[s], FSR_CP_C, s, patch[s]);
    memcpy((void *)(lp_img_addr(FSR_CP_CTL_IMG) + FSR_CP_BLK + s * FSR_CP_BLK_SZ), blk[s], 4 * nw);
  }
  assert(nw <= FSR_CP_MAXW);
  uint64_t ctl = lp_img_addr(FSR_CP_CTL_IMG);
  gpu_slots = ctl + FSR_CP_GPU;
  fsr_cp_pairs_init((void *)(ctl + FSR_CP_PAIRS));        /* the restore's tables: the register offsets */
  memcpy(pub->cp.patch, patch[0], sizeof patch[0]); memcpy(pub->cp.desc, D, 32);
  pub->cp.nwords = nw; pub->cp.ctl = ctl; pub->cp.va = g_va;
#define ARM(n) (pub->cp.armed = (n))
  /* armed for one: exactly the block of slot 1 with n = 1 behind apply's words, `up` past it, the record; executed by
   * the GPU: the copy ran with the copy's registers, and every register is the game's again afterwards */
  ARM(1);
  select_worker(0); reset_chunk(); gpu_at[0] = cb[2];
  uint64_t up0 = cb[2];
  const uint64_t in7 = in[7];
  in[7] = in7 | 1ull << 40;              /* the call of a camera cut: the reset byte (+0x3d) set */
  assert(one_call() == (long)nw);
  const uint32_t *got = (const uint32_t *)(up0 + 4 * APPLY_WORDS);
  for (uint32_t i = 0; i < nw; i++) {
    uint32_t want = blk[1][i];
    for (int j = 0; j < (int)FSR_CP_NPATCH; j++) if (patch[1][j] == i) want = 1;
    if (got[i] != want) { fprintf(stderr, "word %u: %08x, want %08x\n", i, got[i], want); abort(); }
  }
  const struct fsr_cp_rec *rec = (const void *)(ctl + FSR_CP_REC + 1 * sizeof *rec);
  assert(rec->n == 1 && rec->hist == st->hist && rec->flips == st->calls && rec->ctx == (uintptr_t)ctx && rec->up == up0 + 4 * APPLY_WORDS);
  assert(rec->at == (up0 + 4 * APPLY_WORDS - cb[0]) / 4 && rec->flags == 1);
#ifdef FSR_CUT
  assert(rec->pad[0] == in[7] && (uint8_t)(rec->pad[0] >> 40) == 1 && !rec->pad[1] && !rec->pad[2]);   /* FSR_CUT: the qword, byte 5 set */
#else
  assert(!rec->pad[0] && !rec->pad[1] && !rec->pad[2]);
#endif
  assert(pub->cp.armed == 0 && pub->cp.n == 1 && !refused_total() && !st->cap_req);
  assert(pub->cp.ret > (uintptr_t)call_hook && pub->cp.ret < (uintptr_t)call_hook + 0x200);
  ((uint32_t *)(alloc + TEX_OFF))[0] = 0x12345678;
  state_bad = 0; dispatches = 0; gpu_run(0);
  assert(!state_bad && dispatches == 3 && ours_dispatched == 1);
#ifdef TEST_FEED
  assert(*(uint32_t *)lp_img_addr(FSR_CP_IMG0) == 0x12345678 && *(uint32_t *)lp_img_addr(2) == 0);   /* slot 1 too into image 0 */
#else
  assert(*(uint32_t *)lp_img_addr(FSR_CP_IMG1) == 0x12345678 && *(uint32_t *)lp_img_addr(FSR_CP_IMG0) == 0);
#endif
  const struct fsr_cp_gpu *g1 = (const void *)(ctl + FSR_CP_GPU + sizeof *g1);
  assert(g1->tag == ((uint64_t)(FSR_CP_TAG | 1) << 32 | 1) && g1->sync == 1 && g1->c1 > g1->c0);
  assert(tags_written == 1 && !tags_rec_bad);   /* the record was complete (with the reset byte, FSR_CUT) when the tag was written */
  in[7] = in7;
  assert(one_call() == 0 && pub->cp.n == 1);
  puts("PASS armed for one: the exact block of slot 1 with n patched in after apply's words, record; on the GPU the copy ran with");
#ifdef TEST_FEED
  puts("     its registers into image 0 (the feed: one image for both slots), then every compute register was the game's again;");
  puts("     tag and sync in slot 1's place; then pass-through");
#else
  puts("     its registers into image 1, then every compute register was the game's again; tag and sync; then pass-through");
#endif

  /* every refusal leaves the chunk as apply left it and keeps the arming */
  select_worker(1);
  ARM(1);
#define REFUSE(what, why, setup, undo) do { reset_chunk(); setup; uint32_t r0 = pub->cp.refused[why]; uint64_t u = cb[2]; long got_ = one_call(); undo; \
    if (got_ != 0 || pub->cp.refused[why] != r0 + 1 || pub->cp.armed != 1 || pub->cp.n != 1) { fprintf(stderr, "%s: got %ld\n", what, got_); abort(); } \
    assert(cb[2] == u + 4 * APPLY_WORDS || !cb[2]); } while (0)
  REFUSE("grow routine", FSR_CP_LIVE, cb[4] = 0x6546c0, (void)0);
  REFUSE("grow argument", FSR_CP_LIVE, cb[5] = (uintptr_t)workers[2], (void)0);
  REFUSE("flags bit 0", FSR_CP_LIVE, *(uint64_t *)(ctx + FSR_CTX_FLAGS) = 0x8000, (void)0);
  REFUSE("up unaligned", FSR_CP_LIVE, cb[2] += 2, (void)0);
  REFUSE("down below up", FSR_CP_LIVE, cb[3] = cb[2] + 16, (void)0);
  { reset_chunk(); kick_on_apply = 1; uint32_t r0 = pub->cp.refused[FSR_CP_LIVE]; call_hook(); kick_on_apply = 0;
    assert(pub->cp.refused[FSR_CP_LIVE] == r0 + 1 && !cb[2] && pub->cp.armed == 1); }
  REFUSE("context changed", FSR_CP_CTX, swap_tls = 3, (swap_tls = 0, select_worker(1)));
  REFUSE("context slot empty", FSR_CP_CTX, fake_tls.slot = 0x8, fake_tls.slot = (uintptr_t)ctx);
  uint64_t need = 4ull * (nw + FSR_CP_MARGIN + 4);
  REFUSE("one dword short", FSR_CP_SPACE, cb[3] = cb[2] + 4 * APPLY_WORDS + need + 0x40 - 4, (void)0);
  REFUSE("reserved words", FSR_CP_SPACE, cb[6] = 0x4000, (void)0);
  REFUSE("LPZ stage", FSR_CP_STATE, st->stage = 3, st->stage = 5);
  REFUSE("LPZ stop request", FSR_CP_STATE, st->req_stop = 1, st->req_stop = 0);
  REFUSE("LPZ mode", FSR_CP_STATE, st->pipe_kind = 9, st->pipe_kind = FSR_MK_PIPE);
  REFUSE("LPZ allocation moved", FSR_CP_STATE, st->va += 0x200000, st->va -= 0x200000);
  REFUSE("no allocation published", FSR_CP_STATE, pub->cp.va = 0, pub->cp.va = g_va);
  REFUSE("control area outside", FSR_CP_STATE, pub->cp.ctl = g_va + ALLOC, pub->cp.ctl = ctl);
  REFUSE("control area unaligned", FSR_CP_STATE, pub->cp.ctl = ctl + 0x100, pub->cp.ctl = ctl);
  REFUSE("block of 0 words", FSR_CP_STATE, pub->cp.nwords = 0, pub->cp.nwords = nw);
  REFUSE("block too long", FSR_CP_STATE, pub->cp.nwords = FSR_CP_MAXW + 1, pub->cp.nwords = nw);
  REFUSE("LPZ magic", FSR_CP_STATE, st->magic = 0, st->magic = MH_MAGIC);
  REFUSE("another descriptor", FSR_CP_DESC, desc_now[0]++, desc_now[0]--);
  REFUSE("descriptor size", FSR_CP_DESC, desc_now[2] ^= 1, desc_now[2] ^= 1);
  REFUSE("no descriptor", FSR_CP_DESC, chain[16 + 3] = 0, chain[16 + 3] = (uintptr_t)desc_now);
  reset_chunk(); cb[3] = cb[2] + 4 * APPLY_WORDS + need + 0x40;
  pub->cp.cap = 1;
  assert(one_call() == (long)nw && pub->cp.n == 2 && pub->cp.armed == 0 && st->cap_req == 1 && pub->cp.cap == 0);
  st->cap_req = 0;
  puts("PASS refusals by reason, chunk untouched and arming kept: not recording (grow, argument, flags, pointers, kicked),");
  puts("     context changed or empty, space one dword short / reserved words, LPZ not live, control area or block out of");
  puts("     bounds, another / resized / no descriptor; exact space appends; a capture request reaches LPZ once");

  /* kill switch: pure pass-through, even armed and with a context the routine would refuse */
  ARM(FSR_MK_RUN); pub->cp.kill = 1;
  uint32_t total = refused_total(), calls = (uint32_t)pub->calls;
  reset_chunk(); cb[4] = 0; assert(one_call() == 0);
  reset_chunk(); assert(one_call() == 0);
  assert(refused_total() == total && pub->cp.n == 2 && pub->calls == calls + 2);
  pub->cp.kill = 0;
  reset_chunk(); assert(one_call() == (long)nw && pub->cp.n == 3 && pub->cp.armed == FSR_MK_RUN);
  ARM(0);
  puts("PASS kill switch: the routine jumps to apply (no check counted, nothing appended); continuous arming does not count down");

  /* FSR_CUT: the record ring. Append 4 is a cut's call (the reset byte set): its record 4 holds the qword; the next 32
   * appends are not, and the 32nd of them (n = 36) writes record 4 again, the byte clear: a record 32 appends old no
   * longer says "cut". Without FSR_CUT every record's pad stays 0. */
  {
    const uint64_t in7 = in[7];
    const struct fsr_cp_rec *r4 = (const void *)(ctl + FSR_CP_REC + 4 * sizeof *r4);
    ARM(FSR_MK_RUN);
    in[7] = in7 | 0x80ull << 40; reset_chunk(); assert(one_call() == (long)nw && pub->cp.n == 4);
    in[7] = in7;
#ifdef FSR_CUT
    assert(r4->n == 4 && r4->pad[0] == (in7 | 0x80ull << 40));
#else
    assert(r4->n == 4 && !r4->pad[0]);
#endif
    for (uint32_t k = 5; k <= 36; k++) {
      reset_chunk(); assert(one_call() == (long)nw && pub->cp.n == k);
      const struct fsr_cp_rec *r = (const void *)(ctl + FSR_CP_REC + (k % FSR_CP_NREC) * sizeof *r);
#ifdef FSR_CUT
      assert(r->n == k && r->pad[0] == in7 && !(uint8_t)(r->pad[0] >> 40));
      if (k < 36) assert(r4->n == 4 && (uint8_t)(r4->pad[0] >> 40) == 0x80);
#else
      assert(r->n == k && !r->pad[0]);
#endif
    }
    assert(r4->n == 36 && !(uint8_t)(r4->pad[0] >> 40));
    ARM(0);
  }
#ifdef FSR_CUT
  puts("PASS FSR_CUT record ring: a cut's append keeps the input's qword +0x38 (the reset byte) in record n % 32, the 32 appends");
  puts("     after it hold the byte clear, and the 32nd of them writes that record again: n 36, the byte clear");
#else
  puts("PASS record ring without FSR_CUT: 33 appends, every record's pad 0");
#endif

  /* the injector, from the trigger files' requests: the ladder, every stage judged from what the GPU wrote */
  fclose(log);
  fsr_cp_reset(1);
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  run_req("r1"); MUST("refused: r1 needs s10 to have passed first");
  run_req("c1"); MUST("refused: c1 needs r10 to have passed first");
  run_req("s1"); MUST("s1 armed: stage s"); MUST("summary: 1 appended, 1 executed once, 0 more than once, 0 not seen; words read back as built 1, not as built 0");
  MUST(": PASS"); MUST("the 122 dwords before the first insert, packets from dword 102 (opcode and length): 76(6) 15(5) 76(4) 15(5)"); MUST("that S1 holds: 4 equal, 0 different");
  MUST("USER_DATA_2"); MUST("S1 4b19e6f8"); MUST("first list to have it: next flip 1");
  run_req("s10"); MUST("summary: 10 appended, 10 executed once"); MUST(": PASS");
  uint32_t od0 = ours_dispatched;
  run_req("r1"); MUST("stage r"); MUST("S2 against the copy's values: 0 different; S3 against S1: 0 different"); MUST(": PASS");
  run_req("r10"); MUST("summary: 10 appended, 10 executed once"); MUST(": PASS");
  assert(!state_bad && ours_dispatched == od0);
  run_req("cap"); MUST("refused: cap needs c1 to have passed first");
  uint32_t od = ours_dispatched;
  run_req("c1"); MUST("stage c"); MUST(": PASS"); assert(ours_dispatched == od + 1);
  run_req("c10"); MUST("summary: 10 appended, 10 executed once"); MUST("GPU time between the clocks"); MUST(": PASS");
  assert(ours_dispatched == od + 11 && !state_bad);
  { uint32_t n = pub->cp.n + 1; run_req("cap");
    MUST("cap: copy n="); MUST("the copy ran before the capture read the texture"); MUST("cap: files written"); assert(dumps == 1);
    const uint32_t *img = (const uint32_t *)lp_img_addr(n % 2 ? FSR_CP_IMG1 : FSR_CP_IMG0);
    assert(img[0] >= 0x3c003c00u && img[0] - 0x3c003c00u < frame); }
  run_req("run"); MUST("armed: stage c"); MUST("continuous"); MUST(": PASS"); MUST("still armed: fsr_copy_off ends it"); assert(pub->cp.armed == FSR_MK_RUN);
  run_req("run"); MUST("watching, armed continuous"); MUST(": PASS");
  sim_menu = 1; run_req("run"); sim_menu = 0; MUST("summary: 0 appended"); MUST("INCOMPLETE"); assert(!pub->cp.kill);
  run_req("off"); MUST("kill switch set (requested)"); MUST("off: kill 1, armed 0");
  run_req("s1"); MUST("refused: the kill switch is set");
  assert(!state_bad && !foreign);
  puts("PASS injector ladder: r1 and c1 refused before their stage, s1 s10 r1 r10 c1 c10 passed with every register check,");
  puts("     the span's user data equal to S1, cap: one copy before LPZ's capture and the files; run, watch, menu INCOMPLETE");
  puts("     (no kill), the kill switch and a request refused while it is set");

  /* the injector sees an append only after the game took the chunk back: nothing read, nothing failed, no kill; asked
   * again it passes. After c10 a single append (cap) no longer needs its words read. */
  pub->cp.kill = 0; g_cp_level = 0;
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  sim_late = 1; run_req("s1"); sim_late = 0;
  MUST("words at dword"); MUST("not read: seen too late"); MUST("not as built 0, seen too late to read 1"); MUST("INCOMPLETE (no append's words were read in time; nothing failed)");
  MUST("done (s1 incomplete"); assert(!pub->cp.kill && g_cp_level == 0 && !pub->cp.armed);
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  run_req("s1"); MUST("words read back as built 1, not as built 0, seen too late to read 0"); MUST(": PASS"); MUST("done (s1 passed)"); assert(g_cp_level == 1);
  g_cp_level = 6;
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  sim_late = 1; run_req("c1"); sim_late = 0; MUST("seen too late to read 1"); MUST(": PASS"); assert(!pub->cp.kill);
  /* a word that reads otherwise while the chunk is still the append's is a failure */
  g_cp_level = 0;
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  sim_scribble = 1; run_req("s1"); sim_scribble = 0;
  MUST("inserted word 7 reads"); MUST("NOT as built"); MUST("not as built 1"); MUST(": FAIL"); MUST("kill switch set (a check failed)"); assert(pub->cp.kill == 1);
  /* the ladder's register stages once more with a GPU that counts LOAD_SH_REG_INDEX in pairs */
  pub->cp.kill = 0; g_cp_level = 2; gpu_count_pairs = 1;
  for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  run_req("r1"); MUST("S2 against the copy's values: 0 different; S3 against S1: 0 different"); MUST(": PASS");
  run_req("r10"); MUST(": PASS"); run_req("c1"); MUST(": PASS"); run_req("c10"); MUST(": PASS");
  gpu_count_pairs = 0; assert(!state_bad && !pub->cp.kill);
  puts("PASS late and wrong words: a chunk reused before the injector reads it fails nothing (incomplete, asked again it");
  puts("     passes; after c10 it passes at once); a changed word read in time is a FAIL with the kill switch");

  /* what the checks catch: the restore ignored, a register that does not read back, an insert run twice or never; each sets the kill switch */
  struct { const char *req; int *fault; int val; const char *want; } F[] = {
    {"r1", &gpu_no_restore, 1, "S3 against S1: 25 different"}, {"r1", &gpu_mask_reg, 0xb858, "S2 against the copy's values: 1 different"},
    {"s1", &sim_replay, 1, "1 more than once"},
#ifdef TEST_FEED
    {"s10", &sim_drop, 2, "1 not seen"},       /* c6: one append not run while later ones ran is still a failure */
    {"c10", &sim_replay, 1, "more than once"},
#else
    {"s1", &sim_drop, 1, "1 not seen"}, {"c10", &sim_replay, 1, "more than once"}, {"run", &sim_drop, 1, "NOT executed within the window"},
#endif
  };
  for (unsigned k = 0; k < sizeof F / sizeof F[0]; k++) {
    pub->cp.kill = 0; pub->cp.armed = 0; g_cp_level = 6; sim_state_check = 0;
    for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
    *F[k].fault = F[k].val;
    run_req(F[k].req);
    *F[k].fault = 0; sim_state_check = 1;
    MUST(F[k].want); MUST(": FAIL"); MUST("kill switch set (a check failed)"); assert(pub->cp.kill == 1);
    if (k == 0) { assert(foreign); for (unsigned i = 0; i < 0x400; i++) reg[i] = 0x9e3779b9u * (i + 1); }   /* the harm it would do */
  }
  puts("PASS failures: restore ignored (S3), a register that reads back otherwise (S2), an insert run twice (s1, c10), never");
#ifdef TEST_FEED
  puts("     (s10: the first of ten, the others ran); each FAIL sets the kill switch");
  for (unsigned k = 0; k < 2; k++) {         /* c6: appends that did not run by the window's end (a pause): incomplete, no kill */
    pub->cp.kill = 0; pub->cp.armed = 0; g_cp_level = 6; sim_state_check = 0;
    for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
    sim_drop = 1; run_req(k ? "run" : "c1"); sim_drop = 0; sim_state_check = 1;
    MUST("did not run within it (the game paused?): incomplete, not failed"); MUST("INCOMPLETE"); assert(!pub->cp.kill);
    if (k) { assert(pub->cp.armed == FSR_MK_RUN); run_req("off"); }
  }
  puts("PASS c6: a single append (c1) or a whole continuous window (run) that did not run before the window ended:");
  puts("     incomplete, no kill switch");
#else
  puts("     (s1, and run outside the window's last appends); each FAIL sets the kill switch");
#endif

  /* run 34's race: a poll between the second clock and the tag of append n + 2 sees tag n with a new clock. It must not
   * count; a real second execution (sim_replay, above) still does. */
#define FRESH() do { pub->cp.kill = 0; pub->cp.armed = 0; for (int i_ = 0; i_ < WORKERS; i_++) gpu_at[i_] = 0; } while (0)
  FRESH(); g_cp_level = 6; gpu_split = 1; paused_seen = 0;
  run_req("c10"); MUST("summary: 10 appended, 10 executed once, 0 more than once, 0 not seen"); MUST(": PASS");
  unsigned seen_c10 = paused_seen;
  run_req("run"); MUST("0 more than once, 0 not seen"); MUST(": PASS");
  gpu_split = 0;
  assert(seen_c10 >= 8 && paused_seen > seen_c10 + 50 && !state_bad && !pub->cp.kill);
  printf("PASS the watcher's race: %u polls saw a block between its second clock and its tag (c10 %u), none counted as run\n", paused_seen, seen_c10);
  puts("     again (c10 and run PASS); an insert really run twice is still caught (above)");

  /* the end of a continuous window: appends not yet run there are not judged; with nothing left to judge it is incomplete */
  pub->cp.armed = 0; for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  sim_lag = 2; run_req("run"); sim_lag = 0;
  MUST("0 more than once, 0 not seen"); MUST("the last 3 appends of the window not judged"); MUST(": PASS"); assert(pub->cp.armed == FSR_MK_RUN);
  pub->cp.armed = 0; for (int i = 0; i < WORKERS; i++) gpu_at[i] = 0;
  sim_calls = 2; run_req("run"); sim_calls = -1;
  MUST("summary: 2 appended, 0 executed once"); MUST("the last 2 appends of the window not judged"); MUST("INCOMPLETE (no append to judge in the window");
  assert(!pub->cp.kill);
  puts("PASS a continuous window's last three appends: run two frames late on the GPU PASS (left out, said so); a window with");
  puts("     only two appends is INCOMPLETE, not PASS");

  /* fsr_copy_auto: the ladder and run, stage by stage; asked again: everything passed is skipped; a failure stops it */
  FRESH(); g_cp_level = 0;
  run_auto(); MUST("done (s1 passed)"); MUST("done (s10 passed)"); MUST("done (r1 passed)"); MUST("done (r10 passed)"); MUST("done (c1 passed)");
  MUST("done (c10 passed)"); MUST("done (run passed; still armed"); MUST("fsr: copy: done (auto passed; still armed: fsr_copy_off ends it)");
  assert(g_cp_level == 6 && pub->cp.armed == FSR_MK_RUN);
  run_auto(); MUST("auto: s1 passed before, skipped"); MUST("auto: c10 passed before, skipped"); MUST("watching, armed continuous");
  MUST("fsr: copy: done (auto passed; still armed");
  FRESH(); g_cp_level = 0; sim_menu = 1;
  run_auto(); sim_menu = 0;
  MUST("fsr: copy: auto: s1 again"); MUST("INCOMPLETE (fewer appends than asked for"); MUST("fsr: copy: done (auto stopped at s1: incomplete)"); assert(!pub->cp.kill);
  { const char *p = text; int k = 0; while ((p = strstr(p, "fsr: copy: auto: s1"))) { k++; p++; } assert(k == 1 + FSR_CP_AUTO_RETRY); }
  FRESH(); g_cp_level = 0; gpu_no_restore = 1; sim_state_check = 0;
  run_auto(); gpu_no_restore = 0; sim_state_check = 1;
  MUST("done (s10 passed)"); MUST("S3 against S1: 25 different"); MUST("fsr: copy: done (auto stopped at r1: FAILED)"); assert(pub->cp.kill == 1 && g_cp_level == 2);
  for (unsigned i = 0; i < 0x400; i++) reg[i] = 0x9e3779b9u * (i + 1);
  run_auto(); MUST("refused: the kill switch is set"); MUST("fsr: copy: done (auto stopped at r1: refused)");
  puts("PASS auto: s1 s10 r1 r10 c1 c10 run in one request; again: passed stages skipped, run watched; in the menu s1 asked");
  puts("     six times, then incomplete (no kill); a failing r1 stops it with the kill switch; with the kill switch it is refused");

#ifdef TEST_FEED
  test_auto();
  test_prof();
#endif
#if defined(TEST_FEED) && defined(FSR_FG_WAIT)
  test_wait();
#endif
#ifdef FSR_RES_TOGGLE
  test_res();
#endif
  printf("PASS the record before the tag: %u tags written by blocks on the simulated GPU, each with record n %% 32 complete%s\n",
         tags_written, tags_rec_bad ? "" : " (n and the pad)");
  if (tags_rec_bad) { fprintf(stderr, "%u tags written while their record did not hold n%s\n", tags_rec_bad,
#ifdef FSR_CUT
                              " and the input's qword"
#else
                              " (or its pad was not 0)"
#endif
                              ); abort(); }
  if (argc == 3) {
    install(argv[2], hook_page, 0x936B800ULL, 0x400);
    pub->calls = 0;
    select_worker(0); reset_chunk();
    unsigned long old_fs = 0;
    assert(fs_base(ARCH_GET_FS, (uintptr_t)&old_fs) == 0 && fs_base(ARCH_SET_FS, (uintptr_t)&fake_tls.self) == 0);
    ((apply_fn)0x936B800ULL)(1, 2, (uintptr_t)in, 4, 5, 6);
    assert(fs_base(ARCH_SET_FS, old_fs) == 0 && pub->calls == 1);
    puts("PASS default hook on the same execute-only mapping");
  }
  return 0;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux x86-64 host test for FSR_HOOK=acb: the real flat routine in an execute-only mapping at its address, a fake
 * apply, a fake sceAgcDriverSubmitAcb with the driver's queue table behind it and a "GPU" that executes the ACB, LPZ's
 * state and allocation, and the injector's side (upinject.h) running its ladder against a game thread. The routine
 * alone: six arguments, RAX:RDX and XMM0/XMM1 through, one submission per arm (from four threads at once too), every
 * refusal by reason, n in the ACB before the call and the record after it. The helpers (acbcheck.h): the ACB's words
 * and the entry checks. The ladder: a1 and a10 passing, and each failure it must catch.
 * cc -O2 -Wall -Wextra -Werror -fno-stack-protector -pthread -DFSR_HOOK_ACB -I<dir with the acb's uphook_bin.h> \
 *    tools/fsr/test-acbhook.c -o /tmp/test-acbhook && /tmp/test-acbhook acb.bin [default.bin]
 */
#define _GNU_SOURCE
#ifndef FSR_HOOK_ACB
#error "build with -DFSR_HOOK_ACB"
#endif
#include <assert.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "uphook.h"
#include "../../lpz/source/mihawk/state.h"

#define PAGE 0x1000
#define ALLOC 0x10000                    /* LPZ's allocation; the mark page at its start */
#define DRV 0x22000                      /* the fake driver: SubmitAcb at +0x1000, its queue table behind */
#define QUEUES 56
static uint8_t *alloc, *drv;
static uint64_t in[22];
static struct fsr_pub *const pub = (void *)FSR_PUB_ADDR;
static struct mh_state *const st = (void *)MH_STATE_ADDR;
static uint64_t fn_addr, table;          /* the fake SubmitAcb; its table (fn + FSR_AC_TABLE) */
static intptr_t sym_ret;                 /* what sym() resolves to */
static volatile int uploads, copyins_outside;

static int mapped(uint64_t addr, size_t size, const void *base, size_t len) {
  return addr >= (uintptr_t)base && addr - (uintptr_t)base <= len && size <= len - (addr - (uintptr_t)base);
}
static int kernel_proc_copyout(pid_t pid, uint64_t addr, void *dst, size_t size) {
  (void)pid;
  assert((addr & (PAGE - 1)) + size <= PAGE);
  if (!mapped(addr, size, (void *)MH_STATE_ADDR, PAGE) && !mapped(addr, size, alloc, ALLOC) && !mapped(addr, size, drv, DRV) &&
      !mapped(addr, size, (void *)(FSR_AC_IMPORT & ~0xfffULL), PAGE)) return -1;
  __atomic_thread_fence(__ATOMIC_SEQ_CST);
  memcpy(dst, (const void *)addr, size);
  return 0;
}
static int kernel_proc_copyin(pid_t pid, const void *src, uint64_t addr, size_t size) {
  (void)pid;
  /* the injector writes only the routine's block, and of that only the ACB's part; LPZ's allocation only by upload() */
  if (!mapped(addr, size, &pub->ac, sizeof pub->ac)) { copyins_outside++; return -1; }
  memcpy((void *)addr, src, size);
  __atomic_thread_fence(__ATOMIC_SEQ_CST);
  return 0;
}
static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  (void)pid; (void)f; (void)what;
  assert(mapped(va, len, alloc, ALLOC));
  assert(va == (uintptr_t)alloc + FSR_AC_AREA && len == FSR_AC_END);   /* the ACB area, whole, nothing else */
  memcpy((void *)va, src, len);
  uploads++;
  return 0;
}
static uint64_t kernel_proc_getlong(pid_t pid, uint64_t addr) { uint64_t v = 0; kernel_proc_copyout(pid, addr, &v, sizeof v); return v; }
static int write_code(pid_t pid, uint64_t addr, const void *src, size_t size) { (void)pid; (void)addr; (void)src; (void)size; return -1; }
static intptr_t sym(pid_t pid, const char *lib, const char *name) {
  (void)pid;
  assert(!strcmp(lib, "libSceAgcDriver.sprx") && !strcmp(name, "sceAgcDriverSubmitAcb"));
  return sym_ret;
}
static double g_tsc_mhz;
static uint64_t rd_tsc(void) { uint32_t lo, hi; __asm__ volatile("rdtsc" : "=a"(lo), "=d"(hi)); return ((uint64_t)hi << 32) | lo; }

static const uint8_t BLOB[1];
static uint32_t g_fsr_hook[4][8];
struct fake_pipe { uint64_t off_mark; };
static const struct fake_pipe FT = {0}, *g_lp = &FT, *const LP_PIPES[10] = {[9] = &FT};
#define LP_NPIPES 10
#define LP_NVAR 3
static char trigger[64];
#define FSR_AC_TRIGGER trigger
#define FSR_AC_STEP_MS 30
#define FSR_AC_WAIT_MS 400
static volatile int g_held;              /* the game stopped or closing, as main.c's guard would say */
#define FSR_GAME_HELD(pid) ((void)(pid), g_held)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#include "upinject.h"
#pragma GCC diagnostic pop

/* ---- apply and the call into the routine, in assembly: XMM0 and XMM1 as apply leaves them must reach the caller ---- */
static uint64_t args[6];
__attribute__((used)) uint64_t xmm_ret[4] = {0x1111111122222222, 0x3333333344444444, 0x5555555566666666, 0x7777777788888888};
__attribute__((used)) uint64_t xmm_after[4];
struct return_regs { uint64_t rax, rdx; };
typedef struct return_regs (*apply_fn)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
static volatile int apply_calls, apply_side;   /* apply_side: 1 the block's magic gone, 2 the kill switch set, during apply */
struct return_regs fake_apply_c(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f);
struct return_regs fake_apply_c(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  args[0] = a; args[1] = b; args[2] = c; args[3] = d; args[4] = e; args[5] = f;
  __atomic_fetch_add(&apply_calls, 1, __ATOMIC_RELAXED);
  if (apply_side == 1) ((struct fsr_pub *)FSR_PUB_ADDR)->magic = 0;
  if (apply_side == 2) ((struct fsr_pub *)FSR_PUB_ADDR)->ac.kill = 1;
  return (struct return_regs){0x1234, 0x5678};
}
struct return_regs fake_apply(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
struct return_regs hook_call_x(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
__asm__(".text\n"
        ".globl fake_apply\nfake_apply:\n"
        "  sub $8, %rsp\n  call fake_apply_c\n"
        "  movdqu xmm_ret(%rip), %xmm0\n  movdqu xmm_ret+16(%rip), %xmm1\n"
        "  add $8, %rsp\n  ret\n"
        ".globl hook_call_x\nhook_call_x:\n"
        "  sub $8, %rsp\n  mov $" "0x936B800" ", %eax\n  call *%rax\n"
        "  movdqu %xmm0, xmm_after(%rip)\n  movdqu %xmm1, xmm_after+16(%rip)\n"
        "  add $8, %rsp\n  ret\n");
_Static_assert(FSR_HOOK_ADDR == 0x936B800, "hook_call_x's address");
static void call_hook(void) {            /* one game frame's upscaler call, on this thread */
  memset(xmm_after, 0, sizeof xmm_after);
  struct return_regs r = hook_call_x(1, 2, (uintptr_t)in, 4, 5, 6);
  const uint64_t expected[] = {1, 2, (uintptr_t)in, 4, 5, 6};
  assert(r.rax == 0x1234 && r.rdx == 0x5678);
  assert(!memcmp(args, expected, sizeof args));
  assert(!memcmp(xmm_after, xmm_ret, sizeof xmm_ret));
}
static void game_call(void) {            /* the same from a game thread: the globals above are shared, so RAX:RDX only */
  struct return_regs r = hook_call_x(1, 2, (uintptr_t)in, 4, 5, 6);
  assert(r.rax == 0x1234 && r.rdx == 0x5678);
}

/* ---- the driver: SubmitAcb, its queue table, and a GPU that runs the ACB at once ---- */
static uint8_t *entry_of(uint32_t q) { return drv + 0x1000 + FSR_AC_TABLE + (uint64_t)(q - 0x20) * FSR_AC_ENTRY; }
static void put64(uint8_t *e, unsigned off, uint64_t v) { memcpy(e + off, &v, 8); }
static void put32(uint8_t *e, unsigned off, uint32_t v) { memcpy(e + off, &v, 4); }
static void table_reset(void) {
  for (uint32_t i = 0; i < QUEUES; i++) {
    uint8_t *e = entry_of(0x20 + i);
    memset(e, 0, FSR_AC_ENTRY);
    put64(e, FSR_AC_E_ID, 0x20 + i); put32(e, FSR_AC_E_38, 0x38); put32(e, FSR_AC_E_ID32, 0x20 + i);
    put64(e, FSR_AC_E_SELF, (uintptr_t)e); put64(e, FSR_AC_E_RING, 0xfb00000000ull + 0x4000ull * i);
    put64(e, FSR_AC_E_RSZ, 0x0000400000000001ull);
    int game = (i & 7) == 0;                               /* the game's queues are busy, the others idle */
    put64(e, FSR_AC_E_SUBS, game ? 123456 : 1); put64(e, FSR_AC_E_WR, game ? 0x2a40 : 8); put64(e, FSR_AC_E_SEQ, 99);
  }
}
enum { GPU_RUN, GPU_NONE, GPU_NO_WD, GPU_BAD_TAG };
static volatile int drv_rc, drv_gpu, drv_count_off, drv_sleep_ms, drv_racing, drv_hold;
static volatile uint32_t drv_calls, drv_last_q;
static uint64_t gpu_clock = 5000000;
static void gpu_run(const uint32_t *w, uint32_t nw) {
  uint64_t lab0 = (uintptr_t)alloc + FSR_AC_AREA + FSR_AC_LABELS, lab1 = lab0 + FSR_AC_NSLOT * sizeof(struct fsr_ac_lab);
  for (uint32_t i = 0; i < nw;) {
    assert(w[i] >> 30 == 3);
    uint32_t op = (w[i] >> 8) & 0xff, len = ((w[i] >> 16) & 0x3fff) + 2;
    assert(i + len <= nw);
    if (op == 0x49) {
      assert(len == 8 && w[i + 1] == 0x528 && (w[i + 2] & 0x1fffffff) == 0 && w[i + 7] == 0);
      uint64_t a = (uint64_t)w[i + 3] | (uint64_t)w[i + 4] << 32, v = w[i + 2] >> 29 == 3 ? gpu_clock++ : (uint64_t)w[i + 5] | (uint64_t)w[i + 6] << 32;
      assert(w[i + 2] >> 29 == 3 || w[i + 2] >> 29 == 2);
      assert(a >= lab0 && a + 8 <= lab1 && !(a & 7));
      if (drv_gpu == GPU_BAD_TAG && w[i + 2] >> 29 == 2) v ^= 1ull << 48;   /* "AB" in place of "AC" */
      *(volatile uint64_t *)a = v;
    } else if (op == 0x37) {
      assert(len == 5 && w[i + 1] == ((5u << 8) | (1u << 20)));
      uint64_t a = (uint64_t)w[i + 2] | (uint64_t)w[i + 3] << 32;
      assert(a >= lab0 && a + 4 <= lab1 && !(a & 3));
      if (drv_gpu != GPU_NO_WD) *(volatile uint32_t *)a = w[i + 4];
    } else assert(op == 0x10);
    i += len;
  }
}
struct pkt { uint64_t addr; uint32_t dwords; uint8_t flag, pad[3]; };   /* run 108's reading of the driver's argument */
_Static_assert(sizeof(struct pkt) == 16, "SubmitAcb's packet");
int fake_submit_c(uint32_t q, const struct pkt *k);
int fake_submit_c(uint32_t q, const struct pkt *k) {
  __asm__ volatile("pcmpeqd %%xmm0, %%xmm0\n\tpxor %%xmm1, %%xmm1" ::: "xmm0", "xmm1");   /* the driver may use them */
  __atomic_fetch_add(&drv_calls, 1, __ATOMIC_RELAXED);
  drv_last_q = q;
  assert(q == FSR_ACB_QUEUE && k->flag == 0 && !k->pad[0] && !k->pad[1] && !k->pad[2]);
  assert(k->dwords == FSR_AC_WORDS && !(k->addr & 0x7f));
  assert(k->addr >= (uintptr_t)alloc + FSR_AC_AREA && k->addr + 4 * k->dwords <= (uintptr_t)alloc + FSR_AC_AREA + FSR_AC_LABELS);
  const uint32_t *w = (const uint32_t *)k->addr;
  uint32_t n = __atomic_load_n(&pub->ac.n_in, __ATOMIC_ACQUIRE);
  if (!drv_racing) {                     /* before the call: n in the ACB, the record's first half, its second half not */
    assert(n == pub->ac.n && pub->ac.n_out == 0 && pub->ac.rc == -1 && pub->ac.tsc0);
    for (unsigned i = 0; i < FSR_AC_NPATCH; i++) assert(w[pub->ac.patch[i]] == n);
  }
  if (drv_hold) g_held = 1;              /* the game is stopped while its thread is in the driver */
  if (drv_sleep_ms) usleep(1000 * drv_sleep_ms);
  if (drv_rc) return drv_rc;
  uint8_t *e = entry_of(q);
  if (!drv_count_off) {
    put64(e, FSR_AC_E_SUBS, fsr_ac_q64(e, FSR_AC_E_SUBS) + 1);
    put64(e, FSR_AC_E_WR, fsr_ac_q64(e, FSR_AC_E_WR) + 0x10);
    put64(e, FSR_AC_E_SEQ, fsr_ac_q64(e, FSR_AC_E_SEQ) + 1);
  }
  if (drv_gpu != GPU_NONE && !drv_racing) gpu_run(w, k->dwords);
  return 0;
}

/* ---- the game: a thread that calls the upscaler every 5 ms while `playing` ---- */
static volatile int playing, game_quit;
static void *game(void *arg) {
  (void)arg;
  while (!game_quit) {
    if (playing) { game_call(); __atomic_fetch_add(&st->calls, 1, __ATOMIC_RELAXED); }
    usleep(5000);
  }
  return NULL;
}

static void *map_at(uint64_t addr) {
  void *page = (void *)(addr & ~(uint64_t)(PAGE - 1));
  assert(mmap(page, PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) == page);
  return page;
}
static void install(const char *file, void *page) {
  assert(mprotect(page, PAGE, PROT_READ | PROT_WRITE) == 0);
  FILE *f = fopen(file, "rb");
  assert(f);
  unsigned char bytes[FSR_HOOK_MAX + 1];
  size_t n = fread(bytes, 1, sizeof bytes, f);
  assert(n && n <= FSR_HOOK_MAX && feof(f) && !ferror(f));
  fclose(f);
  memset((void *)FSR_HOOK_ADDR, 0xcc, FSR_HOOK_MAX);
  memcpy((void *)FSR_HOOK_ADDR, bytes, n);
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
static uint32_t refused_total(void) { uint32_t t = 0; for (int i = 0; i < FSR_AC_NREASON; i++) t += pub->ac.refused[i]; return t; }
static uint64_t slot(unsigned i) { return (uintptr_t)alloc + FSR_AC_AREA + i * FSR_AC_SLOT; }
/* the routine's block as the injector leaves it ready, and slot i's ACB built */
static void ready(unsigned i) {
  uint16_t pt[FSR_AC_NPATCH];
  assert(fsr_ac_build((uint32_t *)slot(i), (uintptr_t)alloc + FSR_AC_AREA + FSR_AC_LABELS + i * sizeof(struct fsr_ac_lab), pt) == FSR_AC_WORDS);
  memcpy(pub->ac.patch, pt, sizeof pt);
  pub->ac.fn = fn_addr; pub->ac.queue = FSR_ACB_QUEUE; pub->ac.nwords = FSR_AC_WORDS; pub->ac.va = (uintptr_t)alloc; pub->ac.ib = slot(i);
}

/* ---- the ladder from the injector's main loop: the trigger, then its ticks until it ends or `ms` pass ---- */
static FILE *logf_;
static char text[1 << 17];
static void ladder_fresh(void) {          /* a new payload: the injector's state, the routine's block, the area, the table */
  memset(&g_ac, 0, sizeof g_ac);
  memset(&pub->ac, 0, sizeof pub->ac);
  memset(alloc + FSR_AC_AREA, 0, FSR_AC_END);
  table_reset();
  drv_rc = 0; drv_gpu = GPU_RUN; drv_count_off = 0; drv_sleep_ms = 0; drv_hold = 0; g_held = 0;
  st->magic = MH_MAGIC; st->stage = 5; st->req_stop = 0; st->va = (uintptr_t)alloc; st->size = ALLOC; st->pipe_kind = FSR_MK_PIPE;
  sym_ret = (intptr_t)fn_addr; *(uint64_t *)FSR_AC_IMPORT = fn_addr;
  uploads = 0;
}
static void touch(void) { FILE *t = fopen(trigger, "w"); assert(t); fclose(t); }
static int64_t now_ms(void) { return fsr_ac_ms(); }
/* runs the main loop's poll every 10 ms until the ladder ends (or leaves RUNNING when `until_not_running`), at most ms */
static void run_loop(int ms, int until_not_running, void (*tick)(unsigned step)) {
  struct mh_state s = *st;
  for (int64_t t0 = now_ms(); now_ms() - t0 < ms;) {
    if (tick) tick(g_ac.step);
    s = *st;
    fsr_acb_poll(1, logf_, &s);
    if (g_ac.st == FSR_AC_ENDED || (until_not_running && g_ac.st != FSR_AC_RUNNING && g_ac.st != FSR_AC_NONE)) break;
    usleep(10000);
  }
}
static const char *log_text(void) {
  fflush(logf_);
  long at = ftell(logf_);
  rewind(logf_);
  size_t len = fread(text, 1, sizeof text - 1, logf_);
  text[len] = 0;
  fseek(logf_, at, SEEK_SET);
  return text;
}
static void log_new(void) { if (logf_) fclose(logf_); logf_ = tmpfile(); assert(logf_); }
static void want(const char *what, const char *needle) {
  const char *t = log_text();
  if (!strstr(t, needle)) { fprintf(stderr, "%s: missing \"%s\" in:\n%s", what, needle, t); abort(); }
}
static void want_not(const char *what, const char *needle) {
  const char *t = log_text();
  if (strstr(t, needle)) { fprintf(stderr, "%s: unexpected \"%s\" in:\n%s", what, needle, t); abort(); }
}
static void want_killed(const char *what) {
  want(what, "kill switch set (a check failed)");
  if (!pub->ac.kill || pub->ac.armed || pub->ac.va) { fprintf(stderr, "%s: kill %u armed %u va %#lx\n", what, pub->ac.kill, pub->ac.armed, (unsigned long)pub->ac.va); abort(); }
  if (g_ac.st != FSR_AC_ENDED) { fprintf(stderr, "%s: the ladder did not end\n", what); abort(); }
}
static void settle(void) { usleep(30000); }   /* the game thread's call in flight ends */

/* failure cases: what to do before / during the ladder, and the line it must write */
static unsigned at_step = ~0u;
static void tick_busy(unsigned i) {      /* someone else submits to our queue between a1 and a10 */
  if (i == 1 && at_step != 1) { at_step = 1; uint8_t *e = entry_of(FSR_ACB_QUEUE); put64(e, FSR_AC_E_SUBS, fsr_ac_q64(e, FSR_AC_E_SUBS) + 1); }
}
static void settle(void);
static void tick_stop_game(unsigned i) { /* the game stops calling its upscaler at a10 3/10 (a menu) */
  if (i == 3 && playing) { playing = 0; settle(); }
}
static void tick_req_stop(unsigned i) { if (i == 2) st->req_stop = 1; }
static void tick_rc(unsigned i) { if (i == 4) drv_rc = (int)0x8a6d0003u; }
static void tick_gpu(unsigned i) { if (i == 5) drv_gpu = GPU_NONE; }
static void tick_wd(unsigned i) { if (i == 6) drv_gpu = GPU_NO_WD; }
static void tick_tag(unsigned i) { if (i == 7) drv_gpu = GPU_BAD_TAG; }
static void tick_count(unsigned i) { if (i == 8) drv_count_off = 1; }
static void tick_hang(unsigned i) { if (i == 9) drv_sleep_ms = FSR_AC_WAIT_MS + 150; }   /* labels before the wait for them ends */
static void tick_slot(unsigned i) { if (i == 3) ((uint32_t *)slot(3))[1] ^= 1; }
static void tick_va(unsigned i) { if (i == 2) st->va += 0x200000; }
static void tick_hold(unsigned i) { if (i == 5) drv_hold = 1; }

int main(int argc, char **argv) {
  setvbuf(stdout, NULL, _IONBF, 0);
  assert(argc == 2 || argc == 3);
  assert(sysconf(_SC_PAGESIZE) == PAGE);
  snprintf(trigger, sizeof trigger, "/tmp/test-acbhook-%d", (int)getpid());
  void *hook_page = map_at(FSR_HOOK_ADDR), *apply_page = map_at(FSR_UP_APPLY);
  assert(FSR_PUB_ADDR / PAGE == MH_STATE_ADDR / PAGE);
  map_at(MH_STATE_ADDR);
  map_at(FSR_AC_IMPORT);
  const uint8_t jmp[] = {0xff, 0x25, 0, 0, 0, 0};
  const void *target = (const void *)fake_apply;
  memcpy((void *)FSR_UP_APPLY, jmp, sizeof jmp);
  memcpy((void *)(FSR_UP_APPLY + sizeof jmp), &target, sizeof target);
  assert(mprotect(apply_page, PAGE, PROT_READ | PROT_EXEC) == 0);
  alloc = mmap(NULL, ALLOC, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  drv = mmap(NULL, DRV, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  assert(alloc != MAP_FAILED && drv != MAP_FAILED);
  fn_addr = (uintptr_t)drv + 0x1000; table = fn_addr + FSR_AC_TABLE;
  assert(table + QUEUES * FSR_AC_ENTRY <= (uintptr_t)drv + DRV);
  const void *sub = (const void *)fake_submit_c;
  memcpy((void *)fn_addr, jmp, sizeof jmp);
  memcpy((void *)(fn_addr + sizeof jmp), &sub, sizeof sub);
  assert(mprotect((void *)fn_addr, PAGE, PROT_READ | PROT_EXEC) == 0);
  table_reset();
  *(uint64_t *)FSR_AC_IMPORT = fn_addr;  /* the game's import slot of SubmitAcb */
  for (int i = 0; i < 22; i++) in[i] = 0x1000 * (uint64_t)i + 7;
  st->magic = MH_MAGIC; st->stage = 5; st->va = (uintptr_t)alloc; st->size = ALLOC; st->pipe_kind = FSR_MK_PIPE; st->calls = 500;

  /* ---- the helpers ---- */
  {
    uint32_t w[FSR_AC_WORDS]; uint16_t pt[FSR_AC_NPATCH];
    uint64_t lab = 0x00fb12345980ull;
    assert(fsr_ac_build(w, lab, pt) == FSR_AC_WORDS && pt[0] == 13 && pt[1] == 20);
    const uint32_t ref[FSR_AC_WORDS] = {
      0xc0064900, 0x528, 0x60000000, 0x12345980, 0xfb, 0, 0, 0,                     /* RELEASE_MEM: the GPU clock -> lab + 0 */
      0xc0064900, 0x528, 0x40000000, 0x12345988, 0xfb, 0, 0x41430000, 0,            /* RELEASE_MEM: "AC" << 48 | n -> lab + 8 */
      0xc0033700, 0x00100500, 0x12345990, 0xfb, 0,                                  /* WRITE_DATA: n -> lab + 16, confirmed */
      0xc0011000, 0, 0};                                                            /* NOP to 24 dwords */
    for (unsigned i = 0; i < FSR_AC_WORDS; i++) if (w[i] != ref[i]) { fprintf(stderr, "ACB word %u: %08x, want %08x\n", i, w[i], ref[i]); abort(); }
    uint8_t e[FSR_AC_ENTRY]; memcpy(e, entry_of(0x27), sizeof e);
    uint64_t at = (uintptr_t)entry_of(0x27);
    assert(!fsr_ac_entry_shape(e, at, 0x27) && !fsr_ac_entry_count(e, 1, 8));
    assert(fsr_ac_entry_shape(e, at, 0x26) && fsr_ac_entry_shape(e, at + FSR_AC_ENTRY, 0x27));         /* another queue, shifted */
    assert(fsr_ac_entry_shape(entry_of(0x28), at, 0x27));                                                /* read one entry late */
    uint8_t x[FSR_AC_ENTRY];
    memcpy(x, e, sizeof x); put32(x, FSR_AC_E_38, 0x39); assert(strstr(fsr_ac_entry_shape(x, at, 0x27), "0x38"));
    memcpy(x, e, sizeof x); put32(x, FSR_AC_E_ID32, 0x26); assert(strstr(fsr_ac_entry_shape(x, at, 0x27), "+0xc"));
    memcpy(x, e, sizeof x); put64(x, FSR_AC_E_SELF, at + 8); assert(strstr(fsr_ac_entry_shape(x, at, 0x27), "+0x48"));
    assert(strstr(fsr_ac_entry_count(entry_of(0x28), 1, 8), "not idle"));                               /* the game's: busy */
    memcpy(x, e, sizeof x); put64(x, FSR_AC_E_WR, 0x18); assert(strstr(fsr_ac_entry_count(x, 1, 8), "write offset"));
    assert(!fsr_ac_entry_count(x, 1, 0x18) && fsr_ac_entry_count(e, 2, 0x18));
    puts("PASS helpers: the ACB's 24 words (two RELEASE_MEM, WRITE_DATA, NOP; n at dwords 13 and 20); the entry's shape (id, 0x38,");
    puts("     id, self; another queue, shifted, one late) and counts (idle, busy, write offset, ours)");
  }

  /* ---- the routine alone, on this thread ---- */
  install(argv[1], hook_page);
  check_xom();
  call_hook();
  assert(pub->calls == 1 && pub->seq == 2 && !memcmp((const void *)pub->in, in, sizeof in));
  assert(!pub->ac.n && !refused_total() && !drv_calls && apply_calls == 1);
  ready(0);
  call_hook();
  assert(!drv_calls && !pub->ac.n && !refused_total());
  puts("PASS execute-only routine, six arguments, RAX/RDX and XMM0/XMM1 through, input block published; unarmed: no submission");

  pub->ac.armed = 1;
  call_hook();
  assert(drv_calls == 1 && drv_last_q == FSR_ACB_QUEUE && pub->ac.armed == 0 && pub->ac.n == 1 && !refused_total());
  assert(pub->ac.n_in == 1 && pub->ac.n_out == 1 && pub->ac.rc == 0 && pub->ac.tsc1 >= pub->ac.tsc0 && pub->ac.flips == st->calls);
  assert(pub->ac.ret > (uintptr_t)hook_call_x && pub->ac.ret < (uintptr_t)hook_call_x + 0x40);   /* the call site */
  const struct fsr_ac_lab *lab0 = (const void *)(alloc + FSR_AC_AREA + FSR_AC_LABELS);
  assert(lab0->c && lab0->t == (FSR_AC_TAG | 1) && lab0->w == 1);
  call_hook();
  assert(drv_calls == 1 && pub->ac.n == 1);
  puts("PASS armed for one: one call of SubmitAcb (queue, 24 dwords, flag 0) with n in the ACB and the record's first half before it,");
  puts("     rc and n_out after it, XMM0/XMM1 apply's through the driver's use of them; then nothing");

  /* armed for three: three calls; rc 0x8a6d0003 recorded */
  ready(1); pub->ac.armed = 3; drv_rc = (int)0x8a6d0003u;
  for (int k = 0; k < 5; k++) call_hook();
  assert(drv_calls == 4 && pub->ac.n == 4 && pub->ac.armed == 0 && pub->ac.rc == (int32_t)0x8a6d0003u && pub->ac.n_out == 4 && !refused_total());
  drv_rc = 0;
  puts("PASS armed for three: three calls, then nothing; the driver's 0x8a6d0003 lands in the record");

  /* every refusal by reason: one per arm, nothing submitted, the arm used up */
#define REFUSE(what, why, setup, undo) do { ready(2); setup; uint32_t r0 = pub->ac.refused[why], c0 = drv_calls, n0 = pub->ac.n; \
    pub->ac.armed = 1; call_hook(); undo; \
    if (pub->ac.refused[why] != r0 + 1 || drv_calls != c0 || pub->ac.armed || pub->ac.n != n0 || refused_total() != total + 1) { \
      fprintf(stderr, "%s: refused %u, calls %u, armed %u\n", what, pub->ac.refused[why] - r0, drv_calls - c0, pub->ac.armed); abort(); } \
    total++; } while (0)
  uint32_t total = 0;
  REFUSE("no function", FSR_AC_FN, pub->ac.fn = 0, (void)0);
  REFUSE("function in the kernel's half", FSR_AC_FN, (pub->ac.fn = 0xffffffff80001000ull, *(uint64_t *)FSR_AC_IMPORT = pub->ac.fn),
         *(uint64_t *)FSR_AC_IMPORT = fn_addr);
  REFUSE("the import changed", FSR_AC_FN, *(uint64_t *)FSR_AC_IMPORT = fn_addr + 0x40, *(uint64_t *)FSR_AC_IMPORT = fn_addr);
  REFUSE("the block's function not the import", FSR_AC_FN, pub->ac.fn = fn_addr + 0x40, (void)0);
  REFUSE("queue 0x20 (CPU fault)", FSR_AC_QUEUE, pub->ac.queue = 0x20, (void)0);
  REFUSE("queue 0x28 (the game's)", FSR_AC_QUEUE, pub->ac.queue = 0x28, (void)0);
  REFUSE("queue 0x48 (gated)", FSR_AC_QUEUE, pub->ac.queue = 0x48, (void)0);
  REFUSE("LPZ magic", FSR_AC_STATE, st->magic = 0, st->magic = MH_MAGIC);
  REFUSE("LPZ stage", FSR_AC_STATE, st->stage = 3, st->stage = 5);
  REFUSE("LPZ stop request", FSR_AC_STATE, st->req_stop = 1, st->req_stop = 0);
  REFUSE("LPZ mode", FSR_AC_STATE, st->pipe_kind = 9, st->pipe_kind = FSR_MK_PIPE);
  REFUSE("no allocation published", FSR_AC_ALLOC, pub->ac.va = 0, (void)0);
  REFUSE("LPZ allocation moved", FSR_AC_ALLOC, st->va += 0x200000, st->va -= 0x200000);
  REFUSE("no dwords", FSR_AC_IB, pub->ac.nwords = 0, (void)0);
  REFUSE("too many dwords", FSR_AC_IB, pub->ac.nwords = FSR_AC_MAXW + 1, (void)0);
  REFUSE("ACB unaligned", FSR_AC_IB, pub->ac.ib += 0x40, (void)0);
  REFUSE("ACB below the allocation", FSR_AC_IB, pub->ac.ib = (uintptr_t)alloc - 0x80, (void)0);
  REFUSE("ACB past the allocation", FSR_AC_IB, pub->ac.ib = (uintptr_t)alloc + ALLOC, (void)0);
  REFUSE("the block's magic gone during apply", FSR_AC_MAGIC, apply_side = 1, (apply_side = 0, pub->magic = FSR_PUB_MAGIC));
  REFUSE("the kill switch set during apply", FSR_AC_KILL, apply_side = 2, (apply_side = 0, pub->ac.kill = 0));
  /* the kill switch: the entry jumps to apply, the arm stays */
  ready(2); pub->ac.kill = 1; pub->ac.armed = 1;
  { uint32_t c0 = drv_calls; call_hook(); assert(drv_calls == c0 && pub->ac.armed == 1 && refused_total() == total); }
  pub->ac.kill = 0; pub->ac.armed = 0;
  puts("PASS refusals, one per arm and none submitted: the block's magic and the kill switch changed during apply, function");
  puts("     (none, the kernel's half, the game's import not the block's),");
  puts("     queue (0x20, the game's 0x28, gated 0x48), LPZ not live (magic, stage, stop request, mode), allocation (none,");
  puts("     moved), ACB (no or too many dwords, unaligned, outside); the kill switch");

  /* four threads at once, armed for 50: exactly 50 calls */
  {
    ready(3); drv_racing = 1;
    uint32_t c0 = drv_calls, n0 = pub->ac.n;
    pub->ac.armed = 50;
    playing = 1; game_quit = 0;
    pthread_t th[4];
    for (int k = 0; k < 4; k++) assert(!pthread_create(&th[k], NULL, game, NULL));
    for (int64_t t0 = now_ms(); pub->ac.armed && now_ms() - t0 < 5000;) usleep(1000);
    usleep(50000);
    game_quit = 1; playing = 0;
    for (int k = 0; k < 4; k++) pthread_join(th[k], NULL);
    assert(drv_calls - c0 == 50 && pub->ac.n - n0 == 50 && pub->ac.armed == 0 && refused_total() == total);
    drv_racing = 0;
    puts("PASS four game threads at once, armed for 50: 50 calls of SubmitAcb, each arm once");
  }

  /* ---- the injector's ladder against a game thread at 200 calls a second ---- */
  pthread_t gth; game_quit = 0; playing = 1;
  assert(!pthread_create(&gth, NULL, game, NULL));
  g_fsr_up = 1;
  g_tsc_mhz = 0;

  log_new(); ladder_fresh(); touch(); run_loop(5000, 0, NULL);
  want("ladder", "fsr: acb: ready: queue 0x27, 11 ACBs of 24 dwords");
  want("ladder", "fsr: acb: a1 passed: n=");
  want("ladder", "fsr: acb: a10 10/10 passed");
  want("ladder", "fsr: acb: summary: PASSED: 11 of 11 submissions to queue 0x27 passed (a1 passed, a10 10/10)");
  want("ladder", "the queue's entry: submissions 1 -> 12, write offset 0x8 -> 0xb8");
  want_not("ladder", "FAILED");
  assert(uploads == 1 && !copyins_outside && !pub->ac.kill && !pub->ac.armed && access(trigger, F_OK));
  for (unsigned i = 0; i < FSR_AC_NSLOT; i++) {
    const struct fsr_ac_lab *l = (const void *)(alloc + FSR_AC_AREA + FSR_AC_LABELS + i * sizeof *l);
    assert(l->c && (l->t & ~0xffffffffull) == FSR_AC_TAG && l->w == (uint32_t)l->t);
  }
  touch(); run_loop(100, 0, NULL);
  want("ladder again", "refused: the ladder ran in this session");
  if (getenv("SHOW_LOG")) fputs(log_text(), stdout);
  puts("PASS ladder: the import checked, the table and the queue's entry checked, the ACBs written once through upload(), a1 and");
  puts("     a10 each confirmed (rc 0, the entry counts it, clock, tag and n), summary PASSED; a second trigger refused");

  /* refused at the start, retryable: no calls of the upscaler; then in play it runs */
  log_new(); ladder_fresh(); playing = 0; settle(); touch(); run_loop(200, 0, NULL);
  want("no calls at the start", "refused: 0 calls of the upscaler in 0.4 s");
  assert(g_ac.st == FSR_AC_NONE && !pub->ac.kill && uploads == 0);
  playing = 1; touch(); run_loop(5000, 0, NULL);
  want("then in play", "summary: PASSED: 11 of 11");
  /* not fsrteste: refused, retryable */
  log_new(); ladder_fresh(); st->pipe_kind = 3; touch(); run_loop(100, 0, NULL);
  want("mode", "refused: only with modo=fsrteste running");
  assert(g_ac.st == FSR_AC_NONE && !pub->ac.kill);
  puts("PASS refusals at the start that a later trigger may retry: no calls (a menu), not the FSR mode");

  /* failures at the start: each kills, nothing armed, nothing written */
  struct { const char *what, *line; } starts[] = {
    {"import", "the game's import of SubmitAcb is not the driver's function"},
    {"shifted table", "the driver's table is not as run 108 found it: queue 0x26's entry: its queue id (+0x0) is another"},
    {"a neighbour's self", "the driver's table is not as run 108 found it: queue 0x28's entry: its own address (+0x48) is another"},
    {"wrong id", "the driver's table is not as run 108 found it: queue 0x27's entry: its queue id (+0x0) is another"},
    {"busy queue", "queue 0x27: it is not idle: submissions other than the driver's own one"},
    {"used queue", "queue 0x27: it is not idle: its write offset is not 8"},
    {"area", "the ACB area (mark page +0x400) is not zero at +0x5"},
  };
  for (unsigned c = 0; c < sizeof starts / sizeof starts[0]; c++) {
    log_new(); ladder_fresh();
    switch (c) {
    case 0: *(uint64_t *)FSR_AC_IMPORT = fn_addr + 0x10; break;
    case 1: memmove(entry_of(0x21), entry_of(0x20), (QUEUES - 1) * FSR_AC_ENTRY); break;   /* the table one entry later */
    case 2: put64(entry_of(0x28), FSR_AC_E_SELF, 0); break;
    case 3: put64(entry_of(0x27), FSR_AC_E_ID, 0x2f); break;
    case 4: put64(entry_of(0x27), FSR_AC_E_SUBS, 7); break;
    case 5: put64(entry_of(0x27), FSR_AC_E_WR, 0x48); break;
    case 6: alloc[FSR_AC_AREA + 5] = 1; break;
    }
    uint32_t c0 = drv_calls;
    touch(); run_loop(1000, 0, NULL);
    want(starts[c].what, starts[c].line);
    want(starts[c].what, "start FAILED");
    want_killed(starts[c].what);
    assert(drv_calls == c0 && uploads == 0);
  }
  puts("PASS failures at the start, each the kill switch with nothing written or armed: the import, the table shifted, a");
  puts("     neighbour's self pointer, another queue's id, our queue busy or used, the ACB area not zero");

  /* failures in the ladder */
  struct { const char *what; void (*tick)(unsigned); const char *line, *at; } runs[] = {
    {"another submitter", tick_busy, "unexpected queue entry before the arm: queue 0x27: its submissions are not the count our own ones left", "a10 1/10 FAILED"},
    {"a guard refuses", tick_req_stop, "the routine refused: LPZ's FSR sequence is not live (magic, stage, stop request or mode) (1)", "a10 2/10 FAILED"},
    {"the driver rejects", tick_rc, "SubmitAcb returned 0x8a6d0003 (the driver rejected the queue); the labels: clock MISSING, tag MISSING, WRITE_DATA MISSING", "a10 4/10 FAILED"},
    {"the GPU never runs it", tick_gpu, "clock MISSING, tag MISSING, WRITE_DATA MISSING", "a10 5/10 FAILED"},
    {"WRITE_DATA not taken", tick_wd, "clock arrived, tag arrived, WRITE_DATA MISSING", "a10 6/10 FAILED"},
    {"a wrong tag", tick_tag, "the tag label holds 0x4142", "a10 7/10 FAILED"},
    {"the entry does not count it", tick_count, "unexpected queue entry after the call: 9 submissions, 10 expected; the labels: clock arrived, tag arrived, WRITE_DATA arrived", "a10 8/10 FAILED"},
    {"the call does not return", tick_hang, "SubmitAcb has not returned 400 ms after the routine called it (n=10): a thread of the game is held in the driver; the labels: clock arrived, tag arrived, WRITE_DATA arrived", "a10 9/10 FAILED"},
    {"the slot overwritten", tick_slot, "slot 3 is not as written before its arm (words changed, labels zero)", "a10 3/10 FAILED"},
    {"LPZ's allocation moved", tick_va, "LPZ's sequence or allocation changed", "a10 2/10 FAILED"},
  };
  for (unsigned c = 0; c < sizeof runs / sizeof runs[0]; c++) {
    log_new(); ladder_fresh(); at_step = ~0u;
    touch(); run_loop(8000, 0, runs[c].tick);
    want(runs[c].what, runs[c].line);
    want(runs[c].what, runs[c].at);
    want(runs[c].what, "summary: FAILED at");
    want_killed(runs[c].what);
    usleep(FSR_AC_WAIT_MS * 1000 + 400000);                     /* a hung call returns */
    uint32_t c0 = drv_calls;
    if (c == 2 || c == 6) want(runs[c].what, "the call returned, rc ");   /* the line with the labels and the entry */
    if (c == 7) want(runs[c].what, "the call has NOT returned, rc 0xffffffff");
    if (c == 2 || c == 6 || c == 7) want(runs[c].what, "fsr: acb: before the arm: entry at");
    st->req_stop = 0; st->va = (uintptr_t)alloc; drv_sleep_ms = 0;
    usleep(50000);
    assert(drv_calls == c0);                                      /* killed: no call more */
    touch(); run_loop(100, 0, NULL);
    want(runs[c].what, "refused: the ladder ran in this session");
  }
  puts("PASS failures in the ladder, each the kill switch and nothing after: another submitter on the queue, a guard of the");
  puts("     routine, rc 0x8a6d0003, no labels, WRITE_DATA's missing, a wrong tag, the entry not counting it, a call that does not");
  puts("     return, the slot changed, LPZ's allocation moved");

  /* the game stopped while a submission is in the driver: INCOMPLETE, never FAILED, and nothing after */
  log_new(); ladder_fresh(); playing = 1;
  touch(); run_loop(8000, 0, tick_hold);
  want("held", "fsr: acb: a10 5/10 INCOMPLETE: the game stopped or is closing while submission n=6 was under way");
  want("held", "summary: INCOMPLETE at a10 5/10 (the game stopped or is closing)");
  want("held", "kill switch set (the game stopped or is closing)");
  want_not("held", "FAILED");
  assert(pub->ac.kill && g_ac.st == FSR_AC_ENDED);
  g_held = 0; drv_hold = 0;
  puts("PASS the game stopping while a submission is in the driver: INCOMPLETE (not FAILED), the kill switch, nothing after");

  /* no calls in the middle (a menu): the ladder waits, the trigger goes on with the same step; LPZ ends in the middle */
  log_new(); ladder_fresh(); playing = 1;
  touch(); run_loop(8000, 1, tick_stop_game);
  want("menu", "fsr: acb: a10 3/10: no call of the upscaler within 400 ms (a menu, loading?): nothing submitted, the ladder waits");
  assert(g_ac.st == FSR_AC_WAITING && !pub->ac.kill && !pub->ac.armed && g_ac.step == 3);
  run_loop(200, 0, NULL);
  assert(g_ac.st == FSR_AC_WAITING);
  playing = 1; touch(); run_loop(5000, 0, NULL);
  want("menu", "fsr: acb: going on with a10 3/10");
  want("menu", "summary: PASSED: 11 of 11");
  want_not("menu", "FAILED");
  log_new(); ladder_fresh(); playing = 1;
  touch(); run_loop(8000, 1, tick_stop_game);
  assert(g_ac.st == FSR_AC_WAITING);
  fsr_ac_session_end(logf_);
  want("session end", "summary: INCOMPLETE (LPZ ended first): 3 of 11 submissions to queue 0x27 passed (a1 passed, a10 2/10)");
  puts("PASS no calls in the middle: nothing submitted, the ladder waits and the trigger goes on with the same step to PASSED;");
  puts("     LPZ ending in the middle: INCOMPLETE");

  game_quit = 1; pthread_join(gth, NULL);
  remove(trigger);
  if (argc == 3) {
    install(argv[2], hook_page);
    call_hook();
    assert(pub->calls == 1);
    puts("PASS default hook on the same execute-only mapping");
  }
  return 0;
}

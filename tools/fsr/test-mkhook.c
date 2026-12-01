/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux x86-64 host test for FSR_HOOK=marker: the real flat routine in an execute-only mapping at its address, a
 * fake apply, fake worker contexts and command buffer chunks, LPZ's state and allocation, and the injector's side
 * (upinject.h) arming it and reading what a simulated GPU wrote. tools/fsr/test-uphook.c covers FSR_HOOK=measure.
 * cc -O2 -Wall -Wextra -Werror -fno-stack-protector -DFSR_HOOK_MARKER -I<dir with the marker's uphook_bin.h> \
 *    tools/fsr/test-mkhook.c -o /tmp/test-mkhook && /tmp/test-mkhook marker.bin [default.bin]
 */
#define _GNU_SOURCE
#ifndef FSR_HOOK_MARKER
#error "build with -DFSR_HOOK_MARKER"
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

#define PAGE 0x1000
#define CTX_SIZE 0x20000
#define CHUNK 0x10000                    /* bytes */
#define ALLOC 0x10000                    /* LPZ's allocation; the mark page at its start */
#define WORKERS 4
static uint8_t *workers[WORKERS], *chunks[WORKERS], *alloc;
static uint8_t *ctx, *chunk;
static uint64_t *cb, in[22];
static struct fsr_pub *const pub = (void *)FSR_PUB_ADDR;
static struct mh_state *const st = (void *)MH_STATE_ADDR;
static int sim;                          /* 1: the injector's reads drive game frames, the GPU and LPZ's flip list */

static int mapped(uint64_t addr, size_t size, const void *base, size_t len) {
  return addr >= (uintptr_t)base && addr - (uintptr_t)base <= len && size <= len - (addr - (uintptr_t)base);
}
static void sim_step(void);
static int kernel_proc_copyout(pid_t pid, uint64_t addr, void *dst, size_t size) {
  (void)pid;
  assert((addr & (PAGE - 1)) + size <= PAGE);
  if (!mapped(addr, size, (void *)MH_STATE_ADDR, PAGE) && !mapped(addr, size, alloc, ALLOC)) return -1;
  if (sim && mapped(addr, size, alloc, ALLOC) && size > 64) sim_step();
  memcpy(dst, (const void *)addr, size);
  return 0;
}
static int kernel_proc_copyin(pid_t pid, const void *src, uint64_t addr, size_t size) {
  (void)pid;
  assert(mapped(addr, size, pub, sizeof *pub));   /* the injector writes only the routine's block */
  memcpy((void *)addr, src, size);
  return 0;
}
static uint64_t kernel_proc_getlong(pid_t pid, uint64_t addr) { uint64_t v = 0; kernel_proc_copyout(pid, addr, &v, sizeof v); return v; }
static int write_code(pid_t pid, uint64_t addr, const void *src, size_t size) { (void)pid; (void)addr; (void)src; (void)size; return -1; }

static const uint8_t BLOB[1];
static uint32_t g_fsr_hook[4][8];
struct fake_pipe { uint64_t off_mark; };
static const struct fake_pipe FT = {0}, *g_lp = &FT, *const LP_PIPES[10] = {[9] = &FT};
#define LP_NPIPES 10
#define LP_NVAR 3
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#include "upinject.h"
#pragma GCC diagnostic pop

static struct { uint64_t slot, padding[4], self; } fake_tls;
_Static_assert(__builtin_offsetof(__typeof__(fake_tls), self) == FSR_CTX_TLS, "fake TLS layout");
static const uint32_t packets[] = {0xc0017600, 0x207, 0xa5a5a5a5, 0xc0031500, 32, 18, 1, 0x8041};
static uint64_t args[6];
static int swap_tls, kick_on_apply;

struct return_regs { uint64_t rax, rdx; };
typedef struct return_regs (*apply_fn)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

/* what apply does to the command buffer: eight words at up, and data from the top */
static struct return_regs fake_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  args[0] = a; args[1] = b; args[2] = c; args[3] = d; args[4] = e; args[5] = f;
  uint32_t *up = (void *)cb[2];
  for (size_t i = 0; i < sizeof packets / sizeof packets[0]; i++) *up++ = packets[i];
  cb[2] = (uintptr_t)up;
  cb[3] -= 0x40;
  if (kick_on_apply) {                   /* closed at the end: what the kick at 0x15f7180 leaves */
    cb[0] = cb[1] = cb[2] = cb[3] = 0; cb[4] = 0x6546c0; cb[5] = 0;
  }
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
static uint64_t area(void) { return (uintptr_t)alloc + FSR_MK_AREA; }
static void arm(uint32_t n) { pub->mk.va = (uintptr_t)alloc; pub->mk.area = area(); pub->mk.armed = n; }
static uint32_t refused(int why) { return pub->mk.refused[why]; }
static uint32_t refused_total(void) { uint32_t t = 0; for (int i = 0; i < FSR_MK_NREASON; i++) t += pub->mk.refused[i]; return t; }

/* the words the routine must have appended for append n with LPZ's hist h, at the chunk's `at` */
static void expect_packets(const uint32_t *w, uint32_t n, uint32_t h) {
  uint64_t tag = FSR_MK_TAG | (uint64_t)(h & 0xffff) << 32 | n, slot = area() + FSR_MK_GPU + (n % FSR_MK_SLOTS) * 16, last = area() + FSR_MK_LAST;
  const uint32_t want[FSR_MK_WORDS] = {
    0xc0064900, 0x528, 0x60000000, (uint32_t)slot, (uint32_t)(slot >> 32), 0, 0, 0,
    0xc0064900, 0x528, 0x40000000, (uint32_t)(slot + 8), (uint32_t)((slot + 8) >> 32), (uint32_t)tag, (uint32_t)(tag >> 32), 0,
    0xc0064900, 0x528, 0x40000000, (uint32_t)last, (uint32_t)(last >> 32), (uint32_t)tag, (uint32_t)(tag >> 32), 0,
  };
  for (unsigned i = 0; i < FSR_MK_WORDS; i++) if (w[i] != want[i]) { fprintf(stderr, "word %u: %08x, want %08x\n", i, w[i], want[i]); abort(); }
}
/* one armed or unarmed call on the current worker; returns the dwords appended after apply's own */
static long one_call(void) {
  uint64_t up0 = cb[2];
  call_hook();
  return cb[2] ? (long)((cb[2] - up0) / 4) - (long)(sizeof packets / 4) : -1;
}

/* ---- a GPU and LPZ's flip list, for the injector's side ---- */
static uint64_t clock_now = 1000000, gpu_at[WORKERS];
static unsigned frame, reads;
static int sim_late, sim_replay, sim_drop;   /* the GPU runs the worker after the flip list, twice, or never */
static void gpu_run(int i) {                 /* executes worker i's chunk from where it stopped up to `up` */
  uint64_t *c = (uint64_t *)(workers[i] + FSR_CTX_CB);
  assert(gpu_at[i] >= c[0] && gpu_at[i] <= c[2]);
  while (gpu_at[i] < c[2]) {
    const uint32_t *w = (const uint32_t *)gpu_at[i];
    assert(w[0] >> 30 == 3);
    uint32_t op = (w[0] >> 8) & 0xff, len = ((w[0] >> 16) & 0x3fff) + 2;
    if (op == 0x49) {
      assert(w[1] == 0x528 && w[7] == 0 && (w[2] & 0x1fffffff) == 0);
      uint64_t *a = (uint64_t *)((uint64_t)w[3] | (uint64_t)w[4] << 32);
      assert(mapped((uintptr_t)a, 8, alloc, ALLOC));
      *a = w[2] >> 29 == 3 ? clock_now++ : ((uint64_t)w[5] | (uint64_t)w[6] << 32);
    }
    gpu_at[i] += 4ull * len;
  }
}
static void flip_list(void) {                /* what lsfg_build.h appends at the start of LPZ's list */
  unsigned k = frame & 1, h = st->hist % LP_NVAR;
  uint64_t *rec = (uint64_t *)(area() + FSR_MK_FLIP + (k * LP_NVAR + h) * 16);
  rec[0] = *(uint64_t *)(area() + FSR_MK_LAST);
  rec[1] = clock_now++;
  st->hist++; st->calls++;
}
static void sim_step(void) {                 /* every 20 reads of the area: one game frame */
  if (++reads % 20) return;
  int i = frame % WORKERS;
  select_worker(i);
  if (!gpu_at[i] || cb[2] > cb[0] + CHUNK / 2) { reset_chunk(); gpu_at[i] = cb[2]; }   /* the game's words before up ran before */
  uint64_t from = cb[2];
  call_hook();
  if (sim_drop) gpu_at[i] = cb[2];
  if (!sim_late) gpu_run(i);               /* the worker's work runs before this frame's flip list */
  flip_list();
  if (sim_late) gpu_run(i);
  static int rep = -1; static uint64_t rep_from;    /* a replay: last frame's words of its worker run once more */
  if (sim_replay && rep >= 0) { gpu_at[rep] = rep_from; gpu_run(rep); }
  rep = sim_replay ? i : -1; rep_from = from;
  frame++;
}

int main(int argc, char **argv) {
  assert(argc == 2 || argc == 3);
  assert(sysconf(_SC_PAGESIZE) == PAGE);
  void *hook_page = map_at(FSR_HOOK_ADDR), *apply_page = map_at(FSR_UP_APPLY);
  assert(FSR_PUB_ADDR / PAGE == MH_STATE_ADDR / PAGE);
  map_at(MH_STATE_ADDR);
  const uint8_t jmp[] = {0xff, 0x25, 0, 0, 0, 0};
  const apply_fn target = fake_apply;
  memcpy((void *)FSR_UP_APPLY, jmp, sizeof jmp);
  memcpy((void *)(FSR_UP_APPLY + sizeof jmp), &target, sizeof target);
  assert(mprotect(apply_page, PAGE, PROT_READ | PROT_EXEC) == 0);
  alloc = mmap(NULL, ALLOC, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  assert(alloc != MAP_FAILED);
  for (int i = 0; i < WORKERS; i++) {
    workers[i] = mmap(NULL, CTX_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    chunks[i] = mmap(NULL, CHUNK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(workers[i] != MAP_FAILED && chunks[i] != MAP_FAILED);
    select_worker(i); reset_chunk();
  }
  fake_tls.self = (uintptr_t)&fake_tls.self;
  for (int i = 0; i < 22; i++) in[i] = 0x1000 * (uint64_t)i + 7;
  st->magic = MH_MAGIC; st->stage = 5; st->va = (uintptr_t)alloc; st->size = ALLOC; st->pipe_kind = FSR_MK_PIPE; st->hist = 0x10001; st->calls = 500;

  install(argv[1], hook_page);
  check_xom();
  select_worker(0); reset_chunk();
  assert(one_call() == 0 && pub->calls == 1 && pub->seq == 2 && !memcmp((const void *)pub->in, in, sizeof in));
  assert(!pub->mk.n && !refused_total());
  puts("PASS execute-only routine, six arguments and RAX/RDX, input block published, unarmed: apply's words only");

  /* armed for one: exactly one append, its exact words, `up` past them, the record; then pass-through again */
  arm(1);
  uint64_t up0 = cb[2];
  assert(one_call() == FSR_MK_WORDS);
  expect_packets((const uint32_t *)(up0 + sizeof packets), 1, st->hist);
  const struct fsr_mk_rec *rec = (const void *)(area() + FSR_MK_REC + 1 * 32);
  assert(rec->n == 1 && rec->hist == st->hist && rec->flips == st->calls && rec->ctx == (uintptr_t)ctx);
  assert(rec->at == (up0 + sizeof packets - cb[0]) / 4 && rec->flags == 1);
  assert(pub->mk.armed == 0 && pub->mk.n == 1 && !refused_total());
  assert(pub->mk.ret > (uintptr_t)call_hook && pub->mk.ret < (uintptr_t)call_hook + 0x200);   /* call_hook's call site */
  assert(one_call() == 0 && pub->mk.n == 1);
  puts("PASS armed for one: one append of the exact 24 words after apply's, up moved past them, record; then pass-through");

  /* armed for ten, over four workers: ten appends, then nothing */
  arm(10);
  for (int k = 0; k < 14; k++) { select_worker(k % WORKERS); reset_chunk(); st->hist++; long got = one_call(); assert(got == (k < 10 ? FSR_MK_WORDS : 0)); }
  assert(pub->mk.n == 11 && pub->mk.armed == 0 && !refused_total());
  puts("PASS armed for ten: ten appends over four worker contexts, then pass-through");

  /* every refusal leaves the chunk as apply left it and keeps the arming */
  select_worker(1);
  arm(1);
#define REFUSE(what, why, setup, undo) do { reset_chunk(); setup; uint32_t r0 = refused(why); uint64_t u = cb[2]; long got = one_call(); undo; \
    if (got != 0 || refused(why) != r0 + 1 || pub->mk.armed != 1 || pub->mk.n != 11) { fprintf(stderr, "%s: got %ld\n", what, got); abort(); } \
    assert(cb[2] == u + sizeof packets || !cb[2]); } while (0)
  REFUSE("grow routine", FSR_MK_LIVE, cb[4] = 0x6546c0, (void)0);
  REFUSE("grow argument", FSR_MK_LIVE, cb[5] = (uintptr_t)workers[2], (void)0);
  REFUSE("flags bit 0", FSR_MK_LIVE, *(uint64_t *)(ctx + FSR_CTX_FLAGS) = 0x8000, (void)0);
  REFUSE("up unaligned", FSR_MK_LIVE, cb[2] += 2, (void)0);
  REFUSE("down below up", FSR_MK_LIVE, cb[3] = cb[2] + 16, (void)0);
  REFUSE("top below down", FSR_MK_LIVE, cb[1] = cb[3] - 0x40 - 4, (void)0);
  { reset_chunk(); kick_on_apply = 1; uint32_t r0 = refused(FSR_MK_LIVE); call_hook(); kick_on_apply = 0;
    assert(refused(FSR_MK_LIVE) == r0 + 1 && !cb[2] && pub->mk.armed == 1); }
  REFUSE("context changed", FSR_MK_CTX, swap_tls = 3, (swap_tls = 0, select_worker(1)));
  REFUSE("context slot empty", FSR_MK_CTX, fake_tls.slot = 0x8, fake_tls.slot = (uintptr_t)ctx);
  /* the space: one dword short of packets + margin + reserved after apply refuses, exactly enough appends */
  uint64_t need = 4ull * (FSR_MK_WORDS + FSR_MK_MARGIN + 4);
  REFUSE("one dword short", FSR_MK_SPACE, cb[3] = cb[2] + sizeof packets + need + 0x40 - 4, (void)0);
  REFUSE("full chunk", FSR_MK_SPACE, (cb[2] = cb[3] - 0x40 - sizeof packets), (void)0);
  REFUSE("reserved words", FSR_MK_SPACE, (cb[6] = 0x4000), (void)0);
  REFUSE("LPZ stage", FSR_MK_STATE, st->stage = 3, st->stage = 5);
  REFUSE("LPZ stop request", FSR_MK_STATE, st->req_stop = 1, st->req_stop = 0);
  REFUSE("LPZ mode", FSR_MK_STATE, st->pipe_kind = 9, st->pipe_kind = FSR_MK_PIPE);
  REFUSE("LPZ allocation moved", FSR_MK_STATE, st->va += 0x200000, st->va -= 0x200000);
  REFUSE("no area published", FSR_MK_STATE, pub->mk.va = 0, pub->mk.va = (uintptr_t)alloc);
  REFUSE("LPZ magic", FSR_MK_STATE, st->magic = 0, st->magic = MH_MAGIC);
  reset_chunk(); cb[3] = cb[2] + sizeof packets + need + 0x40;
  assert(one_call() == FSR_MK_WORDS && pub->mk.n == 12 && pub->mk.armed == 0);
  puts("PASS refusals by reason, chunk untouched and arming kept: not recording (grow, argument, flags, pointers, kicked),");
  puts("     context changed or empty, space one dword short / full / reserved words, LPZ not live; exact space appends");

  /* kill switch: pure pass-through, even armed and with a context the routine would refuse */
  arm(FSR_MK_RUN); pub->mk.kill = 1;
  uint32_t total = refused_total(), calls = (uint32_t)pub->calls;
  reset_chunk(); cb[4] = 0; assert(one_call() == 0);
  reset_chunk(); assert(one_call() == 0);
  assert(refused_total() == total && pub->mk.n == 12 && pub->calls == calls + 2);
  pub->mk.kill = 0;
  reset_chunk(); assert(one_call() == FSR_MK_WORDS && pub->mk.n == 13 && pub->mk.armed == FSR_MK_RUN);
  pub->mk.armed = 0;
  puts("PASS kill switch: the routine jumps to apply (no check counted, nothing appended), continuous arming does not count down");

  /* the injector: arm for one through the trigger path, frames driven by its own reads, the GPU and the flip list */
  FILE *log = tmpfile();
  assert(log);
  fsr_mk_reset(1);
  g_fsr_up = 1;
  struct mh_state s = *st;
  sim = 1;
  fsr_marker(1, log, &s, 1);
  fsr_marker(1, log, &s, 10);
  sim = 0;
  fsr_marker(1, log, &s, 0);
  fsr_marker(1, log, &s, 1);
  rewind(log);
  static char text[1 << 16];
  size_t len = fread(text, 1, sizeof text - 1, log);
  text[len] = 0;
  fclose(log);
  assert(strstr(text, "fsr: marker: armed 1 at CPU flip") && strstr(text, "apply returns to 0x"));
  assert(strstr(text, "summary: 1 appended, 1 executed once, 0 more than once, 0 not seen; first list to have it: next flip 1, one later 0"));
  assert(strstr(text, "summary: 10 appended, 10 executed once, 0 more than once, 0 not seen; first list to have it: next flip 10"));
  assert(strstr(text, "the list of the next flip after the append") && !strstr(text, "CLOCK ORDER DISAGREES"));
  assert(strstr(text, "kill switch set (requested)") && strstr(text, "refused: the kill switch is set"));
  assert(pub->mk.kill == 1 && pub->mk.armed == 0 && pub->mk.va == 0);
  if (getenv("SHOW_LOG")) fputs(text, stdout);

  /* the verdicts the analysis can give: late by one flip, executed twice, not executed */
  pub->mk.kill = 0;
  int *modes[] = {&sim_late, &sim_replay, &sim_drop};
  const char *want[] = {"first list to have it: next flip 0, one later 3, two later 0, none 0",
                        "summary: 3 appended, 0 executed once, 3 more than once, 0 not seen", "summary: 3 appended, 0 executed once, 0 more than once, 3 not seen"};
  for (int k = 0; k < 3; k++) {
    log = tmpfile(); assert(log);
    struct fsr_mk m0; assert(fsr_mk_ctl(1, &m0));
    arm(3); *modes[k] = 1; sim = 1;
    fsr_mk_watch(1, log, area(), m0.n, 500, &m0);
    sim = 0; *modes[k] = 0; pub->mk.armed = 0;
    rewind(log); len = fread(text, 1, sizeof text - 1, log); text[len] = 0; fclose(log);
    if (!strstr(text, want[k])) { fputs(text, stderr); abort(); }
    if (k == 1) assert(strstr(text, "MORE THAN ONCE"));
    if (k == 2) assert(strstr(text, "NOT executed within the window"));
  }
  puts("PASS injector: armed for one and for ten, every append executed once and first seen by the next flip's list,");
  puts("     the kill switch, a request refused while it is set; a marker run after its flip's list, twice, never");

  if (argc == 3) {
    install(argv[2], hook_page);
    select_worker(0); reset_chunk();
    assert(one_call() == 0 && pub->calls == 1);
    puts("PASS default hook on the same execute-only mapping");
  }
  return 0;
}

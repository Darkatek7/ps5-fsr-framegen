/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux x86-64 host test for the actual flat hook and the injector's stream reader.
 * cc -O2 -Wall -Wextra -Werror -fno-stack-protector -Iout/fsr tools/fsr/test-uphook.c -o /tmp/test-uphook
 * /tmp/test-uphook measure.bin [default.bin]
 */
#define _GNU_SOURCE
#define FSR_HOOK_MEASURE
#include <asm/prctl.h>
#include <assert.h>
#include <signal.h>
#include <stdio.h>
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
#define WORKERS 4
static uint8_t *workers[WORKERS];
static uint8_t *ctx, *chunk;
static uint64_t in[22], obj[3][2], chain[3][6], view[3][4], desc[3][4];
static unsigned reads, word_reads;
static int fail_words, change_words, last_page_readable = 1;
static int context_prot[WORKERS];
static struct fsr_pub *const pub = (void *)FSR_PUB_ADDR;
static uint64_t *cb;
static uint32_t *kicks;

static int mapped(uint64_t addr, size_t size, const void *base, size_t len) {
  return addr >= (uintptr_t)base && addr - (uintptr_t)base <= len && size <= len - (addr - (uintptr_t)base);
}

static int worker_index(uint64_t addr, size_t size) {
  for (int i = 0; i < WORKERS; i++)
    if (mapped(addr, size, workers[i], CTX_SIZE)) return i;
  return -1;
}

/* Model the single-page restriction of the SDK fallback and fail on unmapped addresses. */
static int kernel_proc_copyout(pid_t pid, uint64_t addr, void *dst, size_t size) {
  (void)pid;
  assert((addr & (PAGE - 1)) + size <= PAGE);
  if (mapped(addr, size, chunk, 2 * PAGE)) {
    word_reads++;
    if (fail_words) return -1;
    if (change_words && word_reads == 3) *(uint32_t *)addr ^= 1;
  } else if (!mapped(addr, size, pub, sizeof *pub) && worker_index(addr, size) < 0 &&
             !mapped(addr, size, obj, sizeof obj) && !mapped(addr, size, chain, sizeof chain) &&
             !mapped(addr, size, view, sizeof view) && !mapped(addr, size, desc, sizeof desc)) return -1;
  reads++;
  memcpy(dst, (const void *)addr, size);
  return 0;
}

static int kernel_get_vmem_protection(pid_t pid, uint64_t addr, size_t size) {
  (void)pid;
  assert((addr & (PAGE - 1)) + size <= PAGE);
  if (mapped(addr, size, chunk, PAGE)) return PROT_READ | PROT_WRITE;
  if (mapped(addr, size, chunk + PAGE, PAGE)) return last_page_readable ? PROT_READ | PROT_WRITE : PROT_NONE;
  int i = worker_index(addr, size);
  return i < 0 ? -1 : context_prot[i];
}

static int kernel_proc_copyin(pid_t pid, const void *src, uint64_t addr, size_t size) {
  (void)pid;
  assert(mapped(addr, size, pub, sizeof *pub));
  memcpy((void *)addr, src, size);
  return 0;
}

static uint64_t kernel_proc_getlong(pid_t pid, uint64_t addr) {
  uint64_t v = 0;
  kernel_proc_copyout(pid, addr, &v, sizeof v);
  return v;
}

static int write_code(pid_t pid, uint64_t addr, const void *src, size_t size) {
  (void)pid; (void)addr; (void)src; (void)size;
  return -1;
}

static const uint8_t BLOB[1];
static uint32_t g_fsr_hook[4][8];
static const int FT, *const LP_PIPES[] = {&FT};
#define LP_NPIPES 1
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#include "upinject.h"
#pragma GCC diagnostic pop

static struct { uint64_t slot, padding[4], self; } fake_tls;
_Static_assert(__builtin_offsetof(__typeof__(fake_tls), self) == FSR_CTX_TLS, "fake TLS layout");
static const uint32_t packets[] = {0xc0017600, 0x207, 0xa5a5a5a5, 0xc0031500, 32, 18, 1, 0x8041};
static uint64_t args[6];
static int kick_on_apply, init_tls;

struct return_regs { uint64_t rax, rdx; };
typedef struct return_regs (*apply_fn)(uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

static struct return_regs fake_apply(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f) {
  args[0] = a; args[1] = b; args[2] = c; args[3] = d; args[4] = e; args[5] = f;
  if (init_tls) fake_tls.slot = (uintptr_t)ctx;    /* model Apply's first-call initialization */
  if (fake_tls.slot != (uintptr_t)ctx) return (struct return_regs){0x1234, 0x5678};
  if (kick_on_apply) (*kicks)++;
  uint32_t *up = (void *)cb[2];
  for (size_t i = 0; i < sizeof packets / sizeof packets[0]; i++) *up++ = packets[i];
  cb[2] = (uintptr_t)up;
  cb[3] -= 8;                                    /* allocations from the other end are allowed */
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
  memcpy((void *)FSR_HOOK_ADDR, bytes, n);
  assert(mprotect(page, PAGE, PROT_EXEC) == 0);
  memset(pub, 0, sizeof *pub);
  pub->magic = FSR_PUB_MAGIC;
}

static void check_xom(void) {
  /* A successful data read here would make the execute-only test meaningless. */
  const struct rlimit limits = {0, 0};
  assert(setrlimit(RLIMIT_CORE, &limits) == 0);
  pid_t child = fork();
  assert(child >= 0);
  if (!child) _exit(*(const volatile uint8_t *)FSR_HOOK_ADDR);
  int status;
  assert(waitpid(child, &status, 0) == child);
  assert(WIFSIGNALED(status) && WTERMSIG(status) == SIGSEGV);
}

static void reset_chunk(void) {
  cb[0] = (uintptr_t)chunk;
  cb[1] = cb[3] = (uintptr_t)(chunk + 2 * PAGE);
  cb[2] = (uintptr_t)(chunk + PAGE - 8);           /* the packets cross a page boundary */
}

static void select_worker(int i) {
  ctx = workers[i];
  cb = (void *)(ctx + FSR_CTX_CB);
  kicks = (void *)(ctx + FSR_CTX_KICKS);
  fake_tls.slot = (uintptr_t)ctx;
}

static void check_dump(const uint64_t *allowed, size_t nallowed) {
  struct fsr_call call = pub->last;
  struct fsr_stream_dump dump;
  assert(fsr_stream_span(&call, allowed, nallowed) == STREAM_OK);
  assert(call.s[0].cb[3] == call.s[1].cb[3] + 8);
  word_reads = 0;
  assert(fsr_stream_copy(1, &call, pub->seq2, &dump) == STREAM_OK);
  assert(word_reads == 4 && dump.got == 8 && dump.total == 8);
  assert(!memcmp(dump.words, packets, sizeof packets));
  FILE *log = tmpfile();
  assert(log);
  fsr_words_log(log, dump.words, dump.got, dump.total);
  rewind(log);
  char text[1024] = {0};
  assert(fread(text, 1, sizeof text - 1, log) > 0);
  assert(strstr(text, "SET_SH_REG") && strstr(text, "0xb81c..0xb81c") && strstr(text, "DISPATCH_DIRECT"));
  fclose(log);
  fail_words = 1;
  assert(fsr_stream_copy(1, &call, pub->seq2, &dump) == STREAM_READ);
  fail_words = 0;
  last_page_readable = 0;
  word_reads = 0;
  assert(fsr_stream_copy(1, &call, pub->seq2, &dump) == STREAM_READ && word_reads == 0);
  last_page_readable = 1;
  assert(fsr_stream_copy(1, &call, pub->seq2 - 2, &dump) == STREAM_RACE);
  change_words = 1; word_reads = 0;
  assert(fsr_stream_copy(1, &call, pub->seq2, &dump) == STREAM_RACE);
  change_words = 0;
  uint64_t target = call.s[0].cb[0];
  const uint32_t flip_words[] = {
    0xffff1000, 0x80000000,
    0xc0031000, 0xc0023f00, (uint32_t)target, (uint32_t)(target >> 32), 0x802000,
    0xc0023f00, (uint32_t)target, (uint32_t)(target >> 32), 0x802000,
    0xc0023f00, (uint32_t)target, (uint32_t)(target >> 32),
  };
  struct fsr_ib_summary ibs = fsr_flip_ibs(flip_words, sizeof flip_words / sizeof flip_words[0], &call);
  assert(ibs.walked == 11 && ibs.count == 1 && ibs.matches == 1 && ibs.covers_apply == 1 && ibs.first_match == target);
  call.s[1].cb[2]++;
  assert(fsr_stream_span(&call, allowed, nallowed) == STREAM_PTR);
}

int main(int argc, char **argv) {
  assert(argc == 2 || argc == 3);
  assert(sysconf(_SC_PAGESIZE) == PAGE);
  void *hook_page = map_at(FSR_HOOK_ADDR), *apply_page = map_at(FSR_UP_APPLY);
  map_at(FSR_PUB_ADDR);
  const uint8_t jmp[] = {0xff, 0x25, 0, 0, 0, 0};
  const apply_fn target = fake_apply;
  memcpy((void *)FSR_UP_APPLY, jmp, sizeof jmp);
  memcpy((void *)(FSR_UP_APPLY + sizeof jmp), &target, sizeof target);
  assert(mprotect(apply_page, PAGE, PROT_READ | PROT_EXEC) == 0);

  chunk = mmap(NULL, 2 * PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  void *garbage = mmap(NULL, CTX_SIZE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  assert(chunk != MAP_FAILED && garbage != MAP_FAILED);
  for (int i = 0; i < WORKERS; i++) {
    context_prot[i] = PROT_READ | PROT_WRITE;
    workers[i] = mmap(NULL, CTX_SIZE, context_prot[i], MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(workers[i] != MAP_FAILED);
    select_worker(i);
    reset_chunk();
    cb[4] = FSR_CTX_GROW; cb[5] = (uintptr_t)ctx; cb[6] = 4;
    *kicks = 17 + i;
    *(uint64_t *)(ctx + FSR_CTX_FLAGS) = 1 + 2 * i;
  }
  select_worker(0);
  fake_tls.self = (uintptr_t)&fake_tls.self;
  const int inputs[] = {5, 1, 0};
  for (size_t i = 0; i < 3; i++) {
    in[inputs[i]] = (uintptr_t)obj[i]; obj[i][1] = (uintptr_t)chain[i];
    chain[i][5] = (uintptr_t)view[i]; view[i][3] = (uintptr_t)desc[i];
    for (size_t j = 0; j < 4; j++) desc[i][j] = 0x9988776600123456ull + 16 * i + j;
  }

  install(argv[1], hook_page);
  check_xom();
  struct mh_state s = {.cb_dumped = 1, .cb_dump = {[4] = FSR_CTX_GROW, [5] = (uintptr_t)ctx}};
  uint64_t verified = 0, allowed[FSR_CTX_MAX] = {0};
  context_prot[0] = PROT_NONE;
  assert(fsr_flip_context(1, &s, &verified) && reads == 0);
  context_prot[0] = PROT_READ | PROT_WRITE;
  assert(!fsr_flip_context(1, &s, &verified) && verified == (uintptr_t)ctx && reads == 3);
  const uint64_t candidates[] = {(uintptr_t)workers[0], (uintptr_t)garbage, (uintptr_t)workers[1],
                                 (uintptr_t)workers[2], (uintptr_t)workers[3]};
  FILE *log = tmpfile();
  assert(log);
  size_t nallowed = 0;
  assert(fsr_publish_contexts(1, log, 0, candidates, sizeof candidates / sizeof candidates[0], allowed, &nallowed));
  assert(nallowed == WORKERS && pub->stream_epoch);
  fake_tls.slot = (uintptr_t)garbage;
  init_tls = 1;
  call_hook();
  init_tls = 0;
  assert(pub->calls == 1 && pub->seq == 2 && pub->seq2 == 2);
  assert(pub->last.s[0].ctx == (uintptr_t)garbage && !fsr_side_valid(&pub->last.s[0]));
  assert(pub->last.s[1].ctx == verified && fsr_side_valid(&pub->last.s[1]));
  assert(pub->last.s[1].flags == 1 && pub->last.s[1].kr == (4ull << 32 | 17));
  assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_CTX);
  struct fsr_pub snapshot;
  assert(fsr_up_read(1, &snapshot));
  fsr_measure_desc(1, &snapshot);
  assert(!memcmp(snapshot.words, desc, sizeof desc));
  puts("PASS execute-only hook, six arguments and RAX/RDX, first call with inaccessible TLS context, descriptor copyout");

  for (int i = 0; i < WORKERS; i++) {
    select_worker(i);
    reset_chunk();
    call_hook();
    assert(fsr_side_valid(&pub->last.s[0]) && fsr_side_valid(&pub->last.s[1]));
    assert(pub->last.s[0].flags == (uint64_t)(1 + 2 * i));
    check_dump(allowed, nallowed);
    if (i == 0) {
      fake_tls.slot = (uintptr_t)garbage;
      call_hook();
      assert(pub->last.s[0].ctx == (uintptr_t)garbage && pub->last.s[1].ctx == (uintptr_t)garbage);
      assert(!fsr_side_valid(&pub->last.s[0]) && !fsr_side_valid(&pub->last.s[1]));
      assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_UNVERIFIED);
    }
  }
  select_worker(0);
  reset_chunk(); kick_on_apply = 1; call_hook(); kick_on_apply = 0;
  assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_KICK);
  reset_chunk(); cb[5] = 0; call_hook(); cb[5] = verified;
  assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_OWNER);
  reset_chunk(); cb[4] = 0; call_hook(); cb[4] = FSR_CTX_GROW;
  assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_OWNER);

  assert(!fsr_stream_epoch(1, 0));
  reset_chunk(); call_hook();
  assert(pub->last.s[0].ctx == verified && pub->last.s[1].ctx == verified);
  assert(!fsr_side_valid(&pub->last.s[0]) && !fsr_side_valid(&pub->last.s[1]));
  assert(mprotect(workers[1], CTX_SIZE, PROT_NONE) == 0);
  context_prot[1] = PROT_NONE;
  fake_tls.slot = (uintptr_t)workers[1];
  call_hook();                                    /* discovery still captures the raw TLS address */
  assert(pub->last.s[0].ctx == (uintptr_t)workers[1] && !fsr_side_valid(&pub->last.s[0]));
  memset(allowed, 0, sizeof allowed);
  nallowed = 0;
  assert(fsr_publish_contexts(1, log, 0, candidates, sizeof candidates / sizeof candidates[0], allowed, &nallowed));
  assert(nallowed == WORKERS - 1);
  call_hook();                                    /* Apply stub leaves this inaccessible worker alone */
  assert(pub->last.s[1].ctx == (uintptr_t)workers[1] && !fsr_side_valid(&pub->last.s[1]));
  assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_UNVERIFIED);
  select_worker(2);
  reset_chunk(); call_hook();
  assert(fsr_stream_span(&pub->last, allowed, nallowed) == STREAM_OK);
  rewind(log);
  char text[2048] = {0};
  assert(fread(text, 1, sizeof text - 1, log) > 0);
  assert(strstr(text, "verified (grow") && strstr(text, "refused: command buffer fields are unreadable"));
  fclose(log);
  puts("PASS four verified workers, inaccessible TLS between verified calls, newly unreadable worker refused on revalidation");
  puts("PASS page-checked PM4 copy and IB decode, refusal on kick, bad identity/bounds, and changed data");

  if (argc == 3) {
    install(argv[2], hook_page);
    reset_chunk(); call_hook();
    assert(pub->calls == 1 && pub->seq == 2 && !pub->seq2);
    assert(!memcmp(pub->words, desc, sizeof desc));
    puts("PASS default hook on execute-only mapping");
  }
  return 0;
}

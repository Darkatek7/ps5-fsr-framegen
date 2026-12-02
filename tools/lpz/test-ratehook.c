/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Linux x86-64 host test for the game's flip-rate import through LPZ (LPZ-Framegen fb46a6e; FSR test builds):
 *  - the real lpz_rate bytes the injector embeds (out/ratehook_bin.h, from lpz/source/mihawk/ratehook.c), run in an
 *    execute-only mapping at two of the addresses the injector may choose, against LPZ's state at its own address and a
 *    fake system function: what is held, what passes, what it counts, and that it touches nothing else;
 *  - the placement in the padding (lpz/source/mihawk/cave.h) on made-up paddings: VI-Patch's pieces taken even when
 *    they hold zeros, unknown bytes with their margin, our own code found again, the fallback;
 *  - the injector's install, retry and restore (lpz/source/mihawk/rateinject.h) against a fake game: the import slot is
 *    changed only while it holds the system function and put back only while it holds ours.
 * Build after tools/docker-build.sh (it writes out/ratehook_bin.h), from the repository's root:
 *   cc -O2 -Wall -Wextra -Werror -fno-stack-protector -DLPZ_FSR -Iout -Ilpz/source/mihawk tools/lpz/test-ratehook.c -o /tmp/test-ratehook && /tmp/test-ratehook
 */
#define _GNU_SOURCE
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include "state.h"

static int checks, failed;
#define CHECK(c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "%s:%d: FAILED: %s\n", __FILE__, __LINE__, #c); } } while (0)

/* ---------------------------------------------------------------- a fake game for the injector's side */
static uint8_t g_pad[0x936A400 - 0x9369300];
static uint64_t g_got, g_sys = 0x812345670ULL;
static int g_refuse_write, g_spill, g_writes, g_got_writes, g_held;
static uint64_t kernel_proc_getlong(pid_t pid, intptr_t a) { (void)pid; return a == (intptr_t)MH_RATE_GOT ? g_got : 0; }
static int kernel_proc_copyout(pid_t pid, intptr_t a, void *b, size_t n) {
  (void)pid;
  if (a < 0x9369300 || a + n > 0x936A400) return -1;
  memcpy(b, g_pad + (a - 0x9369300), n); return 0;
}
static int write_code(pid_t pid, intptr_t a, const void *b, size_t n) {
  (void)pid; g_writes++;
  if (g_refuse_write) return -1;
  if (a == (intptr_t)MH_RATE_GOT && n == 8) { memcpy(&g_got, b, 8); g_got_writes++; return 0; }
  if (a < 0x9369300 || a + n > 0x936A400) return -1;
  memcpy(g_pad + (a - 0x9369300), b, n);
  if (g_spill) memset(g_pad + (a - 0x9369300) + n, 0xee, 4);   /* the SDK's old fault: more than n bytes written */
  return 0;
}
static int lpz_game_held(pid_t pid) { (void)pid; return g_held; }
#include "rateinject.h"

/* ---------------------------------------------------------------- the routine itself */
static volatile struct mh_state *const S = (volatile struct mh_state *)MH_STATE_ADDR;
static int sys_calls, sys_handle, sys_rate;
static int fake_sys(int handle, int rate) { sys_calls++; sys_handle = handle; sys_rate = rate; return (int)0x80290000 + rate; }
typedef int (*rate_fn)(int, int);

static void *map_page(uint64_t addr, int prot) {
  void *p = (void *)(addr & ~0xfffULL);
  if (mmap(p, 0x1000, prot, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) != p) { perror("mmap"); exit(2); }
  return p;
}
static void running(void) {   /* frame generation at 60 Hz, as LPZ's routine leaves the state */
  memset((void *)S, 0x5a, sizeof *S);   /* every other byte: something the routine must not touch */
  S->magic = MH_MAGIC; S->stage = 5; S->req_stop = 0; S->rate_mode = 1;
  S->fn_rate_game = (uint64_t)(uintptr_t)fake_sys;
  S->game_rate_calls = 0; S->game_rate_held = 0; S->game_rate_last = -7;
}
static int untouched(const struct mh_state *before) {   /* all but the three fields the routine writes */
  struct mh_state a = *(const struct mh_state *)S, b = *before;
  a.game_rate_calls = b.game_rate_calls = 0; a.game_rate_held = b.game_rate_held = 0; a.game_rate_last = b.game_rate_last = 0;
  return !memcmp(&a, &b, sizeof a);
}
/* one call: what it returned, whether the system function was called, the counters after it */
static void call(uint64_t at, int handle, int rate, int want_rc, int want_sys, uint32_t calls, uint32_t held) {
  struct mh_state before = *(const struct mh_state *)S;
  int n = sys_calls;
  int rc = ((rate_fn)(uintptr_t)at)(handle, rate);
  CHECK(rc == want_rc);
  CHECK(sys_calls - n == want_sys);
  if (want_sys) CHECK(sys_handle == handle && sys_rate == rate);
  CHECK(S->game_rate_calls == calls && S->game_rate_held == held && S->game_rate_last == rate);
  CHECK(untouched(&before));
}
static void test_routine(uint64_t at) {
  running();
  call(at, 0x51, 1, 0, 0, 1, 1);                         /* 30 Hz while frame generation runs at 60 Hz: held */
  call(at, 0x51, 2, 0, 0, 2, 2);                         /* 20 Hz: held */
  call(at, 0x51, 0, (int)0x80290000, 1, 3, 2);           /* 60 Hz: passes */
  call(at, -3, 1, 0, 0, 4, 3);                           /* any handle */
  S->rate_mode = 2; call(at, 0x51, 1, (int)0x80290001, 1, 5, 3);   /* LPZ at 30 Hz (frame generation off): passes */
  S->rate_mode = 0; call(at, 0x51, 1, (int)0x80290001, 1, 6, 3);   /* rate untouched by LPZ: passes */
  S->rate_mode = 1; S->stage = 3; call(at, 0x51, 1, (int)0x80290001, 1, 7, 3);   /* LPZ not running (a switch): passes */
  S->stage = 5; S->req_stop = 1; call(at, 0x51, 1, (int)0x80290001, 1, 8, 3);    /* LPZ stopping: passes */
  S->req_stop = 0; S->magic = 0; call(at, 0x51, 1, (int)0x80290001, 1, 9, 3);    /* no LPZ state: passes */
  S->magic = MH_MAGIC; call(at, 0x51, 1, 0, 0, 10, 4);  /* and held again */
  S->fn_rate_game = 0; S->rate_mode = 2; call(at, 0x51, 1, 0, 0, 11, 4);         /* never a call to 0 */
}
static void test_xom(uint64_t at) {   /* the page really is execute-only: a data read of the routine kills */
  const struct rlimit none = {0, 0};
  setrlimit(RLIMIT_CORE, &none);
  pid_t child = fork();
  if (!child) _exit(*(const volatile uint8_t *)(uintptr_t)at);
  int st = 0; waitpid(child, &st, 0);
  CHECK(WIFSIGNALED(st) && WTERMSIG(st) == SIGSEGV);
}

/* ---------------------------------------------------------------- placement */
static uint8_t A[LPZ_CAVE_N];
static void fill(uint64_t va, size_t n, uint8_t v) { memset(A + (va - LPZ_CAVE_LO), v, n); }
static void piece_on(uint64_t va, uint32_t len) {   /* a known piece's code: from the padding's start on */
  for (uint64_t x = va; x < va + len; x++) if (x >= LPZ_CAVE_LO && x < LPZ_CAVE_HI) A[x - LPZ_CAVE_LO] = 0x90;
}
static void test_cave(void) {
  int again; const size_t n = sizeof RATEHOOK;
  memset(A, 0, sizeof A);
  /* the owner's console (run 76): zeros all through: the usual place */
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == LPZ_RATE_PREF && !again);
  /* VI-Patch's pieces are taken while they hold zeros: a usual place inside one is not used */
  CHECK(lpz_cave_place(A, RATEHOOK, n, 0x9369400, &again) == LPZ_RATE_PREF);
  CHECK(!lpz_cave_free(A, 0x9369300, n) && !lpz_cave_free(A, 0x9369800, 64) && !lpz_cave_free(A, 0x936A3C0, 8));
  /* the usual place lies between two pieces: "First person" and "Unlock hidden settings" switched on, no margin to them */
  piece_on(0x93692e0, 156); piece_on(0x9369400, 331);
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == LPZ_RATE_PREF && !again);
  char on[160]; lpz_cave_present(A, on, sizeof on);
  CHECK(!strcmp(on, "First person, Unlock hidden settings"));
  /* every piece on: names once each */
  for (size_t k = 0; k < LPZ_CAVE_NKNOWN; k++) piece_on(LPZ_CAVE_KNOWN[k].va, LPZ_CAVE_KNOWN[k].len);
  lpz_cave_present(A, on, sizeof on);
  CHECK(!strcmp(on, "First person, Unlock hidden settings, an outfit patch, a character swap, Ultrawide 21:9 or 32:9, FOV"));
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == LPZ_RATE_PREF);
  /* a byte of an unknown patch near the usual place (inside the margin): no room at all for the routine, so refused */
  memset(A, 0, sizeof A); fill(0x936937e, 1, 0xc3);
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == 0);
  memset(A, 0, sizeof A); fill(0x93693f0, 1, 0x01);
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == 0);
  /* just beyond the margin: free again */
  memset(A, 0, sizeof A); fill(LPZ_RATE_PREF - LPZ_CAVE_MARGIN - 1, 1, 0xc3);
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == LPZ_RATE_PREF);
  /* the fallback, for a smaller piece: the first free 0x40-aligned place outside the pieces and the margins */
  memset(A, 0, sizeof A); fill(0x9369390, 1, 0xc3);
  static const uint8_t small[24] = {0x31, 0xc0, 0xc3};
  CHECK(lpz_cave_place(A, small, sizeof small, LPZ_RATE_PREF, &again) == 0x93693c0 && !again);
  fill(0x93693d0, 1, 0xc3);   /* that one taken too: the next is behind a piece that ends at 0x936a1f5, before "Ultrawide" */
  CHECK(lpz_cave_place(A, small, sizeof small, LPZ_RATE_PREF, &again) == 0x936a200);
  /* our own code from an earlier start: found again, at the usual place or another */
  memset(A, 0, sizeof A); memcpy(A + (LPZ_RATE_PREF - LPZ_CAVE_LO), RATEHOOK, n);
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == LPZ_RATE_PREF && again);
  memset(A, 0, sizeof A); memcpy(A, RATEHOOK, n);
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == LPZ_CAVE_LO && again);
  /* another build's routine at the usual place (not our bytes, not zero): no room */
  memset(A, 0, sizeof A); memcpy(A + (LPZ_RATE_PREF - LPZ_CAVE_LO), RATEHOOK, n); A[LPZ_RATE_PREF - LPZ_CAVE_LO + 20] ^= 1;
  CHECK(lpz_cave_place(A, RATEHOOK, n, LPZ_RATE_PREF, &again) == 0);
  CHECK(LPZ_RATE_PREF + LPZ_RATE_MAX <= 0x9369400 && LPZ_RATE_PREF >= 0x93692e0 + 156);
}

/* ---------------------------------------------------------------- the injector's install, retry and restore */
static uint8_t at_pref(size_t i) { return g_pad[LPZ_RATE_PREF - LPZ_CAVE_LO + i]; }
static void reset_game(uint64_t got) {
  memset(g_pad, 0, sizeof g_pad); g_got = got; g_refuse_write = g_spill = 0; g_writes = g_got_writes = 0; g_held = 0;
  g_rate_at = g_rate_sys = 0; g_rate_hooked = g_rate_retry = 0;
}
static void test_inject(void) {
  FILE *f = fopen("/dev/null", "w");
  /* the slot holds the system function: the routine at its usual place, the slot at it; put back at the end */
  reset_game(g_sys);
  lpz_rate_install(1, f, g_sys);
  CHECK(g_rate_hooked && g_got == LPZ_RATE_PREF && g_rate_at == LPZ_RATE_PREF && at_pref(0) == RATEHOOK[0] && g_got_writes == 1);
  CHECK(!memcmp(g_pad + (LPZ_RATE_PREF - LPZ_CAVE_LO), RATEHOOK, sizeof RATEHOOK));
  lpz_rate_remove(1, f);
  CHECK(!g_rate_hooked && g_got == g_sys && g_got_writes == 2);
  /* a second start in the same game session: the routine found again, not written again; the slot set */
  g_writes = g_got_writes = 0;
  lpz_rate_install(1, f, g_sys);
  CHECK(g_rate_hooked && g_got == LPZ_RATE_PREF && g_writes == 1 && g_got_writes == 1);
  /* the earlier injector ended without putting the slot back: already there, nothing written */
  g_writes = g_got_writes = 0; g_rate_hooked = 0;
  lpz_rate_install(1, f, g_sys);
  CHECK(g_rate_hooked && g_writes == 0);
  /* at the end someone else took the slot: left as it is */
  g_got = 0x900000000ULL; g_got_writes = 0;
  lpz_rate_remove(1, f);
  CHECK(g_got == 0x900000000ULL && g_got_writes == 0);
  /* the slot holds something else (another patch, or not bound yet): nothing written, a retry once it holds sys */
  reset_game(0x9367000);
  lpz_rate_install(1, f, g_sys);
  CHECK(!g_rate_hooked && g_writes == 0 && g_rate_retry && at_pref(0) == 0);
  lpz_rate_retry(1, f, 15); CHECK(!g_rate_hooked && g_writes == 0);   /* still not sys */
  g_got = g_sys;
  lpz_rate_retry(1, f, 14); CHECK(!g_rate_hooked);                    /* only every 10 loops */
  g_held = 1; lpz_rate_retry(1, f, 25); CHECK(!g_rate_hooked);        /* not while the game is stopped or closing */
  g_held = 0; lpz_rate_retry(1, f, 35); CHECK(g_rate_hooked && g_got == LPZ_RATE_PREF && !g_rate_retry);
  /* no room (an unknown patch's code at the usual place): refused, the slot untouched */
  reset_game(g_sys); memset(g_pad + (LPZ_RATE_PREF - LPZ_CAVE_LO), 0xcc, 16);
  lpz_rate_install(1, f, g_sys);
  CHECK(!g_rate_hooked && g_got == g_sys && g_writes == 0);
  /* the routine cannot be written: the slot untouched */
  reset_game(g_sys); g_refuse_write = 1;
  lpz_rate_install(1, f, g_sys);
  CHECK(!g_rate_hooked && g_got == g_sys && g_got_writes == 0);
  /* the routine's write changed bytes beyond it: the slot untouched */
  reset_game(g_sys); g_spill = 1;
  lpz_rate_install(1, f, g_sys);
  CHECK(!g_rate_hooked && g_got == g_sys && g_got_writes == 0 && at_pref(0) == RATEHOOK[0]);
  /* the system function not resolved: nothing at all */
  reset_game(g_sys);
  lpz_rate_install(1, f, 0);
  CHECK(!g_rate_hooked && g_writes == 0);
  /* the report: one line in 10 loops when the game called */
  struct mh_state s; memset(&s, 0, sizeof s); reset_game(g_sys); g_rate_hooked = 1;
  s.game_rate_calls = 3; s.game_rate_held = 2; s.game_rate_last = 1;
  char buf[512]; FILE *m = fmemopen(buf, sizeof buf, "w");
  lpz_rate_report(m, &s, 8); fflush(m); CHECK(ftell(m) == 0);
  lpz_rate_report(m, &s, 9); fflush(m); CHECK(strstr(buf, "3 times (last value 1), 2 held at 60 Hz"));
  long at = ftell(m); lpz_rate_report(m, &s, 19); fflush(m); CHECK(ftell(m) == at);   /* nothing new: no line */
  fclose(m); fclose(f);
}

int main(void) {
  test_cave();
  test_inject();
  map_page(MH_STATE_ADDR, PROT_READ | PROT_WRITE);
  uint8_t *code = map_page(0x9369000, PROT_READ | PROT_WRITE);
  const uint64_t places[2] = {LPZ_RATE_PREF, LPZ_CAVE_LO};   /* the usual place, and another the fallback may give */
  for (int i = 0; i < 2; i++) memcpy(code + (places[i] & 0xfff), RATEHOOK, sizeof RATEHOOK);
  if (mprotect(code, 0x1000, PROT_EXEC)) { perror("mprotect"); return 2; }
  for (int i = 0; i < 2; i++) { test_xom(places[i]); test_routine(places[i]); }
  printf("test-ratehook: %zu bytes of lpz_rate, %d checks, %d failed\n", sizeof RATEHOOK, checks, failed);
  return failed != 0;
}

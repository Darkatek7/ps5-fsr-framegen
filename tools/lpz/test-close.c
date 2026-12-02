/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux host test for the game-close safety taken from LPZ-Framegen (Lilpez): the guard of lpz/source/gameguard.h
 * (c65686d, 6ce95b6) against a fake sysctl(KERN_PROC_PID) and fake copies, the launcher's wait before boot3
 * (lpz/source/auto/quiet.h, d79bc97) fed with a fake process list a second at a time, and the previous session's log
 * (lpz/source/logkeep.h, 3336d4c) on real files in a temporary folder. Built twice: as the injector has the guard
 * (LPZ_GUARD_PAUSE=1: a stopped game is not touched) and as boot3 has it (no pause: boot3 stops the game itself).
 *   cc -O2 -Wall -Wextra -Werror tools/lpz/test-close.c -o /tmp/test-close && /tmp/test-close
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_GUARD_PAUSE=1 tools/lpz/test-close.c -o /tmp/test-close-p && /tmp/test-close-p
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

static int failed, checks;
#define CHECK(c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "%s:%d: FAILED: %s\n", __FILE__, __LINE__, #c); } } while (0)

/* ---- stand-ins for <sys/sysctl.h>, <sys/user.h> and <ps5/kernel.h> */
struct kinfo_proc { int ki_structsize; int ki_layout; char pad0[56]; long ki_flag; char pad1[300]; char ki_stat; char pad2[64]; };
#define CTL_KERN 1
#define KERN_PROC 14
#define KERN_PROC_PID 1
static struct { pid_t pid; int exists, err; long flag; char stat; size_t reply; } g_k;   /* the one process the fake kernel knows */
static unsigned n_sysctl, n_in, n_out, n_long;
static int fake_sysctl(const int *mib, unsigned n, void *old, size_t *oldlen, const void *nw, size_t nl) {
  n_sysctl++;
  if (n != 4 || mib[0] != CTL_KERN || mib[1] != KERN_PROC || mib[2] != KERN_PROC_PID || nw || nl) { errno = EINVAL; return -1; }
  if (g_k.err) { errno = g_k.err; return -1; }
  if (mib[3] != g_k.pid || !g_k.exists) { errno = ESRCH; return -1; }
  struct kinfo_proc k; memset(&k, 0, sizeof k); k.ki_structsize = sizeof k; k.ki_flag = g_k.flag; k.ki_stat = g_k.stat;
  size_t give = g_k.reply ? g_k.reply : sizeof k;
  if (give > *oldlen) give = *oldlen;
  memcpy(old, &k, give); *oldlen = give;
  return 0;
}
#define sysctl fake_sysctl
static int kernel_proc_copyin(pid_t pid, const void *buf, intptr_t addr, size_t len) { (void)pid; (void)buf; (void)addr; (void)len; n_in++; return 0; }
static int kernel_proc_copyout(pid_t pid, intptr_t addr, void *buf, size_t len) { (void)pid; (void)addr; memset(buf, 0xab, len); n_out++; return 0; }
static uint64_t kernel_proc_getlong(pid_t pid, intptr_t addr) { (void)pid; (void)addr; n_long++; return 0x1234; }

#define LPZ_GUARD_COPIES
#include "../../lpz/source/gameguard.h"
#include "../../lpz/source/auto/quiet.h"
#include "../../lpz/source/logkeep.h"

enum { RUN, WEXIT, ZOMB, STOP, STOPSIG, GONE, EPERMERR, SHORT };
static void game(pid_t pid, int how) {
  memset(&g_k, 0, sizeof g_k); g_k.pid = pid; g_k.exists = how != GONE; g_k.stat = 2;   /* SRUN */
  if (how == WEXIT) g_k.flag = P_WEXIT;
  if (how == ZOMB) g_k.stat = SZOMB;
  if (how == STOP) g_k.stat = SSTOP;
  if (how == STOPSIG) g_k.flag = 0x20000;
  if (how == EPERMERR) g_k.err = EPERM;
  if (how == SHORT) { g_k.flag = P_WEXIT; g_k.reply = __builtin_offsetof(struct kinfo_proc, ki_stat); }
}

static void test_state(void) {
  game(100, RUN);     CHECK(lpz_game_state(100) == LPZ_GAME_RUNS);
  game(100, WEXIT);   CHECK(lpz_game_state(100) == LPZ_GAME_LEAVING);
  game(100, ZOMB);    CHECK(lpz_game_state(100) == LPZ_GAME_LEAVING);
  game(100, GONE);    CHECK(lpz_game_state(100) == LPZ_GAME_LEAVING);        /* ESRCH counts as gone */
  game(100, STOP);    CHECK(lpz_game_state(100) == LPZ_GAME_STOPPED);
  game(100, STOPSIG); CHECK(lpz_game_state(100) == LPZ_GAME_STOPPED);
  CHECK(g_game_flag == 0x20000 && g_game_stat == 2);                         /* kept for the log */
  game(100, EPERMERR); CHECK(lpz_game_state(100) == LPZ_GAME_RUNS);          /* another error blocks nothing */
  game(100, SHORT);   CHECK(lpz_game_state(100) == LPZ_GAME_RUNS);           /* a reply without ki_stat is not believed */
  unsigned n0 = n_sysctl;
  CHECK(lpz_game_state(0) == LPZ_GAME_RUNS && lpz_game_state(-1) == LPZ_GAME_RUNS && n_sysctl == n0);   /* no pid: not asked */
  /* the launcher's question: a stopped game (boot3 holds it with SIGSTOP) is not leaving */
  game(100, STOP);    CHECK(!lpz_game_leaving(100));
  game(100, WEXIT);   CHECK(lpz_game_leaving(100));
  game(100, RUN);     CHECK(!lpz_game_leaving(100));
}

static void test_guard(void) {
  uint8_t b[8]; uint64_t v;
  g_gone_pid = 0; g_game_paused = 0;
  /* running: every copy goes through, after one question */
  game(200, RUN); n_in = n_out = n_long = 0; unsigned s0 = n_sysctl, r0 = g_guard_refused;
  CHECK(!kernel_proc_copyout(200, 0x1000, b, 8) && n_out == 1 && b[0] == 0xab);
  CHECK(!kernel_proc_copyin(200, b, 0x1000, 8) && n_in == 1);
  CHECK(kernel_proc_getlong(200, 0x1000) == 0x1234 && n_long == 1);
  CHECK(n_sysctl == s0 + 3 && g_guard_refused == r0 && !lpz_game_held(200));
  /* stopped (rest mode): refused by the injector only */
  game(200, STOP); n_in = n_out = n_long = 0;
  int rin = kernel_proc_copyin(200, b, 0x1000, 8), rout = kernel_proc_copyout(200, 0x1000, b, 8);
  v = kernel_proc_getlong(200, 0x1000);
#if LPZ_GUARD_PAUSE
  CHECK(rin == -1 && rout == -1 && v == 0 && n_in == 0 && n_out == 0 && n_long == 0);
  CHECK(g_game_paused && lpz_game_held(200) && g_guard_refused == r0 + 3);
  game(200, RUN);                                                             /* running again: copies go through, the flag clears */
  CHECK(!kernel_proc_copyout(200, 0x1000, b, 8) && !g_game_paused && !lpz_game_held(200));
#else
  CHECK(rin == 0 && rout == 0 && v == 0x1234 && n_in == 1 && n_out == 1 && n_long == 1);   /* boot3: it stopped the game itself */
  CHECK(!g_game_paused && !lpz_game_held(200) && g_guard_refused == r0);
#endif
  /* leaving: refused, and the pid stays refused without asking again, even if the kernel's answer changes (pid reused) */
  game(200, WEXIT); n_in = n_out = n_long = 0; r0 = g_guard_refused;
  CHECK(kernel_proc_copyin(200, b, 0x1000, 8) == -1 && g_gone_pid == 200 && lpz_game_held(200));
  game(200, RUN); s0 = n_sysctl;
  CHECK(kernel_proc_copyout(200, 0x1000, b, 8) == -1 && kernel_proc_getlong(200, 0x1000) == 0 && lpz_game_blocked(200));
  CHECK(n_sysctl == s0 && n_in == 0 && n_out == 0 && n_long == 0 && g_guard_refused == r0 + 3);
  /* another pid (the next game) is asked anew */
  game(201, RUN);
  CHECK(!kernel_proc_copyout(201, 0x1000, b, 8) && n_out == 1 && !lpz_game_held(201));
  /* gone from the list (ESRCH) and a zombie are leaving too */
  game(202, GONE); CHECK(kernel_proc_copyout(202, 0x1000, b, 8) == -1 && g_gone_pid == 202);
  game(203, ZOMB); CHECK(kernel_proc_copyin(203, b, 0x1000, 8) == -1 && g_gone_pid == 203);
  /* a sysctl that fails otherwise blocks nothing */
  game(204, EPERMERR); n_out = 0; CHECK(!kernel_proc_copyout(204, 0x1000, b, 8) && n_out == 1);
}

/* The launcher's wait, one step a second over a timeline of "the game is in the list" (1) or not (0); boot3 goes out
 * at the first step that returns 1. Returns that step, or -1 if the timeline ends before. */
static int wait_until(struct lpz_quiet *q, const char *timeline) {
  for (int i = 0; timeline[i]; i++) if (lpz_quiet_step(q, timeline[i] == '1')) return i;
  return -1;
}
static void test_quiet(void) {
  struct lpz_quiet q = {0};
  /* the launcher's first cycle, no game anywhere: boot3 at once */
  CHECK(wait_until(&q, "0") == 0 && q.back == 0);
  lpz_quiet_sent(&q);
  /* the game was seen (step 2), then closed (step 3 sets left): boot3 only after 10 s in a row, never 2 to 4 s after */
  lpz_quiet_step(&q, 1); q.left = 1;
  CHECK(wait_until(&q, "000000000") == -1);
  CHECK(lpz_quiet_step(&q, 0) == 1 && q.quiet == LPZ_QUIET_S && q.back == 0);
  lpz_quiet_sent(&q);
  /* the launcher started with the game open (cycle 1): it waits for the close and the 10 s too (upstream: at once) */
  CHECK(wait_until(&q, "11111" "000000000" "0") == 14 && q.back == 0);
  lpz_quiet_sent(&q);
  /* the game started again 4 s after its close: counted once, and the wait goes on until it has been gone 10 s */
  lpz_quiet_step(&q, 1); q.left = 1;
  CHECK(wait_until(&q, "0000" "11111111111111111111" "000000000") == -1 && q.back == 1);
  CHECK(lpz_quiet_step(&q, 0) == 1);
  lpz_quiet_sent(&q);
  /* the game's process back in the list for one poll during the teardown: the count starts again */
  lpz_quiet_step(&q, 1); q.left = 1; int b1 = q.back;
  CHECK(wait_until(&q, "000000000" "1" "0000000000") == 19 && q.back == b1 + 1);
  CHECK(!lpz_quiet_tell(&q));                       /* a hiccup inside the teardown: no toast */
  lpz_quiet_sent(&q);
  CHECK(!lpz_quiet_tell(&q));
  /* started again 4 s after the close and kept: told once, after LPZ_QUIET_S steps with it, not before */
  lpz_quiet_step(&q, 1); q.left = 1;
  wait_until(&q, "0000" "111111111");
  CHECK(q.here == LPZ_QUIET_S - 1 && !lpz_quiet_tell(&q));
  lpz_quiet_step(&q, 1);
  CHECK(lpz_quiet_tell(&q) && !lpz_quiet_tell(&q));
  lpz_quiet_step(&q, 1);
  CHECK(!lpz_quiet_tell(&q));
  lpz_quiet_sent(&q);
  /* back for 3 s, gone 2 s, back for good: told once, LPZ_QUIET_S steps into the last stay */
  lpz_quiet_step(&q, 1); q.left = 1;
  wait_until(&q, "00" "111" "00" "111111111");
  CHECK(!lpz_quiet_tell(&q));
  lpz_quiet_step(&q, 1);
  CHECK(lpz_quiet_tell(&q));
  lpz_quiet_sent(&q);
  /* the launcher's first game (not seen before): never told */
  wait_until(&q, "11111111111111111111");
  CHECK(!lpz_quiet_tell(&q));
  lpz_quiet_sent(&q);
  /* a new game at once after the close (another pid in the first poll): counted as back */
  lpz_quiet_step(&q, 1); q.left = 1; int b0 = q.back;
  CHECK(wait_until(&q, "1") == -1 && q.back == b0 + 1);
  /* boot3 failed to launch: no game seen since, so at once again */
  lpz_quiet_sent(&q);
  CHECK(wait_until(&q, "0") == 0);
}

static char g_dir[64];
static void put(const char *name, const char *text, size_t len) {
  char p[128]; snprintf(p, sizeof p, "%s/%s", g_dir, name);
  FILE *o = fopen(p, "wb"); if (!o) { perror(p); exit(2); }
  fwrite(text, 1, len, o); fclose(o);
}
static int keep(void) {
  char p[128], q[128]; snprintf(p, sizeof p, "%s/mihawk.txt", g_dir); snprintf(q, sizeof q, "%s/mihawk_prev.txt", g_dir);
  return lpz_log_keep(p, q, LPZ_INJECTOR_END);
}
static int exists(const char *name) { char p[128]; snprintf(p, sizeof p, "%s/%s", g_dir, name); return !access(p, F_OK); }
static void test_logkeep(void) {
  snprintf(g_dir, sizeof g_dir, "/tmp/test-close-XXXXXX");
  if (!mkdtemp(g_dir)) { perror("mkdtemp"); exit(2); }
  CHECK(keep() == -1 && !exists("mihawk_prev.txt"));                          /* the first session: no log */
  static const char normal[] = "previous session: no log\nlpz framegen mihawk mode=2\n...\ngame closed after 300 s, generated=9000\n" LPZ_INJECTOR_END " (rc=0)\n";
  put("mihawk.txt", normal, sizeof normal - 1);
  CHECK(keep() == 1 && exists("mihawk_prev.txt") && !exists("mihawk.txt"));
  static const char midway[] = "previous session: ended normally\nt=299 depth: chosen ...\nt=300 GPU our list: mean 5.9 ms\n";
  put("mihawk.txt", midway, sizeof midway - 1);                                /* a panic: the log just stops */
  CHECK(keep() == 0);
  char p[128]; snprintf(p, sizeof p, "%s/mihawk_prev.txt", g_dir);           /* the older prev was replaced */
  FILE *o = fopen(p, "rb"); char got[256] = {0}; size_t n = o ? fread(got, 1, sizeof got - 1, o) : 0; if (o) fclose(o);
  CHECK(n == sizeof midway - 1 && !memcmp(got, midway, n));
  /* the end line further back than the last kilobyte does not count (a later session appended to the same file) */
  static char big[4096]; size_t at = 0;
  at += (size_t)snprintf(big, sizeof big, "%s (rc=0)\n", LPZ_INJECTOR_END);
  while (at < 2500) big[at++] = 'x';
  big[at++] = '\n';
  put("mihawk.txt", big, at);
  CHECK(keep() == 0);
  /* a NUL in the tail (a torn write) does not hide the end line behind it */
  static const char nul[] = "abc\0def\n" LPZ_INJECTOR_END " (rc=1)\n";
  put("mihawk.txt", nul, sizeof nul - 1);
  CHECK(keep() == 1);
  put("mihawk.txt", "", 0);                                                    /* an empty log: ended midway */
  CHECK(keep() == 0);
  /* the launcher's and boot3's use: no end line asked for, only kept */
  put("mihawk.txt", normal, sizeof normal - 1);
  snprintf(p, sizeof p, "%s/mihawk.txt", g_dir); char q[128]; snprintf(q, sizeof q, "%s/auto_prev.txt", g_dir);
  CHECK(lpz_log_keep(p, q, NULL) == 0 && exists("auto_prev.txt") && !exists("mihawk.txt"));
  const char *left[] = {"mihawk_prev.txt", "auto_prev.txt"};
  for (int i = 0; i < 2; i++) { snprintf(p, sizeof p, "%s/%s", g_dir, left[i]); remove(p); }
  rmdir(g_dir);
}

int main(void) {
  test_state();
  test_guard();
  test_quiet();
  test_logkeep();
  printf("test-close (%s): %d checks, %d failed\n", LPZ_GUARD_PAUSE ? "injector: stopped game not touched" : "boot3: stopped game touched", checks, failed);
  return failed != 0;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Is the game closing, or stopped? Asked before LPZ touches its memory. Taken from LPZ-Framegen by Lilpez
 * (https://github.com/Lilpez/LPZ-Framegen): c65686d, "stop touching game memory when the game is closing (kernel panic
 * on close)", the injector's check, and 6ce95b6, "pause while the game is suspended (rest mode) and guard
 * launcher/boot3". Upstream has one copy of it in each payload; here the three share this header, with the text in
 * English.
 *
 * The answer comes from sysctl(KERN_PROC_PID): the start of struct kinfo_proc is the same on every firmware, so no
 * kernel offsets are needed. Leaving: P_WEXIT set, a zombie, or no such process any more (ESRCH). Stopped: SSTOP, or
 * one of the P_STOPPED flags (rest mode suspends the game). Any other sysctl error blocks nothing.
 *
 * The includer provides pid_t, intptr_t, sysctl(), struct kinfo_proc and the CTL_ and KERN_ names (<sys/types.h>,
 * <sys/sysctl.h>, <sys/user.h>, <ps5/kernel.h>); tools/lpz/test-close.c provides stand-ins.
 *
 * With LPZ_GUARD_COPIES, kernel_proc_copyin, kernel_proc_copyout and kernel_proc_getlong are replaced from here on by
 * versions that refuse (-1, or 0 for getlong) while the game is leaving. A pid once seen leaving is never touched again
 * (g_gone_pid), so the guard costs one sysctl per copy until then and none after. LPZ_GUARD_PAUSE=1, in the injector
 * only, refuses them while the game is stopped too (g_game_paused). Not in boot3, which stops the game itself (SIGSTOP)
 * to patch it, and not in the launcher, which reads the third buffer's state while boot3 holds the game stopped.
 */
#ifndef LPZ_GAMEGUARD_H
#define LPZ_GAMEGUARD_H
#include <errno.h>
#ifndef P_WEXIT
#define P_WEXIT 0x02000   /* sys/proc.h: exiting */
#endif
#ifndef SZOMB
#define SZOMB 5           /* sys/proc.h: zombie */
#endif
#ifndef SSTOP
#define SSTOP 4           /* sys/proc.h: stopped or suspended */
#endif
#ifndef P_STOPPED
#define P_STOPPED (0x20000 | 0x40000 | 0x80000)   /* sys/proc.h: P_STOPPED_SIG | P_STOPPED_TRACE | P_STOPPED_SINGLE */
#endif
enum { LPZ_GAME_RUNS = 0, LPZ_GAME_STOPPED = 1, LPZ_GAME_LEAVING = 2 };
static int g_game_stat;    /* what the last answer said (ki_stat, ki_flag), for the log */
static long g_game_flag;
static inline int lpz_game_state(pid_t pid) {
  if (pid <= 0) return LPZ_GAME_RUNS;
  static union { struct kinfo_proc ki; char raw[4096]; } u;
  size_t sz = sizeof u;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, pid};
  if (sysctl(mib, 4, &u, &sz, NULL, 0)) return errno == ESRCH ? LPZ_GAME_LEAVING : LPZ_GAME_RUNS;   /* gone: leaving */
  if (sz < __builtin_offsetof(struct kinfo_proc, ki_stat) + 1) return LPZ_GAME_RUNS;
  g_game_stat = u.ki.ki_stat; g_game_flag = u.ki.ki_flag;
  if ((u.ki.ki_flag & P_WEXIT) || u.ki.ki_stat == SZOMB) return LPZ_GAME_LEAVING;
  if (u.ki.ki_stat == SSTOP || (u.ki.ki_flag & P_STOPPED)) return LPZ_GAME_STOPPED;
  return LPZ_GAME_RUNS;
}
/* the launcher's and boot3's question: closing or closed (asked anew every time: the launcher outlives a game's pid) */
static inline int lpz_game_leaving(pid_t pid) { return lpz_game_state(pid) == LPZ_GAME_LEAVING; }

#ifdef LPZ_GUARD_COPIES
#ifndef LPZ_GUARD_PAUSE
#define LPZ_GUARD_PAUSE 0
#endif
static pid_t g_gone_pid;          /* seen leaving: never touched again */
static int g_game_paused;         /* the last check found the game stopped (LPZ_GUARD_PAUSE only) */
static unsigned g_guard_refused;  /* copies refused so far: a long piece of work compares it before and after */
/* 1: do not touch the game now (it is leaving, or stopped with LPZ_GUARD_PAUSE). Asks the kernel. */
static inline int lpz_game_blocked(pid_t pid) {
  if (pid > 0 && pid == g_gone_pid) return 1;
  int st = lpz_game_state(pid);
  if (st == LPZ_GAME_LEAVING) { g_gone_pid = pid; return 1; }
  g_game_paused = LPZ_GUARD_PAUSE && st == LPZ_GAME_STOPPED;
  return g_game_paused;
}
/* what the last check found, without asking again: every copy asks, so inside a loop of copies it is current */
static inline int lpz_game_held(pid_t pid) { return (pid > 0 && pid == g_gone_pid) || g_game_paused; }
static inline int lpz_copyin(pid_t pid, const void *buf, intptr_t addr, size_t len) {
  if (lpz_game_blocked(pid)) { g_guard_refused++; return -1; }
  return kernel_proc_copyin(pid, buf, addr, len);
}
static inline int lpz_copyout(pid_t pid, intptr_t addr, void *buf, size_t len) {
  if (lpz_game_blocked(pid)) { g_guard_refused++; return -1; }
  return kernel_proc_copyout(pid, addr, buf, len);
}
static inline uint64_t lpz_getlong(pid_t pid, intptr_t addr) {
  if (lpz_game_blocked(pid)) { g_guard_refused++; return 0; }
  return kernel_proc_getlong(pid, addr);
}
#define kernel_proc_copyin lpz_copyin
#define kernel_proc_copyout lpz_copyout
#define kernel_proc_getlong lpz_getlong
#endif
#endif

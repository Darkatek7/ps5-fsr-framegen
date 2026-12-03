/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR build only (LPZ_FSR): before the launcher sends boot3 again after a close, the old game process must be gone from
 * the kernel, not only from the launcher's game list. find_game() asks sceKernelGetAppInfo, which an exiting process can
 * fail while the kernel still tears it down; the quiet wait of quiet.h then counts seconds the teardown is still running.
 * The console went down at a payload's start soon after a close four times (CLAUDE.md, "Still open"); the fourth time
 * the launcher had waited its 10 s and logged the old game as "exiting or gone", boot3's own first log line never came.
 * Whether a payload started inside the teardown is the cause is not known; this takes that case away and logs which
 * state the old game was in.
 *
 * The launcher (auto/main.c) polls once a second until KERN_PROC_PID says ESRCH for the old pid, then waits
 * LPZ_GONE_MARGIN_S more; it gives up after LPZ_GONE_MAX_S and says so (boot3 is then sent all the same, as before). A game
 * started again meanwhile sends it back to the quiet wait, which never sends boot3 while a game runs.
 */
#ifndef LPZ_GONE_H
#define LPZ_GONE_H
#include <errno.h>
#define LPZ_GONE_MAX_S 120
#define LPZ_GONE_MARGIN_S 5
/* 0: no such process (reaped), 1: still in the kernel (exiting, a zombie, or anything else), -1: the question failed */
static int lpz_pid_present(pid_t pid) {
  static union { struct kinfo_proc ki; char raw[4096]; } u;
  size_t sz = sizeof u;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, pid};
  if (sysctl(mib, 4, &u, &sz, NULL, 0)) return errno == ESRCH ? 0 : -1;
  return sz ? 1 : 0;
}
#endif

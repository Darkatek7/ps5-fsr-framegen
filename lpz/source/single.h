/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR build, FSR_LPZ13=1: one LPZ at a time. Taken from LPZ-Framegen by Lilpez (https://github.com/Lilpez/LPZ-Framegen),
 * 73edd51, "one LPZ at a time (launcher heartbeat; a duplicate injector exits first)", whose idea and design are thegl0w's
 * (thegl0w/LPZ-Framegen b2b120a, GPL-3.0); adapted. Two launchers on one console (the payload sent twice, autoload and a
 * manual send) send two boot3 and two injectors to one game: they fight, and the second injector writes over the first
 * one's log, rewrites the config and takes its crash marker (modo_em_teste) for a crash.
 *
 * The launcher (auto/main.c) writes a stamp, LPZ_AUTO_STAMP (its pid, the console's boot time, a monotonic second), at its
 * start and again at least every LPZ_BEAT_S seconds of every wait: the quiet wait of quiet.h, the wait of gone.h (up to
 * 120 s), the wait for the game and its whole session. A launcher that starts and finds a stamp of this boot, younger than
 * LPZ_STAMP_FRESH_S, whose pid is a live process with its own name, exits before it opens its log: a toast and a line in
 * LPZ_DUP_LOG, nothing else. Upstream trusts a 15 s stamp alone; here its pid must be alive too, so a launcher sent right
 * after the resident one was killed (the owner's way: kill it, wait, send) starts. After its first stamp a launcher waits a
 * second and reads the stamp again: of two started together, the one whose stamp was overwritten leaves.
 *
 * The injector (mihawk/main.c) exits before it opens its log, reads the config or touches a marker when the game's hook is
 * LPZ's call already, or when LPZ_INJ_STAMP names a live injector of this boot for this game (no age there: the injector's
 * loop can stand for seconds, and its life ends with the game's). Its stamp is created with O_EXCL, so of two injectors
 * started together one finds the other's. It removes the stamp when it ends its own way; a killed one's stays, and its dead
 * pid lets the next one start. A question the kernel does not answer refuses nothing: two of them is how it was before.
 *
 * The includer provides pid_t, sysctl(), struct kinfo_proc (ki_flag, ki_stat, ki_comm) and the CTL_ and KERN_ names
 * (<sys/types.h>, <sys/sysctl.h>, <sys/user.h>); tools/lpz/test-single.c provides stand-ins.
 */
#ifndef LPZ_SINGLE_H
#define LPZ_SINGLE_H
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/time.h>
#ifndef P_WEXIT
#define P_WEXIT 0x02000   /* sys/proc.h: exiting */
#endif
#ifndef SZOMB
#define SZOMB 5           /* sys/proc.h: zombie */
#endif
#ifndef LPZ_STAMP_DIR
#define LPZ_STAMP_DIR "/data/lpz"
#endif
#define LPZ_AUTO_STAMP LPZ_STAMP_DIR "/auto.pid"
#define LPZ_INJ_STAMP  LPZ_STAMP_DIR "/mihawk.pid"
#define LPZ_DUP_LOG    LPZ_STAMP_DIR "/dup.txt"
#define LPZ_STAMP_FRESH_S 15
#define LPZ_BEAT_S 5

struct lpz_stamp { long pid, boot, mono, game; };
#define LPZ_SINGLE_FN static __attribute__((unused))   /* the launcher's and the injector's halves: each uses one */

static long lpz_boot_sec(void) {   /* the console's boot time: a stamp of an earlier boot is nobody's */
  struct timeval tv; size_t sz = sizeof tv; int mib[2] = {CTL_KERN, KERN_BOOTTIME};
  return sysctl(mib, 2, &tv, &sz, NULL, 0) ? 0 : (long)tv.tv_sec;
}
static long lpz_mono_sec(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (long)t.tv_sec; }
/* 1: pid is a process that is not leaving (comm gets its name); 0: gone, exiting or a zombie; -1: the kernel did not say */
static int lpz_proc(pid_t pid, char *comm, size_t n) {
  static union { struct kinfo_proc ki; char raw[4096]; } u;
  size_t sz = sizeof u;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, pid};
  if (sysctl(mib, 4, &u, &sz, NULL, 0)) return errno == ESRCH ? 0 : -1;
  if (sz < __builtin_offsetof(struct kinfo_proc, ki_comm) + sizeof u.ki.ki_comm) return -1;
  if ((u.ki.ki_flag & P_WEXIT) || u.ki.ki_stat == SZOMB) return 0;
  snprintf(comm, n, "%.*s", (int)sizeof u.ki.ki_comm, u.ki.ki_comm);
  return 1;
}
/* 1: pid is another live process with this one's name (an LPZ payload: they all run under the loader's name); 0 else,
 * also when the kernel did not say */
static int lpz_pid_twin(pid_t pid) {
  char me[64] = "", it[64] = "";
  if (pid <= 0 || pid == getpid()) return 0;
  if (lpz_proc(pid, it, sizeof it) != 1) return 0;
  if (lpz_proc(getpid(), me, sizeof me) != 1) return 1;   /* its own name unknown: alive is enough */
  return !strcmp(me, it);
}
static int lpz_stamp_read(const char *path, struct lpz_stamp *s) {
  memset(s, 0, sizeof *s);
  FILE *f = fopen(path, "r"); if (!f) return 0;
  int n = fscanf(f, "%ld %ld %ld %ld", &s->pid, &s->boot, &s->mono, &s->game);
  fclose(f);
  return n == 4 && s->pid > 0;
}
static int lpz_stamp_line(char *l, size_t n, long game) {
  return snprintf(l, n, "%d %ld %ld %ld\n", (int)getpid(), lpz_boot_sec(), lpz_mono_sec(), game);
}
static void lpz_dup_log(const char *what) {   /* the duplicate's only file: one line, appended */
  FILE *f = fopen(LPZ_DUP_LOG, "a");
  if (f) { fprintf(f, "boot %ld t=%ld s: pid %d: %s\n", lpz_boot_sec(), lpz_mono_sec(), (int)getpid(), what); fclose(f); }
}

/* ---- the launcher */
/* written whole under a name of its own, then renamed over the stamp: a reader never sees half a line */
LPZ_SINGLE_FN int lpz_auto_stamp(void) {
  char tmp[96], l[96]; snprintf(tmp, sizeof tmp, "%s.%d", LPZ_AUTO_STAMP, (int)getpid());
  int n = lpz_stamp_line(l, sizeof l, 0);
  FILE *f = fopen(tmp, "w"); if (!f) return -1;
  int bad = fwrite(l, 1, (size_t)n, f) != (size_t)n;
  if (fclose(f) || bad) { remove(tmp); return -1; }
  if (rename(tmp, LPZ_AUTO_STAMP)) { remove(tmp); return -1; }
  return 0;
}
/* the pid of another live launcher of this boot whose stamp is younger than LPZ_STAMP_FRESH_S; 0 when there is none */
LPZ_SINGLE_FN int lpz_auto_other(struct lpz_stamp *s) {
  if (!lpz_stamp_read(LPZ_AUTO_STAMP, s)) return 0;
  long age = lpz_mono_sec() - s->mono;
  if (s->boot != lpz_boot_sec() || age < 0 || age >= LPZ_STAMP_FRESH_S) return 0;
  return lpz_pid_twin((pid_t)s->pid) ? (int)s->pid : 0;
}
static long g_lpz_beat __attribute__((unused)) = -1000000;
LPZ_SINGLE_FN void lpz_beat(void) {   /* at most every LPZ_BEAT_S seconds: a file of about 30 bytes */
  long now = lpz_mono_sec();
  if (now - g_lpz_beat < LPZ_BEAT_S) return;
  if (!lpz_auto_stamp()) g_lpz_beat = now;
}
LPZ_SINGLE_FN void lpz_beat_sleep(unsigned secs) { for (unsigned i = 0; i < secs; i++) { lpz_beat(); sleep(1); } lpz_beat(); }
/* The launcher's start, before its log: 0 = go on (its stamp is written); else the pid of the launcher already running,
 * after the toast's text is in msg and the line in LPZ_DUP_LOG. */
LPZ_SINGLE_FN int lpz_auto_single(char *msg, size_t n) {
  struct lpz_stamp s; char l[160];
  int other = lpz_auto_other(&s);
  if (!other) {
    lpz_auto_stamp(); g_lpz_beat = lpz_mono_sec();
    sleep(1);                                         /* two launchers started together: the last stamp stays */
    if (lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid != getpid() && lpz_pid_twin((pid_t)s.pid)) other = (int)s.pid;
    if (!other) return 0;
  }
  snprintf(l, sizeof l, "launcher: another LPZ launcher runs (pid %d, its stamp %ld s old): this one exits, nothing touched", other, lpz_mono_sec() - s.mono);
  lpz_dup_log(l);
  snprintf(msg, n, "already running (pid %d) - kill it before sending another build", other);
  return other;
}

/* ---- the injector */
/* 1: LPZ_INJ_STAMP names another live injector of this boot for this game (*s is its stamp); 0: this one's stamp is
 * written (or it could not be: as before, it starts) */
LPZ_SINGLE_FN int lpz_inj_claim(long game, struct lpz_stamp *s) {
  for (int k = 0; k < 3; k++) {
    int fd = open(LPZ_INJ_STAMP, O_WRONLY | O_CREAT | O_EXCL, 0666);
    if (fd >= 0) {
      char l[96]; int n = lpz_stamp_line(l, sizeof l, game);
      if (write(fd, l, (size_t)n) != n) remove(LPZ_INJ_STAMP);   /* half a stamp is nobody's: as before, it starts */
      close(fd);
      return 0;
    }
    if (errno != EEXIST) return 0;
    int ok = lpz_stamp_read(LPZ_INJ_STAMP, s);
    if (!ok) { usleep(200000); ok = lpz_stamp_read(LPZ_INJ_STAMP, s); }   /* another one between its create and its write */
    if (ok && s->boot == lpz_boot_sec() && s->game == game && lpz_pid_twin((pid_t)s->pid)) return 1;
    remove(LPZ_INJ_STAMP);                            /* a killed injector's, another game's or another boot's */
  }
  return 0;
}
LPZ_SINGLE_FN void lpz_inj_release(void) {   /* its own way out: the stamp goes, if it is this one's */
  struct lpz_stamp s;
  if (lpz_stamp_read(LPZ_INJ_STAMP, &s) && s.pid == getpid()) remove(LPZ_INJ_STAMP);
}
#endif

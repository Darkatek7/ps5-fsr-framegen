/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux host test for "one LPZ at a time" (lpz/source/single.h, FSR_LPZ13=1; after LPZ-Framegen 73edd51 and thegl0w's
 * b2b120a), against a fake sysctl (KERN_BOOTTIME, KERN_PROC_PID with a table of processes), a fake monotonic clock and
 * fake sleeps, on real files in a temporary folder (the stamps, dup.txt):
 *   cc -O2 -Wall -Wextra -Werror tools/lpz/test-single.c -o /tmp/test-single && /tmp/test-single
 * What it shows:
 *   the launcher   no stamp, a stamp of a dead launcher (the owner killed the resident one and sends at once), of an exiting
 *                  or zombie one, of a process with another name (the pid used again), of another boot, older than 15 s,
 *                  from the future, garbage, its own pid, or a kernel that does not answer: it starts, and its stamp is
 *                  written. A fresh stamp of a live process with its name: it leaves, with the other's pid in the toast's
 *                  text and one line in dup.txt, and writes nothing else (the folder holds the same files, the stamp
 *                  unchanged). Two started together: the one whose stamp was overwritten during its second leaves. In
 *                  every wait (lpz_beat_sleep, 1 to 125 s, the gone.h wait among them) the stamp is never older than
 *                  LPZ_BEAT_S, so a second launcher sees it fresh all the time; and a beat is a write at most every 5 s.
 *   the injector   no stamp: claimed with its pid and the game's; a live injector's for this game and this boot: it
 *                  leaves; a dead one's, another game's, another boot's, a process of another name, garbage: taken
 *                  over; the release removes its own stamp only.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <dirent.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

static int failed, checks;
#define CHECK(c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "%s:%d: FAILED: %s\n", __FILE__, __LINE__, #c); } } while (0)

/* ---- stand-ins for <sys/sysctl.h> and <sys/user.h> */
struct kinfo_proc { int ki_structsize; int ki_layout; char pad0[56]; long ki_flag; char pad1[300]; char ki_stat; char pad2[64]; char ki_comm[20]; char pad3[32]; };
#define CTL_KERN 1
#define KERN_PROC 14
#define KERN_PROC_PID 1
#define KERN_BOOTTIME 21
#define P_WEXIT 0x02000
#define SZOMB 5
struct fproc { pid_t pid; long flag; char stat; const char *comm; int err; };
static struct fproc g_p[8]; static int g_np; static long g_boot = 1700000000; static int g_boot_err;
static void procs_reset(void) { g_np = 0; memset(g_p, 0, sizeof g_p); }
static void proc(pid_t pid, const char *comm, long flag, char stat, int err) { g_p[g_np++] = (struct fproc){pid, flag, stat, comm, err}; }
static int fake_sysctl(const int *mib, unsigned n, void *old, size_t *oldlen, const void *nw, size_t nl) {
  if (nw || nl) { errno = EINVAL; return -1; }
  if (n == 2 && mib[0] == CTL_KERN && mib[1] == KERN_BOOTTIME) {
    if (g_boot_err) { errno = EPERM; return -1; }
    struct timeval tv = {g_boot, 0}; if (*oldlen < sizeof tv) { errno = ENOMEM; return -1; }
    memcpy(old, &tv, sizeof tv); *oldlen = sizeof tv; return 0;
  }
  if (n != 4 || mib[0] != CTL_KERN || mib[1] != KERN_PROC || mib[2] != KERN_PROC_PID) { errno = EINVAL; return -1; }
  for (int i = 0; i < g_np; i++) if (g_p[i].pid == mib[3]) {
    if (g_p[i].err) { errno = g_p[i].err; return -1; }
    struct kinfo_proc k; memset(&k, 0, sizeof k); k.ki_structsize = sizeof k; k.ki_flag = g_p[i].flag; k.ki_stat = g_p[i].stat;
    snprintf(k.ki_comm, sizeof k.ki_comm, "%s", g_p[i].comm);
    if (*oldlen < sizeof k) { errno = ENOMEM; return -1; }
    memcpy(old, &k, sizeof k); *oldlen = sizeof k; return 0;
  }
  errno = ESRCH; return -1;
}
/* ---- the clock and the sleeps: time only moves when someone sleeps */
static long g_now = 5000;   /* monotonic seconds */
static int fake_clock_gettime(clockid_t c, struct timespec *t) { (void)c; t->tv_sec = g_now; t->tv_nsec = 0; return 0; }
static void (*g_on_sleep)(void);
static unsigned g_slept;
static unsigned fake_sleep(unsigned s) { g_now += s; g_slept += s; if (g_on_sleep) g_on_sleep(); return 0; }
static int fake_usleep(useconds_t u) { (void)u; return 0; }
#define sysctl fake_sysctl
#define clock_gettime fake_clock_gettime
#define sleep fake_sleep
#define usleep fake_usleep
#define LPZ_STAMP_DIR "."
#include "../../lpz/source/single.h"
#undef sleep

#define COMM "payload.elf"
static pid_t me(void) { return getpid(); }
static void put(const char *path, const char *text) { FILE *f = fopen(path, "w"); if (f) { fputs(text, f); fclose(f); } }
static void stamp(const char *path, long pid, long boot, long mono, long game) { char l[128]; snprintf(l, sizeof l, "%ld %ld %ld %ld\n", pid, boot, mono, game); put(path, l); }
static int lines(const char *path) { FILE *f = fopen(path, "r"); if (!f) return 0; int n = 0, c; while ((c = fgetc(f)) != EOF) n += c == '\n'; fclose(f); return n; }
static int files(void) { DIR *d = opendir("."); int n = 0; struct dirent *e; while ((e = readdir(d))) if (e->d_name[0] != '.') n++; closedir(d); return n; }
static void clean(void) { remove(LPZ_AUTO_STAMP); remove(LPZ_INJ_STAMP); remove(LPZ_DUP_LOG); }
static void world(void) { procs_reset(); proc(me(), COMM, 0, 2, 0); g_boot_err = 0; g_on_sleep = NULL; g_lpz_beat = -1000000; }

static int start(char *msg) { msg[0] = 0; return lpz_auto_single(msg, 120); }
static void test_launcher(void) {
  char msg[120]; struct lpz_stamp s;
  const pid_t other = 4242;
  /* nothing there: starts, its stamp written */
  clean(); world();
  CHECK(start(msg) == 0 && !msg[0] && lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == me() && s.boot == g_boot && s.mono == g_now - 1 && files() == 1);
  /* a live launcher's fresh stamp: this one leaves, the other's pid said, one dup line, nothing else written */
  clean(); world(); proc(other, COMM, 0, 2, 0); stamp(LPZ_AUTO_STAMP, other, g_boot, g_now - 3, 0);
  CHECK(start(msg) == other && strstr(msg, "already running (pid 4242)") && lines(LPZ_DUP_LOG) == 1 && files() == 2);
  CHECK(lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == other && s.mono == g_now - 3);
  CHECK(start(msg) == other && lines(LPZ_DUP_LOG) == 2 && files() == 2);
  { FILE *f = fopen(LPZ_DUP_LOG, "r"); char l[256] = ""; if (f) { if (!fgets(l, sizeof l, f)) l[0] = 0; fclose(f); }
    CHECK(strstr(l, "launcher: another LPZ launcher runs (pid 4242, its stamp 3 s old): this one exits, nothing touched")); }
  /* at 14 s still fresh, at 15 s not */
  clean(); world(); proc(other, COMM, 0, 2, 0); stamp(LPZ_AUTO_STAMP, other, g_boot, g_now - 14, 0);
  CHECK(start(msg) == other);
  clean(); world(); proc(other, COMM, 0, 2, 0); stamp(LPZ_AUTO_STAMP, other, g_boot, g_now - 15, 0);
  CHECK(start(msg) == 0 && lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == me() && !lines(LPZ_DUP_LOG));
  /* a fresh stamp whose launcher is gone: the owner killed the resident one and sends right away */
  clean(); world(); stamp(LPZ_AUTO_STAMP, other, g_boot, g_now - 1, 0);
  CHECK(start(msg) == 0 && lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == me() && !lines(LPZ_DUP_LOG));
  /* exiting, a zombie, another name (the pid used again), the kernel not answering, another boot, the future, garbage, ours */
  const struct { long flag; char stat; const char *comm; int err; long boot, age; const char *text; } go[] = {
    {P_WEXIT, 2, COMM, 0, 0, 1, NULL}, {0, SZOMB, COMM, 0, 0, 1, NULL}, {0, 2, "eboot.bin", 0, 0, 1, NULL},
    {0, 2, COMM, EPERM, 0, 1, NULL}, {0, 2, COMM, 0, 1, 1, NULL}, {0, 2, COMM, 0, 0, -3, NULL},
    {0, 2, COMM, 0, 0, 1, "garbage\n"}, {0, 2, COMM, 0, 0, 1, ""}, {0, 2, COMM, 0, 0, 1, "4242 1700000000\n"}};
  for (unsigned i = 0; i < sizeof go / sizeof go[0]; i++) {
    clean(); world(); proc(other, go[i].comm, go[i].flag, go[i].stat, go[i].err);
    if (go[i].text) put(LPZ_AUTO_STAMP, go[i].text); else stamp(LPZ_AUTO_STAMP, other, g_boot + go[i].boot, g_now - go[i].age, 0);
    int r = start(msg);
    CHECK(r == 0 && lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == me() && !lines(LPZ_DUP_LOG));
    if (r) fprintf(stderr, "  case %u\n", i);
  }
  clean(); world(); stamp(LPZ_AUTO_STAMP, me(), g_boot, g_now - 1, 0);
  CHECK(start(msg) == 0);
  /* its own name unknown to the kernel: alive is enough */
  clean(); world(); procs_reset(); proc(me(), COMM, 0, 2, EPERM); proc(other, COMM, 0, 2, 0); stamp(LPZ_AUTO_STAMP, other, g_boot, g_now - 2, 0);
  CHECK(start(msg) == other);
  /* the boot time not known: 0 on both sides, the rest decides */
  clean(); world(); g_boot_err = 1; proc(other, COMM, 0, 2, 0); stamp(LPZ_AUTO_STAMP, other, 0, g_now - 2, 0);
  CHECK(start(msg) == other);
}
/* two launchers started together: the other writes its stamp while this one waits its second */
static pid_t g_racer; static int g_race_alive;
static void race(void) { if (g_racer) { stamp(LPZ_AUTO_STAMP, g_racer, g_boot, g_now, 0); g_racer = 0; } }
static void test_race(void) {
  char msg[120]; struct lpz_stamp s;
  clean(); world(); g_racer = 777; proc(777, COMM, 0, 2, 0); g_on_sleep = race;
  CHECK(start(msg) == 777 && strstr(msg, "pid 777") && lines(LPZ_DUP_LOG) == 1 && lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == 777);
  /* the other one died right after its stamp: this one goes on, but the stamp is the dead one's until its first beat */
  clean(); world(); g_racer = 778; g_on_sleep = race;
  CHECK(start(msg) == 0 && !lines(LPZ_DUP_LOG));
  g_on_sleep = NULL; lpz_beat_sleep(LPZ_BEAT_S);
  CHECK(lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == me());
  (void)g_race_alive;
}
/* every wait beats: a second launcher sees the stamp fresh at every second of it */
static long g_worst = -1; static int g_writes; static long g_last_mono = -1;
static void watch(void) {
  struct lpz_stamp s;
  if (!lpz_stamp_read(LPZ_AUTO_STAMP, &s)) { g_worst = 1000; return; }
  if (s.mono != g_last_mono) { g_writes++; g_last_mono = s.mono; }
  if (g_now - s.mono > g_worst) g_worst = g_now - s.mono;
}
static void test_beat(void) {
  char msg[120];
  clean(); world(); CHECK(start(msg) == 0);
  const unsigned waits[] = {1, 2, 5, 8, 10, 13, 120, 125};
  for (unsigned i = 0; i < sizeof waits / sizeof waits[0]; i++) {
    g_worst = -1; g_writes = 0; g_last_mono = -1; g_slept = 0; g_on_sleep = watch;
    long t0 = g_now; lpz_beat_sleep(waits[i]);
    CHECK(g_slept == waits[i] && g_now - t0 == (long)waits[i]);
    CHECK(g_worst >= 0 && g_worst <= LPZ_BEAT_S);
    CHECK(g_writes <= (int)waits[i] / LPZ_BEAT_S + 2);                /* at most one write in LPZ_BEAT_S seconds */
    if (g_worst > LPZ_BEAT_S) fprintf(stderr, "  wait %u: the stamp %ld s old\n", waits[i], g_worst);
  }
  /* many 1-second waits in a row (the quiet wait's loop) */
  g_worst = -1; g_writes = 0; g_on_sleep = watch;
  for (int i = 0; i < 300; i++) lpz_beat_sleep(1);
  CHECK(g_worst <= LPZ_BEAT_S && g_writes <= 300 / LPZ_BEAT_S + 2);
  /* a launcher started now, another pid, sees this one */
  struct lpz_stamp s; CHECK(lpz_stamp_read(LPZ_AUTO_STAMP, &s) && s.pid == me() && g_now - s.mono < LPZ_STAMP_FRESH_S);
  /* no tmp file left over */
  CHECK(files() == 1);
  g_on_sleep = NULL;
}
static void test_injector(void) {
  struct lpz_stamp s; const pid_t other = 5151; const long game = 321;
  clean(); world();
  CHECK(lpz_inj_claim(game, &s) == 0 && lpz_stamp_read(LPZ_INJ_STAMP, &s) && s.pid == me() && s.game == game && s.boot == g_boot);
  /* a second claim by the same process takes its own stamp as a dead one's: never the case in main.c (one claim) */
  clean(); world(); proc(other, COMM, 0, 2, 0); stamp(LPZ_INJ_STAMP, other, g_boot, g_now - 400, game);
  CHECK(lpz_inj_claim(game, &s) == 1 && s.pid == other);                      /* no age for the injector */
  CHECK(lpz_stamp_read(LPZ_INJ_STAMP, &s) && s.pid == other && files() == 1);  /* left as it was */
  const struct { long pid; const char *comm; long flag; char stat; long boot, game; const char *text; } take[] = {
    {5151, NULL, 0, 2, 0, 321, NULL},            /* the injector is gone (killed) */
    {5151, COMM, P_WEXIT, 2, 0, 321, NULL},      /* exiting */
    {5151, COMM, 0, SZOMB, 0, 321, NULL},        /* a zombie */
    {5151, "eboot.bin", 0, 2, 0, 321, NULL},     /* the pid now another process's */
    {5151, COMM, 0, 2, 0, 999, NULL},            /* another game's (the game closed and started again) */
    {5151, COMM, 0, 2, 7, 321, NULL},            /* another boot's */
    {5151, COMM, 0, 2, 0, 321, "x"},             /* garbage */
    {5151, COMM, 0, 2, 0, 321, ""}};             /* empty: one that died between its create and its write */
  for (unsigned i = 0; i < sizeof take / sizeof take[0]; i++) {
    clean(); world(); if (take[i].comm) proc((pid_t)take[i].pid, take[i].comm, take[i].flag, take[i].stat, 0);
    if (take[i].text) put(LPZ_INJ_STAMP, take[i].text); else stamp(LPZ_INJ_STAMP, take[i].pid, g_boot + take[i].boot, g_now, take[i].game);
    int r = lpz_inj_claim(game, &s);
    CHECK(r == 0 && lpz_stamp_read(LPZ_INJ_STAMP, &s) && s.pid == me() && s.game == game);
    if (r) fprintf(stderr, "  case %u\n", i);
  }
  /* the release: its own stamp goes, another's stays */
  clean(); world(); CHECK(lpz_inj_claim(game, &s) == 0); lpz_inj_release(); CHECK(access(LPZ_INJ_STAMP, F_OK) != 0);
  stamp(LPZ_INJ_STAMP, other, g_boot, g_now, game); lpz_inj_release(); CHECK(lpz_stamp_read(LPZ_INJ_STAMP, &s) && s.pid == other);
  lpz_inj_release(); clean(); lpz_inj_release();   /* nothing there: nothing happens */
  CHECK(files() == 0);
}

int main(void) {
  char dir[] = "/tmp/lpz-test-single-XXXXXX";
  if (!mkdtemp(dir) || chdir(dir)) { perror("temporary folder"); return 2; }
  test_launcher();
  test_race();
  test_beat();
  test_injector();
  clean(); if (chdir("/") == 0) rmdir(dir);
  printf("single (one LPZ at a time): %d checks, %d failed\n", checks, failed);
  return failed != 0;
}

/* Menoli auto - resident conductor of the GTA VI frame gen.
 * Keeps running: launches boot3 (waits for the game to start and applies heap + third buffer at start-up) and,
 * once the third buffer is registered, launches MihawkGen (on until the game closes).
 * One elf only: boot3 and MihawkGen are embedded here (.incbin) and sent from memory to the local loader
 * (127.0.0.1:9021). Nothing has to stay in /data/lpz/bin. */
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <ps5/kernel.h>
#include "../name.h"
#include "../gameguard.h"   /* is the game closing? (LPZ-Framegen 6ce95b6) */
#include "../logkeep.h"     /* the previous session's log (LPZ-Framegen 3336d4c) */
#include "quiet.h"          /* the wait before boot3 is sent again (LPZ-Framegen d79bc97) */
#ifdef LPZ_FSR
#include "gone.h"           /* and the old game gone from the kernel too (FSR build) */
#endif
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
#include "../single.h"      /* one LPZ at a time: the launcher's stamp, beaten in every wait (LPZ-Framegen 73edd51) */
#define LPZ_SLEEP(n) lpz_beat_sleep(n)
#else
#define LPZ_SLEEP(n) sleep(n)
#endif
typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
int sceNotificationSend(int userId, bool isLogged, const char *payload);
static void notify(const char *msg) {
  char buf[512];
  snprintf(buf, sizeof buf, "{\"rawData\":{\"viewTemplateType\":\"InteractiveToastTemplateB\",\"channelType\":\"Downloads\",\"useCaseId\":\"IDC\",\"toastOverwriteType\":\"No\",\"isImmediate\":true,\"priority\":100,\"viewData\":{\"message\":{\"body\":\"%s\"}},\"platformViews\":{}},\"createdDateTime\":\"2026-01-01T00:00:00.000Z\",\"expirationDuration\":0,\"queueType\":\"NotificationQueue\",\"viewTemplateType\":\"InteractiveToastTemplateB\",\"localNotificationId\":\"lpzfg\"}", msg);
  sceNotificationSend(0xFE, true, buf);
}
static pid_t find_game(void) {
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t found = -1;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) return -1;
  void *buf = malloc(sz); if (!buf || sysctl(mib, 4, buf, &sz, NULL, 0)) return -1;
  for (char *p = buf; p < (char *)buf + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; p += ki->ki_structsize;
    app_info_t ai; memset(&ai, 0, sizeof ai);
    if (!sceKernelGetAppInfo(ki->ki_pid, &ai) && !strcmp(ki->ki_comm, "eboot.bin") && strstr(ai.title_id, "38500")) { found = ki->ki_pid; break; } }
  free(buf); return found;
}
static intptr_t sym(pid_t pid, const char *lib, const char *name) {
  uint32_t h = 0; if (kernel_dynlib_handle(pid, lib, &h)) return 0; return kernel_dynlib_dlsym(pid, h, name);
}
#define BASE 0x400000
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
static FILE *g_log;
/* every line on the disk at once (fsync): a line or two a game session, and the last ones before a kernel panic are the
 * ones worth having */
static void logf2(const char *msg) { if (g_log) { fprintf(g_log, "%s\n", msg); fflush(g_log); fsync(fileno(g_log)); } }
static long now_s(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (long)t.tv_sec; }   /* for the log */
/* the two embedded payloads (paths passed by the build: -DBOOT3_ELF / -DMIHAWK_ELF) */
#define STR2(x) #x
#define STR(x) STR2(x)
#define EMBED(name, file) __asm__(".section .rodata\n.balign 16\n.global " #name "\n" #name ":\n.incbin \"" file "\"\n" \
  ".global " #name "_end\n" #name "_end:\n.previous\n"); extern const unsigned char name[], name##_end[];
EMBED(elf_boot3, STR(BOOT3_ELF))
EMBED(elf_mihawk, STR(MIHAWK_ELF))
/* sends an ELF (from memory) to the local loader (elfldr) */
static int launch(const unsigned char *p, const unsigned char *end) {
  int s = socket(AF_INET, SOCK_STREAM, 0); if (s < 0) return -2;
  struct sockaddr_in a; memset(&a, 0, sizeof a); a.sin_family = AF_INET; a.sin_port = htons(9021); a.sin_addr.s_addr = htonl(0x7f000001);
  if (connect(s, (struct sockaddr *)&a, sizeof a)) { close(s); return -3; }
  int rc = 0;
  while (p < end) { size_t n = end - p > 65536 ? 65536 : (size_t)(end - p); ssize_t w = write(s, p, n); if (w <= 0) { rc = -4; break; } p += w; }
  close(s); return rc;
}
/* state of the third-buffer routine (boot3): 2 = ready, 3 = game in HDR with "hdr=0" in the config (nothing added) */
static uint32_t third_buffer_state(pid_t pid) {
  if (lpz_game_leaving(pid)) return 0;   /* closing: its memory is not read (LPZ-Framegen 6ce95b6) */
  uint32_t st = 0; kernel_proc_copyout(pid, BASE + 0xE7C6F80, &st, 4); return st;
}
/* is the unlocker (gtavi-unlockfps: FPS 30, resolution, shadows, volumetrics, motion blur, fixes) already running? */
static int unlocker_running(void) {
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; int found = 0;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) return 0;
  void *buf = malloc(sz); if (!buf || sysctl(mib, 4, buf, &sz, NULL, 0)) { free(buf); return 0; }
  for (char *p = buf; p < (char *)buf + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; p += ki->ki_structsize;
    if (strstr(ki->ki_comm, "gtavi_fps") || strstr(ki->ki_comm, "unlockfps")) { found = 1; break; } }
  free(buf); return found;
}
int main(void) {
  mkdir("/data/lpz", 0777);
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
  { char m[120], t[200];   /* a second launcher leaves before its log: the first one's auto.txt and auto_prev.txt stay */
    if (lpz_auto_single(m, sizeof m)) { snprintf(t, sizeof t, FG_NAME ": %s", m); notify(t); sleep(1); _exit(0); } }   /* boot3's ending */
#endif
  lpz_log_keep("/data/lpz/auto.txt", "/data/lpz/auto_prev.txt", NULL);   /* the log of the session before (a panic's) stays */
  g_log = fopen("/data/lpz/auto.txt", "w");
  logf2("lpz framegen auto: resident");
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
  { char b[96]; snprintf(b, sizeof b, "single: boot time %ld, monotonic %ld s, pid %d (the stamp's clocks)", lpz_boot_sec(), lpz_mono_sec(), (int)getpid()); logf2(b); }
#endif
  /* what the frame gen needs from the GTA VI FPS Unlocker now comes with LPZ itself (boot3). If it is running alongside,
   * it may unlock the FPS (its default is fps=60) and fight over the same fixes: warn. */
  if (unlocker_running()) { logf2("warning: GTA VI FPS Unlocker running alongside (not needed)"); notify(FG_NAME ": GTA VI FPS Unlocker is not needed - remove it from autoload"); }
  notify(FG_NAME ": automatic frame generation active");
  struct lpz_quiet qw = {0};
  pid_t last = -1;                                  /* the game of the cycle before */
  static const char *const STATE[] = {"running", "stopped", "exiting or gone"};
  for (int ciclo = 1; ; ciclo++) {
    char line[160];
    /* 1. no game: launch boot3 (it waits for the game forever). Once the game was seen (it closed, or it was open when
     * the launcher started), only after LPZ_QUIET_S seconds in a row without it: right after a close the system is
     * still tearing the game down, and a new payload then could end in a kernel panic (LPZ-Framegen d79bc97). */
    for (int back = qw.back; ; LPZ_SLEEP(1)) {
      int go = lpz_quiet_step(&qw, find_game() > 0);
      if (qw.back != back) {                        /* in the list again after it had left: started again, or a hiccup */
        back = qw.back;
        snprintf(line, sizeof line, "cycle %d: the game is in the process list again within %d s of its close (t=%ld s)", ciclo, LPZ_QUIET_S, now_s()); logf2(line);
      }
      if (lpz_quiet_tell(&qw)) {                    /* it stayed: said now, not inside the teardown */
        snprintf(line, sizeof line, "cycle %d: the game was started again too soon (t=%ld s): it runs without frame generation", ciclo, now_s()); logf2(line);
        notify(FG_NAME ": the game was started again too soon after closing - close it, wait 10 s and start it again for frame generation");
      }
      if (go) break;
    }
    if (qw.seen) {
      const char *was = last > 0 ? STATE[lpz_game_state(last)] : "not known (it was open when the launcher started)";
#ifdef LPZ_FSR
      if (last > 0) was = lpz_pid_present(last) == 0 ? "gone" : lpz_game_leaving(last) ? "exiting" : STATE[lpz_game_state(last)];
#endif
      snprintf(line, sizeof line, "cycle %d: no game for %d s in a row (t=%ld s; the game before, pid %d: %s)", ciclo, qw.quiet, now_s(), last, was); logf2(line);
#ifdef LPZ_FSR
      if (last > 0) {                               /* the old process gone from the kernel too, then 5 s more (gone.h) */
        int after = -1, t = 0, again = 0;
        for (; t < LPZ_GONE_MAX_S; t++, LPZ_SLEEP(1)) {
          if (find_game() > 0) { again = 1; break; }
          if (lpz_pid_present(last) == 0) { after = t; break; }
        }
        for (int m = 0; !again && after >= 0 && m < LPZ_GONE_MARGIN_S; m++, t++) { LPZ_SLEEP(1); if (find_game() > 0) again = 1; }
        if (again) snprintf(line, sizeof line, "cycle %d: a game started while the one before (pid %d) was still leaving the kernel: no boot3 now (t=%ld s)", ciclo, last, now_s());
        else if (after < 0) snprintf(line, sizeof line, "cycle %d: the game before, pid %d, still in the kernel after %d s: boot3 sent all the same (t=%ld s)", ciclo, last, t, now_s());
        else snprintf(line, sizeof line, "cycle %d: the game before, pid %d, gone from the kernel %d s later; %d s waited (t=%ld s)", ciclo, last, after, t, now_s());
        logf2(line);
        if (again) continue;                        /* back to the quiet wait: that game runs without frame generation */
      }
#endif
    }
    int r = launch(elf_boot3, elf_boot3_end);
    snprintf(line, sizeof line, "cycle %d: boot3 launched rc=%d (t=%ld s)", ciclo, r, now_s()); logf2(line);
    lpz_quiet_sent(&qw);
    if (r) { LPZ_SLEEP(10); continue; }
    /* 2. wait for the game to start and the third buffer to be registered */
    pid_t pid = -1;
    for (;;) { pid = find_game(); if (pid > 0) break; LPZ_SLEEP(1); }
    lpz_quiet_step(&qw, 1); last = pid;
    int ok = 0;
    /* safety net: boot3 stops the game (SIGSTOP) to apply the fixes; if boot3 dies halfway, the game
     * would stay stopped forever. For the first 30 s, send SIGCONT every second (no effect if it is already running). */
    int hdr = 0;
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
    int refused = 0;   /* boot3 refused for another patch's memory and said so (boot3/main.c): the record is not LPZ's */
#endif
    for (int t = 0; t < 600 && find_game() == pid && !lpz_game_leaving(pid); t++) {   /* (LPZ-Framegen 6ce95b6) */
      if (t >= 3 && t < 30) kill(pid, SIGCONT);
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
      { FILE *m = fopen("/data/lpz/boot3_refused", "r"); int rp = 0;
        if (m) { if (fscanf(m, "%d", &rp) != 1) rp = 0; fclose(m); }
        if (rp == (int)pid) { remove("/data/lpz/boot3_refused"); refused = 1; break; } }
#endif
      uint32_t st = third_buffer_state(pid);
      if (st == 2) { ok = 1; break; }
      if (st == 3) { hdr = 1; break; }
      LPZ_SLEEP(1);
    }
    { uint32_t st[32]; memset(st, 0, sizeof st);   /* registration record (mkcave3.py); not read from a game that is closing */
      if (!lpz_game_leaving(pid)) kernel_proc_copyout(pid, BASE + 0xE7C6F80, st, sizeof st);
      snprintf(line, sizeof line, "cycle %d: game pid=%d third buffer=%d hdr=%d (format %u, registrations %u, appended %u, index %u, count %u, pixel format %#lx)",
               ciclo, pid, ok, hdr, st[11], st[10], st[30], st[1], st[8], *(unsigned long *)&st[20]); logf2(line);
      snprintf(line, sizeof line, "  attribute: %08x %08x %08x %08x %08x %08x %08x %08x", st[12], st[13], st[14], st[15], st[16], st[17], st[18], st[19]); logf2(line); }
    if (hdr) {
      notify(FG_NAME ": off in HDR (hdr=0 in /data/lpz/config.txt)");
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
    } else if (refused) {                           /* boot3's toast said why; heap.txt has the bytes */
      snprintf(line, sizeof line, "cycle %d: boot3 refused, another patch uses the memory LPZ needs: no frame generation this session", ciclo); logf2(line);
#endif
    } else if (ok) {
      LPZ_SLEEP(8);                                 /* let the start-up settle */
      if (find_game() == pid && !lpz_game_leaving(pid)) {
        r = launch(elf_mihawk, elf_mihawk_end);
        snprintf(line, sizeof line, "cycle %d: frame gen launched rc=%d", ciclo, r); logf2(line);
      }
    } else if (find_game() == pid && !lpz_game_leaving(pid)) {
      notify(FG_NAME ": third buffer missing, frame generation not started");
    } else {                                        /* closed while it started: no toast inside its teardown */
      snprintf(line, sizeof line, "cycle %d: the game closed before its third buffer was registered", ciclo); logf2(line);
    }
    /* 3. wait for the game to close */
    while (find_game() == pid) LPZ_SLEEP(2);
    snprintf(line, sizeof line, "cycle %d: game closed (t=%ld s)", ciclo, now_s()); logf2(line);
    qw.left = 1;                                    /* a game in the list from now on was started again */
  }
  return 0;
}

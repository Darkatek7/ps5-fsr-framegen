/* Menoli boot3 - at start-up: third display buffer (intercepts the registration of the game's buffers,
 * adding one of ours to the same set) + shrinks GTA VI's render heap ("transient") at start-up, to leave
 * free direct memory (for the frame gen). Changes no files: only the process's memory.
 *
 * Flow: run with the game CLOSED -> waits for GTA VI to start (up to 10 min) -> stops the process
 * (SIGSTOP) -> checks the original bytes and that the heap has not been created yet -> replaces
 * 0x2d80 pages (728 MB) by HEAP_PAGES -> resumes it. Log in /data/lpz/boot3.txt
 * Based on the addresses published by ps5-fpsunlocker-gta6 (base_highres). */
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <unistd.h>
#include <time.h>
#include <ps5/kernel.h>
#include "../name.h"
#ifdef FOUR_BUF
#include "cave4.h"   /* Private version: third and fourth buffer (extra frame when the game is late) */
#else
#include "cave.h"
#endif
typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
int sceNotificationSend(int userId, bool isLogged, const char *payload);
static void notify(const char *msg) {
  char buf[512];
  snprintf(buf, sizeof buf, "{\"rawData\":{\"viewTemplateType\":\"InteractiveToastTemplateB\",\"channelType\":\"Downloads\",\"useCaseId\":\"IDC\",\"toastOverwriteType\":\"No\",\"isImmediate\":true,\"priority\":100,\"viewData\":{\"message\":{\"body\":\"%s\"}},\"platformViews\":{}},\"createdDateTime\":\"2026-01-01T00:00:00.000Z\",\"expirationDuration\":0,\"queueType\":\"NotificationQueue\",\"viewTemplateType\":\"InteractiveToastTemplateB\",\"localNotificationId\":\"lpzfg\"}", msg);
  sceNotificationSend(0xFE, true, buf);
}
#define BASE            0x400000UL
#define HEAP_IMM        (BASE + 0x3e0fb70)   /* b8 50350000 (Pro) bb 802d0000 (base) */
#define HEAP_CREATED    (BASE + 0xe3d1f20)   /* qword: heap pages, 0 until it is created */
#define HEAP_PAGES_STOCK 0x2d80u             /* 728 MB in pages of 64 KB */
#ifdef FOUR_BUF
#define POOL_CUT         0xA000000ULL        /* 160 MB: 2 display buffers (64) + MihawkGen (94) */
#else
#define POOL_CUT         0x8000000ULL        /* 128 MB taken from the main pool */
#endif
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
#ifdef FSR_DRS
#include "drs_scale.h"
#endif
#include "resseq.h"   /* tools/fsr: boot3's TAA2U fix and VI-Patch's resolution options as the injector decodes them */
#endif
#ifdef LPZ_FSR   /* FSR test build: its sequence is larger than 96 MiB; tools/fsr/build-test.sh writes the cut it needs */
#include "fsr_pool.h"
#undef POOL_CUT
#define POOL_CUT         FSR_POOL_CUT
#endif
static const uint8_t STOCK[10] = {0xb8, 0x50, 0x35, 0x00, 0x00, 0xbb, 0x80, 0x2d, 0x00, 0x00};

static FILE *g_log;
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
static int g_told;   /* a refusal already said why in a toast of its own (try_patch): no second, generic one at the end */
#endif
static long ms_now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000L + t.tv_nsec / 1000000L; }

static pid_t find_game(void) {
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t found = -1;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) return -1;
  sz += 16 * 1024;
  void *buf = malloc(sz); if (!buf) return -1;
  if (sysctl(mib, 4, buf, &sz, NULL, 0)) { free(buf); return -1; }
  for (char *p = buf; p < (char *)buf + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; if (ki->ki_structsize <= 0) break; p += ki->ki_structsize;
    if (strcmp(ki->ki_comm, "eboot.bin")) continue;
    app_info_t ai; memset(&ai, 0, sizeof ai);
    if (!sceKernelGetAppInfo(ki->ki_pid, &ai) && strstr(ai.title_id, "38500")) { found = ki->ki_pid; break; } }
  free(buf); return found;
}
static int read_hdr_fg(void) {   /* "hdr=0" in the LPZ config: no frame generation (and no third buffer) when the game runs in HDR */
  int v = 1; FILE *c = fopen("/data/lpz/config.txt", "r");
  if (c) { char l[128]; while (fgets(l, sizeof l, c)) if (!strncmp(l, "hdr=", 4)) v = atoi(l + 4); fclose(c); }
  return v != 0;
}
/* every copy from or into the game first asks whether it is closing, and leaves it alone then (LPZ-Framegen 6ce95b6).
 * Not whether it is stopped: boot3 stops it itself to patch it. */
#define LPZ_GUARD_COPIES
#include "../gameguard.h"
#include "../logkeep.h"     /* the previous log stays (boot3_prev.txt) */
static int write_code(pid_t pid, intptr_t addr, const void *buf, size_t len) {
  if (!kernel_proc_copyin(pid, buf, addr, len)) return 0;
  uint8_t probe;   /* process gone (crashed, closing) or address not mapped: never walk its memory map in the kernel */
  if (kernel_proc_copyout(pid, addr, &probe, 1)) return -1;
  intptr_t pg = addr & ~0x3fffL; size_t n = ((addr + len + 0x3fff) & ~0x3fffL) - pg;
  int old = kernel_get_vmem_protection(pid, pg, n);
  if (kernel_mprotect(pid, pg, n, PROT_READ | PROT_WRITE | PROT_EXEC)) return -1;
  int rc = kernel_proc_copyin(pid, buf, addr, len);
  kernel_mprotect(pid, pg, n, old);
  return rc;
}
/* with the process stopped: 1 = applied, 0 = not loaded yet (try again), <0 = give up */
static int try_patch(pid_t pid) {
  uint8_t cur[10]; uint64_t created = 0;
  if (kernel_proc_copyout(pid, HEAP_IMM, cur, sizeof cur)) return 0;      /* eboot not mapped yet */
  if (cur[0] == 0 && cur[5] == 0) return 0;
  if (memcmp(cur, STOCK, 10)) {
    fprintf(g_log, "heap bytes differ: "); for (int i = 0; i < 10; i++) fprintf(g_log, "%02x", cur[i]);
    fprintf(g_log, "\n"); return -1;
  }
  if (kernel_proc_copyout(pid, HEAP_CREATED, &created, 8)) return 0;
  if (created) { fprintf(g_log, "too late: heap already created (%lu pages)\n", created); return -2; }
  /* memory for the frame gen: taken from the game's MAIN POOL (streaming, 6236 MB), as the
   * unlocker does in base_highres; the render heap keeps its original size (higher resolution). */
  static const uint32_t POOL_RVAS[10] = {0xc7a3e1u, 0xc7a627u, 0x148f3b7u, 0x64a230eu, 0x67a2cf2u,
                                         0x8480de4u, 0x84811d7u, 0x85443a4u, 0x8b032ecu, 0x8b03968u};
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
  /* The third buffer's record and routine must be free, and that before the pool is cut, so that a refusal leaves the game
   * as it was (LPZ-Framegen 4087d8a checks the record; here the routine's place and the registration call too, which this
   * function wrote without a look). The record: all zero. The routine's place: all zero, or this routine already. VI-Patch's
   * "Gyro aim" in PS Patch System's XML writes 458 bytes at 0x0936bc00, CAVE_ADDR (VI-Patch src/PPSA38500.xml and
   * src/caves.map at c6f5ac2, 2026-12-05; its payload's Gyro aim lives elsewhere), and its caves.map names other tools that
   * take code from this page. A patch written there after this check cannot be seen from here. */
  { static uint8_t rec[0x80], code[sizeof CAVE_CODE]; uint8_t h0[5]; int used = 0, zero = 1;
    if (kernel_proc_copyout(pid, CAVE_STATE, rec, sizeof rec) || kernel_proc_copyout(pid, CAVE_ADDR, code, sizeof code) ||
        kernel_proc_copyout(pid, CAVE_HOOK, h0, 5)) return 0;                       /* not readable yet: again */
    for (size_t i = 0; i < sizeof rec; i++) used |= rec[i];
    for (size_t i = 0; i < sizeof code; i++) zero &= code[i] == 0;
    if (!memcmp(h0, CAVE_CALL, 5) && !memcmp(code, CAVE_CODE, sizeof code)) {   /* a second boot3 on this game: the first one's toast stands */
      fprintf(g_log, "third buffer: this routine and its call are in the game already (another LPZ boot3 in this game): nothing applied\n");
      g_told = 1; return -5;
    }
    if (used) {
      fprintf(g_log, "third buffer: its record at %#llx is in use by something else (%02x %02x %02x %02x %02x %02x %02x %02x): "
                     "the third buffer and the pool left alone (only the close and weather fixes follow)\n", (unsigned long long)CAVE_STATE, rec[0], rec[1], rec[2], rec[3], rec[4], rec[5], rec[6], rec[7]);
      g_told = 1; notify(FG_NAME ": another game patch uses the memory LPZ needs - frame generation not started");
      return -8;
    }
    if (!zero && memcmp(code, CAVE_CODE, sizeof code)) {
      fprintf(g_log, "third buffer: its routine's place %#llx..%#llx holds other code (%02x %02x %02x %02x %02x %02x %02x %02x; VI-Patch's "
                     "Gyro aim of PS Patch System's XML writes there): the third buffer and the pool left alone (only the close and weather fixes follow)\n",
              (unsigned long long)CAVE_ADDR, (unsigned long long)(CAVE_ADDR + sizeof code), code[0], code[1], code[2], code[3], code[4], code[5], code[6], code[7]);
      g_told = 1; notify(FG_NAME ": another patch uses LPZ's code area (VI-Patch's Gyro aim XML does) - frame generation not started");
      return -9;
    }
    if (memcmp(h0, CAVE_ORIG, 5)) {
      fprintf(g_log, "registration call differs: %02x%02x%02x%02x%02x%s: nothing applied, the game left as it was\n", h0[0], h0[1], h0[2], h0[3], h0[4],
              memcmp(h0, CAVE_CALL, 5) ? "" : " (already this routine's: another boot3 in this game)");
      return -5;
    }
  }
#endif
  const uint64_t POOL_STOCK = 0x185c00000ULL, POOL_NEW = POOL_STOCK - POOL_CUT;
  for (int i = 0; i < 10; i++) {
    uint64_t v = 0; kernel_proc_copyout(pid, BASE + POOL_RVAS[i], &v, 8);
    if (v != POOL_STOCK) { fprintf(g_log, "pool: site %d differs (%#lx)\n", i, v); return -7; }
  }
  int rc = 0;
  for (int i = 0; i < 10 && !rc; i++) {
    rc = write_code(pid, BASE + POOL_RVAS[i], &POOL_NEW, 8);
    uint64_t v = 0; kernel_proc_copyout(pid, BASE + POOL_RVAS[i], &v, 8);
    if (v != POOL_NEW) rc = -1;
  }
  fprintf(g_log, "main pool: %lu -> %lu MB rc=%d (render heap as original, %u MB)\n",
          POOL_STOCK >> 20, POOL_NEW >> 20, rc, HEAP_PAGES_STOCK / 16);
  if (rc != 0) return -3;
  /* third-buffer routine + replacement of the registration call */
  uint8_t h[5];
  if (kernel_proc_copyout(pid, CAVE_HOOK, h, 5)) { fprintf(g_log, "registration call: cannot be read\n"); return -5; }   /* (the game is closing) */
  if (memcmp(h, CAVE_ORIG, 5)) { fprintf(g_log, "registration call differs: %02x%02x%02x%02x%02x\n", h[0], h[1], h[2], h[3], h[4]); return -5; }
  static const uint8_t zero[0x80];
  kernel_proc_copyin(pid, zero, CAVE_STATE, sizeof zero);
  uint32_t opts = read_hdr_fg() ? 0u : 1u;              /* bit 0: add nothing when the game runs in HDR */
  kernel_proc_copyin(pid, &opts, CAVE_STATE + 0x7c, 4);
  fprintf(g_log, "HDR: frame generation %s (config hdr=)\n", opts ? "off" : "on");
  int r1 = write_code(pid, CAVE_ADDR, CAVE_CODE, sizeof CAVE_CODE);
  int r2 = write_code(pid, CAVE_HOOK, CAVE_CALL, 5);
  uint8_t c1[16], c2[5];
  int ok = !kernel_proc_copyout(pid, CAVE_ADDR, c1, 16) && !kernel_proc_copyout(pid, CAVE_HOOK, c2, 5) &&
           !memcmp(c1, CAVE_CODE, 16) && !memcmp(c2, CAVE_CALL, 5);
  fprintf(g_log, "third buffer: routine rc=%d hook rc=%d verified=%d\n", r1, r2, ok);
  return ok ? 1 : -6;
}
/* Game fixes taken from gtavi-unlockfps (PPSA38500 01.002.001), only the fixes:
 *  close_fix   - CE-108255-1 when closing the game: skips the synchronous SAVEDATAA00/SPACECHECK00.dat check
 *  weather_fix - brings back the weather variation
 * Each piece is written only if it holds the original bytes; if it is already fixed (by the unlocker),
 * it stays as it is. A group with unknown or mixed bytes: left alone. */
struct fix_site { uint32_t rva; uint8_t len; uint8_t orig[20], patch[20]; };
static const struct fix_site CLOSE_FIX[] = {
  {0x65742c0u, 7, {0x48,0x8d,0x9d,0x54,0xfe,0xff,0xff}, {0x31,0xdb,0xe9,0x49,0x04,0x00,0x00}},   /* lea rbx,[rbp-0x1ac] -> xor ebx,ebx; jmp */
};
static const struct fix_site WEATHER_FIX[] = {
  {0x14e749fu, 4, {0x41,0x8b,0x0c,0x90}, {0x89,0xd1,0x66,0x90}},
  {0x14e744du, 3, {0x8d,0x42,0xff}, {0x8d,0x42,0x72}},
  {0x14e7445u, 4, {0x41,0x8b,0x04,0x90}, {0x89,0xd0,0x66,0x90}},
  {0x14e7439u, 5, {0x4c,0x8b,0x44,0xfe,0x08}, {0x0f,0x1f,0x44,0x00,0x00}},
  {0x14e7435u, 4, {0x41,0x89,0x57,0x08}, {0x0f,0x1f,0x40,0x00}},
  {0x14e742cu, 6, {0x44,0x0f,0xb7,0x4c,0xfe,0x10}, {0x41,0xb9,0xb5,0x00,0x00,0x00}},
  {0x14e7421u, 9, {0x48,0x8b,0x74,0xd6,0x08,0x48,0x8d,0x3c,0xbf}, {0x6b,0xc0,0x43,0x66,0x0f,0x1f,0x44,0x00,0x00}},
};
/* graphics for the frame gen (addresses of GTA VI 01.002.001; applied only if the original matches):
 *   motion blur off (the blur spoils the generated frame), lighter shadows and volumetrics (GPU headroom
 *   for the frame gen to keep the game's 30 FPS). Findings published by GTA VI FPS Unlocker (leomars32012-cyber). */
static const struct fix_site MB_FIX[] = {
  {0x4067792u, 6, {0x8a,0x80,0x28,0x05,0x00,0x00}, {0x30,0xc0,0x90,0x90,0x90,0x90}},   /* motion blur: mov al,[rax+0x528] -> xor al,al */
  {0x64bbf36u, 6, {0x8a,0x80,0x28,0x05,0x00,0x00}, {0x30,0xc0,0x90,0x90,0x90,0x90}},   /* motion blur (2nd) */
};
/* Performance mode (default; menu: Graphics): lighter shadows and volumetrics. Native: as the game ships */
static const struct fix_site GFX_FIX[] = {
  {0x3f74417u, 6, {0x8b,0x83,0x64,0x0c,0x00,0x00}, {0xb8,0x01,0x00,0x00,0x00,0x90}},   /* shadows: map tier 1 (1280) */
  {0x3f741b9u, 6, {0x8b,0x83,0xa8,0x0d,0x00,0x00}, {0x31,0xc0,0x90,0x90,0x90,0x90}},   /* volumetrics (raymarch) tier 0 */
  {0x3f741c5u, 6, {0x8b,0x83,0xa4,0x0d,0x00,0x00}, {0x31,0xc0,0x90,0x90,0x90,0x90}},   /* volumetrics (light) tier 0 */
};
/* internal resolution: TAA2U::Update() becomes "fixed scale" (18 bytes): mov eax,<scale>; mov [rdi+0x90],eax;
 * mov [rdi+0x94],eax; ret. The frame gen was made for 60% (2304x1296 at a 4K output; FSR builds also support 50% and 55%). */
static struct fix_site g_res_fix = {0x62eadc0u, 18,
  {0xc4,0xe2,0x79,0x18,0x05,0x23,0x0c,0x99,0x03,0xc5,0xf8,0x13,0x87,0x90,0x00,0x00,0x00,0xc3}, {0}};
#ifdef LPZ_FSR   /* FSR build: 60 by default, or 50 or 55 (menu_logic.h has the same default) */
#ifndef FSR_RES_PCT
#define FSR_RES_PCT 60
#endif
#define FSR_RES_STR2(x) #x
#define FSR_RES_STR(x) FSR_RES_STR2(x)
#endif
static int read_res_pct(void) {   /* "res_pct=" in the LPZ config (menu: Render resolution); default 60 */
#ifdef LPZ_FSR
  int v = FSR_RES_PCT;
#else
  int v = 60;
#endif
  FILE *c = fopen("/data/lpz/config.txt", "r");
  if (c) { char l[128]; while (fgets(l, sizeof l, c)) if (!strncmp(l, "res_pct=", 8)) v = atoi(l + 8); fclose(c); }
#ifdef LPZ_FSR   /* FSR build: its passes and the copy of the game's vectors are built for FSR_RES_PCT (60%: 2304x1296); the game
                  * crashed at load with res_pct=67 (2026-12-03). The file's value is ignored here, before the game
                  * renders a frame; the injector writes FSR_RES_PCT into the file later (menu_logic.h, fsr_cfg_pin). */
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: 50%, 55% or 60%, as chosen in the FSR menu (the injector runs the sequence for it) */
  if (v == 50 || v == 55 || v == 60) return v;
  fprintf(g_log, "config: res_pct %d is not supported by the FSR build, using 60\n", v);
  return 60;
#else
  if (v != FSR_RES_PCT) fprintf(g_log, "config: res_pct %d is not supported by the FSR build, using " FSR_RES_STR(FSR_RES_PCT) "\n", v);
  return FSR_RES_PCT;
#endif
#else
  return v >= 50 && v <= 67 ? v : 60;
#endif
}
static int read_native_gfx(void) {   /* "graficos_nativos=1" in the LPZ config (menu: Graphics = Native) */
  int v = 0; FILE *c = fopen("/data/lpz/config.txt", "r");
  if (c) { char l[128]; while (fgets(l, sizeof l, c)) if (!strncmp(l, "graficos_nativos=", 17)) v = atoi(l + 17); fclose(c); }
  return v != 0;
}
static void build_res_fix(int pct) {
  float f = pct / 100.0f; uint32_t b; memcpy(&b, &f, 4);
#ifdef FSR_SOLIZ
  /* SOLIZ Lite (1080p -> 1440p): the render scale follows res_pct, the post-chain scale stays the game's 1440p
   * (ViceFX's UL_POST_1440 = 2/3) so the TAA output target is 2560x1440. One 8-byte store writes both fields
   * (+0x90 render, +0x94 post chain): movabs rax, <both>; mov [rdi+0x90], rax; ret (18 bytes). */
  float post = 2.0f / 3.0f; uint32_t pb; memcpy(&pb, &post, 4);
  uint64_t both = (uint64_t)b | ((uint64_t)pb << 32);
  g_res_fix.patch[0] = 0x48; g_res_fix.patch[1] = 0xb8; memcpy(g_res_fix.patch + 2, &both, 8);
  static const uint8_t tail2[8] = {0x48, 0x89, 0x87, 0x90, 0x00, 0x00, 0x00, 0xc3};
  memcpy(g_res_fix.patch + 10, tail2, 8);
#else
  static const uint8_t tail[13] = {0x89,0x87,0x90,0x00,0x00,0x00, 0x89,0x87,0x94,0x00,0x00,0x00, 0xc3};
  g_res_fix.patch[0] = 0xb8; memcpy(g_res_fix.patch + 1, &b, 4); memcpy(g_res_fix.patch + 5, tail, 13);
#endif
}
static void apply_fix_group(pid_t pid, const struct fix_site *s, int n, const char *name) {
  int orig = 1, done = 1; uint8_t cur[sizeof s->orig];   /* same size as the saved bytes (before 10: the 18-byte one overflowed) */
  for (int i = 0; i < n; i++) {
    if (s[i].len > sizeof cur) { fprintf(g_log, "%s: invalid size\n", name); return; }
    if (kernel_proc_copyout(pid, BASE + s[i].rva, cur, s[i].len)) { fprintf(g_log, "%s: read failed\n", name); return; }
    if (memcmp(cur, s[i].orig, s[i].len)) orig = 0;
    if (memcmp(cur, s[i].patch, s[i].len)) done = 0;
  }
  if (done) { fprintf(g_log, "%s: already applied\n", name); return; }
  if (!orig) { fprintf(g_log, "%s: bytes differ from the expected ones, not applied\n", name); return; }
  int rc = 0;
  for (int i = 0; i < n && !rc; i++) {
    rc = write_code(pid, BASE + s[i].rva, s[i].patch, s[i].len);
    if (!rc && (kernel_proc_copyout(pid, BASE + s[i].rva, cur, s[i].len) || memcmp(cur, s[i].patch, s[i].len))) rc = -1;
  }
  fprintf(g_log, "%s: applied rc=%d\n", name, rc);
}
int main(void) {
  mkdir("/data/lpz", 0777);
  lpz_log_keep("/data/lpz/boot3.txt", "/data/lpz/boot3_prev.txt", NULL);
  g_log = fopen("/data/lpz/boot3.txt", "w"); if (!g_log) return 1;
  setvbuf(g_log, NULL, _IONBF, 0);
  fprintf(g_log, "lpz framegen boot3: waiting for GTA VI to start\n");
  fsync(fileno(g_log));   /* on the disk: whether boot3 got this far survives a kernel panic right after its start */
  if (find_game() > 0) { fprintf(g_log, "the game is already open: close it and run again\n"); fclose(g_log); notify(FG_NAME ": close GTA VI and run again"); sleep(1); _exit(1); }
#ifndef WAIT_FOREVER
  notify(FG_NAME ": ready. Start GTA VI");
#endif
  long start = ms_now(); pid_t pid = -1;
#ifdef WAIT_FOREVER
  for (;;) { pid = find_game(); if (pid > 0) break; usleep(2000); }   /* automatic mode: waits for the game forever */
#else
  while (ms_now() - start < 600000) { pid = find_game(); if (pid > 0) break; usleep(1000); }
#endif
  if (pid <= 0) { fprintf(g_log, "the game did not start within 10 min\n"); fclose(g_log); notify(FG_NAME ": timed out"); sleep(1); _exit(1); }
  fprintf(g_log, "pid=%d found after %ld ms\n", pid, ms_now() - start);
  int r = 0, tries = 0;
  for (; tries < 5000; tries++) {                       /* up to ~5 s of attempts */
    if (lpz_game_blocked(pid)) { r = 0; break; }       /* the game is closing again (LPZ-Framegen 6ce95b6) */
    int frozen = !kill(pid, SIGSTOP);
    r = try_patch(pid);
    if (frozen) kill(pid, SIGCONT);
    if (r != 0) break;
    usleep(1000);
  }
  fprintf(g_log, "result=%d attempts=%d\n", r, tries);
  if (r != 0 && !lpz_game_blocked(pid)) { int frozen = !kill(pid, SIGSTOP);   /* game fixes (from the unlocker) */
    apply_fix_group(pid, CLOSE_FIX, 1, "close_fix (closing the game)");
    apply_fix_group(pid, WEATHER_FIX, 7, "weather_fix (weather)");
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
    /* refused for another patch's memory (try_patch, -8 and -9): no frame generation this session, so what is only there
     * for it (motion blur off, lower shadows and volumetrics, the fixed internal resolution) stays as the game has it */
    if (r == -8 || r == -9) fprintf(g_log, "no frame generation (another patch's memory): motion blur, graphics and the internal resolution left as the game has them\n"); else {
#endif
#ifdef LPZ_FSR   /* FSR test: with /data/lpz/fsr_blur the game's motion blur stays on (a late reader of the motion vectors) */
    if (!access("/data/lpz/fsr_blur", F_OK)) fprintf(g_log, "motion blur: left as the game has it (fsr_blur)\n"); else
#endif
    apply_fix_group(pid, MB_FIX, 2, "motion blur");
    if (read_native_gfx()) fprintf(g_log, "graphics: native (shadows and volumetrics as the game ships them)\n");
    else apply_fix_group(pid, GFX_FIX, 3, "graphics (shadows, volumetrics)");
    int pct = read_res_pct(); build_res_fix(pct);
#ifdef FSR_DRS
    /* Only take the scale slot when both the game and our state are pristine.
     * Otherwise leave the regular fixed-scale and external-patch handling intact. */
    uint8_t original[FSR_TAA2U_LEN], state[0xf00];
    struct fsr_drs_initial scale = FSR_DRS_INITIAL(pct), check = {0};
    if (pct > 50 && !kernel_proc_copyout(pid, BASE + FSR_TAA2U_RVA, original, sizeof original) &&
        !memcmp(original, FSR_TAA2U_ORIG, sizeof original) &&
        !kernel_proc_copyout(pid, MH_STATE_ADDR, state, sizeof state) &&
        !memcmp(state, (const uint8_t[0xf00]){0}, sizeof state) &&
        !kernel_proc_copyin(pid, &scale, FSR_DRS_ADDR, sizeof scale) &&
        !kernel_proc_copyout(pid, FSR_DRS_ADDR, &check, sizeof check) && !memcmp(&check, &scale, sizeof check)) {
      fsr_drs_source(g_res_fix.patch, BASE);
      fprintf(g_log, "internal resolution: dynamic scale available, ceiling %d%%\n", pct);
    }
#endif
    fprintf(g_log, "internal resolution: %d%%\n", pct);
    apply_fix_group(pid, &g_res_fix, 1, "internal resolution (TAA2U)");
#if defined(LPZ_FSR) && defined(FSR_LPZ13)   /* VI-Patch's resolution option there instead (tools/fsr/resseq.h): said, left as it is */
    { uint8_t tb[FSR_TAA2U_READ]; float vs = 0.0f; int vi = FSR_VI_NOT;
      if (!kernel_proc_copyout(pid, BASE + FSR_TAA2U_RVA, tb, sizeof tb)) vi = fsr_taa2u_vi(tb, &vs);
      if (vi != FSR_VI_NOT)
        fprintf(g_log, "internal resolution: TAA2U::Update holds VI-Patch's %s (scale %.4f), written before this: left as it is; %s\n",
                vi == 50 ? "1080p" : "resolution option", (double)vs, vi == 50 ? "1920x1080 at a 4K output, the size of boot3's 50%"
                : "a size the FSR build has no sequence for (frame generation stays off)"); }
#endif
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
    }
#endif
    if (frozen) kill(pid, SIGCONT); }
  int gone = lpz_game_blocked(pid);
  if (gone) fprintf(g_log, "the game is closing: left alone, no notification\n");
  fclose(g_log);
#if !defined(LPZ_FSR) || defined(FSR_LPZ13)
  if (r == -8 || r == -9) {   /* for the launcher (auto/main.c): this game's refusal has had its toast, no second one later */
    FILE *m = fopen("/data/lpz/boot3_refused", "w"); if (m) { fprintf(m, "%d\n", (int)pid); fclose(m); } }
  if (!gone && !g_told) notify(r == 1 ? FG_NAME ": third buffer + 128 MB pool ready" : FG_NAME ": not applied, see heap.txt");
#else
  if (!gone) notify(r == 1 ? FG_NAME ": third buffer + 128 MB pool ready" : FG_NAME ": not applied, see heap.txt");
#endif
  /* Leave with _exit, not by returning: on a return the SDK's crt unloads the libraries it loaded for this
   * payload (sceKernelStopUnloadModule) before the process exits, while a thread started by the notify above
   * may still be running in one of them -> SIGSEGV in "SceLibcI_Thr" at an unmapped address. The second gives
   * the toast time to be handed over before the process ends. */
  sleep(1);
  _exit(r == 1 ? 0 : 1);
}

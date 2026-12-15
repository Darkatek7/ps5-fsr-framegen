/* Menoli mihawk - MihawkGen's injector into GTA VI.
 * MODE=1 (photo): runs the network once and saves to /data/lpz/mh/ the inputs (960x540), the generated
 *                frame (1920x1080) and the flow/mask of the last block, to compare with the PC.
 * MODE=2 (live): frame gen on the display for DUR seconds.
 * Log: /data/lpz/mihawk.txt */
#include <sys/types.h>
#if defined(LPZ_FSR) && defined(FSR_LEAN)
#include <stddef.h>
#endif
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
#include <time.h>
#include <ps5/kernel.h>
#include "../name.h"
#include "state.h"
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
#include "hz120.h"
static struct lpz_hz g_hz;
#endif
#include "pipe.h"
#include "blob_bin.h"
#include "blob_off.h"
#include "font_bin.h"
#ifndef MODE
#define MODE 1
#endif
#define DUR 30
#ifndef NPASS_FOTO
#define NPASS_FOTO 99
#endif
_Static_assert(MP_OFF_STREAM == MH_OFF_STREAM, "stream");
extern const unsigned char WEIGHTS[];
extern const unsigned int WEIGHTS_LEN;

typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
int sceNotificationSend(int userId, bool isLogged, const char *payload);
static void notify(const char *msg) {
  char buf[512];
  snprintf(buf, sizeof buf, "{\"rawData\":{\"viewTemplateType\":\"InteractiveToastTemplateB\",\"channelType\":\"Downloads\",\"useCaseId\":\"IDC\",\"toastOverwriteType\":\"No\",\"isImmediate\":true,\"priority\":100,\"viewData\":{\"message\":{\"body\":\"%s\"}},\"platformViews\":{}},\"createdDateTime\":\"2026-01-01T00:00:00.000Z\",\"expirationDuration\":0,\"queueType\":\"NotificationQueue\",\"viewTemplateType\":\"InteractiveToastTemplateB\",\"localNotificationId\":\"lpzfg\"}", msg);
  sceNotificationSend(0xFE, true, buf);
}
/* Every copy from or into the game, the menu's and the FSR test's included, first asks whether the game is closing or
 * stopped, and leaves it alone then: LPZ-Framegen c65686d (closing the game could end in a kernel panic) and 6ce95b6
 * (rest mode suspends the game). From here on kernel_proc_copyin, kernel_proc_copyout and kernel_proc_getlong are the
 * guarded ones (gameguard.h). Upstream lets its own SIGSTOP of the game through; this injector never stops the game. */
#define LPZ_GUARD_COPIES
#define LPZ_GUARD_PAUSE 1
#include "../gameguard.h"
#include "../logkeep.h"
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
#include "../single.h"   /* one LPZ at a time: a second injector leaves before its log (LPZ-Framegen 73edd51) */
#endif
/* The last line of every session that ends the injector's own way; the next start looks for it (logkeep.h) */
#define LOG_END LPZ_INJECTOR_END
static int log_end(FILE *f, int rc) {
  fprintf(f, LOG_END " (rc=%d)\n", rc);
  fflush(f); fsync(fileno(f));   /* on the disk: a kernel panic right after a close must not take this line along */
  fclose(f);
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
  lpz_inj_release();             /* its stamp, if it is this one's */
#endif
  return rc;
}
#include "menu_logic.h"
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
#define HOOK (BASE + 0x852213b)
static const uint8_t ORIG[5] = {0xe8, 0xd0, 0x70, 0xa4, 0x00};
#if (!defined(LPZ_FSR) || defined(FSR_LPZ13)) && !defined(FOUR_BUF)
#include "../boot3/cave.h"   /* boot3's third-buffer routine and its call: is the record LPZ's (below, before it is trusted)? */
#endif
/* The SDK's kernel_proc_copyin (v0.43, crt/kernel_procio.c) writes too much to a page the game cannot write itself:
 * it then goes page by page through the kernel's direct map, and a page is copied whole even when fewer bytes are
 * left. LPZ's routine (4425 bytes at 0x936A600) is so followed by 2231 bytes of whatever lies behind it in this
 * payload, up to 0x936C000: over the bytes LPZ takes for free and over boot3's third-buffer routine at 0x936BC00
 * (seen in the game's memory). One call per page writes exactly `len`. (The FSR test also needs the bytes behind
 * LPZ's routine to stay zero: tools/fsr/upinject.h.) Each page's copy is the guarded one (gameguard.h). */
static int copyin_by_page(pid_t pid, const void *buf, intptr_t addr, size_t len) {
  const uint8_t *b = buf;
  while (len) {
    size_t n = 0x1000 - ((size_t)addr & 0xfff); if (n > len) n = len;
    if (kernel_proc_copyin(pid, b, addr, n)) return -1;
    b += n; addr += n; len -= n;
  }
  return 0;
}
static int write_code(pid_t pid, intptr_t addr, const void *buf, size_t len) {
  if (!copyin_by_page(pid, buf, addr, len)) return 0;
  uint8_t probe;   /* process gone (crashed, closing) or address not mapped: never walk its memory map in the kernel */
  if (kernel_proc_copyout(pid, addr, &probe, 1)) return -1;   /* (guarded: a game closing or stopped never gets the mprotect) */
  intptr_t pg = addr & ~0x3fffL; size_t n = ((addr + len + 0x3fff) & ~0x3fffL) - pg;
  int old = kernel_get_vmem_protection(pid, pg, n);
  if (kernel_mprotect(pid, pg, n, PROT_READ | PROT_WRITE | PROT_EXEC)) return -1;
  int rc = copyin_by_page(pid, buf, addr, len);
  kernel_mprotect(pid, pg, n, old);
  return rc;
}

/* ---------------------------------------------------------------- GFX10 descriptors */
static uint64_t g_va, g_game[2], g_gen;
static int g_hdr;                  /* the game runs in HDR (display format 24) */
static uint32_t g_disp_fmt = 56;   /* display buffers: 56 = 8_8_8_8 (SDR, the game's format 28); 50 = 2_10_10_10 (HDR, format 24) */   /* g_gen: third display buffer (boot3) */
static uint64_t img_addr(int i) { return g_va + MP_OFF_IMAGES + MP_IMAGES[i].off; }
static void tdesc(uint32_t *d, uint64_t addr, uint32_t w, uint32_t h, uint32_t layers, uint32_t fmt, uint32_t sw) {
  d[0] = (uint32_t)(addr >> 8);
  d[1] = ((uint32_t)(addr >> 40) & 0xff) | (fmt << 20) | (((w - 1) & 3u) << 30);
  d[2] = ((w - 1) >> 2) | ((h - 1) << 14) | 0x80000000u;     /* HEIGHT at bit 14 (as ps5vk) */
  d[3] = 0xfacu | (sw << 20) | ((layers > 1 ? 13u : 9u) << 28);
  d[4] = layers > 1 ? layers - 1 : 0; d[5] = 0x00400000u; d[6] = 0; d[7] = 0;   /* single level */
}
static void image_desc(uint32_t *d, int img, int k) {
  if (img == MP_GAME_PREV || img == MP_GAME_CUR) {             /* the game's display buffer: 4K, R_X */
    uint64_t a = img == MP_GAME_PREV ? g_game[1 - k] : g_game[k];
    tdesc(d, a, 3840, 2160, 1, g_disp_fmt, 27);
  } else if (img == MP_IMG_OUT) {                                /* third display buffer (ours) */
    tdesc(d, g_gen, 3840, 2160, 1, g_disp_fmt, 27);
  } else {
    const struct mp_image *im = &MP_IMAGES[img];
    /* HDR: our own colour images (the 4K draft, the saved patches under the counter and the menu) hold what the
     * display buffers hold, so they are 10-bit too (same size; a shader's "rgba8" does not matter to the hardware,
     * the descriptor's format does). The snapshots stay 8-bit: they are read on the PC. */
    uint32_t fmt = im->fmt;
    if (g_hdr && fmt == 56 && img != MP_IMG_SNAP0 && img != MP_IMG_SNAP1) fmt = g_disp_fmt;
    tdesc(d, img_addr(img), im->w, im->h, im->layers, fmt, 0);
  }
}
/* table of a pass: S = 0x60 (T# at +0, S# at +0x50), I = 0x20, B = 0x10 */
static uint32_t build_table(uint32_t *t, const struct mp_pass *p, int k) {
  uint32_t at = 0;
  for (int i = 0; i < p->nbind; i++) {
    uint32_t *d = t + at / 4;
    if (p->type[i] == 'S') {
      image_desc(d, p->img[i], k);
      d[20] = 0x92u; d[21] = 0x00fff000u; d[22] = 0x09500000u; d[23] = 0;      /* linear sampler, clamp */
      at += 0x60;
    } else if (p->type[i] == 'I') {
      image_desc(d, p->img[i], k); at += 0x20;
    } else {
      int ui = p->img[i] == MP_UI_BIND;
      uint64_t w = g_va + (ui ? MP_OFF_UI : MP_OFF_WEIGHTS);
      d[0] = (uint32_t)w; d[1] = (uint32_t)(w >> 32) & 0xffff; d[2] = ui ? 4096 + FONT_LEN : MP_WEIGHTS_BYTES; d[3] = 0x31016facu;
      at += 0x10;
    }
  }
  return at;
}
/* ---------------------------------------------------------------- PM4 */
#include "lp_dispatch.h"
static uint32_t *g_push_at;   /* where the push constants of the last pass were written */
static uint32_t *emit_pass(uint32_t *at, int pi, uint64_t table, uint64_t mk, uint32_t val) {
  const struct mp_pass *p = &MP_PASSES[pi];
  const struct mp_kernel *kk = &MP_KERNELS[p->k];
  uint64_t cva = g_va + MP_OFF_CODE + kk->off;
  uint32_t v[16];
  v[0] = 8; v[1] = 8; v[2] = kk->nz;                    at = sh(at, 0xb81c, 3, v);
  v[0] = (uint32_t)(cva >> 8); v[1] = (uint32_t)(cva >> 40); at = sh(at, 0xb830, 2, v);
  v[0] = kk->rsrc1; v[1] = kk->rsrc2;                  at = sh(at, 0xb848, 2, v);
  v[0] = 0; v[1] = 0; v[2] = (uint32_t)table;
  uint32_t n = 3;
  if (p->mode == 1) {                                             /* capture: push = address of the copy */
    int first = 0; while (MP_PASSES[first].mode != 1) first++;
    int which = pi == first ? 0 : 1;
    uint64_t a = img_addr(which ? MP_IMG_SNAP1 : MP_IMG_SNAP0);
    v[n++] = (uint32_t)a; v[n++] = (uint32_t)(a >> 32);
  } else {
    for (int i = 0; i < p->npush; i++) v[n++] = p->push[i];
  }
  g_push_at = at + 2 + 3;
  at = sh(at, 0xb900, (int)n, v);
  at[0] = 0xc0000000u | (3u << 16) | (0x15u << 8);
  at[1] = p->gx; at[2] = p->gy; at[3] = 1; at[4] = 0x1u | 0x40u | 0x8000u; at += 5;
  at[0] = 0xc0000000u | (0x46u << 8); at[1] = 0x407u; at += 2;
  return barrier(at, mk, val);
}
/* list of one frame: k = index of the current buffer; foto = capture passes instead of the copy (photo mode) */
static uint32_t g_ov_off[2][3], g_ov_solo[2], g_rc_off[2];
static uint32_t build_stream(uint32_t *w, int k, int foto, int solo) {
  int ovj = 0;
  uint64_t mk = g_va + MP_OFF_MARK;
  uint32_t *at = w, v[4];
  uint32_t val = 0x1000;
  at = barrier(at, mk, val++);                                     /* waits for the game's frame */
  v[0] = 0; v[1] = 0; v[2] = 0;                         at = sh(at, 0xb810, 3, v);
  v[0] = 0;                                             at = sh(at, 0xb854, 1, v);
  v[0] = 0;                                             at = sh(at, 0xb8a0, 1, v);
  v[0] = 0xffffffffu; v[1] = 0xffffffffu;               at = sh(at, 0xb858, 2, v);
  v[0] = 0; v[1] = 0;                                   at = sh(at, 0xb864, 2, v);
  v[0] = 0; v[1] = 0; v[2] = 0; v[3] = 0;               at = sh(at, 0xb890, 4, v);
#ifdef ORDER
  static const int order[] = {ORDER};
  for (unsigned oi = 0; oi < (foto ? sizeof order / sizeof order[0] : (unsigned)MP_NPASSES); oi++) {
    int i = foto ? order[oi] : (int)oi;
#else
  for (int i = 0; i < MP_NPASSES; i++) {
#endif
    const struct mp_pass *p = &MP_PASSES[i];
    if (solo != (p->mode == 4)) continue;     /* mode 4: "game only" list (frame gen off) */
    if (p->mode == 1 && !foto) continue;
    if (p->mode == 2 && foto) continue;
#ifndef ORDER
    if (p->mode == 3) continue;
#endif
    uint64_t table = g_va + MP_OFF_TABLES + (uint64_t)k * 0x10000 + (uint64_t)i * 0x300;
    if (foto && i >= NPASS_FOTO && p->mode == 0) continue;
    if (!foto && p->mode == 3) continue;     /* debugging: only the first passes */
    at = emit_pass(at, i, table, mk, 0x1000 + 1 + (uint32_t)i);
    if (p->k == MP_OVERLAY_K && solo) g_ov_solo[k] = (uint32_t)(g_push_at - w);
    else if (p->k == MP_OVERLAY_K && !foto && ovj < 3) g_ov_off[k][ovj++] = (uint32_t)(g_push_at - w);
    if (p->k == MP_RCAS_K && !foto && !solo) g_rc_off[k] = (uint32_t)(g_push_at - w);
  }
  if (foto) {                                                      /* end signal for the injector */
    uint64_t m2 = mk + 64;
    at[0] = 0xc0000000u | (6u << 16) | (0x49u << 8); at[1] = (0x30cu << 12) | (5u << 8) | 20u;
    at[2] = 0x20000000u; at[3] = (uint32_t)m2; at[4] = (uint32_t)(m2 >> 32); at[5] = MH_DONE_VALUE; at[6] = 0; at[7] = 0; at += 8;
  }
  return (uint32_t)(at - w);
}
/* submission through the transfer area: copyin into ordinary memory, the routine in the game copies it to the GPU */
#if defined(LPZ_FSR) && defined(FSR_LEAN)
static int fsr_copyout(pid_t pid, uint64_t addr, void *dst, size_t size);
static uint64_t fsr_lean_now_ms(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000;
}
#endif
static uint64_t g_stg; static uint32_t g_seq;
static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  uint64_t off = va - g_va, done = 0; int rc = 0;
  while (done < len && !rc) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
    /* A timed-out request can still be taken once the game flips again. Keep its staging bytes intact. */
    uint32_t copy[2];
    if (fsr_copyout(pid, MH_STATE_ADDR + offsetof(struct mh_state, copy_seq), copy, sizeof copy) || copy[0] != copy[1]) {
      rc = -2; break;
    }
#endif
    uint64_t n = len - done < MH_STG_SIZE ? len - done : MH_STG_SIZE, n8 = (n + 7) & ~7ULL;
    if (kernel_proc_copyin(pid, (const uint8_t *)src + done, g_stg, n)) { rc = -1; break; }
    uint64_t req[2] = {off + done, n8}; uint32_t seq = ++g_seq;
#if defined(LPZ_FSR) && defined(FSR_LEAN)
    if (kernel_proc_copyin(pid, req, MH_STATE_ADDR + offsetof(struct mh_state, copy_off), sizeof req) ||
        kernel_proc_copyin(pid, &seq, MH_STATE_ADDR + offsetof(struct mh_state, copy_seq), sizeof seq)) {
      rc = -1; break;
    }
#else
    kernel_proc_copyin(pid, req, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, copy_off), 16);
    kernel_proc_copyin(pid, &seq, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, copy_seq), 4);
#endif
    int w = 0; uint32_t d = 0;
    for (; w < 200 && !lpz_game_held(pid); w++) { usleep(10000); kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, copy_done), &d, 4); if (d == seq) break; }
    if (d != seq) rc = -2;
    done += n;
  }
  fprintf(f, "upload %-8s %8lu bytes -> %#lx rc=%d\n", what, len, va, rc);
  return rc;
}
static void dump(pid_t pid, uint64_t va, uint64_t len, const char *path) {
  uint8_t *b = malloc(len); if (!b) return;
  if (!kernel_proc_copyout(pid, va, b, len)) { FILE *o = fopen(path, "wb"); if (o) { fwrite(b, 1, len, o); fclose(o); } }
  free(b);
}

#include "lsfg_build.h"
#ifdef FSR_SOLIZ
#include "soliz.h"
#include "fsr_pool.h"
#ifdef FSR_SOLIZ_SHARED
#define SL_NATIVE_IMPLEMENTATION
#include "soliz_native.h"
#undef SL_NATIVE_IMPLEMENTATION
#endif
#endif
#if defined(LPZ_FSR) && defined(FSR_LEAN)
#include "leaninject.h"
#endif
/* FPS counter: measures over the second just past and uses the menu's current choice. */
static uint64_t g_lc, g_lg, g_lt;
#if defined(LPZ_FSR) && defined(FSR_LEAN)
static struct fsr_timings g_timings;
static struct fsr_monitor g_monitor;
static unsigned fsr_live_pct(void) {
#ifdef FSR_DRS
  return g_drs_live;
#else
  return RES_VAL[g_res_boot];
#endif
}
static int g_measuring;
static uint32_t g_graph_fps[2];
static void graph_update(pid_t pid) {
  uint32_t v[3] = {FPS_GRAPH, g_graph_fps[0], g_graph_fps[1]};
  fsr_graph_pack(&g_timings, v);
  kernel_proc_copyin(pid, v, MH_STATE_ADDR + offsetof(struct mh_state, ov_on), sizeof v);
}
#endif
static void ov_update(pid_t pid, struct mh_state *s) {
  struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
  uint64_t now = (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)ts.tv_nsec / 1000ULL;
#ifdef LPZ_FSR
  uint32_t on = (uint32_t)fsr_fps_mode();
#ifdef FSR_LEAN
  if (on == FPS_STATS) on = fsr_stats_word(&g_timings);
  if (on == FPS_SLIM) on = fsr_slim_word(fsr_gpu_tenths(&g_timings), fsr_live_pct(), g_health);
#endif
#else
  uint32_t on = (uint32_t)g_set.fps;
#endif
  if (g_lt && now > g_lt) {
    double dt = (now - g_lt) / 1e6;
    /* same order as the struct: ov_on, ov_real10, ov_tela10 */
    uint32_t v[3] = {on, (uint32_t)((s->calls - g_lc) * 10.0 / dt + 0.5), (uint32_t)((s->calls - g_lc + s->gen_frames - g_lg) * 10.0 / dt + 0.5)};
#if defined(LPZ_FSR) && defined(FSR_LEAN)
    g_graph_fps[0] = v[1]; g_graph_fps[1] = v[2];
    if (on == FPS_GRAPH) fsr_graph_pack(&g_timings, v);
#endif
    kernel_proc_copyin(pid, v, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, ov_on), sizeof v);
  }
  g_lc = s->calls; g_lg = s->gen_frames; g_lt = now;
}
/* pacing diagnostics: intervals between the game's submissions and state of the display queue */
static double g_tsc_mhz;
static uint64_t rd_tsc(void) { uint32_t lo, hi; __asm__ volatile("rdtsc" : "=a"(lo), "=d"(hi)); return ((uint64_t)hi << 32) | lo; }
static void pace_report(FILE *f, struct mh_state *s) {
  if (!g_tsc_mhz) { uint64_t a = rd_tsc(); usleep(200000); g_tsc_mhz = (rd_tsc() - a) / 200000.0; }
  uint32_t n = s->ring_i < 32 ? s->ring_i : 32, i0 = s->ring_i - n;
  if (n < 3) return;
  char ln[1600]; int k = snprintf(ln, sizeof ln, "pace (ms between submissions):");
  for (uint32_t j = 1; j < n; j++) {
    uint32_t a = (i0 + j - 1) & 31, b = (i0 + j) & 31;
    k += snprintf(ln + k, sizeof ln - k, " %.1f", (s->ring[b].tsc - s->ring[a].tsc) / g_tsc_mhz / 1000.0);
  }
  fprintf(f, "%s\n", ln);
  k = snprintf(ln, sizeof ln, "queue: flips/submission,pending,display:");
  for (uint32_t j = 1; j < n; j++) {
    uint32_t a = (i0 + j - 1) & 31, b = (i0 + j) & 31;
    k += snprintf(ln + k, sizeof ln - k, " %lu,%u,%u", s->ring[b].flips - s->ring[a].flips, s->ring[b].pending, s->ring[b].curbuf);
  }
  fprintf(f, "%s\n", ln);
  k = snprintf(ln, sizeof ln, "limiter fila_max=%d: wait_us,pend_after,gcq:", s->fila_max);
  for (uint32_t j = 1; j < n; j++) { uint32_t b = (i0 + j) & 31; k += snprintf(ln + k, sizeof ln - k, " %u,%u,%u", s->ring[b].wait_us, s->ring[b].pend_after, s->ring[b].gcq); }
  fprintf(f, "%s\n", ln);
  fprintf(f, "limiter: waits=%lu mean_us=%lu timeouts=%lu\n", s->lat_waits, s->lat_waits ? s->lat_wait_us / s->lat_waits : 0, s->lat_timeouts);
  k = snprintf(ln, sizeof ln, "ms between shown flips:");
  for (uint32_t j = 1; j < n; j++) {
    uint32_t a = (i0 + j - 1) & 31, b = (i0 + j) & 31;
    if (s->ring[b].last_flip_tsc != s->ring[a].last_flip_tsc)
      k += snprintf(ln + k, sizeof ln - k, " %.1f", (s->ring[b].last_flip_tsc - s->ring[a].last_flip_tsc) / g_tsc_mhz / 1000.0);
  }
  fprintf(f, "%s\n", ln);
}
/* Legacy count of samples with other than two flips between submissions.
 * A 3/1 pair can also be a shift in the sampling point at steady 60 Hz. */
static uint32_t g_tr_last; static uint64_t g_tr_n, g_tr_bad;
/* Classified cadence of the same intervals once the display is confirmed 60 Hz: queue phase crossings are steady
 * presentation (shown flips stay an integer number of refreshes apart), delayed intervals are real unevenness. */
static uint64_t g_tr_pacing_uneven, g_tr_phase, g_tr_delay, g_tr_wait4;
/* details of each stumble (to find the cause): up to 40 lines per 30 s report, in /data/lpz/tropecos.txt
 *   game_ms    = interval between this submission of the game and the previous one (33.3 = normal; longer = the game itself was late)
 *   prev_ms    = the interval of the previous submission;  flips = flips on the display between the two (2 = right)
 *   pend/after = frames pending in the queue on arrival / after the limiter;  wait = us the limiter held back
 *   gcq        = state of the game's command queue;  display = buffer on the display */
static FILE *g_trf; static uint32_t g_trf_lines, g_dbl_last;
/* game time between submissions, split by frame gen [0] off / [1] on: total, late (> 34.5 ms) and sum */
#if defined(LPZ_FSR) && defined(FSR_LEAN)
static const char *const FSR_TIER_NAMES[FSR_TIERS] = {"full", "lean", "ultra", "ultra+"};
static enum fsr_tier fsr_current_tier(void) {
  if (g_fsr_lean_live != FSR_LIST_LEAN) return FSR_TIER_FULL;
#ifdef FSR_SHARP
  if (fsr_plus()) return FSR_TIER_PLUS;
  if (fsr_ultra()) return FSR_TIER_ULTRA;
#endif
  return FSR_TIER_SLIM;
}
static uint64_t g_it_n[2 * FSR_TIERS], g_it_late[2 * FSR_TIERS];
static double g_it_sum[2 * FSR_TIERS], g_it_max[2 * FSR_TIERS];
#else
static uint64_t g_it_n[2], g_it_late[2]; static double g_it_sum[2], g_it_max[2];
#endif
static void trip_sample(struct mh_state *s) {
  if (s->ring_i < 3) { g_tr_last = s->ring_i; return; }
  if (!g_tsc_mhz) { uint64_t a0 = rd_tsc(); usleep(200000); g_tsc_mhz = (rd_tsc() - a0) / 200000.0; }
  uint32_t from = s->ring_i - g_tr_last > 30 ? s->ring_i - 30 : g_tr_last;
  int on = s->fg_on ? 1 : 0;
  for (uint32_t i = from + 1; i < s->ring_i; i++) {
    uint32_t a = (i - 1) & 31, b = i & 31, z = (i - 2) & 31;
    double ms = (s->ring[b].tsc - s->ring[a].tsc) / g_tsc_mhz / 1000.0;
#if !defined(LPZ_FSR) || !defined(FSR_LEAN)
    if (ms > 0 && ms < 200) { g_it_n[on]++; g_it_sum[on] += ms; if (ms > 34.5) g_it_late[on]++; if (ms > g_it_max[on]) g_it_max[on] = ms; }
#endif
    if (!on) continue;
    uint64_t d = s->ring[b].flips - s->ring[a].flips;
#if defined(LPZ_FSR) && defined(FSR_LEAN) && defined(FSR_LPZ13)
    enum fsr_flip_sample sp = FSR_FLIP_UNKNOWN;
    if (g_hz.verdict == 60 && s->ring[a].last_flip_tsc && s->ring[b].last_flip_tsc > s->ring[a].last_flip_tsc)
      sp = fsr_classify_flips(g_hz.verdict, ms, d, (s->ring[b].last_flip_tsc - s->ring[a].last_flip_tsc) / g_tsc_mhz / 1000.0,
                              s->fila_max, s->ring[a].pending, s->ring[b].pending, s->ring[a].wait_us);
    g_tr_phase += sp == FSR_FLIP_PHASE;
    g_tr_delay += sp == FSR_FLIP_DELAY;
    g_tr_wait4 += s->ring[a].wait_us >= 4000;
    g_tr_pacing_uneven += fsr_policy_flips(sp, d) != 2;
#else
    (void)ms;
#endif
    g_tr_n++;
    if (d != 2) {
      g_tr_bad++;
      if (g_trf && g_trf_lines < 40) {
        g_trf_lines++;
        fprintf(g_trf, "game_ms=%.1f prev_ms=%.1f flips=%lu pend=%u after=%u wait=%u gcq=%u display=%u\n",
                (s->ring[b].tsc - s->ring[a].tsc) / g_tsc_mhz / 1000.0, (s->ring[a].tsc - s->ring[z].tsc) / g_tsc_mhz / 1000.0,
                d, s->ring[b].pending, s->ring[b].pend_after, s->ring[b].wait_us, s->ring[b].gcq, s->ring[b].curbuf);
      }
    }
  }
  g_tr_last = s->ring_i - 1;
}
static void trip_report(FILE *f, int t, struct mh_state *s) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
  for (int k = 0; k < 2 * FSR_TIERS; k++) if (g_it_n[k]) {
    fprintf(f, "t=%d game time (frame gen %s, %s): mean %.1f ms, max %.1f ms, late %.1f%% (%lu of %lu)\n",
            t, k / FSR_TIERS ? "ON" : "off", FSR_TIER_NAMES[k % FSR_TIERS],
#else
  for (int k = 0; k < 2; k++) if (g_it_n[k]) {
    fprintf(f, "t=%d game time (frame gen %s): mean %.1f ms, max %.1f ms, late %.1f%% (%lu of %lu)\n", t, k ? "ON" : "off",
#endif
            g_it_sum[k] / g_it_n[k], g_it_max[k], 100.0 * g_it_late[k] / g_it_n[k], g_it_late[k], g_it_n[k]);
    g_it_n[k] = g_it_late[k] = 0; g_it_sum[k] = g_it_max[k] = 0;
  }
  if (!g_tr_n) return;
  fprintf(f, "t=%d stumbles: %lu in %lu game frames (%.1f%%), fila_max=%d, extra frames: %u\n", t, g_tr_bad / 2, g_tr_n, 100.0 * g_tr_bad / 2 / g_tr_n, s->fila_max, s->dbl_frames - g_dbl_last);
#if defined(LPZ_FSR) && defined(FSR_LEAN) && defined(FSR_LPZ13)
  fprintf(f, "t=%d pacing: %lu uneven of %lu game frames (%.1f%%), %lu delayed, %lu queue phase, %lu waits >= 4 ms\n",
          t, g_tr_pacing_uneven, g_tr_n, 100.0 * g_tr_pacing_uneven / g_tr_n, g_tr_delay, g_tr_phase, g_tr_wait4);
#endif
  g_tr_phase = g_tr_delay = g_tr_wait4 = g_tr_pacing_uneven = 0;
  g_dbl_last = s->dbl_frames;
  if (!g_trf) g_trf = fopen("/data/lpz/tropecos.txt", "w");
  if (g_trf) { fprintf(g_trf, "--- t=%d: %lu of %lu submissions not 2 flips, fila_max=%d\n", t, g_tr_bad, g_tr_n, s->fila_max); fflush(g_trf); }
  g_trf_lines = 0;
  g_tr_n = g_tr_bad = 0;
}
#if defined(LPZ_FSR) && defined(FSR_PAIR_SLOT)
static int g_pair_rebuild;   /* FSR_CAP=pair: lsfg_rebuild is publishing; with /data/lpz/fsr_keep_hist hist then stays (pairinject.h) */
#endif
/* publishes the lists (slots) in the game's state and switches on (stage 5) */
static void pipe_publish(pid_t pid, struct mh_state *s) {
#define PUB(field) kernel_proc_copyin(pid, &s->field, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, field), sizeof s->field)
  PUB(slot_words); PUB(slot_ov); PUB(slot_rc); PUB(slot_cap); PUB(off_stream); PUB(off_ui); PUB(nvar); PUB(solo0); PUB(pipe_kind);
  s->dbl_pend_max = g_set.fila > 0 ? (uint32_t)g_set.fila : 4;   /* extra frame: only with the queue up to the normal level */
  PUB(off_dbl); PUB(dbl_words); PUB(dbl_ov); PUB(gen_idx2); PUB(dbl_ticks); PUB(dbl_pend_max); PUB(dbl_on);
#if defined(LPZ_FSR) && defined(FSR_PAIR_SLOT)
  if (!g_pair_rebuild || access("/data/lpz/fsr_keep_hist", F_OK)) { uint32_t z = 0; kernel_proc_copyin(pid, &z, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, hist), 4); }
#else
  uint32_t z = 0; kernel_proc_copyin(pid, &z, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, hist), 4);
#endif
  apply_live(pid); ui_push(pid);
  int32_t st = 5; kernel_proc_copyin(pid, &st, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, stage), 4);
#undef PUB
}
/* Lossless mode (LSFG): code, constants, tables (k, h, pass), lists (k, h) + game only, font, black image */
static int ext_scan(pid_t pid, FILE *f);
static uint32_t g_ext_cnt[2];
static int ext_ready(void) { return g_ext_addr[0] && g_ext_addr[1] && g_ext_cnt[0] >= 30 && g_ext_cnt[1] >= 60; }
static int lsfg_upload(pid_t pid, FILE *f, struct mh_state *s) {
  g_va = s->va; g_lp = LP_PIPES[s->pipe_kind - 1];
#ifdef FSR_SOLIZ
  if (g_lp == &FT) {
    struct sl_graph graph;
    uint64_t displays = g_gen2 ? (64ull << 20) : (32ull << 20);
    uint64_t reserved = FT.total + displays;
    uint64_t remaining = FSR_POOL_CUT > reserved ? FSR_POOL_CUT - reserved : 0;
    int fits = sl_plan(&graph, remaining, SL_SCRATCH_BYTES);
#ifdef FSR_SOLIZ_SHARED
    /* CPU preflight only. The pool reservation alone cannot prove ownership
     * of the range or GPU completion. Never submit to it on that basis. */
    struct sl_arena candidate;
    if (fits && FT.images == FT50.images && FSR_POOL_CUT >= displays &&
        sl_arena_init(&candidate, &FT, g_va, s->size)) {
      struct sl_program program;
      if (sl_compile(&program, &candidate, 0))
        fprintf(f, "SOLIZ Lite: native 1080p to 1440p scene lists built (%u/%u words), %u bytes reusable after FG completion, allocated sequence %llu bytes.\n",
                program.variant[0].count, program.variant[1].count, SL_FG_BYTES, (unsigned long long)s->size);
      else fprintf(f, "SOLIZ Lite: native list build failed.\n");
    }
#endif
    fprintf(f, "SOLIZ Lite: %s, %u persistent + %u scratch bytes, %llu pool headroom, %s. Game upscale active.\n",
            sl_validate() ? "graph verified" : "invalid graph", graph.size, graph.transient,
            (unsigned long long)remaining, fits ? "scene inputs and GPU queue unbound" : "insufficient persistent space");
  }
#endif
  g_vg_hold = 0;
  if (g_lp->need_ext && !g_ext_addr[0] && !ext_scan(pid, f)) { fprintf(f, "game vectors: textures not found\n"); return 0; }
  if (g_lp->need_ext && !ext_ready()) {                 /* loading screen: the textures are still provisional */
    g_vg_hold = 1; fprintf(f, "game vectors: waiting for the game to load (vectors %u, depth %u references)\n", g_ext_cnt[0], g_ext_cnt[1]);
    notify(FG_NAME ": waiting for the game to load");
  }
  /* size limit: only for the definitive textures. While the game loads (hold) the provisional ones are not read, and they can be
   * larger (2304x1312 on the loading screen at 60%, issue #11); the search after loading checks the size again */
  if (g_lp->need_ext && (!g_ext_addr[0] || !g_ext_addr[1] || (!g_vg_hold && (g_ext_w[0] > ((g_lp == &LH50 || g_lp == &LG50 || g_lp == &MG) ? 2304u : 2580u) || g_ext_h[0] > ((g_lp == &LH50 || g_lp == &LG50 || g_lp == &MG) ? 1296u : 1452u))))) { fprintf(f, "game vectors: textures not as expected\n"); return 0; }
  uint64_t tbl_bytes = 2ULL * LP_NVAR * g_lp->npasses * (uint64_t)g_lp->table_sz;
  uint8_t *code = malloc(g_lp->code_len), *tables = calloc(1, tbl_bytes), *streams = calloc(1, 8 * MH_STREAM_SLOT);
  if (!code || !tables || !streams) { free(code); free(tables); free(streams); return 0; }
  memcpy(code, g_lp->code, g_lp->code_len);
  uint32_t hi = (uint32_t)(g_va >> 32);
  for (unsigned j = 0; j < g_lp->nhipatch; j++) { uint32_t *w = (uint32_t *)code + g_lp->hipatch[j]; *w = (*w & 0xffff0000u) | (hi & 0xffffu); }
#ifdef FSR_DRS
  lp_build_tables(tables, 1);
#else
  lp_build_tables(tables, 0);
#endif
  memset(s->slot_words, 0, sizeof s->slot_words); memset(s->slot_ov, 0, sizeof s->slot_ov); memset(s->slot_rc, 0, sizeof s->slot_rc);
  memset(s->slot_cap, 0, sizeof s->slot_cap);
  for (int k = 0; k < 2; k++) {
    uint32_t ovn;
    for (int h = 0; h < LP_NVAR; h++) {
      int slot = k * LP_NVAR + h;
      s->slot_words[slot] = lp_build_stream((uint32_t *)(streams + slot * MH_STREAM_SLOT), k, h, 0, s->slot_ov[slot], &ovn, s->slot_cap[slot]);
    }
    s->slot_words[6 + k] = lp_build_stream((uint32_t *)(streams + (6 + k) * MH_STREAM_SLOT), k, 0, 1, s->slot_ov[6 + k], &ovn, s->slot_cap[6 + k]);
  }
  s->off_stream = g_lp->off_stream; s->off_ui = g_lp->off_ui; s->nvar = LP_NVAR; s->solo0 = 6;
  fprintf(f, "LSFG lists: %u %u %u / %u %u %u  game only %u %u words (flow %dx%d)\n", s->slot_words[0], s->slot_words[1], s->slot_words[2],
          s->slot_words[3], s->slot_words[4], s->slot_words[5], s->slot_words[6], s->slot_words[7], g_lp->flow_w, g_lp->flow_h);
  int big = 0; for (int i = 0; i < 8; i++) if (s->slot_words[i] * 4 > MH_STREAM_SLOT) big = 1;
  static uint8_t zero[0x10000];
  int ok;
#ifdef FSR_DRS
  if (s->drs_hold) {
    /* Pack the prefix into two staging requests. The font and black image
     * are invariant. drs_load waits for the GPU to overwrite the vector
     * image before it permits any reader, so no multi-MiB zero upload. */
    const uint64_t len = g_lp->off_stream + 8 * MH_STREAM_SLOT;
    ok = !big && g_lp == &FT && !g_lp->init && len <= g_lp->off_ui && len <= s->size &&
         g_lp->code_len <= g_lp->off_tables && g_lp->off_tables + tbl_bytes <= g_lp->off_mark &&
         g_lp->off_mark + 4096 <= g_lp->off_const && g_lp->off_const + g_lp->consts_len <= g_lp->off_stream;
    uint8_t *prefix = ok ? calloc(1, len) : NULL, *back = ok ? malloc(len) : NULL;
#ifdef FSR_PAIR_SLOT
    ok = ok && 48ull * (FSR_PAIR_SLOT + 1) <= g_lp->consts_len && s->gen_frames >= LP_NVAR;
#endif
    ok = ok && prefix && back;
    if (ok) {
      memcpy(prefix, code, g_lp->code_len);
      memcpy(prefix + g_lp->off_tables, tables, tbl_bytes);
      memcpy(prefix + g_lp->off_const, g_lp->consts, g_lp->consts_len);
      memcpy(prefix + g_lp->off_stream, streams, 8 * MH_STREAM_SLOT);
#ifdef FSR_PAIR_SLOT
      /* Warm-up lists advance the stamp but do not present a generated frame. */
      uint32_t stamp = (uint32_t)s->gen_frames - LP_NVAR;
      memcpy(prefix + g_lp->off_const + 48 * FSR_PAIR_SLOT, &stamp, sizeof stamp);
#endif
      ok = !upload(pid, g_va, prefix, len, f, "DRS sequence") &&
           !fsr_copyout(pid, g_va, back, len) && !memcmp(prefix, back, len);
    }
    free(prefix);
    free(back);
  } else
#endif
  {
    ok = !big &&
             upload(pid, g_va, code, g_lp->code_len, f, "code") == 0 &&
             upload(pid, g_va + g_lp->off_tables, tables, tbl_bytes, f, "tables") == 0 &&
             upload(pid, g_va + g_lp->off_mark, zero, 0x1000, f, "marks") == 0 &&
             upload(pid, g_va + g_lp->off_const, g_lp->consts, g_lp->consts_len, f, "constants") == 0 &&
             upload(pid, g_va + g_lp->off_stream, streams, 8 * MH_STREAM_SLOT, f, "lists") == 0 &&
             upload(pid, g_va + g_lp->off_ui + 4096, FONT, FONT_LEN, f, "font") == 0 &&
             upload(pid, lp_img_addr(g_lp->null_img), zero, 0x10000, f, "black") == 0 &&
             (!g_lp->init || upload(pid, lp_img_addr(g_lp->init_img), g_lp->init, g_lp->init_len, f, "weights") == 0);
    if (ok) { uint32_t a[4]; ok = !kernel_proc_copyout(pid, g_va, a, 16) && !memcmp(a, code, 16); fprintf(f, "check ok=%d\n", ok); }
#if defined(LPZ_FSR) && defined(FSR_CP_FEED)
    if (ok && g_lp == &FT) {   /* FSR_MV=copy: FSR reads the copy image; zero vectors (no game motion) until the first copy */
      uint8_t *z = calloc(1, g_lp->images[FSR_CP_IMG0].size);
      ok = z && upload(pid, lp_img_addr(FSR_CP_IMG0), z, g_lp->images[FSR_CP_IMG0].size, f, "fsr copy image (zeros)") == 0;
      free(z);
    }
#endif
  }
  free(code); free(tables); free(streams);
  if (ok && s->pipe_kind == 9) lp_dbl_setup(pid, f, s);   /* extra frame (only with the fourth buffer) */
  if (ok) pipe_publish(pid, s);
  return ok;
}
static int pipe_upload(pid_t pid, FILE *f, struct mh_state *s) {
  g_vg_hold = 0;
  if (s->pipe_kind >= 1 && s->pipe_kind <= LP_NPIPES) return lsfg_upload(pid, f, s);
  int ok = 0;
  uint8_t *code = malloc(sizeof MP_CODE), *tables = calloc(1, 0x20000), *streams = calloc(1, 5 * MH_STREAM_SLOT);
  if (!code || !tables || !streams) { free(code); free(tables); free(streams); return 0; }
    g_va = s->va;
    memcpy(code, MP_CODE, sizeof MP_CODE);
    uint32_t hi = (uint32_t)(g_va >> 32);
    for (unsigned j = 0; j < sizeof MP_HIPATCH / 4; j++) { uint32_t *w = (uint32_t *)code + MP_HIPATCH[j]; *w = (*w & 0xffff0000u) | (hi & 0xffffu); }
    for (int k = 0; k < 2; k++)
      for (int p = 0; p < MP_NPASSES; p++) build_table((uint32_t *)(tables + k * 0x10000 + p * 0x300), &MP_PASSES[p], k);
    memset(s->slot_words, 0, sizeof s->slot_words); memset(s->slot_ov, 0, sizeof s->slot_ov); memset(s->slot_rc, 0, sizeof s->slot_rc);
    memset(s->slot_cap, 0, sizeof s->slot_cap);
    s->slot_words[0] = build_stream((uint32_t *)streams, 0, 0, 0);
    s->slot_words[1] = build_stream((uint32_t *)(streams + MH_STREAM_SLOT), 1, 0, 0);
    s->slot_words[2] = build_stream((uint32_t *)(streams + 2 * MH_STREAM_SLOT), 0, 1, 0);
    s->slot_words[3] = build_stream((uint32_t *)(streams + 3 * MH_STREAM_SLOT), 0, 0, 1);
    s->slot_words[4] = build_stream((uint32_t *)(streams + 4 * MH_STREAM_SLOT), 1, 0, 1);
    for (int k = 0; k < 2; k++) { s->slot_ov[k][0] = g_ov_off[k][0]; s->slot_ov[k][1] = g_ov_off[k][1]; s->slot_ov[k][2] = g_ov_off[k][2]; s->slot_ov[3 + k][0] = g_ov_solo[k]; s->slot_rc[k] = g_rc_off[k]; }
    s->off_stream = MP_OFF_STREAM; s->off_ui = MP_OFF_UI; s->nvar = 1; s->solo0 = 3; s->pipe_kind = 0;
    fprintf(f, "MihawkGen lists: k0=%u k1=%u snapshot=%u game only=%u/%u words\n", s->slot_words[0], s->slot_words[1], s->slot_words[2], s->slot_words[3], s->slot_words[4]);
    static uint8_t zero[0x1000];
    ok = upload(pid, g_va + MP_OFF_CODE, code, sizeof MP_CODE, f, "code") == 0 &&
         upload(pid, g_va + MP_OFF_TABLES, tables, 0x20000, f, "tables") == 0 &&
         upload(pid, g_va + MP_OFF_MARK, zero, sizeof zero, f, "marks") == 0 &&
         upload(pid, g_va + MP_OFF_STREAM, streams, 5 * MH_STREAM_SLOT, f, "lists") == 0 &&
         upload(pid, g_va + MP_OFF_UI + 4096, FONT, FONT_LEN, f, "font") == 0 &&
         upload(pid, g_va + MP_OFF_WEIGHTS, WEIGHTS, WEIGHTS_LEN, f, "weights") == 0;
    if (ok) {   /* checks a sample of each region */
      uint32_t a[4];
      kernel_proc_copyout(pid, g_va + MP_OFF_CODE, a, 16); ok &= !memcmp(a, code, 16);
      kernel_proc_copyout(pid, g_va + MP_OFF_WEIGHTS + WEIGHTS_LEN - 16, a, 16); ok &= !memcmp(a, WEIGHTS + WEIGHTS_LEN - 16, 16);
      fprintf(f, "check ok=%d\n", ok);
    }
    if (ok) {
      pipe_publish(pid, s);
    }
  free(code); free(tables); free(streams);
  return ok;
}
/* protection against a crash while a mode is being set up: a marker with the type; deleted after 15 s of generating frames */
#define MODE_GUARD "/data/lpz/modo_em_teste"
static int g_guard_msg = -2, g_guard_on, g_guard_t = -1; static uint64_t g_guard_frames;
static void guard_set(uint32_t kind) {
  FILE *gm = fopen(MODE_GUARD, "w"); if (gm) { fprintf(gm, "%u\n", kind); fclose(gm); }
  g_guard_on = 0; g_guard_t = -1;                        /* the main loop arms the count */
}
static uint32_t want_kind(void) { if (MODO_IS_FSR(g_set.modo)) return 10u;
  if (!g_has_lsfg) return g_set.modo == 7 ? 9u : 0u;
  return g_set.modo == 7 ? 9u : g_set.modo == 6 ? 8u : g_set.modo == 5 ? 7u : g_set.modo == 4 ? 5u : g_set.modo == 3 ? 6u : g_set.modo == 2 ? 4u : g_set.modo == 1 ? 1u + (uint32_t)g_set.fluxo : 0u; }
static uint64_t kind_size(uint32_t kind) { return kind ? LP_PIPES[kind - 1]->total : MP_OFF_TOTAL; }
/* space left in the game's list every frame (the skipped frames happen when it runs short) */
static int g_cb_logged;
static void space_report(FILE *f, struct mh_state *s) {
  fprintf(f, "space in the list (words): min=%u skipped=%lu margin=%u requests=%u ok=%u\n  per band of 1024:", s->sp_min, s->skip_space, s->margin, s->grow_calls, s->grow_ok);
  for (int i = 0; i < 16; i++) fprintf(f, " %u", s->sp_hist[i]);
  fprintf(f, "\n");
  if (s->cb_dumped && !g_cb_logged) {
    g_cb_logged = 1; fprintf(f, "list structure:");
    for (int i = 0; i < 16; i++) fprintf(f, " %#lx", s->cb_dump[i]);
    fprintf(f, "\n");
  }
}

/* searches the game's memory for the descriptors (T#) of the motion vector (16_16_FLOAT) and
 * depth (32_FLOAT, Z layout) textures of display size; keeps the most referenced one of each */
static uint64_t g_dp_good;   /* depth that has already shown content with the game running: LOCKED (never changes again) */
#define DP_KNOWN 0x105e820000ULL   /* the game's depth while driving (same address in every session; the other one is the menu's) */
struct ext_c { uint64_t base; uint32_t fmt, sw, w, h, n, d[8]; };
#if defined(LPZ_FSR) && defined(FSR_DEPTH_HOOK)
/* FSR_DEPTH=hook (tools/fsr/resinject.h): the last scan's depth candidates, and the base of the depth the game hands its
 * upscaler once FSR_DEPTH=hook took it at 50% (the scan prefers it from then on) */
#include "resseq.h"
#define FSR_NDC 64
static struct fsr_dcand g_fsr_dc[FSR_NDC]; static int g_fsr_dcn; static uint64_t g_dp_hook;
#endif
#if defined(LPZ_FSR) && defined(AUTO)
static void fsr_scan_idle(pid_t pid);                  /* the menu while the scan holds the main loop (6 to 7 s; upinject.h) */
#endif
static int ext_scan(pid_t pid, FILE *f) {
  if (lpz_game_blocked(pid)) return 0;   /* closing or stopped: not even its memory map is asked for */
  unsigned refused0 = g_guard_refused;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_VMMAP, pid}; size_t sz = 0;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) return 0;
  sz = sz * 4 / 3; char *map = malloc(sz);
  if (!map || sysctl(mib, 4, map, &sz, NULL, 0)) { free(map); return 0; }
  static struct ext_c c[256]; int nc = 0;
#ifdef LPZ_FSR   /* FSR test: every different descriptor of a motion vector candidate (the scan keeps the first it meets) */
  static struct { uint64_t base; uint32_t d[8], n; } var[96]; int nvar = 0;
  static struct ext_c ali[64]; int nali = 0;
  g_fsr_var_n[0] = g_fsr_var_n[1] = 0;
#endif
  const uint32_t CH = 1 << 20; uint8_t *buf = malloc(CH);
  time_t t0 = time(NULL); uint64_t total = 0;
  for (char *p = map; buf && p < map + sz;) {
    struct kinfo_vmentry *e = (struct kinfo_vmentry *)p;
    if (e->kve_structsize <= 0) break;
    p += e->kve_structsize;
    uint64_t len = e->kve_end - e->kve_start;
    if (!(e->kve_protection & 1) || len > (2ULL << 30) || e->kve_start < 0x1000000000ULL || e->kve_start >= 0x1100000000ULL) continue;
    for (uint64_t off = 0; off < len; off += CH) {
      uint32_t n = len - off < CH ? (uint32_t)(len - off) : CH;
      if (kernel_proc_copyout(pid, e->kve_start + off, buf, n)) break;
      total += n;
#if defined(LPZ_FSR) && defined(AUTO)
      fsr_scan_idle(pid);
#endif
      const uint32_t *wv = (const uint32_t *)buf;
      for (uint32_t i = 0; i + 8 <= n / 4; i++) {
        uint32_t w1 = wv[i + 1], w2 = wv[i + 2], w3 = wv[i + 3];
        if ((w3 >> 28) != 9) continue;
        uint32_t fmt = (w1 >> 20) & 0x1ff, sw = (w3 >> 20) & 0x1f;
#ifdef LPZ_FSR   /* every texture the game describes in the memory around the vector texture found by the scan before */
        if (g_ext_addr[0]) { uint64_t b0 = ((uint64_t)wv[i] << 8) | ((uint64_t)(w1 & 0xff) << 40);
          uint32_t aw = ((w2 & 0x3fff) << 2 | w1 >> 30) + 1, ah = ((w2 >> 14) & 0x3fff) + 1;
          if (b0 + (48ULL << 20) > g_ext_addr[0] && b0 < g_ext_addr[0] + (16ULL << 20) && aw >= 64 && ah >= 64) { int q;
            for (q = 0; q < nali; q++) if (ali[q].base == b0 && ali[q].fmt == fmt && ali[q].w == aw && ali[q].h == ah && ali[q].sw == sw) { ali[q].n++; break; }
            if (q == nali && nali < 64) ali[nali++] = (struct ext_c){b0, fmt, sw, aw, ah, 1, {0}}; } }
#endif
        int col4k = (fmt == 56 || fmt == 50 || fmt == 36 || fmt == 71) && sw == 27;
        if (!((fmt == 29 && sw == 27) || (fmt == 22 && sw == 24) || col4k)) continue;
        uint32_t w = ((w2 & 0x3fff) << 2 | w1 >> 30) + 1, h = ((w2 >> 14) & 0x3fff) + 1;
        if (w < 1280 || h < 720 || w > 3840 || h > 2160 || (long)w * 9 - (long)h * 16 > (long)w / 8 || (long)h * 16 - (long)w * 9 > (long)w / 8) continue;
        uint64_t base = ((uint64_t)wv[i] << 8) | ((uint64_t)(w1 & 0xff) << 40);
#ifdef LPZ_FSR
        if (fmt == 29) { int q; for (q = 0; q < nvar; q++) if (var[q].base == base && !memcmp(var[q].d, wv + i, 32)) { var[q].n++; break; }
          if (q == nvar && nvar < 96) { var[nvar].base = base; memcpy(var[nvar].d, wv + i, 32); var[nvar].n = 1; nvar++; } }
#endif
        int j; for (j = 0; j < nc; j++) if (c[j].base == base && c[j].fmt == fmt) { c[j].n++; break; }
        if (j == nc && nc < 256) { c[nc] = (struct ext_c){base, fmt, sw, w, h, 1, {0}}; for (int q = 0; q < 8; q++) c[nc].d[q] = wv[i + q]; nc++; }
      }
    }
    if (time(NULL) - t0 > 60) break;
  }
  free(buf); free(map);
  if (g_guard_refused != refused0) {   /* the game stopped or began closing meanwhile: not all was read, nothing changes */
    fprintf(f, "scan: the game stopped or began closing during the scan (%.0f MiB read): nothing changed\n", total / 1048576.0); return 0; }
  int best[2] = {-1, -1};
  for (int j = 0; j < nc; j++) {   /* sticky choice: the texture in use stays if it still exists (>= 20 references) */
    int e = c[j].fmt == 29 ? 0 : 1;
    if (g_ext_addr[e] && c[j].base == g_ext_addr[e] && c[j].n >= 20) best[e] = -2 - j;
    if (c[j].n >= 3) fprintf(f, "  candidate %s base=%#lx %ux%u sw=%u times=%u\n", e ? "depth" : "vectors", c[j].base, c[j].w, c[j].h, c[j].sw, c[j].n);
    if (e == 0 && best[0] > -2 && (best[0] < 0 || c[j].n > c[best[0]].n)) best[0] = j;
  }
  if (best[0] <= -2) best[0] = -2 - best[0];
  int stick1 = -1; for (int j = 0; j < nc; j++) if (c[j].fmt == 22 && g_ext_addr[1] && c[j].base == g_ext_addr[1] && c[j].n >= 20) stick1 = j;
  for (int j = 0; j < nc; j++) if (c[j].fmt == 22 && best[0] >= 0 && c[j].w == c[best[0]].w && c[j].h == c[best[0]].h)
    if (best[1] < 0 || c[j].n > c[best[1]].n) best[1] = j;
  if (stick1 >= 0 && best[0] >= 0 && c[stick1].w == c[best[0]].w && c[stick1].h == c[best[0]].h) best[1] = stick1;
  for (int j = 0; j < nc; j++) if (c[j].fmt == 22 && c[j].base == DP_KNOWN && c[j].n >= 3 && best[0] >= 0 && c[j].w == c[best[0]].w && c[j].h == c[best[0]].h) best[1] = j;   /* the known one first */
  for (int j = 0; j < nc; j++) if (g_dp_good && c[j].fmt == 22 && c[j].base == g_dp_good && c[j].n >= 3 && best[0] >= 0 && c[j].w == c[best[0]].w && c[j].h == c[best[0]].h) best[1] = j;
#if defined(LPZ_FSR) && defined(FSR_DEPTH_HOOK)   /* the depth the game hands its upscaler, once taken (resinject.h) */
  for (int j = 0; j < nc; j++) if (g_dp_hook && c[j].fmt == 22 && c[j].base == g_dp_hook && best[0] >= 0 && c[j].w == c[best[0]].w && c[j].h == c[best[0]].h) best[1] = j;
  g_fsr_dcn = 0;
  for (int j = 0; j < nc && g_fsr_dcn < FSR_NDC; j++) if (c[j].fmt == 22) {
    struct fsr_dcand *q = &g_fsr_dc[g_fsr_dcn++];
    q->base = c[j].base; q->w = c[j].w; q->h = c[j].h; q->sw = c[j].sw; q->n = c[j].n; memcpy(q->d, c[j].d, sizeof q->d); }
#endif
  int alt = -1;   /* the other candidate (the GPU counts the content of both; the injector keeps the one that has it) */
  for (int j = 0; j < nc; j++) if (c[j].fmt == 22 && best[1] >= 0 && j != best[1] && c[j].base != c[best[1]].base && c[j].n >= 20 && c[j].w == c[best[1]].w && c[j].h == c[best[1]].h)
    if (alt < 0 || c[j].n > c[alt].n) alt = j;
  g_ext_cnt[0] = best[0] >= 0 ? c[best[0]].n : 0; g_ext_cnt[1] = best[1] >= 0 ? c[best[1]].n : 0;
  /* candidates for the scene without HUD: 4K colour textures (other than the display buffers), the 4 most referenced */
  uint64_t hud_prev = g_ext_addr[2];   /* the HUD layer chosen before stays while it is still a candidate (LPZ-Framegen db3dd16) */
  for (int e = 2; e < 6; e++) g_ext_addr[e] = 0;
  for (int e = 2; e < 6; e++) {
    int bj = -1;
    for (int j = 0; j < nc; j++) {
      if (!(c[j].fmt == 56 || (e > 2 && (c[j].fmt == 50 || c[j].fmt == 36 || c[j].fmt == 71))) || c[j].w != 3840 || c[j].h != 2160) continue;   /* the 1st (HUD layer) is RGBA8 */
      if (c[j].base == g_game[0] || c[j].base == g_game[1] || c[j].base == g_gen) continue;
      int used = 0; for (int q = 2; q < e; q++) if (g_ext_addr[q] == c[j].base) used = 1;
      if (!used && (bj < 0 || c[j].n > c[bj].n)) bj = j;
      if (e == 2 && hud_prev && c[j].base == hud_prev && c[j].fmt == 56) { bj = j; break; }   /* with the map open the most used is the map's */
    }
    if (bj < 0) break;
    g_ext_addr[e] = c[bj].base; g_ext_w[e] = c[bj].w; g_ext_h[e] = c[bj].h; g_ext_sw[e] = c[bj].sw; g_ext_fmt[e] = c[bj].fmt; g_ext_n[e] = c[bj].n;
    for (int q = 0; q < 8; q++) g_ext_desc[e][q] = c[bj].d[q];
    fprintf(f, "  scene without HUD? candidate %d: %#lx format %u times %u\n", e - 2, c[bj].base, c[bj].fmt, c[bj].n);
  }
  fprintf(f, "scan: %.0f MiB in %ld s\n", total / 1048576.0, (long)(time(NULL) - t0));
  for (int e = 0; e < 2; e++) if (best[e] >= 0) {
    g_ext_addr[e] = c[best[e]].base; g_ext_w[e] = c[best[e]].w; g_ext_h[e] = c[best[e]].h; g_ext_sw[e] = c[best[e]].sw;
    for (int q = 0; q < 8; q++) g_ext_desc[e][q] = c[best[e]].d[q];
    fprintf(f, "  descriptor:"); for (int q = 0; q < 8; q++) fprintf(f, " %08x", g_ext_desc[e][q]); fprintf(f, "\n");
    fprintf(f, "chosen %s: %#lx %ux%u\n", e ? "depth" : "vectors", g_ext_addr[e], g_ext_w[e], g_ext_h[e]);
  }
#ifdef LPZ_FSR
  for (int q = 0; q < nali; q++)
    fprintf(f, "  fsr: near the vectors: base=%#lx (%+ld KiB) format %u sw=%u %ux%u x%u\n", ali[q].base, (long)(ali[q].base - g_ext_addr[0]) / 1024, ali[q].fmt, ali[q].sw, ali[q].w, ali[q].h, ali[q].n);
  /* the two most referenced descriptors of the vector texture that differ from the chosen one: refs -42, -43 */
  memset(g_fsr_var, 0, sizeof g_fsr_var);
  for (int q = 0; q < nvar; q++) if (var[q].base == g_ext_addr[0]) {
    fprintf(f, "  fsr: vector descriptor x%u:", var[q].n); for (int z = 0; z < 8; z++) fprintf(f, " %08x", var[q].d[z]); fprintf(f, "\n");
    if (!memcmp(var[q].d, g_ext_desc[0], 32)) continue;
    int slot = var[q].n > g_fsr_var_n[0] ? 0 : var[q].n > g_fsr_var_n[1] ? 1 : -1;
    if (slot == 0) { memcpy(g_fsr_var[1], g_fsr_var[0], 32); g_fsr_var_n[1] = g_fsr_var_n[0]; }
    if (slot >= 0) { memcpy(g_fsr_var[slot], var[q].d, 32); g_fsr_var_n[slot] = var[q].n; } }
#endif
  g_ext_addr[6] = 0;
  if (alt >= 0) { g_ext_addr[6] = c[alt].base; g_ext_w[6] = c[alt].w; g_ext_h[6] = c[alt].h; g_ext_sw[6] = c[alt].sw; for (int q = 0; q < 8; q++) g_ext_desc[6][q] = c[alt].d[q];
                  fprintf(f, "  other depth candidate: %#lx\n", g_ext_addr[6]); }
  return best[0] >= 0 || best[1] >= 0;
}
/* rebuilds the descriptor tables and the lists (after finding the game's textures) */
#if defined(LPZ_FSR) && defined(FSR_PAIR_SLOT)
#include "pairinject.h"   /* tools/fsr: FSR_CAP=pair, the injector's side of the list stamp */
#endif
static int lsfg_rebuild(pid_t pid, FILE *f, struct mh_state *s) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
  fsr_lean_discontinuity();
#endif
  uint64_t tbl_bytes = 2ULL * LP_NVAR * g_lp->npasses * (uint64_t)g_lp->table_sz;
  uint8_t *tables = calloc(1, tbl_bytes), *streams = calloc(1, 8 * MH_STREAM_SLOT);
  if (!tables || !streams) { free(tables); free(streams); return 0; }
#ifdef FSR_DRS
  lp_build_tables(tables, 1);
#else
  lp_build_tables(tables, 0);
#endif
  int ok = upload(pid, g_va + g_lp->off_tables, tables, tbl_bytes, f, "tables") == 0;
  if (ok && g_lp->need_ext) {                            /* the size of the game's texture goes into the lists (push) */
    for (int k = 0; k < 2; k++) {
      uint32_t ovn;
      for (int h = 0; h < LP_NVAR; h++) { int slot = k * LP_NVAR + h;
        s->slot_words[slot] = lp_build_stream((uint32_t *)(streams + slot * MH_STREAM_SLOT), k, h, 0, s->slot_ov[slot], &ovn, s->slot_cap[slot]); }
      s->slot_words[6 + k] = lp_build_stream((uint32_t *)(streams + (6 + k) * MH_STREAM_SLOT), k, 0, 1, s->slot_ov[6 + k], &ovn, s->slot_cap[6 + k]);
    }
    ok = upload(pid, g_va + g_lp->off_stream, streams, 8 * MH_STREAM_SLOT, f, "lists") == 0;
#if defined(LPZ_FSR) && defined(FSR_LEAN)
    if (ok && g_lp == &FT) fsr_lean_rebuilt(pid);   /* the lists are g_fsr_lean_mode's again (leaninject.h) */
#endif
    if (ok && s->pipe_kind == 9) lp_dbl_setup(pid, f, s);
#if defined(LPZ_FSR) && defined(FSR_PAIR_SLOT)
    if (ok) { fsr_pair_rebuilt(pid, f); g_pair_rebuild = 1; pipe_publish(pid, s); g_pair_rebuild = 0; }
#else
    if (ok) pipe_publish(pid, s);
#endif
  }
  free(tables); free(streams);
  return ok;
}
/* capture (diagnostics): in the next frame the capture section runs; then copies the 3 crops to files */
static int g_cap_n;
#ifdef LPZ_FSR
#ifdef AUTO
#define FSR_MENU_IDLE           /* the watches tick the menu (upinject.h); only the resident build has one */
#endif
#define FSR_GAME_HELD(pid) lpz_game_held(pid)   /* a watch inside which the game stops or closes is incomplete, not failed */
#include "upinject.h"   /* tools/fsr: the hook on the game's upscaler call, which shows the textures it is given */
#include "gateinject.h" /* tools/fsr: FSR_WAIT=1 and FSR_GATE=1, no frame interpolated without the game's vectors */
#if defined(FSR_RES_TOGGLE) || defined(FSR_DEPTH_HOOK)
#include "resinject.h"  /* tools/fsr: FSR_RES_PCT=toggle, which sequence runs; FSR_DEPTH=hook, the upscaler's depth */
#endif
#ifdef AUTO
static void fsr_scan_idle(pid_t pid) { fsr_menu_idle(pid); }
#endif
/* FSR test: every linear image of the sequence, whole and raw, to /data/lpz/fsr/ (checked on the PC by
 * tools/fsr/check-luma.py). The file name carries the size and the format its descriptor had (56 becomes 50 in HDR). */
static void fsr_dump(pid_t pid, FILE *f, struct mh_state *s, const struct lp_pipe *lp) {
  mkdir("/data/lpz/fsr", 0777);
  for (uint32_t i = 1; i < lp->nimages; i++) {
    const struct lp_image *im = &lp->images[i]; if (im->sw) continue;
    uint32_t fmt = im->fmt & 0xffffu; int cap = 0; for (int j = 0; j < 8; j++) if (lp->cap_img[j] && lp->cap_img[j] == (int)i) cap = 1;
    if (g_hdr && fmt == 56 && !cap) fmt = g_disp_fmt;
    uint64_t len = (uint64_t)im->w * im->h * ((fmt == 1 || fmt == 5) ? 1u : (fmt == 14 || fmt == 11) ? 2u : fmt == 71 ? 8u : 4u);   /* else: 32 bits */
    char path[96]; snprintf(path, sizeof path, "/data/lpz/fsr/img%u_%ux%u_f%u.bin", i, im->w, im->h, fmt);
    dump(pid, s->va + lp->off_images + im->off, len, path);
    fprintf(f, "fsr: %s %lu bytes (hdr=%d)\n", path, (unsigned long)len, g_hdr);
  }
  dump(pid, s->va + lp->off_const, lp->consts_len, "/data/lpz/fsr/consts.bin");   /* the constant slots: FSR's counters are in one */
}
#endif
static int cap_once(pid_t pid, FILE *f, struct mh_state *s, const char *pre, int quiet) {
  if (s->pipe_kind < 1 || s->pipe_kind > LP_NPIPES || !LP_PIPES[s->pipe_kind - 1]->cap_img[0]) {
    fprintf(f, "capture: only in the modes with a capture\n"); notify(FG_NAME ": capture needs a Guard mode"); return 0;
  }
  const struct lp_pipe *lp = LP_PIPES[s->pipe_kind - 1];
  if (!g_ext_addr[0] && !g_ext_addr[1]) {
    notify(FG_NAME ": looking for game motion vectors...");
    if (ext_scan(pid, f)) lsfg_rebuild(pid, f, s);
  }
#ifdef LPZ_FSR   /* the textures the game gave its upscaler in the last frames go into the tables this capture reads through */
#ifdef FSR_PAIR_SLOT   /* FSR_CAP=pair: the CPU's side around the rebuild; /data/lpz/fsr_cap_norebuild leaves it out */
  struct fsr_pair_at pa0, pa1, pa2; struct mh_state ps; int ps_ok = 0, pair_rb = 0, pair_keep = !access("/data/lpz/fsr_cap_norebuild", F_OK);
  fsr_pair_at(pid, &pa0);
  if (lp == &FT && fsr_up_watch(pid, f, 500, 1)) { if (!pair_keep) pair_rb = lsfg_rebuild(pid, f, s); }
  fsr_pair_at(pid, &pa1);
#else
  if (lp == &FT && fsr_up_watch(pid, f, 500, 1)) lsfg_rebuild(pid, f, s);
#endif
#endif
  uint32_t before = s->cap_done, one = 1, now = before;
  kernel_proc_copyin(pid, &one, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, cap_req), 4);
  for (int i = 0; i < 60 && now == before && !lpz_game_held(pid); i++) { usleep(50000); kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, cap_done), &now, 4); }
  if (now == before) { fprintf(f, "capture: the frame did not run\n"); return 0; }
#if defined(LPZ_FSR) && defined(FSR_PAIR_SLOT)
  fsr_pair_at(pid, &pa2); ps_ok = !kernel_proc_copyout(pid, MH_STATE_ADDR, &ps, sizeof ps);
#endif
  usleep(quiet ? 60000 : 200000);
#ifdef LPZ_FSR
#ifdef FSR_PAIR_SLOT
  if (lp == &FT) { fsr_up_watch(pid, f, 200, 0); fsr_dump(pid, f, s, lp); fsr_pair_write(f, pair_keep, pair_rb, &pa0, &pa1, &pa2, ps_ok ? &ps : NULL); return 1; }
#else
  if (lp == &FT) { fsr_up_watch(pid, f, 200, 0); fsr_dump(pid, f, s, lp); return 1; }
#endif
#endif
  static const char *nome0[8] = {"anterior", "atual", "gerado", "vetores", "profundidade", "x", "x", "x"};
  static const char *nome2[8] = {"anterior", "atual", "gerado", "cand0", "cand1", "cand2", "cand3", "x"};
  static const char *nome3[8] = {"anterior", "atual", "gerado", "gerado_zoom", "profundidade", "vetores", "x", "x"};
  static const char *nome1[8] = {"anterior", "atual", "vetores", "profundidade", "prof_anterior", "x", "x", "x"};
  const char *const *nome = lp == &LPCAP ? nome1 : (lp == &LG50 || lp == &MG) ? nome3 : (lp == &VGP || lp == &LH50) ? nome2 : nome0;
  uint8_t *b = malloc(2304 * 1296 * 4); if (!b) return 0;
  for (int j = 0; j < 8; j++) {
    if (!lp->cap_img[j]) continue;
    uint64_t a = s->va + lp->off_images + lp->images[lp->cap_img[j]].off;
    uint32_t cw = lp->images[lp->cap_img[j]].w, ch = lp->images[lp->cap_img[j]].h; size_t len = (size_t)cw * ch * 4;
    char path[96]; snprintf(path, sizeof path, "%s%s.rgba", pre, nome[j]);
    int rc = kernel_proc_copyout(pid, a, b, len);
    FILE *o = rc ? NULL : fopen(path, "wb"); if (o) { fwrite(b, 1, len, o); fclose(o); }
    if (!quiet || rc) fprintf(f, "capture: %s %ux%u rc=%d\n", path, cw, ch, rc);
  }
  free(b);
  return 1;
}
static void capture(pid_t pid, FILE *f, struct mh_state *s) {
  char pre[64]; snprintf(pre, sizeof pre, "/data/lpz/cap%d_", ++g_cap_n);
  if (cap_once(pid, f, s, pre, 0)) notify(FG_NAME ": frames captured");
}
/* recording (diagnostics): 60 captures, one per second, in /data/lpz/rec/NN_*.rgba */
static void record(pid_t pid, FILE *f, struct mh_state *s) {
  mkdir("/data/lpz/rec", 0777);
  notify(FG_NAME ": recording 60 s");
  fprintf(f, "recording: start\n");
  struct timespec t0, tn; clock_gettime(CLOCK_MONOTONIC, &t0);
  int ok = 0;
  for (int i = 0; i < 60 && !lpz_game_held(pid); i++) {
    char pre[64]; snprintf(pre, sizeof pre, "/data/lpz/rec/%02d_", i);
    ok += cap_once(pid, f, s, pre, 1);
    for (;;) { clock_gettime(CLOCK_MONOTONIC, &tn); if ((tn.tv_sec - t0.tv_sec) * 1000 + (tn.tv_nsec - t0.tv_nsec) / 1000000 >= (i + 1) * 1000) break; usleep(20000); }
  }
  fprintf(f, "recording: %d of 60 captures\n", ok);
  notify(FG_NAME ": recording finished");
}
/* GPU time of our list (GPU clock written at the start, before the assembly and at the end) */
#if defined(LPZ_FSR) && defined(FSR_LEAN)
static struct { uint64_t n, sum, max, cmp_sum, per_sum, per_n; } g_ts_mode[FSR_TIERS];
static uint64_t g_ts_last0;
static int g_ts_last_mode = -1;
#ifdef FSR_SHARP
#include "qualitypolicy.h"
static struct fsr_quality_budget g_quality;
#endif

static int fsr_lean_gpu_ready(pid_t pid, const struct mh_state *s) {
  if (g_fsr_lean_live > FSR_LIST_LEAN) return 0;
  if (!g_fsr_lean_gpu_pending) return 1;
  if (g_fsr_lean_gpu_after == UINT64_MAX) g_fsr_lean_gpu_after = s->gen_frames;
#ifdef FSR_PAIR_SLOT
  /* The GPU stamps once per FT list, after its start clock. Until the stamp passes the CPU count
   * read after the transfer, completions can still belong to lists copied in the old mode. */
  uint32_t stamped;
  uint64_t addr = s->va + g_lp->off_const + 48ull * FSR_PAIR_SLOT;
  if (fsr_copyout(pid, addr, &stamped, sizeof stamped) ||
      (int32_t)(stamped - (uint32_t)g_fsr_lean_gpu_after) <= 0) return 0;
#else
  /* Without a list stamp, allow the queued work to drain across a handover. */
  if (s->gen_frames <= g_fsr_lean_gpu_after + 2 || fsr_lean_now_ms() - g_fsr_lean_gpu_since < FSR_LEAN_GAP_MS) return 0;
#endif
  g_fsr_lean_gpu_pending = 0;
  return 1;
}

static void gpu_time_sample(pid_t pid, struct mh_state *s) {
  if (!fsr_lean_gpu_ready(pid, s)) { g_ts_last_mode = -1; return; }
  uint64_t v[3], again, addr = s->va + g_lp->off_mark + 0x200;
  if (fsr_copyout(pid, addr, v, sizeof v) || !v[0] || v[0] == g_ts_last0 || v[2] <= v[0] ||
      v[2] - v[0] > 100000000ULL || fsr_copyout(pid, addr, &again, sizeof again) || again != v[0]) return;
  int mode = fsr_current_tier();
  typeof(g_ts_mode[0]) *a = &g_ts_mode[mode];
  if (g_ts_last_mode == mode && v[0] > g_ts_last0 && v[0] - g_ts_last0 < 10000000ULL) {
    a->per_sum += v[0] - g_ts_last0;
    a->per_n++;
  }
  g_ts_last0 = v[0];
  g_ts_last_mode = mode;
  uint64_t d = v[2] - v[0];
  if (g_measuring && g_set.fg && !g_menu_open && !s->cap_req) {
    fsr_record_gpu(&g_timings, &g_bench, d / 100000.0);
    if (g_ab.phase && mode == (fsr_ab_b(&g_ab) ? FSR_TIER_PLUS : FSR_TIER_SLIM))
      fsr_ab_gpu(&g_ab, d / 100000.0);
  }
#ifdef FSR_SHARP
  fsr_quality_sample(&g_quality, v[0], d, mode != FSR_TIER_FULL,
                     fsr_lean_is_ft(s) && g_set.fg && !g_menu_open && !s->cap_req && !g_fsr_lean_restore);
  if (g_fixes_paused != g_quality.paused || g_night_paused != g_quality.reduced) {
    g_night_paused = g_quality.reduced;
    g_fixes_paused = g_quality.paused;
    if (fsr_fixes_auto()) ui_push(pid);
  }
#endif
  a->n++;
  a->sum += d;
  if (d > a->max) a->max = d;
  if (v[1] > v[0] && v[1] < v[2]) a->cmp_sum += v[2] - v[1];
}

static void gpu_time_report(FILE *f) {
  for (int k = 0; k < FSR_TIERS; k++) {
    const typeof(g_ts_mode[0]) *a = &g_ts_mode[k];
    if (!a->n) continue;
    double per = a->per_n ? (double)a->per_sum / a->per_n / 100000.0 : 0;
    fprintf(f, "GPU our list: %s, mean %.2f ms, max %.2f ms, part with vectors (+counter) %.2f ms "
            "(%lu frames; interval between frames %.1f ms at 100 MHz)\n", FSR_TIER_NAMES[k],
            a->sum / (double)a->n / 100000.0, a->max / 100000.0, a->cmp_sum / (double)a->n / 100000.0, a->n, per);
  }
  memset(g_ts_mode, 0, sizeof g_ts_mode);
}
#else
static uint64_t g_ts_last0, g_ts_n, g_ts_sum, g_ts_max, g_ts_cmp_sum, g_ts_per_sum, g_ts_per_n;
static void gpu_time_sample(pid_t pid, struct mh_state *s) {
  uint64_t v[3]; if (kernel_proc_copyout(pid, s->va + g_lp->off_mark + 0x200, v, sizeof v)) return;
  if (!v[0] || v[0] == g_ts_last0 || v[2] < v[0] || v[2] - v[0] > 100000000ULL) return;
  if (g_ts_last0 && v[0] > g_ts_last0 && v[0] - g_ts_last0 < 10000000ULL) { g_ts_per_sum += v[0] - g_ts_last0; g_ts_per_n++; }
  g_ts_last0 = v[0];
  uint64_t d = v[2] - v[0]; g_ts_n++; g_ts_sum += d; if (d > g_ts_max) g_ts_max = d;
  if (v[1] > v[0] && v[1] < v[2]) g_ts_cmp_sum += v[2] - v[1];
}
static void gpu_time_report(FILE *f) {
  if (!g_ts_n) return;
  /* clock: assumes 100 MHz; checks it by the interval between frames (should come to ~33.3 ms) */
  double per = g_ts_per_n ? (double)g_ts_per_sum / g_ts_per_n / 100000.0 : 0;
  fprintf(f, "GPU our list: mean %.2f ms, max %.2f ms, part with vectors (+counter) %.2f ms (%lu frames; interval between frames %.1f ms at 100 MHz)\n",
          g_ts_sum / (double)g_ts_n / 100000.0, g_ts_max / 100000.0, g_ts_cmp_sum / (double)g_ts_n / 100000.0, g_ts_n, per);
  g_ts_n = g_ts_sum = g_ts_max = g_ts_cmp_sum = g_ts_per_sum = g_ts_per_n = 0;
}
#endif
/* mode change with the game running: the routine in the game tears down (frees the memory), then allocates the other mode's size */
static int pipe_switch(pid_t pid, FILE *f, struct mh_state *s, uint32_t kind) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
  fsr_lean_discontinuity();
#endif
#define SETF(field, val) do { __typeof__(s->field) _v = (val); kernel_proc_copyin(pid, &_v, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, field), sizeof _v); } while (0)
  fprintf(f, "mode switch -> %s %d%%\n", kind ? "LSFG" : "MihawkGen", kind ? LP_PIPES[kind - 1]->flow_pct : 0);
  SETF(req_stop, 1);
  int i;
  for (i = 0; i < 60 && !lpz_game_held(pid); i++) { usleep(100000); kernel_proc_copyout(pid, MH_STATE_ADDR, s, sizeof *s); if (s->stage == 9 || s->stage < 0) break; }
  if (s->stage != 9) { fprintf(f, "  teardown: stage=%d\n", s->stage); return 0; }
  SETF(pipe_kind, kind); SETF(size, kind_size(kind));
  SETF(after_stop, 0); SETF(rate_mode, 0); SETF(hist, 0u);
  SETF(stage, 0); SETF(req_stop, 0);
  for (i = 0; i < 60 && !lpz_game_held(pid); i++) { usleep(100000); kernel_proc_copyout(pid, MH_STATE_ADDR, s, sizeof *s); if (s->stage == 3 || s->stage < 0) break; }
  fprintf(f, "  allocation: stage=%d rc_alloc=%#x va=%#lx stg=%#lx\n", s->stage, s->rc_alloc, s->va, s->stg);
  if (s->stage != 3 || !s->stg) return 0;
  g_stg = s->stg;
  int ok = pipe_upload(pid, f, s);
  fprintf(f, "  switch ok=%d\n", ok);
  return ok;
#undef SETF
}
#if defined(LPZ_FSR) && defined(AUTO)
#include "rateinject.h"   /* the game's own sceVideoOutSetFlipRate through LPZ (LPZ-Framegen fb46a6e); the watch below stays */
/* The display's flip rate, watched (run 72, 2026-12-02). The routine in the game asks for 60 Hz once, when frame
 * generation comes on, and remembers that in rate_mode; nothing tells it when the rate changes behind its back. Seen
 * once: four and a half minutes into a session the game's submissions went from 33.3 to 66.7 ms apart for good, each
 * still two flips, shown 33.3 ms apart: a flip took two refreshes, so the game ran at 15 frames a second and every
 * generated frame bridged twice the time. Opening and closing the menu cured it (frame generation off and on: the
 * routine asks again). Who set the rate back is not known; the game's own call after a cutscene or a time skip is the
 * guess. So: when the last 16 submissions with frame generation on were two flips each and 60 to 73 ms apart,
 * rate_mode is cleared and the routine's next flip calls sceVideoOutSetFlipRate(handle, 0) again. A game that really
 * is that slow loses nothing by the call. At most once in 5 s, and once a minute after three in a row without effect.
 * /data/lpz/fsr_rate_stuck makes the state on purpose, as a test: frame generation off until the routine has set
 * 30 Hz, then on again with rate_mode saying 60 (both fields in one write, so no flip sees one without the other). */
static int g_rate_n, g_rate_t = -1000, g_rate_row, g_rate_check = -1;
#ifdef FSR_LEAN
static uint64_t g_fsr_lean_rate_until;
#endif
static int g_rate_owed;   /* the test's last write was refused (the game stopped or began closing in it): due when it runs */
static uint32_t g_rate_ring;
static double fsr_rate_pace(const struct mh_state *s, int *two) {   /* mean of the last 16 intervals in ms; *two: all 60 to 73 ms and two flips */
  double sum = 0; *two = 1;
  for (uint32_t j = 0; j < 16; j++) {
    uint32_t b = (s->ring_i - 1 - j) & 31, a = (b - 1) & 31;
    double ms = (s->ring[b].tsc - s->ring[a].tsc) / g_tsc_mhz / 1000.0;
    if (ms < 60 || ms > 73 || s->ring[b].flips - s->ring[a].flips != 2) *two = 0;
    sum += ms;
  }
  return sum / 16;
}
static void fsr_rate_tick(pid_t pid, FILE *f, struct mh_state *s, int t) {
  const uint64_t at_fg = MH_STATE_ADDR + __builtin_offsetof(struct mh_state, fg_on), at_rate = MH_STATE_ADDR + __builtin_offsetof(struct mh_state, rate_mode);
  _Static_assert(__builtin_offsetof(struct mh_state, rate_mode) == __builtin_offsetof(struct mh_state, fg_on) + 4, "fg_on and rate_mode: one write");
  if (s->stage != 5 || !s->fn_fliprate) return;
  if (g_rate_owed) {
    int32_t v[2] = {1, 1};
    if (!kernel_proc_copyin(pid, v, at_fg, 8)) { g_rate_owed = 0; fprintf(f, "flip rate: test: frame generation on again at t=%d, rate_mode 1\n", t); }
    return;
  }
#ifdef FSR_LEAN
  if (!g_tsc_mhz) {
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    uint64_t start = rd_tsc();
    usleep(200000);
    uint64_t elapsed = rd_tsc() - start;
    clock_gettime(CLOCK_MONOTONIC, &b);
    g_tsc_mhz = elapsed / ((b.tv_sec - a.tv_sec) * 1e6 + (b.tv_nsec - a.tv_nsec) / 1e3);
  }
#else
  if (!g_tsc_mhz) { uint64_t a = rd_tsc(); usleep(200000); g_tsc_mhz = (rd_tsc() - a) / 200000.0; }
#endif
  if (!access("/data/lpz/fsr_rate_stuck", F_OK)) {
    remove("/data/lpz/fsr_rate_stuck");
    if (s->fg_on && s->rate_mode == 1 && !g_menu_open) {
#ifdef FSR_LEAN
      fsr_lean_discontinuity();
      g_fsr_lean_rate_until = fsr_lean_now_ms() + 3000;
#endif
      int32_t v[2] = {0, 0}, ms = 0;
      kernel_proc_copyin(pid, v, at_fg, 4);                                    /* frame generation off: the routine sets 30 Hz */
      for (; ms < 1000 && !lpz_game_held(pid); ms += 10) { usleep(10000); kernel_proc_copyout(pid, at_rate, &v[1], 4); if (v[1] == 2) break; }
      v[0] = 1; v[1] = 1;
      if (kernel_proc_copyin(pid, v, at_fg, 8)) {                               /* on again, and "60 Hz is set" with it */
        g_rate_owed = 1; fprintf(f, "flip rate: test at t=%d: the game stopped or began closing in it; frame generation goes on again when it runs\n", t); return; }
      fprintf(f, "flip rate: test at t=%d: 30 Hz left in place with frame generation on (the routine set it after %d ms)\n", t, ms);
      g_rate_ring = s->ring_i;
    } else fprintf(f, "flip rate: test at t=%d: not now (frame generation %d, rate_mode %d, menu %d)\n", t, s->fg_on, s->rate_mode, g_menu_open);
    return;
  }
  if (!s->fg_on || s->rate_mode != 1 || g_menu_open || s->ring_i < 64 || s->ring_i - g_rate_ring < 20) return;
  int two; double ms = fsr_rate_pace(s, &two);
  if (g_rate_check >= 0 && t >= g_rate_check) {                                /* three seconds after asking: did it help? */
    g_rate_check = -1;
    fprintf(f, "flip rate: t=%d: %.1f ms between submissions now (rc %#x): %s\n", t, ms, s->rc_rate, two ? "no effect" : "cured");
    g_rate_row = two ? g_rate_row + 1 : 0;
  }
  if (!two || t - g_rate_t < (g_rate_row >= 3 ? 60 : 5)) return;
  int32_t zero = 0;
  if (kernel_proc_copyin(pid, &zero, at_rate, 4)) return;                     /* refused: the game is stopped or closing */
#ifdef FSR_LEAN
  fsr_lean_discontinuity();
#endif
  g_rate_n++; g_rate_t = t; g_rate_check = t + 3; g_rate_ring = s->ring_i;
  fprintf(f, "flip rate: t=%d: 16 submissions %.1f ms apart, two flips each, with frame generation on: a flip takes two refreshes; 60 Hz asked again (time %d)%s\n", t, ms, g_rate_n,
          g_rate_hooked ? "; the flip-rate hook is installed, so the rate changed some other way" : "");
}
#endif
#if defined(LPZ_FSR) && defined(FSR_LEAN) && defined(AUTO)
static int fsr_lean_eligible(const struct mh_state *s, uint64_t now) {
#if defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED) && defined(FSR_CP_SELFARM) && defined(FSR_CP_CLEAR)
  return fsr_lean_is_ft(s) && s->fg_on && !s->cap_req && !g_menu_open && s->rate_mode == 1 &&
         g_rate_check < 0 && !g_rate_owed && now >= g_fsr_lean_rate_until &&
         (g_ca.st == FSR_CA_ARMED || g_ca.st == FSR_CA_HEALTHY) && g_fsr_lean_fresh_ms &&
         now - g_fsr_lean_fresh_ms < FSR_LEAN_GAP_MS;
#else
  (void)s; (void)now;
  return 0;
#endif
}

#ifdef FSR_SHARP
static void fsr_sync_ultra(pid_t pid, FILE *f, int t) {
  int changed = g_sharp_shed != g_fsr_lean_policy.shed;
  g_sharp_shed = g_fsr_lean_policy.shed;
  g_auto_ultra = g_fsr_lean_policy.ultra;
  int enabled = fsr_ultra();
  if (!changed && enabled == !!(((uint32_t *)g_ui)[3] & 1024u) &&
      fsr_plus() == !!(((uint32_t *)g_ui)[3] & 4096u)) return;
  ui_push(pid);
  if (changed) fprintf(f, "t=%d fsr: adaptive sharpening %s\n", t, g_sharp_shed ? "paused" : "restored");
  /* Discard intervals and queued GPU samples spanning a live policy change. */
  fsr_lean_after_transfer(pid, fsr_lean_now_ms());
  fprintf(f, "t=%d fsr: adaptive flow %s (%s)\n", t, fsr_plus() ? "ultra+" : enabled ? "enabled" : "disabled",
          FSR_LEAN_REQUEST_NAMES[g_fsr_lean_request]);
}
#endif

#ifdef FSR_DRS
#include "drsinject.h"
#endif
/* Short, shareable events in the existing buffered log. No paths, memory
 * addresses or controller data. Keep slow disk I/O off the sample path. */
static void fsr_health_event(FILE *f, int t, uint64_t now, enum fsr_health state, unsigned limit) {
  static uint64_t logged;
  static enum fsr_health reported = FSR_WAITING;
  g_health = state;
  if (state == reported || state == FSR_WAITING || (logged && now - logged < 5000 && state != FSR_SCALE_ERROR)) return;
  if (state != FSR_OK || reported != FSR_WAITING) {
    fprintf(f, "t=%d FSR health: %s, render=%u%%, tier=%d, queue=%u, GPU_tenths_ms=%u, samples=%u\n",
            t, fsr_health_name(state), fsr_live_pct(), (int)fsr_current_tier(), limit,
            fsr_gpu_tenths(&g_timings), g_timings.gpu_n);
    logged = now;
  }
  reported = state;
}

static void fsr_lean_sample(pid_t pid, FILE *f, int t, uint64_t now) {
  static uint64_t poll, last_sample, old_va;
  static uint32_t next;
  static int old_on = -1, old_eligible;
  if (now - poll < FSR_LEAN_POLL_MS) return;
  poll = now;
  if (!g_tsc_mhz) return;
  struct mh_state s;
  uint32_t again;
  _Static_assert(sizeof s.ring / sizeof s.ring[0] == FSR_LEAN_RING_SIZE, "flip ring capacity");
  if (fsr_copyout(pid, MH_STATE_ADDR, &s, sizeof s) ||
      fsr_copyout(pid, MH_STATE_ADDR + offsetof(struct mh_state, ring_i), &again, sizeof again) || again != s.ring_i) return;
#if defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED) && defined(FSR_CP_CLEAR)
  static unsigned stale;
  int new_stale = stale != g_fsr_lean_stale;
  stale = g_fsr_lean_stale;
#else
  int new_stale = 0;
#endif
  if (s.stage != 5 || !s.fn_flipstatus) {
    fsr_queue_reset(&g_queue);
    g_measuring = 0;
    g_timings = (struct fsr_timings){0};
    fsr_lean_discontinuity();
    return;
  }
  uint32_t end = s.ring_i - 1;    /* mh_flip advances ring_i before it finishes writing the newest entry */
  int stats = !g_fsr_lean_restore && g_fsr_lean_live <= FSR_LIST_LEAN;
  int on = s.fg_on != 0, mode = on * FSR_TIERS + fsr_current_tier();
  int valid = stats && !new_stale && fsr_lean_eligible(&s, now);
#if defined(FSR_SHARP) && defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED) && defined(FSR_CP_CLEAR)
  int coarse = fsr_coarse_flow(stats && on && !s.cap_req && !g_menu_open && fsr_lean_is_ft(&s) &&
                              g_fsr_lean_request == FSR_LEAN_AUTO, g_coarse_flow,
                              now, g_fsr_lean_fresh_ms, new_stale);
  if (coarse != g_coarse_flow) {
    g_coarse_flow = coarse;
    ui_push(pid);
    fsr_lean_discontinuity();
    fprintf(f, "t=%d fsr: missing-vector economy %s\n", t, coarse ? "on" : "off");
  }
  if (coarse) fsr_health_event(f, t, now, FSR_STALE, s.fila_max);
#endif
#ifdef FSR_DRS
  valid &= !s.drs_hold && !s.drs_warm;
  if (g_drs_failed) fsr_health_event(f, t, now, FSR_SCALE_ERROR, s.fila_max);
  int drs_want = 0;
  int drs_feed = !g_ab.phase && valid && g_measuring && g_drs_auto && g_drs_available && !g_drs_failed &&
                 drs_ready() && !g_fsr_lean_manual_pending && !g_fsr_lean_gpu_pending;
  if (!drs_feed || g_fsr_lean_ring_reset || now - last_sample >= FSR_LEAN_GAP_MS)
    fsr_drs_reset(&g_drs);
  int render_pct = g_drs_live;
#else
  int render_pct = RES_VAL[g_res_boot];
#endif
  int eligible = !g_ab.phase && valid && g_fsr_lean_request == FSR_LEAN_AUTO;
  int measure = valid && g_measuring;
  g_measuring = valid;
  if (!valid || g_fsr_lean_ring_reset || old_on != on || old_va != s.va || now - last_sample >= FSR_LEAN_GAP_MS)
    g_monitor = (struct fsr_monitor){0};
  if (!valid) g_timings = (struct fsr_timings){0};
  static uint64_t graph_time;
  if (fsr_fps_mode() == FPS_GRAPH && now - graph_time >= 100) {
    graph_update(pid);
    graph_time = now;
  }
#if defined(FSR_SEQ_GATE) && defined(FSR_SEQ_MVCHECK) && defined(FSR_CP_GATE)
  if (g_bench.running) {
    uint32_t gate[7], total;
    uint64_t addr = fsr_cp_ctl() + FSR_CP_GATE;
    int seen = stats && on && !g_menu_open && !s.cap_req && fsr_lean_is_ft(&s) &&
               !fsr_copyout(pid, addr, gate, sizeof gate) &&
               !fsr_copyout(pid, addr, &total, sizeof total) && total == gate[0];
    fsr_bench_gate(&g_bench, seen, seen ? total : 0, seen ? gate[6] : 0);
  }
#endif
  int adapt_queue = !g_ab.phase && measure && g_queue_auto && s.fila_max == fsr_live_limit() && s.fn_usleep;
  if (!adapt_queue) fsr_queue_reset(&g_queue);
  if (g_fsr_lean_ring_reset || old_on != on || old_va != s.va || now - last_sample >= FSR_LEAN_GAP_MS) {
    fsr_lean_policy_reset(&g_fsr_lean_policy);
    fsr_queue_reset(&g_queue);
    if (old_on != on || old_va != s.va || now - last_sample >= FSR_LEAN_GAP_MS)
      g_timings = (struct fsr_timings){0};
    next = end + 1;              /* leave out the first interval with endpoints across the boundary */
    g_fsr_lean_ring_reset = 0;
  }
  old_on = on; old_va = s.va; last_sample = now;
  int feed = eligible && old_eligible && !new_stale;
  old_eligible = eligible;
  if (!feed) fsr_lean_policy_feed(&g_fsr_lean_policy, now, 0, 0, 0);
  uint32_t n = fsr_lean_ring_count(end, next);
  if (!n) {
    if (end != next && end + 1 != next) {
      next = end + 1;
#ifdef FSR_DRS
      fsr_drs_reset(&g_drs);
#endif
      g_timings = (struct fsr_timings){0};
      g_monitor = (struct fsr_monitor){0};
      fsr_lean_policy_reset(&g_fsr_lean_policy);
      fsr_queue_reset(&g_queue);
    }
    return;
  }
  struct fsr_lean_decision decision = {0};
  struct fsr_queue_policy queue = g_queue;
  int change_limit = 0;
#ifdef FSR_SHARP
  struct fsr_lean_policy *policy = &g_fsr_lean_policy;
  int old_ultra = policy->ultra, old_shed = policy->shed;
  policy->adaptive_sharp = g_sharp[SH_LEVEL] && g_sharp[SH_ADAPT];
  if (!policy->adaptive_sharp) policy->shed = 0;
#ifdef FSR_DRS
  policy->scale_first = g_drs_auto && g_drs_available && !g_drs_failed && render_pct < RES_VAL[g_res_boot];
#endif
#endif
  for (; next != end; next++) {
    uint64_t a = s.ring[(next - 1) & 31].tsc, b = s.ring[next & 31].tsc;
    double ms = a && b > a ? (b - a) / g_tsc_mhz / 1000.0 : 0;
    if (!(ms > 0 && ms < FSR_LEAN_GAP_MS)) {
      fsr_lean_policy_reset(&g_fsr_lean_policy);
#ifdef FSR_DRS
      fsr_drs_reset(&g_drs);
      drs_want = 0;
#endif
      queue = g_queue;
      fsr_queue_reset(&queue);
      change_limit = 0;
      g_timings = (struct fsr_timings){0};
      g_monitor = (struct fsr_monitor){0};
      decision = (struct fsr_lean_decision){0};
      continue;
    }
    if (stats) {
      g_it_n[mode]++;
      g_it_sum[mode] += ms;
      g_it_late[mode] += ms > 34.5;
      if (ms > g_it_max[mode]) g_it_max[mode] = ms;
    }
    unsigned prev = (next - 1) & 31;
    uint64_t flips = s.ring[next & 31].flips - s.ring[prev].flips;
    enum fsr_flip_sample sample = FSR_FLIP_UNKNOWN;
#ifdef FSR_LPZ13
    uint64_t shown_a = s.ring[prev].last_flip_tsc, shown_b = s.ring[next & 31].last_flip_tsc;
    if (measure && shown_a && shown_b > shown_a)
      sample = fsr_classify_flips(g_hz.verdict, ms, flips, (shown_b - shown_a) / g_tsc_mhz / 1000.0,
                                  s.fila_max, s.ring[prev].pending, s.ring[next & 31].pending, s.ring[prev].wait_us);
#endif
    /* Keep raw flip counts for queue control, A/B and historical reports.
     * Only the quality policies use the timing classification. */
    uint64_t pacing = fsr_policy_flips(sample, flips);
    if (adapt_queue && !change_limit)
      change_limit = fsr_queue_feed(&queue, ms, flips, s.ring[prev].pending, s.ring[prev].wait_us);
#ifdef FSR_DRS
    if (drs_feed && !drs_want)
      drs_want = fsr_drs_feed(&g_drs, now, ms, render_pct, RES_VAL[g_res_boot], pacing);
#endif
    if (measure) {
      fsr_monitor_sample(&g_monitor, ms, pacing, &g_timings);
#ifdef FSR_SHARP
      if (!g_monitor.n && !g_ab.phase) {
        enum fsr_health state = g_monitor.state;
        fsr_budget_window(&g_quality, state == FSR_LATE || state == FSR_COSTLY || state == FSR_UNEVEN,
                          state == FSR_OK);
        if (g_budget10 != g_quality.budget10) {
          g_budget10 = g_quality.budget10;
          fprintf(f, "t=%d FSR auto budget %.1f ms, retry in %u windows\n", t, g_budget10/10.0, g_quality.retry_after);
        }
      }
#endif
      if (!g_monitor.n
#ifdef FSR_DRS
          && !g_drs_failed
#endif
          ) fsr_health_event(f, t, now, g_monitor.state, s.fila_max);
    }
#ifdef FSR_PROFILES
    if (measure && g_ab.phase && !g_lean_menu_owed && !g_fsr_lean_manual_pending &&
        g_fsr_lean_request == FSR_LEAN_FORCE_LEAN && g_fsr_lean_live == FSR_LIST_LEAN &&
        g_fsr_filter_skip && fsr_ab_feed(&g_ab, ms, flips)) {
      if (g_ab.complete) {
        for (unsigned j = 0; j < 2; j++) {
          const struct fsr_leg *r = g_ab.leg + j;
          fprintf(f, "FSR A/B %s: %.2f s, %u frames, %.2f FPS, peak %.2f ms, late %u, uneven %u, GPU %.3f ms (%u)\n",
                  j ? "Ultra+" : "Slim", r->elapsed/1000, r->n, 1000*r->n/r->elapsed,
                  r->peak, r->late, r->uneven, r->gpu_n ? r->gpu_sum/r->gpu_n : -1.0, r->gpu_n);
        }
        g_lean_menu_owed = 1;
        notify("FSR A/B complete - see Benchmark");
      } else fprintf(f, "FSR A/B leg %u: %s\n", g_ab.phase, fsr_ab_b(&g_ab) ? "Ultra+" : "Slim");
      ui_push(pid);
      fsr_lean_discontinuity();
      return;
    }
#endif
    if (measure && g_bench.running)
      fsr_bench_pacing(&g_bench, flips, s.fila_max, s.ring[prev].wait_us, ms, sample);
    if (measure && fsr_record_frame(&g_timings, &g_bench, ms, fsr_current_tier())) {
      fsr_compare(&g_compare, &g_bench);
      if (g_compare.available)
        fprintf(f, "FSR vs previous run: %+.2f FPS, %+.2f low, %+.2f pp uneven\n",
                g_compare.delta.fps, g_compare.delta.low, g_compare.delta.uneven);
      if (*fsr_advice(&g_bench)) fprintf(f, "FSR benchmark:%s\n", fsr_advice(&g_bench));
      fprintf(f, "FSR benchmark: %.2f s, %u game frames, %.2f FPS, 1%% low %.2f FPS, %.2f ms/frame, "
              "late (>34.5 ms) %.1f%%, FG GPU %.2f ms (%u samples), Slim %.1f%%, Ultra %.1f%%, render %d%%, gfx %d, HDR %d\n",
              g_bench.elapsed / 1000, g_bench.n, 1000.0 * g_bench.n / g_bench.elapsed, g_bench.low,
              g_bench.elapsed / g_bench.n, 100.0 * g_bench.late / g_bench.n,
              g_bench.gpu_n ? g_bench.gpu_sum / g_bench.gpu_n : -1.0, g_bench.gpu_n,
              100.0 * g_bench.slim / g_bench.n, 100.0 * g_bench.ultra / g_bench.n, render_pct, g_gfx_boot, g_hdr);
      fprintf(f, "FSR detail: 0.1%% low %.2f FPS, game peak %.2f ms, GPU peak %.2f ms, >=50ms %u, "
                 "Ultra+ %u, gate accepted %u/%u, counter gaps %u\n",
              g_bench.low01, g_bench.peak, g_bench.gpu_peak, g_bench.spikes, g_bench.plus,
              g_bench.accepted, g_bench.lists, g_bench.gaps);
      fprintf(f, "FSR pacing: %u/%u intervals with flips != 2, limit 2 on %u, waited on %u, mixed settings %d\n",
              g_bench.uneven, g_bench.n, g_bench.low_queue, g_bench.waited, g_bench.mixed);
      fprintf(f, "FSR waits: requested sleep mean %u us per wait, peak %u us, >=4ms %u, "
                 "timeouts %u, spikes with >=4ms wait %u/%u\n",
              g_bench.waited ? g_bench.wait_sum_us / g_bench.waited : 0, g_bench.wait_peak_us,
              g_bench.long_waits, g_bench.timeouts, g_bench.spikes_waited, g_bench.spikes);
      fprintf(f, "FSR cadence: timed %u/%u, queue crossings %u, delayed %u (two flips %u), flags %u\n",
              g_bench.timed_flips, g_bench.n, g_bench.phase_crossings, g_bench.delayed_flips,
              g_bench.delayed_pairs, fsr_pacing_flags(&g_bench));
#ifdef FSR_RES_TOGGLE
      int hint = fsr_scale_hint(&g_bench, RES_VAL[g_res_boot]);
      if (hint && render_pct == RES_VAL[g_res_boot] && g_set.res == g_res_boot && g_set.gfx == g_gfx_boot)
        fprintf(f, "FSR benchmark: try %d%% render on the next start (settings unchanged)\n", hint);
#endif
    }
    if (feed && !decision.reason) decision = fsr_lean_policy_feed(&g_fsr_lean_policy, now, ms, 1, pacing);
  }
  /* A queue fallback takes priority. Start a fresh window after each
   * change so the same hitch cannot reduce two different settings. */
  if (change_limit == 3) {
    decision.reason = FSR_LEAN_NO_CHANGE;
#ifdef FSR_SHARP
    policy->ultra = old_ultra;
    policy->shed = old_shed;
#endif
  }
#ifdef FSR_SHARP
  if (old_ultra != (int)policy->ultra || old_shed != policy->shed) {
    fsr_sync_ultra(pid, f, t);
    fsr_lean_tick(pid, f, &s, t, (struct fsr_lean_decision){0});
    return;
  }
  if ((decision.reason == FSR_LEAN_HEAVY || decision.reason == FSR_LEAN_TRIAL_FAILED) &&
      ((g_sharp[SH_NIGHT] == 1 && !g_night_paused) ||
       ((g_sharp[SH_EDGES] == 1 || g_sharp[SH_GHOST] == 1) && !g_fixes_paused))) {
    fsr_quality_pause(&g_quality);
    g_fixes_paused = g_night_paused = 1;
    ui_push(pid);
    fsr_lean_discontinuity();
    fsr_lean_tick(pid, f, &s, t, (struct fsr_lean_decision){0});
    fprintf(f, "t=%d fsr: paused Auto filters before reducing GPU tier\n", t);
    return;
  }
#endif
#ifdef FSR_DRS
#ifdef FSR_SHARP
  if (drs_want && !fsr_scale_allowed(policy, eligible, drs_want > render_pct)) {
    drs_want = 0;
    g_drs.slow = 0;
  }
#endif
  /* The GPU policy gets the first chance to shed load. Never change queue,
   * scale and list tier together on one set of samples. */
  if (drs_want && !decision.reason && !change_limit && !g_lean_menu_owed) {
    fsr_drs_reset(&g_drs);
    drs_switch(pid, f, t, fsr_drs_target(g_drs_auto, drs_want, render_pct, RES_VAL[g_res_boot]));
    return;
  }
#endif
  if (change_limit && (change_limit != 2 || !decision.reason)) {
    if (apply_queue_limit(pid, change_limit) == 0) {
      fprintf(f, "t=%d fsr: auto queue %d -> %d pending flips\n", t, s.fila_max, change_limit);
      g_queue = queue;
      fsr_lean_discontinuity();
    } else {
      fprintf(f, "t=%d fsr: auto queue change failed, retaining %d\n", t, s.fila_max);
      fsr_queue_reset(&g_queue);
    }
  } else if (change_limit) {
    fsr_queue_reset(&g_queue); /* retry a lower limit only after this GPU tier settles */
  } else g_queue = queue;
  if (decision.reason) fsr_lean_tick(pid, f, &s, t, decision);
#ifdef FSR_SHARP
  fsr_sync_ultra(pid, f, t);
#endif
}
#endif
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
static uint64_t g_hz_tsc0; static struct timespec g_hz_t0; static double g_hz_mhz;
static void lpz_hz_tick(FILE *f, struct mh_state *s, int t) {
  if (g_hz.verdict == 120) return;
  if (!g_hz_mhz) {   /* the clock's rate of its own, over 2 s or more of the monotonic clock, not a usleep taken as exact:
                      * an oversleep of 25 ms would make a 60 Hz interval look like an odd number of 8.3 ms refreshes */
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); uint64_t c = rd_tsc();
    if (!g_hz_tsc0) { g_hz_tsc0 = c; g_hz_t0 = ts; return; }
    double us = (double)(ts.tv_sec - g_hz_t0.tv_sec) * 1e6 + (double)(ts.tv_nsec - g_hz_t0.tv_nsec) / 1e3;
    if (us < 2e6) return;
    g_hz_mhz = (double)(c - g_hz_tsc0) / us;
    fprintf(f, "t=%d display: the clock runs at %.3f MHz (over %.1f s)\n", t, g_hz_mhz, us / 1e6);
  }
  uint64_t lf[32]; for (int i = 0; i < 32; i++) lf[i] = s->ring[i].last_flip_tsc;
  int v = lpz_hz_feed(&g_hz, lf, s->ring_i, g_hz_mhz);
  if (v == 60) fprintf(f, "t=%d display: 60 Hz by the shown flips (%u intervals judged, none an odd number of 8.3 ms refreshes)\n", t, g_hz.n);
  if (v != 120) return;
  int vi = lpz_vi_120("/data/vi-patch/vipatch.txt");
  int pps = lpz_pps_120("/data/user/patches/!_settings.xml");
  fprintf(f, "t=%d display: 120 Hz by the shown flips (%u of %u intervals an odd number of 8.3 ms refreshes, which a 60 Hz display never shows); "
             "frame generation is made for 60 Hz. VI-Patch's \"120 Hz\" in /data/vi-patch/vipatch.txt: %s; PS Patch System's "
             "apply_120hz_videoout: %s. Nothing changed\n",
          t, g_hz.odd, g_hz.n, vi == -1 ? "no such file" : vi == -2 ? "not named (an older VI-Patch's file)" : vi ? "on" : "off",
          pps < 0 ? "not found" : pps ? "on" : "off");
  notify(vi == 1    ? FG_NAME ": the display runs at 120 Hz (VI-Patch's 120 Hz option is on) - turn it off for frame generation"
         : pps == 1 ? FG_NAME ": the display runs at 120 Hz (PS Patch System's 120 Hz output) - turn it off for frame generation"
                    : FG_NAME ": the display runs at 120 Hz - set the PS5's video output to 60 Hz or turn off a 120 Hz patch");
}
/* The game's second video output (upstream's mkcave3.py, LPZ-Framegen 23bbfdb, "(0037)"): the byte at 0xE7BBAAC is 1 when
 * the game opens one, and its buffers follow the main output's in the game's table at 0xE3BEE20 (six entries of 32 bytes).
 * boot3's routine here writes the third buffer into the entry right after the game's own on every registration and never
 * puts the old one back, so with that byte at 1 the second output's first entry would be our buffer (upstream now hands
 * the original entry back; not taken here). Read only, logged at the start and on every change, read every 2 s: whether
 * it is ever 1 on this console (the falls of run 100 came while the picture was streamed). */
struct lpz_aux { uint8_t flag; uint32_t count; uint64_t e[6]; };
static struct lpz_aux g_aux; static int g_aux_seen;
static void lpz_aux_tick(pid_t pid, FILE *f, int t, uint32_t idx, uint64_t ours) {
  struct lpz_aux a; uint64_t tb[24]; uint32_t cnt = 0; memset(&a, 0, sizeof a);
  if (kernel_proc_copyout(pid, BASE + 0xE7BBAAC, &a.flag, 1) || kernel_proc_copyout(pid, BASE + 0xE3BEE20, tb, sizeof tb) ||
      kernel_proc_copyout(pid, BASE + 0xE7C6F80 + 0x20, &cnt, 4)) return;   /* refused: closing or stopped */
  a.count = cnt; for (int i = 0; i < 6; i++) a.e[i] = tb[i * 4];
  if (g_aux_seen && !memcmp(&a, &g_aux, sizeof a)) return;
  g_aux = a; g_aux_seen = 1;
  fprintf(f, "t=%d second output: the game's byte at 0xE7BBAAC %u (%s); the table at 0xE3BEE20: %#lx %#lx %#lx %#lx %#lx %#lx; the game's count %u; "
             "entry %u %s (our buffer %#lx)\n", t, a.flag, a.flag == 1 ? "a second video output is open" : a.flag ? "not 0 or 1" : "none",
          a.e[0], a.e[1], a.e[2], a.e[3], a.e[4], a.e[5], a.count, idx,
          idx < 6 && a.e[idx] == ours ? "holds our buffer (boot3's routine wrote it)" : idx < 6 ? "holds another buffer (the game's own)" : "is outside the table",
          ours);
}
#endif
int main(void) {
  mkdir("/data/lpz", 0777); mkdir("/data/lpz/mh", 0777);
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
  /* One LPZ at a time (single.h): a second injector for this game leaves before it opens its log, reads the config or
   * touches a marker, so the first one's mihawk.txt, mihawk_prev.txt, config, modo_em_teste and fsr_copy_em_teste stay as
   * they are; a toast and a line in dup.txt. It is one when the game's hook holds LPZ's call already (read only: an
   * injector of this build or of another, or one that was killed; none of them can be joined, and the old way refused
   * all of them too, "hook in use", after it had rotated the log) or when a live injector's stamp names this game. */
  { pid_t g = find_game(); uint8_t h[5]; int32_t rel = 0; struct lpz_stamp o; char why[200] = ""; const char *toast = "";
    if (g > 0 && !kernel_proc_copyout(g, HOOK, h, 5) && h[0] == 0xe8 && (memcpy(&rel, h + 1, 4), (int64_t)HOOK + 5 + rel == (int64_t)MH_BLOB_ADDR)) {
      int alive = lpz_stamp_read(LPZ_INJ_STAMP, &o) && o.game == g && lpz_pid_twin((pid_t)o.pid);
      if (alive) snprintf(why, sizeof why, "injector: LPZ's call is in the game's hook already, injector pid %ld runs (game pid %d): this one exits, nothing touched", o.pid, (int)g);
      else snprintf(why, sizeof why, "injector: LPZ's call is in the game's hook already, no live injector of this build for it (another build's, or a killed one; game pid %d): this one exits, nothing touched", (int)g);
      toast = alive ? FG_NAME ": already running in this game - this copy exits" : FG_NAME ": LPZ's routine is in this game already - restart the game for frame generation";
    } else if (lpz_inj_claim(g, &o)) {
      snprintf(why, sizeof why, "injector: another injector runs for this game (pid %ld, game pid %d): this one exits, nothing touched", o.pid, (int)g);
      toast = FG_NAME ": already running in this game - this copy exits";
    }
    if (why[0]) { lpz_dup_log(why); notify(toast); sleep(1); _exit(0); }   /* boot3's ending: no return from main */
  }
#endif
  /* The previous session's log becomes mihawk_prev.txt before this one is opened: after a kernel panic the console
   * starts again, LPZ is loaded again, and the log of the crash was the one overwritten (LPZ-Framegen 3336d4c) */
  int prev_end = lpz_log_keep("/data/lpz/mihawk.txt", "/data/lpz/mihawk_prev.txt", LOG_END);
  FILE *f = fopen("/data/lpz/mihawk.txt", "w"); if (!f) return 1;
#ifdef LPZ_FSR   /* both handles append: the buffered one (upinject.h) takes the lines of a stage of the copy's ladder */
  fclose(f); f = fopen("/data/lpz/mihawk.txt", "a"); if (!f) return 1;
#if defined(FSR_HOOK_COPY) && defined(FSR_CP_SELFARM)
  static char blog_buf[1 << 17];
  g_fsr_blog = fopen("/data/lpz/mihawk.txt", "a"); if (g_fsr_blog) setvbuf(g_fsr_blog, blog_buf, _IOFBF, sizeof blog_buf);
#endif
#endif
  setvbuf(f, NULL, _IONBF, 0);
  fprintf(f, "previous session: %s\n", prev_end < 0 ? "no log" : prev_end ? "ended normally (its log: mihawk_prev.txt)" :
          "ended midway: a crash, a kernel panic, the payload killed or the console switched off (its log: mihawk_prev.txt)");
#if defined(LPZ_FSR) && defined(FSR_HOOK_MEASURE)
  fprintf(f, "fsr: hook variant FSR_HOOK=measure (m2)"
#ifdef FSR_SEQ_LEAN
          ", FSR_LEAN=1"
#endif
          "\n");
#elif defined(LPZ_FSR) && defined(FSR_HOOK_MARKER)
  fprintf(f, "fsr: hook variant FSR_HOOK=marker (k1)"
#ifdef FSR_SEQ_LEAN
          ", FSR_LEAN=1"
#endif
          "\n");
#elif defined(LPZ_FSR) && defined(FSR_HOOK_ACB)
  fprintf(f, "fsr: hook variant FSR_HOOK=acb (acb1: a label-only ACB to queue %#x through the game's own SubmitAcb, on "
          "/data/lpz/fsr_acb; nothing in the game's command buffers)\n", FSR_ACB_QUEUE);
#elif defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED)
  /* c7 (tools/fsr/stream-measure.md, step 6): c5 (FSR reads the copy, armed by trigger files) and what c6 added, each
   * named when it is in the build: FSR_AUTO, FSR_CLEAR, FSR_HUD, FSR_EDGE, FSR_INSET, FSR_DM, FSR_BORDER and FSR_OF
   * (only when set), FSR_PROF */
  fprintf(f, "fsr: hook variant FSR_HOOK=copy (c7: FSR reads the copy, %s, %s%s%s%s)\n",
#ifdef FSR_CP_SELFARM
          "armed automatically (FSR_AUTO=1)",
#else
          "armed by trigger files (FSR_AUTO=0)",
#endif
#ifdef FSR_CP_CLEAR
          "the copy image cleared after use (FSR_CLEAR=1)",
#else
          "no clear of the copy image (FSR_CLEAR=0)",
#endif
#ifdef FSR_HUD_LAYER
          ", HUD layer",
#else
          "",
#endif
#ifdef FSR_SEQ_EDGE
          ", FSR_EDGE=1"
#else
          ", FSR_EDGE=0"
#endif
#ifdef FSR_SEQ_INSET                                   /* named only when set: the format is c7c's without it */
          ", FSR_INSET=2"
#endif
#ifdef FSR_SEQ_DM                                      /* named only when set, as FSR_INSET */
          ", FSR_DM=1"
#endif
#ifdef FSR_SEQ_SIL                                     /* named only when set, as FSR_INSET */
          ", FSR_SIL=1"
#endif
#if defined(FSR_SEQ_STILL) && FSR_SEQ_STILL == 2       /* named only when set, as FSR_INSET */
          ", FSR_STILL=2"
#elif defined(FSR_SEQ_STILL)
          ", FSR_STILL=1"
#endif
#ifdef FSR_SEQ_HOLD                                    /* named only when set, as FSR_INSET */
          ", FSR_HOLD=1"
#endif
#ifdef FSR_SEQ_SHADE                                   /* named only when set, as FSR_INSET */
          ", FSR_SHADE=1"
#endif
#ifdef FSR_SEQ_EDGEFIELD                               /* named only when set, as FSR_INSET */
          ", FSR_EDGEFIELD=1"
#endif
#ifdef FSR_SEQ_LIGHT                                   /* named only when set, as FSR_INSET */
          ", FSR_LIGHT=1"
#endif
#ifdef FSR_SEQ_LIGHTZ                                  /* named only when set, as FSR_INSET */
          ", FSR_LIGHTZ=1"
#endif
#ifdef FSR_SEQ_SLIDE                                   /* named only when set, as FSR_INSET */
          ", FSR_SLIDE=1"
#endif
#ifdef FSR_SEQ_STILLFIELD                              /* named only when set, as FSR_INSET */
          ", FSR_STILLFIELD=1"
#endif
#if defined(FSR_SEQ_STILLLAND) && FSR_SEQ_STILLLAND == 3   /* named only when set, as FSR_INSET */
          ", FSR_STILLLAND=3"
#elif defined(FSR_SEQ_STILLLAND) && FSR_SEQ_STILLLAND == 2
          ", FSR_STILLLAND=2"
#elif defined(FSR_SEQ_STILLLAND)
          ", FSR_STILLLAND=1"
#endif
#if defined(FSR_SEQ_STRADDLE) && FSR_SEQ_STRADDLE == 2  /* named only when set, as FSR_INSET */
          ", FSR_STRADDLE=2"
#elif defined(FSR_SEQ_STRADDLE)
          ", FSR_STRADDLE=1"
#endif
#ifdef FSR_SEQ_PXLIGHT                                 /* named only when set, as FSR_INSET */
          ", FSR_PXLIGHT=1"
#endif
#ifdef FSR_SEQ_PXBAND                                  /* named only when set, as FSR_INSET */
          ", FSR_PXBAND=1"
#endif
#ifdef FSR_SEQ_PXSPLIT                                 /* named only when set, as FSR_INSET */
          ", FSR_PXSPLIT=1"
#endif
#ifdef FSR_SEQ_HUDCOARSE                               /* named only when set, as FSR_INSET */
          ", FSR_HUDCOARSE=1"
#endif
#ifdef FSR_SEQ_LIGHTMV                                 /* named only when set, as FSR_INSET */
          ", FSR_LIGHTMV=1"
#endif
#ifdef FSR_SEQ_PERF2                                   /* named only when set, as FSR_INSET */
          ", FSR_PERF2=1"
#endif
#ifdef FSR_SEQ_PLACE                                   /* named only when set, as FSR_INSET */
          ", FSR_PLACE=1"
#endif
#ifdef FSR_SEQ_PERF3                                   /* named only when set, as FSR_INSET */
          ", FSR_PERF3=1"
#endif
#ifdef FSR_SEQ_PERF4                                   /* named only when set, as FSR_INSET */
          ", FSR_PERF4=1"
#endif
#ifdef FSR_SEQ_PLACEGATE                               /* named only when set, as FSR_INSET */
          ", FSR_PLACEGATE=1"
#endif
#ifdef FSR_SEQ_LEAN
          ", FSR_LEAN=1"
#endif
#ifdef FSR_SEQ_SHADOW                                  /* named only when set, as FSR_INSET */
          ", FSR_SHADOW=1"
#endif
#ifdef FSR_SEQ_BORDER                                  /* named only when set, as FSR_INSET */
          ", FSR_BORDER=repair"
#endif
#if defined(FSR_SEQ_OF_LITE)                           /* FSR_OF: named only when not full, as FSR_DM */
          ", FSR_OF=lite"
#elif defined(FSR_SEQ_OF_LITE2)
          ", FSR_OF=lite2"
#elif defined(FSR_SEQ_OF_OFF)
          ", FSR_OF=off"
#endif
#ifdef FSR_SEQ_HUDPREV                                 /* named only when set, as FSR_DM */
          ", FSR_HUDPREV=1"
#endif
#ifdef FSR_SEQ_HUDFALL                                 /* named only when set, as FSR_DM */
          ", FSR_HUDFALL=1"
#endif
#ifdef FSR_SEQ_OVCLEAN                                 /* named only when set, as FSR_DM */
          ", FSR_OVCLEAN=1"
#endif
#if defined(FSR_SEQ_PREVZ) && FSR_SEQ_PREVZ == 6         /* named only when set, as FSR_DM */
          ", FSR_PREVZ=6"
#elif defined(FSR_SEQ_PREVZ) && FSR_SEQ_PREVZ == 5
          ", FSR_PREVZ=5"
#elif defined(FSR_SEQ_PREVZ) && FSR_SEQ_PREVZ == 4
          ", FSR_PREVZ=4"
#elif defined(FSR_SEQ_PREVZ)
          ", FSR_PREVZ=1"
#endif
#ifdef FSR_FG_WAIT                                     /* named only when set, as FSR_DM */
          ", FSR_WAIT=1"
#endif
#ifdef FSR_SEQ_GATE                                    /* named only when set, as FSR_DM */
          ", FSR_GATE=1"
#endif
#ifdef FSR_SEQ_CUT                                     /* named only when set, as FSR_DM */
          ", FSR_CUT=1"
#endif
#ifdef FSR_SEQ_MVCHECK                                 /* named only when set, as FSR_DM */
          ", FSR_MVCHECK=1"
#endif
#ifdef FSR_SEQ_UIMOTION                                /* named only when set, as FSR_DM */
          ", FSR_UIMOTION=1"
#endif
#if FSR_RES_PCT != 60                                  /* named only when set (menu_logic.h's default is 60) */
          ", FSR_RES_PCT=" FSR_RES_STR(FSR_RES_PCT)
#endif
#ifdef FSR_RES_TOGGLE                                  /* named only when set, as FSR_DM */
          ", FSR_RES_PCT=toggle"
#endif
#ifdef FSR_DEPTH_HOOK                                  /* named only when set, as FSR_DM */
          ", FSR_DEPTH=hook"
#endif
#ifdef FSR_LPZ13                                       /* named only when set, as FSR_DM */
          ", FSR_LPZ13=1"
#endif
#if defined(FSR_PADFIX) && FSR_PADFIX == 1             /* named only when set, as FSR_DM */
          ", FSR_PADFIX=1"
#elif defined(FSR_PADFIX)
          ", FSR_PADFIX=2"
#endif
#if defined(FSR_PAIR_SLOT) && !defined(FSR_SEQ_PREVZ)  /* named only when set, as FSR_DM */
          ", FSR_CAP=pair"
#elif defined(FSR_PAIR_SLOT)                           /* FSR_PREVZ=1 runs the list stamp too */
          ", the list stamp"
#endif
          ,
#ifdef FSR_PROF
          ", FSR_PROF=1");
#else
          "");
#endif
#elif defined(LPZ_FSR) && defined(FSR_HOOK_COPY)
  fprintf(f, "fsr: hook variant FSR_HOOK=copy (c3)"
#ifdef FSR_SEQ_LEAN
          ", FSR_LEAN=1"
#endif
          "\n");
#elif defined(LPZ_FSR) && defined(FSR_SEQ_LEAN)
  fprintf(f, "fsr: variant FSR_LEAN=1\n");
#endif
  settings_load();
#ifdef LPZ_FSR
  fsr_cfg_report(f);                                   /* what the FSR build corrected in the config (menu_logic.h) */
#endif
  if (!access(MODE_GUARD, F_OK)) {                     /* the last mode set-up did not reach 15 s: it crashed */
    FILE *gm = fopen(MODE_GUARD, "r"); int bad = -1; if (gm) { if (fscanf(gm, "%d", &bad) != 1) bad = -1; fclose(gm); }
    remove(MODE_GUARD);
#ifdef LPZ_FSR
    /* The FSR build has no other mode to fall back to (menu_logic.h, fsr_cfg_pin): this session runs without frame
     * generation, the config stays as it is, and the next start of the game tries FSR 3 again. The launcher sends the
     * injector once a game session, so nothing starts it again before then. A quit within the 15 s counts as a crash. */
    fprintf(f, "mode guard: setting up kind %d did not reach 15 s in the previous session (a crash, or a quit): "
               "no frame generation in this session, the next start of the game tries again\n", bad);
    notify(FG_NAME ": the last start ended within 15 s - frame generation is off until the game is started again");
    return log_end(f, 1);
#endif
    /* back to the tested default (MihawkGen + Guard, Balanced preset); if that is what crashed, MihawkGen without Guard */
    if (bad == 9) { g_set.modo = 0; g_set.preset = PRESET_CUSTOM; } else { g_set.modo = 7; g_set.preset = 1; }
    g_set.fluxo = 0; g_modo_saved = g_set.modo; g_fluxo_saved = 0; settings_save();
    g_guard_msg = bad;
    notify(g_set.modo == 7 ? FG_NAME ": the last mode crashed the game - switched back to Balanced (MihawkGen + Guard)"
                           : FG_NAME ": MihawkGen + Guard crashed the game - switched to MihawkGen (no Guard)");
  }
  pid_t pid = find_game(); fprintf(f, "lpz framegen mihawk mode=%d pid=%d passes=%d kernels=%d total=%#llx\n", MODE, pid, MP_NPASSES, MP_NKERNELS, MP_OFF_TOTAL);
  if (pid < 0) { notify(FG_NAME ": open GTA VI first"); return log_end(f, 1); }
  uint8_t cur[5];
  if (kernel_proc_copyout(pid, HOOK, cur, 5)) {          /* refused (closing or stopped) or unreadable: nothing to compare with */
    fprintf(f, "the game cannot be read (stat=%d flag=%#lx): not started\n", g_game_stat, g_game_flag);
    notify(FG_NAME ": the game could not be read - frame generation not started"); return log_end(f, 1); }
  if (memcmp(cur, ORIG, 5)) { fprintf(f, "hook in use\n"); notify(FG_NAME ": hook already in use"); return log_end(f, 1); }
  struct mh_state s; memset(&s, 0, sizeof s);
  s.fn_dmsize  = sym(pid, "libkernel.sprx", "sceKernelGetDirectMemorySize");
  s.fn_alloc   = sym(pid, "libkernel.sprx", "sceKernelAllocateDirectMemory");
  s.fn_map     = sym(pid, "libkernel.sprx", "sceKernelMapDirectMemory");
  s.fn_munmap  = sym(pid, "libkernel.sprx", "sceKernelMunmap");
  s.fn_release = sym(pid, "libkernel.sprx", "sceKernelReleaseDirectMemory");
  s.fn_submit  = sym(pid, "libSceAgcDriver.sprx", "sceAgcDriverSubmitDcb");
  s.fn_setflip = kernel_proc_getlong(pid, BASE + 0xa3eb6c0);
#ifdef FSR_RES_TOGGLE
  fsr_res_choose(pid, f);                              /* which FSR sequence: before its memory is asked for */
#endif
#ifdef FSR_DRS
  if (g_drs_available) {
    s.drs_scale = g_fsr_res->pct / 100.0f;
#ifdef FSR_SOLIZ_SHARED
    s.drs_post = FSR_DRS_POST;
#endif
  }
  g_drs_live = g_fsr_res_known ? g_fsr_res->pct : 0;
  fprintf(f, "fsr: DRS %s, launch %d%%, control %s\n", g_drs_auto == 2 ? "Auto50" : g_drs_auto ? "Auto" : "Off", g_drs_live,
          g_drs_available ? "available" : "fixed");
#endif
  s.pipe_kind = want_kind(); s.size = kind_size(s.pipe_kind); s.mode = MODE;
  /* list by pointer: if the last session with it crashed (the marker still exists), switch it off */
  if (g_ib && !access("/data/lpz/ib_em_teste", F_OK)) { g_ib = 0; settings_save(); fprintf(f, "list by pointer: the previous session crashed, switched off\n"); }
  if (g_ib) { FILE *m = fopen("/data/lpz/ib_em_teste", "w"); if (m) fclose(m); } else remove("/data/lpz/ib_em_teste");
  s.use_ib = g_ib; s.margin = 128; s.use_grow = 1;
  fprintf(f, "list by pointer (IB)=%d\n", g_ib);
  s.fn_mmap = sym(pid, "libkernel.sprx", "mmap");
  s.fn_wait = sym(pid, "libSceAgcDriver.sprx", "sceAgcDriverWaitUntilSafeForRendering");
  s.fn_fliprate = MODE == 2 ? sym(pid, "libSceVideoOut.sprx", "sceVideoOutSetFlipRate") : 0;
#ifdef LPZ_FSR
  s.fn_rate_game = s.fn_fliprate;   /* lpz_rate's target, in the state before the game's import can point at the routine */
#endif
  s.fn_flipstatus = sym(pid, "libSceVideoOut.sprx", "sceVideoOutGetFlipStatus");
  s.fn_usleep = sym(pid, "libkernel.sprx", "sceKernelUsleep");
  s.fila_max = g_set.fila; s.fg_on = g_set.fg;
  s.mask_c1 = COMBOS[g_set.c_menu].mask; s.mask_c2 = COMBOS[g_set.c_fg].mask;
  for (int i = 0; i < 2; i++) g_game[i] = kernel_proc_getlong(pid, BASE + 0xE3BEE20 + i * 32);
  uint32_t gst[10] = {0}; kernel_proc_copyout(pid, BASE + 0xE7C6F80, gst, sizeof gst);   /* a refused read is state 0 */
  g_gen = *(uint64_t *)&gst[2]; s.gen_idx = (int32_t)gst[1];
  fprintf(f, "third buffer: state=%u index=%u va=%#lx; our buffers=%u (4th: index %u, va %#lx)\n", gst[0], gst[1], g_gen,
          gst[9], gst[9] == 2 ? gst[1] + 1 : 0, gst[9] == 2 ? g_gen + 0x2000000 : 0);
  if (gst[0] != 2 || !g_gen) { notify(FG_NAME ": start the game with lpz_boot3 loaded"); return log_end(f, 1); }
#if (!defined(LPZ_FSR) || defined(FSR_LPZ13)) && !defined(FOUR_BUF)
  /* boot3 refuses, writing nothing, when the record or the routine's place is another patch's (boot3/main.c, try_patch):
   * the record then holds that patch's bytes, and a 2 there would be taken for a registered third buffer. Ours only with
   * boot3's routine and its call in the game (read only). */
  { uint8_t hc[5] = {0}, cc[16] = {0};
    if (kernel_proc_copyout(pid, CAVE_HOOK, hc, 5) || kernel_proc_copyout(pid, CAVE_ADDR, cc, 16)) {   /* refused: stopped or closing */
      fprintf(f, "third buffer: boot3's routine could not be read (stat=%d flag=%#lx): not started\n", g_game_stat, g_game_flag);
      notify(FG_NAME ": the game could not be read - frame generation not started"); return log_end(f, 1);
    }
    if (memcmp(hc, CAVE_CALL, 5) || memcmp(cc, CAVE_CODE, 16)) {
      fprintf(f, "third buffer: the record says ready, but boot3's routine is not in the game (call %02x%02x%02x%02x%02x, routine %02x %02x %02x %02x): "
                 "the record is not LPZ's, not started\n", hc[0], hc[1], hc[2], hc[3], hc[4], cc[0], cc[1], cc[2], cc[3]);
      notify(FG_NAME ": another game patch uses the memory LPZ needs - frame generation not started"); return log_end(f, 1);
    } }
#endif
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
  lpz_aux_tick(pid, f, 0, gst[1], g_gen);              /* the second video output, read only (above) */
#endif
  /* extra frame: only with the fourth buffer (boot3 of the Private build). Running account of the display in units of 1 refresh (16.67 ms) */
  s.gen_idx2 = -1;
  if (gst[9] == 2) {
    /* off by default: with the GPU at its limit (city), the network run twice made the game late (35 -> 36.6 ms) and made it worse.
     * To test: create /data/lpz/quadro_extra */
    g_gen2 = g_gen + 0x2000000; s.gen_idx2 = (int32_t)gst[1] + 1; s.dbl_on = !access("/data/lpz/quadro_extra", F_OK);
    uint64_t a0 = rd_tsc(); usleep(200000); g_tsc_mhz = (rd_tsc() - a0) / 200000.0;
    s.dbl_ticks = (uint64_t)(16.6667 * 1000.0 * g_tsc_mhz);
    fprintf(f, "extra frame: on (clock %.1f MHz, running account of the display)\n", g_tsc_mhz);
  }
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
  /* SOLIZ Lite: its persistent arena follows the FG sequence inside LPZ's allocation (sl_arena_init); the pool this
   * build cut has the room for it only with the 50% sequence (1080p render, 1440p post chain). */
  int reserve_soliz = FT.images == FT50.images;
#ifdef FSR_DRS
  reserve_soliz |= g_drs_available;
#endif
  if (s.pipe_kind == FSR_MK_PIPE && reserve_soliz) {
    uint64_t displays = g_gen2 ? (64ull << 20) : (32ull << 20);
    uint64_t cap = FSR_POOL_CUT > displays ? FSR_POOL_CUT - displays : 0;
    struct sl_graph sg;
    if (cap > FT50.total && sl_plan(&sg, cap - FT50.total, SL_FG_BYTES)) {
      /* The larger FG sequences and the 50% arena never run concurrently. */
      uint64_t need = FT50.total + sg.size;
#ifdef FSR_SOLIZ_SYNTH
      need = FT50.total + SL_SYNTH_SPAN_OFF(sg) + SL_SYNTH_BYTES;   /* the second uniform page and the synth span behind it */
#endif
      if (need < FT.total) need = FT.total;
      need = (need + 0x1fffffu) & ~0x1fffffull;
      if (need <= cap) {
        s.size = need;
        fprintf(f, "SOLIZ Lite: allocation %llu -> %llu bytes (%u bytes for the persistent arena after the sequence)\n",
                (unsigned long long)kind_size(s.pipe_kind), (unsigned long long)s.size, sg.size);
      } else fprintf(f, "SOLIZ Lite: the persistent arena (%u bytes) does not fit the pool headroom (%llu bytes): left out\n",
                     sg.size, (unsigned long long)(cap > FT.total ? cap - FT.total : 0));
    }
  }
#endif
  if (!s.fn_dmsize || !s.fn_alloc || !s.fn_map || !s.fn_munmap || !s.fn_release || !s.fn_submit || !s.fn_setflip || !s.fn_mmap || !s.fn_wait || !g_game[0] || !g_game[1]) {
    notify(FG_NAME ": unresolved symbol"); return log_end(f, 1);
  }
  /* the memory we borrow must be free: zero, or our own routine left by an earlier start in this game session.
   * Another game patch living there would be overwritten and the game would crash */
  { static uint8_t was[MH_BLOB_MAX], st[0xF00]; int used = 0;
    if (kernel_proc_copyout(pid, MH_BLOB_ADDR, was, sizeof was) || kernel_proc_copyout(pid, MH_STATE_ADDR, st, sizeof st)) { fprintf(f, "failed: read\n"); return log_end(f, 1); }
    _Static_assert(sizeof BLOB <= MH_BLOB_MAX, "blob too large for the free code area");
    if (memcmp(was, BLOB, 20)) for (size_t j = 0; j < sizeof was; j++) used |= was[j];            /* not our routine's first bytes */
#ifdef FSR_DRS
    /* Exclude exactly the value verified in boot3's scale slot. */
    if (g_drs_available) {
      uint8_t *slot = st + offsetof(struct mh_state, drs_scale);
      struct fsr_drs_initial expected = FSR_DRS_INITIAL(g_fsr_res->pct);
      if (memcmp(slot, &expected, sizeof expected)) return log_end(f, 1);
      memset(slot, 0, sizeof expected);
    }
#endif
    if (*(uint64_t *)st != MH_MAGIC) for (size_t j = 0; j < sizeof st; j++) used |= st[j];       /* not our state */
    if (used) { fprintf(f, "code or state area in use by something else\n"); notify(FG_NAME ": another game patch uses the same memory - remove it and restart the game"); return log_end(f, 1); } }
  /* builds everything before touching the game */
  if (kernel_proc_copyin(pid, &s, MH_STATE_ADDR, sizeof s)) { fprintf(f, "failed: state\n"); return log_end(f, 1); }
  int rc = write_code(pid, MH_BLOB_ADDR, BLOB, sizeof BLOB);
  uint8_t chk[16];
  if (rc || kernel_proc_copyout(pid, MH_BLOB_ADDR, chk, 16) || memcmp(chk, BLOB, 16)) { fprintf(f, "failed: blob\n"); notify(FG_NAME ": injection failed"); return log_end(f, 1); }
  uint64_t magic = MH_MAGIC; kernel_proc_copyin(pid, &magic, MH_STATE_ADDR, 8);
  int32_t rel = (int32_t)(MH_BLOB_ADDR - (HOOK + 5));
  uint8_t mine[5] = {0xe8}; memcpy(mine + 1, &rel, 4);
  rc = write_code(pid, HOOK, mine, 5); fprintf(f, "hook rc=%d\n", rc);
  /* controller hook: replaces the scePadReadState pointer in the game's GOT */
  uint64_t pad_orig = kernel_proc_getlong(pid, MH_PAD_GOT), pad_mine = MH_BLOB_ADDR + BLOB_PAD_OFF;
  int pad_rc = -1;
  if (pad_orig && pad_orig != pad_mine) {
    kernel_proc_copyin(pid, &pad_orig, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, fn_padread), 8);
    pad_rc = write_code(pid, MH_PAD_GOT, &pad_mine, 8);
  }
  fprintf(f, "controller: scePadReadState=%#lx hook rc=%d\n", pad_orig, pad_rc);
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
  { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);   /* the controller's diagnostic line counts from here (padfix.h) */
    lpz_pad_diag_start(pad_orig, pad_mine, pad_rc, (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000); }
#endif
#if defined(LPZ_FSR) && defined(AUTO)
  lpz_rate_install(pid, f, s.fn_fliprate);   /* the game's 30 Hz requests held while frame generation runs at 60 Hz */
#endif
#define RD() kernel_proc_copyout(pid, MH_STATE_ADDR, &s, sizeof s)
#define SETI(field, val) do { int32_t _v = (val); kernel_proc_copyin(pid, &_v, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, field), 4); } while (0)
  int i;
  int alive = 1;
  for (i = 0; i < 50; i++) {
    usleep(100000); alive = !RD();
    if (!alive && g_game_paused && g_gone_pid != pid) { alive = 1; i--; continue; }   /* stopped (rest mode): its routine waits too */
    if (!alive || s.stage == 3 || s.stage < 0) break;
  }
  fprintf(f, "allocation: stage=%d fmt=%d rc_alloc=%#x rc_map=%#x va=%#lx stg=%#lx\n", s.stage, s.fmt, s.rc_alloc, s.rc_map, s.va, s.stg);
  if (!alive) {   /* the game's memory can no longer be read: it crashed. Leave it alone (nothing to uninstall in a dead process) */
    fprintf(f, "game gone after %d ms (flip calls seen: %lu)\n", (i + 1) * 100, (unsigned long)s.calls);
    notify(FG_NAME ": the game closed while frame generation was starting"); return log_end(f, 1);
  }
  g_disp_fmt = s.fmt == 24 ? 50u : 56u;
  g_hdr = s.fmt == 24;   /* HDR: the display buffers (the game's and ours) are 2:10:10:10 words, PQ encoded */
  if (g_hdr) fprintf(f, "HDR: 10-bit display buffers (format 24), descriptors as 2_10_10_10\n");
  g_stg = s.stg;
  if (s.stage == 3 && g_stg) {   /* test of the transfer area: 64 bytes there and back */
    uint8_t t1[64], t2[64]; for (int j = 0; j < 64; j++) t1[j] = (uint8_t)(j * 7 + 1);
    int r1 = kernel_proc_copyin(pid, t1, g_stg, 64), r2 = kernel_proc_copyout(pid, g_stg, t2, 64);
    fprintf(f, "transfer test: copyin=%d copyout=%d equal=%d\n", r1, r2, !memcmp(t1, t2, 64));
    if (r1 || r2 || memcmp(t1, t2, 64)) g_stg = 0;
  }
  if (g_guard_msg != -2) fprintf(f, "mode guard: setting up kind %d crashed in the previous session; falling back to mode %d\n", g_guard_msg, g_set.modo);
  guard_set(s.pipe_kind);
  int ok = s.stage == 3 && g_stg ? pipe_upload(pid, f, &s) : 0;
#ifdef LPZ_FSR
  if (ok) fsr_up_install(pid, f);
#endif
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
  if (ok) fsr_soliz_upload(pid, f, &s);   /* builds and uploads SOLIZ's arena into the suffix of LPZ's allocation */
#endif
  /* a start refused with the game still running is not a crash: clear the marker, or the next start would switch this mode off */
  if (!ok && !RD()) { remove(MODE_GUARD); g_guard_on = 0; fprintf(f, "mode guard: start refused cleanly (not a crash), marker cleared\n"); }
  if (ok && MODE == 1) {
    uint32_t mark = 0;
    uint32_t prog = 0, lastprog = 0;
    for (i = 0; i < 60; i++) {
      usleep(100000); RD(); if (s.stage < 0) break;
      kernel_proc_copyout(pid, g_va + MP_OFF_MARK, &prog, 4);
      if (prog != lastprog) { fprintf(f, "  t=%d00ms step done=%#x (pass %d)\n", i + 1, prog, (int)prog - 0x1001); lastprog = prog; }
      kernel_proc_copyout(pid, g_va + MP_OFF_MARK + 64, &mark, 4); if (mark == MH_DONE_VALUE) break;
    }
    fprintf(f, "snapshot: stage=%d rc_submit=%#x marker=%#x after %d00 ms\n", s.stage, s.rc_submit, mark, i + 1);
    if (mark == MH_DONE_VALUE) {
      dump(pid, img_addr(MP_IMG_SNAP0), 960 * 540 * 4, "/data/lpz/mh/entrada0.rgba");
      dump(pid, img_addr(MP_IMG_SNAP1), 960 * 540 * 4, "/data/lpz/mh/entrada1.rgba");
      int fin = 0; for (int q = 0; q < MP_NPASSES; q++) if (MP_PASSES[q].mode == 0) fin = q;
      int last_flow = MP_PASSES[fin].img[2], last_mask = MP_PASSES[fin].img[3];
      dump(pid, img_addr(last_flow), MP_IMAGES[last_flow].w * MP_IMAGES[last_flow].h * 8, "/data/lpz/mh/fluxo.rgba16f");
      dump(pid, img_addr(last_mask), MP_IMAGES[last_mask].w * MP_IMAGES[last_mask].h * 8, "/data/lpz/mh/mascara.rgba16f");
      /* generated frame: 3840x2160 -> 1920x1080 (one pixel in every 2) */
      uint8_t *big = malloc(0x1fe0000); uint32_t *half = malloc(1920 * 1080 * 4);
      if (big && half && !kernel_proc_copyout(pid, g_gen, big, 0x1fe0000)) {
        for (int y = 0; y < 1080; y++) for (int x = 0; x < 1920; x++) {
          uint32_t sx = x * 2, sy = y * 2;
          size_t local = ((sy << 4) & 0x70u) ^ ((sy << 5) & 0xf00u) ^ ((sy << 9) & 0x1000u) ^ ((sy << 8) & 0x4000u) ^
                         ((sx << 2) & 0x0cu) ^ ((sx << 5) & 0x380u) ^ ((sx << 4) & 0x400u) ^ ((sx << 6) & 0x800u) ^ ((sx << 9) & 0xa000u);
          size_t off = ((size_t)(sy / 128) * 30 + sx / 128) * 0x10000 + local;
          half[y * 1920 + x] = *(uint32_t *)(big + off);
        }
        FILE *o = fopen("/data/lpz/mh/gerado.rgba", "wb"); if (o) { fwrite(half, 4, 1920 * 1080, o); fclose(o); }
      }
      fprintf(f, "files saved (flow %dx%d)\n", MP_IMAGES[last_flow].w, MP_IMAGES[last_flow].h);
    }
  } else if (ok && MODE == 2) {
#ifdef AUTO
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
    notify(pf_toast("frame generation ON (60 fps)"));   /* with the menu's shortcuts (padfix.h) */
#else
    notify(FG_NAME ": frame generation ON (60 fps)");
#endif
#else
    notify(FG_NAME ": MihawkGen ON for 30 s");
#endif
    uint64_t lc = 0, lg = 0;
#ifdef AUTO
    /* automatic mode: on until the game closes (the game closing frees everything by itself) */
    int t_switch = 0, t_vg_on = 0; uint64_t gen_switch = 0;
#if defined(LPZ_FSR) && defined(FSR_MENU_IDLE)
    g_fsr_menu_live = 1;                             /* from here on the watches tick the menu too (upinject.h) */
#endif
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_SELFARM)
    /* From here on the log goes through the buffered handle, written out once a second (below): a line on the
     * unbuffered one is a write of its own, and each holds this loop, and with it the menu, for tens of milliseconds
     * (a ladder stage's 90 lines took about 6 s; the reports every 10 s a few tenths, enough to lose a short press).
     * What a second's work wrote is on the disk one second later; the lines after the loop go out with fclose. */
    if (g_fsr_blog) f = g_fsr_blog;
#endif
#if defined(LPZ_FSR) && defined(FSR_LEAN)
#ifdef FSR_SHARP
    g_quality = (struct fsr_quality_budget){0};
    g_budget10 = 75;
    g_ts_last0 = 0;
    g_ts_last_mode = -1;
#endif
    g_monitor = (struct fsr_monitor){0};
    g_health = FSR_WAITING;
    g_compare = (struct fsr_comparison){0};
    g_ab = (struct fsr_ab){0};
    memset(&g_bench, 0, sizeof g_bench);
    g_timings = (struct fsr_timings){0};
    g_measuring = 0;
    fsr_lean_start(f, fsr_lean_now_ms());
#endif
    for (int t = 0; ; t++) {
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_SELFARM)
      fflush(f);
#endif
      for (int q = 0; q < 100; q++) {                /* controller: 100 reads per second */
        usleep(10000);
        if (g_gone_pid == pid) break;                 /* the game is closing: not touched again (LPZ-Framegen c65686d) */
        if (g_game_paused) {                          /* stopped or suspended (rest mode): only its state is asked (6ce95b6) */
#if defined(LPZ_FSR) && defined(FSR_LEAN)
          fsr_lean_discontinuity();
#endif
          int st = lpz_game_state(pid);
          if (st == LPZ_GAME_LEAVING) { g_gone_pid = pid; break; }
          if (st == LPZ_GAME_STOPPED) continue;
          g_game_paused = 0;
        }
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
#ifdef FSR_DRS
        if (g_drs_stopped) continue;  /* no invisible menu capturing controller input */
#endif
        uint32_t b = 0; lpz_pad_read(pid, &b);       /* the buttons and, with the menu open, the taps since (menu_logic.h) */
#else
        uint32_t b = 0; kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_buttons), &b, 4);
#endif
#if defined(LPZ_FSR) && defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED) && defined(FSR_HOOK_COPY)
        fsr_soliz_tick(pid, f);                      /* SOLIZ Lite: the frame's jitter and reset words in the uniform page */
#endif
        struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
        menu_tick(pid, b, (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000, f);
        if (s.stage == 5 && s.pipe_kind >= 1 && s.pipe_kind <= LP_NPIPES && (q & 1) == 0) gpu_time_sample(pid, &s);
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED)
#ifdef FSR_CP_CLEAR
        if (s.stage == 5 && s.pipe_kind == FSR_MK_PIPE && g_lp == &FT) fsr_cp_fresh_sample(pid);   /* every list's fresh/stale record */
#ifdef FSR_SEQ_GATE
        if (s.stage == 5 && s.pipe_kind == FSR_MK_PIPE) fsr_cut_sample(pid);   /* read-only: does the upscaler's input mark cuts (gateinject.h) */
#endif
#endif
#endif
#if defined(LPZ_FSR) && defined(FSR_PROF) && (defined(FSR_LEAN) || (defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED)))
        if (s.stage == 5 && s.pipe_kind == LP_NPIPES && g_lp == &FT) fsr_prof_sample(pid, &s);
#endif
#if defined(LPZ_FSR) && defined(FSR_LEAN)
        fsr_lean_sample(pid, f, t, fsr_lean_now_ms());
#endif
      }
      if (t % 5 == 4) {                               /* on the disk every 5 s: the last lines survive a kernel panic (LPZ-Framegen 3336d4c, 46b5c67) */
        static double sync_max; struct timespec a, b;   /* it holds this loop, and with it the menu: the longest of every 12 */
        clock_gettime(CLOCK_MONOTONIC, &a); fflush(f); fsync(fileno(f)); clock_gettime(CLOCK_MONOTONIC, &b);
        double ms = (b.tv_sec - a.tv_sec) * 1e3 + (b.tv_nsec - a.tv_nsec) / 1e6; if (ms > sync_max) sync_max = ms;
        if (t % 60 == 59) { fprintf(f, "t=%d log: the longest of the last 12 flushes with fsync took %.1f ms\n", t, sync_max); sync_max = 0; }
      }
      if (g_gone_pid == pid) { fprintf(f, "t=%d game closing (stat=%d flag=%#lx): its memory is no longer touched, generated=%lu\n", t, g_game_stat, g_game_flag, s.gen_frames); return log_end(f, 0); }
      { /* the game stopped or suspended (rest mode): everything waits until it runs again (LPZ-Framegen 6ce95b6) */
        static int was_paused, t_calls = -1, still_logged; static uint64_t calls0;
        if (g_game_paused != was_paused) {
          was_paused = g_game_paused;
          fprintf(f, "t=%d game %s (stat=%d flag=%#lx)\n", t, g_game_paused ? "stopped or suspended: paused, its memory is not touched" : "running again: resumed",
                  g_game_stat, g_game_flag);
          t_calls = -1;
        }
        if (g_game_paused) continue;
        if (s.calls != calls0 || t_calls < 0) { calls0 = s.calls; t_calls = t; still_logged = 0; }
        else if (t - t_calls >= 3 && !still_logged) {   /* (t counts iterations of this loop, a second or more each) */
          still_logged = 1; lpz_game_state(pid);
          fprintf(f, "t=%d game: no flip since t=%d (stat=%d flag=%#lx)\n", t, t_calls, g_game_stat, g_game_flag);
        }
      }
#ifdef FSR_DRS
      if (g_drs_stopped) {
        if (find_game() != pid) return log_end(f, 0);
        continue;
      }
#endif
      if (t % 10 == 9) gpu_time_report(f);
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED)
#ifdef FSR_CP_CLEAR
      if (t % 10 == 9 && s.stage == 5 && s.pipe_kind == FSR_MK_PIPE) fsr_cp_fresh_report(pid, f);
#ifdef FSR_SEQ_GATE
      if (t % 10 == 9 && s.stage == 5 && s.pipe_kind == FSR_MK_PIPE && g_lp == &FT) fsr_gate_report(pid, f);
#endif
#ifdef FSR_PAIR_SLOT
      if (t % 10 == 9 && s.stage == 5 && s.pipe_kind == FSR_MK_PIPE && g_lp == &FT) fsr_pair_report(pid, f);
#endif
#else
      if (t % 10 == 9 && s.stage == 5 && s.pipe_kind == FSR_MK_PIPE) fprintf(f, "fsr: copy: fresh copies not counted (FSR_CLEAR=0: no clear, no records)\n");
#endif
#endif
      RD(); ov_update(pid, &s);
      if (s.stage == 5 && want_kind() != s.pipe_kind && !g_menu_open) {   /* only after the menu is closed: no modes in the way */
        guard_set(want_kind());   /* mode change through the menu: tear down and build the other */
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED) && defined(FSR_CP_SELFARM)
        if (s.pipe_kind == FSR_MK_PIPE) fsr_copy_leave(pid, f, t);   /* no block of the copy into memory about to be freed */
#endif
        uint32_t old_kind = s.pipe_kind; int r = pipe_switch(pid, f, &s, want_kind());
        snprintf(g_msg, sizeof g_msg, r ? "  Ready: %s" : "  Switch failed: reverting", MODO_NAME[g_set.modo]);
        if (!r) { static const int K2M[] = {0, 1, 1, 1, 2, 4, 3, 5, 6, 7}; g_set.modo = old_kind <= 9 ? K2M[old_kind] : 1; if (old_kind >= 1 && old_kind <= 3) g_set.fluxo = (int)old_kind - 1;
#ifdef LPZ_FSR
          if (old_kind == 10) { g_set.modo = 8; g_set.preset = preset_guess(); }   /* back to the FSR sequence it came from */
#endif
          pipe_switch(pid, f, &s, old_kind); }
        ui_push(pid);
        RD(); t_switch = t; gen_switch = s.gen_frames;
      }
      if ((g_modo_saved != g_set.modo || g_fluxo_saved != g_set.fluxo) && want_kind() == s.pipe_kind && t - t_switch >= 10 && s.gen_frames > gen_switch + 200) {
        g_modo_saved = g_set.modo; g_fluxo_saved = g_set.fluxo; settings_save(); fprintf(f, "mode %d confirmed and saved\n", g_set.modo);
      }
      if (g_guard_on && t - g_guard_t >= 15 && s.stage == 5 && s.gen_frames + s.solo_frames > g_guard_frames + 300) { remove(MODE_GUARD); g_guard_on = 0; fprintf(f, "mode guard: mode %u ok\n", s.pipe_kind); }
      if (!g_guard_on && g_guard_t < 0) { g_guard_t = t; g_guard_frames = s.gen_frames + s.solo_frames; g_guard_on = 1; }
#ifdef LPZ_FSR
      fsr_rate_tick(pid, f, &s, t);                  /* 60 Hz asked again when a flip takes two refreshes (above) */
      lpz_rate_retry(pid, f, t); lpz_rate_report(f, &s, t);   /* the hook: a late install; what the game asked for */
#endif
      if (t == 30 && g_ib && s.gen_frames + s.solo_frames > 300) { remove("/data/lpz/ib_em_teste"); fprintf(f, "list by pointer: ok\n"); }
      if (!access("/data/lpz/capturar", F_OK)) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
        fsr_lean_discontinuity();
#endif
        remove("/data/lpz/capturar"); capture(pid, f, &s); RD();
      }
#if defined(LPZ_FSR) && defined(FSR_HOOK_MEASURE)
      if (!access("/data/lpz/fsr_stream", F_OK)) { remove("/data/lpz/fsr_stream"); fsr_stream(pid, f, &s); RD(); }
#elif defined(LPZ_FSR) && defined(FSR_HOOK_MARKER)
      if (fsr_marker_poll(pid, f, &s)) RD();
#elif defined(LPZ_FSR) && defined(FSR_HOOK_ACB)
      if (fsr_acb_poll(pid, f, &s)) RD();   /* FSR_HOOK=acb: the ladder a1, a10 (upinject.h) */
#elif defined(LPZ_FSR) && defined(FSR_HOOK_COPY)
      if (fsr_copy_poll(pid, f, &s)) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
        fsr_lean_discontinuity();
#endif
        RD();
      }
#ifdef FSR_CP_FEED
#ifdef FSR_CP_SELFARM
      fsr_copy_tick(pid, f, &s, t, !g_guard_on && g_guard_t >= 0); RD();   /* c6: arms the copy by itself (upinject.h) */
#if defined(FSR_SOLIZ_SHARED) && defined(FSR_PROFILES)
      int live = g_soliz.kit && (g_ca.st == FSR_CA_ARMED || g_ca.st == FSR_CA_HEALTHY);
      if (live != g_soliz_live) {
        g_soliz_live = live;
        if (g_menu_open) ui_push(pid);
      }
#endif
#ifdef FSR_FG_WAIT
#ifdef FSR_DRS
      int fixed_pct = RES_VAL[g_res_boot];
#ifdef FSR_SOLIZ_SHARED
      /* Lab override for comparing the two paths with DRS Auto disabled.
       * Use the same guarded transition and rollback as automatic changes. */
      if (g_drs_available && !g_drs_auto && !access("/data/lpz/fsr_drs_min", F_OK)) fixed_pct = 50;
#endif
      if (!g_ab.phase && !g_drs_auto && g_drs_available && g_drs_live != fixed_pct && !g_drs_failed) {
        drs_switch(pid, f, t, fixed_pct);
        if (g_drs_stopped) continue;
        RD();
      }
#endif
      fsr_fg_hold_tick(pid, f, t);                   /* frame generation off until the copy is armed (gateinject.h) */
#endif
#endif
#endif
#endif
#if defined(LPZ_FSR) && defined(FSR_PROF) && (defined(FSR_LEAN) || (defined(FSR_HOOK_COPY) && defined(FSR_CP_FEED)))
      if (s.stage == 5 && s.pipe_kind == LP_NPIPES && g_lp == &FT) fsr_prof_tick(f);
#endif
      if (!access("/data/lpz/gravar", F_OK)) {
#if defined(LPZ_FSR) && defined(FSR_LEAN)
        fsr_lean_discontinuity();
#endif
        remove("/data/lpz/gravar"); record(pid, f, &s); RD();
      }
      if (t == 20 || (t > 0 && t % 120 == 0)) space_report(f, &s);
#ifdef LPZ_FSR
      if (t == 2 || t == 20 || t == 50 || (t > 0 && t % 120 == 0)) {
#ifdef FSR_LEAN
        fsr_lean_discontinuity();
#endif
        fprintf(f, "t=%d\n", t); fsr_up_watch(pid, f, 700, 1);
      }
#ifdef FSR_DEPTH_HOOK
      if (fsr_depth_tick(pid, f, &s, t)) RD();       /* FSR reads the depth the upscaler is handed (resinject.h) */
#endif
#ifdef FSR_SOLIZ
      /* SOLIZ integration recon (upinject.h): where the game's upscaler writes its result, and which of the input
       * block's words move per frame. Read-only; triggered by /data/lpz/fsr_soliz_recon. */
      if (!access("/data/lpz/fsr_soliz_recon", F_OK)) { remove("/data/lpz/fsr_soliz_recon"); fsr_soliz_recon(pid, f); RD(); }
      /* GPU recon (upinject.h): decodes the game's upscaler command stream for the output descriptor.
       * Read-only; triggered by /data/lpz/fsr_soliz_gpu. */
      if (!access("/data/lpz/fsr_soliz_gpu", F_OK)) { remove("/data/lpz/fsr_soliz_gpu"); fsr_soliz_gpu(pid, f); RD(); }
#endif
      fsr_menu_pay(f);                               /* what a tick inside a scan put off (upinject.h) */
#endif
      if (g_vg_hold && s.stage == 5 && t % 5 == 0 && s.pipe_kind >= 1 && s.pipe_kind <= LP_NPIPES && LP_PIPES[s.pipe_kind - 1]->need_ext) {
        uint64_t a0 = g_ext_addr[0], a1 = g_ext_addr[1], a2 = g_ext_addr[2];
        if (ext_scan(pid, f) && ext_ready() && g_ext_w[0] <= 2580 && g_ext_h[0] <= 1452) {
          int r = (g_ext_addr[0] != a0 || g_ext_addr[1] != a1 || g_ext_addr[2] != a2) ? lsfg_rebuild(pid, f, &s) : 1;
          if (r) { g_vg_hold = 0; apply_live(pid); t_vg_on = t; fprintf(f, "t=%d game vectors ready: frame gen on\n", t);
                   notify(FG_NAME ": ready - frame generation ON"); }
        }
        RD();
      }
#ifdef FSR_DRS
      /* After the first handover the verified descriptors supersede the
       * launch scan. A timed re-scan could reselect an old, larger image. */
      if (g_drs.settle_until) t_vg_on = -1;
#endif
      if (!g_vg_hold && t_vg_on >= 0 && (t == t_vg_on + 30 || t == t_vg_on + 120) && s.stage == 5 && s.pipe_kind >= 1 && s.pipe_kind <= LP_NPIPES && LP_PIPES[s.pipe_kind - 1]->need_ext) {
        uint64_t a0 = g_ext_addr[0], a1 = g_ext_addr[1], a2 = g_ext_addr[2];
        fprintf(f, "t=%d new search for the game's textures\n", t);
        if (ext_scan(pid, f) && (g_ext_addr[0] != a0 || g_ext_addr[1] != a1 || g_ext_addr[2] != a2) && g_ext_w[0] <= 2580 && g_ext_h[0] <= 1452) {
          int r = lsfg_rebuild(pid, f, &s); fprintf(f, "  textures changed: tables and lists rebuilt ok=%d\n", r);
        }
        RD();
      }
      /* depth: the GPU counts, every frame, how many samples of each candidate have content (e[4] the chosen one,
       * e[5] the other). While driving, the game's is full and the other (the menu's) empty; if the chosen one stays empty for 2 s and the
       * other full, switch (tables rebuilt). The one that proves content becomes the preferred one in the following searches. */
      if (!g_vg_hold && s.stage == 5 && s.pipe_kind >= 1 && s.pipe_kind <= LP_NPIPES && LP_PIPES[s.pipe_kind - 1]->need_ext) {
        static int empty, logt = -100; int ei = -1;
        for (uint32_t i = 0; i < g_lp->nimages; i++) if (g_lp->images[i].w == 64 && g_lp->images[i].h == 1 && g_lp->images[i].fmt == 22) ei = (int)i;
        uint32_t mx[6] = {0, 0, 0, 0, 0, 0}, e[6];
        if (ei >= 0) for (int q = 0; q < 12; q++) { if (!kernel_proc_copyout(pid, lp_img_addr(ei), e, 24)) for (int z = 0; z < 6; z++) if (e[z] > mx[z]) mx[z] = e[z]; usleep(3000); }
        uint32_t smp = (mx[0] / 4u) * (mx[1] / 4u);
        if (smp && mx[4] > smp / 5u && !g_dp_good) { g_dp_good = g_ext_addr[1]; fprintf(f, "t=%d depth %#lx has content: locked\n", t, g_dp_good); }
        /* fallback (only if the known one does not exist in this session): switch once to the one with content; once locked, never */
        empty = (!g_dp_good && smp && g_ext_addr[6] && mx[4] < smp / 100u && mx[5] > smp / 20u) ? empty + 1 : 0;
        if (t - logt >= 10) { logt = t; fprintf(f, "t=%d depth: chosen %#lx with content %u, other %#lx with %u (of %u samples), changed %u\n", t, g_ext_addr[1], mx[4], g_ext_addr[6], mx[5], smp, mx[2]); }
        if (empty >= 2) {
          empty = 0;
          uint64_t ta = g_ext_addr[1]; uint32_t tw = g_ext_w[1], th = g_ext_h[1], tsw = g_ext_sw[1], td[8];
          memcpy(td, g_ext_desc[1], sizeof td);
          g_ext_addr[1] = g_ext_addr[6]; g_ext_w[1] = g_ext_w[6]; g_ext_h[1] = g_ext_h[6]; g_ext_sw[1] = g_ext_sw[6]; memcpy(g_ext_desc[1], g_ext_desc[6], sizeof td);
          g_ext_addr[6] = ta; g_ext_w[6] = tw; g_ext_h[6] = th; g_ext_sw[6] = tsw; memcpy(g_ext_desc[6], td, sizeof td);
          int r = lsfg_rebuild(pid, f, &s);
          fprintf(f, "t=%d depth empty (%u of %u): switched to %#lx, rebuilt ok=%d\n", t, mx[4], smp, g_ext_addr[1], r);
        }
      }
      if (find_game() != pid) { fprintf(f, "game closed after %d s, generated=%lu\n", t, s.gen_frames); return log_end(f, 0); }
      RD();
      if (t == 10 || t == 30 || t == 90 || (t > 90 && t % 120 == 0)) pace_report(f, &s);
      if (s.stage == 5) trip_sample(&s);
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
      if (s.stage == 5) lpz_hz_tick(f, &s, t);       /* 120 Hz: a notice (hz120.h) */
      if (t % 2 == 1) lpz_aux_tick(pid, f, t, (uint32_t)s.gen_idx, g_gen);   /* the second video output, on a change */
#ifdef FSR_PADFIX
      { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);   /* the controller's diagnostic line, when due (padfix.h) */
        lpz_pad_diag_tick(pid, f, t, s.calls, (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000); }
#endif
#endif
#if defined(LPZ_FSR) && defined(FSR_LEAN)
      fsr_lean_triggers(f, t);
#ifdef FSR_SHARP
      fsr_sync_ultra(pid, f, t);
#endif
      fsr_lean_tick(pid, f, &s, t, (struct fsr_lean_decision){0});
      if (t % 30 == 0) fsr_lean_report(f, t, fsr_lean_now_ms());
#endif
      if (t % 30 == 0) trip_report(f, t, &s);
      if (t % 30 == 5 && s.pipe_kind >= 1 && g_lp->scr_wave) {    /* the game's scratch register (saved by the list) */
        uint32_t tr = 0xdeadbeef; kernel_proc_copyout(pid, s.va + g_lp->off_mark + 0x100, &tr, 4);
        fprintf(f, "t=%d the game's TMPRING=%#x (ours=%#x)\n", t, tr, g_lp->scr_waves | ((g_lp->scr_wave >> 10) << 12));
      }
      if (t % 60) { if (s.stage < 0) break; lc = s.calls; lg = s.gen_frames; continue; }
#else
    for (int t = 0; t < DUR; t++) {
      sleep(1); RD(); ov_update(pid, &s);
      if (t == 10 || t == 25) pace_report(f, &s);
#endif
      fprintf(f, "t=%2d stage=%d calls/s=%lu generated/s=%lu words=%u skip(space=%lu bad=%lu idx=%lu wait=%lu rc=%#x)\n", t + 1, s.stage,
              s.calls - lc, s.gen_frames - lg, s.last_words, s.skip_space, s.skip_bad, s.skip_idx, s.skip_wait, s.wait_rc);
      lc = s.calls; lg = s.gen_frames;
      if (s.stage < 0) break;
    }
  }
  if (pad_rc == 0) { int r2 = write_code(pid, MH_PAD_GOT, &pad_orig, 8); fprintf(f, "controller restored rc=%d\n", r2); }
#ifdef LPZ_FSR
  lpz_rate_remove(pid, f);
  fsr_up_remove(pid, f);
#endif
  SETI(req_stop, 1);
  for (i = 0; i < 50 && !lpz_game_held(pid); i++) { usleep(100000); RD(); if (s.stage == 9 || s.stage == -1 || s.stage == -2 || s.stage == -4) break; }
  fprintf(f, "flip rate: 60Hz rc=%#x  back to 30Hz rc=%#x\n", s.rc_rate, s.rc_rate_back);
  fprintf(f, "stop: stage=%d munmap=%#x release=%#x generated=%lu\n", s.stage, s.rc_munmap, s.rc_release, s.gen_frames);
  int urc = write_code(pid, HOOK, ORIG, 5);
  int back = !kernel_proc_copyout(pid, HOOK, cur, 5) && !memcmp(cur, ORIG, 5);   /* a refused read is not "original" */
  fprintf(f, "uninstalled rc=%d original=%d\n", urc, back);
  log_end(f, 0);
  notify(MODE == 1 ? FG_NAME ": MihawkGen snapshot ready" : FG_NAME ": MihawkGen OFF");
  return 0;
}

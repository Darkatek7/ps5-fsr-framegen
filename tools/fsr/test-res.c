/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux host test for FSR_RES_PCT=toggle and FSR_DEPTH=hook (tools/fsr/resseq.h, tools/fsr/resinject.h), with stand-ins for
 * the injector around them (the game's memory, LPZ's scan results, the upscaler's published block, the rebuild):
 *   cc -O2 -Wall -Wextra -Werror tools/fsr/test-res.c -o /tmp/test-res && /tmp/test-res
 * What it shows:
 *   fsr_taa2u_pct     the game's own TAA2U::Update -> 0; exactly boot3's patch (lpz/source/boot3/main.c, build_res_fix:
 *                     mov eax, pct / 100.0f, then the tail) for 50, 55 and 60; the patch for 65, 67, another
 *                     float, another tail, another opcode, garbage -> -1
 *   fsr_res_choose    the sequence of what boot3 patched in, its line, the menu's g_res_boot; unknown (the game's own
 *                     code, another scale, unreadable): the 60% sequence set up, g_fsr_res_known 0, a line and a toast
 *   fsr_depth_pick    the hook's depth against the scan's choice and candidates: same, a candidate's index, not among them,
 *                     unusable (not an image, base 0, another format, another size)
 *   fsr_depth_tick    at 50%: three seconds of new calls with the same descriptor, then the switch to the scan's candidate
 *                     with the hook's base (the old choice kept as the other one, tables rebuilt, the scan's preference
 *                     set), said once, then "FSR reads the depth the upscaler is handed"; no call, no count; a new
 *                     descriptor counts again; a switch back not before 30 s; not among the candidates: said, preferred by
 *                     the next scan; unusable: said, nothing changed. At 60%: the same cases only said, nothing changed,
 *                     no preference. Nothing outside the FSR sequence's stage 5, while the scan holds the loop, or before
 *                     a scan chose a depth.
 * With -DFSR_LPZ13 (FSR_LPZ13=1, int30) also, and every check above still holds:
 *   fsr_taa2u_vi      VI-Patch's 1080p (21 bytes: both fields 0x3f000000, then ret) -> 50; its 720p, two different scales,
 *                     0x3f000001, the second store at +0x98, a byte store, no ret, boot3's patch, the game's code -> not 50
 *   both orders       VI-Patch's bytes are not the game's 18 (boot3 leaves them), boot3's are not the game's 21 (VI-Patch's
 *                     check leaves them): neither writes over the other, nothing mixed
 *   fsr_res_choose    VI-Patch's 1080p -> the 50% sequence, said as VI-Patch's, g_res_vi; with the config at 60% the line
 *                     says when 60% applies; 720p and every near miss -> unknown, the 60% sequence, frame generation off,
 *                     the toast that another patch sets the render resolution and names VI-Patch's options
 *   cc -O2 -Wall -Wextra -Werror -DFSR_LPZ13 tools/fsr/test-res.c -o /tmp/test-res13 && /tmp/test-res13
 * lp_ft_select here is a copy of lsfg_build.h's; the real one is run by the build's listlint --res (tools/fsr/build-test.sh),
 * whose lists must equal each sequence's own build word for word.
 */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

static int failed, checks;
#define CHECK(c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "%s:%d: FAILED: %s\n", __FILE__, __LINE__, #c); } } while (0)

/* ---- stand-ins: the sequences, lsfg_build.h's selection, the menu's values */
struct lp_pipe { uint64_t total; int id; };
static const struct lp_pipe FT60 = {222ull << 20, 60}, FT50 = {196ull << 20, 50}, FT55 = {208ull << 20, 55};
static struct lp_pipe FT = {222ull << 20, 60};
static const struct lp_pipe *g_lp = &FT;
#define FSR_RES_TOGGLE
#define FSR_DEPTH_HOOK
#define FSR_HOOK_CALLS
#include "resseq.h"
static const struct fsr_res_seq FSR_RES_SEQ[] = {{60, 2304, 1296, 52, 46656, &FT60}, {50, 1920, 1080, 36, 32400, &FT50}, {55, 2112, 1188, 43, 39072, &FT55}};
static const struct fsr_res_seq *g_fsr_res = &FSR_RES_SEQ[0];
static int g_fsr_res_known;
static int lp_ft_select(int pct) {                     /* lsfg_build.h's */
  for (size_t i = 0; i < sizeof FSR_RES_SEQ / sizeof FSR_RES_SEQ[0]; i++) if (FSR_RES_SEQ[i].pct == pct) { FT = *FSR_RES_SEQ[i].pipe; g_fsr_res = &FSR_RES_SEQ[i]; return 1; }
  return 0;
}
static const int RES_VAL[] = {50, 55, 60, 65, 67};
#define NRES 5
static int g_res_boot = 2;
#ifdef FSR_LPZ13
static int g_res_vi;
#endif
static struct { int res; } g_set = {2};
#define FG_NAME "FSR Framegen"
static char g_toast[256]; static int g_toasts;
static void notify(const char *m) { snprintf(g_toast, sizeof g_toast, "%s", m); g_toasts++; }

/* ---- the game's memory: TAA2U::Update's 18 bytes (and with FSR_LPZ13 the three int3 after them, 21 bytes read) */
#define BASE 0x400000ULL
#ifdef FSR_LPZ13
#define TAA_READ FSR_TAA2U_READ
#else
#define TAA_READ FSR_TAA2U_LEN
#endif
static uint8_t g_taa[21] = {[18] = 0xcc, 0xcc, 0xcc}; static int g_taa_fail;
static int kernel_proc_copyout(pid_t pid, uint64_t addr, void *dst, size_t len) {
  (void)pid;
  if (addr != BASE + FSR_TAA2U_RVA || len != TAA_READ) { fprintf(stderr, "copyout %#lx %zu\n", (unsigned long)addr, len); exit(2); }
  if (g_taa_fail) return -1;
  memcpy(dst, g_taa, len); return 0;
}
/* boot3's build_res_fix (lpz/source/boot3/main.c), the same expression */
static void boot3_patch(uint8_t *b, int pct) {
  float f = pct / 100.0f; uint32_t u; memcpy(&u, &f, 4);
  static const uint8_t tail[13] = {0x89,0x87,0x90,0x00,0x00,0x00, 0x89,0x87,0x94,0x00,0x00,0x00, 0xc3};
  b[0] = 0xb8; memcpy(b + 1, &u, 4); memcpy(b + 5, tail, 13);
}
/* boot3's build_res_fix with FSR_SOLIZ: one 8-byte store, render scale and the 2/3 post chain */
static void soliz_patch(uint8_t *b, int pct) {
  float f = pct / 100.0f, post = 2.0f / 3.0f; uint32_t u, p; memcpy(&u, &f, 4); memcpy(&p, &post, 4);
  static const uint8_t tail[8] = {0x48,0x89,0x87,0x90,0x00,0x00,0x00,0xc3};
  b[0] = 0x48; b[1] = 0xb8; memcpy(b + 2, &u, 4); memcpy(b + 6, &p, 4); memcpy(b + 10, tail, 8);
}

/* ---- the injector's state for the depth tick */
struct mh_state { int stage; uint32_t pipe_kind; };
#define FSR_MK_PIPE 10
static int g_fsr_up = 1, g_vg_hold;
#define NEXT 7
static uint64_t g_ext_addr[NEXT]; static uint32_t g_ext_w[NEXT], g_ext_h[NEXT], g_ext_sw[NEXT], g_ext_desc[NEXT][8];
static struct fsr_dcand g_fsr_dc[64]; static int g_fsr_dcn; static uint64_t g_dp_hook;
struct fsr_pub { uint64_t seq, calls, desc[3]; uint32_t words[3][8]; };
static struct { int ok, desc_ok; uint64_t calls; uint32_t d[8]; } g_up = {1, 1, 0, {0}};
static int fsr_up_read(pid_t pid, struct fsr_pub *p) { (void)pid; memset(p, 0, sizeof *p); p->calls = g_up.calls; return g_up.ok; }
static void fsr_measure_desc(pid_t pid, struct fsr_pub *p) {    /* upinject.h's follows the input block's pointers */
  (void)pid;
  for (int t = 0; t < 3; t++) { p->desc[t] = g_up.desc_ok ? 0x2000000 + 0x100 * (uint64_t)t : 0; memset(p->words[t], 0, 32); }
  if (g_up.desc_ok) memcpy(p->words[1], g_up.d, 32);
}
static int g_rebuilds;
static int lsfg_rebuild(pid_t pid, FILE *f, struct mh_state *s) { (void)pid; (void)f; (void)s; g_rebuilds++; return 1; }
#define FSR_CP_RW (g_fsr_res->w)
#define FSR_CP_RH (g_fsr_res->h)

#include "resinject.h"

/* ---- helpers */
static void mkdesc(uint32_t d[8], uint64_t base, uint32_t w, uint32_t h, uint32_t fmt, uint32_t type, uint32_t extra) {
  memset(d, 0, 32);
  d[0] = (uint32_t)(base >> 8); d[1] = (uint32_t)((base >> 40) & 0xff) | fmt << 20 | ((w - 1) & 3) << 30;
  d[2] = ((w - 1) >> 2) | (h - 1) << 14; d[3] = type << 28 | 9u << 20; d[4] = extra;
}
static char g_log[1 << 16];
static FILE *g_f;
static void log_open(void) { memset(g_log, 0, sizeof g_log); g_f = fmemopen(g_log, sizeof g_log - 1, "w"); }
static const char *log_close(void) { fclose(g_f); return g_log; }
static int count(const char *hay, const char *needle) { int n = 0; for (const char *p = hay; (p = strstr(p, needle)); p++) n++; return n; }

static void test_taa2u(void) {
  float sc; uint8_t b[FSR_TAA2U_LEN];
  memcpy(b, FSR_TAA2U_ORIG, sizeof b); CHECK(fsr_taa2u_pct(b, &sc) == 0 && sc == 0.0f);
  boot3_patch(b, 50); CHECK(fsr_taa2u_pct(b, &sc) == 50 && sc == 0.5f);
  boot3_patch(b, 60); CHECK(fsr_taa2u_pct(b, &sc) == 60 && sc == 0.6f);
  boot3_patch(b, 55); CHECK(fsr_taa2u_pct(b, &sc) == 55 && sc == 0.55f);
  const int other[] = {54, 56, 65, 67, 59, 61, 100, 0};
  for (unsigned i = 0; i < sizeof other / sizeof other[0]; i++) { boot3_patch(b, other[i]); CHECK(fsr_taa2u_pct(b, &sc) == -1); }
  boot3_patch(b, 60); b[1] ^= 1; CHECK(fsr_taa2u_pct(b, &sc) == -1);            /* a float one step off */
  boot3_patch(b, 60); b[17] = 0xcc; CHECK(fsr_taa2u_pct(b, &sc) == -1);         /* another tail */
  boot3_patch(b, 60); b[0] = 0xb9; CHECK(fsr_taa2u_pct(b, &sc) == -1);          /* another register */
  boot3_patch(b, 50); b[8] = 0x88; CHECK(fsr_taa2u_pct(b, &sc) == -1);
  soliz_patch(b, 50); CHECK(fsr_taa2u_pct(b, &sc) == 50 && sc == 0.5f);         /* FSR_SOLIZ: movabs rax, both scales */
  soliz_patch(b, 60); CHECK(fsr_taa2u_pct(b, &sc) == 60 && sc == 0.6f);
  soliz_patch(b, 50); b[10] ^= 1; CHECK(fsr_taa2u_pct(b, &sc) == -1);           /* another tail */
  soliz_patch(b, 50); b[6] ^= 1; CHECK(fsr_taa2u_pct(b, &sc) == -1);            /* another post-chain scale */
  memcpy(b, FSR_TAA2U_ORIG, sizeof b); b[5] ^= 0x10; CHECK(fsr_taa2u_pct(b, &sc) == -1);   /* the game's code, changed */
  memset(b, 0, sizeof b); CHECK(fsr_taa2u_pct(b, &sc) == -1);
  memset(b, 0xff, sizeof b); CHECK(fsr_taa2u_pct(b, &sc) == -1);
  for (int v = 0; v < 256; v++) { memset(b, v, sizeof b); b[0] = 0xb8; CHECK(fsr_taa2u_pct(b, &sc) == -1); }
}

static void choose(int pct_in_game, int fail, int cfg_res) {
  if (pct_in_game == 0) memcpy(g_taa, FSR_TAA2U_ORIG, FSR_TAA2U_LEN); else boot3_patch(g_taa, pct_in_game);
  memset(g_taa + 18, 0xcc, 3);
  g_taa_fail = fail; g_set.res = cfg_res; g_res_boot = cfg_res; g_fsr_res_known = -1; g_fsr_res = &FSR_RES_SEQ[0];
  FT = FT60; g_toasts = 0;
  log_open(); fsr_res_choose(1, g_f); log_close();
}
static void test_choose(void) {
  choose(50, 0, 0);
  CHECK(g_fsr_res_known == 1 && g_fsr_res == &FSR_RES_SEQ[1] && FT.id == 50 && RES_VAL[g_res_boot] == 50 && g_toasts == 0);
  CHECK(!strcmp(g_log, "fsr: res: boot3's TAA2U fix renders the game at 50% (scale 0.50): the 1920x1080 sequence, 196 MiB, "
                       "FSR_MVCHECK 36 of 32400 samples; the config says 50%\n"));
  choose(55, 0, 2);
  CHECK(g_fsr_res_known && FT.id == 55 && RES_VAL[g_res_boot] == 55 && g_toasts == 0);
  CHECK(strstr(g_log, "2112x1188") && strstr(g_log, "43 of 39072"));
  choose(60, 0, 0);   /* the menu changed the file to 50% while the game ran at 60% */
  CHECK(g_fsr_res_known == 1 && g_fsr_res == &FSR_RES_SEQ[0] && FT.id == 60 && RES_VAL[g_res_boot] == 60);
  CHECK(!strcmp(g_log, "fsr: res: boot3's TAA2U fix renders the game at 60% (scale 0.60): the 2304x1296 sequence, 222 MiB, "
                       "FSR_MVCHECK 52 of 46656 samples; the config says 50% (it applies at the next start)\n"));
  choose(0, 0, 2);
  CHECK(g_fsr_res_known == 0 && g_fsr_res == &FSR_RES_SEQ[0] && FT.id == 60 && g_toasts == 1 && strstr(g_toast, "render resolution unknown"));
  CHECK(strstr(g_log, "fsr: res: the game's render resolution is not known: TAA2U::Update is the game's own") && strstr(g_log, "frame generation stays off"));
  choose(67, 0, 2);
  CHECK(g_fsr_res_known == 0 && FT.id == 60 && strstr(g_log, "another scale or another patch there") && strstr(g_log, "scale 0.67"));
  choose(50, 1, 2);
  CHECK(g_fsr_res_known == 0 && FT.id == 60 && strstr(g_log, "the game's code could not be read"));
}

#ifdef FSR_LPZ13
/* VI-Patch's group (src/patches.h, "1080p" / "720p"): mov dword [rdi+0x90], imm; mov dword [rdi+0x94], imm; ret */
static void vi_patch(uint8_t b[21], uint32_t imm90, uint32_t imm94) {
  static const uint8_t f90[6] = {0xc7,0x87,0x90,0x00,0x00,0x00}, f94[6] = {0xc7,0x87,0x94,0x00,0x00,0x00};
  memcpy(b, f90, 6); memcpy(b + 6, &imm90, 4); memcpy(b + 10, f94, 6); memcpy(b + 16, &imm94, 4); b[20] = 0xc3;
}
static void choose_bytes(const uint8_t b[21], int cfg_res) {
  memcpy(g_taa, b, 21); g_taa_fail = 0; g_set.res = cfg_res; g_res_boot = cfg_res; g_fsr_res_known = -1; g_res_vi = -1;
  g_fsr_res = &FSR_RES_SEQ[0]; FT = FT60; g_toasts = 0; g_toast[0] = 0;
  log_open(); fsr_res_choose(1, g_f); log_close();
}
static void test_vi(void) {
  uint8_t b[21], orig21[21]; float sc;
  memcpy(orig21, FSR_TAA2U_ORIG, FSR_TAA2U_LEN); memset(orig21 + 18, 0xcc, 3);
  /* the decoder */
  vi_patch(b, 0x3f000000, 0x3f000000); CHECK(fsr_taa2u_vi(b, &sc) == 50 && sc == 0.5f);
  { float h = 50 / 100.0f; uint32_t u; memcpy(&u, &h, 4); CHECK(u == 0x3f000000); }     /* boot3's float for 50 is VI-Patch's */
  vi_patch(b, 0x3eaaaaab, 0x3eaaaaab); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_OTHER);       /* 720p */
  vi_patch(b, 0x3f000000, 0x3f19999a); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_OTHER);       /* two scales: 0.5, 0.6 */
  vi_patch(b, 0x3f19999a, 0x3f000000); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_OTHER);
  vi_patch(b, 0x3f000001, 0x3f000001); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_OTHER);       /* one float step off */
  vi_patch(b, 0x3f19999a, 0x3f19999a); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_OTHER);       /* 0.6 by VI-Patch's form */
  vi_patch(b, 0x3f000000, 0x3f000000); b[12] = 0x98; CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);   /* the second store at +0x98 */
  vi_patch(b, 0x3f000000, 0x3f000000); b[2] = 0x94; CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);    /* the first at +0x94 */
  vi_patch(b, 0x3f000000, 0x3f000000); b[0] = 0xc6; CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);    /* a byte store */
  vi_patch(b, 0x3f000000, 0x3f000000); b[1] = 0x86; CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);    /* another register */
  vi_patch(b, 0x3f000000, 0x3f000000); b[20] = 0xcc; CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);   /* no ret */
  vi_patch(b, 0x3f000000, 0x3f000000); b[13] = 0x01; CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);   /* a displacement byte */
  memcpy(b, orig21, 21); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);
  boot3_patch(b, 50); memset(b + 18, 0xcc, 3); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);
  memset(b, 0, 21); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT);
  /* both orders: each writer checks the game's own bytes first (boot3 its 18, VI-Patch its 21), so the one that comes
   * second finds the other's and leaves them; nothing is ever half one and half the other */
  vi_patch(b, 0x3f000000, 0x3f000000); CHECK(memcmp(b, FSR_TAA2U_ORIG, FSR_TAA2U_LEN) != 0);
  vi_patch(b, 0x3eaaaaab, 0x3eaaaaab); CHECK(memcmp(b, FSR_TAA2U_ORIG, FSR_TAA2U_LEN) != 0);
  for (int pct = 50; pct <= 67; pct++) { boot3_patch(b, pct); memset(b + 18, 0xcc, 3); CHECK(memcmp(b, orig21, 21) != 0); CHECK(fsr_taa2u_vi(b, &sc) == FSR_VI_NOT); }
  /* fsr_res_choose */
  vi_patch(b, 0x3f000000, 0x3f000000); choose_bytes(b, 0);
  CHECK(g_fsr_res_known == 1 && g_res_vi == 1 && g_fsr_res == &FSR_RES_SEQ[1] && FT.id == 50 && RES_VAL[g_res_boot] == 50 && g_toasts == 0);
  CHECK(!strcmp(g_log, "fsr: res: VI-Patch's 1080p option (the same two fields, the same 0.5) renders the game at 50% (scale 0.50): the "
                       "1920x1080 sequence, 196 MiB, FSR_MVCHECK 36 of 32400 samples; the config says 50%\n"));
  choose_bytes(b, 2);   /* the config says 60%: VI-Patch forces 50%, the menu's row compares against 50 */
  CHECK(g_fsr_res_known == 1 && g_res_vi == 1 && FT.id == 50 && RES_VAL[g_res_boot] == 50 && g_toasts == 0 &&
        strstr(g_log, "the config says 60% (boot3 applies it at a start where it comes before VI-Patch)\n"));
  boot3_patch(b, 50); memset(b + 18, 0xcc, 3); choose_bytes(b, 0);   /* boot3's own 50%: not VI-Patch's */
  CHECK(g_fsr_res_known == 1 && g_res_vi == 0 && FT.id == 50 && strstr(g_log, "boot3's TAA2U fix renders the game at 50%"));
  boot3_patch(b, 60); memset(b + 18, 0xcc, 3); choose_bytes(b, 2);
  CHECK(g_fsr_res_known == 1 && g_res_vi == 0 && FT.id == 60 && g_toasts == 0);
  vi_patch(b, 0x3eaaaaab, 0x3eaaaaab); choose_bytes(b, 2);   /* 720p */
  CHECK(g_fsr_res_known == 0 && g_res_vi == 0 && FT.id == 60 && g_toasts == 1 &&
        strstr(g_log, "VI-Patch's resolution option with another scale (720p is a third)") && strstr(g_log, "frame generation stays off") &&
        !strcmp(g_toast, FG_NAME ": another patch sets the render resolution - frame generation off (VI-Patch: 1080p works, not 720p)"));
  const uint32_t near[][2] = {{0x3f000000, 0x3f19999a}, {0x3f000001, 0x3f000001}, {0x3f19999a, 0x3f19999a}};
  for (unsigned i = 0; i < 3; i++) {
    vi_patch(b, near[i][0], near[i][1]); choose_bytes(b, 0);
    CHECK(g_fsr_res_known == 0 && g_res_vi == 0 && FT.id == 60 && g_toasts == 1 && strstr(g_toast, "another patch sets the render resolution"));
  }
  vi_patch(b, 0x3f000000, 0x3f000000); b[12] = 0x98; choose_bytes(b, 0);   /* the second store elsewhere: not VI-Patch's form */
  CHECK(g_fsr_res_known == 0 && g_res_vi == 0 && FT.id == 60 && strstr(g_log, "another scale or another patch there") &&
        strstr(g_log, "(c7 87 90 00 00 .. 00 3f c3,") && strstr(g_toast, "another patch sets the render resolution"));
  vi_patch(b, 0x3f000000, 0x3f000000); b[20] = 0xcc; choose_bytes(b, 0);
  CHECK(g_fsr_res_known == 0 && FT.id == 60 && strstr(g_toast, "another patch sets the render resolution"));
  memcpy(b, orig21, 21); choose_bytes(b, 2);   /* the game's own code: the old toast */
  CHECK(g_fsr_res_known == 0 && FT.id == 60 && strstr(g_toast, "render resolution unknown"));
  vi_patch(b, 0x3f000000, 0x3f000000); memcpy(g_taa, b, 21); g_taa_fail = 1; g_toasts = 0;   /* unreadable */
  log_open(); fsr_res_choose(1, g_f); log_close(); g_taa_fail = 0;
  CHECK(g_fsr_res_known == 0 && g_res_vi == 0 && FT.id == 60 && strstr(g_log, "could not be read") && strstr(g_toast, "render resolution unknown"));
}
#endif

static void test_pick(void) {
  uint32_t h[8]; struct fsr_dcand c[3];
  const uint64_t A = 0xfb6fdb0000ull, B = 0x105dd80000ull, C = 0x1060000000ull;
  memset(c, 0, sizeof c);
  c[0].base = A; c[0].w = 1920; c[0].h = 1080; c[1].base = B; c[1].w = 1920; c[1].h = 1080; c[2].base = C; c[2].w = 2304; c[2].h = 1296;
  mkdesc(h, B, 1920, 1080, 22, 9, 0); CHECK(fsr_dc_base(h) == B);
  CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == 1);
  CHECK(fsr_depth_pick(h, 1920, 1080, B, c, 3) == FSR_DP_SAME);
  CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 1) == FSR_DP_NONE);
  mkdesc(h, C, 1920, 1080, 22, 9, 0); CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == FSR_DP_NONE);   /* C is there at 2304x1296 */
  mkdesc(h, B, 2304, 1296, 22, 9, 0); CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == FSR_DP_UNUSABLE);
  mkdesc(h, B, 1920, 1080, 29, 9, 0); CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == FSR_DP_UNUSABLE);
  mkdesc(h, B, 1920, 1080, 22, 8, 0); CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == FSR_DP_UNUSABLE);
  mkdesc(h, 0, 1920, 1080, 22, 9, 0); CHECK(fsr_depth_pick(h, 1920, 1080, 0, c, 3) == FSR_DP_UNUSABLE);
  mkdesc(h, B, 1921, 1080, 22, 9, 0); CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == FSR_DP_UNUSABLE);
  /* the base's high byte (d[1] & 0xff) counts */
  mkdesc(h, B | 1ull << 40, 1920, 1080, 22, 9, 0); CHECK(fsr_depth_pick(h, 1920, 1080, A, c, 3) == FSR_DP_NONE);
}

/* the scan's result: A chosen, B and A' (another texture) candidates of the render size */
static void scan(uint64_t chosen, uint32_t w, uint32_t h, const uint64_t *bases, int n) {
  memset(g_ext_addr, 0, sizeof g_ext_addr); memset(g_ext_desc, 0, sizeof g_ext_desc);
  g_fsr_dcn = 0;
  for (int i = 0; i < n; i++) {
    struct fsr_dcand *q = &g_fsr_dc[g_fsr_dcn++];
    q->base = bases[i]; q->w = w; q->h = h; q->sw = 9; q->n = 10 + (uint32_t)i;
    mkdesc(q->d, bases[i], w, h, 22, 9, 0x100 + (uint32_t)i);    /* the scan's descriptor: other words than the hook's */
    if (bases[i] == chosen) { g_ext_addr[1] = chosen; g_ext_w[1] = w; g_ext_h[1] = h; g_ext_sw[1] = 9; memcpy(g_ext_desc[1], q->d, 32); }
  }
}
static int g_t;
static const char *sec(struct mh_state *s, int calls, int *rebuilt) {   /* one second of the main loop */
  g_up.calls += (uint64_t)calls;
  log_open(); int r = fsr_depth_tick(1, g_f, s, g_t++); log_close();
  if (rebuilt) *rebuilt += r;
  return g_log;
}
static void reset_dp(int pct) {
  memset(&g_fsr_dp, 0, sizeof g_fsr_dp); g_fsr_dp.said_r = 1; g_fsr_dp.t_switch = -1000;
  g_dp_hook = 0; g_rebuilds = 0; g_up.ok = 1; g_up.desc_ok = 1; g_up.calls = 100; g_t = 10; g_vg_hold = 0; g_fsr_up = 1;
  g_fsr_res = &FSR_RES_SEQ[pct == 50]; FT = pct == 50 ? FT50 : FT60; g_lp = &FT;
}
static void test_tick50(void) {
  const uint64_t A = 0xfb6fdb0000ull, B = 0x105dd80000ull, C = 0x1060000000ull, bases[] = {A, B};
  struct mh_state s = {5, FSR_MK_PIPE}; int rb = 0; char all[1 << 14] = "";
  reset_dp(50); scan(A, 1920, 1080, bases, 2);
  mkdesc(g_up.d, B, 1920, 1080, 22, 9, 0x77);                  /* the hook's descriptor: B, its own words */
  /* first sight, then two more seconds: nothing yet; the third: the switch */
  CHECK(!sec(&s, 30, &rb)[0] && !sec(&s, 30, &rb)[0] && rb == 0 && g_ext_addr[1] == A);
  const char *l = sec(&s, 30, &rb);
  CHECK(rb == 1 && g_rebuilds == 1 && g_ext_addr[1] == B && g_ext_addr[6] == A && g_dp_hook == B && g_ext_w[1] == 1920 && g_ext_h[1] == 1080);
  CHECK(!memcmp(g_ext_desc[1], g_fsr_dc[1].d, 32) && !memcmp(g_ext_desc[6], g_fsr_dc[0].d, 32));   /* the scan's words for B, A kept */
  CHECK(strstr(l, "t=12 fsr: depth: the upscaler is handed 0x105dd80000, the scan chose 0xfb6fdb0000 (both 1920x1080): FSR reads "
                  "0x105dd80000 from now on (the scan's descriptor, 11 references; against the upscaler's: OTHER WORDS), tables and lists rebuilt ok=1\n") == l);
  /* the next second: said that FSR reads the hook's texture, once; then silent */
  l = sec(&s, 30, &rb);
  CHECK(!strcmp(l, "t=13 fsr: depth: FSR reads the depth the upscaler is handed, 0x105dd80000 1920x1080 (the scan's descriptor and the "
                   "upscaler's: OTHER WORDS)\n"));
  for (int i = 0; i < 20; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(!all[0] && rb == 1);
  /* no call (a menu): no count, nothing said, nothing changed */
  for (int i = 0; i < 5; i++) CHECK(!sec(&s, 0, &rb)[0]);
  /* a rescan chose A again (as without the preference) while the hook hands B: switched back to B at once (B steady, last
   * switch 30 s ago) */
  scan(A, 1920, 1080, bases, 2); g_t = 50;
  l = sec(&s, 30, &rb);
  CHECK(rb == 2 && g_ext_addr[1] == B && strstr(l, "FSR reads 0x105dd80000 from now on"));
  /* the hook now hands A: three new seconds, then a switch to A, but not within 30 s of the last one */
  mkdesc(g_up.d, A, 1920, 1080, 22, 9, 0x55);
  all[0] = 0; for (int i = 0; i < 20; i++) strcat(all, sec(&s, 30, &rb));   /* t=51..70 */
  CHECK(!all[0] && rb == 2 && g_ext_addr[1] == B && g_dp_hook == B);           /* waiting, nothing changed yet */
  all[0] = 0; for (int i = 0; i < 12 && rb == 2; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 3 && g_ext_addr[1] == A && g_ext_addr[6] == B && g_dp_hook == A &&
        strstr(all, "t=80 fsr: depth: the upscaler is handed 0xfb6fdb0000, the scan chose 0x105dd80000"));
  /* the hook's texture not among the candidates: said once, the preference set for the next scan, nothing switched */
  mkdesc(g_up.d, C, 1920, 1080, 22, 9, 0); all[0] = 0;
  for (int i = 0; i < 8; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 3 && g_ext_addr[1] == A && g_dp_hook == C && count(all, "fsr: depth:") == 1 &&
        strstr(all, "the upscaler is handed 0x1060000000 1920x1080, not among the scan's 2 depth candidates of that size: FSR reads "
                    "0xfb6fdb0000 as before (the next scan prefers it)\n"));
  /* unusable (another format): said once, nothing changed, the preference kept */
  mkdesc(g_up.d, B, 1920, 1080, 29, 9, 0); all[0] = 0;
  for (int i = 0; i < 8; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 3 && g_ext_addr[1] == A && g_dp_hook == C && count(all, "fsr: depth:") == 1 &&
        strstr(all, "not a depth of this sequence's 1920x1080: FSR reads 0xfb6fdb0000 as before\n"));
  /* the gates: nothing counted or done */
  mkdesc(g_up.d, B, 1920, 1080, 22, 9, 0);
  struct mh_state s4 = {4, FSR_MK_PIPE}, sk = {5, 9};
  all[0] = 0;
  for (int i = 0; i < 5; i++) strcat(all, sec(&s4, 30, &rb));
  for (int i = 0; i < 5; i++) strcat(all, sec(&sk, 30, &rb));
  g_vg_hold = 1; for (int i = 0; i < 5; i++) strcat(all, sec(&s, 30, &rb)); g_vg_hold = 0;
  g_fsr_up = 0; for (int i = 0; i < 5; i++) strcat(all, sec(&s, 30, &rb)); g_fsr_up = 1;
  g_up.ok = 0; for (int i = 0; i < 5; i++) strcat(all, sec(&s, 30, &rb)); g_up.ok = 1;
  g_up.desc_ok = 0; for (int i = 0; i < 5; i++) strcat(all, sec(&s, 30, &rb)); g_up.desc_ok = 1;
  uint64_t keep = g_ext_addr[1]; g_ext_addr[1] = 0; for (int i = 0; i < 5; i++) strcat(all, sec(&s, 30, &rb)); g_ext_addr[1] = keep;
  g_lp = &FT60; for (int i = 0; i < 5; i++) strcat(all, sec(&s, 30, &rb)); g_lp = &FT;
  CHECK(!all[0] && rb == 3 && g_ext_addr[1] == A);
  /* and after the gates: three seconds again before anything */
  CHECK(!sec(&s, 30, &rb)[0] && !sec(&s, 30, &rb)[0] && rb == 3);
  l = sec(&s, 30, &rb); CHECK(rb == 4 && g_ext_addr[1] == B && strstr(l, "from now on"));
}
static void test_tick60(void) {
  const uint64_t A = 0xfba0000000ull, B = 0x105dd80000ull, C = 0x1060000000ull, bases[] = {A, B};
  struct mh_state s = {5, FSR_MK_PIPE}; int rb = 0; char all[1 << 14] = "";
  /* the scan chose what the hook hands (run 100 at 60%): said once, the same words */
  reset_dp(60); scan(B, 2304, 1296, bases, 2);
  memcpy(g_up.d, g_fsr_dc[1].d, 32);
  for (int i = 0; i < 10; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 0 && g_dp_hook == 0 && count(all, "fsr: depth:") == 1 &&
        strstr(all, "t=12 fsr: depth: FSR reads the depth the upscaler is handed, 0x105dd80000 2304x1296 (the scan's descriptor and the "
                    "upscaler's: the same words)\n"));
  /* the scan chose another candidate: only said, nothing changed, no preference */
  reset_dp(60); scan(A, 2304, 1296, bases, 2); mkdesc(g_up.d, B, 2304, 1296, 22, 9, 0); all[0] = 0;
  for (int i = 0; i < 40; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 0 && g_rebuilds == 0 && g_ext_addr[1] == A && g_ext_addr[6] == 0 && g_dp_hook == 0 && count(all, "fsr: depth:") == 1 &&
        strstr(all, "the upscaler is handed 0x105dd80000, the scan chose 0xfba0000000 (both 2304x1296): left as the scan chose (60%: only said)\n"));
  /* not among the candidates: said without the preference */
  mkdesc(g_up.d, C, 2304, 1296, 22, 9, 0); all[0] = 0;
  for (int i = 0; i < 8; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 0 && g_dp_hook == 0 && strstr(all, "not among the scan's 2 depth candidates of that size: FSR reads 0xfba0000000 as before\n"));
  /* a 50% descriptor at 60%: unusable, said */
  mkdesc(g_up.d, B, 1920, 1080, 22, 9, 0); all[0] = 0;
  for (int i = 0; i < 8; i++) strcat(all, sec(&s, 30, &rb));
  CHECK(rb == 0 && g_ext_addr[1] == A && strstr(all, "0x105dd80000 1920x1080 format 22 sw 9, not a depth of this sequence's 2304x1296"));
}

int main(void) {
  test_taa2u();
  test_choose();
#ifdef FSR_LPZ13
  test_vi();
#endif
  test_pick();
  test_tick50();
  test_tick60();
#ifdef FSR_LPZ13
  printf("res (FSR_RES_PCT=toggle, FSR_DEPTH=hook, FSR_LPZ13=1): %d checks, %d failed\n", checks, failed);
#else
  printf("res (FSR_RES_PCT=toggle, FSR_DEPTH=hook): %d checks, %d failed\n", checks, failed);
#endif
  return failed != 0;
}

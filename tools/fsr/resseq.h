/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR test build, FSR_RES_PCT=toggle and FSR_DEPTH=hook: what the injector, the generated header and the host tests share.
 * No state and no I/O here (resinject.h has those), so that tools/fsr/test-res.c can test it alone.
 *
 * FSR_RES_PCT=toggle (tools/fsr/build-test.sh): one payload with three render sequences at
 * 60% (2304x1296), 55% (2112x1188) and 50% (1920x1080).
 * tools/fsr/restoggle.py writes them into out/fsr/lsfg_pipe_ft_res.h as FT60, FT55 and FT50, with FSR_RES_SEQ, the table below's
 * entries. Which one runs is decided once, at the injector's start, by what boot3 patched into the game: its TAA2U fix
 * (lpz/source/boot3/main.c, g_res_fix) replaces TAA2U::Update() with "mov eax,<scale>; mov [rdi+0x90],eax;
 * mov [rdi+0x94],eax; ret", so the scale the game renders at is in the game's code. The config cannot tell: the menu
 * changes it while the game runs.
 *
 * FSR_DEPTH=hook: FSR's passes read the game's depth through LPZ's texture scan (reference -21). At 60% the scan picks the
 * texture the game hands its upscaler; at 50% it picked another one (run 100). fsr_depth_pick compares the two.
 */
#pragma once
#include <stdint.h>
#include <string.h>

struct lp_pipe;
/* a sequence of FSR_RES_PCT=toggle: the render resolution in percent, the render size (the copy of the game's motion
 * vectors refuses any other), FSR_MVCHECK's threshold and sample count (0 without it), and the sequence */
struct fsr_res_seq { int pct; uint32_t w, h, mv_min, mv_samples; const struct lp_pipe *pipe; };

/* boot3's TAA2U fix (lpz/source/boot3/main.c, g_res_fix and build_res_fix): where, the game's own bytes, the patch's bytes
 * after the scale. tools/fsr/restoggle.py checks them against boot3's source at every toggle build. */
#define FSR_TAA2U_RVA 0x62eadc0u
#define FSR_TAA2U_LEN 18
__attribute__((unused)) static const uint8_t FSR_TAA2U_ORIG[FSR_TAA2U_LEN] = {0xc4,0xe2,0x79,0x18,0x05,0x23,0x0c,0x99,0x03,0xc5,0xf8,0x13,0x87,0x90,0x00,0x00,0x00,0xc3};
__attribute__((unused)) static const uint8_t FSR_TAA2U_TAIL[13] = {0x89,0x87,0x90,0x00,0x00,0x00, 0x89,0x87,0x94,0x00,0x00,0x00, 0xc3};
/* The render resolution boot3's fix makes the game render at: 50, 55 or 60 for exactly the bytes build_res_fix writes for
 * that percentage; 0 for the game's own code (no fix: its own, changing, resolution); -1 for anything else (another
 * scale, another patch). *scale gets the patch's scale (0 when there is none). */
static inline int fsr_taa2u_pct(const uint8_t b[FSR_TAA2U_LEN], float *scale) {
  *scale = 0.0f;
  if (!memcmp(b, FSR_TAA2U_ORIG, FSR_TAA2U_LEN)) return 0;
  /* FSR_SOLIZ builds write the render scale (+0x90) and the post-chain scale (+0x94, the game's 2/3 = 2560x1440) in
   * one 8-byte store: movabs rax, <both>; mov [rdi+0x90], rax; ret (boot3/main.c, build_res_fix). */
  static const uint8_t soliz_tail[8] = {0x48,0x89,0x87,0x90,0x00,0x00,0x00,0xc3};
  uint8_t lo[4];
  if (b[0] == 0xb8 && !memcmp(b + 5, FSR_TAA2U_TAIL, sizeof FSR_TAA2U_TAIL)) memcpy(lo, b + 1, 4);
  else if (b[0] == 0x48 && b[1] == 0xb8 && !memcmp(b + 10, soliz_tail, sizeof soliz_tail)) {
    uint32_t post; memcpy(lo, b + 2, 4); memcpy(&post, b + 6, 4);
    if (post != 0x3f2aaaabu) return -1;                /* 2.0f / 3.0f, as build_res_fix computes it */
  } else return -1;
  memcpy(scale, lo, 4);
  static const int PCT[] = {50, 55, 60};
  for (size_t i = 0; i < sizeof PCT / sizeof PCT[0]; i++) {
    float f = PCT[i] / 100.0f;                         /* as build_res_fix computes it */
    if (!memcmp(&f, lo, 4)) return PCT[i];
  }
  return -1;
}

/* FSR_LPZ13=1: VI-Patch's render resolution options at the same place (github.com/ZiZc3/VI-Patch, src/patches.h, groups
 * "1080p" and "720p", the same bytes at a65de04 and at c6f5ac2 of 2026-12-05; PS Patch System's PPSA38500.xml writes them
 * too, at 0x066eadc0). They replace TAA2U::Update's 18 bytes and the three int3 after it (21 bytes) with
 * "mov dword [rdi+0x90], <scale>; mov dword [rdi+0x94], <scale>; ret": the same two fields boot3's fix writes. VI-Patch
 * writes its group only where all 21 bytes are the game's, boot3 only where its 18 are: whichever comes first stays, and
 * neither writes over the other. Its 1080p scale is 0x3f000000, 0.5f, the float build_res_fix computes for 50: the game
 * renders at 1920x1080 at a 4K output, as with boot3's 50%. 720p is 0x3eaaaaab (a third). */
#define FSR_TAA2U_READ 21                              /* what the injector reads with FSR_LPZ13: VI-Patch's patch is 21 */
__attribute__((unused)) static const uint8_t FSR_TAA2U_PAD[3] = {0xcc,0xcc,0xcc};   /* the game's bytes 18..20 */
__attribute__((unused)) static const uint8_t FSR_VI_F90[6] = {0xc7,0x87,0x90,0x00,0x00,0x00};   /* mov dword [rdi+0x90], imm32 */
__attribute__((unused)) static const uint8_t FSR_VI_F94[6] = {0xc7,0x87,0x94,0x00,0x00,0x00};   /* mov dword [rdi+0x94], imm32 */
enum { FSR_VI_NOT = -2, FSR_VI_OTHER = -1 };
/* 21 bytes at FSR_TAA2U_RVA: 50 for exactly VI-Patch's 1080p (both fields 0.5f); FSR_VI_OTHER for VI-Patch's form with any
 * other scale, or two different ones (720p among them; *scale gets the first field's); FSR_VI_NOT for anything else. */
static inline int fsr_taa2u_vi(const uint8_t b[FSR_TAA2U_READ], float *scale) {
  *scale = 0.0f;
  if (memcmp(b, FSR_VI_F90, 6) || memcmp(b + 10, FSR_VI_F94, 6) || b[20] != 0xc3) return FSR_VI_NOT;
  memcpy(scale, b + 6, 4);
  float half = 50 / 100.0f;                            /* as build_res_fix computes it for 50 */
  if (!memcmp(b + 6, b + 16, 4) && !memcmp(&half, b + 6, 4)) return 50;
  return FSR_VI_OTHER;
}

/* FSR_DEPTH=hook: a depth candidate of LPZ's texture scan (ext_scan in lpz/source/mihawk/main.c keeps every 32_FLOAT one) */
struct fsr_dcand { uint64_t base; uint32_t w, h, sw, n, d[8]; };
static inline uint64_t fsr_dc_base(const uint32_t *d) { return ((uint64_t)d[0] << 8) | ((uint64_t)(d[1] & 0xff) << 40); }
enum { FSR_DP_UNUSABLE = -1, FSR_DP_SAME = -2, FSR_DP_NONE = -3 };
/* hook: the depth descriptor the game handed its upscaler; w, h: this session's render size; chosen: the scan's choice.
 * FSR_DP_UNUSABLE: not an image descriptor of a 32_FLOAT texture of the render size; FSR_DP_SAME: the scan chose that
 * texture; FSR_DP_NONE: another texture, not among the scan's candidates of that size; else the candidate's index. */
static inline int fsr_depth_pick(const uint32_t hook[8], uint32_t w, uint32_t h, uint64_t chosen, const struct fsr_dcand *c, int n) {
  uint32_t hw = ((hook[2] & 0x3fff) << 2 | hook[1] >> 30) + 1, hh = ((hook[2] >> 14) & 0x3fff) + 1, fmt = (hook[1] >> 20) & 0x1ff;
  uint64_t base = fsr_dc_base(hook);
  if (((hook[3] >> 28) & 15) != 9 || !base || fmt != 22 || hw != w || hh != h) return FSR_DP_UNUSABLE;
  if (base == chosen) return FSR_DP_SAME;
  for (int j = 0; j < n; j++) if (c[j].base == base && c[j].w == w && c[j].h == h) return j;
  return FSR_DP_NONE;
}

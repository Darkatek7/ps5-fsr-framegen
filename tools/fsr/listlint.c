/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR test build: the injector's per-frame lists and descriptor tables of the FT sequence, built on the PC by the
 * injector's own code (lpz/source/mihawk/lsfg_build.h, with tdesc/sh/barrier taken out of main.c by listlint.py) and
 * written as JSON for tools/fsr/listlint.py, which checks them. Addresses the console supplies are stand-ins (the
 * values of a run's log); listlint.py names them so that a check can tell the sequence's memory from the game's.
 * Built and run by listlint.py; not part of any payload.
 *   cc -DLPZ_FSR [-DFSR_HOOK_COPY -DFSR_HOOK_ACB -DFSR_HUD_LAYER -DFSR_PROF] -I<generated dir> -I<helpers dir> -Ilpz/source/lsfg
 *      -Ilpz/source/mihawk -Itools/fsr tools/fsr/listlint.c
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include "state.h"
#define NO_LSFG                       /* only the FT sequence (and MG, which lsfg_build.h always includes) */
#define FONT_LEN 98304                /* font_bin.h; listlint.py checks it */
static uint64_t g_va, g_game[2], g_gen;
static int g_hdr;
static uint32_t g_disp_fmt = 56;
static int g_vg_stage = 2;
#include "lint_helpers.h"             /* tdesc, sh, barrier, g_push_at: main.c's text (listlint.py) */
#ifdef FSR_HOOK_ACB
#include "uphook.h"                   /* FSR_HOOK=acb: the ACB area in the mark page, which no list may touch */
#endif
#include "lsfg_build.h"
static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  (void)pid; (void)va; (void)src; (void)len; (void)f; (void)what; return -1;
}

static uint32_t hex(const char *s) { return (uint32_t)strtoul(s, 0, 16); }
static uint64_t hex64(const char *s) { return strtoull(s, 0, 16); }
/* argv: va game0 game1 gen hdr, then "-20" + 8 words ... for each game descriptor set (ext index 0..6), "-44" + 8 words */
int main(int argc, char **argv) {
  if (argc < 6) { fprintf(stderr, "usage: listlint va game0 game1 gen hdr [ext<i> w0..w7 | hook<i> w0..w7]...\n"); return 2; }
  g_va = hex64(argv[1]); g_game[0] = hex64(argv[2]); g_game[1] = hex64(argv[3]); g_gen = hex64(argv[4]);
  g_hdr = atoi(argv[5]); g_disp_fmt = g_hdr ? 50 : 56;
  for (int a = 6; a + 8 < argc; a += 9) {
    uint32_t *d = 0; int e;
    if (sscanf(argv[a], "ext%d", &e) == 1 && e >= 0 && e < NEXT) d = g_ext_desc[e];
    else if (sscanf(argv[a], "hook%d", &e) == 1 && e >= 0 && e < 4) d = g_fsr_hook[e];
    if (!d) { fprintf(stderr, "listlint: %s?\n", argv[a]); return 2; }
    for (int j = 0; j < 8; j++) d[j] = hex(argv[a + 1 + j]);
    if (sscanf(argv[a], "ext%d", &e) == 1) {   /* as ext_scan sets them */
      g_ext_addr[e] = ((uint64_t)d[0] << 8) | ((uint64_t)(d[1] & 0xff) << 40);
      g_ext_w[e] = ((d[2] & 0x3fff) << 2 | d[1] >> 30) + 1; g_ext_h[e] = ((d[2] >> 14) & 0x3fff) + 1;
      g_ext_sw[e] = (d[3] >> 20) & 0x1f; g_ext_fmt[e] = (d[1] >> 20) & 0x1ff;
    }
  }
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: the sequence the injector selects for that render resolution (listlint.py --res) */
#ifndef LISTLINT_RES
#error "listlint.c with FSR_RES_TOGGLE needs -DLISTLINT_RES=60 or 50 (listlint.py --res)"
#endif
  if (!lp_ft_select(LISTLINT_RES)) { fprintf(stderr, "listlint: no sequence for %d%%\n", LISTLINT_RES); return 2; }
#endif
  g_lp = &FT;
  /* as lsfg_upload: the tables (k, h, pass), the lists (k * 3 + h) and the two "game only" lists */
  uint64_t tbl_bytes = 2ULL * LP_NVAR * g_lp->npasses * (uint64_t)g_lp->table_sz;
  uint8_t *tables = calloc(1, tbl_bytes), *streams = calloc(1, 8 * MH_STREAM_SLOT);
  if (!tables || !streams) return 1;
  for (int k = 0; k < 2; k++) for (int h = 0; h < LP_NVAR; h++) for (uint32_t p = 0; p < g_lp->npasses; p++)
    lp_build_table((uint32_t *)(tables + ((uint64_t)(k * LP_NVAR + h) * g_lp->npasses + p) * (uint64_t)g_lp->table_sz), &g_lp->passes[p], k);
  uint32_t words[8], ov[8][3], cap[8][2];
  memset(ov, 0, sizeof ov); memset(cap, 0, sizeof cap);
  for (int k = 0; k < 2; k++) {
    uint32_t ovn;
    for (int h = 0; h < LP_NVAR; h++) { int slot = k * LP_NVAR + h;
      words[slot] = lp_build_stream((uint32_t *)(streams + slot * MH_STREAM_SLOT), k, h, 0, ov[slot], &ovn, cap[slot]); }
    words[6 + k] = lp_build_stream((uint32_t *)(streams + (6 + k) * MH_STREAM_SLOT), k, 0, 1, ov[6 + k], &ovn, cap[6 + k]);
  }
  printf("{\"va\": %lu, \"off_tables\": %lu, \"off_mark\": %lu, \"off_const\": %lu, \"off_stream\": %lu, \"off_ui\": %lu, "
         "\"off_images\": %lu, \"off_scratch\": %lu, \"total\": %lu, \"table_sz\": %d, \"consts_len\": %u, \"code_len\": %u, "
         "\"null_img\": %d, \"stream_slot\": %lu, \"font_len\": %d, \"hdr\": %d, \"game\": [%lu, %lu], \"gen\": %lu,\n",
         g_va, g_lp->off_tables, g_lp->off_mark, g_lp->off_const, g_lp->off_stream, g_lp->off_ui, g_lp->off_images,
         g_lp->off_scratch, g_lp->total, g_lp->table_sz, g_lp->consts_len, g_lp->code_len, g_lp->null_img,
         (unsigned long)MH_STREAM_SLOT, FONT_LEN, g_hdr, g_game[0], g_game[1], g_gen);
  printf("\"kernels\": [");
  for (uint32_t i = 0; i < g_lp->nkernels; i++) { const struct lp_kernel *q = &g_lp->kernels[i];
    printf("%s[%u, %u, %u, %u, %u, %u, %u, %u]", i ? ", " : "", q->off, q->rsrc1, q->rsrc2, q->lx, q->ly, q->lz, q->npush, q->scratch); }
  printf("],\n\"images\": [");
  for (uint32_t i = 0; i < g_lp->nimages; i++) { const struct lp_image *q = &g_lp->images[i];
    printf("%s[%u, %u, %u, %u, %u, %u]", i ? ", " : "", q->off, q->size, q->w, q->h, q->fmt, q->sw); }
  printf("],\n\"passes\": [");
  for (uint32_t i = 0; i < g_lp->npasses; i++) { const struct lp_pass *q = &g_lp->passes[i];
    printf("%s{\"k\": %u, \"mode\": %u, \"cap\": %u, \"gx\": %u, \"gy\": %u, \"type\": \"%.*s\", \"ref\": [", i ? ", " : "",
           q->k, q->mode, q->cap, q->gx, q->gy, q->nbind, q->type);
    for (int j = 0; j < q->nbind; j++) printf("%s%d", j ? ", " : "", q->ref[j]);
    printf("], \"push\": [%u, %u, %u, %u, %u, %u]}", q->push[0], q->push[1], q->push[2], q->push[3], q->push[4], q->push[5]); }
  printf("],\n\"hipatch\": [");
  for (uint32_t i = 0; i < g_lp->nhipatch; i++) printf("%s%u", i ? ", " : "", g_lp->hipatch[i]);
  printf("],\n\"cap_img\": [");
  for (int i = 0; i < 8; i++) printf("%s%d", i ? ", " : "", g_lp->cap_img[i]);
  printf("],\n\"ext\": [");
  for (int e = 0; e < NEXT; e++) printf("%s[%lu, %u, %u]", e ? ", " : "", g_ext_addr[e], g_ext_w[e], g_ext_h[e]);
  printf("],\n\"lists\": [");
  for (int s = 0; s < 8; s++) {
    const uint32_t *w = (const uint32_t *)(streams + s * MH_STREAM_SLOT);
    printf("%s{\"words\": [", s ? ",\n" : "");
    for (uint32_t i = 0; i < words[s]; i++) printf("%s%u", i ? ", " : "", w[i]);
    printf("], \"ov\": [%u, %u, %u], \"cap\": [%u, %u]", ov[s][0], ov[s][1], ov[s][2], cap[s][0], cap[s][1]);
#ifdef FSR_LEAN
    printf(", \"rc\": 0, \"switches\": [");   /* lsfg_upload leaves slot_rc zero for FT */
    if (s < FSR_LEAN_SLOTS) for (unsigned j = 0; j < FSR_LEAN_SWITCHES; j++)
      printf("%s[%u, %u]", j ? ", " : "", g_fsr_lean_switch[s][j].word, g_fsr_lean_switch[s][j].count);
    printf("]");
#endif
    printf("}");
  }
  printf("],\n\"tables\": [");
  for (uint64_t i = 0; i < tbl_bytes / 4; i++) printf("%s%u", i ? ", " : "", ((const uint32_t *)tables)[i]);
  printf("]");
#ifdef FSR_HOOK_ACB
  printf(",\n\"acb\": {\"area\": %llu, \"end\": %llu}", (unsigned long long)FSR_AC_AREA, (unsigned long long)FSR_AC_END);
#endif
#ifdef FSR_HOOK_COPY
  printf(",\n\"copy\": {\"ctl_img\": %d, \"img0\": %d, \"img1\": %d, \"pass0\": %d, \"pass1\": %d, \"end\": %llu, \"cleared\": %llu, \"fresh\": %llu, "
         "\"flip\": %llu, \"caprec\": %llu, \"caplist\": %llu, \"gpu\": %llu, \"feed\": %d}",
         FSR_CP_CTL_IMG, FSR_CP_IMG0, FSR_CP_IMG1, FSR_CP_PASS0, FSR_CP_PASS1, FSR_CP_END, FSR_CP_CLEARED, FSR_CP_FRESH,
         FSR_CP_FLIP, FSR_CP_CAPREC, FSR_CP_CAPLIST, FSR_CP_GPU,
#ifdef FSR_CP_FEED
         1
#else
         0
#endif
  );
#endif
  printf("}\n");
  return 0;
}

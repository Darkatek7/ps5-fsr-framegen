/* LPZ Framegen - modo Lossless (LSFG): monta codigo, tabelas de descritores e listas de comandos
 * a partir das sequencias geradas pelo fg/lsfg/mklsfg.py (shaders do Lossless.dll do jogador).
 * Tres escalas de fluxo (50/65/75% de 4K). Incluido em main.c depois de tdesc/sh/barrier/upload. */
#pragma once
#ifdef NO_LSFG
/* versao de distribuicao: so o MihawkGen (nenhum shader do Lossless.dll no programa). Os outros tipos ficam vazios,
 * e o menu/config nunca os escolhem. */
#include "../lsfg/lsfg_types.h"
static const struct lp_pipe LP50, LP65, LP75, LQ50, LPCAP, VGP, LH50, LG50;
#else
#include "../lsfg/lsfg_pipe_lp50.h"
#include "../lsfg/lsfg_pipe_lp65.h"
#include "../lsfg/lsfg_pipe_lp75.h"
#include "../lsfg/lsfg_pipe_lq50.h"
#include "../lsfg/lsfg_pipe_lpcap.h"
#include "../lsfg/lsfg_pipe_vg.h"
#include "../lsfg/lsfg_pipe_lh50.h"
#include "../lsfg/lsfg_pipe_lg50.h"
#endif
#include "../lsfg/lsfg_pipe_mg.h"
#ifdef LPZ_FSR
/* FSR test build (-DLPZ_FSR -I<out/fsr>): type 10 is the sequence tools/fsr/build-test.sh generates, "modo=fsrteste" */
#include "lsfg_pipe_ft.h"
#ifdef FSR_HOOK_MARKER
#include "uphook.h"   /* tools/fsr: the marker area in the mark page */
#endif
#ifdef FSR_PROF
#ifdef FSR_HOOK_MARKER
#error "FSR_PROF and FSR_HOOK=marker both use the mark page from 0x400"
#endif
#define FSR_PROF_AREA 0x400ULL   /* FSR_PROF=1: the GPU clock after pass i at mark + 0x400 + 8 i (LPZ uses +0..0x217) */
#endif
#ifdef FSR_HOOK_COPY
#include "uphook.h"   /* tools/fsr: the copy's control area */
#include "fsr_copy.h" /* out/fsr, written by tools/fsr/sequence.py: its images and passes */
#endif
#endif
/* tipos: 1..3 = performance 50/65/75%, 4 = qualidade 50% */
static const struct lp_pipe *const LP_PIPES[] = {&LP50, &LP65, &LP75, &LQ50, &LPCAP, &VGP, &LH50, &LG50, &MG   /* 5 captura, 6 vetores do jogo, 7 hibrido, 8 Lossless + Guard */
#ifdef LPZ_FSR
  , &FT
#endif
};
#ifdef LPZ_FSR
#define LP_NPIPES 10  /* 10 = FSR test */
#else
#define LP_NPIPES 9   /* 9 = MihawkGen + Guard */
#endif
#define LP_NVAR 3
static const struct lp_pipe *g_lp = &MG;

static uint64_t lp_img_addr(int i) { return g_va + g_lp->off_images + g_lp->images[i].off; }
static uint64_t g_gen2; static int g_dbl_tbl;   /* 4o buffer de tela (boot3 da Private); 1 = montando as tabelas da lista dupla */
/* texturas do jogo achadas na memoria (-20 vetores de movimento, -21 profundidade): lidas como 32_UINT */
#define NEXT 7   /* 0 vetores, 1 profundidade, 2..5 candidatas a cena sem HUD, 6 a outra candidata a profundidade */
static uint64_t g_ext_addr[NEXT]; static uint32_t g_ext_w[NEXT], g_ext_h[NEXT], g_ext_sw[NEXT], g_ext_desc[NEXT][8], g_ext_fmt[NEXT], g_ext_n[NEXT];
#ifdef LPZ_FSR
static uint32_t g_fsr_var[2][8], g_fsr_var_n[2];
static uint32_t g_fsr_hook[4][8];   /* the descriptors the game gave its upscaler (tools/fsr/upinject.h): -44 motion vectors, -45 depth, -46 and -47 other motion vector descriptors */
#endif
static void lp_image_desc(uint32_t *d, int ref, int k) {
  if (ref == -1) tdesc(d, g_game[1 - k], 3840, 2160, 1, g_disp_fmt, 27);       /* quadro anterior */
  else if (ref == -2) tdesc(d, g_game[k], 3840, 2160, 1, g_disp_fmt, 27);      /* quadro atual */
  else if (ref == -3) tdesc(d, g_dbl_tbl ? g_gen2 : g_gen, 3840, 2160, 1, g_disp_fmt, 27);   /* 3o buffer (quadro gerado); 4o nas tabelas da lista dupla */
  else if (ref <= -20 && ref > -20 - NEXT) {
    int e = -20 - ref;
    if (g_ext_addr[e]) { for (int j = 0; j < 8; j++) d[j] = g_ext_desc[e][j]; }   /* o descritor do proprio jogo (com a compressao) */
    else { const struct lp_image *im = &g_lp->images[g_lp->null_img]; tdesc(d, lp_img_addr(g_lp->null_img), im->w, im->h, 1, 20, im->sw);
#if defined(LPZ_FSR) && defined(FSR_HUD_LAYER)
      /* FSR_HUD=layer (tools/fsr/ffx-hud.patch): no HUD layer found, so every channel select 0: "no HUD" everywhere,
       * whatever the zero image's missing channels would read */
      if (ref == -22 && g_lp == &FT) d[3] &= ~0xfffu;
#endif
    }
  }
#ifdef LPZ_FSR
  else if (ref <= -44 && ref >= -47) {   /* FSR test: a texture as the game handed it to its upscaler */
    const uint32_t *v = g_fsr_hook[-44 - ref];
    if (v[3]) { for (int j = 0; j < 8; j++) d[j] = v[j]; }
    else { const struct lp_image *im = &g_lp->images[g_lp->null_img]; tdesc(d, lp_img_addr(g_lp->null_img), im->w, im->h, 1, 20, im->sw); } }
  else if (ref == -42 || ref == -43) {   /* FSR test: another descriptor the game has for its motion vector texture (ext_scan) */
    const uint32_t *v = g_fsr_var[-42 - ref];
    if (v[3]) { for (int j = 0; j < 8; j++) d[j] = v[j]; }
    else { const struct lp_image *im = &g_lp->images[g_lp->null_img]; tdesc(d, lp_img_addr(g_lp->null_img), im->w, im->h, 1, 20, im->sw); } }
  else if (ref == -41) {   /* FSR test: the game's motion vectors read as plain texels, the descriptor's compression switched off */
    for (int j = 0; j < 8; j++) d[j] = g_ext_desc[0][j];
    d[6] &= ~((1u << 21) | 0xff000000u); d[7] = 0; }
  else if (ref == -40) {   /* FSR test: a texture that reads 1 in every channel: the zero image with all four channel selects "one" */
    const struct lp_image *im = &g_lp->images[g_lp->null_img];
    tdesc(d, lp_img_addr(g_lp->null_img), im->w, im->h, 1, 56, im->sw); d[3] = (d[3] & ~0xfffu) | 0x249u; }
#endif
  else { const struct lp_image *im = &g_lp->images[ref]; uint32_t ly = im->fmt >> 16;   /* camadas nos bits altos do formato */
         uint32_t fmt = im->fmt & 0xffffu;
         if (g_hdr && fmt == 56) {          /* HDR: our colour images are 10-bit like the display buffers (see image_desc in main.c) */
           int cap = 0; for (int j = 0; j < 8; j++) if (g_lp->cap_img[j] && g_lp->cap_img[j] == ref) cap = 1;   /* captures stay 8-bit (read on the PC) */
           if (!cap) fmt = g_disp_fmt;
         }
#ifdef LPZ_FSR
         /* FSR's flow vectors are the first two-channel images here. With the channel selects X, Y, Z, W every store of
          * two values left the second channel 0; with X, Y, 0, 1 it is written (both measured on the console). */
         if (g_lp == &FT && ((fmt >= 14 && fmt <= 19) || (fmt >= 23 && fmt <= 29))) {   /* 8_8_* and 16_16_* */
           tdesc(d, lp_img_addr(ref), im->w, im->h, ly ? ly : 1, fmt, im->sw); d[3] = (d[3] & ~0xfffu) | 0x22cu; return; }
#endif
         tdesc(d, lp_img_addr(ref), im->w, im->h, ly ? ly : 1, fmt, im->sw); }
}
/* layout do RADV: U (uniform) 16 B, P (sampler) 16 B, B (storage buffer) 16 B, T (sampled image) 64 B, I (storage image) 32 B;
 * imagens alinhadas a 32 B */
/* ordem do RADV (radv_descriptor_set.c): duas passadas; na 1a entram as ligacoes com o alinhamento "first"
 * (16 se a ULTIMA ligacao for imagem (32), senao 32), na 2a as outras; cada uma alinhada ao seu tamanho */
static void lp_build_table(uint32_t *t, const struct lp_pass *p, int k) {
  uint32_t at = 0;
  #define LP_ALIGN(c) (((c) == 'T' || (c) == 'I' || (c) == 'S') ? 32u : 16u)
  uint32_t first = p->nbind && LP_ALIGN(p->type[p->nbind - 1]) == 32u ? 16u : 32u;
  for (int pass = 0; pass < 2; pass++)
  for (int i = 0; i < p->nbind; i++) {
    char ty = p->type[i]; int ref = p->ref[i];
    if ((pass == 0) != (LP_ALIGN(ty) == first)) continue;
    if (ty == 'T' || ty == 'I' || ty == 'S') at = (at + 31) & ~31u;
    uint32_t *d = t + at / 4;
    if (ty == 'U') {                                    /* constantes do LSFG (48 bytes cada) */
      uint64_t a = g_va + g_lp->off_const + (uint64_t)(-100 - ref) * 48;
      d[0] = (uint32_t)a; d[1] = (uint32_t)(a >> 32) & 0xffff; d[2] = 48; d[3] = 0x31016facu; at += 16;
#ifdef LPZ_FSR      /* FSR's constant buffers are up to 192 bytes, in consecutive slots: the range runs to the end of the constants */
      if (g_lp == &FT) d[2] = g_lp->consts_len - (uint32_t)(-100 - ref) * 48;
#endif
    } else if (ty == 'B') {                             /* buffer: do menu (texto + fonte) ou uma imagem nossa usada crua */
      uint64_t a = ref >= 0 ? lp_img_addr(ref) : g_va + g_lp->off_ui; uint32_t sz = ref >= 0 ? g_lp->images[ref].size : 4096 + FONT_LEN;
#ifdef LPZ_FSR      /* FSR's counters: a storage buffer in a constant slot, so that it starts with what was uploaded */
      if (ref <= -100) { a = g_va + g_lp->off_const + (uint64_t)(-100 - ref) * 48; sz = 48; }
#endif
      d[0] = (uint32_t)a; d[1] = (uint32_t)(a >> 32) & 0xffff; d[2] = sz; d[3] = 0x31016facu; at += 16;
    } else if (ty == 'P') {                             /* sampler linear: 0 borda preta, 1 borda branca, 2 borda (edge) */
      uint32_t clamp = ref == 2 ? 2u : 6u;
      d[0] = clamp | (clamp << 3) | (clamp << 6);
      d[1] = 0x00fff000u; d[2] = 0x09500000u;
      d[3] = ref == 1 ? (2u << 30) : 0u;                /* BORDER_COLOR_TYPE: 0 preto transparente, 2 branco */
      at += 16;
    } else if (ty == 'T') { lp_image_desc(d, ref, k); for (int j = 8; j < 16; j++) d[j] = 0; at += 64; }
    else if (ty == 'S') {                               /* imagem + sampler juntos (MihawkGen): T# em +0, S# linear/clamp em +0x50 */
      lp_image_desc(d, ref, k); for (int j = 8; j < 20; j++) d[j] = 0;
      d[20] = 0x92u; d[21] = 0x00fff000u; d[22] = 0x09500000u; d[23] = 0; at += 0x60;
    }
    else { lp_image_desc(d, ref, k); at += 32; }
  }
}
static uint32_t *lp_emit(uint32_t *at, const struct lp_pass *p, uint64_t table, uint64_t mk, uint32_t val, const uint32_t *push, int npush) {
  const struct lp_kernel *kk = &g_lp->kernels[p->k];
  uint64_t cva = g_va + kk->off;                         /* codigo no inicio da alocacao */
  uint32_t v[16];
  v[0] = kk->lx; v[1] = kk->ly; v[2] = kk->lz;           at = sh(at, 0xb81c, 3, v);
  v[0] = (uint32_t)(cva >> 8); v[1] = (uint32_t)(cva >> 40); at = sh(at, 0xb830, 2, v);
  v[0] = kk->rsrc1; v[1] = kk->rsrc2;                    at = sh(at, 0xb848, 2, v);
  v[0] = 0; v[1] = 0; v[2] = (uint32_t)table;
  if (kk->scratch) {                                     /* transbordo por buffer: base do scratch nos user SGPRs 0-1 */
    uint64_t sb = g_va + g_lp->off_scratch;
    v[0] = (uint32_t)sb; v[1] = ((uint32_t)(sb >> 32) & 0xffffu) | (1u << 31);   /* SWIZZLE_ENABLE */
  }
  int n = 3; for (int i = 0; i < npush; i++) v[n++] = push[i];
  g_push_at = at + 2 + 3;
  at = sh(at, 0xb900, n, v);
  at[0] = 0xc0000000u | (3u << 16) | (0x15u << 8);
  at[1] = p->gx; at[2] = p->gy; at[3] = 1; at[4] = 0x1u | 0x40u | 0x8000u; at += 5;
  at[0] = 0xc0000000u | (0x46u << 8); at[1] = 0x407u; at += 2;
  return barrier(at, mk, val);
}
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY)
/* FSR_HOOK=copy: the tags of both copy images (struct fsr_cp_gpu.tag) and the GPU clock into a struct fsr_cp_flip */
static uint32_t *gpu_ts(uint32_t *at, uint64_t a);
#ifdef FSR_CP_CLEAR
static uint32_t *fsr_cp_copy64(uint32_t *at, uint64_t from, uint64_t to, uint32_t n) {   /* n 64-bit words, memory -> memory */
  for (uint32_t q = 0; q < n; q++, from += 8, to += 8) {
    at[0] = 0xc0044000u; at[1] = 1u | (5u << 8) | (1u << 16) | (1u << 20);   /* COPY_DATA memory -> memory, 64 bits, confirmed */
    at[2] = (uint32_t)from; at[3] = (uint32_t)(from >> 32); at[4] = (uint32_t)to; at[5] = (uint32_t)(to >> 32); at += 6;
  }
  return at;
}
#endif
static uint32_t *fsr_cp_tags(uint32_t *at, uint64_t ctl, uint64_t rec) {
  for (uint32_t s = 0; s < FSR_CP_NSLOT; s++) {
    uint64_t tag = ctl + FSR_CP_GPU + s * sizeof(struct fsr_cp_gpu) + __builtin_offsetof(struct fsr_cp_gpu, tag), dst = rec + 8 * s;
    at[0] = 0xc0044000u; at[1] = 1u | (5u << 8) | (1u << 16) | (1u << 20);   /* COPY_DATA memory -> memory, 64 bits, confirmed */
    at[2] = (uint32_t)tag; at[3] = (uint32_t)(tag >> 32); at[4] = (uint32_t)dst; at[5] = (uint32_t)(dst >> 32); at += 6;
  }
  return gpu_ts(at, rec + __builtin_offsetof(struct fsr_cp_flip, clock));
}
#endif
/* lista de um quadro: k = buffer atual, h = variante de historico (frame % 3); solo = so contador+menu */
/* relogio da GPU (64 bits) gravado quando o trabalho anterior termina: RELEASE_MEM com DATA_SEL = 3 */
static uint32_t *gpu_ts(uint32_t *at, uint64_t a) {
  at[0] = 0xc0000000u | (6u << 16) | (0x49u << 8); at[1] = (5u << 8) | 20u;
  at[2] = 0x60000000u; at[3] = (uint32_t)a; at[4] = (uint32_t)(a >> 32); at[5] = 0; at[6] = 0; at[7] = 0;
  return at + 8;
}
static uint32_t lp_build_stream(uint32_t *w, int k, int h, int solo, uint32_t *ov, uint32_t *ovn, uint32_t *cap) {
  uint64_t mk = g_va + g_lp->off_mark;
  uint32_t *at = w, v[4], val = 0x1000;
  at = barrier(at, mk, val++);
  if (!solo) at = gpu_ts(at, mk + 0x200);              /* tempo: comeco da nossa lista (o jogo ja terminou o quadro) */
#if defined(LPZ_FSR) && defined(FSR_HOOK_MARKER)
  if (!solo && g_lp == &FT) {   /* FSR_HOOK=marker: the newest upscaler marker done when this list began, into its record */
    uint64_t last = mk + FSR_MK_AREA + FSR_MK_LAST, rec = mk + FSR_MK_AREA + FSR_MK_FLIP + (uint64_t)(k * LP_NVAR + h) * 16;
    at[0] = 0xc0044000u; at[1] = 1u | (5u << 8) | (1u << 16) | (1u << 20);   /* COPY_DATA memory -> memory, 64 bits, confirmed */
    at[2] = (uint32_t)last; at[3] = (uint32_t)(last >> 32); at[4] = (uint32_t)rec; at[5] = (uint32_t)(rec >> 32); at += 6;
    at = gpu_ts(at, rec + 8);
  }
#endif
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY)
  uint64_t cpctl = lp_img_addr(FSR_CP_CTL_IMG);
  if (!solo && g_lp == &FT) {   /* FSR_HOOK=copy: both copy images' tags as this list found them, into its record */
    at = fsr_cp_tags(at, cpctl, cpctl + FSR_CP_FLIP + (uint64_t)(k * LP_NVAR + h) * sizeof(struct fsr_cp_flip));
#ifdef FSR_CP_CLEAR /* and with the tags the list before found after its clear of the copy image: fresh or not (upinject.h) */
    uint64_t fr = cpctl + FSR_CP_FRESH + (uint64_t)(k * LP_NVAR + h) * sizeof(struct fsr_cp_fresh);
    at = fsr_cp_copy64(at, cpctl + FSR_CP_CLEARED, fr, FSR_CP_NSLOT);
    at = fsr_cp_tags(at, cpctl, fr + __builtin_offsetof(struct fsr_cp_fresh, now));
#endif
  }
#endif
  /* ACQUIRE_MEM: invalida os caches escalar (K$, onde ficam as tabelas de descritores), vetorial e GL1,
   * para valer na hora uma tabela refeita pelo injetor (ex.: texturas do jogo achadas depois) */
  at[0] = 0xc0065800u; at[1] = 0; at[2] = 0xffffffffu; at[3] = 0xffffffu; at[4] = 0; at[5] = 0; at[6] = 0xa; at[7] = (1u << 7) | (1u << 8) | (1u << 9); at += 8;
  v[0] = 0; v[1] = 0; v[2] = 0;                         at = sh(at, 0xb810, 3, v);
  v[0] = 0;                                             at = sh(at, 0xb854, 1, v);
  v[0] = 0;                                             at = sh(at, 0xb8a0, 1, v);
  v[0] = 0xffffffffu; v[1] = 0xffffffffu;               at = sh(at, 0xb858, 2, v);
  v[0] = 0; v[1] = 0;                                   at = sh(at, 0xb864, 2, v);
  v[0] = 0; v[1] = 0; v[2] = 0; v[3] = 0;               at = sh(at, 0xb890, 4, v);
  uint64_t save = mk + 0x100;                          /* COMPUTE_TMPRING_SIZE do jogo (guardado e devolvido) */
  if (g_lp->scr_wave && !solo) {
    at[0] = 0xc0044000u; at[1] = 0u | (5u << 8) | (1u << 20); at[2] = 0xb860u >> 2; at[3] = 0;
    at[4] = (uint32_t)save; at[5] = (uint32_t)(save >> 32); at += 6;            /* COPY_DATA registrador -> memoria */
    v[0] = g_lp->scr_waves | ((g_lp->scr_wave >> 10) << 12); at = sh(at, 0xb860, 1, v);
  }
  *ovn = 0; cap[0] = cap[1] = 0; int ts_mid = 0;
  for (uint32_t i = 0; i < g_lp->npasses; i++) {
    const struct lp_pass *p = &g_lp->passes[i];
    if (solo != (p->mode == 4)) continue;
    if (p->mode == 8 && g_vg_stage >= 2) continue;
    if (p->mode == 9 && g_vg_stage < 2) continue;
    if (p->mode >= 5 && p->mode <= 7 && p->mode != 5 + h) continue;
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY)
    if (p->mode == 11) continue;                          /* the copy's passes: only their tables (tools/fsr/upinject.h) */
#endif
    uint64_t table = g_va + g_lp->off_tables + ((uint64_t)(k * LP_NVAR + h) * g_lp->npasses + i) * (uint64_t)g_lp->table_sz;
    static const uint32_t zero3[3] = {0, 0, 0};
    int npush = (int)g_lp->kernels[p->k].npush;           /* overlay: 3 push (valores entram a cada quadro) */
    if (!solo && !ts_mid && p->push[0] == 0xEEEE0001u) { at = gpu_ts(at, mk + 0x208); ts_mid = 1; }   /* tempo: comeco da parte com vetores */
    if (p->cap == 2 && g_lp->xpush) { at = lp_emit(at, p, table, mk, val++, g_lp->xpush + 8 * i, npush); continue; }   /* MihawkGen: push fixos */
    if (p->cap && !cap[0]) cap[0] = (uint32_t)(at - w);              /* comeco da secao de captura */
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY)
    if (p->cap && cap[0] == (uint32_t)(at - w) && g_lp == &FT) {  /* the copies' tags as the capture found them (in the section) */
      at = fsr_cp_tags(at, cpctl, cpctl + FSR_CP_CAPREC);
#ifdef FSR_CP_FEED  /* FSR_MV=copy: and this list's own record from its start, which later lists overwrite: whether a copy
                     * landed while FSR's passes read the copy image (tools/fsr/check-copy.py) */
      for (uint32_t q = 0; q < sizeof(struct fsr_cp_flip) / 8; q++) {
        uint64_t from = cpctl + FSR_CP_FLIP + (uint64_t)(k * LP_NVAR + h) * sizeof(struct fsr_cp_flip) + 8 * q, to = cpctl + FSR_CP_CAPLIST + 8 * q;
        at[0] = 0xc0044000u; at[1] = 1u | (5u << 8) | (1u << 16) | (1u << 20);   /* COPY_DATA memory -> memory, 64 bits, confirmed */
        at[2] = (uint32_t)from; at[3] = (uint32_t)(from >> 32); at[4] = (uint32_t)to; at[5] = (uint32_t)(to >> 32); at += 6;
      }
#endif
    }
#endif
    uint32_t pext[6] = {2560, 1440, 0, 0, 0, 0};
    if (npush > 0 && npush <= 6) for (int j = 0; j < npush; j++) {    /* tamanho da textura do jogo, trocado na hora */
      uint32_t v = p->push[j]; pext[j] = v == 0xEEEE0001u ? g_ext_w[0] : v == 0xEEEE0002u ? g_ext_h[0] : v;
    }
    if (npush == 2 && (p->push[0] & 0xffff0000u) == 0xEEEE0000u) { at = lp_emit(at, p, table, mk, val++, pext, npush); continue; }
    pext[0] = p->push[0] ? p->push[0] : 2560; pext[1] = p->push[1] ? p->push[1] : 1440;   /* push fixo do passe */
    if (npush == 2 && p->ref[0] <= -20 && p->ref[0] >= -21 && !(p->push[0] & 0x80000000u)) {   /* bit 31: push fixo (gravacao) */ int e = -20 - p->ref[0]; if (g_ext_w[e]) { pext[0] = g_ext_w[e]; pext[1] = g_ext_h[e]; } }
    at = lp_emit(at, p, table, mk, val++, npush == 6 ? p->push : npush == 2 ? pext : zero3, npush);   /* boxcopy: 6 push fixos */
    if (p->cap) cap[1] = (uint32_t)(at - w) - cap[0];
#if defined(LPZ_FSR) && defined(FSR_PROF)
    /* FSR_PROF=1: the GPU clock once this pass is done (lp_emit ended with a barrier), at its index: tools/fsr/upinject.h */
    if (!solo && g_lp == &FT && !p->cap) at = gpu_ts(at, mk + FSR_PROF_AREA + 8ull * i);
#endif
    if (npush == 3 && *ovn < 3) ov[(*ovn)++] = (uint32_t)(g_push_at - w);
  }
#if defined(LPZ_FSR) && defined(FSR_HOOK_COPY) && defined(FSR_CP_CLEAR)
  /* FSR_MV=copy: the copy image was cleared by the list's last pass (tools/fsr/sequence.py); the tags now are what the
   * next list compares with: a newer one there means a copy landed after this clear */
  if (!solo && g_lp == &FT) for (uint32_t s = 0; s < FSR_CP_NSLOT; s++)
    at = fsr_cp_copy64(at, cpctl + FSR_CP_GPU + s * sizeof(struct fsr_cp_gpu) + __builtin_offsetof(struct fsr_cp_gpu, tag), cpctl + FSR_CP_CLEARED + 8 * s, 1);
#endif
  if (!solo) at = gpu_ts(at, mk + 0x210);              /* tempo: fim da nossa lista */
  if (g_lp->scr_wave && !solo) {                       /* LOAD_SH_REG: devolve o valor do jogo */
    at[0] = 0xc0035f00u; at[1] = (uint32_t)save; at[2] = (uint32_t)(save >> 32); at[3] = (0xb860u - 0xb000u) >> 2; at[4] = 1; at += 5;
  }
  return (uint32_t)(at - w);
}

/* ---- quadro extra (Private): lista dupla do MihawkGen ----
 * Quando o jogo atrasa, a tela precisaria repetir um quadro. A lista dupla gera DOIS: a rede roda com t = 1/3 (saida
 * no 3o buffer) e de novo com t = 2/3 (saida no 4o). A piramide (down/pool) e feita uma vez so. O Guard final (que
 * supoe t = 1/2) e a captura ficam de fora; o resto (HUD/menu nos quadros reais, profundidade salva) segue igual.
 * Tabelas: as normais (h = 0) e, para os passes que escrevem no quadro gerado, copias com o 4o buffer
 * (em va + MH_OFF_DBL_TABLES + (k * npasses + i) * table_sz). */
static int lp_binds(const struct lp_pass *p, int ref) { for (int j = 0; j < p->nbind; j++) if (p->ref[j] == ref) return 1; return 0; }
static int lp_t_slot(const struct lp_pass *p, uint32_t i) {    /* posicao do t no push fixo (-1: o passe nao usa t) */
  if (p->cap != 2 || !g_lp->xpush) return -1;
  const uint32_t *x = g_lp->xpush + 8 * i; uint32_t np = g_lp->kernels[p->k].npush;
  if (np == 6 && x[3] == 0x3f000000u) return 3;        /* prep de cada nivel: [w, h, primeiro, t, razao, raio] */
  if (np == 7 && x[5] == 0x3f000000u) return 5;        /* final: [W, H, WW, WH, escala, t, 0] */
  return -1;
}
static uint32_t *lp_emit_t(uint32_t *at, const struct lp_pass *p, uint32_t i, uint64_t table, uint64_t mk, uint32_t val, float t) {
  uint32_t x[8]; for (int j = 0; j < 8; j++) x[j] = g_lp->xpush[8 * i + j];
  int ts = lp_t_slot(p, i); if (ts >= 0) memcpy(&x[ts], &t, 4);
  return lp_emit(at, p, table, mk, val, x, (int)g_lp->kernels[p->k].npush);
}
static uint32_t lp_build_dbl(uint32_t *w, int k, uint32_t *ov) {
  uint64_t mk = g_va + g_lp->off_mark;
  uint32_t *at = w, v[4], val = 0x1000;
  if (!g_lp->xpush) return 0;
  uint32_t first_t = g_lp->npasses, last_net = 0;      /* rede: do 1o passe com t ate o ultimo com push fixo */
  for (uint32_t i = 0; i < g_lp->npasses; i++) { const struct lp_pass *p = &g_lp->passes[i];
    if (p->mode == 4) continue;
    if (lp_t_slot(p, i) >= 0 && i < first_t) first_t = i;
    if (p->cap == 2) last_net = i; }
  if (first_t >= g_lp->npasses || last_net < first_t) return 0;
  at = barrier(at, mk, val++);
  at = gpu_ts(at, mk + 0x200);
  at[0] = 0xc0065800u; at[1] = 0; at[2] = 0xffffffffu; at[3] = 0xffffffu; at[4] = 0; at[5] = 0; at[6] = 0xa; at[7] = (1u << 7) | (1u << 8) | (1u << 9); at += 8;
  v[0] = 0; v[1] = 0; v[2] = 0;                         at = sh(at, 0xb810, 3, v);
  v[0] = 0;                                             at = sh(at, 0xb854, 1, v);
  v[0] = 0;                                             at = sh(at, 0xb8a0, 1, v);
  v[0] = 0xffffffffu; v[1] = 0xffffffffu;               at = sh(at, 0xb858, 2, v);
  v[0] = 0; v[1] = 0;                                   at = sh(at, 0xb864, 2, v);
  v[0] = 0; v[1] = 0; v[2] = 0; v[3] = 0;               at = sh(at, 0xb890, 4, v);
  uint64_t save = mk + 0x100;
  if (g_lp->scr_wave) {
    at[0] = 0xc0044000u; at[1] = 0u | (5u << 8) | (1u << 20); at[2] = 0xb860u >> 2; at[3] = 0;
    at[4] = (uint32_t)save; at[5] = (uint32_t)(save >> 32); at += 6;
    v[0] = g_lp->scr_waves | ((g_lp->scr_wave >> 10) << 12); at = sh(at, 0xb860, 1, v);
  }
  uint32_t ovn = 0;
  for (int j = 0; j < 4; j++) ov[j] = 0;
  #define TBL(i)  (g_va + g_lp->off_tables + ((uint64_t)(k * LP_NVAR) * g_lp->npasses + (i)) * (uint64_t)g_lp->table_sz)
  #define TBL4(i) (g_va + MH_OFF_DBL_TABLES + ((uint64_t)k * g_lp->npasses + (i)) * (uint64_t)g_lp->table_sz)
  for (uint32_t i = 0; i < g_lp->npasses; i++) {
    const struct lp_pass *p = &g_lp->passes[i];
    if (p->mode == 4) continue;                          /* so contador+menu (lista "so o jogo") */
    if (p->mode == 8 && g_vg_stage >= 2) continue;
    if (p->mode == 9 && g_vg_stage < 2) continue;
    if (p->mode >= 5 && p->mode <= 7 && p->mode != 5) continue;
    if (p->cap == 1) continue;                            /* captura (diagnostico) */
    int npush = (int)g_lp->kernels[p->k].npush;
    if (p->push[0] == 0xEEEE0001u && lp_binds(p, -3)) continue;   /* Guard final: supoe t = 1/2 */
    if (p->cap == 2) {                                   /* rede e piramide */
      if (i < first_t) { at = lp_emit(at, p, TBL(i), mk, val++, g_lp->xpush + 8 * i, npush); continue; }
      at = lp_emit_t(at, p, i, TBL(i), mk, val++, 1.0f / 3.0f);
      if (i == last_net)                                 /* a rede inteira de novo, t = 2/3, saida no 4o buffer */
        for (uint32_t j = first_t; j <= last_net; j++) { const struct lp_pass *q = &g_lp->passes[j];
          if (q->mode == 4 || q->cap != 2) continue;
          at = lp_emit_t(at, q, j, lp_binds(q, -3) ? TBL4(j) : TBL(j), mk, val++, 2.0f / 3.0f); }
      continue;
    }
    uint32_t pext[6] = {2560, 1440, 0, 0, 0, 0};
    const uint32_t *pp = p->push;
    if (npush == 2) {
      for (int j = 0; j < 2; j++) { uint32_t x = p->push[j]; pext[j] = x == 0xEEEE0001u ? g_ext_w[0] : x == 0xEEEE0002u ? g_ext_h[0] : x; }
      if ((p->push[0] & 0xffff0000u) != 0xEEEE0000u) {
        pext[0] = p->push[0] ? p->push[0] : 2560; pext[1] = p->push[1] ? p->push[1] : 1440;
        if (p->ref[0] <= -20 && p->ref[0] >= -21 && !(p->push[0] & 0x80000000u)) { int e = -20 - p->ref[0]; if (g_ext_w[e]) { pext[0] = g_ext_w[e]; pext[1] = g_ext_h[e]; } }
      }
      pp = pext;
    } else if (npush != 6) { static const uint32_t z3[3] = {0, 0, 0}; pp = z3; }
    for (int copy = 0; copy < (lp_binds(p, -3) ? 2 : 1); copy++) {   /* HUD/menu do quadro gerado: nos dois */
      at = lp_emit(at, p, copy ? TBL4(i) : TBL(i), mk, val++, pp, npush);
      if (npush == 3 && ovn < 4) ov[ovn++] = (uint32_t)(g_push_at - w);
    }
  }
  #undef TBL
  #undef TBL4
  at = gpu_ts(at, mk + 0x210);
  if (g_lp->scr_wave) { at[0] = 0xc0035f00u; at[1] = (uint32_t)save; at[2] = (uint32_t)(save >> 32); at[3] = (0xb860u - 0xb000u) >> 2; at[4] = 1; at += 5; }
  return (uint32_t)(at - w);
}
/* monta e envia as tabelas com o 4o buffer e as 2 listas duplas; publica no estado (0 se nao ha 4o buffer) */
static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what);
static int lp_dbl_setup(pid_t pid, FILE *f, struct mh_state *s) {
  s->dbl_words[0] = s->dbl_words[1] = 0; memset(s->dbl_ov, 0, sizeof s->dbl_ov);
  if (!g_gen2 || !g_lp->xpush) return 0;
  uint64_t tb = 2ULL * g_lp->npasses * g_lp->table_sz;
  if (MH_OFF_DBL_TABLES + tb > g_lp->off_images || MH_OFF_DBL < g_lp->off_ui + 4096 + FONT_LEN) { fprintf(f, "quadro extra: sem espaco na alocacao\n"); return 0; }
  uint8_t *tables = calloc(1, tb), *streams = calloc(1, 2 * MH_DBL_SLOT);
  if (!tables || !streams) { free(tables); free(streams); return 0; }
  g_dbl_tbl = 1;
  for (int k = 0; k < 2; k++) for (uint32_t p = 0; p < g_lp->npasses; p++)
    lp_build_table((uint32_t *)(tables + ((uint64_t)k * g_lp->npasses + p) * g_lp->table_sz), &g_lp->passes[p], k);
  g_dbl_tbl = 0;
  uint32_t wds[2];
  for (int k = 0; k < 2; k++) wds[k] = lp_build_dbl((uint32_t *)(streams + k * MH_DBL_SLOT), k, s->dbl_ov[k]);
  int ok = wds[0] && wds[1] && wds[0] * 4 <= MH_DBL_SLOT && wds[1] * 4 <= MH_DBL_SLOT &&
           upload(pid, g_va + MH_OFF_DBL_TABLES, tables, tb, f, "tabelas4") == 0 &&
           upload(pid, g_va + MH_OFF_DBL, streams, 2 * MH_DBL_SLOT, f, "duplas") == 0;
  free(tables); free(streams);
  fprintf(f, "quadro extra: listas duplas %u %u palavras ok=%d\n", wds[0], wds[1], ok);
  if (!ok) return 0;
  s->dbl_words[0] = wds[0]; s->dbl_words[1] = wds[1]; s->off_dbl = MH_OFF_DBL;
  return 1;
}

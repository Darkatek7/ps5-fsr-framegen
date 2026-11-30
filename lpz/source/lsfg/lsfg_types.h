/* LPZ Framegen - tipos das sequencias do LSFG (lsfg_pipe_*.h, gerados pelo mklsfg.py) */
#pragma once
#include <stdint.h>
struct lp_kernel { uint32_t off, rsrc1, rsrc2, lx, ly, lz, npush, scratch; };   /* scratch: bytes por wave */
struct lp_image { uint32_t off, size, w, h, fmt, sw; };   /* sw: 27 tiled, 0 linear */
struct lp_pass { uint8_t k, mode, nbind, cap;   /* cap: passe da secao de captura */ uint16_t gx, gy; char type[16]; int16_t ref[16]; uint32_t push[6]; };
struct lp_pipe {
  const struct lp_kernel *kernels; const struct lp_image *images; const struct lp_pass *passes;
  const uint32_t *hipatch; const unsigned char *consts; const unsigned char *code;
  uint32_t nkernels, nimages, npasses, nhipatch, consts_len, code_len;
  uint64_t off_tables, off_mark, off_const, off_stream, off_ui, off_images, total;
  int flow_w, flow_h, null_img, nvar, table_sz, flow_pct;
  uint64_t off_scratch; uint32_t scr_waves, scr_wave, quality;   /* transbordo por buffer (modo qualidade) */
  int cap_img[8], cap_w, cap_h, cap_x, cap_y, need_ext;
  /* MihawkGen + Guard: push fixos por passe (8 dwords, passes com cap = 2) e dados iniciais (pesos da rede) */
  const uint32_t *xpush; const unsigned char *init; uint32_t init_len; int init_img;   /* need_ext: usa as texturas do jogo (-20/-21) */   /* anterior, atual, gerado, vetores do jogo, profundidade do jogo */                   /* captura: anterior, atual, gerado (0 = sem) */
};

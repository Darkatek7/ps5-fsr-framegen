/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include "resseq.h"
#include "../../lpz/source/mihawk/state.h"

/* Only the render scale changes during play. The ordinary build broadcasts it
 * to both fields. The shared SOLIZ build keeps the post chain at 1440p. */
#define FSR_DRS_ADDR (MH_STATE_ADDR + __builtin_offsetof(struct mh_state, drs_scale))
#ifdef FSR_SOLIZ_SHARED
#define FSR_DRS_POST (2.0f / 3.0f)
_Static_assert(MH_STATE_ADDR + __builtin_offsetof(struct mh_state, drs_post) == FSR_DRS_ADDR + 4, "scale pair");
struct fsr_drs_initial { float render, post; };
#define FSR_DRS_INITIAL(pct) { (pct) / 100.0f, FSR_DRS_POST }
#else
struct fsr_drs_initial { float render; };
#define FSR_DRS_INITIAL(pct) { (pct) / 100.0f }
#endif
_Static_assert((FSR_DRS_ADDR & 3) == 0 &&
               FSR_DRS_ADDR + sizeof(struct fsr_drs_initial) <= MH_STATE_ADDR + 0xd00,
               "scale outside state");
static inline void fsr_drs_source(uint8_t buf[FSR_TAA2U_LEN], uint64_t base) {
  int32_t rel = (int32_t)(FSR_DRS_ADDR - (base + FSR_TAA2U_RVA + 9));
  memcpy(buf, FSR_TAA2U_ORIG, FSR_TAA2U_LEN);
#ifdef FSR_SOLIZ_SHARED
  /* Load both floats into xmm0 in place of the scalar broadcast. Retain the
   * original store, instruction boundary and RIP-relative displacement. */
  static const uint8_t load_pair[5] = {0x90, 0xc5, 0xfa, 0x7e, 0x05};
  memcpy(buf, load_pair, sizeof load_pair);
#endif
  memcpy(buf + 5, &rel, sizeof rel);
}
static inline int fsr_drs_pct(float scale) {
  for (int pct = 50; pct <= 60; pct += 5)
    if (scale == pct / 100.0f) return pct;
  return 0;
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include "resseq.h"

/* One window is roughly a second of real game frames. Ignore solitary stalls.
 * A failed upward probe doubles the delay before trying that size again. */
struct fsr_drs {
  double sum;
  unsigned short_flips, long_flips, uneven;
  unsigned frames, late, slow, fast, backoff;
  uint64_t settle_until, raised;
};
static inline void fsr_drs_reset(struct fsr_drs *d) {
  d->short_flips = d->long_flips = d->uneven = 0;
  d->frames = d->late = d->slow = d->fast = 0;
  d->sum = 0;
}
static inline void fsr_drs_changed(struct fsr_drs *d, uint64_t now, int up) {
  fsr_drs_reset(d);
  if (!up && d->raised && now - d->raised < 20000) {
    if (d->backoff < 3) d->backoff++;
  } else if (!up) d->backoff = 0;
  d->raised = up ? now : 0;
  d->settle_until = now + 5000;
}
static inline int fsr_drs_feed(struct fsr_drs *d, uint64_t now, double ms, int pct, int ceiling, uint64_t flips) {
  if (now < d->settle_until || !(ms > 0 && ms < 100) || (ceiling != 55 && ceiling != 60) ||
      (pct != 50 && pct != 55 && pct != 60) || pct > ceiling) {
    fsr_drs_reset(d);
    return 0;
  }
  d->short_flips += flips == 1;
  d->long_flips += flips == 3;
  d->uneven += flips != 2;
  d->sum += ms;
  d->late += ms > 34.5;
  if (++d->frames < 30) return 0;
  int burst = d->short_flips >= 3 && d->long_flips >= 3 && d->sum >= 34.2 * d->frames;
  d->slow = (burst || (d->sum >= 35.0 * d->frames && d->late * 2 >= d->frames)) ? d->slow + 1 : 0;
  d->fast = d->sum <= 33.65 * d->frames && d->late <= 2 && d->uneven <= 2 ? d->fast + 1 : 0;
  d->short_flips = d->long_flips = d->uneven = 0;
  d->frames = d->late = 0;
  d->sum = 0;
  if (pct > 50 && d->slow >= 3) return pct - 5;
  if (pct < ceiling && d->fast >= (15u << d->backoff)) return pct + 5;
  return 0;
}

/* The direct mode skips the experimental intermediate resolution. Never
 * raise above the launch ceiling, including when switching modes at 55%. */
static inline int fsr_drs_target(int mode, int want, int current, int ceiling) {
  if (mode == 2 && want == 55 && ceiling == 60) return current == 60 ? 50 : 60;
  return want;
}

/* A coherent pair from the same upscaler call is required for every change. */
static inline int fsr_drs_inputs(const uint32_t *motion, const uint32_t *depth, const struct fsr_res_seq *r) {
  unsigned w = ((motion[2] & 0x3fff) << 2 | motion[1] >> 30) + 1;
  unsigned h = ((motion[2] >> 14) & 0x3fff) + 1;
  return w == r->w && h == r->h && (motion[3] >> 28) == 9 && ((motion[1] >> 20) & 511) == 29 &&
         fsr_dc_base(motion) && fsr_dc_base(motion) != fsr_dc_base(depth) &&
         fsr_depth_pick(depth, w, h, fsr_dc_base(depth), NULL, 0) == FSR_DP_SAME;
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include <stdint.h>

/* Two 15-second legs per mode, in ABBA order. Keep the saved GPU choice
 * independent of the test. Exclude one second of valid samples per leg. */
struct fsr_leg {
  unsigned n, late, uneven, gpu_n;
  double elapsed, gpu_sum, peak;
};
struct fsr_ab {
  struct fsr_leg leg[2];
  unsigned phase, complete;
  double warm, elapsed;
};
static inline unsigned fsr_ab_b(const struct fsr_ab *a) {
  return a->phase == 2 || a->phase == 3;
}
static inline void fsr_ab_gpu(struct fsr_ab *a, double ms) {
  if (!a->phase || a->warm < 1000 || !(ms > 0 && ms < 100)) return;
  struct fsr_leg *r = a->leg + fsr_ab_b(a);
  r->gpu_sum += ms;
  r->gpu_n++;
}
static inline int fsr_ab_feed(struct fsr_ab *a, double ms, uint64_t flips) {
  if (!a->phase || !(ms > 0 && ms < 200)) return 0;
  if (a->warm < 1000) { a->warm += ms; return 0; }
  struct fsr_leg *r = a->leg + fsr_ab_b(a);
  r->n++;
  r->elapsed += ms;
  r->late += ms > 34.5;
  r->uneven += flips != 2;
  if (ms > r->peak) r->peak = ms;
  a->elapsed += ms;
  if (a->elapsed < 15000) return 0;
  a->warm = a->elapsed = 0;
  if (++a->phase == 5) { a->phase = 0; a->complete = 1; }
  return 1;
}

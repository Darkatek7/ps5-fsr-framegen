/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include <stdint.h>

/* Elapsed time of the frame-generation list, in 100 MHz GPU ticks. Use completed
 * lists only. The existing Full/Slim policy separately watches game pacing. */
struct fsr_quality_budget {
  uint64_t last, sum, resume;
  unsigned samples, streak;
  int paused, reduced;
  unsigned night_streak;
  unsigned budget10, heavy, smooth, retries, retry_after, trial;
};

/* The budget is a target for optional work, not an estimate of GPU
 * idle time. Back off failed quality trials only within this game. */
static inline void fsr_budget_window(struct fsr_quality_budget *q, int pressure, int steady) {
  if (!q->budget10) q->budget10 = 75;
  if (q->retry_after) q->retry_after--;
  if (q->trial) q->trial--;
  q->heavy = pressure ? q->heavy + 1 : 0;
  q->smooth = steady ? q->smooth + 1 : 0;
  if (q->heavy >= 2 && q->budget10 > 55) {
    if (q->trial && q->retries < 3) q->retries++;
    q->budget10 -= 5;
    q->retry_after = 8u << q->retries;
    q->trial = q->heavy = 0;
  } else if (!q->retry_after && q->smooth >= 8 && q->budget10 < 75) {
    q->budget10 += 5;
    q->trial = 8;
    q->smooth = 0;
  } else if (q->smooth >= 30 && q->budget10 == 75) q->retries = 0;
}
static inline void fsr_quality_pause(struct fsr_quality_budget *q) {
  q->paused = q->reduced = 1;
  q->samples = q->streak = q->night_streak = 0;
  q->sum = 0;
  q->resume = q->last + 1000000000ull;
}
static inline void fsr_quality_sample(struct fsr_quality_budget *q, uint64_t start, uint64_t cost, int slim, int eligible) {
  const uint64_t ms = 100000;
  if (start == q->last && start) return;
  if (!eligible || !start || !cost || cost >= 100 * ms || start <= q->last || start - q->last >= 200 * ms) {
    q->samples = q->streak = q->night_streak = 0;
    q->sum = 0;
    if (start < q->last) q->resume = 0;
  }
  q->last = start;
  if (!eligible || !start || !cost || cost >= 100 * ms) return;
  if (slim) {
    q->reduced = q->paused = 1;
    if (q->resume < start + 3000 * ms) q->resume = start + 3000 * ms;
    q->samples = q->streak = q->night_streak = 0;
    q->sum = 0;
    return;
  }
  q->sum += cost;
  if (++q->samples < 16) return;
  uint64_t mean = q->sum / q->samples;
  q->sum = q->samples = 0;
  /* Shed only Auto night lighting first. The other Auto fixes retain
   * their independent thresholds and forced On always wins. */
  uint64_t cap = (q->budget10 ? q->budget10 : 75) * ms / 10;
  int night = q->reduced ? mean + 13*ms/10 <= cap && !q->paused : mean + 7*ms/10 >= cap;
  q->night_streak = night ? q->night_streak + 1 : 0;
  if (q->night_streak >= (q->reduced ? 4u : 2u)) {
    q->reduced = !q->reduced;
    q->night_streak = 0;
  }
  /* Two costly windows to shed work. Six light windows and a cooldown to retry. */
  int qualifying = q->paused ? mean + 15*ms/10 <= cap : mean >= cap;
  q->streak = qualifying ? q->streak + 1 : 0;
  if (!q->paused && q->streak >= 2) {
    fsr_quality_pause(q);
  } else if (q->paused && q->streak >= 6 && start >= q->resume) {
    q->paused = 0;
    q->streak = 0;
  }
}

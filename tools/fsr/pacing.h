/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include <stdint.h>

/* The existing limiter accepts a count of pending display flips. Start at
 * three, try two only when the queue is actually deep and pacing is steady. */
struct fsr_queue_policy {
  unsigned frames, late, uneven, deep, waits, steady, cooldown;
  unsigned short_mask, long_mask, delay_mask, jitter_mask, retries, stable_low;
  double elapsed;
  int low;
};

static inline void fsr_queue_reset(struct fsr_queue_policy *q) {
  *q = (struct fsr_queue_policy){.low = q->low, .cooldown = q->cooldown, .retries = q->retries, .stable_low = q->stable_low};
}

static inline int fsr_queue_limit(const struct fsr_queue_policy *q) {
  return q->low ? 2 : 3;
}

/* Return the requested limit on a transition, otherwise zero. The limiter
 * wait belongs to the previous submission, which precedes this interval. */
static inline int fsr_queue_feed(struct fsr_queue_policy *q, double ms, uint64_t flips,
                                 unsigned pending, unsigned wait_us) {
  if (!(ms > 0 && ms < 200) || flips > 6 || pending > 16 || wait_us > 40000) {
    fsr_queue_reset(q);
    return 0;
  }
  q->frames++;
  q->elapsed += ms;
  q->late += ms > 34.5;
  q->uneven += flips != 2;
  q->deep += pending >= 3;
  q->waits += wait_us >= 4000;
  int timeout = wait_us >= 40000;
  /* Keep a rolling eight intervals across window boundaries. Two short
   * and two long intervals are enough to abandon the shallow queue. */
  unsigned a = q->short_mask = ((q->short_mask << 1) | (flips == 1)) & 255;
  unsigned b = q->long_mask = ((q->long_mask << 1) | (flips == 3)) & 255;
  unsigned late = q->delay_mask = ((q->delay_mask << 1) | (ms >= 38.0)) & 255;
  // Four moderately late, uneven intervals can straddle two windows
  // without any individual stall reaching the hard fallback threshold.
  unsigned jitter = q->jitter_mask = ((q->jitter_mask << 1) | (ms > 34.5 && flips != 2)) & 4095;
  int burst = q->low && (__builtin_popcount(jitter) >= 4 || ((a & (a-1)) && (b & (b-1))) || __builtin_popcount(late) >= 6);
  if (q->frames < 30 && !timeout && !burst) return 0;
  int old = q->low;
  if (q->low) {
    if (timeout || burst || q->uneven >= 4 || q->late >= 8 || q->waits >= 5 || q->elapsed >= 30 * 34.2) {
      q->low = 0;
      q->cooldown = 8u << q->retries;
      if (q->retries < 2) q->retries++;
      q->stable_low = 0;
    } else if (++q->stable_low >= 30) {
      // A sustained successful trial retires the session's retry penalty.
      q->retries = q->stable_low = 0;
    }
  } else if (q->cooldown) {
    if (!timeout) q->cooldown--;
  } else if (!timeout && q->elapsed <= 30 * 33.7 && q->late <= 3 &&
             q->uneven <= 1 && q->waits == 0 && q->deep >= 3) {
    if (++q->steady == 3) q->low = 1;
  } else {
    q->steady = 0;
  }
  unsigned steady = q->steady;
  fsr_queue_reset(q);
  if (old != q->low) return fsr_queue_limit(q);
  q->short_mask = a; q->long_mask = b; q->delay_mask = late; q->jitter_mask = jitter;
  q->steady = steady;
  return 0;
}

/* A missing capture or an isolated lost flip does not change policy. Only
 * request the coarse flow path when new stale records keep arriving. */
static inline int fsr_coarse_flow(int enabled, int active, uint64_t now, uint64_t fresh,
                                  int new_stale) {
  if (!enabled || !fresh || now < fresh || now - fresh < 150) return 0;
  return active || new_stale;
}

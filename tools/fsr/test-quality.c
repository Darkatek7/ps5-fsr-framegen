/* SPDX-License-Identifier: GPL-3.0-or-later */
/* cc -std=c11 -O2 -Wall -Wextra -Werror tools/fsr/test-quality.c -o /tmp/test-quality && /tmp/test-quality */
#include <assert.h>
#include <stdio.h>
#include "qualitypolicy.h"
#include "frame_stats.h"

static struct fsr_quality_budget q;
static uint64_t stamp;
static void samples(int n, int tenths, int slim, int eligible) {
  while (n-- > 0) {
    stamp += 3333333;
    fsr_quality_sample(&q, stamp, 10000u * tenths, slim, eligible);
  }
}
int main(void) {
  struct fsr_timings r = {0};
  struct fsr_bench b = {.running = 1};
  assert(fsr_stats_word(&r) == 3);
  assert(!fsr_record_frame(&r, &b, 200, 0));
  for (int i = 0; i < 300; i++) {
    assert(!fsr_record_frame(&r, &b, i < 3 ? 50 : 30, 0));
    fsr_record_gpu(&r, &b, 5.5);
    if (i == 98) assert(!(fsr_stats_word(&r) >> 22));
  }
  assert(fsr_stats_word(&r) == (3u | (55u << 2) | (300u << 12) | (200u << 22)));
  for (int i = 0; i < 50; i++) fsr_record_frame(&r, &b, 30, FSR_TIER_ULTRA);
  while (!b.done) fsr_record_frame(&r, &b, 30, FSR_TIER_SLIM);
  assert(!b.running && b.elapsed == 60000 && b.n == 1998 && b.slim == 1648 && b.ultra == 50 && b.late == 3);
  assert(b.gpu_n == 300 && b.gpu_sum == 1650 && b.low > 30.30 && b.low < 30.31);
  assert((fsr_stats_word(&r) >> 22) == 333 && fsr_tenths(150) == 0);
  assert(b.low01 == 20 && b.spikes == 3 && b.peak == 50 && b.gpu_peak == 5.5);
  fsr_bench_gate(&b, 1, UINT32_MAX-1, UINT32_MAX-1);
  fsr_bench_gate(&b, 1, 2, 1);
  assert(b.lists == 4 && b.accepted == 3);
  fsr_bench_gate(&b, 1, 5, 6);
  fsr_bench_gate(&b, 0, 0, 0);
  fsr_bench_gate(&b, 1, 40, 35);
  assert(b.gaps == 1 && b.lists == 4 && b.accepted == 3);
  assert(!fsr_tail_fps(b.frames,999,1000));
  float odd[101] = {50, 30};
  assert(fsr_low_fps(odd, 100) == 20 && fsr_low_fps(odd, 101) == 25);
  fsr_record_gpu(&r, &b, 100);
  fsr_record_frame(&r, &b, 33, 1);
  assert(b.n == 1998 && b.gpu_n == 300);
  samples(32, 68, 0, 1);
  assert(q.reduced && !q.paused);
  samples(63, 62, 0, 1);
  assert(q.reduced);
  samples(1, 62, 0, 1);
  assert(!q.reduced);
  samples(31, 75, 0, 1);
  assert(!q.paused);
  fsr_quality_sample(&q, stamp, 750000, 0, 1);
  assert(!q.paused && q.samples == 15);
  samples(1, 75, 0, 1);
  assert(q.paused);
  samples(16 * 18, 60, 0, 1);
  assert(q.paused);
  samples(16, 60, 0, 1);
  assert(!q.paused);
  samples(32, 74, 0, 1);
  assert(!q.paused);
  samples(31, 78, 0, 1);
  samples(1, 78, 0, 0);
  samples(31, 78, 0, 1);
  assert(!q.paused);
  stamp += 20000000;
  samples(1, 78, 0, 1);
  assert(!q.paused && q.samples == 1);
  samples(1, 51, 1, 1);
  assert(q.paused);
  samples(96, 61, 0, 1);
  assert(q.paused);
  samples(95, 55, 0, 1);
  assert(q.paused);
  samples(1, 55, 0, 1);
  assert(!q.paused);
  q = (struct fsr_quality_budget){0};
  for (int i=0; i<8; i++) fsr_budget_window(&q,1,0);
  assert(q.budget10 == 55 && q.retry_after == 8);
  samples(32, 56, 0, 1);
  assert(q.paused);
  for (int i=0; i<8; i++) fsr_budget_window(&q,0,1);
  assert(q.budget10 == 60 && q.trial);
  fsr_budget_window(&q,1,0); fsr_budget_window(&q,1,0);
  assert(q.budget10 == 55 && q.retry_after == 16 && q.retries == 1);
  for (int i=0; i<80; i++) fsr_budget_window(&q,0,1);
  assert(q.budget10 == 75 && !q.retries);
  puts("1% lows, benchmark, Stats, GPU tiers, cooldown, gaps and recovery OK");
}

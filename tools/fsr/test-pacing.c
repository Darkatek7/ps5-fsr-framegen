/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <assert.h>
#include <stdio.h>
#include "pacing.h"
#include "compare.h"
#include "frame_stats.h"

static void steady(struct fsr_queue_policy *q, unsigned count, unsigned depth) {
  while (count--) assert(!fsr_queue_feed(q, 33.3, 2, depth, 0));
}

static void test_queue(void) {
  struct fsr_queue_policy q = {0};
  assert(fsr_queue_limit(&q) == 3);
  steady(&q, 180, 2);   /* a shallow queue cannot gain from a lower limit */
  steady(&q, 89, 3);
  fsr_queue_reset(&q);  /* entering the menu breaks the streak */
  steady(&q, 89, 3);
  assert(!fsr_queue_feed(&q, 200, 2, 3, 0));
  steady(&q, 89, 3);
  assert(!fsr_queue_feed(&q, 33, UINT64_MAX, 3, 0));
  steady(&q, 89, 3);
  assert(fsr_queue_feed(&q, 33.3, 2, 3, 0) == 2);
  assert(fsr_queue_limit(&q) == 2);
  steady(&q, 29, 2);
  assert(!fsr_queue_feed(&q, 52, 3, 2, 0)); /* one hitch */
  steady(&q, 26, 2);
  for (int i = 0; i < 3; i++) assert(!fsr_queue_feed(&q, 33.3, i % 2 ? 3 : 1, 2, 0));
  assert(fsr_queue_feed(&q, 33.3, 3, 2, 0) == 3);
  steady(&q, 8 * 30 + 89, 3);
  assert(fsr_queue_feed(&q, 33.3, 2, 3, 0) == 2);
  assert(fsr_queue_feed(&q, 33.3, 2, 4, 40000) == 3);
  assert(q.cooldown == 16 && q.retries == 2);
  q = (struct fsr_queue_policy){.low = 1};
  for (int i = 0; i < 10; i++) {
    int hitch = !(i%3);
    assert(fsr_queue_feed(&q, hitch ? 35 : 33, hitch ? 3 : 2, 2, 0) == (i == 9 ? 3 : 0));
  }
  q = (struct fsr_queue_policy){.low = 1, .retries = 2};
  steady(&q, 900, 2);
  assert(q.low && !q.retries);
  q = (struct fsr_queue_policy){.low = 1};
  steady(&q, 28, 2);
  for (int i = 0; i < 4; i++)
    assert(fsr_queue_feed(&q, 33.3, i%2 ? 3 : 1, 2, 0) == (i == 3 ? 3 : 0));
  for (unsigned i = 0; i < 2; i++) {
    q = (struct fsr_queue_policy){.low = 1};
    for (unsigned j = 0; j < 30; j++) {
      int limit = fsr_queue_feed(&q, i ? 37 : 33.3, 2, 3, i ? 0 : 4500);
      assert(limit == (j == 29 ? 3 : 0));
    }
  }
}

static void test_scale(void) {
  struct fsr_bench b = {.done = 1, .n = 1600, .elapsed = 60000, .late = 1300};
  assert(fsr_scale_hint(&b, 60) == 55 && fsr_scale_hint(&b, 55) == 50);
  assert(!fsr_scale_hint(&b, 50) && !fsr_scale_hint(&b, 67));
  b.mixed = 1;
  assert(!fsr_scale_hint(&b, 60));
  b.mixed = 0;
  b.elapsed = 59000;
  assert(!fsr_scale_hint(&b, 60));
  b.elapsed = 60000;
  b.late = 479;
  assert(!fsr_scale_hint(&b, 60));
  b.late = 600;
  b.n = 1799;
  assert(!fsr_scale_hint(&b, 60));
  b.n = 1600;
  b.done = 0;
  assert(!fsr_scale_hint(&b, 60));
}

static void test_flip_timing(void) {
  struct fsr_bench b = {.done=1, .n=1800, .elapsed=60000};
  struct fsr_monitor m = {0};
  struct fsr_timings r = {0};
  /* Alternating snapshots of a populated queue at the 60 Hz boundary. */
  for (int i=0; i<1800; i++) {
    int a = i & 1;
    unsigned flips = a ? 1 : 3;
    double ms = a ? 32.5 : 34.2;
    enum fsr_flip_sample sample = fsr_classify_flips(60, ms, flips, a ? 16.7 : 50.1,
                                                      3, a ? 3 : 4, a ? 4 : 3, a ? 0 : 500);
    assert(sample == FSR_FLIP_PHASE);
    fsr_bench_pacing(&b, flips, 3, a ? 0 : 500, ms, sample);
    fsr_monitor_sample(&m, ms, fsr_policy_flips(sample, flips), &r);
  }
  assert(m.state == FSR_OK && b.uneven==1800 && b.phase_crossings==1800 && !fsr_pacing_flags(&b));
  assert(b.timed_flips==1800 && fsr_tune(&b)==TUNE_KEEP);
  assert(fsr_classify_flips(0,32,1,16.7,3,3,4,0)==FSR_FLIP_UNKNOWN);
  assert(fsr_classify_flips(120,32,1,16.7,3,3,4,0)==FSR_FLIP_UNKNOWN);
  assert(fsr_classify_flips(60,32,1,0,3,3,4,0)==FSR_FLIP_UNKNOWN);
  assert(fsr_classify_flips(60,32,1,19,3,3,4,0)==FSR_FLIP_UNKNOWN);
  assert(fsr_classify_flips(60,32,1,16.7,2,3,4,0)==FSR_FLIP_PHASE);
  assert(fsr_classify_flips(60,32,1,16.7,3,2,4,0)==FSR_FLIP_PHASE);
  assert(fsr_classify_flips(60,32,1,16.7,3,3,4,4000)==FSR_FLIP_PHASE);
  assert(fsr_classify_flips(60,39,3,50.1,3,4,3,0)==FSR_FLIP_PHASE);
  assert(fsr_classify_flips(60,32,1,16.7,0,4,4,0)==FSR_FLIP_PHASE);
  assert(fsr_classify_flips(60,32,2,33.4,0,4,4,0)==FSR_FLIP_TIMED);
  assert(fsr_classify_flips(60,32,1,50.1,0,4,4,0)==FSR_FLIP_DELAY);
  assert(fsr_classify_flips(60,32,1,33.4,3,3,4,0)==FSR_FLIP_DELAY);
  enum fsr_flip_sample gap = fsr_classify_flips(60,33.3,2,50.1,3,3,3,0);
  assert(gap==FSR_FLIP_DELAY && fsr_policy_flips(gap,2)!=2);
  b = (struct fsr_bench){0};
  fsr_bench_pacing(&b,2,3,0,33.3,gap);
  fsr_bench_pacing(&b,1,3,0,32,FSR_FLIP_DELAY);
  assert(b.delayed_flips==2 && b.delayed_pairs==1 && b.uneven==1 && fsr_pacing_flags(&b)==2);
}

int main(void) {
  test_flip_timing();
  struct fsr_timings r = {0};
  struct fsr_bench b = {0};
  uint32_t v[3] = {4, 300, 600};
  fsr_graph_pack(&r, v);
  assert(v[0] == 4 && v[1] == 300 && v[2] == 600);
  for (int i = 0; i < 309; i++) fsr_record_frame(&r, &b, i == 307 ? 70 : 33.3, FSR_TIER_FULL);
  fsr_graph_pack(&r, v);
  assert(v[0] == 0x03333334 && v[1] == (0x33333000u | 300) && v[2] == (0xf3333000u | 600));
  struct fsr_comparison c = {0};
  b = (struct fsr_bench){.n=1800, .done=1, .elapsed=60000, .low=26, .uneven=180};
  fsr_compare(&c, &b);
  assert(!c.available && c.last.fps == 30);
  b.mixed = 1; b.n = 1500;
  fsr_compare(&c, &b);
  assert(!c.available && c.last.fps == 30 && !*fsr_advice(&b));
  b.mixed = 0; b.low = 23; b.uneven = 300;
  fsr_compare(&c, &b);
  assert(c.available && c.delta.fps == -5 && c.delta.low == -3 && c.delta.uneven == 10);
  assert(fsr_slim_word(57,60,FSR_LATE) == (5u | 57u << 4 | 60u << 14 | 1u << 21));
  assert(fsr_coarse_flow(1,0,500,350,1) && !fsr_coarse_flow(1,0,500,400,1));
  assert(fsr_coarse_flow(1,1,700,350,0) && !fsr_coarse_flow(1,1,720,710,0));
  assert(!fsr_coarse_flow(0,1,900,350,1));
  struct fsr_monitor m = {0};
  for (int i=0;i<30;i++) fsr_monitor_sample(&m,33.3,i%2 ? 1 : 3,&r);
  assert(m.state == FSR_UNEVEN);
  for (int i=0;i<30;i++) {
    fsr_record_gpu(&r,&b,8.0);
    fsr_monitor_sample(&m,37,2,&r);
  }
  assert(m.state == FSR_COSTLY);
  struct fsr_queue_policy q = {.low=1};
  for (int i=0;i<6;i++) assert(fsr_queue_feed(&q,39,2,2,0) == (i==5 ? 3 : 0));
  b = (struct fsr_bench){.done=1,.n=1800,.elapsed=60000};
  assert(fsr_tune(&b)==TUNE_KEEP);
  for (int i=0;i<30;i++) fsr_monitor_sample(&m,33.3,2,&r);
  assert(m.state == FSR_OK);
  fsr_bench_pacing(&b, 2, 3, 3500, 60, FSR_FLIP_UNKNOWN);
  fsr_bench_pacing(&b, 2, 3, 4000, 50, FSR_FLIP_UNKNOWN);
  fsr_bench_pacing(&b, 3, 3, 40000, 49, FSR_FLIP_UNKNOWN);
  fsr_bench_pacing(&b, 2, 3, 40001, 60, FSR_FLIP_UNKNOWN);
  assert(b.waited==3 && b.long_waits==2 && b.timeouts==1 && b.spikes_waited==1);
  assert(b.wait_sum_us==47500 && b.wait_peak_us==40000 && b.uneven==1);
  b.waited=1500; b.low_queue=1800; assert(fsr_tune(&b)==TUNE_KEEP);
  b.long_waits=450; assert(fsr_tune(&b)==TUNE_QUEUE);
  b.low_queue=0; b.uneven=200; assert(fsr_tune(&b)==TUNE_KEEP);
  b.long_waits=0; b.low_queue=1800; assert(fsr_tune(&b)==TUNE_QUEUE);
  b.late=400; assert(fsr_tune(&b)==TUNE_AUTO);
  b.late=1100; assert(fsr_tune(&b)==TUNE_LIGHT);
  b.mixed=1; assert(fsr_tune(&b)==TUNE_INCOMPLETE);
  struct fsr_ab ab = {.phase=1};
  for (unsigned phase = 1; phase <= 4; phase++) {
    assert(ab.phase == phase && fsr_ab_b(&ab) == (phase == 2 || phase == 3));
    fsr_ab_gpu(&ab, 8);
    assert(!fsr_ab_feed(&ab, 300, 1));
    for (int i = 0; i < 400; i++) {
      fsr_ab_gpu(&ab, fsr_ab_b(&ab) ? 5 : 6);
      assert(fsr_ab_feed(&ab, 40, i%2 ? 2 : 1) == (i == 399));
    }
  }
  assert(ab.complete && !ab.phase && !fsr_ab_feed(&ab, 33, 2));
  assert(ab.leg[0].n == 750 && ab.leg[1].uneven == 374);
  assert(ab.leg[0].gpu_sum == 4500 && ab.leg[1].gpu_sum == 3750);
  test_queue();
  test_scale();
  puts("Queue depth, recovery, waits, timeouts, gaps and next-start render hints OK");
}

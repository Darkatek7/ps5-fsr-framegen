/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
#include <stdint.h>

/* Game submit intervals, not the generated frames. The slowest ceil(1%) are
 * averaged in milliseconds before conversion to FPS. No per-frame sorting. */
enum { FSR_HISTORY = 300, FSR_WINDOW = 30, FSR_BENCH_MAX = 7200 };
enum fsr_tier { FSR_TIER_FULL, FSR_TIER_SLIM, FSR_TIER_ULTRA, FSR_TIER_PLUS, FSR_TIERS };
struct fsr_bench {
  float frames[FSR_BENCH_MAX];
  unsigned n, gpu_n, late, slim, ultra, plus;
  unsigned accepted, lists, gaps, spikes;
  uint32_t gate_total, gate_ok;
  int gate_valid;
  unsigned uneven, low_queue, waited;
  unsigned timed_flips, phase_crossings, delayed_flips, delayed_pairs;
  unsigned long_waits, timeouts, wait_peak_us, wait_sum_us, spikes_waited;
  int mixed;
  double elapsed, gpu_sum, low, low01, gpu_peak, peak;
  int running, done;
};
struct fsr_timings {
  float frames[FSR_HISTORY], gpu[FSR_WINDOW];
  unsigned n, pos, gpu_n, gpu_pos;
};
static inline double fsr_tail_fps(const float *frames, unsigned n, unsigned divisor) {
  if ((divisor != 100 && divisor != 1000) || n < divisor || n > FSR_BENCH_MAX) return 0;
  unsigned k = (n + divisor - 1) / divisor;
  float top[FSR_BENCH_MAX / 100] = {0};
  for (unsigned i = 0; i < n; i++) {
    if (frames[i] <= top[k - 1]) continue;
    unsigned j = k - 1;
    while (j && top[j - 1] < frames[i]) { top[j] = top[j - 1]; j--; }
    top[j] = frames[i];
  }
  double sum = 0;
  for (unsigned i = 0; i < k; i++) sum += top[i];
  return sum > 0 ? 1000.0 * k / sum : 0;
}
static inline double fsr_low_fps(const float *frames, unsigned n) {
  return fsr_tail_fps(frames, n, 100);
}
/* Count only contiguous observed gate intervals. Discard gaps, torn
 * counters and resets instead of attributing them to the new sample. */
static inline void fsr_bench_gate(struct fsr_bench *b, int valid, uint32_t lists, uint32_t accepted) {
  if (!valid) { b->gate_valid = 0; return; }
  if (b->gate_valid) {
    unsigned n = lists - b->gate_total, ok = accepted - b->gate_ok;
    if (n <= 32 && ok <= n) { b->lists += n; b->accepted += ok; }
    else b->gaps++;
  }
  b->gate_total = lists;
  b->gate_ok = accepted;
  b->gate_valid = 1;
}
static inline void fsr_record_gpu(struct fsr_timings *r, struct fsr_bench *b, double ms) {
  if (!(ms > 0 && ms < 100)) return;
  r->gpu[r->gpu_pos] = (float)ms;
  r->gpu_pos = (r->gpu_pos + 1) % FSR_WINDOW;
  if (r->gpu_n < FSR_WINDOW) r->gpu_n++;
  if (b->running && b->n) { b->gpu_sum += ms; b->gpu_n++; if (ms > b->gpu_peak) b->gpu_peak = ms; }
}
static inline int fsr_record_frame(struct fsr_timings *r, struct fsr_bench *b, double ms, enum fsr_tier tier) {
  if (!(ms > 0 && ms < 200)) return 0;
  r->frames[r->pos] = (float)ms;
  r->pos = (r->pos + 1) % FSR_HISTORY;
  if (r->n < FSR_HISTORY) r->n++;
  if (!b->running) return 0;
  b->frames[b->n++] = (float)ms;
  b->elapsed += ms;
  if (ms > b->peak) b->peak = ms;
  b->spikes += ms >= 50.0;
  b->plus += tier == FSR_TIER_PLUS;
  b->late += ms > 34.5;
  b->slim += tier == FSR_TIER_SLIM;
  b->ultra += tier == FSR_TIER_ULTRA;
  if (b->elapsed < 60000 && b->n < FSR_BENCH_MAX) return 0;
  b->running = 0;
  b->done = 1;
  b->low = fsr_low_fps(b->frames, b->n);
  b->low01 = fsr_tail_fps(b->frames, b->n, 1000);
  return 1;
}
/* The benchmark may suggest one lower supported size for the next start.
 * A capped 30 fps cannot establish headroom for increasing the resolution. */
static inline int fsr_scale_hint(const struct fsr_bench *b, int pct) {
  if (!b->done || b->mixed || b->elapsed < 60000 || b->n < 1200 || (pct != 55 && pct != 60)) return 0;
  if (b->elapsed >= b->n * 34.5 && b->late * 100 >= 30 * b->n) return pct - 5;
  return 0;
}

static inline uint32_t fsr_tenths(double v) {
  /* No misleading clamped result when an interval exceeds the display range. */
  return v > 0 && v < 102.35 ? (uint32_t)(10 * v + 0.5) : 0;
}
static inline uint32_t fsr_stats_word(const struct fsr_timings *r) {
  double gpu = 0, ft = 0;
  unsigned n = r->n < FSR_WINDOW ? r->n : FSR_WINDOW;
  for (unsigned i = 0; i < r->gpu_n; i++) gpu += r->gpu[i];
  for (unsigned i = 0; i < n; i++) ft += r->frames[(r->pos + FSR_HISTORY - i - 1) % FSR_HISTORY];
  return 3u | (fsr_tenths(r->gpu_n ? gpu / r->gpu_n : 0) << 2) |
         (fsr_tenths(n ? ft / n : 0) << 12) | (fsr_tenths(fsr_low_fps(r->frames, r->n)) << 22);
}

/* Last 48 real intervals, newest at right. Keep the 12-byte overlay ABI.
 * Each bar is a peak of three frames. Bin 4 ends at 34.5 ms. */
static inline void fsr_graph_pack(const struct fsr_timings *r, uint32_t v[3]) {
  v[0] = 4;
  for (int i = 1; i < 3; i++) if (v[i] > 4095) v[i] = 0;
  for (unsigned i = 0; i < 16; i++) {
    float peak = 0;
    for (unsigned j = 0; j < 3; j++) {
      unsigned age = (15 - i) * 3 + j;
      if (age >= r->n) break;
      float ft = r->frames[(r->pos + FSR_HISTORY - 1 - age) % FSR_HISTORY];
      if (ft > peak) peak = ft;
    }
    unsigned bin = 0;
    while (peak > 0 && bin < 15 && (!bin || peak > 30.5f + bin)) bin++;
    unsigned word = i < 6 ? 0 : i < 11 ? 1 : 2;
    unsigned shift = i < 6 ? 4 + 4*i : 12 + 4*((i-6)%5);
    v[word] |= bin << shift;
  }
}

/* Flip status is sampled at game submits, not at each refresh. At 60 Hz
 * the sampling point can cross a refresh boundary while the queue stays
 * full. Require both the queue change and the matching display clock.
 * This only characterises the interval between samples, not the content. */
enum fsr_flip_sample { FSR_FLIP_UNKNOWN, FSR_FLIP_TIMED, FSR_FLIP_PHASE, FSR_FLIP_DELAY };
static inline enum fsr_flip_sample fsr_classify_flips(int hz, double game_ms, uint64_t flips,
    double shown_ms, unsigned limit, unsigned before, unsigned after, unsigned wait_us) {
  (void)game_ms; (void)limit; (void)before; (void)after; (void)wait_us;
  if (hz != 60 || !flips || flips > 6 || !(shown_ms > 0 && shown_ms < 200)) return FSR_FLIP_UNKNOWN;
  double error = shown_ms - flips * (1000.0 / 60.0);
  if (error >= 1000.0 / 120.0) return FSR_FLIP_DELAY;
  if (error < -1.2 || error > 1.2) return FSR_FLIP_UNKNOWN;
  /* The shown-flip interval is an integer number of display refreshes. A submission interval
   * that crosses a refresh boundary sees 1 or 3 flips, but the display still flips every
   * 16.67 ms; the queue depth or limiter wait does not change that. */
  if (flips != 2) return FSR_FLIP_PHASE;
  return FSR_FLIP_TIMED;
}
static inline uint64_t fsr_policy_flips(enum fsr_flip_sample sample, uint64_t raw) {
  if (sample == FSR_FLIP_PHASE) return 2;
  if (sample == FSR_FLIP_DELAY && raw == 2) return 0; /* veto recovery even with two flips */
  return raw;
}
static inline unsigned fsr_pacing_flags(const struct fsr_bench *b) {
  return b->uneven - b->phase_crossings + b->delayed_pairs;
}

struct fsr_result { double fps, low, uneven; };
struct fsr_comparison { struct fsr_result last, delta; int available; };

static inline void fsr_compare(struct fsr_comparison *c, const struct fsr_bench *b) {
  c->available = 0;
  if (!b->done || b->mixed || b->elapsed < 60000 || !b->n || !b->low) return;
  struct fsr_result r = {1000.0*b->n/b->elapsed, b->low, 100.0*b->uneven/b->n};
  if (c->last.fps) {
    c->delta = (struct fsr_result){r.fps-c->last.fps, r.low-c->last.low, r.uneven-c->last.uneven};
    c->available = 1;
  }
  c->last = r;
}
/* The wait following the preceding submit belongs to this interval.
 * Requested sleep time, not measured wall time. At most 7200 * 40000 us. */
static inline void fsr_bench_pacing(struct fsr_bench *b, uint64_t flips, unsigned limit,
                                    unsigned wait_us, double ms, enum fsr_flip_sample sample) {
  b->timed_flips += sample != FSR_FLIP_UNKNOWN;
  b->phase_crossings += sample == FSR_FLIP_PHASE;
  b->delayed_flips += sample == FSR_FLIP_DELAY;
  b->delayed_pairs += sample == FSR_FLIP_DELAY && flips == 2;
  b->uneven += flips != 2;
  b->low_queue += limit == 2;
  if (!wait_us || wait_us > 40000) return;
  b->waited++;
  b->wait_sum_us += wait_us;
  if (wait_us > b->wait_peak_us) b->wait_peak_us = wait_us;
  b->timeouts += wait_us == 40000;
  if (wait_us >= 4000) {
    b->long_waits++;
    b->spikes_waited += ms >= 50.0;
  }
}
enum fsr_tuning { TUNE_INCOMPLETE, TUNE_KEEP, TUNE_QUEUE, TUNE_AUTO, TUNE_LIGHT };
static inline enum fsr_tuning fsr_tune(const struct fsr_bench *b) {
  if (!b->done || b->mixed || b->elapsed < 60000 || b->n < 1200) return TUNE_INCOMPLETE;
  if (b->late * 2 >= b->n || b->elapsed >= b->n * 36.0) return TUNE_LIGHT;
  if (b->late * 5 >= b->n || (b->gpu_n >= 30 && b->gpu_sum >= b->gpu_n * 7.0 && fsr_pacing_flags(b) * 10 >= b->n))
    return TUNE_AUTO;
  if (b->low_queue * 2 >= b->n && (fsr_pacing_flags(b) * 10 >= b->n || b->long_waits * 4 >= b->n))
    return TUNE_QUEUE;
  return TUNE_KEEP;
}
static inline const char *fsr_advice(const struct fsr_bench *b) {
  switch (fsr_tune(b)) {
    case TUNE_INCOMPLETE: return "";
    case TUNE_LIGHT: return "  Sustained slow game frames";
    case TUNE_AUTO: return "  Late or costly uneven frames";
    case TUNE_QUEUE: return "  Uneven flips or long queue waits";
    case TUNE_KEEP: break;
  }
  if (fsr_pacing_flags(b) * 10 >= b->n) return "  Uneven flips - compare with FG off";
  if (b->spikes) return "  Long frames - check details";
  if (b->uneven * 10 >= b->n) return "  Queue timing varies - keep settings";
  return "  Timing steady - keep settings";
}

/* These are measured symptoms. The GPU clock covers the FG list only. */
enum fsr_health { FSR_OK, FSR_LATE, FSR_UNEVEN, FSR_COSTLY, FSR_STALE, FSR_SCALE_ERROR, FSR_WAITING };
static inline const char *fsr_health_name(enum fsr_health state) {
  static const char *const names[] = {"Steady", "Late game frames", "Uneven flips",
      "High FG GPU time", "Waiting for motion", "DRS suspended", "Collecting samples"};
  return names[state];
}
struct fsr_monitor {
  unsigned n, uneven, late;
  double ms;
  enum fsr_health state;
};
static inline unsigned fsr_gpu_tenths(const struct fsr_timings *r) {
  double sum = 0;
  for (unsigned i = 0; i < r->gpu_n; i++) sum += r->gpu[i];
  return r->gpu_n ? fsr_tenths(sum / r->gpu_n) : 0;
}
static inline void fsr_monitor_sample(struct fsr_monitor *m, double ms, uint64_t flips,
                                      const struct fsr_timings *r) {
  m->n++;
  m->ms += ms;
  m->late += ms > 34.5;
  m->uneven += flips != 2;
  /* A full queue can pace early submissions perfectly. The queue controller
   * handles waits separately. Only observed timing drives image quality. */
  if (m->n < 30) return;
  int slow = m->late >= 8 || m->ms >= 30*34.5;
  m->state = slow && r->gpu_n >= 8 && fsr_gpu_tenths(r) >= 70 ? FSR_COSTLY :
             m->uneven >= 4 ? FSR_UNEVEN : slow ? FSR_LATE : FSR_OK;
  m->n = m->uneven = m->late = 0;
  m->ms = 0;
}
static inline uint32_t fsr_slim_word(unsigned gpu, unsigned pct, enum fsr_health state) {
  unsigned colour = state == FSR_LATE ? 1 : state == FSR_UNEVEN ? 2 :
                    state == FSR_OK || state == FSR_WAITING ? 0 : 3;
  return 5u | ((gpu & 1023u) << 4) | ((pct <= 99 ? pct : 0) << 14) | (colour << 21);
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

enum {
  FSR_LEAN_POLL_MS = 50,
  FSR_LEAN_GAP_MS = 200,
  /* React promptly in Full, but demand three stable seconds before retrying it. */
  FSR_LEAN_FULL_WINDOW_MS = 500,
  FSR_LEAN_FULL_WINDOW_MIN = 10,
  FSR_LEAN_SLIM_WINDOW_MS = 1000,
  FSR_LEAN_SLIM_WINDOW_MIN = 20,
  FSR_LEAN_HEAVY_WINDOWS = 2,
  FSR_LEAN_LIGHT_WINDOWS = 3,
  FSR_LEAN_HOLD_S = 20,
  FSR_LEAN_HOLD_MAX_S = 160,
  FSR_LEAN_TRIAL_MS = 12000,
  FSR_LEAN_PROBE_MS = 2000,
  FSR_ULTRA_ENTER_WINDOWS = 2,
  FSR_ULTRA_EXIT_WINDOWS = 8,
  FSR_LEAN_RESET_MS = 60000,
  FSR_LEAN_RING_SIZE = 32
};
#define FSR_LEAN_HEAVY_MS 34.2
#define FSR_LEAN_LIGHT_MS 33.8

enum fsr_lean_request { FSR_LEAN_AUTO, FSR_LEAN_FORCE_LEAN, FSR_LEAN_FORCE_FULL,
#ifdef FSR_SHARP
                        FSR_LEAN_FORCE_ULTRA, FSR_LEAN_FORCE_PLUS,
#endif
                        FSR_LEAN_REQUEST_COUNT };

static int fsr_force_slim(enum fsr_lean_request request) {
  return request == FSR_LEAN_FORCE_LEAN
#ifdef FSR_SHARP
      || request == FSR_LEAN_FORCE_ULTRA || request == FSR_LEAN_FORCE_PLUS
#endif
      ;
}
enum fsr_lean_reason { FSR_LEAN_NO_CHANGE, FSR_LEAN_HEAVY, FSR_LEAN_TRIAL, FSR_LEAN_TRIAL_FAILED };

struct fsr_lean_policy {
  int lean, trial;
  unsigned hold_s, samples, windows, late, over_budget;
  unsigned short_flips, long_flips, uneven, pressure, probe_slow;
#ifdef FSR_SHARP
  uint64_t sustained;
  unsigned ultra, ultra_streak, sharp_streak;
  int adaptive_sharp, shed, scale_first;
#endif
  uint64_t since;
  double sum, means[FSR_LEAN_LIGHT_WINDOWS];
};

#ifdef FSR_SHARP
/* Fixed GPU choices leave DRS independent. After a manual tier change
 * below the ceiling, allow upward probes even when Full is active. */
static inline int fsr_scale_allowed(const struct fsr_lean_policy *p, int automatic, int up) {
  return up || !automatic || (p->ultra && (!p->adaptive_sharp || p->shed));
}
#endif

struct fsr_lean_decision {
  enum fsr_lean_reason reason;
  int early;
  double means[FSR_LEAN_LIGHT_WINDOWS];
};

static void fsr_lean_policy_reset(struct fsr_lean_policy *p) {
  p->sum = 0;
  p->pressure = p->short_flips = p->long_flips = 0;
  p->uneven = p->probe_slow = 0;
  p->samples = p->windows = p->late = p->over_budget = 0;
#ifdef FSR_SHARP
  p->sustained = 0;
  p->sharp_streak = p->ultra_streak = 0;
#endif
}

static void fsr_lean_policy_change(struct fsr_lean_policy *p, int lean, uint64_t now, enum fsr_lean_reason reason) {
  if (reason == FSR_LEAN_TRIAL_FAILED && p->hold_s < FSR_LEAN_HOLD_MAX_S) p->hold_s *= 2;
  p->lean = lean;
#ifdef FSR_SHARP
  p->shed = p->ultra = 0;
#endif
  p->trial = reason == FSR_LEAN_TRIAL;
  p->since = now;
  fsr_lean_policy_reset(p);
}

static struct fsr_lean_decision fsr_lean_policy_feed(struct fsr_lean_policy *p, uint64_t now, double ms, int eligible, uint64_t flips) {
  struct fsr_lean_decision d = {0};
  uint64_t age = now - p->since;
  if (!p->lean && age >= FSR_LEAN_RESET_MS) p->hold_s = FSR_LEAN_HOLD_S;
  if (!eligible || !(ms > 0 && ms < FSR_LEAN_GAP_MS)) {
    fsr_lean_policy_reset(p);
    return d;
  }
  /* A burst of sustained slow gameplay can be much shorter than the
   * recovery windows. Ignore isolated stalls and very long gaps. */
  p->pressure = ((p->pressure << 1) | (ms >= 38 && ms <= 60)) & 0xfffu;
  /* Full probes start from known good Slim pacing. Abandon a sustained
   * regression early, without reacting to a single loading hitch. */
  p->probe_slow = ((p->probe_slow << 1) | (ms >= 35.5 && ms <= 60)) & 0x3ffu;
  int failed_probe = p->trial && age <= FSR_LEAN_PROBE_MS && __builtin_popcount(p->probe_slow) >= 8;
  int slow_slim = 0;
#ifdef FSR_SHARP
  /* If Full just backed off and Slim is still late, reduce flow work
   * before the second window ends. Do not fast-track filter suspension.
   * Neither a one-second burst nor isolated double frames qualify. */
  if (p->lean && !p->ultra && age <= 5000) {
    p->sustained = ((p->sustained << 1) | (ms >= 35.0 && ms < 50)) & ((1ULL << 40) - 1);
    slow_slim = __builtin_popcountll(p->sustained) >= 32;
  }
#endif
  if (failed_probe || slow_slim || __builtin_popcount(p->pressure) >= 10) {
    if (!p->lean) {
      d.early = 1;
      d.reason = p->trial && age <= FSR_LEAN_TRIAL_MS ? FSR_LEAN_TRIAL_FAILED : FSR_LEAN_HEAVY;
      d.means[0] = p->samples ? p->sum / p->samples : ms;
      d.means[1] = ms;
      fsr_lean_policy_reset(p);
      return d;
    }
#ifdef FSR_SHARP
    if (!p->ultra || (p->adaptive_sharp && !p->shed)) {
      if (!p->ultra) p->ultra = 1;
      else p->shed = 1;
      fsr_lean_policy_reset(p);
      return d;
    }
#endif
  }
  /* At 60 Hz one game submission normally spans two display flips.
   * Repeated 1/3 pairs can be hidden even by a perfect 33.3 ms mean. */
  p->short_flips += flips == 1;
  p->long_flips += flips == 3;
  p->uneven += flips != 2;
  p->sum += ms;
  p->samples++;
  p->late += ms > 36.0;
  p->over_budget += ms > 34.5;
  if (p->sum < (p->lean ? FSR_LEAN_SLIM_WINDOW_MS : FSR_LEAN_FULL_WINDOW_MS)) return d;
  double mean = p->sum / p->samples;
  int enough = p->samples >= (p->lean ? FSR_LEAN_SLIM_WINDOW_MIN : FSR_LEAN_FULL_WINDOW_MIN);
  p->sum = 0;
  /* Catch sustained short/long alternation even when the average stays near 33 ms. */
  unsigned pairs = p->short_flips < p->long_flips ? p->short_flips : p->long_flips;
  p->short_flips = p->long_flips = 0;
  int uneven = pairs >= 2 && 10 * pairs >= p->samples;
  /* Repeated three-flip intervals with no compensating one-flip
   * intervals must also veto a quality increase. */
  int clean = p->uneven <= 2 && 10 * p->over_budget <= p->samples;
  p->uneven = 0;
  int jitter = uneven || 4 * p->late >= p->samples || 5 * p->over_budget >= 2 * p->samples;
#ifdef FSR_SHARP
  if (p->lean) {
    /* Count only complete Slim windows. Recovery goes through normal Slim,
     * so its own three light windows must pass before a Full trial. */
    int stable = clean && mean <= 33.6;
    int heavy = mean >= 35.0 || jitter || (pairs >= 3 && mean >= 34.2);
    /* In Ultra, adaptive sharpening is the final optional filter before
     * downscaling. Recover one step at a time, resolution first. */
    if (p->ultra && p->adaptive_sharp && !p->shed && enough && heavy) {
      if (++p->sharp_streak >= 2) {
        p->shed = 1;
        fsr_lean_policy_reset(p);
        return d;
      }
    } else p->sharp_streak = 0;
    if (p->scale_first) stable = 0;
    if (enough && (p->ultra ? stable : heavy)) p->ultra_streak++;
    else p->ultra_streak = 0;
    if (p->ultra_streak >= (p->ultra ? FSR_ULTRA_EXIT_WINDOWS : FSR_ULTRA_ENTER_WINDOWS)) {
      if (p->shed) p->shed = 0;
      else p->ultra ^= 1;
      fsr_lean_policy_reset(p);
      return d;
    }
    if (p->ultra || p->scale_first) {
      p->samples = p->late = p->over_budget = p->windows = 0;
      return d;
    }
  }
#endif
  p->samples = p->late = p->over_budget = 0;
  if (!enough || (p->lean ? (!clean || jitter || mean > FSR_LEAN_LIGHT_MS) : (!jitter && mean < FSR_LEAN_HEAVY_MS))) {
    p->windows = 0;
    return d;
  }
  unsigned need = p->lean ? FSR_LEAN_LIGHT_WINDOWS : FSR_LEAN_HEAVY_WINDOWS;
  if (p->windows == need) {
    for (unsigned i = 1; i < need; i++) p->means[i - 1] = p->means[i];
    p->windows--;
  }
  p->means[p->windows++] = mean;
  if (p->windows < need || (p->lean && age < 1000ull * p->hold_s)) return d;
  d.reason = p->lean ? FSR_LEAN_TRIAL : p->trial && age <= FSR_LEAN_TRIAL_MS ? FSR_LEAN_TRIAL_FAILED : FSR_LEAN_HEAVY;
  for (unsigned i = 0; i < need; i++) d.means[i] = p->means[i];
  return d;
}

/* Return the interval end cursors below the newest, still possibly in-flight entry.
 * The previous endpoint must also survive. Unsigned subtraction handles cursor wrap. */
static uint32_t fsr_lean_ring_count(uint32_t end, uint32_t next) {
  uint32_t n = end - next;
  return n <= FSR_LEAN_RING_SIZE - 2 ? n : 0;
}

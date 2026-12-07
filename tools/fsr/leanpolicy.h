/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

enum {
  FSR_LEAN_POLL_MS = 50,
  FSR_LEAN_GAP_MS = 200,
  FSR_LEAN_WINDOW_MS = 1000,
  FSR_LEAN_WINDOW_MIN = 20,
  FSR_LEAN_HEAVY_WINDOWS = 2,
  FSR_LEAN_LIGHT_WINDOWS = 3,
  FSR_LEAN_HOLD_S = 20,
  FSR_LEAN_HOLD_MAX_S = 160,
  FSR_LEAN_TRIAL_MS = 6000,
  FSR_LEAN_RESET_MS = 60000,
  FSR_LEAN_RING_SIZE = 32
};
#define FSR_LEAN_HEAVY_MS 34.2
#define FSR_LEAN_LIGHT_MS 33.8

enum fsr_lean_request { FSR_LEAN_AUTO, FSR_LEAN_FORCE_LEAN, FSR_LEAN_FORCE_FULL };
enum fsr_lean_reason { FSR_LEAN_NO_CHANGE, FSR_LEAN_HEAVY, FSR_LEAN_TRIAL, FSR_LEAN_TRIAL_FAILED };

struct fsr_lean_policy {
  int lean, trial;
  unsigned hold_s, samples, windows;
  uint64_t since;
  double sum, means[FSR_LEAN_LIGHT_WINDOWS];
};

struct fsr_lean_decision {
  enum fsr_lean_reason reason;
  double means[FSR_LEAN_LIGHT_WINDOWS];
};

static void fsr_lean_policy_reset(struct fsr_lean_policy *p) {
  p->sum = 0;
  p->samples = p->windows = 0;
}

static void fsr_lean_policy_change(struct fsr_lean_policy *p, int lean, uint64_t now, enum fsr_lean_reason reason) {
  if (reason == FSR_LEAN_TRIAL_FAILED && p->hold_s < FSR_LEAN_HOLD_MAX_S) p->hold_s *= 2;
  p->lean = lean;
  p->trial = reason == FSR_LEAN_TRIAL;
  p->since = now;
  fsr_lean_policy_reset(p);
}

static struct fsr_lean_decision fsr_lean_policy_feed(struct fsr_lean_policy *p, uint64_t now, double ms, int eligible) {
  struct fsr_lean_decision d = {0};
  uint64_t age = now - p->since;
  if (!p->lean && age >= FSR_LEAN_RESET_MS) p->hold_s = FSR_LEAN_HOLD_S;
  if (!eligible || !(ms > 0 && ms < FSR_LEAN_GAP_MS)) {
    fsr_lean_policy_reset(p);
    return d;
  }
  p->sum += ms;
  p->samples++;
  if (p->sum < FSR_LEAN_WINDOW_MS) return d;
  double mean = p->sum / p->samples;
  int enough = p->samples >= FSR_LEAN_WINDOW_MIN;
  p->sum = 0;
  p->samples = 0;
  if (!enough || (p->lean ? mean > FSR_LEAN_LIGHT_MS : mean < FSR_LEAN_HEAVY_MS)) {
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

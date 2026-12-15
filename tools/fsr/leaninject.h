/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

#include "leanpolicy.h"

#ifndef FSR_LEAN_TRIGGER
#define FSR_LEAN_TRIGGER "/data/lpz/fsr_lean"
#define FSR_FULL_TRIGGER "/data/lpz/fsr_full"
#define FSR_LEAN_AUTO_TRIGGER "/data/lpz/fsr_lean_auto"
#endif

enum fsr_lean_live { FSR_LIST_FULL, FSR_LIST_LEAN, FSR_LIST_MIXED, FSR_LIST_UNKNOWN };
enum fsr_lean_write_result { FSR_LEAN_OK, FSR_LEAN_REFUSED, FSR_LEAN_BUSY, FSR_LEAN_WRITE_FAILED };
static const char *const FSR_LEAN_MODE_NAMES[] = {"full", "lean", "mixed", "unknown"};
static const char *const FSR_LEAN_REQUEST_NAMES[] = {"auto", "forced lean", "forced full"
#ifdef FSR_SHARP
  , "forced ultra", "forced ultra+"
#endif
};
_Static_assert(sizeof FSR_LEAN_REQUEST_NAMES / sizeof *FSR_LEAN_REQUEST_NAMES == FSR_LEAN_REQUEST_COUNT, "load options");

#ifndef FSR_SHARP
#define g_filter_desired 0
#else
_Static_assert(FSR_STREAM_SWITCHES == 3, "missing filter span");
#endif
static enum fsr_lean_request g_fsr_lean_request;
static enum fsr_lean_live g_fsr_lean_live;
static struct fsr_lean_policy g_fsr_lean_policy = {.hold_s = FSR_LEAN_HOLD_S};
static int g_fsr_lean_restore, g_fsr_lean_manual_pending;
static unsigned g_fsr_lean_transitions, g_fsr_lean_reported;
static uint64_t g_fsr_lean_accounted, g_fsr_lean_ms[4];
static uint64_t g_fsr_lean_gpu_since, g_fsr_lean_gpu_after;
static int g_fsr_lean_gpu_pending;
static int g_fsr_lean_ring_reset;
/* After a refused automatic or restoring transfer no other one is tried for 10 s (a refusal holds until the lists change;
 * each try reads 192 KiB and logs); a transfer that went through, a new choice or a rebuild ends that. A forced slim whose transfer failed is asked again once full is back, three times in a row
 * at most. A rebuild (fsr_lean_rebuilt) ends both. */
enum { FSR_LEAN_RETRY_MS = 10000, FSR_LEAN_FORCED_TRIES = 3 };
static uint64_t g_fsr_lean_retry_ms;
static unsigned g_fsr_lean_forced_fails;

static void fsr_lean_discontinuity(void) {
  g_fsr_lean_ring_reset = 1;
  fsr_lean_policy_reset(&g_fsr_lean_policy);
}

static void fsr_lean_account(uint64_t now) {
  if (g_fsr_lean_accounted) g_fsr_lean_ms[g_fsr_lean_live] += now - g_fsr_lean_accounted;
  g_fsr_lean_accounted = now;
}

/* The session starts with what the config's fsr_lean asked for (menu_logic.h's g_lean_pick, 0 auto); the lists are built
 * full, so slim takes its first transfer once the FT lists run. */
static void fsr_lean_start(FILE *f, uint64_t now) {
  fsr_lean_account(now);
  fsr_lean_policy_change(&g_fsr_lean_policy, 0, now, FSR_LEAN_NO_CHANGE);
  g_fsr_lean_request = g_lean_pick >= 0 && g_lean_pick < FSR_LEAN_REQUEST_COUNT ? (enum fsr_lean_request)g_lean_pick : FSR_LEAN_AUTO;
  g_lean_pick = g_fsr_lean_request;
  g_fsr_lean_manual_pending = g_fsr_lean_request != FSR_LEAN_AUTO;
  g_lean_menu_owed = 0;
  g_lean_live_shown = g_fsr_lean_live <= FSR_LIST_LEAN ? (int)g_fsr_lean_live : -1;
  fprintf(f, "fsr: lean: start in %s, full; windows full %d ms (min %d), slim %d ms (min %d), poll %d ms, gap %d ms; "
          "enter %d windows >= %.1f ms or jitter, trial %d windows <= %.1f ms, hold %d s (max %d), "
          "trial %.0f s, reset hold after %.0f s full\n", FSR_LEAN_REQUEST_NAMES[g_fsr_lean_request],
          FSR_LEAN_FULL_WINDOW_MS, FSR_LEAN_FULL_WINDOW_MIN, FSR_LEAN_SLIM_WINDOW_MS, FSR_LEAN_SLIM_WINDOW_MIN,
          FSR_LEAN_POLL_MS, FSR_LEAN_GAP_MS,
          FSR_LEAN_HEAVY_WINDOWS, FSR_LEAN_HEAVY_MS, FSR_LEAN_LIGHT_WINDOWS, FSR_LEAN_LIGHT_MS,
          FSR_LEAN_HOLD_S, FSR_LEAN_HOLD_MAX_S, FSR_LEAN_TRIAL_MS / 1000.0, FSR_LEAN_RESET_MS / 1000.0);
}

static void fsr_lean_report(FILE *f, int t, uint64_t now) {
  fsr_lean_account(now);
  fprintf(f, "t=%d fsr: lean: %s, %.0f s lean / %.0f s full, %u transitions (total %u), H %u s",
          t, FSR_LEAN_REQUEST_NAMES[g_fsr_lean_request], g_fsr_lean_ms[FSR_LIST_LEAN] / 1000.0,
          g_fsr_lean_ms[FSR_LIST_FULL] / 1000.0, g_fsr_lean_transitions - g_fsr_lean_reported,
          g_fsr_lean_transitions, g_fsr_lean_policy.hold_s);
  uint64_t other = g_fsr_lean_ms[FSR_LIST_MIXED] + g_fsr_lean_ms[FSR_LIST_UNKNOWN];
  if (other) fprintf(f, ", %.1f s with mode unconfirmed", other / 1000.0);
  fputc('\n', f);
  memset(g_fsr_lean_ms, 0, sizeof g_fsr_lean_ms);
  g_fsr_lean_reported = g_fsr_lean_transitions;
}

/* A trigger file wins over the menu's row in the same second (full > lean > auto > the menu); either sets the row's value. */
static void fsr_lean_triggers(FILE *f, int t) {
  int auto_req = remove(FSR_LEAN_AUTO_TRIGGER) == 0;
  int lean = remove(FSR_LEAN_TRIGGER) == 0;
  int full = remove(FSR_FULL_TRIGGER) == 0;
  int menu = g_lean_menu_owed;
  g_lean_menu_owed = 0;
  if (!auto_req && !lean && !full && !menu) return;
  int file = auto_req || lean || full;
  enum fsr_lean_request request = full ? FSR_LEAN_FORCE_FULL : lean ? FSR_LEAN_FORCE_LEAN : auto_req ? FSR_LEAN_AUTO :
                                  g_lean_pick >= 0 && g_lean_pick < FSR_LEAN_REQUEST_COUNT ? (enum fsr_lean_request)g_lean_pick :
                                  FSR_LEAN_AUTO;
#ifdef FSR_PROFILES
  if (file && g_ab.phase) g_ab = (struct fsr_ab){0};
  if (g_ab.phase) request = FSR_LEAN_FORCE_LEAN;
#endif
  if (request != g_fsr_lean_request) {
    fprintf(f, "t=%d fsr: lean: policy %s by %s (lists %s)\n", t, FSR_LEAN_REQUEST_NAMES[request],
            file ? "trigger file" : "menu", FSR_LEAN_MODE_NAMES[g_fsr_lean_live]);
    fsr_lean_discontinuity();
    g_fsr_lean_policy.trial = 0;
#ifdef FSR_SHARP
    g_fsr_lean_policy.shed = g_fsr_lean_policy.ultra = 0;
#endif
  }
  g_fsr_lean_request = request;
  /* The comparison borrows the Slim list without changing saved preferences. */
  if (file) g_lean_pick = request;
  g_fsr_lean_manual_pending = request != FSR_LEAN_AUTO;
  g_fsr_lean_forced_fails = 0;
  g_fsr_lean_retry_ms = 0;
}

static int fsr_lean_is_ft(const struct mh_state *s) {
  return s->magic == MH_MAGIC && s->stage == 5 && !s->req_stop && !s->use_ib && g_lp == &FT &&
         s->va == g_va && s->off_stream == g_lp->off_stream && s->pipe_kind == LP_NPIPES;
}

/* Build all six slots, compare their metadata and every word (including the inter-slot padding).
 * The only permitted differences are the two known encodings of each switch header. */
static enum fsr_lean_write_result fsr_lean_write(pid_t pid, FILE *f, const struct mh_state *s, int t, int lean,
                                                 enum fsr_lean_live *live) {
  enum { SLOT_WORDS = MH_STREAM_SLOT / sizeof(uint32_t), WORDS = FSR_LEAN_SLOTS * SLOT_WORDS };
  struct mh_state before;
  *live = g_fsr_lean_live;
  if (!fsr_lean_is_ft(s) || fsr_copyout(pid, MH_STATE_ADDR, &before, sizeof before)) return FSR_LEAN_BUSY;
  if (before.copy_done != before.copy_seq) return FSR_LEAN_BUSY;
  if (!fsr_lean_is_ft(&before) || memcmp(before.slot_words, s->slot_words, sizeof before.slot_words) ||
      memcmp(before.slot_ov, s->slot_ov, sizeof before.slot_ov) ||
      memcmp(before.slot_rc, s->slot_rc, sizeof before.slot_rc) ||
      memcmp(before.slot_cap, s->slot_cap, sizeof before.slot_cap)) {
    fprintf(f, "t=%d fsr: lean: refused, live list metadata changed\n", t);
    return FSR_LEAN_REFUSED;
  }
  uint32_t *want = calloc(WORDS, sizeof *want), *have = malloc(WORDS * sizeof *have);
  if (!want || !have) {
    free(want); free(have);
    fprintf(f, "t=%d fsr: lean: refused, list buffers could not be allocated\n", t);
    return FSR_LEAN_REFUSED;
  }
  unsigned first = WORDS, end = 0;
  int metadata_ok = before.nvar == LP_NVAR && before.solo0 == FSR_LEAN_SLOTS;
  unsigned offsets[FSR_LEAN_SLOTS * FSR_STREAM_SWITCHES];
  enum fsr_lean_write_result result = FSR_LEAN_REFUSED;
  int saved_mode = g_fsr_lean_mode, saved_skip = g_fsr_filter_skip;
  g_fsr_filter_skip = g_filter_desired;
  g_fsr_lean_mode = lean;
  for (unsigned slot = 0; slot < FSR_LEAN_SLOTS; slot++) {
    uint32_t ov[3] = {0}, ovn, cap[2];
    uint32_t words = lp_build_stream(want + slot * SLOT_WORDS, slot / LP_NVAR, slot % LP_NVAR, 0, ov, &ovn, cap);
    metadata_ok &= words == before.slot_words[slot] && words <= SLOT_WORDS && !before.slot_rc[slot] &&
                   !memcmp(ov, before.slot_ov[slot], sizeof ov) && !memcmp(cap, before.slot_cap[slot], sizeof cap);
    for (unsigned j = 0; j < FSR_STREAM_SWITCHES; j++) {
      uint32_t word = g_fsr_lean_switch[slot][j].word, count = g_fsr_lean_switch[slot][j].count;
      unsigned off = slot * SLOT_WORDS + word;
      offsets[slot * FSR_STREAM_SWITCHES + j] = off;
      if (!word || word >= SLOT_WORDS - 1 || word + 1 >= words || !count || count > 255) metadata_ok = 0;
      if (off < first) first = off;
      if (off + 2 > end) end = off + 2;
    }
  }
  g_fsr_lean_mode = saved_mode;
  g_fsr_filter_skip = saved_skip;
  first &= ~1u;                          /* mh_copy reads and writes qwords */
  end = (end + 1) & ~1u;
  size_t bytes = (end - first) * sizeof *want;
  if (!metadata_ok || first >= end || end > WORDS || bytes > MH_STG_SIZE ||
      before.off_stream > before.size || WORDS * sizeof *want > before.size - before.off_stream) {
    fprintf(f, "t=%d fsr: lean: refused, rebuilt list layout or transfer bounds differ\n", t);
    goto done;
  }
  uint64_t base = before.va + before.off_stream;
  if (fsr_copyout(pid, base, have, WORDS * sizeof *have)) {
    fprintf(f, "t=%d fsr: lean: refused, live lists could not be read\n", t);
    goto done;
  }

  int filter_matches = 1;
  unsigned full = 0, skipped = 0, switches = FSR_LEAN_SLOTS * FSR_STREAM_SWITCHES;
  for (unsigned i = 0; i < switches; i++) {
    unsigned off = offsets[i];
    uint32_t header = 0xc0001000u | (g_fsr_lean_switch[i / FSR_STREAM_SWITCHES][i % FSR_STREAM_SWITCHES].count << 16);
    if (i % FSR_STREAM_SWITCHES >= FSR_LEAN_SWITCHES) {
      /* Independently selectable. Its state never identifies Full or Slim. */
      if (have[off] != 0xc0001000u && have[off] != header) continue;
      filter_matches &= have[off] == want[off];
    } else if (have[off] == 0xc0001000u) full++;
    else if (have[off] == header) skipped++;
    else continue;                       /* the comparison below will refuse this word */
    have[off] = want[off];
  }
  const unsigned load_switches = FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES;
  *live = full == load_switches ? FSR_LIST_FULL : skipped == load_switches ? FSR_LIST_LEAN :
          full + skipped == load_switches ? FSR_LIST_MIXED : FSR_LIST_UNKNOWN;
  for (unsigned i = 0; i < WORDS; i++) if (have[i] != want[i]) {
    fprintf(f, "t=%d fsr: lean: refused, live list %u word %u is %#x, expected %#x\n",
            t, i / SLOT_WORDS, i % SLOT_WORDS, have[i], want[i]);
    goto done;
  }
  if (filter_matches && *live == (lean ? FSR_LIST_LEAN : FSR_LIST_FULL)) {
    result = FSR_LEAN_OK;
    goto done;
  }
  /* mh_flip takes the entire transfer before copying a list. No slot metadata or history is published. */
  result = FSR_LEAN_WRITE_FAILED;
  if (upload(pid, base + first * sizeof *want, want + first, bytes, f, "lean lists")) goto done;
  for (unsigned i = 0; i < switches; i++) {
    uint32_t word;
    if (fsr_copyout(pid, base + offsets[i] * sizeof word, &word, sizeof word) || word != want[offsets[i]]) {
      fprintf(f, "t=%d fsr: lean: switch readback failed (slot %zu switch %zu)\n",
              t, i / FSR_STREAM_SWITCHES, i % FSR_STREAM_SWITCHES);
      goto done;
    }
  }
  *live = lean ? FSR_LIST_LEAN : FSR_LIST_FULL;
  result = FSR_LEAN_OK;
done:
  if (result == FSR_LEAN_OK) g_fsr_filter_skip = g_filter_desired;
  free(want); free(have);
  return result;
}

static void fsr_lean_observe(enum fsr_lean_live live, uint64_t now, enum fsr_lean_reason reason) {
  fsr_lean_account(now);
  if (live != g_fsr_lean_live) fsr_lean_discontinuity();
  g_fsr_lean_live = live;
  g_lean_live_shown = live <= FSR_LIST_LEAN ? (int)live : -1;   /* the menu's "Auto (slim)" / "Auto (full)" */
  if (live > FSR_LIST_LEAN) return;
  if (g_fsr_lean_policy.lean != (int)live) {
    g_fsr_lean_transitions++;
    fsr_lean_policy_change(&g_fsr_lean_policy, live, now, reason);
  }
  g_fsr_lean_mode = live;
}

static void fsr_lean_after_transfer(pid_t pid, uint64_t now) {
  fsr_lean_discontinuity();
  g_fsr_lean_gpu_pending = 1;
  g_fsr_lean_gpu_since = now;
  if (fsr_copyout(pid, MH_STATE_ADDR + offsetof(struct mh_state, gen_frames),
                  &g_fsr_lean_gpu_after, sizeof g_fsr_lean_gpu_after))
    g_fsr_lean_gpu_after = UINT64_MAX;
}

static void fsr_lean_rollback(pid_t pid, FILE *f, const struct mh_state *s, int t) {
  enum fsr_lean_live live;
  enum fsr_lean_write_result rc = fsr_lean_write(pid, f, s, t, 0, &live);
  if (rc == FSR_LEAN_BUSY) return;         /* don't overwrite a transfer the flip hook may still take */
  uint64_t now = fsr_lean_now_ms();
  if (rc == FSR_LEAN_OK || rc == FSR_LEAN_WRITE_FAILED) fsr_lean_after_transfer(pid, now);
  fsr_lean_observe(rc == FSR_LEAN_WRITE_FAILED ? FSR_LIST_UNKNOWN : live, now, FSR_LEAN_NO_CHANGE);
  g_fsr_lean_restore = rc != FSR_LEAN_OK;
  g_fsr_lean_retry_ms = rc == FSR_LEAN_REFUSED ? now + FSR_LEAN_RETRY_MS : rc == FSR_LEAN_OK ? 0 : g_fsr_lean_retry_ms;
  fprintf(f, "t=%d fsr: lean: restore full %s\n", t,
          !g_fsr_lean_restore ? "read back ok" : rc == FSR_LEAN_REFUSED ? "refused, next try in 10 s" : "deferred");
  if (g_fsr_lean_restore || !fsr_force_slim(g_fsr_lean_request) || g_fsr_lean_manual_pending) return;
  if (g_fsr_lean_forced_fails < FSR_LEAN_FORCED_TRIES) g_fsr_lean_manual_pending = 1;   /* the forced slim again */
  else fprintf(f, "t=%d fsr: lean: forced lean given up after %d failed transfers, full until the next choice or rebuild\n",
               t, FSR_LEAN_FORCED_TRIES);
}

/* lsfg_rebuild uploaded every list, built in g_fsr_lean_mode, so the lists are known again. A forced choice they do not
 * match (its transfer was refused or given up) is asked again. */
static void fsr_lean_rebuilt(pid_t pid) {
  uint64_t now = fsr_lean_now_ms();
  enum fsr_lean_live live = g_fsr_lean_mode ? FSR_LIST_LEAN : FSR_LIST_FULL;
  if (live != g_fsr_lean_live) fsr_lean_after_transfer(pid, now);
  fsr_lean_observe(live, now, FSR_LEAN_NO_CHANGE);
  g_fsr_lean_retry_ms = 0;
  g_fsr_lean_forced_fails = 0;
  if (g_fsr_lean_request != FSR_LEAN_AUTO && (fsr_force_slim(g_fsr_lean_request)) != (g_fsr_lean_mode != 0))
    g_fsr_lean_manual_pending = 1;
}

static void fsr_lean_tick(pid_t pid, FILE *f, const struct mh_state *s, int t, struct fsr_lean_decision d) {
  if (!fsr_lean_is_ft(s)) return;
  int manual = g_fsr_lean_manual_pending, later = fsr_lean_now_ms() < g_fsr_lean_retry_ms;
  if (g_fsr_lean_restore) { if (!later) fsr_lean_rollback(pid, f, s, t); return; }
  int filter = g_filter_desired != g_fsr_filter_skip;
  if (!manual && (later || (!filter && (g_fsr_lean_request != FSR_LEAN_AUTO || !d.reason)))) return;
  int want = manual ? fsr_force_slim(g_fsr_lean_request) : d.reason ? d.reason != FSR_LEAN_TRIAL : g_fsr_lean_mode;
  enum fsr_lean_live was = g_fsr_lean_live, live;
  enum fsr_lean_write_result rc = fsr_lean_write(pid, f, s, t, want, &live);
  if (rc == FSR_LEAN_BUSY) return;
  g_fsr_lean_manual_pending = 0;
  fsr_lean_discontinuity();
  uint64_t now = fsr_lean_now_ms();
  if (rc == FSR_LEAN_REFUSED && !manual) g_fsr_lean_retry_ms = now + FSR_LEAN_RETRY_MS;
  if (rc == FSR_LEAN_OK) g_fsr_lean_retry_ms = 0;
  if (manual && want) g_fsr_lean_forced_fails = rc == FSR_LEAN_WRITE_FAILED ? g_fsr_lean_forced_fails + 1 : 0;
  if (rc == FSR_LEAN_WRITE_FAILED) {
    g_fsr_lean_restore = 1;
    fsr_lean_observe(FSR_LIST_UNKNOWN, now, FSR_LEAN_NO_CHANGE);
    fprintf(f, "t=%d fsr: lean: transfer to %s failed, restoring full\n", t, FSR_LEAN_MODE_NAMES[want]);
    fsr_lean_rollback(pid, f, s, t);
    return;
  }
  if (filter && rc == FSR_LEAN_OK)
    fprintf(f, "t=%d fsr: image filters %s (verified)\n", t, g_fsr_filter_skip ? "skipped" : "active");
  if (live != was || (filter && rc == FSR_LEAN_OK)) fsr_lean_after_transfer(pid, now);
  fsr_lean_observe(live, now, rc == FSR_LEAN_OK && !manual ? d.reason : FSR_LEAN_NO_CHANGE);
  if (rc != FSR_LEAN_OK || live == was) return;
  if (manual) {
    fprintf(f, "t=%d fsr: lean: %s -> %s (switches read back ok)\n", t,
            FSR_LEAN_REQUEST_NAMES[g_fsr_lean_request], FSR_LEAN_MODE_NAMES[live]);
  } else if (d.reason == FSR_LEAN_TRIAL) {
    fprintf(f, "t=%d fsr: lean: auto trial full (%d windows <= %.1f ms: %.2f %.2f %.2f)\n", t,
            FSR_LEAN_LIGHT_WINDOWS, FSR_LEAN_LIGHT_MS, d.means[0], d.means[1], d.means[2]);
  } else if (d.early) {
    fprintf(f, "t=%d fsr: lean: %s (slow burst, last %.2f ms), hold %u s\n", t,
            d.reason == FSR_LEAN_TRIAL_FAILED ? "auto trial full failed" : "auto -> lean",
            d.means[1], g_fsr_lean_policy.hold_s);
  } else if (d.reason == FSR_LEAN_TRIAL_FAILED) {
    fprintf(f, "t=%d fsr: lean: auto trial full failed, hold %u s (%d windows >= %.1f ms or jitter: %.2f %.2f)\n", t,
            g_fsr_lean_policy.hold_s, FSR_LEAN_HEAVY_WINDOWS, FSR_LEAN_HEAVY_MS, d.means[0], d.means[1]);
  } else {
    fprintf(f, "t=%d fsr: lean: auto -> lean (%d windows >= %.1f ms or jitter: %.2f %.2f)\n", t,
            FSR_LEAN_HEAVY_WINDOWS, FSR_LEAN_HEAVY_MS, d.means[0], d.means[1]);
  }
}

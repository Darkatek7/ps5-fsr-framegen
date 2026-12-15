/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host test. Uses the same lint_helpers.h and sequence headers as listlint.c. */
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>
#include "state.h"

#define NO_LSFG
#define FONT_LEN 98304
static uint64_t g_va, g_game[2], g_gen;
static int g_hdr, g_vg_stage = 2;
static uint32_t g_disp_fmt = 56;
#include "lint_helpers.h"
#include "lsfg_build.h"

enum { SLOT_WORDS = MH_STREAM_SLOT / sizeof(uint32_t), SWITCHES = FSR_LEAN_SLOTS * FSR_STREAM_SWITCHES };
static struct mh_state state;
static uint32_t lists[8][SLOT_WORDS], expected[8][SLOT_WORDS];
static unsigned transfers, readbacks;
static size_t transfer_bytes, transfer_offset;
static int fail_readback, fail_partial, fail_pending;
static uint32_t staged[FSR_LEAN_SLOTS * SLOT_WORDS];
static char lean_trigger[128], full_trigger[128], auto_trigger[128];
static uint64_t now = 1000;

static uint64_t fsr_lean_now_ms(void) { return now; }

static int switch_at(size_t offset) {
  unsigned slot = offset / MH_STREAM_SLOT;
  if (slot >= FSR_LEAN_SLOTS) return 0;
  for (unsigned j = 0; j < FSR_STREAM_SWITCHES; j++)
    if (offset % MH_STREAM_SLOT == 4u * g_fsr_lean_switch[slot][j].word) return 1;
  return 0;
}

/* Model the SDK's page-bounded reads and inject a bad readback only after a transfer. */
static int fsr_copyout(pid_t pid, uint64_t va, void *dst, size_t size) {
  assert(pid == 1);
  uint8_t *p = dst;
  while (size) {
    size_t n = 0x1000 - (va & 0xfff);
    if (n > size) n = size;
    if (va >= MH_STATE_ADDR && va + n <= MH_STATE_ADDR + sizeof state) {
      memcpy(p, (const uint8_t *)&state + (va - MH_STATE_ADDR), n);
    } else {
      uint64_t base = state.va + state.off_stream;
      assert(va >= base && va + n <= base + sizeof lists);
      memcpy(p, (const uint8_t *)lists + (va - base), n);
      if (n == 4 && switch_at(va - base)) {
        readbacks++;
        if (fail_readback) {
          fail_readback = 0;
          return -1;
        }
      }
    }
    va += n;
    p += n;
    size -= n;
  }
  return 0;
}

static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  size_t offset = va - state.va - state.off_stream;
  const uint32_t *want = src;
  uint32_t *dst = (uint32_t *)((uint8_t *)lists + offset);
  assert(pid == 1 && f && what && len <= MH_STG_SIZE && offset + len <= FSR_LEAN_SLOTS * MH_STREAM_SLOT);
  assert((offset | len) % 8 == 0 && state.copy_seq == state.copy_done);
  size_t first = 4u * g_fsr_lean_switch[0][0].word;
  size_t last = (FSR_LEAN_SLOTS - 1) * MH_STREAM_SLOT +
                4u * (g_fsr_lean_switch[FSR_LEAN_SLOTS - 1][FSR_STREAM_SWITCHES - 1].word + 2);
  assert(offset == (first & ~(size_t)7) && offset + len == ((last + 7) & ~(size_t)7));
  unsigned covered = 0;
  for (size_t i = 0; i < len / 4; i++) {
    if (switch_at(offset + i * 4)) covered++;
    else assert(dst[i] == want[i]);
  }
  assert(covered == SWITCHES);
  transfer_offset = offset;
  transfer_bytes = len;
  transfers++;
  state.copy_seq++;
  if (fail_pending) {
    fail_pending = 0;
    memcpy(staged, src, len);
    return -2;
  }
  state.copy_done = state.copy_seq;
  if (fail_partial) {
    fail_partial = 0;
    memcpy(dst, src, len / 2);
    return -2;
  }
  memcpy(dst, src, len);
  return 0;
}

/* menu_logic.h's side of the advanced page's GPU load row (main.c includes it before leaninject.h) */
#ifdef FSR_SHARP
#include "compare.h"
#define FSR_PROFILES 1
static struct fsr_ab g_ab;
static int g_filter_desired;
#endif
static int g_lean_pick, g_lean_menu_owed, g_lean_live_shown = -1;
#define FSR_LEAN_TRIGGER lean_trigger
#define FSR_FULL_TRIGGER full_trigger
#define FSR_LEAN_AUTO_TRIGGER auto_trigger
#include "leaninject.h"

static void build_lists(uint32_t stream[8][SLOT_WORDS]) {
  memset(stream, 0, sizeof lists);
  for (int slot = 0; slot < 8; slot++) {
    uint32_t ovn, ov[3] = {0}, cap[2];
    int solo = slot >= FSR_LEAN_SLOTS;
    state.slot_words[slot] = lp_build_stream(stream[slot], solo ? slot - 6 : slot / LP_NVAR,
                                             solo ? 0 : slot % LP_NVAR, solo, ov, &ovn, cap);
    memcpy(state.slot_ov[slot], ov, sizeof ov);
    memcpy(state.slot_cap[slot], cap, sizeof cap);
  }
}

static void touch(const char *file) {
  FILE *f = fopen(file, "w");
  assert(f && fclose(f) == 0);
}

static void tick(FILE *log, unsigned copies) {
  struct mh_state before = state;
  transfers = readbacks = 0;
  now += 1000;
  fsr_lean_triggers(log, 42);
  fsr_lean_tick(1, log, &before, 42, (struct fsr_lean_decision){0});
  assert(transfers == copies);
  before.copy_seq = state.copy_seq;
  before.copy_done = state.copy_done;
  assert(memcmp(&before, &state, sizeof state) == 0);
  assert(access(lean_trigger, F_OK) != 0 && access(full_trigger, F_OK) != 0 && access(auto_trigger, F_OK) != 0);
}

static void test_transfer(FILE *log) {
  state = (struct mh_state){.magic = MH_MAGIC, .va = 0x202200000ull, .stage = 5, .hist = 17,
                            .nvar = LP_NVAR, .solo0 = 6, .pipe_kind = LP_NPIPES, .size = g_lp->total,
                            .off_stream = g_lp->off_stream};
  g_va = state.va;
  g_fsr_lean_mode = 0;
  g_fsr_lean_live = FSR_LIST_FULL;
  g_fsr_lean_request = FSR_LEAN_AUTO;
  g_lean_pick = 0;
  fsr_lean_start(log, now);
  assert(g_fsr_lean_request == FSR_LEAN_AUTO && !g_fsr_lean_manual_pending && g_lean_live_shown == 0);
  build_lists(lists);
  tick(log, 0);

#ifdef FSR_SHARP
  /* A corrupt third header must not be masked by a valid Full/Slim layout. */
  unsigned filter_word = g_fsr_lean_switch[2][2].word;
  uint32_t saved_filter = lists[2][filter_word];
  lists[2][filter_word] ^= 0x00100000u;
  g_filter_desired = 1;
  tick(log, 0);
  assert(!g_fsr_filter_skip && g_fsr_lean_retry_ms > now);
  lists[2][filter_word] = saved_filter;
  fsr_lean_rebuilt(1);
  tick(log, 1);
  assert(g_fsr_filter_skip && !g_fsr_lean_mode && readbacks == SWITCHES);
  build_lists(expected);
  assert(!memcmp(lists, expected, sizeof lists));
  tick(log, 0);
#endif
  touch(lean_trigger);
  tick(log, 1);
  assert(g_fsr_lean_mode && readbacks == SWITCHES);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_LEAN);
  tick(log, 0);
  build_lists(expected);
  assert(memcmp(lists, expected, sizeof lists) == 0);
  printf("test-leaninject: one %zu-byte transfer at offset %#zx, %u headers verified\n",
         transfer_bytes, transfer_offset, (unsigned)SWITCHES);

#ifdef FSR_SHARP
  g_filter_desired = 0;
  tick(log, 1);
  assert(!g_fsr_filter_skip && g_fsr_lean_mode && readbacks == SWITCHES);
  build_lists(expected);
  assert(!memcmp(lists, expected, sizeof lists));
#endif
  touch(lean_trigger);
  touch(auto_trigger);
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_LEAN);
  touch(lean_trigger);
  touch(full_trigger);
  touch(auto_trigger);
  tick(log, 1);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_FULL && !g_fsr_lean_mode);
  touch(auto_trigger);
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_AUTO);
  build_lists(expected);
  assert(memcmp(lists, expected, sizeof lists) == 0);

#ifdef FSR_SHARP
  g_lean_pick = FSR_LEAN_FORCE_FULL;
  g_ab.phase = 1;
  g_filter_desired = g_lean_menu_owed = 1;
  tick(log, 1);
  assert(g_fsr_lean_mode && g_fsr_filter_skip && g_lean_pick == FSR_LEAN_FORCE_FULL);
  g_ab.phase = 2;
  tick(log, 0);
  assert(g_lean_pick == FSR_LEAN_FORCE_FULL);
  g_ab.phase = 0;
  g_filter_desired = 0;
  g_lean_menu_owed = 1;
  tick(log, 1);
  assert(!g_fsr_lean_mode && !g_fsr_filter_skip && g_fsr_lean_request == FSR_LEAN_FORCE_FULL);
  touch(auto_trigger);
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_AUTO);
#endif
  unsigned sw = g_fsr_lean_switch[1][0].word;
  uint32_t original = lists[1][sw];
  lists[1][sw] ^= 0x00100000;           /* a foreign NOP count */
  touch(lean_trigger);
  tick(log, 0);
  assert(lists[1][sw] != original && g_fsr_lean_live == FSR_LIST_UNKNOWN);
  lists[1][sw] = original;
  lists[2][sw + 1] ^= 1;               /* a drifted NOP body */
  touch(lean_trigger);
  tick(log, 0);
  assert(!g_fsr_lean_mode && g_fsr_lean_live == FSR_LIST_FULL);
  lists[2][sw + 1] ^= 1;
  lists[3][0] ^= 1;                    /* outside the transfer's switches */
  touch(lean_trigger);
  tick(log, 0);
  assert(lists[3][0] != expected[3][0]);
  lists[3][0] ^= 1;
  lists[4][SLOT_WORDS - 1] = 1;         /* padding the transfer would overwrite */
  touch(lean_trigger);
  tick(log, 0);
  assert(lists[4][SLOT_WORDS - 1] == 1);
  lists[4][SLOT_WORDS - 1] = 0;
  uint32_t *metadata[] = {state.slot_words, state.slot_ov[0], state.slot_rc, state.slot_cap[0]};
  for (unsigned i = 0; i < sizeof metadata / sizeof metadata[0]; i++) {
    *metadata[i] ^= 1;                 /* no change to GPU words */
    touch(lean_trigger);
    tick(log, 0);
    *metadata[i] ^= 1;
  }

  fail_readback = 1;
  touch(lean_trigger);
  tick(log, 2);
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && memcmp(lists, expected, sizeof lists) == 0);
  fail_partial = 1;
  touch(lean_trigger);
  tick(log, 2);
  assert(!g_fsr_lean_restore && memcmp(lists, expected, sizeof lists) == 0);
  fail_pending = 1;
  touch(lean_trigger);
  tick(log, 1);
  assert(g_fsr_lean_restore && g_fsr_lean_live == FSR_LIST_UNKNOWN);
  tick(log, 0);                       /* the staging area still belongs to the first transfer */
  assert(g_fsr_lean_restore);
  memcpy((uint8_t *)lists + transfer_offset, staged, transfer_bytes);
  state.copy_done = state.copy_seq;
  tick(log, 1);
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && memcmp(lists, expected, sizeof lists) == 0);
  /* The menu's row: applied at the loop's next second, beaten by a trigger file in the same second, and shown as what
   * runs; a trigger file sets the row too. */
  g_lean_pick = FSR_LEAN_FORCE_LEAN; g_lean_menu_owed = 1;
  tick(log, 1);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_LEAN && g_fsr_lean_mode && g_lean_live_shown == 1 && !g_lean_menu_owed);
  g_lean_pick = FSR_LEAN_FORCE_FULL; g_lean_menu_owed = 1;
  touch(lean_trigger);
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_LEAN && g_lean_pick == FSR_LEAN_FORCE_LEAN && g_fsr_lean_mode);
  g_lean_pick = FSR_LEAN_FORCE_FULL; g_lean_menu_owed = 1;
  tick(log, 1);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_FULL && !g_fsr_lean_mode && g_lean_live_shown == 0);
  g_lean_pick = FSR_LEAN_AUTO; g_lean_menu_owed = 1;
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_AUTO && !g_fsr_lean_manual_pending && !g_fsr_lean_mode);
  g_lean_pick = FSR_LEAN_FORCE_LEAN;   /* changed without the menu's flag: nothing happens */
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_AUTO);
  g_lean_pick = FSR_LEAN_AUTO;
  touch(full_trigger);
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_FULL && g_lean_pick == FSR_LEAN_FORCE_FULL);
  touch(auto_trigger);
  tick(log, 0);
  assert(g_fsr_lean_request == FSR_LEAN_AUTO && g_lean_pick == FSR_LEAN_AUTO);
  build_lists(expected);
  assert(memcmp(lists, expected, sizeof lists) == 0);
  /* A policy decision uses the same transfer as a manual request. */
  touch(auto_trigger);
  tick(log, 0);
  struct fsr_lean_decision decision = {0};
  for (unsigned i = 0; i < 28; i++) {
    now += 36;
    decision = fsr_lean_policy_feed(&g_fsr_lean_policy, now, 36, 1, 2);
    assert((decision.reason == FSR_LEAN_HEAVY) == (i == 27));
  }
  fsr_lean_tick(1, log, &state, 59, decision);
  assert(transfers == 1 && g_fsr_lean_mode && g_fsr_lean_request == FSR_LEAN_AUTO);
  fsr_lean_report(log, 60, now);

  /* A forced slim whose transfer fails is asked again once full is back (review of int35, finding 1), three times in a
   * row at most; a new choice or a rebuild starts the count again. */
  touch(full_trigger);
  tick(log, 1);
  assert(!g_fsr_lean_mode && g_fsr_lean_request == FSR_LEAN_FORCE_FULL);
  touch(lean_trigger);
  fail_readback = 1;
  tick(log, 2);                       /* lean, its readback fails, full restored */
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && g_fsr_lean_manual_pending && g_fsr_lean_forced_fails == 1);
  tick(log, 1);                       /* asked again: lean */
  assert(g_fsr_lean_mode && !g_fsr_lean_manual_pending && !g_fsr_lean_forced_fails && g_lean_live_shown == 1);
  touch(full_trigger);
  tick(log, 1);
  touch(lean_trigger);
  for (unsigned i = 1; i <= FSR_LEAN_FORCED_TRIES; i++) {
    fail_readback = 1;
    tick(log, 2);
    assert(!g_fsr_lean_mode && !g_fsr_lean_restore && g_fsr_lean_forced_fails == i &&
           g_fsr_lean_manual_pending == (i < FSR_LEAN_FORCED_TRIES));
  }
  tick(log, 0);                       /* given up: full until the next choice or rebuild */
  assert(!g_fsr_lean_mode && g_fsr_lean_request == FSR_LEAN_FORCE_LEAN);
  fsr_lean_rebuilt(1);                /* a rebuild in full under a forced slim asks for it again */
  assert(g_fsr_lean_manual_pending && !g_fsr_lean_forced_fails && g_fsr_lean_live == FSR_LIST_FULL);
  tick(log, 1);
  assert(g_fsr_lean_mode && g_fsr_lean_live == FSR_LIST_LEAN);
  fsr_lean_rebuilt(1);                /* a rebuild in the forced mode asks nothing */
  assert(!g_fsr_lean_manual_pending);
  tick(log, 0);

  /* An unknown header refuses and leaves the lists' state unknown; auto then decides nothing until a rebuild makes the
   * lists known again (finding 2), and after a refusal no automatic transfer is tried for 10 s. */
  touch(auto_trigger);
  tick(log, 0);
  sw = g_fsr_lean_switch[2][1].word;
  original = lists[2][sw];
  lists[2][sw] ^= 0x00200000;
  struct fsr_lean_decision trial = {.reason = FSR_LEAN_TRIAL};
  fsr_lean_tick(1, log, &state, 70, trial);
  assert(transfers == 0 && g_fsr_lean_live == FSR_LIST_UNKNOWN && g_lean_live_shown == -1 && g_fsr_lean_retry_ms > now);
  lists[2][sw] = original;
  fsr_lean_tick(1, log, &state, 71, trial);   /* within 10 s of the refusal: not tried */
  assert(transfers == 0 && g_fsr_lean_mode);
  fsr_lean_rebuilt(1);                        /* the lists are lean, as g_fsr_lean_mode built them */
  assert(g_fsr_lean_live == FSR_LIST_LEAN && g_lean_live_shown == 1 && !g_fsr_lean_retry_ms && !g_fsr_lean_manual_pending);
  fsr_lean_tick(1, log, &state, 72, trial);
  assert(transfers == 1 && !g_fsr_lean_mode && g_fsr_lean_live == FSR_LIST_FULL);
  transfers = 0;

  /* A session whose config asks for slim: the lists are built full, and the first tick on the FT lists makes them lean. */
  g_fsr_lean_mode = 0;
  g_fsr_lean_live = FSR_LIST_FULL;
  build_lists(lists);
  g_lean_pick = FSR_LEAN_FORCE_LEAN;
  fsr_lean_start(log, now);
  assert(g_fsr_lean_request == FSR_LEAN_FORCE_LEAN && g_fsr_lean_manual_pending && g_lean_live_shown == 0);
  tick(log, 1);
  assert(g_fsr_lean_mode && g_lean_live_shown == 1 && !g_fsr_lean_manual_pending);
  tick(log, 0);
#ifdef FSR_SHARP
  g_lean_pick = FSR_LEAN_FORCE_ULTRA;
  g_filter_desired = 1;
  g_lean_menu_owed = 1;
  tick(log, 1);
  assert(g_fsr_lean_mode && g_fsr_filter_skip && g_fsr_lean_request == FSR_LEAN_FORCE_ULTRA);
  g_lean_pick = FSR_LEAN_FORCE_FULL;
  g_filter_desired = 0;
  g_lean_menu_owed = 1;
  tick(log, 1);
  assert(!g_fsr_lean_mode && !g_fsr_filter_skip);
#endif
  /* and one that asks for full: nothing to write */
  g_fsr_lean_mode = 0;
  g_fsr_lean_live = FSR_LIST_FULL;
  build_lists(lists);
  g_lean_pick = FSR_LEAN_FORCE_FULL;
  fsr_lean_start(log, now);
  tick(log, 0);
  assert(!g_fsr_lean_mode && g_fsr_lean_request == FSR_LEAN_FORCE_FULL && !g_fsr_lean_manual_pending);
  g_lean_pick = 0;
}

struct simulation { struct fsr_lean_policy p; uint64_t us; unsigned changes; };

static enum fsr_lean_reason interval(struct simulation *s, unsigned us, int eligible) {
  s->us += us;
  struct fsr_lean_decision d = fsr_lean_policy_feed(&s->p, s->us / 1000, us / 1000.0, eligible, 2);
  if (d.reason) {
    assert(d.means[0] > 0 && d.means[1] > 0);
    if (d.reason == FSR_LEAN_TRIAL) assert(d.means[2] <= FSR_LEAN_LIGHT_MS);
    fsr_lean_policy_change(&s->p, d.reason != FSR_LEAN_TRIAL, s->us / 1000, d.reason);
    s->changes++;
  }
  return d.reason;
}

static void intervals(struct simulation *s, unsigned n, unsigned us, int eligible) {
  for (unsigned i = 0; i < n; i++) assert(!interval(s, us, eligible));
}

static void test_policy(void) {
  struct simulation s = {.p.hold_s = FSR_LEAN_HOLD_S};
  intervals(&s, 1792, 33300, 1);          /* steady 30 Hz */
  intervals(&s, 27, 36000, 1);
  assert(interval(&s, 36000, 1) == FSR_LEAN_HEAVY);
  assert(s.us - 1792ull * 33300 == 1008000);
  uint64_t lean_at = s.us;

#ifdef FSR_SHARP
  intervals(&s, 32, 36000, 1);             /* recent Full demotion, now at the first Ultra window */
  assert(s.p.ultra && !s.p.samples);
#endif
  intervals(&s, 896, 36000, 1);           /* still late in lean: no trial, even after H */
#ifdef FSR_SHARP
  assert(s.p.ultra);
  intervals(&s, 31 * 7, 33300, 1);
  assert(s.p.ultra);
  intervals(&s, 31, 33300, 1);
  assert(!s.p.ultra && !s.p.windows);
#endif
  intervals(&s, 92, 33300, 1);            /* 3 consecutive 31-interval light windows */
  assert(interval(&s, 33300, 1) == FSR_LEAN_TRIAL);
  assert(s.us >= lean_at + 20000000);
  intervals(&s, 1952, 33300, 1);          /* the trial passes */
  assert(!s.p.lean && s.changes == 2 && s.p.hold_s == 20);

  intervals(&s, 27, 36000, 1);
  assert(interval(&s, 36000, 1) == FSR_LEAN_HEAVY);
  const unsigned holds[] = {20, 40, 80, 160, 160};
  for (unsigned i = 0; i + 1 < sizeof holds / sizeof holds[0]; i++) {
    assert(s.p.hold_s == holds[i]);
    uint64_t start = s.us;
    while (s.us + 33300 < start + holds[i] * 1000000ull) assert(!interval(&s, 33300, 1));
    enum fsr_lean_reason reason;
    do { reason = interval(&s, 33300, 1); } while (!reason && s.us < start + (holds[i] + 2) * 1000000ull);
    assert(reason == FSR_LEAN_TRIAL);
    intervals(&s, 7, 36000, 1);
    assert(interval(&s, 36000, 1) == FSR_LEAN_TRIAL_FAILED && s.p.hold_s == holds[i + 1]);
  }
  for (unsigned i = 0; i < 10; i++) {     /* alternating good and bad seconds stay lean */
    intervals(&s, 31, 33300, 1);
    intervals(&s, 28, 36000, 1);
  }
  while (!interval(&s, 33300, 1)) assert(s.us / 1000 - s.p.since <= 162000);
  assert(!s.p.lean);
  intervals(&s, 1802, 33300, 1);
  assert(s.p.hold_s == 20);
  assert(s.changes == 12);

  s = (struct simulation){.p.hold_s = FSR_LEAN_HOLD_S};
  for (unsigned i = 0; i < 40; i++) {      /* alternating half-seconds never enter lean */
    intervals(&s, 14, 36000, 1);
    intervals(&s, 16, 33300, 1);
  }
  intervals(&s, 1, 120000, 1);          /* isolated hitch, followed by a healthy window */
  intervals(&s, 28, 33300, 1);
  intervals(&s, 27, 36000, 1);
  intervals(&s, 300, 36000, 0);            /* menu/capture/recovery resets the partial window and streak */
  intervals(&s, 27, 36000, 1);
  intervals(&s, 1, 200000, 1);            /* gap resets them again */
  intervals(&s, 1, 0, 1);                 /* duplicate/non-increasing timestamps */
  intervals(&s, 64, 66667, 1);            /* too few intervals per window */
  intervals(&s, 27, 36000, 1);
  assert(interval(&s, 36000, 1) == FSR_LEAN_HEAVY);
  assert(s.changes == 1);
  s = (struct simulation){.p.hold_s = FSR_LEAN_HOLD_S};
  for (unsigned i = 0; i < 700; i++) interval(&s, i % 2 ? 38000 : 29000, 1);
  assert(s.changes == 1 && s.p.lean);  /* 33.5 ms average hides persistent jitter */
  s = (struct simulation){.p.hold_s = FSR_LEAN_HOLD_S};
  for (unsigned i = 0; i < 32; i++) interval(&s, i % 2 ? 35500 : 31100, 1);
  assert(s.changes == 1 && s.p.lean);
#ifdef FSR_SHARP
  intervals(&s, 1, 33300, 0);
  intervals(&s, 27, 37500, 1);
  intervals(&s, 1, 33300, 0); /* menu separates the windows */
  intervals(&s, 31, 37500, 1);
  assert(!s.p.ultra);
  intervals(&s, 1, 37500, 1);
  assert(s.p.ultra);
  intervals(&s, 31 * 7, 33300, 1);
  intervals(&s, 1, 200000, 1);
  intervals(&s, 31 * 7, 33300, 1);
  assert(s.p.ultra);
  intervals(&s, 31, 33300, 1);
  assert(!s.p.ultra);
#endif
  /* Do not retry Full on one-sided stutter hidden by good means. */
  struct fsr_lean_policy recovery = {.lean=1, .hold_s=20};
  for (unsigned i=0; i<31*6; i++)
    assert(!fsr_lean_policy_feed(&recovery, 22000+34*i, 33.3, 1, i%31<3 ? 3 : 2).reason);
  assert(!recovery.windows);
  for (unsigned i=0; i<31*6; i++)
    assert(!fsr_lean_policy_feed(&recovery, 30000+34*i, i%31<5 ? 35 : 33, 1, 2).reason);
  assert(!recovery.windows);
  /* Gaps split the ten-sample probe. Long loading stalls never count as a burst. */
  s = (struct simulation){.p.hold_s = FSR_LEAN_HOLD_S};
  fsr_lean_policy_change(&s.p, 0, 0, FSR_LEAN_TRIAL);
  intervals(&s, 7, 36000, 1);
  intervals(&s, 1, 200000, 1);
  intervals(&s, 2, 36000, 1);
  intervals(&s, 2, 67000, 1);
  intervals(&s, 5, 36000, 1);
  assert(interval(&s, 36000, 1) == FSR_LEAN_TRIAL_FAILED);
  /* A trial that fails after ten seconds should also back off. */
  s = (struct simulation){.p.hold_s = FSR_LEAN_HOLD_S};
  fsr_lean_policy_change(&s.p, 0, 0, FSR_LEAN_TRIAL);
  intervals(&s, 16 * 18, 33300, 1);
  intervals(&s, 27, 36000, 1);
  assert(interval(&s, 36000, 1) == FSR_LEAN_TRIAL_FAILED && s.p.hold_s == 40);
  /* Identical submission times, uneven display cadence. A single 1/3 pair
   * per window must not force a change. Repeated pairs must do so. */
  struct fsr_lean_policy burst = {.hold_s = FSR_LEAN_HOLD_S};
  for (int i = 0; i < 9; i++) assert(!fsr_lean_policy_feed(&burst, 39*i, 39, 1, 2).reason);
  assert(fsr_lean_policy_feed(&burst, 390, 39, 1, 2).reason == FSR_LEAN_HEAVY);
  struct fsr_lean_policy cadence = {.hold_s = FSR_LEAN_HOLD_S};
  for (unsigned i = 0; i < 64; i++) {
    unsigned flips = i % 16 == 0 ? 1 : i % 16 == 1 ? 3 : 2;
    assert(!fsr_lean_policy_feed(&cadence, 34 * i, 33.3, 1, flips).reason);
  }
  for (unsigned i = 0; i < 32; i++) {
    unsigned flips = i % 8 == 0 ? 1 : i % 8 == 1 ? 3 : 2;
    assert(fsr_lean_policy_feed(&cadence, 3000 + 34 * i, 33.3, 1, flips).reason ==
           (i == 31 ? FSR_LEAN_HEAVY : FSR_LEAN_NO_CHANGE));
  }
  fsr_lean_policy_change(&cadence, 1, 5000, FSR_LEAN_HEAVY);
  for (unsigned i = 0; i < 31 * 25; i++)
    assert(!fsr_lean_policy_feed(&cadence, 5000 + 34 * i, 33.3, 1, i % 2 ? 3 : 1).reason);
#ifdef FSR_SHARP
  assert(cadence.ultra);
  s = (struct simulation){.p = {.lean=1, .adaptive_sharp=1, .hold_s=160}};
  intervals(&s, 10, 39000, 1);
  assert(s.p.ultra && !s.p.shed);
  intervals(&s, 9, 39000, 1);
  assert(!s.p.shed);
  intervals(&s, 1, 39000, 1);
  assert(s.p.shed);
  /* Persistent pressure right after Full drops out. Count across the
   * one-second boundary, but never across a menu, gap or tier change. */
  s = (struct simulation){.p = {.lean=1, .adaptive_sharp=1, .hold_s=160}};
  intervals(&s, 28, 36000, 1);
  intervals(&s, 12, 33300, 1);
  assert(!s.p.ultra);
  intervals(&s, 1, 200000, 1);
  intervals(&s, 31, 35400, 1);
  assert(!s.p.ultra);
  intervals(&s, 1, 35400, 1);
  assert(s.p.ultra && !s.p.shed);
  intervals(&s, 32, 35400, 1);
  assert(!s.p.shed);
  s = (struct simulation){.p = {.lean=1, .hold_s=160}};
  for (int i=0; i<40; i++) interval(&s, i%4 ? 35400 : 66700, 1);
  assert(!s.p.ultra);
  s = (struct simulation){.p = {.lean=1, .adaptive_sharp=1, .hold_s=160}, .us=6000000};
  intervals(&s, 53, 37500, 1);
  assert(!s.p.ultra);
  intervals(&s, 1, 37500, 1);
  assert(s.p.ultra && !s.p.shed);
  assert(!fsr_scale_allowed(&s.p, 1, 0) && fsr_scale_allowed(&s.p, 1, 1));
  assert(fsr_scale_allowed(&s.p, 0, 0));
  intervals(&s, 54, 37500, 1);
  assert(s.p.ultra && s.p.shed);
  assert(fsr_scale_allowed(&s.p, 1, 0));
  s.p.scale_first = 1;
  intervals(&s, 31*16, 33300, 1);
  assert(s.p.ultra && s.p.shed);
  s.p.scale_first = 0;
  intervals(&s, 31*8, 33300, 1);
  assert(s.p.ultra && !s.p.shed);
  intervals(&s, 31*8, 33300, 1);
  assert(!s.p.ultra && !s.p.shed);
  assert(!fsr_scale_allowed(&s.p, 1, 0) && fsr_scale_allowed(&s.p, 1, 1));
#endif
  assert(fsr_lean_ring_count(3, UINT32_MAX - 2) == 6);
  assert(fsr_lean_ring_count(10, 10) == 0 && fsr_lean_ring_count(10, 11) == 0);
  assert(fsr_lean_ring_count(40, 10) == 30 && fsr_lean_ring_count(41, 10) == 0);
  puts("test-leaninject: steady, heavy, hold, passing trial, capped backoff, oscillation, ineligibility, gaps and wrap passed");
}

static void test_tables(void) {
  size_t bytes = 2ull * LP_NVAR * FT.npasses * FT.table_sz;
  uint8_t *actual = calloc(1, bytes), *expected = calloc(1, bytes);
  assert(actual && expected);
  for (int i = 0; i < 4; i++) {
    g_game[0] += 65536; g_ext_desc[0][0]++;
    if (i == 2) { g_va += 65536; g_hdr = !g_hdr; g_disp_fmt = g_hdr ? 50 : 56; }
    memset(actual, 0, bytes);
    memset(expected, 0, bytes);
    lp_build_tables(actual, 1);
    for (int k = 0; k < 2; k++) for (int h = 0; h < LP_NVAR; h++) for (uint32_t p = 0; p < FT.npasses; p++)
      lp_build_table((uint32_t *)(expected + ((k*LP_NVAR+h)*FT.npasses+p)*FT.table_sz), &FT.passes[p], k);
    assert(!memcmp(actual, expected, bytes));
  }
  free(actual); free(expected);
}
int main(void) {
  char dir[] = "/tmp/test-leaninject.XXXXXX";
  assert(mkdtemp(dir));
  snprintf(lean_trigger, sizeof lean_trigger, "%s/fsr_lean", dir);
  snprintf(full_trigger, sizeof full_trigger, "%s/fsr_full", dir);
  snprintf(auto_trigger, sizeof auto_trigger, "%s/fsr_lean_auto", dir);
  FILE *log = tmpfile();
  assert(log);
  g_lp = &FT;
#ifdef FSR_RES_TOGGLE
  assert(lp_ft_select(60));
#endif
  test_transfer(log);
  test_tables();
#ifdef FSR_RES_TOGGLE
  assert(lp_ft_select(55));
  test_transfer(log);
  test_tables();
  assert(lp_ft_select(50));
  test_transfer(log);
  test_tables();
#endif
  fclose(log);
  assert(rmdir(dir) == 0);
  test_policy();
  return 0;
}

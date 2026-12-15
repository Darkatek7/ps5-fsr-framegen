/* SPDX-License-Identifier: GPL-3.0-or-later
 * Live scale changes run on the injector's single control thread. The game
 * continues to present real frames and service staging copies throughout. */
#pragma once
#include "drs.h"
#include "drs_scale.h"
#if !defined(FSR_CP_CLEAR) || !defined(FSR_SEQ_GATE) || !defined(FSR_FG_WAIT) || !defined(FSR_DEPTH_HOOK)
#error "DRS requires fresh vector records, the gate, automatic arming and hooked depth"
#endif

static struct fsr_drs g_drs;
static int g_drs_stopped;
/* Require the full initial copy check once. Later transitions have their own
 * readback and GPU checks, and keep the guard until the new size is stable. */
static int drs_ready(void) {
  return g_ca.st == FSR_CA_HEALTHY || (g_ca.st == FSR_CA_ARMED && g_drs.settle_until);
}
#define DRS_FIELD(x) (MH_STATE_ADDR + offsetof(struct mh_state, x))
static int drs_put(pid_t pid, uint64_t addr, uint32_t v) {
  uint32_t got;
  return !lpz_game_held(pid) && !kernel_proc_copyin(pid, &v, addr, 4) &&
         !fsr_copyout(pid, addr, &got, 4) && got == v;
}

static int drs_state(pid_t pid, struct mh_state *s) {
  return !lpz_game_held(pid) && !fsr_copyout(pid, MH_STATE_ADDR, s, sizeof *s) &&
         fsr_lean_is_ft(s) && s->drs_hold && !s->cap_req && !s->dbl_on &&
         s->copy_seq == s->copy_done && s->stg == g_stg;
}

/* Once both producers have stopped, take a completed ring sample. Require
 * progress past everything queued and proof of the last submitted list. */
static int drs_drain(pid_t pid, struct mh_state *s, int initial) {
  struct fsr_cp m;
  uint64_t first = 0, end = 0;
  uint32_t appends = 0;
  for (int i = 0; i < 120; i++) {
    usleep(10000);
    if (!drs_state(pid, s) || !fsr_cp_ctl_read(pid, &m) || m.armed || m.kill) return 0;
    unsigned k = (s->ring_i - 2) & 31;
    if (!s->ring[k].flips || s->ring[k].pending > 16) continue;
    if (!first || m.n != appends) {
      first = s->calls;
      end = s->ring[k].flips + s->ring[k].pending + 4;
      appends = m.n;
    } else if (s->calls >= first + 8 && s->ring[k].flips >= end) {
      /* A failed load can have cleared the stamps without ever submitting
       * a list. Only the original drain has a known running sequence. */
      if (!initial) return 1;
      struct fsr_cp_gpu gpu;
      unsigned slot = appends % FSR_CP_NSLOT;
      if (fsr_copyout(pid, fsr_cp_ctl() + FSR_CP_GPU + slot * sizeof gpu, &gpu, sizeof gpu) ||
          (uint32_t)gpu.tag != appends || gpu.tag >> 32 != (FSR_CP_TAG | slot)) continue;
#ifdef FSR_PAIR_SLOT
      uint32_t stamped;
      if (fsr_copyout(pid, g_va + FT.off_const + 48ull * FSR_PAIR_SLOT, &stamped, sizeof stamped) ||
          stamped != (uint32_t)s->gen_frames) continue;
#endif
      return 1;
    }
  }
  return 0;
}

static int drs_scale(pid_t pid, int current, int target) {
  uint8_t want[FSR_TAA2U_LEN], have[FSR_TAA2U_LEN];
  float scale, next = target / 100.0f;
  fsr_drs_source(want, BASE);
  if (target > RES_VAL[g_res_boot] || !fsr_drs_pct(next) || lpz_game_held(pid) ||
      fsr_copyout(pid, BASE + FSR_TAA2U_RVA, have, sizeof have) || memcmp(have, want, sizeof have) ||
      fsr_copyout(pid, FSR_DRS_ADDR, &scale, sizeof scale) || fsr_drs_pct(scale) != current) return 0;
  return !kernel_proc_copyin(pid, &next, FSR_DRS_ADDR, sizeof next) &&
         !fsr_copyout(pid, FSR_DRS_ADDR, &scale, sizeof scale) && scale == next;
}

enum drs_sample { DRS_UNREADABLE, DRS_CHANGED, DRS_MISSING, DRS_COLOUR, DRS_GEOMETRY, DRS_VALID };
static unsigned drs_width(const uint32_t *d) { return (((d[2] & 0x3fff) << 2) | d[1] >> 30) + 1; }
static unsigned drs_height(const uint32_t *d) { return ((d[2] >> 14) & 0x3fff) + 1; }

static enum drs_sample drs_observe(pid_t pid, struct fsr_pub *p, const struct fsr_res_seq *r) {
  if (!fsr_up_read(pid, p) || !p->calls) return DRS_UNREADABLE;
  fsr_measure_desc(pid, p);
  uint64_t seq;
  if (fsr_copyout(pid, FSR_PUB_FIELD(seq), &seq, sizeof seq) || p->seq != seq) return DRS_CHANGED;
  if (!p->desc[0] || !p->desc[1] || !p->desc[2]) return DRS_MISSING;
  const uint32_t *c = p->words[2];
  unsigned w = drs_width(c), h = drs_height(c), launch = RES_VAL[g_res_boot];
  /* The interpolation reads the 4K display pair. The game's colour input
   * can keep its launch allocation. Motion and depth are consumed at render
   * resolution and must still match the selected pipeline exactly. */
  if (!fsr_dc_base(c) || c[3] >> 28 != 9 ||
      !((w == r->w && h == r->h) || (w == 3840 && h == 2160) ||
        (w == 3840 * launch / 100 && h == 2160 * launch / 100))) return DRS_COLOUR;
  return fsr_drs_inputs(p->words[0], p->words[1], r) ? DRS_VALID : DRS_GEOMETRY;
}

static int drs_read_inputs(pid_t pid, struct fsr_pub *p, const struct fsr_res_seq *r) {
  return drs_observe(pid, p, r) == DRS_VALID;
}

static int drs_bind_inputs(pid_t pid, FILE *f, const struct fsr_res_seq *r) {
  struct fsr_pub p;
  if (!fsr_up_read(pid, &p)) return 0;
  uint64_t last = p.calls, began = fsr_lean_now_ms();
  unsigned stable = 0, count[DRS_VALID + 1] = {0}, changes = 0, calls = 0;
  unsigned w[3] = {0}, h[3] = {0};
  uint32_t pair[2][8];
#ifdef FSR_SOLIZ_SHARED
  unsigned samples = 0, match = 0;
  uint32_t extent[4] = {0};
#endif
  /* Allow up to two seconds for late surfaces. A read spanning two
   * publications is inconclusive, never proof that the inputs are good. */
  for (int i = 0; i < 200 && fsr_lean_now_ms() - began <= 2000; i++) {
    usleep(10000);
    if (lpz_game_held(pid)) return 0;
    enum drs_sample result = drs_observe(pid, &p, r);
    count[result]++;
    if (result <= DRS_CHANGED) continue;
    if (p.calls == last) continue;
    if (p.calls < last) return 0;
    last = p.calls;
    calls++;
    for (int j = 0; j < 3; j++) {
      w[j] = p.desc[j] ? drs_width(p.words[j]) : 0;
      h[j] = p.desc[j] ? drs_height(p.words[j]) : 0;
    }
#ifdef FSR_SOLIZ_SHARED
    /* The viewport and backing texture dimensions can differ. Observe both
     * on distinct calls, without weakening the descriptor checks. */
    uint32_t size[4];
    uint64_t seq;
    if (!(p.arg[1] & 7) && fsr_address(p.arg[1], 0x54) &&
        !fsr_copyout(pid, p.arg[1] + 0x44, size, sizeof size) &&
        !fsr_copyout(pid, FSR_PUB_FIELD(seq), &seq, sizeof seq) && seq == p.seq) {
      memcpy(extent, size, sizeof extent);
      samples++;
      match += size[0] == r->w && size[1] == r->h;
    }
#endif
    if (result != DRS_VALID) { stable = 0; continue; }
    if (!stable || memcmp(pair, p.words, sizeof pair)) {
      changes += stable != 0;
      memcpy(pair, p.words, sizeof pair);
      stable = 1;
      continue;
    }
    if (++stable < 3) continue;
    fprintf(f, "fsr: DRS inputs ready after %lu ms, %u calls, motion %ux%u depth %ux%u colour %ux%u\n",
            (unsigned long)(fsr_lean_now_ms()-began), calls, w[0],h[0],w[1],h[1],w[2],h[2]);
    memset(g_fsr_hook, 0, sizeof g_fsr_hook);
    memcpy(g_fsr_hook, pair, sizeof pair);
    for (unsigned j = 0; j < 2; j++) {
      memcpy(g_ext_desc[j], pair[j], sizeof pair[j]);
      g_ext_addr[j] = fsr_dc_base(pair[j]);
      g_ext_w[j] = r->w;
      g_ext_h[j] = r->h;
      g_ext_sw[j] = (pair[j][3] >> 20) & 31;
    }
    /* A depth candidate from a previous size cannot be used as fallback. */
    g_ext_addr[6] = 0;
    g_dp_good = 0;
    g_dp_hook = g_ext_addr[1];
    g_fsr_dcn = 0;
    g_fsr_dp.stable = 0;
    return 1;
  }
#ifdef FSR_SOLIZ_SHARED
  fprintf(f, "fsr: DRS viewport %ux%u -> %ux%u, requested size in %u/%u calls\n",
          extent[0], extent[1], extent[2], extent[3], match, samples);
#endif
  fprintf(f, "fsr: DRS input timeout %lu ms, calls %u, motion %ux%u depth %ux%u colour %ux%u, "
          "unreadable=%u racing=%u missing=%u colour=%u geometry=%u valid=%u changed=%u streak=%u\n",
          (unsigned long)(fsr_lean_now_ms()-began), calls, w[0],h[0],w[1],h[1],w[2],h[2],
          count[0],count[1],count[2],count[3],count[4],count[5],changes,stable);
  return 0;
}

static int drs_load(pid_t pid, FILE *f, struct mh_state *s, int target) {
  if (!lp_ft_select(target) || !drs_state(pid, s) || FT.total > s->size) return 0;
  if (!drs_bind_inputs(pid, f, g_fsr_res)) {
    fprintf(f, "fsr: DRS no stable colour, depth and motion inputs for %ux%u\n", g_fsr_res->w, g_fsr_res->h);
    return 0;
  }
  struct fsr_cp m;
  if (!fsr_cp_ctl_read(pid, &m) || m.armed || m.kill || g_cp_level < 6) return 0;
  const struct fsr_cp_req *run = &FSR_CP_REQS[sizeof FSR_CP_REQS / sizeof *FSR_CP_REQS - 1];
  if (run->want != FSR_MK_RUN || run->stage != FSR_CP_C) return 0;
  /* Retain the launch allocation, including the display buffer. Recreate
   * the complete standalone sequence, including size-specific shaders. */
  if (!lsfg_upload(pid, f, s) || g_vg_hold || fsr_cp_verify_tables(pid, f) != 1) {
    fprintf(f, "fsr: DRS failed to verify sequence at %d%%\n", target);
    return 0;
  }
  if (fsr_cp_prepare(pid, f, s, run, m.n) != 1) return 0;
  struct mh_state got;
  struct fsr_pub p;
  if (!drs_state(pid, &got) || got.hist || got.drs_scale != target / 100.0f ||
      memcmp(got.slot_words, s->slot_words, sizeof got.slot_words) ||
      memcmp(got.slot_ov, s->slot_ov, sizeof got.slot_ov) ||
      memcmp(got.slot_cap, s->slot_cap, sizeof got.slot_cap) ||
      !drs_read_inputs(pid, &p, g_fsr_res) || memcmp(g_fsr_hook, p.words, 64) ||
      !fsr_cp_ctl_read(pid, &m) || m.kill || m.armed || m.ctl != fsr_cp_ctl() ||
      m.va != g_va || memcmp(m.desc, g_fsr_hook[0], 32)) return 0;
  uint32_t start = m.n;
  if (!drs_put(pid, FSR_CP_FIELD(armed), FSR_MK_RUN)) return 0;
  for (int i = 0; i < 100; i++) {
    usleep(10000);
    struct fsr_cp_gpu gpu[FSR_CP_NSLOT];
    if (lpz_game_held(pid) || !fsr_cp_ctl_read(pid, &m) || m.kill || m.armed != FSR_MK_RUN) return 0;
    if (m.n - start < 3 || fsr_copyout(pid, fsr_cp_ctl() + FSR_CP_GPU, gpu, sizeof gpu)) continue;
    unsigned fresh = 0;
    for (unsigned j = 0; j < FSR_CP_NSLOT; j++)
      fresh += (gpu[j].tag >> 32) == (FSR_CP_TAG | j) && (uint32_t)gpu[j].tag > start;
    if (fresh == FSR_CP_NSLOT && drs_read_inputs(pid, &p, g_fsr_res) && !memcmp(g_fsr_hook, p.words, 64)) {
      g_ca.refused_desc = m.refused[FSR_CP_DESC];
      return drs_put(pid, DRS_FIELD(drs_warm), LP_NVAR);
    }
  }
  fprintf(f, "fsr: DRS timed out waiting for fresh GPU copies at %d%%\n", target);
  return 0;
}

static void drs_switch(pid_t pid, FILE *f, int t, int target) {
  struct mh_state s;
  struct fsr_cp m;
  struct fsr_pub p;
  int old = g_drs_live;
  if (!g_drs_available || g_drs_failed || !g_fsr_res_known || g_ca_manual ||
      !drs_ready() || g_menu_open || g_vg_hold || g_fsr_lean_restore ||
      g_fsr_lean_manual_pending || target == old || target > RES_VAL[g_res_boot] ||
      !drs_read_inputs(pid, &p, g_fsr_res) || !fsr_cp_ctl_read(pid, &m) || m.kill ||
      m.armed != FSR_MK_RUN || memcmp(m.desc, p.words[0], 32) ||
      fsr_copyout(pid, MH_STATE_ADDR, &s, sizeof s) || !fsr_lean_is_ft(&s) ||
      s.cap_req || s.drs_hold || s.drs_warm || s.dbl_on || s.copy_seq != s.copy_done) return;
  fprintf(f, "t=%d fsr: DRS request %d%% -> %d%%, launch %d%%\n", t, old, target, RES_VAL[g_res_boot]);
  fsr_lean_discontinuity();
  fsr_queue_reset(&g_queue);
  g_measuring = 0;
  g_timings = (struct fsr_timings){0};
  if (g_bench.running || g_bench.done) g_bench.mixed = 1;
  fsr_ca_guard(f, 1);
  if (access(FSR_CA_GUARD, F_OK)) {
    g_drs_failed = 1;
    fprintf(f, "t=%d fsr: DRS paused, could not set copy guard\n", t);
    return;
  }
  uint64_t began = fsr_lean_now_ms();
  int held = drs_put(pid, DRS_FIELD(drs_hold), 1);
  int ready = held && drs_put(pid, FSR_CP_FIELD(armed), 0) && drs_drain(pid, &s, 1);
#ifdef FSR_SOLIZ_SHARED
  /* Once drained, no list can still read the arena. A larger FG sequence
   * reuses its storage, so never carry its tables or TAA state across sizes. */
  if (ready) {
    free(g_soliz.mem);
    memset(&g_soliz, 0, sizeof g_soliz);
  }
#endif
  int changed = ready && drs_scale(pid, old, target);
  int ok = changed && drs_load(pid, f, &s, target);
  if (!ok) {
    g_drs_failed = 1;
    fprintf(f, "t=%d fsr: DRS transition failed (hold %d, drained %d, scale %d), restoring %d%%\n",
            t, held, ready, changed, old);
    if (changed && drs_put(pid, FSR_CP_FIELD(armed), 0) && drs_drain(pid, &s, 0) &&
        drs_scale(pid, target, old)) {
      target = old;
      ok = drs_load(pid, f, &s, old);
    }
  }
  if (!ok || !drs_put(pid, DRS_FIELD(drs_hold), 0)) {
    g_drs_failed = 1;
    g_drs_stopped = 1;
    g_ca.st = FSR_CA_OFF;
    if (!lpz_game_held(pid)) {
      fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4);
      apply_live(pid);
    }
    fprintf(f, "t=%d fsr: DRS recovery incomplete, interpolation disabled, guard retained\n", t);
    notify(FG_NAME ": DRS stopped - restart game");
    return;
  }
#ifdef FSR_SOLIZ_SHARED
  /* Keep the verified copy-only blocks until the normal SOLIZ checks pass. */
  if (target == 50 && !fsr_soliz_upload(pid, f, &s))
    fprintf(f, "SOLIZ Lite: no arena after DRS, keeping Game TAA\n");
#endif
  g_drs_live = target;
  g_ca.st = FSR_CA_ARMED; g_ca.t_armed = g_ca.t_retarget = t; g_ca.n_armed = m.n;
  g_fsr_lean_fresh_ms = 0;
  memset(&g_cf, 0, sizeof g_cf);
  g_gate.at = 0;
#ifdef FSR_PAIR_SLOT
  g_pair_have = 0;
#endif
#ifdef FSR_SEQ_UIMOTION
  g_uim.at = 0;
#endif
  fsr_lean_rebuilt(pid);
  uint64_t now = fsr_lean_now_ms();
  fsr_lean_after_transfer(pid, now);
  fsr_drs_changed(&g_drs, now, target > old);
  fprintf(f, "t=%d fsr: DRS %d%% active, %ux%u, GPU copies verified in %lu ms, warming history%s\n",
          t, target, g_fsr_res->w, g_fsr_res->h, (unsigned long)(now - began), g_drs_failed ? " (rolled back, Auto paused)" : "");
  if (g_drs_failed) notify(FG_NAME ": DRS paused - previous scale restored");
}
#undef DRS_FIELD

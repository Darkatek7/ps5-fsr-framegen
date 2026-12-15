/* SPDX-License-Identifier: GPL-3.0-or-later
 * FSR test build: no frame interpolated without the game's motion vectors. The injector's side of two options, included
 * by lpz/source/mihawk/main.c after upinject.h (it uses the copy's automatic arming there).
 *
 * FSR_WAIT=1 (-DFSR_FG_WAIT, tools/fsr/build-test.sh): frame generation is held off while the FSR sequence runs and the
 * copy of the game's vectors is not armed continuously. Without the copy FSR's passes read the cleared copy image, zero
 * vectors, and every generated frame is nearly the mean of its two neighbours (the owner's clips c1 and c2 of run 72:
 * the first 40 s of every session). apply_live (menu_logic.h) asks fsr_fg_held, so every path that sets fg_on (LPZ's
 * menu, its shortcut, a rebuild's pipe_publish, also inside the ladder's watches) keeps the hold; fsr_fg_hold_tick, once
 * a second after fsr_copy_tick, applies a change of the copy's state (armed, off) that no other path would apply, and
 * says so in the log and in a toast. While held the routine in the game runs LPZ's "game only" list and asks for 30 Hz,
 * as with frame generation off: the copy's ladder judges only what its own blocks write on the GPU (fsr_cp_watch), LPZ's
 * mode guard counts those lists too, and the flip-rate watch (main.c, fsr_rate_tick) looks only while frame generation
 * is on. Held: in the FSR sequence (the state's pipe_kind, which pipe_publish writes before it calls apply_live), with
 * the automatic arming (not /data/lpz/fsr_copy_noauto), and the copy not ARMED or HEALTHY: before the first tick,
 * waiting, inside the ladder, after a mode change back to FSR, and for good when the arming is off (the guard file of an
 * attempt that did not finish, the kill switch, too many refusals; and when the upscaler hook could not be installed,
 * since then nothing ever arms the copy). The FSR list then first runs once the copy is armed,
 * well after LPZ's own mode guard (/data/lpz/modo_em_teste, 15 s) is gone: a list that crashes the game is caught by the
 * copy's guard file (/data/lpz/fsr_copy_em_teste, kept until the copy has run healthy for 20 s), which keeps the next
 * start from arming, and so from running the list.
 *
 * FSR_GATE=1 (FSR_SEQ_GATE in fsr_copy.h, tools/fsr/sequence.py): the list's gate pass (tools/fsr/gate_copy.comp) shows
 * the current frame in a list without a fresh copy, and counts on the GPU the lists it ran in and those it took the
 * current frame in; fsr_gate_report writes both every 10 s next to the CPU's own count (fsr_cp_fresh_report).
 *
 * FSR_CUT=1 (-DFSR_CUT for the copy routine and the injector, FSR_SEQ_CUT in fsr_copy.h): the copy routine keeps the
 * upscaler's input qword +0x38 in each append's record (uphook.c), and the gate (gate_copy_cut) shows the current frame
 * as well where the newest copy's record has the reset byte (+0x3d) set: a camera cut. It counts those lists in a third
 * counter, which fsr_gate_report writes in the same line. The read-only probe below (fsr: cut:) stays: on the console
 * its count of calls with the byte set and the GPU's count of cut lists should agree.
 *
 * FSR_MVCHECK=1 (FSR_SEQ_MVCHECK in fsr_copy.h; nothing in the copy routine): mv_check.comp counts the copy's invalid
 * vectors before FSR's passes read it (NaN, Inf, longer than 4000 render px, not the game's (-10000, -10000) marker; the
 * idea is ps5-mvfg's), and the gate (gate_copy[_cut]_mv) shows the current frame where the count reaches FSR_MV_MIN. It
 * counts those lists in a fourth counter and keeps the largest count of any list (tagged, so what the memory held at the
 * start does not count) and its split; fsr_gate_report writes them in a line of their own, "fsr: mvcheck:", next to the
 * gate's: a run of the console tells whether the game ever overwrites its vectors before the copy. Read only, as the rest.
 */
#pragma once
#if defined(FSR_CUT) && !defined(FSR_SEQ_CUT)
#error "FSR_CUT=1: the copy routine keeps the reset byte, but the sequence's gate does not read it (no FSR_SEQ_CUT in fsr_copy.h)"
#endif
#if defined(FSR_SEQ_UIMOTION) && !defined(FSR_SEQ_GATE)
#error "FSR_UIMOTION=1 needs FSR_GATE=1 (its counters are reported with the gate's)"
#endif
#if defined(FSR_SEQ_MVCHECK) && !defined(FSR_SEQ_GATE)
#error "FSR_MVCHECK=1 is the gate's (FSR_GATE=1)"
#endif
#if defined(FSR_SEQ_CUT) && !defined(FSR_CUT)
#error "the sequence's gate reads the reset byte (FSR_SEQ_CUT), but the copy routine does not keep it (build with FSR_CUT=1)"
#endif
#ifdef FSR_FG_WAIT
#if !defined(FSR_HOOK_COPY) || !defined(FSR_CP_SELFARM)
#error "FSR_WAIT=1 needs FSR_HOOK=copy FSR_MV=copy with the automatic arming (not FSR_AUTO=0)"
#endif
static uint32_t fsr_fg_kind(pid_t pid) {   /* the sequence the routine runs; 0 when the game cannot be read */
  uint32_t kind = 0;
  if (kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pipe_kind), &kind, 4)) return 0;
  return kind;
}
static int fsr_fg_held(pid_t pid) {
  if (fsr_fg_kind(pid) != FSR_MK_PIPE || g_ca_manual) return 0;
  return g_ca.st != FSR_CA_ARMED && g_ca.st != FSR_CA_HEALTHY;
}
static int g_fg_hold = -1;               /* as last applied: -1 not yet, 0 not held, 1 held while the copy arms, 2 held, the copy off */
static void fsr_fg_hold_tick(pid_t pid, FILE *f, int t) {
  int h = fsr_fg_held(pid) ? (g_ca.st == FSR_CA_OFF || !g_fsr_up ? 2 : 1) : 0, was = g_fg_hold;
  if (h == was) return;
  g_fg_hold = h;
  apply_live(pid);
  int fsr = fsr_fg_kind(pid) == FSR_MK_PIPE;
  if (h == 1) fprintf(f, "fsr: wait: t=%d: frame generation held off until the copy of the game's vectors is armed (the copy: %s)\n", t,
                      g_ca.st < 0 ? "not started" : fsr_ca_name(g_ca.st));
  else if (h == 2 && !g_fsr_up) fprintf(f, "fsr: wait: t=%d: the upscaler hook is not installed (its line above says why): no copy of the "
                                         "game's vectors, frame generation stays off in this mode\n", t);
  else if (h == 2) fprintf(f, "fsr: wait: t=%d: the copy of the game's vectors is off: frame generation stays off in this mode "
                              "(/data/lpz/fsr_copy_auto tries again unless the kill switch is set)\n", t);
  else if (was >= 0) fprintf(f, "fsr: wait: t=%d: frame generation on: %s\n", t, !fsr ? "another mode" :
                             g_ca_manual ? "the copy by trigger files only (fsr_copy_noauto), not waited for" : "the copy is armed");
  if (fsr && g_set.fg && !g_ca_manual && (h || was >= 0))
    notify(h == 1 ? FG_NAME ": waiting for the game's motion vectors" : h == 2 ? FG_NAME ": the copy of the motion vectors is off - frame generation stays off"
#ifdef FSR_PADFIX   /* with the menu's shortcuts (lpz/source/mihawk/padfix.h) */
                  : pf_toast("motion vectors ready - frame generation ON"));
#else
                  : FG_NAME ": motion vectors ready - frame generation ON");
#endif
}
#endif

#ifdef FSR_SEQ_GATE
#if !defined(FSR_HOOK_COPY) || !defined(FSR_CP_CLEAR)
#error "FSR_GATE=1 needs FSR_HOOK=copy FSR_MV=copy with the copy image's clear"
#endif
/* Camera cuts: without FSR_CUT=1 a cut's list has a fresh copy, and FSR interpolates across it. Whether the upscaler's
 * input marks them is measured here, read-only and from the injector alone: the routine publishes every call's input
 * block (uphook.c, fsr_pub.in); the main loop reads it 100 times a second (a game frame is 33 ms) and counts the calls
 * whose byte +0x3d (the game's reset, by ps5-mvfg's reading) is not zero, and the jumps of the field of view (the float
 * at +0x48) between two calls seen one after the other. fsr_gate_report writes both every 10 s, and the first few such
 * calls by number. Runs 79 and 80: the byte was set on the call of every cut (14 field-of-view jumps), so FSR_CUT=1 hands
 * it to the gate through the copy's record. */
#define FSR_CUT_FOV_JUMP 0.05f
static struct { uint64_t calls, prev; float fov, big; uint32_t seen, reset, jumps, nev; int have; struct { uint64_t call; uint8_t r; float a, b; } ev[4]; } g_cut;
static void fsr_cut_sample(pid_t pid) {
  struct { uint64_t seq, calls, arg[6], in[10]; } r; uint64_t again;
  _Static_assert(__builtin_offsetof(struct fsr_pub, in) == __builtin_offsetof(struct fsr_pub, seq) + 64, "fsr_pub: seq, calls, arg[6], in");
  if (kernel_proc_copyout(pid, FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, seq), &r, sizeof r) ||
      kernel_proc_copyout(pid, FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, seq), &again, 8)) return;
  if ((r.seq & 1) || again != r.seq || r.calls == g_cut.calls) return;   /* the routine is writing, or no new call */
  uint8_t rb = (uint8_t)(r.in[7] >> 40);                                  /* +0x3d */
  uint32_t fb = (uint32_t)r.in[9]; float fov; memcpy(&fov, &fb, 4);       /* +0x48 */
  int next = g_cut.have && r.calls == g_cut.calls + 1;                    /* the call right after the last one seen */
  float d = next ? fov - g_cut.fov : 0.0f; if (d < 0) d = -d;
  int jump = next && d > FSR_CUT_FOV_JUMP;
  g_cut.seen++; if (rb) g_cut.reset++; if (jump) g_cut.jumps++; if (d > g_cut.big) g_cut.big = d;
  if ((rb || jump) && g_cut.nev < 4) g_cut.ev[g_cut.nev++] = (typeof(g_cut.ev[0])){r.calls, rb, g_cut.fov, fov};
  g_cut.calls = r.calls; g_cut.fov = fov; g_cut.have = 1;
}
static void fsr_cut_report(FILE *f) {
  if (g_cut.prev && g_cut.calls > g_cut.prev) {
    fprintf(f, "fsr: cut: %lu upscaler calls, %u seen: %u with the reset byte (+0x3d) set, %u field-of-view jumps over %.2f rad "
               "(the largest change %.3f)\n", (unsigned long)(g_cut.calls - g_cut.prev), g_cut.seen, g_cut.reset, g_cut.jumps, FSR_CUT_FOV_JUMP, g_cut.big);
    for (uint32_t i = 0; i < g_cut.nev; i++)
      fprintf(f, "fsr: cut:   call %lu: reset byte %#x, field of view %.3f -> %.3f\n", (unsigned long)g_cut.ev[i].call, g_cut.ev[i].r, g_cut.ev[i].a, g_cut.ev[i].b);
  }
  g_cut.prev = g_cut.calls; g_cut.seen = g_cut.reset = g_cut.jumps = g_cut.nev = 0; g_cut.big = 0;
}

#ifdef FSR_SEQ_CUT
#define FSR_GATE_NC 3                    /* lists, without a fresh copy, at a camera cut */
#else
#define FSR_GATE_NC 2
#endif
#ifdef FSR_SEQ_MVCHECK                   /* and FSR_MVCHECK=1's: the lists with invalid vectors, the largest count, its split
                                          * (uphook.h, FSR_CP_GATE; the third word unused without FSR_CUT=1) */
#undef FSR_GATE_NC
#define FSR_GATE_NC 6
#endif
static struct { uint64_t at; uint32_t c[FSR_GATE_NC]; } g_gate;   /* the counters' address and their values at the last report */
#ifdef FSR_SEQ_UIMOTION
/* FSR_UIMOTION=1 (FSR_SEQ_UIMOTION in fsr_copy.h, tools/fsr/sequence.py; it needs FSR_GATE=1): tools/fsr/ui_motion.comp's
 * ui_draw adds each list's counts at FSR_CP_UI (uphook.h: lists, lists with moving UI, then the list's tiles with UI, moving,
 * moved by the vote, bettered by step 2's search, unsure, entries over a destination tile's list, that ran step 2, ended at a
 * zero misfit, held, held by the hold test). Every 10 s,
 * next to the gate's line: the differences, the tiles as a mean a list. Read-only, from the injector alone. */
static struct { uint64_t at; uint32_t c[12]; } g_uim;   /* (menu_logic.h has a g_ui) */
static void fsr_ui_report(pid_t pid, FILE *f) {
  uint32_t c[12]; uint64_t at = fsr_cp_ctl() + FSR_CP_UI;
  if (fsr_copyout(pid, at, c, sizeof c)) return;
  if (g_uim.at == at) {                   /* the counters start from whatever the memory held: differences only */
    uint32_t d[12];
    for (int i = 0; i < 12; i++) d[i] = c[i] - g_uim.c[i];
    double n = d[0] ? (double)d[0] : 1.0;
    fprintf(f, "fsr: ui: %u lists, %u with moving UI; tiles a list: %.1f with UI, %.2f moving (%.2f by the vote, %.2f bettered by "
               "step 2), %.2f unsure, %.2f held (%.2f by the hold test, the rest with their element), %.2f ran step 2, %.1f ended "
               "at zero; %u entries over a tile's list\n",
            d[0], d[1], d[2] / n, d[3] / n, d[4] / n, d[5] / n, d[6] / n, d[10] / n, d[11] / n, d[8] / n, d[9] / n, d[7]);
  }
  g_uim.at = at;
  for (int i = 0; i < 12; i++) g_uim.c[i] = c[i];
}
#endif
static void fsr_gate_report(pid_t pid, FILE *f) {
  fsr_cut_report(f);
#ifdef FSR_SEQ_UIMOTION
  fsr_ui_report(pid, f);
#endif
  uint32_t c[FSR_GATE_NC]; uint64_t at = fsr_cp_ctl() + FSR_CP_GATE;
  if (fsr_copyout(pid, at, c, sizeof c)) return;
  if (g_gate.at == at)                    /* the counters start from whatever the memory held: differences only */
    fprintf(f, "fsr: gate: %u lists ran the gate, %u of them without a fresh copy: the current frame shown there"
#ifdef FSR_SEQ_CUT
               "; %u at a camera cut (the newest copy's reset byte): the current frame shown there too"
#endif
               "%s\n",
            c[0] - g_gate.c[0], c[1] - g_gate.c[1],
#ifdef FSR_SEQ_CUT
            c[2] - g_gate.c[2],
#endif
#ifdef FSR_FG_WAIT
            g_fg_hold > 0 ? "; frame generation held off (the copy not armed)" :
#endif
            "");
#ifdef FSR_SEQ_MVCHECK
#ifdef FSR_RES_TOGGLE                     /* FSR_RES_PCT=toggle: this session's sequence's threshold (lsfg_build.h) */
#define FSR_MV_RMIN (g_fsr_res->mv_min)
#define FSR_MV_RSAMPLES (g_fsr_res->mv_samples)
#else
#define FSR_MV_RMIN FSR_MV_MIN
#define FSR_MV_RSAMPLES FSR_MV_SAMPLES
#endif
  if (g_gate.at == at) {                  /* the largest count is the GPU's own, over every list since the word got its tag */
    unsigned lost = c[1] - g_gate.c[1], bad = c[3] - g_gate.c[3];
    if (bad || lost >= 3)
      fprintf(f, "FSR incident: lists=%u missing=%u invalid=%u action=show_current_frame\n",
              c[0] - g_gate.c[0], lost, bad);
    char top[64] = "none";
    if ((c[4] >> 16) == FSR_CP_MVTAG && (c[4] & 0xffffu))
      snprintf(top, sizeof top, "%u (%u NaN or Inf, %u longer)", c[4] & 0xffffu, c[5] & 0xffffu, c[5] >> 16);
    fprintf(f, "fsr: mvcheck: %u lists with invalid game vectors (%u or more of the copy's %u samples NaN, Inf or longer than "
               "4000 render px): the current frame shown there; the largest count of a list so far: %s\n",
            c[3] - g_gate.c[3], FSR_MV_RMIN, FSR_MV_RSAMPLES, top);
  }
  g_gate.c[3] = c[3];
#endif
  g_gate.at = at; g_gate.c[0] = c[0]; g_gate.c[1] = c[1];
#ifdef FSR_SEQ_CUT
  g_gate.c[2] = c[2];
#endif
}
#endif

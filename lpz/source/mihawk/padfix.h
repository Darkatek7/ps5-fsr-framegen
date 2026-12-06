/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR build, FSR_PADFIX=1 or 2 (int31): the menu that never opens (this repository's issue #1: v1.0.0 on a base PS5,
 * 13.60, kstuff-ng, ShadowMount+ and OnionHEN loaded; LPZ-Framegen's issues #7 and #56 on 11.60 to 13.60). The pad hook
 * (blob.c, mh_pad, unchanged) is installed there ("controller: scePadReadState=... hook rc=0"), and still no "menu opened".
 * The menu's hold reads one word, pad_buttons, the state of the hook's last call whatever the handle, once a loop, and
 * starts its 400 ms again on any single read without the combination. Not known which of these breaks it there:
 *   - the game reads a second, idle pad after the real one, so the word the loop samples is nearly always the idle one;
 *   - another payload takes the game's import slot after LPZ, so the hook is never called;
 *   - the reads fail (pad_rc not 0), or the system holds the controller (the top bit, 0x80000000, with no buttons);
 *   - the hold breaks on single reads without the combination ("hold 5 s+ and the menu pops out", upstream's #7).
 * Included by menu_logic.h, after the menu's state; the injector's main loop calls lpz_pad_diag_start and
 * lpz_pad_diag_tick (main.c). Host test: tools/lpz/test-menu.c, the builds with -DFSR_PADFIX=1 and =2.
 *
 * FSR_PADFIX=1: evidence, and upstream's second shortcut (LPZ-Framegen 4087d8a, v1.2.1; menu_logic.h).
 *   A line in mihawk.txt about 20 s after the hook is installed, then every 60 s, and at once (at the main loop's next
 *   second) the first time a read with the menu closed sees L1+R1 or L3+R3 together, or the hook hides a combination.
 *   Read only: the game's import slot (MH_PAD_GOT), the pad words of LPZ's state (pad_buttons to pad_rc, one copy) and
 *   the flip count. pad_or is read, never cleared while the menu is closed (it is sticky then: every button the hook saw
 *   since the menu was last open). The evidence for "the hook saw it, the loop's word did not" is pad_masked: the hook
 *   counts every call whose state holds the whole menu or on/off combination (mask_c1, mask_c2) and hides it from the game.
 * FSR_PADFIX=2: 1 plus a hold that survives single reads.
 *   With the menu closed too, every read that finds pad_seq advanced takes pad_or (every state the hook saw since the
 *   read before) with pad_buttons, and clears pad_or: one write of 4 bytes into LPZ's own state, through the guarded copy,
 *   only when pad_or is not 0 and pad_seq advanced. A read that finds pad_seq where it was (the game did not read the pad:
 *   at 100 reads a second against one or two of the game's a frame, two reads in three) gives menu_tick the word it gave
 *   the read before. The first read, and the read after a refused clear, give only pad_buttons.
 *   The hold (menu_tick): a combination counts as held at a read whose word holds it; the hold ends at a read that has not
 *   seen it for more than PF_GAP_MS, starts again where it is seen after a read interval longer than PF_STALL_MS (a stalled
 *   loop, whose pad_or spans that long of presses one after another), and fires only at a read whose word holds it,
 *   PF_HOLD_MS after its start. After
 *   a fire, the next one waits until no button of any shortcut was seen for more than PF_GAP_MS, and the buttons held at
 *   the fire are no menu presses until then (no Right on "Frame generation" right after the menu opened).
 *   PF_GAP_MS = 100: the game reads its pad once a game frame, 33.3 ms at its 30 frames a second, up to 37.5 ms in heavy
 *   scenes (run 100) and about 67 ms at a late frame; 100 ms bridges a whole late frame and one more read, a quarter of the
 *   400 ms hold. A press that is only presses one after another then needs every 100 ms of the 400 to hold all three
 *   buttons, which no hand does by accident.
 *   PF_STALL_MS = 250: the main loop's own work once a second lies between two reads: 12 depth reads 3 ms apart (36 ms of
 *   sleep), the copyouts of the reports, every 5 s the log's flush (2714 logged on the console up to run 103: at most
 *   20.6 ms); with the read's own 10 ms that is near PF_GAP_MS, so a read interval alone must not end a hold before 250 ms.
 *   Longer ones (a capture, a texture scan, rest mode: seconds) restart it instead of counting as held.
 *   The clear's race (the hook's "pad_or |= b" is a load and a store; a clear between them brings the old bits back once):
 *   those bits were in the word of the read that cleared them, so they extend a press by one read and never make a new
 *   one; a hold needs 400 ms and a second fire 100 ms without any shortcut's button. A read the hook makes between this
 *   read's copy and its clear loses its bits; pad_buttons keeps the newest one, and the gap bridges the rest.
 */
#ifndef LPZ_PADFIX_H
#define LPZ_PADFIX_H
#if !defined(LPZ_FSR) || !defined(FSR_LPZ13) || !(FSR_PADFIX == 1 || FSR_PADFIX == 2)
#error "FSR_PADFIX is 1 or 2, in the FSR build with FSR_LPZ13"
#endif
#define PF_HOLD_MS 400
#define PF_GAP_MS 100
#define PF_STALL_MS 250
#define BT_ICPT 0x80000000u   /* the top bit: the blob keeps it when it hides a state; set while the system holds the pad */
#define PF_L1R1 (BT_L1 | BT_R1)
#define PF_L3R3 (BT_L3 | BT_R3)

/* "FSR Framegen: <what>. Menu: hold L1+R1+Right or L3+R3+Right" (at most 98 characters, test-menu.c checks every combo) */
static const char *pf_toast(const char *what) {
  static char m[160];
  snprintf(m, sizeof m, FG_NAME ": %s. Menu: hold %s%s", what, COMBOS[g_set.c_menu].name, pf_menu2(g_set.c_menu) ? " or L3+R3+Right" : "");
  return m;
}

/* ---- what lpz_pad_read hands menu_tick about the read it made (the diagnostic counts it there, with the tick's clock) */
static struct { uint32_t a[6], word; int valid, fresh; } g_pf_rd;   /* a: pad_buttons, pad_seq, pad_or, menu_open, pad_masked, pad_rc */
#if FSR_PADFIX >= 2
static uint32_t g_pf_seq, g_pf_word;   /* pad_seq at the read before, and the word it gave */
static int g_pf_init, g_pf_untrusted;  /* a read was made; the clear of the read before was refused */
static int g_pf_stale;                 /* reads in a row that found pad_seq where it was */
#define PF_STALE_READS 10              /* then pad_buttons, the newest state, not the word of the last read that saw new ones:
                                        * a game that stops reading its pad (a load) keeps no presses one after another held */
static uint64_t g_pf_seen_menu, g_pf_seen_fg, g_pf_seen_any;   /* the last read whose word held the menu's, the on/off, any shortcut's buttons */
static uint32_t g_pf_mute;             /* buttons held when a shortcut fired: no menu presses until all are released */
static uint64_t g_pf_prev_ms;          /* menu_tick's clock at the read before */
/* the hold of one shortcut: started where it is seen; ended by a read that has not seen it for more than PF_GAP_MS; started
 * again where it is seen after a read interval longer than PF_STALL_MS (prev: the read before's time) */
static void pf_hold(uint64_t *start, uint64_t *seen, int present, uint64_t now, uint64_t prev) {
  if (present) { if (!*start || now - prev > PF_STALL_MS) *start = now; *seen = now; }
  else if (*start && now - *seen > PF_GAP_MS) *start = 0;
}
#endif

/* ---- the diagnostic line */
static struct {
  uint64_t install_ms, t0_ms, orig, mine; int rc, started, first_done, first;   /* first: 0, 1 seen (owed), 2 written */
  const char *first_what;
  uint32_t seq0, prev_masked; uint64_t calls0; int prev_valid;
  uint32_t reads, r_cm, r_cm2, r_hookonly, r_oronly, r_l1r1, r_l3r3, r_icpt, hidden, seen;
  uint64_t run_start, run_last, run_max; int run_on;
} g_pf;
static void lpz_pad_diag_start(uint64_t orig, uint64_t mine, int rc, uint64_t now_ms) {
  g_pf.orig = orig; g_pf.mine = mine; g_pf.rc = rc; g_pf.install_ms = now_ms; g_pf.started = 1;
}
static void pf_window(uint32_t seq, uint64_t calls, uint64_t now_ms, int counts) {
  g_pf.t0_ms = now_ms; g_pf.seq0 = seq; g_pf.calls0 = calls;
  if (!counts) return;                                 /* the first window: what the reads counted before it stays */
  g_pf.reads = g_pf.r_cm = g_pf.r_cm2 = g_pf.r_hookonly = g_pf.r_oronly = g_pf.r_l1r1 = g_pf.r_l3r3 = g_pf.r_icpt = g_pf.hidden = g_pf.seen = 0;
  g_pf.run_max = 0; if (g_pf.run_on) g_pf.run_start = now_ms;   /* a run across two windows counts from here */
}
/* one read of the loop (or of a watch's poll), with the menu closed before this tick: counted */
static void pf_diag_read(const uint32_t a[6], uint32_t word, int fresh, uint64_t now) {
  if (!g_pf.started) return;
  if (g_menu_open || a[3]) { g_pf.prev_valid = 0; g_pf.run_on = 0; return; }   /* the menu open: the hook hides every state */
  uint32_t sb = a[0], cm = COMBOS[g_set.c_menu].mask, cf = COMBOS[g_set.c_fg].mask, m2 = pf_menu2(g_set.c_menu);
  g_pf.reads++;
  if ((sb & cm) == cm) {
    g_pf.r_cm++;
    if (!g_pf.run_on) { g_pf.run_on = 1; g_pf.run_start = now; }
    g_pf.run_last = now;
    if (now - g_pf.run_start > g_pf.run_max) g_pf.run_max = now - g_pf.run_start;
  } else g_pf.run_on = 0;
  if (m2 && (sb & m2) == m2) g_pf.r_cm2++;
  if ((sb & PF_L1R1) == PF_L1R1) g_pf.r_l1r1++;
  if ((sb & PF_L3R3) == PF_L3R3) g_pf.r_l3r3++;
  if (sb & BT_ICPT) g_pf.r_icpt++;
  uint32_t d = g_pf.prev_valid ? a[4] - g_pf.prev_masked : 0;   /* the hook's reads with a whole shortcut, since the read before */
  g_pf.hidden += d;
  if (d && (sb & cm) != cm && (sb & cf) != cf) g_pf.r_hookonly++;
  if (fresh && (word & cm) == cm && (sb & cm) != cm) g_pf.r_oronly++;   /* FSR_PADFIX=2: in the states since the read before only */
  g_pf.seen |= sb | a[2];
  g_pf.prev_masked = a[4]; g_pf.prev_valid = 1;
  if (!g_pf.first) {
    uint32_t w = fresh ? word | sb : sb;
    if ((w & PF_L1R1) == PF_L1R1) g_pf.first_what = "first L1+R1 together";
    else if ((w & PF_L3R3) == PF_L3R3) g_pf.first_what = "first L3+R3 together";
    else if (d) g_pf.first_what = "first shortcut the hook hid";
    if (g_pf.first_what) g_pf.first = 1;
  }
}
/* the main loop, once an iteration (a second or more): the line when it is due. Never inside a watch (no log there). */
static void lpz_pad_diag_tick(pid_t pid, FILE *f, int t, uint64_t calls, uint64_t now_ms) {
  if (!g_pf.started) return;
  uint32_t a[6];
  if (kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_buttons), a, sizeof a)) return;   /* closing, stopped */
  if (!g_pf.t0_ms) { pf_window(a[1], calls, now_ms, 0); return; }   /* the first window starts at the main loop's first tick */
  const char *why = 0;
  if (g_pf.first == 1) why = g_pf.first_what;
  else if (!g_pf.first_done && now_ms - g_pf.install_ms >= 20000 && now_ms - g_pf.t0_ms >= 10000) why = "20 s after the hook";
  else if (g_pf.first_done && now_ms - g_pf.t0_ms >= 60000) why = "every 60 s";
  if (!why) return;
  uint64_t slot = kernel_proc_getlong(pid, MH_PAD_GOT);
  uint32_t n = a[1] - g_pf.seq0; uint64_t fl = calls - g_pf.calls0;
  char other[64] = "";
#if FSR_PADFIX >= 2
  snprintf(other, sizeof other, ", only in the states since the read before %u", g_pf.r_oronly);
#endif
  fprintf(f, "t=%d pad (%s): the import slot %#lx (%s); in %lu s the hook read the pad %u times in %lu flips (%.2f a flip), "
             "the last rc %#x, the hook hid a shortcut in %u reads; of the loop's %u reads with the menu closed %u held %s "
             "(longest %lu ms), %u only in the hook's, %u held L3+R3+Right, L1+R1 together %u, L3+R3 together %u, "
             "the system's top bit %u%s; buttons seen %#x\n",
          t, why, slot, !slot ? "unreadable" : slot == g_pf.mine ? "ours" : slot == g_pf.orig ? "the system's function: our hook is gone"
                                                            : "another routine: something took the pad after LPZ",
          (now_ms - g_pf.t0_ms) / 1000, n, fl, fl ? (double)n / (double)fl : 0.0, a[5], g_pf.hidden, g_pf.reads, g_pf.r_cm,
          COMBOS[g_set.c_menu].name, g_pf.run_max, g_pf.r_hookonly, g_pf.r_cm2, g_pf.r_l1r1, g_pf.r_l3r3, g_pf.r_icpt, other, g_pf.seen);
  if (g_pf.first == 1) g_pf.first = 2;
  if (now_ms - g_pf.install_ms >= 20000) g_pf.first_done = 1;
  pf_window(a[1], calls, now_ms, 1);
}
#endif

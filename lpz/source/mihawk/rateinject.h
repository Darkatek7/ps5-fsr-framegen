/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * The injector's side of lpz_rate (ratehook.c), FSR test builds: put the routine into the padding (cave.h), point the
 * game's import of sceVideoOutSetFlipRate (MH_RATE_GOT) at it, log what the game asked for, and put the import back
 * when LPZ ends. Taken from LPZ-Framegen by Lilpez (https://github.com/Lilpez/LPZ-Framegen), fb46a6e: the slot is
 * changed only while it holds the system function (another patch may have it), and restored at the stop. Ours on top:
 * the routine's own place, checked free before it is written; the slot put back only while it still points at ours; a
 * new try every 10 loops while the slot did not hold the system function yet.
 * Included by main.c after write_code, with the copies guarded (gameguard.h).
 */
#ifndef LPZ_RATEINJECT_H
#define LPZ_RATEINJECT_H
#include "cave.h"
#include "ratehook_bin.h"            /* RATEHOOK[], written by tools/build-lpz.sh from ratehook.c */
#define LPZ_RATE_PREF 0x9369380ULL   /* the 128 bytes between VI-Patch's "First person" and "Unlock hidden settings" */
#define LPZ_RATE_MAX  0x80u
_Static_assert(sizeof RATEHOOK <= LPZ_RATE_MAX, "lpz_rate is larger than its usual place");
static uint64_t g_rate_at, g_rate_sys;   /* where the routine is; the system function the slot held */
static int g_rate_hooked, g_rate_retry;  /* the slot points at the routine; another try is due when the slot holds sys */

static void lpz_rate_install(pid_t pid, FILE *f, uint64_t sys) {
  g_rate_retry = 0;
  if (!sys) { fprintf(f, "flip-rate hook: sceVideoOutSetFlipRate not resolved: not installed\n"); return; }
  uint64_t got = kernel_proc_getlong(pid, MH_RATE_GOT);
  static uint8_t area[LPZ_CAVE_N];
  if (kernel_proc_copyout(pid, LPZ_CAVE_LO, area, sizeof area)) { fprintf(f, "flip-rate hook: the padding cannot be read: not installed\n"); return; }
  char on[160]; lpz_cave_present(area, on, sizeof on);
  int again; uint64_t at = lpz_cave_place(area, RATEHOOK, sizeof RATEHOOK, LPZ_RATE_PREF, &again);
  if (!at) {
    fprintf(f, "flip-rate hook: no room for %zu bytes in %#llx..%#llx beside the known pieces of other patches (those in use in it: %s): "
            "not installed; frame generation runs, the flip-rate watch stays\n", sizeof RATEHOOK, LPZ_CAVE_LO, LPZ_CAVE_HI, on[0] ? on : "none");
    return;
  }
  if (got != sys && got != at) {
    fprintf(f, "flip-rate hook: the game's import holds %#lx, not the system function %#lx (not bound yet, another patch, or LPZ's "
            "routine of another build): left alone, tried again every 10 loops\n", got, sys);
    g_rate_sys = sys; g_rate_retry = 1;
    return;
  }
  if (!again) {   /* written, then the whole padding read again: the routine there, every other byte as before (the
                   * SDK's copy wrote whole pages once, see copyin_by_page; the PLT and other patches share this page) */
    static uint8_t now[LPZ_CAVE_N];
    int rc = write_code(pid, at, RATEHOOK, sizeof RATEHOOK);
    if (rc || kernel_proc_copyout(pid, LPZ_CAVE_LO, now, sizeof now)) {
      fprintf(f, "flip-rate hook: writing the routine at %#lx failed (rc=%d): not installed\n", at, rc); return; }
    memcpy(area + (at - LPZ_CAVE_LO), RATEHOOK, sizeof RATEHOOK);
    size_t diff = 0, first = 0;
    for (size_t j = sizeof now; j-- > 0;) if (now[j] != area[j]) { diff++; first = j; }
    if (diff) { fprintf(f, "flip-rate hook: the routine's write left %zu bytes of the padding other than expected, the first at %#llx: "
                        "the import left alone\n", diff, LPZ_CAVE_LO + first); return; }
  }
  g_rate_at = at; g_rate_sys = sys;
  if (got == at) { g_rate_hooked = 1; fprintf(f, "flip-rate hook: already there from an earlier start: %zu bytes at %#lx, the import points at it\n", sizeof RATEHOOK, at); return; }
  if ((uint64_t)kernel_proc_getlong(pid, MH_RATE_GOT) != sys) { fprintf(f, "flip-rate hook: the import changed meanwhile: not installed\n"); return; }
  uint64_t mine = at;
  int rc = write_code(pid, MH_RATE_GOT, &mine, 8);
  got = kernel_proc_getlong(pid, MH_RATE_GOT);
  g_rate_hooked = got == at;
  fprintf(f, "flip-rate hook: %zu bytes at %#lx (%s; other patches' pieces in use in the stretch: %s), the import at %#llx was %#lx (the system "
          "function), rc=%d, now %#lx: %s\n", sizeof RATEHOOK, at, again ? "there from an earlier start" : at == LPZ_RATE_PREF ? "its usual place" : "moved",
          on[0] ? on : "none", MH_RATE_GOT, sys, rc, got, g_rate_hooked ? "installed" : "NOT installed");
}

/* every loop: another try while the slot did not hold the system function (once it does) */
static void lpz_rate_retry(pid_t pid, FILE *f, int t) {
  if (!g_rate_retry || g_rate_hooked || t % 10 != 5 || lpz_game_held(pid)) return;
  if ((uint64_t)kernel_proc_getlong(pid, MH_RATE_GOT) != g_rate_sys) return;
  fprintf(f, "t=%d flip-rate hook: the import holds the system function now: another try\n", t);
  lpz_rate_install(pid, f, g_rate_sys);
}

/* every loop: what the game asked for since the last line, at most one line in 10 loops */
static void lpz_rate_report(FILE *f, const struct mh_state *s, int t) {
  static uint32_t calls, held;
  if (!g_rate_hooked || s->game_rate_calls == calls || t % 10 != 9) return;
  uint32_t dc = s->game_rate_calls - calls, dh = s->game_rate_held - held;
  if (dh) fprintf(f, "t=%d flip rate: the game called sceVideoOutSetFlipRate %u times (last value %d), %u held at 60 Hz by the hook: "
                  "without it the flip-rate watch would have had to cure that (in all %u calls, %u held)\n", t, dc, s->game_rate_last, dh, s->game_rate_calls, s->game_rate_held);
  else fprintf(f, "t=%d flip rate: the game called sceVideoOutSetFlipRate %u times (last value %d), none held (frame generation was not "
               "at 60 Hz then, or it asked for 60 Hz; in all %u calls, %u held)\n", t, dc, s->game_rate_last, s->game_rate_calls, s->game_rate_held);
  calls = s->game_rate_calls; held = s->game_rate_held;
}

/* LPZ ends: the slot back to the system function, if it still points at ours */
static void lpz_rate_remove(pid_t pid, FILE *f) {
  if (!g_rate_hooked) return;
  uint64_t got = kernel_proc_getlong(pid, MH_RATE_GOT);
  if (got != g_rate_at) { fprintf(f, "flip-rate hook: the import holds %#lx now, not ours: left as it is\n", got); return; }
  int rc = write_code(pid, MH_RATE_GOT, &g_rate_sys, 8);
  got = kernel_proc_getlong(pid, MH_RATE_GOT);
  if (got == g_rate_sys) g_rate_hooked = 0;
  fprintf(f, "flip-rate hook: the import put back to %#lx rc=%d (now %#lx); the routine stays, unused\n", g_rate_sys, rc, got);
}
#endif

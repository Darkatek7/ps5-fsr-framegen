/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

#ifndef FSR_LEAN_TRIGGER
#define FSR_LEAN_TRIGGER "/data/lpz/fsr_lean"
#define FSR_FULL_TRIGGER "/data/lpz/fsr_full"
#endif

/* A failed rollback is retried on the next outer tick. List builds use full during recovery. */
static int g_fsr_lean_restore;

static const char *fsr_lean_mode_name(void) {
  return g_fsr_lean_restore ? "mixed" : g_fsr_lean_mode ? "lean" : "full";
}

static unsigned fsr_lean_write(pid_t pid, const struct mh_state *s, int lean, unsigned *errors) {
  unsigned written = 0;
  *errors = 0;
  for (unsigned slot = 0; slot < FSR_LEAN_SLOTS; slot++) {
    uint64_t base = s->va + s->off_stream + (uint64_t)slot * MH_STREAM_SLOT;
    for (unsigned j = 0; j < FSR_LEAN_SWITCHES; j++) {
      uint32_t word = g_fsr_lean_switch[slot][j].word;
      uint32_t count = g_fsr_lean_switch[slot][j].count;
      if (!word || word >= s->slot_words[slot] || !count || count > 255) {
        ++*errors;
        continue;
      }
      /* The blob can copy this header concurrently. Only byte 2 changes. */
      uint64_t address = base + 4ull * word + 2;
      uint8_t want = lean ? count : 0, got = 0;
      int rc = kernel_proc_copyin(pid, &want, address, 1);
      if (!rc) written++;
      if (kernel_proc_copyout(pid, address, &got, 1) || rc || got != want) ++*errors;
    }
  }
  return written;
}

static void fsr_lean_tick(pid_t pid, FILE *f, const struct mh_state *s, int t) {
  if (s->stage != 5 || g_lp != &FT || s->off_stream != g_lp->off_stream) return;
  int lean = remove(FSR_LEAN_TRIGGER) == 0;
  int full = remove(FSR_FULL_TRIGGER) == 0;
  if (!g_fsr_lean_restore && ((!lean && !full) || (lean && !full) == g_fsr_lean_mode)) return;
  int want = lean && !full && !g_fsr_lean_restore;
  unsigned errors, written = fsr_lean_write(pid, s, want, &errors);
  if (!errors) {
    g_fsr_lean_mode = want;
    g_fsr_lean_restore = 0;
    fprintf(f, "t=%d fsr: lean: mode %s (%u switches written, read back ok)\n", t, fsr_lean_mode_name(), written);
    return;
  }
  unsigned restore_errors, restored = fsr_lean_write(pid, s, 0, &restore_errors);
  g_fsr_lean_mode = 0;
  g_fsr_lean_restore = restore_errors != 0;
  fprintf(f, "t=%d fsr: lean: mode %s (%u switches written, read back FAILED on %u; restore full: %u written, read back %s)\n",
          t, want ? "lean" : "full", written, errors, restored, restore_errors ? "FAILED, will retry" : "ok");
}

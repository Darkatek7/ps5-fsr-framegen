/* SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once

/* Rewrites both block slots for the copy stage and arms them continuously: with the SOLIZ list after Game TAA (on) or
 * copy-only with the game's TAA active (off). Drains the blocks before rewriting them; the copy descriptor is checked first so
 * a block is never armed for a motion vector texture of another size. Leaves the blocks disarmed if that check or the
 * rewrite fails (the game then renders with its own upscaler and TAA). */
static int fsr_soliz_blocks(pid_t pid, FILE *f, struct mh_state *s, int on, const char *why, int t) {
  struct fsr_cp state;
  if (fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4)) {
    fprintf(f, "fsr: copy: auto: SOLIZ %s: disarm failed, no block rewrite\n", why);
    g_ca.st = FSR_CA_OFF;
    return 0;
  }
  usleep(300000);
  if (!fsr_cp_ctl_read(pid, &state) || state.armed || state.kill) {
    fprintf(f, "fsr: copy: auto: SOLIZ %s: disarm unconfirmed or kill switch set\n", why);
    g_ca.st = FSR_CA_OFF;
    return 0;
  }
  if (fsr_cp_desc(pid, f, s) != 1) {
    g_soliz.kit = 0;
    /* A size mismatch also prevents a copy-only block. Wait for steady
     * matching vectors again instead of treating this disarm as permanent. */
    fsr_ca_start(f, t, "SOLIZ waiting for compatible motion vectors");
    fprintf(f, "fsr: copy: auto: SOLIZ %s: copy descriptor not usable; blocks off, the game renders with its own TAA\n", why);
    return 0;
  }
  g_soliz.kit = on;
  struct fsr_cp_req q = {.file = 0, .name = "run", .stage = FSR_CP_C, .want = FSR_MK_RUN, .cap = 0, .need = 0, .give = 0, .ms = 0};
  if (fsr_cp_prepare(pid, f, s, &q, 0) != 1 || !fsr_cp_ctl_read(pid, &state) || state.armed || state.kill ||
      fsr_cp_put(pid, FSR_CP_FIELD(armed), FSR_MK_RUN, 4)) {
    g_soliz.kit = 0;
    fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4);
    g_ca.st = FSR_CA_OFF;
    fprintf(f, "fsr: copy: auto: SOLIZ %s: blocks could not be rewritten; blocks off, the game renders with its own TAA\n", why);
    return 0;
  }
  fprintf(f, "fsr: copy: auto: SOLIZ %s: %s blocks armed (game TAA %s)\n", why, on ? "SOLIZ" : "copy-only",
          on ? "retained" : "active");
  return 1;
}
/* Keep FG, HUD and resolution unchanged while the reference marker exists.
 * On release the caller must rebuild tables and reset history before reuse. */
static int fsr_soliz_reference(pid_t pid, FILE *f, struct mh_state *s, int t, int ref) {
  if (ref != g_soliz.reference) {
    g_soliz.reference = ref;
    if (ref && g_soliz.kit && !fsr_soliz_blocks(pid, f, s, 0, "reference", t)) return 1;
    if (!ref) { g_soliz.retry_at = t; g_soliz.fail_said = 0; }
    fprintf(f, "SOLIZ Lite: reference %s at t=%d\n", ref ? "Game TAA" : "released", t);
  }
  return ref;
}

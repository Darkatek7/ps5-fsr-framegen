/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR test build: the injector's side of FSR_RES_PCT=toggle (which of the three sequences runs) and of FSR_DEPTH=hook (FSR
 * reads the depth the game hands its upscaler). Included in lpz/source/mihawk/main.c after upinject.h; the parts without
 * state are in tools/fsr/resseq.h (host test: tools/fsr/test-res.c).
 */
#pragma once
#include "resseq.h"
#ifdef FSR_DRS
#include "drs_scale.h"
#endif

#ifdef FSR_RES_TOGGLE
/* At the injector's start, before the sequence's memory is asked for (kind_size): the sequence for the size boot3's TAA2U
 * fix makes the game render at, read from the game's code. The config cannot tell (the menu changes it while the game
 * runs), the upscaler's vectors only later (the hook is installed after the allocation). Anything but exactly boot3's 50%, 55%
 * or 60% (the game's own code, with its own changing size; another scale; another patch; unreadable): the 60% sequence is
 * set up as at any start, but the copy of the game's vectors never arms (upinject.h, fsr_copy_tick), so FSR_WAIT keeps
 * frame generation off for the session. A size the upscaler is handed that is not the chosen sequence's is refused by
 * the copy as before, and said once (fsr_ca_steady). */
#ifdef FSR_LPZ13
/* FSR_LPZ13=1: VI-Patch's 1080p option (resseq.h, fsr_taa2u_vi) sets the same two fields to the same 0.5f as boot3's 50%: the
 * 50% sequence runs. Any other foreign bytes: as before, the 60% sequence set up and frame generation off, but the toast says
 * that another patch sets the render resolution, and names VI-Patch's option (the old one asked to start the game with this
 * build loaded, which was wrong there). 21 bytes are read: VI-Patch's patch is 21, boot3's 18. */
static void fsr_res_choose(pid_t pid, FILE *f) {
  uint8_t b[FSR_TAA2U_READ] = {0}; float sc = 0.0f; int pct = -2, vi = FSR_VI_NOT;
  if (!kernel_proc_copyout(pid, BASE + FSR_TAA2U_RVA, b, sizeof b)) {
    pct = fsr_taa2u_pct(b, &sc);
#ifdef FSR_DRS
    uint8_t source[FSR_TAA2U_LEN];
    fsr_drs_source(source, BASE);
    if (!memcmp(b, source, sizeof source) && !kernel_proc_copyout(pid, FSR_DRS_ADDR, &sc, sizeof sc)) {
      pct = fsr_drs_pct(sc);
      g_drs_available = pct > 50;
    }
#endif
    float vs = 0.0f;
    if (pct == -1) { vi = fsr_taa2u_vi(b, &vs); if (vi != FSR_VI_NOT) sc = vs; if (vi == 50) pct = 50; }
  }
  g_fsr_res_known = lp_ft_select(pct);
  g_res_vi = g_fsr_res_known && vi == 50;
  if (g_fsr_res_known) {
    for (int i = 0; i < NRES; i++) if (RES_VAL[i] == pct) g_res_boot = i;   /* the menu's "(next start)" is against this */
    fprintf(f, "fsr: res: %s renders the game at %d%% (scale %.2f): the %ux%u sequence, %lu MiB, FSR_MVCHECK %u of %u "
               "samples; the config says %d%%%s\n", g_res_vi ? "VI-Patch's 1080p option (the same two fields, the same 0.5)" : "boot3's TAA2U fix",
            pct, (double)sc, g_fsr_res->w, g_fsr_res->h, (unsigned long)(FT.total >> 20), g_fsr_res->mv_min, g_fsr_res->mv_samples,
            RES_VAL[g_set.res], RES_VAL[g_set.res] == pct ? "" : g_res_vi ? " (boot3 applies it at a start where it comes before VI-Patch)"
            : " (it applies at the next start)");
    return;
  }
  lp_ft_select(60);
  const char *why = pct == -2 ? "the game's code could not be read" : pct == 0 ? "TAA2U::Update is the game's own (no fix: its own, changing size)"
                  : vi == FSR_VI_OTHER ? "VI-Patch's resolution option with another scale (720p is a third)" : "another scale or another patch there";
  fprintf(f, "fsr: res: the game's render resolution is not known: %s (%02x %02x %02x %02x %02x .. %02x %02x %02x, scale %g): frame "
             "generation stays off in this session\n", why, b[0], b[1], b[2], b[3], b[4], b[18], b[19], b[20], (double)sc);
  if (pct == -1) notify(FG_NAME ": another patch sets the render resolution - frame generation off (VI-Patch: 1080p works, not 720p)");
  else notify(FG_NAME ": render resolution unknown - frame generation off (start the game with this build loaded)");
}
#else
static void fsr_res_choose(pid_t pid, FILE *f) {
  uint8_t b[FSR_TAA2U_LEN] = {0}; float sc = 0.0f; int pct = -2;
  if (!kernel_proc_copyout(pid, BASE + FSR_TAA2U_RVA, b, sizeof b)) pct = fsr_taa2u_pct(b, &sc);
  g_fsr_res_known = lp_ft_select(pct);
  if (g_fsr_res_known) {
    for (int i = 0; i < NRES; i++) if (RES_VAL[i] == pct) g_res_boot = i;   /* the menu's "(next start)" is against this */
    fprintf(f, "fsr: res: boot3's TAA2U fix renders the game at %d%% (scale %.2f): the %ux%u sequence, %lu MiB, FSR_MVCHECK %u of %u "
               "samples; the config says %d%%%s\n", pct, (double)sc, g_fsr_res->w, g_fsr_res->h, (unsigned long)(FT.total >> 20),
            g_fsr_res->mv_min, g_fsr_res->mv_samples, RES_VAL[g_set.res], RES_VAL[g_set.res] != pct ? " (it applies at the next start)" : "");
    return;
  }
  lp_ft_select(60);
  const char *why = pct == -2 ? "the game's code could not be read" : pct == 0 ? "TAA2U::Update is the game's own (no fix: its own, changing size)"
                  : "another scale or another patch there";
  fprintf(f, "fsr: res: the game's render resolution is not known: %s (%02x %02x %02x %02x %02x, scale %g): frame generation stays off "
             "in this session\n", why, b[0], b[1], b[2], b[3], b[4], (double)sc);
  notify(FG_NAME ": render resolution unknown - frame generation off (start the game with this build loaded)");
}
#endif
#endif

#ifdef FSR_DEPTH_HOOK
#ifndef FSR_HOOK_CALLS
#error "FSR_DEPTH=hook needs FSR_HOOK=copy (the injector follows the input block's pointers)"
#endif
#ifdef FSR_RES_TOGGLE
#define FSR_DP_PCT (g_fsr_res->pct)
#else
#define FSR_DP_PCT FSR_RES_PCT                   /* menu_logic.h: 60 by default, or 50 or 55 */
#endif
#define FSR_DP_STABLE 3                          /* seconds with new calls of the upscaler and the same depth descriptor */
#define FSR_DP_AGAIN 30                          /* seconds between two switches */
static struct { int stable, said_r, t_switch; uint64_t calls, said_base, said_chosen; uint32_t words[8]; } g_fsr_dp = {.said_r = 1, .t_switch = -1000};
/* Once a second from the injector's main loop. The depth descriptor the game handed its upscaler (the routine's published
 * block, uphook.c), steady for FSR_DP_STABLE seconds of calls, against LPZ's scan's choice, which FSR reads (reference
 * -21). At 50% FSR switches to the scan's candidate with the upscaler's base (its tables and lists rebuilt; at most every
 * FSR_DP_AGAIN s), and later scans prefer that base (ext_scan, g_dp_hook). At 60% (the scan's choice there is the
 * upscaler's: run 100) only said. Each state is said once. Returns 1 when the lists were rebuilt. */
static int fsr_depth_tick(pid_t pid, FILE *f, struct mh_state *s, int t) {
  if (!g_fsr_up || s->stage != 5 || s->pipe_kind != FSR_MK_PIPE || g_lp != &FT || g_vg_hold || !g_ext_addr[1]) { g_fsr_dp.stable = 0; return 0; }
  struct fsr_pub p;
  if (!fsr_up_read(pid, &p) || !p.calls) { g_fsr_dp.stable = 0; return 0; }
  if (p.calls == g_fsr_dp.calls) return 0;            /* no call since the last second (a menu, a pause): the count waits */
  g_fsr_dp.calls = p.calls;
  fsr_measure_desc(pid, &p);                           /* the copy's routine publishes the input block only: follow its pointers */
  if (!p.desc[1]) { g_fsr_dp.stable = 0; return 0; }
  if (memcmp(p.words[1], g_fsr_dp.words, 32)) { memcpy(g_fsr_dp.words, p.words[1], 32); g_fsr_dp.stable = 1; return 0; }
  if (++g_fsr_dp.stable < FSR_DP_STABLE) return 0;
  const uint32_t *d = p.words[1];
  uint64_t hb = fsr_dc_base(d), chosen = g_ext_addr[1];
  int r = fsr_depth_pick(d, FSR_CP_RW, FSR_CP_RH, chosen, g_fsr_dc, g_fsr_dcn);
  int fifty = FSR_DP_PCT == 50;
  if (fifty && r >= 0 && t - g_fsr_dp.t_switch < FSR_DP_AGAIN) return 0;   /* switched a moment ago: the next one waits */
  if (fifty && r != FSR_DP_UNUSABLE) g_dp_hook = hb;                         /* from now on the scan prefers it */
  int kind = r >= 0 ? 0 : r;
  if (kind == g_fsr_dp.said_r && hb == g_fsr_dp.said_base && chosen == g_fsr_dp.said_chosen) return 0;
  g_fsr_dp.said_r = kind; g_fsr_dp.said_base = hb; g_fsr_dp.said_chosen = chosen;
  uint32_t hw = ((d[2] & 0x3fff) << 2 | d[1] >> 30) + 1, hh = ((d[2] >> 14) & 0x3fff) + 1;
  if (r == FSR_DP_UNUSABLE) {
    fprintf(f, "t=%d fsr: depth: the upscaler is handed %#lx %ux%u format %u sw %u, not a depth of this sequence's %ux%u: FSR reads %#lx as before\n",
            t, (unsigned long)hb, hw, hh, (d[1] >> 20) & 0x1ff, (d[3] >> 20) & 0x1f, FSR_CP_RW, FSR_CP_RH, (unsigned long)chosen);
    return 0;
  }
  if (r == FSR_DP_SAME) {
    fprintf(f, "t=%d fsr: depth: FSR reads the depth the upscaler is handed, %#lx %ux%u (the scan's descriptor and the upscaler's: %s)\n",
            t, (unsigned long)hb, hw, hh, memcmp(g_ext_desc[1], d, 32) ? "OTHER WORDS" : "the same words");
    return 0;
  }
  if (r == FSR_DP_NONE) {
    fprintf(f, "t=%d fsr: depth: the upscaler is handed %#lx %ux%u, not among the scan's %d depth candidates of that size: FSR reads %#lx as before%s\n",
            t, (unsigned long)hb, hw, hh, g_fsr_dcn, (unsigned long)chosen, fifty ? " (the next scan prefers it)" : "");
    return 0;
  }
  const struct fsr_dcand *c = &g_fsr_dc[r];
  if (!fifty) {
    fprintf(f, "t=%d fsr: depth: the upscaler is handed %#lx, the scan chose %#lx (both %ux%u): left as the scan chose (%d%%: only said)\n",
            t, (unsigned long)hb, (unsigned long)chosen, hw, hh, FSR_DP_PCT);
    return 0;
  }
  uint64_t ta = g_ext_addr[1]; uint32_t tw = g_ext_w[1], th = g_ext_h[1], tsw = g_ext_sw[1], td[8];   /* the old choice becomes the other one */
  memcpy(td, g_ext_desc[1], sizeof td);
  g_ext_addr[1] = c->base; g_ext_w[1] = c->w; g_ext_h[1] = c->h; g_ext_sw[1] = c->sw; memcpy(g_ext_desc[1], c->d, 32);
  g_ext_addr[6] = ta; g_ext_w[6] = tw; g_ext_h[6] = th; g_ext_sw[6] = tsw; memcpy(g_ext_desc[6], td, sizeof td);
  g_fsr_dp.t_switch = t;
  int ok = lsfg_rebuild(pid, f, s);
  fprintf(f, "t=%d fsr: depth: the upscaler is handed %#lx, the scan chose %#lx (both %ux%u): FSR reads %#lx from now on (the scan's "
             "descriptor, %u references; against the upscaler's: %s), tables and lists rebuilt ok=%d\n",
          t, (unsigned long)hb, (unsigned long)ta, hw, hh, (unsigned long)c->base, c->n, memcmp(c->d, d, 32) ? "OTHER WORDS" : "the same words", ok);
  g_fsr_dp.said_chosen = g_ext_addr[1]; g_fsr_dp.said_r = 1;   /* the next second says "FSR reads the depth the upscaler is handed" */
  return 1;
}
#endif

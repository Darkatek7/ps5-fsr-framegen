/* FSR_CAP=pair (tools/fsr/stream-measure.md, "Which frames the history variants pair (d1)"): the injector's side of
 * the list stamp (tools/fsr/pair_stamp.comp). Included by lpz/source/mihawk/main.c only when tools/fsr/sequence.py
 * named the stamp's slot (FSR_PAIR_SLOT in out/fsr/fsr_copy.h), so every other build is byte for byte what it was.
 *   - every ten seconds one line from the stamp's state: lists stamped on the GPU against LPZ's generated frames and
 *     flip calls, how many lists old the pyramid each list's optical flow read as the previous frame's was, how many
 *     lists ran out of the variants' turn, and the last list that did either;
 *   - a line at every rebuild of the lists (pipe_publish sets LPZ's hist to 0: the next list is variant 0 whatever
 *     hist % 3 would have been), with the GPU's list number at that moment;
 *   - /data/lpz/fsr_keep_hist: a rebuild keeps hist (the cure under test: main.c's pipe_publish, g_pair_rebuild);
 *   - at a capture, /data/lpz/fsr/pair_cpu.txt: hist, flip calls, generated frames and the stamp's state before the
 *     capture's rebuild, after it and when the capture list had run, and the routine's ring of the last 32 flip calls
 *     (the display buffer index the game flipped). /data/lpz/fsr_cap_norebuild leaves the capture's rebuild out.
 * It only reads the game's memory. tools/fsr/check-pair.py reads the capture.
 * SPDX-License-Identifier: GPL-3.0-or-later */
#pragma once
struct fsr_pair_at { uint32_t hist, gpu[12]; uint64_t calls, gen; };
static void fsr_pair_at(pid_t pid, struct fsr_pair_at *a) {
  memset(a, 0, sizeof *a);
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, hist), &a->hist, sizeof a->hist);
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &a->calls, sizeof a->calls);
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, gen_frames), &a->gen, sizeof a->gen);
  if (g_lp == &FT && g_va) kernel_proc_copyout(pid, g_va + g_lp->off_const + (uint64_t)FSR_PAIR_SLOT * 48, a->gpu, sizeof a->gpu);
}
static struct fsr_pair_at g_pair_rb; static uint32_t g_pair_rbn;   /* the last rebuild, and how many */
static void fsr_pair_rebuilt(pid_t pid, FILE *f) {      /* right before pipe_publish of a rebuild */
  if (g_lp != &FT) return;
  struct fsr_pair_at a; fsr_pair_at(pid, &a); g_pair_rb = a; g_pair_rbn++;
  if (!access("/data/lpz/fsr_keep_hist", F_OK))      /* pipe_publish keeps hist (main.c, g_pair_rebuild) */
    fprintf(f, "fsr: pair: lists rebuilt and published after GPU list %u: hist %u kept (/data/lpz/fsr_keep_hist)\n", a.gpu[0], a.hist);
  else fprintf(f, "fsr: pair: lists rebuilt and published after GPU list %u: hist %u -> 0, so the next list is variant 0 where it would have been %u\n",
               a.gpu[0], a.hist, a.hist % 3);
}
static struct fsr_pair_at g_pair_last; static int g_pair_have;
static void fsr_pair_report(pid_t pid, FILE *f) {
  struct fsr_pair_at a; fsr_pair_at(pid, &a);
  if (!a.gpu[0]) return;                                 /* no list has stamped yet */
  if (g_pair_have && a.gpu[0] >= g_pair_last.gpu[0]) {
    const uint32_t *p = g_pair_last.gpu, *q = a.gpu;
    uint32_t odd = (q[6] - p[6]) + (q[7] - p[7]) + (q[8] - p[8]) + (q[9] - p[9]);
    fprintf(f, "fsr: pair: %u lists stamped on the GPU, %lu generated frames, %lu flip calls; the previous pyramid 1 list old in %u, 2 in %u, "
            "3 in %u, other %u; out of turn %u%s",
            q[0] - p[0], (unsigned long)(a.gen - g_pair_last.gen), (unsigned long)(a.calls - g_pair_last.calls), q[5] - p[5], q[6] - p[6],
            q[7] - p[7], q[8] - p[8], q[9] - p[9], odd ? ": ODD" : "");
    if (q[10] != p[10]) fprintf(f, "; last odd list %u: variant %u after %u, the previous pyramid %u lists old", q[10], q[11] & 15u, (q[11] >> 4) & 15u, (q[11] >> 8) & 15u);
    fprintf(f, " (GPU list %u, hist %u)\n", q[0], a.hist);
  }
  g_pair_last = a; g_pair_have = 1;
}
static void fsr_pair_line(FILE *o, const char *what, const struct fsr_pair_at *a) {
  fprintf(o, "%s hist %u calls %lu gen %lu gpu", what, a->hist, (unsigned long)a->calls, (unsigned long)a->gen);
  for (int i = 0; i < 12; i++) fprintf(o, " %u", a->gpu[i]);
  fprintf(o, "\n");
}
static void fsr_pair_write(FILE *f, int keep, int rebuilt, const struct fsr_pair_at *a0, const struct fsr_pair_at *a1, const struct fsr_pair_at *a2,
                           const struct mh_state *ps) {
  fprintf(f, "fsr: pair: capture %s: hist %u before, %u after, %u when the capture list had run; GPU list %u, %u, %u\n",
          keep ? "without the rebuild" : rebuilt ? "after the rebuild" : "(the rebuild failed or did not run)", a0->hist, a1->hist, a2->hist,
          a0->gpu[0], a1->gpu[0], a2->gpu[0]);
  FILE *o = fopen("/data/lpz/fsr/pair_cpu.txt", "w");
  if (!o) return;
  fprintf(o, "pair_cpu 1\nrebuild %d keep %d keep_hist %d\n", rebuilt, keep, !access("/data/lpz/fsr_keep_hist", F_OK));
  fsr_pair_line(o, "before", a0); fsr_pair_line(o, "after_rebuild", a1); fsr_pair_line(o, "at_capture", a2);
  fprintf(o, "rebuilds %u\n", g_pair_rbn); fsr_pair_line(o, "last_rebuild", &g_pair_rb);   /* hist and GPU list right before its publish */
  if (ps) {
    fprintf(o, "state hist %u calls %lu gen %lu solo %u cap_done %u skip_space %lu skip_bad %lu skip_idx %lu skip_wait %lu ring_i %u\n", ps->hist,
            (unsigned long)ps->calls, (unsigned long)ps->gen_frames, ps->solo_frames, ps->cap_done, (unsigned long)ps->skip_space,
            (unsigned long)ps->skip_bad, (unsigned long)ps->skip_idx, (unsigned long)ps->skip_wait, ps->ring_i);
    for (uint32_t j = 0; j < 32; j++) {                   /* oldest first */
      uint32_t r = (ps->ring_i + j) & 31u;
      fprintf(o, "flip %u tsc %lu flips %lu idx %u curbuf %u pending %u\n", j, (unsigned long)ps->ring[r].tsc, (unsigned long)ps->ring[r].flips,
              ps->ring[r].idx, ps->ring[r].curbuf, ps->ring[r].pending);
    }
  }
  fclose(o);
}

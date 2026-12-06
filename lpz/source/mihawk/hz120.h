/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR build, FSR_LPZ13=1: is the display at 120 Hz? A notice only, nothing changes. Upstream (LPZ-Framegen, v1.2's
 * "(0006)" and v1.3.3's "(0049)", issues #42 and #75) counts vblanks in a field its routine in the game fills; the
 * routine here (blob.c) is left as it is, so this reads what it records already: the flip ring of mh_state, the time
 * of the last shown flip at each of the game's submissions (last_flip_tsc, from sceVideoOutGetFlipStatus).
 *
 * At 60 Hz two shown flips are a whole number of 16.7 ms refreshes apart. At 120 Hz they are a whole number of 8.3 ms
 * refreshes apart, and the odd numbers (8.3, 25.0, 41.7, 58.3 ms) happen: run 100's logs with PS Patch System's
 * "120 Hz output" on (int26 and int26r50, out/keep/run99/res1080) show them in 3 to 4 of 31 intervals with frame
 * generation on and in most without; the kept logs at 60 Hz (198 files, 54840 intervals) show none. So: 120 Hz once three
 * such intervals were seen in two different reads; 60 Hz once 300 intervals were judged without one. A read covers the 30
 * newest intervals of the 32-entry ring; the entry the routine writes next is left out (it may change while it is read).
 * Only intervals of 1 to 7 refreshes of 8.3 ms within 1.2 ms count: the clock's rate is measured over at least 2 s of the
 * monotonic clock (main.c's lpz_hz_tick), and 1.2 ms of 58 is 2%, where a 60 Hz interval would need 6% to come near an
 * odd one. On the console (run 103, 60 Hz): the clock 1596.3 MHz over 2.9 s, "60 Hz" after 11 s; 120 Hz not met there.
 * The host test is tools/lpz/test-hz.c, on intervals taken from those logs.
 */
#ifndef LPZ_HZ120_H
#define LPZ_HZ120_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <stdlib.h>

struct lpz_hz { uint32_t last, n, odd, reads_odd; int verdict; };   /* verdict: 0 not yet, 60 or 120 */
#define LPZ_HZ_REFRESH_MS (1000.0 / 120.0)
#define LPZ_HZ_TOL_MS 1.2
#define LPZ_HZ_ODD_MIN 3
#define LPZ_HZ_N60 300

/* 0 not counted (off the grid, too long, too short), 1 an even number of 8.3 ms (60 Hz can show it), 2 an odd one */
static int lpz_hz_class(double ms) {
  int k = (int)(ms / LPZ_HZ_REFRESH_MS + 0.5);
  if (k < 1 || k > 7) return 0;
  double d = ms - k * LPZ_HZ_REFRESH_MS;
  if (d < -LPZ_HZ_TOL_MS || d > LPZ_HZ_TOL_MS) return 0;
  return k & 1 ? 2 : 1;
}
/* lf: the ring's 32 last_flip_tsc, ring_i: the number of entries written. Returns 60 or 120 when the verdict is made or
 * changes from 60 to 120 (a 120 stays: one notice a session), else 0. */
static int lpz_hz_feed(struct lpz_hz *h, const uint64_t lf[32], uint32_t ring_i, double tsc_mhz) {
  if (ring_i < 3 || tsc_mhz <= 0) { h->last = ring_i; return 0; }
  uint32_t lo = ring_i > 31 ? ring_i - 30 : 1;          /* entry ring_i - 31 is the oldest kept: interval (ring_i - 31, ring_i - 30) */
  if (h->last + 1 > lo) lo = h->last + 1;
  uint32_t odd = 0;
  for (uint32_t i = lo; i < ring_i; i++) {
    uint64_t a = lf[(i - 1) & 31], b = lf[i & 31];
    if (b <= a) continue;                               /* no new flip between the two submissions */
    int c = lpz_hz_class((double)(b - a) / tsc_mhz / 1000.0);
    if (!c) continue;
    h->n++;
    if (c == 2) { h->odd++; odd++; }
  }
  h->last = ring_i - 1;
  if (odd) h->reads_odd++;
  if (h->verdict != 120 && h->odd >= LPZ_HZ_ODD_MIN && h->reads_odd >= 2) return h->verdict = 120;
  if (!h->verdict && !h->odd && h->n >= LPZ_HZ_N60) return h->verdict = 60;
  return 0;
}
/* VI-Patch's "120 Hz" in its config (vipatch.txt, "Name =1" lines; upstream's vi_guard.h reads it the same way):
 * 1 on, 0 off, -1 no file, -2 a file without such a line. The last is not taken as VI-Patch's default (on): run 103's
 * console had the file of an older VI-Patch payload without that option, left from before the owner moved to PS Patch
 * System's XML, and the toast would have named an option that was not there. */
static int lpz_vi_120(const char *path) {
  FILE *f = fopen(path, "r"); if (!f) return -1;
  char l[256]; int on = -2;
  while (fgets(l, sizeof l, f)) {
    char *eq = strchr(l, '='); if (!eq) continue;
    *eq = 0; char *k = l; while (*k == ' ' || *k == '\t') k++;
    char *e = k + strlen(k); while (e > k && (e[-1] == ' ' || e[-1] == '\t')) *--e = 0;
    if (!strcasecmp(k, "120 Hz")) on = atoi(eq + 1) != 0;
  }
  fclose(f);
  return on;
}
/* PS Patch System's own 120 Hz video output: the attribute apply_120hz_videoout of its settings file
 * (/data/user/patches/!_settings.xml, `<Settings apply_120hz_videoout="0" pop_up_browser="0" />` on run 103's console;
 * run 100's 120 Hz came from it). 1 on, 0 off, -1 no file or no such attribute. */
static int lpz_pps_120(const char *path) {
  FILE *f = fopen(path, "r"); if (!f) return -1;
  char b[2048]; size_t n = fread(b, 1, sizeof b - 1, f); fclose(f); b[n] = 0;
  const char *a = strstr(b, "apply_120hz_videoout"); if (!a) return -1;
  a += strlen("apply_120hz_videoout");
  while (*a == ' ' || *a == '\t') a++;
  if (*a++ != '=') return -1;
  while (*a == ' ' || *a == '\t') a++;
  if (*a == '"' || *a == '\'') a++;
  return *a == '1' ? 1 : *a == '0' ? 0 : -1;
}
#endif

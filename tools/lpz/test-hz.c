/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux host test for the 120 Hz notice (lpz/source/mihawk/hz120.h, FSR_LPZ13=1): the flip ring fed with the spacing of
 * shown flips the injector logged on the console ("ms between shown flips:" lines; run 100's at 120 Hz with PS Patch
 * System's "120 Hz output", the others at 60 Hz, stumbles among them), a read a second as the injector's loop makes it:
 *   cc -O2 -Wall -Wextra -Werror tools/lpz/test-hz.c -o /tmp/test-hz && /tmp/test-hz
 * What it shows: 60 Hz sessions (steady, with 50.0 and 16.7 / 66.7 stumbles) give 60 after 300 intervals and never 120,
 * also with the clock's rate 2% off either way and with submissions that bring no new flip; 120 Hz sessions with frame
 * generation on (3 or 4 odd intervals of 31) and without (most odd) give 120 at the second read, also 2% off; 60 first and
 * 120 later gives 60, then 120 once; a single odd interval, or three in one read only, gives no 120; a huge or a stale
 * jump of the ring's count is safe; the entry the routine writes next is never judged; VI-Patch's "120 Hz" line read as
 * on, off, missing (its default: on) or no file.
 */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "../../lpz/source/mihawk/hz120.h"

static int failed, checks;
#define CHECK(c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "%s:%d: FAILED: %s\n", __FILE__, __LINE__, #c); } } while (0)

/* run 100 (out/keep/run99/res1080), 120 Hz: int26 with frame generation on, then off with the frame rate unlocked */
static const char *const HZ120_FG[] = {
  "33.4 25.0 33.4 33.3 33.4 33.4 33.3 33.3 33.4 33.3 33.3 33.4 33.3 33.3 25.0 33.3 41.7 33.4 25.0 33.3 33.4 33.3 33.4 33.4 33.3 33.3 33.4 33.3 33.3 33.3 33.3",
  "33.3 33.3 33.4 33.3 33.3 33.4 33.3 33.4 33.4 33.3 33.4 33.3 33.3 33.3 33.4 33.4 33.3 33.4 33.3 33.4 33.3 25.0 41.7 25.0 33.4 33.3 33.3 41.7 33.3 33.4 33.3"};
static const char *const HZ120_OFF[] = {
  "25.0 16.7 25.0 25.0 25.0 25.0 25.0 25.0 25.0 25.0 16.7 25.0 25.0 25.0 25.0 25.0 25.0 25.0 25.0 25.0 25.0 16.7 25.0 25.0 25.0 25.0 25.0 25.0 25.0 25.0 25.0",
  "33.4 33.4 25.0 33.3 25.0 33.4 33.4 25.0 33.3 25.0 33.3 25.0 33.3 33.3 25.0 33.4 33.3 25.0 33.3 25.0 33.3 33.3 25.0 33.3 33.3 25.0 33.4 25.0 33.3 33.3 25.0"};
/* 60 Hz: steady, and with the stumbles the logs show */
static const char *const HZ60[] = {
  "33.3 33.3 33.3 33.3 33.4 33.3 33.3 33.3 33.3 33.3 33.3 33.4 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.4 33.3 33.3 33.4",
  "33.3 33.3 33.4 33.3 16.7 66.7 33.4 33.3 33.3 50.0 33.3 33.3 33.3 33.3 33.4 50.0 33.3 33.4 33.3 33.3 33.4 33.3 50.0 33.4 33.3 33.3 33.3 33.4 33.3 33.3 16.7",
  "33.4 33.3 16.7 66.7 33.4 33.3 16.7 66.7 33.4 33.3 16.7 66.7 33.3 33.4 33.3 16.7 66.7 33.4 33.3 33.3 33.3 33.4 16.7 66.7 33.4 33.3 33.3 33.4 16.7 66.7 33.3",
  "16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7 16.7",
  "50.0 50.0 33.3 33.3 100.0 33.3 33.3 50.0 33.3 16.7 33.3 33.3 33.3 83.3 33.3 33.3 33.3 50.0 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 33.3 50.0 33.3"};

/* ---- the ring as the routine fills it: an entry a submission, last_flip_tsc the time of the last shown flip */
static const double MHZ = 1600.0;   /* the clock the "ms" came from (the console's TSC rate is about this) */
static uint64_t g_lf[32], g_t = 1000000000ull; static uint32_t g_ri;
static int g_dup;                    /* every n-th submission brings no new flip */
static void ring_reset(void) { memset(g_lf, 0, sizeof g_lf); g_ri = 0; g_t = 1000000000ull; g_dup = 0; }
static void push(double ms) {
  if (g_dup && g_ri % (uint32_t)g_dup == 0) { g_lf[g_ri & 31] = g_t; g_ri++; }   /* a submission without a new flip */
  g_t += (uint64_t)(ms * MHZ * 1000.0 + 0.5); g_lf[g_ri & 31] = g_t; g_ri++;
}
static int feed_line(struct lpz_hz *h, const char *line, double mhz) {   /* one second: a line's intervals, then a read */
  char *end; for (const char *p = line; *p; p = end) { double v = strtod(p, &end); if (end == p) break; push(v); }
  return lpz_hz_feed(h, g_lf, g_ri, mhz);
}
static int session(const char *const *lines, int n, int reads, double mhz, int *first) {   /* the verdicts said, in order */
  struct lpz_hz h; memset(&h, 0, sizeof h); int said = 0; *first = -1;
  for (int r = 0; r < reads; r++) { int v = feed_line(&h, lines[r % n], mhz); if (v) { said = said * 1000 + v; if (*first < 0) *first = r; } }
  return said;
}

static void test_sessions(void) {
  int first;
  const double scale[] = {1.0, 1.02, 0.98, 1.01, 0.99};
  for (unsigned k = 0; k < sizeof scale / sizeof scale[0]; k++) {
    double m = MHZ * scale[k];
    for (int d = 0; d < 3; d++) {
      ring_reset(); g_dup = d ? 2 + d : 0;
      CHECK(session(HZ60, 5, 120, m, &first) == 60 && first >= 9 && first <= (d ? 25 : 11));   /* 300 intervals: the tenth read */
      for (int i = 0; i < 5; i++) { ring_reset(); g_dup = d ? 2 + d : 0; CHECK(session(&HZ60[i], 1, 200, m, &first) == 60 || i == 2 || i == 4); }
      ring_reset(); g_dup = d ? 2 + d : 0; CHECK(session(HZ120_FG, 2, 30, m, &first) == 120 && first == 1);
      ring_reset(); g_dup = d ? 2 + d : 0; CHECK(session(HZ120_OFF, 2, 30, m, &first) == 120 && first == 1);
    }
  }
  /* 66.7, 83.3 and 100 ms lie outside 1..7 refreshes of 8.3 ms: the stumble lines count fewer intervals, still no 120 */
  ring_reset(); CHECK(session(&HZ60[2], 1, 400, MHZ, &first) == 60);
  ring_reset(); CHECK(session(&HZ60[4], 1, 400, MHZ, &first) == 60);
  /* 60 first, 120 later (the setting changed): 60, then 120 once, then nothing */
  { struct lpz_hz h; memset(&h, 0, sizeof h); ring_reset(); int said = 0;
    for (int r = 0; r < 12; r++) { int v = feed_line(&h, HZ60[r % 5], MHZ); if (v) said = said * 1000 + v; }
    for (int r = 0; r < 40; r++) { int v = feed_line(&h, HZ120_FG[r % 2], MHZ); if (v) said = said * 1000 + v; }
    for (int r = 0; r < 40; r++) { int v = feed_line(&h, HZ60[r % 5], MHZ); if (v) said = said * 1000 + v; }
    CHECK(said == 60120 && h.verdict == 120); }
}
static void test_glitches(void) {
  struct lpz_hz h; char line[512];
  /* one odd interval in a long 60 Hz session: never 120; before the 60 verdict it also keeps that line from being said */
  memset(&h, 0, sizeof h); ring_reset(); int v120 = 0;
  for (int r = 0; r < 100; r++) { int v = feed_line(&h, r == 40 ? "33.3 33.3 41.7 33.3 33.3" : HZ60[0], MHZ); v120 |= v == 120; }
  CHECK(!v120 && h.odd == 1 && h.verdict == 60);
  memset(&h, 0, sizeof h); ring_reset(); v120 = 0;
  for (int r = 0; r < 100; r++) { int v = feed_line(&h, r == 3 ? "33.3 33.3 41.7 33.3 33.3" : HZ60[0], MHZ); v120 |= v == 120; }
  CHECK(!v120 && h.odd == 1 && h.verdict == 0);
  /* three in a single read, never again: no 120 (two reads needed) */
  memset(&h, 0, sizeof h); ring_reset(); v120 = 0;
  for (int r = 0; r < 100; r++) { int v = feed_line(&h, r == 5 ? "25.0 33.3 25.0 33.3 41.7 33.3" : HZ60[1], MHZ); v120 |= v == 120; }
  CHECK(!v120 && h.odd == 3 && h.reads_odd == 1);
  /* off the grid by more than 1.2 ms: not counted at all */
  memset(&h, 0, sizeof h); ring_reset();
  for (int r = 0; r < 20; r++) feed_line(&h, "29.0 37.5 21.0 46.0 12.0", MHZ);
  CHECK(h.n == 0 && h.odd == 0 && h.verdict == 0);
  /* the classes at the edges */
  CHECK(lpz_hz_class(8.33) == 2 && lpz_hz_class(16.67) == 1 && lpz_hz_class(25.0) == 2 && lpz_hz_class(58.33) == 2);
  CHECK(lpz_hz_class(66.67) == 0 && lpz_hz_class(3.0) == 0 && lpz_hz_class(0.0) == 0 && lpz_hz_class(-5.0) == 0);
  CHECK(lpz_hz_class(25.0 + 1.19) == 2 && lpz_hz_class(25.0 + 1.25) == 0 && lpz_hz_class(33.33 - 1.19) == 1);
  /* the entry the routine writes next (ring_i & 31) holds something odd: never judged */
  memset(&h, 0, sizeof h); ring_reset(); v120 = 0;
  for (int r = 0; r < 100; r++) {
    feed_line(&h, "", MHZ);
    for (int i = 0; i < 30; i++) push(33.333);
    g_lf[g_ri & 31] = g_lf[(g_ri - 1) & 31] + (uint64_t)(25.0 * MHZ * 1000.0);   /* half written, an odd 25 ms on */
    int v = lpz_hz_feed(&h, g_lf, g_ri, MHZ); v120 |= v == 120;
  }
  CHECK(!v120 && h.odd == 0 && h.verdict == 60);
  /* the count jumps far (the loop stood) or stays (no flip): safe, and only the newest 30 intervals count */
  memset(&h, 0, sizeof h); ring_reset();
  for (int i = 0; i < 31; i++) push(33.333);
  uint32_t n0 = h.n; lpz_hz_feed(&h, g_lf, g_ri, MHZ); CHECK(h.n - n0 == 30);
  n0 = h.n; lpz_hz_feed(&h, g_lf, g_ri, MHZ); CHECK(h.n == n0);                   /* nothing new: nothing judged */
  for (int i = 0; i < 1000; i++) push(33.333);
  n0 = h.n; lpz_hz_feed(&h, g_lf, g_ri, MHZ); CHECK(h.n - n0 == 30);
  /* very early: fewer than 3 entries, no clock */
  memset(&h, 0, sizeof h); ring_reset(); push(25.0); push(25.0);
  CHECK(lpz_hz_feed(&h, g_lf, g_ri, MHZ) == 0 && h.n == 0);
  memset(&h, 0, sizeof h); CHECK(lpz_hz_feed(&h, g_lf, g_ri, 0) == 0 && h.n == 0);
  /* a ring count near the 32-bit wrap */
  memset(&h, 0, sizeof h); ring_reset(); g_ri = 0xffffffe0u;
  for (int r = 0; r < 20; r++) { for (int i = 0; i < 31; i++) push(33.333); lpz_hz_feed(&h, g_lf, g_ri, MHZ); }
  CHECK(h.verdict == 60 && h.odd == 0);
  (void)line;
}
static void test_vi(void) {
  char path[] = "/tmp/lpz-test-hz-XXXXXX"; int fd = mkstemp(path); CHECK(fd >= 0); close(fd);
  const struct { const char *text; int want; } c[] = {
    {"1080p =1\n120 Hz =0\n", 0}, {"120 Hz =1\n", 1}, {"120 Hz = 1\n", 1}, {"  120 Hz\t=0\n", 0}, {"120 hz=0\n", 0},
    {"1080p =1\nWeather fix =1\n", -2}, {"", -2}, {"120 Hz =0\n120 Hz =1\n", 1}, {"120Hz =0\n", -2},
    /* run 103's console: an older VI-Patch payload's file, no "120 Hz" line */
    {"60 FPS=1\n40 FPS=0\n1080p=0\nFirst person=0\nNo Vignette=0\nNo depth of field=0\nNo lens flare=0\n"
     "Skip intro logos=0\nWeather fix=1\nNo clothing=0\nMandy replaces Lucia=0\nClose game fix=0\nUncensored=0\n", -2}};
  for (unsigned i = 0; i < sizeof c / sizeof c[0]; i++) {
    FILE *f = fopen(path, "w"); fputs(c[i].text, f); fclose(f);
    int v = lpz_vi_120(path); CHECK(v == c[i].want); if (v != c[i].want) fprintf(stderr, "  case %u: %d\n", i, v);
  }
  unlink(path); CHECK(lpz_vi_120(path) == -1);
}
static void test_pps(void) {
  char path[] = "/tmp/lpz-test-pps-XXXXXX"; int fd = mkstemp(path); CHECK(fd >= 0); close(fd);
  const struct { const char *text; int want; } c[] = {
    /* run 103's console, word for word */
    {"<?xml version=\"1.0\"?>\n<Settings apply_120hz_videoout=\"0\" pop_up_browser=\"0\" />\n", 0},
    {"<?xml version=\"1.0\"?>\n<Settings apply_120hz_videoout=\"1\" pop_up_browser=\"0\" />\n", 1},
    {"<Settings apply_120hz_videoout = '1' />", 1}, {"<Settings apply_120hz_videoout=1 />", 1},
    {"<Settings pop_up_browser=\"1\" />", -1}, {"<Settings apply_120hz_videoout />", -1},
    {"<Settings apply_120hz_videoout=\"\" />", -1}, {"", -1}};
  for (unsigned i = 0; i < sizeof c / sizeof c[0]; i++) {
    FILE *f = fopen(path, "w"); fputs(c[i].text, f); fclose(f);
    int v = lpz_pps_120(path); CHECK(v == c[i].want); if (v != c[i].want) fprintf(stderr, "  pps case %u: %d\n", i, v);
  }
  unlink(path); CHECK(lpz_pps_120(path) == -1);
}

int main(void) {
  test_sessions();
  test_glitches();
  test_vi();
  test_pps();
  printf("hz (the 120 Hz notice): %d checks, %d failed\n", checks, failed);
  return failed != 0;
}

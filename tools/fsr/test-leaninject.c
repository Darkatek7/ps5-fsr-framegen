/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host test. Uses the same lint_helpers.h and sequence headers as listlint.c. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>
#include "state.h"

#define NO_LSFG
#define FONT_LEN 98304
static uint64_t g_va, g_game[2], g_gen;
static int g_hdr, g_vg_stage = 2;
static uint32_t g_disp_fmt = 56;
#include "lint_helpers.h"
#include "lsfg_build.h"

static struct mh_state state;
static uint32_t source[8][MH_STREAM_SLOT / 4], on[8][MH_STREAM_SLOT / 4];
static unsigned writes[FSR_LEAN_SLOTS][FSR_LEAN_SWITCHES], reads;
static unsigned fail_upload, fail_was, fail_got, after_upload;   /* fail_*: the next n of that kind fail */
static int upload_ok_before_fail = -1;                       /* >= 0: that many uploads succeed, then one fails */
static char lean_trigger[128], full_trigger[128];

/* The switches' words; any other address is a fault of leaninject.h */
static uint32_t *word_at(uint64_t va, unsigned *slot, unsigned *sw) {
  uint64_t off = va - state.va - state.off_stream;
  *slot = off / MH_STREAM_SLOT;
  assert(*slot < FSR_LEAN_SLOTS && off % 4 == 0);
  for (*sw = 0; *sw < FSR_LEAN_SWITCHES; ++*sw)
    if (off % MH_STREAM_SLOT == 4u * g_fsr_lean_switch[*slot][*sw].word) break;
  assert(*sw < FSR_LEAN_SWITCHES);
  return (uint32_t *)((uint8_t *)source + off);
}

static int kernel_proc_copyin(pid_t pid, const void *value, uint64_t va, size_t size) {
  (void)pid; (void)value; (void)va; (void)size;
  assert(!"leaninject.h writes LPZ's memory only through upload()");
  return -1;
}

/* Reads come in pairs per switch: the words before (was) and the read-back after the upload (got) */
static int kernel_proc_copyout(pid_t pid, uint64_t va, void *value, size_t size) {
  unsigned slot, sw;
  assert(pid == 1 && size == 8);
  uint32_t *w = word_at(va, &slot, &sw);
  memcpy(value, w, 8);
  reads++;
  int was = !after_upload;       /* the read right after an upload is its read-back */
  after_upload = 0;
  if (was && fail_was) { fail_was--; ((uint32_t *)value)[1] ^= 1; }
  if (!was && fail_got) { fail_got--; ((uint32_t *)value)[0] ^= 1u << 16; }
  return 0;
}

static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  unsigned slot, sw;
  assert(pid == 1 && len == 8 && f && what);
  uint32_t *w = word_at(va, &slot, &sw);
  const uint32_t *v = src;
  assert((v[0] & 0xff00ffffu) == 0xc0001000u && v[1] == 0);
  assert(((v[0] >> 16) & 0xffu) == 0 || ((v[0] >> 16) & 0xffu) == g_fsr_lean_switch[slot][sw].count);
  writes[slot][sw]++;
  after_upload = 1;                  /* the next read of this switch is its read-back */
  if (fail_upload) { fail_upload--; return -2; }
  if (upload_ok_before_fail == 0) { upload_ok_before_fail = -1; return -2; }
  if (upload_ok_before_fail > 0) upload_ok_before_fail--;
  memcpy(w, v, 8);
  return 0;
}

#define FSR_LEAN_TRIGGER lean_trigger
#define FSR_FULL_TRIGGER full_trigger
#include "leaninject.h"

static void build_lists(uint32_t stream[8][MH_STREAM_SLOT / 4]) {
  memset(stream, 0, sizeof source);
  for (int slot = 0; slot < 8; slot++) {
    uint32_t ovn, ov[3], cap[2];
    int solo = slot >= FSR_LEAN_SLOTS;
    state.slot_words[slot] = lp_build_stream(stream[slot], solo ? slot - 6 : slot / LP_NVAR,
                                             solo ? 0 : slot % LP_NVAR, solo, ov, &ovn, cap);
  }
}

static void touch(const char *file) {
  FILE *f = fopen(file, "w");
  assert(f && fclose(f) == 0);
}

static unsigned total_writes(void) {
  unsigned n = 0;
  for (unsigned s = 0; s < FSR_LEAN_SLOTS; s++)
    for (unsigned i = 0; i < FSR_LEAN_SWITCHES; i++) n += writes[s][i];
  return n;
}

/* copies: how often each switch is written in this tick (0: nothing to do, 1: a clean toggle) */
static void tick(FILE *log, int copies) {
  struct mh_state before = state;
  memset(writes, 0, sizeof writes);
  reads = 0; after_upload = 0;
  fsr_lean_tick(1, log, &state, 42);
  assert(memcmp(&before, &state, sizeof state) == 0);
  assert(access(lean_trigger, F_OK) != 0 && access(full_trigger, F_OK) != 0);
  if (copies < 0) return;        /* a fault: the caller checks the outcome */
  assert(reads == 2u * copies * FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES);
  for (unsigned s = 0; s < FSR_LEAN_SLOTS; s++)
    for (unsigned i = 0; i < FSR_LEAN_SWITCHES; i++) assert(writes[s][i] == (unsigned)copies);
}

static void test(FILE *log) {
  state.va = g_va = 0x202200000ull;
  state.off_stream = g_lp->off_stream;
  state.stage = 5;
  state.hist = 17;
  g_fsr_lean_mode = 0; g_fsr_lean_restore = 0;
  build_lists(source);
  assert(!g_fsr_lean_mode);
  tick(log, 0);
  touch(lean_trigger);
  tick(log, 1);
  assert(g_fsr_lean_mode);
  build_lists(on);               /* a rebuild in lean mode gives the same words as the switched lists */
  assert(memcmp(source, on, sizeof source) == 0);
  for (unsigned s = 0; s < FSR_LEAN_SLOTS; s++)
    for (unsigned i = 0; i < FSR_LEAN_SWITCHES; i++) {
      uint32_t word = g_fsr_lean_switch[s][i].word, count = g_fsr_lean_switch[s][i].count;
      assert(count > 1 && count <= 255 && on[s][word] == (0xc0001000u | (count << 16)) && on[s][word + 1] == 0);
    }
  touch(lean_trigger);
  tick(log, 0);
  touch(full_trigger);
  tick(log, 1);
  assert(!g_fsr_lean_mode);
  build_lists(on);
  assert(memcmp(source, on, sizeof source) == 0);
  touch(lean_trigger);
  tick(log, 1);
  touch(lean_trigger);
  touch(full_trigger);
  tick(log, 1);                  /* both: full wins */
  assert(!g_fsr_lean_mode && memcmp(source, on, sizeof source) == 0);
  /* a wrong read-back: everything back to full */
  fail_got = 1;
  touch(lean_trigger);
  tick(log, -1);
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && memcmp(source, on, sizeof source) == 0);
  assert(total_writes() == 2u * FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES);
  /* the words before a write are not a switch: that one is left alone, the rest back to full */
  fail_was = 1;
  touch(lean_trigger);
  tick(log, -1);
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && memcmp(source, on, sizeof source) == 0);
  assert(writes[0][0] == 1 && total_writes() == 2u * FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES - 1);
  /* a foreign word where a switch should be is never written */
  uint32_t keep = source[1][g_fsr_lean_switch[1][0].word + 1];
  source[1][g_fsr_lean_switch[1][0].word + 1] = 0x12345678u;
  touch(lean_trigger);
  tick(log, -1);
  assert(writes[1][0] == 0 && source[1][g_fsr_lean_switch[1][0].word + 1] == 0x12345678u && !g_fsr_lean_mode);
  source[1][g_fsr_lean_switch[1][0].word + 1] = keep;
  assert(memcmp(source, on, sizeof source) == 0);
  /* the routine takes no copy: the first failure ends the writes (no 2-s wait per switch), the rollback too */
  fail_upload = 2;
  touch(lean_trigger);
  tick(log, -1);
  assert(total_writes() == 2 && !g_fsr_lean_mode && g_fsr_lean_restore);
  assert(memcmp(source, on, sizeof source) == 0);
  tick(log, 1);                  /* the rollback retried on the next tick */
  assert(!g_fsr_lean_restore && !g_fsr_lean_mode && memcmp(source, on, sizeof source) == 0);
  /* a failure after some switches went lean: the rollback brings every one back */
  upload_ok_before_fail = FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES / 2;
  touch(lean_trigger);
  tick(log, -1);
  assert(upload_ok_before_fail < 0 && !g_fsr_lean_mode && !g_fsr_lean_restore);
  assert(total_writes() == FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES / 2 + 1 + FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES);
  assert(memcmp(source, on, sizeof source) == 0);
}

int main(void) {
  char dir[] = "/tmp/test-leaninject.XXXXXX";
  assert(mkdtemp(dir));
  snprintf(lean_trigger, sizeof lean_trigger, "%s/fsr_lean", dir);
  snprintf(full_trigger, sizeof full_trigger, "%s/fsr_full", dir);
  FILE *log = tmpfile();
  assert(log);
  g_lp = &FT;
#ifdef FSR_RES_TOGGLE
  assert(lp_ft_select(60));
#endif
  test(log);
#ifdef FSR_RES_TOGGLE
  assert(lp_ft_select(50));
  test(log);
#endif
  rewind(log);
  char line[256];
  while (fgets(line, sizeof line, log)) fputs(line, stdout);
  fclose(log);
  assert(rmdir(dir) == 0);
  printf("test-leaninject: %zu switch bytes per toggle, trigger, rollback and rebuild checks passed\n",
         FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES);
  return 0;
}

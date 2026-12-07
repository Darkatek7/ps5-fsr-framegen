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
static unsigned writes[FSR_LEAN_SLOTS][FSR_LEAN_SWITCHES], reads, fail_write, fail_read;
static char lean_trigger[128], full_trigger[128];

static int kernel_proc_copyin(pid_t pid, const void *value, uint64_t va, size_t size) {
  assert(pid == 1 && size == 1);
  uint64_t off = va - state.va - state.off_stream;
  unsigned slot = off / MH_STREAM_SLOT;
  assert(slot < FSR_LEAN_SLOTS && off % 4 == 2);
  unsigned i;
  for (i = 0; i < FSR_LEAN_SWITCHES; i++)
    if (off % MH_STREAM_SLOT == 4u * g_fsr_lean_switch[slot][i].word + 2) break;
  assert(i < FSR_LEAN_SWITCHES);
  writes[slot][i]++;
  if (fail_write) { fail_write--; return -1; }
  ((uint8_t *)source)[off] = *(const uint8_t *)value;
  return 0;
}

static int kernel_proc_copyout(pid_t pid, uint64_t va, void *value, size_t size) {
  assert(pid == 1 && size == 1 && (va - state.va - state.off_stream) % 4 == 2);
  reads++;
  *(uint8_t *)value = ((const uint8_t *)source)[va - state.va - state.off_stream];
  if (fail_read) { fail_read--; *(uint8_t *)value ^= 1; }
  return 0;
}

static int upload(pid_t pid, uint64_t va, const void *src, uint64_t len, FILE *f, const char *what) {
  (void)pid; (void)va; (void)src; (void)len; (void)f; (void)what;
  return -1;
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

static void tick(FILE *log, unsigned copies) {
  struct mh_state before = state;
  memset(writes, 0, sizeof writes);
  reads = 0;
  fsr_lean_tick(1, log, &state, 42);
  assert(memcmp(&before, &state, sizeof state) == 0);
  assert(access(lean_trigger, F_OK) != 0 && access(full_trigger, F_OK) != 0);
  assert(reads == copies * FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES);
  for (unsigned s = 0; s < FSR_LEAN_SLOTS; s++)
    for (unsigned i = 0; i < FSR_LEAN_SWITCHES; i++) assert(writes[s][i] == copies);
}

static void test(FILE *log) {
  state.va = g_va = 0x202200000ull;
  state.off_stream = g_lp->off_stream;
  state.stage = 5;
  state.hist = 17;
  build_lists(source);
  assert(!g_fsr_lean_mode);
  tick(log, 0);
  touch(lean_trigger);
  tick(log, 1);
  assert(g_fsr_lean_mode);
  build_lists(on);
  assert(memcmp(source, on, sizeof source) == 0);
  for (unsigned s = 0; s < FSR_LEAN_SLOTS; s++)
    for (unsigned i = 0; i < FSR_LEAN_SWITCHES; i++) {
      uint32_t word = g_fsr_lean_switch[s][i].word, count = g_fsr_lean_switch[s][i].count;
      assert(count > 1 && count <= 255 && on[s][word] == (0xc0001000u | (count << 16)));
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
  tick(log, 1);
  assert(!g_fsr_lean_mode && memcmp(source, on, sizeof source) == 0);
  fail_read = 1;
  touch(lean_trigger);
  tick(log, 2);
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && memcmp(source, on, sizeof source) == 0);
  fail_write = 1;
  touch(lean_trigger);
  tick(log, 2);
  assert(!g_fsr_lean_mode && !g_fsr_lean_restore && memcmp(source, on, sizeof source) == 0);
  fail_read = FSR_LEAN_SLOTS * FSR_LEAN_SWITCHES + 1;
  touch(lean_trigger);
  tick(log, 2);
  assert(!g_fsr_lean_mode && g_fsr_lean_restore);
  tick(log, 1);
  assert(!g_fsr_lean_restore && memcmp(source, on, sizeof source) == 0);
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

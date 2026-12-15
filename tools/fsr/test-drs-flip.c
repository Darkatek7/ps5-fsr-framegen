/* SPDX-License-Identifier: GPL-3.0-or-later
 * Local flip callback with an in-process command buffer and a fake display. */
#include <assert.h>
#include <stdio.h>
#include "../../lpz/source/mihawk/state.h"
static struct mh_state state;
#undef MH_STATE_ADDR
#define MH_STATE_ADDR ((uintptr_t)&state)
#include "../../lpz/source/mihawk/blob.c"

static unsigned real, synthetic;
static void *present(void *buf, int handle, int index, unsigned mode, int64_t arg) {
  (void)handle; (void)mode; (void)arg;
  if (index == 2) synthetic++;
  else real++;
  return buf;
}
int main(void) {
  static uint64_t area[0x140000 / 8], staging = 42;
  uint32_t words[2048];
  struct agc_cb cb = {words, words + 2048, words, words + 2048};
  state = (struct mh_state){.magic=MH_MAGIC, .stage=5, .mode=2, .fg_on=1, .drs_hold=1,
    .fn_setflip=(uintptr_t)present, .va=(uintptr_t)area, .size=sizeof area, .stg=(uintptr_t)&staging,
    .copy_seq=1, .copy_len=8, .cb_dumped=1, .nvar=3, .gen_idx=2, .solo0=6, .off_ui=0x130000};
  for (int i = 0; i < 8; i++) state.slot_words[i] = 4;
  for (unsigned i = 0; i < 8; i++) {
    state.fg_on = i & 1;
    mh_flip(&cb, 1, i & 1, 0, 0);
  }
  assert(state.copy_done == 1 && area[0] == staging);
  assert(real == 8 && !synthetic && !state.hist && !state.solo_frames && cb.up == words);
  state.drs_hold = 0;
  state.drs_warm = 3;
  mh_flip(&cb, 1, -1, 0, 0);
  assert(state.drs_warm == 3 && !state.hist);
  for (int i = 0; i < 3; i++) mh_flip(&cb, 1, i & 1, 0, 0);
  assert(!state.drs_warm && state.hist == 3 && real == 12 && !synthetic && !state.gen_frames);
  mh_flip(&cb, 1, 1, 0, 0);
  assert(state.hist == 4 && real == 13 && synthetic == 1 && state.gen_frames == 1);
  puts("DRS real-only handover, staging, history warm-up and first synthetic flip passed");
}

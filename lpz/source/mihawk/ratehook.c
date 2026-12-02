/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * The game's own sceVideoOutSetFlipRate, through LPZ (FSR test builds, LPZ_FSR). Taken from LPZ-Framegen by Lilpez
 * (https://github.com/Lilpez/LPZ-Framegen), fb46a6e: "The game itself calls sceVideoOutSetFlipRate(1) (30 Hz) in menus,
 * cutscenes, missions and subtitles". With frame generation on, LPZ's routine has set 60 Hz, and such a call leaves the
 * display at 30 Hz behind it: every flip takes two refreshes and the game runs at 15 frames a second. That is what run
 * 72 showed here, and the game's call is the suspected cause; who set the rate then is not known. The counters below
 * tell.
 *
 * Upstream's mh_rate is a function of its routine (blob.c). Here the routine has no room left (LPZ's routine and the
 * upscaler hook fill 0x936A600..0x936BC00), so this is a routine of its own: the injector puts it into the padding
 * behind the game's code (cave.h) and points the game's import slot for the function (MH_RATE_GOT) at it while LPZ
 * runs (rateinject.h).
 *
 * While frame generation runs at 60 Hz (LPZ's routine set it: rate_mode 1, stage 5, no stop asked), a request for any
 * other rate is held: the call returns 0 and the display stays at 60 Hz. Every other call goes to the system function.
 * Every call is counted and its value kept, for the injector's log. This is upstream's rule unchanged.
 *
 * Flat code that runs in the game's execute-only pages: it reads nothing from its own bytes (ratehook.ld refuses
 * constant data) and refers to no address of its own (tools/build-lpz.sh links it at two addresses and requires the
 * same bytes), so the injector may put it at any 0x40-aligned place. Everything it reads is LPZ's state.
 */
#include "state.h"
#ifndef LPZ_FSR
#error "the state's rate fields exist with LPZ_FSR only"
#endif
typedef int (*fn_rate_t)(int, int);

__attribute__((section(".text.entry")))
int lpz_rate(int handle, int rate) {
  volatile struct mh_state *s = (volatile struct mh_state *)MH_STATE_ADDR;
  s->game_rate_calls++; s->game_rate_last = rate;
  if (s->magic == MH_MAGIC && s->stage == 5 && s->rate_mode == 1 && !s->req_stop && rate != 0) { s->game_rate_held++; return 0; }
  fn_rate_t fn = (fn_rate_t)s->fn_rate_game;
  return fn ? fn(handle, rate) : 0;   /* never a call to 0 (the injector sets it before the slot points here) */
}

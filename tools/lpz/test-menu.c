/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux host test for LPZ's menu and config (lpz/source/mihawk/menu_logic.h), built twice: as the FSR build has it
 * (-DLPZ_FSR: FSR 3 at 60% only, the config pinned at load) and as upstream's injector has it. The config file is a
 * temporary one (fopen is redirected), the game's memory a struct in this program.
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR tools/lpz/test-menu.c -lm -o /tmp/test-menu-fsr && /tmp/test-menu-fsr
 *   cc -O2 -Wall -Wextra -Werror tools/lpz/test-menu.c -lm -o /tmp/test-menu && /tmp/test-menu
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_RES_PCT=50 tools/lpz/test-menu.c -lm -o /tmp/test-menu-r50 && /tmp/test-menu-r50
 * (the last: tools/fsr/build-test.sh's FSR_RES_PCT=50 build; every "60" below is then 50, and 60 is a value it corrects)
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_RES_TOGGLE tools/lpz/test-menu.c -lm -o /tmp/test-menu-tg && /tmp/test-menu-tg
 * (FSR_RES_PCT=toggle: 60% or 50% kept, any other value 60%; the render resolution row flips between the two, writes the
 * file and sends a toast, or owes it inside a watch; "(next start)" against what the game renders at)
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 tools/lpz/test-menu.c -lm -o /tmp/test-menu-13 && /tmp/test-menu-13
 * (FSR_LPZ13=1, int30: quick taps through the pad hook's pad_or, read and cleared only with the menu open, what was
 * pressed before it opened never a tap, a held button one press, a refused read or clear no taps; VI-Patch's 1080p in
 * the render resolution row, its message and its toast; and everything above as before)
 * (/tmp/test-menu-fsr --ui <dir> writes the menu's text instead, for tools/lpz/menu-preview.py)
 * FSR build: crafted config files (the owner's res_pct=67 among them) come out as FSR 3 at 60% with lista_ib=0 and the
 * other keys kept, each correction logged once and the file written again; random button sequences (combinations,
 * holds with repeat, both pages) never leave FSR 3 at 60%, the cursor only reaches rows that can change, every such row
 * is reached, and the menu's text never names another generator, the mode, the sharpness or another resolution. */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

static int failed, checks;
#define CHECK(c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "%s:%d: FAILED: %s\n", __FILE__, __LINE__, #c); } } while (0)

#define NO_LSFG             /* as lpz_mihawk.elf is built (tools/build-lpz.sh) */
#include "../../lpz/source/name.h"
#include "../../lpz/source/mihawk/state.h"

/* ---- the game's memory: LPZ's state, written by kernel_proc_copyin */
static struct mh_state g_game_state;
#ifdef FSR_LPZ13
static int g_in_fail; static unsigned g_pad_writes;
#endif
static int kernel_proc_copyin(pid_t pid, const void *src, uint64_t addr, size_t len) {
  (void)pid;
  if (addr < MH_STATE_ADDR || addr + len > MH_STATE_ADDR + sizeof g_game_state) { fprintf(stderr, "copyin outside the state\n"); exit(2); }
#ifdef FSR_LPZ13
  if (addr == MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_or)) { if (g_in_fail) return -1; g_pad_writes++; }
#endif
  memcpy((uint8_t *)&g_game_state + (addr - MH_STATE_ADDR), src, len);
  return 0;
}

#ifdef FSR_LPZ13
/* the pad words lpz_pad_read takes (pad_buttons, pad_seq, pad_or), read from the same struct; a refusal on request */
static int g_out_fail;
static int kernel_proc_copyout(pid_t pid, uint64_t addr, void *dst, size_t len) {
  (void)pid;
  if (addr < MH_STATE_ADDR || addr + len > MH_STATE_ADDR + sizeof g_game_state) { fprintf(stderr, "copyout outside the state\n"); exit(2); }
  if (g_out_fail) return -1;
  memcpy(dst, (uint8_t *)&g_game_state + (addr - MH_STATE_ADDR), len);
  return 0;
}
#endif
/* ---- the config file: a temporary one */
static char g_cfg_tmp[64];
static FILE *test_fopen(const char *path, const char *mode) {
  if (strcmp(path, "/data/lpz/config.txt")) { fprintf(stderr, "fopen of %s\n", path); exit(2); }
  return fopen(g_cfg_tmp, mode);
}
#define fopen(p, m) test_fopen(p, m)
#include "../../lpz/source/mihawk/menu_logic.h"
#undef fopen
static int g_notified;
static void notify(const char *m) { (void)m; g_notified++; }

static void cfg_write(const char *text) {
  if (!text) { unlink(g_cfg_tmp); return; }
  FILE *c = fopen(g_cfg_tmp, "w"); fputs(text, c); fclose(c);
}
static char *cfg_read(void) {
  static char b[2048]; FILE *c = fopen(g_cfg_tmp, "r"); if (!c) return NULL;
  size_t n = fread(b, 1, sizeof b - 1, c); b[n] = 0; fclose(c); return b;
}
__attribute__((unused)) static int has_line(const char *text, const char *line) {   /* the file holds this whole line */
  size_t n = strlen(line);
  for (const char *p = text; (p = strstr(p, line)); p++) if ((p == text || p[-1] == '\n') && (p[n] == '\n' || !p[n])) return 1;
  return 0;
}
static void reset(void) {   /* the injector's state at its start */
  static const struct settings def = {1, 7, 2, 4, 3, 0, 0, 1, 0, 1, 0};
  g_set = def; g_ib = 0; g_hdr_fg = 1; g_vg_stage = 2; g_menu_open = 0; g_page = 0; g_sel = 0; g_msg[0] = 0; g_prev_b = 0;
  g_hold_menu_ms = g_hold_fg_ms = g_repeat_ms = 0; g_combo_fired = 0;
#ifdef LPZ_FSR
  memset(&g_fsr_cfg, 0, sizeof g_fsr_cfg); g_fsr_cfg_notes = 0; g_menu_defer = 0; g_menu_owed = 0;
#endif
}
/* loads a config as the injector does at its start: the log lines it writes, and whether the file was written again */
static char g_log[4096];
static void load(const char *text) {
  reset(); cfg_write(text);
  settings_load();
  memset(g_log, 0, sizeof g_log);
  FILE *f = fmemopen(g_log, sizeof g_log - 1, "w");
#ifdef LPZ_FSR
  fsr_cfg_report(f);
#endif
  fclose(f);
}
static const char *row(int r) {   /* a row of the menu's text, as the GPU gets it */
  static char t[MH_UI_COLS + 1];
  memcpy(t, g_ui + 64 + r * MH_UI_COLS, MH_UI_COLS); t[MH_UI_COLS] = 0; return t;
}
__attribute__((unused)) static int ui_has(const char *word) { for (int r = 0; r < MH_UI_ROWS; r++) if (strstr(row(r), word)) return 1; return 0; }

#ifdef LPZ_FSR
#define RES FSR_RES_PCT                              /* the build's one render resolution: 60, or 50 */
#define RES_S FSR_RES_STR(FSR_RES_PCT)
#ifdef FSR_RES_TOGGLE                                /* FSR_RES_PCT=toggle: 60 is the default, 50 is kept as well */
#define OTHER_S "55"
#define NOT_SHOWN "55%"
#define RES_OK() (RES_VAL[g_set.res] == 60 || RES_VAL[g_set.res] == 50)
#elif FSR_RES_PCT == 60
#define OTHER_S "50"                                 /* a resolution of upstream's menu that this build corrects */
#define NOT_SHOWN "50%"
#elif FSR_RES_PCT == 50
#define OTHER_S "60"
#define NOT_SHOWN "60%"
#else
#error "test-menu.c: FSR_RES_PCT 60 or 50"
#endif
#ifndef RES_OK
#define RES_OK() (RES_VAL[g_set.res] == RES)
#endif
static void test_config(void) {
  /* the owner's config: the FSR preset, the render resolution set to 67% in the menu */
  load("frame_gen=1\npreset=4\nmodo=fsrteste\nres_pct=67\ngraficos_nativos=0\nnitidez=4\nfila_max=3\nfps_na_tela=1\n"
       "atalho_menu=0\natalho_fg=1\nfluxo=0\nlista_ib=0\nvg_etapa=2\nhdr=1\n");
  CHECK(g_set.modo == 8 && g_set.preset == PRESET_FSR && RES_VAL[g_set.res] == RES && g_res_boot == g_set.res);
  CHECK(!strcmp(g_log, "config: res_pct 67 is not supported by the FSR build, using " RES_S "\nconfig: written again with the values the FSR build uses\n"));
  char *c = cfg_read();
  CHECK(c && has_line(c, "res_pct=" RES_S) && has_line(c, "modo=fsrteste") && has_line(c, "preset=4") && has_line(c, "fps_na_tela=1") && has_line(c, "hdr=1"));
  /* a config of upstream's modes, every key the FSR build pins wrong, the others kept */
  load("frame_gen=0\npreset=1\nmodo=mihawkguard\nres_pct=" OTHER_S "\ngraficos_nativos=1\nnitidez=6\nfila_max=2\nfps_na_tela=1\n"
       "atalho_menu=2\natalho_fg=3\nfluxo=2\nlista_ib=1\nvg_etapa=1\nhdr=0\n");
  CHECK(g_set.modo == 8 && g_set.preset == PRESET_FSR && RES_VAL[g_set.res] == RES && g_ib == 0);
  CHECK(g_set.fg == 0 && g_set.gfx == 1 && g_set.sharp == 6 && g_set.fila == 2 && g_set.fps == 1 && g_set.c_menu == 2 && g_set.c_fg == 3 && g_hdr_fg == 0);
  CHECK(strstr(g_log, "config: modo mihawkguard is not supported by the FSR build, using fsrteste\n") &&
        strstr(g_log, "config: preset 1 is not supported by the FSR build, using 4 (FSR 3)\n") &&
        strstr(g_log, "config: res_pct " OTHER_S " is not supported by the FSR build, using " RES_S "\n") &&
        strstr(g_log, "config: lista_ib 1 is not supported by the FSR build, using 0\n"));
  c = cfg_read();
  CHECK(c && has_line(c, "modo=fsrteste") && has_line(c, "preset=4") && has_line(c, "res_pct=" RES_S) && has_line(c, "lista_ib=0"));
  CHECK(c && has_line(c, "frame_gen=0") && has_line(c, "graficos_nativos=1") && has_line(c, "nitidez=6") && has_line(c, "fila_max=2") &&
        has_line(c, "atalho_menu=2") && has_line(c, "atalho_fg=3") && has_line(c, "vg_etapa=1") && has_line(c, "hdr=0"));
  /* read again: nothing left to correct, and the file is not written */
  load(cfg_read());
  CHECK(g_log[0] == 0 && g_set.fila == 2 && g_set.modo == 8 && RES_VAL[g_set.res] == RES);
  /* the first release's config (preset=3, the "Custom" slot) and other modes by name */
  const char *modes[] = {"mihawk", "lossless", "qualidade", "vetores", "captura", "hibrido", "guard", "nothing"};
  for (unsigned i = 0; i < sizeof modes / sizeof modes[0]; i++) {
    char t[128]; snprintf(t, sizeof t, "preset=3\nmodo=%s\nres_pct=67\n", modes[i]);
    load(t);
    CHECK(g_set.modo == 8 && g_set.preset == PRESET_FSR && RES_VAL[g_set.res] == RES && g_set.fila == 3);
    char want[96]; snprintf(want, sizeof want, "config: modo %s is not supported by the FSR build, using fsrteste\n", modes[i]);
    CHECK(strstr(g_log, want) && strstr(g_log, "config: preset 3 is not supported") && strstr(g_log, "config: res_pct 67 is not"));
  }
  /* no file: upstream's defaults are MihawkGen + Guard; pinned, nothing logged, no file made */
  load(NULL);
  CHECK(g_set.modo == 8 && g_set.preset == PRESET_FSR && RES_VAL[g_set.res] == RES && g_log[0] == 0 && !cfg_read());
  /* values the parser itself refuses or clamps; a res_pct between the steps; Windows line ends */
  load("preset=99\r\nmodo=fsrteste\r\nres_pct=62\r\nfila_max=7\r\nlista_ib=0\r\n");
  CHECK(g_set.modo == 8 && g_set.preset == PRESET_FSR && RES_VAL[g_set.res] == RES && g_set.fila == 3);
  CHECK(strstr(g_log, "config: preset 99 is not supported") && strstr(g_log, "config: res_pct 62 is not") && !strstr(g_log, "modo"));
  /* the supported file: nothing logged */
  load("frame_gen=1\npreset=4\nmodo=fsrteste\nres_pct=" RES_S "\nlista_ib=0\n");
  CHECK(g_log[0] == 0);
}
#ifdef FSR_RES_TOGGLE
static int res_index(int pct) { for (int i = 0; i < NRES; i++) if (RES_VAL[i] == pct) return i; return -1; }
static void test_toggle(void) {
  /* the two supported values are kept, nothing logged, the file not written; the others give 60, said once */
  load("frame_gen=1\npreset=4\nmodo=fsrteste\nres_pct=50\nlista_ib=0\n");
  CHECK(RES_VAL[g_set.res] == 50 && g_res_boot == g_set.res && g_log[0] == 0);
  load("res_pct=60\n");
  CHECK(RES_VAL[g_set.res] == 60 && g_log[0] == 0);
  const int bad[] = {55, 65, 67, 0, 100, 49, 51};
  for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; i++) {
    char t[64], want[96]; snprintf(t, sizeof t, "res_pct=%d\n", bad[i]);
    load(t);
    snprintf(want, sizeof want, "config: res_pct %d is not supported by the FSR build, using 60\n", bad[i]);
    int known = 0; for (int q = 0; q < NRES; q++) known |= RES_VAL[q] == bad[i];
    CHECK(RES_VAL[g_set.res] == 60);
    if (known) CHECK(strstr(g_log, want) && has_line(cfg_read(), "res_pct=60"));   /* the parser keeps only the menu's steps */
  }
  /* the row: reachable, flips 60 -> 50 -> 60, writes the file, a toast each time, "(next start)" against the game's */
  load("res_pct=60\n");
  g_menu_open = 1; g_page = 1; g_sel = AV_RES;
  CHECK(fsr_row_live(1, AV_RES) && fsr_row_step(1, AV_RES - 1, 1) == AV_RES);
  ui_build(); CHECK(strstr(row(3), "Render resolution") && strstr(row(3), "60%") && !strstr(row(3), "next start"));
  int n0 = g_notified;
  menu_tick(1, BT_RIGHT, 5000, NULL); menu_tick(1, 0, 5010, NULL);
  CHECK(RES_VAL[g_set.res] == 50 && g_notified == n0 + 1 && has_line(cfg_read(), "res_pct=50"));
  CHECK(!strcmp(g_msg, "  Resolution applies at the next game start") && !strcmp(fsr_res_toast(), FG_NAME ": render resolution 50% from the next game start"));
  ui_build(); CHECK(strstr(row(3), "50% (next start)"));
  menu_tick(1, BT_CROSS, 5020, NULL); menu_tick(1, 0, 5030, NULL);
  CHECK(RES_VAL[g_set.res] == 60 && g_notified == n0 + 2 && has_line(cfg_read(), "res_pct=60") && g_msg[0] == 0);
  CHECK(!strcmp(fsr_res_toast(), FG_NAME ": render resolution 60% (as now)"));
  ui_build(); CHECK(strstr(row(3), "60%") && !strstr(row(3), "next start"));
  menu_tick(1, BT_LEFT, 5040, NULL); menu_tick(1, 0, 5050, NULL);
  CHECK(RES_VAL[g_set.res] == 50 && g_notified == n0 + 3);
  /* the game started at 50% (the injector sets g_res_boot from boot3's patch, resinject.h): 60 is then the next start's */
  g_res_boot = res_index(50); menu_tick(1, BT_RIGHT, 5060, NULL); menu_tick(1, 0, 5070, NULL);
  CHECK(RES_VAL[g_set.res] == 60 && !strcmp(fsr_res_toast(), FG_NAME ": render resolution 60% from the next game start"));
  ui_build(); CHECK(strstr(row(3), "60% (next start)"));
  /* inside a watch (g_menu_defer): the file and the toast are owed (bits 1 and 8), not done */
  load("res_pct=60\n"); g_menu_open = 1; g_page = 1; g_sel = AV_RES; n0 = g_notified;
  g_menu_defer = 1; menu_tick(1, BT_RIGHT, 6000, NULL); menu_tick(1, 0, 6010, NULL);
  CHECK(RES_VAL[g_set.res] == 50 && g_notified == n0 && (g_menu_owed & 9) == 9 && !(g_menu_owed & 2) && has_line(cfg_read(), "res_pct=60"));
  g_menu_defer = 0; g_menu_owed = 0;
  settings_save(); CHECK(has_line(cfg_read(), "res_pct=50"));
  /* read back: 50 kept */
  load(cfg_read()); CHECK(RES_VAL[g_set.res] == 50 && g_log[0] == 0);
}
#endif
#endif

#if defined(LPZ_FSR) && defined(FSR_LPZ13)
/* ---- quick taps: one second of the injector's loop is 100 of these */
static void pad(uint32_t down, uint32_t seen) { g_game_state.pad_buttons = down; g_game_state.pad_or |= down | seen; g_game_state.pad_seq++; }
static uint64_t g_ms = 10000;
static uint32_t tick(void) {   /* as the main loop: read (and clear), then menu_tick */
  uint32_t b = 0; lpz_pad_read(1, &b); menu_tick(1, b, g_ms += 10, NULL); return b;
}
static void test_taps(void) {
  load("res_pct=60\n"); memset(&g_game_state, 0, sizeof g_game_state); g_taps = 0; g_taps_fresh = 0; g_out_fail = g_in_fail = 0;
  /* in play (menu closed): pad_or is neither taken nor written, whatever the player presses */
  unsigned w0 = g_pad_writes;
  for (int i = 0; i < 50; i++) { pad(i & 1 ? BT_CROSS | BT_DOWN : 0, BT_CIRCLE); tick(); }
  CHECK(!g_menu_open && g_pad_writes == w0 && g_game_state.pad_or == (BT_CROSS | BT_DOWN | BT_CIRCLE) && g_taps == 0);
  /* the menu opened: the first read only clears; what was pressed in play is no tap */
  g_menu_open = 1; g_page = 0; g_sel = 0; int sel0 = g_sel;
  pad(0, 0); tick();
  CHECK(g_game_state.pad_or == 0 && g_pad_writes == w0 + 1 && g_sel == sel0 && g_taps == 0);
  /* a tap of "down" between two reads (down and up before the next read): one step */
  pad(0, BT_DOWN); uint32_t b = tick();
  CHECK(b == 0 && g_sel != sel0 && g_game_state.pad_or == 0);
  int sel1 = g_sel;
  for (int i = 0; i < 5; i++) tick();                   /* nothing new: no step */
  CHECK(g_sel == sel1);
  /* a tap that is still down at the read, then up: one step, not two */
  pad(BT_DOWN, 0); tick(); int sel2 = g_sel; CHECK(sel2 != sel1);
  pad(0, BT_DOWN); tick(); CHECK(g_sel == sel2);         /* down until just before this read: the same press */
  tick(); CHECK(g_sel == sel2);
  /* held for 200 ms (under the repeat delay): one step */
  for (int i = 0; i < 20; i++) { pad(BT_DOWN, 0); tick(); }
  int sel3 = g_sel; CHECK(sel3 != sel2);
  pad(0, 0); tick(); CHECK(g_sel == sel3);
  /* three quick taps between three reads: three steps (the old read alone saw none) */
  int before = g_sel, steps = 0;
  for (int i = 0; i < 3; i++) { pad(0, BT_UP); int s0 = g_sel; tick(); steps += g_sel != s0; }
  CHECK(steps == 3 && g_sel != before);
  /* the read refused: no buttons, no taps, nothing written */
  unsigned w1 = g_pad_writes; g_out_fail = 1; pad(0, BT_UP); int s4 = g_sel; uint32_t bb = 7;
  CHECK(lpz_pad_read(1, &bb) == -1 && bb == 7 && g_pad_writes == w1); g_out_fail = 0;
  /* the clear refused (the game stopped or closing): those bits are not taken */
  g_in_fail = 1; tick(); CHECK(g_sel == s4 && g_game_state.pad_or != 0); g_in_fail = 0;
  tick(); CHECK(g_sel != s4);                           /* taken at the next read that clears them: the tap is not lost */
  /* the menu closed: taps dropped, nothing written any more; opened again: what came in between is no tap */
  g_menu_open = 0; unsigned w2 = g_pad_writes;
  for (int i = 0; i < 10; i++) { pad(0, BT_CROSS | BT_LEFT); tick(); }
  CHECK(g_pad_writes == w2 && g_taps == 0 && !g_taps_fresh);
  g_menu_open = 1; g_sel = 0; g_page = 0; tick(); CHECK(g_sel == 0 && g_page == 0 && g_game_state.pad_or == 0);
}
#ifdef FSR_RES_TOGGLE
static void test_vi_row(void) {
  /* the game renders at 50% by VI-Patch's 1080p (resinject.h sets g_res_boot and g_res_vi) and the config says 50 */
  load("res_pct=50\n"); g_res_vi = 1; g_res_boot = res_index(50);
  g_menu_open = 1; g_page = 1; g_sel = AV_RES;
  ui_build(); CHECK(strstr(row(3), "50% (VI-Patch)"));
  int n0 = g_notified;
  menu_tick(1, BT_RIGHT, 7000, NULL); menu_tick(1, 0, 7010, NULL);   /* to 60: the next start's, unless VI-Patch comes first */
  CHECK(RES_VAL[g_set.res] == 60 && g_notified == n0 + 1 && has_line(cfg_read(), "res_pct=60"));
  CHECK(!strcmp(g_msg, "  VI-Patch's 1080p may keep 50%"));
  CHECK(!strcmp(fsr_res_toast(), FG_NAME ": render resolution 60% from the next game start, unless VI-Patch's 1080p sets 50% first"));
  ui_build(); CHECK(strstr(row(3), "60% (next start)"));
  menu_tick(1, BT_RIGHT, 7020, NULL); menu_tick(1, 0, 7030, NULL);   /* back to 50: as now */
  CHECK(RES_VAL[g_set.res] == 50 && g_msg[0] == 0 && !strcmp(fsr_res_toast(), FG_NAME ": render resolution 50% (as now)"));
  ui_build(); CHECK(strstr(row(3), "50% (VI-Patch)"));
  /* the config said 60 at this start, VI-Patch's 1080p made it 50: the row says 60 for the next start */
  load("res_pct=60\n"); g_res_vi = 1; g_res_boot = res_index(50); g_menu_open = 1; g_page = 1; g_sel = AV_RES;
  ui_build(); CHECK(strstr(row(3), "60% (next start)"));
  /* boot3's own 50% (no VI-Patch): as before */
  load("res_pct=50\n"); g_res_vi = 0; g_res_boot = res_index(50); g_menu_open = 1; g_page = 1; g_sel = AV_RES;
  ui_build(); CHECK(strstr(row(3), "50%") && !strstr(row(3), "VI-Patch") && !strstr(row(3), "next start"));
  menu_tick(1, BT_RIGHT, 7040, NULL); menu_tick(1, 0, 7050, NULL);
  CHECK(!strcmp(g_msg, "  Resolution applies at the next game start") && !strcmp(fsr_res_toast(), FG_NAME ": render resolution 60% from the next game start"));
  g_res_vi = 0;
}
#endif
#endif

/* ---- random button sequences on an open menu */
static uint32_t rnd(void) { static uint64_t x = 0x9e3779b97f4a7c15ull; x ^= x << 13; x ^= x >> 7; x ^= x << 17; return (uint32_t)x; }
static void test_buttons(void) {
  load(NULL);
  static const uint32_t PRESS[] = {BT_UP, BT_DOWN, BT_LEFT, BT_RIGHT, BT_CROSS, BT_CIRCLE, BT_UP, BT_DOWN, BT_CROSS, BT_RIGHT, 0};
  uint64_t now = 1000; int reached[2][16] = {{0}}, opened = 0, saved = 0;
  for (int ev = 0; ev < 200000; ev++) {
    uint32_t b; int hold;
    int k = (int)(rnd() % 40);
    if (k == 0) { b = COMBOS[g_set.c_menu].mask; hold = 45; }                    /* open or close the menu */
    else if (k == 1) { b = COMBOS[g_set.c_fg].mask; hold = 45; }                 /* frame generation on/off */
    else if (k == 2 && !g_menu_open) { b = COMBOS[g_set.c_menu].mask; hold = 45; }
    else { b = PRESS[rnd() % (sizeof PRESS / sizeof PRESS[0])]; hold = 1 + (int)(rnd() % (rnd() % 8 ? 4 : 80)); }   /* now and then a long hold (repeat) */
    if (!g_menu_open && rnd() % 3) { b = COMBOS[g_set.c_menu].mask; hold = 45; }
    for (int t = 0; t < hold + 2; t++, now += 10) {
      menu_tick(1, t < hold ? b : 0, now, NULL);
      opened += g_menu_open;
#ifdef LPZ_FSR
      CHECK(g_set.modo == 8 && g_set.preset == PRESET_FSR && RES_OK());
      if (g_menu_open) CHECK(fsr_row_live(g_page, g_sel));
#endif
      if (g_menu_open && g_sel >= 0 && g_sel < 16) reached[g_page][g_sel] = 1;
      if (failed > 20) return;
    }
    if (g_menu_open && (ev & 63) == 0) {   /* the text the GPU draws: rebuilt as ui_push does */
      ui_build();
      int lit = 0; for (int r = 0; r < MH_UI_ROWS; r++) lit += g_ui[64 + MH_UI_ROWS * MH_UI_COLS + r] == 2;
      CHECK(lit == 1);                                                   /* the cursor is on a row drawn as selected */
#ifdef LPZ_FSR
      CHECK(!strncmp(row(0), g_page ? "  FSR Menu  >  Advanced" : "  FSR Menu", g_page ? 23 : 10));
      CHECK(!ui_has("MihawkGen") && !ui_has("Lossless") && !ui_has("Mode") && !ui_has("Preset") && !ui_has("Sharpness") && !ui_has("Motion detail"));
      CHECK(!ui_has(NOT_SHOWN) && !ui_has("55%") && !ui_has("65%") && !ui_has("67%"));
#ifdef FSR_RES_TOGGLE
      if (g_page) { char v[16]; snprintf(v, sizeof v, "%d%%", RES_VAL[g_set.res]);
        CHECK(strstr(row(3), "Render resolution") && strstr(row(3), v) && !strstr(row(3), "fixed")); }
#else
      if (g_page) CHECK(strstr(row(3), "Render resolution") && strstr(row(3), RES_S "% (fixed)") && !strchr(row(3), '<'));
#endif
      else CHECK(strstr(row(5), "Generator") && strstr(row(5), "FSR 3") && !strchr(row(5), '<'));
#else
      CHECK(!strncmp(row(0), "  LPZ FRAMEGEN", 14));
#endif
    }
    if (!g_menu_open && cfg_read()) saved = 1;
  }
  CHECK(opened > 0 && saved);
#ifdef LPZ_FSR
  /* every row that can change was reached, and no other */
  static const int WANT[2][16] = {{[IT_FG] = 1, [IT_FPS] = 1, [IT_ADV] = 1, [IT_CLOSE] = 1},
#ifdef FSR_RES_TOGGLE                                  /* the render resolution row too */
                                  {[AV_RES] = 1, [AV_GFX] = 1, [AV_FILA] = 1, [AV_CMENU] = 1, [AV_CFG] = 1, [AV_BACK] = 1}};
#else
                                  {[AV_GFX] = 1, [AV_FILA] = 1, [AV_CMENU] = 1, [AV_CFG] = 1, [AV_BACK] = 1}};
#endif
  for (int pg = 0; pg < 2; pg++) for (int i = 0; i < (pg ? NADV : NMAIN); i++) CHECK(reached[pg][i] == WANT[pg][i]);
  char *c = cfg_read();
#ifdef FSR_RES_TOGGLE                                  /* the file has what the menu left */
  char want_res[16]; snprintf(want_res, sizeof want_res, "res_pct=%d", RES_VAL[g_set.res]);
  CHECK(c && has_line(c, "modo=fsrteste") && has_line(c, "preset=4") && has_line(c, want_res) && has_line(c, "lista_ib=0"));
#else
  CHECK(c && has_line(c, "modo=fsrteste") && has_line(c, "preset=4") && has_line(c, "res_pct=" RES_S) && has_line(c, "lista_ib=0"));
#endif
#else
  /* upstream's menu: the mode, the resolution and the sharpness are reachable (Motion detail is not, without Lossless) */
  CHECK(reached[0][IT_PRESET] && reached[1][AV_MODO] && reached[1][AV_RES] && reached[1][AV_SHARP] && !reached[1][AV_FLUXO]);
#endif
}

/* --ui <dir>: the menu's text as ui_build makes it, both pages open (ui_main.bin, ui_adv.bin), for
 * tools/lpz/menu-preview.py; the selected rows are "Frame generation" and "Graphics" */
static int dump_ui(const char *dir) {
  load(NULL); g_menu_open = 1;
  for (int pg = 0; pg < 2; pg++) {
    g_page = pg; g_sel = pg ? AV_GFX : IT_FG; ui_build();
    char path[512]; snprintf(path, sizeof path, "%s/%s", dir, pg ? "ui_adv.bin" : "ui_main.bin");
    FILE *f = fopen(path, "wb"); if (!f || fwrite(g_ui, 1, sizeof g_ui, f) != sizeof g_ui) { perror(path); return 1; }
    fclose(f);
  }
  unlink(g_cfg_tmp);
  return 0;
}

int main(int argc, char **argv) {
  (void)g_has_lsfg; (void)preset_guess;               /* used by main.c */
  snprintf(g_cfg_tmp, sizeof g_cfg_tmp, "/tmp/test-menu-%d.txt", (int)getpid());
  if (argc == 3 && !strcmp(argv[1], "--ui")) return dump_ui(argv[2]);
#ifdef LPZ_FSR
  test_config();
#ifdef FSR_RES_TOGGLE
  test_toggle();
#endif
#ifdef FSR_LPZ13
  test_taps();
#ifdef FSR_RES_TOGGLE
  test_vi_row();
#endif
#endif
#else
  load("res_pct=67\nmodo=mihawkguard\npreset=2\n");   /* upstream keeps what the FSR build pins */
  CHECK(RES_VAL[g_set.res] == 67 && g_set.modo == 7 && g_set.preset == 2 && g_set.fila == 2);
#endif
  test_buttons();
  /* UI word 2: HDR for the FSR build's glass menu (menu_glass.comp); 0 in upstream's, whose menu.comp reserves it */
  load(NULL); g_menu_open = 1;
#ifdef LPZ_FSR
  g_hdr = 1; ui_build(); CHECK(((uint32_t *)g_ui)[2] == 1u);
  g_hdr = 0; ui_build(); CHECK(((uint32_t *)g_ui)[2] == 0u);
#else
  ui_build(); CHECK(((uint32_t *)g_ui)[2] == 0u && ((uint32_t *)g_ui)[3] == 0u);
#endif
  unlink(g_cfg_tmp);
  printf("%s: %d checks, %d failed\n",
#if defined(LPZ_FSR) && defined(FSR_RES_TOGGLE) && defined(FSR_LPZ13)
         "menu (FSR build, FSR_RES_PCT=toggle, FSR_LPZ13=1)",
#elif defined(LPZ_FSR) && defined(FSR_LPZ13)
         "menu (FSR build, FSR_LPZ13=1)",
#elif defined(LPZ_FSR) && defined(FSR_RES_TOGGLE)
         "menu (FSR build, FSR_RES_PCT=toggle)",
#elif defined(LPZ_FSR)
         "menu (FSR build)",
#else
         "menu (upstream)",
#endif
         checks, failed);
  return failed != 0;
}

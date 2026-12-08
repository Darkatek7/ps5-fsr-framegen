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
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=1 tools/lpz/test-menu.c -lm -o /tmp/test-menu-pf1 && /tmp/test-menu-pf1
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 tools/lpz/test-menu.c -lm -o /tmp/test-menu-pf2 && /tmp/test-menu-pf2
 *   cc -O2 -Wall -Wextra -Werror -DLPZ_FSR -DFSR_RES_TOGGLE -DFSR_LPZ13 -DFSR_PADFIX=2 -DFSR_LEAN tools/lpz/test-menu.c -lm -o /tmp/test-menu-lean && /tmp/test-menu-lean
 * (FSR_LEAN=1, int35: the advanced page's GPU load row, Auto / Slim / Full in both directions and by X, the file written at
 * once or owed inside a watch, the injector's flag set; the config key fsr_lean read, an unknown value said once and the
 * file written again, five corrections at once; "Auto (slim)" or "Auto (full)" as leaninject.h reports the lists)
 * (FSR_PADFIX, int31, lpz/source/mihawk/padfix.h: the game's pad modelled read by read, one controller or a second, idle
 * one read after it, before it or half a frame later, single reads without the buttons, presses one after another, loop
 * stalls, the clear's race; upstream's second shortcuts, the family rule over all 81 config pairs and v1.1.0's values,
 * the toasts' and the hint row's length, the masks, and the diagnostic line. With 1 the robust hold's cases are the
 * failures it is there for, checked as such; with 2 they open once. The taps of FSR_LPZ13 as before.)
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
#ifdef FSR_PADFIX
static void hook(uint32_t st);   /* the pad hook's read (blob.c, mh_pad), below */
static int g_race; static uint32_t g_race_st;   /* the next clear of pad_or lands inside a read of the hook: its store comes after */
#endif
#ifdef FSR_PADFIX
static unsigned g_copyins;                      /* every write into the game */
#endif
static int kernel_proc_copyin(pid_t pid, const void *src, uint64_t addr, size_t len) {
  (void)pid;
#ifdef FSR_PADFIX
  g_copyins++;
#endif
  if (addr < MH_STATE_ADDR || addr + len > MH_STATE_ADDR + sizeof g_game_state) { fprintf(stderr, "copyin outside the state\n"); exit(2); }
#ifdef FSR_LPZ13
  if (addr == MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_or)) { if (g_in_fail) return -1; g_pad_writes++;
#ifdef FSR_PADFIX
    if (g_race) { g_race = 0; hook(g_race_st); return 0; }   /* the hook loaded pad_or before the clear and stores after it */
#endif
  }
#endif
  memcpy((uint8_t *)&g_game_state + (addr - MH_STATE_ADDR), src, len);
  return 0;
}

#ifdef FSR_PADFIX
/* the game's import slot of scePadReadState, as the diagnostic reads it */
static uint64_t g_slot;
static uint64_t kernel_proc_getlong(pid_t pid, uint64_t addr) {
  (void)pid; if (addr != MH_PAD_GOT) { fprintf(stderr, "getlong outside the pad slot\n"); exit(2); }
  return g_slot;
}
#endif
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
#if defined(LPZ_FSR) && defined(FSR_LEAN)
  memset(&g_lean_cfg, 0, sizeof g_lean_cfg); g_lean_pick = 0; g_lean_menu_owed = 0; g_lean_live_shown = -1;
#endif
#ifdef FSR_PADFIX   /* a fresh injector */
  memset(&g_pf_rd, 0, sizeof g_pf_rd); memset(&g_pf, 0, sizeof g_pf);
#if FSR_PADFIX >= 2
  g_pf_seq = g_pf_word = 0; g_pf_init = g_pf_untrusted = g_pf_stale = 0; g_pf_seen_menu = g_pf_seen_fg = g_pf_seen_any = 0; g_pf_mute = 0; g_pf_prev_ms = 0;
#endif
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
static void test_fps(void) {
  load(NULL);
  CHECK(fsr_fps_mode() == FPS_OFF && g_fps_style == FPS_COMPACT);
  load("fps_na_tela=1\n");
  CHECK(fsr_fps_mode() == FPS_COMPACT);
  load("fps_na_tela=1\nfps_style=fuller\n");
  CHECK(fsr_fps_mode() == FPS_COMPACT);
  load("fps_na_tela=1\nfps_style=full\r\n");
  CHECK(fsr_fps_mode() == FPS_FULL);
  load("fps_na_tela=0\nfps_style=full\n");
  CHECK(fsr_fps_mode() == FPS_OFF && g_fps_style == FPS_FULL);

  g_menu_open = 1;
  g_sel = IT_FPS;
  ui_build();
  CHECK(strstr(row(9), "FPS counter") && strstr(row(9), "Off"));
  fsr_menu_change(1, BT_RIGHT);
  ui_build();
  CHECK(fsr_fps_mode() == FPS_COMPACT && strstr(row(9), "Compact"));
  fsr_menu_change(1, BT_CROSS);
  ui_build();
  CHECK(fsr_fps_mode() == FPS_FULL && strstr(row(9), "Full"));
  settings_save();
  CHECK(has_line(cfg_read(), "fps_na_tela=1") && has_line(cfg_read(), "fps_style=full"));
  fsr_menu_change(1, BT_RIGHT);
  CHECK(fsr_fps_mode() == FPS_OFF);
  settings_save();
  CHECK(has_line(cfg_read(), "fps_na_tela=0") && has_line(cfg_read(), "fps_style=full"));
  fsr_menu_change(-1, BT_LEFT);
  CHECK(fsr_fps_mode() == FPS_FULL);
  fsr_menu_change(-1, BT_LEFT);
  CHECK(fsr_fps_mode() == FPS_COMPACT);
  settings_save();
  CHECK(has_line(cfg_read(), "fps_na_tela=1") && has_line(cfg_read(), "fps_style=compact"));
  load(cfg_read());
  CHECK(fsr_fps_mode() == FPS_COMPACT);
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
#ifdef FSR_LEAN
static void test_lean(void) {
  /* the config: the three values kept without a word, nothing or another value auto, an unknown one said once */
  static const char *const OK[] = {"fsr_lean=auto\n", "fsr_lean=slim\n", "fsr_lean=full\r\n"};
  for (int i = 0; i < 3; i++) { load(OK[i]); CHECK(g_lean_pick == i && g_log[0] == 0); }
  load(NULL); CHECK(g_lean_pick == 0 && g_log[0] == 0);
  load("res_pct=60\n"); CHECK(g_lean_pick == 0 && g_log[0] == 0);
  static const char *const BAD[] = {"lean", "slimmer", "", "Full", "2", "auto x"};
  for (unsigned i = 0; i < sizeof BAD / sizeof BAD[0]; i++) {
    char t[64], want[96]; snprintf(t, sizeof t, "fsr_lean=%s\n", BAD[i]); load(t);
    snprintf(want, sizeof want, "config: fsr_lean %s is not known, using auto\n", BAD[i]);
    CHECK(g_lean_pick == 0 && strstr(g_log, want) && strstr(g_log, "config: written again") && has_line(cfg_read(), "fsr_lean=auto"));
  }
  load("fsr_lean=slim\nfsr_lean=full\n"); CHECK(g_lean_pick == 2 && g_log[0] == 0);   /* the last line wins, as for every key */
  /* five corrections at once: every one said */
  load("preset=3\nmodo=guard\nres_pct=67\nlista_ib=1\nfsr_lean=x\n");
  CHECK(strstr(g_log, "config: modo guard") && strstr(g_log, "config: preset 3") && strstr(g_log, "config: res_pct 67") &&
        strstr(g_log, "config: lista_ib 1") && strstr(g_log, "config: fsr_lean x is not known"));
  /* the row: reachable, Auto -> Slim -> Full -> Auto to the right and by X, back to the left; the file and the flag at once */
  load("fsr_lean=auto\n");
  g_menu_open = 1; g_page = 1; g_sel = AV_LEAN;
  CHECK(fsr_row_live(1, AV_LEAN) && fsr_row_step(1, AV_RES, 1) == AV_LEAN && fsr_row_step(1, AV_LEAN, 1) == AV_GFX);
  ui_build(); CHECK(strstr(row(3), "Render resolution") && strstr(row(4), "GPU load") && strstr(row(4), "< Auto >"));
  static const uint32_t KEY[] = {BT_RIGHT, BT_CROSS, BT_RIGHT, BT_LEFT, BT_LEFT, BT_LEFT};
  static const int AFTER[] = {1, 2, 0, 2, 1, 0};
  uint64_t now = 7000;
  for (int i = 0; i < 6; i++) {
    g_lean_menu_owed = 0;
    menu_tick(1, KEY[i], now, NULL); menu_tick(1, 0, now + 10, NULL); now += 20;
    char want[32]; snprintf(want, sizeof want, "fsr_lean=%s", LEAN_PICK_CFG[AFTER[i]]);
    CHECK(g_lean_pick == AFTER[i] && g_lean_menu_owed == 1 && has_line(cfg_read(), want) && !strcmp(g_msg, LEAN_PICK_MSG[AFTER[i]]));
    ui_build(); CHECK(strstr(row(4), LEAN_PICK_NAME[AFTER[i]]) && strstr(row(15), LEAN_PICK_MSG[AFTER[i]] + 2));
  }
  for (int i = 0; i < 3; i++) CHECK(strlen(LEAN_PICK_MSG[i]) <= MH_UI_COLS);
  /* auto names the list leaninject.h reports; slim and full do not */
  g_lean_live_shown = 1; ui_build(); CHECK(strstr(row(4), "< Auto (slim) >"));
  g_lean_live_shown = 0; ui_build(); CHECK(strstr(row(4), "< Auto (full) >"));
  g_lean_pick = 1; ui_build(); CHECK(strstr(row(4), "< Slim >") && !strstr(row(4), "("));
  g_lean_pick = 0; g_lean_live_shown = -1; ui_build(); CHECK(strstr(row(4), "< Auto >"));
  /* inside a watch: the file owed (bit 1), the injector's flag set at once */
  load("fsr_lean=auto\n"); g_menu_open = 1; g_page = 1; g_sel = AV_LEAN;
  g_menu_defer = 1; menu_tick(1, BT_RIGHT, 8000, NULL); menu_tick(1, 0, 8010, NULL);
  CHECK(g_lean_pick == 1 && g_lean_menu_owed == 1 && (g_menu_owed & 1) && has_line(cfg_read(), "fsr_lean=auto"));
  g_menu_defer = 0; g_menu_owed = 0;
  settings_save(); CHECK(has_line(cfg_read(), "fsr_lean=slim"));
  load(cfg_read()); CHECK(g_lean_pick == 1 && g_log[0] == 0);
}
#endif
#endif

static uint32_t rnd(void) { static uint64_t x = 0x9e3779b97f4a7c15ull; x ^= x << 13; x ^= x >> 7; x ^= x << 17; return (uint32_t)x; }
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
/* ---- quick taps: one second of the injector's loop is 100 of these */
__attribute__((unused)) static void pad(uint32_t down, uint32_t seen) { g_game_state.pad_buttons = down; g_game_state.pad_or |= down | seen; g_game_state.pad_seq++; }
static uint64_t g_ms = 10000;
__attribute__((unused)) static uint32_t tick(void) {   /* as the main loop: read (and clear), then menu_tick */
  uint32_t b = 0; lpz_pad_read(1, &b); menu_tick(1, b, g_ms += 10, NULL); return b;
}
#if !defined(FSR_PADFIX) || FSR_PADFIX < 2   /* FSR_PADFIX=2 takes pad_or in play too: test_pf_menu has its taps */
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
#endif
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

#if defined(LPZ_FSR) && defined(FSR_PADFIX)
/* ---- FSR_PADFIX (padfix.h): the game's pad read by read */
#define PF2 (FSR_PADFIX >= 2)
#define MR (BT_L1 | BT_R1 | BT_RIGHT)
#define FL (BT_L1 | BT_R1 | BT_LEFT)
#define M3 (BT_L3 | BT_R3 | BT_RIGHT)
#define F3 (BT_L3 | BT_R3 | BT_LEFT)
#define PAD_ORIG 0x8009fb080ull                 /* the system's scePadReadState (run 103's log and the issue's) */
#define PAD_MINE (MH_BLOB_ADDR + 0x1200)
static void hook(uint32_t st) {                 /* blob.c's mh_pad, a read that succeeded */
  struct mh_state *g = &g_game_state;
  g->pad_rc = 0; g->pad_buttons = st; g->pad_or |= st; g->pad_seq++;
  if (g->menu_open || (g->mask_c1 && (st & g->mask_c1) == g->mask_c1) || (g->mask_c2 && (st & g->mask_c2) == g->mask_c2)) g->pad_masked++;
}
static uint64_t g_t = 100000;                   /* the test's clock, ms */
static int g_opens, g_fgs, g_steps;             /* the menu opened or closed, frame generation switched, the cursor moved */
static char g_dl[1 << 16]; static size_t g_dln; /* the diagnostic's lines */
static void ltick(void) {                       /* the injector's loop: a read, then the menu's tick */
  int mo = g_menu_open, fg = g_set.fg, sel = g_sel;
  uint32_t b = 0; lpz_pad_read(1, &b); menu_tick(1, b, g_t, NULL);
  g_opens += mo != g_menu_open; g_fgs += fg != g_set.fg; g_steps += mo == g_menu_open && sel != g_sel;
}
static void dtick(void) {                       /* the main loop's once a second: the line when it is due */
  char l[1024] = ""; FILE *f = fmemopen(l, sizeof l, "w"); lpz_pad_diag_tick(1, f, (int)(g_t / 1000), g_game_state.calls, g_t);
  long w = ftell(f); fclose(f); l[w > 0 && w < (long)sizeof l ? w : 0] = 0;
  size_t n = strlen(l); if (g_dln + n < sizeof g_dl) { memcpy(g_dl + g_dln, l, n + 1); g_dln += n; }
}
/* the game: a frame every `period` ms reads the real pad (`drop`: every drop-th of those reads nothing pressed), and with
 * `second` 1 an idle pad right after it, 2 right before it, 3 half a frame later; the loop reads every 10 ms, except in
 * the first `sect` ms of every second (its own work once a second) */
static struct { uint32_t real; int second, drop, period, diag, sect; unsigned n; } G;
static void ms(uint32_t n) {
  while (n--) {
    g_t++;
    if (g_t % G.period == 0) {
      g_game_state.calls++;
      if (G.second == 2) hook(0);
      hook(G.drop && ++G.n % G.drop == 0 ? 0 : G.real);
      if (G.second == 1) hook(0);
    }
    if (G.second == 3 && g_t % G.period == (uint64_t)G.period / 2) hook(0);
    if (g_t % 10 == 0 && !(G.sect && g_t % 1000 < (uint64_t)G.sect)) ltick();
    if (G.diag && g_t % 1000 == 500) dtick();
  }
}
static void hold(uint32_t st, uint32_t dur) { G.real = st; ms(dur); G.real = 0; ms(300); }
static void pf_start(const char *cfg) {         /* a fresh injector over a game whose pad nobody touches, the menu closed */
  load(cfg ? cfg : "res_pct=60\n"); memset(&g_game_state, 0, sizeof g_game_state);
  g_game_state.mask_c1 = COMBOS[g_set.c_menu].mask; g_game_state.mask_c2 = COMBOS[g_set.c_fg].mask;   /* as main.c sets them */
  g_taps = 0; g_taps_fresh = 0; g_out_fail = g_in_fail = 0; g_race = 0; g_slot = PAD_MINE;
  memset(&G, 0, sizeof G); G.period = 33; g_dln = 0; g_dl[0] = 0;
  g_t = (g_t / 1000 + 10) * 1000;
  lpz_pad_diag_start(PAD_ORIG, PAD_MINE, 0, g_t);
  ms(300); g_opens = g_fgs = g_steps = 0;
}
static long num_before(const char *l, const char *ph) {   /* the number right before the phrase in a line, or -1 */
  const char *p = l ? strstr(l, ph) : NULL; if (!p) return -1;
  while (p > l && p[-1] == ' ') p--;
  const char *q = p; while (q > l && q[-1] >= '0' && q[-1] <= '9') q--;
  return q < p ? atol(q) : -1;
}
static long num_after(const char *l, const char *ph) { const char *p = l ? strstr(l, ph) : NULL; return p ? atol(p + strlen(ph)) : -1; }
static const char *line_with(const char *ph) {   /* the last diagnostic line holding the phrase */
  static char l[1024]; const char *hit = NULL;
  for (const char *p = g_dl; (p = strstr(p, ph)); p++) hit = p;
  if (!hit) return NULL;
  while (hit > g_dl && hit[-1] != '\n') hit--;
  size_t n = strcspn(hit, "\n"); if (n >= sizeof l) n = sizeof l - 1; memcpy(l, hit, n); l[n] = 0; return l;
}
static int count_lines(const char *ph) { int n = 0; for (const char *p = g_dl; (p = strstr(p, ph)); p++) n++; return n; }

/* upstream's second shortcuts, the family rule, the config, the texts, the masks */
static void test_pf_combos(void) {
  CHECK(NCOMBOS == 9 && COMBOS[7].mask == M3 && COMBOS[8].mask == F3 && !strcmp(COMBOS[7].name, "L3+R3+Right") && !strcmp(COMBOS[8].name, "L3+R3+Left"));
  for (int i = 0; i < 7; i++) CHECK(COMBOS[i].mask & BT_L1 && pf_menu2(i) == M3 && pf_fg2(i) == F3);   /* v1.1.0's seven, in their places */
  /* every pair a config can name: v1.1.0's own values (0 to 6) load as v1.1.0 loads them, the others by the family rule;
   * the four shortcuts then never collide, and the file written holds what was loaded */
  for (int m = -1; m <= 9; m++) for (int g = -1; g <= 9; g++) {
    char t[96]; snprintf(t, sizeof t, "atalho_menu=%d\natalho_fg=%d\n", m, g); load(t);
    int em = m >= 0 && m < 9 ? m : 0, eg = g >= 0 && g < 9 ? g : 1;   /* what the parser keeps (the defaults 0 and 1) */
    CHECK(g_set.c_menu == em && pf_ok(g_set.c_menu, g_set.c_fg));
    if (em < 7 && eg < 7) CHECK(g_set.c_fg == (eg == em ? (em + 1) % 7 : eg));   /* v1.1.0's rule, NCOMBOS 7 there */
    else if (pf_ok(em, eg)) CHECK(g_set.c_fg == eg);
    uint32_t k[4] = {COMBOS[g_set.c_menu].mask, pf_menu2(g_set.c_menu), COMBOS[g_set.c_fg].mask, pf_fg2(g_set.c_fg)};
    for (int i = 0; i < 4; i++) for (int j = i + 1; j < 4; j++) if (k[i] && k[j]) CHECK(k[i] != k[j]);
    settings_save(); int c1 = g_set.c_menu, c2 = g_set.c_fg; load(cfg_read()); CHECK(g_set.c_menu == c1 && g_set.c_fg == c2);
    if (m >= 0 && m < 7 && g >= 0 && g < 7 && m != g) {   /* v1.1.0's own pair: the file names it as before */
      char a[32], b[32]; snprintf(a, sizeof a, "atalho_menu=%d", m); snprintf(b, sizeof b, "atalho_fg=%d", g);
      CHECK(has_line(cfg_read(), a) && has_line(cfg_read(), b));
    }
  }
  /* v1.1.0's file, as it writes one: read and written again unchanged in its shortcut lines */
  load("frame_gen=1\npreset=4\nmodo=fsrteste\nres_pct=60\ngraficos_nativos=0\nnitidez=4\nfila_max=3\nfps_na_tela=0\natalho_menu=3\natalho_fg=5\n"
       "fluxo=0\nlista_ib=0\nvg_etapa=2\nhdr=1\n");
  settings_save(); CHECK(has_line(cfg_read(), "atalho_menu=3") && has_line(cfg_read(), "atalho_fg=5") && g_log[0] == 0);
  /* the rows: the menu's shortcut through all nine, the on/off one within its family, the rule after every step */
  load(NULL); g_menu_open = 1; g_page = 1; int seen_m[9] = {0};
  for (int i = 0; i < 2000; i++) {
    int d = rnd() % 3 ? 1 : -1, menu = rnd() & 1, om = g_set.c_menu, og = g_set.c_fg;
    g_sel = menu ? AV_CMENU : AV_CFG; fsr_menu_change(d, d > 0 ? BT_RIGHT : BT_LEFT);
    CHECK(pf_ok(g_set.c_menu, g_set.c_fg));
    if (!menu) CHECK(g_set.c_menu == om && pf_l3(g_set.c_fg) == pf_l3(og));
    seen_m[g_set.c_menu] = 1;
  }
  for (int i = 0; i < 9; i++) CHECK(seen_m[i]);
  load("atalho_menu=0\natalho_fg=1\n"); g_page = 1; g_sel = AV_CFG; int seen_g[9] = {0};
  for (int i = 0; i < 20; i++) { fsr_menu_change(1, BT_RIGHT); seen_g[g_set.c_fg] = 1; }
  CHECK(!seen_g[0] && !seen_g[7] && !seen_g[8]); for (int i = 1; i < 7; i++) CHECK(seen_g[i]);
  load("atalho_menu=6\natalho_fg=1\n"); g_page = 1; g_sel = AV_CMENU; fsr_menu_change(1, BT_RIGHT);
  CHECK(g_set.c_menu == 7 && g_set.c_fg == 8);                          /* upstream: the menu's family takes the other */
  g_sel = AV_CFG; fsr_menu_change(1, BT_RIGHT); CHECK(g_set.c_fg == 8); fsr_menu_change(-1, BT_LEFT); CHECK(g_set.c_fg == 8);
  g_sel = AV_CMENU; fsr_menu_change(1, BT_RIGHT); CHECK(g_set.c_menu == 8 && g_set.c_fg == 7);
  fsr_menu_change(1, BT_RIGHT); CHECK(g_set.c_menu == 0 && g_set.c_fg == 1);   /* back to L1+R1's: upstream's 1 */
  fsr_menu_change(-1, BT_LEFT); CHECK(g_set.c_menu == 8 && g_set.c_fg == 7);
  /* the hint row (44 columns) and the toasts (116 characters with the name) for every pair the rule allows */
  for (int m = 0; m < 9; m++) for (int g = 0; g < 9; g++) {
    if (!pf_ok(m, g)) continue;
    g_set.c_menu = m; g_set.c_fg = g; g_menu_open = 1;
    for (int pg = 0; pg < 2; pg++) {
      g_page = pg; g_sel = pg ? AV_GFX : IT_FG; ui_build();
      char want[96];
      if (pg && pf_menu2(m)) snprintf(want, sizeof want, "  Also: L3+R3+Right menu, L3+R3+Left on/off");
      else snprintf(want, sizeof want, "  Quick on/off: %s%s", COMBOS[g].name, pf_fg2(g) ? " or L3+R3+Left" : "");
      CHECK(strlen(want) <= MH_UI_COLS && !strncmp(row(13), want, strlen(want)));
    }
    const char *a = pf_toast("frame generation ON (60 fps)");
    CHECK(strlen(a) <= 116 && !!strstr(a, " or L3+R3+Right") == !!pf_menu2(m) && strstr(a, COMBOS[m].name));
    a = pf_toast("motion vectors ready - frame generation ON");
    CHECK(strlen(a) <= 116 && !strncmp(a, FG_NAME ": motion vectors ready - frame generation ON. Menu: hold ", 69));
    /* the masks: the chosen two, not the second shortcuts (upstream 624b7f0 does the same) */
    g_menu_open = 0; memset(&g_game_state, 0, sizeof g_game_state); apply_live(1);
    CHECK(g_game_state.mask_c1 == COMBOS[m].mask && g_game_state.mask_c2 == COMBOS[g].mask);
  }
  load(NULL); g_set.c_menu = 0; g_set.c_fg = 1;
  CHECK(!strcmp(pf_toast("frame generation ON (60 fps)"), FG_NAME ": frame generation ON (60 fps). Menu: hold L1+R1+Right or L3+R3+Right"));
}

/* the shortcuts held, read by read */
static void test_pf_hold(void) {
  static const uint32_t SEQ[3] = {BT_L1, BT_R1, BT_RIGHT};
  /* one controller: L1+R1+Right 800 ms opens, again closes; L3+R3+Right likewise; L3+R3+Left and L1+R1+Left switch */
  pf_start(NULL); hold(MR, 800); CHECK(g_menu_open && g_opens == 1 && g_fgs == 0);
  hold(MR, 800); CHECK(!g_menu_open && g_opens == 2);
  hold(M3, 800); CHECK(g_menu_open && g_opens == 3); hold(M3, 800); CHECK(!g_menu_open && g_opens == 4);
  int fg0 = g_set.fg; hold(F3, 800); CHECK(g_set.fg == !fg0 && g_fgs == 1); hold(FL, 800); CHECK(g_set.fg == fg0 && g_fgs == 2 && g_opens == 4);
  /* 350 ms is not 400 */
  pf_start(NULL); hold(MR, 350); hold(M3, 350); hold(F3, 350); hold(FL, 350); CHECK(g_opens == 0 && g_fgs == 0);
  /* two holds of 300 ms 150 ms apart are not one */
  pf_start(NULL); G.real = MR; ms(300); G.real = 0; ms(150); G.real = MR; ms(300); G.real = 0; ms(300); CHECK(g_opens == 0);
  /* shortcuts of the L3 family chosen: L1+R1 does nothing, and no second shortcut */
  pf_start("atalho_menu=7\natalho_fg=8\n"); CHECK(g_set.c_menu == 7 && g_set.c_fg == 8);
  hold(MR, 800); hold(FL, 800); CHECK(g_opens == 0 && g_fgs == 0);
  hold(F3, 800); CHECK(g_fgs == 1); hold(M3, 800); CHECK(g_opens == 1 && g_menu_open);
  /* a second, idle pad: right after the real one (the loop's word is nearly always the idle one), right before it, or half
   * a frame later (the word alternates). 1: as v1.1.0, only "before" opens. 2: all open, once, and a 3 s hold is one fire */
  for (int sec = 1; sec <= 3; sec++) {
    pf_start(NULL); G.second = sec; hold(MR, 800);
    if (sec == 2 || PF2) CHECK(g_menu_open && g_opens == 1); else CHECK(!g_menu_open && g_opens == 0);
    pf_start(NULL); G.second = sec; hold(M3, 800);
    if (sec == 2 || PF2) CHECK(g_menu_open && g_opens == 1); else CHECK(!g_menu_open && g_opens == 0);
    pf_start(NULL); G.second = sec; hold(F3, 800);
    if (sec == 2 || PF2) CHECK(g_fgs == 1); else CHECK(g_fgs == 0);
    if (PF2) {
      pf_start(NULL); G.second = sec; hold(MR, 3000); CHECK(g_menu_open && g_opens == 1);
      hold(MR, 3000); CHECK(!g_menu_open && g_opens == 2);
      pf_start(NULL); G.second = sec; hold(FL, 3000); CHECK(g_fgs == 1 && g_opens == 0);
    }
  }
  /* single reads without the buttons: every 5th, every 2nd frame (one controller). 1: never opens. 2: once */
  for (int dr = 2; dr <= 5; dr += 3) {
    pf_start(NULL); G.drop = dr; hold(MR, 800);
    CHECK(PF2 ? g_opens == 1 && g_menu_open : g_opens == 0);
    if (PF2) { hold(MR, 3000); CHECK(g_opens == 2 && !g_menu_open); hold(F3, 3000); CHECK(g_fgs == 1); }
  }
  /* presses one after another: L1, R1 and Right each alone, read within one interval of the loop, then nothing */
  pf_start(NULL);
  for (int k = 0; k < 10; k++) { ms(10 - g_t % 10 + 2); hook(BT_L1); hook(BT_R1); hook(BT_RIGHT); ms(500); }
  CHECK(g_opens == 0 && g_fgs == 0);
  /* ... and the game stops reading its pad right after such a sequence (a load): not held for want of new reads */
  pf_start(NULL); G.period = 1 << 30; ms(10 - g_t % 10 + 2); hook(BT_L1); hook(BT_R1); hook(BT_RIGHT); ms(2000);
  CHECK(g_opens == 0 && g_fgs == 0);
  /* ... the same buttons at the game's own rate, one a frame, for 2 s */
  pf_start(NULL); for (int k = 0; k < 2000; k++) { G.real = SEQ[(g_t / 33) % 3]; ms(1); } G.real = 0; ms(300);
  CHECK(g_opens == 0 && g_fgs == 0);
  /* ... and two stalls of the loop back to back (a texture scan, a flush), in each L1, R1 and Right pressed in turn */
  pf_start(NULL);
  for (int k = 0; k < 2; k++) {
    for (int i = 0; i < 500; i++) { g_t++; if (g_t % 33 == 0) { g_game_state.calls++; hook(SEQ[(g_t / 33) % 3]); } }
    ltick();
  }
  ms(400); CHECK(g_opens == 0 && g_fgs == 0);
  /* a real hold across a stall still opens, 400 ms after the stall */
  pf_start(NULL); G.real = MR; ms(200);
  for (int i = 0; i < 700; i++) { g_t++; if (g_t % 33 == 0) { g_game_state.calls++; hook(MR); } }
  if (PF2) { ms(300); CHECK(g_opens == 0); ms(200); CHECK(g_opens == 1); }   /* 2: the hold starts again after the stall */
  else { ms(20); CHECK(g_opens == 1); }                                         /* 1: as v1.1.0, the stall counts as held */
  G.real = 0; ms(300);
  /* the main loop's own work once a second: no read for 150 ms (12 depth reads 3 ms apart, a flush, the reports). A hold of
   * 800 ms opens at every phase of it, and 2's L3+R3 and on/off as well: a read interval under PF_STALL_MS is no stall */
  for (int ph = 0; ph < 1000; ph += 25) {
    pf_start(NULL); G.sect = 150; ms(1000 - (uint32_t)(g_t % 1000) + (uint32_t)ph);
    hold(MR, 800); CHECK(g_opens == 1 && g_menu_open);
    pf_start(NULL); G.sect = 150; ms(1000 - (uint32_t)(g_t % 1000) + (uint32_t)ph);
    hold(M3, 800); CHECK(g_opens == 1 && g_menu_open);
    pf_start(NULL); G.sect = 150; ms(1000 - (uint32_t)(g_t % 1000) + (uint32_t)ph);
    hold(FL, 800); CHECK(g_fgs == 1 && g_opens == 0);
  }
  /* the clear's race (2): a clear inside the hook's own "pad_or |= b" brings the bits of the read before back once. A hold
   * of 0.45 to 3 s then a release of 150 to 450 ms with that race at its first clear or anywhere in it: one fire each */
  if (PF2) {
    static const uint32_t C[4] = {MR, M3, FL, F3};
    int bad = 0;
    for (int trial = 0; trial < 400; trial++) {
      if (trial % 40 == 0) pf_start(NULL);
      uint32_t c = C[rnd() % 4]; int h = 450 + (int)(rnd() % 2550), r = 150 + (int)(rnd() % 300), at = (int)(rnd() % (unsigned)r);
      int o0 = g_opens, f0 = g_fgs; G.drop = trial % 3 ? 0 : 4; G.second = trial % 5 == 0 ? 1 : 0;
      G.real = c; ms((uint32_t)h); G.real = 0;
      g_race = 1; g_race_st = 0;                       /* the first clear after the release */
      ms((uint32_t)at); g_race = 1; g_race_st = 0; ms((uint32_t)(r - at));
      g_race = 0;
      int want_m = c == MR || c == M3;
      if ((g_opens - o0) != want_m || (g_fgs - f0) != !want_m) { bad++; if (bad < 4) fprintf(stderr, "race trial %d: combo %#x hold %d release %d at %d drop %d second %d: opens %d fgs %d\n", trial, c, h, r, at, G.drop, G.second, g_opens - o0, g_fgs - f0); }
      if (g_menu_open) hold(MR, 700);                 /* closed again for the next trial (one more fire, counted out) */
      if (g_menu_open) { bad++; fprintf(stderr, "race trial %d: the menu did not close\n", trial); }
    }
    CHECK(bad == 0);
  }
}

/* the menu open: taps, a held button, the shortcut's buttons let go, the writes into the game */
static void test_pf_menu(void) {
  /* writes in play: with 1 none at all; with 2 only pad_or, only when it holds something, at most once a game read */
  pf_start(NULL); unsigned w0 = g_pad_writes, c0 = g_copyins;
  ms(2000); CHECK(g_pad_writes == w0 && g_copyins == c0);   /* nobody presses: nothing written */
  G.real = BT_CROSS; ms(1000); G.real = BT_SQUARE | BT_L1; ms(1000); G.real = 0; ms(300);
  if (PF2) CHECK(g_pad_writes - w0 >= 50 && g_pad_writes - w0 <= 62 && g_copyins - c0 == g_pad_writes - w0);
  else CHECK(g_pad_writes == w0 && g_copyins == c0);
  /* opened with L1+R1+Right, the second pad half a frame later (2) or none (1); L1 and R1 let go first, Right 200 ms
   * later: frame generation stays as it was, the cursor on its row */
  pf_start(NULL); G.second = PF2 ? 3 : 0; int fg1 = g_set.fg;
  G.real = MR; ms(600); G.real = BT_RIGHT; ms(200); G.real = 0; ms(300);
  CHECK(g_menu_open && g_set.fg == fg1 && g_sel == IT_FG && g_opens == 1 && g_fgs == 0);
  /* a held Down: one step before the repeat (350 ms), with the second pad right after the real one too (2) */
  for (int sec = 0; sec <= (PF2 ? 1 : 0); sec++) {
    pf_start(NULL); hold(MR, 600); CHECK(g_menu_open); G.second = sec;
    g_steps = 0; G.real = BT_DOWN; ms(300); G.real = 0; ms(200); CHECK(g_steps == 1);
  }
  /* quick taps (FSR_LPZ13's, run 103): Down for 30 ms every 50 ms, each seen by one read of the game: one step each */
  pf_start(NULL); hold(MR, 600); CHECK(g_menu_open); G.period = 1 << 30; g_steps = 0;
  for (int k = 0; k < 4; k++) { hook(BT_DOWN); ms(33); hook(0); ms(17); }
  ms(100); CHECK(g_steps == 4);
  /* a tap and the clear's race on it (2): still one step */
  if (PF2) {
    /* (the game goes on reading its pad every 33 ms, nothing pressed) */
    g_steps = 0; ms(10 - g_t % 10 + 2); hook(BT_DOWN); g_race = 1; g_race_st = 0; ms(10); hook(0); ms(33); hook(0); ms(33); hook(0); ms(33);
    CHECK(g_steps == 1 && !g_race);
    /* the clear refused (the game stopping): the read after it takes only the newest state; one step, none lost */
    g_steps = 0; ms(10 - g_t % 10 + 2); hook(BT_DOWN); g_in_fail = 1; ms(10); g_in_fail = 0; hook(0); ms(33); hook(0); ms(33);
    CHECK(g_steps == 1);
    g_steps = 0; ms(10 - g_t % 10 + 2); hook(BT_UP); ms(10); hook(0); ms(33); hook(0); ms(33); CHECK(g_steps == 1);
    /* the read after a refused clear takes the newest state alone: a shortcut let go before it is not seen again there
     * (pad_or still holds it; taken again, it would stretch a hold of 390 ms over 400) */
    pf_start(NULL); G.period = 1 << 30; uint32_t b = 0;
    hook(MR); g_in_fail = 1; lpz_pad_read(1, &b); g_in_fail = 0; CHECK(b == MR && g_game_state.pad_or == MR);
    hook(0); lpz_pad_read(1, &b); CHECK(b == 0 && g_game_state.pad_or == 0);
    hook(BT_DOWN); hook(0); lpz_pad_read(1, &b); CHECK(b == BT_DOWN && g_game_state.pad_or == 0);   /* trusted again */
    menu_tick(1, 0, g_t, NULL); CHECK(!g_menu_open);
  }
  /* L3+R3 held with the menu open: no navigation, Right closes it with L3+R3 and changes nothing */
  pf_start(NULL); hold(MR, 600); CHECK(g_menu_open && g_sel == IT_FG); int fg2 = g_set.fg;
  G.real = M3; ms(600); G.real = 0; ms(300); CHECK(!g_menu_open && g_set.fg == fg2 && g_fgs == 0);
}

/* the diagnostic line */
static void test_pf_diag(void) {
  pf_start(NULL); G.diag = 1; unsigned w0 = g_pad_writes, c0 = g_copyins;
  ms(25000);                                               /* nobody presses: one line, 20 s after the hook */
  CHECK(count_lines("pad (") == 1 && count_lines("pad (20 s after the hook)") == 1);
  const char *l = line_with("20 s after the hook");
  CHECK(l && strstr(l, " (ours);") && strstr(l, "(1.00 a flip)") && strstr(l, "the last rc 0,") && num_before(l, " held L1+R1+Right (") == 0 &&
        num_after(l, "the hook hid a shortcut in ") == 0 && num_after(l, "buttons seen ") == 0);
  ms(60000); CHECK(count_lines("pad (every 60 s)") == 1);
  /* L1+R1 together (a 300 ms hold, no fire): a line at the main loop's next second, once, with what it saw so far */
  ms(1000 - (uint32_t)(g_t % 1000) + 600); hold(MR, 300); ms(1000); CHECK(count_lines("(first L1+R1 together)") == 1);
  l = line_with("(first L1+R1 together)");
  CHECK(l && num_before(l, " held L1+R1+Right (") >= 25 && num_after(l, "(longest ") >= 250 && num_after(l, "the hook hid a shortcut in ") >= 8 &&
        num_before(l, " only in the hook's") == 0 && num_after(l, "L1+R1 together ") >= 25);
  hold(MR, 300); ms(3000); CHECK(count_lines("first") == 1);
  /* the second pad right after the real one, a whole window long: two reads a flip; the hook sees the shortcut and hides
   * it, the loop's word does not hold it (1: nothing opens; 2: the menu opens, and the states since the read before had it) */
  int n60 = count_lines("every 60 s"); while (count_lines("every 60 s") == n60) ms(1000);
  G.second = 1; ms(10000); hold(MR, 1500); hold(M3, 600); hold(MR, 1500); n60 = count_lines("every 60 s"); while (count_lines("every 60 s") == n60) ms(1000);
  l = line_with("every 60 s");
  CHECK(l && strstr(l, "(2.00 a flip)") && num_before(l, " held L1+R1+Right (") == 0 && num_before(l, " only in the hook's") >= (PF2 ? 1 : 50));
  if (PF2) CHECK(num_after(l, "only in the states since the read before ") >= 20 && g_opens == 3);   /* fresh reads only, 12 a hold */
  else CHECK(num_after(l, "the hook hid a shortcut in ") >= 50 && g_opens == 0 && !strstr(l, "states since"));
  /* L3+R3+Right for 300 ms in another session: "first L3+R3 together", counted as upstream's second shortcut */
  pf_start(NULL); G.diag = 1; ms(25000); ms(1000 - (uint32_t)(g_t % 1000) + 600); hold(M3, 300); ms(1000);
  l = line_with("(first L3+R3 together)");
  CHECK(count_lines("first") == 1 && l && num_before(l, " held L3+R3+Right,") >= 25 && num_after(l, "L3+R3 together ") >= 25 &&
        num_after(l, "L1+R1 together ") == 0 && num_before(l, " held L1+R1+Right (") == 0 && !g_menu_open);
  if (PF2) {
    /* the shortcut only in pad_or (pad_buttons let go before the read), then the game reads nothing for 80 ms: one read
     * with it only in the states since the read before, not the stale reads after it */
    pf_start(NULL); G.diag = 1; ms(25000); ms(1000 - (uint32_t)(g_t % 1000) + 600); G.period = 1 << 30;
    ms(10 - g_t % 10 + 2); hook(MR); hook(0); ms(80); hook(0); ms(1000);
    l = line_with("(first L1+R1 together)");
    CHECK(l && num_after(l, "only in the states since the read before ") == 1 && num_before(l, " held L1+R1+Right (") == 0 && !g_menu_open);
  }
  /* the slot taken by another routine, and the hook no longer called */
  pf_start(NULL); G.diag = 1; g_slot = 0x936c000; G.period = 1 << 30; ms(25000);
  l = line_with("20 s after the hook");
  CHECK(l && strstr(l, "0x936c000 (another routine: something took the pad after LPZ)") && strstr(l, "read the pad 0 times in"));
  g_slot = PAD_ORIG; ms(61000); l = line_with("every 60 s");
  CHECK(l && strstr(l, "(the system's function: our hook is gone)"));
  /* the reads fail; the system holds the controller (its top bit) */
  pf_start(NULL); G.diag = 1; G.period = 1 << 30; g_game_state.pad_rc = 0x80920001u; ms(25000);
  l = line_with("20 s after the hook"); CHECK(l && strstr(l, "the last rc 0x80920001,") && strstr(l, "read the pad 0 times"));
  pf_start(NULL); G.diag = 1; G.real = 0x80000000u; ms(25000);
  l = line_with("20 s after the hook"); CHECK(l && num_after(l, "the system's top bit ") >= 1000 && strstr(l, "; buttons seen 0x80000000\n") == NULL && strstr(l, "; buttons seen 0x80000000"));
  if (!PF2) CHECK(g_pad_writes == w0 && g_copyins == c0);   /* with 1 nothing at all is written into the game with the menu closed */
  /* the menu open: its reads are not counted (the hook hides every state then) */
  pf_start(NULL); G.diag = 1; hold(MR, 600); CHECK(g_menu_open); ms(30000);
  l = line_with("20 s after the hook"); CHECK(l && num_after(l, "of the loop's ") < 100);
}
#endif

/* ---- random button sequences on an open menu */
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
#ifdef FSR_LEAN
      if (g_page) CHECK(strstr(row(4), "GPU load") && strstr(row(4), LEAN_PICK_NAME[g_lean_pick]));
#endif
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
                                  {
#ifdef FSR_RES_TOGGLE                                  /* the render resolution row too */
                                   [AV_RES] = 1,
#endif
#ifdef FSR_LEAN                                        /* and the GPU load row */
                                   [AV_LEAN] = 1,
#endif
                                   [AV_GFX] = 1, [AV_FILA] = 1, [AV_CMENU] = 1, [AV_CFG] = 1, [AV_BACK] = 1}};
  for (int pg = 0; pg < 2; pg++) for (int i = 0; i < (pg ? NADV : NMAIN); i++) CHECK(reached[pg][i] == WANT[pg][i]);
  char *c = cfg_read();
#ifdef FSR_RES_TOGGLE                                  /* the file has what the menu left */
  char want_res[16]; snprintf(want_res, sizeof want_res, "res_pct=%d", RES_VAL[g_set.res]);
  CHECK(c && has_line(c, "modo=fsrteste") && has_line(c, "preset=4") && has_line(c, want_res) && has_line(c, "lista_ib=0"));
#ifdef FSR_LEAN
  char want_lean[32]; snprintf(want_lean, sizeof want_lean, "fsr_lean=%s", LEAN_PICK_CFG[g_lean_pick]);
  CHECK(has_line(c, want_lean));
#endif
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
  test_fps();
#ifdef FSR_RES_TOGGLE
  test_toggle();
#endif
#ifdef FSR_LPZ13
#if !defined(FSR_PADFIX) || FSR_PADFIX < 2
  test_taps();
#endif
#ifdef FSR_PADFIX
  test_pf_combos(); test_pf_hold(); test_pf_menu(); test_pf_diag();
#endif
#ifdef FSR_RES_TOGGLE
  test_vi_row();
#endif
#endif
#ifdef FSR_LEAN
  test_lean();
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
#if defined(LPZ_FSR) && defined(FSR_RES_TOGGLE) && defined(FSR_LPZ13) && defined(FSR_PADFIX) && defined(FSR_LEAN)
         "menu (FSR build, FSR_RES_PCT=toggle, FSR_LPZ13=1, FSR_PADFIX=2, FSR_LEAN=1)",
#elif defined(LPZ_FSR) && defined(FSR_RES_TOGGLE) && defined(FSR_LPZ13) && defined(FSR_PADFIX) && FSR_PADFIX == 1
         "menu (FSR build, FSR_RES_PCT=toggle, FSR_LPZ13=1, FSR_PADFIX=1)",
#elif defined(LPZ_FSR) && defined(FSR_RES_TOGGLE) && defined(FSR_LPZ13) && defined(FSR_PADFIX)
         "menu (FSR build, FSR_RES_PCT=toggle, FSR_LPZ13=1, FSR_PADFIX=2)",
#elif defined(LPZ_FSR) && defined(FSR_RES_TOGGLE) && defined(FSR_LPZ13)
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

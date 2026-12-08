/* Menoli - the frame gen's settings menu (logic in the injector; drawing in menu.comp).
 * The injector reads the controller (hook on the game's scePadReadState), handles the 3-button combinations,
 * builds the menu's text in mh_state.ui and writes the choices to /data/lpz/config.txt.
 * Included in main.c (uses kernel_proc_copyin/out, MH_STATE_ADDR and struct mh_state). */
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

/* scePadReadState's buttons */
#define BT_UP 0x10u
#define BT_RIGHT 0x20u
#define BT_DOWN 0x40u
#define BT_LEFT 0x80u
#define BT_L1 0x400u
#define BT_R1 0x800u
#define BT_TRI 0x1000u
#define BT_CIRCLE 0x2000u
#define BT_CROSS 0x4000u
#define BT_SQUARE 0x8000u
#define BT_OPTIONS 0x8u
#define BT_TOUCH 0x100000u
#if defined(LPZ_FSR) && defined(FSR_PADFIX)   /* FSR_PADFIX (padfix.h): the sticks' buttons, for upstream's second shortcut */
#define BT_L3 0x2u
#define BT_R3 0x4u
#endif

struct combo { uint32_t mask; const char *name; };
static const struct combo COMBOS[] = {
  {BT_L1 | BT_R1 | BT_RIGHT, "L1+R1+Right"},
  {BT_L1 | BT_R1 | BT_LEFT, "L1+R1+Left"},
  {BT_L1 | BT_R1 | BT_UP, "L1+R1+Up"},
  {BT_L1 | BT_R1 | BT_DOWN, "L1+R1+Down"},
  {BT_L1 | BT_R1 | BT_SQUARE, "L1+R1+Square"},
  {BT_L1 | BT_R1 | BT_TOUCH, "L1+R1+Touchpad"},
  {BT_L1 | BT_R1 | BT_OPTIONS, "L1+R1+Options"},
#if defined(LPZ_FSR) && defined(FSR_PADFIX)   /* LPZ-Framegen 4087d8a (v1.2.1): without L1+R1, and behind the old ones, so a
                                                * v1.1.0 config's atalho_menu and atalho_fg (0 to 6) name the same combos */
  {BT_L3 | BT_R3 | BT_RIGHT, "L3+R3+Right"},
  {BT_L3 | BT_R3 | BT_LEFT, "L3+R3+Left"},
#endif
};
#define NCOMBOS ((int)(sizeof COMBOS / sizeof COMBOS[0]))

static const char *SHARP_NAME[] = {"Off", "1 (soft)", "2", "3", "4 (default)", "5", "6 (strong)"};
static const float SHARP_VAL[] = {-1.0f, 2.0f, 1.5f, 1.1f, 0.7f, 0.45f, 0.2f};   /* RCAS: scale = 2^-value */
#define NSHARP 7
static const int RES_VAL[] = {50, 55, 60, 65, 67};
#define NRES 5

struct settings {
  int fg, modo, res, sharp, fila, fps, c_menu, c_fg, fluxo, preset, gfx;   /* res, sharp, c_menu, c_fg, fluxo: indices; gfx: 0 Performance, 1 Native */
};
static struct settings g_set = {1, 7, 2, 4, 3, 0, 0, 1, 0, 1, 0};   /* default: Balanced (MihawkGen + Guard, queue 3), no FPS on the display */   /* fila = fila_max: 2 less latency, 3 balanced, 0 no limit */
static const int FLUXO_PCT[] = {50, 65, 75};
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
/* FSR_PADFIX: upstream's second shortcuts (LPZ-Framegen 4087d8a, v1.2.1). While the menu's shortcut is one of the L1+R1
 * family, L3+R3+Right opens the menu as well (upstream's cm2); here, while the on/off shortcut is one of that family,
 * L3+R3+Left also turns frame generation on or off (upstream offers it only as a shortcut to choose). Upstream's family
 * rule: both shortcuts are of one family, so with L3+R3 chosen for the menu neither uses L1+R1, and the four never
 * collide. Not hidden from the game: the pad hook (blob.c, unchanged) has two masks, mask_c1 and mask_c2, and they stay
 * the chosen two, as upstream's 624b7f0 has them; the game sees L3+R3+Right or Left until the menu opens. */
#define PF_NL1 7                                       /* COMBOS[0..6]: the L1+R1 family, v1.1.0's */
static int pf_l3(int i) { return (COMBOS[i].mask & BT_L3) != 0; }
static uint32_t pf_menu2(int i) { return pf_l3(i) ? 0 : BT_L3 | BT_R3 | BT_RIGHT; }
static uint32_t pf_fg2(int i) { return pf_l3(i) ? 0 : BT_L3 | BT_R3 | BT_LEFT; }
static int pf_ok(int m, int g) { return m != g && pf_l3(m) == pf_l3(g); }
static void pf_fix_fg(void) {   /* settings_load: v1.1.0's rule for v1.1.0's values (both of 0 to 6), the family rule for the rest */
  if (pf_ok(g_set.c_menu, g_set.c_fg)) return;
  g_set.c_fg = pf_l3(g_set.c_menu) ? (COMBOS[g_set.c_menu].mask & BT_RIGHT ? PF_NL1 + 1 : PF_NL1) : (g_set.c_menu + 1) % PF_NL1;
}
#endif
#ifdef LPZ_FSR      /* FSR build: mode 8 is the FSR sequence ("modo=fsrteste" in the config); in the menu it is the preset
                     * "FSR 3" and the last entry of the modes, so a player who tries another mode finds the way back */
#define MODO_IS_FSR(m) ((m) == 8)
#define MODO_FSR_CFG , "fsrteste"
#define MODO_FSR_NAME , "FSR 3"
#define MODO_FSR_CICLO , 8
#define PRESET_FSR 4
#else
#define MODO_IS_FSR(m) 0
#define MODO_FSR_CFG
#define MODO_FSR_NAME
#define MODO_FSR_CICLO
#endif
static const char *const MODO_CFG[] = {"mihawk", "lossless", "qualidade", "vetores", "captura", "hibrido", "guard", "mihawkguard" MODO_FSR_CFG};
static const char *const MODO_NAME[] = {"MihawkGen (no Guard)", "Lossless", "Lossless Quality", "Game vectors", "Capture (test)", "Lossless + vectors", "Lossless + Guard", "MihawkGen + Guard" MODO_FSR_NAME};
/* order in the menu (Quality and Capture only through the config) */
static const int MODO_CICLO[] = {6, 7, 1, 0 MODO_FSR_CICLO};
#define NCICLO ((int)(sizeof MODO_CICLO / sizeof MODO_CICLO[0]))
#define NMODO 4   /* the 5th (capture) only through the config */
#define NFLUXO 3
/* PRESETS: what most people need to choose. Changing something in the advanced ones turns it into "Custom". */
struct preset { const char *name, *d1, *d2; int modo, fila, lsfg; };
static const struct preset PRESETS[] = {
  {"Best image",      "Lossless + Guard, very smooth.",         "Requires Lossless Scaling.",              6, 3, 1},
  {"Balanced",        "MihawkGen + Guard, very smooth.",        "Recommended for most players.",     7, 3, 0},
  {"Responsive",      "MihawkGen + Guard, lower input lag.",    "For players sensitive to input delay.",   7, 2, 0},
  {"Custom",          "Set in Advanced settings.",              "",                                         -1, -1, 0},
#ifdef LPZ_FSR      /* behind "Custom", so the config's preset numbers stay LPZ's */
  {"FSR 3",           "AMD FSR 3 frame interpolation,",         "on the game's motion vectors and depth.",  8, 3, 0},
#endif
};
#define NPRESET ((int)(sizeof PRESETS / sizeof PRESETS[0]))
#define PRESET_CUSTOM 3
#ifdef NO_LSFG
static int g_has_lsfg = 0;   /* distribution version: only MihawkGen */
#else
static int g_has_lsfg = 1;   /* Lossless available (shaders of the player's Lossless.dll) */
#endif
static void preset_apply(int i) { if (PRESETS[i].modo >= 0) { g_set.modo = PRESETS[i].modo; g_set.fila = PRESETS[i].fila; } g_set.preset = i; }
static int preset_guess(void) {   /* old config, without preset: finds the one that matches */
#ifdef LPZ_FSR
  if (MODO_IS_FSR(g_set.modo) && g_set.fila == PRESETS[PRESET_FSR].fila) return PRESET_FSR;
#endif
  for (int i = 0; i < PRESET_CUSTOM; i++) if (PRESETS[i].modo == g_set.modo && PRESETS[i].fila == g_set.fila) return i;
  return PRESET_CUSTOM;
}
static int g_res_boot = 2, g_gfx_boot;                             /* resolution the game started with */
#if defined(LPZ_FSR) && defined(FSR_LPZ13) && defined(FSR_RES_TOGGLE)
static int g_res_vi;   /* FSR_LPZ13=1: the game renders at 50% by VI-Patch's 1080p option, not by boot3 (tools/fsr/resinject.h) */
#endif
static int g_vg_stage = 2;   /* game vectors: 1 = only measure/project/fill (generated = copy of the current), 2 = complete */
static int g_vg_hold = 0;    /* game vectors: frame gen held back until the definitive textures are found */
static int g_ib = 0;  /* off: on the PS5 the INDIRECT_BUFFER coming from the game's list hung the start-up */                                   /* list by INDIRECT_BUFFER (lista_ib=0 switches it off) */
static int g_hdr_fg = 1;   /* "hdr=0": no frame generation when the game runs in HDR (boot3 reads it; kept here so a save does not drop it) */
static int g_modo_saved = 0, g_fluxo_saved = 0;        /* saved mode/flow: only after 10 s of running without trouble */

#define CFG_PATH "/data/lpz/config.txt"

static int cfg_int(const char *l, const char *key, int *out) {
  size_t n = strlen(key);
  if (strncmp(l, key, n) || l[n] != '=') return 0;
  *out = atoi(l + n + 1); return 1;
}
#ifdef LPZ_FSR
/* Values passed in overlay_fsr.comp's existing on word. */
enum { FPS_OFF, FPS_COMPACT, FPS_FULL, FPS_MODE_COUNT };
static int g_fps_style = FPS_COMPACT;
static const char *const FPS_MODE_NAME[] = {"Off", "Compact", "Full"};
static int fsr_fps_mode(void) { return g_set.fps ? g_fps_style : FPS_OFF; }

/* The FSR build runs one generator at one render size: FSR 3 (modo=fsrteste, the preset "FSR 3") on the game at 60%
 * (2304x1296: every FSR pass list and kernel is built for that size, and the copy of the game's vectors refuses any
 * other). The game crashed at load with res_pct=67 set in the menu (2026-12-03). So settings_load pins the mode, the
 * preset, the resolution and lista_ib=0 (the copy refuses lista_ib=1, upinject.h) whatever the file says, the menu
 * offers nothing else, and boot3 uses 60% on its own (read_res_pct). A value of the file it corrects is logged once
 * (fsr_cfg_report) and the file is written again with the supported one. The other keys work with FSR as with
 * upstream's modes (frame_gen, fps_na_tela, graficos_nativos, fila_max, the shortcuts, hdr) or are not read by it
 * (fluxo: Lossless; nitidez: RCAS runs in MihawkGen's list only; vg_etapa: the game-vector modes): kept as they are. */
/* tools/fsr/build-test.sh's FSR_RES_PCT=50 gives -DFSR_RES_PCT=50: the same at 50% (1920x1080), with the sequence built for
 * that size and boot3 rendering it. Nothing else gives the define. */
/* tools/fsr/build-test.sh's FSR_RES_PCT=toggle gives -DFSR_RES_TOGGLE: both sequences in one payload, and the render
 * resolution chosen in the menu, 60% or 50% (any other value in the file: 60). It applies at the game's next start:
 * boot3 patches it in before the game renders a frame, and the injector runs the sequence for what boot3 patched in
 * (tools/fsr/resinject.h); the file's value can differ from that while the game runs. */
#ifndef FSR_RES_PCT
#define FSR_RES_PCT 60
#endif
#define FSR_RES_STR2(x) #x
#define FSR_RES_STR(x) FSR_RES_STR2(x)
static struct { char modo[24]; int preset, res, ib, has_modo, has_preset, has_res, has_ib; } g_fsr_cfg;   /* as the file has them */
#ifdef FSR_LEAN
#define FSR_CFG_NMAX 5
#else
#define FSR_CFG_NMAX 4
#endif
static char g_fsr_cfg_note[FSR_CFG_NMAX][112]; static int g_fsr_cfg_notes;
#ifdef FSR_LEAN
/* FSR_LEAN=1: the advanced page's "GPU load" row and the config key fsr_lean (auto, slim or full; nothing or another value:
 * auto). 0 auto (tools/fsr/leaninject.h's policy: the slim list only while the game runs late), 1 slim (always the lean
 * list), 2 full (always the full list): the order of leanpolicy.h's enum fsr_lean_request. The menu sets g_lean_menu_owed
 * and the injector's loop applies the choice within a second (fsr_lean_triggers); a trigger file sets g_lean_pick as well,
 * so the row shows what runs, and the file gets it at the next save. g_lean_live_shown: the list auto runs now (0 full,
 * 1 slim, -1 not confirmed), written by leaninject.h. */
static int g_lean_pick, g_lean_menu_owed, g_lean_live_shown = -1;
static const char *const LEAN_PICK_CFG[] = {"auto", "slim", "full"};
static const char *const LEAN_PICK_NAME[] = {"Auto", "Slim", "Full"};
static const char *const LEAN_PICK_MSG[] = {"  Slim only while the game runs late", "  Always slim: faster, fewer light fixes",
                                            "  Always full: every pass, slower"};
static struct { char raw[16]; int pick, has; } g_lean_cfg;   /* as the file has it; pick -1: not a known value */
#endif
static void fsr_cfg_seen(const char *l) {
  int v;
  if (!strncmp(l, "modo=", 5)) {
    size_t n = strcspn(l + 5, "\r\n"); if (n >= sizeof g_fsr_cfg.modo) n = sizeof g_fsr_cfg.modo - 1;
    memcpy(g_fsr_cfg.modo, l + 5, n); g_fsr_cfg.modo[n] = 0; g_fsr_cfg.has_modo = 1;
  }
  if (cfg_int(l, "preset", &v)) { g_fsr_cfg.preset = v; g_fsr_cfg.has_preset = 1; }
  if (cfg_int(l, "res_pct", &v)) { g_fsr_cfg.res = v; g_fsr_cfg.has_res = 1; }
  if (cfg_int(l, "lista_ib", &v)) { g_fsr_cfg.ib = v; g_fsr_cfg.has_ib = 1; }
#ifdef FSR_LEAN
  if (!strncmp(l, "fsr_lean=", 9)) {
    size_t n = strcspn(l + 9, "\r\n");
    g_lean_cfg.has = 1; g_lean_cfg.pick = -1;
    for (int i = 0; i < 3; i++) if (n == strlen(LEAN_PICK_CFG[i]) && !strncmp(l + 9, LEAN_PICK_CFG[i], n)) g_lean_cfg.pick = i;
    if (n >= sizeof g_lean_cfg.raw) n = sizeof g_lean_cfg.raw - 1;
    memcpy(g_lean_cfg.raw, l + 9, n); g_lean_cfg.raw[n] = 0;
  }
#endif
}
#define FSR_CFG_NOTE(...) do { if (g_fsr_cfg_notes < FSR_CFG_NMAX) snprintf(g_fsr_cfg_note[g_fsr_cfg_notes++], sizeof g_fsr_cfg_note[0], __VA_ARGS__); } while (0)
static void fsr_cfg_pin(void) {   /* the end of settings_load: what the file asked for has been parsed */
  if (g_fsr_cfg.has_modo && strncmp(g_fsr_cfg.modo, "fsrteste", 8))
    FSR_CFG_NOTE("config: modo %s is not supported by the FSR build, using fsrteste", g_fsr_cfg.modo);
  if (g_fsr_cfg.has_preset && g_fsr_cfg.preset != PRESET_FSR)
    FSR_CFG_NOTE("config: preset %d is not supported by the FSR build, using %d (FSR 3)", g_fsr_cfg.preset, PRESET_FSR);
#ifdef FSR_RES_TOGGLE
  int res = g_fsr_cfg.has_res && (g_fsr_cfg.res == 50 || g_fsr_cfg.res == 60) ? g_fsr_cfg.res : 60;
  if (g_fsr_cfg.has_res && g_fsr_cfg.res != res)
    FSR_CFG_NOTE("config: res_pct %d is not supported by the FSR build, using %d", g_fsr_cfg.res, res);
#else
  if (g_fsr_cfg.has_res && g_fsr_cfg.res != FSR_RES_PCT)
    FSR_CFG_NOTE("config: res_pct %d is not supported by the FSR build, using %d", g_fsr_cfg.res, FSR_RES_PCT);
#endif
  if (g_fsr_cfg.has_ib && g_fsr_cfg.ib != 0)
    FSR_CFG_NOTE("config: lista_ib %d is not supported by the FSR build, using 0", g_fsr_cfg.ib);
#ifdef FSR_LEAN
  g_lean_pick = g_lean_cfg.has && g_lean_cfg.pick >= 0 ? g_lean_cfg.pick : 0;
  if (g_lean_cfg.has && g_lean_cfg.pick < 0) FSR_CFG_NOTE("config: fsr_lean %s is not known, using auto", g_lean_cfg.raw);
#endif
  int fila = g_set.fila;                               /* the queue (fila_max) stays the file's: it is not the generator's */
  preset_apply(PRESET_FSR); g_set.fila = fila; g_ib = 0;
#ifdef FSR_RES_TOGGLE
  for (int i = 0; i < NRES; i++) if (RES_VAL[i] == res) g_set.res = i;
#else
  for (int i = 0; i < NRES; i++) if (RES_VAL[i] == FSR_RES_PCT) g_set.res = i;
#endif
  (void)SHARP_NAME;                                    /* the sharpness is not shown: RCAS runs in MihawkGen's list only */
}
#endif
static void settings_load(void) {
  FILE *c = fopen(CFG_PATH, "r"); int have_preset = 0;
#ifdef LPZ_FSR
  g_fps_style = FPS_COMPACT;
#endif
  if (c) {
    char l[128]; int v;
    while (fgets(l, sizeof l, c)) {
      if (cfg_int(l, "frame_gen", &v)) g_set.fg = v != 0;
      if (!strncmp(l, "modo=", 5)) g_set.modo = !strncmp(l + 5, "mihawkguard", 11) ? 7 : !strncmp(l + 5, "guard", 5) ? 6 : !strncmp(l + 5, "hibrido", 7) ? 5 : !strncmp(l + 5, "captura", 7) ? 4 : !strncmp(l + 5, "vetores", 7) ? 3 : !strncmp(l + 5, "qualidade", 9) ? 2 : !strncmp(l + 5, "lossless", 8) ? 1 : 0;
#ifdef LPZ_FSR
      if (!strncmp(l, "modo=fsrteste", 13)) g_set.modo = 8;
#endif
      if (cfg_int(l, "fluxo", &v) && v >= 0 && v < NFLUXO) g_set.fluxo = v;
      if (cfg_int(l, "res_pct", &v)) { int best = 0; for (int i = 0; i < NRES; i++) if (abs(RES_VAL[i] - v) < abs(RES_VAL[best] - v)) best = i; g_set.res = best; }
      if (cfg_int(l, "lista_ib", &v)) g_ib = v != 0;
      if (cfg_int(l, "hdr", &v)) g_hdr_fg = v != 0;
      if (cfg_int(l, "graficos_nativos", &v)) g_set.gfx = v != 0;
      if (cfg_int(l, "vg_etapa", &v)) g_vg_stage = v;
      if (cfg_int(l, "nitidez", &v) && v >= 0 && v < NSHARP) g_set.sharp = v;
      if (cfg_int(l, "fila_max", &v)) g_set.fila = v >= 3 ? 3 : v > 0 ? 2 : 0;
      if (cfg_int(l, "fps_na_tela", &v)) g_set.fps = v != 0;
      if (cfg_int(l, "atalho_menu", &v) && v >= 0 && v < NCOMBOS) g_set.c_menu = v;
      if (cfg_int(l, "atalho_fg", &v) && v >= 0 && v < NCOMBOS) g_set.c_fg = v;
      if (cfg_int(l, "preset", &v) && v >= 0 && v < NPRESET) { g_set.preset = v; have_preset = 1; }
#ifdef LPZ_FSR
      if (!strncmp(l, "fps_style=", 10)) {
        const char *value = l + 10;
        g_fps_style = strcspn(value, "\r\n") == 4 && !strncmp(value, "full", 4) ? FPS_FULL : FPS_COMPACT;
      }
      fsr_cfg_seen(l);
#endif
    }
    fclose(c);
  }
#ifdef LPZ_FSR      /* FSR 3 at 60%, whatever the file says (above); have_preset only matters to upstream's guess */
  (void)have_preset;
  fsr_cfg_pin();
#else
  if (!g_has_lsfg && g_set.modo != 0 && g_set.modo != 7 && !MODO_IS_FSR(g_set.modo)) { g_set.modo = 7; if (PRESETS[g_set.preset].lsfg) g_set.preset = 1; }   /* without Lossless: MihawkGen + Guard */
  if (!g_has_lsfg && PRESETS[g_set.preset].lsfg) g_set.preset = 1;
  if (!have_preset) g_set.preset = preset_guess();
  if (g_set.preset != PRESET_CUSTOM) preset_apply(g_set.preset);
#endif
  g_res_boot = g_set.res; g_gfx_boot = g_set.gfx; g_modo_saved = g_set.modo; g_fluxo_saved = g_set.fluxo;
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
  pf_fix_fg();
#else
  if (g_set.c_fg == g_set.c_menu) g_set.c_fg = (g_set.c_menu + 1) % NCOMBOS;
#endif
}
static void settings_save(void) {
  FILE *c = fopen(CFG_PATH, "w");
  if (c) {
    fprintf(c, "frame_gen=%d\npreset=%d\nmodo=%s\nres_pct=%d\ngraficos_nativos=%d\nnitidez=%d\nfila_max=%d\nfps_na_tela=%d\natalho_menu=%d\natalho_fg=%d\nfluxo=%d\nlista_ib=%d\nvg_etapa=%d\nhdr=%d\n",
            g_set.fg, g_set.preset, MODO_CFG[g_modo_saved], RES_VAL[g_set.res], g_set.gfx, g_set.sharp, g_set.fila, g_set.fps, g_set.c_menu, g_set.c_fg, g_fluxo_saved, g_ib, g_vg_stage, g_hdr_fg);
#ifdef LPZ_FSR
    fprintf(c, "fps_style=%s\n", g_fps_style == FPS_FULL ? "full" : "compact");
#endif
#if defined(LPZ_FSR) && defined(FSR_LEAN)
    fprintf(c, "fsr_lean=%s\n", LEAN_PICK_CFG[g_lean_pick]);
#endif
    fclose(c);
  }
}
#ifdef LPZ_FSR
static void fsr_cfg_report(FILE *f) {   /* right after settings_load: each correction once, and the file with the values used */
  for (int i = 0; i < g_fsr_cfg_notes; i++) fprintf(f, "%s\n", g_fsr_cfg_note[i]);
  if (g_fsr_cfg_notes) { settings_save(); fprintf(f, "config: written again with the values the FSR build uses\n"); }
  g_fsr_cfg_notes = 0;
}
#endif

/* ---- menu text (UTF-8 in the code, Latin-1 on the display) */
static uint8_t g_ui[MH_UI_BYTES];
static void ui_line(int row, int style, const char *utf8) {
  uint8_t *t = g_ui + 64 + row * MH_UI_COLS; int c = 0;
  memset(t, ' ', MH_UI_COLS);
  for (const uint8_t *s = (const uint8_t *)utf8; *s && c < MH_UI_COLS; s++) {
    uint32_t ch = *s;
    if ((ch & 0xe0) == 0xc0 && s[1]) { ch = ((ch & 0x1f) << 6) | (s[1] & 0x3f); s++; }
    else if (ch >= 0x80) continue;
    t[c++] = ch < 256 ? (uint8_t)ch : '?';
  }
  g_ui[64 + MH_UI_ROWS * MH_UI_COLS + row] = (uint8_t)style;
}
/* item: label on the left, value on the right; the selected one gets arrows < value > */
static void ui_item(int row, int sel, const char *label, const char *value) {
  char l[128]; int n = snprintf(l, sizeof l, "   %s", label);
  int vis = 0; for (const char *p = l; *p; p++) if ((*p & 0xc0) != 0x80) vis++;
  int vv = 0; for (const char *p = value; *p; p++) if ((*p & 0xc0) != 0x80) vv++;
  int col = MH_UI_COLS - 3 - vv - (sel ? 4 : 2);
  while (vis < col && n < (int)sizeof l - 1) { l[n++] = ' '; vis++; }
  snprintf(l + n, sizeof l - n, sel ? "< %s >" : "  %s", value);
  ui_line(row, sel ? 2 : 0, l);
}
static void ui_action(int row, int sel, const char *label) {
  char l[96]; snprintf(l, sizeof l, "   %s", label); ui_line(row, sel ? 2 : 0, l);
}

#ifdef LPZ_FSR
static int g_hdr;   /* main.c's: the display buffers are HDR (2:10:10:10, PQ). The FSR build's menu kernel (menu_glass.comp)
                     * reads it in UI word 2 (reserved in menu.comp) and maps its white to 203 cd/m2 there */
#endif
/* two pages: 0 = main (presets), 1 = advanced */
enum { IT_FG, IT_PRESET, IT_FPS, IT_ADV, IT_CLOSE, NMAIN };
enum { AV_MODO, AV_FLUXO, AV_RES,
#if defined(LPZ_FSR) && defined(FSR_LEAN)
       AV_LEAN,   /* FSR_LEAN=1: GPU load, Auto / Slim / Full */
#endif
       AV_GFX, AV_SHARP, AV_FILA, AV_CMENU, AV_CFG, AV_BACK, NADV };
static int g_menu_open, g_sel, g_page;
static char g_msg[64];

static void ui_build(void) {
  memset(g_ui, 0, sizeof g_ui);
  *(uint32_t *)g_ui = g_menu_open ? 1u : 0u;
#ifdef LPZ_FSR
  ((uint32_t *)g_ui)[2] = g_hdr ? 1u : 0u;
#endif
  char v[64];
  ui_line(0, 5, g_page ? "  " MENU_TITLE "  >  Advanced" : "  " MENU_TITLE);
  ui_line(1, 3, "  GTA VI  ·  frame generation to 60 FPS");
  if (!g_page) {
    const struct preset *pr = &PRESETS[g_set.preset];
    ui_item(3, g_sel == IT_FG, "Frame generation", g_set.fg ? "On" : "Off");
#ifdef LPZ_FSR      /* one generator: shown, not chosen (fsr_row_live) */
    ui_item(5, 0, "Generator", pr->name);
#else
    ui_item(5, g_sel == IT_PRESET, "Preset", pr->name);
#endif
    char d[64];
    snprintf(d, sizeof d, "     %s", pr->d1); ui_line(6, 6, d);
    snprintf(d, sizeof d, "     %s", pr->d2); ui_line(7, 6, d);
#ifdef LPZ_FSR
    ui_item(9, g_sel == IT_FPS, "FPS counter", FPS_MODE_NAME[fsr_fps_mode()]);
#else
    ui_item(9, g_sel == IT_FPS, "FPS counter", g_set.fps ? "On" : "Off");
#endif
    ui_action(10, g_sel == IT_ADV, "Advanced settings  >");
    ui_action(11, g_sel == IT_CLOSE, "Save and close");
  } else {
#ifdef LPZ_FSR      /* FSR 3 at 60% only: no mode, no motion detail (Lossless), no sharpness (RCAS runs in MihawkGen's list
                     * only); the render resolution is shown, not chosen */
    int r = 3;
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: 60% or 50%, chosen here, from the game's next start */
#ifdef FSR_LPZ13   /* VI-Patch's 1080p set this start's 50%: said; another value is boot3's only where it comes first */
    snprintf(v, sizeof v, "%d%%%s", RES_VAL[g_set.res], g_set.res != g_res_boot ? " (next start)" : g_res_vi ? " (VI-Patch)" : "");
#else
    snprintf(v, sizeof v, "%d%%%s", RES_VAL[g_set.res], g_set.res != g_res_boot ? " (next start)" : "");
#endif
    ui_item(r++, g_sel == AV_RES, "Render resolution", v);
#else
    ui_item(r++, 0, "Render resolution", FSR_RES_STR(FSR_RES_PCT) "% (fixed)");
#endif
#ifdef FSR_LEAN   /* auto says which list it runs now; slim and full are what runs */
    if (!g_lean_pick && g_lean_live_shown >= 0) snprintf(v, sizeof v, "Auto (%s)", g_lean_live_shown ? "slim" : "full");
    else snprintf(v, sizeof v, "%s", LEAN_PICK_NAME[g_lean_pick]);
    ui_item(r++, g_sel == AV_LEAN, "GPU load", v);
#endif
    snprintf(v, sizeof v, "%s%s", g_set.gfx ? "Native" : "Performance", g_set.gfx != g_gfx_boot ? " (restart)" : "");
    ui_item(r++, g_sel == AV_GFX, "Graphics", v);
    ui_item(r++, g_sel == AV_FILA, "Latency vs smoothness", g_set.fila == 3 ? "Smoother" : g_set.fila ? "Lower lag" : "Unlimited");
    ui_item(r++, g_sel == AV_CMENU, "Menu shortcut", COMBOS[g_set.c_menu].name);
    ui_item(r++, g_sel == AV_CFG, "On/off shortcut", COMBOS[g_set.c_fg].name);
    ui_action(r + 1, g_sel == AV_BACK, "<  Back");
#else
    ui_item(3, g_sel == AV_MODO, "Mode", MODO_NAME[g_set.modo]);
    int r = 4;
    if (g_has_lsfg) {
      if (g_set.modo == 2) snprintf(v, sizeof v, "50%%");
      else if (g_set.modo == 1) snprintf(v, sizeof v, "%d%%", FLUXO_PCT[g_set.fluxo]);
      else snprintf(v, sizeof v, "Lossless only");
      ui_item(r++, g_sel == AV_FLUXO, "Motion detail", v);
    }
    snprintf(v, sizeof v, "%d%%%s", RES_VAL[g_set.res], g_set.res != g_res_boot ? " (restart)" : "");
    ui_item(r++, g_sel == AV_RES, "Render resolution", v);
    snprintf(v, sizeof v, "%s%s", g_set.gfx ? "Native" : "Performance", g_set.gfx != g_gfx_boot ? " (restart)" : "");
    ui_item(r++, g_sel == AV_GFX, "Graphics", v);
    ui_item(r++, g_sel == AV_SHARP, "Sharpness", SHARP_NAME[g_set.sharp]);
    ui_item(r++, g_sel == AV_FILA, "Latency vs smoothness", g_set.fila == 3 ? "Smoother" : g_set.fila ? "Lower lag" : "Unlimited");
    ui_item(r++, g_sel == AV_CMENU, "Menu shortcut", COMBOS[g_set.c_menu].name);
    ui_item(r++, g_sel == AV_CFG, "On/off shortcut", COMBOS[g_set.c_fg].name);
    ui_action(r + 1 <= 12 ? r + 1 : r, g_sel == AV_BACK, "<  Back");   /* row 13 onwards: footer */
#endif
  }
#if defined(LPZ_FSR) && defined(FSR_PADFIX)   /* the second shortcuts, while the chosen ones are L1+R1's (44 columns at most) */
  if (g_page && pf_menu2(g_set.c_menu)) snprintf(v, sizeof v, "  Also: L3+R3+Right menu, L3+R3+Left on/off");
  else snprintf(v, sizeof v, "  Quick on/off: %s%s", COMBOS[g_set.c_fg].name, pf_fg2(g_set.c_fg) ? " or L3+R3+Left" : "");
#else
  snprintf(v, sizeof v, "  Quick on/off: %s", COMBOS[g_set.c_fg].name);
#endif
  ui_line(13, 3, v);
  ui_line(14, 3, "  D-pad: select and change  ·  O: close");
  ui_line(15, 4, g_msg[0] ? g_msg : "");
}

#if defined(LPZ_FSR) && defined(FSR_FG_WAIT)
static int fsr_fg_held(pid_t pid);   /* FSR_WAIT=1: the FSR sequence runs and the copy of the game's vectors is not armed (tools/fsr/gateinject.h) */
#endif
/* applies in the game what takes effect at once */
static void apply_live(pid_t pid) {
  /* menu open: frame gen paused (the previous frame is not touched -> the menu does not flicker); resumes on closing */
  int32_t fg = g_set.fg && !g_vg_hold && !g_menu_open; uint32_t c1 = COMBOS[g_set.c_menu].mask, c2 = COMBOS[g_set.c_fg].mask;
#if defined(LPZ_FSR) && defined(FSR_FG_WAIT)
  if (fg && fsr_fg_held(pid)) fg = 0;
#endif
  kernel_proc_copyin(pid, &fg, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, fg_on), 4);
  kernel_proc_copyin(pid, &c1, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, mask_c1), 4);
  kernel_proc_copyin(pid, &c2, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, mask_c2), 4);
  int32_t fila = g_set.fila;
  kernel_proc_copyin(pid, &fila, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, fila_max), 4);
  float sc = SHARP_VAL[g_set.sharp] < 0 ? 0.0f : exp2f(-SHARP_VAL[g_set.sharp]);
  kernel_proc_copyin(pid, &sc, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, rc_scale), 4);
  uint32_t mo = (uint32_t)g_menu_open;
  kernel_proc_copyin(pid, &mo, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, menu_open), 4);
}
static void ui_push(pid_t pid) {
  ui_build();
  kernel_proc_copyin(pid, g_ui, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, ui), sizeof g_ui);
}

/* ---- the controller's state machine: called every ~10 ms with the raw buttons (before the mask) */
static uint32_t g_prev_b;
static uint64_t g_hold_menu_ms, g_hold_fg_ms, g_repeat_ms;
static int g_combo_fired;
static void notify(const char *);
#ifdef LPZ_FSR
/* The FSR build ticks the menu also while a watch of the copy holds the injector's main loop (tools/fsr/upinject.h,
 * fsr_menu_idle): without that the menu was deaf for 1.5 to 3 s at a time during the first minute. A poll of such a
 * watch must not come a flip late, so what may take long (the settings file, a toast) is owed while g_menu_defer is
 * set and paid at the watch's end (fsr_menu_pay). */
static int g_menu_defer, g_menu_owed;                  /* owed: 1 settings_save, 2 the frame gen toast, 4 a log line */
#define settings_save() (g_menu_defer ? (void)(g_menu_owed |= 1) : settings_save())
#define notify(m) (g_menu_defer ? (void)(g_menu_owed |= 2) : notify(m))
/* The rows the FSR build lets the cursor reach: on the main page not the preset (FSR 3 is the only one), on the
 * advanced page not the mode (FSR 3 only), the motion detail (Lossless), the render resolution (60% only, shown) and
 * the sharpness (RCAS runs in MihawkGen's list only). */
static int fsr_row_live(int page, int i) {
  if (!page) return i != IT_PRESET;
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: the render resolution can be changed */
  return i != AV_MODO && i != AV_FLUXO && i != AV_SHARP;
#else
  return i != AV_MODO && i != AV_FLUXO && i != AV_RES && i != AV_SHARP;
#endif
}
#ifdef FSR_RES_TOGGLE
/* FSR_RES_PCT=toggle: the render resolution row flips between 60% and 50%; the file is written at once (deferred inside a
 * watch) and a toast says when it applies. Against g_res_boot, what the game renders at now (tools/fsr/resinject.h). */
static int fsr_res_index(int pct) { for (int i = 0; i < NRES; i++) if (RES_VAL[i] == pct) return i; return 2; }
static const char *fsr_res_toast(void) {
  int now = g_set.res == g_res_boot, fifty = RES_VAL[g_set.res] == 50;
#ifdef FSR_LPZ13   /* VI-Patch's 1080p made this start 50%: at the next start it may come before boot3 again (resseq.h) */
  if (g_res_vi && !now) return FG_NAME ": render resolution 60% from the next game start, unless VI-Patch's 1080p sets 50% first";
#endif
  return now ? (fifty ? FG_NAME ": render resolution 50% (as now)" : FG_NAME ": render resolution 60% (as now)")
             : (fifty ? FG_NAME ": render resolution 50% from the next game start" : FG_NAME ": render resolution 60% from the next game start");
}
static void fsr_res_flip(void) {
  g_set.res = fsr_res_index(RES_VAL[g_set.res] == 50 ? 60 : 50);
#ifdef FSR_LPZ13
  if (g_set.res != g_res_boot && g_res_vi) snprintf(g_msg, sizeof g_msg, "  VI-Patch's 1080p may keep 50%%");
  else
#endif
  if (g_set.res != g_res_boot) snprintf(g_msg, sizeof g_msg, "  Resolution applies at the next game start");
  else g_msg[0] = 0;
  settings_save();
  if (g_menu_defer) g_menu_owed |= 8;                  /* fsr_menu_pay sends it (upinject.h) */
  else notify(fsr_res_toast());
}
#endif
static int fsr_row_step(int page, int i, int d) {   /* the next row the cursor may reach from i in direction d, wrapping */
  int n = page ? NADV : NMAIN;
  for (int k = 0; k < n; k++) { i = (i + n + d) % n; if (fsr_row_live(page, i)) return i; }
  return i;
}
static void fsr_menu_change(int d, uint32_t pressed) {   /* left, right or X on the selected row; the preset stays FSR 3 */
  if (!g_page) switch (g_sel) {
  case IT_FG: g_set.fg = !g_set.fg; break;
  case IT_FPS: {
    int mode = (fsr_fps_mode() + FPS_MODE_COUNT + d) % FPS_MODE_COUNT;
    g_set.fps = mode != FPS_OFF;
    if (g_set.fps) g_fps_style = mode;
    break;
  }
  case IT_ADV: if (pressed & (BT_CROSS | BT_RIGHT)) { g_page = 1; g_sel = fsr_row_step(1, NADV - 1, 1); } break;
  case IT_CLOSE: if (pressed & BT_CROSS) { g_menu_open = 0; settings_save(); } break;
  } else switch (g_sel) {
#ifdef FSR_RES_TOGGLE
  case AV_RES: fsr_res_flip(); break;
#endif
#ifdef FSR_LEAN   /* applied by the injector's loop within a second, the file written at once (deferred inside a watch) */
  case AV_LEAN: g_lean_pick = (g_lean_pick + 3 + (d < 0 ? -1 : 1)) % 3; g_lean_menu_owed = 1;
    snprintf(g_msg, sizeof g_msg, "%s", LEAN_PICK_MSG[g_lean_pick]);
    settings_save();
    break;
#endif
  case AV_GFX: g_set.gfx = !g_set.gfx;
    if (g_set.gfx != g_gfx_boot) snprintf(g_msg, sizeof g_msg, "  Graphics apply after game restart");
    break;
  case AV_FILA: g_set.fila = d > 0 ? (g_set.fila == 2 ? 3 : g_set.fila == 3 ? 0 : 2) : (g_set.fila == 3 ? 2 : g_set.fila == 2 ? 0 : 3); break;
#ifdef FSR_PADFIX   /* upstream's family rule (4087d8a): the on/off shortcut follows the menu's family; it moves within it */
  case AV_CMENU: g_set.c_menu = (g_set.c_menu + NCOMBOS + d) % NCOMBOS;
    if (pf_l3(g_set.c_menu)) g_set.c_fg = (COMBOS[g_set.c_menu].mask & BT_RIGHT) ? PF_NL1 + 1 : PF_NL1;
    else if (pf_l3(g_set.c_fg) || g_set.c_fg == g_set.c_menu) g_set.c_fg = g_set.c_menu == 1 ? 0 : 1;
    break;
  case AV_CFG: do g_set.c_fg = (g_set.c_fg + NCOMBOS + d) % NCOMBOS; while (!pf_ok(g_set.c_menu, g_set.c_fg)); break;
#else
  case AV_CMENU: do g_set.c_menu = (g_set.c_menu + NCOMBOS + d) % NCOMBOS; while (g_set.c_menu == g_set.c_fg); break;
  case AV_CFG: do g_set.c_fg = (g_set.c_fg + NCOMBOS + d) % NCOMBOS; while (g_set.c_fg == g_set.c_menu); break;
#endif
  case AV_BACK: if (pressed & (BT_CROSS | BT_LEFT)) { g_page = 0; g_sel = IT_ADV; } break;
  }
}
#endif
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
/* FSR_LPZ13=1: quick taps (LPZ-Framegen befd27f, its menu part, adapted). The menu saw a press only when a read of the
 * buttons, 100 a second at best, found the button down: a tap between two reads, or while the injector's loop stood (a
 * scan, the menu's upload, a log flush), was lost. The pad hook in the game (blob.c, mh_pad, unchanged) ORs every state it
 * reads into pad_or; lpz_pad_read takes those as taps while the menu is open and clears pad_or for the next read. While
 * the menu is closed pad_or is neither used nor written (nothing more is written into the game in play), and the first
 * read after it opened only clears it: what was pressed in play before is never a tap. The clear is a write of 0 into
 * LPZ's own state, as upstream's: a read of the pad that the game makes between this read and that write loses its
 * buttons (a tap that short then needs a second press); and should the write land inside the hook's own "pad_or |= b"
 * (a load and a store, nanoseconds of a pad read every few milliseconds) the old bits come back and are a tap once more.
 * No atomic exchange reaches the game's memory from here. */
static uint32_t g_taps;      /* buttons seen by the pad hook since the read before, not yet given to menu_tick */
static int g_taps_fresh;     /* pad_or was cleared at a read with the menu open: what it holds now came since */
#ifdef FSR_PADFIX
#include "padfix.h"          /* FSR_PADFIX: the diagnostic line, upstream's second shortcuts, and with 2 a hold that survives single reads */
#endif
static int lpz_pad_read(pid_t pid, uint32_t *b) {
  _Static_assert(__builtin_offsetof(struct mh_state, pad_seq) == __builtin_offsetof(struct mh_state, pad_buttons) + 4 &&
                 __builtin_offsetof(struct mh_state, pad_or) == __builtin_offsetof(struct mh_state, pad_buttons) + 8, "pad words");
#ifdef FSR_PADFIX
  _Static_assert(__builtin_offsetof(struct mh_state, menu_open) == __builtin_offsetof(struct mh_state, pad_buttons) + 12 &&
                 __builtin_offsetof(struct mh_state, pad_masked) == __builtin_offsetof(struct mh_state, pad_buttons) + 16 &&
                 __builtin_offsetof(struct mh_state, pad_rc) == __builtin_offsetof(struct mh_state, pad_buttons) + 20, "pad words");
  uint32_t a[6];   /* pad_buttons, pad_seq, pad_or, menu_open, pad_masked, pad_rc: read only, for the diagnostic */
#else
  uint32_t a[3];   /* pad_buttons, pad_seq, pad_or */
#endif
  if (kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_buttons), a, sizeof a)) return -1;
  *b = a[0];
#ifdef FSR_PADFIX
  memcpy(g_pf_rd.a, a, sizeof a); g_pf_rd.word = a[0]; g_pf_rd.fresh = 0; g_pf_rd.valid = 1;   /* menu_tick counts it */
#if FSR_PADFIX >= 2
  /* the word: what the hook saw since the read before when pad_seq advanced (padfix.h); the menu's taps are in it */
  int first = !g_pf_init || g_pf_untrusted, fresh = !first && a[1] != g_pf_seq;
  g_pf_stale = fresh || first ? 0 : g_pf_stale + 1;
  uint32_t word = first || g_pf_stale > PF_STALE_READS ? a[0] : fresh ? a[0] | a[2] : g_pf_word;
  g_pf_untrusted = 0;
  if (a[2] && (first || fresh)) {
    uint32_t zero = 0;
    g_pf_untrusted = kernel_proc_copyin(pid, &zero, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_or), 4) != 0;
  }
  g_pf_init = 1; g_pf_seq = a[1]; g_pf_word = word;
  *b = word; g_pf_rd.word = word; g_pf_rd.fresh = fresh;
  g_taps = 0; g_taps_fresh = 0;
  return 0;
#endif
#endif
  if (!g_menu_open) { g_taps_fresh = 0; g_taps = 0; return 0; }
  if (a[2]) {
    uint32_t zero = 0;
    if (kernel_proc_copyin(pid, &zero, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_or), 4)) return 0;   /* not cleared: no taps */
    if (g_taps_fresh) g_taps |= a[2];
  }
  g_taps_fresh = 1;
  return 0;
}
#endif
static void menu_tick(pid_t pid, uint32_t b, uint64_t now_ms, FILE *log) {
  uint32_t cm = COMBOS[g_set.c_menu].mask, cf = COMBOS[g_set.c_fg].mask;
#if defined(LPZ_FSR) && defined(FSR_LPZ13)
  uint32_t pressed = (b | g_taps) & ~g_prev_b;         /* a button tapped since the last tick counts as pressed, once */
  g_taps = 0;
#else
  uint32_t pressed = b & ~g_prev_b;
#endif
  int changed = 0, live = 0;
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
  if (g_pf_rd.valid) { pf_diag_read(g_pf_rd.a, g_pf_rd.word, g_pf_rd.fresh, now_ms); g_pf_rd.valid = 0; }   /* padfix.h */
  uint32_t cm2 = pf_menu2(g_set.c_menu), cf2 = pf_fg2(g_set.c_fg);   /* upstream's second shortcuts, or 0 */
  int pm = (b & cm) == cm || (cm2 && (b & cm2) == cm2), pg = (b & cf) == cf || (cf2 && (b & cf2) == cf2);
#if FSR_PADFIX >= 2   /* the hold that survives single reads without the combination, and no second fire from one press */
  pf_hold(&g_hold_menu_ms, &g_pf_seen_menu, pm, now_ms, g_pf_prev_ms);
  pf_hold(&g_hold_fg_ms, &g_pf_seen_fg, pg, now_ms, g_pf_prev_ms);
  g_pf_prev_ms = now_ms;
  if (b & (cm | cf | cm2 | cf2)) g_pf_seen_any = now_ms;
  else if (now_ms - g_pf_seen_any > PF_GAP_MS) { g_combo_fired = 0; g_pf_mute = 0; }
  pressed &= ~g_pf_mute;
#define PF_FIRE(p, h) (p && h && now_ms - h >= PF_HOLD_MS)
#else
  if (pm) { if (!g_hold_menu_ms) g_hold_menu_ms = now_ms; }
  else g_hold_menu_ms = 0;
  if (pg) { if (!g_hold_fg_ms) g_hold_fg_ms = now_ms; }
  else g_hold_fg_ms = 0;
  if (!(b & (cm | cf | cm2 | cf2))) g_combo_fired = 0;
#define PF_FIRE(p, h) (h && now_ms - h >= 400)
#endif
  if (!g_combo_fired && PF_FIRE(pm, g_hold_menu_ms)) {
#if FSR_PADFIX >= 2
    g_pf_mute = b;
#endif
#else
  /* combinations: hold for 400 ms */
  if ((b & cm) == cm) { if (!g_hold_menu_ms) g_hold_menu_ms = now_ms; }
  else g_hold_menu_ms = 0;
  if ((b & cf) == cf) { if (!g_hold_fg_ms) g_hold_fg_ms = now_ms; }
  else g_hold_fg_ms = 0;
  if (!(b & (cm | cf))) g_combo_fired = 0;
  if (!g_combo_fired && g_hold_menu_ms && now_ms - g_hold_menu_ms >= 400) {
#endif
    g_combo_fired = 1; g_menu_open = !g_menu_open; g_msg[0] = 0; g_page = 0; g_sel = 0;
    if (!g_menu_open) settings_save();
    changed = live = 1;
    if (log) fprintf(log, "menu %s\n", g_menu_open ? "opened" : "closed");
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
  } else if (!g_combo_fired && PF_FIRE(pg, g_hold_fg_ms)) {
#if FSR_PADFIX >= 2
    g_pf_mute = b;
#endif
#else
  } else if (!g_combo_fired && g_hold_fg_ms && now_ms - g_hold_fg_ms >= 400) {
#endif
    g_combo_fired = 1; g_set.fg = !g_set.fg; settings_save();
    changed = live = 1;
    notify(g_set.fg ? FG_NAME ": frame generation ON" : FG_NAME ": frame generation OFF");
    if (log) fprintf(log, "shortcut: frame gen %d\n", g_set.fg);
#if defined(LPZ_FSR) && defined(FSR_PADFIX)
  } else if (g_menu_open && !(b & (BT_L1 | BT_R1 | BT_L3 | BT_R3))) {   /* (upstream: no navigation with a shortcut's buttons held) */
#else
  } else if (g_menu_open && !(b & (BT_L1 | BT_R1))) {
#endif
    /* navigation (with repeat while holding up/down) */
    uint32_t nav = pressed;
    if (b & (BT_UP | BT_DOWN)) {
      if (pressed & (BT_UP | BT_DOWN)) g_repeat_ms = now_ms + 350;
      else if (now_ms >= g_repeat_ms) { nav |= b & (BT_UP | BT_DOWN); g_repeat_ms = now_ms + 120; }
    }
#ifdef LPZ_FSR
    if (nav & BT_UP) { g_sel = fsr_row_step(g_page, g_sel, -1); changed = 1; }
    if (nav & BT_DOWN) { g_sel = fsr_row_step(g_page, g_sel, 1); changed = 1; }
#else
    int nit = g_page ? NADV : NMAIN;
    if (nav & BT_UP) { g_sel = (g_sel + nit - 1) % nit; if (g_page && !g_has_lsfg && g_sel == AV_FLUXO) g_sel--; changed = 1; }
    if (nav & BT_DOWN) { g_sel = (g_sel + 1) % nit; if (g_page && !g_has_lsfg && g_sel == AV_FLUXO) g_sel++; changed = 1; }
#endif
    int d = (pressed & BT_RIGHT) ? 1 : (pressed & BT_LEFT) ? -1 : (pressed & BT_CROSS) ? 1 : 0;
    if (d) {
      changed = live = 1; g_msg[0] = 0;
#ifdef LPZ_FSR
      fsr_menu_change(d, pressed);
#else
      if (!g_page) switch (g_sel) {
      case IT_FG: g_set.fg = !g_set.fg; break;
      case IT_PRESET: {
        int i = g_set.preset;
        do i = (i + NPRESET + d) % NPRESET; while (i == PRESET_CUSTOM || (PRESETS[i].lsfg && !g_has_lsfg));
        int old = g_set.modo; preset_apply(i);
        if (g_set.modo != old) snprintf(g_msg, sizeof g_msg, "  Mode changes when the menu closes");
      } break;
      case IT_FPS: g_set.fps = !g_set.fps; break;
      case IT_ADV: if (pressed & (BT_CROSS | BT_RIGHT)) { g_page = 1; g_sel = 0; } break;
      case IT_CLOSE: if (pressed & BT_CROSS) { g_menu_open = 0; settings_save(); } break;
      } else switch (g_sel) {
      case AV_MODO: { int ci = 0; for (int q = 0; q < NCICLO; q++) if (MODO_CICLO[q] == g_set.modo) ci = q;
        int tries = 0; do { ci = (ci + NCICLO + d) % NCICLO; } while (++tries < NCICLO && !g_has_lsfg && MODO_CICLO[ci] != 0 && MODO_CICLO[ci] != 7 && !MODO_IS_FSR(MODO_CICLO[ci]));
        g_set.modo = MODO_CICLO[ci]; g_set.preset = PRESET_CUSTOM; } snprintf(g_msg, sizeof g_msg, "  Mode changes when the menu closes"); break;
      case AV_FLUXO: g_set.fluxo = (g_set.fluxo + NFLUXO + d) % NFLUXO; g_set.preset = PRESET_CUSTOM; break;
      case AV_RES: g_set.res = (g_set.res + NRES + d) % NRES;
        if (g_set.res != g_res_boot) snprintf(g_msg, sizeof g_msg, "  Resolution applies after game restart");
        break;
      case AV_GFX: g_set.gfx = !g_set.gfx;
        if (g_set.gfx != g_gfx_boot) snprintf(g_msg, sizeof g_msg, "  Graphics apply after game restart");
        break;
      case AV_SHARP: g_set.sharp = (g_set.sharp + NSHARP + d) % NSHARP; break;
      case AV_FILA: g_set.fila = d > 0 ? (g_set.fila == 2 ? 3 : g_set.fila == 3 ? 0 : 2) : (g_set.fila == 3 ? 2 : g_set.fila == 2 ? 0 : 3); g_set.preset = PRESET_CUSTOM; break;
      case AV_CMENU: do g_set.c_menu = (g_set.c_menu + NCOMBOS + d) % NCOMBOS; while (g_set.c_menu == g_set.c_fg); break;
      case AV_CFG: do g_set.c_fg = (g_set.c_fg + NCOMBOS + d) % NCOMBOS; while (g_set.c_fg == g_set.c_menu); break;
      case AV_BACK: if (pressed & (BT_CROSS | BT_LEFT)) { g_page = 0; g_sel = IT_ADV; } break;
      }
      if (g_set.preset != PRESET_CUSTOM && (g_set.modo != PRESETS[g_set.preset].modo || g_set.fila != PRESETS[g_set.preset].fila)) g_set.preset = PRESET_CUSTOM;
#endif
    }
    if (pressed & BT_CIRCLE) {                         /* O: on the advanced page goes back; on the main one saves and closes */
      if (g_page) { g_page = 0; g_sel = IT_ADV; changed = 1; }
      else { g_menu_open = 0; settings_save(); changed = live = 1; }
    }
    if (!g_menu_open && log) fprintf(log, "menu closed (saved)\n");
  }
  g_prev_b = b;
  if (live) apply_live(pid);
  if (changed) ui_push(pid);
}
#ifdef LPZ_FSR
#undef settings_save
#undef notify
#endif
#ifdef PF_FIRE
#undef PF_FIRE
#endif

/* SPDX-License-Identifier: GPL-3.0-or-later
 * Exercise the real transition controller against the generated pipelines,
 * fake flip progress, upscaler publications and GPU completion records. */
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <unistd.h>
#include "drs.h"
#include "drs_scale.h"
#include "uphook.h"
#include "lsfg_pipe_ft_res.h"
#include "fsr_copy.h"

#define BASE 0x400000u
#define LP_NVAR 3
#define FG_NAME "test"
#define FSR_CA_GUARD "mock"
#define FSR_PUB_FIELD(x) (FSR_PUB_ADDR + offsetof(struct fsr_pub, x))
#define FSR_CP_FIELD(x) FSR_PUB_FIELD(cp.x)
#define access(path, mode) (!guard)
#define notify(msg) ((void)0)
#define lpz_game_held(pid) 0
#define fsr_lean_discontinuity() ((void)0)
#define fsr_queue_reset(q) ((void)0)
#define fsr_lean_rebuilt(pid) ((void)0)
#define fsr_lean_after_transfer(pid, now) ((void)0)
#define fsr_lean_now_ms() (state.calls * 34)
#define apply_live(pid) (state.fg_on = 0)
#define fsr_ca_guard(f, active) (guard = (active))
#define fsr_cp_verify_tables(pid, f) 1
#define fsr_lean_is_ft(s) ((s)->stage == 5 && (s)->va == g_va)
#define fsr_cp_put(pid, addr, value, size) drs_put(pid, addr, value)
#define fsr_cp_ctl() (g_va + FT.off_images + FT.images[FSR_CP_CTL_IMG].off)
#define fsr_up_read(pid, p) (*(p) = pub, 1)
#define fsr_cp_ctl_read(pid, m) (*(m) = pub.cp, 1)

enum { FSR_CP_S, FSR_CP_R, FSR_CP_C };
enum { FSR_CA_OFF, FSR_CA_ARMED, FSR_CA_HEALTHY };
static struct { int st, t_armed, t_retarget; unsigned n_armed, refused_desc; } g_ca;
static struct { int stable; } g_fsr_dp;
static struct { uint64_t at; } g_gate;
#ifdef FSR_SEQ_UIMOTION
static struct { uint64_t at; } g_uim;
#endif
static struct { int running, done, mixed; } g_bench;
static struct fsr_timings { int n; } g_timings;
static struct mh_state state;
static struct fsr_pub pub;
static struct fsr_cp_gpu gpu[FSR_CP_NSLOT];
static const struct fsr_cp_req { uint32_t want; int stage; } FSR_CP_REQS[] = {{FSR_MK_RUN, FSR_CP_C}};
static uint8_t source[FSR_TAA2U_LEN];
static const struct fsr_res_seq *g_fsr_res;
static const int RES_VAL[] = {50,55,60};
static uint64_t g_ext_addr[7], g_dp_good, g_dp_hook, g_fsr_lean_fresh_ms;
static uint32_t g_fsr_hook[4][8], g_ext_desc[7][8], g_ext_w[7], g_ext_h[7], g_ext_sw[7];
static int g_cp_level = 6, g_fsr_dcn, g_cf, g_drs_auto, g_res_boot, guard;
static int g_drs_live, g_drs_failed, g_drs_available, g_fsr_res_known = 1, g_ca_manual;
static int g_menu_open, g_vg_hold, g_fsr_lean_restore, g_fsr_lean_manual_pending, g_measuring;
static const uint64_t g_va = 0x100000000ull, g_stg = 0x200000000ull;
static int delay_calls, fixed_extent, fixed_colour, rotating, bad_depth, no_gpu, stall, bad_load, uploads;
#ifdef FSR_PAIR_SLOT
static int g_pair_have;
static uint32_t stamp;
#endif
static int lp_ft_select(int pct) {
  for (int i = 0; i < 3; i++) if (FSR_RES_SEQ[i].pct == pct) {
    g_fsr_res = &FSR_RES_SEQ[i];
    FT = *g_fsr_res->pipe;
    return 1;
  }
  return 0;
}
#ifdef FSR_SOLIZ_SHARED
static uint32_t viewport[4];
#endif
static void fsr_measure_desc(pid_t pid, struct fsr_pub *p) {
  (void)pid;
  int pct = fsr_drs_pct(state.drs_scale);
  if (fixed_extent) pct = fixed_extent;
  if (pct == 55 && delay_calls > 0) { delay_calls--; pct = 60; }
  for (int i = 0; i < 3; i++) {
    unsigned w = 3840 * pct / 100, h = 2160 * pct / 100;
    if (i == 2 && fixed_colour) { w = 3840 * fixed_colour / 100; h = 2160 * fixed_colour / 100; }
    if (i == 1 && pct == bad_depth) w++;
#ifdef FSR_SOLIZ_SHARED
    if (!i) {
      p->arg[1] = 0x10000;
      viewport[0] = w; viewport[1] = h;
      viewport[2] = 2560; viewport[3] = 1440;
    }
#endif
    p->desc[i] = i + 1;
    p->words[i][0] = 1000 + i + (rotating && pct == 55 && !i ? (pub.calls % 2)*10 : 0);
    p->words[i][1] = ((w - 1) << 30) | ((i == 1 ? 22u : 29u) << 20);
    p->words[i][2] = ((w - 1) >> 2) | ((h - 1) << 14);
    p->words[i][3] = 9u << 28;
  }
}
static void *at(uint64_t a, size_t n) {
#ifdef FSR_SOLIZ_SHARED
  if (a == 0x10044 && n == sizeof viewport) return viewport;
#endif
  if (a == BASE + FSR_TAA2U_RVA && n == sizeof source) return source;
  if (a >= MH_STATE_ADDR && a + n <= MH_STATE_ADDR + sizeof state) return (char *)&state + (a - MH_STATE_ADDR);
  if (a >= FSR_PUB_ADDR && a + n <= FSR_PUB_ADDR + sizeof pub) return (char *)&pub + (a - FSR_PUB_ADDR);
#ifdef FSR_PAIR_SLOT
  if (a == g_va + FT.off_const + 48ull * FSR_PAIR_SLOT && n == 4) return &stamp;
#endif
  assert(a >= fsr_cp_ctl() + FSR_CP_GPU && a + n <= fsr_cp_ctl() + FSR_CP_GPU + sizeof gpu);
  return (char *)gpu + (a - fsr_cp_ctl() - FSR_CP_GPU);
}
static int fsr_copyout(pid_t pid, uint64_t addr, void *p, size_t n) {
  (void)pid;
  memcpy(p, at(addr,n), n);
  return 0;
}
static int kernel_proc_copyin(pid_t pid, const void *p, uint64_t addr, size_t n) {
  (void)pid;
  if (addr == FSR_DRS_ADDR) assert(state.drs_hold && !pub.cp.armed && !stall);
  memcpy(at(addr,n), p, n);
  return 0;
}
static void flip(int delay) {
  (void)delay;
  state.calls++;
  pub.calls++;
  pub.seq += 2;
  if (!stall) state.ring[state.ring_i++ & 31].flips = state.calls;
  if (pub.cp.armed) {
    uint32_t n = ++pub.cp.n, slot = n % FSR_CP_NSLOT;
    if (fsr_drs_pct(state.drs_scale) != no_gpu)
      gpu[slot].tag = ((uint64_t)(FSR_CP_TAG | slot) << 32) | n;
  }
}
#define usleep flip
static int lsfg_upload(pid_t pid, FILE *f, struct mh_state *s) {
  (void)pid; (void)f;
  assert(state.drs_hold && !pub.cp.armed && FT.total <= s->size);
  assert(fsr_drs_inputs(g_ext_desc[0], g_ext_desc[1], g_fsr_res));
  assert(FT.images[FSR_CP_IMG0].w == g_fsr_res->w && FT.images[FSR_CP_IMG0].h == g_fsr_res->h);
  assert(FT.off_stream + 8 * MH_STREAM_SLOT <= FT.off_ui && FT.off_ui == FT60.off_ui);
  assert(FT.images[FT.null_img].off == FT60.images[FT60.null_img].off && FT.off_images == FT60.off_images);
  uploads++;
  state.hist = 0;
  return g_fsr_res->pct != bad_load;
}
static int fsr_cp_prepare(pid_t pid, FILE *f, struct mh_state *s, const struct fsr_cp_req *q, uint32_t n) {
  (void)pid; (void)f; (void)s; (void)q; (void)n;
  pub.cp.va = g_va;
  pub.cp.ctl = fsr_cp_ctl();
  memcpy(pub.cp.desc, g_fsr_hook[0], 32);
  memset(gpu, 0, sizeof gpu);
  return 1;
}
#ifdef FSR_SOLIZ_SHARED
static struct { void *mem; int kit; } g_soliz;
static int fsr_address(uint64_t a, size_t bytes) { return a == 0x10000 && bytes == 0x54; }
static int fsr_soliz_upload(pid_t pid, FILE *f, struct mh_state *s) {
  assert(pid && f && s && g_fsr_res->pct == 50 && !g_soliz.mem && !g_soliz.kit);
  g_soliz.kit = 1;
  return 1;
}
#endif
#include "drsinject.h"

static void init(int pct) {
  assert(lp_ft_select(pct));
  g_res_boot = (pct - 50) / 5;
  delay_calls = fixed_extent = fixed_colour = rotating = 0;
  g_drs = (struct fsr_drs){0};
  g_drs_stopped = 0;
  g_drs_live = pct;
  g_drs_available = g_drs_auto = 1;
  g_drs_failed = bad_depth = no_gpu = stall = bad_load = uploads = guard = 0;
  state = (struct mh_state){.stage=5, .va=g_va, .stg=g_stg, .size=FT.total, .drs_scale=pct/100.0f, .fg_on=1};
#ifdef FSR_SOLIZ_SHARED
  state.drs_post = FSR_DRS_POST;
  g_soliz.kit = 0;
#endif
  pub = (struct fsr_pub){.cp.armed=FSR_MK_RUN};
  fsr_drs_source(source, BASE);
  fsr_measure_desc(0, &pub);
  memcpy(pub.cp.desc, pub.words, 32);
  for (int i = 0; i < 32; i++) flip(0);
  g_ca.st = FSR_CA_HEALTHY;
#ifdef FSR_PAIR_SLOT
  stamp = 42; state.gen_frames = stamp;
#endif
}
static void expect(int pct) {
#ifdef FSR_SOLIZ_SHARED
  assert(g_soliz.kit == (pct == 50) && state.drs_post == 2.0f / 3.0f);
#endif
  assert(g_drs_live == pct && g_fsr_res->pct == pct && fsr_drs_pct(state.drs_scale) == pct);
  assert(state.drs_warm == LP_NVAR && !state.drs_hold && pub.cp.armed == FSR_MK_RUN && guard);
  assert(g_ca.st == FSR_CA_ARMED && g_ext_w[1] == g_fsr_res->w);
  state.drs_warm = 0;
}
/* Let the policy drive the complete path without directly selecting a size. */
static void drive(double interval, int target) {
  for (int i = 0; i < 800; i++) {
    flip(0);
    int want = fsr_drs_feed(&g_drs, fsr_lean_now_ms(), interval, g_drs_live, RES_VAL[g_res_boot], 2);
    if (!want) continue;
    want = fsr_drs_target(g_drs_auto, want, g_drs_live, RES_VAL[g_res_boot]);
    assert(target == want);
    drs_switch(1, stdout, i, want);
    expect(target);
    return;
  }
  assert(!target);
}
int main(void) {
  struct fsr_drs d = {0};
  for (int i = 1; i <= 90; i++)
    assert(fsr_drs_feed(&d, i*34, 34.3, 60, 60, i%2 ? 1 : 3) == (i == 90 ? 55 : 0));
  fsr_drs_reset(&d);
  for (int i = 1; i <= 600; i++)
    assert(!fsr_drs_feed(&d, i*33, 33.3, 55, 60, i%2 ? 1 : 3));
  fsr_drs_reset(&d);
  for (int i = 1; i <= 90; i++) assert(fsr_drs_feed(&d, i*37, 37, 60, 60, 2) == (i == 90 ? 55 : 0));
  fsr_drs_changed(&d, 3400, 0);
  for (int i = 0; i < 100; i++) assert(!fsr_drs_feed(&d, 3401+i*37, 37, 55, 60, 2));
  for (int i = 1; i <= 450; i++) assert(fsr_drs_feed(&d, 9000+i*33, 33.3, 55, 60, 2) == (i == 450 ? 60 : 0));
  fsr_drs_changed(&d, 24000, 1);
  fsr_drs_changed(&d, 33000, 0);
  assert(d.backoff == 1);
  for (int i = 0; i < 600; i++) assert(!fsr_drs_feed(&d, 39000+i*33, 33.3, 55, 60, 2));
  fsr_drs_reset(&d);
  for (int i = 0; i < 900; i++) assert(!fsr_drs_feed(&d, 60000+i*33, i%30 ? 33.3 : 90, 55, 60, 2));
  for (int i = 0; i < 100; i++) assert(!fsr_drs_feed(&d, 91000+i*37, 37, 50, 60, 2));
  init(60);
  int32_t rel;
  memcpy(&rel, source+5, 4);
  assert(BASE + FSR_TAA2U_RVA + 9 + rel == FSR_DRS_ADDR);
#ifdef FSR_SOLIZ_SHARED
  assert(!memcmp(source, (uint8_t[]){0x90,0xc5,0xfa,0x7e,0x05}, 5));
#else
  assert(!memcmp(source, FSR_TAA2U_ORIG, 5));
#endif
  assert(!memcmp(source+9, FSR_TAA2U_ORIG+9, 9));
  g_bench.running = 1;
  drs_switch(1, stdout, 1, 55); expect(55);
  assert(g_bench.mixed);
  g_ca.st = FSR_CA_HEALTHY;
  drs_switch(1, stdout, 2, 50); expect(50);
  g_drs_auto = 0;
  drs_switch(1, stdout, 3, 60); expect(60);
  assert(!g_drs_failed && uploads == 3);
  init(55);
  drs_switch(1, stdout, 4, 60);
  assert(!uploads && !guard && state.drs_scale == 0.55f);
  drive(37.4, 50);
  drive(33.3, 55);
  drive(33.3, 0); /* no 60% above a 55% launch */
  init(60);
  drive(38.0, 55);
  drive(36.4, 50);
  drive(37.1, 0);
  drive(33.4, 55);
  drive(33.4, 60);
  assert(!g_drs_failed && uploads == 4);
  init(60);
  g_menu_open = 1;
  drs_switch(1, stdout, 1, 55);
  g_menu_open = 0;
  state.cap_req = 1;
  drs_switch(1, stdout, 2, 55);
  state.cap_req = 0;
  g_drs_available = 0;
  drs_switch(1, stdout, 3, 55);
  assert(!guard && !uploads && !g_drs_failed && g_drs_live == 60);
  for (int i = 0; i < 3; i++) {
    init(60);
    if (!i) bad_depth = 55;
    else if (i == 1) no_gpu = 55;
    else bad_load = 55;
    drs_switch(1, stdout, 5+i, 55); expect(60);
    assert(g_drs_failed && uploads == (i ? 2 : 1));
  }
  assert(fsr_drs_target(2, 55, 60, 60) == 50 && fsr_drs_target(2, 55, 50, 60) == 60);
  assert(fsr_drs_target(2, 55, 50, 55) == 55 && fsr_drs_target(1, 55, 60, 60) == 55);
  init(60); g_drs_auto = 2; fixed_colour = 60;
  drive(37.1, 50);
  drive(33.3, 60);
  assert(!g_drs_failed && uploads == 2);
  init(60); delay_calls = 36; fixed_colour = 60;
  drs_switch(1, stdout, 11, 55); expect(55);
  assert(!g_drs_failed && uploads == 1 && !delay_calls);
  drs_switch(1, stdout, 12, 50); expect(50);
  init(60); rotating = 1;
  drs_switch(1, stdout, 13, 55); expect(60);
  assert(g_drs_failed && uploads == 1);
  init(60); fixed_colour = 42;
  drs_switch(1, stdout, 14, 55);
  assert(!uploads && !guard && g_drs_live == 60);
  init(60); g_ca.st = FSR_CA_ARMED;
  drs_switch(1, stdout, 8, 55);
  assert(!guard && !uploads && !g_drs_failed);
#ifdef FSR_PAIR_SLOT
  init(60); stamp--;
  drs_switch(1, stdout, 9, 55);
  assert(!uploads && g_drs_failed && !state.fg_on && state.drs_scale == 0.6f);
#endif
  /* The console kept both the render viewport and surfaces at launch size. */
  init(55); fixed_extent = 55;
  drs_switch(1, stdout, 15, 50); expect(55);
  assert(g_drs_failed && uploads == 1);
  init(60); stall = 1;
  drs_switch(1, stdout, 8, 55);
  assert(!uploads && g_drs_failed && g_drs_stopped && !state.fg_on && !pub.cp.armed && guard);
  puts("DRS policy, generated layouts, live transitions and recovery passed");
}

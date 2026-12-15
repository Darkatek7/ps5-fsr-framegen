/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR test build: the injector's side of tools/fsr/uphook.c. Included by lpz/source/mihawk/main.c under LPZ_FSR,
 * behind lsfg_rebuild(). It puts the routine into the game, points the upscaler's table at it, and reads what the
 * routine publishes: the textures the game hands its upscaler each frame, which is where the motion vectors are
 * while they are valid. The descriptors it sees become the references -44 (motion vectors, the one seen most),
 * -45 (depth), -46 and -47 (other motion vector descriptors) of the FSR test sequence (lsfg_build.h).
 *
 * Every write is preceded by a comparison: the table's entry must hold the game's own routine, the bytes the routine
 * goes to must be zero or this build's routine, the block it publishes to zero or its own. The entry is put back
 * when the injector ends; the routine's bytes stay (the game's thread may be inside them). */
#include "uphook.h"
#include "uphook_bin.h"      /* out/fsr, written by tools/fsr/build-test.sh: UPHOOK[] */

_Static_assert(sizeof UPHOOK <= FSR_HOOK_MAX, "the upscaler hook does not fit its area");
/* Nonzero while the game is stopped (rest mode) or closing, as the injector's last copy found it: main.c maps it to its
 * guard (lpz/source/gameguard.h, from LPZ-Framegen c65686d and 6ce95b6), whose refused copies would otherwise read as a
 * game that does not answer. A watch inside which that happens ends incomplete, never failed. The host tests have no
 * guard. */
#ifndef FSR_GAME_HELD
#define FSR_GAME_HELD(pid) 0
#endif
_Static_assert(MH_BLOB_ADDR + sizeof BLOB <= FSR_HOOK_ADDR && FSR_HOOK_ADDR + FSR_HOOK_MAX <= MH_BLOB_ADDR + MH_BLOB_MAX,
               "the upscaler hook must lie behind LPZ's routine, inside the free code area");
_Static_assert(MH_STATE_ADDR + sizeof(struct mh_state) <= FSR_PUB_ADDR && FSR_PUB_ADDR + sizeof(struct fsr_pub) <= MH_STATE_ADDR + 0xF00,
               "the hook's block must lie behind LPZ's state, inside the bytes LPZ checks");

#if defined(FSR_HOOK_MEASURE) || defined(FSR_HOOK_MARKER) || defined(FSR_HOOK_COPY) || defined(FSR_HOOK_ACB)
#define FSR_HOOK_CALLS   /* the routine calls apply, publishes only the input block, and the injector follows its pointers */
#endif
static int g_fsr_up;                                              /* the table's entry is ours */
#define FSR_NMV 8
static struct { uint32_t d[8], n; uint64_t last; } g_fsr_mv[FSR_NMV];   /* the different motion vector descriptors seen, and how often */
static int g_fsr_nmv;

#ifdef FSR_HOOK_CALLS
#define FSR_PUB_FIELD(field) (FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, field))
#ifdef FSR_HOOK_MEASURE
static int fsr_stream_epoch(pid_t pid, uint64_t epoch) {
  return kernel_proc_copyin(pid, &epoch, FSR_PUB_FIELD(stream_epoch), sizeof epoch);
}
#endif
#endif

#if defined(FSR_HOOK_CALLS) || defined(FSR_LEAN)
/* Bound each request to a page. SDK v0.43's direct-map fallback can copy past the end of a multi-page request. */
static int fsr_copyout(pid_t pid, uint64_t addr, void *dst, size_t size) {
  uint8_t *p = dst;
  while (size) {
    size_t n = 0x1000 - (addr & 0xfff);
    if (n > size) n = size;
    if (kernel_proc_copyout(pid, addr, p, n)) return -1;
    addr += n; p += n; size -= n;
  }
  return 0;
}
#endif

#ifdef FSR_HOOK_CALLS
static int fsr_address(uint64_t addr, size_t size) {
  return addr >= 0x10000 && addr < 0x800000000000ULL && size <= 0x800000000000ULL - addr;
}

static void fsr_measure_desc(pid_t pid, struct fsr_pub *p) {
  const int inputs[] = {5, 1, 0};             /* motion +0x28, depth +0x08, colour +0x00 */
  const uint32_t offsets[] = {8, 0x28, 0x18};
  for (int i = 0; i < 3; i++) {
    uint64_t ptr = p->in[inputs[i]];
    for (int j = 0; j < 3; j++) {
      uint64_t next = 0;
      if ((ptr & 7) || !fsr_address(ptr, offsets[j] + sizeof next) ||
          fsr_copyout(pid, ptr + offsets[j], &next, sizeof next)) { ptr = 0; break; }
      ptr = next;
    }
    p->desc[i] = 0;
    if (!(ptr & 7) && fsr_address(ptr, sizeof p->words[i]) &&
        !fsr_copyout(pid, ptr, p->words[i], sizeof p->words[i])) p->desc[i] = ptr;
    else memset(p->words[i], 0, sizeof p->words[i]);
  }
}
#endif

#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
/* SOLIZ Lite runtime (ViceFX F7c geometry: 1080p render -> 1440p post chain). The native renderer keeps its
 * persistent arena in the suffix of LPZ's allocation (base + FT.total, fixed by sl_arena_init); the host supplies a
 * CPU shadow of it, uploads it once and later only the 64 KiB uniform page (SL_CB0: the 112-byte constants at 0, the
 * 15 tables at 256 and the 15-pass command list in the page's tail at FSR_SOLIZ_LIST_OFF). The copy block embeds
 * the list inline before restoring the registers. */
#define FSR_SOLIZ_LIST_OFF 0x2000u   /* behind the 15 tables (256 + 15 * 512 = 0x1f00) */
struct fsr_soliz_state {
  struct sl_native n;
  unsigned char *mem;            /* the uploaded arena, as sl_native_init laid it out */
  uint32_t cb_off, cb_size, arena_size;      /* storage[SL_CB0] and the plan's size in the arena shadow */
  uint64_t uniform_va, uniform_va2, list_va;  /* in the game's allocation; page 2 follows the arena, outside its weight storage */
  uint32_t list_words, list[2][SL_LIST_WORDS];   /* per block slot, the list with that page's table and marker addresses */
  uint32_t page_tpatch, page_lpatch;             /* relocated descriptors / list references of page 1 (log) */
  uint64_t ticket, frame;
  int ok, kit, last_try, tries, have, force_reset;
  int fov_valid, retry_at, fail_said, seen_valid, pending_valid, reference;
  float last_fov;
#ifdef FSR_SOLIZ_SYNTH
  uint64_t synth_va;             /* FSR_SOLIZ_SYNTH: the span behind the second uniform page (soliz_native.h) */
  int synth_pan, synth_pan_t;    /* the pan the pages carry; when the trigger file was last read */
#endif
  uint32_t last[4][8];           /* the views the uniform page's tables were built for */
  uint32_t seen[4][8];           /* the descriptors last accepted from the game */
  uint32_t pending[4][8];        /* a changed set waiting for a second, matching read */
};
static struct fsr_soliz_state g_soliz;
#ifdef FSR_SOLIZ_SYNTH
/* FSR_SOLIZ_SYNTH=1: the 14-pass list, whose head writes the game's target itself. rcas_guard (variant 1) resolves against
 * the game's own TAA result of the real scene and would fall back to it wherever the synthetic sky differs. */
#define FSR_SOLIZ_VARIANT 0
#define FSR_SOLIZ_SHARP 0.0f
/* /data/lpz/soliz_synth_pan: an integer, render pixels a frame (0 or 12 for the test); no file: 12 */
static int fsr_soliz_synth_pan(void) {
  int pan = 12;
  FILE *pf = fopen("/data/lpz/soliz_synth_pan", "r");
  if (pf) { if (fscanf(pf, "%d", &pan) != 1 || pan < -256 || pan > 256) pan = 12; fclose(pf); }
  return pan;
}
#else
#define FSR_SOLIZ_VARIANT 1
#define FSR_SOLIZ_SHARP 0.65f
#endif
#endif

#ifdef FSR_HOOK_MARKER
#define FSR_MK_FIELD(field) (FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, mk.field))
static int fsr_mk_put(pid_t pid, uint64_t addr, uint64_t v, size_t size) { return kernel_proc_copyin(pid, &v, addr, size); }
/* unarmed, no area: the routine is the default's pass-through jump; the kill switch is cleared, n is kept */
static int fsr_mk_reset(pid_t pid) {
  return fsr_mk_put(pid, FSR_MK_FIELD(armed), 0, 4) || fsr_mk_put(pid, FSR_MK_FIELD(va), 0, 8) ||
         fsr_mk_put(pid, FSR_MK_FIELD(area), 0, 8) || fsr_mk_put(pid, FSR_MK_FIELD(kill), 0, 4);
}
/* kill switch: from the next call on the routine jumps to apply as the default does; armed and the area go too */
static void fsr_mk_kill(pid_t pid, FILE *f, const char *why) {
  int rc = fsr_mk_put(pid, FSR_MK_FIELD(kill), 1, 4);
  rc |= fsr_mk_put(pid, FSR_MK_FIELD(armed), 0, 4);
  rc |= fsr_mk_put(pid, FSR_MK_FIELD(va), 0, 8);
  fprintf(f, "fsr: marker: kill switch set (%s)%s\n", why, rc ? ": a write FAILED" : "");
}
#endif
#ifdef FSR_HOOK_COPY
#define FSR_CP_FIELD(field) (FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, cp.field))
static int fsr_cp_put(pid_t pid, uint64_t addr, uint64_t v, size_t size) { return kernel_proc_copyin(pid, &v, addr, size); }
/* unarmed, no area: the routine is the default's pass-through jump; the kill switch is cleared, n is kept */
static int fsr_cp_reset(pid_t pid) {
  return fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4) || fsr_cp_put(pid, FSR_CP_FIELD(va), 0, 8) || fsr_cp_put(pid, FSR_CP_FIELD(cap), 0, 4) ||
         fsr_cp_put(pid, FSR_CP_FIELD(ctl), 0, 8) || fsr_cp_put(pid, FSR_CP_FIELD(kill), 0, 4) ||
         fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb), 0, 8) || fsr_cp_put(pid, FSR_CP_FIELD(soliz_reset), 0, 4) ||
         fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb) + 8, 0, 8);
}
/* kill switch: from the next call on the routine jumps to apply as the default does; armed and the area go too */
static void fsr_cp_kill(pid_t pid, FILE *f, const char *why) {
  int rc = fsr_cp_put(pid, FSR_CP_FIELD(kill), 1, 4);
  rc |= fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4);
  rc |= fsr_cp_put(pid, FSR_CP_FIELD(va), 0, 8);
  rc |= fsr_cp_put(pid, FSR_CP_FIELD(cap), 0, 4);
  rc |= fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb), 0, 8);
  rc |= fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb) + 8, 0, 8);
  fprintf(f, "fsr: copy: kill switch set (%s)%s\n", why, rc ? ": a write FAILED" : "");
}
#endif
#ifdef FSR_HOOK_ACB
#define FSR_AC_FIELD(field) (FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, ac.field))
static int fsr_ac_put(pid_t pid, uint64_t addr, uint64_t v, size_t size) { return kernel_proc_copyin(pid, &v, addr, size); }
/* unarmed, no allocation: the routine is the default's pass-through jump; the kill switch is cleared, n is kept */
static int fsr_ac_reset(pid_t pid) {
  return fsr_ac_put(pid, FSR_AC_FIELD(armed), 0, 4) || fsr_ac_put(pid, FSR_AC_FIELD(va), 0, 8) ||
         fsr_ac_put(pid, FSR_AC_FIELD(ib), 0, 8) || fsr_ac_put(pid, FSR_AC_FIELD(kill), 0, 4);
}
/* kill switch: from the next call on the routine jumps to apply as the default does; the arm and the allocation go too */
static void fsr_ac_kill(pid_t pid, FILE *f, const char *why) {
  int rc = fsr_ac_put(pid, FSR_AC_FIELD(kill), 1, 4);
  rc |= fsr_ac_put(pid, FSR_AC_FIELD(armed), 0, 4);
  rc |= fsr_ac_put(pid, FSR_AC_FIELD(va), 0, 8);
  fprintf(f, "fsr: acb: kill switch set (%s)%s\n", why, rc ? ": a write FAILED" : "");
}
#endif

static uint64_t fsr_dbase(const uint32_t *d) { return ((uint64_t)d[0] << 8) | ((uint64_t)(d[1] & 0xff) << 40); }
static void fsr_dlog(FILE *f, const char *what, uint64_t where, const uint32_t *d) {
  fprintf(f, "  fsr: %s: descriptor at %#lx, base %#lx %ux%u format %u sw %u, words %08x %08x %08x %08x %08x %08x %08x %08x\n", what, where,
          fsr_dbase(d), ((d[2] & 0x3fff) << 2 | d[1] >> 30) + 1, ((d[2] >> 14) & 0x3fff) + 1, (d[1] >> 20) & 0x1ff, (d[3] >> 20) & 0x1f,
          d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7]);
}
static float fsr_f(uint64_t q, int hi) { uint32_t u = (uint32_t)(hi ? q >> 32 : q); float v; memcpy(&v, &u, 4); return v; }

/* a copy of the routine's block that it was not writing meanwhile */
static int fsr_up_read(pid_t pid, struct fsr_pub *p) {
  for (int i = 0; i < 16; i++) {
    uint64_t again = 0;
#ifdef FSR_HOOK_CALLS
    uint64_t before;
    if (kernel_proc_copyout(pid, FSR_PUB_FIELD(seq), &before, sizeof before)) return 0;
#endif
    if (kernel_proc_copyout(pid, FSR_PUB_ADDR, p, sizeof *p) || kernel_proc_copyout(pid, FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, seq), &again, 8)) return 0;
#ifdef FSR_HOOK_CALLS
    if (before == p->seq && !(p->seq & 1) && again == p->seq) return p->magic == FSR_PUB_MAGIC;
#else
    if (!(p->seq & 1) && again == p->seq) return p->magic == FSR_PUB_MAGIC;
#endif
    usleep(200);
  }
  return 0;
}

static void fsr_up_install(pid_t pid, FILE *f) {
  uint64_t active = kernel_proc_getlong(pid, FSR_UP_ACTIVE), table = kernel_proc_getlong(pid, FSR_UP_OBJECT), entry = kernel_proc_getlong(pid, FSR_UP_SLOT);
  uint64_t atable = active >= 0x10000 && !(active & 7) && active < 0x800000000000ULL ? (uint64_t)kernel_proc_getlong(pid, active) : 0;
  fprintf(f, "fsr: upscaler: active object %#lx (%s) with table %#lx; the fallback's table %#lx (the build expects %#llx), its apply entry %#lx (the game's routine: %#llx, ours: %#llx)\n",
          active, active == FSR_UP_OBJECT ? "the fallback" : "NOT the fallback", atable, table, FSR_UP_VTABLE, entry, FSR_UP_APPLY, FSR_HOOK_ADDR);
  if (entry != FSR_UP_APPLY && entry != FSR_HOOK_ADDR) { fprintf(f, "fsr: upscaler hook not installed: the table's entry is not the routine of the game version this was written for\n"); return; }
  if (active != FSR_UP_OBJECT) { fprintf(f, "fsr: upscaler hook not installed: the game does not use the fallback upscaler here, so that entry is never called\n"); return; }
#ifdef FSR_HOOK_CALLS
  if (table != FSR_UP_VTABLE) { fprintf(f, "fsr: upscaler hook not installed: the fallback's table is not the expected table\n"); return; }
#endif
  static uint8_t was[FSR_HOOK_MAX], back[sizeof UPHOOK]; struct fsr_pub pub; int used = 0, own;
  if (kernel_proc_copyout(pid, FSR_HOOK_ADDR, was, sizeof was) || kernel_proc_copyout(pid, FSR_PUB_ADDR, &pub, sizeof pub)) { fprintf(f, "fsr: upscaler hook not installed: its areas cannot be read\n"); return; }
  own = !memcmp(was, UPHOOK, sizeof UPHOOK);
  for (int area = 0; area < 2; area++) {                         /* 0: the code, behind our own routine if it is there; 1: the block */
    const uint8_t *m = area ? (const uint8_t *)&pub : was; size_t from = area ? 0 : own ? sizeof UPHOOK : 0, to = area ? sizeof pub : sizeof was, nz = 0, at = 0;
    if (area && pub.magic == FSR_PUB_MAGIC) continue;
    for (size_t j = to; j-- > from;) if (m[j]) { nz++; at = j; }
    if (!nz) continue;
    used = 1;
    fprintf(f, "fsr: the %s area at %#llx is not free: %zu bytes of %zu are not zero, the first at +%#zx:", area ? "data" : "code", area ? FSR_PUB_ADDR : FSR_HOOK_ADDR, nz, to - from, at);
    for (size_t j = at; j < to && j < at + 32; j++) fprintf(f, " %02x", m[j]);
    fprintf(f, "\n");
  }
  if (used || (entry == FSR_HOOK_ADDR && !own)) { fprintf(f, "fsr: upscaler hook not installed: its code or data area holds something else\n"); return; }
  if (entry == FSR_HOOK_ADDR) {
#ifdef FSR_HOOK_MEASURE
    if (fsr_stream_epoch(pid, 0)) {
      fprintf(f, "fsr: upscaler hook already there but context sampling cannot be disabled\n"); return;
    }
#endif
#ifdef FSR_HOOK_MARKER
    if (fsr_mk_reset(pid)) { fprintf(f, "fsr: upscaler hook already there but its marker could not be disarmed\n"); return; }
#endif
#ifdef FSR_HOOK_COPY
    if (fsr_cp_reset(pid)) { fprintf(f, "fsr: upscaler hook already there but its copy could not be disarmed\n"); return; }
#endif
#ifdef FSR_HOOK_ACB
    if (fsr_ac_reset(pid)) { fprintf(f, "fsr: upscaler hook already there but its ACB submission could not be disarmed\n"); return; }
#endif
    g_fsr_up = 1; fprintf(f, "fsr: upscaler hook already there from an earlier start\n"); return;
  }
  memset(&pub, 0, sizeof pub); pub.magic = FSR_PUB_MAGIC;
  if (kernel_proc_copyin(pid, &pub, FSR_PUB_ADDR, sizeof pub)) { fprintf(f, "fsr: upscaler hook not installed: its data area cannot be written\n"); return; }
  int rc = own ? 0 : write_code(pid, FSR_HOOK_ADDR, UPHOOK, sizeof UPHOOK);
  if (rc || kernel_proc_copyout(pid, FSR_HOOK_ADDR, back, sizeof back) || memcmp(back, UPHOOK, sizeof back)) { fprintf(f, "fsr: upscaler hook not installed: writing the routine failed (rc=%d)\n", rc); return; }
  /* once more, right before the write: the entry still holds the game's routine */
  if ((uint64_t)kernel_proc_getlong(pid, FSR_UP_SLOT) != FSR_UP_APPLY) { fprintf(f, "fsr: upscaler hook not installed: the table's entry changed\n"); return; }
  uint64_t mine = FSR_HOOK_ADDR;
  rc = write_code(pid, FSR_UP_SLOT, &mine, 8);
  entry = kernel_proc_getlong(pid, FSR_UP_SLOT);
  g_fsr_up = entry == FSR_HOOK_ADDR;
  fprintf(f, "fsr: upscaler hook: %zu bytes at %#llx, entry rc=%d, now %#lx: %s\n", sizeof UPHOOK, FSR_HOOK_ADDR, rc, entry, g_fsr_up ? "installed" : "NOT installed");
}

#ifdef FSR_HOOK_ACB
static void fsr_ac_session_end(FILE *f);   /* the ladder's summary when LPZ ends in its midst (below) */
#endif
static void fsr_up_remove(pid_t pid, FILE *f) {
  if (!g_fsr_up) return;
#ifdef FSR_HOOK_MEASURE
  if (fsr_stream_epoch(pid, 0)) fprintf(f, "fsr: stream: context sampling could not be disabled\n");
#endif
#ifdef FSR_HOOK_MARKER
  fsr_mk_kill(pid, f, "LPZ ends");
#endif
#ifdef FSR_HOOK_COPY
  fsr_cp_kill(pid, f, "LPZ ends");
#endif
#ifdef FSR_HOOK_ACB
  fsr_ac_kill(pid, f, "LPZ ends");
  fsr_ac_session_end(f);
#endif
  uint64_t entry = kernel_proc_getlong(pid, FSR_UP_SLOT), orig = FSR_UP_APPLY; int rc = -2;
  if (entry == FSR_HOOK_ADDR) rc = write_code(pid, FSR_UP_SLOT, &orig, 8);
  fprintf(f, "fsr: upscaler hook removed: entry was %#lx, rc=%d, now %#lx\n", entry, rc, (uint64_t)kernel_proc_getlong(pid, FSR_UP_SLOT));
  g_fsr_up = 0;
}

/* ---- the menu while a watch holds the injector's main loop (FSR_MENU_IDLE, set by main.c) ----
 * The main loop reads the controller 100 times a second and then does its once-a-second work; a watch in that work
 * (fsr_up_watch 0.7 s, a stage of the copy's ladder 1.5 to 3 s) left the menu deaf for that long: a press inside it was
 * lost, and during the ladder that was a third of the first minute. The watches' poll loops call fsr_menu_idle, which
 * ticks the menu every 10 ms as the main loop does. A poll of the copy's watch must not come a flip late (an append
 * whose tag is overwritten unseen counts as not executed: the kill switch), so the tick writes no log line and
 * menu_logic.h puts off the settings file and the toast (g_menu_defer); what is left are a few small writes into the
 * game's state and the menu's text. fsr_menu_pay does what was put off, after the watch's last poll. */
#ifdef FSR_MENU_IDLE
static int g_fsr_menu_live;                            /* set when the main loop begins: before it there is no menu */
static void fsr_menu_idle(pid_t pid) {
  static uint64_t last;
  if (!g_fsr_menu_live) return;
  struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
  uint64_t now = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;   /* the main loop's clock for menu_tick */
  if (now - last < 10) return;
  last = now;
  uint32_t b = 0;
#ifdef FSR_LPZ13
  if (lpz_pad_read(pid, &b)) return;                   /* the buttons and, with the menu open, the taps since (menu_logic.h) */
#else
  if (kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, pad_buttons), &b, 4)) return;
#endif
  int open = g_menu_open, fg = g_set.fg;
  g_menu_defer = 1; menu_tick(pid, b, now, 0); g_menu_defer = 0;
  if (open != g_menu_open || fg != g_set.fg) g_menu_owed |= 4;
}
static void fsr_menu_pay(FILE *f) {
  if (!g_menu_owed) return;
  int owed = g_menu_owed; g_menu_owed = 0;
  if (owed & 1) settings_save();
  if (owed & 2) notify(g_set.fg ? FG_NAME ": frame generation ON" : FG_NAME ": frame generation OFF");
#ifdef FSR_RES_TOGGLE
  if (owed & 8) notify(fsr_res_toast());               /* FSR_RES_PCT=toggle: the render resolution chosen in the menu */
#define FSR_OWED_TOAST 10
#else
#define FSR_OWED_TOAST 2
#endif
  fprintf(f, "menu: used while a watch held the loop: now %s, frame gen %d%s%s\n", g_menu_open ? "open" : "closed", g_set.fg,
          owed & 1 ? ", settings saved" : "", owed & FSR_OWED_TOAST ? ", toast sent" : "");
}
#else
#define fsr_menu_idle(pid) ((void)0)
#define fsr_menu_pay(f) ((void)0)
#endif
/* A second handle on the injector's log, fully buffered (main.c opens both for appending): a stage of the copy's
 * ladder writes 40 to 120 lines, and every line on the unbuffered handle is a write to the disk while the main loop,
 * and with it the menu, stands. The stage writes here; fsr_copy_tick flushes it before the other handle writes again
 * (g_fsr_blog, with the automatic arming further down). */

/* Watches the routine's block for `ms` milliseconds and notes every call it sees: which motion vector descriptors
 * the game uses (one, or several in turn), and with `verbose` the depth and colour descriptors and the numbers of
 * the input block. Then sets the references for the sequence. Returns the number of calls in that time. */
static int fsr_up_watch(pid_t pid, FILE *f, int ms, int verbose) {
  if (!g_fsr_up) return 0;
  struct fsr_pub p, first, lastp; uint64_t seen = 0, c0 = 0, flips0 = 0, flips1 = 0; int got = 0, n = 0; char order[72]; int no = 0;
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &flips0, 8);
  struct timespec t0, tn; clock_gettime(CLOCK_MONOTONIC, &t0);
  for (;;) {
#ifdef FSR_HOOK_CALLS
    int readable = fsr_up_read(pid, &p);
    if (readable && p.calls && (!got || p.calls != seen)) {
      uint64_t again;
      fsr_measure_desc(pid, &p);
      readable = !kernel_proc_copyout(pid, FSR_PUB_FIELD(seq), &again, sizeof again) && again == p.seq;
    }
    if (readable && p.calls && (!got || p.calls != seen)) {
#else
    if (fsr_up_read(pid, &p) && p.calls && (!got || p.calls != seen)) {
#endif
      if (!got) { first = p; c0 = p.calls; got = 1; }
      seen = p.calls; lastp = p; n++;
      int q; for (q = 0; q < g_fsr_nmv; q++) if (!memcmp(g_fsr_mv[q].d, p.words[0], 32)) break;
      if (q == g_fsr_nmv && g_fsr_nmv < FSR_NMV) { memcpy(g_fsr_mv[q].d, p.words[0], 32); g_fsr_mv[q].n = 0; g_fsr_nmv++; }
      if (q < g_fsr_nmv) { g_fsr_mv[q].n++; g_fsr_mv[q].last = p.calls; }
      if (no < (int)sizeof order - 1) order[no++] = q < g_fsr_nmv ? (char)('0' + q) : '?';
    }
    clock_gettime(CLOCK_MONOTONIC, &tn);
    if ((tn.tv_sec - t0.tv_sec) * 1000 + (tn.tv_nsec - t0.tv_nsec) / 1000000 >= ms || FSR_GAME_HELD(pid)) break;
    fsr_menu_idle(pid);
    usleep(1500);
  }
  fsr_menu_pay(f);
  order[no] = 0;
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &flips1, 8);
  if (!got) { fprintf(f, "  fsr: upscaler hook: no call in %d ms (%lu flips)\n", ms, (unsigned long)(flips1 - flips0)); return 0; }
  fprintf(f, "  fsr: upscaler hook: %lu calls and %lu flips in %d ms (%d seen); motion vector descriptors in the order seen: %s\n",
          (unsigned long)(seen - c0 + 1), (unsigned long)(flips1 - flips0), ms, n, order);
  for (int q = 0; q < g_fsr_nmv; q++) { char nm[40]; snprintf(nm, sizeof nm, "motion vectors #%d (x%u)", q, g_fsr_mv[q].n); fsr_dlog(f, nm, 0, g_fsr_mv[q].d); }
  if (verbose) {
    fsr_dlog(f, "motion vectors, last call", lastp.desc[0], lastp.words[0]);
    fsr_dlog(f, "depth, last call", lastp.desc[1], lastp.words[1]);
    fsr_dlog(f, "colour, last call", lastp.desc[2], lastp.words[2]);
    fprintf(f, "  fsr: depth and colour between the first and the last call: %s, %s\n", memcmp(first.words[1], lastp.words[1], 32) ? "CHANGED" : "same",
            memcmp(first.words[2], lastp.words[2], 32) ? "CHANGED" : "same");
    for (int k = 0; k < 2; k++) { const struct fsr_pub *x = k ? &lastp : &first;
      fprintf(f, "  fsr: call %lu: frame time %.3f ms, reset %u, near %g, far %g, fov %g, +0x4c %g, +0x50 %g, +0x54 %g, +0x58 %g, +0x5c %g; arguments %#lx %#lx %#lx %#lx %#lx %#lx\n",
              (unsigned long)x->calls, fsr_f(x->in[7], 0), (unsigned)((x->in[7] >> 40) & 0xff), fsr_f(x->in[8], 0), fsr_f(x->in[8], 1), fsr_f(x->in[9], 0), fsr_f(x->in[9], 1),
              fsr_f(x->in[10], 0), fsr_f(x->in[10], 1), fsr_f(x->in[11], 0), fsr_f(x->in[11], 1), x->arg[0], x->arg[1], x->arg[2], x->arg[3], x->arg[4], x->arg[5]);
      fprintf(f, "  fsr:   input block:"); for (int i = 0; i < 22; i++) fprintf(f, " %016lx", x->in[i]); fprintf(f, "\n"); }
  }
  /* the references: -44 the motion vector descriptor seen most, -46 and -47 the next two, -45 the depth */
  int best[3] = {-1, -1, -1};
  for (int r = 0; r < 3; r++) for (int q = 0; q < g_fsr_nmv; q++) {
    if (q == best[0] || q == best[1]) continue;
    if (best[r] < 0 || g_fsr_mv[q].n > g_fsr_mv[best[r]].n) best[r] = q; }
  memset(g_fsr_hook, 0, sizeof g_fsr_hook);
  for (int r = 0; r < 3; r++) if (best[r] >= 0) memcpy(g_fsr_hook[r ? r + 1 : 0], g_fsr_mv[best[r]].d, 32);
  memcpy(g_fsr_hook[1], lastp.words[1], 32);
  for (int r = 0; r < 4; r++) if (((g_fsr_hook[r][3] >> 28) & 15) != 9) memset(g_fsr_hook[r], 0, 32);   /* not an image descriptor: leave the reference empty */
  return n;
}

#ifdef FSR_HOOK_MEASURE
/* /data/lpz/fsr_stream learns worker addresses from raw TLS, then measures their command buffers. */
static int fsr_ctx_read(pid_t pid, uint64_t addr, void *dst, size_t size) {
  if (!fsr_address(addr, size)) return 0;
  for (size_t checked = 0; checked < size;) {
    uint64_t at = addr + checked;
    size_t n = 0x1000 - (at & 0xfff);
    if (n > size - checked) n = size - checked;
    int prot = kernel_get_vmem_protection(pid, at, n);
    if (prot < 0 || !(prot & PROT_READ)) return 0;
    checked += n;
  }
  return !fsr_copyout(pid, addr, dst, size);
}

static int fsr_valid_chunk(const uint64_t *cb) {
  return ((cb[0] | cb[1] | cb[2] | cb[3]) & 3) == 0 && fsr_address(cb[0], 1) && fsr_address(cb[1], 0) &&
         cb[0] < cb[1] && cb[0] <= cb[2] && cb[2] <= cb[3] && cb[3] <= cb[1];
}

static const char *fsr_verify_context(pid_t pid, uint64_t ctx) {
  if ((ctx & 7) || !fsr_address(ctx, FSR_CTX_FLAGS + 8)) return "invalid or unaligned context address";
  uint64_t cb[7], flags;
  uint32_t kicks;
  if (!fsr_ctx_read(pid, ctx + FSR_CTX_CB, cb, sizeof cb)) return "command buffer fields are unreadable";
  if (cb[4] != FSR_CTX_GROW) return "live command buffer has an unexpected grow routine";
  if (cb[5] != ctx) return "live command buffer's grow argument does not point back to this context";
  if (!fsr_valid_chunk(cb)) return "live chunk bounds or cursors are invalid";
  if ((uint32_t)cb[6] > (cb[1] - cb[0]) / 4) return "reserved dwords exceed chunk size";
  if (!fsr_ctx_read(pid, ctx + FSR_CTX_KICKS, &kicks, sizeof kicks)) return "kick counter is unreadable";
  if (!fsr_ctx_read(pid, ctx + FSR_CTX_FLAGS, &flags, sizeof flags)) return "flags are unreadable";
  return NULL;
}

static const char *fsr_flip_context(pid_t pid, const struct mh_state *s, uint64_t *ctx) {
  if (!s->cb_dumped) return "LPZ has not yet recorded the flip's command buffer";
  *ctx = s->cb_dump[5];
  if (s->cb_dump[4] != FSR_CTX_GROW) return "unexpected grow routine in the flip's command buffer";
  return fsr_verify_context(pid, *ctx);
}

static int fsr_side_valid(const struct fsr_side *s) { return s->ctx && s->owner == s->ctx; }

static void fsr_call_log(FILE *f, const char *what, const struct fsr_call *c) {
  const struct fsr_side *a = &c->s[0], *b = &c->s[1];
  fprintf(f, "  fsr: %s: TLS context %#lx -> %#lx\n", what, a->ctx, b->ctx);
  for (int i = 0; i < 2; i++) {
    const struct fsr_side *s = &c->s[i];
    const char *side = i ? "after" : "before";
    if (!fsr_side_valid(s)) {
      fprintf(f, "  fsr:   %s: no verified snapshot (recorded grow argument %#lx)\n", side, s->owner);
      continue;
    }
    fprintf(f, "  fsr:   %s: flags +0x1e6a0 %#lx (bit 0 %u), kicks %u, reserved dwords %u, bottom %#lx, top %#lx, up %#lx, down %#lx\n",
            side, s->flags, (unsigned)(s->flags & 1), (uint32_t)s->kr, (uint32_t)(s->kr >> 32), s->cb[0], s->cb[1], s->cb[2], s->cb[3]);
  }
}
static const char *fsr_pm4(uint32_t op) {                        /* opcode numbers as in Mesa's src/amd/common/sid.h */
  switch (op) {
  case 0x10: return "NOP";            case 0x15: return "DISPATCH_DIRECT"; case 0x16: return "DISPATCH_INDIRECT"; case 0x1e: return "ATOMIC_MEM";
  case 0x22: return "COND_EXEC";      case 0x37: return "WRITE_DATA";      case 0x3c: return "WAIT_REG_MEM";      case 0x3f: return "INDIRECT_BUFFER";
  case 0x40: return "COPY_DATA";      case 0x42: return "PFP_SYNC_ME";     case 0x46: return "EVENT_WRITE";       case 0x49: return "RELEASE_MEM";
  case 0x50: return "DMA_DATA";       case 0x58: return "ACQUIRE_MEM";     case 0x59: return "REWIND";            case 0x5f: return "LOAD_SH_REG";
  case 0x63: return "LOAD_SH_REG_INDEX"; case 0x69: return "SET_CONTEXT_REG"; case 0x76: return "SET_SH_REG";     case 0x79: return "SET_UCONFIG_REG";
  case 0x9b: return "SET_SH_REG_INDEX";
  default: return "?"; }
}
/* the dwords one call recorded, in hex, then walked as PM4 packets from the first */
static void fsr_words_log(FILE *f, const uint32_t *w, uint32_t got, uint64_t n) {
  for (uint32_t i = 0; i < got; i += 8) {
    fprintf(f, "  fsr:   [%3u]", i); for (uint32_t j = i; j < got && j < i + 8; j++) fprintf(f, " %08x", w[j]); fprintf(f, "\n"); }
  uint32_t i = 0;
  while (i < got) {
    uint32_t h = w[i], type = h >> 30;
    if (h == 0xffff1000u || type == 2) { fprintf(f, "  fsr:   @%u %s (1 dword)\n", i, type == 2 ? "type-2 filler" : "NOP (header only)"); i++; continue; }
    if (type != 3) { fprintf(f, "  fsr:   @%u %08x is no type-3 header: walk stopped\n", i, h); return; }
    uint32_t count = (h >> 16) & 0x3fff, op = (h >> 8) & 0xff, len = count + 2;
    fprintf(f, "  fsr:   @%u PKT3 %s (%#04x), count %u, %u dwords%s:", i, fsr_pm4(op), op, count, len, h & 1 ? ", predicated" : "");
    for (uint32_t j = i + 1; j < got && j < i + len && j < i + 7; j++) fprintf(f, " %08x", w[j]);
    if ((op == 0x76 || op == 0x9b) && i + 1 < got && len >= 3) {
      uint32_t reg = 0xb000u + 4u * (w[i + 1] & 0xffffu);
      fprintf(f, "  (registers %#x..%#x)", reg, reg + 4 * (len - 3));
    }
    fprintf(f, "%s\n", len > 7 ? " ..." : "");
    if (i + len > got) { fprintf(f, "  fsr:   the packet runs past the %u dwords copied (%lu recorded)\n", got, n); return; }
    i += len;
  }
  fprintf(f, "  fsr:   %u dwords walked, %s\n", i, got < n ? "the copy ends there (more were recorded)" : "all that were recorded");
}
enum fsr_stream_result { STREAM_OK, STREAM_CTX, STREAM_UNVERIFIED, STREAM_OWNER, STREAM_KICK, STREAM_CHUNK, STREAM_PTR,
                         STREAM_EMPTY, STREAM_READ, STREAM_RACE, STREAM_RESULTS };
static const char *const fsr_stream_reason[] = {
  [STREAM_CTX] = "TLS context changed during apply",
  [STREAM_UNVERIFIED] = "TLS context is outside the verified worker set",
  [STREAM_OWNER] = "before or after snapshot lacks a matching live grow routine and argument",
  [STREAM_KICK] = "kick counter changed during apply",
  [STREAM_CHUNK] = "chunk bounds changed during apply",
  [STREAM_PTR] = "command buffer pointers are unaligned or outside [bottom, top], or up moved backward",
  [STREAM_EMPTY] = "apply appended no dwords",
  [STREAM_READ] = "command words could not be read",
  [STREAM_RACE] = "command words or hook publication changed during copyout",
};

static size_t fsr_context_index(const uint64_t *set, size_t count, uint64_t ctx) {
  size_t i = 0;
  while (i < count && set[i] != ctx) i++;
  return i;
}

static enum fsr_stream_result fsr_stream_span(const struct fsr_call *c, const uint64_t *allowed, size_t nallowed) {
  const struct fsr_side *a = &c->s[0], *b = &c->s[1];
  if (a->ctx != b->ctx) return STREAM_CTX;
  if (fsr_context_index(allowed, nallowed, a->ctx) == nallowed) return STREAM_UNVERIFIED;
  if (!fsr_side_valid(a) || !fsr_side_valid(b)) return STREAM_OWNER;
  if ((uint32_t)a->kr != (uint32_t)b->kr) return STREAM_KICK;
  if (a->cb[0] != b->cb[0] || a->cb[1] != b->cb[1]) return STREAM_CHUNK;
  if (!fsr_valid_chunk(a->cb) || !fsr_valid_chunk(b->cb) || b->cb[2] < a->cb[2]) return STREAM_PTR;
  return a->cb[2] == b->cb[2] ? STREAM_EMPTY : STREAM_OK;
}

struct fsr_stream_dump {
  struct fsr_call call;
  uint32_t seq, got;
  uint64_t total;
  uint32_t words[FSR_DUMP_MAX];
};

static enum fsr_stream_result fsr_stream_copy(pid_t pid, const struct fsr_call *c, uint32_t seq, struct fsr_stream_dump *d) {
  uint64_t start = c->s[0].cb[2], n = (c->s[1].cb[2] - start) / 4;
  uint32_t check[FSR_DUMP_MAX], again, got = n < FSR_DUMP_MAX ? (uint32_t)n : FSR_DUMP_MAX;
  size_t bytes = sizeof check[0] * got;
  if (!fsr_ctx_read(pid, start, d->words, bytes) || !fsr_ctx_read(pid, start, check, bytes) ||
      kernel_proc_copyout(pid, FSR_PUB_FIELD(seq2), &again, sizeof again)) return STREAM_READ;
  if (again != seq || memcmp(d->words, check, bytes)) return STREAM_RACE;
  d->seq = seq; d->call = *c; d->total = n; d->got = got;
  return STREAM_OK;
}

/* A kick seals a chunk through +0x12658 and sends a packet object through the ring at +0x12130. */
#define FSR_RING_HEAD 0x12130u
#define FSR_RING_PACKET 0x12170u
#define FSR_CHUNK_ENTRIES 0x12650u
struct fsr_worker_meta {
  uint64_t ring;
  uint32_t ring_words[4];               /* capacity, two cursors in bytes, packet sequence */
  uint64_t packet, entries[2];
};

static int fsr_worker_meta_read(pid_t pid, uint64_t ctx, struct fsr_worker_meta *m) {
  return fsr_ctx_read(pid, ctx + FSR_RING_HEAD, m, sizeof m->ring + sizeof m->ring_words) &&
         fsr_ctx_read(pid, ctx + FSR_RING_PACKET, &m->packet, sizeof m->packet) &&
         fsr_ctx_read(pid, ctx + FSR_CHUNK_ENTRIES, m->entries, sizeof m->entries);
}

static void fsr_worker_log(pid_t pid, FILE *f, uint64_t ctx) {
  struct fsr_worker_meta m, again;
  uint64_t entry[2], check[2];
  if (!fsr_worker_meta_read(pid, ctx, &m)) {
    fprintf(f, "fsr: worker ring %#lx: metadata unreadable\n", ctx); return;
  }
  int have_entry = !(m.entries[1] & 7) && fsr_ctx_read(pid, m.entries[1], entry, sizeof entry) &&
                   fsr_ctx_read(pid, m.entries[1], check, sizeof check) && !memcmp(entry, check, sizeof entry);
  if (!fsr_worker_meta_read(pid, ctx, &again) || memcmp(&m, &again, sizeof m)) {
    fprintf(f, "fsr: worker ring %#lx: metadata changed or became unreadable\n", ctx); return;
  }
  fprintf(f, "fsr: worker ring %#lx: +0x12130 base %#lx, +0x12138/3c/40/44 %#x %#x %#x %#x, +0x12170 packet %#lx, +0x12650/58 entries %#lx %#lx\n",
          ctx, m.ring, m.ring_words[0], m.ring_words[1], m.ring_words[2], m.ring_words[3], m.packet, m.entries[0], m.entries[1]);
  if (have_entry) fprintf(f, "fsr: worker chunk entry +0x12658: bottom %#lx, %u dwords\n", entry[0], (uint32_t)entry[1]);
  else fprintf(f, "fsr: worker chunk entry +0x12658: unavailable or changing\n");
}

#define FSR_FLIP_MAX 32768u             /* at most 128 KiB from the current chunk's beginning */
#define FSR_IB_EXAMPLES 8u
struct fsr_ib_summary {
  uint32_t walked, count, matches, covers_apply;
  uint64_t targets[FSR_IB_EXAMPLES], first_match;
};

static struct fsr_ib_summary fsr_flip_ibs(const uint32_t *words, uint32_t got, const struct fsr_call *worker) {
  struct fsr_ib_summary r = {0};
  const uint64_t *a = worker->s[0].cb, *b = worker->s[1].cb;
  while (r.walked < got) {
    const uint32_t *w = words + r.walked;
    uint32_t h = w[0], type = h >> 30;
    if (h == 0xffff1000u || type == 2) { r.walked++; continue; }
    if (type != 3) break;
    uint32_t len = ((h >> 16) & 0x3fff) + 2;
    if (len > got - r.walked) break;
    if (((h >> 8) & 0xff) == 0x3f && len == 4) {
      uint64_t target = ((uint64_t)(w[2] & 0xffffu) << 32) | (w[1] & ~3u);
      if (r.count < FSR_IB_EXAMPLES) r.targets[r.count] = target;
      r.count++;
      if (target >= a[0] && target < a[1]) {
        if (!r.matches++) r.first_match = target;
        if (target <= a[2] && target + 4ull * (w[3] & 0xfffffu) >= b[2]) r.covers_apply++;
      }
    }
    r.walked += len;
  }
  return r;
}

static uint64_t fsr_flip_count_addr(void) { return MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls); }

/* The flip's one-time cb_dump identifies its context. Inspect the live prefix near the next observed
 * flip; the CPU counter and double read reject obvious races, but do not tag the frame or submission. */
static void fsr_flip_probe(pid_t pid, FILE *f, uint64_t ctx, uint64_t at_call, uint64_t at_scan,
                           uint32_t seq, const struct fsr_call *worker) {
  uint64_t cb[6], again[6], count;
  uint64_t addr = ctx + FSR_CTX_CB;
  fprintf(f, "fsr: flip IB scan: worker %#lx call %u, CPU flips at worker sample %lu -> at scan %lu\n",
          worker->s[0].ctx, seq / 2, at_call, at_scan);
  if (!fsr_ctx_read(pid, addr, cb, sizeof cb) || cb[4] != FSR_CTX_GROW || cb[5] != ctx || !fsr_valid_chunk(cb)) {
    fprintf(f, "fsr: flip IB scan: live command buffer unreadable or invalid\n"); return;
  }
  uint64_t total = (cb[2] - cb[0]) / 4;
  uint32_t got = total < FSR_FLIP_MAX ? (uint32_t)total : FSR_FLIP_MAX;
  if (!got) { fprintf(f, "fsr: flip IB scan: live chunk empty\n"); return; }
  static uint32_t words[FSR_FLIP_MAX], check[FSR_FLIP_MAX];
  size_t bytes = got * sizeof words[0];
  if (!fsr_ctx_read(pid, cb[0], words, bytes) || fsr_copyout(pid, cb[0], check, bytes) ||
      !fsr_ctx_read(pid, addr, again, sizeof again) ||
      kernel_proc_copyout(pid, fsr_flip_count_addr(), &count, sizeof count)) {
    fprintf(f, "fsr: flip IB scan: command words or final metadata unreadable\n"); return;
  }
  if (count != at_scan || memcmp(cb, again, sizeof cb) || memcmp(words, check, bytes)) {
    fprintf(f, "fsr: flip IB scan: live chunk or flip count changed during copyout\n"); return;
  }
  struct fsr_ib_summary r = fsr_flip_ibs(words, got, worker);
  fprintf(f, "fsr: flip IB scan: live bottom %#lx, up %#lx, walked %u of %u copied (%lu live) dwords; %u direct IBs, %u target the worker chunk, %u cover the apply span\n",
          cb[0], cb[2], r.walked, got, total, r.count, r.matches, r.covers_apply);
  fprintf(f, "fsr: flip IB scan: worker chunk [%#lx, %#lx), first match %#lx, first IB targets:",
          worker->s[0].cb[0], worker->s[0].cb[1], r.first_match);
  for (uint32_t i = 0; i < r.count && i < FSR_IB_EXAMPLES; i++) fprintf(f, " %#lx", r.targets[i]);
  fprintf(f, "\n");
}

/* Read only fresh, complete publications. The hook keeps recording raw TLS while the gate is closed. */
static int fsr_stream_sample(pid_t pid, uint32_t *seq, struct fsr_call *call) {
  uint32_t before, after;
  if (kernel_proc_copyout(pid, FSR_PUB_FIELD(seq2), &before, sizeof before)) return -1;
  if ((before & 1) || before == *seq) return 0;
  if (kernel_proc_copyout(pid, FSR_PUB_FIELD(last), call, sizeof *call) ||
      kernel_proc_copyout(pid, FSR_PUB_FIELD(seq2), &after, sizeof after) || after != before) return -1;
  *seq = before;
  return 1;
}

static int64_t fsr_stream_ms(const struct timespec *start) {
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  return (now.tv_sec - start->tv_sec) * 1000 + (now.tv_nsec - start->tv_nsec) / 1000000;
}

/* The gate is closed during discovery and table replacement. Each nonzero gate value identifies one table. */
static int fsr_publish_contexts(pid_t pid, FILE *f, uint64_t flipctx, const uint64_t *candidates, size_t count,
                                uint64_t allowed[FSR_CTX_MAX], size_t *nallowed) {
  for (size_t i = 0; i < count; i++) {
    uint64_t ctx = candidates[i];
    const char *why = ctx == flipctx && ctx ? "matches the flip context; worker probe only" :
                      *nallowed == FSR_CTX_MAX ? "verified worker set is full" : fsr_verify_context(pid, ctx);
    if (why) fprintf(f, "fsr: stream: TLS candidate %#lx refused: %s\n", ctx, why);
    else {
      allowed[(*nallowed)++] = ctx;
      fprintf(f, "fsr: stream: worker context %#lx verified (grow %#llx, self argument)\n", ctx, FSR_CTX_GROW);
    }
  }
  if (!*nallowed) return 1;
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  if (kernel_proc_copyin(pid, allowed, FSR_PUB_FIELD(allowed), sizeof(uint64_t) * FSR_CTX_MAX) ||
      fsr_stream_epoch(pid, (uint64_t)now.tv_sec * 1000000000 + now.tv_nsec)) {
    fsr_stream_epoch(pid, 0);
    fprintf(f, "fsr: stream: verified worker set could not be published\n");
    return 0;
  }
  return 1;
}

#define FSR_STREAM_SAMPLES 128u
#define FSR_STREAM_DUMPS 3u
static uint64_t fsr_dumped_workers[FSR_CTX_MAX];            /* selection across requests, never used for verification */
static size_t fsr_ndumped_workers;

static size_t fsr_dump_slot(const struct fsr_stream_dump *dumps, size_t ndumps, uint64_t ctx) {
  size_t replace = FSR_STREAM_DUMPS;
  for (size_t i = 0; i < ndumps; i++) {
    uint64_t worker = dumps[i].call.s[0].ctx;
    if (worker == ctx) return FSR_STREAM_DUMPS;
    if (fsr_context_index(fsr_dumped_workers, fsr_ndumped_workers, worker) < fsr_ndumped_workers) replace = i;
  }
  if (ndumps < FSR_STREAM_DUMPS) return ndumps;
  return fsr_context_index(fsr_dumped_workers, fsr_ndumped_workers, ctx) == fsr_ndumped_workers ? replace : FSR_STREAM_DUMPS;
}

static void fsr_stream_call_log(FILE *f, uint32_t seq, const struct fsr_call *call, enum fsr_stream_result span,
                                enum fsr_stream_result copy) {
  char label[32];
  snprintf(label, sizeof label, "call %u", seq / 2);
  fsr_call_log(f, label, call);
  const struct fsr_side *a = &call->s[0], *b = &call->s[1];
  const char *kick = a->ctx == b->ctx && fsr_side_valid(a) && fsr_side_valid(b) ?
                     ((uint32_t)a->kr != (uint32_t)b->kr ? "yes" : "no") : "unknown";
  if (span == STREAM_OK || span == STREAM_EMPTY)
    fprintf(f, "  fsr:   appended %lu dwords, kick %s\n", (b->cb[2] - a->cb[2]) / 4, kick);
  else fprintf(f, "  fsr:   appended unknown, kick %s: %s\n", kick, fsr_stream_reason[span]);
  if (copy != STREAM_OK) fprintf(f, "  fsr:   PM4 copy refused: %s\n", fsr_stream_reason[copy]);
}

static void fsr_stream(pid_t pid, FILE *f, struct mh_state *s) {
  if (!g_fsr_up) { fprintf(f, "fsr: stream: the upscaler hook is not installed\n"); return; }
  if (s->stage != 5 || s->pipe_kind < 1 || s->pipe_kind > LP_NPIPES || LP_PIPES[s->pipe_kind - 1] != &FT) {
    fprintf(f, "fsr: stream: only with modo=fsrteste running (stage %d, pipe %u)\n", s->stage, s->pipe_kind); return;
  }
  uint32_t seq;
  if (fsr_stream_epoch(pid, 0) || kernel_proc_copyout(pid, FSR_PUB_FIELD(seq2), &seq, sizeof seq)) {
    fprintf(f, "fsr: stream: could not disable context sampling or read the publication\n"); return;
  }
  seq = (seq + 1) & ~1u;
  uint64_t flipctx = 0, allowed[FSR_CTX_MAX] = {0}, candidates[FSR_STREAM_SAMPLES];
  size_t nallowed = 0, ncandidates = 0;
  const char *failure = fsr_flip_context(pid, s, &flipctx);
  fprintf(f, "fsr: stream: flip context %#lx (grow %#lx): %s\n", flipctx, s->cb_dump[4], failure ? failure : "verified");
  fprintf(f, "fsr: stream: discovery for 1000 ms, then measurement for 1000 ms (up to %u verified workers)\n", FSR_CTX_MAX);
  struct timespec t0;
  uint32_t learned = 0, discover_races = 0, overflow = 0;
  clock_gettime(CLOCK_MONOTONIC, &t0);
  do {
    struct fsr_call call;
    int rc = fsr_stream_sample(pid, &seq, &call);
    if (rc < 0) discover_races++;
    if (rc > 0) {
      learned++;
      for (int i = 0; i < 2; i++) {
        uint64_t ctx = call.s[i].ctx;
        if (fsr_context_index(candidates, ncandidates, ctx) == ncandidates) {
          if (ncandidates < FSR_STREAM_SAMPLES) candidates[ncandidates++] = ctx;
          else overflow++;
        }
      }
    }
    usleep(1000);
  } while (fsr_stream_ms(&t0) < 1000);
  fprintf(f, "fsr: stream: discovery: %u calls, %zu distinct TLS values, %u reads failed or raced\n",
          learned, ncandidates, discover_races);
  if (overflow) fprintf(f, "fsr: stream: discovery refused %u further TLS sightings: candidate list full\n", overflow);
  if (!fsr_publish_contexts(pid, f, flipctx, candidates, ncandidates, allowed, &nallowed)) return;
  fprintf(f, "fsr: stream: %zu/%u worker contexts published\n", nallowed, FSR_CTX_MAX);

  static struct fsr_stream_dump dumps[FSR_STREAM_DUMPS];
  static struct {
    struct fsr_call call;
    uint32_t seq;
    enum fsr_stream_result span, copy;
  } rows[FSR_STREAM_SAMPLES];
  size_t ndumps = 0;
  uint32_t start = seq, samples = 0, missed = 0, refused[STREAM_RESULTS] = {0};
  uint64_t flips0 = 0, flips1 = 0, worker_flip = 0;
  int have_flips = !kernel_proc_copyout(pid, fsr_flip_count_addr(), &flips0, sizeof flips0);
  int have_ring = 0, wait_flip = 0, scanned_flip = 0;
  struct fsr_call worker_call;
  uint32_t worker_seq = 0;
  clock_gettime(CLOCK_MONOTONIC, &t0);
  do {
    if (wait_flip) {
      uint64_t count;
      if (!kernel_proc_copyout(pid, fsr_flip_count_addr(), &count, sizeof count) && count != worker_flip) {
        wait_flip = 0;
        if (count - worker_flip == 1) {
          scanned_flip = 1;
          fsr_flip_probe(pid, f, flipctx, worker_flip, count, worker_seq, &worker_call);
        }
      }
    }
    struct fsr_call call;
    int rc = fsr_stream_sample(pid, &seq, &call);
    if (rc < 0) missed++;
    if (rc > 0) {
      enum fsr_stream_result span = fsr_stream_span(&call, allowed, nallowed), copy = STREAM_OK;
      if (!have_ring && fsr_side_valid(&call.s[1])) {
        fsr_worker_log(pid, f, call.s[1].ctx);
        have_ring = 1;
      }
      if (span == STREAM_OK) {
        if (!failure && !wait_flip && !scanned_flip &&
            !kernel_proc_copyout(pid, fsr_flip_count_addr(), &worker_flip, sizeof worker_flip)) {
          worker_call = call;
          worker_seq = seq;
          wait_flip = 1;
        }
        size_t slot = fsr_dump_slot(dumps, ndumps, call.s[0].ctx);
        if (slot < FSR_STREAM_DUMPS) {
          struct fsr_stream_dump d = {0};
          copy = fsr_stream_copy(pid, &call, seq, &d);
          if (copy == STREAM_OK) {
            dumps[slot] = d;
            if (slot == ndumps) ndumps++;
          }
        }
      }
      if (samples < FSR_STREAM_SAMPLES) rows[samples] = (__typeof__(rows[0])){call, seq, span, copy};
      samples++;
      refused[span == STREAM_OK ? copy : span]++;
    }
    usleep(1000);
  } while (fsr_stream_ms(&t0) < 1000);
  if (fsr_stream_epoch(pid, 0)) fprintf(f, "fsr: stream: context sampling could not be disabled\n");
  have_flips &= !kernel_proc_copyout(pid, fsr_flip_count_addr(), &flips1, sizeof flips1);
  if (!have_ring) fprintf(f, "fsr: worker ring: no verified worker snapshot\n");
  if (!scanned_flip) fprintf(f, "fsr: flip IB scan: no verified live flip and adjacent worker sample\n");
  fprintf(f, "fsr: stream: measurement: %u calls published, %u sampled, %u reads failed or raced; ",
          (seq - start) / 2, samples, missed);
  if (have_flips) fprintf(f, "%lu flips\n", flips1 - flips0); else fprintf(f, "flip count unavailable\n");
  for (uint32_t i = 0; i < samples && i < FSR_STREAM_SAMPLES; i++)
    fsr_stream_call_log(f, rows[i].seq, &rows[i].call, rows[i].span, rows[i].copy);
  if (samples > FSR_STREAM_SAMPLES) fprintf(f, "fsr: stream: omitted %u call rows: sample log full\n", samples - FSR_STREAM_SAMPLES);
  for (int i = 1; i < STREAM_RESULTS; i++) if (refused[i])
    fprintf(f, "fsr: stream: %u refused: %s\n", refused[i], fsr_stream_reason[i]);
  for (size_t i = 0; i < ndumps; i++) {
    const struct fsr_stream_dump *d = &dumps[i];
    uint64_t ctx = d->call.s[0].ctx;
    if (fsr_ndumped_workers < FSR_CTX_MAX && fsr_context_index(fsr_dumped_workers, fsr_ndumped_workers, ctx) == fsr_ndumped_workers)
      fsr_dumped_workers[fsr_ndumped_workers++] = ctx;
    fprintf(f, "fsr: stream dump %zu (worker %#lx, call %u): %lu dwords recorded during apply, %u copied\n",
            i + 1, ctx, d->seq / 2, d->total, d->got);
    fsr_words_log(f, d->words, d->got, d->total);
  }
  fprintf(f, "fsr: stream: done (%zu/%u dumps; %zu distinct workers dumped since launch)\n", ndumps, FSR_STREAM_DUMPS, fsr_ndumped_workers);
}
#endif

#ifdef FSR_HOOK_MARKER
/* ---- FSR_HOOK=marker: arming, observing, the kill switch (tools/fsr/stream-measure.md, step 2) ----
 * The routine appends, after apply, three RELEASE_MEM packets per armed call; the GPU writes, when apply's work
 * is done, its clock and the tag into slot n % 32 and the tag as the newest. LPZ's flip list copies the newest tag
 * into its own record (one per list: k * 3 + h) when it begins. Everything here only reads, except the control
 * words in the routine's block. */
struct fsr_mk_view {                     /* the marker area, as read */
  struct fsr_mk_rec rec[FSR_MK_SLOTS];
  uint64_t gpu[FSR_MK_SLOTS][2];         /* clock, tag */
  uint64_t last, pad[7];
  uint64_t flip[FSR_MK_NFLIP][2];        /* tag seen, clock */
};
_Static_assert(__builtin_offsetof(struct fsr_mk_view, gpu) == FSR_MK_GPU && __builtin_offsetof(struct fsr_mk_view, last) == FSR_MK_LAST &&
               __builtin_offsetof(struct fsr_mk_view, flip) == FSR_MK_FLIP && sizeof(struct fsr_mk_view) == FSR_MK_END, "marker area layout");
static const char *const fsr_mk_reason[FSR_MK_NREASON] = {
  [FSR_MK_CTX] = "the thread's context slot changed during apply or holds no plausible address",
  [FSR_MK_LIVE] = "the context's command buffer is not recording (grow routine or argument, flags bit 0, or its pointers)",
  [FSR_MK_SPACE] = "too little free space between up and down",
  [FSR_MK_STATE] = "LPZ's FSR sequence is not live at the published address (stage, stop request, mode or allocation)",
  [FSR_MK_RACE] = "disarmed by another call while this one checked",
};
#define FSR_MK_OBS 512u
#define FSR_MK_NFL 512u
struct fsr_mk_obs { struct fsr_mk_rec rec; int have; uint32_t execs; uint64_t ts, seen_flips; };
struct fsr_mk_fl { uint32_t list; uint64_t seen, ts, flips; };

static int fsr_mk_ctl(pid_t pid, struct fsr_mk *m) { return !kernel_proc_copyout(pid, FSR_MK_FIELD(va), m, sizeof *m); }
static uint64_t fsr_mk_flips(pid_t pid) {
  uint64_t c = 0; kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &c, sizeof c); return c;
}
static int64_t fsr_mk_elapsed(const struct timespec *start) {
  struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
  return (now.tv_sec - start->tv_sec) * 1000 + (now.tv_nsec - start->tv_nsec) / 1000000;
}
static int fsr_mk_is_tag(uint64_t tag) { return (tag >> 48) == (FSR_MK_TAG >> 48); }
static double fsr_mk_ms(uint64_t a, uint64_t b) { return ((double)a - (double)b) / 100000.0; }   /* GPU clock at 100 MHz */

static void fsr_mk_flip_sort(struct fsr_mk_fl *fl, uint32_t n) {
  for (uint32_t i = 1; i < n; i++) { struct fsr_mk_fl x = fl[i]; uint32_t j = i; while (j && fl[j - 1].ts > x.ts) { fl[j] = fl[j - 1]; j--; } fl[j] = x; }
}

/* Polls the area every millisecond for `ms`, then writes what it saw of appends n0 + 1 .. and of the flip lists. */
static void fsr_mk_watch(pid_t pid, FILE *f, uint64_t area, uint32_t n0, int ms, const struct fsr_mk *m0) {
  static struct fsr_mk_view v;
  static struct fsr_mk_obs o[FSR_MK_OBS];
  static struct fsr_mk_fl fl[FSR_MK_NFL];
  memset(o, 0, sizeof o);
  uint32_t nfl = 0, lost = 0, fails = 0, polls = 0;
  uint64_t last_ts[FSR_MK_NFLIP] = {0}, flips0 = fsr_mk_flips(pid), flips1;
  struct fsr_mk m = *m0;
  if (!fsr_copyout(pid, area, &v, sizeof v)) for (unsigned i = 0; i < FSR_MK_NFLIP; i++) last_ts[i] = v.flip[i][1];
  struct timespec t0; clock_gettime(CLOCK_MONOTONIC, &t0);
  do {
    if (!fsr_mk_ctl(pid, &m) || fsr_copyout(pid, area, &v, sizeof v)) { fails++; usleep(1000); continue; }
    uint64_t flips = fsr_mk_flips(pid);
    polls++;
    for (uint32_t n = n0 + 1; n != m.n + 1 && n - n0 <= FSR_MK_OBS; n++) {
      struct fsr_mk_obs *x = &o[n - n0 - 1];
      uint32_t s = n % FSR_MK_SLOTS;
      if (!x->have && v.rec[s].n == n) { x->rec = v.rec[s]; x->have = 1; }   /* n is written last */
      uint64_t tag = v.gpu[s][1];
      if ((uint32_t)tag != n || !fsr_mk_is_tag(tag)) continue;
      if (!x->execs) {                   /* the clock was written before the tag: read the slot once more for it */
        uint64_t g[2];
        if (!fsr_copyout(pid, area + FSR_MK_GPU + s * 16, g, sizeof g) && g[1] == tag) { x->ts = g[0]; x->execs = 1; x->seen_flips = flips; }
      } else if (v.gpu[s][0] != x->ts) { x->execs++; x->ts = v.gpu[s][0]; }   /* written again: executed again */
    }
    for (unsigned i = 0; i < FSR_MK_NFLIP; i++) {
      uint64_t r[2];
      if (v.flip[i][1] == last_ts[i] || fsr_copyout(pid, area + FSR_MK_FLIP + i * 16, r, sizeof r)) continue;
      last_ts[i] = r[1];                 /* the tag was copied before the clock was written */
      if (nfl < FSR_MK_NFL) fl[nfl++] = (struct fsr_mk_fl){i, r[0], r[1], flips}; else lost++;
    }
    usleep(1000);
  } while (fsr_mk_elapsed(&t0) < ms);
  flips1 = fsr_mk_flips(pid);
  fsr_mk_flip_sort(fl, nfl);
  uint32_t made = m.n - n0, shown = made < FSR_MK_OBS ? made : FSR_MK_OBS, once = 0, again = 0, unseen = 0, rel[4] = {0};
  double dmin = 1e9, dmax = -1e9, dsum = 0; uint32_t dn = 0; uint64_t lmin = ~0ull, lmax = 0;
  fprintf(f, "fsr: marker: %d ms, %u polls (%u failed), %lu CPU flips; appends n %u..%u (%u); %u flip list records\n",
          ms, polls, fails, (unsigned long)(flips1 - flips0), n0 + 1, m.n, made, nfl);
  for (int i = 0; i < FSR_MK_NREASON; i++) if (m.refused[i] != m0->refused[i])
    fprintf(f, "fsr: marker: %u armed calls appended nothing: %s\n", m.refused[i] - m0->refused[i], fsr_mk_reason[i]);
  for (uint32_t k = 0; k < shown; k++) {
    const struct fsr_mk_obs *x = &o[k];
    uint32_t n = n0 + 1 + k;
    if (!x->execs) unseen++; else if (x->execs == 1) once++; else again++;
    const struct fsr_mk_fl *first = 0, *before = 0;
    for (uint32_t j = 0; j < nfl; j++) {
      if (x->execs && fl[j].ts < x->ts) before = &fl[j];
      if (!first && fsr_mk_is_tag(fl[j].seen) && (uint32_t)fl[j].seen >= n) first = &fl[j];
    }
    /* the list's variant h against LPZ's hist at the append: 0 = the next flip's list, 1 or 2 = one or two later */
    int r = first && x->have ? (int)((first->list % LP_NVAR + LP_NVAR - x->rec.hist % LP_NVAR) % LP_NVAR) : 3;
    if (x->execs) rel[r]++;
    if (x->execs && first) { double d = fsr_mk_ms(first->ts, x->ts); if (d < dmin) dmin = d; if (d > dmax) dmax = d; dsum += d; dn++; }
    if (x->execs && x->have) { uint64_t l = x->seen_flips - x->rec.flips; if (l < lmin) lmin = l; if (l > lmax) lmax = l; }
    if (k >= 40 && k + 10 < shown) { if (k == 40) fprintf(f, "fsr: marker: ... (rows 41 to %u left out)\n", shown - 10); continue; }
    if (!x->have) fprintf(f, "fsr: marker n=%u: no record read\n", n);
    else fprintf(f, "fsr: marker n=%u: context %#lx, packets at dword %u of the chunk, flags %#x, hist %u, CPU flip %lu at the append\n",
                 n, x->rec.ctx, x->rec.at, x->rec.flags, x->rec.hist, (unsigned long)x->rec.flips);
    if (!x->execs) { fprintf(f, "fsr: marker n=%u:   NOT executed within the window\n", n); continue; }
    fprintf(f, "fsr: marker n=%u:   executed (GPU clock %lu), %s; seen at CPU flip %lu (%+ld after the append)%s\n", n, (unsigned long)x->ts,
            x->execs == 1 ? "once" : "MORE THAN ONCE", (unsigned long)x->seen_flips, x->have ? (long)(x->seen_flips - x->rec.flips) : 0L,
            x->execs > 1 ? " (its clock was rewritten)" : "");
    if (before) fprintf(f, "fsr: marker n=%u:   %.3f ms after the start of the flip list before it (list %u, which had n=%u)\n",
                        n, fsr_mk_ms(x->ts, before->ts), before->list, (uint32_t)before->seen);
    if (first) fprintf(f, "fsr: marker n=%u:   first flip list to have it: list %u (k %u, h %u), %.3f ms after the marker%s: %s\n", n, first->list,
                       first->list / LP_NVAR, first->list % LP_NVAR, fsr_mk_ms(first->ts, x->ts), first->ts < x->ts ? " (CLOCK ORDER DISAGREES)" : "",
                       r == 0 ? "the list of the next flip after the append" : r == 1 ? "one flip later" : r == 2 ? "two flips later" : "unknown (no record)");
    else fprintf(f, "fsr: marker n=%u:   no flip list had it within the window\n", n);
  }
  for (uint32_t j = 0; j < nfl && j < 12; j++)
    fprintf(f, "fsr: marker: flip list %u (k %u, h %u) began at GPU clock %lu with n=%u (CPU flip %lu)\n", fl[j].list, fl[j].list / LP_NVAR,
            fl[j].list % LP_NVAR, (unsigned long)fl[j].ts, fsr_mk_is_tag(fl[j].seen) ? (uint32_t)fl[j].seen : 0, (unsigned long)fl[j].flips);
  if (lost) fprintf(f, "fsr: marker: %u flip list records not kept\n", lost);
  fprintf(f, "fsr: marker: summary: %u appended, %u executed once, %u more than once, %u not seen; first list to have it: next flip %u, "
          "one later %u, two later %u, none %u", made, once, again, unseen, rel[0], rel[1], rel[2], rel[3]);
  if (dn) fprintf(f, "; marker to that list %.3f / %.3f / %.3f ms (min / mean / max)", dmin, dsum / dn, dmax);
  if (lmax) fprintf(f, "; CPU flips from append to sight %lu..%lu", (unsigned long)lmin, (unsigned long)lmax);
  fprintf(f, "\n");
}

/* want: 1, 10, FSR_MK_RUN, or 0 for the kill switch. One request at a time; 1 and 10 are disarmed after the window. */
static void fsr_marker(pid_t pid, FILE *f, struct mh_state *s, uint32_t want) {
  struct fsr_mk m;
  if (!g_fsr_up) { fprintf(f, "fsr: marker: the upscaler hook is not installed\n"); return; }
  if (!want) {
    fsr_mk_kill(pid, f, "requested");
    if (fsr_mk_ctl(pid, &m)) {
      uint32_t n = m.n; usleep(1000000);
      fsr_mk_ctl(pid, &m);
      fprintf(f, "fsr: marker: off: kill %u, armed %u, appends %u -> %u in the second after\n", m.kill, m.armed, n, m.n);
    }
    return;
  }
  if (s->stage != 5 || s->pipe_kind != FSR_MK_PIPE || s->pipe_kind > LP_NPIPES || LP_PIPES[s->pipe_kind - 1] != &FT || g_lp != &FT) {
    fprintf(f, "fsr: marker: only with modo=fsrteste running (stage %d, pipe %u)\n", s->stage, s->pipe_kind); return;
  }
  if (!fsr_mk_ctl(pid, &m)) { fprintf(f, "fsr: marker: the routine's block cannot be read\n"); return; }
  if (m.kill) { fprintf(f, "fsr: marker: refused: the kill switch is set; send the payload again (with the game closed) to arm again\n"); return; }
  int watch = m.armed == FSR_MK_RUN && want == FSR_MK_RUN;
  if (m.armed && !watch) { fprintf(f, "fsr: marker: refused: still armed (%u left); wait for its summary, or fsr_marker_off\n", m.armed); return; }
  uint64_t area = s->va + g_lp->off_mark + FSR_MK_AREA;
  if (!watch && (fsr_mk_put(pid, FSR_MK_FIELD(area), area, 8) || fsr_mk_put(pid, FSR_MK_FIELD(va), s->va, 8) ||
                 fsr_mk_put(pid, FSR_MK_FIELD(armed), want, 4))) {
    fsr_mk_put(pid, FSR_MK_FIELD(armed), 0, 4);
    fprintf(f, "fsr: marker: arming failed\n"); return;
  }
  char what[16]; snprintf(what, sizeof what, want == FSR_MK_RUN ? "continuous" : "%u", want);
  fprintf(f, "fsr: marker: %s %s at CPU flip %lu; appends so far %u; area %#lx (LPZ va %#lx, mark page +%#lx)\n", watch ? "watching, armed" : "armed",
          what, (unsigned long)fsr_mk_flips(pid), m.n, area, s->va, (unsigned long)(g_lp->off_mark + FSR_MK_AREA));
  fsr_mk_watch(pid, f, area, m.n, want == 1 ? 3000 : want == FSR_MK_RUN ? 10000 : 4000, &m);
  if (want != FSR_MK_RUN && fsr_mk_ctl(pid, &m) && m.armed) {
    uint32_t left = m.armed;
    fsr_mk_put(pid, FSR_MK_FIELD(armed), 0, 4);
    fprintf(f, "fsr: marker: disarmed with %u appends unused\n", left);
  }
  if (fsr_mk_ctl(pid, &m) && m.ret) fprintf(f, "fsr: marker: apply returns to %#lx in the game (what its caller does next with the buffer)\n", m.ret);
  fprintf(f, "fsr: marker: done (%s)\n", want == FSR_MK_RUN ? "still armed: fsr_marker_off ends it" : "disarmed");
}

/* the trigger files, checked once a second by the injector's main loop */
static int fsr_marker_poll(pid_t pid, FILE *f, struct mh_state *s) {
  static const struct { const char *path; uint32_t want; } T[] = {
    {"/data/lpz/fsr_marker_off", 0}, {"/data/lpz/fsr_marker1", 1}, {"/data/lpz/fsr_marker10", 10}, {"/data/lpz/fsr_marker_run", FSR_MK_RUN},
  };
  for (unsigned i = 0; i < sizeof T / sizeof T[0]; i++)
    if (!access(T[i].path, F_OK)) { remove(T[i].path); fsr_marker(pid, f, s, T[i].want); return 1; }
  return 0;
}
#endif

#ifdef FSR_HOOK_ACB
/* ---- FSR_HOOK=acb: the ladder a1, a10 (uphook.h; stream-measure.md, "Async compute: a label-only ACB (acb1)") ----
 * /data/lpz/fsr_acb (deleted when read) checks the driver's function against the game's import and the queue's entry
 * in the driver's table, writes the eleven ACBs into the mark page through upload() (once, before any arm), and then
 * submits one each second of the main loop, each armed alone and confirmed before the next: a1, then a10. A submission
 * passed when the routine called SubmitAcb (its record), the call returned 0, the queue's entry counts it, and the
 * ACB's labels hold the clock, the tag and n within 2 s. Any failure sets the kill switch for the rest of the session,
 * and nothing is tried again: a refused guard, a return code, a call that does not return, a label missing or wrong,
 * an entry of the driver's that is not what our own submissions left. No call of the upscaler for 2 s (a menu,
 * loading) submits nothing: the ladder waits, and the trigger file goes on with the same step. Everything here only
 * reads the game, except the routine's block (copyin) and the ACB area (upload). */
#include <stdarg.h>
#include "acbcheck.h"
#ifndef FSR_AC_TRIGGER                   /* the host test (test-acbhook.c) uses a file of its own and shorter steps */
#define FSR_AC_TRIGGER "/data/lpz/fsr_acb"
#endif
#ifndef FSR_AC_STEP_MS
#define FSR_AC_STEP_MS 1000              /* between two arms at least */
#endif
#ifndef FSR_AC_WAIT_MS
#define FSR_AC_WAIT_MS 2000              /* for the routine's call, for its return, for the labels */
#endif
#define FSR_AC_ID(i) ((i) ? "a10" : "a1")
static const char *const fsr_ac_reason[FSR_AC_NREASON] = {
  [FSR_AC_MAGIC] = "the routine's block lost its magic",
  [FSR_AC_KILL] = "the kill switch was set meanwhile",
  [FSR_AC_FN] = "the game's import of SubmitAcb is not the address checked at the start",
  [FSR_AC_QUEUE] = "the queue is outside 0x21..0x47 or one of the game's",
  [FSR_AC_STATE] = "LPZ's FSR sequence is not live (magic, stage, stop request or mode)",
  [FSR_AC_ALLOC] = "LPZ's allocation is not the one the ACB was written into",
  [FSR_AC_IB] = "the ACB lies outside LPZ's allocation, is not 128-byte aligned, or has no or too many dwords",
};
enum { FSR_AC_NONE, FSR_AC_RUNNING, FSR_AC_WAITING, FSR_AC_ENDED };
static struct {
  int st;                                /* NONE until a start; RUNNING; WAITING (no call of the upscaler); ENDED */
  unsigned step, passed;                 /* the next slot (0 a1, 1..10 a10); submissions that passed */
  uint32_t q, n0;                        /* the queue; the routine's n before the ladder */
  uint64_t fn, entry, area;              /* SubmitAcb, the queue's entry in the driver's table, the ACB area */
  uint64_t subs, wr, subs0, wr0;         /* the entry as our last submission left it; before the first */
  int64_t last_ms;                       /* the last arm */
  uint16_t patch[FSR_AC_NPATCH];
  uint32_t words[FSR_AC_NSLOT][FSR_AC_WORDS];
  double call_us[3], seen_ms[3];         /* min, sum, max */
} g_ac;
static int64_t fsr_ac_ms(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000; }
static int fsr_ac_ctl(pid_t pid, struct fsr_ac *a) { return !kernel_proc_copyout(pid, FSR_AC_FIELD(fn), a, sizeof *a); }
static uint64_t fsr_ac_slot(unsigned i) { return g_ac.area + (uint64_t)i * FSR_AC_SLOT; }
static uint64_t fsr_ac_lab(unsigned i) { return g_ac.area + FSR_AC_LABELS + (uint64_t)i * sizeof(struct fsr_ac_lab); }
static const char *fsr_ac_step_name(unsigned i) {
  static char b[24];
  if (i) snprintf(b, sizeof b, "a10 %u/10", i); else snprintf(b, sizeof b, "a1");
  return b;
}
/* the queue's entry with its two neighbours, read at once (they may cross a page) */
static int fsr_ac_entries(pid_t pid, uint8_t e[3][FSR_AC_ENTRY]) { return !fsr_copyout(pid, g_ac.entry - FSR_AC_ENTRY, e, 3 * FSR_AC_ENTRY); }
static void fsr_ac_entry_log(FILE *f, const char *what, uint64_t at, const uint8_t *e) {
  fprintf(f, "fsr: acb: %s: entry at %#lx: id %#lx, submissions %lu, write offset %#lx, sequence %lu, ring %#lx, +0x78 %#lx\n", what,
          (unsigned long)at, (unsigned long)fsr_ac_q64(e, FSR_AC_E_ID), (unsigned long)fsr_ac_q64(e, FSR_AC_E_SUBS),
          (unsigned long)fsr_ac_q64(e, FSR_AC_E_WR), (unsigned long)fsr_ac_q64(e, FSR_AC_E_SEQ), (unsigned long)fsr_ac_q64(e, FSR_AC_E_RING),
          (unsigned long)fsr_ac_q64(e, FSR_AC_E_RSZ));
}
/* NULL when the three entries have the shape of queues q - 1, q and q + 1 at their addresses */
static const char *fsr_ac_shapes(const uint8_t e[3][FSR_AC_ENTRY], int *which) {
  for (int j = 0; j < 3; j++) {
    const char *why = fsr_ac_entry_shape(e[j], g_ac.entry + (uint64_t)(j - 1) * FSR_AC_ENTRY, g_ac.q + (uint32_t)j - 1);
    if (why) { *which = j; return why; }
  }
  return NULL;
}
static void fsr_ac_summary(FILE *f, const char *verdict) {
  fprintf(f, "fsr: acb: summary: %s: %u of %u submissions to queue %#x passed (a1 %s, a10 %u/10)", verdict, g_ac.passed, FSR_AC_NSLOT, g_ac.q,
          g_ac.passed ? "passed" : "not passed", g_ac.passed ? g_ac.passed - 1 : 0);
  if (g_ac.passed)
    fprintf(f, "; the call %.1f / %.1f / %.1f us, the labels seen %.3f / %.3f / %.3f ms after it returned (min / mean / max)",
            g_ac.call_us[0], g_ac.call_us[1] / g_ac.passed, g_ac.call_us[2], g_ac.seen_ms[0], g_ac.seen_ms[1] / g_ac.passed, g_ac.seen_ms[2]);
  if (g_ac.entry) fprintf(f, "; the queue's entry: submissions %lu -> %lu, write offset %#lx -> %#lx", (unsigned long)g_ac.subs0,
                          (unsigned long)g_ac.subs, (unsigned long)g_ac.wr0, (unsigned long)g_ac.wr);
  fprintf(f, "\n");
}
static void fsr_ac_session_end(FILE *f) {
  if (g_ac.st == FSR_AC_RUNNING || g_ac.st == FSR_AC_WAITING) { fsr_ac_summary(f, "INCOMPLETE (LPZ ended first)"); g_ac.st = FSR_AC_ENDED; }
}
/* a check failed: the kill switch, the summary, the end of the ladder for this session */
static int __attribute__((format(printf, 3, 4))) fsr_ac_fail(pid_t pid, FILE *f, const char *fmt, ...) {
  char why[400]; va_list ap; va_start(ap, fmt); vsnprintf(why, sizeof why, fmt, ap); va_end(ap);
  fprintf(f, "fsr: acb: %s FAILED: %s\n", g_ac.st == FSR_AC_NONE ? "start" : fsr_ac_step_name(g_ac.step), why);
  fsr_ac_kill(pid, f, "a check failed");
  char v[600]; snprintf(v, sizeof v, "FAILED at %s (%s); nothing more until the payload is sent again",
                        g_ac.st == FSR_AC_NONE ? "the start" : fsr_ac_step_name(g_ac.step), why);
  fsr_ac_summary(f, v);
  g_ac.st = FSR_AC_ENDED;
  return -1;
}

/* the game stopped (rest mode) or began to close while submission n was in the driver or on its way to the labels: no
 * verdict, but no more submissions either (the kill switch, which the routine reads before anything else) */
static int fsr_ac_incomplete(pid_t pid, FILE *f, uint32_t n) {
  fprintf(f, "fsr: acb: %s INCOMPLETE: the game stopped or is closing while submission n=%u was under way\n", fsr_ac_step_name(g_ac.step), n);
  fsr_ac_kill(pid, f, "the game stopped or is closing");
  char v[120]; snprintf(v, sizeof v, "INCOMPLETE at %s (the game stopped or is closing); nothing more in this session", fsr_ac_step_name(g_ac.step));
  fsr_ac_summary(f, v);
  g_ac.st = FSR_AC_ENDED;
  return -1;
}
/* Returns 1 ready, 0 refused for now (the trigger file may be touched again), -1 failed (the kill switch is set). */
static int fsr_ac_start(pid_t pid, FILE *f, struct mh_state *s) {
  struct fsr_ac a;
  if (!g_fsr_up) { fprintf(f, "fsr: acb: refused: the upscaler hook is not installed\n"); return 0; }
  if (s->stage != 5 || s->pipe_kind != FSR_MK_PIPE || s->pipe_kind > LP_NPIPES || LP_PIPES[s->pipe_kind - 1] != &FT || g_lp != &FT) {
    fprintf(f, "fsr: acb: refused: only with modo=fsrteste running (stage %d, pipe %u)\n", s->stage, s->pipe_kind); return 0; }
  if (FSR_GAME_HELD(pid) || !fsr_ac_ctl(pid, &a)) { fprintf(f, "fsr: acb: refused: the routine's block cannot be read\n"); return 0; }
  if (a.kill || a.armed) { fprintf(f, "fsr: acb: refused: the routine is %s\n", a.kill ? "killed" : "still armed"); return 0; }
  g_ac.q = FSR_ACB_QUEUE;
  /* 1. the driver's function, as the game's own import holds it */
  intptr_t fn = sym(pid, "libSceAgcDriver.sprx", "sceAgcDriverSubmitAcb");
  uint64_t imp = 0;
  int irc = kernel_proc_copyout(pid, FSR_AC_IMPORT, &imp, sizeof imp);
  fprintf(f, "fsr: acb: sceAgcDriverSubmitAcb resolves to %#lx; the game's import slot %#llx (rc=%d) holds %#lx\n", (unsigned long)fn,
          FSR_AC_IMPORT, irc, (unsigned long)imp);
  if (fn <= 0 || irc || imp != (uint64_t)fn) return fsr_ac_fail(pid, f, "the game's import of SubmitAcb is not the driver's function");
  g_ac.fn = (uint64_t)fn;
  g_ac.entry = g_ac.fn + FSR_AC_TABLE + (uint64_t)(g_ac.q - 0x20u) * FSR_AC_ENTRY;
  /* 2. the queue's entry and its neighbours: the table where run 108 found it, the queue idle since the driver set it up */
  uint8_t e[3][FSR_AC_ENTRY]; int j = 0;
  if (!fsr_ac_entries(pid, e)) return fsr_ac_fail(pid, f, "the driver's queue table cannot be read at %#lx", (unsigned long)g_ac.entry);
  for (int k = 0; k < 3; k++) { char w[40]; snprintf(w, sizeof w, "queue %#x%s", g_ac.q + (uint32_t)k - 1, k == 1 ? " (ours)" : "");
    fsr_ac_entry_log(f, w, g_ac.entry + (uint64_t)(k - 1) * FSR_AC_ENTRY, e[k]); }
  const char *why = fsr_ac_shapes((const uint8_t (*)[FSR_AC_ENTRY])e, &j);
  if (why) return fsr_ac_fail(pid, f, "the driver's table is not as run 108 found it: queue %#x's entry: %s", g_ac.q + (uint32_t)j - 1, why);
  if ((why = fsr_ac_entry_count(e[1], 1, 8))) return fsr_ac_fail(pid, f, "queue %#x: %s", g_ac.q, why);
  /* 3. the game calls its upscaler (in a menu or while loading it does not) */
  uint64_t c0 = 0, c1 = 0;
  kernel_proc_copyout(pid, FSR_PUB_FIELD(calls), &c0, 8);
  for (int64_t t0 = fsr_ac_ms(); fsr_ac_ms() - t0 < 400;) { fsr_menu_idle(pid); usleep(2000); }
  fsr_menu_pay(f);
  kernel_proc_copyout(pid, FSR_PUB_FIELD(calls), &c1, 8);
  if (c1 - c0 < 3) { fprintf(f, "fsr: acb: refused: %lu calls of the upscaler in 0.4 s (a menu, loading?); touch the file again in play\n",
                             (unsigned long)(c1 - c0)); return 0; }
  /* 4. the area: still the zeros lsfg_upload wrote, then the eleven ACBs with their labels zero */
  static uint8_t buf[FSR_AC_END], back[FSR_AC_END];
  g_ac.area = s->va + g_lp->off_mark + FSR_AC_AREA;
  if (fsr_copyout(pid, g_ac.area, back, sizeof back)) { fprintf(f, "fsr: acb: refused: the ACB area cannot be read\n"); return 0; }
  for (size_t k = 0; k < sizeof back; k++)
    if (back[k]) return fsr_ac_fail(pid, f, "the ACB area (mark page +%#llx) is not zero at +%#zx: something else writes there", FSR_AC_AREA, k);
  memset(buf, 0, sizeof buf);
  for (unsigned i = 0; i < FSR_AC_NSLOT; i++) {
    uint16_t pt[FSR_AC_NPATCH];
    uint32_t nw = fsr_ac_build((uint32_t *)(buf + i * FSR_AC_SLOT), fsr_ac_lab(i), pt);
    if (nw != FSR_AC_WORDS || (i && memcmp(pt, g_ac.patch, sizeof pt))) return fsr_ac_fail(pid, f, "an ACB of %u dwords", nw);
    memcpy(g_ac.patch, pt, sizeof pt);
    memcpy(g_ac.words[i], buf + i * FSR_AC_SLOT, sizeof g_ac.words[i]);
  }
  if (upload(pid, g_ac.area, buf, sizeof buf, f, "fsr acb") || fsr_copyout(pid, g_ac.area, back, sizeof back) || memcmp(buf, back, sizeof buf))
    return fsr_ac_fail(pid, f, "the ACBs could not be written (or read back as written)");
  /* 5. everything in the routine's block but the arm */
  if (kernel_proc_copyin(pid, g_ac.patch, FSR_AC_FIELD(patch), sizeof g_ac.patch) || fsr_ac_put(pid, FSR_AC_FIELD(fn), g_ac.fn, 8) ||
      fsr_ac_put(pid, FSR_AC_FIELD(queue), g_ac.q, 4) || fsr_ac_put(pid, FSR_AC_FIELD(nwords), FSR_AC_WORDS, 4) ||
      fsr_ac_put(pid, FSR_AC_FIELD(ib), 0, 8) || fsr_ac_put(pid, FSR_AC_FIELD(va), s->va, 8))
    return fsr_ac_fail(pid, f, "the routine's block could not be written");
  if (!g_tsc_mhz) {                      /* the TSC's rate, for the call's time */
    struct timespec t0, t1; clock_gettime(CLOCK_MONOTONIC, &t0); uint64_t k0 = rd_tsc(); usleep(200000);
    uint64_t k1 = rd_tsc(); clock_gettime(CLOCK_MONOTONIC, &t1);
    g_tsc_mhz = (double)(k1 - k0) / ((t1.tv_sec - t0.tv_sec) * 1e6 + (t1.tv_nsec - t0.tv_nsec) / 1e3);
  }
  g_ac.n0 = a.n; g_ac.subs = g_ac.subs0 = 1; g_ac.wr = g_ac.wr0 = 8; g_ac.step = g_ac.passed = 0;
  g_ac.call_us[0] = g_ac.seen_ms[0] = 1e30; g_ac.call_us[1] = g_ac.call_us[2] = g_ac.seen_ms[1] = g_ac.seen_ms[2] = 0;
  fprintf(f, "fsr: acb: ready: queue %#x, %u ACBs of %u dwords from %#lx (LPZ va %#lx, mark page +%#llx), labels from %#lx, n patched at "
          "dwords %u and %u; the routine's n so far %u; TSC %.1f MHz; one submission a second: a1, then a10\n", g_ac.q, FSR_AC_NSLOT,
          FSR_AC_WORDS, (unsigned long)g_ac.area, (unsigned long)s->va, FSR_AC_AREA, (unsigned long)fsr_ac_lab(0), g_ac.patch[0],
          g_ac.patch[1], a.n, g_tsc_mhz);
  return 1;
}

/* One submission. Returns 1 passed, 0 nothing submitted (no call of the upscaler, or not now), -1 failed. */
static int fsr_ac_step(pid_t pid, FILE *f, struct mh_state *s) {
  unsigned i = g_ac.step;
  const char *nm = fsr_ac_step_name(i);
  uint32_t n = g_ac.n0 + i + 1;
  uint64_t tag = FSR_AC_TAG | n;
  struct fsr_ac a0, a;
  uint8_t e[3][FSR_AC_ENTRY], e2[3][FSR_AC_ENTRY];
  int j = 0;
  const char *why;
  if (s->stage != 5 || FSR_GAME_HELD(pid)) return 0;     /* LPZ or the game not running: the next second */
  if (s->pipe_kind != FSR_MK_PIPE || s->va + g_lp->off_mark + FSR_AC_AREA != g_ac.area)
    return fsr_ac_fail(pid, f, "LPZ's sequence or allocation changed (pipe %u, va %#lx)", s->pipe_kind, (unsigned long)s->va);
  if (!fsr_ac_ctl(pid, &a0)) return 0;
  if (a0.kill || a0.armed) return fsr_ac_fail(pid, f, "the routine is %s before the arm", a0.kill ? "killed" : "still armed");
  if (a0.n != n - 1) return fsr_ac_fail(pid, f, "the routine's n is %u, %u expected: a submission not of this ladder", a0.n, n - 1);
  /* the queue as our last submission left it, nobody else's */
  if (!fsr_ac_entries(pid, e)) return fsr_ac_fail(pid, f, "the driver's queue table cannot be read");
  if ((why = fsr_ac_shapes((const uint8_t (*)[FSR_AC_ENTRY])e, &j)))
    return fsr_ac_fail(pid, f, "unexpected queue entry before the arm: queue %#x: %s", g_ac.q + (uint32_t)j - 1, why);
  if ((why = fsr_ac_entry_count(e[1], g_ac.subs, g_ac.wr))) {
    fsr_ac_entry_log(f, "before the arm", g_ac.entry, e[1]);
    return fsr_ac_fail(pid, f, "unexpected queue entry before the arm: queue %#x: %s", g_ac.q, why);
  }
  /* the slot as written: its words (n not in them yet) and its labels zero */
  uint32_t w[FSR_AC_WORDS]; struct fsr_ac_lab lab;
  if (fsr_copyout(pid, fsr_ac_slot(i), w, sizeof w) || fsr_copyout(pid, fsr_ac_lab(i), &lab, sizeof lab)) return 0;
  if (memcmp(w, g_ac.words[i], sizeof w) || lab.c || lab.t || lab.w)
    return fsr_ac_fail(pid, f, "slot %u is not as written before its arm (words %s, labels %s)", i, memcmp(w, g_ac.words[i], sizeof w) ? "changed" : "as written",
                       lab.c || lab.t || lab.w ? "not zero" : "zero");
  /* arm: the ACB's address, then one submission */
  if (fsr_ac_put(pid, FSR_AC_FIELD(ib), fsr_ac_slot(i), 8) || fsr_ac_put(pid, FSR_AC_FIELD(armed), 1, 4)) {
    fsr_ac_put(pid, FSR_AC_FIELD(armed), 0, 4); return fsr_ac_fail(pid, f, "arming failed"); }
  int64_t t_arm = fsr_ac_ms(); uint64_t k_arm = rd_tsc(), flips_arm = 0;
  g_ac.last_ms = t_arm;
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &flips_arm, 8);
  /* the call: the routine's record of it */
  int got = 0, entered = 0, refused = 0;
  for (;;) {
    if (fsr_ac_ctl(pid, &a)) { got = 1;
      for (int r = 0; r < FSR_AC_NREASON; r++) refused |= a.refused[r] != a0.refused[r];
      if (refused || a.n_in == n) break; }
    if (fsr_ac_ms() - t_arm >= FSR_AC_WAIT_MS || FSR_GAME_HELD(pid)) break;
    fsr_menu_idle(pid); usleep(1000);
  }
  entered = got && !refused && a.n_in == n;
  if (!entered && !refused) {            /* disarmed, then a look whether a call took the arm right before */
    fsr_ac_put(pid, FSR_AC_FIELD(armed), 0, 4);
    for (int64_t t0 = fsr_ac_ms(); fsr_ac_ms() - t0 < 200;) { fsr_menu_idle(pid); usleep(2000); }
    if (!fsr_ac_ctl(pid, &a)) return fsr_ac_fail(pid, f, "the routine's block cannot be read after the disarm");
    for (int r = 0; r < FSR_AC_NREASON; r++) refused |= a.refused[r] != a0.refused[r];
    entered = !refused && a.n_in == n;
    if (!entered && !refused && a.n == n - 1) {
      fprintf(f, "fsr: acb: %s: no call of the upscaler within %d ms%s: nothing submitted, the ladder waits; touch %s again in play to go on "
              "with %s\n", nm, FSR_AC_WAIT_MS, FSR_GAME_HELD(pid) ? " (the game is stopped or closing)" : " (a menu, loading?)", FSR_AC_TRIGGER, nm);
      g_ac.st = FSR_AC_WAITING;
      return 0;
    }
  }
  if (refused) {
    char r[200] = ""; size_t k = 0;
    for (int q = 0; q < FSR_AC_NREASON; q++) if (a.refused[q] != a0.refused[q])
      k += (size_t)snprintf(r + k, k < sizeof r ? sizeof r - k : 0, "%s%s (%u)", k ? "; " : "", fsr_ac_reason[q], a.refused[q] - a0.refused[q]);
    return fsr_ac_fail(pid, f, "the routine refused: %s", r);
  }
  if (!entered) return fsr_ac_fail(pid, f, "the routine's n is %u, its record %u: %u expected", a.n, a.n_in, n);
  /* The return, then the labels. Once the call is entered every outcome waits for the labels and says which of them
   * arrived, with the queue's entry before and after: a failure that hid whether the ACB ran would leave the question
   * open with the queue no longer idle. The game stopping or closing meanwhile is INCOMPLETE, never FAILED. */
  int64_t t_in = fsr_ac_ms();
  while (a.n_out != n && fsr_ac_ms() - t_in < FSR_AC_WAIT_MS) {
    if (FSR_GAME_HELD(pid)) return fsr_ac_incomplete(pid, f, n);
    fsr_menu_idle(pid); usleep(1000);
    struct fsr_ac b; if (fsr_ac_ctl(pid, &b)) a = b;
  }
  int returned = a.n_out == n;
  int64_t t_ret = fsr_ac_ms();
  for (;;) {
    if (FSR_GAME_HELD(pid)) return fsr_ac_incomplete(pid, f, n);
    struct fsr_ac_lab l; if (!fsr_copyout(pid, fsr_ac_lab(i), &l, sizeof l)) lab = l;
    if ((lab.t && lab.t != tag) || (lab.w && lab.w != n)) break;             /* a wrong value: nothing to wait for */
    if (lab.c && lab.t == tag && lab.w == n) break;
    if (fsr_ac_ms() - t_ret >= FSR_AC_WAIT_MS) break;
    fsr_menu_idle(pid); usleep(1000);
  }
  int eok = fsr_ac_entries(pid, e2);
  char ls[120];
  snprintf(ls, sizeof ls, "clock %s, tag %s, WRITE_DATA %s", lab.c ? "arrived" : "MISSING", lab.t ? "arrived" : "MISSING",
           lab.w ? "arrived" : "MISSING");
  uint64_t subs = eok ? fsr_ac_q64(e2[1], FSR_AC_E_SUBS) : 0, wr = eok ? fsr_ac_q64(e2[1], FSR_AC_E_WR) : 0;
  const char *eshape = eok ? fsr_ac_shapes((const uint8_t (*)[FSR_AC_ENTRY])e2, &j) : "it cannot be read";
  int ok = returned && !a.rc && eok && !eshape && subs == g_ac.subs + 1 && lab.c && lab.t == tag && lab.w == n;
  if (!ok) {
    fprintf(f, "fsr: acb: %s: n=%u: the call %s, rc %#x; within %d ms: %s (tag %#lx, WRITE_DATA %u)\n", nm, n,
            returned ? "returned" : "has NOT returned", (uint32_t)a.rc, FSR_AC_WAIT_MS, ls, (unsigned long)lab.t, lab.w);
    fsr_ac_entry_log(f, "before the arm", g_ac.entry, e[1]);
    if (eok) fsr_ac_entry_log(f, "now", g_ac.entry, e2[1]);
  }
  if (!returned)
    return fsr_ac_fail(pid, f, "SubmitAcb has not returned %d ms after the routine called it (n=%u): a thread of the game is held in the "
                       "driver; the labels: %s", FSR_AC_WAIT_MS, n, ls);
  if (a.rc) return fsr_ac_fail(pid, f, "SubmitAcb returned %#x%s; the labels: %s", (uint32_t)a.rc,
                               (uint32_t)a.rc == 0x8a6d0003u ? " (the driver rejected the queue)" : "", ls);
  if (!eok) return fsr_ac_fail(pid, f, "the driver's queue table cannot be read after the call; the labels: %s", ls);
  if (eshape) return fsr_ac_fail(pid, f, "unexpected queue entry after the call: queue %#x: %s; the labels: %s", g_ac.q + (uint32_t)j - 1, eshape, ls);
  if (subs != g_ac.subs + 1)
    return fsr_ac_fail(pid, f, "unexpected queue entry after the call: %lu submissions, %lu expected; the labels: %s", (unsigned long)subs,
                       (unsigned long)g_ac.subs + 1, ls);
  if (lab.t && lab.t != tag) return fsr_ac_fail(pid, f, "the tag label holds %#lx, %#lx expected", (unsigned long)lab.t, (unsigned long)tag);
  if (lab.w && lab.w != n) return fsr_ac_fail(pid, f, "WRITE_DATA's label holds %u, %u expected", lab.w, n);
  if (!ok) return fsr_ac_fail(pid, f, "the labels %d ms after the call returned: %s", FSR_AC_WAIT_MS, ls);
  uint64_t k_seen = rd_tsc(), flips = 0, lc[3] = {0, 0, 0};
  kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &flips, 8);
  fsr_copyout(pid, s->va + g_lp->off_mark + 0x200, lc, sizeof lc);   /* LPZ's last list: its start and end clocks (lsfg_build.h) */
  double call_us = (double)(a.tsc1 - a.tsc0) / g_tsc_mhz, seen_ms = (double)(int64_t)(k_seen - a.tsc1) / g_tsc_mhz / 1000.0;
  double arm_ms = (double)(int64_t)(a.tsc0 - k_arm) / g_tsc_mhz / 1000.0;
  fprintf(f, "fsr: acb: %s passed: n=%u, queue %#x, ACB %#lx (%u dwords), rc 0; called %.3f ms after the arm (CPU flip %lu, armed at %lu), the "
          "call %.1f us; labels seen %.3f ms after it returned (polled every ms), CPU flip %lu; GPU clock %lu, LPZ's last list from %lu to "
          "%lu (GPU clocks, 100 MHz)\n", nm, n, g_ac.q, (unsigned long)fsr_ac_slot(i), FSR_AC_WORDS, arm_ms, (unsigned long)a.flips,
          (unsigned long)flips_arm, call_us, seen_ms, (unsigned long)flips, (unsigned long)lab.c, (unsigned long)lc[0], (unsigned long)lc[2]);
  fprintf(f, "fsr: acb: %s: queue %#x's entry: submissions %lu -> %lu, write offset %#lx -> %#lx, sequence %lu -> %lu\n", nm, g_ac.q,
          (unsigned long)g_ac.subs, (unsigned long)subs, (unsigned long)g_ac.wr, (unsigned long)wr,
          (unsigned long)fsr_ac_q64(e[1], FSR_AC_E_SEQ), (unsigned long)fsr_ac_q64(e2[1], FSR_AC_E_SEQ));
  if (call_us < g_ac.call_us[0]) g_ac.call_us[0] = call_us;
  if (call_us > g_ac.call_us[2]) g_ac.call_us[2] = call_us;
  if (seen_ms < g_ac.seen_ms[0]) g_ac.seen_ms[0] = seen_ms;
  if (seen_ms > g_ac.seen_ms[2]) g_ac.seen_ms[2] = seen_ms;
  g_ac.call_us[1] += call_us; g_ac.seen_ms[1] += seen_ms;
  g_ac.subs = subs; g_ac.wr = wr; g_ac.passed++; g_ac.step++;
  return 1;
}

/* the trigger file and the ladder's next step, from the injector's main loop (once an iteration, a second or more) */
static int fsr_acb_poll(pid_t pid, FILE *f, struct mh_state *s) {
  int trig = !access(FSR_AC_TRIGGER, F_OK), r;
  if (trig) {
    remove(FSR_AC_TRIGGER);
    if (g_ac.st == FSR_AC_NONE) {
      r = fsr_ac_start(pid, f, s);
      fsr_menu_pay(f);
      if (r <= 0) return 1;
      g_ac.st = FSR_AC_RUNNING; g_ac.last_ms = 0;
    } else if (g_ac.st == FSR_AC_WAITING) {
      fprintf(f, "fsr: acb: going on with %s\n", fsr_ac_step_name(g_ac.step)); g_ac.st = FSR_AC_RUNNING; g_ac.last_ms = 0;
    } else if (g_ac.st == FSR_AC_RUNNING) fprintf(f, "fsr: acb: the ladder runs already (next: %s)\n", fsr_ac_step_name(g_ac.step));
    else { fprintf(f, "fsr: acb: refused: the ladder ran in this session; send the payload again (with the game closed) to run it again\n"); return 1; }
  }
  if (g_ac.st != FSR_AC_RUNNING || fsr_ac_ms() - g_ac.last_ms < FSR_AC_STEP_MS) return trig;
  r = fsr_ac_step(pid, f, s);
  fsr_menu_pay(f);
  if (r > 0 && g_ac.step == FSR_AC_NSLOT) {
    fsr_ac_summary(f, "PASSED");
    g_ac.st = FSR_AC_ENDED;
  }
  return 1;
}
#endif

#ifdef FSR_HOOK_COPY
/* ---- FSR_HOOK=copy: the prepared words, arming in stages, observing, the kill switch (stream-measure.md, step 3) ----
 * The routine copies, after apply and only while armed, the block prepared here for slot n % 2 into the worker's
 * command buffer behind apply's words. A block is one of three stages:
 *   s  wait for apply's dispatches, invalidate the shader caches, clock; save the compute registers a dispatch of
 *      ours changes (S1) and TMPRING; wait for that (sync); clock; tag. No register is written.
 *   r  as s, and in between: set those registers to the copy's values, save them again (S2), and after the sync put
 *      the game's back and save once more (S3). No dispatch. The game's values are saved a second time into a table
 *      of (register offset, value) pairs, and put back by LOAD_SH_REG_INDEX from it: the packet and table format the
 *      game itself uses before every dispatch (index 0, format 1; its tables decode to the registers S1 reads).
 *      Never LOAD_SH_REG: c2 used it and S3 came back wrong. It loads from address + 4 * register offset, not from
 *      the address, and it makes the address the base of the CP's register shadow: from then on every SH register
 *      the game set was written into the control area (seen with peek.c), for as long as the game ran.
 *   c  as r without S2, with LPZ's rawmvf dispatched between the set and the sync: the game's motion vectors (the
 *      descriptor apply was handed, -44) into copy image n % 2.
 * A request is allowed only after the one before it in the ladder s1, s10, r1, r10, c1, c10 passed; "cap" (one copy and
 * LPZ's capture in the next flip's list) after c1, "run" (continuous) after c10. A request that fails a check sets the
 * kill switch. Everything here only reads the game, except the routine's control block and LPZ's allocation. */
static void fsr_dump(pid_t pid, FILE *f, struct mh_state *s, const struct lp_pipe *lp);   /* main.c */
static const struct { uint16_t reg, n; } FSR_CP_RANGE[] = {{0xb810, 6}, {0xb830, 2}, {0xb848, 2}, {0xb854, 3}, {0xb864, 2}, {0xb890, 5}, {0xb900, 5}};
#define FSR_CP_NRANGE (sizeof FSR_CP_RANGE / sizeof FSR_CP_RANGE[0])
#define FSR_CP_TMPRING 0xb860u           /* saved as well (the game's scratch ring), never written: rawmvf needs no scratch */
#define FSR_CP_NREG 26u                  /* the 25 registers of the ranges and TMPRING */
enum { FSR_CP_S, FSR_CP_R, FSR_CP_C };
static uint32_t fsr_cp_ix(uint32_t reg) { return (reg - 0xb800u) >> 2; }
static uint32_t fsr_cp_reg(uint32_t i) {          /* the i-th saved register */
  for (uint32_t r = 0; r < FSR_CP_NRANGE; r++) { if (i < FSR_CP_RANGE[r].n) return FSR_CP_RANGE[r].reg + 4 * i; i -= FSR_CP_RANGE[r].n; }
  return FSR_CP_TMPRING;
}
static const char *fsr_cp_regname(uint32_t reg) {   /* Mesa's names (gfx10) */
  static const char *const n[] = {"START_X", "START_Y", "START_Z", "NUM_THREAD_X", "NUM_THREAD_Y", "NUM_THREAD_Z", 0, 0, "PGM_LO", "PGM_HI",
    0, 0, 0, 0, "PGM_RSRC1", "PGM_RSRC2", 0, "RESOURCE_LIMITS", "STATIC_THREAD_MGMT_SE0", "STATIC_THREAD_MGMT_SE1", "TMPRING_SIZE",
    "STATIC_THREAD_MGMT_SE2", "STATIC_THREAD_MGMT_SE3"};
  uint32_t i = (reg - 0xb810u) >> 2;
  if (reg >= 0xb810 && i < sizeof n / sizeof n[0] && n[i]) return n[i];
  if (reg >= 0xb890 && reg <= 0xb89c) return (const char *const[]){"USER_ACCUM_0", "USER_ACCUM_1", "USER_ACCUM_2", "USER_ACCUM_3"}[(reg - 0xb890) >> 2];
  if (reg == 0xb8a0) return "PGM_RSRC3";
  if (reg >= 0xb900 && reg < 0xb940) return (const char *const[]){"USER_DATA_0", "USER_DATA_1", "USER_DATA_2", "USER_DATA_3", "USER_DATA_4"}[((reg - 0xb900) >> 2) % 5];
  return "?";
}
static uint64_t fsr_cp_ctl(void) { return lp_img_addr(FSR_CP_CTL_IMG); }
static uint32_t fsr_cp_pass(int slot) { return slot ? FSR_CP_PASS1 : FSR_CP_PASS0; }
static uint64_t fsr_cp_table(int slot) {           /* the copy pass' table of list variant (k 0, h 0); all six are the same */
  return g_va + g_lp->off_tables + (uint64_t)fsr_cp_pass(slot) * (uint64_t)g_lp->table_sz;
}
/* the copy's register values, at fsr_cp_ix(reg); what lp_emit and lp_build_stream set for a pass of LPZ's */
static void fsr_cp_ours(uint32_t v[128], int slot) {
  const struct lp_pass *p = &g_lp->passes[fsr_cp_pass(slot)];
  const struct lp_kernel *kk = &g_lp->kernels[p->k];
  uint64_t cva = g_va + kk->off;
  memset(v, 0, 128 * 4);
  v[fsr_cp_ix(0xb81c)] = kk->lx; v[fsr_cp_ix(0xb820)] = kk->ly; v[fsr_cp_ix(0xb824)] = kk->lz;
  v[fsr_cp_ix(0xb830)] = (uint32_t)(cva >> 8); v[fsr_cp_ix(0xb834)] = (uint32_t)(cva >> 40);
  v[fsr_cp_ix(0xb848)] = kk->rsrc1; v[fsr_cp_ix(0xb84c)] = kk->rsrc2;
  v[fsr_cp_ix(0xb858)] = 0xffffffffu; v[fsr_cp_ix(0xb85c)] = 0xffffffffu;
  v[fsr_cp_ix(0xb908)] = (uint32_t)fsr_cp_table(slot); v[fsr_cp_ix(0xb90c)] = p->push[0]; v[fsr_cp_ix(0xb910)] = p->push[1];
}
static uint32_t *fsr_cp_saves(uint32_t *at, uint64_t area) {   /* COPY_DATA register -> memory, confirmed (LPZ's TMPRING save) */
  for (uint32_t i = 0; i < FSR_CP_NREG; i++) {
    uint32_t reg = fsr_cp_reg(i); uint64_t a = area + 4 * fsr_cp_ix(reg);
    at[0] = 0xc0044000u; at[1] = 0u | (5u << 8) | (1u << 20); at[2] = reg >> 2; at[3] = 0; at[4] = (uint32_t)a; at[5] = (uint32_t)(a >> 32); at += 6;
  }
  return at;
}
/* The restore's table of a slot: pair i is (register offset in dwords from 0xb000, value), FSR_CP_NREG pairs. */
static uint64_t fsr_cp_pairs(int slot) { return fsr_cp_ctl() + FSR_CP_PAIRS + (uint64_t)slot * FSR_CP_PAIRS_SZ; }
static void fsr_cp_pairs_init(uint32_t t[FSR_CP_NSLOT][FSR_CP_PAIRS_SZ / 4]) {
  memset(t, 0, FSR_CP_NSLOT * FSR_CP_PAIRS_SZ);
  for (uint32_t s = 0; s < FSR_CP_NSLOT; s++) for (uint32_t i = 0; i < FSR_CP_NREG; i++) t[s][2 * i] = (fsr_cp_reg(i) - 0xb000u) >> 2;
}
static uint32_t *fsr_cp_pair_saves(uint32_t *at, uint64_t table) {   /* COPY_DATA register -> the value word of its pair */
  for (uint32_t i = 0; i < FSR_CP_NREG; i++) {
    uint64_t a = table + 8 * i + 4;
    at[0] = 0xc0044000u; at[1] = 0u | (5u << 8) | (1u << 20); at[2] = fsr_cp_reg(i) >> 2; at[3] = 0; at[4] = (uint32_t)a; at[5] = (uint32_t)(a >> 32); at += 6;
  }
  return at;
}
/* SOLIZ's block has no room for full S1/S3 saves. The restore's pairs table already holds the game's values (written by
 * fsr_cp_pair_saves right before our list changes them); these key registers are copied back after the restore, so the
 * injector checks the restore against that table. The full save remains for the copy stages. */
static const uint16_t FSR_CP_VREG[] = {0xb81c, 0xb820, 0xb824, 0xb830, 0xb834, 0xb848, 0xb84c, 0xb860,
                                       0xb900, 0xb904, 0xb908, 0xb90c, 0xb910};
#define FSR_CP_NVREG (sizeof FSR_CP_VREG / sizeof FSR_CP_VREG[0])
static uint32_t *fsr_cp_vsaves(uint32_t *at, uint64_t area) {
  for (uint32_t i = 0; i < FSR_CP_NVREG; i++) {
    uint32_t reg = FSR_CP_VREG[i]; uint64_t a = area + 4 * fsr_cp_ix(reg);
    at[0] = 0xc0044000u; at[1] = 0u | (5u << 8) | (1u << 20); at[2] = reg >> 2; at[3] = 0; at[4] = (uint32_t)a; at[5] = (uint32_t)(a >> 32); at += 6;
  }
  return at;
}
/* One LOAD_SH_REG_INDEX per register, each with a count of 2. Written before it was known whether the count is in
 * dwords or in pairs: in dwords each packet loads its pair; in pairs it loads its own and the next one, which holds
 * that register's saved value as well (the last packet's next pair is TMPRING, saved and never written). Either way
 * every register gets the game's value, and so it ran. The count is in pairs: the game's tables go on behind the
 * first `count` dwords with PGM_RSRC2 and the thread counts S1 holds (the log's "dwords after them"). One packet
 * with a count of 25 would do; not tried. */
static uint32_t *fsr_cp_restore(uint32_t *at, uint64_t table) {
  for (uint32_t i = 0; i + 1 < FSR_CP_NREG; i++) {
    uint64_t a = table + 8 * i;
    at[0] = 0xc0036300u; at[1] = (uint32_t)a; at[2] = (uint32_t)(a >> 32); at[3] = 0x80000000u; at[4] = 2; at += 5;
  }
  return at;
}
static uint32_t *fsr_cp_cs_flush(uint32_t *at) { at[0] = 0xc0004600u; at[1] = 0x407u; return at + 2; }   /* EVENT_WRITE CS_PARTIAL_FLUSH */
/* the block of one stage for one slot; patch: the dwords that receive n. Returns its words. */
static uint32_t fsr_cp_build(uint32_t *w, int stage, int slot, uint16_t *patch) {
  uint64_t ctl = fsr_cp_ctl(), gpu = ctl + FSR_CP_GPU + (uint64_t)slot * sizeof(struct fsr_cp_gpu);
  uint64_t save = ctl + FSR_CP_SAVE + (uint64_t)slot * 3 * FSR_CP_SAVE_SZ;
  const struct lp_pass *p = &g_lp->passes[fsr_cp_pass(slot)];
  uint32_t *at = w, v[128];
  fsr_cp_ours(v, slot);
  at = fsr_cp_cs_flush(at);                               /* apply's dispatches are done (they read the texture we read) */
  at[0] = 0xc0065800u; at[1] = 0; at[2] = 0xffffffffu; at[3] = 0xffffffu; at[4] = 0; at[5] = 0; at[6] = 0xa;
  at[7] = (1u << 7) | (1u << 8) | (1u << 9); at += 8;      /* ACQUIRE_MEM as LPZ's lists: K$, L0 and GL1 invalidated */
  at = gpu_ts(at, gpu + __builtin_offsetof(struct fsr_cp_gpu, c0));
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
  const int soliz = stage == FSR_CP_C && g_soliz.kit && g_soliz.list_words;
#else
  const int soliz = 0;
#endif
  if (!soliz) at = fsr_cp_saves(at, save);                /* S1: the game's values (left out with SOLIZ's list in the block: room) */
  if (stage != FSR_CP_S) at = fsr_cp_pair_saves(at, fsr_cp_pairs(slot));   /* and again, as the restore's table */
  if (stage != FSR_CP_S) for (uint32_t r = 0; r < FSR_CP_NRANGE; r++) at = sh(at, FSR_CP_RANGE[r].reg, FSR_CP_RANGE[r].n, v + fsr_cp_ix(FSR_CP_RANGE[r].reg));
  if (stage == FSR_CP_R) at = fsr_cp_saves(at, save + FSR_CP_SAVE_SZ);   /* S2: ours, as read back */
  if (stage == FSR_CP_C) { at[0] = 0xc0031500u; at[1] = p->gx; at[2] = p->gy; at[3] = 1; at[4] = 0x1u | 0x40u | 0x8000u; at += 5; }   /* as lp_emit */
  at = fsr_cp_cs_flush(at);
  at = gpu_ts(at, gpu + __builtin_offsetof(struct fsr_cp_gpu, c1));
  uint32_t b = (uint32_t)(at - w);                        /* sync: everything above done and written, then the PFP waits for the ME */
  at = barrier(at, gpu + __builtin_offsetof(struct fsr_cp_gpu, sync), 0);
  patch[0] = (uint16_t)(b + 5); patch[1] = (uint16_t)(b + 8 + 4);
  at[0] = 0xc0004200u; at[1] = 0; at += 2;                /* PFP_SYNC_ME */
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
  if (soliz) {                                            /* SOLIZ Lite's 15-pass list, inline: its own barriers, code and tables */
    memcpy(at, g_soliz.list[slot], 4u * g_soliz.list_words);
    at += g_soliz.list_words;
  }
#endif
  if (stage != FSR_CP_S) {
    at = fsr_cp_restore(at, fsr_cp_pairs(slot));          /* the game's values back, after the sync: the table is written */
    if (!soliz) at = fsr_cp_saves(at, save + 2 * FSR_CP_SAVE_SZ);   /* S3: what the game gets back */
    else at = fsr_cp_vsaves(at, save + 2 * FSR_CP_SAVE_SZ);         /* SOLIZ: key registers, checked against the pairs table */
  }
  uint64_t tag = gpu + __builtin_offsetof(struct fsr_cp_gpu, tag);   /* the tag, after a write-back of L2 (LPZ's barrier event) */
  at[0] = 0xc0064900u; at[1] = (0x30cu << 12) | (5u << 8) | 20u; at[2] = 0x40000000u; at[3] = (uint32_t)tag; at[4] = (uint32_t)(tag >> 32);
  at[5] = 0; at[6] = FSR_CP_TAG | (uint32_t)slot; at[7] = 0;
  patch[2] = patch[3] = (uint16_t)(at - w + 5); at += 8;
  return (uint32_t)(at - w);
}

struct fsr_cp_head {                     /* the control area up to FSR_CP_HEAD, as read */
  struct fsr_cp_rec rec[FSR_CP_NREC];
  struct fsr_cp_gpu gpu[FSR_CP_NSLOT];
  uint8_t pad0[FSR_CP_FLIP - FSR_CP_GPU - FSR_CP_NSLOT * sizeof(struct fsr_cp_gpu)];
  struct fsr_cp_flip flip[6], cap;
  uint8_t pad1[FSR_CP_SAVE - FSR_CP_CAPREC - sizeof(struct fsr_cp_flip)];
  uint32_t save[FSR_CP_NSLOT][3][128];
};
_Static_assert(__builtin_offsetof(struct fsr_cp_head, gpu) == FSR_CP_GPU && __builtin_offsetof(struct fsr_cp_head, flip) == FSR_CP_FLIP &&
               __builtin_offsetof(struct fsr_cp_head, cap) == FSR_CP_CAPREC && __builtin_offsetof(struct fsr_cp_head, save) == FSR_CP_SAVE &&
               sizeof(struct fsr_cp_head) == FSR_CP_HEAD, "copy control area layout");
static const char *const fsr_cp_reason[FSR_CP_NREASON] = {
  [FSR_CP_CTX] = "the thread's context slot changed during apply or holds no plausible address",
  [FSR_CP_LIVE] = "the context's command buffer is not recording (grow routine or argument, flags bit 0, or its pointers)",
  [FSR_CP_SPACE] = "too little free space between up and down",
  [FSR_CP_STATE] = "LPZ's FSR sequence is not live at the published address (stage, stop request, mode, allocation or block)",
  [FSR_CP_DESC] = "apply was handed another motion vector descriptor than the one the copy's table holds",
  [FSR_CP_RACE] = "disarmed by another call while this one checked",
};
#define FSR_CP_OBS 512u
#define FSR_CP_TAIL 3u                   /* appends at the end of a continuous window that are not judged */
struct fsr_cp_obs {
  struct fsr_cp_rec rec; int have, words;          /* words: 1 the inserted words read back as built, -1 not, 0 not read */
  uint32_t late, bad_i, bad_got, bad_built;        /* late: CPU flips between the append and the read (over 1: not read) */
  uint32_t execs, regs_bad[3], regs_first;         /* regs_bad: S1 against the first append's (s), S2 against ours (r), S3 against S1 */
  uint64_t c0, c1, seen_flips;                     /* the clocks of the first execution */
  uint64_t c1_last, c1_pend; int pend;             /* the last counted second clock; one seen once with the tag still n (unconfirmed) */
};
struct fsr_cp_fl { uint32_t list, n; uint64_t ts, flips; };
static int g_cp_level, g_cp_head_zero;
static int64_t fsr_now_ms(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000; }
static int64_t g_cp_t[4];                              /* a request's clock: its start, tables done, blocks armed, watch done */
static uint32_t g_cp_first[3][128];                /* the first append's S1, S2, S3 of a request, for the log */
static int64_t fsr_cp_elapsed(const struct timespec *t0) {
  struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
  return (now.tv_sec - t0->tv_sec) * 1000 + (now.tv_nsec - t0->tv_nsec) / 1000000;
}
static uint64_t fsr_cp_flips(pid_t pid) { uint64_t c = 0; kernel_proc_copyout(pid, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, calls), &c, 8); return c; }
static int fsr_cp_ctl_read(pid_t pid, struct fsr_cp *c) { return !kernel_proc_copyout(pid, FSR_CP_FIELD(va), c, sizeof *c); }
static uint32_t fsr_cp_taglist(const struct fsr_cp_flip *r) {   /* the newest copy a list found done: the larger n of both slots' tags */
  uint32_t n = 0;
  for (uint32_t s = 0; s < FSR_CP_NSLOT; s++) if ((uint32_t)(r->tag[s] >> 32) == (FSR_CP_TAG | s) && (uint32_t)r->tag[s] > n) n = (uint32_t)r->tag[s];
  return n;
}
static double fsr_cp_ms(uint64_t a, uint64_t b) { return ((double)a - (double)b) / 100000.0; }   /* GPU clock at 100 MHz */

/* The 128 dwords before the first insert, as the game left them (w, read with the inserted words while the chunk
 * still held them): walked as PM4 from the first offset at which a walk ends exactly at the insert; the compute
 * registers they set last, and those LOAD_SH_REG_INDEX loads, against S1. */
static void fsr_cp_span(pid_t pid, FILE *f, const uint32_t *w, uint32_t n, const uint32_t *s1) {
  static uint32_t last[128]; static uint8_t set[128];
  if (!n) { fprintf(f, "fsr: copy: the words before the insert were not read\n"); return; }
  uint32_t start = n;
  for (uint32_t s = 0; s < n && start == n; s++) {
    uint32_t i = s, np = 0;
    while (i < n && (w[i] >> 30) == 3) { i += ((w[i] >> 16) & 0x3fff) + 2; np++; }
    if (i == n && np >= 3) start = s;
  }
  if (start == n) { fprintf(f, "fsr: copy: the %u dwords before the insert do not end in whole PM4 packets\n", n); return; }
  memset(set, 0, sizeof set);
  fprintf(f, "fsr: copy: the %u dwords before the first insert, packets from dword %u (opcode and length):", n, start);
  for (uint32_t i = start; i < n; i += ((w[i] >> 16) & 0x3fff) + 2) {
    uint32_t op = (w[i] >> 8) & 0xff, cnt = ((w[i] >> 16) & 0x3fff) + 1;
    fprintf(f, " %02x(%u)", op, cnt + 1);
    if (op == 0x76 && cnt >= 2) for (uint32_t j = 1; j < cnt && i + 1 + j < n; j++) {     /* SET_SH_REG */
      uint32_t reg = 0xb000u + 4 * (w[i + 1] + j - 1), x = fsr_cp_ix(reg);
      if (reg >= 0xb800 && x < 128) { last[x] = w[i + 1 + j]; set[x] = 1; }
    }
  }
  fprintf(f, "\n");
  for (uint32_t i = start; i < n; i += ((w[i] >> 16) & 0x3fff) + 2) {
    uint32_t op = (w[i] >> 8) & 0xff, cnt = ((w[i] >> 16) & 0x3fff) + 1;
    if (op != 0x63 || cnt < 4 || i + 4 >= n) continue;          /* LOAD_SH_REG_INDEX: what it loads, from the game's memory */
    uint64_t a = ((uint64_t)w[i + 1] & ~3ull) | (uint64_t)w[i + 2] << 32; uint32_t m = w[i + 4], pr[64];
    fprintf(f, "fsr: copy:   LOAD_SH_REG_INDEX at dword %u: index %u, from %#lx, word 3 %#x, count %u:", i, w[i + 1] & 3, a, w[i + 3], m);
    if (m > 32 || fsr_copyout(pid, a, pr, 8 * m)) { fprintf(f, " not read\n"); continue; }
    for (uint32_t j = 0; j < m; j++) fprintf(f, " %08x", pr[j]);
    fprintf(f, "; the %u dwords after them:", m);      /* pairs too, if the count is in pairs */
    for (uint32_t j = m; j < 2 * m; j++) fprintf(f, " %08x", pr[j]);
    fprintf(f, "\n");
    if (w[i + 3] >> 31) for (uint32_t j = 0; j + 1 < m; j += 2) {   /* offset-and-data pairs, if the offsets count from 0xb000 */
      uint32_t reg = 0xb000u + 4 * (pr[j] & 0xffff), x = fsr_cp_ix(reg);
      fprintf(f, "fsr: copy:     register %#x (%s) = %#x\n", reg, reg >= 0xb800 && x < 128 ? fsr_cp_regname(reg) : "?", pr[j + 1]);
      if (reg >= 0xb800 && x < 128) { last[x] = pr[j + 1]; set[x] = 1; }   /* in packet order with the SET_SH_REGs only if none follows */
    }
  }
  uint32_t eq = 0, ne = 0;
  for (uint32_t q = 0; q < FSR_CP_NREG; q++) {
    uint32_t reg = fsr_cp_reg(q), x = fsr_cp_ix(reg);
    if (!set[x]) continue;
    if (last[x] == s1[x]) eq++;
    else { ne++; fprintf(f, "fsr: copy:   %#x (%s): the words set %#x, S1 holds %#x\n", reg, fsr_cp_regname(reg), last[x], s1[x]); }
  }
  fprintf(f, "fsr: copy: registers the game set or loaded in these words that S1 holds: %u equal, %u different\n", eq, ne);
}

/* Polls the control area every millisecond for `ms` and judges appends n0 + 1 ..; returns 1 if every check passed,
 * 0 if fewer appends than wanted were made or judged and those passed (no call of apply: menu, loading), -1 if a
 * check failed, -2 if arming failed. With arm != 0 it arms the routine itself, after its first read and right before
 * the first poll, and writes nothing to the log while it polls: the log is unbuffered, and a chunk is the game's
 * again a few flips after an append. (c1 armed first and logged: its first poll came 100 ms and more after the
 * append, the inserted words were read from a reused chunk and counted as wrong.) So the words at `up` are read
 * only in a poll at most one CPU flip after the append; later is "not read", which fails nothing. */
static int fsr_cp_watch(pid_t pid, FILE *f, const struct fsr_cp *m0, int stage, uint32_t want, uint32_t arm, int ms, const uint32_t ours[FSR_CP_NSLOT][128]) {
  static struct fsr_cp_head v;
  static struct fsr_cp_obs o[FSR_CP_OBS];
  static struct fsr_cp_fl fl[512];
  static uint32_t built[FSR_CP_NSLOT][FSR_CP_MAXW], got[FSR_CP_MAXW], pre[128];
  uint32_t npre = 0;
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
  const int soliz = stage == FSR_CP_C && g_soliz.kit && g_soliz.list_words;
#else
  const int soliz = 0;
#endif
  uint16_t patch[FSR_CP_NSLOT][FSR_CP_NPATCH]; uint32_t nw = 0;
  for (int s = 0; s < (int)FSR_CP_NSLOT; s++) nw = fsr_cp_build(built[s], stage, s, patch[s]);
  memset(o, 0, sizeof o);
  uint64_t ctl = fsr_cp_ctl(), last_ts[6] = {0}, flips0 = fsr_cp_flips(pid);
  uint32_t nfl = 0, polls = 0, fails = 0, n0 = m0->n, held = 0; struct fsr_cp m = *m0;
  if (!fsr_copyout(pid, ctl, &v, sizeof v)) for (int i = 0; i < 6; i++) last_ts[i] = v.flip[i].clock;
  if (arm && fsr_cp_put(pid, FSR_CP_FIELD(armed), arm, 4)) { fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4); fprintf(f, "fsr: copy: arming failed\n"); return -2; }
  struct timespec t0; clock_gettime(CLOCK_MONOTONIC, &t0);
  do {
    if (!fsr_cp_ctl_read(pid, &m) || fsr_copyout(pid, ctl, &v, sizeof v)) { fails++; if ((held = FSR_GAME_HELD(pid)) != 0) break; usleep(1000); continue; }
    uint64_t flips = fsr_cp_flips(pid);
    polls++;
    for (uint32_t n = n0 + 1; n != m.n + 1 && n - n0 <= FSR_CP_OBS; n++) {
      struct fsr_cp_obs *x = &o[n - n0 - 1];
      uint32_t s = n % FSR_CP_NSLOT;
      if (!x->have && v.rec[n % FSR_CP_NREC].n == n) {       /* n is written last; the words lie at up */
        x->rec = v.rec[n % FSR_CP_NREC]; x->have = 1;
        x->words = 0;
        x->late = flips > x->rec.flips ? (uint32_t)(flips - x->rec.flips) : 0;
        if (x->late <= 1 && !fsr_copyout(pid, x->rec.up, got, 4ull * nw)) {
          for (uint32_t i = 0; i < FSR_CP_NPATCH; i++) built[s][patch[s][i]] = n;
          x->words = memcmp(got, built[s], 4ull * nw) ? -1 : 1;
          if (x->words < 0) { uint32_t i = 0; while (got[i] == built[s][i]) i++;
            x->bad_i = i; x->bad_got = got[i]; x->bad_built = built[s][i]; }
          if (n == n0 + 1 && stage == FSR_CP_S) {            /* the game's words before the first insert, for the log */
            npre = x->rec.at < 128 ? x->rec.at : 128;
            if (npre && fsr_copyout(pid, x->rec.up - 4ull * npre, pre, 4ull * npre)) npre = 0;
          }
        }
      }
      uint64_t tag = v.gpu[s].tag;
      if ((uint32_t)tag != n || (uint32_t)(tag >> 32) != (FSR_CP_TAG | s)) continue;
      if (!x->execs) {
        x->execs = 1; x->c0 = v.gpu[s].c0; x->c1 = x->c1_last = v.gpu[s].c1; x->seen_flips = flips;
        const uint32_t (*sv)[128] = v.save[s];
        if (n == n0 + 1 && !soliz) memcpy(g_cp_first, sv, sizeof g_cp_first);
        for (uint32_t q = 0; q < FSR_CP_NREG; q++) {
          uint32_t i = fsr_cp_ix(fsr_cp_reg(q)), ranged = fsr_cp_reg(q) != FSR_CP_TMPRING;
          if (!soliz && sv[0][i] != g_cp_first[0][i]) x->regs_bad[0]++;
          if (!soliz && stage == FSR_CP_R && ranged && sv[1][i] != ours[s][i]) x->regs_bad[1]++;
          if (!soliz && stage != FSR_CP_S && ranged && sv[2][i] != sv[0][i]) x->regs_bad[2]++;
        }
        if (soliz && stage != FSR_CP_S) {   /* S3 subset: the restored key registers against the restore table's game values */
          static uint32_t pt[FSR_CP_PAIRS_SZ / 4];
          if (fsr_copyout(pid, ctl + FSR_CP_PAIRS + (uint64_t)s * FSR_CP_PAIRS_SZ, pt, FSR_CP_PAIRS_SZ)) x->regs_bad[2]++;
          else for (uint32_t q = 0; q < FSR_CP_NVREG; q++) {
            uint32_t reg = FSR_CP_VREG[q], i = fsr_cp_ix(reg), pi = FSR_CP_NREG;
            for (uint32_t j = 0; j < FSR_CP_NREG; j++) if (fsr_cp_reg(j) == reg) { pi = j; break; }
            if (pi == FSR_CP_NREG || sv[2][i] != pt[2 * pi + 1]) x->regs_bad[2]++;
          }
        }
      } else {
        /* A second clock that changed with the tag still n: executed again, or append n + 2 of the same slot in progress
         * (it writes c0, c1, its sync and only then its tag; run 34 counted such polls as "more than once", two frames
         * apart). Counted only when the same new clock is seen again in a later poll and the slot's sync is still n:
         * an append in progress finishes within microseconds, and its sync and tag end the comparison. */
        uint64_t c1 = v.gpu[s].c1;
        if (c1 == x->c1_last || v.gpu[s].sync != n) x->pend = 0;
        else if (x->pend && c1 == x->c1_pend) { x->execs++; x->c1_last = c1; x->pend = 0; }   /* written again: executed again */
        else { x->pend = 1; x->c1_pend = c1; }
      }
    }
    for (uint32_t i = 0; i < 6; i++) {
      if (v.flip[i].clock == last_ts[i]) continue;
      last_ts[i] = v.flip[i].clock;
      if (nfl < 512) fl[nfl++] = (struct fsr_cp_fl){i, fsr_cp_taglist(&v.flip[i]), v.flip[i].clock, flips};
    }
    fsr_menu_idle(pid);                  /* the menu, every 10 ms; nothing in it that takes long (see there) */
    usleep(1000);
  } while (fsr_cp_elapsed(&t0) < ms);
  fsr_menu_pay(f);
  if (held) {                            /* polls refused, not unanswered: nothing to judge */
    fprintf(f, "fsr: copy: %d ms, %u polls: the game stopped or began closing in the window (appends n %u..%u): INCOMPLETE (nothing judged, nothing failed)\n",
            ms, polls, n0 + 1, m.n);
    return 0;
  }
  for (uint32_t i = 1; i < nfl; i++) { struct fsr_cp_fl x = fl[i]; uint32_t j = i; while (j && fl[j - 1].ts > x.ts) { fl[j] = fl[j - 1]; j--; } fl[j] = x; }
  /* with continuous arming the window ends while the newest appends may not have run or been seen: not judged */
  uint32_t made = m.n - n0, tail = want == FSR_MK_RUN ? (made < FSR_CP_TAIL ? made : FSR_CP_TAIL) : 0, judged = made - tail;
  uint32_t shown = judged < FSR_CP_OBS ? judged : FSR_CP_OBS, once = 0, again = 0, unseen = 0, wbad = 0, wok = 0, wlate = 0, rbad = 0, rel[4] = {0};
  double tmin = 1e9, tmax = 0, tsum = 0, dmin = 1e9, dmax = -1e9, dsum = 0; uint32_t tn = 0, dn = 0;
  fprintf(f, "fsr: copy: %d ms, %u polls (%u failed), %lu CPU flips; appends n %u..%u (%u); %u flip list records\n",
          ms, polls, fails, (unsigned long)(fsr_cp_flips(pid) - flips0), n0 + 1, m.n, made, nfl);
  for (int i = 0; i < FSR_CP_NREASON; i++) if (m.refused[i] != m0->refused[i])
    fprintf(f, "fsr: copy: %u armed calls appended nothing: %s\n", m.refused[i] - m0->refused[i], fsr_cp_reason[i]);
  for (uint32_t k = 0; k < shown; k++) {
    const struct fsr_cp_obs *x = &o[k];
    uint32_t n = n0 + 1 + k;
    if (!x->execs) unseen++; else if (x->execs == 1) once++; else again++;
    if (x->words < 0) wbad++; else if (x->words > 0) wok++; else if (x->have && x->late > 1) wlate++;
    if (x->words < 0) fprintf(f, "fsr: copy n=%u: inserted word %u reads %08x, built %08x, read %u CPU flips after the append\n", n, x->bad_i, x->bad_got, x->bad_built, x->late);
    int bad = (stage == FSR_CP_R && x->regs_bad[1]) || (stage != FSR_CP_S && x->regs_bad[2]);
    if (x->execs && bad) rbad++;
    if (x->execs) { double t = fsr_cp_ms(x->c1, x->c0); if (t < tmin) tmin = t; if (t > tmax) tmax = t; tsum += t; tn++; }
    const struct fsr_cp_fl *first = 0;
    for (uint32_t j = 0; j < nfl && !first; j++) if (fl[j].n >= n) first = &fl[j];
    int r = first && x->have ? (int)((first->list % LP_NVAR + LP_NVAR - x->rec.hist % LP_NVAR) % LP_NVAR) : 3;
    if (x->execs) rel[r]++;
    if (x->execs && first) { double d = fsr_cp_ms(first->ts, x->c1); if (d < dmin) dmin = d; if (d > dmax) dmax = d; dsum += d; dn++; }
    if (k >= 12 && k + 4 < shown) { if (k == 12) fprintf(f, "fsr: copy: ... (rows 13 to %u left out)\n", shown - 4); continue; }
    if (!x->have) fprintf(f, "fsr: copy n=%u: no record read\n", n);
    else fprintf(f, "fsr: copy n=%u: context %#lx, words at dword %u of the chunk (%s), flags %#x, hist %u, CPU flip %lu\n", n, x->rec.ctx, x->rec.at,
                 x->words > 0 ? "read back as built" : x->words < 0 ? "NOT as built" : x->late > 1 ? "not read: seen too late" : "not read",
                 x->rec.flags, x->rec.hist, (unsigned long)x->rec.flips);
    if (!x->execs) { fprintf(f, "fsr: copy n=%u:   NOT executed within the window\n", n); continue; }
    fprintf(f, "fsr: copy n=%u:   executed %s, %.3f ms from the first clock to the second", n,
            x->execs == 1 ? "once" : "MORE THAN ONCE", fsr_cp_ms(x->c1, x->c0));
    if (soliz) { if (stage != FSR_CP_S) fprintf(f, "; S1 not saved (SOLIZ block); S3 subset against the pairs table: %u different", x->regs_bad[2]); }
    else {
      fprintf(f, "; S1 against the first append's: %u different", x->regs_bad[0]);
      if (stage == FSR_CP_R) fprintf(f, "; S2 against the copy's values: %u different", x->regs_bad[1]);
      if (stage != FSR_CP_S) fprintf(f, "; S3 against S1: %u different", x->regs_bad[2]);
    }
    fprintf(f, "\n");
    if (first) fprintf(f, "fsr: copy n=%u:   first flip list to have it: list %u, %.3f ms after its second clock: %s\n", n, first->list, fsr_cp_ms(first->ts, x->c1),
                       r == 0 ? "the list of the next flip after the append" : r == 1 ? "one flip later" : r == 2 ? "two flips later" : "unknown (no record)");
  }
  if (made) {                            /* the registers of the first append */
    fprintf(f, "fsr: copy: registers of n=%u (%s%s%s):\n", n0 + 1, soliz ? "SOLIZ block: S1 not saved, S3 key registers after the restore" : "S1 the game's after apply",
            !soliz && stage == FSR_CP_R ? ", S2 the copy's as read back" : "", !soliz && stage != FSR_CP_S ? ", S3 after the restore" : "");
    if (!soliz) for (uint32_t q = 0; q < FSR_CP_NREG; q++) {
      uint32_t reg = fsr_cp_reg(q), i = fsr_cp_ix(reg);
      fprintf(f, "fsr: copy:   %#06x %-22s S1 %08x", reg, fsr_cp_regname(reg), g_cp_first[0][i]);
      if (stage == FSR_CP_R) fprintf(f, "  S2 %08x (set %08x)%s", g_cp_first[1][i], reg == FSR_CP_TMPRING ? g_cp_first[0][i] : ours[(n0 + 1) % FSR_CP_NSLOT][i],
                                     reg != FSR_CP_TMPRING && g_cp_first[1][i] != ours[(n0 + 1) % FSR_CP_NSLOT][i] ? " DIFFERENT" : "");
      if (stage != FSR_CP_S) fprintf(f, "  S3 %08x%s", g_cp_first[2][i], g_cp_first[2][i] != g_cp_first[0][i] ? " DIFFERENT" : "");
      fprintf(f, "\n");
    }
    else if (stage != FSR_CP_S) fprintf(f, "fsr: copy:   checked against the pairs table: %u registers (%u different on the first append)\n", (unsigned)FSR_CP_NVREG, o[0].regs_bad[2]);
  }
  if (stage == FSR_CP_S && made && o[0].execs && o[0].words) fsr_cp_span(pid, f, pre, npre, g_cp_first[0]);
  /* a failed check: an insert not run exactly once, a register check, or words that read otherwise while the chunk
   * was the append's. Words nobody read in time fail nothing, but at least one append's must have been read */
  int fine = once == shown && !again && !unseen && !wbad && !rbad;
  int read_ok = wok || g_cp_level >= 6;                 /* after c10 the words are proven; cap is a single append */
  int ok = !fine ? -1 : shown && (want == FSR_MK_RUN || made == want) && read_ok ? 1 : 0;
#ifdef FSR_CP_SELFARM
  /* c6 arms itself, unattended: appends at the window's end that did not run (the game paused right after them: its
   * worker's chunk waits) make the request incomplete, not failed. One that did not run while a later one did is still
   * a failure. */
  uint32_t tail_unseen = 0;
  for (uint32_t k = shown; k-- > 0 && !o[k].execs;) tail_unseen++;
  if (unseen && unseen == tail_unseen && once + tail_unseen == shown && !again && !wbad && !rbad) ok = 0;
  if (tail_unseen) fprintf(f, "fsr: copy: %u appends at the window's end did not run within it (the game paused?)%s\n", tail_unseen,
                           unseen == tail_unseen ? ": incomplete, not failed" : "");
#endif
  fprintf(f, "fsr: copy: summary: %u appended, %u executed once, %u more than once, %u not seen; words read back as built %u, not as built %u, seen too late to read %u; "
          "appends with a register check failed %u; first list to have it: next flip %u, one later %u, two later %u, none %u",
          made, once, again, unseen, wok, wbad, wlate, rbad, rel[0], rel[1], rel[2], rel[3]);
  if (tn) fprintf(f, "; GPU time between the clocks %.3f / %.3f / %.3f ms (min / mean / max)", tmin, tsum / tn, tmax);
  if (dn) fprintf(f, "; second clock to that list %.3f / %.3f / %.3f ms", dmin, dsum / dn, dmax);
  if (want == FSR_MK_RUN) fprintf(f, "; the last %u appends of the window not judged (continuous: they may not have run or been seen yet)", tail);
  if (judged > shown) fprintf(f, "; %u more not judged (only the first %u are kept)", judged - shown, FSR_CP_OBS);
  fprintf(f, ": %s\n", ok > 0 ? "PASS" : ok ? "FAIL" : shown && !read_ok ? "INCOMPLETE (no append's words were read in time; nothing failed)" :
          want == FSR_MK_RUN ? "INCOMPLETE (no append to judge in the window; nothing failed)" : "INCOMPLETE (fewer appends than asked for; nothing failed)");
  return ok;
}

/* FSR_RES_PCT (menu_logic.h: 60 by default, or 50 or 55): the injector's render resolution and
 * the size the sequence's copy is built for (tools/fsr/sequence.py) must be one. The host tests have no menu_logic.h. */
#ifdef FSR_RES_TOGGLE
/* FSR_RES_PCT=toggle: the render size of this session's sequence (lsfg_build.h, lp_ft_select), at run time */
_Static_assert(FSR_RES_W60 == 2304 && FSR_RES_H60 == 1296 && FSR_RES_W55 == 2112 && FSR_RES_H55 == 1188 &&
               FSR_RES_W50 == 1920 && FSR_RES_H50 == 1080 &&
               FSR_CP_W == FSR_RES_W60 && FSR_CP_H == FSR_RES_H60,
               "FSR_RES_PCT=toggle: the sequences' render sizes (tools/fsr/restoggle.py), fsr_copy.h the 60% one's");
#define FSR_CP_RW (g_fsr_res->w)
#define FSR_CP_RH (g_fsr_res->h)
#elif defined(FSR_RES_PCT)
#define FSR_UP_RES FSR_RES_STR(FSR_RES_PCT)
_Static_assert(FSR_CP_W == 3840 * FSR_RES_PCT / 100 && FSR_CP_H == 2160 * FSR_RES_PCT / 100,
               "the sequence's render size (tools/fsr/sequence.py) is not FSR_RES_PCT's, which boot3 renders the game at");
#else
#define FSR_UP_RES "60"
#endif
#ifndef FSR_RES_TOGGLE
#define FSR_CP_RW FSR_CP_W
#define FSR_CP_RH FSR_CP_H
#endif
static int fsr_cp_verify_tables(pid_t pid, FILE *f) {
  const uint32_t *d = g_fsr_hook[0];
  static uint32_t want[1024], have[1024];
  if (g_lp->table_sz <= 0 || (size_t)g_lp->table_sz > sizeof want) { fprintf(f, "fsr: copy: refused: tables of %d bytes\n", g_lp->table_sz); return -1; }
  for (int slot = 0; slot < (int)FSR_CP_NSLOT; slot++) {
    const struct lp_pass *p = &g_lp->passes[fsr_cp_pass(slot)];
    const struct lp_kernel *kk = &g_lp->kernels[p->k];
    memset(want, 0, sizeof want);
    lp_build_table(want, p, 0);
    int found = 0; for (uint32_t i = 0; i + 8 <= (uint32_t)g_lp->table_sz / 4; i++) if (!memcmp(want + i, d, 32)) found = 1;
    if (p->mode != 11 || kk->npush != 2 || kk->scratch || p->ref[0] != -44 || !found ||
        fsr_copyout(pid, fsr_cp_table(slot), have, g_lp->table_sz) || memcmp(want, have, g_lp->table_sz)) {
      fprintf(f, "fsr: copy: refused: the copy pass of slot %d or its table in memory is not as built (descriptor in it: %d)\n", slot, found); return -1; }
  }
  return 1;
}

/* The motion vector descriptor apply is handed, into the copy pass' table (a rebuild of LPZ's tables), checked.
 * 1: done; 0: no call of the upscaler seen (may change); -1: refused */
static int fsr_cp_desc(pid_t pid, FILE *f, struct mh_state *s) {
  if (!fsr_up_watch(pid, f, 500, 0)) { fprintf(f, "fsr: copy: refused: no call of the upscaler seen (menu or loading?)\n"); return 0; }
  const uint32_t *d = g_fsr_hook[0];
  uint32_t w = ((d[2] & 0x3fff) << 2 | d[1] >> 30) + 1, h = ((d[2] >> 14) & 0x3fff) + 1, fmt = (d[1] >> 20) & 0x1ff;
  if (!d[3] || !fsr_dbase(d) || w != FSR_CP_RW || h != FSR_CP_RH || fmt != 29) {
#ifdef FSR_RES_TOGGLE
    fprintf(f, "fsr: copy: refused: the motion vector texture is %ux%u format %u, this session's sequence copies %ux%u format 29 (res_pct=%d)\n", w, h, fmt, FSR_CP_RW, FSR_CP_RH, g_fsr_res->pct); return -1; }
#else
    fprintf(f, "fsr: copy: refused: the motion vector texture is %ux%u format %u, the build copies %ux%u format 29 (res_pct=" FSR_UP_RES ")\n", w, h, fmt, FSR_CP_RW, FSR_CP_RH); return -1; }
#endif
  /* LPZ's tables hold the descriptors apply was handed as of their last build. Rebuilt only when those changed since
   * this function's last rebuild (every stage of the ladder did it: 0.46 MB of tables and eight lists each time,
   * with the main loop standing); the check below reads the copy pass' tables back either way. */
  static uint32_t built_for[4][8]; static uint64_t built_va;
  if (built_va != g_va || memcmp(built_for, g_fsr_hook, sizeof built_for)) {
    if (!lsfg_rebuild(pid, f, s)) { fprintf(f, "fsr: copy: refused: LPZ's tables could not be rebuilt\n"); return -1; }
    memcpy(built_for, g_fsr_hook, sizeof built_for); built_va = g_va;
  }
  return fsr_cp_verify_tables(pid, f);
}

struct fsr_cp_req { const char *file, *name; int stage; uint32_t want; int cap, need, give, ms; };
static const struct fsr_cp_req FSR_CP_REQS[] = {
  {"/data/lpz/fsr_copy_off", "off", 0, 0, 0, 0, 0, 0},
  {"/data/lpz/fsr_copy_s1", "s1", FSR_CP_S, 1, 0, 0, 1, 3000},     {"/data/lpz/fsr_copy_s10", "s10", FSR_CP_S, 10, 0, 1, 2, 4000},
  {"/data/lpz/fsr_copy_r1", "r1", FSR_CP_R, 1, 0, 2, 3, 3000},     {"/data/lpz/fsr_copy_r10", "r10", FSR_CP_R, 10, 0, 3, 4, 4000},
  {"/data/lpz/fsr_copy_c1", "c1", FSR_CP_C, 1, 0, 4, 5, 3000},     {"/data/lpz/fsr_copy_c10", "c10", FSR_CP_C, 10, 0, 5, 6, 4000},
  {"/data/lpz/fsr_copy_cap", "cap", FSR_CP_C, 1, 1, 5, 0, 3000},   {"/data/lpz/fsr_copy_run", "run", FSR_CP_C, FSR_MK_RUN, 0, 6, 0, 10000},
};
static const char *const FSR_CP_LADDER[] = {"s1", "s10", "r1", "r10", "c1", "c10", "c10"};

/* Prepare and read back both copy slots. The caller arms them last. */
static int fsr_cp_prepare(pid_t pid, FILE *f, struct mh_state *s, const struct fsr_cp_req *q, uint32_t appends) {
  static uint8_t zero[FSR_CP_HEAD], blk[FSR_CP_NSLOT * FSR_CP_BLK_SZ], back[FSR_CP_NSLOT * FSR_CP_BLK_SZ];
  static uint32_t tbl[FSR_CP_NSLOT][FSR_CP_PAIRS_SZ / 4], tback[FSR_CP_NSLOT][FSR_CP_PAIRS_SZ / 4];
  fsr_cp_pairs_init(tbl);
  uint16_t patch[FSR_CP_NSLOT][FSR_CP_NPATCH]; uint32_t nw[FSR_CP_NSLOT];
  memset(blk, 0, sizeof blk);
  for (int slot = 0; slot < (int)FSR_CP_NSLOT; slot++) nw[slot] = fsr_cp_build((uint32_t *)(blk + slot * FSR_CP_BLK_SZ), q->stage, slot, patch[slot]);
  if (nw[0] != nw[1] || nw[0] > FSR_CP_MAXW || memcmp(patch[0], patch[1], sizeof patch[0])) { fprintf(f, "fsr: copy: refused: blocks of %u and %u words\n", nw[0], nw[1]); return -2; }
  uint64_t ctl = fsr_cp_ctl();
#ifdef FSR_DRS
  if (s->drs_hold) {
    /* The old lists have drained and the copy is disarmed. Initialize the
     * complete control image in one transfer, including both prepared slots. */
    static uint8_t image[0x10000], check[0x10000];
    _Static_assert(FSR_CP_END <= sizeof image, "control image bounds");
    if (FT.images[FSR_CP_CTL_IMG].size != sizeof image) return -2;
    memset(image, 0, sizeof image);
    memcpy(image + FSR_CP_BLK, blk, sizeof blk);
    memcpy(image + FSR_CP_PAIRS, tbl, sizeof tbl);
    if (upload(pid, ctl, image, sizeof image, f, "DRS copy control") ||
        fsr_copyout(pid, ctl, check, sizeof check) || memcmp(image, check, sizeof check)) {
      fprintf(f, "fsr: DRS control image verification failed\n");
      return -2;
    }
  } else
#endif
  if ((!g_cp_head_zero && upload(pid, ctl, zero, sizeof zero, f, "fsr copy") != 0) || upload(pid, ctl + FSR_CP_BLK, blk, sizeof blk, f, "fsr blocks") != 0 ||
      fsr_copyout(pid, ctl + FSR_CP_BLK, back, sizeof back) || memcmp(blk, back, sizeof blk) ||
      upload(pid, ctl + FSR_CP_PAIRS, tbl, sizeof tbl, f, "fsr pairs") != 0 ||
      fsr_copyout(pid, ctl + FSR_CP_PAIRS, tback, sizeof tback) || memcmp(tbl, tback, sizeof tbl)) { fprintf(f, "fsr: copy: refused: the blocks could not be written\n"); return -2; }
  g_cp_head_zero = 1;
  int rc = kernel_proc_copyin(pid, patch[0], FSR_CP_FIELD(patch), sizeof patch[0]) || kernel_proc_copyin(pid, g_fsr_hook[0], FSR_CP_FIELD(desc), 32) ||
           fsr_cp_put(pid, FSR_CP_FIELD(nwords), nw[0], 4) || fsr_cp_put(pid, FSR_CP_FIELD(ctl), ctl, 8) || fsr_cp_put(pid, FSR_CP_FIELD(va), s->va, 8) ||
           fsr_cp_put(pid, FSR_CP_FIELD(cap), (uint32_t)q->cap, 4) ||
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
           /* SOLIZ passes: the hook writes this frame's constants into the page right after apply, before the
            * block is inserted; a block without SOLIZ's list leaves the field 0 and does not touch the page. */
           fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb), (g_soliz.kit && g_soliz.list_words) ? g_soliz.uniform_va : 0ull, 8) ||
           fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb) + 8, (g_soliz.kit && g_soliz.list_words) ? g_soliz.uniform_va2 : 0ull, 8) ||
#else
           fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb), 0ull, 8) || fsr_cp_put(pid, FSR_CP_FIELD(soliz_cb) + 8, 0ull, 8) ||
#endif
           0;                         /* armed last: by the watch, when it polls */
  if (rc) { fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4); fprintf(f, "fsr: copy: arming failed\n"); return -2; }
  fprintf(f, "fsr: copy: %s armed: stage %c, %u words a block (patched at %u %u %u), %s at CPU flip %lu; appends so far %u; control area %#lx, images %#lx %#lx\n",
          q->name, "src"[q->stage], nw[0], patch[0][0], patch[0][1], patch[0][2], q->want == FSR_MK_RUN ? "continuous" : q->want == 1 ? "one append" : "ten appends",
          (unsigned long)fsr_cp_flips(pid), appends, ctl, lp_img_addr(FSR_CP_IMG0), lp_img_addr(FSR_CP_IMG1));
  return 1;
}

/* One request. Returns 1 passed, 0 incomplete (or nothing to run yet: no call of the upscaler), -1 a check failed (the
 * kill switch is set), -2 refused. */
static int fsr_copy(pid_t pid, FILE *f, struct mh_state *s, const struct fsr_cp_req *q) {
  struct fsr_cp m;
  if (!g_fsr_up) { fprintf(f, "fsr: copy: the upscaler hook is not installed\n"); return -2; }
  if (!q->want) {
    fsr_cp_kill(pid, f, "requested");
    if (fsr_cp_ctl_read(pid, &m)) { uint32_t n = m.n; usleep(1000000); fsr_cp_ctl_read(pid, &m);
      fprintf(f, "fsr: copy: off: kill %u, armed %u, appends %u -> %u in the second after\n", m.kill, m.armed, n, m.n); }
    return 1;
  }
  if (s->stage != 5 || s->pipe_kind != FSR_MK_PIPE || s->pipe_kind > LP_NPIPES || LP_PIPES[s->pipe_kind - 1] != &FT || g_lp != &FT) {
    fprintf(f, "fsr: copy: only with modo=fsrteste running (stage %d, pipe %u)\n", s->stage, s->pipe_kind); return -2; }
  if (!fsr_cp_ctl_read(pid, &m)) { fprintf(f, "fsr: copy: the routine's block cannot be read\n"); return -2; }
  if (m.kill) { fprintf(f, "fsr: copy: refused: the kill switch is set; close the game, send the payload again, start the game\n"); return -2; }
  int watch = m.armed == FSR_MK_RUN && q->want == FSR_MK_RUN;
  if (m.armed && !watch) { fprintf(f, "fsr: copy: refused: still armed (%u left); wait for its summary, or fsr_copy_off\n", m.armed); return -2; }
  if (g_cp_level < q->need) { fprintf(f, "fsr: copy: refused: %s needs %s to have passed first\n", q->name, FSR_CP_LADDER[q->need - 1]); return -2; }
  if (s->use_ib) { fprintf(f, "fsr: copy: refused: lista_ib=1 (the capture needs lista_ib=0; set it in config.txt)\n"); return -2; }
  static uint32_t ours[FSR_CP_NSLOT][128];
  for (int slot = 0; slot < (int)FSR_CP_NSLOT; slot++) fsr_cp_ours(ours[slot], slot);
  uint32_t cap0 = s->cap_done;
  g_cp_t[0] = g_cp_t[1] = g_cp_t[2] = g_cp_t[3] = fsr_now_ms();
  if (!watch) {
    int d = fsr_cp_desc(pid, f, s);
    g_cp_t[1] = g_cp_t[2] = g_cp_t[3] = fsr_now_ms();
    if (d <= 0) return d ? -2 : 0;
    if (fsr_cp_prepare(pid, f, s, q, m.n) != 1) return -2;
  } else fprintf(f, "fsr: copy: watching, armed continuous at CPU flip %lu; appends so far %u\n", (unsigned long)fsr_cp_flips(pid), m.n);
  g_cp_t[2] = fsr_now_ms();
  int ok = fsr_cp_watch(pid, f, &m, q->stage, q->want, watch ? 0 : q->want, q->ms, (const uint32_t (*)[128])ours);
  g_cp_t[3] = fsr_now_ms();
  if (ok == -2) { fsr_cp_put(pid, FSR_CP_FIELD(cap), 0, 4); return FSR_GAME_HELD(pid) ? 0 : -2; }   /* arming refused by the guard: incomplete */
  if (q->want != FSR_MK_RUN) { struct fsr_cp e; if (fsr_cp_ctl_read(pid, &e) && e.armed) { fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4); fprintf(f, "fsr: copy: disarmed with %u appends unused\n", e.armed); } }
  fsr_cp_put(pid, FSR_CP_FIELD(cap), 0, 4);
  if (fsr_cp_ctl_read(pid, &m) && m.ret) fprintf(f, "fsr: copy: apply returns to %#lx in the game\n", m.ret);
  if (ok < 0) { fsr_cp_kill(pid, f, "a check failed"); fprintf(f, "fsr: copy: done (%s FAILED; nothing more until the payload is sent again)\n", q->name); return -1; }
  if (!ok) { fprintf(f, "fsr: copy: done (%s incomplete: ask again in gameplay)\n", q->name); return 0; }
  if (q->give > g_cp_level) g_cp_level = q->give;
  if (q->cap) {                          /* the capture ran in the list of the next flip after the append: its files */
    struct mh_state now; uint32_t done = cap0;
    for (int i = 0; i < 40 && done == cap0; i++) { if (!kernel_proc_copyout(pid, MH_STATE_ADDR, &now, sizeof now)) done = now.cap_done; if (done == cap0) usleep(50000); }
    if (done == cap0) fprintf(f, "fsr: copy: cap: LPZ's capture did not run\n");
    else {
      struct fsr_cp_head v;
      if (!fsr_copyout(pid, fsr_cp_ctl(), &v, sizeof v))
        fprintf(f, "fsr: copy: cap: copy n=%u in image %u; the capture section found the copies n=%u (slot 0 tag %#lx, slot 1 tag %#lx)%s\n", m.n, m.n % FSR_CP_NSLOT,
                fsr_cp_taglist(&v.cap), (unsigned long)v.cap.tag[0], (unsigned long)v.cap.tag[1],
                fsr_cp_taglist(&v.cap) == m.n ? ": the copy ran before the capture read the texture" : ": NOT the copy of this request (the pair is not one frame)");
      fsr_dump(pid, f, s, g_lp);
      fprintf(f, "fsr: copy: cap: files written; tools/fsr/check-copy.py <folder> <manifest>\n");
    }
  }
  fprintf(f, "fsr: copy: done (%s passed%s)\n", q->name, q->want == FSR_MK_RUN ? "; still armed: fsr_copy_off ends it" : "");
  return 1;
}

/* /data/lpz/fsr_copy_auto: the ladder s1, s10, r1, r10, c1, c10 and then run, each only after the one before passed.
 * A stage that passed earlier in this injector's life is skipped; an incomplete one (or one that saw no call of the
 * upscaler) is asked again after FSR_CP_AUTO_WAIT_US, up to FSR_CP_AUTO_RETRY times; a failed one ends it, with the
 * kill switch set by that stage as always; a refused one ends it too. Every stage writes its own lines. */
#ifndef FSR_CP_AUTO_WAIT_US
#define FSR_CP_AUTO_WAIT_US 2000000
#endif
#define FSR_CP_AUTO_RETRY 5
static void fsr_copy_auto(pid_t pid, FILE *f, struct mh_state *s) {
  static const char *const STAGES[] = {"s1", "s10", "r1", "r10", "c1", "c10", "run"};
  for (unsigned i = 0; i < sizeof STAGES / sizeof STAGES[0]; i++) {
    const struct fsr_cp_req *q = 0;
    for (unsigned j = 0; j < sizeof FSR_CP_REQS / sizeof FSR_CP_REQS[0]; j++) if (!strcmp(FSR_CP_REQS[j].name, STAGES[i])) q = &FSR_CP_REQS[j];
    if (q->give && g_cp_level >= q->give) { fprintf(f, "fsr: copy: auto: %s passed before, skipped\n", q->name); continue; }
    int rc = 0;
    for (int t = 0; t <= FSR_CP_AUTO_RETRY; t++) {
      if (t) usleep(FSR_CP_AUTO_WAIT_US);
      kernel_proc_copyout(pid, MH_STATE_ADDR, s, sizeof *s);   /* LPZ's state as it is now (stage, mode, captures) */
      if (FSR_GAME_HELD(pid)) { fprintf(f, "fsr: copy: done (auto stopped at %s: the game is stopped or closing)\n", q->name); return; }
      fprintf(f, "fsr: copy: auto: %s%s\n", q->name, t ? " again" : "");
      if ((rc = fsr_copy(pid, f, s, q)) != 0) break;
    }
    if (rc != 1) { fprintf(f, "fsr: copy: done (auto stopped at %s: %s)\n", q->name, rc == 0 ? "incomplete" : rc == -1 ? "FAILED" : "refused"); return; }
  }
  fprintf(f, "fsr: copy: done (auto passed; still armed: fsr_copy_off ends it)\n");
}

#ifdef FSR_CP_SELFARM
static int g_ca_manual;                  /* /data/lpz/fsr_copy_noauto at the start: the trigger files only, as c4 and c5 */
static FILE *g_fsr_blog;                 /* the buffered handle on the log (see fsr_menu_idle's section) */
#endif
/* the trigger files, checked once a second by the injector's main loop */
static int fsr_copy_poll(pid_t pid, FILE *f, struct mh_state *s) {
#ifdef FSR_CP_SELFARM
  if (!g_ca_manual) {                    /* c6: fsr_copy_auto is a request to the automatic arming (fsr_copy_tick) */
    for (unsigned i = 0; i < sizeof FSR_CP_REQS / sizeof FSR_CP_REQS[0]; i++)
      if (!access(FSR_CP_REQS[i].file, F_OK)) { remove(FSR_CP_REQS[i].file); fsr_copy(pid, f, s, &FSR_CP_REQS[i]); return 1; }
    return 0;
  }
#endif
  if (!access("/data/lpz/fsr_copy_auto", F_OK)) { remove("/data/lpz/fsr_copy_auto"); fsr_copy_auto(pid, f, s); return 1; }
  for (unsigned i = 0; i < sizeof FSR_CP_REQS / sizeof FSR_CP_REQS[0]; i++)
    if (!access(FSR_CP_REQS[i].file, F_OK)) { remove(FSR_CP_REQS[i].file); fsr_copy(pid, f, s, &FSR_CP_REQS[i]); return 1; }
  return 0;
}

#ifdef FSR_CP_SELFARM
/* ---- c6 (stream-measure.md, step 6): the copy arms itself (FSR_AUTO=0 leaves this out: FSR_CP_SELFARM) ----
 *
 * Automatic arming, once a second from the injector's main loop (fsr_copy_tick), one step at a time, so that the loop
 * is never held for more than one stage's watch (1.5 to 3.5 s):
 *   off      /data/lpz/fsr_copy_noauto at the start (the trigger files of c4 and c5 alone), or the guard file
 *            /data/lpz/fsr_copy_em_teste found at the start (an attempt before did not finish: a crash inside the ladder
 *            must not repeat at every start), or the kill switch, or too many refusals. /data/lpz/fsr_copy_auto starts
 *            again from here (it removes the guard file); never past the kill switch, which lasts until the payload is
 *            sent again.
 *   wait     until LPZ's mode guard has passed ("mode guard: mode .. ok") and the upscaler has been called at least
 *            FSR_CA_RATE times a second in FSR_CA_STEADY seconds in a row, each time with the same motion vector
 *            descriptor of the copy's size and format (the render size, 2304x1296 at 60%; 16_16_FLOAT). A menu, loading or a pause stops the
 *            calls: the count starts again.
 *   ladder   s1 s10 r1 r10 c1 c10 (a stage passed before is skipped), then run with a window of FSR_CA_RUN_MS. The guard
 *            file is created before the first block is armed. Incomplete (no call, the game paused: no append, or appends
 *            that did not run before the window ended) means: wait for steady calls again and ask the same stage again,
 *            without limit and without the kill switch. A failed check on an executed block sets the kill switch (the
 *            request's own rule) and ends it; the guard file stays. A refusal is asked again after FSR_CA_REFUSED_S, up
 *            to FSR_CA_REFUSALS times.
 *   armed    run passed: the copy is armed for good. After FSR_CA_HEALTHY_S seconds and FSR_CA_HEALTHY_N more appends
 *            with the kill switch clear, the guard file is removed. A pause needs nothing: the routine appends whenever
 *            apply is called again. When apply is handed another descriptor of the same size (FSR_CP_DESC refusals and
 *            a steady new descriptor), the copy is disarmed, LPZ's tables rebuilt for it, and armed again. */
#ifndef FSR_CA_GUARD                     /* the host test (test-cphook.c) uses files of its own */
#define FSR_CA_GUARD     "/data/lpz/fsr_copy_em_teste"
#define FSR_CA_NOAUTO    "/data/lpz/fsr_copy_noauto"
#define FSR_CA_AUTO      "/data/lpz/fsr_copy_auto"
#endif
#ifndef FSR_CA_RATE
#define FSR_CA_RATE      20u             /* calls of the upscaler a second */
#endif
#define FSR_CA_STEADY    3               /* seconds in a row */
#define FSR_CA_RUN_MS    3000
#define FSR_CA_REFUSED_S 10
#define FSR_CA_REFUSALS  5
#define FSR_CA_HEALTHY_S 20
#define FSR_CA_HEALTHY_N 300u
enum { FSR_CA_OFF, FSR_CA_WAIT, FSR_CA_LADDER, FSR_CA_ARMED, FSR_CA_HEALTHY };
static struct {
  int st, stage, steady, refusals, started, t_next, t_armed, t_retarget;
  uint64_t calls; int64_t ms; uint32_t desc[8], n_armed, refused_desc;
} g_ca = {.st = -1};
static const char *const FSR_CA_STAGES[] = {"s1", "s10", "r1", "r10", "c1", "c10", "run"};
static int64_t fsr_ca_now_ms(void) { return fsr_now_ms(); }
static const char *fsr_ca_name(int st) { return st == FSR_CA_OFF ? "off" : st == FSR_CA_WAIT ? "waiting" : st == FSR_CA_LADDER ? "ladder" : st == FSR_CA_ARMED ? "armed" : "armed and healthy"; }
static void fsr_ca_guard(FILE *f, int on) {
  if (on) { FILE *g = fopen(FSR_CA_GUARD, "w"); if (g) { fprintf(g, "copy ladder started\n"); fclose(g); } fprintf(f, "fsr: copy: auto: %s created\n", FSR_CA_GUARD); }
  else if (!access(FSR_CA_GUARD, F_OK)) { remove(FSR_CA_GUARD); fprintf(f, "fsr: copy: auto: %s removed\n", FSR_CA_GUARD); }
}
/* One second of the upscaler: steady if called often enough with the same descriptor of the copy's size and format. */
static int fsr_ca_steady(pid_t pid, FILE *f, int t) {
  struct fsr_pub p; int64_t now = fsr_ca_now_ms();
  if (!fsr_up_read(pid, &p)) { g_ca.steady = 0; return 0; }
  fsr_measure_desc(pid, &p);
  const uint32_t *d = p.words[0];
  uint32_t w = ((d[2] & 0x3fff) << 2 | d[1] >> 30) + 1, h = ((d[2] >> 14) & 0x3fff) + 1, fmt = (d[1] >> 20) & 0x1ff;
  int64_t dt = now - g_ca.ms; uint64_t dc = p.calls - g_ca.calls;
  int good = g_ca.ms && dt > 0 && dt < 10000 && dc * 1000 >= (uint64_t)FSR_CA_RATE * (uint64_t)dt && p.desc[0] && d[3] &&
             w == FSR_CP_RW && h == FSR_CP_RH && fmt == 29 && !memcmp(d, g_ca.desc, 32);
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: the game renders for the other sequence (boot3 of another build?): said once, after
                         * 5 seconds in a row of calls with vectors of another size (a second without calls does not count) */
  static int other_said, other_n;
  if (p.desc[0] && d[3] && fmt == 29 && dc && (w != FSR_CP_RW || h != FSR_CP_RH)) other_n++;
  else if (dc) other_n = 0;
  if (!other_said && other_n >= 5) {
    other_said = 1;
    fprintf(f, "fsr: res: the game hands its upscaler motion vectors of %ux%u, this session runs the %d%% sequence (%ux%u, chosen by "
               "boot3's TAA2U fix): frame generation stays off until the game is started again\n", w, h, g_fsr_res->pct, FSR_CP_RW, FSR_CP_RH);
    notify(FG_NAME ": the game renders at another size than this session was set up for - start the game again");
  }
#endif
  g_ca.steady = good ? g_ca.steady + 1 : 0;
  if (!good && g_ca.ms && t % 30 == 0) fprintf(f, "fsr: copy: auto: waiting: %lu calls of the upscaler in %ld ms, motion vectors %ux%u format %u%s\n",
                                              (unsigned long)dc, (long)dt, w, h, fmt, memcmp(d, g_ca.desc, 32) ? " (descriptor changed)" : "");
  g_ca.ms = now; g_ca.calls = p.calls; memcpy(g_ca.desc, d, 32);
  return g_ca.steady >= FSR_CA_STEADY;
}
static void fsr_ca_start(FILE *f, int t, const char *why) {
  g_ca.st = FSR_CA_WAIT; g_ca.stage = 0; g_ca.steady = 0; g_ca.refusals = 0; g_ca.started = 0; g_ca.t_next = t;
  fprintf(f, "fsr: copy: auto: %s; waiting for LPZ's mode guard and %d s of steady calls of the upscaler (%u a second, one descriptor of %ux%u)\n",
          why, FSR_CA_STEADY, FSR_CA_RATE, FSR_CP_RW, FSR_CP_RH);
}
/* The mode is about to be changed through the menu (main.c, before pipe_switch frees the sequence's memory): the
 * routine must append no more blocks, because a block names the control area and the copy image in that memory. Disarm,
 * give the blocks already appended time to run (a worker's chunk is executed before the next flip's list; 300 ms is
 * nine flips), and begin again from waiting, so the copy arms itself anew if the mode comes back (the stages that
 * passed stay passed; the blocks and the head are written again into the new memory). A change inside the ladder is
 * not a crash: the guard file goes. The kill switch is left as it is. */
static void fsr_copy_leave(pid_t pid, FILE *f, int t) {
  if (g_ca_manual || g_ca.st < 0 || !g_fsr_up) return;   /* without the hook there is no block of ours to write to */
  struct fsr_cp m; int was = g_ca.st;
  fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4);
  usleep(300000);
  int rd = fsr_cp_ctl_read(pid, &m);
  fprintf(f, "fsr: copy: auto: the mode changes (%s): disarmed (armed now %u, appends %u)%s\n", fsr_ca_name(was), rd ? m.armed : ~0u, rd ? m.n : 0,
          rd && m.kill ? "; the kill switch is set" : "");
  g_cp_head_zero = 0;
  if (was == FSR_CA_OFF) return;                       /* off stays off (the guard file found at the start, the kill switch) */
  fsr_ca_guard(f, 0);
  fsr_ca_start(f, t, "the mode changed");
}
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
/* The target descriptor: apply's first argument (the result object) -> +0 -> the upscaler's output image object ->
 * +8 -> +0x28 -> +0x18, the same chain as the three input descriptors (ViceFX fsr4_f4.inc, f4_desc), then 32 bytes. */
/* A plausible image descriptor: a mapped, aligned base, a non-zero format and the layout nibble the game's
 * descriptors carry. Between calls the result object lives on a worker's stack and its chain can point at reused
 * stack data (a plausible address holding unrelated numbers); rejecting that here keeps a transient read from
 * looking like a resolution change. */
static int fsr_soliz_desc_ok(const uint32_t w[8]) {
  uint64_t b = fsr_dbase(w);
  return b >= 0x10000 && !(b & 0xfff) && ((w[1] >> 20) & 0x1ff) && ((w[3] >> 28) & 15) == 9;
}
static int fsr_soliz_target(pid_t pid, const struct fsr_pub *p, uint64_t *at, uint32_t w[8]) {
  static const uint64_t offs[4] = {0, 8, 0x28, 0x18};
  uint64_t q = p->arg[0];
  for (int j = 0; j < 4; j++) {
    uint64_t next = 0;
    if ((q & 7) || !fsr_address(q, offs[j] + 8) || fsr_copyout(pid, q + offs[j], &next, 8)) return 0;
    q = next;
  }
  if ((q & 7) || !fsr_address(q, 32) || fsr_copyout(pid, q, w, 32)) return 0;
  if (!fsr_soliz_desc_ok(w)) return 0;
  if (at) *at = q;
  return 1;
}
static int fsr_soliz_enqueue(void *context, const uint32_t *words, uint32_t count, uint64_t signal) {
  (void)context; (void)words;
  return g_soliz.n.arena.pending && signal == g_soliz.n.arena.pending && count == g_soliz.list_words;
}
/* Called once after the sequence upload: sl_native_init lays out the arena (code, weights, constants, zero history,
 * owned views), the 15-pass list goes into the uniform page's tail and the whole suffix is uploaded into the game's
 * allocation behind FT.total. */
static int fsr_soliz_upload(pid_t pid, FILE *f, struct mh_state *s) {
  if (g_soliz.mem) free(g_soliz.mem);
  memset(&g_soliz, 0, sizeof g_soliz);
  if (g_lp != &FT || FT.images != FT50.images) return 0;   /* the 1080p -> 1440p layout: the 50% sequence only */
  uint64_t capacity = s->size;
  struct sl_graph g;
  if (capacity < FT.total || !sl_plan(&g, capacity - FT.total, SL_FG_BYTES)) {
    fprintf(f, "SOLIZ Lite: no room for the persistent arena (allocation %llu bytes, sequence %llu)\n",
            (unsigned long long)capacity, (unsigned long long)FT.total);
    return 0;
  }
  if (capacity < FT.total + g.size + 0x10000ull) {
    fprintf(f, "SOLIZ Lite: no room for the second uniform page (allocation %llu bytes)\n", (unsigned long long)capacity); return 0;
  }
#ifdef FSR_SOLIZ_SYNTH
  if (capacity < FT.total + SL_SYNTH_SPAN_OFF(g) + SL_SYNTH_BYTES) {
    fprintf(f, "SOLIZ synth: no room for the %u byte span (allocation %llu bytes, needs %llu)\n", SL_SYNTH_BYTES,
            (unsigned long long)capacity, (unsigned long long)(FT.total + SL_SYNTH_SPAN_OFF(g) + SL_SYNTH_BYTES)); return 0;
  }
#endif
  unsigned char *mem = malloc(g.size + 0x10000);   /* the tail holds the second uniform page */
  if (!mem) { fprintf(f, "SOLIZ Lite: no memory for the %u byte arena shadow\n", g.size + 0x10000); return 0; }
  if (!sl_native_init(&g_soliz.n, &FT, g_va, capacity, mem, g.size)) {
    fprintf(f, "SOLIZ Lite: sl_native_init refused (base %#lx, capacity %llu, arena %u)\n",
            (unsigned long)g_va, (unsigned long long)capacity, g.size);
    free(mem); return 0;
  }
  uint32_t cb_off = g.storage[SL_CB0].off, cb_size = g.storage[SL_CB0].size, cnt = g_soliz.n.program.variant[FSR_SOLIZ_VARIANT].count;
  if (cnt > SL_LIST_WORDS || FSR_SOLIZ_LIST_OFF + 4u * cnt > cb_size) {
    fprintf(f, "SOLIZ Lite: the %u word list does not fit the uniform page's tail\n", cnt);
    free(mem); memset(&g_soliz, 0, sizeof g_soliz); return 0;
  }
  memcpy(mem + cb_off + FSR_SOLIZ_LIST_OFF, g_soliz.n.program.variant[FSR_SOLIZ_VARIANT].words, 4u * cnt);
  uint64_t base = g_va + FT.total;
#ifdef FSR_SOLIZ_SYNTH
  {  /* the kernel's code at the span's start, its descriptor-table high word set as sl_init_mode sets the model's */
    static unsigned char code[SL_SYNTH_CODE_BYTES];
    uint32_t hi = (uint32_t)((base + cb_off) >> 32);
    memcpy(code, sl_synth_code, sizeof code);
    for (unsigned i = 0; i < SL_COUNT_OF(sl_synth_reloc); i++) {
      uint32_t word;
      if (sl_synth_reloc[i] >= sizeof code / 4) { free(mem); memset(&g_soliz, 0, sizeof g_soliz); return 0; }
      memcpy(&word, code + 4 * sl_synth_reloc[i], 4);
      word = (word & 0xffff0000u) | hi;
      memcpy(code + 4 * sl_synth_reloc[i], &word, 4);
    }
    uint64_t sva = base + SL_SYNTH_SPAN_OFF(g);
    if ((sva & 0xffff) || ((base + cb_off) >> 32) != ((base + cb_off + SL_SYNTH_TABLE) >> 32) ||
        upload(pid, sva + SL_SYNTH_CODE, code, sizeof code, f, "SOLIZ synth code") != 0) {
      fprintf(f, "SOLIZ synth: the code upload failed or the span is misaligned (%#lx)\n", (unsigned long)sva);
      free(mem); memset(&g_soliz, 0, sizeof g_soliz); return 0;
    }
    g_soliz.synth_va = sva;
    fprintf(f, "SOLIZ synth: span %#lx..%#lx (code %u bytes, colour %#lx, velocity %#lx, depth %#lx), list variant 0 "
            "(14 passes, the head writes the game's target) with the synth pass first\n", (unsigned long)sva,
            (unsigned long)(sva + SL_SYNTH_BYTES), SL_SYNTH_CODE_BYTES, (unsigned long)(sva + SL_SYNTH_COLOR),
            (unsigned long)(sva + SL_SYNTH_VEL), (unsigned long)(sva + SL_SYNTH_DEPTH));
  }
#endif
  if (upload(pid, base, mem, g.size, f, "SOLIZ arena") != 0) {
    fprintf(f, "SOLIZ Lite: the arena upload failed\n");
    free(mem); memset(&g_soliz, 0, sizeof g_soliz); return 0;
  }
  g_soliz.mem = mem; g_soliz.cb_off = cb_off; g_soliz.cb_size = cb_size; g_soliz.arena_size = g.size;
  g_soliz.uniform_va = base + cb_off; g_soliz.uniform_va2 = base + g.size;
  g_soliz.list_va = base + cb_off + FSR_SOLIZ_LIST_OFF; g_soliz.list_words = cnt;
  if ((uint32_t)cb_off + cb_size > g.size ||
      (g_soliz.uniform_va2 >> 32) != (g_soliz.uniform_va >> 32) ||
      (uint32_t)g_soliz.uniform_va2 < (uint32_t)g_soliz.uniform_va + 0x10000u ||
      (uint32_t)g_soliz.uniform_va2 > 0xfffeffffu) {
    fprintf(f, "SOLIZ Lite: the uniform pages cannot be doubled (addresses %#lx/%#lx)\n",
            (unsigned long)g_soliz.uniform_va, (unsigned long)g_soliz.uniform_va2);
    free(mem); memset(&g_soliz, 0, sizeof g_soliz); return 0;
  }
  g_soliz.ok = 1;
  fprintf(f, "SOLIZ Lite: arena %u bytes at %#lx (persistent %#lx, lists %u/%u words, list %#lx), uniform page %#lx\n",
          g.size, (unsigned long)base, (unsigned long)g_soliz.n.arena.persistent, g_soliz.n.program.variant[0].count,
          g_soliz.n.program.variant[1].count, (unsigned long)g_soliz.list_va, (unsigned long)g_soliz.uniform_va);
  return 1;
}
/* The two block slots must not share one uniform page: the hook writes frame N's jitter and reset at the call,
 * while the GPU can still be reading them for frame N - 1 (its SOLIZ list runs after the game's own work). Page 0
 * is the arena's CB0; page 1 follows the arena in the allocation's free tail. Both hold the same tables except that
 * page 1's SL_CB0 buffer descriptor points to page 1; each slot's list carries its own table and marker addresses. */
static void fsr_soliz_pages(void) {
  uint64_t cb0 = g_soliz.uniform_va, cb1 = g_soliz.uniform_va2;
  uint32_t delta = (uint32_t)cb1 - (uint32_t)cb0;
  unsigned char *u0 = g_soliz.mem + g_soliz.cb_off, *u1 = g_soliz.mem + g_soliz.arena_size;
  memset(u1, 0, 0x10000);
  memcpy(u1, u0, 0x10000);
  uint32_t *t = (uint32_t *)(u1 + SL_TABLES), *te = (uint32_t *)(u1 + SL_TABLES + sizeof(struct sl_tables));
  g_soliz.page_tpatch = g_soliz.page_lpatch = 0;
  for (; t + 4 <= te; t += 4)
    if (t[0] == (uint32_t)cb0 && t[1] == (uint32_t)(cb0 >> 32) && t[2] == sizeof sl_constants && t[3] == 0x31016facu) {
      t[0] = (uint32_t)cb1; t[1] = (uint32_t)(cb1 >> 32); g_soliz.page_tpatch++;
    }
#ifdef FSR_SOLIZ_SYNTH
  {  /* the synth table's uniform (128 bytes, so not matched above) */
    uint32_t *d = (uint32_t *)(u1 + SL_SYNTH_TABLE);
    if (d[0] == (uint32_t)cb0 && d[1] == (uint32_t)(cb0 >> 32) && d[2] == SL_SYNTH_CB_BYTES && d[3] == 0x31016facu) {
      d[0] = (uint32_t)cb1; d[1] = (uint32_t)(cb1 >> 32); g_soliz.page_tpatch++;
    }
  }
#endif
  const uint32_t *src = g_soliz.n.program.variant[FSR_SOLIZ_VARIANT].words;
  uint32_t cnt = g_soliz.list_words;
  memcpy(g_soliz.list[0], src, 4u * cnt);
  memcpy(g_soliz.list[1], src, 4u * cnt);
  for (uint32_t i = 0; i < cnt; i++) {
    uint32_t v = g_soliz.list[1][i];
    if (v >= (uint32_t)cb0 && v < (uint32_t)cb0 + 0x10000u) { g_soliz.list[1][i] = v + delta; g_soliz.page_lpatch++; }
  }
}
/* Reads the live descriptors (the inputs through fsr_measure_desc, the target through fsr_soliz_target), builds the
 * views for 1920x1080 -> 2560x1440, submits the list through sl_native_submit (constants and tables land in the arena
 * shadow) and uploads both 64 KiB uniform pages into the game's allocation. */
static int fsr_soliz_build(pid_t pid, FILE *f, struct mh_state *s, int quiet) {
  struct fsr_pub p; int got = 0, have_p = 0;
  uint64_t tat = 0; uint32_t tw[8] = {0};
  (void)s;
  if (!g_soliz.ok) return 0;
  /* The result object is on a worker thread's stack: its contents are valid right after a call and may be gone when
   * read between calls. A few reads a few milliseconds apart find a valid one. */
  for (int k = 0; k < 20 && !got; k++) {
    if (k) usleep(5000);
    if (!fsr_up_read(pid, &p) || !p.calls) continue;
    have_p = 1;
    fsr_measure_desc(pid, &p);
    got = fsr_soliz_target(pid, &p, &tat, tw) && fsr_soliz_desc_ok(p.words[0]) && fsr_soliz_desc_ok(p.words[1]) &&
          fsr_soliz_desc_ok(p.words[2]);
  }
  if (!have_p) { if (!quiet) fprintf(f, "SOLIZ Lite: no call of the upscaler published\n"); return 0; }
  uint32_t sz[4] = {0};
  if (!(p.arg[1] & 7) && fsr_address(p.arg[1], 0x54)) fsr_copyout(pid, p.arg[1] + 0x44, sz, sizeof sz);
  if (!quiet)
    fprintf(f, "SOLIZ Lite: descriptors: colour %#lx depth %#lx motion %#lx; target %#lx%s; render %ux%u, output %ux%u\n",
            (unsigned long)p.desc[2], (unsigned long)p.desc[1], (unsigned long)p.desc[0], (unsigned long)tat,
            got ? "" : " (chain did not hold)", sz[0], sz[1], sz[2], sz[3]);
  if (!quiet) {
    static const char *const nm[3] = {"motion", "depth", "colour"};
    for (int i = 0; i < 3; i++) fsr_dlog(f, nm[i], p.desc[i], p.words[i]);
    if (got) fsr_dlog(f, "target", tat, tw);
  }
  if (!got || sz[0] != 1920 || sz[1] != 1080 || sz[2] != 2560 || sz[3] != 1440) {
    if (!quiet) fprintf(f, "SOLIZ Lite: refused: the game is not at 1920x1080 -> 2560x1440 (or no target)\n"); return 0;
  }
  if (!p.desc[0] || !p.desc[1] || !p.desc[2]) { if (!quiet) fprintf(f, "SOLIZ Lite: refused: an input descriptor was not read\n"); return 0; }
  uint64_t frame = g_soliz.frame + 1;
  struct sl_views v;
  memset(&v, 0, sizeof v);
  v.target_ready = 1;
  static const struct { int from; uint32_t bytes; } mv[4] = {{2, 0xff0000u}, {0, 0x870000u}, {1, 0x870000u}, {-1, 0x1cc0000u}};
  for (int i = 0; i < 4; i++) {
    memcpy(v.game[i].words, i == 3 ? tw : p.words[mv[i].from], 32);
    v.game[i].bytes = mv[i].bytes; v.game[i].frame = frame; v.game[i].surface = 1;
  }
#ifdef FSR_SOLIZ_SYNTH
  uint32_t gw[4][8];                                       /* the game's words, for the descriptor follow */
  for (int i = 0; i < 4; i++) memcpy(gw[i], v.game[i].words, 32);
  /* The generated sky in place of the game's three inputs: the game's own descriptor words (format, tiling, channel
   * selects: what sl_views_valid checks) on the span's images, without the metadata words 6 and 7 (compression), so
   * that neither the synth pass nor the model reads or writes anything of the game's. The target stays the game's. */
  static const uint32_t soff[3] = {SL_SYNTH_COLOR, SL_SYNTH_VEL, SL_SYNTH_DEPTH}, sbytes[3] = {0xff0000u, 0x870000u, 0x870000u};
  for (int i = 0; i < 3; i++) {
    uint32_t *d = v.game[i].words;
    uint64_t a = g_soliz.synth_va + soff[i];
    d[0] = (uint32_t)(a >> 8); d[1] = (d[1] & ~0xffu) | (uint32_t)((a >> 40) & 0xff); d[6] = d[7] = 0;
    v.game[i].bytes = sbytes[i];
  }
  g_soliz.synth_pan = fsr_soliz_synth_pan();
#endif
  struct sl_frame fr = {frame, 1, 1920, 1080, 2560, 1440, 0.0f, 0.0f, FSR_SOLIZ_SHARP, 0};
  g_soliz.n.history = (struct sl_history){frame - 1, 1, 1};   /* sl_prepare writes reset = 0; a fresh exposure state resets itself */
  if (!sl_native_submit(&g_soliz.n, &fr, &v, g_soliz.ticket, g_soliz.ticket + 1, fsr_soliz_enqueue, NULL)) {
    if (!quiet) fprintf(f, "SOLIZ Lite: refused: sl_native_submit rejected the views (format, layout, size or overlap)\n"); return 0;
  }
  g_soliz.ticket++;
#ifdef FSR_SOLIZ_SYNTH
  {  /* the synth pass's table (sl_tables_build's order for "UIII": the uniform at 0, the images at 32, 64, 96) and pan */
    unsigned char *u = g_soliz.mem + g_soliz.cb_off;
    uint32_t *d = (uint32_t *)(u + SL_SYNTH_TABLE);
    memset(d, 0, 128);
    d[0] = (uint32_t)g_soliz.uniform_va; d[1] = (uint32_t)(g_soliz.uniform_va >> 32); d[2] = SL_SYNTH_CB_BYTES; d[3] = 0x31016facu;
    for (int i = 0; i < 3; i++) memcpy(d + 8 * (i + 1), v.game[i].words, 32);
    uint32_t zero = 0, pan = (uint32_t)g_soliz.synth_pan;
    memcpy(u + SL_SYNTH_WORD_T, &zero, 4);                 /* the hook writes n here on every call */
    memcpy(u + SL_SYNTH_WORD_PAN, &pan, 4);
  }
#endif
  fsr_soliz_pages();
  if (upload(pid, g_soliz.uniform_va, g_soliz.mem + g_soliz.cb_off, 0x10000, f, "SOLIZ constants") != 0 ||
      upload(pid, g_soliz.uniform_va2, g_soliz.mem + g_soliz.arena_size, 0x10000, f, "SOLIZ constants 2") != 0) {
    if (!quiet) fprintf(f, "SOLIZ Lite: the uniform page upload failed\n"); return 0;
  }
  g_soliz.frame = frame;
  g_soliz.kit = 1;
#ifdef FSR_SOLIZ_SYNTH
  for (int i = 0; i < 4; i++) { memcpy(g_soliz.last[i], gw[i], 32); memcpy(g_soliz.seen[i], gw[i], 32); }
#else
  for (int i = 0; i < 4; i++) { memcpy(g_soliz.last[i], v.game[i].words, 32); memcpy(g_soliz.seen[i], v.game[i].words, 32); }
#endif
  g_soliz.have = 1; g_soliz.seen_valid = 1; g_soliz.pending_valid = 0; g_soliz.fail_said = 0;
#ifdef FSR_HOOK_COPY
  fsr_cp_put(pid, FSR_CP_FIELD(soliz_reset), 1u, 4);   /* the next appended call carries reset=1 */
#endif
  g_soliz.force_reset = 1;
  if (!quiet) fprintf(f, "SOLIZ Lite: live: list %u words; constants and tables in %#lx/%#lx (%u descriptors, %u list refs on page 2)\n",
                      g_soliz.list_words, (unsigned long)g_soliz.uniform_va, (unsigned long)g_soliz.uniform_va2,
                      g_soliz.page_tpatch, g_soliz.page_lpatch);
#ifdef FSR_SOLIZ_SYNTH
  fprintf(f, "SOLIZ synth: the generated sky in place of the game's inputs, pan %d render px a frame, jitter 0, reset on the "
          "next call\n", g_soliz.synth_pan);
#endif
  return 1;
}
#if defined(FSR_HOOK_COPY)
static uint64_t g_soliz_seen_n, g_soliz_seen_calls;
/* 100 Hz from the injector's inner loop: logs cuts and skips, and turns a field-of-view jump over 0.05 rad into a reset
 * request for the hook. The per-call jitter, cut-byte reset, call-gap reset and reset-request countdown are written by
 * the hook itself, after apply and before the block is inserted, into the block slot's own uniform page; the injector
 * does not write the page between calls, so a frame's constants cannot be replaced while the GPU still reads them. */
static void fsr_soliz_tick(pid_t pid, FILE *f) {
  if (!g_soliz.ok || !g_soliz.kit) return;
  uint64_t calls = 0;
  if (kernel_proc_copyout(pid, FSR_PUB_ADDR + __builtin_offsetof(struct fsr_pub, calls), &calls, 8) || !calls) return;
  if (calls == g_soliz_seen_calls && g_soliz_seen_n) return;
  struct fsr_pub p;
  if (!fsr_up_read(pid, &p) || !p.calls) return;
  uint64_t n = p.cp.n;
  if (!n || n == g_soliz_seen_n) return;   /* the apply call has not returned yet (ins not run): next tick */
  int gap = g_soliz_seen_calls && p.calls != g_soliz_seen_calls + 1;
  g_soliz_seen_n = n; g_soliz_seen_calls = p.calls;
  int rbyte = ((p.in[7] >> 40) & 0xffu) != 0u, fjump = 0;
  float fov = fsr_f(p.in[9], 0);
  if (fov == fov && fov > 0.0f && fov < 4.0f) {
    if (g_soliz.fov_valid && (fov - g_soliz.last_fov > 0.05f || g_soliz.last_fov - fov > 0.05f)) fjump = 1;
    g_soliz.last_fov = fov; g_soliz.fov_valid = 1;
  } else g_soliz.fov_valid = 0;
  /* The hook reads and clears this field on the next call (and clears it before publishing that call's record),
   * so a rebuild's or cut's 1 applies to one call; both pages make that sufficient. */
  if (rbyte || fjump || gap) {
#ifdef FSR_SOLIZ_SYNTH
    /* the generated sky does not follow the game's camera: its only reset is the one at the build */
    fprintf(f, "SOLIZ Lite: reset at call %lu (%s%s%s): not applied (synth sky)\n", (unsigned long)p.calls,
            rbyte ? "camera cut byte" : "", fjump ? "field of view jump" : "", gap ? "skipped call" : "");
#else
    uint32_t one = 1;
    kernel_proc_copyin(pid, &one, FSR_CP_FIELD(soliz_reset), 4);
    fprintf(f, "SOLIZ Lite: reset at call %lu (%s%s%s)\n", (unsigned long)p.calls,
            rbyte ? "camera cut byte" : "", fjump ? "field of view jump" : "", gap ? "skipped call" : "");
#endif
  }
}
#endif
#endif
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
#include "soliz-switch.h"
#endif
/* once a second, from the injector's main loop; t: its seconds; guard_ok: LPZ's mode guard has passed */
static void fsr_copy_tick(pid_t pid, FILE *f, struct mh_state *s, int t, int guard_ok) {
  if (g_ca.st < 0) {                     /* the first call: what the files say */
    g_ca_manual = !access(FSR_CA_NOAUTO, F_OK);
    if (g_ca_manual) { g_ca.st = FSR_CA_OFF; fprintf(f, "fsr: copy: auto: off (%s): the trigger files only\n", FSR_CA_NOAUTO); return; }
#ifdef FSR_RES_TOGGLE   /* FSR_RES_PCT=toggle: no sequence is known to fit what the game renders (resinject.h) */
    if (!g_fsr_res_known) {
      g_ca.st = FSR_CA_OFF;
      fprintf(f, "fsr: copy: auto: NOT arming: the game's render resolution is not known (boot3's TAA2U fix not found, see "
                 "\"fsr: res:\" above): frame generation stays off in this session\n");
    } else
#endif
    if (!access(FSR_CA_GUARD, F_OK)) {
      g_ca.st = FSR_CA_OFF;
      fprintf(f, "fsr: copy: auto: NOT arming: %s exists (an attempt before did not finish: a crash inside the ladder?); "
              "/data/lpz/fsr_copy_auto tries again\n", FSR_CA_GUARD);
    } else fsr_ca_start(f, t, "on");
  }
  if (g_ca_manual) return;
  if (!g_fsr_up) return;
  struct fsr_cp m;
  if (!access(FSR_CA_AUTO, F_OK)) {
    remove(FSR_CA_AUTO);
#ifdef FSR_RES_TOGGLE
    if (!g_fsr_res_known) fprintf(f, "fsr: copy: auto: fsr_copy_auto refused: the game's render resolution is not known\n"); else
#endif
    if (fsr_cp_ctl_read(pid, &m) && m.kill) fprintf(f, "fsr: copy: auto: fsr_copy_auto refused: the kill switch is set (send the payload again)\n");
    else if (g_ca.st == FSR_CA_ARMED || g_ca.st == FSR_CA_HEALTHY) fprintf(f, "fsr: copy: auto: fsr_copy_auto: already armed (%s)\n", fsr_ca_name(g_ca.st));
    else { fsr_ca_guard(f, 0); fsr_ca_start(f, t, "fsr_copy_auto: a new attempt"); }
  }
  if (g_ca.st == FSR_CA_OFF) return;
  if (!fsr_cp_ctl_read(pid, &m)) return;
  if (m.kill) {                          /* a failed check, fsr_copy_off or LPZ's end: off for this injector's life */
    /* only from a block that is still the routine's: a game that has just died (runs 39 and 40) reads back anything */
    struct fsr_pub pb; uint64_t magic = 0;
    if (!fsr_up_read(pid, &pb) || !pb.cp.kill || kernel_proc_copyout(pid, MH_STATE_ADDR, &magic, 8) || magic != MH_MAGIC) return;
    fprintf(f, "fsr: copy: auto: the kill switch is set: off (%s %s)\n", g_ca.st == FSR_CA_HEALTHY || !g_ca.started ? "guard file" : "guard file kept:", FSR_CA_GUARD);
    g_ca.st = FSR_CA_OFF; return;
  }
  if (s->stage != 5 || s->pipe_kind != FSR_MK_PIPE) { g_ca.steady = 0; return; }
  if (g_ca.st == FSR_CA_ARMED || g_ca.st == FSR_CA_HEALTHY) {
    if (m.armed != FSR_MK_RUN) { fprintf(f, "fsr: copy: auto: no longer armed (armed %u): off\n", m.armed); g_ca.st = FSR_CA_OFF; return; }
    if (g_ca.st == FSR_CA_ARMED && t - g_ca.t_armed >= FSR_CA_HEALTHY_S && m.n - g_ca.n_armed >= FSR_CA_HEALTHY_N) {
      fprintf(f, "fsr: copy: auto: armed and healthy for %d s (%u appends since)\n", t - g_ca.t_armed, m.n - g_ca.n_armed);
      fsr_ca_guard(f, 0); g_ca.st = FSR_CA_HEALTHY;
    }
    /* the game hands apply another descriptor (a new texture of the same size): follow it, steadily seen, at most every 30 s */
    uint32_t rd = m.refused[FSR_CP_DESC], grew = rd != g_ca.refused_desc; g_ca.refused_desc = rd;
    if (grew && fsr_ca_steady(pid, f, t) && memcmp(g_ca.desc, m.desc, 32) && t - g_ca.t_retarget >= 30) {
      g_ca.t_retarget = t;
      fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4);
      int d = fsr_cp_desc(pid, f, s);
      int rc = d == 1 && !kernel_proc_copyin(pid, g_fsr_hook[0], FSR_CP_FIELD(desc), 32) && !fsr_cp_put(pid, FSR_CP_FIELD(armed), FSR_MK_RUN, 4);
      fprintf(f, "fsr: copy: auto: apply is handed another motion vector descriptor: %s\n", rc ? "tables rebuilt, armed again" : "NOT followed: off");
      if (!rc) g_ca.st = FSR_CA_OFF;
    } else if (!grew) g_ca.steady = 0;
#if defined(FSR_SOLIZ) && defined(FSR_SOLIZ_SHARED)
    if (g_soliz.ok && fsr_soliz_reference(pid, f, s, t, !access("/data/lpz/fsr_soliz_reference", F_OK))) return;
    /* SOLIZ Lite: once the copy runs armed, build its tables for the live descriptors and swap the armed block for one
     * that carries SOLIZ's 15-pass list between the copy's sync and the register restore. */
    if (!g_soliz.have && !g_soliz.kit && g_soliz.ok && t - g_ca.t_armed >= 2 && t - g_soliz.last_try >= 2 && g_soliz.tries < 30) {
      g_soliz.last_try = t; g_soliz.tries++;
      if (fsr_soliz_build(pid, f, s, 0)) {
        struct fsr_cp_req q = {.file = 0, .name = "run", .stage = FSR_CP_C, .want = FSR_MK_RUN, .cap = 0, .need = 0, .give = 0,
                               .ms = FSR_CA_RUN_MS};
        fsr_cp_put(pid, FSR_CP_FIELD(armed), 0, 4);
        usleep(300000);
        fprintf(f, "fsr: copy: auto: SOLIZ Lite list into the block; arming again\n");
        int rc = fsr_copy(pid, f, s, &q);
        fprintf(f, "fsr: copy: auto: SOLIZ Lite block: %s\n", rc == 1 ? "passed" : rc == 0 ? "incomplete" : rc < 0 ? "FAILED" : "refused");
        if (rc != 1) {
          g_ca.st = rc < 0 ? FSR_CA_OFF : FSR_CA_ARMED;
          g_soliz.kit = 0;
          if (rc >= 0) { fsr_soliz_blocks(pid, f, s, 0, "SOLIZ block incomplete", t); g_soliz.retry_at = t + 5; return; }
          else return;                    /* kill switch set: nothing is armed again in this session */
        }
      }
    }
    /* Follow a change of the game's descriptors: the block only names the uniform page; the tables in it are rebuilt.
     * If the game renders at another size than 1080p -> 1440p (dynamic resolution, a resolution toggle) or the build
     * fails, the SOLIZ list leaves the blocks and the game's own TAA renders until a build works
     * again; retried at most every 5 s while the descriptors stay the same. */
#ifdef FSR_SOLIZ_SYNTH
    /* a changed pan file rebuilds the pages with the new pan and resets the history (the sky's position is pan * t) */
    if (g_soliz.have && g_soliz.kit && t != g_soliz.synth_pan_t) {
      g_soliz.synth_pan_t = t;
      int pan = fsr_soliz_synth_pan();
      if (pan != g_soliz.synth_pan) {
        fprintf(f, "SOLIZ synth: pan %d -> %d: rebuilding the pages\n", g_soliz.synth_pan, pan);
        if (!fsr_soliz_build(pid, f, s, 0)) {
          fprintf(f, "SOLIZ synth: rebuild refused: SOLIZ off, the game's own TAA renders\n");
          g_soliz.fail_said = 1; g_soliz.retry_at = t + 5;
          fsr_soliz_blocks(pid, f, s, 0, "synth pan rebuild refused", t);
        }
      }
    }
#endif
    if (g_soliz.have) {
      struct fsr_pub q;
      if (fsr_up_read(pid, &q) && q.calls) {
        fsr_measure_desc(pid, &q);
        uint64_t at2 = 0; uint32_t tw2[8] = {0};
        if (fsr_soliz_target(pid, &q, &at2, tw2) && fsr_soliz_desc_ok(q.words[0]) && fsr_soliz_desc_ok(q.words[1]) &&
            fsr_soliz_desc_ok(q.words[2])) {
          uint32_t cur[4][8];
          memcpy(cur[0], q.words[2], 32); memcpy(cur[1], q.words[0], 32); memcpy(cur[2], q.words[1], 32); memcpy(cur[3], tw2, 32);
          int chg = !g_soliz.seen_valid || memcmp(cur, g_soliz.seen, sizeof cur);
          if (chg) {
            /* A changed set has to survive a second read: the result object's chain can point at transient stack
             * data between calls, and a rebuild on that would switch SOLIZ off for no reason. */
            if (g_soliz.pending_valid && !memcmp(cur, g_soliz.pending, sizeof cur)) {
              memcpy(g_soliz.seen, cur, sizeof cur); g_soliz.seen_valid = 1; g_soliz.pending_valid = 0;
              g_soliz.retry_at = t; g_soliz.fail_said = 0;
            } else {
              memcpy(g_soliz.pending, cur, sizeof cur); g_soliz.pending_valid = 1;
              chg = 0;
            }
          } else g_soliz.pending_valid = 0;
          if ((chg || !g_soliz.kit) && t >= g_soliz.retry_at) {
            g_soliz.retry_at = t + 5;
            int quiet = g_soliz.fail_said, was = g_soliz.kit;
            if (chg) fprintf(f, "SOLIZ Lite: the game's descriptors changed: %s the tables\n", was ? "rebuilding" : "building");
            if (fsr_soliz_build(pid, f, s, quiet)) {
              if (!was) fsr_soliz_blocks(pid, f, s, 1, "descriptors back at 1080p", t);
            } else {
              if (!quiet) fprintf(f, "SOLIZ Lite: rebuild refused: SOLIZ off, the game's own TAA renders%s\n", was ? " (blocks rewritten without it)" : "");
              g_soliz.fail_said = 1;
              if (was) fsr_soliz_blocks(pid, f, s, 0, "descriptors changed or build refused", t);
            }
          }
        }
      }
    }
#endif
    return;
  }
  if (t < g_ca.t_next || !guard_ok) return;
  if (!fsr_ca_steady(pid, f, t)) return;
  /* a stage of the ladder, then back to the loop */
  while (g_ca.stage < 6 && g_cp_level >= g_ca.stage + 1) { fprintf(f, "fsr: copy: auto: %s passed before, skipped\n", FSR_CA_STAGES[g_ca.stage]); g_ca.stage++; }
  const struct fsr_cp_req *q0 = 0;
  for (unsigned j = 0; j < sizeof FSR_CP_REQS / sizeof FSR_CP_REQS[0]; j++) if (!strcmp(FSR_CP_REQS[j].name, FSR_CA_STAGES[g_ca.stage])) q0 = &FSR_CP_REQS[j];
  struct fsr_cp_req q = *q0;
  q.ms = q.want == FSR_MK_RUN ? FSR_CA_RUN_MS : q.want == 1 ? 1500 : 2000;   /* one append comes within a frame: shorter windows than by hand */
  if (!g_ca.started) { fsr_ca_guard(f, 1); g_ca.started = 1; }
  g_ca.st = FSR_CA_LADDER;
  fprintf(f, "fsr: copy: auto: %s (t=%d)\n", q.name, t);
  FILE *lf = g_fsr_blog ? g_fsr_blog : f;                /* the stage's own lines: buffered, written out below */
  int rc = fsr_copy(pid, lf, s, &q);
  int64_t t_done = fsr_now_ms();
  if (lf != f) fflush(lf);
  fprintf(f, "fsr: copy: auto: %s held the loop for %ld ms: tables %ld, blocks %ld, watch %ld (the menu ticks in it), its report %ld, writing the lines %ld\n", q.name,
          (long)(fsr_now_ms() - g_cp_t[0]), (long)(g_cp_t[1] - g_cp_t[0]), (long)(g_cp_t[2] - g_cp_t[1]), (long)(g_cp_t[3] - g_cp_t[2]),
          (long)(t_done - g_cp_t[3]), (long)(fsr_now_ms() - t_done));
  g_ca.steady = 0;                       /* the next stage waits for steady calls again */
  if (rc == 1) {
    fprintf(f, "fsr: copy: auto: %s passed\n", q.name);
    if (++g_ca.stage == 7) {
      fsr_cp_ctl_read(pid, &m);
      g_ca.st = FSR_CA_ARMED; g_ca.t_armed = t; g_ca.n_armed = m.n; g_ca.refused_desc = m.refused[FSR_CP_DESC]; g_ca.t_retarget = t;
      fprintf(f, "fsr: copy: auto: ARMED (continuous) at t=%d; %s goes when it has run healthy for %d s\n", t, FSR_CA_GUARD, FSR_CA_HEALTHY_S);
    }
  } else if (rc == 0) {
    fprintf(f, "fsr: copy: auto: %s incomplete: asked again after %d s of steady calls\n", q.name, FSR_CA_STEADY);
  } else if (rc == -1) {
    g_ca.st = FSR_CA_OFF;
    fprintf(f, "fsr: copy: auto: %s FAILED: off, the kill switch is set; %s kept\n", q.name, FSR_CA_GUARD);
  } else if (++g_ca.refusals > FSR_CA_REFUSALS) {
    g_ca.st = FSR_CA_OFF; fsr_ca_guard(f, 0);
    fprintf(f, "fsr: copy: auto: %s refused %d times: off\n", q.name, g_ca.refusals);
  } else { g_ca.t_next = t + FSR_CA_REFUSED_S; fprintf(f, "fsr: copy: auto: %s refused: asked again in %d s\n", q.name, FSR_CA_REFUSED_S); }
}

#endif

#ifdef FSR_CP_CLEAR
/* ---- c6: the stale-vector count (FSR_CLEAR=0 leaves the clear and the records out: FSR_CP_CLEAR) ----
 * The stale-vector count. Every list records at its start the tags of both slots (now) and those the list before found
 * right after its clear of the copy image (cleared): a newer tag now than then means a copy landed after that clear,
 * and this list's FSR passes read it; otherwise they read the cleared image, zero vectors. The records (one per list
 * variant k * 3 + h, a list's own clock beside them) are read 100 times a second from the injector's main loop; a
 * record whose clock is new is one list. Lists that end while the loop is held (a stage's watch, a capture, the
 * scan) are not seen; the report says how many flips that left. Exact for every list it sees: both tag pairs are
 * written by the GPU in one list, the clock last, and a record lasts six flips (200 ms). */
static struct { uint64_t clock[6], flips0; uint32_t lists, fresh, stale, zero; int64_t ms; } g_cf;
static uint32_t fsr_cf_newest(const uint64_t *tag) {
  uint32_t n = 0;
  for (uint32_t s = 0; s < FSR_CP_NSLOT; s++) if ((uint32_t)(tag[s] >> 32) == (FSR_CP_TAG | s) && (uint32_t)tag[s] > n) n = (uint32_t)tag[s];
  return n;
}
#ifdef FSR_LEAN
static uint64_t g_fsr_lean_fresh_ms;
static unsigned g_fsr_lean_stale;
#endif
static void fsr_cp_fresh_sample(pid_t pid) {
  struct fsr_cp_fresh r[6];
  if (fsr_copyout(pid, fsr_cp_ctl() + FSR_CP_FRESH, r, sizeof r)) return;
  for (int i = 0; i < 6; i++) {
    if (!r[i].clock || r[i].clock == g_cf.clock[i]) continue;
    int first = !g_cf.clock[i]; g_cf.clock[i] = r[i].clock;
    if (first) continue;                 /* the record was there before the count began */
    uint32_t now = fsr_cf_newest(r[i].now), was = fsr_cf_newest(r[i].cleared);
#ifdef FSR_LEAN
    if (now && now > was) g_fsr_lean_fresh_ms = fsr_lean_now_ms();
    else g_fsr_lean_stale++;
#endif
    g_cf.lists++;
    if (!now) g_cf.zero++; else if (now > was) g_cf.fresh++; else g_cf.stale++;
  }
}
static void fsr_cp_fresh_report(pid_t pid, FILE *f) {
  uint64_t flips = fsr_cp_flips(pid);
  if (g_cf.flips0 && flips > g_cf.flips0)
    fprintf(f, "fsr: copy: in %lu flips %u lists seen: %u with a fresh copy, %u without (zero vectors), %u before any copy; %lu flips not seen\n",
            (unsigned long)(flips - g_cf.flips0), g_cf.lists, g_cf.fresh, g_cf.stale, g_cf.zero,
            (unsigned long)(flips - g_cf.flips0 > g_cf.lists ? flips - g_cf.flips0 - g_cf.lists : 0));
  g_cf.flips0 = flips; g_cf.lists = g_cf.fresh = g_cf.stale = g_cf.zero = 0;
}
#endif

#endif /* FSR_HOOK_COPY */

#if defined(FSR_PROF) && (defined(FSR_HOOK_COPY) || defined(FSR_LEAN))
/* FSR_PROF=1: the list writes the GPU clock after every pass of the FT sequence that runs in it, at the pass' index
 * (mark page + FSR_PROF_AREA + 8 i; lsfg_build.h), beside LPZ's clocks of the list's start (+0x200) and end (+0x210).
 * /data/lpz/fsr_prof starts a profile: from the main loop's 100 reads a second, every list seen whole (start and end
 * clocks new, the start the same before and after the read, the end after the start) counts: a pass whose clock lies
 * between the list's start and end ran in it, and its time is its clock less the latest clock before it in that list
 * (the start for the first). After FSR_PROF_LISTS lists, /data/lpz/fsr_prof.txt: per pass index the lists it ran in,
 * mean and max in ms, and the sum of the means against the lists' mean total. tools/fsr/check-prof.py labels the
 * indices from the manifest. */
#define FSR_PROF_LISTS 200u
#ifndef FSR_PROF_TRIGGER                     /* the host test (test-cphook.c) uses files of its own */
#define FSR_PROF_TRIGGER "/data/lpz/fsr_prof"
#define FSR_PROF_OUT "/data/lpz/fsr_prof.txt"
#endif
#define FSR_PROF_MAX   (0xc00u / 8u)
static struct {
  int on;
  uint32_t lists, n[FSR_PROF_MAX];
  uint64_t sum[FSR_PROF_MAX], max[FSR_PROF_MAX], total, tmax, last0;
#ifdef FSR_LEAN
  unsigned full, lean;
#endif
} g_fsr_prof_state;
static void fsr_prof_sample(pid_t pid, const struct mh_state *s) {
  if (!g_fsr_prof_state.on || g_fsr_prof_state.lists >= FSR_PROF_LISTS) return;
  static uint64_t c[FSR_PROF_MAX];
  uint64_t se[3], again = 0, mk = s->va + g_lp->off_mark; uint32_t np = g_lp->npasses < FSR_PROF_MAX ? g_lp->npasses : FSR_PROF_MAX;
  if (kernel_proc_copyout(pid, mk + 0x200, se, sizeof se) || !se[0] || se[0] == g_fsr_prof_state.last0 || se[2] <= se[0] || se[2] - se[0] > 10000000ull) return;
  if (fsr_copyout(pid, mk + FSR_PROF_AREA, c, 8ull * np) || kernel_proc_copyout(pid, mk + 0x200, &again, 8) || again != se[0]) return;
  uint64_t e2 = 0; if (kernel_proc_copyout(pid, mk + 0x210, &e2, 8) || e2 != se[2]) return;   /* the next list began meanwhile */
  g_fsr_prof_state.last0 = se[0];
#ifdef FSR_LEAN
  /* The GPU clocks describe the copied list, even if a toggle is in progress or the injector has moved on. */
  unsigned ran = 0, optional = 0;
  for (unsigned j = 0; j < FSR_LEAN_SWITCHES; j++)
    for (uint32_t i = FSR_LEAN_PASSES[j][0]; i <= FSR_LEAN_PASSES[j][1]; i++) {
      optional++;
      if (c[i] > se[0] && c[i] <= se[2]) ran++;
    }
  g_fsr_prof_state.full += ran == optional;
  g_fsr_prof_state.lean += ran == 0;
#endif
  for (uint32_t i = 0; i < np; i++) {
    if (c[i] <= se[0] || c[i] > se[2]) continue;
    uint64_t before = se[0];
    for (uint32_t j = 0; j < np; j++) if (c[j] > se[0] && c[j] < c[i] && c[j] > before) before = c[j];
    uint64_t d = c[i] - before; g_fsr_prof_state.n[i]++; g_fsr_prof_state.sum[i] += d; if (d > g_fsr_prof_state.max[i]) g_fsr_prof_state.max[i] = d;
  }
  g_fsr_prof_state.total += se[2] - se[0]; if (se[2] - se[0] > g_fsr_prof_state.tmax) g_fsr_prof_state.tmax = se[2] - se[0];
  g_fsr_prof_state.lists++;
}
static void fsr_prof_tick(FILE *f) {
  int requested = 0;
#ifdef FSR_PROFILES
  if (g_profile_request && !g_menu_open) {
    requested = 1;
    g_profile_request = 0;
    g_prof_count = 0;
  }
#endif
  if (requested || (!g_fsr_prof_state.on && !access(FSR_PROF_TRIGGER, F_OK))) {
    if (!requested) remove(FSR_PROF_TRIGGER);
    memset(&g_fsr_prof_state, 0, sizeof g_fsr_prof_state); g_fsr_prof_state.on = 1;
    fprintf(f, "fsr: prof: started (%u lists, %u passes in the sequence)\n", FSR_PROF_LISTS, g_lp->npasses);
  }
  if (!g_fsr_prof_state.on || g_fsr_prof_state.lists < FSR_PROF_LISTS) return;
#ifdef FSR_PROFILES
  /* Rank by contribution per list, including lists that skipped a pass. */
  g_prof_pass = 0;
  for (uint32_t i = 1; i < FSR_PROF_MAX && i < g_lp->npasses; i++)
    if (g_fsr_prof_state.sum[i] > g_fsr_prof_state.sum[g_prof_pass]) g_prof_pass = i;
  g_prof_count = g_fsr_prof_state.lists;
  g_prof_ms = g_fsr_prof_state.sum[g_prof_pass] / (100000.0*g_prof_count);
  fprintf(f, "FSR profile: largest contribution pass %u %.3f ms/list over %u lists\n", g_prof_pass, g_prof_ms, g_prof_count);
#endif
  FILE *o = fopen(FSR_PROF_OUT, "w");
  double sum = 0;
  if (o) {
    fprintf(o, "# FSR_PROF: %u lists; GPU clock at 100 MHz; per pass index of the FT sequence: lists it ran in, mean ms, max ms\n", g_fsr_prof_state.lists);
#ifdef FSR_LEAN
    fprintf(o, "# FSR_LEAN: %s (%u full, %u lean, %u partial)\n",
            g_fsr_prof_state.full == g_fsr_prof_state.lists ? "all full" :
            g_fsr_prof_state.lean == g_fsr_prof_state.lists ? "all lean" : "mixed",
            g_fsr_prof_state.full, g_fsr_prof_state.lean,
            g_fsr_prof_state.lists - g_fsr_prof_state.full - g_fsr_prof_state.lean);
#endif
    for (uint32_t i = 0; i < FSR_PROF_MAX && i < g_lp->npasses; i++) if (g_fsr_prof_state.n[i]) {
      double m = g_fsr_prof_state.sum[i] / (double)g_fsr_prof_state.n[i] / 100000.0; sum += m * g_fsr_prof_state.n[i] / g_fsr_prof_state.lists;
      fprintf(o, "pass %u %u %.4f %.4f\n", i, g_fsr_prof_state.n[i], m, g_fsr_prof_state.max[i] / 100000.0);
    }
    fprintf(o, "total %u %.4f %.4f\nsum_of_passes_per_list %.4f\n", g_fsr_prof_state.lists, g_fsr_prof_state.total / (double)g_fsr_prof_state.lists / 100000.0, g_fsr_prof_state.tmax / 100000.0, sum);
    fclose(o);
  }
  fprintf(f, "fsr: prof: %s%s: %u lists, list %.3f ms mean (%.3f max), the passes' share %.3f ms\n", FSR_PROF_OUT, o ? "" : " NOT written",
          g_fsr_prof_state.lists, g_fsr_prof_state.total / (double)g_fsr_prof_state.lists / 100000.0, g_fsr_prof_state.tmax / 100000.0, sum);
  g_fsr_prof_state.on = 0;
}
#endif

#if defined(FSR_SOLIZ) && defined(FSR_HOOK_CALLS)
/* SOLIZ integration recon (read-only; main.c runs it once when /data/lpz/fsr_soliz_recon appears). The game's
 * upscaler writes its result somewhere: soliz_views.h expects that target as the fourth view (2560x1440, fmt 71,
 * layout 0x91b00fac, base 64 KiB aligned, d[4] d[6] d[7] zero). This dumps apply's result struct (its first
 * argument), the upscaler object (its second) and the input block's other pointers, scans every dump for image
 * descriptors, follows the known descriptor chain of those pointers, and then publishes the input block of 24
 * consecutive calls to see which of its words move per frame. */
static void fsr_soliz_scan(FILE *f, const char *what, uint64_t where, const uint64_t *q, int nq) {
  const uint32_t *d = (const uint32_t *)q;
  for (int o = 0; o + 8 <= nq * 2; o++) {
    uint64_t base = ((uint64_t)d[o] << 8) | ((uint64_t)(d[o + 1] & 0xff) << 40);
    uint32_t w = ((d[o + 2] & 0x3fff) << 2 | d[o + 1] >> 30) + 1;
    uint32_t h = ((d[o + 2] >> 14) & 0x3fff) + 1;
    uint32_t fmt = (d[o + 1] >> 20) & 0x1ff, sw = (d[o + 3] >> 20) & 0x1f;
    if (!base || (base & 0xfff) || base >= 0x800000000000ULL || !w || w > 8192 || !h || h > 8192 || fmt > 511 || sw > 31 || d[o + 4]) continue;
    fprintf(f, "  fsr: soliz recon: %s +%d of %#lx: descriptor base %#lx %ux%u fmt %u sw %u%s, words %08x %08x %08x %08x %08x %08x %08x %08x\n",
            what, o * 4, (unsigned long)where, (unsigned long)base, w, h, fmt, sw,
            fmt == 71 && ((w == 2560 && h == 1440) || (w == 3840 && h == 2160)) && d[o + 3] == 0x91b00facu && !d[o + 6] && !d[o + 7]
              ? (w == 2560 ? " -- the target?" : " -- a 4K target?") : "",
            d[o], d[o + 1], d[o + 2], d[o + 3], d[o + 4], d[o + 5], d[o + 6], d[o + 7]);
  }
}
/* one dump: the bytes at addr as qwords, their descriptor candidates, and up to cap of their pointers one level
 * deeper (64 bytes each). Every address is dumped once (g_fsr_recon_seen); stack addresses (>= 0x700000000000)
 * are not chased back to. */
static uint64_t g_fsr_recon_seen[512]; static int g_fsr_recon_nseen;
static void fsr_soliz_dump(pid_t pid, FILE *f, const char *what, uint64_t addr, int bytes, int cap, int depth) {
  uint64_t q[64];
  if (bytes > (int)sizeof q * 8) bytes = (int)sizeof q * 8;
  if (addr < 0x10000 || (addr & 7) || !fsr_address(addr, bytes)) { fprintf(f, "  fsr: soliz recon: %s at %#lx: not a plausible address\n", what, (unsigned long)addr); return; }
  for (int k = 0; k < g_fsr_recon_nseen; k++) if (g_fsr_recon_seen[k] == addr) return;
  if (g_fsr_recon_nseen < (int)(sizeof g_fsr_recon_seen / sizeof *g_fsr_recon_seen)) g_fsr_recon_seen[g_fsr_recon_nseen++] = addr;
  if (fsr_copyout(pid, addr, q, bytes)) { fprintf(f, "  fsr: soliz recon: %s at %#lx: unreadable\n", what, (unsigned long)addr); return; }
  fprintf(f, "  fsr: soliz recon: %s at %#lx, %d bytes:\n", what, (unsigned long)addr, bytes);
  for (int i = 0; i < bytes / 8; i += 2) fprintf(f, "    +%03x: %016lx %016lx\n", i * 8, (unsigned long)q[i], (unsigned long)q[i + 1]);
  fsr_soliz_scan(f, what, addr, q, bytes / 8);
  int chased = 0;
  for (int i = 0; i < bytes / 8 && chased < cap; i++) {
    uint64_t pt = q[i];
    if (pt == addr || (pt & 7) || pt >= 0x700000000000ULL || !fsr_address(pt, 64)) continue;
    uint64_t c[8];
    if (fsr_copyout(pid, pt, c, 64)) continue;
    char nm[96]; snprintf(nm, sizeof nm, "%s -> +%d:%#lx", what, i * 8, (unsigned long)pt);
    fsr_soliz_dump(pid, f, nm, pt, 64, depth > 1 ? 2 : 0, depth - 1);
    chased++;
  }
}
static void fsr_soliz_recon(pid_t pid, FILE *f) {
  struct fsr_pub p;
  if (!g_fsr_up) { fprintf(f, "fsr: soliz recon: the hook is not installed\n"); return; }
  if (!fsr_up_read(pid, &p) || !p.calls) { fprintf(f, "fsr: soliz recon: no call published\n"); return; }
  fprintf(f, "fsr: soliz recon: call %lu, arguments", (unsigned long)p.calls);
  for (int i = 0; i < 6; i++) fprintf(f, " %#lx", (unsigned long)p.arg[i]);
  fprintf(f, "\n  fsr: soliz recon: input block:");
  for (int i = 0; i < 22; i++) fprintf(f, " %016lx", p.in[i]);
  fprintf(f, "\n");
  g_fsr_recon_nseen = 0;
  fsr_soliz_dump(pid, f, "result (arg 0)", p.arg[0], 512, 10, 2);
  fsr_soliz_dump(pid, f, "upscaler (arg 1)", p.arg[1], 512, 12, 2);
  static const uint32_t offs[3] = {8, 0x28, 0x18};          /* the chain fsr_measure_desc follows for the three known inputs */
  /* Every input pointer that could still hold the target: the colour and depth sources (0, 1), the per-frame
   * records (2, 3, 4, 6; 5 is the motion vectors, known) and the four stable pointers the first round never touched
   * (14, 15, 17, 18). The zero words (10..13, 16, 19..21) and the float words (7..9) are skipped. */
  static const int hunt[] = {0, 1, 2, 3, 4, 6, 14, 15, 17, 18};
  for (unsigned hi = 0; hi < sizeof hunt / sizeof *hunt; hi++) {
    int i = hunt[hi];
    if (!p.in[i]) continue;
    char nm[48]; snprintf(nm, sizeof nm, "input [%d]", i);
    fsr_soliz_dump(pid, f, nm, p.in[i], 128, 4, 2);
    uint64_t q = p.in[i];
    for (int j = 0; j < 3 && q; j++) {
      uint64_t nx = 0;
      if ((q & 7) || !fsr_address(q, offs[j] + 8) || fsr_copyout(pid, q + offs[j], &nx, 8)) { q = 0; break; }
      q = nx;
    }
    if (!q) { fprintf(f, "  fsr: soliz recon: %s: the chain (+8, +0x28, +0x18) does not hold\n", nm); continue; }
    uint32_t w[8];
    if (fsr_copyout(pid, q, w, 32)) { fprintf(f, "  fsr: soliz recon: %s: the chain ends at %#lx, unreadable\n", nm, (unsigned long)q); continue; }
    fprintf(f, "  fsr: soliz recon: %s: the chain ends at %#lx: words %08x %08x %08x %08x %08x %08x %08x %08x\n", nm, (unsigned long)q,
            w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7]);
    fsr_soliz_scan(f, nm, q, (const uint64_t *)w, 8);
  }
  uint64_t seen = p.calls;
  fprintf(f, "  fsr: soliz recon: following 24 calls (5 s each at most)\n");
  for (int k = 0; k < 24; k++) {
    struct fsr_pub r; int got = 0;
    struct timespec t0, tn; clock_gettime(CLOCK_MONOTONIC, &t0);
    for (;;) {
      if (fsr_up_read(pid, &r) && r.calls != seen) { got = 1; break; }
      clock_gettime(CLOCK_MONOTONIC, &tn);
      if ((tn.tv_sec - t0.tv_sec) * 1000 + (tn.tv_nsec - t0.tv_nsec) / 1000000 >= 5000 || FSR_GAME_HELD(pid)) break;
      usleep(1000);
    }
    if (!got) { fprintf(f, "  fsr: soliz recon: no new call within 5 s (stopped at %d of 24)\n", k); break; }
    seen = r.calls;
    fprintf(f, "  fsr: soliz recon: call %lu:", (unsigned long)r.calls);
    for (int i = 0; i < 22; i++) fprintf(f, " %016lx", r.in[i]);
    fprintf(f, " args %#lx %#lx %#lx\n", (unsigned long)r.arg[0], (unsigned long)r.arg[1], (unsigned long)r.arg[2]);
  }
  fprintf(f, "fsr: soliz recon: done\n");
}
/* GPU recon (read-only; main.c runs it once when /data/lpz/fsr_soliz_gpu appears). The copy hook's newest
 * append record gives the worker context and where the game's words end; the words before the insert are walked
 * as PM4 here. Every dispatch's dimensions and the compute registers it runs under are logged (above all
 * USER_DATA_0..4, 0xb900..0xb910, whose words name the descriptor table the shader reads), and at each dispatch
 * the descriptor table is dumped at the addresses USER_DATA could form and scanned for the output surface. */
static void fsr_soliz_gpu(pid_t pid, FILE *f) {
  struct fsr_pub p;
  if (!g_fsr_up) { fprintf(f, "fsr: soliz gpu: the hook is not installed\n"); return; }
  if (!fsr_up_read(pid, &p)) { fprintf(f, "fsr: soliz gpu: no call published\n"); return; }
#ifdef FSR_HOOK_COPY
  if (!p.cp.n || !p.cp.ctl) { fprintf(f, "fsr: soliz gpu: the copy made no appends\n"); return; }
  uint64_t ctl = fsr_cp_ctl();
  struct fsr_cp_rec rec; int got = 0;
  for (uint32_t k = 0; k < 8 && !got; k++) {                 /* the newest stable append record */
    uint32_t n = p.cp.n - k, i = n % FSR_CP_NREC;
    struct fsr_cp_rec a, b;
    if (!fsr_copyout(pid, ctl + (uint64_t)i * sizeof rec, &a, sizeof a) &&
        !fsr_copyout(pid, ctl + (uint64_t)i * sizeof rec, &b, sizeof b) && !memcmp(&a, &b, sizeof a) && a.n == n) { rec = a; got = 1; }
  }
  if (!got) { fprintf(f, "fsr: soliz gpu: no stable append record among the last 8\n"); return; }
  uint64_t cb[7];
  if (fsr_copyout(pid, rec.ctx + FSR_CTX_CB, cb, sizeof cb)) { fprintf(f, "fsr: soliz gpu: context %#lx chunk bounds unreadable\n", (unsigned long)rec.ctx); return; }
  fprintf(f, "fsr: soliz gpu: append n=%u ctx %#lx up %#lx at %u; chunk bottom %#lx top %#lx cursor %#lx\n",
          rec.n, (unsigned long)rec.ctx, (unsigned long)rec.up, rec.at, (unsigned long)cb[0], (unsigned long)cb[1], (unsigned long)cb[2]);
  uint32_t nwin = rec.at < 384 ? rec.at : 384;
  static uint32_t w[384];
  if (!nwin || fsr_copyout(pid, rec.up - 4ull * nwin, w, 4ull * nwin)) { fprintf(f, "fsr: soliz gpu: the words before the insert are unreadable\n"); return; }
  uint32_t start = nwin;                                    /* a start from which the walk ends exactly at the insert */
  for (uint32_t s = 0; s < nwin && start == nwin; s++) {
    uint32_t i = s, np = 0;
    while (i < nwin && (w[i] >> 30) == 3) { i += ((w[i] >> 16) & 0x3fff) + 2; np++; }
    if (i == nwin && np >= 3) start = s;
  }
  if (start == nwin) { fprintf(f, "fsr: soliz gpu: the %u words do not end in whole PM4 packets\n", nwin); return; }
  uint32_t regs[128]; memset(regs, 0, sizeof regs); uint32_t scr[64]; int ndisp = 0;
  for (uint32_t i = start; i < nwin; ) {
    uint32_t h = w[i], op = (h >> 8) & 0xff, len = ((h >> 16) & 0x3fff) + 2;
    if (i + len > nwin) { fprintf(f, "fsr: soliz gpu: the packet at %u runs past the window\n", i); break; }
    if (op == 0x15 && len >= 5) {                            /* DISPATCH_DIRECT */
      fprintf(f, "fsr: soliz gpu: dispatch #%d at dword %u (header %08x): gx %u gy %u gz %u flags %#x; USER_DATA %#x %#x %#x %#x %#x; data:",
              ndisp, i, w[i], w[i+1], w[i+2], w[i+3], w[i+4], regs[64], regs[65], regs[66], regs[67], regs[68]);
      for (uint32_t j = 1; j < len; j++) fprintf(f, " %08x", w[i+j]);
      fprintf(f, "\n");
      ndisp++;
      uint64_t cand[4]; cand[0] = regs[66]; cand[1] = ((uint64_t)regs[65] << 32) | regs[66];
      cand[2] = ((uint64_t)regs[67] << 32) | regs[66]; cand[3] = ((uint64_t)regs[64] << 32) | regs[66];
      for (int c = 0; c < 4; c++) {
        uint64_t a = cand[c];
        if (a < 0x10000 || (a & 7) || !fsr_address(a, 512)) continue;
        static uint64_t q[64];
        if (fsr_copyout(pid, a, q, sizeof q)) continue;
        fprintf(f, "fsr: soliz gpu:   desc table form %d @%#lx (first 16 qwords):", c, (unsigned long)a);
        for (int t = 0; t < 16; t++) fprintf(f, " %016lx", (unsigned long)q[t]);
        fprintf(f, "\n");
        fsr_soliz_scan(f, "gpu desc table", a, q, 64);
      }
    } else if (op == 0x76 && len >= 3) {                     /* SET_SH_REG: w[i+1] the first register index, then values */
      uint32_t base = 0xb000u + 4u * w[i+1];
      for (uint32_t j = 2; j < len; j++) { uint32_t reg = base + 4u * (j - 2), x = fsr_cp_ix(reg); if (reg >= 0xb800 && x < 128) regs[x] = w[i+j]; }
    } else if (op == 0x63 && len >= 5) {                     /* LOAD_SH_REG_INDEX: loads registers from game memory */
      uint64_t a = ((uint64_t)w[i+1] & ~3ull) | ((uint64_t)w[i+2] << 32); uint32_t m = w[i+4];
      int pr = (w[i+3] >> 31) != 0;
      fprintf(f, "fsr: soliz gpu: load_sh_reg_index at %u from %#lx count %u%s\n", i, (unsigned long)a, m, pr ? " pairs" : "");
      if (m && m <= 32 && !fsr_copyout(pid, a, scr, 8 * m)) {
        if (pr) for (uint32_t j = 0; j + 1 < m; j += 2) {
          uint32_t reg = 0xb000u + 4u * (scr[j] & 0xffff), x = fsr_cp_ix(reg);
          fprintf(f, "fsr: soliz gpu:   pair %u: reg %#x (%s) = %#x\n", j / 2, reg,
                  reg >= 0xb800 && x < 128 ? fsr_cp_regname(reg) : "?", scr[j+1]);
          if (reg >= 0xb800 && x < 128) regs[x] = scr[j+1];
        }
        fsr_soliz_scan(f, "load block", a, (const uint64_t *)scr, m);
      }
    }
    i += len;
  }
  fprintf(f, "fsr: soliz gpu: %u dispatches in the window from dword %u\n", ndisp, start);
#else
  fprintf(f, "fsr: soliz gpu: needs FSR_HOOK=copy (no append records)\n");
#endif
}
#endif

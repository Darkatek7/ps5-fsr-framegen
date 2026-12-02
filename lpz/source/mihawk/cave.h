/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Room for more of LPZ's code inside the game: the padding behind the game's code. The idea is ps5-mvfg's
 * (github.com/Swordpdf/ps5-mvfg, native/one/cave_layout.h, c07eb20, by arctco): the known pieces of other patches are
 * taken whole, zeros included, and a piece of ours goes to its usual place or else to the first free 0x40-aligned
 * stretch. No lines are taken from it.
 *
 * The padding (VA = RVA + 0x400000, game 01.002.001): the game's last code byte is at 0x93692db, so 0x9369300 is the
 * first 0x40-aligned free byte; zeros follow up to 0x936A400 on the owner's console (run 76, read while the game ran),
 * where another patch's routine begins; LPZ's routine and the upscaler hook fill 0x936A600..0x936BC00. Only
 * LPZ_CAVE_LO..LPZ_CAVE_HI is handed out here.
 *
 * VI-Patch (github.com/ZiZc3/VI-Patch, src/patches.h at a65de04, generated from its PPSA38500.xml, which the PS Patch
 * System loads as well) writes code into that stretch for the features below. Each such piece counts as taken whether
 * it holds code now or zeros: a feature switched on at the next start of the game writes there without asking. Any
 * other byte that is not zero counts as taken with LPZ_CAVE_MARGIN bytes around it (an unknown patch's code or data
 * can hold zeros). A place that holds exactly our code already (an earlier start in this game session) is taken again.
 * Pure logic on a copy of the padding: tools/lpz/test-ratehook.c.
 */
#ifndef LPZ_CAVE_H
#define LPZ_CAVE_H
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define LPZ_CAVE_LO     0x9369300ULL
#define LPZ_CAVE_HI     0x936A400ULL
#define LPZ_CAVE_ALIGN  0x40u
#define LPZ_CAVE_MARGIN 32u
/* VI-Patch's pieces in the stretch, by feature (two features named by what they change, not by their title). Its
 * "Weather fix" (506 bytes at 0x936A400, on by default and on the owner's console) is where the stretch ends. */
static const struct { uint32_t va, len; const char *who; } LPZ_CAVE_KNOWN[] = {
  {0x93692e0, 156, "First person"},
  {0x9369400, 331, "Unlock hidden settings"},
  {0x936954c, 49, "Unlock hidden settings"},
  {0x9369580, 378, "an outfit patch"},
  {0x9369700, 233, "a character swap"},
  {0x9369800, 893, "an outfit patch"},
  {0x9369b80, 1127, "a character swap"},
  {0x936a000, 501, "an outfit patch"},
  {0x936a220, 76, "Ultrawide 21:9 or 32:9"},
  {0x936a270, 302, "FOV"},
  {0x936a39e, 88, "an outfit patch"},
};
#define LPZ_CAVE_NKNOWN (sizeof LPZ_CAVE_KNOWN / sizeof LPZ_CAVE_KNOWN[0])
enum { LPZ_CAVE_N = (int)(LPZ_CAVE_HI - LPZ_CAVE_LO) };

/* the known piece that holds `va`, or -1 */
static int lpz_cave_known(uint64_t va) {
  for (size_t k = 0; k < LPZ_CAVE_NKNOWN; k++)
    if (va >= LPZ_CAVE_KNOWN[k].va && va < (uint64_t)LPZ_CAVE_KNOWN[k].va + LPZ_CAVE_KNOWN[k].len) return (int)k;
  return -1;
}
/* len bytes at va are free: inside the padding, 0x40-aligned, in no known piece, zero, and no other byte that is not
 * zero within LPZ_CAVE_MARGIN of them */
static int lpz_cave_free(const uint8_t *area, uint64_t va, size_t len) {
  if (!len || va % LPZ_CAVE_ALIGN || va < LPZ_CAVE_LO || va + len > LPZ_CAVE_HI) return 0;
  for (size_t k = 0; k < LPZ_CAVE_NKNOWN; k++)
    if (va < (uint64_t)LPZ_CAVE_KNOWN[k].va + LPZ_CAVE_KNOWN[k].len && LPZ_CAVE_KNOWN[k].va < va + len) return 0;
  uint64_t a = va - LPZ_CAVE_MARGIN < LPZ_CAVE_LO ? LPZ_CAVE_LO : va - LPZ_CAVE_MARGIN;
  uint64_t b = va + len + LPZ_CAVE_MARGIN > LPZ_CAVE_HI ? LPZ_CAVE_HI : va + len + LPZ_CAVE_MARGIN;
  for (uint64_t x = a; x < b; x++)
    if (area[x - LPZ_CAVE_LO] && lpz_cave_known(x) < 0) return 0;
  return 1;
}
/* area: the bytes of LPZ_CAVE_LO..LPZ_CAVE_HI as read from the game. Where `code` (len bytes) goes: a place that holds
 * it already (*again = 1), else `pref` if free, else the first free 0x40-aligned place; 0 when there is none. */
static uint64_t lpz_cave_place(const uint8_t *area, const uint8_t *code, size_t len, uint64_t pref, int *again) {
  *again = 0;
  if (!len || len > (size_t)LPZ_CAVE_N) return 0;
  for (uint64_t va = LPZ_CAVE_LO; va + len <= LPZ_CAVE_HI; va += LPZ_CAVE_ALIGN)
    if (!memcmp(area + (va - LPZ_CAVE_LO), code, len)) { *again = 1; return va; }
  if (lpz_cave_free(area, pref, len)) return pref;
  for (uint64_t va = LPZ_CAVE_LO; va + len <= LPZ_CAVE_HI; va += LPZ_CAVE_ALIGN)
    if (lpz_cave_free(area, va, len)) return va;
  return 0;
}
/* the known pieces that hold code now (any byte not zero), for the log: "Weather fix, FOV" */
static void lpz_cave_present(const uint8_t *area, char *out, size_t cap) {
  size_t n = 0; out[0] = 0;
  for (size_t k = 0; k < LPZ_CAVE_NKNOWN; k++) {
    int on = 0;
    for (uint64_t x = LPZ_CAVE_KNOWN[k].va; !on && x < (uint64_t)LPZ_CAVE_KNOWN[k].va + LPZ_CAVE_KNOWN[k].len; x++)
      on = x >= LPZ_CAVE_LO && x < LPZ_CAVE_HI && area[x - LPZ_CAVE_LO];
    if (!on || (n && strstr(out, LPZ_CAVE_KNOWN[k].who))) continue;
    int w = snprintf(out + n, cap - n, "%s%s", n ? ", " : "", LPZ_CAVE_KNOWN[k].who);
    if (w < 0 || (size_t)w >= cap - n) break;
    n += (size_t)w;
  }
}
#endif

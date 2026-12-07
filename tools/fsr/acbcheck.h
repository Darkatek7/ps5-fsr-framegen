/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * FSR_HOOK=acb: the injector's pure helpers (upinject.h), kept apart so that tools/fsr/test-acbhook.c tests them alone:
 * the shape of an entry of the driver's queue table, and the words of the label-only ACB.
 *
 * The packet encodings are written from memory of Mesa's src/amd/common/sid.h and radv's radv_cs.c (gfx10, MEC); no
 * Mesa source was at hand to check them against (the ps5fg-shaders image has only the built driver). RELEASE_MEM is
 * the marker's exact form, which ran on this console in the game's graphics command buffer (FSR_HOOK=marker, run of
 * 2026-11-30: 4112 appends): PKT3 opcode 0x49 with 7 payload dwords; dword 1 0x528 is EVENT_TYPE BOTTOM_OF_PIPE_TS
 * (0x28) with EVENT_INDEX 5 and no cache action, which radv also uses for timestamps on compute queues; dword 2 is
 * DATA_SEL << 29 (2: the 64-bit value, 3: the 64-bit GPU clock) with DST_SEL 0 (memory) and INT_SEL 0. WRITE_DATA has
 * never run on this console: PKT3 opcode 0x37 with 2 + 1 payload dwords (radv: PKT3(PKT3_WRITE_DATA, 2 + count, 0)),
 * control S_370_DST_SEL(V_370_MEM = 5) at bit 8, S_370_WR_CONFIRM(1) at bit 20, S_370_ENGINE_SEL(V_370_ME = 0) at bit
 * 30; the repository's COPY_DATA words put DST_SEL 5 and WR_CONFIRM at the same bits. NOP: PKT3 opcode 0x10, here with
 * two payload dwords. It therefore comes last: the two RELEASE_MEM labels, then WRITE_DATA's, so a WRITE_DATA the MEC
 * does not take cannot look like a queue that never ran. The ACB is padded to 24 dwords, a multiple of 8 (as Mesa pads
 * its IBs, from memory; the driver's own rule is not known); the game's own ACBs are bounded only to 1..0xfffff dwords (run 108). */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "uphook.h"

#ifndef FSR_HOOK_ACB
#error "acbcheck.h is FSR_HOOK=acb's"
#endif

static inline uint64_t fsr_ac_q64(const uint8_t *e, unsigned off) { uint64_t v; memcpy(&v, e + off, 8); return v; }
static inline uint32_t fsr_ac_q32(const uint8_t *e, unsigned off) { uint32_t v; memcpy(&v, e + off, 4); return v; }

/* NULL when the FSR_AC_ENTRY bytes e, read at address at, are the driver's entry of queue q; else what is wrong.
 * Only the shape: the game's queues are busy, the idle ones are not, and both look so. */
static inline const char *fsr_ac_entry_shape(const uint8_t *e, uint64_t at, uint32_t q) {
  if (fsr_ac_q64(e, FSR_AC_E_ID) != q) return "its queue id (+0x0) is another";
  if (fsr_ac_q32(e, FSR_AC_E_38) != 0x38u) return "+0x8 does not hold 0x38";
  if (fsr_ac_q32(e, FSR_AC_E_ID32) != q) return "its queue id (+0xc) is another";
  if (fsr_ac_q64(e, FSR_AC_E_SELF) != at) return "its own address (+0x48) is another";
  return NULL;
}
/* NULL when the entry holds exactly `subs` submissions and the write offset `wr`: the driver's own one and 8 before the
 * first submission of ours (idle since the driver set it up), then what our last one left; else what differs */
static inline const char *fsr_ac_entry_count(const uint8_t *e, uint64_t subs, uint64_t wr) {
  if (fsr_ac_q64(e, FSR_AC_E_SUBS) != subs) return subs == 1 ? "it is not idle: submissions other than the driver's own one"
                                                              : "its submissions are not the count our own ones left";
  if (fsr_ac_q64(e, FSR_AC_E_WR) != wr) return subs == 1 ? "it is not idle: its write offset is not 8"
                                                          : "its write offset is not where our last submission left it";
  return NULL;
}

/* RELEASE_MEM as FSR_HOOK=marker writes it: when the work before it is done, to memory, the value (sel 2 << 29) or the
 * GPU clock (sel 3 << 29) */
static inline uint32_t *fsr_ac_rm(uint32_t *w, uint32_t sel, uint64_t addr, uint64_t data) {
  w[0] = 0xc0064900u; w[1] = 0x528u; w[2] = sel; w[3] = (uint32_t)addr; w[4] = (uint32_t)(addr >> 32);
  w[5] = (uint32_t)data; w[6] = (uint32_t)(data >> 32); w[7] = 0;
  return w + 8;
}
/* The ACB of one slot, its labels at lab (struct fsr_ac_lab): the clock, the tag FSR_AC_TAG | n, then n by WRITE_DATA.
 * patch: the dwords that receive n (the routine writes them right before the call). Returns its dwords (FSR_AC_WORDS). */
static inline uint32_t fsr_ac_build(uint32_t *w, uint64_t lab, uint16_t patch[FSR_AC_NPATCH]) {
  uint32_t *at = w;
  at = fsr_ac_rm(at, 0x60000000u, lab + offsetof(struct fsr_ac_lab, c), 0);
  at = fsr_ac_rm(at, 0x40000000u, lab + offsetof(struct fsr_ac_lab, t), FSR_AC_TAG);
  patch[0] = (uint16_t)(at - w - 3);                     /* the tag's low word: n */
  uint64_t wa = lab + offsetof(struct fsr_ac_lab, w);
  at[0] = 0xc0033700u; at[1] = (5u << 8) | (1u << 20); at[2] = (uint32_t)wa; at[3] = (uint32_t)(wa >> 32); at[4] = 0;
  patch[1] = (uint16_t)(at - w + 4);                     /* WRITE_DATA's data: n */
  at += 5;
  at[0] = 0xc0011000u; at[1] = 0; at[2] = 0; at += 3;   /* NOP: to 24 dwords */
  return (uint32_t)(at - w);
}
_Static_assert(offsetof(struct fsr_ac_lab, c) == 0 && offsetof(struct fsr_ac_lab, t) == 8 && offsetof(struct fsr_ac_lab, w) == 16,
               "the labels' layout");

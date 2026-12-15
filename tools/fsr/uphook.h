/* SPDX-License-Identifier: GPL-3.0-or-later
 * Shared by tools/fsr/uphook.c (in the game) and the injector (lpz/source/mihawk/main.c, LPZ_FSR). */
#pragma once
#include <stdint.h>
/* Both inside the areas LPZ's injector already proves free (zero, or its own) before it writes anything:
 * the code behind LPZ's routine (0x936A600 + 0x1600 is the end of the free bytes), the block behind LPZ's state. */
#ifdef FSR_HOOK_COPY
/* FSR_HOOK=copy is larger: it starts right behind LPZ's routine (4425 bytes, to 0x936B749; upinject.h asserts it) and
 * keeps the same end. uphook.ld takes the address from build-test.sh (--defsym). */
#define FSR_HOOK_ADDR  0x936B749ULL
#define FSR_HOOK_MAX   0x4B7ULL
#else
#define FSR_HOOK_ADDR  0x936B800ULL
#define FSR_HOOK_MAX   0x400ULL
#endif
#define FSR_PUB_ADDR   0xEBC7D00ULL
#define FSR_PUB_MAGIC  0x3152535046555046ULL
/* the game (base 0x400000), from ps5-mvfg's mvview.inc */
#define FSR_UP_ACTIVE  (0x400000ULL + 0xb3d2138ULL)             /* pointer to the active upscaler */
#define FSR_UP_OBJECT  (0x400000ULL + 0xb3d2db0ULL)             /* the "fallback" upscaler, the one a base PS5 uses */
#define FSR_UP_VTABLE  (0x400000ULL + 0xa34c4e0ULL)             /* its table */
#define FSR_UP_SLOT    (FSR_UP_VTABLE + 13 * 8)                 /* the table's entry for "apply" */
#define FSR_UP_APPLY   (0x400000ULL + 0x62eae60ULL)             /* what that entry holds in the game as shipped */
#ifdef FSR_HOOK_MEASURE
/* The calling thread's graphics context: a thread-local pointer at [fs:0 - 0x28], read the same way by apply and by
 * the routine around the flip. Its command buffer (the struct the flip hook gets as its first argument, LPZ's
 * struct agc_cb followed by the routine that grows it and that routine's argument, which is the context again) is at
 * +0x12610; apply records its dispatches there. A "kick" (the chunk closed and a new one begun) counts at +0x12120;
 * bit 0 at +0x1e6a0 enables the dispatches. Read only, to measure what apply appends; nothing is written there. */
#define FSR_CTX_TLS    0x28ULL
#define FSR_CTX_CB     0x12610ULL
#define FSR_CTX_KICKS  0x12120ULL
#define FSR_CTX_FLAGS  0x1e6a0ULL
#define FSR_CTX_GROW   0x5399a0ULL                               /* the game's command buffer grow routine */
#define FSR_CTX_MAX    8u                                       /* worker contexts published for one measurement */
#define FSR_DUMP_MAX   1024u                                    /* dwords copied out by the injector */

struct fsr_side {                        /* what apply may change in the context */
  uint64_t ctx, owner;                   /* raw TLS, and grow argument read only for a verified context */
  uint64_t cb[4];                        /* its command buffer's bottom, top, up, down */
  uint64_t kr;                           /* kicks (ctx + 0x12120, low 32 bits) | the command buffer's reserved words (+0x30) << 32 */
  uint64_t flags;                        /* ctx + 0x1e6a0 (bit 0 enables dispatch) */
};
struct fsr_call {                        /* one call of apply, as the routine saw it */
  struct fsr_side s[2];                  /* before and after the call */
};
#endif

#if defined(FSR_HOOK_MEASURE) && defined(FSR_HOOK_MARKER)
#error "FSR_HOOK=measure and FSR_HOOK=marker are separate variants"
#endif
#ifdef FSR_HOOK_MARKER
/* FSR_HOOK=marker (tools/fsr/stream-measure.md, step 2): after apply has returned, on the same thread, the routine
 * appends three RELEASE_MEM packets to the command buffer apply has just recorded into. Each makes the GPU write,
 * once apply's dispatches are done, its clock and a tag into memory LPZ owns: the "mark" page of the FSR test
 * sequence (g_lp->off_mark), from FSR_MK_AREA on. Neither LPZ's lists nor the injector use those bytes otherwise
 * (they use +0, +0x40, +0x100 and +0x200..0x217). LPZ's flip list (lsfg_build.h) copies the newest tag into a
 * record of its own when it begins. The context fields are the ones FSR_HOOK=measure read (CLAUDE.md). */
#define FSR_CTX_TLS    0x28ULL
#define FSR_CTX_CB     0x12610ULL
#define FSR_CTX_FLAGS  0x1e6a0ULL
#define FSR_CTX_GROW   0x5399a0ULL       /* the grow routine of a command buffer that is recording; 0x6546c0 once kicked */
#define FSR_MK_AREA    0x400ULL          /* from the mark page */
#define FSR_MK_SLOTS   32u               /* appends n go to record and slot n % 32 */
#define FSR_MK_REC     0x000ULL          /* CPU records (struct fsr_mk_rec), written by the routine */
#define FSR_MK_GPU     0x400ULL          /* GPU slots {clock, tag}, written by the appended packets */
#define FSR_MK_LAST    0x600ULL          /* the newest tag, written by the appended packets */
#define FSR_MK_FLIP    0x640ULL          /* {tag seen, clock} of LPZ's flip list k * 3 + h when it began */
#define FSR_MK_NFLIP   6u
#define FSR_MK_END     0x6a0ULL
#define FSR_MK_WORDS   24u               /* three RELEASE_MEM packets */
#define FSR_MK_MARGIN  1024u             /* dwords left free beyond the packets and the game's reserved words */
#define FSR_MK_RUN     0xffffffffu       /* armed without limit */
#define FSR_MK_PIPE    10u               /* mh_state.pipe_kind of the FSR test sequence (LP_PIPES in lsfg_build.h) */
#define FSR_MK_TAG     0x4d4b000000000000ULL   /* tag: "MK" << 48 | (LPZ's hist & 0xffff) << 32 | n */
enum { FSR_MK_CTX, FSR_MK_LIVE, FSR_MK_SPACE, FSR_MK_STATE, FSR_MK_RACE, FSR_MK_NREASON };
struct fsr_mk_rec {                      /* one append, as the routine saw it */
  uint32_t n, hist;                      /* n is written last; hist: LPZ's mh_state.hist at the append */
  uint64_t flips, ctx;                   /* LPZ's flip count (mh_state.calls) at the append, the context */
  uint32_t at, flags;                    /* where the packets begin, in dwords from the chunk's bottom; ctx + 0x1e6a0 */
};
struct fsr_mk {
  uint64_t va, area;                     /* LPZ's allocation (mh_state.va) and the marker area in it; va 0: no appends */
  uint32_t armed, kill;                  /* appends still allowed (FSR_MK_RUN: no limit); kill != 0: pure pass-through */
  uint32_t n;                            /* appends made */
  uint32_t refused[FSR_MK_NREASON];      /* armed calls that appended nothing, by reason */
  uint64_t ret;                          /* where apply returns to in the game (its caller), from the last armed call */
};
_Static_assert(sizeof(struct fsr_mk_rec) == 32 && FSR_MK_REC + FSR_MK_SLOTS * 32 <= FSR_MK_GPU &&
               FSR_MK_GPU + FSR_MK_SLOTS * 16 <= FSR_MK_LAST && FSR_MK_FLIP + FSR_MK_NFLIP * 16 <= FSR_MK_END &&
               FSR_MK_AREA + FSR_MK_END <= 0x1000, "the marker area must fit the mark page");
#endif

#if (defined(FSR_HOOK_MEASURE) || defined(FSR_HOOK_MARKER)) && defined(FSR_HOOK_COPY)
#error "FSR_HOOK=copy is a variant of its own"
#endif
#ifdef FSR_HOOK_COPY
/* FSR_HOOK=copy (tools/fsr/stream-measure.md, step 3): after apply has returned, on the same thread, the routine
 * copies a block of PM4 words the injector has prepared in LPZ's allocation into the command buffer apply has just
 * recorded into, behind apply's words, under the marker's checks. Depending on the stage the injector prepared, the
 * block saves the compute registers a dispatch of ours would change (s), also sets them and puts them back (r), or
 * also runs LPZ's rawmvf on the game's motion vector texture into a frame-tagged image of ours (c). Everything the
 * block touches in memory lies in the FSR test sequence: the control area (an image of its own, FSR_CP_* offsets
 * below), the two copy images, and the copy pass' descriptor table. The routine reads nothing from its own pages:
 * every value it needs is in its block (struct fsr_cp) or in the prepared words. */
#define FSR_CTX_TLS    0x28ULL
#define FSR_CTX_CB     0x12610ULL
#define FSR_CTX_FLAGS  0x1e6a0ULL
#define FSR_CTX_GROW   0x5399a0ULL       /* the grow routine of a command buffer that is recording; 0x6546c0 once kicked */
#define FSR_MK_PIPE    10u               /* mh_state.pipe_kind of the FSR test sequence (LP_PIPES in lsfg_build.h) */
#define FSR_MK_RUN     0xffffffffu       /* armed without limit */
#define FSR_CP_NSLOT   2u                /* copy images (ring slots): append n writes slot n % 2 */
#define FSR_CP_NREC    32u               /* CPU records: append n goes to record n % 32 */
#define FSR_CP_REC     0x0000ULL         /* struct fsr_cp_rec[32], written by the routine */
#define FSR_CP_GPU     0x0800ULL         /* struct fsr_cp_gpu[2], one per slot, written by the inserted words */
#define FSR_CP_FLIP    0x0900ULL         /* struct fsr_cp_flip[6]: LPZ's flip list k * 3 + h, when it began */
#define FSR_CP_CAPREC  0x09c0ULL         /* struct fsr_cp_flip: LPZ's capture section, when it began */
#define FSR_CP_CAPLIST 0x09e0ULL         /* struct fsr_cp_flip: FSR_MV=copy, the record of the list the capture ran in, from its start */
#define FSR_CP_SAVE    0x1000ULL         /* per slot: S1, S2, S3, each 128 dwords at (register - 0xb800) / 4 */
#define FSR_CP_SAVE_SZ 0x200ULL
#define FSR_CP_HEAD    0x1c00ULL         /* what the injector reads while it watches: everything above */
#define FSR_CP_PAIRS   0x2000ULL         /* per slot: the restore's table, (register offset, value) pairs as the game's
                                          * own LOAD_SH_REG_INDEX tables; the injector writes the offsets, the block the values */
#define FSR_CP_PAIRS_SZ 0x100ULL
#define FSR_CP_BLK     0x4000ULL         /* per slot: the prepared words */
#define FSR_CP_BLK_SZ  0x1000ULL
#define FSR_CP_END     0x6000ULL         /* what the routine bounds: the control area is a 64 KiB image */
/* FSR_MV=copy (stream-measure.md, step 6): behind FSR_CP_END, written by LPZ's lists only, never by the routine */
#define FSR_CP_CLEARED 0x6000ULL         /* uint64_t[2]: both slots' tags as the list found them right after it cleared the copy image */
#define FSR_CP_FRESH   0x6040ULL         /* struct fsr_cp_fresh[6]: list k * 3 + h when it began */
#define FSR_CP_GATE    0x6200ULL         /* uint32_t[2], FSR_GATE=1: lists the gate pass ran in, and those it showed the current
                                          * frame in (tools/fsr/gate_copy.comp counts them; upward from what the memory held);
                                          * FSR_CUT=1: a third, the lists it showed the current frame in at a camera cut;
                                          * FSR_MVCHECK=1: a fourth, the lists whose copy held invalid vectors (shown as the
                                          * current frame), a fifth, the largest invalid count of any list | FSR_CP_MVTAG << 16
                                          * (0 while the high half is not the tag), a sixth, that list's count split
                                          * (NaN or Inf | longer than 4000 px << 16); the seventh counts accepted interpolations */
#define FSR_CP_MVCHECK 0x6240ULL         /* uint32_t[FSR_CP_MVGROUPS], FSR_MVCHECK=1: each group of tools/fsr/mv_check.comp writes
                                          * its count of this list's invalid samples of the copy (NaN or Inf | long << 16) */
#define FSR_CP_MVGROUPS 16u
#define FSR_CP_UI      0x6280ULL         /* uint32_t[12], FSR_UIMOTION=1: tools/fsr/ui_motion.comp's ui_draw adds a list's counts:
                                          * lists, lists with moving UI, then tiles: with UI, moving, moved by the vote, bettered
                                          * by step 2's search, unsure, entries over a destination tile's list, that ran step 2,
                                          * ended at a zero misfit, held, held by the hold test (upward from what the memory held) */
#define FSR_CP_MVTAG   0x4d56u           /* "MV": gate_copy.comp's mark of a valid largest count (FSR_CP_GATE + 16) */
#define FSR_CP_MAXW    1024u             /* words of a block at most */
#define FSR_CP_MARGIN  1024u             /* dwords left free beyond the block and the game's reserved words */
#define FSR_CP_NPATCH  4u                /* positions in a block that receive n */
#define FSR_CP_TAG     0x43500000u       /* high word of a copy's tag: "CP" << 16 | slot; the low word is n */
enum { FSR_CP_CTX, FSR_CP_LIVE, FSR_CP_SPACE, FSR_CP_STATE, FSR_CP_DESC, FSR_CP_RACE, FSR_CP_NREASON };
struct fsr_cp_rec {                      /* one append, as the routine saw it */
  uint32_t n, hist;                      /* n is written last; hist: LPZ's mh_state.hist at the append */
  uint64_t flips, ctx, up;               /* LPZ's flip count (mh_state.calls) at the append, the context, where the words went */
  uint32_t at, flags;                    /* the same in dwords from the chunk's bottom; ctx + 0x1e6a0 */
  uint64_t pad[3];                       /* FSR_CUT: pad[0] is the upscaler's input qword +0x38 as published for the call
                                          * (fsr_pub.in[7]); its byte 5, input +0x3d, is the game's reset (a camera cut).
                                          * tools/fsr/gate_copy.comp (GATE_CUT) reads it at record + 40. Else 0. */
};
struct fsr_cp_gpu { uint64_t c0, c1, tag; uint32_t sync, pad[9]; };   /* clocks before and after the work, the tag last */
struct fsr_cp_flip { uint64_t tag[FSR_CP_NSLOT], clock, pad; };       /* both slots' tags as a list of LPZ's found them */
struct fsr_cp_fresh { uint64_t cleared[FSR_CP_NSLOT], now[FSR_CP_NSLOT], clock, pad[3]; };   /* the tags after the last clear; now; clock */
_Static_assert(sizeof(struct fsr_cp_fresh) == 64 && FSR_CP_END <= FSR_CP_CLEARED && FSR_CP_CLEARED + 16 <= FSR_CP_FRESH &&
               FSR_CP_FRESH + 6 * 64 <= 0x10000, "the fresh records lie in the control area's image, behind what the routine bounds");
_Static_assert(FSR_CP_FRESH + 6 * 64 <= FSR_CP_GATE && FSR_CP_GATE + 12 <= 0x10000, "the gate's counters: behind the fresh records");
_Static_assert(FSR_CP_GATE + 28 <= FSR_CP_MVCHECK && FSR_CP_MVCHECK % 16 == 0 && FSR_CP_MVCHECK + 4 * FSR_CP_MVGROUPS <= 0x10000,
               "FSR_MVCHECK's words: behind the gate's six counters, 16-byte aligned (gate_copy.comp loads them four at a time)");
_Static_assert(FSR_CP_MVCHECK + 4 * FSR_CP_MVGROUPS <= FSR_CP_UI && FSR_CP_UI % 16 == 0 && FSR_CP_UI + 48 <= 0x10000,
               "FSR_UIMOTION's counters: behind FSR_MVCHECK's words");
struct fsr_cp {
  uint64_t va, ctl;                      /* LPZ's allocation (mh_state.va) and the control area in it; va 0: no appends */
  uint32_t nwords, armed, kill, n;       /* words of every slot's block; appends still allowed; kill != 0: pass-through; appends made */
  uint32_t cap;                          /* != 0: the next append also asks LPZ for a capture (mh_state.cap_req) */
  uint16_t patch[FSR_CP_NPATCH];         /* dwords of the block that receive n */
  uint32_t refused[FSR_CP_NREASON];      /* armed calls that appended nothing, by reason */
  uint32_t desc[8];                      /* the motion vector descriptor the copy's table holds; apply must get the same */
  uint64_t soliz_cb[2];                  /* SOLIZ uniform pages of the two block slots; 0 disables the writes */
  uint32_t soliz_reset;                  /* calls still forced to reset=1 (injector: rebuild / cut) */
  uint32_t pad;                          /* alignment */
  uint64_t ret;                          /* where apply returns to in the game, from the last armed call */
};
_Static_assert(sizeof(struct fsr_cp_rec) == 64 && __builtin_offsetof(struct fsr_cp_rec, pad) == 40 && FSR_CP_REC == 0 && FSR_CP_NREC == 32 &&
               sizeof(struct fsr_cp_gpu) == 64 && sizeof(struct fsr_cp_flip) == 32 &&
               FSR_CP_REC + FSR_CP_NREC * 64 <= FSR_CP_GPU && FSR_CP_GPU + FSR_CP_NSLOT * 64 <= FSR_CP_FLIP &&
               FSR_CP_FLIP + 6 * 32 <= FSR_CP_CAPREC && FSR_CP_CAPREC + 32 <= FSR_CP_CAPLIST && FSR_CP_CAPLIST + 32 <= FSR_CP_SAVE &&
               FSR_CP_SAVE + FSR_CP_NSLOT * 3 * FSR_CP_SAVE_SZ <= FSR_CP_HEAD && FSR_CP_HEAD <= FSR_CP_PAIRS &&
               FSR_CP_PAIRS + FSR_CP_NSLOT * FSR_CP_PAIRS_SZ <= FSR_CP_BLK &&
               FSR_CP_BLK + FSR_CP_NSLOT * FSR_CP_BLK_SZ <= FSR_CP_END && FSR_CP_MAXW * 4 <= FSR_CP_BLK_SZ, "the control area's layout");
#endif

#if (defined(FSR_HOOK_MEASURE) || defined(FSR_HOOK_MARKER) || defined(FSR_HOOK_COPY)) && defined(FSR_HOOK_ACB)
#error "FSR_HOOK=acb is a variant of its own"
#endif
#if defined(FSR_HOOK_ACB) && defined(FSR_PROF)
#error "FSR_PROF and FSR_HOOK=acb both use the mark page from 0x400"
#endif
#ifdef FSR_HOOK_ACB
/* FSR_HOOK=acb (async compute, step 1: can LPZ submit an async compute command buffer at all?). While the injector has
 * armed it, the routine calls apply instead of jumping to it and then, on the same thread, calls the game's own graphics
 * driver function sceAgcDriverSubmitAcb once: an ACB of a few dwords in LPZ's allocation, which only writes three labels
 * there, to a hardware compute queue the game never uses. Nothing goes into the game's command buffers, LPZ's lists or
 * the game's queues. What run 108 measured (PPSA38500 01.002.001, firmware 13.00; stream-measure.md, "Async compute"):
 *   SubmitAcb(uint32_t queue, const {uint64_t gpu_addr; uint32_t dwords; uint8_t flag; uint8_t pad[3];} *): blob.c's
 *   struct agc_submit, the game passes flag 0; it returns 0, or 0x8a6d0003 for a rejected queue; below 0x20 it faults
 *   the CPU (no lower bound); it tail-jumps to SubmitCommandBuffer, which locks the queue. The game's queues are 0x20 + 8 k
 *   (k = 0..6); every other queue of 0x20..0x57 was idle since the driver set it up (1 submission, write offset 8).
 *   The driver's table of queues lies at SubmitAcb + 0x1da90, an entry of 0x90 bytes per queue from 0x20 on. */
#ifndef FSR_ACB_QUEUE
#define FSR_ACB_QUEUE  0x27u
#endif
#define FSR_AC_QOK(q)  ((q) >= 0x21u && (q) <= 0x47u && ((q) & 7u) != 0)   /* never one of the game's, never below 0x20 */
_Static_assert(FSR_AC_QOK(FSR_ACB_QUEUE), "FSR_ACB_QUEUE: a queue 0x21..0x47 that is not one of the game's (0x20 + 8 k)");
#define FSR_MK_PIPE    10u               /* mh_state.pipe_kind of the FSR test sequence (LP_PIPES in lsfg_build.h) */
#define FSR_AC_IMPORT  (0x400000ULL + 0xa3eb488ULL)   /* the game's import slot of sceAgcDriverSubmitAcb */
#define FSR_AC_TABLE   0x1da90ULL        /* the driver's queue table, from SubmitAcb's address: the entry of queue 0x20 */
#define FSR_AC_ENTRY   0x90ULL           /* bytes an entry */
#define FSR_AC_E_ID    0x00u             /* uint64_t: the queue id */
#define FSR_AC_E_38    0x08u             /* uint32_t: 0x38 */
#define FSR_AC_E_ID32  0x0cu             /* uint32_t: the queue id again */
#define FSR_AC_E_SEQ   0x28u             /* uint64_t: the driver's global sequence number of the queue's last submission */
#define FSR_AC_E_SUBS  0x30u             /* uint64_t: submissions */
#define FSR_AC_E_SELF  0x48u             /* uint64_t: the entry's own address */
#define FSR_AC_E_RING  0x60u             /* uint64_t: its ring's GPU address (16 KiB) */
#define FSR_AC_E_RSZ   0x78u             /* uint64_t: 0x0000400000000001 in run 108 (logged, not checked) */
#define FSR_AC_E_WR    0x88u             /* uint64_t: the ring's write offset in bytes */
/* In the mark page of the FSR test sequence (g_lp->off_mark), from FSR_AC_AREA on: LPZ's lists use +0..+0x217 of it
 * (tools/fsr/listlint.py checks that no list packet reaches this area), FSR_PROF and FSR_HOOK=marker, which also use it
 * from 0x400, are not built with this variant. One slot per step of the injector's ladder (a1, then a10), never written
 * again in a session once submitted: slot i's words at +i * FSR_AC_SLOT, its labels at FSR_AC_LABELS + i * 32. */
#define FSR_AC_AREA    0x400ULL
#define FSR_AC_NSLOT   11u
#define FSR_AC_SLOT    0x80ULL           /* 128-byte aligned, at most FSR_AC_MAXW dwords */
#define FSR_AC_MAXW    32u
#define FSR_AC_LABELS  0x580ULL
#define FSR_AC_END     0x6e0ULL
#define FSR_AC_WORDS   24u               /* clock, tag, WRITE_DATA and a NOP (acbcheck.h) */
#define FSR_AC_NPATCH  2u                /* dwords of an ACB that receive n: the tag's low word and WRITE_DATA's data */
#define FSR_AC_TAG     0x4143000000000000ULL   /* the tag: "AC" << 48 | n */
enum { FSR_AC_MAGIC, FSR_AC_KILL, FSR_AC_FN, FSR_AC_QUEUE, FSR_AC_STATE, FSR_AC_ALLOC, FSR_AC_IB, FSR_AC_NREASON };
struct fsr_ac_lab {                      /* the labels of one slot, written by its ACB in this order */
  uint64_t c;                            /* RELEASE_MEM: the GPU clock (100 MHz) */
  uint64_t t;                            /* RELEASE_MEM: the tag FSR_AC_TAG | n */
  uint32_t w, pad[3];                    /* WRITE_DATA: n */
};
struct fsr_ac {
  uint64_t fn, va, ib;                   /* SubmitAcb (the game's import holds it), LPZ's allocation (mh_state.va), the ACB in it */
  uint32_t queue, nwords;                /* the queue; the ACB's dwords */
  uint32_t armed, kill, n;               /* submissions still allowed; kill != 0: pure pass-through; submissions made */
  uint16_t patch[FSR_AC_NPATCH];         /* dwords of the ACB that receive n before the call */
  uint32_t refused[FSR_AC_NREASON];      /* arms used up without a call, by reason */
  /* the record of the last submission: n_in, flips and tsc0 right before the call, then rc, tsc1 and last n_out */
  uint32_t n_in, n_out;
  int32_t rc; uint32_t pad;
  uint64_t tsc0, tsc1, flips;            /* rdtsc around the call; LPZ's flip count (mh_state.calls) */
  uint64_t ret;                          /* where apply returns to in the game, from the last armed call */
};
_Static_assert(sizeof(struct fsr_ac_lab) == 32 && FSR_AC_NSLOT * FSR_AC_SLOT <= FSR_AC_LABELS &&
               FSR_AC_LABELS + FSR_AC_NSLOT * sizeof(struct fsr_ac_lab) <= FSR_AC_END && FSR_AC_AREA + FSR_AC_END <= 0x1000 &&
               FSR_AC_MAXW * 4 <= FSR_AC_SLOT && FSR_AC_WORDS <= FSR_AC_MAXW && FSR_AC_SLOT % 128 == 0 && FSR_AC_AREA % 128 == 0 &&
               FSR_AC_END % 8 == 0 && FSR_AC_AREA >= 0x218, "the ACB area: inside the mark page, behind LPZ's own words");
#endif

struct fsr_pub {
  uint64_t magic;                        /* written by the injector; the routine publishes only while it is there */
  uint64_t seq, calls;                   /* seq is odd while the routine writes */
  uint64_t arg[6], in[22], desc[3];      /* the call's arguments, the input block, where each descriptor was read */
#ifdef FSR_HOOK_MEASURE
  union {
    uint32_t words[3][8];                /* filled only in the injector's local snapshot */
    uint64_t allowed[FSR_CTX_MAX];       /* in the game: the measuring hook leaves descriptor copyout to the injector */
  };
  uint64_t stream_epoch;                 /* zero while the injector changes the list or is outside a measurement */
  uint32_t seq2;                         /* odd while the routine writes `last` */
  struct fsr_call last;                  /* the last call (any thread) */
#else
  uint32_t words[3][8];                  /* descriptors: motion vectors, depth, colour */
#endif
#ifdef FSR_HOOK_MARKER
  struct fsr_mk mk;
#endif
#ifdef FSR_HOOK_COPY
  struct fsr_cp cp;
#endif
#ifdef FSR_HOOK_ACB
  struct fsr_ac ac;
#endif
};
_Static_assert(sizeof(struct fsr_pub) <= 0x200, "fsr_pub does not fit behind LPZ's state");
#ifdef FSR_HOOK_MEASURE
_Static_assert(__builtin_offsetof(struct fsr_pub, allowed) == __builtin_offsetof(struct fsr_pub, words) &&
               sizeof(((struct fsr_pub *)0)->allowed) <= sizeof(((struct fsr_pub *)0)->words) &&
               __builtin_offsetof(struct fsr_pub, stream_epoch) == 368, "the measuring fields must fit the publication layout");
#endif

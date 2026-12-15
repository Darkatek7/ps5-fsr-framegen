/* Menoli mihawk - MihawkGen running inside GTA VI. State shared blob <-> injector. */
#pragma once
#include <stdint.h>
#define MH_STATE_ADDR 0xEBC7000ULL
#define MH_BLOB_ADDR  0x936A600ULL        /* free bytes at the end of the game's code: 0x936A600..0x936BC00 (the third-buffer routine starts there).
                                            * It used to be 0x9369800, but other game patches put a routine at 0x936A400 */
#define MH_BLOB_MAX   0x1600ULL
#define MH_MAGIC      0x38304C4F4E454D4DULL /* "MMENOL08" */
#define MH_FMT_ADDR   (0x400000ULL + 0xE7BBA94)
#define MH_OFF_STREAM 0x70000ULL            /* same as MP_OFF_STREAM of pipe.h */
#define MH_STREAM_SLOT 0x8000ULL            /* streams: k=0, k=1, photo */
#define MH_PAD_GOT    (0x400000ULL + 0xa3ea780)
#define MH_RATE_GOT   (0x400000ULL + 0xa3eaab8)   /* sceVideoOutSetFlipRate in the game's GOT (NID CBiu4mCE1DA; LPZ-Framegen fb46a6e) */
#define MH_OFF_UI     0xC0000ULL            /* same as MP_OFF_UI */
#define MH_UI_ROWS 16
#define MH_UI_COLS 44
#define MH_UI_BYTES (64 + MH_UI_ROWS * MH_UI_COLS + MH_UI_ROWS)
#define MH_DONE_VALUE 0x600DF00Du
struct mh_state {
  uint64_t magic;
  uint64_t fn_dmsize, fn_alloc, fn_map, fn_munmap, fn_release, fn_setflip, fn_submit;
  uint64_t size;                         /* bytes to allocate */
  uint64_t calls, gen_frames, skip_space, skip_bad, skip_idx;
  int32_t stage, req_stop, mode, after_stop;
  int32_t rc_alloc, rc_map, rc_submit, rc_munmap, rc_release, fmt;
  int64_t phys; uint64_t va;
  uint32_t slot_words[8], last_words;    /* words of each list (slot) */
  uint32_t snap_idx, drs_warm;   /* prime history without presenting synthetic frames */
  uint64_t fn_mmap, stg;                 /* transfer area (ordinary memory, 1 MiB) */
  int32_t rc_stg, rc_stg_unmap;
  uint64_t copy_off, copy_len;           /* request: copy stg[0..len) to va+off */
  uint32_t copy_seq, copy_done;
  int32_t gen_idx, wait_rc;              /* index of the third display buffer */
  uint64_t fn_wait, skip_wait;           /* sceAgcDriverWaitUntilSafeForRendering */
  uint64_t fn_fliprate; int32_t rate_set, rc_rate, rc_rate_back, drs_hold;   /* sceVideoOutSetFlipRate */
  /* FPS counter on the display */
  uint32_t ov_on, ov_real10, ov_tela10, pad6;
  uint32_t slot_ov[8][3];                /* [slot][overlay j]: position (words) of the 3 parameters */
  /* pacing diagnostics: per flip call, rdtsc + sceVideoOutGetFlipStatus */
  uint64_t fn_flipstatus; uint32_t ring_i; int32_t game_rate_last; /* formerly pad7, same offset for all blobs */
  /* queue limiter (latency): before the frame, waits until pending <= fila_max (0 = off) */
  uint64_t fn_usleep; int32_t fila_max, pad8; uint64_t lat_waits, lat_wait_us, lat_timeouts;
  struct { uint64_t tsc, flips, last_flip_tsc; uint32_t pending, curbuf, idx, gcq, wait_us, pend_after; } ring[32];
  /* controller: hook on the game's scePadReadState (GOT 0xa3ea780) */
  uint64_t fn_padread; uint32_t pad_buttons, pad_seq, pad_or, menu_open, pad_masked, pad_rc;
  uint8_t pad_sticks[4];
  /* menu (Menoli): frame gen on/off, combinations the game does not see, sharpness, menu text */
  int32_t fg_on, rate_mode;              /* rate_mode: 0 = untouched, 1 = 60 Hz, 2 = 30 Hz */
  uint32_t mask_c1, mask_c2;             /* combinations (3 buttons): with all of them pressed the game gets an idle controller */
  uint32_t slot_rc[8], rc_scale;         /* RCAS: position of the push in each slot and value (float) */
  /* lists: live = slot k * nvar + (hist % nvar); "game only" = solo0 + k; photo = slot 2 (MihawkGen) */
  uint64_t off_stream, off_ui;
  uint32_t nvar, hist, solo0, pipe_kind;  /* pipe_kind: 0 MihawkGen, 1..3 LSFG (flow 50/65/75%) */
  int32_t use_ib, pad9;                  /* 1: the list goes in by INDIRECT_BUFFER (4 words) */
  uint32_t solo_frames;
  /* space in the game's list (words) every frame, and the structure of the list (to find the request for space) */
  uint32_t sp_hist[16], sp_min, margin;   /* sp_hist[i]: frames with space in [i*1024, (i+1)*1024) */
  uint64_t cb_dump[16]; uint32_t cb_dumped, use_grow;   /* use_grow: asks for more space through the game's own routine */
  uint32_t grow_calls, grow_ok;
  /* capture (diagnostics): section of the list that only runs when cap_req; otherwise it becomes a NOP */
  uint32_t slot_cap[8][2];                /* [slot]: position and size (words) of the section */
  uint32_t cap_req, cap_done;
  /* extra frame (Private): when the game is late, 2 generated frames (t = 1/3 in the third buffer, 2/3 in the fourth) instead of 1.
   * Lists of their own at va + off_dbl + k * MH_DBL_SLOT (the 8 normal lists stay as they are). */
  uint64_t off_dbl, dbl_ticks;           /* dbl_ticks: one display refresh (16.67 ms) in rdtsc */
  int64_t dbl_acc;                       /* balance: game time - time covered by the flips sent (rdtsc) */
  uint32_t dbl_words[2], dbl_ov[2][4];
  int32_t gen_idx2, dbl_on;              /* gen_idx2: index of the fourth buffer (-1 = there is none) */
  uint32_t dbl_pend_max, dbl_frames;     /* only doubles if the queue holds up to dbl_pend_max pending flips */
  uint8_t ui[MH_UI_BYTES];               /* copied to va + MH_OFF_UI every frame */
#ifdef LPZ_FSR
  /* FSR test builds: the game's own sceVideoOutSetFlipRate goes through lpz_rate (ratehook.c; LPZ-Framegen fb46a6e).
   * Behind ui, so LPZ's routine (built without LPZ_FSR) sees the same layout as before. */
  uint64_t fn_rate_game;                 /* the system function, for every call that is not held */
  uint32_t game_rate_calls, game_rate_held;   /* the game's calls; those held while frame generation runs at 60 Hz */
  float drs_scale, drs_post; /* aligned render and post-chain scale pair */
#endif
};
#define MH_STG_SIZE 0x100000ULL
#define MH_DBL_SLOT 0x10000ULL
#define MH_OFF_DBL 0x100000ULL           /* double lists (2 x 64 KB) */
#define MH_OFF_DBL_TABLES 0x120000ULL    /* tables of the passes that write to the fourth buffer */
_Static_assert(sizeof(struct mh_state) <= 0xF00, "state too large");
#ifdef LPZ_FSR   /* the upscaler hook's block (tools/fsr/uphook.h, FSR_PUB_ADDR) starts at MH_STATE_ADDR + 0xD00 */
_Static_assert(sizeof(struct mh_state) <= 0xD00, "state too large for the FSR test build");
#endif

#!/bin/sh
# Builds the FSR test payload: LPZ with one more mode, "modo=fsrteste", whose sequence runs FSR passes on the game's
# frames without changing the picture. The sequence is tools/fsr/sequence.py:
#   tools/fsr/build-test.sh          FSR 3's optical flow (FSR_SEQ=of)
#   FSR_SEQ=fi tools/fsr/build-test.sh      the optical flow and three passes of FSR 3's interpolation: a generated frame
#   FSR_SEQ=luma tools/fsr/build-test.sh    only the optical flow's first pass
#   FSR_SEQ=raw tools/fsr/build-test.sh     "fi", capturing the game's motion vectors and depth too (check-mv.py)
#   FSR_SEQ=mv tools/fsr/build-test.sh      only that capture: the vectors as LPZ's scan finds them and as the game hands
#                                           them to its upscaler (uphook.c), the depth and both frames (check-mv.py)
#   FSR_SEQ=in tools/fsr/build-test.sh      the game's vectors and depth and both frames, whole, for FSR's passes on the PC
#   FSR_SEQ=in FSR_PAD_MIB=128 ...          the same with 128 MiB more that nothing uses: a larger cut from the game's pool
#   FSR_SEQ=tri tools/fsr/build-test.sh     three consecutive frames whole, the vectors and depth of the last two, two
#                                           strips and three list numbers (tri_stamp.comp) that prove them consecutive: a
#                                           skip-frame scene for the lab (SDR only; check-tri.py; stream-measure.md, "Three
#                                           consecutive frames for the lab")
#   FSR_SEQ=fg tools/fsr/build-test.sh      FSR 3's complete frame interpolation on the game's vectors and depth (SDR only);
#                                           FSR_CAP, FSR_WIN, FSR_WINY, FSR_WINX and FSR_GAME choose what is captured (fgcap.py,
#                                           check-fg.py)
#   FSR_HOOK=measure ...                    experimental: record the game's command buffer (uphook.c)
#   FSR_HOOK=marker ...                     experimental: append a GPU marker after the upscaler call when armed
#                                           (stream-measure.md, step 2)
#   FSR_HOOK=acb ...                        experimental: one label-only ACB a second to an idle compute queue through the
#                                           game's own SubmitAcb, on /data/lpz/fsr_acb (FSR_ACB_QUEUE, 0x27 by default;
#                                           stream-measure.md, "Async compute: a label-only ACB (acb1)")
#   FSR_SEQ=fg FSR_HOOK=copy ...            experimental: copy the game's motion vectors right after the upscaler call
#                                           when armed, in stages (stream-measure.md, step 3; check-copy.py)
#   FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy ...  and FSR's passes read that copy instead of the texture at the flip
#                                           (step 4): what HDR needs
#   FSR_SEQ=fg ... FSR_HUD=layer ...        and the interpolation leaves the HUD alone, by the game's HUD layer
#                                           (step 5, ffx-hud.patch; check-hud.py)
#   FSR_SEQ=fg ... FSR_HUD=layer FSR_HUDPREV=1 ...  and the previous frame's HUD coverage is kept (hud_keep.comp) and its
#                                           taps on it left out too (ffx-hudprev.patch; stream-measure.md, "The HUD of the
#                                           previous frame"; check-screen.py)
#   FSR_SEQ=fg ... FSR_HUDPREV=1 FSR_HUDFALL=1 ...  and where one frame's sample is on the HUD and the other's off screen,
#                                           the current frame's pixel, not inpainted (ffx-hudfall.patch; stream-measure.md,
#                                           "The strip beside the minimap"; check-screen.py's pockets)
#   FSR_SEQ=fg ... FSR_EDGE=1 ...           and fi_interpolate leaves the frames' darker outermost two rows and columns
#                                           out of its samples (step 6, ffx-edge.patch; check-edge.py)
#   FSR_SEQ=fg ... FSR_INSET=2 ...          and FSR's colour and interpolation rects inset by two texels: the same rows and
#                                           columns outside the picture by constants alone, every kernel unchanged
#                                           (stream-measure.md, "The edge line by constants")
#   FSR_SEQ=fg ... FSR_DM=1 ...             and fi_disocclusion_mask tests the frames' sample positions with the half
#                                           vector, as fi_interpolate samples them (ffx-dm.patch; stream-measure.md,
#                                           "The disocclusion mask's off-screen test")
#   FSR_SEQ=fg ... FSR_DM=1 FSR_SIL=1 ...   and, where no current-frame pixel reached a texel (beside a near object that
#                                           the background moves under), the mask's depth estimate is the field entry's
#                                           (ffx-sil.patch; stream-measure.md, "The contour line beside a near object")
#   FSR_SEQ=fg ... FSR_DM=1 FSR_STILL=1 ... and the previous frame is rejected where its sample lands on something that
#                                           stands still on screen while the texel's surface moves (the car a chase
#                                           camera follows; ffx-still.patch; stream-measure.md, "The car's rear on the
#                                           road"); with or without FSR_SIL=1
#   FSR_SEQ=fg ... FSR_DM=1 FSR_SIL=1 FSR_STILL=2 ...
#                                           the same test, with the vector at the sample judged by its projection on the
#                                           texel's motion, not by its length (ffx-still2.patch; stream-measure.md,
#                                           "FSR_STILL=2")
#   FSR_SEQ=fg ... FSR_HUDFALL=1 FSR_DM=1 FSR_SIL=1 FSR_STILL=1 FSR_HOLD=1 ...
#                                           and where the content stands still on screen under moving vectors (a car's
#                                           shadow in a chase camera), per pixel, fi_interpolate holds the matching game
#                                           sample or the frames' own pixel; the gate's depth part comes from
#                                           fi_disocclusion_mask (ffx-hold.patch; stream-measure.md, "A per-pixel hold");
#                                           FSR_STILL=1 or 2, not with FSR_SHADOW=1
#   FSR_SEQ=fg ... FSR_HUDFALL=1 FSR_SHADE=1 ...
#                                           and where one frame's sample is rejected by the mask and the other one's alone
#                                           is used, that sample takes the shading of what stands still on screen at the
#                                           pixel (the dark under a vehicle), weighted smoothly (ffx-shade.patch;
#                                           stream-measure.md, "Below the vehicle on the console's captures (run 75)");
#                                           not with FSR_HOLD=1 or FSR_SHADOW=1
#   FSR_SEQ=fg ... FSR_HUDFALL=1 FSR_LIGHT=1 ...
#                                           and where the light stands still on screen while the game's vectors move (a
#                                           vehicle's shadow), a sample takes the light of the place (light.comp,
#                                           ffx-light.patch; stream-measure.md, "The light of the place"); not with
#                                           FSR_HOLD=1, FSR_SHADOW=1 or FSR_SHADE=1
#   FSR_SEQ=fg ... FSR_LIGHT=1 FSR_DM=1 FSR_SIL=1 FSR_STILL=1 FSR_LIGHTZ=1 ...
#                                           and that rule only where the current frame's depth here is the surface the
#                                           field entry describes and the light here does not move with the vectors
#                                           (ffx-lightz.patch; stream-measure.md, "The light rule gated by depth")
#   FSR_SEQ=fg ... FSR_LIGHTZ=1 FSR_SLIDE=1 ...
#                                           and the light rule's stillness tolerant of a slide of 5 display pixels (a
#                                           vehicle's shadow that slides a little on screen with it; ffx-slide.patch;
#                                           stream-measure.md, "A slide of the still light")
#   FSR_SEQ=fg ... FSR_EDGEFIELD=1 FSR_STILLFIELD=1 ...
#                                           and a thing standing still on screen kept in the game vector field (the
#                                           road from under a car no longer drawn over its rim; ffx-stillfield.patch;
#                                           stream-measure.md, "The car's rim (FSR_STILLFIELD=1)")
#   FSR_SEQ=fg ... FSR_STILLFIELD=1 FSR_STILLLAND=3 ...
#                                           and that still thing also kept where its own half vector lands (bit 1) and the
#                                           surface also taken as come out from behind it by a relative colour test (bit
#                                           2): the followed vehicle's licence plate keeps its lower edge in a turn
#                                           (ffx-stillland.patch; stream-measure.md, "The plate's lower edge in a turn
#                                           (FSR_STILLLAND)"); 1 or 2: one of the two bits
#   FSR_SEQ=fg ... FSR_LIGHTZ=1 FSR_SLIDE=1 FSR_STRADDLE=1 ...
#                                           and the light rule also where both samples are painted and of the same light
#                                           but lie beyond a still shadow narrower than the vector (the notch in a cab
#                                           shadow's lobe), gated by a second bit plane of the mask's (ffx-straddle.patch;
#                                           stream-measure.md, "The notch in the shadow's lobe"); its kernels are int24's
#                                           (FSR_HUDCOARSE=1 FSR_PREVZ=6 FSR_PERF2=1), with the optical flow, not with
#                                           FSR_SHADOW=1, FSR_HOLD=1 or FSR_LIGHTMV=1
#   FSR_SEQ=fg ... FSR_STRADDLE=2 ...       the same with the term's moved test on the larger side, against the side mirror's
#                                           loop beside the cab's shadow (fi_interpolate*_straddle2; the mask is FSR_STRADDLE=1's;
#                                           out/keep/run99/notch3/REPORT.md, notch3's mxa)
#   FSR_SEQ=fg ... FSR_PXLIGHT=1 ...
#                                           and the light of the place per pixel after fi_inpainting (pxl_mean.comp,
#                                           pxl_apply.comp; stream-measure.md, "The light of the place, per pixel")
#   FSR_SEQ=fg ... FSR_PXBAND=1 FSR_PXSPLIT=1 ...
#                                           and pxl_apply_band[_hud_ov] as two passes that compute what it computes: the
#                                           step rule alone (pxl_apply_rgb*, half the registers) and the band rule alone
#                                           (pxl_band*); the picture unchanged (stream-measure.md, "A cheaper list";
#                                           check-same.py pxsplit)
#   FSR_SEQ=fg ... FSR_SLIDE=1 FSR_HUDCOARSE=1 ...
#                                           and fi_interpolate's HUD tests made only where hud_coarse.comp's bits (two a
#                                           cell of 8 x 8 pixels) say they can be true (ffx-hudcoarse.patch); the picture
#                                           unchanged (stream-measure.md, "A cheaper list"; check-same.py hudcoarse)
#   FSR_SEQ=fg ... FSR_SLIDE=1 FSR_LIGHTMV=1 ...
#                                           and the slide and pxl_apply's step rule only where the pixel's own motion is
#                                           large (none below 16 display pixels of the whole vector, full from 32): the
#                                           followed vehicle's licence plate no longer taken for still light
#                                           (ffx-lightmv.patch, pxl_apply.comp's PXL_MV; stream-measure.md, "The licence plate")
#   FSR_SEQ=fg ... FSR_PERF2=1 ...          and the same bits for less work: the optical flow's search on the masked SAD
#                                           instruction (*_msad, ffx-msad.patch), fi_reconstruct_previous_depth and int18's
#                                           mask without their samples of the distortion field LPZ binds black (*_nd,
#                                           ffx-nodist.patch), hud_coarse with its fetches batched (hud_coarse_batch); the
#                                           picture unchanged (stream-measure.md, "Another cheaper list"; check-same.py
#                                           msad, nodist, hcbatch). Also with FSR_SEQ=of, for a capture check-of.py judges
#   FSR_SEQ=fg ... FSR_PLACE=1 ...
#                                           and the light of the place below a vehicle after pxl_apply: FSR's picture
#                                           relit with the place's light where its two samples carry other light
#                                           (pxl_place.comp; stream-measure.md, "The light of the place below the
#                                           vehicle (FSR_PLACE=1)")
#   FSR_SEQ=fg ... FSR_PLACE=1 FSR_PERF3=1  and its two passes as pxl_place_mean[_hud]_fast and pxl_place[_hud]_fast
#                                           (PLACE_FAST): the same bits for less work (stream-measure.md, "Cheaper
#                                           place passes (FSR_PERF3=1)"; check-same.py placefast)
#   FSR_SEQ=fg ... FSR_UIMOTION=1 FSR_PERF4=1   and fi_interpolate on its *_uim_p4 kernel (check-same.py perf4)
#                                           With LEAN + SHARP, *_p4a also supports Ultra (check-interpolation.py).
#   FSR_SEQ=fg ... FSR_SHARP=1                image corrections and sharpening before ui_draw, opt-in
#   FSR_SEQ=fg ... FSR_FUSED_LUMA=1           generate optical flow levels 1..6 directly from the display (lite/lite2, transfer 0)
#   FSR_SEQ=fg ... FSR_LEAN=1                 /data/lpz/fsr_lean and fsr_full switch the pixel-light and place passes
#   FSR_SEQ=fg ... FSR_PERF3=1 FSR_PLACEGATE=1  and the block light computed, and the apply run, only in the 16 x 16
#                                           blocks the apply can read in the list (pxl_place_need first): the same picture
#                                           (stream-measure.md, "Only the blocks the apply reads (FSR_PLACEGATE=1)";
#                                           check-same.py placegate)
#   FSR_SEQ=fg ... FSR_RES_PCT=50 or 55     render at 1920x1080 or 2112x1188 instead of 60%
#                                           (2304x1296): boot3, the injector's pin and menu text, the sequence's render size
#                                           and the FSR_MVCHECK gate's threshold; the pool cut pinned at 256 MiB, as at 60%.
#                                           60 or nothing: the build as without it
#   FSR_SEQ=fg ... FSR_MV=copy FSR_WAIT=1 FSR_RES_PCT=toggle
#                                           all three sequences in one payload, each exactly as FSR_RES_PCT unset and
#                                           FSR_RES_PCT=50/55 generate it (out/fsr/r50 and out/fsr/r55;
#                                           tools/fsr/restoggle.py compares them and writes out/fsr/lsfg_pipe_ft_res.h).
#                                           The FSR menu chooses 50%, 55% or 60% from the next start (boot3 takes 50, 55 or
#                                           60 from the config); the injector runs the sequence for the size boot3's TAA2U
#                                           fix makes the game render at, and keeps frame generation off when that is not
#                                           known. The pool cut pinned at 256 MiB. Implies FSR_DEPTH=hook
#   FSR_DRS=1                             Enable the experimental live scale controller (menu default Off).
#                                           Requires toggle, FSR_LEAN, FSR_WAIT, FSR_GATE, FSR_LPZ13 and fresh copies.
#   FSR_SEQ=fg FSR_HOOK=copy ... FSR_DEPTH=hook
#                                           FSR reads the depth texture the game hands its upscaler: where LPZ's scan chose
#                                           another one, at 50%, the injector switches to the scan's candidate with that
#                                           base (tables rebuilt; later scans prefer it); at 60% it only says so
#                                           (tools/fsr/resinject.h). Injector only: the sequence is the same
#   FSR_SEQ=fg ... FSR_EDGEFIELD=1 ...
#                                           and the game vector field continued past the edge the picture leaves through
#                                           (ffx-edgefield.patch; stream-measure.md, "The edge the picture leaves through")
#   FSR_SEQ=fg ... FSR_HUDFALL=1 FSR_SHADOW=1 ...
#                                           and where the picture stands still on screen while the game's vectors move
#                                           (a car's shadow in a chase camera), decided per 16 x 16 block on the optical
#                                           flow's luma levels 3 and 4 (shadow_decide.comp; the previous frame's levels
#                                           made from its display buffer by shadow_luma.comp), and not where what the
#                                           game samples land on moves (a railing), fi_interpolate takes the matching
#                                           game sample or the blend of the frames at the pixel (ffx-shadow.patch;
#                                           stream-measure.md, "The car's shadow" and "Fewer false fires (g3)"); needs
#                                           the optical flow (not FSR_OF=off)
#   FSR_SEQ=fg ... FSR_CAP=pair ...         a list number on the GPU and each history variant's pyramid tagged with it
#                                           (pair_stamp.comp; stream-measure.md, "Which frames the history variants pair
#                                           (d1)"; check-pair.py)
#   FSR_SEQ=fg ... FSR_PREVZ=1 ...          this list's dilated depth and vectors kept at half the render size for the
#                                           next list (prevz_keep.comp; read by nothing of FSR's yet); FSR_CAP=prevz
#                                           captures them (check-prevz.py)
#   FSR_SEQ=fg ... FSR_LIGHTZ=1 FSR_PREVZ=4 ... and the mask rejects the previous frame where the kept vector at its sample
#                                           is another surface's and FSR keeps the current frame (a vehicle that slid on
#                                           screen in a turn; ffx-prevz.patch, *_lightz_prevzh); FSR_CAP=prevz to judge it;
#                                           FSR_PREVZ=5: only where the texel also shows the entry's surface (*_prevzv);
#                                           FSR_PREVZ=6: and only where the kept field jumps between the texel's place and
#                                           the landing, relative bound 0.35 (*_prevzk)
#   FSR_SEQ=fg ... FSR_BORDER=repair ...    and the game frames' darker outermost two rows and columns are replaced by the
#                                           third at the start of every list (border_repair.comp; stream-measure.md, "The
#                                           frame's border repaired"): FSR's passes as they are see frames without the border
#   FSR_SEQ=fg ... FSR_OF=lite ...          and the optical flow without level 0's search and filter: level 1's scale
#                                           pass gives FSR the flow (stream-measure.md, "The optical flow's cost");
#                                           FSR_OF=lite2: level 1 neither searched nor filtered either, its scale pass
#                                           on level 2's upscaled vectors gives the flow (stream-measure.md, run 92).
#                                           FSR_OF=off: no optical flow and no fi_optical_flow_vector_field at all.
#                                           Pass list only. FSR_SEQ=of FSR_OF=lite: the flow's capture (check-of.py)
#   ... FSR_PROF=1 ...                      a GPU clock after every pass and /data/lpz/fsr_prof (step 6; check-prof.py)
#   FSR_SEQ=fg ... FSR_HUDPREV=1 FSR_EDGEFIELD=1 FSR_STILLFIELD=1 FSR_OVCLEAN=1 ...
#                                           and the previous frame, which is on screen while the list runs, is not
#                                           written there: no restore under LPZ's counter and menu at the list's start
#                                           and no second drawing at its end (the box flickered with FSR's 6 to 7 ms
#                                           list);
#                                           ov_mark.comp marks where that frame shows them in the kept HUD coverage,
#                                           FSR's HUD-aware passes and pxl_apply_*_ov leave them out, light, pxl_mean and
#                                           both field passes read the clean pixels saved under them (ffx-ovclean.patch;
#                                           stream-measure.md, "The counter box without a restore"; check-ovclean.py);
#                                           not with FSR_HOLD, FSR_SHADOW, FSR_SHADE
#   ... FSR_MV=copy FSR_WAIT=1 ...          frame generation held off until the copy of the game's vectors is armed, and
#                                           again whenever it is not (tools/fsr/gateinject.h; injector only)
#   ... FSR_MV=copy FSR_GATE=1 ...          a list that finds no fresh copy shows the current frame instead of FSR's picture
#                                           on zero vectors (gate_copy.comp, one pass; check-gate.py)
#   ... FSR_GATE=1 FSR_CUT=1 ...            and so does a list whose newest copy is of a camera cut: the copy routine keeps the
#                                           upscaler's reset byte in its record, the gate (gate_copy_cut) reads it there
#                                           (stream-measure.md, "Camera cuts (FSR_CUT=1)"; check-gate.py, test-cphook.c)
#   ... FSR_GATE=1 FSR_MVCHECK=1 ...        and so does a list whose copy holds invalid vectors: mv_check.comp counts NaN, Inf
#                                           and vectors longer than 4000 render px (not the game's (-10000, -10000) marker)
#                                           on every 8th texel before FSR's passes, the gate (gate_copy[_cut]_mv) shows the
#                                           current frame from 52 of 46656 (ps5-mvfg's rule; check-gate.py, test-cphook.c)
#   ... FSR_STRADDLE=2 FSR_GATE=1 FSR_UIMOTION=1 ...
#                                           UI the game anchors in the world (markers over shops, vehicles) moves with the
#                                           world in the generated frame instead of being held at its current place:
#                                           ui_motion.comp classifies the HUD layer's tiles of 32 x 32 display px by the kept
#                                           coverage and the copy's vectors (five passes after hud_coarse; a tile whose
#                                           window holds UI its motion does not explain is held, and so is every tile of its
#                                           element), fi_interpolate leaves a MOVING tile's layer pixels to the scene
#                                           (ffx-uimotion.patch, *_uim),
#                                           ui_draw draws its UI at t = 1/2 before the gate and counts at uphook.h's FSR_CP_UI
#                                           (`fsr: ui:` every 10 s; check-ui.py, check-same.py uimotion; the idea is ps5-mvfg's
#                                           PR #163 by VibePorter). On int26's chain: FSR_HUD=layer FSR_HUDPREV=1
#                                           FSR_HUDFALL=1 FSR_LIGHT=1 FSR_STRADDLE=2 FSR_GATE=1, the optical flow, not
#                                           FSR_SHADE=1. FSR_CAP=ui captures its words, the vectors, the layer and both
#                                           frames in the window (check-fg.py's stage ui)
#   FSR_SEQ=fg ... FSR_BARRIER=lean ...     a pass ends with a barrier only where a later one depends on it, and that barrier
#                                           drains and invalidates GL0, GL1 and the scalar cache without flushing GL2; the
#                                           list's end and the capture section as before (tools/fsr/barrier.py plans it,
#                                           listlint.py checks every hazard, and its --selftest runs on the build).
#                                           FSR_BARRIER=plan: the same places, each barrier the one as before
#   With FSR_MV=copy the injector arms the copy by itself (step 6: c6) and the list clears the copy image after use;
#   FSR_AUTO=0 FSR_CLEAR=0 ...              leave either out: trigger files as in c5, no clear and no fresh records
#                                           the default hook copies its inputs and forwards the call
#   -> out/lpz_framegen_fsrtest.elf, out/fsr/fsr_manifest.json      (out/lpz_framegen.elf stays the normal build)
# On the console: preset=3 and modo=fsrteste in /data/lpz/config.txt, send the payload with the game closed, start the
# game, then create /data/lpz/capturar. The injector writes /data/lpz/fsr/*.bin; tools/fsr/check-of.py (or
# check-fi.py, check-luma.py) compares them on the PC.
# SPDX-License-Identifier: GPL-3.0-or-later
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${FSR_IMAGE:-ps5fg-shaders:latest}
# Compile SOLIZ from a verified local model source into this LPZ executable.
# The separate release is only consumed by the build, never run or embedded.
SOLIZ_DEF=
case "${FSR_SOLIZ:-}" in
  1)
    test "${FSR_SEQ:-}" = fg || { echo "FSR_SOLIZ=1 requires FSR_SEQ=fg" >&2; exit 1; }
    test -s "$ROOT/out/soliz/ps5-fg-f7c.elf" || { echo "Run python3 tools/fsr/soliz.py --fetch first" >&2; exit 1; }
    SOLIZ_DEF=-DFSR_SOLIZ ;;
  0|'') ;;
  *) echo "FSR_SOLIZ: 1, 0 or nothing" >&2; exit 1 ;;
esac
# FSR_SOLIZ_SYNTH=1: SOLIZ is fed a generated panning sky (tools/fsr/soliz_synth.comp) in place of the game's colour,
# velocity and depth, and its 14-pass list writes the game's target; the pool cut grows by 32 MiB for the sky's images
# (lpz/source/mihawk/soliz_native.h). A test of how the console executes the kernels, not a build to play with.
SYNTH_DEF=
case "${FSR_SOLIZ_SYNTH:-}" in
  1) test "${FSR_SOLIZ:-}" = 1 && test "${FSR_HOOK:-}" = copy && test "${FSR_RES_PCT:-}" = toggle ||
       { echo "FSR_SOLIZ_SYNTH=1 needs FSR_SOLIZ=1 FSR_HOOK=copy FSR_RES_PCT=toggle" >&2; exit 1; }
     SYNTH_DEF=-DFSR_SOLIZ_SYNTH ;;
  0|'') ;;
  *) echo "FSR_SOLIZ_SYNTH: 1, 0 or nothing" >&2; exit 1 ;;
esac
# FSR_SOLIZ_CU=1: SOLIZ's dispatches run in CU mode (COMPUTE_PGM_RSRC1.WGP_MODE cleared), a test against the dark
# specks its output shows on the console only (lpz/source/mihawk/soliz_native.h).
case "${FSR_SOLIZ_CU:-}" in
  1) test "${FSR_SOLIZ:-}" = 1 || { echo "FSR_SOLIZ_CU=1 needs FSR_SOLIZ=1" >&2; exit 1; }
     SOLIZ_DEF="$SOLIZ_DEF -DFSR_SOLIZ_CU" ;;
  0|'') ;;
  *) echo "FSR_SOLIZ_CU: 1, 0 or nothing" >&2; exit 1 ;;
esac
HOOK_DEF= HOOK_LD= HOOK_MAX=0x400
case "${FSR_HOOK:-}" in
  measure) HOOK_DEF=-DFSR_HOOK_MEASURE ;;
  marker) HOOK_DEF=-DFSR_HOOK_MARKER ;;
  copy) HOOK_DEF=-DFSR_HOOK_COPY HOOK_LD=--defsym=FSR_HOOK_ADDR=0x936B749 HOOK_MAX=0x4B7     # uphook.h
        test "${FSR_SEQ:-}" = fg || { echo "FSR_HOOK=copy needs FSR_SEQ=fg" >&2; exit 1; } ;;
  acb) HOOK_DEF="-DFSR_HOOK_ACB${FSR_ACB_QUEUE:+ -DFSR_ACB_QUEUE=$FSR_ACB_QUEUE}"     # uphook.h; queue 0x27 by default
       case "${FSR_SEQ:-of}" in of) ;; *) echo "FSR_HOOK=acb runs with the default sequence (FSR_SEQ=of) only" >&2; exit 1 ;; esac
       case "${FSR_ACB_QUEUE:-0x27}" in 0x2[1-7]|0x2[9a-f]|0x3[1-7]|0x3[9a-f]|0x4[1-7]) ;;
         *) echo "FSR_ACB_QUEUE: 0x21..0x47, not one of the game's queues 0x20, 0x28, 0x30, 0x38, 0x40 (lower-case hex)" >&2; exit 1 ;; esac ;;
  '') ;;
  *) echo "FSR_HOOK: measure, marker, copy, acb or nothing" >&2; exit 1 ;;
esac
case "${FSR_MV:-}" in
  copy) test "${FSR_HOOK:-}" = copy || { echo "FSR_MV=copy needs FSR_SEQ=fg FSR_HOOK=copy" >&2; exit 1; } ;;
  '') ;;
  *) echo "FSR_MV: copy or nothing" >&2; exit 1 ;;
esac
# FSR_RES_PCT: 50 or 55 reaches all three payloads (EXTRA_CFLAGS) and the sequence's generator; 60 is as unset, nothing passed
RES_DEF= RES_TOGGLE=
case "${FSR_RES_PCT:-}" in
  50|55) RES_DEF=-DFSR_RES_PCT=$FSR_RES_PCT
      test "${FSR_SEQ:-}" = fg || { echo "FSR_RES_PCT=$FSR_RES_PCT needs FSR_SEQ=fg" >&2; exit 1; } ;;
  toggle) RES_TOGGLE=-DFSR_RES_TOGGLE   # all three payloads; the generator runs for 60, 55 and 50
      test "${FSR_SEQ:-}" = fg && test "${FSR_MV:-}" = copy && test "${FSR_WAIT:-}" = 1 ||
        { echo "FSR_RES_PCT=toggle needs FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_WAIT=1" >&2; exit 1; } ;;
  ''|60) ;;
  *) echo "FSR_RES_PCT: 50, 55, 60, toggle or nothing" >&2; exit 1 ;;
esac
# FSR_DEPTH=hook: the injector only (tools/fsr/resinject.h); FSR_RES_PCT=toggle implies it
DEPTH_DEF=
case "${FSR_DEPTH:-}" in
  hook) DEPTH_DEF=-DFSR_DEPTH_HOOK
        test "${FSR_HOOK:-}" = copy || { echo "FSR_DEPTH=hook needs FSR_SEQ=fg FSR_HOOK=copy" >&2; exit 1; } ;;
  '') test -z "$RES_TOGGLE" || DEPTH_DEF=-DFSR_DEPTH_HOOK ;;
  *) echo "FSR_DEPTH: hook or nothing" >&2; exit 1 ;;
esac
# FSR_LPZ13=1: LPZ-Framegen v1.2 to v1.3.3's changes for this build (int30): VI-Patch's 1080p taken as 50%, boot3 compares
# before it writes, one LPZ at a time, quick taps in the menu, a 120 Hz notice, a log line on the second video output.
# All three payloads (boot3's check is in the normal build too); nothing in the sequence or the GPU lists changes.
LPZ13_DEF=
case "${FSR_LPZ13:-}" in
  1) LPZ13_DEF=-DFSR_LPZ13 ;;
  '') ;;
  *) echo "FSR_LPZ13: 1 or nothing" >&2; exit 1 ;;
esac
# FSR_PADFIX=1 or 2 (int31, issue #1: the menu that never opens; lpz/source/mihawk/padfix.h): 1 a read-only controller line
# in mihawk.txt and upstream's second shortcuts (L3+R3+Right the menu, L3+R3+Left on/off), 2 that and a hold that survives
# single reads (pad_or taken and cleared at every read). All three payloads, as FSR_LPZ13; the injector only uses it.
PADFIX_DEF=
case "${FSR_PADFIX:-}" in
  1|2) PADFIX_DEF=-DFSR_PADFIX=$FSR_PADFIX
       test "${FSR_LPZ13:-}" = 1 || { echo "FSR_PADFIX needs FSR_LPZ13=1" >&2; exit 1; } ;;
  '') ;;
  *) echo "FSR_PADFIX: 1, 2 or nothing" >&2; exit 1 ;;
esac
rm -f "$ROOT/out/fsr/uphook.o" "$ROOT/out/fsr/uphook.elf" "$ROOT/out/fsr/uphook.bin" "$ROOT/out/fsr/uphook_bin.h" "$ROOT/out/fsr/fsr_copy.h"
HUD_DEF=
case "${FSR_HUD:-}" in
  layer) HUD_DEF=-DFSR_HUD_LAYER
         test "${FSR_SEQ:-}" = fg || { echo "FSR_HUD=layer needs FSR_SEQ=fg" >&2; exit 1; } ;;
  '') ;;
  *) echo "FSR_HUD: layer or nothing" >&2; exit 1 ;;
esac
case "${FSR_HUDPREV:-}" in
  1) test "${FSR_SEQ:-}" = fg && test "${FSR_HUD:-}" = layer || { echo "FSR_HUDPREV=1 needs FSR_SEQ=fg FSR_HUD=layer" >&2; exit 1; }
     case "${FSR_EDGE:-}" in ''|0) ;; *) echo "FSR_HUDPREV=1 and FSR_EDGE=1: not built together" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_HUDPREV: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_HUDFALL:-}" in
  1) test "${FSR_HUDPREV:-}" = 1 || { echo "FSR_HUDFALL=1 needs FSR_HUDPREV=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_HUDFALL: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_EDGE:-}" in
  1) test "${FSR_SEQ:-}" = fg || { echo "FSR_EDGE=1 needs FSR_SEQ=fg" >&2; exit 1; }
     echo "warning: FSR_EDGE=1 killed the game on the console in three builds of three (stream-measure.md, step 6b)" >&2 ;;
  ''|0) ;;
  *) echo "FSR_EDGE: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_DM:-}" in
  1) test "${FSR_SEQ:-}" = fg || { echo "FSR_DM=1 needs FSR_SEQ=fg" >&2; exit 1; }
     case "${FSR_EDGE:-}" in ''|0) ;; *) echo "FSR_DM=1 and FSR_EDGE=1: not built together" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_DM: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_SIL:-}" in
  1) test "${FSR_DM:-}" = 1 || { echo "FSR_SIL=1 needs FSR_DM=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_SIL: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_STILL:-}" in
  1) test "${FSR_DM:-}" = 1 || { echo "FSR_STILL=1 needs FSR_DM=1" >&2; exit 1; } ;;
  2) test "${FSR_DM:-}" = 1 && test "${FSR_SIL:-}" = 1 || { echo "FSR_STILL=2 needs FSR_DM=1 and FSR_SIL=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_STILL: 1, 2 or nothing" >&2; exit 1 ;;
esac
case "${FSR_HOLD:-}" in
  1) test "${FSR_HUDFALL:-}" = 1 && test "${FSR_DM:-}" = 1 && test "${FSR_SIL:-}" = 1 || { echo "FSR_HOLD=1 needs FSR_HUDFALL=1, FSR_DM=1 and FSR_SIL=1" >&2; exit 1; }
     case "${FSR_STILL:-}" in 1|2) ;; *) echo "FSR_HOLD=1 needs FSR_STILL=1 or 2" >&2; exit 1 ;; esac
     case "${FSR_SHADOW:-}" in ''|0) ;; *) echo "FSR_HOLD=1 and FSR_SHADOW=1: not built together" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_HOLD: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_SHADE:-}" in
  1) test "${FSR_HUDFALL:-}" = 1 || { echo "FSR_SHADE=1 needs FSR_HUDFALL=1" >&2; exit 1; }
     case "${FSR_HOLD:-}${FSR_SHADOW:-}" in ''|0|00) ;; *) echo "FSR_SHADE=1 is not built with FSR_HOLD=1 or FSR_SHADOW=1" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_SHADE: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_LIGHT:-}" in
  1) test "${FSR_HUDFALL:-}" = 1 || { echo "FSR_LIGHT=1 needs FSR_HUDFALL=1" >&2; exit 1; }
     case "${FSR_HOLD:-}${FSR_SHADOW:-}${FSR_SHADE:-}" in ''|0|00|000) ;; *) echo "FSR_LIGHT=1 is not built with FSR_HOLD=1, FSR_SHADOW=1 or FSR_SHADE=1" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_LIGHT: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_LIGHTZ:-}" in
  1) test "${FSR_LIGHT:-}${FSR_DM:-}${FSR_SIL:-}${FSR_STILL:-}" = 1111 || { echo "FSR_LIGHTZ=1 needs FSR_LIGHT=1, FSR_DM=1, FSR_SIL=1 and FSR_STILL=1" >&2; exit 1; }
     case "${FSR_PREVZ:-}" in ''|0|4|5|6) ;; *) echo "FSR_LIGHTZ=1 is not built with FSR_PREVZ=1 (4, 5 and 6 are its mask)" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_LIGHTZ: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_SLIDE:-}" in
  1) test "${FSR_LIGHTZ:-}" = 1 || { echo "FSR_SLIDE=1 needs FSR_LIGHTZ=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_SLIDE: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_STILLFIELD:-}" in
  1) test "${FSR_EDGEFIELD:-}" = 1 || { echo "FSR_STILLFIELD=1 needs FSR_EDGEFIELD=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_STILLFIELD: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_STILLLAND:-}" in
  1|2|3) test "${FSR_STILLFIELD:-}" = 1 || { echo "FSR_STILLLAND=$FSR_STILLLAND needs FSR_STILLFIELD=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_STILLLAND: 1, 2, 3 or nothing" >&2; exit 1 ;;
esac
case "${FSR_STRADDLE:-}" in
  1|2) test "${FSR_LIGHTZ:-}${FSR_SLIDE:-}" = 11 || { echo "FSR_STRADDLE=$FSR_STRADDLE needs FSR_LIGHTZ=1 and FSR_SLIDE=1" >&2; exit 1; }
     test "${FSR_OF:-}" != off || { echo "FSR_STRADDLE=$FSR_STRADDLE needs the optical flow (its plane lies in F2[0]; not FSR_OF=off)" >&2; exit 1; }
     case "${FSR_SHADOW:-}${FSR_HOLD:-}${FSR_LIGHTMV:-}" in ''|0|00|000) ;; *) echo "FSR_STRADDLE=$FSR_STRADDLE is not built with FSR_SHADOW=1, FSR_HOLD=1 or FSR_LIGHTMV=1" >&2; exit 1 ;; esac
     test "${FSR_HUDCOARSE:-}${FSR_PERF2:-}${FSR_PREVZ:-}" = 116 || { echo "FSR_STRADDLE=$FSR_STRADDLE: its kernels are int24's (FSR_HUDCOARSE=1 FSR_PERF2=1 FSR_PREVZ=6)" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_STRADDLE: 1, 2 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PXLIGHT:-}" in
  1) test "${FSR_SEQ:-}" = fg || { echo "FSR_PXLIGHT=1 needs FSR_SEQ=fg" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PXLIGHT: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PXBAND:-}" in
  1) test "${FSR_PXLIGHT:-}" = 1 || { echo "FSR_PXBAND=1 needs FSR_PXLIGHT=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PXBAND: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PXSPLIT:-}" in
  1) test "${FSR_PXBAND:-}" = 1 || { echo "FSR_PXSPLIT=1 needs FSR_PXBAND=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PXSPLIT: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PLACE:-}" in
  1) test "${FSR_SEQ:-}" = fg || { echo "FSR_PLACE=1 needs FSR_SEQ=fg" >&2; exit 1; }
     test "${FSR_HUD:-}" != layer || test "${FSR_HUDPREV:-}" = 1 || { echo "FSR_PLACE=1 with FSR_HUD=layer needs FSR_HUDPREV=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PLACE: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_LIGHTMV:-}" in
  1) test "${FSR_SLIDE:-}" = 1 || { echo "FSR_LIGHTMV=1 is built on FSR_SLIDE=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_LIGHTMV: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PERF4:-}" in
  1) test "${FSR_UIMOTION:-}" = 1 || { echo "FSR_PERF4=1 needs FSR_UIMOTION=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PERF4: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PERF3:-}" in
  1) test "${FSR_PLACE:-}" = 1 || { echo "FSR_PERF3=1 needs FSR_PLACE=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PERF3: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_SHARP:-}" in
  1) SHARP_DEF=-DFSR_SHARP
     test "${FSR_UIMOTION:-}" = 1 && test "${FSR_HUDCOARSE:-}" = 1 || {
       echo "FSR_SHARP=1 needs FSR_UIMOTION=1 FSR_HUDCOARSE=1" >&2
       exit 1
     } ;;
  ""|0) SHARP_DEF= ;;
  *) echo "FSR_SHARP: 1, 0 or nothing" >&2; exit 1 ;;
esac
case "${FSR_LEAN:-}" in
  1) LEAN_DEF=-DFSR_LEAN
     if [ "${FSR_SEQ:-}" != fg ] || [ "${FSR_BARRIER:-}" != lean ] ||
        [ "${FSR_PXLIGHT:-}" != 1 ] || [ "${FSR_PLACE:-}" != 1 ]; then
       echo "FSR_LEAN=1 needs FSR_SEQ=fg FSR_BARRIER=lean FSR_PXLIGHT=1 FSR_PLACE=1" >&2
       exit 1
     fi ;;
  ""|0) LEAN_DEF= ;;
  *) echo "FSR_LEAN: 1, 0 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PLACEGATE:-}" in
  1) test "${FSR_PERF3:-}" = 1 || { echo "FSR_PLACEGATE=1 needs FSR_PERF3=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PLACEGATE: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_HUDCOARSE:-}" in
  1) test "${FSR_SLIDE:-}" = 1 && test "${FSR_HUDFALL:-}" = 1 || { echo "FSR_HUDCOARSE=1 is built on FSR_SLIDE=1 and FSR_HUDFALL=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_HUDCOARSE: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PERF2:-}" in
  1) test "${FSR_SEQ:-}" = fg || test "${FSR_SEQ:-of}" = of || { echo "FSR_PERF2=1 needs FSR_SEQ=fg or of" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PERF2: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_EDGEFIELD:-}" in
  1|''|0) ;;
  *) echo "FSR_EDGEFIELD: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_SHADOW:-}" in
  1) test "${FSR_HUDFALL:-}" = 1 || { echo "FSR_SHADOW=1 needs FSR_HUDFALL=1" >&2; exit 1; }
     test "${FSR_OF:-}" != off || { echo "FSR_SHADOW=1 needs the optical flow (not FSR_OF=off)" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_SHADOW: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_PREVZ:-}" in
  1) test "${FSR_SEQ:-}" = fg && test "${FSR_HOOK:-}" = copy || { echo "FSR_PREVZ=1 needs FSR_SEQ=fg FSR_HOOK=copy" >&2; exit 1; } ;;
  4|5|6) test "${FSR_SEQ:-}" = fg && test "${FSR_HOOK:-}" = copy && test "${FSR_LIGHTZ:-}" = 1 || { echo "FSR_PREVZ=$FSR_PREVZ needs FSR_SEQ=fg FSR_HOOK=copy FSR_LIGHTZ=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PREVZ: 1, 4, 5, 6 or nothing" >&2; exit 1 ;;
esac
case "${FSR_INSET:-}" in
  2) test "${FSR_SEQ:-}" = fg || { echo "FSR_INSET=2 needs FSR_SEQ=fg" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_INSET: 2 or nothing" >&2; exit 1 ;;
esac
case "${FSR_BORDER:-}" in
  repair) test "${FSR_SEQ:-}" = fg || { echo "FSR_BORDER=repair needs FSR_SEQ=fg" >&2; exit 1; }
          case "${FSR_EDGE:-}${FSR_INSET:-}" in ''|0|00) ;; *) echo "FSR_BORDER=repair is an alternative to FSR_EDGE=1 and FSR_INSET=2: not built together" >&2; exit 1 ;; esac ;;
  '') ;;
  *) echo "FSR_BORDER: repair or nothing" >&2; exit 1 ;;
esac
case "${FSR_OF:-}" in
  lite) case "${FSR_SEQ:-of}" in fg|of) ;; *) echo "FSR_OF=lite needs FSR_SEQ=fg or of" >&2; exit 1 ;; esac ;;
  lite2|off) test "${FSR_SEQ:-}" = fg || { echo "FSR_OF=$FSR_OF needs FSR_SEQ=fg" >&2; exit 1; } ;;
  ''|full) ;;
  *) echo "FSR_OF: full, lite, lite2, off or nothing" >&2; exit 1 ;;
esac
WAIT_DEF=
case "${FSR_WAIT:-}" in
  1) WAIT_DEF=-DFSR_FG_WAIT
     test "${FSR_MV:-}" = copy && test "${FSR_AUTO:-1}" = 1 || { echo "FSR_WAIT=1 needs FSR_MV=copy with the automatic arming (not FSR_AUTO=0)" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_WAIT: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_GATE:-}" in
  1) test "${FSR_MV:-}" = copy && test "${FSR_CLEAR:-1}" = 1 || { echo "FSR_GATE=1 needs FSR_MV=copy with the copy image's clear (not FSR_CLEAR=0)" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_GATE: 1 or nothing" >&2; exit 1 ;;
esac
CUT_DEF=
case "${FSR_CUT:-}" in
  1) CUT_DEF=-DFSR_CUT    # the copy routine (its record keeps the reset byte), the injector (its report); the gate's kernel by sequence.py
     test "${FSR_GATE:-}" = 1 || { echo "FSR_CUT=1 needs FSR_GATE=1" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_CUT: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_MVCHECK:-}" in
  1) test "${FSR_GATE:-}" = 1 || { echo "FSR_MVCHECK=1 needs FSR_GATE=1" >&2; exit 1; } ;;   # sequence.py and the injector only
  ''|0) ;;
  *) echo "FSR_MVCHECK: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_UIMOTION:-}" in
  1) test "${FSR_SEQ:-}${FSR_HUD:-}${FSR_HUDPREV:-}${FSR_HUDFALL:-}${FSR_LIGHT:-}${FSR_STRADDLE:-}${FSR_GATE:-}" = fglayer11121 ||
       { echo "FSR_UIMOTION=1 is built on int26's chain: FSR_SEQ=fg FSR_HUD=layer FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_LIGHT=1 FSR_STRADDLE=2 FSR_GATE=1" >&2; exit 1; }
     test "${FSR_OF:-}" != off || { echo "FSR_UIMOTION=1 needs the optical flow (its bits lie in F2[0]; not FSR_OF=off)" >&2; exit 1; }
     case "${FSR_SHADE:-}" in ''|0) ;; *) echo "FSR_UIMOTION=1 is not built with FSR_SHADE=1" >&2; exit 1 ;; esac ;;   # sequence.py and the injector
  ''|0) ;;
  *) echo "FSR_UIMOTION: 1 or nothing" >&2; exit 1 ;;
esac
case "${FSR_OVCLEAN:-}" in
  1) test "${FSR_HUDPREV:-}" = 1 || { echo "FSR_OVCLEAN=1 needs FSR_HUDPREV=1" >&2; exit 1; }
     test "${FSR_EDGEFIELD:-}${FSR_STILLFIELD:-}" = 11 || { echo "FSR_OVCLEAN=1 needs FSR_EDGEFIELD=1 FSR_STILLFIELD=1" >&2; exit 1; }
     case "${FSR_HOLD:-}${FSR_SHADOW:-}${FSR_SHADE:-}" in ''|0|00|000) ;; *) echo "FSR_OVCLEAN=1 is not built with FSR_HOLD=1, FSR_SHADOW=1 or FSR_SHADE=1" >&2; exit 1 ;; esac ;;
  ''|0) ;;
  *) echo "FSR_OVCLEAN: 1 or nothing" >&2; exit 1 ;;
esac
for v in FSR_AUTO FSR_CLEAR; do
  eval "x=\${$v:-}"
  case "$x" in
    0|1) test "${FSR_MV:-}" = copy || { echo "$v needs FSR_MV=copy" >&2; exit 1; } ;;
    '') ;;
    *) echo "$v: 0, 1 or nothing" >&2; exit 1 ;;
  esac
done
DRS_DEF=
case "${FSR_DRS:-0}" in
  1) test -n "$RES_TOGGLE" && test -n "$LEAN_DEF" && test -n "$WAIT_DEF" && test -n "$LPZ13_DEF" &&
     test "${FSR_GATE:-}" = 1 && test "${FSR_CLEAR:-1}" != 0 && test "${FSR_MV:-}" = copy || {
       echo "FSR_DRS=1 needs toggle, lean, wait, LPZ13, gate and copied motion vectors" >&2; exit 1; }
     DRS_DEF=-DFSR_DRS ;;
  0) ;;
  *) echo "FSR_DRS: 0 or 1" >&2; exit 1 ;;
esac
BAR_DEF=
case "${FSR_BARRIER:-}" in
  lean) BAR_DEF=-DFSR_BARRIER_LEAN
        test "${FSR_SEQ:-}" = fg || { echo "FSR_BARRIER=lean needs FSR_SEQ=fg" >&2; exit 1; } ;;
  plan) BAR_DEF="-DFSR_BARRIER_LEAN -DFSR_BARRIER_PLAN"
        test "${FSR_SEQ:-}" = fg || { echo "FSR_BARRIER=plan needs FSR_SEQ=fg" >&2; exit 1; } ;;
  '') ;;
  *) echo "FSR_BARRIER: lean, plan or nothing" >&2; exit 1 ;;
esac
PROF_DEF=
case "${FSR_PROF:-}" in
  1) PROF_DEF=-DFSR_PROF
     test "${FSR_SEQ:-}" = fg || { echo "FSR_PROF=1 needs FSR_SEQ=fg" >&2; exit 1; }
     test "${FSR_HOOK:-}" != marker && test "${FSR_HOOK:-}" != acb || { echo "FSR_PROF=1 and FSR_HOOK=marker or acb both use the mark page from 0x400" >&2; exit 1; } ;;
  ''|0) ;;
  *) echo "FSR_PROF: 1 or nothing" >&2; exit 1 ;;
esac
HUD_BINS="fi_interpolate_atlas_hud fi_compute_inpainting_pyramid_atlas_hud fi_interpolate_hud fi_compute_inpainting_pyramid_hud hud_window fi_interpolate_edge fi_interpolate_atlas_edge fi_interpolate_hud_edge fi_interpolate_atlas_hud_edge fi_disocclusion_mask_dm fi_disocclusion_mask_atlas_dm fi_disocclusion_mask_dm_sil fi_disocclusion_mask_atlas_dm_sil fi_disocclusion_mask_dm_still fi_disocclusion_mask_atlas_dm_still fi_disocclusion_mask_dm_sil_still fi_disocclusion_mask_atlas_dm_sil_still border_repair screen_step fi_interpolate_atlas_hudprev fi_interpolate_hudprev fi_interpolate_atlas_hudfall fi_interpolate_hudfall hud_keep hud_pair shadow_decide shadow_luma pair_stamp prevz_keep fi_interpolate_atlas_hudfall_shadow fi_interpolate_hudfall_shadow fi_interpolate_shadow fi_disocclusion_mask_dm_sil_still_hold fi_disocclusion_mask_atlas_dm_sil_still_hold fi_interpolate_hold fi_interpolate_hudfall_hold fi_interpolate_atlas_hudfall_hold fi_disocclusion_mask_dm_sil_still2 fi_disocclusion_mask_atlas_dm_sil_still2 fi_disocclusion_mask_dm_sil_still2_hold fi_disocclusion_mask_atlas_dm_sil_still2_hold fi_interpolate_shade fi_interpolate_atlas_hudfall_shade fi_game_motion_vector_field_edgefield fi_interpolate_light fi_interpolate_atlas_hudfall_light light gate_copy gate_copy_cut fi_disocclusion_mask_dm_sil_still_lightz fi_disocclusion_mask_atlas_dm_sil_still_lightz fi_interpolate_lightz fi_interpolate_atlas_hudfall_lightz fi_interpolate_lightz_slide fi_interpolate_atlas_hudfall_lightz_slide fi_game_motion_vector_field_edgefield_stillfield ov_mark pxl_apply_hud_ov pxl_apply_band_hud_ov light_ov pxl_mean_ov pxl_mean_rgb_ov fi_game_motion_vector_field_edgefield_stillfield_ov fi_optical_flow_vector_field_ov pxl_apply_rgb pxl_apply_rgb_hud pxl_apply_rgb_hud_ov pxl_band pxl_band_hud pxl_band_hud_ov pxl_place pxl_place_hud pxl_place_mean pxl_place_mean_hud pxl_place_fast pxl_place_hud_fast pxl_place_mean_fast pxl_place_mean_hud_fast pxl_place_need pxl_place_need_hud pxl_place_need_strict pxl_place_gate pxl_place_hud_gate pxl_place_mean_gate pxl_place_mean_hud_gate hud_coarse fi_interpolate_atlas_hudfall_lightz_slide_hc fi_interpolate_hudfall_lightz_slide_hc tri_stamp hud_coarse_batch of_compute_optical_flow_advanced_v5_msad of_compute_optical_flow_advanced_v5_ldsr of_compute_optical_flow_advanced_v5_msad_ldsr fi_reconstruct_previous_depth_nd fi_disocclusion_mask_dm_sil_still_lightz_prevzk_nd fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk_nd fi_interpolate_lightz_slide_mv fi_interpolate_hudfall_lightz_slide_mv fi_interpolate_atlas_hudfall_lightz_slide_mv fi_interpolate_atlas_hudfall_lightz_slide_mv_hc fi_interpolate_hudfall_lightz_slide_mv_hc pxl_apply_mv pxl_apply_band_mv pxl_apply_hud_ov_mv pxl_apply_band_hud_ov_mv pxl_apply_rgb_hud_ov_mv fi_game_motion_vector_field_edgefield_stillfield_land1 fi_game_motion_vector_field_edgefield_stillfield_land2 fi_game_motion_vector_field_edgefield_stillfield_land3 fi_game_motion_vector_field_edgefield_stillfield_land1_ov fi_game_motion_vector_field_edgefield_stillfield_land2_ov fi_game_motion_vector_field_edgefield_stillfield_land3_ov fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle fi_interpolate_hudfall_lightz_slide_hc_straddle fi_interpolate_lightz_slide_straddle fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk_nd_straddle fi_disocclusion_mask_dm_sil_still_lightz_prevzk_straddle fi_disocclusion_mask_dm_sil_still_lightz_straddle mv_check gate_copy_mv gate_copy_cut_mv gate_copy_mv_r50 gate_copy_cut_mv_r50 gate_copy_mv_r55 gate_copy_cut_mv_r55 fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2 fi_interpolate_hudfall_lightz_slide_hc_straddle2 fi_interpolate_lightz_slide_straddle2"
# FSR_UIMOTION=1's kernels (ui_motion.comp's are in hc; its fi_interpolate is built only for it, with the PC's variant and
# that variant's fault for tools/fsr/check-ui.py, so that the build's own folder runs every check of it)
UI_BINS="ui_pack ui_tiles ui_vote ui_draw fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2_uim fi_interpolate_hudfall_lightz_slide_hc_straddle2_uim fi_interpolate_hudfall_lightz_slide_hc_straddle2_uimk"
UI_GROUPS=; test "${FSR_UIMOTION:-}" != 1 || UI_GROUPS="fihflightzscst2uim fihmflightzscst2uim fihmflightzscst2uimk"
case "${FSR_FUSED_LUMA:-}" in
  1) case "${FSR_SEQ:-}/${FSR_OF:-}" in
       fg/lite|fg/lite2) ;;
       *) echo "FSR_FUSED_LUMA=1 needs FSR_SEQ=fg and FSR_OF=lite or lite2" >&2; exit 1 ;;
     esac
     UI_GROUPS="$UI_GROUPS offused"
     UI_BINS="$UI_BINS of_compute_luminance_pyramid_fused" ;;
  0|'') ;;
  *) echo "FSR_FUSED_LUMA: 1, 0 or nothing" >&2; exit 1 ;;
esac
if [ "${FSR_PERF4:-}" = 1 ]; then
  UI_BINS="$UI_BINS fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2_uim_p4"
  UI_GROUPS="$UI_GROUPS fihflightzscst2uimp4"
  if [ -n "$SHARP_DEF" ] && [ -n "$LEAN_DEF" ]; then
    UI_BINS="$UI_BINS fi_setup_adaptive fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2_uim_p4a"
    UI_GROUPS="$UI_GROUPS fisetupadaptive fiadaptive"
  fi
fi
rm -f "$ROOT/out/fsr/of_prepare_luma.bin" "$ROOT/out/fsr/fi_interpolate.bin" "$ROOT/out/fsr/fi_interpolate_atlas.bin" "$ROOT/out/fsr/lsfg_pipe_ft.h" "$ROOT/out/lpz_framegen_fsrtest.elf"
rm -rf "$ROOT/out/fsr/r50" "$ROOT/out/fsr/r55"; rm -f "$ROOT/out/fsr/lsfg_pipe_ft_res.h" "$ROOT/out/fsr/fsr_lean.h"
if [ -n "$SHARP_DEF" ]; then
  UI_BINS="$UI_BINS sharpen sharp_apply sharp_apply_hdr_ref of_compute_optical_flow_advanced_v5_adaptive of_compute_optical_flow_advanced_v5_adaptive_ldsr"
  UI_GROUPS="$UI_GROUPS ofa ofal"
fi
for k in $HUD_BINS $UI_BINS; do rm -f "$ROOT/out/fsr/$k.bin" "$ROOT/out/fsr/$k.json"; done
# exits 1: four passes are known not to be accepted (scene change histogram, the mip-chain pyramids: fihm's is for the PC)
"$ROOT/tools/fsr/docker-build.sh" of fi fia fih fihm fihp fihmp fie fiae fihme fihe fidm fiadm fisil fiasil fistill fiastill fisilstill fiasilstill fihf fihmf hc fihfs fihmfs fis fisilstillh fiasilstillh fiho fihmfh fihfh fisilstill2 fiasilstill2 fisilstill2h fiasilstill2h fishade fihfshade fief filight fihflight fisilstilllz fiasilstilllz filightz fihflightz filightzs fihflightzs fihmflightzs fihflightzsc fihmflightzsc filightzsmv fihmflightzsmv fihflightzsmv fihflightzsmvc fihmflightzsmvc hcmv fiefs fisilstilllzpzh fiasilstilllzpzh fisilstilllzpzv fiasilstilllzpzv fisilstilllzpzk fiasilstilllzpzk fiefsov fiov ofm oftl ofml find fisilstilllzpzknd fiasilstilllzpzknd fiefsl1 fiefsl2 fiefsl3 fiefsl1ov fiefsl2ov fiefsl3ov fihflightzscst fihmflightzscst filightzsst fiasilstilllzpzkndst fisilstilllzpzkst fisilstilllzst fihflightzscst2 fihmflightzscst2 filightzsst2 $UI_GROUPS || true
# (ffx-shadow.patch, ffx-hold.patch and ffx-still2.patch go on top of every other patch, in that order: their groups come last)
# (ffx-stillland.patch's groups come after them: it goes on top of every other patch, which apply as they did before it)
# (ffx-straddle.patch's groups are the list's last: it goes on top of all of those, stillland's included; FSR_UIMOTION=1's
# group, ffx-uimotion.patch on top of straddle's, after them)
test -s "$ROOT/out/fsr/of_prepare_luma.bin"           # absent when the build stopped earlier (e.g. the RADV check failed)
test -s "$ROOT/out/fsr/fi_interpolate.bin"
test -s "$ROOT/out/fsr/fi_interpolate_atlas.bin"
for k in $HUD_BINS; do test -s "$ROOT/out/fsr/$k.bin"; done
if [ -n "$UI_GROUPS" ]; then for k in $UI_BINS; do test -s "$ROOT/out/fsr/$k.bin"; done; fi
mklsfg_run() {   # <LSFG_OUT> [more docker arguments]: the sequence's generator, its files into LSFG_OUT
  out=$1; shift
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT/lpz/source/lsfg" \
    -e FSR_SHARP="${FSR_SHARP:-}" -e FSR_LEAN="${FSR_LEAN:-}" -e FSR_BARRIER="${FSR_BARRIER:-}" \
    -e FSR_FUSED_LUMA="${FSR_FUSED_LUMA:-}" \
    -e LSFG_FSRT="$ROOT/tools/fsr/sequence.py" -e FSR_SEQ="${FSR_SEQ:-of}" -e FSR_PAD_MIB="${FSR_PAD_MIB:-0}" -e FSR_CAP="${FSR_CAP:-}" -e FSR_WIN="${FSR_WIN:-}" -e FSR_WINY="${FSR_WINY:-}" -e FSR_WINX="${FSR_WINX:-}" -e FSR_GAME="${FSR_GAME:-}" -e FSR_HOOK="${FSR_HOOK:-}" -e FSR_MV="${FSR_MV:-}" -e FSR_HUD="${FSR_HUD:-}" -e FSR_EDGE="${FSR_EDGE:-}" -e FSR_INSET="${FSR_INSET:-}" -e FSR_DM="${FSR_DM:-}" -e FSR_SIL="${FSR_SIL:-}" -e FSR_STILL="${FSR_STILL:-}" -e FSR_SHADOW="${FSR_SHADOW:-}" -e FSR_PREVZ="${FSR_PREVZ:-}" -e FSR_HOLD="${FSR_HOLD:-}" -e FSR_SHADE="${FSR_SHADE:-}" -e FSR_EDGEFIELD="${FSR_EDGEFIELD:-}" -e FSR_LIGHT="${FSR_LIGHT:-}" -e FSR_LIGHTZ="${FSR_LIGHTZ:-}" -e FSR_SLIDE="${FSR_SLIDE:-}" -e FSR_STILLFIELD="${FSR_STILLFIELD:-}" -e FSR_STILLLAND="${FSR_STILLLAND:-}" -e FSR_STRADDLE="${FSR_STRADDLE:-}" -e FSR_PXLIGHT="${FSR_PXLIGHT:-}" -e FSR_PXBAND="${FSR_PXBAND:-}" -e FSR_PXSPLIT="${FSR_PXSPLIT:-}" -e FSR_HUDCOARSE="${FSR_HUDCOARSE:-}" -e FSR_PERF2="${FSR_PERF2:-}" -e FSR_PERF3="${FSR_PERF3:-}" -e FSR_PERF4="${FSR_PERF4:-}" -e FSR_PLACEGATE="${FSR_PLACEGATE:-}" -e FSR_LIGHTMV="${FSR_LIGHTMV:-}" -e FSR_PLACE="${FSR_PLACE:-}" -e FSR_OF="${FSR_OF:-}" -e FSR_PROF="${FSR_PROF:-}" -e FSR_BORDER="${FSR_BORDER:-}" -e FSR_HUDPREV="${FSR_HUDPREV:-}" -e FSR_HUDFALL="${FSR_HUDFALL:-}" -e FSR_CLEAR="${FSR_CLEAR:-}" -e FSR_AUTO="${FSR_AUTO:-}" -e FSR_GATE="${FSR_GATE:-}" -e FSR_CUT="${FSR_CUT:-}" -e FSR_MVCHECK="${FSR_MVCHECK:-}" -e FSR_UIMOTION="${FSR_UIMOTION:-}" -e FSR_OVCLEAN="${FSR_OVCLEAN:-}" ${RES_DEF:+-e FSR_RES_PCT=$FSR_RES_PCT} "$@" -e LSFG_NAME=FT -e LSFG_OUT="$out" -e LSFG_FSR_DIR="$ROOT/out/fsr" "$IMAGE" python3 -I -B mklsfg.py
}
mklsfg_run "$ROOT/out/fsr"
if [ -n "$RES_TOGGLE" ]; then   # FSR_RES_PCT=toggle: the 50% and 55% sequences, from the same kernels
  for pct in 50 55; do
    mkdir -p "$ROOT/out/fsr/r$pct"
    mklsfg_run "$ROOT/out/fsr/r$pct" -e FSR_RES_PCT="$pct"
  done
fi
# FSR_BARRIER=lean: the barrier after each pass, planned from the final pass list (tools/fsr/barrier.py -> fsr_barrier.h,
# and into the manifest)
rm -f "$ROOT/out/fsr/fsr_barrier.h"
SEQ_DIRS="out/fsr${RES_TOGGLE:+ out/fsr/r50 out/fsr/r55}"   # FSR_RES_PCT=toggle: all three sequences, each planned and linted as its own build
if [ -n "$BAR_DEF" ]; then
  # the plan rests on what each kernel does with its bindings: access.py's walker checked on kernels of known use first
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" python3 -I -B tools/fsr/access.py --selftest > "$ROOT/out/fsr/access_selftest.txt" ||
    { cat "$ROOT/out/fsr/access_selftest.txt"; exit 1; }
  tail -1 "$ROOT/out/fsr/access_selftest.txt"
  for d in $SEQ_DIRS; do
    docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" python3 -I -B tools/fsr/barrier.py $d --manifest --kernels out/fsr $(test "$FSR_BARRIER" = plan && echo --plan)
  done
fi
# the list lint (tools/fsr/listlint.py): the injector's lists and tables of this sequence, built by its own code, checked
# packet by packet, and every hazard between two passes against the barriers between them; a finding stops the build
for d in $SEQ_DIRS; do
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" \
  python3 -I -B tools/fsr/listlint.py $d --quiet --cflags "$HOOK_DEF $CUT_DEF $HUD_DEF $PROF_DEF $BAR_DEF $LEAN_DEF" ${RES_TOGGLE:+--dump "$ROOT/$d/listlint_own.json"}
if [ "${FSR_BARRIER:-}" = lean ]; then   # and the hazard check must catch every barrier fault injected into these lists
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" \
    python3 -I -B tools/fsr/listlint.py $d --selftest --cflags "$HOOK_DEF $CUT_DEF $HUD_DEF $PROF_DEF $BAR_DEF $LEAN_DEF" > "$ROOT/$d/listlint_selftest.txt" ||
    { cat "$ROOT/$d/listlint_selftest.txt"; exit 1; }
  grep -c "caught:" "$ROOT/$d/listlint_selftest.txt" | sed "s|\$| faults injected into the lists, each caught ($d/listlint_selftest.txt)|"
fi
done
if [ -n "$RES_TOGGLE" ]; then
  # FSR_RES_PCT=toggle: one injector with all three sequences. tools/fsr/restoggle.py checks that the sequences differ in their sizes
  # only (and that resseq.h decodes boot3's TAA2U fix) and writes out/fsr/lsfg_pipe_ft_res.h. Then the lists and tables the
  # injector's code builds after selecting each sequence as at run time (lp_ft_select) must pass the lint and be word for
  # word those the sequence's own build gives (the dumps of the loop above)
  python3 -I -B "$ROOT/tools/fsr/restoggle.py" "$ROOT/out/fsr" "$ROOT/out/fsr/r50" "$ROOT/out/fsr/r55" "$ROOT/lpz/source/boot3/main.c"
  for r in 60 50 55; do
    d=out/fsr; test $r = 60 || d=out/fsr/r$r
    docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" \
      python3 -I -B tools/fsr/listlint.py out/fsr --res $r --quiet --cflags "$HOOK_DEF $CUT_DEF $HUD_DEF $PROF_DEF $BAR_DEF $LEAN_DEF $RES_TOGGLE" --dump "$ROOT/$d/listlint_res.json"
    cmp "$ROOT/$d/listlint_res.json" "$ROOT/$d/listlint_own.json" || { echo "FSR_RES_PCT=toggle: the $r% lists differ from the $r% build's own" >&2; exit 1; }
    echo "FSR_RES_PCT=toggle: the injector's $r% lists and tables equal the $r% sequence's own build's, word for word"
  done
fi
# what boot3 cuts from the game's pool: the sequence, the third display buffer (32 MiB), in steps of 32 MiB, LPZ's 128 at least.
# FSR_RES_PCT=50/55: 256 MiB all the same, as the 60% builds cut (the smaller sequence alone would give 224 MiB, which never
# ran on the console, and a comparison of the two renders should differ in the render size only). FSR_RES_PCT=toggle: the
# same 256 MiB, which each sequence must fit
FSR_SYNTH_CUT=${SYNTH_DEF:+1} python3 -I -c "
import os, re, sys
def need(path):
    t = open(path).read()
    total = int(re.search(r'FT_CODE,\n[^\n]*\n\s*((?:0x[0-9a-f]+, ){6})(0x[0-9a-f]+),', t).group(2), 16)
    return total, max(0x8000000, -(-(total + 0x2000000) // 0x2000000) * 0x2000000)
total, cut = need(sys.argv[1])
if sys.argv[3:]:
    for p in [sys.argv[1]] + sys.argv[4:]:
        assert need(p)[1] <= 0x10000000, 'the sequence %s needs more than the 256 MiB cut FSR_RES_PCT=50/55 and toggle pin' % p
    cut = 0x10000000
if os.environ.get('FSR_SYNTH_CUT') == '1':     # FSR_SOLIZ_SYNTH=1: the sky's three images and code, 31 MiB, behind SOLIZ's arena
    cut += 0x2000000
open(sys.argv[2], 'w').write('/* written by tools/fsr/build-test.sh */\n#define FSR_POOL_CUT %#xULL\n' % cut)
print('sequence %d MiB, pool cut %d MiB' % (total >> 20, cut >> 20))
" "$ROOT/out/fsr/lsfg_pipe_ft.h" "$ROOT/out/fsr/fsr_pool.h" ${RES_DEF:+pin256} ${RES_TOGGLE:+pin256 "$ROOT/out/fsr/r50/lsfg_pipe_ft.h" "$ROOT/out/fsr/r55/lsfg_pipe_ft.h"}
# the hook on the game's upscaler call (uphook.c): flat code for a fixed address, as a byte array for the injector
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT/tools/fsr" \
  -e HOOK_DEF="$HOOK_DEF $CUT_DEF${SYNTH_DEF:+ $SYNTH_DEF}" -e HOOK_LD="$HOOK_LD" "${LPZ_IMAGE:-ps5fg-sdk:latest}" sh -e -c '
  clang-18 -target x86_64-unknown-none -ffreestanding -fno-pic -fno-pie -mno-red-zone -fno-stack-protector -fno-builtin \
    -mgeneral-regs-only -fno-jump-tables -fomit-frame-pointer -Oz -Wall -Werror $HOOK_DEF -c uphook.c -o ../../out/fsr/uphook.o
  ld.lld-18 -T uphook.ld $HOOK_LD -o ../../out/fsr/uphook.elf ../../out/fsr/uphook.o
  llvm-objcopy-18 -O binary ../../out/fsr/uphook.elf ../../out/fsr/uphook.bin'
python3 -I -c "
import sys
b = open(sys.argv[1], 'rb').read()
assert 0 < len(b) <= int(sys.argv[3], 16), 'uphook.bin: %d bytes, more than its area' % len(b)
open(sys.argv[2], 'w').write('/* written by tools/fsr/build-test.sh from tools/fsr/uphook.c */\nstatic const unsigned char UPHOOK[%d] = {%s};\n' % (len(b), ','.join(map(str, b))))
print('upscaler hook %d bytes' % len(b))
" "$ROOT/out/fsr/uphook.bin" "$ROOT/out/fsr/uphook_bin.h" "$HOOK_MAX"
rm -f "$ROOT/out/fsr/soliz_fg_layout.h" "$ROOT/out/fsr/soliz_graph.h" "$ROOT/out/fsr/soliz_synth.h"
if [ -n "$SOLIZ_DEF" ]; then
  if [ -n "$RES_TOGGLE" ]; then
    python3 -B "$ROOT/tools/fsr/soliz_arena.py" "$ROOT/out/fsr"
    SOLIZ_DEF="$SOLIZ_DEF -DFSR_SOLIZ_SHARED${SYNTH_DEF:+ $SYNTH_DEF}"
  fi
  docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" \
    python3 -B tools/fsr/build-soliz.py out/soliz/ps5-fg-f7c.elf out/fsr/soliz_graph.h ${SYNTH_DEF:+--synth out/fsr/soliz_synth.h}
  "${CC:-cc}" -std=c11 -O2 -Wall -Wextra -Werror -I"$ROOT/out/fsr" -I"$ROOT/lpz/source/mihawk" \
    "$ROOT/tools/fsr/test-soliz-graph.c" -o "$ROOT/out/fsr/test-soliz-graph"
  "$ROOT/out/fsr/test-soliz-graph"
  if [ -n "$RES_TOGGLE" ]; then
    "${CC:-cc}" -std=c11 -O2 -Wall -Wextra -Werror -DSL_SHARED_TEST -DFSR_SOLIZ_SHARED -isystem "$ROOT/out/fsr" \
      -I"$ROOT/lpz/source/mihawk" -I"$ROOT/lpz/source/lsfg" "$ROOT/tools/fsr/soliz-replay.c" -o "$ROOT/out/fsr/test-soliz-shared"
    "$ROOT/out/fsr/test-soliz-shared" >/dev/null
    if [ -n "$SYNTH_DEF" ]; then   # the synth list: the normal 14-pass list with the sky's dispatch first, its table and span
      "${CC:-cc}" -std=c11 -O2 -Wall -Wextra -Werror -DFSR_SOLIZ_SHARED $SYNTH_DEF -isystem "$ROOT/out/fsr" \
        -I"$ROOT/lpz/source/mihawk" -I"$ROOT/lpz/source/lsfg" "$ROOT/tools/fsr/test-soliz-synth.c" -o "$ROOT/out/fsr/test-soliz-synth"
      "$ROOT/out/fsr/test-soliz-synth"
    fi
    if [ "${FSR_DM:-}" = 1 ] && [ "${FSR_OF:-}" = lite ]; then
      docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$ROOT:$ROOT:ro" -w "$ROOT" "$IMAGE" \
        python3 -B tools/fsr/test-soliz-chain.py out/fsr out/fsr
    fi
  fi
fi
EXTRA_CFLAGS="-DLPZ_FSR $SOLIZ_DEF $DRS_DEF ${HOOK_DEF:+$HOOK_DEF }${CUT_DEF:+$CUT_DEF }${HUD_DEF:+$HUD_DEF }${PROF_DEF:+$PROF_DEF }${LEAN_DEF:+$LEAN_DEF }${SHARP_DEF:+$SHARP_DEF }${WAIT_DEF:+$WAIT_DEF }${BAR_DEF:+$BAR_DEF }${RES_DEF:+$RES_DEF }${RES_TOGGLE:+$RES_TOGGLE }${DEPTH_DEF:+$DEPTH_DEF }${LPZ13_DEF:+$LPZ13_DEF }${PADFIX_DEF:+$PADFIX_DEF }-I$ROOT/out/fsr -I$ROOT/lpz/source/lsfg -I$ROOT/tools/fsr" "$ROOT/tools/docker-build.sh" > /dev/null
mv "$ROOT/out/lpz_framegen.elf" "$ROOT/out/lpz_framegen_fsrtest.elf"
"$ROOT/tools/docker-build.sh" > /dev/null             # the normal build again, so out/lpz_*.elf are what they always are
if [ -n "$SOLIZ_DEF" ]; then
  python3 -I - "$ROOT/out/fsr/soliz_graph.h" "$ROOT/out/lpz_framegen_fsrtest.elf" <<'PYTHON'
from pathlib import Path
import sys
header, elf = Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_bytes()
symbols = ['sl_constants', 'sl_asset']
if Path(sys.argv[1]).with_name('soliz_synth.h').exists():
    header += Path(sys.argv[1]).with_name('soliz_synth.h').read_text()
    symbols.append('sl_synth_code')
for symbol in symbols:
    values = header.split(symbol + '[] = {', 1)[1].split('};', 1)[0]
    data = bytes(map(int, values.strip().rstrip(',').split(',')))
    if not data or data not in elf:
        raise SystemExit(f'LPZ missing SOLIZ data: {symbol}')
    print(f'LPZ verified {symbol}: {len(data)} bytes')
PYTHON
fi
grep -q fsrteste "$ROOT/out/lpz_framegen_fsrtest.elf"
if grep -q fsrteste "$ROOT/out/lpz_framegen.elf"; then echo "out/lpz_framegen.elf is not the normal build" >&2; exit 1; fi
ls -l "$ROOT/out/lpz_framegen_fsrtest.elf" "$ROOT/out/lpz_framegen.elf"

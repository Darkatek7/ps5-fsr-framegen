# SPDX-License-Identifier: GPL-3.0-or-later
# The FSR test sequences. This file is not a module: lpz/source/lsfg/mklsfg.py runs it in its own namespace when
# LSFG_FSRT names it, in place of a sequence of LPZ's (IMG, K, PB, T, S, cd, passes, images, EXTRA, W, H are mklsfg's).
#
#   FSR_SEQ=of    (default) FSR 3's optical flow, as ffx_opticalflow.cpp dispatches it, without scene change detection:
#                 prepare luma, luminance pyramid, then from level 6 down to 0: search, filter, scale to the next level.
#   FSR_SEQ=fi    the optical flow, then three passes of FSR 3's frame interpolation that need nothing from the game:
#                 setup, optical flow vector field, interpolation. The result is the generated frame (see FI below).
#   FSR_SEQ=raw   "fi", and in the capture frame the game's motion vectors and depth as they are and both frames whole:
#                 what tools/fsr/check-mv.py reads the game's conventions from. Its captures lie behind 256 MiB that
#                 nothing uses, so it also shows that a sequence of that size is mapped, written and read back.
#   FSR_SEQ=mv    no FSR pass at all: the game's motion vectors read four ways, its depth and a window of both frames,
#                 small enough for LPZ's own 128 MiB cut. For finding out how the vectors have to be read (check-mv.py).
#   FSR_SEQ=in    no FSR pass either: the game's motion vectors and depth and both frames, whole, of one frame: the inputs of
#                 FSR's frame interpolation, for running its passes on the PC. 96 MiB: just inside LPZ's 128 MiB cut.
#   FSR_SEQ=tri   no FSR pass either: three consecutive frames k - 1, k, k + 1 whole, the game's vectors and depth of k and
#                 k + 1 and the proof that they are consecutive (two strips of rows, three list numbers kept on the GPU by
#                 tools/fsr/tri_stamp.comp): every list writes a one-slot ring that the capture list reads. A skip-frame
#                 scene with frame k as the truth for the lab (convert_tri). The vectors are the scan's: SDR only. 204 MiB.
#   FSR_SEQ=luma  only "prepare luma", twice with different constants, next to a copy of its input (check-luma.py).
#   FSR_SEQ=fg    the optical flow, then FSR 3's frame interpolation complete, in the host's order, with the game's motion
#                 vectors and depth: FSR's picture in the third display buffer (see FG below; tools/fsr/check-fg.py).
#                 FSR_HOOK=copy adds the copy of the game's vectors right after its upscaler call (stream-measure.md,
#                 step 3); FSR_MV=copy with it makes FSR's passes read that copy instead of the texture at the flip (step 4).
#                 FSR_HUD=layer runs the interpolation and the colour pyramid as their HUD variants (tools/fsr/ffx-hud.patch)
#                 on the game's HUD layer (-22), and its capture is a window at the display's top right (step 5).
#                 FSR_CAP=screen (with FSR_HUD=layer): the whole screen at every second pixel instead of that window: the
#                 previous, current and generated frame and the HUD layer, 1920x1080 each, and the game's vectors as FSR
#                 read them (no depth: no room); tools/fsr/check-screen.py judges it.
#                 FSR_HUDPREV=1 (with FSR_HUD=layer) keeps each frame's HUD coverage for the next (tools/fsr/hud_keep.comp, an
#                 R8 image of half the display's size, after the list's FSR passes and capture section) and runs
#                 fi_interpolate as its variant that also leaves out the previous frame's taps on that frame's own HUD
#                 (tools/fsr/ffx-hudprev.patch): a HUD element that moved, faded out or vanished is not reprojected as
#                 scene (stream-measure.md, "The HUD of the previous frame"). One kernel swapped, one image, one pass.
#                 FSR_HUDFALL=1 (with FSR_HUDPREV=1) runs fi_interpolate_atlas_hudfall (tools/fsr/ffx-hudfall.patch): where
#                 one frame's sample lies on the HUD and the other's off screen, the current frame's pixel, not inpainted
#                 (stream-measure.md, "The strip beside the minimap"). One kernel, nothing else changes.
#                 FSR_EDGE=1 runs fi_interpolate as its edge variant (tools/fsr/ffx-edge.patch): the frames' outermost two
#                 rows and columns, darker in this game's frames, are left out of its samples (stream-measure.md, step 6).
#                 FSR_INSET=2 insets FSR's letterbox rects (colorRect, interpolationRect) by two texels on every side, with
#                 every kernel as it is: the same darker rows and columns lie outside the picture for FSR, so the line the
#                 previous frame's border draws inside the edge goes, without the edge kernel (stream-measure.md, "The edge
#                 line by constants"). Constants only.
#                 FSR_DM=1 runs fi_disocclusion_mask as its half-vector variant (tools/fsr/ffx-dm.patch): its off-screen
#                 test looks where fi_interpolate samples, uv +- v, not uv +- 2 v (stream-measure.md, "The disocclusion
#                 mask's off-screen test"). One kernel, nothing else changes. Not with FSR_EDGE=1.
#                 FSR_SIL=1 (with FSR_DM=1) runs it as fi_disocclusion_mask_atlas_dm_sil (tools/fsr/ffx-sil.patch): where
#                 no current-frame pixel reached a texel (the band beside a near object that the background moves under)
#                 its depth estimate is the field entry's, decoded from the entry's priority, instead of "infinitely far"
#                 (stream-measure.md, "The contour line beside a near object"). One kernel, nothing else changes.
#                 FSR_STILL=1 (with FSR_DM=1, with or without FSR_SIL=1) runs it as fi_disocclusion_mask_atlas_dm[_sil]_still
#                 (tools/fsr/ffx-still.patch): the previous frame is rejected where its sample lands on something that
#                 stands still on screen while the texel's surface moves (the car a chase camera follows), told by the
#                 current frame's dilated vector at the sample, which the kernel binds as well (stream-measure.md, "The
#                 car's rear on the road"). One kernel and one more binding of an existing image.
#                 FSR_STILL=2 runs it as fi_disocclusion_mask_atlas_dm_sil_still2 (tools/fsr/ffx-still2.patch, needs FSR_SIL=1):
#                 the vector at the sample counts as standing still by its projection on the texel's motion, not by its
#                 length, so an occluder that slides sideways is still told (stream-measure.md, "FSR_STILL=2").
#                 FSR_HOLD=1 (with FSR_DM=1, FSR_SIL=1, FSR_STILL=1 or 2 and FSR_HUDFALL=1; not with FSR_SHADOW=1): the
#                 per-pixel hold (tools/fsr/ffx-hold.patch): fi_disocclusion_mask runs as *_hold and also writes the gate's
#                 depth part, one bit per render texel, into a linear R32UI image read raw as a storage buffer, and
#                 fi_interpolate runs as fi_interpolate_atlas_hudfall_hold, which holds pixels whose content stands still on
#                 screen under moving vectors (a car's shadow) at the matching game sample or the frames' own pixel
#                 (stream-measure.md, "A per-pixel hold"). Two kernels; the bits lie in an unused flow image (0.4 MiB
#                 of their own with FSR_OF=off).
#                 FSR_SHADE=1 (with FSR_HUDFALL=1; not with FSR_HOLD=1 or FSR_SHADOW=1) runs fi_interpolate as
#                 fi_interpolate_atlas_hudfall_shade (tools/fsr/ffx-shade.patch): where the mask rejects exactly one frame,
#                 the frames agree at the pixel and the used sample moved, its colour is scaled by the frames' local ratio
#                 here and there (the shade below a vehicle; stream-measure.md, "Below the vehicle on the console's
#                 captures (run 75)"). One kernel, no image.
#                 FSR_EDGEFIELD=1 runs fi_game_motion_vector_field as fi_game_motion_vector_field_edgefield
#                 (tools/fsr/ffx-edgefield.patch): a pixel on the edge the picture leaves through continues its primary
#                 entries along its motion, so the half vector stays continuous where no current pixel lands
#                 (stream-measure.md, "The edge the picture leaves through"). One kernel, no image.
#                 FSR_LIGHT=1 (with FSR_HUDFALL=1; not with FSR_HOLD=1, FSR_SHADOW=1 or FSR_SHADE=1) runs tools/fsr/light.comp
#                 (both frames' mean luma a 16 x 16 block, from the display buffers, every list) and fi_interpolate as
#                 fi_interpolate_atlas_hudfall_light (tools/fsr/ffx-light.patch): where the light stands still on screen
#                 while the game's vectors move (a vehicle's shadow), a sample takes the place's light (stream-measure.md,
#                 "The light of the place"). The buffer lies in an unused flow image (138 KiB of its own with FSR_OF=off).
#                 FSR_LIGHTZ=1 (with FSR_LIGHT=1, FSR_DM=1, FSR_SIL=1 and FSR_STILL=1) runs fi_disocclusion_mask as
#                 fi_disocclusion_mask_atlas_dm_sil_still_lightz, which also writes one bit per render texel (the current
#                 frame's depth here is the surface the field entry describes) behind light.comp's words in the same
#                 buffer, and fi_interpolate as fi_interpolate_atlas_hudfall_lightz (tools/fsr/ffx-lightz.patch): the light
#                 rule acts only where the bit is set and the light here does not move with the vectors (stream-measure.md,
#                 "The light rule gated by depth"). The buffer grows to 500 KiB at 4K; no image, no binding more.
#                 FSR_SLIDE=1 (with FSR_LIGHTZ=1) runs fi_interpolate as fi_interpolate_atlas_hudfall_lightz_slide
#                 (tools/fsr/ffx-slide.patch): the light rule's stillness also matches the current frame's light moved by
#                 5 display pixels along either axis, so a vehicle's shadow that slides a little on screen with it still
#                 counts as still (stream-measure.md, "A slide of the still light"). Nothing else changes.
#                 FSR_LIGHTMV=1 (with FSR_SLIDE=1) runs fi_interpolate as fi_interpolate_atlas_hudfall_lightz_slide_mv[_hc]
#                 (tools/fsr/ffx-lightmv.patch) and, with FSR_PXLIGHT=1, pxl_apply* as pxl_apply*_mv (pxl_apply.comp's
#                 PXL_MV): the slide and pxl_apply's step rule ramp in with the pixel's own motion (none below 16 display
#                 pixels of the whole vector, full from 32), so the followed vehicle's own content, its licence plate, is no
#                 longer taken for still light (stream-measure.md, "The licence plate"). Nothing else changes.
#                 FSR_STILLFIELD=1 (with FSR_EDGEFIELD=1) runs fi_game_motion_vector_field as
#                 fi_game_motion_vector_field_edgefield_stillfield (tools/fsr/ffx-stillfield.patch): a primary entry is not
#                 written where the current frame shows a thing standing still on screen and not clearly farther, when
#                 the pixel's surface came out from behind it (the road from under a car no longer drawn over the car's
#                 rim; stream-measure.md, "The car's rim (FSR_STILLFIELD=1)"). Same bindings; nothing else changes.
#                 FSR_STILLLAND=1, 2 or 3 (with FSR_STILLFIELD=1) runs it as
#                 fi_game_motion_vector_field_edgefield_stillfield_land<k>[_ov] (tools/fsr/ffx-stillland.patch, its two
#                 bits): the still thing also kept where its own half vector lands (1), and the surface also taken as come
#                 out from behind it by a relative colour test (2), so the followed vehicle's licence plate keeps its lower
#                 edge in a turn (stream-measure.md, "The plate's lower edge in a turn (FSR_STILLLAND)"). Same bindings;
#                 nothing else changes.
#                 FSR_STRADDLE=1 (with int24's FSR_LIGHTZ=1 FSR_SLIDE=1 FSR_HUDCOARSE=1 FSR_PREVZ=6 FSR_PERF2=1) runs the mask as
#                 fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk_nd_straddle and fi_interpolate as
#                 fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle (tools/fsr/ffx-straddle.patch): the light rule also
#                 where both samples are painted and of the same light but lie beyond a still shadow narrower than the
#                 vector (the notch in a cab shadow's lobe), where a second bit plane the mask writes allows it (the depth
#                 here on one plane along the entry's vector). The plane lies behind hud_coarse's words in the light buffer
#                 (fichain.straddle_base to straddle_end, at 4K words 136256 to 182912 of F2[0]'s 196608); the capture's
#                 entry of that buffer then holds 715 rows. Same bindings, no clear (stream-measure.md, "The notch in the
#                 shadow's lobe").
#                 FSR_STRADDLE=2 runs fi_interpolate as fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2, the term's
#                 moved test on the larger side (out/keep/run99/notch3/REPORT.md, mxa: the side mirror's loop beside the cab's
#                 shadow); the mask, the plane and everything else as FSR_STRADDLE=1.
#                 FSR_PXLIGHT=1 (with FSR_SEQ=fg) runs tools/fsr/pxl_mean.comp (both frames' local light, one RG16F texel a
#                 4 x 4 display block, 2 MiB) and tools/fsr/pxl_apply.comp (pxl_apply_hud with FSR_HUD=layer) after
#                 fi_inpainting, before the gate: where FSR's two samples lie on either side of a light edge (a shadow that
#                 stands still on screen or moves with a vehicle while the ground moves with the game's vectors), the pixel
#                 takes the blend of the two weighted by the side it is on, told per pixel by the frames' light ratio along
#                 the whole vector (stream-measure.md, "The light of the place, per pixel (FSR_PXLIGHT=1)").
#                 FSR_OVCLEAN=1 (with FSR_HUDPREV=1 FSR_EDGEFIELD=1 FSR_STILLFIELD=1; not with FSR_HOLD=1, FSR_SHADOW=1 or
#                 FSR_SHADE=1): the previous frame, which is on screen while the list runs, is not written under LPZ's
#                 boxes: no restore of the pixels under the counter and menu at the list's start and no second drawing
#                 of them at its end (mklsfg.py's PREV_OVERLAY), so the box no longer vanishes or tears for the list's 6
#                 to 7 ms. tools/fsr/ov_mark.comp (two passes, one per box,
#                 before FSR's passes) marks in the kept HUD coverage where the frame differs from the clean pixels saved
#                 under the boxes; fi_interpolate_*_hudprev leaves the previous frame's taps there out, pxl_apply runs as
#                 pxl_apply[_band]_hud_ov, which leaves pixels alone whose previous-frame sample lies there, and light and
#                 pxl_mean as light_ov and pxl_mean[_rgb]_ov, which read the previous frame inside the boxes' rectangles
#                 from those saves, and fi_game_motion_vector_field and fi_optical_flow_vector_field as
#                 fi_game_motion_vector_field_edgefield_stillfield_ov and fi_optical_flow_vector_field_ov
#                 (tools/fsr/ffx-ovclean.patch), which filter the previous frame from the saves where a tap lies on a mark,
#                 so their decisions are the restore's (stream-measure.md, "The counter box without a restore"). Two passes
#                 more, five kernels swapped, no image.
#                 FSR_PLACE=1 (with FSR_SEQ=fg; with FSR_HUD=layer also FSR_HUDPREV=1) runs tools/fsr/pxl_place.comp after
#                 pxl_apply, before the gate: pxl_place_mean[_hud] (the surface layer's light of the previous, current and
#                 generated frame per 4 x 4 and 16 x 16 display block, a vehicle's or character's own pixels and the kept
#                 HUD coverage left out; two RGBA16F images, 4.9 MiB tiled, which lie in pxl_mean's memory with FSR_PXBAND=1 unless
#                 a capture stage reads pxl_mean) and pxl_place[_hud]: within two vectors of content that stands still on
#                 screen (FSR_STILL's test) and is not nearer than the pixel's own surface, where FSR's samples cannot be
#                 trusted for the light and the light here stands still rather than moving with the road, FSR's picture
#                 takes the light of the place, the mean of both real frames' light here, by the ratio of two block means
#                 (stream-measure.md, "The light of the place below the vehicle (FSR_PLACE=1)"). Two passes, two kernels.
#                 Capture stages placemean and place: the capture section runs both again on the picture of its second
#                 fi_interpolate and pxl_apply (tools/fsr/fgcap.py; check-fg.py judges them). FSR_PERF3=1 runs both as their
#                 *_fast kernels, every value the same (tools/fsr/check-same.py placefast). FSR_PLACEGATE=1 (with FSR_PERF3=1)
#                 runs pxl_place_need[_hud] before them (after a vg_clear of its bitmap, in F1[0]'s memory with FSR_OF=lite): a bit a 16 x 16
#                 block whose block light the apply can read in this list, from the apply's own tests up to (6), loosened;
#                 pxl_place_mean[_hud]_gate computes only those blocks and pxl_place[_hud]_gate runs only in them, the
#                 picture the same (tools/fsr/check-same.py placegate; stream-measure.md, "Only the blocks the apply reads
#                 (FSR_PLACEGATE=1)"). Capture stage placeneed (its bitmap); placemean then compares the marked blocks.
#                 FSR_SHADOW=1 (with FSR_HUDFALL=1 and the optical flow) runs tools/fsr/shadow_luma.comp (the previous
#                 frame's luma levels 3 and 4, from the previous display buffer, every list) and tools/fsr/shadow_decide.comp
#                 before the interpolation, once per history variant (the current luma is the variant's own pyramid):
#                 per 16 x 16 display block, does the picture stand still on screen where the game's vectors move (a car's
#                 shadow in a chase camera), one word a block into a linear R32UI image that fi_interpolate reads raw as a
#                 storage buffer; fi_interpolate runs as fi_interpolate_atlas_hudfall_shadow (tools/fsr/ffx-shadow.patch),
#                 which there takes the game-path sample that matches the still content, or the blend of the two frames at
#                 the pixel (stream-measure.md, "The car's shadow", "Fewer false fires"). Four passes (shadow_luma and one
#                 shadow_decide per variant), two kernels, 0.2 MiB (the luma levels lie in an unused flow image).
#                 FSR_BORDER=repair runs tools/fsr/border_repair.comp on the current and the previous game frame at the
#                 start of every list: their darker outermost two rows and columns are overwritten with the third, in the
#                 display buffers themselves, so every FSR pass (stock, unpatched) sees frames without the border and the
#                 real frames on screen lose it too (stream-measure.md, "The frame's border repaired"). Two passes, every
#                 other pass and constant as without it. Not with FSR_EDGE=1 or FSR_INSET=2 (alternatives to it).
#                 FSR_OF=lite stops the optical flow's descent after level 1: level 0's search and filter (2 of the flow's
#                 3.3 to 3.5 ms) do not run, and level 1's scale pass writes FSR's shared optical flow vector, the 480x270
#                 field in display pixels that the interpolation reads. FSR_OF=off runs no optical flow pass and no
#                 fi_optical_flow_vector_field: its field stays as the list's clear leaves it, which is what that pass
#                 leaves on a zero flow. Pass list only, every kernel as it is (stream-measure.md, "The optical flow's
#                 cost"). FSR_OF=lite also works with FSR_SEQ=of (its capture for check-of.py). FSR_OF=full is the default.
#                 With FSR_MV=copy the list clears the copy image after its last reader, so a flip without a fresh copy
#                 gives FSR zero vectors, never an old field (step 6); FSR_CLEAR=0 leaves that clear and the records
#                 the injector counts fresh copies by out (c5's list); FSR_AUTO=0 makes the injector arm the copy by
#                 trigger files only, as c5 (no fsr_copy_tick).
#                 FSR_CAP names the stages a capture holds (tools/fsr/fgcap.py's STAGES, or "all"), FSR_WIN the window
#                 of the large images ("640x400", centred in the render size, or "full"), FSR_WINY the render row of its
#                 top edge instead of centred (still centred across), FSR_WINX the render column of its left edge
#                 instead of centred, FSR_GAME (JSON) values of
#                 tools/fsr/fichain.py's GAME other than its defaults.
#
# "of" and "luma" leave the picture alone: the third display buffer gets a copy of the current frame, as in LPZ's
# "none" mode. Creating /data/lpz/capturar runs the passes marked cap=1 for one frame; the injector then writes every
# linear image and the constants to /data/lpz/fsr/. tools/fsr/check-of.py, check-fi.py and check-luma.py compare
# those on the PC, with the manifest written here.
import json

SEQ = os.environ.get('FSR_SEQ', 'of')
# FSR_RES_PCT: the game's render resolution in percent of the display's, the same number boot3 patches into the game and the
# injector pins (menu_logic.h): 60 (2304 x 1296, the default) or 55/50 (2112 x 1188 / 1920 x 1080; FSR_SEQ=fg only: the sequence's render
# size, and the gate's FSR_MVCHECK threshold). tools/fsr/build-test.sh passes it only when 50.
assert os.environ.get('FSR_RES_PCT', '') in ('', '50', '55', '60'), 'FSR_RES_PCT: 50, 55, 60 or nothing'
RES_PCT = int(os.environ.get('FSR_RES_PCT') or 60)
assert RES_PCT == 60 or SEQ == 'fg', 'FSR_RES_PCT=50/55 needs FSR_SEQ=fg'
HOOK = os.environ.get('FSR_HOOK', '')                      # FSR_HOOK=copy adds the copy's images and passes (FG only)
assert HOOK != 'copy' or SEQ == 'fg', 'FSR_HOOK=copy needs FSR_SEQ=fg'
MV = os.environ.get('FSR_MV', '')                          # FSR_MV=copy: FSR's passes read the copy, not the texture at the flip
assert MV in ('', 'copy'), 'FSR_MV: copy or nothing'
FEED = MV == 'copy'
assert not FEED or HOOK == 'copy', 'FSR_MV=copy needs FSR_SEQ=fg FSR_HOOK=copy'
CLEAR = FEED and os.environ.get('FSR_CLEAR', '') != '0'   # FSR_CLEAR=0: no clear of the copy image (and no fresh records)
assert os.environ.get('FSR_CLEAR', '') in ('', '0', '1'), 'FSR_CLEAR: 0, 1 or nothing'
SELFARM = FEED and os.environ.get('FSR_AUTO', '') != '0'  # FSR_AUTO=0: the injector arms the copy by trigger files only (c5)
assert os.environ.get('FSR_AUTO', '') in ('', '0', '1'), 'FSR_AUTO: 0, 1 or nothing'
HUD = os.environ.get('FSR_HUD', '')                        # FSR_HUD=layer: leave the HUD alone, by the game's HUD layer
assert HUD in ('', 'layer'), 'FSR_HUD: layer or nothing'
assert not HUD or SEQ == 'fg', 'FSR_HUD=layer needs FSR_SEQ=fg'
HUDPREV = os.environ.get('FSR_HUDPREV', '') not in ('', '0')    # FSR_HUDPREV=1: the previous frame's HUD kept (ffx-hudprev.patch)
assert os.environ.get('FSR_HUDPREV', '') in ('', '0', '1'), 'FSR_HUDPREV: 1, 0 or nothing'
assert not HUDPREV or (SEQ == 'fg' and HUD), 'FSR_HUDPREV=1 needs FSR_SEQ=fg FSR_HUD=layer'
HUDFALL = os.environ.get('FSR_HUDFALL', '') not in ('', '0')    # FSR_HUDFALL=1: the current pixel in the HUD's pockets (ffx-hudfall.patch)
assert os.environ.get('FSR_HUDFALL', '') in ('', '0', '1'), 'FSR_HUDFALL: 1, 0 or nothing'
assert not HUDFALL or HUDPREV, 'FSR_HUDFALL=1 needs FSR_HUDPREV=1 (its kernel is built on the hudprev one)'
EDGE = os.environ.get('FSR_EDGE', '') not in ('', '0')    # FSR_EDGE=1: fi_interpolate leaves the frames' edge out (ffx-edge.patch)
assert not EDGE or SEQ == 'fg', 'FSR_EDGE=1 needs FSR_SEQ=fg'
INSET = int(os.environ.get('FSR_INSET') or 0)             # FSR_INSET=2: FSR's colour and interpolation rects inset by 2 texels
assert INSET in (0, 2), 'FSR_INSET: 2, 0 or nothing'
assert not INSET or SEQ == 'fg', 'FSR_INSET=2 needs FSR_SEQ=fg'
DM = os.environ.get('FSR_DM', '') not in ('', '0')        # FSR_DM=1: the disocclusion mask's off-screen test on the half vector
assert os.environ.get('FSR_DM', '') in ('', '0', '1'), 'FSR_DM: 1, 0 or nothing'
assert not DM or SEQ == 'fg', 'FSR_DM=1 needs FSR_SEQ=fg'
assert not (DM and EDGE), 'FSR_DM=1 and FSR_EDGE=1: not built together'
assert not (HUDPREV and EDGE), 'FSR_HUDPREV=1 and FSR_EDGE=1: not built together (no such kernel)'
SIL = os.environ.get('FSR_SIL', '') not in ('', '0')      # FSR_SIL=1: the mask's depth estimate from the field entry where none
assert os.environ.get('FSR_SIL', '') in ('', '0', '1'), 'FSR_SIL: 1, 0 or nothing'
assert not SIL or DM, 'FSR_SIL=1 needs FSR_DM=1 (its kernel is built on the half-vector one)'
STILL = os.environ.get('FSR_STILL', '') not in ('', '0')  # FSR_STILL=1: the previous frame rejected on a still occluder
assert os.environ.get('FSR_STILL', '') in ('', '0', '1', '2'), 'FSR_STILL: 1, 2, 0 or nothing'
assert not STILL or DM, 'FSR_STILL=1 needs FSR_DM=1 (its kernel is built on the half-vector one)'
PREVZ = os.environ.get('FSR_PREVZ', '') not in ('', '0')    # FSR_PREVZ=1: this list's dilated depth and vectors kept for the next (prevz_keep.comp)
assert os.environ.get('FSR_PREVZ', '') in ('', '0', '1', '4', '5', '6'), 'FSR_PREVZ: 1, 4, 5, 6, 0 or nothing'
assert not PREVZ or SEQ == 'fg', 'FSR_PREVZ needs FSR_SEQ=fg'
PREVZH = {'4': 'h', '5': 'v', '6': 'k'}.get(os.environ.get('FSR_PREVZ', ''))   # FSR_PREVZ=4: and the mask's velocity test on it
                                                          # (ffx-prevz.patch, *_lightz_prevzh); 5: only where the texel shows the entry's
                                                          # surface (*_prevzv); 6: and only where the kept field jumps, bound 0.35 (*_prevzk)
STILL2 = os.environ.get('FSR_STILL', '') == '2'           # FSR_STILL=2: the still occluder told by the projection (ffx-still2.patch)
assert not STILL2 or SIL, 'FSR_STILL=2 needs FSR_SIL=1 (its kernel is built on the silhouette one)'
SHADOW = os.environ.get('FSR_SHADOW', '') not in ('', '0')  # FSR_SHADOW=1: still content under moving vectors (shadow_decide.comp)
assert os.environ.get('FSR_SHADOW', '') in ('', '0', '1'), 'FSR_SHADOW: 1, 0 or nothing'
PROF = os.environ.get('FSR_PROF', '') not in ('', '0')    # FSR_PROF=1: a GPU clock after every pass (the injector, -DFSR_PROF)
BORDER = os.environ.get('FSR_BORDER', '')                  # FSR_BORDER=repair: the frames' outer two rows and columns replaced
assert BORDER in ('', 'repair'), 'FSR_BORDER: repair or nothing'
assert not BORDER or SEQ == 'fg', 'FSR_BORDER=repair needs FSR_SEQ=fg'
assert not (BORDER and EDGE), 'FSR_BORDER=repair and FSR_EDGE=1: alternatives, not built together'
assert not (BORDER and INSET), 'FSR_BORDER=repair and FSR_INSET=2: alternatives, not built together'
OF = os.environ.get('FSR_OF') or 'full'                   # FSR_OF=lite: no level-0 search and filter; off: no optical flow at all
FUSED_LUMA = os.environ.get('FSR_FUSED_LUMA') == '1'
assert not FUSED_LUMA or (SEQ == 'fg' and OF in ('lite', 'lite2')), 'Full optical flow needs level zero'
assert OF in ('full', 'lite', 'lite2', 'off'), 'FSR_OF: full, lite, lite2, off or nothing'
assert OF != 'lite2' or SEQ == 'fg', 'FSR_OF=lite2 needs FSR_SEQ=fg'   # lite2: no level-1 search and filter either
assert OF == 'full' or SEQ in ('of', 'fg'), 'FSR_OF=%s needs FSR_SEQ=fg (or, for lite, of)' % OF
assert OF != 'off' or SEQ == 'fg', 'FSR_OF=off needs FSR_SEQ=fg'
assert not SHADOW or (SEQ == 'fg' and HUDFALL and OF != 'off'), \
    'FSR_SHADOW=1 needs FSR_SEQ=fg, FSR_HUDFALL=1 (its kernel is built on that one) and the optical flow (its luma pyramids)'
HOLD = os.environ.get('FSR_HOLD', '') not in ('', '0')    # FSR_HOLD=1: the per-pixel hold (ffx-hold.patch)
assert os.environ.get('FSR_HOLD', '') in ('', '0', '1'), 'FSR_HOLD: 1, 0 or nothing'
assert not HOLD or (SEQ == 'fg' and DM and SIL and STILL and HUDFALL and not SHADOW), \
    'FSR_HOLD=1 needs FSR_SEQ=fg, FSR_DM=1, FSR_SIL=1, FSR_STILL=1 or 2 and FSR_HUDFALL=1 (its kernels are built on those), not FSR_SHADOW=1'
STILLARG = 2 if STILL2 else STILL                        # fichain's and fgcap's still=
SHADE = os.environ.get('FSR_SHADE', '') not in ('', '0')  # FSR_SHADE=1: a one-sided sample takes the still shading (ffx-shade.patch)
assert os.environ.get('FSR_SHADE', '') in ('', '0', '1'), 'FSR_SHADE: 1, 0 or nothing'
assert not SHADE or (SEQ == 'fg' and HUDFALL and not HOLD and not SHADOW), \
    'FSR_SHADE=1 needs FSR_SEQ=fg and FSR_HUDFALL=1 (its console kernel is built on fi_interpolate_atlas_hudfall), not FSR_HOLD=1 or FSR_SHADOW=1'
EDGEFIELD = os.environ.get('FSR_EDGEFIELD', '') not in ('', '0')  # FSR_EDGEFIELD=1: the field continued past the leaving edge
assert os.environ.get('FSR_EDGEFIELD', '') in ('', '0', '1'), 'FSR_EDGEFIELD: 1, 0 or nothing'
assert not EDGEFIELD or SEQ == 'fg', 'FSR_EDGEFIELD=1 needs FSR_SEQ=fg'
LIGHT = os.environ.get('FSR_LIGHT', '') not in ('', '0')  # FSR_LIGHT=1: samples take the light of the place (light.comp, ffx-light.patch)
assert os.environ.get('FSR_LIGHT', '') in ('', '0', '1'), 'FSR_LIGHT: 1, 0 or nothing'
assert not LIGHT or (SEQ == 'fg' and HUDFALL and not HOLD and not SHADOW and not SHADE), \
    'FSR_LIGHT=1 needs FSR_SEQ=fg and FSR_HUDFALL=1 (its console kernel is built on fi_interpolate_atlas_hudfall), not FSR_HOLD=1, FSR_SHADOW=1 or FSR_SHADE=1'
LIGHTZ = os.environ.get('FSR_LIGHTZ', '') not in ('', '0')  # FSR_LIGHTZ=1: FSR_LIGHT's rule gated by depth (ffx-lightz.patch)
assert os.environ.get('FSR_LIGHTZ', '') in ('', '0', '1'), 'FSR_LIGHTZ: 1, 0 or nothing'
assert not LIGHTZ or (LIGHT and DM and SIL and STILL and not STILL2 and (not PREVZ or PREVZH)), \
    'FSR_LIGHTZ=1 needs FSR_LIGHT=1, FSR_DM=1, FSR_SIL=1 and FSR_STILL=1 (its mask kernel is built on fi_disocclusion_mask_atlas_dm_sil_still), not FSR_PREVZ=1 (4 and 5 are its mask)'
assert not PREVZH or LIGHTZ, 'FSR_PREVZ=4, 5 and 6 need FSR_LIGHTZ=1 (their mask kernels are fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevz[hvk])'
SLIDE = os.environ.get('FSR_SLIDE', '') not in ('', '0')  # FSR_SLIDE=1: FSR_LIGHT's stillness with a small slide (ffx-slide.patch)
assert os.environ.get('FSR_SLIDE', '') in ('', '0', '1'), 'FSR_SLIDE: 1, 0 or nothing'
assert not SLIDE or LIGHTZ, 'FSR_SLIDE=1 needs FSR_LIGHTZ=1 (its kernel is built on fi_interpolate_atlas_hudfall_lightz)'
STILLFIELD = os.environ.get('FSR_STILLFIELD', '') not in ('', '0')  # FSR_STILLFIELD=1: a still thing kept in the field (ffx-stillfield.patch)
assert os.environ.get('FSR_STILLFIELD', '') in ('', '0', '1'), 'FSR_STILLFIELD: 1, 0 or nothing'
assert not STILLFIELD or EDGEFIELD, 'FSR_STILLFIELD=1 needs FSR_EDGEFIELD=1 (its kernel is built on fi_game_motion_vector_field_edgefield)'
assert os.environ.get('FSR_STILLLAND', '') in ('', '0', '1', '2', '3'), 'FSR_STILLLAND: 1, 2, 3, 0 or nothing'
STILLLAND = int(os.environ.get('FSR_STILLLAND', '') or 0)  # FSR_STILLLAND=1..3: and where its own half vector lands, a relative colour test (ffx-stillland.patch)
assert not STILLLAND or STILLFIELD, 'FSR_STILLLAND needs FSR_STILLFIELD=1 (its kernels are built on fi_game_motion_vector_field_edgefield_stillfield)'
PXLIGHT = os.environ.get('FSR_PXLIGHT', '') not in ('', '0')  # FSR_PXLIGHT=1: the light of the place per pixel (pxl_mean, pxl_apply)
PXBAND = os.environ.get('FSR_PXBAND', '') not in ('', '0')    # FSR_PXBAND=1: and its band rule where one sample lies off screen
assert os.environ.get('FSR_PXBAND', '') in ('', '0', '1'), 'FSR_PXBAND: 1, 0 or nothing'
assert not PXBAND or PXLIGHT, 'FSR_PXBAND=1 needs FSR_PXLIGHT=1 (pxl_apply_band is pxl_apply with the band rule)'
PXSPLIT = os.environ.get('FSR_PXSPLIT', '') not in ('', '0')  # FSR_PXSPLIT=1: pxl_apply_band as two passes (the step rule, the band rule)
assert os.environ.get('FSR_PXSPLIT', '') in ('', '0', '1'), 'FSR_PXSPLIT: 1, 0 or nothing'
assert not PXSPLIT or PXBAND, 'FSR_PXSPLIT=1 needs FSR_PXBAND=1 (it splits pxl_apply_band)'
HUDCOARSE = os.environ.get('FSR_HUDCOARSE', '') not in ('', '0')  # FSR_HUDCOARSE=1: fi_interpolate's HUD tests behind hud_coarse.comp's bits
LIGHTMV = os.environ.get('FSR_LIGHTMV', '') not in ('', '0')  # FSR_LIGHTMV=1: the slide and pxl_apply's step rule ramped in with the motion
assert os.environ.get('FSR_LIGHTMV', '') in ('', '0', '1'), 'FSR_LIGHTMV: 1, 0 or nothing'
assert not LIGHTMV or SLIDE, 'FSR_LIGHTMV=1 needs FSR_SLIDE=1 (its kernel is built on fi_interpolate_atlas_hudfall_lightz_slide)'
assert os.environ.get('FSR_HUDCOARSE', '') in ('', '0', '1'), 'FSR_HUDCOARSE: 1, 0 or nothing'
# FSR_PERF2=1: the same bits for less work: the optical flow's search on the masked SAD instruction (*_msad,
# ffx-msad.patch), fi_reconstruct_previous_depth and the mask without their samples of the distortion field LPZ binds as
# its black image (*_nd, ffx-nodist.patch; build.py builds the mask's only for int18's), hud_coarse with its fetches
# batched (hud_coarse_batch); tools/fsr/check-same.py msad, nodist, hcbatch
PERF2 = os.environ.get('FSR_PERF2', '') not in ('', '0')
assert os.environ.get('FSR_PERF2', '') in ('', '0', '1'), 'FSR_PERF2: 1, 0 or nothing'
OF_SEARCH = 'of_compute_optical_flow_advanced_v5' + ('_msad' if PERF2 else '')
def perf2_kernel(kern):
    """FSR_PERF2=1: the console's kernel for fichain's pass, its *_nd variant for the two passes that sample the distortion field
    (FSR_STRADDLE=1's mask: *_nd_straddle)"""
    if kern.endswith('_straddle'): return perf2_kernel(kern[:-len('_straddle')]) + '_straddle'
    if not PERF2 or not kern.startswith(('fi_reconstruct_previous_depth', 'fi_disocclusion_mask')): return kern
    assert os.path.exists(os.path.join(FSR_DIR, kern + '_nd.json')), 'FSR_PERF2=1: no %s_nd (tools/fsr/build.py builds the mask\'s for int18\'s only)' % kern
    return kern + '_nd'
# FSR_STRADDLE=1 (with FSR_LIGHTZ=1 FSR_SLIDE=1): FSR_LIGHT's rule also where both samples are painted and of the same light but
# straddle a still shadow narrower than the vector (the notch in a cab shadow's lobe), gated by a second bit plane the mask
# writes behind hud_coarse's words in the light buffer (tools/fsr/ffx-straddle.patch). Its kernels are built for int24's chain
# only (build.py's fihflightzscst and fiasilstilllzpzkndst): with FSR_HUD=layer FSR_HUDCOARSE=1 FSR_PREVZ=6 FSR_PERF2=1, not
# FSR_LIGHTMV=1. The light buffer lies in F2[0] (no FSR_OF=off), which nothing else may use (not FSR_SHADOW=1, FSR_HOLD=1).
# FSR_STRADDLE=2: fi_interpolate's moved test on the larger side (*_straddle2; notch3's mxa), the mask FSR_STRADDLE=1's
assert os.environ.get('FSR_STRADDLE', '') in ('', '0', '1', '2'), 'FSR_STRADDLE: 1, 2, 0 or nothing'
STRADDLE = int(os.environ.get('FSR_STRADDLE') or 0)
assert not STRADDLE or (LIGHTZ and SLIDE and OF != 'off' and not SHADOW and not HOLD), \
    'FSR_STRADDLE needs FSR_LIGHTZ=1, FSR_SLIDE=1 and the optical flow (its plane lies in F2[0]), not FSR_SHADOW=1 or FSR_HOLD=1'
assert not STRADDLE or (HUDCOARSE and PREVZH == 'k' and PERF2 and not LIGHTMV), \
    'FSR_STRADDLE: its console kernels are built on int24\'s (fi_interpolate_atlas_hudfall_lightz_slide_hc, ' \
    'fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzk_nd): FSR_HUDCOARSE=1 FSR_PREVZ=6 FSR_PERF2=1, not FSR_LIGHTMV=1'
assert os.environ.get('FSR_PXLIGHT', '') in ('', '0', '1'), 'FSR_PXLIGHT: 1, 0 or nothing'
assert not PXLIGHT or SEQ == 'fg', 'FSR_PXLIGHT=1 needs FSR_SEQ=fg'
GATE = os.environ.get('FSR_GATE', '') not in ('', '0')    # FSR_GATE=1: no fresh copy, the current frame (gate_copy.comp)
assert os.environ.get('FSR_GATE', '') in ('', '0', '1'), 'FSR_GATE: 1, 0 or nothing'
assert not GATE or CLEAR, 'FSR_GATE=1 needs FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy with the copy image\'s clear (not FSR_CLEAR=0)'
CUT = os.environ.get('FSR_CUT', '') not in ('', '0')      # FSR_CUT=1: the gate shows the current frame at a camera cut too
assert os.environ.get('FSR_CUT', '') in ('', '0', '1'), 'FSR_CUT: 1, 0 or nothing'
assert not CUT or GATE, 'FSR_CUT=1 needs FSR_GATE=1'
# FSR_MVCHECK=1 (with FSR_GATE=1): mv_check.comp counts the copy's invalid vectors (NaN, Inf, longer than 4000 render px; the
# game's (-10000, -10000) marker not) before FSR's passes read it, and the gate (gate_copy[_cut]_mv) shows the current frame
# where the count reaches its threshold; the idea is ps5-mvfg's (fi_mv_prep.comp), mv_check.comp says what is taken
MVCHECK = os.environ.get('FSR_MVCHECK', '') not in ('', '0')
assert os.environ.get('FSR_MVCHECK', '') in ('', '0', '1'), 'FSR_MVCHECK: 1, 0 or nothing'
assert not MVCHECK or GATE, 'FSR_MVCHECK=1 needs FSR_GATE=1'
# FSR_UIMOTION=1 (on int26's chain): UI the game anchors in the world (markers over shops and cars) moves with the world
# instead of being held at its current place (tools/fsr/ui_motion.comp; the idea is ps5-mvfg's UI motion, PR #163 by
# VibePorter, f590735). After hud_coarse, ui_pack, ui_tiles and three ui_vote passes (two rounds of the vote, then the
# element's hold: a tile whose window holds UI its motion does not explain is held, with its whole element) classify the HUD
# layer's tiles of 32 x 32 display px by the kept coverage and the copy's vectors into the ui_motion image and set a MOVING
# bit a tile behind FSR_STRADDLE's plane in the light buffer (fichain.ui_motion_base); fi_interpolate runs as *_straddle2_uim
# (ffx-uimotion.patch: a current-layer pixel of a MOVING tile is the scene's); ui_draw draws the MOVING tiles' UI at
# t = 1/2 after the place passes and before the gate, and adds the list's counters at uphook.h's FSR_CP_UI
# (out/keep/run100/uimotion/DESIGN.md)
UIMOTION = os.environ.get('FSR_UIMOTION', '') not in ('', '0')
assert os.environ.get('FSR_UIMOTION', '') in ('', '0', '1'), 'FSR_UIMOTION: 1, 0 or nothing'
assert not UIMOTION or (SEQ == 'fg' and HUD == 'layer' and HUDPREV and HUDFALL and STRADDLE == 2 and FEED and GATE and not SHADE), \
    'FSR_UIMOTION=1 is built on int26\'s chain: FSR_SEQ=fg FSR_HUD=layer FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_STRADDLE=2 ' \
    'FSR_MV=copy FSR_GATE=1, not FSR_SHADE=1 (its kernel is fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2 with ffx-uimotion.patch)'
# FSR_PERF4=1 swaps only the UIMOTION interpolation kernel (ffx-perf4.patch).
assert os.environ.get('FSR_PERF4', '') in ('', '0', '1'), 'FSR_PERF4: 1, 0 or nothing'
PERF4 = os.environ.get('FSR_PERF4') == '1'
assert not PERF4 or UIMOTION, 'FSR_PERF4=1 needs FSR_UIMOTION=1'
PLACE = os.environ.get('FSR_PLACE', '') not in ('', '0')  # FSR_PLACE=1: the light of the place below a still vehicle (pxl_place.comp)
assert os.environ.get('FSR_PLACE', '') in ('', '0', '1'), 'FSR_PLACE: 1, 0 or nothing'
assert not PLACE or SEQ == 'fg', 'FSR_PLACE=1 needs FSR_SEQ=fg'
OVCLEAN = os.environ.get('FSR_OVCLEAN', '') not in ('', '0')  # FSR_OVCLEAN=1: the previous frame on screen not written (ov_mark.comp)
assert os.environ.get('FSR_OVCLEAN', '') in ('', '0', '1'), 'FSR_OVCLEAN: 1, 0 or nothing'
assert not OVCLEAN or HUDPREV, 'FSR_OVCLEAN=1 needs FSR_HUDPREV=1 (the kept HUD coverage the box is marked in, read by fi_interpolate_*_hudprev)'
assert not OVCLEAN or STILLFIELD, \
    'FSR_OVCLEAN=1 needs FSR_EDGEFIELD=1 FSR_STILLFIELD=1 (the game vector field\'s *_ov kernel is built on fi_game_motion_vector_field_edgefield_stillfield)'
assert not PLACE or not HUD or HUDPREV, 'FSR_PLACE=1 with FSR_HUD=layer needs FSR_HUDPREV=1 (pxl_place_mean_hud leaves the kept coverage out of the light)'
# FSR_PERF3=1 (with FSR_PLACE=1): the same bits for less work in the place passes: pxl_place_mean[_hud] and pxl_place[_hud]
# as their *_fast kernels (pxl_place.comp's PLACE_FAST: the block sums in parallel, each in the old order; an early return
# where the zone cannot hold, its four texels fetched together, (6) before the lights); tools/fsr/check-same.py placefast
PERF3 = os.environ.get('FSR_PERF3', '') not in ('', '0')
assert os.environ.get('FSR_PERF3', '') in ('', '0', '1'), 'FSR_PERF3: 1, 0 or nothing'
assert not PERF3 or PLACE, 'FSR_PERF3=1 needs FSR_PLACE=1 (it changes the place passes only)'
# FSR_PLACEGATE=1 (with FSR_PERF3=1): pxl_place_need[_hud] marks the 16 x 16 blocks the apply can read in a list (a bitmap
# cleared first), pxl_place_mean[_hud]_gate computes only those and pxl_place[_hud]_gate runs only in them; the picture is
# the same (tools/fsr/check-same.py placegate), the block light outside those blocks is whatever lies in that memory (with
# place4 and place16 in pxl_mean's, as in int23, this list's pxl_mean texels)
PLACEGATE = os.environ.get('FSR_PLACEGATE', '') not in ('', '0')
assert os.environ.get('FSR_PLACEGATE', '') in ('', '0', '1'), 'FSR_PLACEGATE: 1, 0 or nothing'
assert not PLACEGATE or PERF3, 'FSR_PLACEGATE=1 needs FSR_PERF3=1 (its kernels are the *_fast ones with a gate)'
assert os.environ.get('FSR_LEAN', '') in ('', '0', '1'), 'FSR_LEAN: 1, 0 or nothing'
SHARP = os.environ.get('FSR_SHARP') == '1'
assert not SHARP or (UIMOTION and HUDCOARSE and SEQ == 'fg'), 'FSR_SHARP=1 needs fg with UIMOTION and HUDCOARSE'
LEAN = os.environ.get('FSR_LEAN') == '1'
assert not LEAN or (SEQ == 'fg' and os.environ.get('FSR_BARRIER') == 'lean' and PXLIGHT and PLACE), \
    'FSR_LEAN=1 needs FSR_SEQ=fg FSR_BARRIER=lean FSR_PXLIGHT=1 FSR_PLACE=1'
assert not OVCLEAN or not (HOLD or SHADOW or SHADE), \
    'FSR_OVCLEAN=1 is not built with FSR_HOLD=1, FSR_SHADOW=1 or FSR_SHADE=1 (their fi_interpolate reads the previous frame\'s own pixels, unchecked against the box)'
passes.clear(); del images[3:]; CAP = []
# formats LPZ has no use for; the numbers are the hardware's (GFX10_FORMAT_* in Mesa's gfx10-rsrc.json)
FMT_R8UI = 5; BPP[FMT_R8UI] = 1                            # 8_UINT: FSR's luma
FMT_RG16I = 28; BPP[FMT_RG16I] = 4                         # 16_16_SINT: FSR's flow vectors
FMT_R32UI = 20; BPP[FMT_R32UI] = 4                         # 32_UINT: the interpolation's packed vector fields
FMT_RG8 = 14; BPP[FMT_RG8] = 2; BLK[2] = (256, 128)        # 8_8_UNORM: its disocclusion mask
MANIFEST, INFO = [], {}
def named(img, name, w=None, h=None, **more):              # a linear image the PC reads: its name and its true size
    MANIFEST.append(dict(index=img, name=name, w=w or images[img]['w'], h=h or images[img]['h'],
                         stored_w=images[img]['w'], stored_h=images[img]['h'], fmt=images[img]['fmt'], **more))
    return img
def FP(name, gx, gy, binds, mode=2, cap=0):                # a pass of FSR's: kernel from out/fsr, types from its json
    sid = 'fsr_' + name
    if sid not in EXTRA:
        j = json.load(open(os.path.join(FSR_DIR, name + '.json')))
        assert j['push_bytes'] == 0, name
        assert not j['rejected'], '%s was not accepted by tools/fsr/build.py: %s' % (name, '; '.join(j['rejected']))
        EXTRA[sid] = (0, [b['vk'] for b in j['bindings']])
    passes.append(dict(k=K(sid), gx=gx, gy=gy, binds=binds, mode=mode, cap=cap))
def COPY(src, dst, w, h, mode=2):                          # capture: LPZ's boxcopy only moves texels, whatever the format
    PB(0, 0, 0, 0, w, h, src, dst, mode); passes[-1]['cap'] = 1
U = lambda slot: ('U', -100 - slot)
BUF = lambda slot: ('B', -100 - slot)                      # a storage buffer in a constant slot (the injector: LPZ_FSR)
ONES = -40                                                 # a texture that reads 1 in every channel (the injector: LPZ_FSR)
def block(name, values):                                   # a constant buffer of FSR's, by its members' offsets in the SPIR-V
    b = [x for x in json.load(open(os.path.join(FSR_DIR, name + '.json')))['bindings'] if x['kind'] == 'uniform'][0]
    raw = bytearray(cd(b['bytes'], 48) * 48)
    for k, v in values.items():
        v = v if isinstance(v, (tuple, list)) else (v,)
        struct.pack_into('<%d%s' % (len(v), 'f' if isinstance(v[0], float) else 'i'), raw, b['members'][k], *v)
    return bytes(raw)
# cbOF, 32 bytes in a 48-byte slot: iInputLumaResolution, uOpticalFlowPyramidLevel, uOpticalFlowPyramidLevelCount,
# iFrameIndex, backbufferTransferFunction, minMaxLuminance. The frame index is fixed: up to 5 FSR treats every frame as
# a scene change and writes no flow.
LEVELS = 7
CB_OF = lambda level=0, tf=0, lo=0.0, hi=1000.0: struct.pack('<iiIIIIff', W, H, level, LEVELS, 100, tf, lo, hi).ljust(48, b'\0')

if not OVCLEAN:
    PB(0, 0, OVX, OVY, OVW_, OVH_, SAVE_OV, GAME_PREV); PB(0, 0, MNX, MNY, MNW_, MNH_, SAVE_MN, GAME_PREV)   # previous frame clean again
else:
    # FSR_OVCLEAN=1: the previous frame is on screen while this list runs (the game's frame k is shown while the frame
    # between k and k + 1 is made). Without the option the two copies put the clean pixels back under LPZ's counter and
    # menu, and mklsfg.py's tail draws both again at the end: for the 6 to 7 ms of FSR's list the box is gone from the frame
    # on screen, and a refresh that scans its rows meanwhile shows no box or half of one. So neither happens here (mklsfg's
    # PREV_OVERLAY), and FSR's passes see the frame as shown: ov_mark.comp (below, in the FG branch) marks where it differs
    # from the saved pixels in the kept HUD coverage, which the HUD-aware passes leave out (stream-measure.md, "The counter
    # box without a restore").
    PREV_OVERLAY = False
BORDER_PASSES = []
if BORDER:
    # FSR_BORDER=repair: before anything reads the frames, both game display buffers get their outer two rows and columns
    # from the third (tools/fsr/border_repair.comp), in place, through one storage image binding each, as boxcopy above
    # and LPZ's overlay and menu write these buffers already (the injector's descriptor, g_disp_fmt: RGBA8 in SDR,
    # 2:10:10:10 in HDR). Both in every list: the previous frame was repaired as the current one of the list before
    # only when that list was one of these, not after a "game only" list or a menu; repairing a repaired frame changes
    # nothing. The boxes the two copies above restore lie 48 pixels and more from every edge: no texel in common.
    # The optical flow's "previous" luma pyramid is made from the list before's current frame, repaired by that list.
    j = json.load(open(os.path.join(FSR_DIR, 'border_repair.json')))
    assert not j['rejected'] and j['push_bytes'] == 8 and [b['vk'] for b in j['bindings']] == [3], (j['rejected'], j['push_bytes'])
    EXTRA['fsr_border_repair'] = (2, [3])                  # two push dwords (w, h): the injector passes them as they are
    for frame in (GAME_CUR, GAME_PREV):
        BORDER_PASSES.append(len(passes))
        passes.append(dict(k=K('fsr_border_repair'), gx=cd(W + H, j['local_size'][0]), gy=1, binds=[S(frame)], mode=2, push=[W, H]))
if SEQ in ('of', 'luma', 'mv', 'in', 'tri'): PB(0, 0, 0, 0, W, H, GAME_CUR, GAME_GEN)

if SEQ == 'luma':
    LW, LH = W, 2176                                       # 68 groups of 32 rows: nothing is written outside the image
    LUMA_LIVE, LUMA_CAP = named(IMG(LW, LH, FMT_R8UI, lin=True), 'luma_live'), named(IMG(LW, LH, FMT_R8UI, lin=True), 'luma_tf0')
    INPUT_COPY = named(IMG(W, H, lin=True), 'input')       # not a capture image: in HDR it keeps the display's 10-bit words
    LUMA_CAP2 = named(IMG(LW, LH, FMT_R8UI, lin=True), 'luma_tf2')
    # Slot 0: transfer function 0, the stored values as they are. A buffer of zeros would give the same picture, so
    # slot 1 selects the scRGB path with a white level of 160: its result differs and depends on both fields.
    CONSTS_RAW = CB_OF() + CB_OF(0, 2, 0.0, 160.0)
    FL = lambda dst, cap, slot=0: FP('of_prepare_luma', cd(LW, 32), cd(LH, 32), [T(GAME_CUR), S(dst), U(slot)], 2, cap)
    FL(LUMA_LIVE, 0)
    COPY(GAME_CUR, INPUT_COPY, W, H)
    FL(LUMA_CAP, 1)
    FL(LUMA_CAP2, 1, 1)
    CAP = [LUMA_CAP]
    CAPW, CAPH = LW, LH
elif SEQ == 'mv':
    # The game's own textures through the game's descriptors (the injector looks for them when the pipe says need_ext).
    # LPZ's rawmvf and rawdpf store the bits of what the texture unit returns in RGBA8, which as capture images (CAP)
    # stay 8-bit in HDR; their push is the texture's size, which the injector fills in for -20 and -21.
    #   -20  the motion vectors with the first descriptor the injector's scan met (what LPZ's Guard reads)
    #   -44, -46, -47  the motion vector descriptors the game gave its upscaler in the frames before the capture
    #        (tools/fsr/upinject.h), the one seen most first; the zero image where there is none
    # (-41, the scan's with the descriptor's compression switched off, and -42, -43, the two most referenced other
    # descriptors of the scan's texture, were captured before and are no vector field either.)
    RW, RH = 2304, 1296
    NEED_EXT = 1
    for nm, kern, ref in (('game_vectors', 'rawmvf', -20), ('game_vectors_up0', 'rawmvf', -44), ('game_vectors_up1', 'rawmvf', -46),
                          ('game_vectors_up2', 'rawmvf', -47), ('game_depth', 'rawdpf', -21)):
        CAP.append(named(IMG(RW, RH, lin=True), nm))
        passes.append(dict(k=K(kern), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(ref), S(CAP[-1])], mode=2, push=[RW, RH], cap=1))
    CX, CY, CW, CH = (W - 2048) // 2, (H - 1152) // 2, 2048, 1152          # the two frames: not capture images, so 10-bit in HDR
    for src, nm in ((GAME_PREV, 'previous'), (GAME_CUR, 'current')):
        PB(CX, CY, 0, 0, CW, CH, src, named(IMG(CW, CH, lin=True), nm, x=CX, y=CY)); passes[-1]['cap'] = 1
    CAPW, CAPH = RW, RH
    assert sum(im['size'] for im in images) < 90 << 20     # LPZ's 128 MiB cut leaves 96 MiB after the third display buffer
elif SEQ == 'in':
    # Everything FSR's frame interpolation takes from the game, of one frame, whole: its motion vectors and depth as the
    # scan finds them (-20, -21; a vector field at the flip in SDR only) and the two frames. For FSR's passes on the PC.
    RW, RH = 2304, 1296
    NEED_EXT = 1
    # FSR_PAD_MIB: that much memory nothing uses, before the captures, to try a larger cut from the game's pool by itself
    [IMG(8192, 8192, FMT_R8) for _ in range(int(os.environ.get('FSR_PAD_MIB', '0')) // 64)]
    for nm, kern, ref in (('game_vectors', 'rawmvf', -20), ('game_depth', 'rawdpf', -21)):
        CAP.append(named(IMG(RW, RH, lin=True), nm))
        passes.append(dict(k=K(kern), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(ref), S(CAP[-1])], mode=2, push=[RW, RH], cap=1))
    for src, nm in ((GAME_PREV, 'previous_full'), (GAME_CUR, 'current_full')):
        PB(0, 0, 0, 0, W, H, src, named(IMG(W, H, lin=True), nm)); passes[-1]['cap'] = 1
    CAPW, CAPH = RW, RH
elif SEQ == 'tri':
    # Three consecutive game frames k - 1, k, k + 1, whole, the game's vectors and depth of k and k + 1, and the proof that
    # they are consecutive: a skip-frame scene with a real truth (frame k) for the lab (~/ps5-framegen-testlab, README
    # "Step 5"; stream-measure.md, "Three consecutive frames for the lab (FSR_SEQ=tri)"). No FSR pass, the generated frame
    # is a copy of the current one, as with "in". A list sees two frames, so every list ends by writing a one-slot ring of
    # what the next list cannot see any more: its previous frame (n - 1), the vectors and depth of its own frame (n), a
    # strip of rows of its current frame and its number on the GPU. The capture section of the capture list (flip of k + 1)
    # runs before that list's ring write and copies its two frames (k, k + 1), the vectors and depth of k + 1 and list k's
    # ring entry. The ring keeps one older generation of the strip and the number, so the PC can tell for each of the three
    # frames that it was the list before's current frame: the strip of list k against rows of frame k, the strip of list
    # k - 1 against the same rows of frame k - 1 (a flip without a list leaves an older frame's rectangle in the previous
    # frame, mklsfg.py's restore under LPZ's menu box, which these rows cross), and the numbers k - 1, k, k + 1 in a row.
    # The vectors are LPZ's scan's (-20, through the game's descriptor at the flip): valid in SDR only (in HDR they are gone
    # by then; the early copy of FSR_HOOK=copy is not built for this sequence). The depth (-21) is right in both.
    RW, RH = 2304, 1296
    NEED_EXT = 1
    TRI_Y, TRI_ROWS = 1072, 16                         # the strip: display rows 1072..1087 (the lab's convert_tri reads them)
    TRI_TAG = 0x54524931                               # "TRI1" in the capture record
    TRI_AT, TRI_RING = 0, 64                           # the stamps image: the capture record in row 0, the ring's numbers in row 1
    tj = json.load(open(os.path.join(FSR_DIR, 'tri_stamp.json')))
    assert not tj['rejected'] and tj['push_bytes'] == 24 and [b['kind'] for b in tj['bindings']] == ['buffer', 'buffer'], (tj['rejected'], tj['push_bytes'])
    EXTRA['fsr_tri_stamp'] = (6, [b['vk'] for b in tj['bindings']])
    CONSTS_RAW = bytes(48)                             # slot 0: tri_stamp's state (12 dwords), zero at upload
    TRI_SLOT = 0
    # Images, in this order in memory. rawmvf and rawdpf write what their dispatch covers (the image's size) and may stop
    # earlier at the game texture's size; each is followed by an image the same list writes after it all the same.
    R_MV = named(IMG(RW, RH, lin=True), 'tri_ring_vectors', kind='ring')         # vectors n (raw RG16F bits)
    R_DP = named(IMG(RW, RH, lin=True), 'tri_ring_depth', kind='ring')           # depth n (raw R32F bits)
    R_FRAME = named(IMG(W, H, lin=True), 'tri_ring_frame', kind='ring')          # frame n - 1
    R_STRIP = named(IMG(W, TRI_ROWS, lin=True), 'tri_ring_strip', y=TRI_Y, kind='ring')           # rows of frame n
    R_STRIP1 = named(IMG(W, TRI_ROWS, lin=True), 'tri_ring_strip_older', y=TRI_Y, kind='ring')    # rows of frame n - 1
    C_MV1 = named(IMG(RW, RH, lin=True), 'game_vectors')                         # FSR_SEQ=in's names for frame k + 1
    C_DP1 = named(IMG(RW, RH, lin=True), 'game_depth')
    C_PREV = named(IMG(W, H, lin=True), 'previous_full')                         # frame k
    C_CUR = named(IMG(W, H, lin=True), 'current_full')                           # frame k + 1
    C_KM1 = named(IMG(W, H, lin=True), 'tri_frame_km1')                          # frame k - 1 (the ring's)
    C_MV0 = named(IMG(RW, RH, lin=True), 'tri_vectors_k')
    C_DP0 = named(IMG(RW, RH, lin=True), 'tri_depth_k')
    C_STRIP = named(IMG(W, TRI_ROWS, lin=True), 'tri_strip_k', y=TRI_Y)
    C_STRIP1 = named(IMG(W, TRI_ROWS, lin=True), 'tri_strip_km1', y=TRI_Y)
    C_ST = named(IMG(64, 2, FMT_R32UI, lin=True), 'tri_stamps', 7, 1, kind='stamps')   # row 0: the record (7 dwords); row 1: the ring's
    STAMP = lambda op, cnt, mode, cap=0: dict(k=K('fsr_tri_stamp'), gx=1, gy=1, binds=[BUF(TRI_SLOT), ('B', C_ST)], mode=mode, cap=cap,
                                              push=[op, cnt, TRI_AT, TRI_RING, TRI_TAG, TRI_Y | TRI_ROWS << 16])
    TRI_PASSES = dict(count=[len(passes), len(passes) + 1])
    passes.append(STAMP(0, 1, 2))                      # this list's number: frame generation's lists
    passes.append(STAMP(0, 2, 4))                      # and the "game only" lists (they write no ring)
    TRI_PASSES['capture'] = [len(passes)]
    # the capture section: one run of passes (the injector puts a NOP over all of it outside a capture), before the ring write
    for dst, kern, ref in ((C_MV1, 'rawmvf', -20), (C_DP1, 'rawdpf', -21)):
        passes.append(dict(k=K(kern), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(ref), S(dst)], mode=2, push=[RW, RH], cap=1))
    COPY(GAME_PREV, C_PREV, W, H); COPY(GAME_CUR, C_CUR, W, H)
    COPY(R_FRAME, C_KM1, W, H); COPY(R_MV, C_MV0, RW, RH); COPY(R_DP, C_DP0, RW, RH)
    COPY(R_STRIP, C_STRIP, W, TRI_ROWS); COPY(R_STRIP1, C_STRIP1, W, TRI_ROWS)
    passes.append(STAMP(2, 1, 2, cap=1))
    TRI_PASSES['capture'].append(len(passes) - 1)
    # the ring write, last: this list's vectors, depth and previous frame, the strips moved and this list's rows, its number
    TRI_PASSES['ring'] = [len(passes)]
    for dst, kern, ref in ((R_MV, 'rawmvf', -20), (R_DP, 'rawdpf', -21)):
        passes.append(dict(k=K(kern), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(ref), S(dst)], mode=2, push=[RW, RH]))
    PB(0, 0, 0, 0, W, H, GAME_PREV, R_FRAME)
    PB(0, 0, 0, 0, W, TRI_ROWS, R_STRIP, R_STRIP1)
    PB(0, TRI_Y, 0, 0, W, TRI_ROWS, GAME_CUR, R_STRIP)
    passes.append(STAMP(1, 1, 2))
    TRI_PASSES['ring'].append(len(passes) - 1)
    caps = [i for i, q in enumerate(passes) if q.get('cap')]
    assert caps == list(range(caps[0], caps[-1] + 1)), 'the capture section must be one run of passes'
    # capture images in LPZ's sense stay RGBA8 in HDR: every image that holds raw bits (rawmvf, rawdpf), the ring's too
    CAP = [C_MV1, C_DP1, C_MV0, C_DP0, R_MV, R_DP]
    CAPW, CAPH = RW, RH
    tri_bytes = sum(im['size'] for im in images)
    print('tri: ring %.1f MiB, captures %.1f MiB, images %.1f MiB in all' % (
        sum(images[i]['size'] for i in (R_MV, R_DP, R_FRAME, R_STRIP, R_STRIP1)) / 2 ** 20,
        sum(images[i]['size'] for i in (C_MV1, C_DP1, C_PREV, C_CUR, C_KM1, C_MV0, C_DP0, C_STRIP, C_STRIP1, C_ST)) / 2 ** 20, tri_bytes / 2 ** 20))
    assert tri_bytes <= 220 << 20, 'tri: %.1f MiB of images, more than a 256 MiB cut holds' % (tri_bytes / 2 ** 20)
    INFO['tri'] = dict(vectors='scan', depth='scan', vectors_ref=-20, depth_ref=-21,
                       valid='the vectors at the flip are the game\'s in SDR only; in HDR they are gone by then',
                       frames=dict(km1='tri_frame_km1', k='previous_full', kp1='current_full'),
                       vectors_of=dict(k='tri_vectors_k', kp1='game_vectors'), depth_of=dict(k='tri_depth_k', kp1='game_depth'),
                       strip=dict(y=TRI_Y, rows=TRI_ROWS, k='tri_strip_k', km1='tri_strip_km1'),
                       stamps=dict(image='tri_stamps', slot=TRI_SLOT, tag=TRI_TAG, ring_word=TRI_RING,
                                   words=['list k', 'list k+1', 'list k-1', 'frame generation lists', '"game only" lists', 'tag',
                                          'strip y | rows << 16']),
                       ring=['tri_ring_vectors', 'tri_ring_depth', 'tri_ring_frame', 'tri_ring_strip', 'tri_ring_strip_older'],
                       passes=TRI_PASSES)
else:
    assert SEQ in ('of', 'fi', 'raw', 'fg'), SEQ
    # FSR's own sizes (getInternalResourceDescriptions): luma at display size and six halvings, flow in 8x8 blocks.
    # Some passes address texels outside these; FSR relies on such stores being dropped and such loads giving 0.
    # check-of.py's model assumes that and agrees with the console to the last texel, with these (tiled) images.
    LS = [(W >> l, H >> l) for l in range(LEVELS)]
    FS = [(cd(W, 8), cd(H, 8))]
    for l in range(1, LEVELS): FS.append(((FS[-1][0] + 1) // 2, (FS[-1][1] + 1) // 2))
    images[NULL].update(w=4, h=1)                          # the scene change result: texel (1, 0) is read, and is zero
    SCD = NULL
    if OF != 'off':                                        # FSR_OF=off: none of the optical flow's images (its constants stay)
        # Lite reads level zero only while building the other levels. The
        # fused pass quantizes each source texel in registers before SPD.
        PYR = [[None if FUSED_LUMA and l == 0 else IMG(w, h, FMT_R8UI)
                for l, (w, h) in enumerate(LS)] for _ in range(3)]
        F1 = [IMG(w, h, FMT_RG16I) for w, h in FS]; F2 = [IMG(w, h, FMT_RG16I) for w, h in FS]
        OUT = IMG(FS[0][0], FS[0][1], FMT_RG16I)                             # FSR's shared "optical flow vector"
    # constants: slots 0..6 are cbOF for each level, slot 7 is cbOF_SPD (mips, numWorkGroups, workGroupOffset,
    # numWorkGroupOpticalFlowInputPyramid), as ffxSpdSetup gives them for the whole picture
    SPD_X, SPD_Y = cd(W, 64), cd(H, 64)
    CONSTS_RAW = b''.join(CB_OF(l) for l in range(LEVELS)) + struct.pack('<8I', 4, SPD_X * SPD_Y, 0, 0, SPD_X * SPD_Y, 0, 0, 0).ljust(48, b'\0')
    A = lambda l: F1 if l % 2 == 0 else F2                 # ffx_opticalflow.cpp's resource pair, for an even frame
    B = lambda l: F2 if l % 2 == 0 else F1
    # FSR_OF=lite: the descent stops after level 1. Its scale pass (the filtered level-1 vectors, each the best of four
    # neighbours by a 4x4 luma match, times 2: level 0's units, display pixels, on level 0's 480x270 grid, 16_16_SINT as
    # the filter's output) writes OUT, which the interpolation reads, in place of level 0's search image; level 0's search
    # and filter do not run. Level 0 of the luma pyramids stays: the luminance pyramid is made from it. F1[0] and F2[0]
    # are then unused (F2[0] is unused in the full list too: level 0's filter writes OUT). FSR_OF=lite2 stops after level 2:
    # level 2's scale pass writes level 1's search image (where level 1's search would start from), and level 1's scale
    # pass runs on that, neither searched nor filtered, into OUT (0.53 ms of level 1's search saved, run 92's profile).
    for h in range(3 if OF != 'off' else 0):               # "current" is this variant's pyramid, "previous" the one before
        cur, prv, m = PYR[h], PYR[(h + 2) % 3], 5 + h
        if FUSED_LUMA:
            FP('of_compute_luminance_pyramid_fused', SPD_X, SPD_Y,
               [T(GAME_CUR)] + [S(x) for x in cur[1:]] + [U(0), U(7)], m)
        else:
            FP('of_prepare_luma', cd(cd(W, 2), 16), cd(cd(H, 2), 16), [T(GAME_CUR), S(cur[0]), U(0)], m)
            FP('of_compute_luminance_pyramid', SPD_X, SPD_Y, [S(x) for x in cur] + [U(0), U(7)], m)
        for l in range(LEVELS - 1, {'full': -1, 'lite': 0, 'lite2': 1}[OF], -1):
            lw, lh = LS[l]; fw, fh = FS[l]
            # Level 2 already wrote A(1)[1]. Adaptive groups may retain those predictions.
            adaptive = SHARP and LEAN and PERF2 and l == 1
            search = 'of_compute_optical_flow_advanced_v5_adaptive' if adaptive else OF_SEARCH
            FP(search, cd(cd(lw, 4) * 16, 64), cd(lh, 16),
               [T(cur[l]), T(prv[l]), S(A(l)[l]), S(SCD), U(l)] + ([('B', -11)] if adaptive else []), m)
            FP('of_filter_optical_flow_v5', cd(fw, 16), cd(fh, 4), [T(A(l)[l]), S(B(l)[l] if l else OUT), U(l)], m)
            if l:
                FP('of_scale_optical_flow_advanced_v5', cd(FS[l - 1][0], 4), cd(FS[l - 1][1], 4),
                   [T(cur[l]), T(prv[l]), T(B(l)[l]), S(OUT if OF == 'lite' and l == 1 else B(l)[l - 1]), S(SCD), U(l)], m)
        if OF == 'lite2':                                  # FSR_OF=lite2: level 1 neither searched nor filtered; its scale
            FP('of_scale_optical_flow_advanced_v5', cd(FS[0][0], 4), cd(FS[0][1], 4),   # pass refines level 2's upscaled
               [T(cur[1]), T(prv[1]), T(A(1)[1]), S(OUT), S(SCD), U(1)], m)              # vectors onto level 0's grid
    # capture: copies of this frame's state into linear images. A linear image needs a row of a multiple of 256 bytes,
    # so most are wider than what they hold; the manifest has the true sizes.
    LIN = lambda w, h, fmt: IMG(cd(w * BPP[fmt], 256) * 256 // BPP[fmt], h, fmt, lin=True)
    if SEQ == 'of':
        PREV_LUMA = named(IMG(W, 2176, FMT_R8UI, lin=True), 'prev_luma_again', W, H)   # 2176: prepare luma's 68 groups of 32 rows
        C_CUR = [named(LIN(w, h, FMT_R8UI), 'cur_%d' % l, w, h) for l, (w, h) in enumerate(LS)]
        C_PRV = [named(LIN(w, h, FMT_R8UI), 'prev_%d' % l, w, h) for l, (w, h) in enumerate(LS)]
        LV = range(LEVELS) if OF == 'full' else range(1, LEVELS)          # FSR_OF=lite: no search or filter on level 0
        C_A = {l: named(LIN(*FS[l], FMT_RG16I), 'search_%d' % l, *FS[l]) for l in LV}
        C_B = {l: named(LIN(*FS[l], FMT_RG16I), 'filter_%d' % l, *FS[l]) for l in LV}
        if OF == 'lite': C_S0 = named(LIN(*FS[0], FMT_RG16I), 'scaled_0', *FS[0])   # level 1's scale pass: the flow FSR reads
        for h in range(3):
            for l, (w, h_) in enumerate(LS):
                COPY(PYR[h][l], C_CUR[l], w, h_, 5 + h); COPY(PYR[(h + 2) % 3][l], C_PRV[l], w, h_, 5 + h)
        for l in LV:
            COPY(A(l)[l], C_A[l], *FS[l]); COPY(B(l)[l] if l else OUT, C_B[l], *FS[l])
        if OF == 'lite': COPY(OUT, C_S0, *FS[0])
        # the previous frame's luma once more, from the game's previous buffer: it must equal the "previous" pyramid's level 0
        FP('of_prepare_luma', cd(cd(W, 2), 16), cd(cd(H, 2), 16), [T(GAME_PREV), S(PREV_LUMA), U(0)], 2, 1)
        CAP = [PREV_LUMA]
        CAPW, CAPH = W, 2176
        if OF != 'full': INFO['of'] = OF                  # FSR_OF=lite: check-of.py judges scaled_0 as the flow
        if PERF2: INFO['perf2'] = 1                      # FSR_PERF2: the search as of_compute_optical_flow_advanced_v5_msad
    elif SEQ in ('fi', 'raw'):
        # FI. FSR 3's frame interpolation is built on the game's motion vectors and depth; the optical flow only corrects
        # it. This sequence runs the three of its passes that need nothing from the game, as ffxFrameInterpolationDispatch
        # does, to prove what every pass of it needs here: the 192-byte constant buffer across four slots, the counters
        # (a storage buffer), 32-bit integer images written with atomics, a clear, and a display buffer as the output.
        # What stands in for the passes that are missing:
        #   game vector field   the zero image: no valid vector anywhere, which the interpolation reads as "no motion"
        #   inpainting pyramid  the zero image: nothing to fill the invalid vectors from
        #   disocclusion mask   reads 1, "nothing disoccluded". FSR's own setup pass clears it to 0, "everything
        #                       disoccluded", and then the interpolation ignores the optical flow altogether and blends
        #                       the two frames; the pass still runs here and clears an image of its own.
        # So a pixel is the blend of the two frames, pulled toward the flow-compensated colour by 1 - (how alike the two
        # frames are at this pixel) / (how alike they are along the flow). Not FSR's picture: the first FSR pixels on screen.
        RW, RH = 2304, 1296                                # the game's render size, as tools/fsr/build.py assumes it
        OFX, OFY = IMG(FS[0][0], FS[0][1], FMT_R32UI), IMG(FS[0][0], FS[0][1], FMT_R32UI)
        DUMMY = IMG(64, 64, FMT_R32UI)                     # for bindings a pass has and never touches
        DISOCC = IMG(RW, RH, FMT_RG8)
        INPAINT = IMG(W, H, FMT_R8)                        # the interpolation's second output, the inpainting weight
        # cbFI as ffxFrameInterpolationContextCreate, Prepare and Dispatch fill it. Not set: the camera (near, far,
        # field of view, depth conversion), jitter, motion vector scale and the frame time, which these passes do not
        # read. opticalFlowScale is FSR's 1 / display size made one step smaller: the shaders take the flow's size as
        # int((1 / scale) / block size), and with the rounded 1 / 3840 that is 479.99997 in exact float arithmetic
        # (not tried on the console; with the smaller scale check-fi.py's model of 480x270 agrees with it).
        down = lambda x: struct.unpack('<f', struct.pack('<I', struct.unpack('<I', struct.pack('<f', x))[0] - 1))[0]
        FI = dict(renderSize=(RW, RH), displaySize=(W, H), displaySizeRcp=(1.0 / W, 1.0 / H), colorRectSize=(W, H),
                  Mode=0, reset=0, HUDLessAttachedFactor=0, distortionFieldSize=(1, 1),
                  opticalFlowScale=(down(1.0 / W), down(1.0 / H)), opticalFlowBlockSize=8, dispatchFlags=0,
                  maxRenderSize=(RW, RH), opticalFlowHalfResMode=0, NumInstances=0,
                  interpolationRectBase=(0, 0), interpolationRectSize=(W, H), backBufferTransferFunction=0,
                  minMaxLuminance=(0.0, 1000.0), colorRectBase=(0, 0))
        CB_FI = len(CONSTS_RAW) // 48
        CONSTS_RAW += block('fi_interpolate', FI)
        COUNTERS = len(CONSTS_RAW) // 48                   # FSR's two counters, zero at upload: SPD, frames since the last reset
        CONSTS_RAW += bytes(48)
        n = images[OFX]['size'] // 4                       # the clear FSR schedules: LPZ's vg_clear zeroes two buffers of EW x EH words
        assert n % 512 == 0 and images[OFY]['size'] == images[OFX]['size']
        passes.append(dict(k=K('vg_clear'), gx=cd(512, 8), gy=cd(n // 512, 8), binds=[('B', OFX), ('B', OFY), ('B', DUMMY)],
                           mode=2, push=[512, n // 512]))
        FP('fi_setup', cd(RW, 8), cd(RH, 8), [T(SCD), S(DUMMY), S(DUMMY), S(OFX), S(OFY), S(DISOCC), U(CB_FI), SAMP_EDGE, BUF(COUNTERS)])
        FP('fi_optical_flow_vector_field', cd(FS[0][0], 8), cd(FS[0][1], 8),
           [T(OUT), T(NULL), T(NULL), T(GAME_PREV), T(GAME_CUR), S(OFX), S(OFY), U(CB_FI), SAMP_EDGE])
        FP('fi_interpolate', cd(W, 8), cd(H, 8),
           [T(NULL), T(NULL), T(OFX), T(OFY), T(GAME_PREV), T(GAME_CUR), T(ONES), T(NULL), S(GAME_GEN), S(INPAINT),
            U(CB_FI), SAMP_EDGE, BUF(COUNTERS)])
        # capture: the flow, the vector field, and a window of the three frames at full resolution. Not capture images
        # in LPZ's sense, so in HDR the windows keep the display's 10-bit words.
        CX, CY, CW, CH = (W - 1536) // 2, (H - 1024) // 2, 1536, 1024
        if SEQ == 'raw': [IMG(8192, 8192, FMT_R8) for _ in range(4)]     # 256 MiB nothing uses, before every capture
        C_FLOW = named(LIN(FS[0][0], FS[0][1], FMT_RG16I), 'flow', *FS[0])
        C_OFX = named(LIN(FS[0][0], FS[0][1], FMT_R32UI), 'field_x', *FS[0])
        C_OFY = named(LIN(FS[0][0], FS[0][1], FMT_R32UI), 'field_y', *FS[0])
        C_DIS = named(IMG(1024, 512, FMT_RG8, lin=True), 'disocclusion')
        C_INP = named(IMG(CW, CH, FMT_R8, lin=True), 'inpainting', x=CX, y=CY)
        C_WIN = [named(IMG(CW, CH, lin=True), nm, x=CX, y=CY) for nm in ('previous', 'current', 'generated')]
        COPY(OUT, C_FLOW, *FS[0]); COPY(OFX, C_OFX, *FS[0]); COPY(OFY, C_OFY, *FS[0])
        COPY(DISOCC, C_DIS, 1024, 512)
        for src, dst in zip((INPAINT, GAME_PREV, GAME_CUR, GAME_GEN), [C_INP] + C_WIN):
            PB(CX, CY, 0, 0, CW, CH, src, dst); passes[-1]['cap'] = 1
        CAP = [C_INP]
        CAPW, CAPH = CW, CH
        if SEQ == 'raw':
            # The game's own textures, read through the game's descriptors (-20 motion vectors, -21 depth; the injector
            # looks for them when the pipe says need_ext). LPZ's rawmvf and rawdpf store their bits in RGBA8, which as
            # capture images (CAP) stay 8-bit in HDR. Their push is the texture's size, which the injector fills in.
            NEED_EXT = 1
            C_MV, C_DP = named(IMG(RW, RH, lin=True), 'game_vectors'), named(IMG(RW, RH, lin=True), 'game_depth')
            C_MVU = named(IMG(RW, RH, lin=True), 'game_vectors_plain')      # -41: the same texture without its compression
            CAP += [C_MVU]
            for kern, ref, dst in (('rawmvf', -20, C_MV), ('rawdpf', -21, C_DP), ('rawmvf', -41, C_MVU)):
                passes.append(dict(k=K(kern), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(ref), S(dst)], mode=2, push=[RW, RH], cap=1))
            CAP += [C_MV, C_DP]
            for src, nm in ((GAME_PREV, 'previous_full'), (GAME_CUR, 'current_full')):
                COPY(src, named(IMG(W, H, lin=True), nm), W, H)
        INFO = dict(render=[RW, RH], const_slot=CB_FI, counter_slot=COUNTERS,
                    constants={k: list(v) if isinstance(v, tuple) else v for k, v in FI.items()})
    else:
        # FG. FSR 3's frame interpolation, every pass, as tools/fsr/fichain.py runs it on the PC: the pass list is made
        # from fichain's own (tools/fsr/fgcap.py record()), so order, dispatch sizes, bindings and constant blocks are its
        # and the SDK's (ffx_frameinterpolation.cpp: Prepare, then Dispatch). What the console does differently:
        #   the inpainting pyramid is one image without mips (the *_atlas passes of tools/fsr/ffx-atlas.patch, equal to
        #     the mip chain by tools/fsr/check-atlas.py); like the SDK's pyramid it holds the game vector field's pyramid
        #     until the colour pyramid overwrites it
        #   FSR's "output" is the third display buffer (-3): fi_interpolate writes the picture there, the colour pyramid
        #     reads it as a texture, fi_inpainting changes it in place (it loads and stores the same texel, and writes only
        #     where the inpainting mask is above FSR's epsilon); its alpha is 1 (tools/fsr/ffx-glslang.patch)
        #   the clears are LPZ's vg_clear (zeroes, which is what FSR clears to with reversed depth), two images at a time
        #   where the SDK clears two of the same size one after the other
        #   the scene change result, the confidence and the distortion field are the zero image; the counters a storage
        #     buffer in a constant slot, zero at upload, as after FSR's reset (its first ten frames ignore the flow, its
        #     very first copies the current frame)
        # The game's motion vectors and depth are read through the game's descriptors (-20, -21): a vector field at the
        # flip in SDR only (tools/fsr/check-mv.py). The constants are fichain's for fichain.GAME (FSR_GAME overrides) and
        # static: render size, near, far, field of view and frame time as measured once.
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(FSRT)))
        import fichain, fgcap
        fgcap.set_pxband(PXBAND)                     # pxl_mean's format and size in fgcap's tables
        assert os.path.realpath(fichain.ref.FSR_DIR) == os.path.realpath(FSR_DIR), (fichain.ref.FSR_DIR, FSR_DIR)
        GSET = {k: tuple(v) if isinstance(v, list) else v for k, v in json.loads(os.environ.get('FSR_GAME') or '{}').items()}
        G = dict(fichain.GAME, **GSET)
        assert not FUSED_LUMA or G['transfer'] == 0, 'FSR_FUSED_LUMA requires optical flow transfer 0'
        if RES_PCT != 60:
            assert 'render' not in GSET, 'FSR_RES_PCT and FSR_GAME\'s render: one of the two'
            G['render'] = (W * RES_PCT // 100, H * RES_PCT // 100)
        if INSET:
            assert 'rect_inset' not in GSET, 'FSR_INSET and FSR_GAME\'s rect_inset: one of the two'
            G['rect_inset'] = INSET                        # cbFI only: no pass, image or other block changes
        assert tuple(G['display']) == (W, H), G['display']
        RW, RH = G['render']
        FMT_RG16F = 29; BPP[FMT_RG16F] = 4                 # 16_16_FLOAT: the dilated motion vectors
        FMT = dict(rgba8=FMT_RGBA8, r8=FMT_R8, r8ui=FMT_R8UI, rg8=FMT_RG8, rg16f=FMT_RG16F, rgba16f=FMT_RGBA16F, r32f=FMT_R32F, r32ui=FMT_R32UI,
                   rg16i=FMT_RG16I, raw_mv=FMT_RGBA8, raw_depth=FMT_RGBA8)
        rec = fgcap.record(G, hud=bool(HUD), edge=EDGE, dm=DM, of=OF, sil=SIL, **({'still': STILLARG} if STILL else {}), **({'hold': True} if HOLD else {}), **({'hudprev': True} if HUDPREV else {}), **({'hudfall': True} if HUDFALL else {}),
                           **({'shadow': True} if SHADOW else {}), **({'shade': True} if SHADE else {}),
                           **({'edgefield': True} if EDGEFIELD else {}), **({'light': True} if LIGHT else {}), **({'lightz': True} if LIGHTZ else {}),
                           **({'slide': True} if SLIDE else {}), **({'stillfield': True} if STILLFIELD else {}), **({'pxlight': True} if PXLIGHT else {}),
                           **({'prevzh': PREVZH} if PREVZH else {}), **({'pxband': True} if PXBAND else {}), **({'pxsplit': True} if PXSPLIT else {}),
                           **({'hudcoarse': True} if HUDCOARSE else {}), **({'ovclean': True} if OVCLEAN else {}),
                           **({'place': True} if PLACE else {}), **({'lightmv': True} if LIGHTMV else {}), **({'placegate': True} if PLACEGATE else {}),
                           **({'stillland': STILLLAND} if STILLLAND else {}), **({'straddle': STRADDLE} if STRADDLE else {}),
                           **({'uimotion': True} if UIMOTION else {}))
        # constants: cbOF per level and cbOF_SPD (the optical flow above reads slots 0..7), cbFI, the two
        # cbInpaintingPyramid, the counters. Every block packed by fichain; with fichain's defaults its cbOF are this
        # file's CB_OF, which the console has run.
        um = fichain.uniform_members
        slot = lambda raw: raw.ljust(cd(len(raw), 48) * 48, b'\0')
        packed = lambda kernel, i, rows: slot(fichain.pack(um(kernel, i)['members'], um(kernel, i)['bytes'], rows))
        ofc = b''.join(packed('of_prepare_luma', 0, fichain.of_constants(G, l)) for l in range(LEVELS))
        ofc += packed('of_compute_luminance_pyramid', 1, fichain.of_spd_constants(G)[1])
        assert fichain.of_spd_constants(G)[0] == (SPD_X, SPD_Y)
        if not GSET: assert ofc == CONSTS_RAW, 'fichain\'s cbOF are not the ones of CB_OF'
        CONSTS_RAW = ofc
        SLOT = {}                                          # a block's bytes -> its slot
        def put(raw):
            global CONSTS_RAW
            SLOT[bytes(raw)] = len(CONSTS_RAW) // 48; CONSTS_RAW += slot(raw)
            return SLOT[bytes(raw)]
        CB_FI = put(rec.cb_fi)
        PYR_SLOT = {}
        for key in ('game', 'color'):                      # fichain packs with the original pass' members, the console's are the atlas pass'
            rows = rec.cb_pyr_rows[key][1]
            a = fichain.pack(um('fi_compute_inpainting_pyramid_atlas', 1)['members'], um('fi_compute_inpainting_pyramid_atlas', 1)['bytes'], rows)
            assert a == fichain.pack(um('fi_compute_inpainting_pyramid', 1)['members'], um('fi_compute_inpainting_pyramid', 1)['bytes'], rows)
            PYR_SLOT[key] = put(a)
        COUNTERS = len(CONSTS_RAW) // 48                   # [SPD's counter, frames since the last reset], zero at upload
        CONSTS_RAW += bytes(48)
        def copy_images():
            """FSR_HOOK=copy's images: the copy images (the bits of the RG16F texels in RGBA8, like rawmvf's captures, which
            stay 8-bit in HDR) and the control area. With FSR_MV=copy one copy image, and over the same memory a second
            entry that describes it as what it holds, RG16F (linear, no size of its own): the texture FSR's passes read."""
            imgs = [named(IMG(RW, RH, lin=True), 'early_vectors.%d' % s, slot=s) for s in range(1 if FEED else 2)]
            ctl = named(IMG(1024, 16, lin=True), 'copy_control')
            alias = None
            if FEED:
                images.append(dict(images[imgs[0]], fmt=FMT_RG16F, size=0)); alias = len(images) - 1
                named(alias, 'early_vectors.0.rg16f', alias_of=imgs[0])
            return imgs, ctl, alias
        if FEED: CP_IMG, CP_CTL, CP_ALIAS = copy_images()   # before FSR's passes: they read the alias
        # FSR's resources (FI .cpp:405-433), as fichain makes them
        RES = dict(prev_color=GAME_PREV, cur_color=GAME_CUR, game_vectors=CP_ALIAS if FEED else -20, game_depth=-21, output=GAME_GEN,
                   scd=SCD, confidence=NULL, distortion_field=NULL)
        if OF != 'off': RES['optical_flow'] = OUT          # FSR_OF=off: nothing reads it (no fi_optical_flow_vector_field)
        if HUD:
            # the game's HUD layer, LPZ's first "scene without HUD" candidate (the injector's ext_scan: a 4K RGBA8 texture
            # that is not a display buffer), through the game's descriptor. When the scan found none, the injector binds
            # the zero image there with every channel select 0 (lp_image_desc with -DFSR_HUD_LAYER, which build-test.sh
            # passes for FSR_HUD=layer): "no HUD" everywhere.
            RES['hud_layer'] = -22
        if HUDPREV:
            # FSR_HUDPREV=1: the HUD coverage of the frame before, at half the display's size (texel q: the layer's 2 x 2
            # block at 2q), kept by hud_keep after this list's FSR passes for the next list's fi_interpolate. Linear (rows of
            # 256-byte multiples: 2048 texels stored, 1920 used), so the injector dumps it too, but some hundred milliseconds
            # after the capture frame: what a capture judges is hud_pair's image below. Zero at upload: no previous HUD.
            HW2, HH2 = W // 2, H // 2
            RES['hud_prev'] = HUD_KEPT = named(IMG(2048, HH2, FMT_R8, lin=True), 'hud_previous', HW2, HH2, x=0, y=0, step=2,
                                               space='display', kind='r8', resource=-22)
        OV_PASSES = []
        if OVCLEAN:
            # FSR_OVCLEAN=1: LPZ's counter box and menu panel stay in the previous frame (no restore above), and ov_mark.comp
            # marks, one pass a rectangle, where that frame differs from the clean pixels mklsfg.py's tail saved under them
            # (SAVE_OV, SAVE_MN: images 1 and 2, as the tail and the restore address them) in the kept HUD coverage that
            # hud_keep wrote at the end of the list before, before any FSR pass reads it. Both frames through a descriptor of
            # the display's format (the save images are RGBA8 images of the sequence, so 2:10:10:10 in HDR: lsfg_build.h).
            oj = json.load(open(os.path.join(FSR_DIR, 'ov_mark.json')))
            assert not oj['rejected'] and oj['push_bytes'] == 24 and [b['kind'] for b in oj['bindings']] == ['texture', 'texture', 'image'], \
                (oj['rejected'], oj['push_bytes'])
            EXTRA['fsr_ov_mark'] = (6, [b['vk'] for b in oj['bindings']])
            assert (images[SAVE_OV]['w'], images[SAVE_OV]['h'], images[SAVE_MN]['w'], images[SAVE_MN]['h']) == (OVW_, OVH_, MNW_, MNH_)
            # light_ov and pxl_mean[_rgb]_ov read the previous frame inside the rectangles from the saves: fichain's 'save_ov',
            # 'save_mn'; their rectangles are compiled in (tools/fsr/build.py's OV_RECTS, fichain's), so they must be these
            assert fichain.OV_RECTS == ((OVX, OVY, OVW_, OVH_), (MNX, MNY, MNW_, MNH_)), (fichain.OV_RECTS, 'mklsfg.py: OVX.., MNX..')
            # and they take one rectangle's save for a whole tile of 32 x 32 display pixels (pxl_mean's group; light's block is
            # 16 x 16): no tile may touch both
            ta, tb = [(x // 32, y // 32, (x + w - 1) // 32, (y + h - 1) // 32) for x, y, w, h in fichain.OV_RECTS]
            assert ta[2] < tb[0] or tb[2] < ta[0] or ta[3] < tb[1] or tb[3] < ta[1], 'a 32 x 32 tile touches both of LPZ\'s boxes'
            RES['save_ov'], RES['save_mn'] = SAVE_OV, SAVE_MN
            for rx, ry, rw_, rh_, save in ((OVX, OVY, OVW_, OVH_, SAVE_OV), (MNX, MNY, MNW_, MNH_, SAVE_MN)):
                OV_PASSES.append(len(passes))
                passes.append(dict(k=K('fsr_ov_mark'), gx=cd(((rx + rw_ - 1) >> 1) - (rx >> 1) + 1, 8), gy=cd(((ry + rh_ - 1) >> 1) - (ry >> 1) + 1, 8),
                                   binds=[T(GAME_PREV), T(save), S(HUD_KEPT)], mode=2, push=[rx, ry, rw_, rh_, HW2, HH2]))
        if SHADOW:
            # FSR_SHADOW=1: shadow_decide's words, a buffer to both kernels (fichain's ref.Buf 'still_shadow'), here a linear
            # R32UI image read raw (LPZ's 'B' binding of an image: its address and size), whose rows are the grid's rows
            (SPW, SPH), SGW = fgcap.shadow_grid(W, H)
            assert len(rec.res['still_shadow'].data) == 4 * SPW * SPH
            RES['still_shadow'] = IMG(SPW, SPH, FMT_R32UI, lin=True)
            # shadow_luma's two levels of the previous frame, written and read inside one list, in the memory of F2[0],
            # which no list uses (see the optical flow above): two R8 entries over its 768 KiB (level 3, 480 x 270, in its
            # first 256 KiB, level 4 in the next 64 KiB), no memory of their own. On their own they would take the
            # default HUD capture's build over the 220 MiB its cut holds.
            assert OF != 'off' and images[F2[0]]['size'] >= 0x50000 and images[F2[0]]['sw']
            for n, l, at in (('shadow_prev_3', 3, 0), ('shadow_prev_4', 4, 0x40000)):
                r = rec.res[n]; assert (r.w, r.h, r.fmt) == (W >> l, H >> l, 'r8ui')
                images.append(dict(images[F2[0]], off=images[F2[0]]['off'] + at, w=r.w, h=r.h, fmt=FMT_R8UI, size=0))
                assert cd(r.w, BLK[1][0]) * cd(r.h, BLK[1][1]) * 0x10000 <= (0x40000 if l == 3 else 0x10000)
                RES[n] = len(images) - 1                        # tiled: not in the manifest (the injector dumps linear images)
        HOLD_BUF = None
        if HOLD:
            # FSR_HOLD=1: the gate's bits, a buffer to both kernels (fichain's ref.Buf 'hold_gate'), written and read inside
            # one list. With the optical flow it lies in the memory of F2[0], which no list uses (see the optical flow
            # above): the kernels bind F2[0]'s entry raw (LPZ's 'B' binding of an image: its address and size, 768 KiB), and
            # a linear R32UI entry of rows of 64 words over the same memory, no size of its own, is what a capture copies.
            # Without the flow (FSR_OF=off) an image of its own, 0.4 MiB. On its own the gate would take the default HUD
            # capture's build over the 220 MiB its cut holds (g1: 219.7).
            HPW, HPH = fgcap.hold_grid(RW, RH)
            assert len(rec.res['hold_gate'].data) == 4 * HPW * HPH
            if OF != 'off':
                assert images[F2[0]]['size'] >= 4 * HPW * HPH and images[F2[0]]['sw']
                images.append(dict(images[F2[0]], w=HPW, h=HPH, fmt=FMT_R32UI, size=0, sw=0))
                RES['hold_gate'], HOLD_BUF = len(images) - 1, F2[0]
            else:
                RES['hold_gate'] = HOLD_BUF = IMG(HPW, HPH, FMT_R32UI, lin=True)
        LIGHT_BUF = None
        if LIGHT:
            # FSR_LIGHT=1: light.comp's words, a buffer to light.comp and fi_interpolate (fichain's ref.Buf 'light'), written
            # and read inside one list. With the optical flow in the memory of F2[0], which no list uses (see the optical
            # flow above): the kernels bind F2[0]'s entry raw, and a linear R32UI entry of the grid's rows over the same
            # memory, no size of its own, is what a capture copies. Without the flow an image of its own, 138 KiB. FSR_LIGHTZ=1:
            # fi_disocclusion_mask writes the depth gate's bits behind light.comp's words, in further rows (500 KiB at 4K).
            # FSR_HUDCOARSE=1: hud_coarse.comp's bits behind the gate's rows (fichain.hud_coarse_base), not in the entry a
            # capture copies; the buffer the kernels bind is F2[0]'s whole memory
            # FSR_STRADDLE=1: the mask's second bit plane behind hud_coarse's words (fichain.straddle_base to straddle_end), and
            # the entry a capture copies holds the rows through it (fgcap.light_grid): 715 rows at 4K, 715 KiB of F2[0]'s 768
            (LPW, LPH), LGW = fgcap.light_grid(W, H, (RW, RH) if LIGHTZ else None, STRADDLE)
            LBW = LPW * LPH if STRADDLE else fichain.hud_coarse_end(W, H, RW, RH) if HUDCOARSE else LPW * LPH
            # FSR_UIMOTION=1: and ui_motion.comp's MOVING bits behind the plane (fichain.ui_motion_base), not in the entry a
            # capture copies either
            LALL = fichain.ui_motion_end(W, H, RW, RH) if UIMOTION else LBW
            assert len(rec.res['light'].data) == 4 * LALL and LBW >= LPW * LPH
            assert not STRADDLE or LBW >= max(fichain.straddle_end(W, H, RW, RH), fichain.hud_coarse_end(W, H, RW, RH))
            if OF != 'off':
                assert images[F2[0]]['size'] >= 4 * LBW and images[F2[0]]['sw']
                assert not STRADDLE or images[F2[0]]['size'] >= 4 * fichain.straddle_end(W, H, RW, RH), 'FSR_STRADDLE=1: its plane does not fit into F2[0]'
                assert images[F2[0]]['size'] >= 4 * LALL, 'FSR_UIMOTION=1: its MOVING bits do not fit into F2[0]'
                images.append(dict(images[F2[0]], w=LPW, h=LPH, fmt=FMT_R32UI, size=0, sw=0))
                RES['light'], LIGHT_BUF = len(images) - 1, F2[0]
            else:
                assert not HUDCOARSE, 'FSR_HUDCOARSE=1: the light buffer is F2[0], which FSR_OF=off has not'
                RES['light'] = LIGHT_BUF = IMG(LPW, LPH, FMT_R32UI, lin=True)
        UI_IMG = None
        if UIMOTION:
            # FSR_UIMOTION=1: ui_motion.comp's words (the B and A planes, the ov flags, the records of both vote rounds, the
            # lists, the counters; fichain's ref.Buf 'ui_motion'), a buffer to the four kernels, written and read inside one
            # list (v1 keeps nothing across lists): a linear R32UI image of rows of 1024 words, bound raw, which FSR_CAP=ui
            # copies whole. The same for both render sizes (its layout is the display's; uimotion.lay)
            assert LIGHT and OF != 'off' and LIGHT_BUF == F2[0], 'FSR_UIMOTION=1: its MOVING bits lie in the light buffer, F2[0]'
            UROWS = fichain.ui_motion_words(W, H) // 1024
            assert len(rec.res['ui_motion'].data) == 4 * 1024 * UROWS
            RES['ui_motion'] = UI_IMG = IMG(1024, UROWS, FMT_R32UI, lin=True)
        RFMT = dict(r32f=FMT_R32F, rg16f=FMT_RG16F, r32ui=FMT_R32UI, rg8=FMT_RG8, r8=FMT_R8, r8ui=FMT_R8UI, **({'rgba16f': FMT_RGBA16F} if PXBAND or PLACE else {}))
        # FSR_PLACE=1: place4 and place16 lie in pxl_mean's memory (tiled RGBA16F as they are), which nothing reads after
        # pxl_apply until the next list's pxl_mean writes it again; not when a capture stage reads pxl_mean at the list's end
        # (pxlmean, pxl, and FSR_CAP's default 'all'), which then finds what pxl_place_mean left there. The stages placemean
        # and place keep the alias: the capture section runs pxl_mean again before its second run of pxl_apply
        capenv = os.environ.get('FSR_CAP') or ('hud' if HUD else 'dilate,gfield' if HOOK == 'copy' else 'all')
        PLACE_IN_PXL = PLACE and PXBAND and capenv != 'all' and not {'pxl', 'pxlmean'} & set(capenv.split(','))
        for n, r in rec.res.items():
            if n in RES or n in ('dummy', 'counters', 'inpainting_pyramid', 'prevz_kept', 'ui', 'place_need', 'ui_ctl') or n.startswith(('luma_', 'flow_')): continue
            if PLACE_IN_PXL and n in ('place4', 'place16'): continue
            assert r.fmt in RFMT and r.mips == 1, (n, r.fmt, r.mips)
            RES[n] = IMG(r.w, r.h, RFMT[r.fmt])
        if PLACE_IN_PXL:
            host, at = RES['pxl_mean'], 0
            assert images[host]['fmt'] == FMT_RGBA16F and images[host]['sw'], 'pxl_mean: tiled RGBA16F (FSR_PXBAND=1)'
            for n in ('place4', 'place16'):
                r = rec.res[n]
                assert r.fmt == 'rgba16f' and r.mips == 1, (n, r.fmt)
                bw, bh = BLK[BPP[FMT_RGBA16F]]
                images.append(dict(images[host], off=images[host]['off'] + at, w=r.w, h=r.h, size=0)); RES[n] = len(images) - 1
                at += cd(r.w, bw) * cd(r.h, bh) * 0x10000
            assert at <= images[host]['size'], 'FSR_PLACE=1: place4 and place16 (%d bytes) do not fit into pxl_mean (%d)' % (at, images[host]['size'])
            # each base on a 64 KiB boundary, as IMG places every image (sizes in 64 KiB blocks from a 2 MiB-aligned area;
            # SW_64KB_R_X's block is 64 KiB), with no tile of the one inside the other
            assert all(images[RES[n]]['off'] % 0x10000 == 0 for n in ('place4', 'place16')), [hex(images[RES[n]]['off']) for n in ('place4', 'place16')]
        NEED_BUF = NEED_CLEAR = None
        if PLACEGATE:
            # FSR_PLACEGATE=1: pxl_place_need's bitmap, a buffer to the need pass and the gated passes (fichain's ref.Buf
            # 'place_need': a bit a 16 x 16 block, rows of 64 words), cleared by a vg_clear before the need pass and read
            # inside the same list. With FSR_OF=lite or lite2 it lies in the memory of F1[0], which those lists never touch
            # (level 0's search and level 1's scale into F1[0] do not run; see the optical flow above): the passes bind
            # F1[0]'s entry raw, and a linear R32UI entry of the bitmap's rows over the same memory, no size of its own, is
            # what a capture copies. Otherwise an image of its own, 64 KiB. Of its own it would take int23mp's build (the
            # place stages' capture) 64 KiB over the 220 MiB its cut holds.
            NR = fgcap.placeneed_rows(W, H)
            assert len(rec.res['place_need'].data) == 4 * 64 * NR
            NEED_CLEAR = cd(64 * NR, 512) * 512            # vg_clear's words: whole rows of 512, the bitmap's rows and a few more
            if OF in ('lite', 'lite2'):
                assert images[F1[0]]['size'] >= 4 * NEED_CLEAR and images[F1[0]]['sw']
                images.append(dict(images[F1[0]], w=64, h=NR, fmt=FMT_R32UI, size=0, sw=0))
                RES['place_need'], NEED_BUF = len(images) - 1, F1[0]
            else:
                RES['place_need'] = NEED_BUF = IMG(64, NR, FMT_R32UI, lin=True)
                assert images[NEED_BUF]['size'] >= 4 * NEED_CLEAR
        assert (rec.res['output'].w, rec.res['output'].h) == (W, H) and (OF == 'off') == ('optical_flow' not in rec.res)
        assert OF == 'off' or rec.res['optical_flow'].w == FS[0][0]
        (AW, AH), ARECTS = fgcap.atlas_layout(W, H)
        pyr = rec.res['inpainting_pyramid']
        assert pyr.mips == fichain.PYR_MIPS and [(l.shape[1], l.shape[0]) for l in pyr.levels] == [r[2:] for r in ARECTS], 'atlas layout'
        RES['inpainting_pyramid'] = ATLAS = IMG(AW, AH, FMT_RGBA16F)
        DUMMY = IMG(64, 64, FMT_R32UI)                     # vg_clear's third buffer (it zeroes 8 words of it)
        def console(e, cap=0):
            """fichain's dispatch e as a pass of the console: the kernel (its *_atlas variant where the pyramid is bound)
            with the bindings in the order of its json, each the console's image of fichain's resource."""
            kern = perf2_kernel(fgcap.console_kernel(e['name']))
            adaptive_fi = PERF4 and SHARP and LEAN
            if PERF4 and e['label'] == 'fi_interpolate':
                kern += '_p4a' if adaptive_fi else '_p4'
            if adaptive_fi and kern == 'fi_setup':
                kern = 'fi_setup_adaptive'
            j = json.load(open(os.path.join(FSR_DIR, kern + '.json')))
            assert j['bindings'][[b['kind'] for b in j['bindings']].index('uniform')]['bytes'] == 192 and \
                um(kern)['members'] == um('fi_interpolate')['members'], kern     # cbFI as fichain packs it
            used, b_, ncb = set(), [], 0
            for b in j['bindings']:
                if b['kind'] == 'sampler': b_.append(SAMP_EDGE); continue
                if b['kind'] == 'uniform':
                    k = 'cb%d' % ncb; ncb += 1; used.add(k); b_.append(U(SLOT[bytes(e['binds'][k])])); continue
                if b['name'] == 'rw_inpainting_pyramid_atlas':                   # in place of rw_inpainting_pyramid0..12
                    used |= {k for k in e['binds'] if k.startswith('rw_inpainting_pyramid')}; b_.append(S(ATLAS)); continue
                if kern == 'fi_setup_adaptive' and b['name'] == 'r_ui':
                    assert b['kind'] == 'buffer'
                    b_.append(('B', -11))
                    continue
                r = e['binds'][b['name']]; used.add(b['name'])
                if r == 'counters': assert b['kind'] == 'buffer'; b_.append(BUF(COUNTERS)); continue
                if r == 'still_shadow': assert b['kind'] == 'buffer'; b_.append(('B', RES[r])); continue     # FSR_SHADOW=1
                if r == 'hold_gate': assert b['kind'] == 'buffer'; b_.append(('B', HOLD_BUF)); continue      # FSR_HOLD=1
                if r == 'light': assert b['kind'] == 'buffer'; b_.append(('B', LIGHT_BUF)); continue         # FSR_LIGHT=1 (and the mask's with FSR_LIGHTZ=1)
                if r == 'prevz_kept': assert b['kind'] == 'texture'; b_.append(None); continue               # FSR_PREVZ=4, 5: per history variant, below
                assert b['kind'] in ('texture', 'image') and isinstance(r, str), (kern, b['name'], r)
                b_.append(T(RES[r]) if b['kind'] == 'texture' else S(RES[r]))
            assert used == set(e['binds']), (kern, set(e['binds']) - used)
            if None in b_:
                # FSR_PREVZ=4, 5: the mask reads the kept image of the list before, KEPT[(h + 2) % 3] in variant h (prevz_keep's
                # passes below write KEPT[h] after the FSR passes): one pass a history variant (mode 5 + h), as shadow_decide
                assert PREVZH and b_.count(None) == 1, kern
                for h in range(3):
                    FP(kern, e['groups'][0], e['groups'][1], [T(KEPT[(h + 2) % 3]) if q is None else q for q in b_], 5 + h, cap)
                return passes[-1]
            FP(kern, e['groups'][0], e['groups'][1], b_, 2, cap)
            return passes[-1]
        def clears(names):                                 # vg_clear zeroes two buffers of n words, n a multiple of 512
            while names:
                a = names.pop(0)
                if a == 'place_need':                      # FSR_PLACEGATE=1: the bitmap's words alone, in NEED_BUF's memory
                    passes.append(dict(k=K('vg_clear'), gx=cd(512, 8), gy=cd(NEED_CLEAR // 512, 8),
                                       binds=[('B', NEED_BUF), ('B', NEED_BUF), ('B', DUMMY)], mode=2, push=[512, NEED_CLEAR // 512]))
                    continue
                b = names.pop(0) if names and names[0] != 'place_need' and images[RES[names[0]]]['size'] == images[RES[a]]['size'] else a
                n = images[RES[a]]['size'] // 4
                assert n % 512 == 0
                passes.append(dict(k=K('vg_clear'), gx=cd(512, 8), gy=cd(n // 512, 8), binds=[('B', RES[a]), ('B', RES[b]), ('B', DUMMY)],
                                   mode=2, push=[512, n // 512]))
        NEED_EXT = 1
        def shadow_passes(e):
            """FSR_SHADOW=1: fichain's shadow_decide as three passes of the console, one per history variant (mode 5 + h),
            each on that variant's luma pyramid (current) and on the previous frame's levels that shadow_luma made in this
            list (not on the pyramid of the variant before: on the console that was older in 8 of 11 captures of run 65)."""
            j = json.load(open(os.path.join(FSR_DIR, 'shadow_decide.json')))
            assert not j['rejected'] and j['push_bytes'] == 24, (j['rejected'], j['push_bytes'])   # six push dwords, as hud_window
            EXTRA['fsr_shadow_decide'] = (6, [b['vk'] for b in j['bindings']])
            assert e['push'] == [RW, RH, W, H, SGW, SPH], e['push']
            for h in range(3):
                src = dict(luma_cur_4=PYR[h][4], luma_cur_3=PYR[h][3])   # the previous frame's: shadow_luma's, every list
                b_ = []
                for b in j['bindings']:
                    r = e['binds'][b['name']]
                    if b['kind'] == 'buffer': assert r == 'still_shadow'; b_.append(('B', RES[r]))
                    else: assert b['kind'] == 'texture'; b_.append(T(src[r] if r in src else RES[r]))
                assert len(b_) == len(e['binds'])
                passes.append(dict(k=K('fsr_shadow_decide'), gx=e['groups'][0], gy=e['groups'][1], binds=b_, mode=5 + h, push=list(e['push'])))
            return passes[-1]
        def shadow_luma(e):
            """FSR_SHADOW=1: the previous frame's luma levels 3 and 4 from the previous display buffer (shadow_luma.comp),
            in every list (mode 2), after the border repair, as of_prepare_luma and the pyramid made the current ones."""
            j = json.load(open(os.path.join(FSR_DIR, 'shadow_luma.json')))
            assert not j['rejected'] and j['push_bytes'] == 24, (j['rejected'], j['push_bytes'])
            EXTRA['fsr_shadow_luma'] = (6, [b['vk'] for b in j['bindings']])
            assert e['push'] == [W, H, W >> 3, H >> 3, W >> 4, H >> 4], e['push']
            b_ = []
            for b in j['bindings']:
                r = e['binds'][b['name']]
                if b['kind'] == 'texture': assert r == 'prev_color'; b_.append(T(GAME_PREV))
                else: assert b['kind'] == 'image'; b_.append(S(RES[r]))
            passes.append(dict(k=K('fsr_shadow_luma'), gx=e['groups'][0], gy=e['groups'][1], binds=b_, mode=2, push=list(e['push'])))
            return passes[-1]
        def light_pass(e):
            """FSR_LIGHT=1: both frames' light from the display buffers (light.comp), in every list (mode 2), after the border
            repair, before fi_interpolate reads it. FSR_OVCLEAN=1: light_ov, which also reads the saves under LPZ's boxes."""
            j = json.load(open(os.path.join(FSR_DIR, e['name'] + '.json')))
            assert not j['rejected'] and j['push_bytes'] == 24, (j['rejected'], j['push_bytes'])   # six push dwords, as hud_window
            EXTRA['fsr_' + e['name']] = (6, [b['vk'] for b in j['bindings']])
            assert e['push'] == [W, H, LGW, cd(H, 16), LPW, 2], e['push']   # its rows (FSR_LIGHTZ's gate rows follow them)
            b_ = []
            for b in j['bindings']:
                r = e['binds'][b['name']]
                if b['kind'] == 'texture': assert r in ('prev_color', 'cur_color', 'save_ov', 'save_mn'); b_.append(T(RES[r]))
                else: assert b['kind'] == 'buffer' and r == 'light'; b_.append(('B', LIGHT_BUF))
            assert len(b_) == len(e['binds'])
            passes.append(dict(k=K('fsr_' + e['name']), gx=e['groups'][0], gy=e['groups'][1], binds=b_, mode=2, push=list(e['push'])))
            return passes[-1]
        def hud_coarse_pass(e):
            """FSR_HUDCOARSE=1: hud_coarse.comp, in every list (mode 2), after ov_mark marked the kept coverage and before the
            mask writes the gate's bits into the same buffer: the game's HUD layer and the kept coverage as fi_interpolate
            reads them, its bits into the light buffer behind the gate's rows."""
            hc = 'hud_coarse_batch' if PERF2 else 'hud_coarse'                               # FSR_PERF2=1: its fetches batched
            j = json.load(open(os.path.join(FSR_DIR, hc + '.json')))
            assert not j['rejected'] and j['push_bytes'] == 24, (j['rejected'], j['push_bytes'])   # six push dwords, as hud_window
            EXTRA['fsr_' + hc] = (6, [b['vk'] for b in j['bindings']])
            assert e['push'] == [W, H, fichain.hud_coarse_base(W, H, RW, RH), cd(cd(W, 8), 16), cd(W, 8), cd(H, 8)], e['push']
            b_ = []
            for b in j['bindings']:
                r = e['binds'][b['name']]
                if b['kind'] == 'texture': assert r in ('hud_layer', 'hud_prev'); b_.append(T(RES[r]))
                else: assert b['kind'] == 'buffer' and r == 'light'; b_.append(('B', LIGHT_BUF))
            assert len(b_) == len(e['binds'])
            passes.append(dict(k=K('fsr_' + hc), gx=e['groups'][0], gy=e['groups'][1], binds=b_, mode=2, push=list(e['push'])))
            return passes[-1]
        def own_pass(e):
            """A kernel of this directory with six push dwords (FSR_PXLIGHT=1's pxl_mean, pxl_apply), in every list (mode 2):
            its textures and storage images the console's images of fichain's resources (the frames, the output and the HUD
            layer through RES as FSR's passes have them)."""
            name = e['name'] + ('_gate' if PLACEGATE else '_fast' if PERF3 else '') if e['name'].startswith(('pxl_place_mean', 'pxl_place_hud')) \
                or e['name'] == 'pxl_place' else e['name']    # FSR_PERF3=1: pxl_place*_fast; FSR_PLACEGATE=1: pxl_place*_gate
            j = json.load(open(os.path.join(FSR_DIR, name + '.json')))
            assert not j['rejected'] and j['push_bytes'] == 24, (name, j['rejected'], j['push_bytes'])   # six push dwords, as hud_window
            EXTRA['fsr_' + name] = (6, [b['vk'] for b in j['bindings']])
            b_ = []
            for b in j['bindings']:
                r = e['binds'][b['name']]
                if r == 'ui': assert b['kind'] == 'buffer'; b_.append(('B', -11)); continue   # LPZ's UI words (pxl_place: word 2, HDR)
                if r == 'place_need': assert b['kind'] == 'buffer'; b_.append(('B', NEED_BUF)); continue   # FSR_PLACEGATE=1's bitmap
                assert b['kind'] in ('texture', 'image') and isinstance(r, str), (e['name'], b['name'], r)
                b_.append(T(RES[r]) if b['kind'] == 'texture' else S(RES[r]))
            assert len(b_) == len(e['binds']) and len(e['push']) == 6
            passes.append(dict(k=K('fsr_' + name), gx=e['groups'][0], gy=e['groups'][1], binds=b_, mode=2, push=list(e['push'])))
            return passes[-1]
        UI_PASSES, UI_CTL = [], None
        if UIMOTION:
            # FSR_UIMOTION=1: ui_draw adds the list's counters to the copy's control area (uphook.h's FSR_CP_UI, twelve words)
            import re
            uh = open(os.path.join(os.path.dirname(os.path.abspath(FSRT)), 'uphook.h')).read()
            UI_CTL = int(re.search(r'#define\s+FSR_CP_UI\s+(0x[0-9a-fA-F]+)ULL', uh).group(1), 16)
            assert UI_CTL % 16 == 0 and UI_CTL + 4 * (2 + 10) <= 0x10000
        def ui_pass(e):
            """FSR_UIMOTION=1: a pass of tools/fsr/ui_motion.comp, in every list (mode 2): ui_pack, ui_tiles and ui_vote three
            times (two rounds and the element's hold) after hud_coarse (before the mask writes its planes into the same buffer), ui_draw after the place passes and before
            the gate. Its push words are fichain's, which must be the production settings (fichain.UIMOTION), but ui_draw's
            third: the control area's word it adds the counters at (fichain's 'ui_ctl' stands in for it at word 0)."""
            j = json.load(open(os.path.join(FSR_DIR, e['name'] + '.json')))
            assert not j['rejected'] and j['push_bytes'] == 24, (e['name'], j['rejected'], j['push_bytes'])   # six push dwords, as hud_window
            EXTRA['fsr_' + e['name']] = (6, [b['vk'] for b in j['bindings']])
            import uimotion
            L, tail, f32 = uimotion.lay(W, H), fichain.ui_motion_base(W, H, RW, RH), fichain.f32bits
            U = fichain.UIMOTION
            want = {'ui_pack': [W, H, fichain.hud_coarse_base(W, H, RW, RH), cd(cd(W, 8), 16), f32(uimotion.A_T), f32(uimotion.M_T)],
                    'ui_tiles': [W, H, RW | RH << 16, tail, 31, f32(uimotion.LIMIT * uimotion.LIMIT)],     # the hold test's count 0 (bits 8 to 15)
                    'ui_vote1': [W, H, L['t0'], L['t1'], 1 | 8 | 16, tail], 'ui_vote2': [W, H, L['t1'], L['t0'], 1 | 4 | 8 | 16, tail],
                    'ui_hold': [W, H, L['t0'], L['t2'], 2 | 32, tail],
                    'ui_draw': [W, H, 0, U['tn'], U['draw_rules'], f32(uimotion.LAYER_T)]}[e['label']]
            assert list(e['push']) == want and U == dict(tiles_rules=31, votes=2, vote_hold=3, flood=1, hold_max=0, tn=1, draw_rules=3, fi='_uim'), \
                (e['label'], e['push'], want)
            push = list(e['push'])
            if e['label'] == 'ui_draw': push[2] = UI_CTL // 4
            gx, gy = e['groups'][0], e['groups'][1]
            assert (gx, gy) == ((L['pw'], L['ty']) if e['label'] == 'ui_pack' else (L['tx'], L['ty'])), (e['label'], gx, gy)
            b_ = []
            for b in j['bindings']:
                r = e['binds'][b['name']]
                if b['kind'] == 'buffer':
                    assert r in ('light', 'ui_motion', 'ui_ctl'), (e['name'], b['name'], r)
                    b_.append(('B', {'light': LIGHT_BUF, 'ui_motion': UI_IMG, 'ui_ctl': CP_CTL}[r])); continue
                assert b['kind'] in ('texture', 'image') and r in ('hud_layer', 'hud_prev', 'game_vectors', 'cur_color', 'output'), (e['name'], b['name'], r)
                b_.append(T(RES[r]) if b['kind'] == 'texture' else S(RES[r]))
            assert len(b_) == len(e['binds'])
            UI_PASSES.append(len(passes))
            passes.append(dict(k=K('fsr_' + e['name']), gx=gx, gy=gy, binds=b_, mode=2, push=push))
            return passes[-1]
        if PREVZH:                                         # FSR_PREVZ=4, 5: the kept images exist before the mask that reads them
            KW, KH = cd(RW, 2), cd(RH, 2)
            KEPT = [IMG(KW, KH, FMT_RGBA16F) for _ in range(3)]
        MVCHECK_INFO = None
        if MVCHECK:
            # FSR_MVCHECK=1: one pass before FSR's first (fi_reconstruct_and_dilate reads the copy through its alias), on copy
            # image 0 itself, bound raw as a storage buffer (the RG16F texels' bits, as vg_clear binds it at the list's end): a
            # grid of one texel in MV_STEP x MV_STEP, MV_GROUPS groups of 256 threads, each group's count of invalid samples
            # into its word at FSR_CP_MVCHECK. It writes nothing FSR's passes read; the gate reads the words after them. The
            # words' place, their number and the threshold are constants in gate_copy.comp (GATE_MVCHECK): checked here.
            import re
            uh = open(os.path.join(os.path.dirname(os.path.abspath(FSRT)), 'uphook.h')).read()
            mcp = {k: int(v, 0) for k, v in re.findall(r'#define\s+(FSR_CP_\w+)\s+(0x[0-9a-fA-F]+|\d+)(?:ULL|u)?\b', uh)}
            MV_STEP, MV_GROUPS, MV_LIMIT = 8, mcp['FSR_CP_MVGROUPS'], 4000.0
            MV_GW, MV_GH = RW // MV_STEP, RH // MV_STEP   # 288 x 162 at 2304 x 1296 (240 x 135 at 1920 x 1080): the cells' centres inside the image
            MV_SAMPLES = MV_GW * MV_GH
            # ps5-mvfg's threshold, 64 of the 320 x 180 cells fi_mv_prep.comp counts, as the same part of the screen here
            MV_MIN = round(64 * MV_SAMPLES / (320 * 180))
            assert MV_SAMPLES < 1 << 16, 'mv_check.comp: a half of a word holds the count'
            gsrc = open(os.path.join(os.path.dirname(os.path.abspath(FSRT)), 'gate_copy.comp')).read()
            gm = re.search(r'const uint MV = (\d+)u, MV_GROUPS = (\d+)u;.*\n.*const uint MV_MIN = MV_MIN_N;.*\n.*const uint MV_TAG = (0x[0-9a-f]+)u;', gsrc)
            assert gm and (int(gm.group(1)), int(gm.group(2)), int(gm.group(3), 16)) == (mcp['FSR_CP_MVCHECK'] // 4, MV_GROUPS, mcp['FSR_CP_MVTAG']), \
                ('gate_copy.comp (GATE_MVCHECK) has other constants than uphook.h', gm and gm.groups())
            # the threshold is the gate kernel's: the source's default (2304 x 1296), or the one build.py's variant defines
            import build
            GATE_MV_K = ('gate_copy_cut_mv' if CUT else 'gate_copy_mv') + ('_r%d' % RES_PCT if RES_PCT != 60 else '')
            dflt = re.search(r'#ifndef MV_MIN_N.*\n#define MV_MIN_N (\d+)u', gsrc)
            kmin = [int(d[len('-DMV_MIN_N='):-1]) for d in build.HC_VARIANTS[GATE_MV_K][1] if d.startswith('-DMV_MIN_N=')] or [int(dflt.group(1))]
            assert kmin == [MV_MIN], ('%s has another threshold than this grid needs' % GATE_MV_K, kmin, MV_MIN)
            mj = json.load(open(os.path.join(FSR_DIR, 'mv_check.json')))
            assert not mj['rejected'] and mj['push_bytes'] == 24 and [b['kind'] for b in mj['bindings']] == ['buffer', 'buffer'] and \
                mj['local_size'] == [256, 1, 1], (mj['rejected'], mj['push_bytes'], mj['local_size'])
            EXTRA['fsr_mv_check'] = (6, [b['vk'] for b in mj['bindings']])
            cpi = images[CP_IMG[0]]
            assert cpi['sw'] == 0 and (cpi['w'], cpi['h']) == (RW, RH) and BPP[cpi['fmt']] == 4, 'copy image 0: linear, one dword a texel'
            MV_PASS = len(passes)
            passes.append(dict(k=K('fsr_mv_check'), gx=MV_GROUPS, gy=1, binds=[('B', CP_IMG[0]), ('B', CP_CTL)], mode=2,
                               push=[MV_GW | MV_GH << 16, cpi['w'], MV_STEP, MV_GROUPS, mcp['FSR_CP_MVCHECK'] // 4,
                                     struct.unpack('<I', struct.pack('<f', MV_LIMIT * MV_LIMIT))[0]]))
            MVCHECK_INFO = dict(pass_index=MV_PASS, kernel='mv_check', words=mcp['FSR_CP_MVCHECK'], groups=MV_GROUPS, grid=[MV_GW, MV_GH],
                                step=MV_STEP, samples=MV_SAMPLES, min=MV_MIN, limit=MV_LIMIT, marker='0xf0e2f0e2, (-10000, -10000): not counted',
                                word='NaN or Inf | longer than the limit << 16', counters=dict(invalid=3, largest=4, split=5), tag=mcp['FSR_CP_MVTAG'])
        def sharpen():
            # The pair capture needs no mask after inpainting. Its R8 allocation
            # can hold the R8_UINT filter deltas until the next fi_interpolate
            # overwrites every mask pixel, even if the light passes are skipped.
            if capenv == 'pair':
                mask = images[RES['inpainting_mask']]
                assert (mask['w'], mask['h'], mask['fmt'], mask['sw']) == (W, H, FMT_R8, 27)
                scratch = len(images)
                images.append(dict(mask, fmt=FMT_R8UI, size=0))
            else:
                scratch = IMG(W, H, FMT_R8UI)
            def add(name, push, **resources):
                with open(os.path.join(FSR_DIR, name + '.json')) as f:
                    j = json.load(f)
                assert not j['rejected'] and j['push_bytes'] == len(push) * 4, (name, j['rejected'], j['push_bytes'])
                sid = 'fsr_' + name
                EXTRA[sid] = (len(push), [b['vk'] for b in j['bindings']])
                binds = [resources[b['name']] for b in j['bindings']]
                passes.append(dict(k=K(sid), gx=cd(W, 8), gy=cd(H, 8), binds=binds, mode=2, push=push))
            add('sharpen', [W, H, fichain.hud_coarse_base(W, H, RW, RH), cd(cd(W, 8), 16), RW, RH],
                ui=('B', -11), src=T(GAME_GEN), rw_correction=S(scratch), coarse=('B', LIGHT_BUF),
                prev_color=T(GAME_PREV), cur_color=T(GAME_CUR), linear_edge=SAMP_EDGE,
                field_x=T(RES['game_motion_vector_field_x']), field_y=T(RES['game_motion_vector_field_y']),
                visibility=T(RES['disocclusion_mask']), hud_layer=T(RES['hud_layer']))
            add('sharp_apply', [W, H], ui=('B', -11), correction=T(scratch), rw_output=S(GAME_GEN))
            info = dict(scratch=scratch, passes=[len(passes) - 2, len(passes) - 1])
            if capenv == 'pair':
                info['alias_of'] = RES['inpainting_mask']
            return info
        pending, BY_LABEL = [], {}
        lean_passes = [[], []]
        for e in rec.passes:
            if e['name'] == 'clear':
                assert e['value'] == 0, 'vg_clear clears to 0; %s is cleared to %#x' % (e['resource'], e['value'])
                pending.append(e['resource']); continue
            if SHARP and e['label'] == 'ui_draw':
                assert not pending
                SHARP_INFO = sharpen()
            first = len(passes)
            clears(pending)
            BY_LABEL[e['label']] = (e, shadow_passes(e) if e['name'] == 'shadow_decide' else shadow_luma(e) if e['name'] == 'shadow_luma'
                                    else light_pass(e) if e['name'] in ('light', 'light_ov') else hud_coarse_pass(e) if e['name'] == 'hud_coarse'
                                    else own_pass(e) if e['name'].startswith('pxl_') else ui_pass(e) if e['name'].startswith('ui_') else console(e))
            if LEAN and e['label'].startswith('pxl_'):
                lean_passes[int(e['label'].startswith('pxl_place'))].extend(range(first, len(passes)))
        assert not pending
        if LEAN:
            assert [len(p) for p in lean_passes] == [3 if PXSPLIT else 2, 4 if PLACEGATE else 2]
            assert lean_passes[0][-1] + 1 == lean_passes[1][0]
            if SHARP:
                assert SHARP_INFO['passes'][0] > lean_passes[-1][-1]
                lean_passes.append(SHARP_INFO['passes'])  # third span is independently selected per frame
            for group in lean_passes:
                assert group == list(range(group[0], group[-1] + 1))
                assert all(passes[i]['mode'] == 2 and not passes[i].get('cap') and
                           passes[i]['push'][0] >> 16 != 0xEEEE for i in group)
            with open(os.path.join(OUT_DIR, 'fsr_lean.h'), 'w') as f:
                f.write('/* written by tools/fsr/sequence.py: first and last pass of each switch */\n'
                        '#define FSR_SEQ_LEAN 1\n'
                        '#define FSR_LEAN_MAX_PASSES %d\n'
                        'static const uint32_t FSR_LEAN_PASSES[][2] = {%s};\n' %
                        (max(map(len, lean_passes)), ', '.join('{%d, %d}' % (g[0], g[-1]) for g in lean_passes)))
        CHAIN = [dict(kernel=kernels[q['k']]['sid'], groups=[q['gx'], q['gy']]) for q in passes if q['mode'] == 2]
        COPYINFO = None
        if HOOK == 'copy':
            # FSR_HOOK=copy (tools/fsr/stream-measure.md, step 3): the game's motion vectors copied right after its
            # upscaler call, in the worker's command buffer, by words the injector prepares (tools/fsr/upinject.h). They
            # need the copy images (copy_images: append n writes n % 2), a control area (records, clocks, tags, saved
            # registers, the prepared words: the FSR_CP_* layout of uphook.h) and the copy pass for each image: mode 11,
            # never in LPZ's lists, only there for its descriptor table (the game's texture as handed to the upscaler, -44,
            # into the image).
            # FSR_MV=copy (step 4): one copy image, which every append writes (the records, tags and saves stay per slot
            # n % 2; both slots' blocks use the one pass and its table), and FSR's passes read it through its RG16F alias.
            # Zero at upload (the injector writes it: lsfg_upload), so FSR sees no game motion until the first copy.
            if not FEED: CP_IMG, CP_CTL, CP_ALIAS = copy_images()
            CP_PASS = []
            for img in CP_IMG:
                CP_PASS.append(len(passes))
                passes.append(dict(k=K('rawmvf'), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(-44), S(img)], mode=11, push=[RW, RH]))
            slots = (CP_IMG * 2)[:2], (CP_PASS * 2)[:2]
            with open(os.path.join(OUT_DIR, 'fsr_copy.h'), 'w') as f:
                f.write('/* written by tools/fsr/sequence.py for FSR_HOOK=copy: where the copy lives in the FT sequence */\n#pragma once\n'
                        '#define FSR_CP_IMG0 %d\n#define FSR_CP_IMG1 %d\n#define FSR_CP_CTL_IMG %d\n#define FSR_CP_PASS0 %d\n#define FSR_CP_PASS1 %d\n'
                        '#define FSR_CP_W %d\n#define FSR_CP_H %d\n' % (slots[0][0], slots[0][1], CP_CTL, slots[1][0], slots[1][1], RW, RH))
                if FEED: f.write('/* FSR_MV=copy: FSR\'s passes read copy image 0 through its RG16F alias, image %d */\n'
                                 '#define FSR_CP_FEED 1\n#define FSR_CP_ALIAS %d\n' % (CP_ALIAS, CP_ALIAS))
                if CLEAR: f.write('/* the list clears the copy image after its last reader and records the tags around the clear */\n'
                                  '#define FSR_CP_CLEAR 1\n')
                if SELFARM: f.write('/* the injector arms the copy by itself (fsr_copy_tick in upinject.h) */\n#define FSR_CP_SELFARM 1\n')
                if INSET: f.write('/* FSR_INSET=%d: FSR\'s colour and interpolation rects inset by %d texels */\n#define FSR_SEQ_INSET %d\n' % (INSET, INSET, INSET))
                if DM: f.write('/* FSR_DM=1: fi_disocclusion_mask tests the half vector (ffx-dm.patch) */\n#define FSR_SEQ_DM 1\n')
                if SIL: f.write('/* FSR_SIL=1: fi_disocclusion_mask takes a depth estimate from the field entry where none (ffx-sil.patch) */\n#define FSR_SEQ_SIL 1\n')
                if STILL and not STILL2: f.write('/* FSR_STILL=1: fi_disocclusion_mask rejects the previous frame on a still occluder (ffx-still.patch) */\n#define FSR_SEQ_STILL 1\n')
                if STILL2: f.write('/* FSR_STILL=2: the still occluder told by the projection on the texel\'s motion (ffx-still2.patch) */\n#define FSR_SEQ_STILL 2\n')
                if HOLD: f.write('/* FSR_HOLD=1: the per-pixel hold of still content under moving vectors (ffx-hold.patch) */\n#define FSR_SEQ_HOLD 1\n')
                if SHADE: f.write('/* FSR_SHADE=1: a one-sided sample takes the shading of what stands still on screen (ffx-shade.patch) */\n#define FSR_SEQ_SHADE 1\n')
                if LIGHT: f.write('/* FSR_LIGHT=1: a sample takes the light of the place where the light stands still on screen (light.comp, ffx-light.patch) */\n#define FSR_SEQ_LIGHT 1\n')
                if LIGHTZ: f.write('/* FSR_LIGHTZ=1: FSR_LIGHT\'s rule gated by depth and by light that moves with the vectors (ffx-lightz.patch) */\n#define FSR_SEQ_LIGHTZ 1\n')
                if SLIDE: f.write('/* FSR_SLIDE=1: FSR_LIGHT\'s stillness with a small slide of the still light (ffx-slide.patch) */\n#define FSR_SEQ_SLIDE 1\n')
                if STILLFIELD: f.write('/* FSR_STILLFIELD=1: a thing standing still on screen kept in the game vector field (ffx-stillfield.patch) */\n#define FSR_SEQ_STILLFIELD 1\n')
                if STILLLAND: f.write('/* FSR_STILLLAND=%d: and where its own half vector lands, a relative colour test (ffx-stillland.patch) */\n#define FSR_SEQ_STILLLAND %d\n' % (STILLLAND, STILLLAND))
                if STRADDLE == 1: f.write('/* FSR_STRADDLE=1: the light rule\'s straddle term, gated by the mask\'s second bit plane (ffx-straddle.patch) */\n#define FSR_SEQ_STRADDLE 1\n')
                if STRADDLE == 2: f.write('/* FSR_STRADDLE=2: and its moved test on the larger side (ffx-straddle.patch, notch3\'s mxa) */\n#define FSR_SEQ_STRADDLE 2\n')
                if PXLIGHT: f.write('/* FSR_PXLIGHT=1: the light of the place per pixel after fi_inpainting (pxl_mean.comp, pxl_apply.comp) */\n#define FSR_SEQ_PXLIGHT 1\n')
                if PXBAND: f.write('/* FSR_PXBAND=1: and its band rule where one sample lies off screen (pxl_apply.comp, PXL_BAND) */\n#define FSR_SEQ_PXBAND 1\n')
                if PXSPLIT: f.write('/* FSR_PXSPLIT=1: pxl_apply_band as two passes, the step rule and the band rule (pxl_apply.comp, PXL_BAND_ONLY) */\n#define FSR_SEQ_PXSPLIT 1\n')
                if HUDCOARSE: f.write('/* FSR_HUDCOARSE=1: fi_interpolate\'s HUD tests behind hud_coarse.comp\'s bits (ffx-hudcoarse.patch) */\n#define FSR_SEQ_HUDCOARSE 1\n')
                if UIMOTION: f.write('/* FSR_UIMOTION=1: world-anchored UI moves with the world (ui_motion.comp, ffx-uimotion.patch); ui_draw counts at FSR_CP_UI */\n'
                                     '#define FSR_SEQ_UIMOTION 1\n')
                if LIGHTMV: f.write('/* FSR_LIGHTMV=1: the slide and pxl_apply\'s step rule ramped in with the pixel\'s own motion (ffx-lightmv.patch, PXL_MV) */\n#define FSR_SEQ_LIGHTMV 1\n')
                if PERF2: f.write('/* FSR_PERF2=1: the same bits for less work (ffx-msad.patch, ffx-nodist.patch, hud_coarse_batch) */\n#define FSR_SEQ_PERF2 1\n')
                if PERF3: f.write('/* FSR_PERF3=1: the same bits for less work in the place passes (pxl_place*_fast, PLACE_FAST) */\n#define FSR_SEQ_PERF3 1\n')
                if PERF4: f.write('/* FSR_PERF4=1: batched interpolation, with optional adaptive colour lookup in Ultra (ffx-perf4.patch) */\n#define FSR_SEQ_PERF4 1\n')
                if PLACEGATE: f.write('/* FSR_PLACEGATE=1: the place passes only in the blocks the apply reads (pxl_place_need, pxl_place*_gate) */\n#define FSR_SEQ_PLACEGATE 1\n')
                if EDGEFIELD: f.write('/* FSR_EDGEFIELD=1: the game vector field continued past the edge the picture leaves through (ffx-edgefield.patch) */\n#define FSR_SEQ_EDGEFIELD 1\n')
                if EDGE: f.write('/* FSR_EDGE=1: fi_interpolate leaves the frames\' outermost %d rows and columns out */\n#define FSR_SEQ_EDGE %d\n' % (2, 2))
                if BORDER: f.write('/* FSR_BORDER=repair: the game frames\' outermost 2 rows and columns replaced by the third */\n#define FSR_SEQ_BORDER 1\n')
                if OF == 'lite': f.write('/* FSR_OF=lite: the optical flow without level 0\'s search and filter */\n#define FSR_SEQ_OF_LITE 1\n')
                if OF == 'lite2': f.write('/* FSR_OF=lite2: the optical flow without level 0\'s and level 1\'s search and filter */\n#define FSR_SEQ_OF_LITE2 1\n')
                if OF == 'off': f.write('/* FSR_OF=off: no optical flow and no fi_optical_flow_vector_field */\n#define FSR_SEQ_OF_OFF 1\n')
                if HUDPREV: f.write('/* FSR_HUDPREV=1: the previous frame\'s HUD coverage kept (hud_keep.comp, ffx-hudprev.patch) */\n#define FSR_SEQ_HUDPREV 1\n')
                if HUDFALL: f.write('/* FSR_HUDFALL=1: the current pixel where one frame is on the HUD, the other off screen (ffx-hudfall.patch) */\n#define FSR_SEQ_HUDFALL 1\n')
                if SHADOW: f.write('/* FSR_SHADOW=1: still content under moving vectors decided per block (shadow_decide.comp, ffx-shadow.patch) */\n#define FSR_SEQ_SHADOW 1\n')
                if OVCLEAN: f.write('/* FSR_OVCLEAN=1: the previous frame on screen not written; LPZ\'s box marked in the kept HUD coverage (ov_mark.comp) */\n#define FSR_SEQ_OVCLEAN 1\n')
                if PLACE: f.write('/* FSR_PLACE=1: the light of the place below a still vehicle (pxl_place.comp) */\n#define FSR_SEQ_PLACE 1\n')
            COPYINFO = dict(images=CP_IMG, control=CP_CTL, passes=CP_PASS, size=[RW, RH])
            if FEED: COPYINFO.update(feed=True, alias=CP_ALIAS, fed='game_vectors', flip=None if PREVZH else 'flip_vectors')
        GATE_PASS = None
        if GATE:
            # FSR_GATE=1: a list that finds no copy newer than the list before (tools/fsr/gate_copy.comp says how it tells)
            # shows the current frame instead of FSR's picture on zero vectors. One pass of every list, after FSR's last
            # write of the generated frame (fi_inpainting) and before the capture section, whose first pass begins after
            # it: the injector puts a NOP over the whole section in a list without a capture (mh_live), and a pause-menu
            # capture shows what the gate did. It reads the copy's tags and FSR_CP_CLEARED and counts at FSR_CP_GATE,
            # where uphook.h puts them; the stale lists' clear and the tags after it (lsfg_build.h) stay last in the list.
            # No image of its own.
            import re
            uh = open(os.path.join(os.path.dirname(os.path.abspath(FSRT)), 'uphook.h')).read()
            cp = {k: int(v, 0) for k, v in re.findall(r'#define\s+(FSR_CP_\w+)\s+(0x[0-9a-fA-F]+|\d+)(?:ULL|u)?\b', uh)}
            assert 'struct fsr_cp_gpu { uint64_t c0, c1, tag; uint32_t sync, pad[9]; }' in uh and cp['FSR_CP_NSLOT'] == 2, \
                'gate_copy.comp reads two slots\' tags at +16 of 64-byte records (uphook.h changed)'
            # FSR_CUT=1: gate_copy.comp built with GATE_CUT also reads the newest copy's record (struct fsr_cp_rec), from
            # FSR_CP_REC on, 16 dwords each, 32 of them, the reset byte in dword 11 (pad[0] at +40): constants in the kernel
            assert not CUT or (cp['FSR_CP_REC'] == 0 and cp['FSR_CP_NREC'] == 32 and re.search(
                r'struct fsr_cp_rec \{[^}]*uint32_t n, hist;[^}]*uint64_t flips, ctx, up;[^}]*uint32_t at, flags;[^}]*uint64_t pad\[3\];', uh)), \
                'gate_copy.comp (GATE_CUT) reads record n % 32 at FSR_CP_REC + 64 n, its pad[0] at +40 (uphook.h changed)'
            GATE_K = ('gate_copy_cut' if CUT else 'gate_copy') + ('_mv' if MVCHECK else '')   # FSR_MVCHECK=1: GATE_MVCHECK too
            if MVCHECK: GATE_K = GATE_MV_K                                                    # and the resolution-specific threshold
            gj = json.load(open(os.path.join(FSR_DIR, GATE_K + '.json')))
            assert not gj['rejected'] and gj['push_bytes'] == 24 and [b['kind'] for b in gj['bindings']] == ['texture', 'image', 'buffer'], (gj['rejected'], gj['push_bytes'])
            EXTRA['fsr_' + GATE_K] = (6, [b['vk'] for b in gj['bindings']])
            GATE_PASS = len(passes)
            passes.append(dict(k=K('fsr_' + GATE_K), gx=cd(W, 32), gy=cd(H, 32), binds=[T(GAME_CUR), S(GAME_GEN), ('B', CP_CTL)], mode=2,
                               push=[W | H << 16, (cp['FSR_CP_GPU'] + 16) // 4, 64 // 4, cp['FSR_CP_CLEARED'] // 4, cp['FSR_CP_GATE'] // 4, cp['FSR_CP_TAG']]))
            with open(os.path.join(OUT_DIR, 'fsr_copy.h'), 'a') as f:
                f.write('/* FSR_GATE=1: a list without a fresh copy shows the current frame (gate_copy.comp, pass %d) */\n'
                        '#define FSR_SEQ_GATE 1\n' % GATE_PASS)
                if CUT: f.write('/* FSR_CUT=1: and so does a list whose newest copy is of a camera cut (gate_copy_cut, the routine\'s record) */\n'
                                '#define FSR_SEQ_CUT 1\n')
                if MVCHECK: f.write('/* FSR_MVCHECK=1: and so does a list whose copy holds invalid vectors (mv_check.comp, pass %d; %s) */\n'
                                    '#define FSR_SEQ_MVCHECK 1\n#define FSR_MV_MIN %du\n#define FSR_MV_SAMPLES %du\n' % (MV_PASS, GATE_K, MV_MIN, MV_SAMPLES))
        # FSR_CAP=pair (stream-measure.md, "Which frames the history variants pair (d1)"): a list number kept on the GPU
        # (tools/fsr/pair_stamp.comp), one pass a history variant after its FSR passes, before the capture section: it
        # stamps PYR[h] with the list's number and records how many lists old the pyramid this list's flow reads as the
        # previous frame's is. Twelve dwords of state in a constant slot (a storage buffer, as FSR's counters), the ring of
        # the last 64 lists in a linear image (stores only). The capture below copies the ring and the pyramids.
        PAIR = 'pair' in (os.environ.get('FSR_CAP') or '').split(',')
        PREVZCAP = 'prevz' in (os.environ.get('FSR_CAP') or '').split(',')
        assert not PREVZCAP or PREVZ, 'FSR_CAP=prevz needs FSR_PREVZ=1'
        if PAIR or PREVZ:                                  # FSR_PREVZ=1 needs the stamp too: its tags say which list kept what
            assert HOOK == 'copy' and OF != 'off', 'FSR_CAP=pair and FSR_PREVZ=1 need FSR_HOOK=copy (fsr_copy.h names the slot) and the optical flow'
            pj = json.load(open(os.path.join(FSR_DIR, 'pair_stamp.json')))
            assert not pj['rejected'] and pj['push_bytes'] == 24 and [b['kind'] for b in pj['bindings']] == ['buffer', 'buffer'], (pj['rejected'], pj['push_bytes'])
            EXTRA['fsr_pair_stamp'] = (6, [b['vk'] for b in pj['bindings']])
            PAIR_RN, PAIR_RW, PAIR_TAG = 64, 4, 0x5052
            PAIR_SLOT = put(struct.pack('<12I', 0, 0, 0, 0, 3, 0, 0, 0, 0, 0, 0, 0))      # h of the last list: 3, none yet
            PAIR_RING = named(IMG(PAIR_RN * PAIR_RW, 2, FMT_R32UI, lin=True), 'pair_ring_live', kind='pair_ring')
            PAIR_PASSES = []
            for h in range(3):
                PAIR_PASSES.append(len(passes))
                passes.append(dict(k=K('fsr_pair_stamp'), gx=1, gy=1, binds=[BUF(PAIR_SLOT), ('B', PAIR_RING)], mode=5 + h,
                                   push=[h, 3, PAIR_RN, PAIR_RW, 1, PAIR_TAG]))
            with open(os.path.join(OUT_DIR, 'fsr_copy.h'), 'a') as f:
                f.write('/* FSR_CAP=pair: the list stamp\'s state (12 dwords) in this constant slot, its ring in this image */\n'
                        '#define FSR_PAIR_SLOT %d\n#define FSR_PAIR_RING %d\n' % (PAIR_SLOT, PAIR_RING))
        if PREVZ:
            with open(os.path.join(OUT_DIR, 'fsr_copy.h'), 'a') as f:
                f.write('/* FSR_PREVZ=1: the dilated depth and vectors kept for the next list (prevz_keep.comp); 4: and the mask\'s velocity test on them */\n'
                        '#define FSR_SEQ_PREVZ %d\n' % {None: 1, 'h': 4, 'v': 5, 'k': 6}[PREVZH])
            # FSR_PREVZ=1 (stream-measure.md, "The previous frame's depth and vectors kept (FSR_PREVZ)"): per history variant
            # an RGBA16F image at half the render size (tools/fsr/prevz_keep.comp: the nearest of 2 x 2 dilated texels' vector
            # in UV, its depth, the farthest depth), written by variant h after its FSR passes: the next list (variant h + 1)
            # finds this list's as KEPT[(h + 1 + 2) % 3]. Its tag is the stamp's tag of PYR[h] (the same list). Nothing of
            # FSR's reads it yet.
            kj = json.load(open(os.path.join(FSR_DIR, 'prevz_keep.json')))
            assert not kj['rejected'] and kj['push_bytes'] == 24 and [b['kind'] for b in kj['bindings']] == ['texture', 'texture', 'image'], (kj['rejected'], kj['push_bytes'])
            EXTRA['fsr_prevz_keep'] = (6, [b['vk'] for b in kj['bindings']])
            if not PREVZH:
                KW, KH = cd(RW, 2), cd(RH, 2)
                KEPT = [IMG(KW, KH, FMT_RGBA16F) for _ in range(3)]
            PREVZ_PASSES = []
            for h in range(3):
                PREVZ_PASSES.append(len(passes))
                passes.append(dict(k=K('fsr_prevz_keep'), gx=cd(KW, 8), gy=cd(KH, 4), binds=[T(RES['dilated_depth']), T(RES['dilated_motion_vectors']), S(KEPT[h])],
                                   mode=5 + h, push=[RW, RH, KW, KH, 2, 2]))
        # The capture: FSR_CAP's stages, every item they read or write (tools/fsr/fgcap.py plan), copied into linear
        # images at the end of the frame's FSR passes; the section runs in the capture frame only.
        # FSR_HUD=layer: FSR_CAP=hud (its default), the HUD capture below and no stage of fgcap's
        stages = os.environ.get('FSR_CAP') or ('hud' if HUD else 'dilate,gfield' if HOOK == 'copy' else 'all')   # copy: the vectors and frames, little else
        HUDCAP = stages == 'hud'
        SCREENCAP = stages == 'screen'                    # the whole screen at every second pixel (check-screen.py)
        assert not HUDCAP or HUD, 'FSR_CAP=hud needs FSR_HUD=layer'
        assert not SCREENCAP or HUD, 'FSR_CAP=screen needs FSR_HUD=layer'
        stages = [] if HUDCAP or SCREENCAP else fgcap.stages_of(OF, SHADOW, HOLD, LIGHT, LIGHTZ, PXLIGHT, PLACE, PLACEGATE, STRADDLE) if stages == 'all' else stages.split(',')
        stages = [s for s in stages if s not in ('pair', 'prevz', 'ui')]   # FSR_CAP=pair, prevz, ui: this file's own, not fgcap's
        UICAP = 'ui' in (os.environ.get('FSR_CAP') or '').split(',')
        assert not UICAP or UIMOTION, 'FSR_CAP=ui needs FSR_UIMOTION=1'
        STG = fgcap.stage_table(STILL, SHADOW, HOLD, LIGHT, LIGHTZ, PXLIGHT, PLACE, PLACEGATE, STRADDLE)
        assert set(stages) <= set(STG), 'FSR_CAP: unknown stage %s' % ', '.join(set(stages) - set(STG))
        assert set(stages) <= set(fgcap.stages_of(OF, SHADOW, HOLD, LIGHT, LIGHTZ, PXLIGHT, PLACE, PLACEGATE, STRADDLE)), 'FSR_CAP: FSR_OF=%s runs no fi_optical_flow_vector_field (stage ofield)' % OF
        win = os.environ.get('FSR_WIN') or '640x400'
        window = None if win == 'full' else tuple(int(x) for x in win.split('x'))
        if os.environ.get('FSR_WINY'):                    # the window's top at this render row (default: centred)
            assert window is not None, 'FSR_WINY needs a window (FSR_WIN not full)'
            window = window + (int(os.environ['FSR_WINY']),)
        if os.environ.get('FSR_WINX'):                    # the window's left at this render column (default: centred)
            assert window is not None, 'FSR_WINX needs a window (FSR_WIN not full)'
            window = window + ((None,) if len(window) == 2 else ()) + (int(os.environ['FSR_WINX']),)
        items = fgcap.plan(W, H, RW, RH, stages, window, OF, STILLARG, SHADOW, HOLD, LIGHT, LIGHTZ, PXLIGHT, PLACE, PLACEGATE, STRADDLE)
        before = sum(im['size'] for im in images)
        CAP, CAPS = [], {}
        for it in items:
            for part, x, y, w, h in it['parts']:
                fmt = FMT[it['fmt']]
                img = IMG(w, h, lin=True) if it['fmt'].startswith('raw') else LIN(w, h, fmt)
                CAPS[(it['name'], part)] = named(img, it['name'] if part == 'all' else '%s.%s' % (it['name'], part), w, h, x=x, y=y,
                                                 item=it['name'], part=part, resource=it['resource'], space=it['space'], kind=it['fmt'],
                                                 producer=it['producer'], consumers=it['consumers'])
                if it['fmt'].startswith('raw'): CAP.append(img)     # bit containers: they stay 8-bit in HDR
        def copy(name, src):
            for part, x, y, w, h in [p for it in items if it['name'] == name for p in it['parts']]:
                PB(x, y, 0, 0, w, h, src, CAPS[(name, part)]); passes[-1]['cap'] = 1
        have = [it['name'] for it in items]
        if HUDCAP:
            # The HUD capture (tools/fsr/check-hud.py): the game's vectors as FSR read them and its depth, whole, as fgcap's
            # items; and a window flush with the display's top right edge (where this game's money display is) of the
            # previous and the current frame, the generated frame as written (after inpainting) and the HUD layer. The
            # three frames are copies of display buffers, not capture images, so in HDR they keep the display's 10-bit
            # words; the HUD layer is read by hud_window (tools/fsr/hud_window.comp: texelFetch through the game's
            # descriptor, alpha included) into a capture image, which stays RGBA8 in HDR. The window is as high as the
            # 220 MiB below allows, at most 1024 rows, in steps of 64. No flip_vectors (check-copy.py cannot judge this).
            items = [dict(name=n, resource=r, space='render', fmt=k, how='full', parts=[('all', 0, 0, RW, RH)], producer='game', consumers=[])
                     for n, r, k in (('game_vectors', 'game_vectors', 'raw_mv'), ('game_depth', 'game_depth', 'raw_depth'))]
            for it in items:
                img = IMG(RW, RH, lin=True)
                CAPS[(it['name'], 'all')] = named(img, it['name'], RW, RH, x=0, y=0, item=it['name'], part='all', resource=it['resource'],
                                                  space='render', kind=it['fmt'], producer='game', consumers=[])
                CAP.append(img)
            have = [it['name'] for it in items]
            HW = 1536
            room = (220 << 20) - sum(im['size'] for im in images)
            HH = min(1024, room // (4 * HW * 4) // 64 * 64)
            assert HH >= 512, 'FSR_HUD=layer: no room for the capture window (%d rows)%s' % (HH, ': FSR_PREVZ=1 takes 17 MiB, choose FSR_CAP (e.g. pair,prevz)' if PREVZ else '')
            HX, HY = W - HW, 0
            for src, nm in ((GAME_PREV, 'previous'), (GAME_CUR, 'current'), (GAME_GEN, 'output')):
                PB(HX, HY, 0, 0, HW, HH, src, named(IMG(HW, HH, lin=True), nm, x=HX, y=HY, space='display', kind='frame')); passes[-1]['cap'] = 1
            C_HUD = named(IMG(HW, HH, lin=True), 'hud_layer', x=HX, y=HY, space='display', kind='rgba8', resource=-22)
            hw = json.load(open(os.path.join(FSR_DIR, 'hud_window.json')))
            # boxcopy's six push dwords (hud_window.comp says why six)
            assert not hw['rejected'] and hw['push_bytes'] == 24, (hw['rejected'], hw['push_bytes'])
            EXTRA['fsr_hud_window'] = (6, [b['vk'] for b in hw['bindings']])
            passes.append(dict(k=K('fsr_hud_window'), gx=cd(HW, 8), gy=cd(HH, 8), binds=[T(-22), S(C_HUD)], mode=2, push=[HX, HY, 0, 0, HW, HH], cap=1))
            CAP.append(C_HUD)
        if SCREENCAP:
            # The screen capture (tools/fsr/check-screen.py): what the HUD capture holds, over the whole screen at every
            # second pixel and without the game's depth (the 220 MiB below leave no room for it). The game's vectors as FSR
            # read them, whole; texel (2x, 2y) of the previous, the current and the generated frame (after inpainting) and
            # of the HUD layer, 1920x1080 each, point sampled by screen_step (tools/fsr/screen_step.comp: texelFetch, no
            # filter). The three frames are read through the display buffers' descriptors (g_disp_fmt) and stored into
            # images that are not capture images, so in HDR both sides are 2_10_10_10 and each word is the display's
            # own; the layer goes into a capture image (RGBA8 in HDR as well), as with FSR_CAP=hud.
            items = [dict(name='game_vectors', resource='game_vectors', space='render', fmt='raw_mv', how='full', parts=[('all', 0, 0, RW, RH)],
                          producer='game', consumers=[])]
            img = IMG(RW, RH, lin=True)
            CAPS[('game_vectors', 'all')] = named(img, 'game_vectors', RW, RH, x=0, y=0, item='game_vectors', part='all', resource='game_vectors',
                                                 space='render', kind='raw_mv', producer='game', consumers=[])
            CAP.append(img)
            have = ['game_vectors']
            STEP = 2
            SW, SH = cd(W, STEP), cd(H, STEP)
            ss = json.load(open(os.path.join(FSR_DIR, 'screen_step.json')))
            # boxcopy's six push dwords (screen_step.comp and hud_window.comp say why six)
            assert not ss['rejected'] and ss['push_bytes'] == 24, (ss['rejected'], ss['push_bytes'])
            EXTRA['fsr_screen_step'] = (6, [b['vk'] for b in ss['bindings']])
            for src, nm, kind in ((GAME_PREV, 'previous', 'frame'), (GAME_CUR, 'current', 'frame'), (GAME_GEN, 'output', 'frame'), (-22, 'hud_layer', 'rgba8')):
                dst = named(IMG(SW, SH, lin=True), nm, x=0, y=0, step=STEP, space='display', kind=kind, **({'resource': -22} if src == -22 else {}))
                passes.append(dict(k=K('fsr_screen_step'), gx=cd(SW, 8), gy=cd(SH, 8), binds=[T(src), S(dst)], mode=2,
                                   push=[0, 0, STEP, STEP, SW, SH], cap=1))
                if src == -22: CAP.append(dst)            # the layer: a capture image; the frames not (they keep the display's words)
        UIWIN = None
        if UICAP:
            # FSR_CAP=ui (FSR_UIMOTION=1; tools/fsr/check-fg.py's stage ui): the ui_motion buffer whole as the list left it (the
            # planes, the records of ui_tiles' and both vote rounds' and the hold's, the lists, this list's counters), the copy of the game's vectors FSR read
            # in a render window (FSR_WIN, FSR_WINY, FSR_WINX as for fgcap's stages, but 672x336 when FSR_WIN is not given), and
            # the previous, the current and the generated frame (after ui_draw and the gate) and the HUD layer in the display
            # window over it (fgcap.windows). The frames are copies of display buffers (in HDR the display's words), the layer
            # goes through hud_window into a capture image (RGBA8 in HDR too). The kept coverage is FSR_HUDPREV=1's
            # hud_previous_pairs, whole. The MOVING bits in the light buffer are not copied: they are the final records' MOVING
            # tiles by construction (ui_hold's landing sets both).
            assert HUDPREV and not HUDCAP and not SCREENCAP, 'FSR_CAP=ui: with FSR_HUDPREV=1, not with FSR_CAP=hud or screen'
            uwin = tuple(int(x) for x in os.environ['FSR_WIN'].split('x')) if os.environ.get('FSR_WIN') else (672, 336)
            uwin = uwin + tuple(window[2:]) if window is not None and len(window) > 2 else uwin
            (URX, URY, URW, URH), (UDX, UDY, UDW, UDH) = UIWIN = fgcap.windows(W, H, RW, RH, uwin)
            C_UIM = named(LIN(1024, UROWS, FMT_R32UI), 'ui_motion', 1024, UROWS, kind='ui_motion')
            PB(0, 0, 0, 0, 1024, UROWS, UI_IMG, C_UIM); passes[-1]['cap'] = 1
            C_UV = named(LIN(URW, URH, FMT_RG16F), 'ui_vectors', URW, URH, x=URX, y=URY, space='render', kind='rg16f')
            PB(URX, URY, 0, 0, URW, URH, RES['game_vectors'], C_UV); passes[-1]['cap'] = 1
            for src, nm in ((GAME_PREV, 'ui_previous'), (GAME_CUR, 'ui_current'), (GAME_GEN, 'ui_output')):
                PB(UDX, UDY, 0, 0, UDW, UDH, src, named(LIN(UDW, UDH, FMT_RGBA8), nm, UDW, UDH, x=UDX, y=UDY, space='display', kind='frame')); passes[-1]['cap'] = 1
            C_UL = named(LIN(UDW, UDH, FMT_RGBA8), 'ui_layer', UDW, UDH, x=UDX, y=UDY, space='display', kind='rgba8', resource=-22)
            hw = json.load(open(os.path.join(FSR_DIR, 'hud_window.json')))
            assert not hw['rejected'] and hw['push_bytes'] == 24, (hw['rejected'], hw['push_bytes'])
            EXTRA['fsr_hud_window'] = (6, [b['vk'] for b in hw['bindings']])
            passes.append(dict(k=K('fsr_hud_window'), gx=cd(UDW, 8), gy=cd(UDH, 8), binds=[T(-22), S(C_UL)], mode=2, push=[UDX, UDY, 0, 0, UDW, UDH], cap=1))
            CAP.append(C_UL)
        # game_vectors as FSR's passes read it (the texture at the flip, or with FSR_MV=copy the copy through its alias)
        for nm, kern, ref in (('game_vectors', 'rawmvf', RES['game_vectors']), ('game_depth', 'rawdpf', -21)):
            if nm in have:
                passes.append(dict(k=K(kern), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(ref), S(CAPS[(nm, 'all')])], mode=2, push=[RW, RH], cap=1))
        # FLIPCAP: not with FSR_PREVZ=4 or 5 at 60%. With FSR_RES_PCT=50, whose smaller render images leave room for it,
        # in a capture that holds the copy FSR read (stage dilate; a build without it stays as its 60% one)
        FLIPCAP = FEED and not HUDCAP and not SCREENCAP and (not PREVZH or (RES_PCT == 50 and 'game_vectors' in have))
        if FLIPCAP and PREVZH: COPYINFO['flip'] = 'flip_vectors'
        if FLIPCAP:                                        # and the texture as read at the flip, for check-copy.py (in HDR:
                                                   # garbage; at 60% not with FSR_PREVZ=4 or 5, whose 17 MiB of kept images leave no room for it)
            FLIPV = named(IMG(RW, RH, lin=True), 'flip_vectors', kind='raw_mv')
            passes.append(dict(k=K('rawmvf'), gx=cd(RW, 8), gy=cd(RH, 8), binds=[T(-20), S(FLIPV)], mode=2, push=[RW, RH], cap=1))
        PLACECAP = [n for n in fgcap.PLACE_ITEMS if n in have]   # FSR_PLACE=1's stages placemean, place
        rerun = 'interpolated' in have or bool(PLACECAP)          # fi_interpolate runs again (below)
        for nm in have:                                    # what the frame's passes left
            if nm in ('game_vectors', 'game_depth', 'pyramid_game', 'interpolated', 'pxlout') + fgcap.PLACE_ITEMS: continue
            if nm == 'inpainting_mask' and rerun: continue    # after the second run (below)
            if nm.startswith('luma_cur'):                  # FSR_SHADOW=1: the variant's luma pyramid, as shadow_decide read it
                l = int(nm[-1])
                for h in range(3):
                    PB(0, 0, 0, 0, W >> l, H >> l, PYR[h][l], CAPS[(nm, 'all')], 5 + h)
                    passes[-1]['cap'] = 1
                continue
            copy(nm, RES[fgcap.ITEMS[nm][0]])                # the colour pyramid: the atlas
        if 'pyramid_game' in have or rerun:                                     # computed again (fgcap.py says why)
            console(BY_LABEL['fi_compute_game_vector_field_inpainting_pyramid'][0], 1)
            if 'pyramid_game' in have: copy('pyramid_game', ATLAS)
            if rerun:
                console(BY_LABEL['fi_interpolate'][0], 1)
                if 'interpolated' in have: copy('interpolated', GAME_GEN)
                # the mask as fi_interpolate wrote it, which the colour pyramid and fi_inpainting read: fi_inpainting itself
                # sets it to 1 wherever it inpaints (StoreFrameinterpolationOutput stores alpha 1 into it), so the frame's
                # mask at the end is not what they read where it was between 0 and 1 (FSR_SHADOW's (1 - w) makes such)
                if 'inpainting_mask' in have: copy('inpainting_mask', RES['inpainting_mask'])
                if 'pxlout' in have or (PLACECAP and PXLIGHT):
                    # FSR_PXLIGHT=1's stage pxl: pxl_apply once more, on that picture (captured just before), with this list's
                    # pxl_mean, field and mask: a pass whose every input the capture holds. FSR_PLACE=1's stages: the same
                    # picture as the frame's pxl_place read, but for the inpainting. With FSR_PXBAND=1 and no stage holding
                    # pxl_mean, place4 and place16 lie in its memory (PLACE_IN_PXL) and pxl_place_mean has written them over
                    # it: pxl_mean once more first, on the same frames (nothing has written them, nor FSR_OVCLEAN's saves,
                    # which mklsfg.py's tail writes after this section)
                    if 'pxl_mean' not in have: own_pass(BY_LABEL['pxl_mean'][0]); passes[-1]['cap'] = 1
                    own_pass(BY_LABEL['pxl_apply'][0]); passes[-1]['cap'] = 1
                    if 'pxl_band' in BY_LABEL: own_pass(BY_LABEL['pxl_band'][0]); passes[-1]['cap'] = 1    # FSR_PXSPLIT=1: and the band rule
                    if 'pxlout' in have: copy('pxlout', GAME_GEN)
                if PLACECAP:
                    # FSR_PLACE=1's stages placemean and place: that picture ('placein'), pxl_place_mean once more on it (its
                    # block images captured), then pxl_place on it, with this list's field, mask, dilated vectors and depth
                    copy('placein', GAME_GEN)
                    own_pass(BY_LABEL['pxl_place_mean'][0]); passes[-1]['cap'] = 1
                    for nm in ('place4', 'place16'):
                        if nm in have: copy(nm, RES[nm])
                    own_pass(BY_LABEL['pxl_place'][0]); passes[-1]['cap'] = 1
                    if 'placeout' in have: copy('placeout', GAME_GEN)
        if PAIR:
            # FSR_CAP=pair: levels 3 and 4 of all three luma pyramids; the same levels made in this list from the current and
            # from the previous display buffer (shadow_luma.comp, FSR's arithmetic: equal to the pyramid on lavapipe); the
            # stamp's ring and state as the capture list left them. tools/fsr/check-pair.py.
            PAIR_PYR = {}
            for j_ in range(3):
                for l in (3, 4):
                    PAIR_PYR[(j_, l)] = named(LIN(*LS[l], FMT_R8UI), 'pair_pyr%d_%d' % (j_, l), *LS[l], kind='luma')
                    PB(0, 0, 0, 0, LS[l][0], LS[l][1], PYR[j_][l], PAIR_PYR[(j_, l)]); passes[-1]['cap'] = 1
            sl = json.load(open(os.path.join(FSR_DIR, 'shadow_luma.json')))
            assert not sl['rejected'] and sl['push_bytes'] == 24 and [b['kind'] for b in sl['bindings']] == ['texture', 'image', 'image'], (sl['rejected'], sl['push_bytes'])
            EXTRA['fsr_shadow_luma'] = (6, [b['vk'] for b in sl['bindings']])
            for src, nm in ((GAME_CUR, 'cur'), (GAME_PREV, 'prev')):
                i3, i4 = (named(LIN(*LS[l], FMT_R8UI), 'pair_%s_%d' % (nm, l), *LS[l], kind='luma') for l in (3, 4))
                passes.append(dict(k=K('fsr_shadow_luma'), gx=cd(LS[3][0], 8), gy=cd(LS[3][1], 4), binds=[T(src), S(i4), S(i3)], mode=2,
                                   push=[W, H, LS[3][0], LS[3][1], LS[4][0], LS[4][1]], cap=1))
            PAIR_CAP = named(IMG(PAIR_RN * PAIR_RW, 2, FMT_R32UI, lin=True), 'pair_ring', kind='pair_ring')
            PB(0, 0, 0, 0, PAIR_RN * PAIR_RW, 2, PAIR_RING, PAIR_CAP); passes[-1]['cap'] = 1
            CAP.insert(0, PAIR_CAP)                          # the first capture image: no RGBA8, so HDR does not touch it
        if PREVZCAP:
            # FSR_CAP=prevz: the kept image this list reads as the previous frame's (variant h + 2) and the one it wrote itself
            # (this frame's), whole, linear RGBA16F; tools/fsr/check-prevz.py
            C_KP = named(LIN(KW, KH, FMT_RGBA16F), 'prevz_prev', KW, KH, kind='prevz')
            C_KC = named(LIN(KW, KH, FMT_RGBA16F), 'prevz_cur', KW, KH, kind='prevz')
            for h in range(3):
                PB(0, 0, 0, 0, KW, KH, KEPT[(h + 2) % 3], C_KP, 5 + h); passes[-1]['cap'] = 1
                PB(0, 0, 0, 0, KW, KH, KEPT[h], C_KC, 5 + h); passes[-1]['cap'] = 1
            if not PAIR: CAP.insert(0, C_KP)
        if not CAP:
            # The injector runs a capture only with a capture image (cap_img[0]), and describes a capture image of RGBA8 as
            # RGBA8 in HDR too (lsfg_build.h): as the first item, the previous frame was such and arrived 8-bit in HDR,
            # while the current one, not a capture image, kept the display's 10-bit words. So the first item that is no
            # frame (a 32-bit or smaller image the format of which HDR does not touch), else an image of its own.
            notframe = [CAPS[(it['name'], it['parts'][0][0])] for it in items if FMT[it['fmt']] != FMT_RGBA8]
            CAP = notframe[:1] or [named(LIN(64, 1, FMT_R32UI), 'capture_trigger')]
        CAPW, CAPH = images[CAP[0]]['w'], images[CAP[0]]['h']
        if COPYINFO: CAP += COPYINFO['images']               # bit containers too (LPZ's cap_img: they stay 8-bit in HDR)
        if FLIPCAP: CAP.append(FLIPV)                      # rawmvf's bits too
        assert len(CAP) <= 8, CAP
        if HUDPREV:
            # FSR_HUDPREV=1: in the capture frame, hud_pair (tools/fsr/hud_pair.comp) stores both coverages of the frame, this
            # frame's (hud_keep's rule) and the one fi_interpolate read (the kept image), two bits a texel, into a capture
            # image of 512x1080 R8UI (480 bytes used a row; 0.5 MiB). Then, in every list, this frame's coverage for the next
            # list: hud_keep, after every reader of the kept image and before the copy image's clear, which stays last.
            for nm in ('hud_pair', 'hud_keep'):
                hk = json.load(open(os.path.join(FSR_DIR, nm + '.json')))
                assert not hk['rejected'] and hk['push_bytes'] == 24, (nm, hk['rejected'], hk['push_bytes'])   # six push dwords, as hud_window
                EXTRA['fsr_' + nm] = (6, [b['vk'] for b in hk['bindings']])
            C_PAIRS = named(IMG(512, HH2, FMT_R8UI, lin=True), 'hud_previous_pairs', HW2 // 4, HH2, x=0, y=0, step=2, space='display',
                            kind='hud_pairs', resource=-22)
            passes.append(dict(k=K('fsr_hud_pair'), gx=cd(HW2 // 4, 8), gy=cd(HH2, 8), binds=[T(-22), T(HUD_KEPT), S(C_PAIRS)], mode=2,
                               push=[0, 0, 2, 2, HW2, HH2], cap=1))
            HUDKEEP_PASS = len(passes)
            passes.append(dict(k=K('fsr_hud_keep'), gx=cd(HW2, 8), gy=cd(HH2, 8), binds=[T(-22), S(HUD_KEPT)], mode=2,
                               push=[0, 0, 2, 2, HW2, HH2]))
        if CLEAR:
            # FSR_MV=copy (step 6): the copy image is cleared after its last reader (fi_reconstruct_and_dilate, and in the
            # capture frame the capture section's read of the alias), in every list: a flip that finds no fresh copy then
            # gives FSR zero vectors (no game motion), never the field of an older frame. The next copy lands 1.3 to 7 ms
            # before the next list (stream-measure.md, step 3). Not a capture pass: it runs after the capture section.
            # The injector counts the flips without a fresh copy from the tags each list records (uphook.h, FSR_CP_FRESH).
            n = images[CP_IMG[0]]['size'] // 4
            assert n % 512 == 0
            passes.append(dict(k=K('vg_clear'), gx=cd(512, 8), gy=cd(n // 512, 8), binds=[('B', CP_IMG[0]), ('B', CP_IMG[0]), ('B', DUMMY)],
                               mode=2, push=[512, n // 512]))
        if SHARP and 'alias_of' in SHARP_INFO:
            mask_id = SHARP_INFO['alias_of']
            uses = [i for i, q in enumerate(passes) if any(b in (T(mask_id), S(mask_id), ('B', mask_id))
                                                           for b in q['binds'])]
            assert kernels[passes[uses[0]]['k']]['sid'].startswith('fsr_fi_interpolate_')
            assert kernels[passes[uses[-1]]['k']]['sid'].startswith('fsr_fi_inpainting_')
            assert uses[-1] < SHARP_INFO['passes'][0], 'sharpening overlaps a live inpainting mask'
        chain_bytes, cap_bytes = before, sum(im['size'] for im in images) - before
        nfi = sum(1 for q in CHAIN if q['kernel'].startswith('fsr_'))
        print('fg: a frame runs the optical flow\'s %d passes%s, the interpolation\'s %d and %d clears; images %.1f MiB, captures of %s: '
              '%.1f MiB in %d copies and passes' % (sum(1 for q in passes if q['mode'] == 5 and not q.get('cap') and kernels[q['k']]['sid'] not in ('fsr_shadow_decide', 'fsr_pair_stamp', 'fsr_prevz_keep')), '' if OF == 'full' else ' (FSR_OF=%s)' % OF, nfi,
                                                   sum(1 for q in CHAIN if q['kernel'] == 'vg_clear'),
                                                   chain_bytes / 2 ** 20, 'hud (window %dx%d at %d,%d)' % (HW, HH, HX, HY) if HUDCAP
                                                   else 'screen (%dx%d, every %d. pixel)' % (SW, SH, STEP) if SCREENCAP else ','.join(stages + ['pair'] * PAIR + ['prevz'] * PREVZCAP + ['ui'] * UICAP),
                                                   cap_bytes / 2 ** 20, sum(1 for q in passes if q.get('cap'))))
        # The test build cuts 32 MiB more than the sequence from the game's pool (build-test.sh); 256 MiB is proven.
        assert chain_bytes + cap_bytes <= 220 << 20, 'fg with FSR_CAP=%s needs %.1f MiB of images: more than a 256 MiB cut holds' \
            % (','.join(stages), (chain_bytes + cap_bytes) / 2 ** 20)
        INFO = dict(render=[RW, RH], const_slot=CB_FI, counter_slot=COUNTERS, pyramid_slots=PYR_SLOT, stages=stages,
                    window=dict(zip(('render', 'display'), fgcap.windows(W, H, RW, RH, window))), atlas=dict(size=[AW, AH], levels=ARECTS),
                    game={k: list(v) if isinstance(v, tuple) else v for k, v in G.items()},
                    constants={r[0]: list(r[1]) for r in rec.cb_fi_rows}, chain=CHAIN)
        if SHARP: INFO['sharpen'] = SHARP_INFO
        if FUSED_LUMA: INFO['fused_luma'] = True
        if COPYINFO: INFO['copy'] = COPYINFO
        if CLEAR: INFO['copy']['clear_pass'] = len(passes) - 1
        if GATE: INFO['copy']['gate'] = dict(pass_index=GATE_PASS, counters=cp['FSR_CP_GATE'])   # FSR_GATE=1 (absent without it)
        if CUT: INFO['copy']['gate'].update(kernel=GATE_K, cut=True)   # FSR_CUT=1 (absent without it)
        if MVCHECK: INFO['copy']['gate'].update(kernel=GATE_K, mvcheck=MVCHECK_INFO)   # FSR_MVCHECK=1 (absent without it)
        if COPYINFO: INFO['copy'].update(clear=CLEAR, auto=SELFARM)
        INFO['edge'] = 2 if EDGE else 0
        if SIL: INFO['sil'] = 1                          # FSR_SIL: fi_disocclusion_mask_atlas_dm_sil (absent without it)
        if STILL: INFO['still'] = 2 if STILL2 else 1     # FSR_STILL: fi_disocclusion_mask_atlas_dm[_sil]_still[2] (absent without it)
        if SHADE: INFO['shade'] = 1                      # FSR_SHADE: fi_interpolate_atlas_hudfall_shade (absent without it)
        if LIGHT: INFO['light'] = 1                      # FSR_LIGHT: light.comp and fi_interpolate_atlas_hudfall_light (absent without it)
        if LIGHTZ: INFO['lightz'] = 1                    # FSR_LIGHTZ: fi_disocclusion_mask_atlas_dm_sil_still_lightz and fi_interpolate_atlas_hudfall_lightz (absent without it)
        if STILLFIELD: INFO['stillfield'] = 1            # FSR_STILLFIELD: fi_game_motion_vector_field_edgefield_stillfield
        if STILLLAND: INFO['stillland'] = STILLLAND      # FSR_STILLLAND: fi_game_motion_vector_field_edgefield_stillfield_land<k>[_ov] (absent without it)
        if STRADDLE: INFO['straddle'] = STRADDLE         # FSR_STRADDLE: the mask's and fi_interpolate's *_straddle (2: fi_interpolate's *_straddle2), the plane in the light buffer (absent without it)
        if PXLIGHT: INFO['pxlight'] = 1                  # FSR_PXLIGHT: pxl_mean and pxl_apply after fi_inpainting
        if PXBAND: INFO['pxband'] = 1                    # FSR_PXBAND: pxl_mean_rgb and pxl_apply_band (absent without it)
        if PXSPLIT: INFO['pxsplit'] = 1                  # FSR_PXSPLIT: pxl_apply_rgb and pxl_band in its place (absent without it)
        if PLACE: INFO['place'] = 1                      # FSR_PLACE: pxl_place_mean and pxl_place after pxl_apply (absent without it)
        if HUDCOARSE: INFO['hudcoarse'] = 1              # FSR_HUDCOARSE: hud_coarse and fi_interpolate_atlas_hudfall_lightz_slide_hc (absent without it)
        if LIGHTMV: INFO['lightmv'] = 1                  # FSR_LIGHTMV: fi_interpolate_atlas_hudfall_lightz_slide_mv[_hc] and pxl_apply*_mv (absent without it)
        if PERF2: INFO['perf2'] = 1                      # FSR_PERF2: the *_msad search, the *_nd passes, hud_coarse_batch (absent without it)
        if PERF3: INFO['perf3'] = 1                      # FSR_PERF3: pxl_place_mean[_hud]_fast and pxl_place[_hud]_fast (absent without it)
        if PERF4: INFO['perf4'] = 1
        if PERF4 and LEAN and SHARP:
            INFO['adaptive_interpolation'] = dict(ui_word=3, mask=1024, counter_word=2, setup='fi_setup_adaptive')
        if PLACEGATE: INFO['placegate'] = 1              # FSR_PLACEGATE: pxl_place_need, pxl_place_mean[_hud]_gate, pxl_place[_hud]_gate (absent without it)
        if LEAN: INFO['lean_switches'] = lean_passes      # FSR_LEAN=1: pixel light, then place (including the need clear)
        if SLIDE: INFO['slide'] = 1                      # FSR_SLIDE: fi_interpolate_atlas_hudfall_lightz_slide (absent without it)
        if PREVZH: INFO['prevzh'] = PREVZH               # FSR_PREVZ=4, 5: fi_disocclusion_mask_atlas_dm_sil_still_lightz_prevzh, _prevzv on the kept image (absent without it)
        if EDGEFIELD: INFO['edgefield'] = 1              # FSR_EDGEFIELD: fi_game_motion_vector_field_edgefield (absent without it)
        if HOLD: INFO['hold'] = 1                        # FSR_HOLD: fi_disocclusion_mask_*_hold and fi_interpolate_atlas_hudfall_hold (absent without it)
        if SHADOW: INFO['shadow'] = 1                    # FSR_SHADOW: shadow_decide and fi_interpolate_atlas_hudfall_shadow (absent without it)
        if RES_PCT != 60: INFO['res_pct'] = RES_PCT      # absent at 60
        INFO['dm'] = 1 if DM else 0                       # FSR_DM: fi_disocclusion_mask_atlas_dm (check-fg.py runs the _dm kernel)
        INFO['inset'] = G['rect_inset']                   # FSR_INSET (also in game and constants)
        if BORDER: INFO['border'] = dict(mode=BORDER, passes=BORDER_PASSES, rows=2)   # FSR_BORDER=repair (absent without it)
        if OF != 'full': INFO['of'] = OF                  # FSR_OF: only when not full, so the default manifest stays as it was
        if HUD: INFO['hud'] = dict(layer=-22, threshold=0.02, kernels=sorted({fgcap.console_kernel(e['name']) for e in rec.passes if '_hud' in e['name']}),
                                   window=[HX, HY, HW, HH] if HUDCAP else None)
        if HUDPREV: INFO['hud']['previous'] = dict(image='hud_previous', block=2, size=[HW2, HH2], keep_pass=HUDKEEP_PASS, pairs='hud_previous_pairs',
                                                   bits='byte (x, y): kept texel (4x + i, y) this frame bit 2i, as read bit 2i + 1')   # absent without it
        if HUDFALL: INFO['hud']['fallback'] = 1          # FSR_HUDFALL: fi_interpolate_atlas_hudfall (absent without it)
        if OVCLEAN: INFO['ovclean'] = dict(passes=OV_PASSES, mark=191, rects=[[OVX, OVY, OVW_, OVH_], [MNX, MNY, MNW_, MNH_]],   # FSR_OVCLEAN (absent without it)
                                           kernels=[p['name'] for p in rec.recorded if p['label'] in ('fi_game_motion_vector_field', 'fi_optical_flow_vector_field', 'light', 'pxl_mean', 'pxl_apply')])
        if SCREENCAP: INFO['hud']['screen'] = dict(step=STEP, size=[SW, SH])   # only then: other manifests stay as they were
        if SCREENCAP: INFO['capture'] = 'screen'
        if PREVZ: INFO['prevz'] = dict(size=[KW, KH], block=2, passes=PREVZ_PASSES, fmt='rgba16f: vector uv (x, y), nearest depth, farthest depth',
                                       capture=['prevz_prev', 'prevz_cur'] if PREVZCAP else [], tag='the stamp\'s tag of PYR[h]')   # absent without it
        if UIMOTION:                                       # FSR_UIMOTION=1 (absent without it)
            import uimotion
            INFO['uimotion'] = dict(passes=dict(zip(('ui_pack', 'ui_tiles', 'ui_vote1', 'ui_vote2', 'ui_hold', 'ui_draw'), UI_PASSES)), image='ui_motion',
                                    words=fichain.ui_motion_words(W, H), layout=uimotion.lay(W, H), settings=dict(fichain.UIMOTION),
                                    moving_bits=dict(buffer='light', word=fichain.ui_motion_base(W, H, RW, RH), words=uimotion.tail_words(W, H)),
                                    counters=UI_CTL, kernel=[p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0],
                                    capture=dict(motion='ui_motion', vectors='ui_vectors', previous='ui_previous', current='ui_current',
                                                 output='ui_output', layer='ui_layer', kept='hud_previous_pairs',
                                                 render=list(UIWIN[0]), display=list(UIWIN[1])) if UICAP else None)
        if PAIR: INFO['pair'] = dict(state_slot=PAIR_SLOT, stamp_passes=PAIR_PASSES, records=PAIR_RN, words=PAIR_RW, tag=PAIR_TAG, nvar=3,
                                     ring='pair_ring', live='pair_ring_live', levels=[3, 4], pyramids='pair_pyr<j>_<level>',
                                     frames='pair_cur_<level>, pair_prev_<level>', cpu='pair_cpu.txt')   # absent without it
    assert images[-1]['sw'] == 0                          # last in memory: an image only bounded copies write
    per_list = max(sum(1 for q in passes if q['mode'] in (2, 5 + h)) for h in range(3)) + 12   # LPZ adds its overlay and menu
    assert per_list * 48 < 0x8000 // 4, per_list           # a list's slot holds 8192 words; a pass takes about 37
    # LPZ cuts 128 MiB from the game's pool, which leaves 96 MiB after the third display buffer. The FSR test build cuts
    # what its sequence needs (tools/fsr/build-test.sh, FSR_POOL_CUT in boot3); 1 GiB is what ps5-mvfg took without harm.
    assert sum(im['size'] for im in images) < 900 << 20

# every pass by its index in the sequence (lp_pass i in the injector): what tools/fsr/check-prof.py labels a profile with.
# mode 2 runs in every list, 5 + h only in history variant h, 11 never (the copy's tables); cap: the capture section.
PASSES = [dict(index=i, kernel=kernels[q['k']]['sid'], mode=q['mode'], cap=q.get('cap', 0), groups=[q['gx'], q['gy']]) for i, q in enumerate(passes)]
if PROF:
    assert len(passes) <= 0xc00 // 8, 'FSR_PROF: %d passes, the mark page holds clocks for 384' % len(passes)
with open(os.path.join(OUT_DIR, 'fsr_manifest.json'), 'w') as f:
    json.dump(dict(seq=SEQ, width=W, height=H, images=MANIFEST, passes=PASSES, prof=PROF, **INFO), f, indent=1)

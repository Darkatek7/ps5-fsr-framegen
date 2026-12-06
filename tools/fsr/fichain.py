# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR 3's frame interpolation, every pass, on the PC: the optical flow and then the interpolation, as the SDK's host
code schedules them, each pass the SPIR-V of out/fsr (or LSFG_FSR_DIR) run on lavapipe through tools/fsr/ref.py.

    c = Chain(prev_rgba8, cur_rgba8, game_vectors, game_depth, game=dict(near=0.15))
    c.run()
    c.images['output']                       the generated frame, RGBA8
    c.after['fi_game_motion_vector_field']   copies of what that pass wrote, by resource name
    c.passes, c.cb_fi_rows, c.cb_of_rows      what was dispatched, bound and put in the constant blocks

Inputs: the two frames as (H, W, 4) uint8 (R, G, B, A, the display buffers' order), or as (H, W) uint32 words of the
display's 2:10:10:10 format in HDR (R in bits 0..9; the frames and the output are then rgb10a2), the game's motion vectors as
(h, w, 2) float16 and its depth as (h, w) float32, both at render size. Everything game specific is in GAME (or the
game= overrides); the defaults are what is known of PPSA38500 (tools/fsr/check-mv.py and the game's own upscaler call).

hud= the game's HUD layer, (H, W, 4) uint8 at display size (RGBA8 in HDR too): fi_interpolate and the colour pyramid
then run as their *_hud variants (tools/fsr/ffx-hud.patch, built by build.py's group fihm), which leave the HUD alone.
hud_prev= (with hud=) the previous frame's HUD coverage, (H/2, W/2) uint8, HUD where above 127 (tools/fsr/hud_keep.comp's
image; keep_hud() below computes it from a layer): fi_interpolate then runs as fi_interpolate_hudprev (ffx-hudprev.patch,
build.py's group fihmp), which also leaves out the previous frame's taps on that frame's own HUD.
hud_fall=True (with hud_prev=): fi_interpolate runs as fi_interpolate_hudfall (ffx-hudfall.patch, build.py's group fihmf):
the current frame's pixel, not inpainted, where one frame's sample lies on the HUD and the other's off screen.
ovclean=True (with hud_prev=; FSR_OVCLEAN=1): the previous frame is the frame as shown, with LPZ's counter box and menu
panel drawn into it (the console's list no longer restores it), and hud_prev carries ov_mark.comp's marks where they are
(191 of 255, between 0.6 and 0.9; hud_keep's HUD is 255): the caller's, the console's list runs ov_mark before FSR's
passes. light runs as light_ov and pxl_mean as pxl_mean[_rgb]_ov, which read the previous frame inside the two rectangles
(OV_RECTS, at 4K) from ov_saves=(save_ov, save_mn), the clean pixels mklsfg.py's tail saved under them (frames' format, of
the rectangles' sizes; zeros when not given); fi_game_motion_vector_field (with stillfield=True) and
fi_optical_flow_vector_field run as their *_ov variants (ffx-ovclean.patch), which filter the previous frame from those
saves where a tap lies on a mark; pxl_apply runs as pxl_apply[_band]_hud_ov, which leaves pixels alone whose
previous-frame sample lies on a mark.
pxsplit=True (with pxband=True; FSR_PXSPLIT=1): pxl_apply_band[_hud[_ov]] runs as two passes that compute what it computes:
pxl_apply_rgb[_hud[_ov]] (label 'pxl_apply', the step rule alone) and pxl_band[_hud[_ov]] (label 'pxl_band', the band rule
alone); tools/fsr/check-same.py pxsplit compares them with the one pass.
place=True (FSR_PLACE=1; with a HUD layer it needs hud_prev): after pxl_apply (or after fi_inpainting without pxlight),
pxl_place_mean[_hud] keeps the surface layer's light of the previous, current and generated frame per 4 x 4 and 16 x 16
display block ('place4', 'place16', RGBA16F: ln of the mean luma, w = 1 where no pixel counts) and pxl_place[_hud]
relights the output with the place's light below content that stands still on screen (tools/fsr/pxl_place.comp says
where). Both read 'ui', LPZ's UI words (16 bytes here): word 2 is set with HDR frames, as the injector sets it on the
console, and makes them take the frames' PQ codes as the SDR codes of the same light.
placegate=True (FSR_PLACEGATE=1, with place): before them a clear of 'place_need' and pxl_place_need[_hud] (label
'pxl_place_need'), a bit a 16 x 16 block the apply can read in this list (place_need_words); the console's gated kernels
compute the block light and run the apply only there. Here both passes keep their kernels, which compute every block (the
same picture: tools/fsr/check-same.py placegate), and are given 'place_need' as well, which those kernels do not read.
edge=True: fi_interpolate runs as its *_edge variant (tools/fsr/ffx-edge.patch, build.py's groups fie and fihme), which
leaves the frames' outermost two rows and columns out of its samples.
dm=True: fi_disocclusion_mask runs as its *_dm variant (tools/fsr/ffx-dm.patch, build.py's group fidm), whose off-screen
test uses the half vector, as fi_interpolate samples. Its pass label stays 'fi_disocclusion_mask'.
sil=True (with dm=True): fi_disocclusion_mask runs as its *_dm_sil variant (tools/fsr/ffx-sil.patch, build.py's group
fisil), which takes a depth estimate from the field entry where the current frame left none (the band beside a near
object that the background moves under). Its pass label stays 'fi_disocclusion_mask'.
still=True (with dm=True, with or without sil=True): fi_disocclusion_mask runs as its *_dm_still or *_dm_sil_still variant
(tools/fsr/ffx-still.patch, build.py's groups fistill and fisilstill), which rejects the previous frame where its sample
lands on something that stands still on screen while the texel's surface moves (the car in a chase camera); that
variant also binds the dilated motion vectors. still=2: the *_still2 variant (tools/fsr/ffx-still2.patch, build.py's group
fisilstill2; FSR_STILL=2), which judges the vector at the sample by its projection on the texel's motion.
shadow=True (of not 'off'): tools/fsr/shadow_decide.comp (build.py's group hc, label 'shadow_decide') decides per block of
16 x 16 display pixels where the picture stands still on screen although the game's vectors move (a car's shadow), from
levels 4 and 3 of the current frame's luma pyramid and of the previous frame's luma (made from the previous frame itself by
tools/fsr/shadow_luma.comp, label 'shadow_luma', into 'shadow_prev_4' and 'shadow_prev_3') and the dilated vectors, into
the buffer 'still_shadow'; fi_interpolate then runs as its
*_shadow variant (tools/fsr/ffx-shadow.patch, build.py's groups fis and fihmfs), which takes the game-path sample that
matches the still content there, or the blend of the two frames at the pixel.
hold=True (with dm=True, sil=True, still=True; not with shadow=True): the per-pixel hold (tools/fsr/ffx-hold.patch, build.py's
groups fisilstillh, fiho, fihmfh): fi_disocclusion_mask runs as *_dm_sil_still_hold and also writes the gate's depth part,
one bit per render texel, into the buffer 'hold_gate' (words of 8 x 4 texels, rows of ceil(render width / 8) words), and
fi_interpolate runs as its *_hold variant, which holds pixels whose content stands still on screen under moving vectors
(a car's shadow): the matching game sample or the frames' own pixel, not inpainted.
prevz= (with dm=True, sil=True, with or without still=True; not with hold=True) the previous list's kept image,
(ceil(h/2), ceil(w/2), 4) float16 (tools/fsr/prevz_keep.comp's; keep_prevz() below makes it from a chain's dilated depth
and vectors): fi_disocclusion_mask runs as *_dm_sil[_still]_prevz (tools/fsr/ffx-prevz.patch, build.py's groups fisilpz,
fisilstillpz; FSR_PREVZ=2), whose previous-frame test reads it as the real previous frame (resource 'prevz_kept').
prevz_test='a' or 'b': the *_prevza or *_prevzb kernel, with only the depth test or only the velocity test.
shade=True (no hold, shadow or edge): fi_interpolate runs as fi_interpolate[_hud...]_shade (on the PC only fi_interpolate_shade exists, no HUD) (tools/fsr/ffx-shade.patch, build.py's
group fishade; FSR_SHADE=1): a one-sided sample takes the shading of what stands still on screen at the pixel.
edgefield=True: fi_game_motion_vector_field runs as fi_game_motion_vector_field_edgefield (tools/fsr/ffx-edgefield.patch,
group fief; FSR_EDGEFIELD=1): primary entries continued past the edge the picture leaves through.
stillland=1, 2 or 3 (with stillfield=True; FSR_STILLLAND): fi_game_motion_vector_field runs as
fi_game_motion_vector_field_edgefield_stillfield_land<k> (with ovclean=True its *_ov) (tools/fsr/ffx-stillland.patch, groups
fiefsl<k> and fiefsl<k>ov): the still thing also kept where its own half vector lands (bit 1), and the surface also taken
as come out from behind it where the previous frame there looks more like the still thing now than like the surface (bit 2).
light=True (no hold, shadow, edge or shade): tools/fsr/light.comp (group hc, label 'light') makes both frames' light, and
fi_interpolate runs as fi_interpolate[_hud...]_light (on the PC only fi_interpolate_light exists, no HUD) (ffx-light.patch,
groups filight and fihflight; FSR_LIGHT=1): a game sample takes the pixel's light where the light stands still on screen.
lightz=True (with light=True, dm=True, sil=True, still=True): fi_disocclusion_mask runs as *_dm_sil_still_lightz and writes
a depth gate's bits behind light.comp's words in the buffer 'light' (light_words), and fi_interpolate as *_lightz, which
keeps the light rule out where the bit is clear (ffx-lightz.patch, groups fisilstilllz and filightz; FSR_LIGHTZ=1).
hudcoarse=True (with slide=True, hud_fall=True; FSR_HUDCOARSE=1): before the mask, tools/fsr/hud_coarse.comp (label
'hud_coarse') writes two bits a cell of 8 x 8 display pixels behind the gate's bits in 'light' (hud_coarse_base), where
the HUD tests can be true, and fi_interpolate runs as *_lightz_slide_hc (ffx-hudcoarse.patch, groups fihmflightzsc and
fihflightzsc), which makes them only there: the same picture with fewer fetches (tools/fsr/check-same.py hudcoarse).
straddle=True (with lightz=True, slide=True; FSR_STRADDLE=1): fi_disocclusion_mask runs as its *_straddle variant and also writes
a second bit plane into 'light' (straddle_base to straddle_end: one word per 8 x 8 render texels, a bit per cell of 1 x 2
texels, set where the depth gate's bit is and the dilated depth lies on one plane along the entry's vector), and
fi_interpolate as *_lightz_slide[_hc]_straddle, which adds a straddle term to the light rule there: both samples painted and
of the same light, but beyond a still shadow narrower than the vector (the notch in a cab shadow's lobe). The buffer then
holds whole rows of light.comp's pitch through straddle_end (straddle_words) (ffx-straddle.patch, groups fisilstilllzpzkst,
fisilstilllzst, filightzsst and fihmflightzscst; on the console fiasilstilllzpzkndst and fihflightzscst). straddle=2
(FSR_STRADDLE=2): fi_interpolate as *_lightz_slide[_hc]_straddle2, the term's moved test on the larger side (notch3's mxa;
filightzsst2, fihmflightzscst2, on the console fihflightzscst2); the mask and the plane as with straddle=True.
uimotion=True (with hudcoarse=True, straddle=2, hud_prev=, hud_fall=True; FSR_UIMOTION=1): UI the game anchors in the world
moves with the world (tools/fsr/ui_motion.comp; the idea is ps5-mvfg's PR #163 by VibePorter). After hud_coarse, ui_pack,
ui_tiles, ui_vote twice and ui_vote as the element's hold (labels 'ui_pack', 'ui_tiles', 'ui_vote1', 'ui_vote2', 'ui_hold')
classify the HUD layer's tiles of 32 x 32 display pixels into 'ui_motion' (a buffer, tools/fsr/uimotion.py's lay) and set a
bit a MOVING tile in 'light' behind FSR_STRADDLE's plane (ui_motion_base); fi_interpolate runs as *_straddle2_uim
(ffx-uimotion.patch: a current-layer pixel of a MOVING tile is the scene's), and after every other pass ui_draw (label
'ui_draw') draws the MOVING tiles' UI at t = 1/2. 'ui_ctl' stands in for the copy's control area, whose words ui_draw adds
the list's counters to. uimotion= a dict instead of True overrides for tools/fsr/check-ui.py's faults: tiles_rules, votes (1
or 2), vote_hold (the hold test's counts where the votes vote: 1 still, 2 unexplained), flood (ui_hold's element hold),
hold_max (the hold test's count, ui_tiles's and the votes'), tn and draw_rules (ui_draw's push), fi (fi_interpolate's suffix
in place of '_uim').
lightmv=True (with slide=True; FSR_LIGHTMV=1): FSR_SLIDE's slide and, with pxlight=True, pxl_apply's step rule ramped in
with the pixel's own motion (build.py's LIGHTMV_RAMP): fi_interpolate as *_lightz_slide_mv (ffx-lightmv.patch, groups
filightzsmv, fihmflightzsmv, fihflightzsmv; with hudcoarse=True *_lightz_slide_mv_hc) and pxl_apply* as pxl_apply*_mv
(PXL_MV, group hcmv): the followed vehicle's own content, its licence plate, no longer taken for still light.
nfill='own'|'blend'|'inpaint', nramp=0|8|16 (with slide=True; FSR_NFILL, PC only so far): the fill where neither frame is
painted because one sample lies off screen and the mask rejects the other (the band below a vehicle the road leaves the
screen through): the current frame's own pixel (the default, int18's), the mean of both frames' own pixels there, or FSR's
inpainting; nramp > 0 mixes the fill from the off-screen frame's edge pixel over that many display pixels beyond the edge,
as far as that pixel's light matches the light here.
fi_interpolate runs as *_lightz_slide_nf<1|2|3>[r<ramp>] (ffx-nfill.patch, build.py's groups filightzsnf..) and, with
pxband=True, pxl_apply_band as pxl_apply_band[_hud][_ov]_nf.. (PXL_NFILL, group hcnf), whose fallback in that band would
otherwise write the own pixel again.
border=True: before everything, tools/fsr/border_repair.comp (build.py's group hc) replaces the two frames' outermost two
rows and columns by the third, in place (FSR_BORDER=repair of sequence.py, which runs it at the start of the console's
list): every later pass reads the repaired frames. Labels 'border_repair (prev)' and 'border_repair (cur)'.
of= how much of the optical flow runs (FSR_OF, tools/fsr/stream-measure.md, "The optical flow's cost"): 'full' (FSR's),
'lite' (the descent stops after level 1: its scale pass writes 'optical_flow', the 480x270 field in display pixels, and
level 0's search and filter do not run), 'lite2' (the descent stops after level 2: level 2's scale pass writes level 1's
image, and level 1's scale pass runs on that, unsearched and unfiltered, into 'optical_flow') or 'off' (no optical flow
pass and no fi_optical_flow_vector_field: its field
stays as the clears leave it, which is what that pass leaves on a zero flow; no 'optical_flow' resource then).

given= {pass label: {resource name: array}} stands in for what that pass would write: the pass is not run and the
resources take the given contents (a list of arrays for an image with mips); every resource the pass writes must be
there (c.after[label] after a run has exactly that form). Keyed by pass, because several resources are written by more
than one pass (output and inpainting_mask, the pyramid, the counters, the flow levels). So a console capture of one
stage can be fed to the next. {'optical_flow': array} skips the whole optical flow. Pass labels: c.passes[i]['label'];
resource names: RESOURCES below. The clears are not replaceable.

Sources (FidelityFX SDK v2.4.0, MIT): host order, sizes, clears and constants from
framegeneration/fsr3/internal/ffx_frameinterpolation.cpp, ffx_opticalflow.cpp and ffx_provider_fsr3framegeneration.cpp;
each value carries the line it comes from (cb_fi_rows, cb_of_rows). Not run: scene change detection (its histogram
pass needs TG_SIZE on the console; here its result image is zero, so FSR never sees a cut), the debug view.
The optical flow's search is check-of.py's numpy model, not the kernel: see Chain.search_model.

What lavapipe does differently from the console: f32 -> f16 conversions (the vector fields' packing, the rg16f dilated
vectors, the rgba16f pyramid) round to the nearest value here and towards zero on the console."""
import json, math, os, struct, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ref
from build import OV_RECTS                                       # FSR_OVCLEAN=1: LPZ's counter box and menu panel at 4K
import uimotion                                                  # FSR_UIMOTION=1: tools/fsr/ui_motion.comp's layout

F32 = np.float32
FLT_EPSILON = float(np.finfo(np.float32).eps)
FI_CPP, OF_CPP, PROV_CPP = 'ffx_frameinterpolation.cpp', 'ffx_opticalflow.cpp', 'ffx_provider_fsr3framegeneration.cpp'

# The game. vectors: the texture's units are render pixels pointing from frame k to frame k-1, so FSR's API scale
# (motionVectorScale, x and y) is 1, 1; -1, -1 flips them. fov in radians, fov_axis 'vertical' (what FSR takes) or
# 'horizontal' (then converted with the render size's aspect).
GAME = dict(render=(2304, 1296), display=(3840, 2160), near=0.05, far=10000.0, infinite=True, inverted=True,
            fov=0.73, fov_axis='vertical', mv_scale=(1.0, 1.0), meters=1.0, frame_time=33.3,
            frames_since_reset=100, of_frame_index=100, transfer=0, min_max_luminance=(0.0, 1000.0),
            of_scale_exact=False, rect_inset=0)
# rect_inset: FSR's letterbox rects (colorRect and interpolationRect) inset by this many texels on every side (FSR_INSET,
# tools/fsr/stream-measure.md, "The edge line by constants"): the frames' darker outermost rows and columns then lie
# outside the picture for FSR, as the black bars of a letterboxed game would.
OF_LEVELS = 7                                           # OpticalFlowMaxPyramidLevels, ffx_opticalflow.cpp:242; advancedAlgorithmIterations :647
PYR_MIPS = 11                                           # the inpainting pyramid: display / 2 with a full chain (FI .cpp:413, mip count 0)

RESOURCES = '''prev_color cur_color game_vectors game_depth distortion_field scd confidence luma_prev_<l> luma_cur_<l>
flow_1_<l> flow_2_<l> optical_flow dilated_depth dilated_motion_vectors reconstructed_depth_previous_frame
reconstructed_depth_interpolated_frame game_motion_vector_field_x game_motion_vector_field_y
optical_flow_motion_vector_field_x optical_flow_motion_vector_field_y disocclusion_mask inpainting_pyramid
inpainting_mask output counters hud_layer hud_prev still_shadow hold_gate place4 place16 ui_motion ui_ctl'''.split()


def cd(a, b): return (a + b - 1) // b


_check_of = None
def check_of():                                         # tools/fsr/check-of.py, whose name is no module name
    global _check_of
    if _check_of is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location('check_of', os.path.join(HERE, 'check-of.py'))
        _check_of = importlib.util.module_from_spec(spec); spec.loader.exec_module(_check_of)
    return _check_of


def f32(x): return float(F32(x))


def below(x):                                           # the float one step towards zero
    return struct.unpack('<f', struct.pack('<I', struct.unpack('<I', struct.pack('<f', x))[0] - 1))[0]


def spd_setup(w, h, mips=-1):
    """ffxSpdSetup (include/gpu/spd/ffx_spd.h:38-70) for the rect (0, 0, w, h): groups, offset, numWorkGroups, mips."""
    gx, gy = (w - 1) // 64 + 1, (h - 1) // 64 + 1
    return (gx, gy), (0, 0), gx * gy, mips if mips >= 0 else int(min(math.floor(math.log2(max(w, h))), 12))


def vertical_fov(g):
    if g['fov_axis'] == 'vertical': return g['fov']
    rw, rh = g['render']
    return 2 * math.atan(math.tan(g['fov'] / 2) / (rw / rh))


def device_to_view(g):
    """setupDeviceDepthToViewSpaceDepthParams, FI .cpp:819-869, in float as the C++ computes it."""
    lo, hi = F32(min(g['near'], g['far'])), F32(max(g['near'], g['far']))
    if g['inverted']: lo, hi = hi, lo                                    # :829-833
    q = F32(hi / (lo - hi))                                              # :840
    c = [[q, F32(-1.0 - FLT_EPSILON)], [q, F32(0.0 + FLT_EPSILON)]][g['inverted']][g['infinite']]          # :843-848
    e = [[F32(q * lo), F32(-lo - FLT_EPSILON)], [F32(q * lo), hi]][g['inverted']][g['infinite']]           # :850-855
    rw, rh = g['render']
    aspect = F32(rw / F32(rh))                                           # :861
    fov = F32(vertical_fov(g))
    cot = F32(math.cos(0.5 * fov) / math.sin(0.5 * fov))                 # :862
    a, b = F32(cot / aspect), cot
    return [f32(-1.0 * c), f32(e * F32(g['meters'])), f32(1.0 / a), f32(1.0 / b)]   # :857-858, :866-867


def fi_constants(g):
    """cbFI (FrameInterpolationConstants, ffx_frameinterpolation_private.h:44-86) as Create, Prepare and Dispatch leave
    it for this frame: (member, values, 'i'|'u'|'f', source). Prepare stages the same block earlier with the camera of
    the frame before; the passes it runs read only render size, display size and the vector scale."""
    rw, rh = g['render']; dw, dh = g['display']
    k = g.get('rect_inset', 0)
    rect_base, rect_size = (k, k), (dw - 2 * k, dh - 2 * k)
    of_scale = (1.0 / dw, 1.0 / dh) if g['of_scale_exact'] else (below(1.0 / dw), below(1.0 / dh))
    fov = vertical_fov(g)
    aspect = rw / rh
    tan_half = f32(math.tan(math.atan(math.tan(fov / 2) * aspect) * 2 * 0.5))
    mvs = g['mv_scale']
    return [
        ('renderSize', (rw, rh), 'i', FI_CPP + ':1018-1019 params->renderSize (provider :628-629: prepare renderSize)'),
        ('displaySize', (dw, dh), 'i', FI_CPP + ':1020-1021 params->displaySize (provider :623-624: presentColor size)'),
        ('displaySizeRcp', (f32(1.0 / dw), f32(1.0 / dh)), 'f', FI_CPP + ':1022-1023 1 / displaySize'),
        ('cameraNear', (f32(g['near']),), 'f', FI_CPP + ':1034 params->cameraNear'),
        ('cameraFar', (f32(g['far']),), 'f', FI_CPP + ':1035 params->cameraFar'),
        ('colorRectSize', rect_size, 'i', FI_CPP + ':1044-1045 interpolationRect size (provider :646-649: the whole presentColor' + (', inset by %d)' % k if k else ')')),
        ('Mode', (0,), 'i', FI_CPP + ':1024'),
        ('reset', (0,), 'i', FI_CPP + ':1025 bReset || bDisjointFrameID: a steady frame'),
        ('fDeviceToViewDepth', tuple(device_to_view(g)), 'f', FI_CPP + ':857-867 setupDeviceDepthToViewSpaceDepthParams (inverted=%d infinite=%d)' % (g['inverted'], g['infinite'])),
        ('deltaTime', (f32(g['frame_time']),), 'f', FI_CPP + ':1026 params->frameTimeDelta (provider :635)'),
        ('HUDLessAttachedFactor', (0,), 'i', FI_CPP + ':1027 no HUD-less colour'),
        ('distortionFieldSize', (1, 1), 'i', FI_CPP + ':1068-1069 no distortion field'),
        ('opticalFlowScale', tuple(f32(x) for x in of_scale), 'f', PROV_CPP + ':634 1 / displaySize' + ('' if g['of_scale_exact'] else ', one float step smaller (see tools/fsr/sequence.py)')),
        ('opticalFlowBlockSize', (8,), 'i', PROV_CPP + ':633 via ' + FI_CPP + ':1031'),
        ('dispatchFlags', (0,), 'u', FI_CPP + ':1032 no debug flags'),
        ('maxRenderSize', (rw, rh), 'i', FI_CPP + ':484-485 contextDescription->maxRenderSize (= render size here)'),
        ('opticalFlowHalfResMode', (0,), 'i', FI_CPP + ':467 never written: 0 from the memset'),
        ('NumInstances', (0,), 'i', FI_CPP + ':467 never written: 0 from the memset'),
        ('interpolationRectBase', rect_base, 'i', FI_CPP + ':1037-1038 (provider :646-647)' + (', inset by %d' % k if k else '')),
        ('interpolationRectSize', rect_size, 'i', FI_CPP + ':1039-1040 (provider :648-649)' + (', inset by %d' % k if k else '')),
        ('debugBarColor', (0.0, 1.0, 1.0), 'f', FI_CPP + ':1049 first of debugBarColorSequence (unused without debug flags)'),
        ('backBufferTransferFunction', (g['transfer'],), 'u', FI_CPP + ':1052 0 = sRGB (SDR)'),
        ('minMaxLuminance', tuple(f32(x) for x in g['min_max_luminance']), 'f', FI_CPP + ':1053-1054 (unused with transfer 0)'),
        ('fTanHalfFOV', (tan_half,), 'f', FI_CPP + ':1056-1058 tan of half the horizontal angle from the vertical fov %.4f' % fov),
        ('fJitter', (0.0, 0.0), 'f', FI_CPP + ':917-918 (Prepare) params->jitterOffset: no jitter known'),
        ('fMotionVectorScale', (f32(mvs[0] / rw), f32(mvs[1] / rh)), 'f', FI_CPP + ':923-924 (Prepare) motionVectorScale / renderSize (low-res vectors)'),
        ('colorRectBase', rect_base, 'i', FI_CPP + ':1042-1043 interpolationRect.left, top' + (', inset by %d' % k if k else '')),
    ]


def pyramid_constants(g):
    """The two cbInpaintingPyramid blocks: {'game' | 'color': (groups, rows)}. The game vector field's pyramid covers
    the render size, the colour pyramid the display size."""
    rw, rh = g['render']; dw, dh = g['display']
    out = {}
    for key, (w, h), src in (('game', (rw, rh), FI_CPP + ':1198-1211 rect = render size'),
                             ('color', (dw, dh), FI_CPP + ':1268-1281 rect = display size')):
        groups, off, nwg, mips = spd_setup(w, h)
        out[key] = (groups, [('mips', (mips,), 'I', src + ', ffxSpdSetup (ffx_spd.h:60-69)'),
                             ('numWorkGroups', (nwg,), 'I', src + ', ffxSpdSetup (ffx_spd.h:58)'),
                             ('workGroupOffset', off, 'I', src + ', ffxSpdSetup (ffx_spd.h:46-47)')])
        assert mips <= PYR_MIPS, mips
    return out


def of_constants(g, level):
    """cbOF of the optical flow for one pyramid level."""
    W, H = g['display']
    lo, hi = g['min_max_luminance']
    return [('iInputLumaResolution', (W, H), 'i', OF_CPP + ':491-492 contextDescription.resolution (display size)'),
            ('uOpticalFlowPyramidLevel', (level,), 'I', OF_CPP + ':842'),
            ('uOpticalFlowPyramidLevelCount', (OF_LEVELS,), 'I', OF_CPP + ':843'),
            ('iFrameIndex', (g['of_frame_index'],), 'i', OF_CPP + ':665-673 frames since the reset; above 5 (scene change detection is off anyway)'),
            ('backbufferTransferFunction', (g['transfer'],), 'I', OF_CPP + ':661'),
            ('minMaxLuminance', (f32(lo), f32(hi)), 'f', OF_CPP + ':662-663')]


def of_spd_constants(g):
    """cbOF_SPD of the luminance pyramid: (groups, rows)."""
    W, H = g['display']
    (sx, sy), off, nwg, mips = spd_setup(W, H, 4)                    # :737-744, ffxSpdSetup(..., 4)
    return (sx, sy), [('mips', (mips,), 'I', OF_CPP + ':744, :747 ffxSpdSetup(..., 4)'), ('numWorkGroups', (nwg,), 'I', OF_CPP + ':746'),
                      ('workGroupOffset', off, 'I', OF_CPP + ':748-749'), ('numWorkGroupOpticalFlowInputPyramid', (nwg,), 'I', OF_CPP + ':750')]


def pack(members, size, rows, pads=('_pad1', '_pad2', 'pad0_', 'pad1_', 'pad2_')):
    raw = bytearray(size)
    for name, v, t, _ in rows:
        struct.pack_into('<%d%s' % (len(v), {'u': 'I'}.get(t, t)), raw, members[name], *v)
    missing = set(members) - set(r[0] for r in rows) - set(pads)
    assert not missing, 'constant members not set: %s' % ', '.join(sorted(missing))
    return bytes(raw)


def uniform_members(name, index=0):
    return [b for b in json.load(open(os.path.join(ref.FSR_DIR, name + '.json')))['bindings'] if b['kind'] == 'uniform'][index]


NFILL = {'own': 1, 'blend': 2, 'inpaint': 3}                        # FSR_NFILL's fills (tools/fsr/build.py's NFILL_VARIANTS)


def nfill_suffix(fill, ramp):
    """The kernels' suffix of a fill and ramp: '' for int18's own pixel without a ramp, else build.py's nfill_suffix."""
    return '' if (fill, ramp) == ('own', 0) else '_nf%d' % NFILL[fill] + ('r%d' % ramp if ramp else '')


class Chain:
    def __init__(self, prev, cur, vectors, depth, game=None, given=None, log=print, snapshots=True, search='model', hud=None, edge=False, dm=False,
                 border=False, of='full', hud_prev=None, sil=False, hud_fall=False, still=False, shadow=False, hold=False, prevz=None,
                 prevz_test='', shade=False, edgefield=False, light=False, lightz=False, slide=False, stillfield=False,
                 pxlight=False, pxband=False, ovclean=False, ov_saves=None, pxsplit=False, hudcoarse=False, nfill='own', nramp=0,
                 place=False, lightmv=False, placegate=False, stillland=0, straddle=False, uimotion=False):
        self.g = dict(GAME, **(game or {}))
        self.given, self.log, self.snapshots, self.search = dict(given or {}), log, snapshots, search
        for k, v in self.given.items():
            if k != 'optical_flow' and not isinstance(v, dict):
                raise SystemExit('given: %s is no pass label with a dict of resources (see the docstring)' % k)
        rw, rh = self.g['render']; dw, dh = self.g['display']
        self.hdr = prev.dtype == np.uint32                                # HDR: the display buffers' 10-bit words
        cf = 'rgb10a2' if self.hdr else 'rgba8'
        assert prev.dtype == cur.dtype and prev.shape == cur.shape and prev.shape[:2] == (dh, dw) and \
            prev.shape[2:] in (((), (1,)) if self.hdr else ((4,),)), (prev.dtype, prev.shape, cur.shape)
        assert vectors.shape == (rh, rw, 2) and depth.shape == (rh, rw), (vectors.shape, depth.shape)
        self.res, self.passes, self.after = {}, [], {}
        I = self.img
        I('prev_color', cf, prev); I('cur_color', cf, cur)
        I('game_vectors', 'rg16f', vectors.astype(np.float16)); I('game_depth', 'r32f', depth.astype(F32))
        I('distortion_field', 'rg8', size=(1, 1))                        # FI .cpp:422-423 default distortion field, 0
        I('scd', 'r32ui', size=(3, 1))                                   # scene change detection's output, never written here
        I('confidence', 'r32f', size=(1, 1))                             # r_optical_flow_confidence: never registered (FI .cpp:559)
        I('dummy', 'rgba16f', size=(1, 1))                               # pyramid bindings 11 and 12: SPD writes 11 levels
        self.hud = hud is not None                                       # the HUD variants (ffx-hud.patch) of two passes
        self.edge = edge                                                 # fi_interpolate's edge variant (ffx-edge.patch)
        self.dm = dm                                                     # fi_disocclusion_mask's half-vector variant (ffx-dm.patch)
        self.sil = sil                                                   # and its depth estimate from the field entry (ffx-sil.patch)
        assert not sil or dm, 'the FSR_SIL kernel is built on top of the FSR_DM one'
        self.still = still                                               # and its test against still occluders (ffx-still.patch)
        self.shadow = shadow                                             # shadow_decide.comp and fi_interpolate's zero-motion path (ffx-shadow.patch)
        assert not shadow or of != 'off', 'FSR_SHADOW reads the optical flow\'s luma pyramids'
        assert not still or dm, 'the FSR_STILL kernel is built on top of the FSR_DM one'
        self.hold = hold                                                 # the per-pixel hold (ffx-hold.patch)
        assert not hold or (dm and sil and still and not shadow), 'the FSR_HOLD kernels are built on FSR_DM, FSR_SIL and FSR_STILL, without FSR_SHADOW'
        self.shade = shade                                               # fi_interpolate's shading of one-sided samples (ffx-shade.patch)
        self.edgefield = edgefield                                       # the field continued past the leaving edge (ffx-edgefield.patch)
        self.light = light                                               # samples take the light of the place (ffx-light.patch, light.comp)
        assert not light or not (hold or shadow or edge or shade), 'the FSR_LIGHT kernels are not built with the hold, the shadow, the edge or the shade'
        self.lightz = lightz                                             # the light rule gated by depth (ffx-lightz.patch)
        self.slide = slide                                               # its stillness with a small slide (ffx-slide.patch)
        assert not slide or lightz, 'the FSR_SLIDE kernel is built on FSR_LIGHTZ'
        self.stillfield = stillfield                                     # a thing standing still on screen kept in the field (ffx-stillfield.patch)
        self.pxlight = pxlight                                           # the light of the place per pixel after fi_inpainting (pxl_mean, pxl_apply)
        self.pxband = pxband                                             # and its band rule at a screen edge (pxl_mean_rgb, pxl_apply_band)
        assert not pxband or pxlight, 'FSR_PXBAND is built on FSR_PXLIGHT'
        self.pxsplit = pxsplit                                           # pxl_apply_band as two passes, the step and the band rule
        assert not pxsplit or pxband, 'FSR_PXSPLIT splits FSR_PXBAND\'s pxl_apply_band'
        self.hudcoarse = hudcoarse                                       # fi_interpolate's HUD tests behind hud_coarse.comp's bits
        assert not hudcoarse or (slide and hud_fall), 'the FSR_HUDCOARSE kernel is built on FSR_SLIDE and FSR_HUDFALL'
        self.lightmv = lightmv                                           # the slide and pxl_apply's step rule ramped in with the motion
        assert not lightmv or slide, 'the FSR_LIGHTMV kernel is built on FSR_SLIDE'
        assert not stillfield or edgefield, 'the FSR_STILLFIELD kernel is built on FSR_EDGEFIELD'
        self.stillland = int(stillland)                                  # and where its own half vector lands, a relative colour test (ffx-stillland.patch)
        assert self.stillland in (0, 1, 2, 3) and (not self.stillland or stillfield), 'the FSR_STILLLAND kernels (1, 2, 3) are built on FSR_STILLFIELD'
        self.straddle = straddle                                         # the light rule's straddle term, gated by a second bit plane (ffx-straddle.patch)
        assert straddle in (False, True, 0, 1, 2), 'straddle: False, True (1) or 2'
        assert not straddle or (lightz and slide and not lightmv), 'the FSR_STRADDLE kernels are built on FSR_LIGHTZ and FSR_SLIDE (not FSR_LIGHTMV)'
        self.uim = dict(UIMOTION, **(uimotion if isinstance(uimotion, dict) else {})) if uimotion else None   # UI moves with the world
        assert not uimotion or (hudcoarse and straddle == 2 and hud_fall), 'the FSR_UIMOTION kernel is built on FSR_HUDCOARSE, FSR_STRADDLE=2 and FSR_HUDFALL'
        self.place = place                                               # the light of the place below a still vehicle (pxl_place)
        assert not place or (hud is None or hud_prev is not None), 'FSR_PLACE with the HUD layer needs the kept HUD coverage (FSR_HUDPREV)'
        self.placegate = placegate                                       # pxl_place_need first: the blocks the apply can read
        assert not placegate or place, 'FSR_PLACEGATE gates FSR_PLACE\'s passes'
        # FSR_NFILL (ffx-nfill.patch, pxl_apply.comp's PXL_NFILL): the fill where neither frame is painted at a screen edge
        assert nfill in NFILL and nramp in (0, 8, 16), (nfill, nramp)
        self.nfill = nfill_suffix(nfill, nramp)
        assert not self.nfill or (slide and not hudcoarse and not pxsplit and not lightmv and not straddle), \
            'the FSR_NFILL kernels are built on FSR_SLIDE, not with FSR_HUDCOARSE, FSR_PXSPLIT, FSR_LIGHTMV or FSR_STRADDLE'
        assert not lightz or (light and dm and sil and still and (prevz is None or prevz_test in ('b', 'h', 'v', 'j', 'k'))), \
            'the FSR_LIGHTZ kernels are built on FSR_LIGHT, FSR_DM, FSR_SIL and FSR_STILL, with FSR_PREVZ only as its velocity test (b, h, v)'
        assert not shade or not (hold or shadow or edge), 'the FSR_SHADE kernels are not built with the hold, the shadow or the edge (PC: fi_interpolate_shade, no HUD)'
        self.prevz = prevz is not None                                   # the mask reads the previous list's kept image (ffx-prevz.patch)
        assert not self.prevz or (dm and sil and not hold), 'the FSR_PREVZ=2 kernels are built on FSR_DM and FSR_SIL (with or without FSR_STILL), not FSR_HOLD'
        assert prevz_test in ('', 'a', 'b', 'h', 'v', 'j', 'k'), prevz_test   # h: b where FSR keeps the current frame (FSR_PREVZ=4); v: and the texel shows the entry's surface (5); j: and the kept field jumps (6); k: j with the bound 0.35
        self.prevz_test = prevz_test
        if self.prevz:
            kw, kh = cd(self.g['render'][0], 2), cd(self.g['render'][1], 2)
            assert prevz.shape == (kh, kw, 4), (prevz.shape, (kh, kw, 4))
            I('prevz_kept', 'rgba16f', prevz.astype(np.float16))
        self.border = border                                             # the frames' border repaired first (border_repair.comp)
        assert of in ('full', 'lite', 'lite2', 'off'), of
        self.of = of                                                     # FSR_OF: how much of the optical flow runs
        if self.hud:
            assert hud.shape == (dh, dw, 4) and hud.dtype == np.uint8, (hud.shape, hud.dtype)
            I('hud_layer', 'rgba8', hud)
        self.hud_prev = hud_prev is not None                             # fi_interpolate_hudprev (ffx-hudprev.patch)
        if self.hud_prev:
            assert self.hud and not edge, 'hud_prev needs hud and has no edge variant'
            assert hud_prev.shape == (dh // 2, dw // 2) and hud_prev.dtype == np.uint8, (hud_prev.shape, hud_prev.dtype)
            I('hud_prev', 'r8', hud_prev)
        self.hud_fall = hud_fall                                         # fi_interpolate_hudfall (ffx-hudfall.patch)
        assert not hud_fall or self.hud_prev, 'hud_fall is built on the hud_prev kernel'
        self.ovclean = ovclean                                           # LPZ's box in the previous frame, marked in hud_prev (ov_mark.comp)
        assert not ovclean or self.hud_prev, 'ovclean: the marks are in hud_prev (with hud= and hud_prev=)'
        assert not ovclean or stillfield, 'ovclean: the game vector field\'s *_ov kernel is built on FSR_STILLFIELD\'s (build.py\'s fiefsov)'
        assert ov_saves is None or ovclean, 'ov_saves: with ovclean=True'
        if ovclean:                                                      # the clean pixels under the rectangles (SAVE_OV, SAVE_MN)
            for name, (x, y, w, h), v in zip(('save_ov', 'save_mn'), OV_RECTS, ov_saves or (None, None)):
                assert v is None or (v.dtype == prev.dtype and v.shape[:2] == (h, w)), (name, None if v is None else v.shape)
                I(name, cf, v) if v is not None else I(name, cf, size=(w, h))
        # cbFI and the two cbInpaintingPyramid blocks
        self.cb_fi_rows = fi_constants(self.g)
        fi_cb = uniform_members('fi_interpolate')
        self.cb_fi = pack(fi_cb['members'], fi_cb['bytes'], self.cb_fi_rows)
        pyr = uniform_members('fi_compute_inpainting_pyramid', 1)
        self.cb_pyr_rows = pyramid_constants(self.g)
        # counters: [COUNTER_SPD, COUNTER_FRAME_INDEX_SINCE_LAST_RESET] (callbacks_hlsl.h:38-39). fi_setup zeroes the
        # first and adds one to the second, so it holds frames_since_reset afterwards. Below 10 fi_interpolate ignores
        # the optical flow, at 0 it copies the current frame.
        self.res['counters'] = ref.Buf(struct.pack('<2I', 0, max(0, self.g['frames_since_reset'] - 1)))
        cw, ch = cd(dw, 8), cd(dh, 8)
        scale = [F32(x) for x in dict((r[0], r[1]) for r in self.cb_fi_rows)['opticalFlowScale']]
        self.flow_size = tuple(int((F32(1) / s) / F32(8)) for s in scale)            # how the shaders size the flow
        if self.flow_size != (cw, ch):
            self.log('NOTE  the shaders take the flow as %dx%d with this opticalFlowScale, the flow image is %dx%d' % (self.flow_size + (cw, ch)))

    # resources
    def img(self, name, fmt, data=None, size=None, mips=1):
        self.res[name] = im = ref.Img(fmt, data, size=size, mips=mips)
        return im

    def get(self, name):
        r = self.res[name]
        if isinstance(r, ref.Buf): return np.frombuffer(r.data, '<u4').copy()
        return r.data.copy() if r.mips == 1 else [l[..., 0].copy() if l.shape[2] == 1 else l.copy() for l in r.levels]

    @property
    def images(self): return {k: self.get(k) for k in self.res}

    def _set(self, name, value):
        r = self.res[name]
        if isinstance(r, ref.Buf): r.data = np.asarray(value, '<u4').tobytes(); return
        levels = value if isinstance(value, (list, tuple)) else [value]
        for l, v in enumerate(levels):
            v = np.asarray(v, dtype=r.levels[l].dtype)
            r.levels[l] = v.reshape(r.levels[l].shape)

    def clear(self, name, value=0, src=''):
        """A clear job of the SDK's: every level to value (a float's bits for the r32ui depth images); a buffer (FSR_PLACEGATE's
        bitmap) to zeroes."""
        r = self.res[name]
        if isinstance(r, ref.Buf):
            assert value == 0, (name, value)
            r.data = bytes(len(r.data))
        else:
            for l in r.levels: l[...] = value
        self.passes.append(dict(name='clear', label='clear ' + name, groups=None, binds=[(name, name)], ms=0, src=src))

    def dispatch(self, kernel, groups, binds, label=None, src='', push=None):
        """binds: binding name (cb0, cb1 for the constant blocks) -> resource name, (name, level), or bytes. push: the
        kernel's push-constant dwords (this directory's own kernels)."""
        label = label or kernel
        meta = json.load(open(os.path.join(ref.FSR_DIR, kernel + '.json')))
        writes = []
        for b in meta['bindings']:
            if b['kind'] in ('image', 'buffer') and b['name'].startswith('rw_'):
                r = binds[b['name']]
                writes.append(r[0] if isinstance(r, tuple) else r)
        writes = list(dict.fromkeys(w for w in writes if w != 'dummy'))
        entry = dict(name=kernel, label=label, groups=tuple(groups), src=src,
                     binds=[(k, v if isinstance(v, (str, tuple)) else '%d-byte block' % len(v)) for k, v in binds.items()])
        if label in self.given:
            missing = set(writes) - set(self.given[label])
            if missing: raise SystemExit('given %s lacks %s' % (label, ', '.join(sorted(missing))))
            for w in writes: self._set(w, self.given[label][w])
            entry.update(ms=0, given=True)
        else:
            res = {}
            for k, v in binds.items():
                if isinstance(v, bytes): res[k] = v
                elif isinstance(v, tuple): res[k] = (self.res[v[0]], v[1])
                else: res[k] = self.res[v]
            t = time.time()
            ref.run(kernel, tuple(groups) + (1,) * (3 - len(groups)), res, push)
            entry['ms'] = 1000 * (time.time() - t)
        self.passes.append(entry)
        if self.snapshots: self.after[label] = {w: self.get(w) for w in writes}
        self.log('  %-44s groups %-11s %8.0f ms%s' % (label, 'x'.join(map(str, groups)), entry['ms'], '  (given)' if entry.get('given') else ''))

    def repair_border(self):
        """FSR_BORDER=repair: border_repair.comp on both frames, as the console's list runs it first (tools/fsr/sequence.py):
        one thread a column or a row, w + h threads in groups of 64, the display size as its two push dwords."""
        dw, dh = self.g['display']
        for which in ('prev', 'cur'):
            self.dispatch('border_repair', (cd(dw + dh, 64), 1), {'rw_frame': which + '_color'}, 'border_repair (%s)' % which,
                          'tools/fsr/border_repair.comp (FSR_BORDER=repair)', push=[dw, dh])

    # the optical flow, ffx_opticalflow.cpp dispatch() :625-940, for an even frame (resourceFrameIndex & 1 == 0)
    def optical_flow(self):
        g = self.g
        W, H = g['display']
        LS = [(W >> l, H >> l) for l in range(OF_LEVELS)]                # luma pyramid: display size halved (getInternalResourceDescriptions :279-)
        FS = [(cd(W, 8), cd(H, 8))]                                      # GetOpticalFlowTextureSize :247-252
        for l in range(1, OF_LEVELS): FS.append(((FS[-1][0] + 1) // 2, (FS[-1][1] + 1) // 2))   # :829-836
        self.img('optical_flow', 'rg16i', size=FS[0])                    # the shared "optical flow vector", provider :147
        if 'optical_flow' in self.given:
            self._set('optical_flow', self.given['optical_flow'])
            self.log('  optical flow                                  (given)')
            return
        for l, (w, h) in enumerate(LS):
            self.img('luma_prev_%d' % l, 'r8ui', size=(w, h)); self.img('luma_cur_%d' % l, 'r8ui', size=(w, h))
        for l, (w, h) in enumerate(FS):
            self.img('flow_1_%d' % l, 'rg16i', size=(w, h)); self.img('flow_2_%d' % l, 'rg16i', size=(w, h))
        cbof = uniform_members('of_prepare_luma')
        def cb_of(level):
            rows = of_constants(g, level)
            return pack(cbof['members'], cbof['bytes'], rows), rows
        (sx, sy), spd_rows = of_spd_constants(g)
        spd = uniform_members('of_compute_luminance_pyramid', 1)
        cb_spd = pack(spd['members'], spd['bytes'], spd_rows)
        self.cb_of_rows = dict(cbOF=cb_of(0)[1], cbOF_SPD=spd_rows)
        # the previous frame's luma pyramid is what this frame's dispatch made a frame earlier: the same two passes
        for which, color in (('prev', 'prev_color'), ('cur', 'cur_color')):
            self.dispatch('of_prepare_luma', (cd(cd(W, 2), 16), cd(cd(H, 2), 16)),
                          {'r_input_color': color, 'rw_optical_flow_input': 'luma_%s_0' % which, 'cb0': cb_of(0)[0]},
                          'of_prepare_luma (%s)' % which, OF_CPP + ':785-793')
            b = {'rw_optical_flow_input': 'luma_%s_0' % which, 'cb0': cb_of(0)[0], 'cb1': cb_spd}
            for l in range(1, OF_LEVELS): b['rw_optical_flow_input_level_%d' % l] = 'luma_%s_%d' % (which, l)
            self.dispatch('of_compute_luminance_pyramid', (sx, sy), b, 'of_compute_luminance_pyramid (%s)' % which, OF_CPP + ':796-803')
        # :822-825 for an even frame: the pair by the parity of the level being worked on, the image by the level it is
        # of (the scale pass writes level l - 1 of level l's pair B, which is level l - 1's pair A)
        A = lambda l, at=None: 'flow_%d_%d' % (1 if l % 2 == 0 else 2, l if at is None else at)
        B = lambda l, at=None: 'flow_%d_%d' % (2 if l % 2 == 0 else 1, l if at is None else at)
        for l in range(OF_LEVELS - 1, {'full': -1, 'lite': 0, 'lite2': 1}[self.of], -1):
            # FSR_OF=lite: level 0's search and filter are left out; level 1's scale pass (the filtered level-1 vectors,
            # each the best of four neighbours by a 4x4 luma match, times 2: display pixels on level 0's grid) writes the
            # shared optical flow vector instead of level 0's search image
            cb = cb_of(l)[0]
            lw, lh = LS[l]; fw, fh = FS[l]
            search = {'r_optical_flow_input': 'luma_cur_%d' % l, 'r_optical_flow_previous_input': 'luma_prev_%d' % l,
                      'rw_optical_flow': A(l), 'rw_optical_flow_scd_output': 'scd', 'cb0': cb}
            if self.search == 'model': self.search_model(l, (cd(cd(lw, 4) * 16, 64), cd(lh, 16)), search, FS[l])
            else: self.dispatch('of_compute_optical_flow_advanced_v5', (cd(cd(lw, 4) * 16, 64), cd(lh, 16)), search,
                                'of_search (level %d)' % l, OF_CPP + ':853-866')
            self.dispatch('of_filter_optical_flow_v5', (cd(fw, 16), cd(fh, 4)),
                          {'r_optical_flow_previous': A(l), 'rw_optical_flow': B(l) if l else 'optical_flow', 'cb0': cb},
                          'of_filter (level %d)' % l, OF_CPP + ':869-892')
            if l:
                self.dispatch('of_scale_optical_flow_advanced_v5', (cd(FS[l - 1][0], 4), cd(FS[l - 1][1], 4)),
                              {'r_optical_flow_input': 'luma_cur_%d' % l, 'r_optical_flow_previous_input': 'luma_prev_%d' % l,
                               'r_optical_flow': B(l), 'rw_optical_flow_next_level': 'optical_flow' if self.of == 'lite' and l == 1 else B(l, l - 1),
                               'rw_optical_flow_scd_output': 'scd', 'cb0': cb},
                              'of_scale (level %d)' % l, OF_CPP + ':899-917')
        if self.of == 'lite2':
            # FSR_OF=lite2: level 1 neither searched nor filtered; its scale pass refines level 2's upscaled vectors (the
            # image level 1's search would have started from) onto level 0's grid
            self.dispatch('of_scale_optical_flow_advanced_v5', (cd(FS[0][0], 4), cd(FS[0][1], 4)),
                          {'r_optical_flow_input': 'luma_cur_1', 'r_optical_flow_previous_input': 'luma_prev_1',
                           'r_optical_flow': A(1), 'rw_optical_flow_next_level': 'optical_flow',
                           'rw_optical_flow_scd_output': 'scd', 'cb0': cb_of(1)[0]},
                          'of_scale (level 1)', OF_CPP + ':899-917')

    def search_model(self, l, groups, binds, fsize):
        """STAND-IN for of_compute_optical_flow_advanced_v5 on lavapipe: its reductions (ffxWaveMin, ffxWaveSum and the
        exchange through sWaveMin[waveId ^ 1]) assume waves of 32 or 64 lanes, and lavapipe's subgroups have 8 or 16,
        so the kernel computes something else there (on this capture 7 to 15% of the blocks equal). check-of.py's model
        of the search equals what the console's RADV kernel computed in every texel of two captures; it is run in its
        place, with what the kernel would read: the two luma levels and the vector the scale pass left in its image."""
        out = binds['rw_optical_flow']
        label = 'of_search (level %d)' % l
        if label in self.given: self._set(out, self.given[label][out]); ms = 0
        else:
            co = check_of()
            t = time.time()
            hint = None if l == OF_LEVELS - 1 else self.res[out].data.astype(np.int32)
            v = co.search(self.res['luma_cur_%d' % l].data.astype(np.int32), self.res['luma_prev_%d' % l].data.astype(np.int32), hint, fsize, l == 0)
            self._set(out, v.astype(np.int16))
            ms = 1000 * (time.time() - t)
        self.passes.append(dict(name='of_compute_optical_flow_advanced_v5', label=label, groups=tuple(groups), ms=ms, model=True,
                                src=OF_CPP + ':853-866', binds=[(k, v if isinstance(v, str) else '%d-byte block' % len(v)) for k, v in binds.items()]))
        if self.snapshots: self.after[label] = {out: self.get(out)}
        self.log('  %-44s groups %-11s %8.0f ms  (numpy model of check-of.py, not the kernel)' % (label, 'x'.join(map(str, groups)), ms))

    # the interpolation: ffxFrameInterpolationPrepare (FI .cpp:910-993), then ffxFrameInterpolationDispatch (:995-1350)
    def interpolation(self):
        g = self.g
        rw, rh = g['render']; dw, dh = g['display']
        fw, fh = cd(dw, 8), cd(dh, 8)
        I = self.img
        I('dilated_depth', 'r32f', size=(rw, rh)); I('dilated_motion_vectors', 'rg16f', size=(rw, rh))      # FI .cpp:429-432
        I('reconstructed_depth_previous_frame', 'r32ui', size=(rw, rh))                                     # :433
        I('reconstructed_depth_interpolated_frame', 'r32ui', size=(rw, rh))                                 # :410
        I('game_motion_vector_field_x', 'r32ui', size=(rw, rh)); I('game_motion_vector_field_y', 'r32ui', size=(rw, rh))   # :411-412
        I('optical_flow_motion_vector_field_x', 'r32ui', size=(fw, fh)); I('optical_flow_motion_vector_field_y', 'r32ui', size=(fw, fh))  # :415-416
        I('inpainting_pyramid', 'rgba16f', size=(dw // 2, dh // 2), mips=PYR_MIPS)                         # :413
        I('inpainting_mask', 'r8', size=(dw, dh)); I('disocclusion_mask', 'rg8', size=(rw, rh))             # :418-419
        I('output', 'rgb10a2' if self.hdr else 'rgba8', size=(dw, dh))   # the generated frame: a display buffer here
        cb = self.cb_fi
        depth_clear = 0 if g['inverted'] else struct.unpack('<I', struct.pack('<f', 1.0))[0]
        rgx, rgy = cd(rw, 8), cd(rh, 8)                                  # :974-975, :1155-1156
        dgx, dgy = cd(dw, 8), cd(dh, 8)                                  # :1152-1153
        ogx, ogy = int(F32(dw) / F32(8) + 7) // 8, int(F32(dh) / F32(8) + 7) // 8     # :1158-1159
        # Prepare
        self.clear('reconstructed_depth_previous_frame', depth_clear, FI_CPP + ':963-972')
        self.dispatch('fi_reconstruct_and_dilate', (rgx, rgy),
                      {'r_input_motion_vectors': 'game_vectors', 'r_input_depth': 'game_depth',
                       'rw_reconstructed_depth_previous_frame': 'reconstructed_depth_previous_frame',
                       'rw_dilated_motion_vectors': 'dilated_motion_vectors', 'rw_dilated_depth': 'dilated_depth', 'cb0': cb},
                      src=FI_CPP + ':977')
        # Dispatch
        self.dispatch('fi_setup', (rgx, rgy),
                      {'r_optical_flow_scd': 'scd', 'rw_game_motion_vector_field_x': 'game_motion_vector_field_x',
                       'rw_game_motion_vector_field_y': 'game_motion_vector_field_y',
                       'rw_optical_flow_motion_vector_field_x': 'optical_flow_motion_vector_field_x',
                       'rw_optical_flow_motion_vector_field_y': 'optical_flow_motion_vector_field_y',
                       'rw_disocclusion_mask': 'disocclusion_mask', 'cb0': cb, 'rw_counters': 'counters'}, src=FI_CPP + ':1190')
        for n in ('game_motion_vector_field_x', 'game_motion_vector_field_y', 'optical_flow_motion_vector_field_x', 'optical_flow_motion_vector_field_y'):
            self.clear(n, 0, FI_CPP + ':1220-1233')
        self.clear('reconstructed_depth_interpolated_frame', depth_clear, FI_CPP + ':1236-1248')
        self.dispatch('fi_reconstruct_previous_depth', (rgx, rgy),
                      {'r_dilated_motion_vectors': 'dilated_motion_vectors', 'r_dilated_depth': 'dilated_depth',
                       'r_current_interpolation_source': 'cur_color', 'r_input_distortion_field': 'distortion_field',
                       'rw_reconstructed_depth_interpolated_frame': 'reconstructed_depth_interpolated_frame', 'cb0': cb}, src=FI_CPP + ':1250')
        # FSR_OVCLEAN=1: both field passes as their *_ov variants (ffx-ovclean.patch), the previous frame from the saves where
        # a filter tap lies on a mark
        ov = '_ov' if self.ovclean else ''
        land = '_land%d' % self.stillland if self.stillland else ''      # FSR_STILLLAND (ffx-stillland.patch)
        self.dispatch('fi_game_motion_vector_field' + ('_edgefield' + ('_stillfield' + land if self.stillfield else '') if self.edgefield else '') + ov, (rgx, rgy),
                      {'r_dilated_motion_vectors': 'dilated_motion_vectors', 'r_dilated_depth': 'dilated_depth',
                       'r_previous_interpolation_source': 'prev_color', 'r_current_interpolation_source': 'cur_color',
                       'r_input_distortion_field': 'distortion_field', 'rw_game_motion_vector_field_x': 'game_motion_vector_field_x',
                       'rw_game_motion_vector_field_y': 'game_motion_vector_field_y', 'cb0': cb, **self.ov_field_binds()},
                      label='fi_game_motion_vector_field', src=FI_CPP + ':1251')
        self.pyramid('fi_compute_game_vector_field_inpainting_pyramid', 'game',
                     {'r_game_motion_vector_field_x': 'game_motion_vector_field_x', 'r_game_motion_vector_field_y': 'game_motion_vector_field_y'},
                     FI_CPP + ':1193-1215, :1253')
        if self.of != 'off': self.dispatch('fi_optical_flow_vector_field' + ov, (ogx, ogy),
                      {'r_optical_flow': 'optical_flow', 'r_optical_flow_confidence': 'confidence', 'r_dilated_depth': 'dilated_depth',
                       'r_previous_interpolation_source': 'prev_color', 'r_current_interpolation_source': 'cur_color',
                       'rw_optical_flow_motion_vector_field_x': 'optical_flow_motion_vector_field_x',
                       'rw_optical_flow_motion_vector_field_y': 'optical_flow_motion_vector_field_y', 'cb0': cb, **self.ov_field_binds()},
                      label='fi_optical_flow_vector_field', src=FI_CPP + ':1255')
        if self.hold:
            # FSR_HOLD=1: the gate's depth part, one bit per render texel, two words per group of 8 x 8
            self.res['hold_gate'] = ref.Buf(bytes(4 * hold_gate_words(rw, rh)))
        if self.lightz:
            # FSR_LIGHTZ=1: the mask writes the gate's bits behind light.comp's words, into the buffer fi_interpolate reads
            # FSR_STRADDLE=1: and the second bit plane behind hud_coarse's words (whole rows through straddle_end)
            # FSR_UIMOTION=1: and the MOVING bits behind it (ui_motion_base)
            self.res['light'] = ref.Buf(bytes(4 * (ui_motion_end(dw, dh, rw, rh) if self.uim else straddle_words(dw, dh, rw, rh) if self.straddle else
                                                   hud_coarse_end(dw, dh, rw, rh) if self.hudcoarse else light_words(dw, dh, rw, rh, True))))
        if self.hudcoarse:
            # FSR_HUDCOARSE=1: two bits a cell of 8 x 8 display pixels where fi_interpolate's HUD tests can be true, behind
            # the gate's bits in the same buffer (tools/fsr/hud_coarse.comp; ffx-hudcoarse.patch reads them)
            cw, ch = cd(dw, 8), cd(dh, 8)
            self.dispatch('hud_coarse', (cd(cw, 16), ch), {'hud_layer': 'hud_layer', 'hud_prev': 'hud_prev', 'rw_coarse': 'light'},
                          'hud_coarse', 'tools/fsr/hud_coarse.comp (FSR_HUDCOARSE=1)',
                          push=[dw, dh, hud_coarse_base(dw, dh, rw, rh), cd(cw, 16), cw, ch])
        if self.uim:
            # FSR_UIMOTION=1: tools/fsr/ui_motion.comp's classification, on the layer and the kept coverage (hud_coarse's bits
            # say where to fetch them) and the game's vectors, before the mask writes its planes into the light buffer
            L, u, tail = uimotion.lay(dw, dh), self.uim, ui_motion_base(dw, dh, rw, rh)
            self.res['ui_motion'] = ref.Buf(bytes(4 * ui_motion_words(dw, dh)))
            src = 'tools/fsr/ui_motion.comp (FSR_UIMOTION=1, %s)'
            self.dispatch('ui_pack', (L['pw'], L['ty']), {'hud_layer': 'hud_layer', 'hud_prev': 'hud_prev', 'light': 'light', 'rw_uim': 'ui_motion'},
                          'ui_pack', src % 'UI_PACK', push=[dw, dh, hud_coarse_base(dw, dh, rw, rh), cd(cw, 16), f32bits(uimotion.A_T), f32bits(uimotion.M_T)])
            self.dispatch('ui_tiles', (L['tx'], L['ty']), {'game_vectors': 'game_vectors', 'rw_uim': 'ui_motion', 'rw_light': 'light'},
                          'ui_tiles', src % 'UI_TILES', push=[dw, dh, rw | rh << 16, tail, ui_tiles_rules(u), f32bits(uimotion.LIMIT * uimotion.LIMIT)])
            self.dispatch('ui_vote', (L['tx'], L['ty']), {'rw_uim': 'ui_motion', 'rw_light': 'light'},
                          'ui_vote1', src % 'UI_VOTE, round 1', push=[dw, dh, L['t0'], L['t1'], ui_vote_flags(u, 1), tail])
            self.dispatch('ui_vote', (L['tx'], L['ty']), {'rw_uim': 'ui_motion', 'rw_light': 'light'},
                          'ui_vote2', src % 'UI_VOTE, round 2', push=[dw, dh, L['t1'], L['t0'], ui_vote_flags(u, 2), tail])
            self.dispatch('ui_vote', (L['tx'], L['ty']), {'rw_uim': 'ui_motion', 'rw_light': 'light'},
                          'ui_hold', src % 'UI_VOTE, the element\'s hold and the lists', push=[dw, dh, L['t0'], L['t2'], ui_vote_flags(u, 3), tail])
        self.dispatch('fi_disocclusion_mask' + ('_dm' if self.dm else '') + ('_sil' if self.sil else '') + ('_still' + ('2' if self.still == 2 else '') if self.still else '') + ('_hold' if self.hold else '') + ('_lightz' if self.lightz else '')
                      + ('_prevz' + self.prevz_test if self.prevz else '') + ('_straddle' if self.straddle else ''), (rgx, rgy),
                      {'r_game_motion_vector_field_x': 'game_motion_vector_field_x', 'r_game_motion_vector_field_y': 'game_motion_vector_field_y',
                       'r_reconstructed_depth_previous_frame': 'reconstructed_depth_previous_frame', 'r_dilated_depth': 'dilated_depth',
                       'r_reconstructed_depth_interpolated_frame': 'reconstructed_depth_interpolated_frame',
                       'r_inpainting_pyramid': 'inpainting_pyramid', 'r_input_distortion_field': 'distortion_field',
                       'rw_disocclusion_mask': 'disocclusion_mask', 'cb0': cb,
                       **({'r_dilated_motion_vectors': 'dilated_motion_vectors'} if self.still else {}),
                       **({'rw_hold_gate': 'hold_gate'} if self.hold else {}),
                       **({'rw_light_gate': 'light'} if self.lightz else {}),
                       **({'r_prevz_kept': 'prevz_kept'} if self.prevz else {})},
                      'fi_disocclusion_mask', src=FI_CPP + ':1257' + (' (half-vector variant)' if self.dm else '') + (' (silhouette variant)' if self.sil else '')
                      + (' (still-occluder variant%s)' % (' 2' if self.still == 2 else '') if self.still else '') + (' (hold gate)' if self.hold else '') + (' (light gate)' if self.lightz else '')
                      + (' (previous frame kept%s)' % (', test ' + self.prevz_test if self.prevz_test else '') if self.prevz else '')
                      + (' (straddle gate)' if self.straddle else ''))
        hud, hb = ('_hud', {'r_hud_layer': 'hud_layer'}) if self.hud else ('', {})
        hp, hpb = ('fall' if self.hud_fall else 'prev', {'r_hud_previous': 'hud_prev'}) if self.hud_prev else ('', {})
        sb = {}
        if self.shadow:
            # FSR_SHADOW=1: where the picture stands still on screen under moving vectors (a car's shadow), decided per
            # 16 x 16 display pixels on the luma pyramids' levels 4 and 3, one word a block into a buffer whose rows are
            # the grid's width rounded up to 64 words (tools/fsr/shadow_decide.comp); fi_interpolate_*shadow reads it
            sgw, sgh = cd(dw, 16), cd(dh, 16)
            self.res['still_shadow'] = ref.Buf(bytes(4 * ((sgw + 63) & ~63) * sgh))
            # the previous frame's levels 3 and 4 from the previous frame itself (tools/fsr/shadow_luma.comp), not from the
            # optical flow's pyramid of the frame before: on the console that one was older in 8 of 11 captures of run 65
            self.img('shadow_prev_4', 'r8ui', size=(dw >> 4, dh >> 4)); self.img('shadow_prev_3', 'r8ui', size=(dw >> 3, dh >> 3))
            self.dispatch('shadow_luma', (cd(dw >> 3, 8), cd(dh >> 3, 4)),
                          {'prev_color': 'prev_color', 'rw_prev4': 'shadow_prev_4', 'rw_prev3': 'shadow_prev_3'},
                          'shadow_luma', 'tools/fsr/shadow_luma.comp (FSR_SHADOW=1)', push=[dw, dh, dw >> 3, dh >> 3, dw >> 4, dh >> 4])
            self.dispatch('shadow_decide', (cd(sgw, 8), cd(sgh, 4)),
                          {'prev4': 'shadow_prev_4', 'cur4': 'luma_cur_4', 'prev3': 'shadow_prev_3', 'cur3': 'luma_cur_3',
                           'dilated_mv': 'dilated_motion_vectors', 'rw_decision': 'still_shadow'},
                          'shadow_decide', 'tools/fsr/shadow_decide.comp (FSR_SHADOW=1)', push=[rw, rh, dw, dh, sgw, sgh])
            sb = {'r_still_shadow': 'still_shadow'}
        if self.hold: sb = {'r_hold_gate': 'hold_gate'}
        if self.light:
            # FSR_LIGHT=1: the low-frequency light of both frames, one word a block of 16 x 16 display pixels (two 16-bit
            # floats, previous and current mean luma), rows of the grid's width rounded up to 64 words (tools/fsr/light.comp)
            lgw, lgh = cd(dw, 16), cd(dh, 16)
            if not self.lightz: self.res['light'] = ref.Buf(bytes(4 * light_words(dw, dh, rw, rh, False)))   # with it: made before the mask
            # FSR_OVCLEAN=1 (ovclean=True): light_ov, the previous frame inside LPZ's rectangles from the saves under them
            self.dispatch('light' + ('_ov' if self.ovclean else ''), (lgw, lgh),
                          dict({'prev_color': 'prev_color', 'cur_color': 'cur_color', 'rw_light': 'light'}, **self.ov_binds()),
                          'light', 'tools/fsr/light.comp (FSR_LIGHT=1)', push=[dw, dh, lgw, lgh, (lgw + 63) & ~63, 2])
            sb = {'r_light': 'light'}
        self.dispatch('fi_interpolate' + hud + hp + ('_edge' if self.edge else '') + ('_shadow' if self.shadow else '') + ('_hold' if self.hold else '') + ('_shade' if self.shade else '') + ('_lightz' + ('_slide' + ('_mv' if self.lightmv else '') if self.slide else '') if self.lightz else '_light' if self.light else '') + ('_hc' if self.hudcoarse else '') + (('_straddle2' if self.straddle == 2 else '_straddle') if self.straddle else '') + self.nfill + (self.uim['fi'] if self.uim else ''), (dgx, dgy),
                      dict({'r_game_motion_vector_field_x': 'game_motion_vector_field_x', 'r_game_motion_vector_field_y': 'game_motion_vector_field_y',
                            'r_optical_flow_motion_vector_field_x': 'optical_flow_motion_vector_field_x',
                            'r_optical_flow_motion_vector_field_y': 'optical_flow_motion_vector_field_y',
                            'r_previous_interpolation_source': 'prev_color', 'r_current_interpolation_source': 'cur_color',
                            'r_disocclusion_mask': 'disocclusion_mask', 'r_inpainting_pyramid': 'inpainting_pyramid',
                            'rw_output': 'output', 'rw_inpainting_mask': 'inpainting_mask', 'cb0': cb, 'r_counters': 'counters'}, **hb, **hpb, **sb),
                      'fi_interpolate', src=FI_CPP + ':1260' + (' (HUD variant)' if hud else '') + (' (previous HUD)' if hp else '') + (' (HUD fallback)' if self.hud_fall else '') + (' (edge variant)' if self.edge else '') + (' (shadow variant)' if self.shadow else '') + (' (hold variant)' if self.hold else ''))
        self.pyramid('fi_compute_inpainting_pyramid' + hud, 'color', dict({'r_output': 'output', 'r_inpainting_mask': 'inpainting_mask'}, **hb),
                     FI_CPP + ':1263-1284' + (' (HUD variant)' if hud else ''), 'fi_compute_inpainting_pyramid')
        self.dispatch('fi_inpainting', (dgx, dgy),
                      {'r_optical_flow_scd': 'scd', 'r_inpainting_pyramid': 'inpainting_pyramid', 'r_present_backbuffer': 'cur_color',
                       'r_current_interpolation_source': 'cur_color', 'rw_output': 'output', 'rw_inpainting_mask': 'inpainting_mask', 'cb0': cb},
                      src=FI_CPP + ':1286 (present backbuffer = current: no HUD-less colour, :1092-1093)')
        if self.pxlight:
            # FSR_PXLIGHT=1: tools/fsr/pxl_mean.comp (both frames' local light, one texel a 4 x 4 block) and pxl_apply.comp (the
            # generated frame's pixels, where FSR's two samples lie on either side of a light edge, from the side x is on);
            # after FSR's last write of the output, before anything reads it. With the HUD layer pxl_apply_hud.
            # FSR_PXBAND=1: pxl_mean_rgb (the light per colour channel too: an RGBA16F image twice as wide, two texels a
            # block) and pxl_apply_band (the band rule where one sample lies off screen)
            mw, mh = dw // 4, dh // 4
            self.img('pxl_mean', 'rgba16f' if self.pxband else 'rg16f', size=(2 * mw if self.pxband else mw, mh))
            # FSR_OVCLEAN=1 (ovclean=True): pxl_mean[_rgb]_ov, the previous frame inside LPZ's rectangles from the saves;
            # pxl_apply_hud_ov (pxl_apply_band_hud_ov), which also reads the kept HUD coverage and leaves pixels alone whose
            # previous-frame sample lies on LPZ's box (ov_mark.comp's marks in hud_prev)
            self.dispatch(('pxl_mean_rgb' if self.pxband else 'pxl_mean') + ('_ov' if self.ovclean else ''), (cd(mw, 8), cd(mh, 8)),
                          dict({'prev_color': 'prev_color', 'cur_color': 'cur_color', 'rw_pxl_mean': 'pxl_mean'}, **self.ov_binds()),
                          'pxl_mean', 'tools/fsr/pxl_mean.comp (FSR_PXLIGHT=1)', push=[dw, dh, mw, mh, 4, 0])
            binds = dict({'prev_color': 'prev_color', 'cur_color': 'cur_color', 'game_motion_vector_field_x': 'game_motion_vector_field_x',
                          'game_motion_vector_field_y': 'game_motion_vector_field_y', 'disocclusion_mask': 'disocclusion_mask',
                          'pxl_mean': 'pxl_mean', 'rw_output': 'output'}, **({'hud_layer': 'hud_layer'} if self.hud else {}),
                         **({'hud_prev': 'hud_prev'} if self.ovclean else {}))
            ov = '_ov' if self.ovclean else ''
            mv = '_mv' if self.lightmv else ''                           # FSR_LIGHTMV=1: the step rule ramped in with the motion
            if self.pxsplit:
                # FSR_PXSPLIT=1: pxl_apply_band as two passes, which write disjoint pixels and each read the output only at
                # the pixel it writes: the step rule (pxl_apply_rgb, the band rule's code left out) and the band rule alone
                # (pxl_band: where exactly one of FSR's samples lies off screen). tools/fsr/check-same.py pxsplit.
                self.dispatch('pxl_apply_rgb' + hud + ov + mv, (cd(dw, 8), cd(dh, 8)), binds,
                              'pxl_apply', 'tools/fsr/pxl_apply.comp (FSR_PXLIGHT=1, FSR_PXSPLIT=1: the step rule)', push=[dw, dh, rw, rh, mw, mh])
                self.dispatch('pxl_band' + hud + ov, (cd(dw, 8), cd(dh, 8)), binds,
                              'pxl_band', 'tools/fsr/pxl_apply.comp (FSR_PXBAND=1, FSR_PXSPLIT=1: the band rule)', push=[dw, dh, rw, rh, mw, mh])
            else:
                self.dispatch('pxl_apply' + ('_band' if self.pxband else '') + hud + ov + (self.nfill if self.pxband else '') + mv, (cd(dw, 8), cd(dh, 8)), binds,
                              'pxl_apply', 'tools/fsr/pxl_apply.comp (FSR_PXLIGHT=1)', push=[dw, dh, rw, rh, mw, mh])
        if self.place:
            # FSR_PLACE=1: tools/fsr/pxl_place.comp, after FSR's (and pxl_apply's) last write of the output. pxl_place_mean: the
            # surface layer's light (a vehicle's or character's own pixels left out) of the previous, current and generated
            # frame per 4 x 4 and 16 x 16 display block, RGBA16F; pxl_place: near content standing still on screen, where FSR's
            # samples cannot be trusted for the light, FSR's picture takes the light of the place. With the HUD layer
            # pxl_place_mean_hud (the kept HUD coverage left out of the light) and pxl_place_hud (the HUD layer's pixels left alone).
            mw, mh, qw, qh = cd(dw, 4), cd(dh, 4), cd(dw, 16), cd(dh, 16)
            self.img('place4', 'rgba16f', size=(mw, mh)); self.img('place16', 'rgba16f', size=(qw, qh))
            self.res['ui'] = ref.Buf(struct.pack('<4I', 0, 0, 1 if self.hdr else 0, 0))   # LPZ's UI words: 2 is the injector's g_hdr
            ph = '_hud' if self.hud else ''
            gb = {}
            if self.placegate:
                # FSR_PLACEGATE=1: tools/fsr/pxl_place.comp's PLACE_NEED, a bit a 16 x 16 block whose block light the apply
                # can read in this list (place_need_words: rows of NEED_PITCH words, the buffer in rows of 64 words, as the
                # console's linear image), cleared first. The console runs pxl_place_mean[_hud]_gate and pxl_place[_hud]_gate,
                # which read it (tools/fsr/sequence.py); these passes keep their kernels here, so 'place_need' is bound
                # for those (the kernels here do not read it).
                self.res['place_need'] = ref.Buf(bytes(4 * place_need_words(dw, dh)))
                self.clear('place_need', src='tools/fsr/sequence.py (FSR_PLACEGATE=1: vg_clear)')
                self.dispatch('pxl_place_need' + ph, (qw, qh),
                              dict({'game_motion_vector_field_x': 'game_motion_vector_field_x', 'game_motion_vector_field_y': 'game_motion_vector_field_y',
                                    'dilated_motion_vectors': 'dilated_motion_vectors', 'dilated_depth': 'dilated_depth', 'rw_place_need': 'place_need'},
                                   **({'hud_layer': 'hud_layer'} if self.hud else {})),
                              'pxl_place_need', 'tools/fsr/pxl_place.comp (FSR_PLACEGATE=1, PLACE_NEED)', push=[dw, dh, rw, rh, mw, mh])
                gb = {'place_need': 'place_need'}
            self.dispatch('pxl_place_mean' + ph, (qw, qh),
                          dict({'prev_color': 'prev_color', 'cur_color': 'cur_color', 'r_output': 'output',
                                'dilated_motion_vectors': 'dilated_motion_vectors', 'rw_place4': 'place4', 'rw_place16': 'place16', 'ui': 'ui'},
                               **({'hud_prev': 'hud_prev'} if self.hud else {}), **gb),
                          'pxl_place_mean', 'tools/fsr/pxl_place.comp (FSR_PLACE=1, PLACE_MEAN)', push=[dw, dh, rw, rh, mw, mh])
            self.dispatch('pxl_place' + ph, (cd(dw, 8), cd(dh, 8)),
                          dict({'game_motion_vector_field_x': 'game_motion_vector_field_x', 'game_motion_vector_field_y': 'game_motion_vector_field_y',
                                'disocclusion_mask': 'disocclusion_mask', 'dilated_motion_vectors': 'dilated_motion_vectors',
                                'place4': 'place4', 'place16': 'place16', 'rw_output': 'output', 'dilated_depth': 'dilated_depth', 'ui': 'ui'},
                               **({'hud_layer': 'hud_layer'} if self.hud else {}), **gb),
                          'pxl_place', 'tools/fsr/pxl_place.comp (FSR_PLACE=1)', push=[dw, dh, rw, rh, mw, mh])
        if self.uim:
            # FSR_UIMOTION=1: after every pass that writes the output, the MOVING tiles' UI at t = 1/2 (the console's gate pass
            # comes after this one); its counters into 'ui_ctl', the copy's control area's stand-in
            L = uimotion.lay(dw, dh)
            self.res['ui_ctl'] = ref.Buf(bytes(64))
            self.dispatch('ui_draw', (L['tx'], L['ty']), {'cur_color': 'cur_color', 'hud_layer': 'hud_layer', 'uim': 'ui_motion',
                                                          'rw_output': 'output', 'rw_ctl': 'ui_ctl'},
                          'ui_draw', 'tools/fsr/ui_motion.comp (FSR_UIMOTION=1, UI_DRAW)',
                          push=[dw, dh, 0, self.uim['tn'], self.uim['draw_rules'], f32bits(uimotion.LAYER_T)])

    def ov_binds(self):
        """FSR_OVCLEAN=1: the saves' bindings of light_ov and pxl_mean[_rgb]_ov (none without the option)"""
        return {'save_ov': 'save_ov', 'save_mn': 'save_mn'} if self.ovclean else {}

    def ov_field_binds(self):
        """FSR_OVCLEAN=1: the marks' and the saves' bindings of the two field passes' *_ov variants (ffx-ovclean.patch)"""
        return {'r_ov_marks': 'hud_prev', 'r_ov_save_a': 'save_ov', 'r_ov_save_b': 'save_mn'} if self.ovclean else {}

    def pyramid(self, kernel, key, reads, src, label=None):
        """One SPD pass into the inpainting pyramid. The SDK has one pyramid resource for both (FI .cpp:413): the game
        vector field's pyramid lives in it until the colour pyramid overwrites it, as here."""
        groups, rows = self.cb_pyr_rows[key]
        pyr = uniform_members(kernel, 1)
        b = dict(reads)
        for l in range(13): b['rw_inpainting_pyramid%d' % l] = ('inpainting_pyramid', l) if l < PYR_MIPS else ('dummy', 0)
        b.update(cb0=self.cb_fi, cb1=pack(pyr['members'], pyr['bytes'], rows), rw_counters='counters')
        self.dispatch(kernel, groups, b, label, src=src)

    def run(self):
        if self.border:
            self.log('border repair:')
            self.repair_border()
        if self.of != 'off':
            self.log('optical flow (%s%s):' % (ref.FSR_DIR, '' if self.of == 'full' else ', FSR_OF=' + self.of))
            self.optical_flow()
        self.log('frame interpolation:')
        self.interpolation()
        return self


def keep_prevz(dilated_depth, dilated_mv, rtz=True):
    """tools/fsr/prevz_keep.comp in numpy (check-prevz.py's keep_model, which equals the kernel on lavapipe with the
    depths rounded towards zero, as the console stores half floats): the kept image a list leaves for the next, from its
    dilated depth (h, w) and dilated vectors (h, w, 2), as (ceil(h/2), ceil(w/2), 4) float16, prevz= of the next Chain."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('check_prevz', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'check-prevz.py'))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    k = m.keep_model(np.asarray(dilated_depth, F32), np.asarray(dilated_mv, F32))
    return m.half(k.astype(F32), rtz)


def hold_gate_words(rw, rh):
    """FSR_HOLD's gate buffer: one bit per render texel, a word per 8 x 4 texels, rows of ceil(rw / 8) words; rounded up
    to a multiple of 64 words, the rows of the console's linear image of it (tools/fsr/fgcap.py hold_grid)"""
    return cd(cd(rw, 8) * cd(rh, 8) * 2, 64) * 64


NEED_PITCH, NEED_ROWS = 8, 136                                      # tools/fsr/pxl_place.comp's FSR_PLACEGATE bitmap


def place_need_words(dw, dh):
    """FSR_PLACEGATE=1: the words of the bitmap buffer, a bit a 16 x 16 block (bit x & 31 of word y NEED_PITCH + (x >> 5)),
    in rows of 64 words as the console's linear R32UI image (fgcap's space 'placeneed')."""
    qw, qh = cd(dw, 16), cd(dh, 16)
    assert qw <= 32 * NEED_PITCH and qh <= NEED_ROWS, 'FSR_PLACEGATE: a display up to 4096 x 2176 (%d x %d)' % (dw, dh)
    return cd(NEED_PITCH * qh, 64) * 64


def place_need_blocks(words, dw, dh):
    """FSR_PLACEGATE=1: the bitmap as a bool array of the 16 x 16 blocks (rows cd(dh, 16), columns cd(dw, 16))."""
    qw, qh = cd(dw, 16), cd(dh, 16)
    w = np.asarray(words, '<u4').reshape(-1)[:NEED_PITCH * qh].reshape(qh, NEED_PITCH)
    bits = (w[:, :, None] >> np.arange(32, dtype=np.uint32)) & 1
    return bits.reshape(qh, 32 * NEED_PITCH)[:, :qw].astype(bool)


def light_words(dw, dh, rw, rh, gate):
    """FSR_LIGHT's buffer in words: light.comp's grid (one word a 16 x 16 display block, rows of the grid's width rounded up
    to 64 words); with gate (FSR_LIGHTZ=1) the depth gate's bits behind it (ffx-lightz.patch: FSR_HOLD's layout, one bit per
    render texel, words of 8 x 4 texels, rows of ceil(rw / 8) words), the whole rounded up to whole rows of the grid (the
    console's capture copies it as an image of those rows)"""
    pitch = (cd(dw, 16) + 63) & ~63
    n = pitch * cd(dh, 16)
    return n if not gate else cd(n + cd(rw, 8) * cd(rh, 8) * 2, pitch) * pitch


def hud_coarse_base(dw, dh, rw, rh):
    """FSR_HUDCOARSE=1: the first word of hud_coarse.comp's bits in the light buffer (ffx-hudcoarse.patch's HudCoarseBase):
    behind light.comp's grid and the depth gate's bits with room to spare (no division in the shader), at a multiple of 64
    words, so at or behind light_words(..., True)"""
    pitch = (cd(dw, 16) + 63) & ~63
    return (pitch * cd(dh, 16) + cd(rw, 8) * cd(rh, 8) * 2 + pitch + 63) & ~63


def hud_coarse_end(dw, dh, rw, rh):
    """FSR_HUDCOARSE=1: the light buffer's size in words with hud_coarse.comp's bits (rows of ceil(cells across / 16) words,
    one row a row of cells of 8 display pixels)"""
    base = hud_coarse_base(dw, dh, rw, rh)
    assert base >= light_words(dw, dh, rw, rh, True)
    return base + cd(cd(dw, 8), 16) * cd(dh, 8)


def straddle_base(dw, dh, rw, rh):
    """FSR_STRADDLE=1: the first word of the mask's second bit plane in the light buffer (ffx-straddle.patch's
    StraddleGateBase): the first multiple of 64 words behind hud_coarse.comp's bits (hud_coarse_end), whether that pass runs
    or not. At 3840 x 2160 / 2304 x 1296: 136256."""
    return (hud_coarse_end(dw, dh, rw, rh) + 63) & ~63


def straddle_end(dw, dh, rw, rh):
    """FSR_STRADDLE=1: the word behind the second bit plane: one word per 8 x 8 render texels (rows of ceil(rw / 8) words,
    the mask's LightGateRowWords). At 3840 x 2160 / 2304 x 1296: 182912."""
    return straddle_base(dw, dh, rw, rh) + cd(rw, 8) * cd(rh, 8)


# FSR_UIMOTION=1's production settings (ui_motion.comp's push words; tools/fsr/sequence.py asserts them), which
# tools/fsr/check-ui.py's faults override
UIMOTION = dict(tiles_rules=uimotion.RULES, votes=2, vote_hold=uimotion.HOLD_S | uimotion.HOLD_U, flood=1, hold_max=uimotion.HOLD_MAX, tn=1,
                draw_rules=3, fi='_uim')


def ui_vote_flags(u, k):
    """FSR_UIMOTION=1: ui_vote's flags word (ui_motion.comp's V_*) for round 1, round 2 and the element's hold (k = 3), from
    the settings u (UIMOTION or a fault's)"""
    if k == 3: return 2 | (32 if u['flood'] else 0)                                  # V_LAND | V_FLOOD
    return ((1 if k == 1 or u['votes'] >= 2 else 0) | (4 if k == 2 else 0) | u['vote_hold'] << 3   # V_VOTE, V_SECOND, V_HOLDS/U
            | u['hold_max'] << 8)                                                    # the hold test's count


def ui_tiles_rules(u):
    """FSR_UIMOTION=1: ui_tiles's rules word (ui_motion.comp's R_* and the hold test's count in bits 8 to 15)"""
    return u['tiles_rules'] | u['hold_max'] << 8


def f32bits(x): return struct.unpack('<I', struct.pack('<f', x))[0]


def ui_motion_base(dw, dh, rw, rh):
    """FSR_UIMOTION=1: the first word of the MOVING bits in the light buffer (ffx-uimotion.patch's UiMotionBase): the first
    multiple of 1024 words at or behind FSR_STRADDLE's plane, so at or behind the rows a capture copies (straddle_words)"""
    b = (straddle_end(dw, dh, rw, rh) + 1023) & ~1023
    assert b >= straddle_words(dw, dh, rw, rh)
    return b


def ui_motion_end(dw, dh, rw, rh):
    """FSR_UIMOTION=1: the light buffer's size in words with the MOVING bits"""
    return ui_motion_base(dw, dh, rw, rh) + uimotion.tail_words(dw, dh)


def ui_motion_words(dw, dh):
    """FSR_UIMOTION=1: the ui_motion buffer's words, whole rows of 1024 (the console's linear R32UI image is 1024 wide)"""
    return cd(uimotion.lay(dw, dh)['words'], 1024) * 1024


def straddle_words(dw, dh, rw, rh):
    """FSR_STRADDLE=1: the light buffer's size in words, whole rows of light.comp's pitch through straddle_end (the console's
    capture copies it as an image of those rows; tools/fsr/fgcap.py's light_grid). At 4K: 715 rows of 256, 183040 words."""
    pitch = (cd(dw, 16) + 63) & ~63
    return cd(straddle_end(dw, dh, rw, rh), pitch) * pitch


def unpack_straddle(words, dw, dh, rw, rh):
    """FSR_STRADDLE=1: the second bit plane as a (rh, rw) bool image, each cell's bit on both of its texels (word: 8 x 8
    render texels, bit 8 * (row >> 1) + column)"""
    gw, gh, b0 = cd(rw, 8), cd(rh, 8), straddle_base(dw, dh, rw, rh)
    w = np.asarray(words, '<u4').reshape(-1)[b0:b0 + gw * gh].reshape(gh, gw)
    bits = (w[:, :, None] >> np.arange(32, dtype=np.uint32)) & 1             # (gh, gw, 32): bit 8 * pair + column
    img = np.repeat(bits.reshape(gh, gw, 4, 8).transpose(0, 2, 1, 3), 2, axis=1).reshape(gh * 8, gw * 8)
    return img[:rh, :rw].astype(bool)


def unpack_light_gate(words, dw, dh, rw, rh):
    """FSR_LIGHTZ=1: the gate's bits from the light buffer as a (rh, rw) bool image"""
    return unpack_hold_gate(np.asarray(words, '<u4').reshape(-1)[light_words(dw, dh, rw, rh, False):], rw, rh)


def unpack_hold_gate(words, rw, rh):
    """the gate buffer as a (rh, rw) bool image"""
    gw = cd(rw, 8)
    w = np.asarray(words, '<u4').reshape(-1)[:gw * cd(rh, 8) * 2].reshape(cd(rh, 8) * 2, gw)
    bits = (w[:, :, None] >> np.arange(32, dtype=np.uint32)) & 1          # (rows of 4, gw, 32): bit 8 * row + column
    img = bits.reshape(cd(rh, 8) * 2, gw, 4, 8).transpose(0, 2, 1, 3).reshape(cd(rh, 8) * 8, gw * 8)
    return img[:rh, :rw].astype(bool)


def keep_hud(layer, threshold=0.02):
    """tools/fsr/hud_keep.comp in numpy: the HUD coverage of a layer ((H, W, 4) uint8) at half size, 255 where any of the
    layer's texels 2q + (0..1, 0..1) has a channel above the threshold (as the kernel tests it: in float, of the unorm
    value), else 0."""
    h, w = layer.shape[0] // 2, layer.shape[1] // 2
    hud = (layer.astype(F32) / F32(255)).max(-1) > F32(threshold)
    return hud[:2 * h, :2 * w].reshape(h, 2, w, 2).any((1, 3)).astype(np.uint8) * 255


def hud_pairs(layer, kept, threshold=0.02):
    """tools/fsr/hud_pair.comp in numpy: (H/2, ceil(W/8)) bytes, bit 2i of byte (x, y) keep_hud's texel (4x + i, y) of
    the layer, bit 2i + 1 the kept image's texel above 127."""
    now, read = keep_hud(layer, threshold) > 127, kept > 127
    h, w = now.shape
    n = (w + 3) // 4
    bits = np.zeros((h, n * 4), np.uint8)
    bits[:, :w] = now.astype(np.uint8) | (read.astype(np.uint8) << 1)
    return (bits.reshape(h, n, 4) << np.array([0, 2, 4, 6], np.uint8)).sum(-1).astype(np.uint8)


def unpack_hud_pairs(pairs, w):
    """hud_pair.comp's bytes -> (this frame's coverage, the coverage read), (h, w) bool each."""
    b = (pairs[..., None] >> np.array([0, 2, 4, 6], np.uint8)) & 3
    b = b.reshape(pairs.shape[0], -1)[:, :w]
    return (b & 1) == 1, (b & 2) == 2


# helpers for looking at the results
def unpack_field(x, y):
    """The packed vector field (two r32ui images): vector in UV units, high and low priority (0..1), primary, valid."""
    hi = ((x >> 21) & 1023).astype(F32) / 1023
    lo = ((x >> 16) & 31).astype(F32) / 31
    v = np.stack([(x & 0xffff).astype(np.uint16).view(np.float16), (y & 0xffff).astype(np.uint16).view(np.float16)], -1).astype(F32)
    return dict(vector=v, high=hi, low=lo, primary=(x >> 31) == 1, valid=hi > 0)

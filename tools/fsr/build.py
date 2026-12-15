#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build AMD FSR's compute passes into code for the PS5's GPU, the way LPZ builds its own shaders, and say which of
them LPZ's sequence builder would accept.

  tools/fsr/docker-build.sh            every pass
  tools/fsr/docker-build.sh fi of      only these groups (fi, of, up; fia, fih, fihm, fie, fiae, fihme, fihe, fidm, fiadm, fisil, fiasil, fistill, fiastill, fisilstill, fiasilstill, fihp, fihmp, fihf, fihmf, fis, fihfs, fihmfs, fisilstillh, fiasilstillh, fiho, fihmfh, fihfh, fisilstill2, fiasilstill2, fisilstill2h, fiasilstill2h, fisilpz, fisilpza, fisilpzb, fisilstillpz, fisilstillpza, fisilstillpzb, fiasilpz, fiasilstillpz, fishade, fihfshade, fief, filight, fihflight, fisilstilllz, fiasilstilllz, filightz, fihflightz, filightzs, fihflightzs, fihflightzsc, fihmflightzsc, filightzsnf.., fihmflightzsnf.., fihflightzsnf.., hcnf, filightzsmv, fihmflightzsmv, fihflightzsmv, fihflightzsmvc, fihmflightzsmvc, hcmv, fihflightzscst, fihmflightzscst, filightzsst, fiasilstilllzpzkndst, fisilstilllzpzkst, fisilstilllzst, fihflightzscst2, fihmflightzscst2, filightzsst2, fihflightzscst2uim, fihmflightzscst2uim, fihmflightzscst2uimk, hcui, hc only when named)
  FSR_SDK_DIR, FSR_OUT_DIR    other directories than out/ffx-sdk, out/fsr (relative: to the repo); docker-build.sh
                              does not pass them on, so give them to its docker run with -e

Steps, all on the PC:
  1. fetch the FSR sources of FidelityFX SDK v2.4.0 (MIT) into out/ffx-sdk and apply ffx-glslang.patch;
  2. check the RADV in this container against a kernel LPZ ships (rcas): the same SPIR-V must give the same code,
     because lpz/source/lsfg/mklsfg.py reads register words at fixed places in RADV's pipeline cache;
  3. per pass: HLSL -> SPIR-V (glslang 16.2.0), bindings renumbered (spv.py), SPIR-V -> gfx1030 code
     (lpz/source/shaders/radvc.py and disasm2bin.py), then the checks of mklsfg.py's kernel_info().

"fia" is the interpolation's passes that touch the inpainting pyramid, built with ffx-atlas.patch (applied to the SDK
only then) as <pass>_atlas: the pyramid as one image without mips. tools/fsr/check-atlas.py compares them with the
originals on lavapipe. Asking for fia changes no other pass: the patch is inert without its define.
"fih" is fi_interpolate and fi_compute_inpainting_pyramid with the game's HUD layer (ffx-hud.patch on top of the atlas
patch) as <pass>_atlas_hud, what the console runs for FSR_HUD=layer; "fihm" the same without the atlas as <pass>_hud,
for the PC (tools/fsr/fichain.py runs the mip chain on lavapipe; its pyramid pass has 19 bindings and is not accepted
for the console, as the original). tools/fsr/check-hud.py compares the two. "fie", "fiae", "fihme" and "fihe" are
fi_interpolate with the frame's edge left out (ffx-edge.patch on top of the HUD patch): <pass>_edge and <pass>_hud_edge
for the PC, <pass>_atlas_edge and <pass>_atlas_hud_edge for the console (FSR_EDGE=1). Each patch is inert without its
define, so asking for these changes no other pass. "fidm" and "fiadm" are fi_disocclusion_mask with its off-screen test
on the half vector (ffx-dm.patch): <pass>_dm for the PC, <pass>_atlas_dm for the console (FSR_DM=1). "fisil" and
"fiasil" add ffx-sil.patch to that (a depth estimate where the current frame left none): <pass>_dm_sil and
<pass>_atlas_dm_sil (FSR_SIL=1). "fistill" and "fiastill" add ffx-still.patch to the half-vector variant (the previous
frame rejected where its sample lands on something that stands still on screen): <pass>_dm_still and
<pass>_atlas_dm_still (FSR_STILL=1); "fisilstill" and "fiasilstill" the same on top of the silhouette variant:
<pass>_dm_sil_still and <pass>_atlas_dm_sil_still (FSR_SIL=1 FSR_STILL=1). "fihp" and "fihmp"
are fi_interpolate with the previous frame's HUD coverage as well (ffx-hudprev.patch on top of the HUD patch):
<pass>_atlas_hudprev for the console (FSR_HUDPREV=1), <pass>_hudprev for the PC; "fihf" and "fihmf" add ffx-hudfall.patch
(the current frame's pixel in the pockets between the HUD and the screen's edge): <pass>_atlas_hudfall (FSR_HUDFALL=1) and
<pass>_hudfall. "fis", "fihmfs" and "fihfs" add ffx-shadow.patch (the zero-motion hypothesis where
shadow_decide.comp found the picture standing still under moving vectors: a car's shadow): <pass>_shadow (PC, no HUD),
<pass>_hudfall_shadow (PC) and <pass>_atlas_hudfall_shadow (console, FSR_SHADOW=1). "fisilstillh", "fiasilstillh",
"fiho", "fihmfh" and "fihfh" add ffx-hold.patch (the per-pixel hold where content stands still on screen under moving
vectors: fi_disocclusion_mask's gate bits and fi_interpolate's hold): <pass>_dm_sil_still_hold, <pass>_atlas_dm_sil_still_hold,
<pass>_hold, <pass>_hudfall_hold and <pass>_atlas_hudfall_hold (FSR_HOLD=1). "fisilstill2" and "fiasilstill2" add
ffx-still2.patch to the silhouette and still-occluder variant (the still occluder told by the projection of its vector on
the texel's motion): <pass>_dm_sil_still2 and <pass>_atlas_dm_sil_still2 (FSR_STILL=2); "fisilstill2h" and "fiasilstill2h"
the same with the hold's gate: <pass>_dm_sil_still2_hold and <pass>_atlas_dm_sil_still2_hold (FSR_STILL=2 FSR_HOLD=1).
"fisilpz", "fisilstillpz", "fiasilpz" and "fiasilstillpz" add ffx-prevz.patch (the previous frame's test on the previous
list's kept depth and vectors): <pass>_dm_sil[_still]_prevz and <pass>_atlas_dm_sil[_still]_prevz (FSR_PREVZ=2), and
"fisil[still]pza" and "fisil[still]pzb" its tests one at a time (PC). "hc" is this directory's own GLSL kernels (*.comp), each <name>.* in
the output, with its push constants, and the kernels of HC_VARIANTS: one of those sources again with a define
(gate_copy_cut: gate_copy.comp with GATE_CUT, FSR_CUT=1; gate_copy[_cut]_mv: and GATE_MVCHECK, FSR_MVCHECK=1; ..._r50/_r55: and
MV_MIN_N for 1920 x 1080 or 2112 x 1188). "filightzsnf<f>[r<r>]", "fihmflightzsnf<f>[r<r>]",
"fihflightzsnf<f>[r<r>]" and "hcnf" are FSR_NFILL's fills where neither frame is painted at a screen edge (ffx-nfill.patch, pxl_apply.comp's
PXL_NFILL; NFILL_VARIANTS below), PC only so far. "filightzsmv", "fihmflightzsmv", "fihflightzsmv", "fihflightzsmvc",
"fihmflightzsmvc" and "hcmv" are FSR_LIGHTMV's: FSR_SLIDE's slide and pxl_apply's step rule ramped in with the pixel's own
motion (ffx-lightmv.patch, pxl_apply.comp's PXL_MV; LIGHTMV_RAMP below). "fihflightzscst", "fihmflightzscst", "filightzsst",
"fiasilstilllzpzkndst", "fisilstilllzpzkst" and "fisilstilllzst" are FSR_STRADDLE's (ffx-straddle.patch on top of the whole
union, STRADDLE_PATCH below): int24's fi_interpolate and mask with the straddle term and its depth gate, <pass>..._straddle.
"fihflightzscst2", "fihmflightzscst2" and "filightzsst2" are FSR_STRADDLE=2's fi_interpolate, <pass>..._straddle2: the
moved test on the larger side (FFX_FRAMEINTERPOLATION_STRADDLE_MOVED 3); its mask is FSR_STRADDLE=1's.
"fihflightzscst2uim", "fihmflightzscst2uim" (and the fault "fihmflightzscst2uimk") are FSR_UIMOTION=1's fi_interpolate on top
of those (ffx-uimotion.patch), <pass>..._straddle2_uim; "hcui" builds only tools/fsr/ui_motion.comp's kernels.
"fihflightzscst2uimp4" is FSR_PERF4=1's console interpolation kernel, <pass>..._straddle2_uim_p4 (ffx-perf4.patch).

Output: out/fsr/<pass>.{spv,json,txt,bin,cache} and a table. The exit status is 0 only if every pass is accepted.
Nothing here runs on the console and nothing under lpz/ is written."""
import json, os, re, struct, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import spv

LPZ = os.path.join(ROOT, 'lpz', 'source')
SDK = os.path.join(ROOT, os.environ.get('FSR_SDK_DIR', os.path.join('out', 'ffx-sdk')))
OUT = os.path.join(ROOT, os.environ.get('FSR_OUT_DIR', os.path.join('out', 'fsr')))
SDK_URL = 'https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK.git'
SDK_COMMIT = '7539ae8b6568ad29ed78a753404351daf3b5cca7'        # tag v2.4.0
KIT = os.path.join(SDK, 'Kits', 'FidelityFX')
GLSLANG = os.environ.get('GLSLANG', 'glslangValidator')
MAX_BINDINGS = 16                                              # lp_pass in lpz/source/lsfg/lsfg_types.h
TABLE_BYTES = 0x300                                            # one pass's descriptor table (TABLE_SZ in mklsfg.py)
DESCRIPTOR_BYTES = {'texture': 64, 'image': 32}                # RADV's layout (lsfg_build.h); everything else 16

# glslang has no Shader Model 6.2 types (FFX_HLSL_SM=60, FFX_HALF=0). The options are ASSUMPTIONS about the game,
# taken from ps5-mvfg's notes on another console and not measured here: motion vectors and depth at render
# resolution, reversed depth, no jitter in the vectors, HDR colour before the upscaler.
COMMON = ['-DFFX_GPU=1', '-DFFX_HLSL=1', '-DFFX_HLSL_SM=60', '-DFFX_HALF=0',
          '-DFFX_IMPLICIT_SHADER_REGISTER_BINDING_HLSL=0']
GROUPS = {
    'fi': dict(dir='framegeneration/fsr3', prefix='ffx_frameinterpolation_', defs=[
        '-DFFX_FRAMEINTERPOLATION_EMBED_ROOTSIG=0', '-DFFX_FRAMEINTERPOLATION_OPTION_LOW_RES_MOTION_VECTORS=1',
        '-DFFX_FRAMEINTERPOLATION_OPTION_JITTER_MOTION_VECTORS=0', '-DFFX_FRAMEINTERPOLATION_OPTION_INVERTED_DEPTH=1']),
    'of': dict(dir='framegeneration/fsr3', prefix='ffx_opticalflow_', defs=[
        '-DFFX_OPTICALFLOW_EMBED_ROOTSIG=0', '-DFFX_OPTICALFLOW_OPTION_HDR_COLOR_INPUT=0']),
    'up': dict(dir='upscalers/fsr3', prefix='ffx_fsr3upscaler_', defs=[
        '-DFFX_FSR3UPSCALER_EMBED_ROOTSIG=0', '-DFFX_FSR3UPSCALER_OPTION_LOW_RESOLUTION_MOTION_VECTORS=1',
        '-DFFX_FSR3UPSCALER_OPTION_INVERTED_DEPTH=1', '-DFFX_FSR3UPSCALER_OPTION_HDR_COLOR_INPUT=1',
        '-DFFX_FSR3UPSCALER_OPTION_JITTERED_MOTION_VECTORS=0', '-DFFX_FSR3UPSCALER_OPTION_APPLY_SHARPENING=1',
        '-DFFX_FSR3UPSCALER_OPTION_REPROJECT_USE_LANCZOS_TYPE=0', '-DFFX_FSR3UPSCALER_OPTION_UPSAMPLE_USE_LANCZOS_TYPE=2']),
}
# fi's pyramid passes and readers with the pyramid as one image (ffx-atlas.patch); not built unless named
GROUPS['fia'] = dict(GROUPS['fi'], name='fi', suffix='_atlas', patch='ffx-atlas.patch', optional=True,
                     defs=GROUPS['fi']['defs'] + ['-DFFX_FRAMEINTERPOLATION_INPAINTING_PYRAMID_ATLAS=1'],
                     only=['compute_game_vector_field_inpainting_pyramid_pass', 'compute_inpainting_pyramid_pass',
                           'disocclusion_mask_pass', 'pass', 'inpainting_pass', 'debug_view_pass'])
# the interpolation and the colour pyramid with the game's HUD layer (ffx-hud.patch): for the console on the atlas
# (fih), for lavapipe on the mip chain (fihm)
HUD = ['-DFFX_FRAMEINTERPOLATION_HUD_LAYER=1']
GROUPS['fih'] = dict(GROUPS['fia'], suffix='_atlas_hud', patch=('ffx-atlas.patch', 'ffx-hud.patch'),
                     defs=GROUPS['fia']['defs'] + HUD, only=['pass', 'compute_inpainting_pyramid_pass'])
GROUPS['fihm'] = dict(GROUPS['fih'], suffix='_hud', defs=GROUPS['fi']['defs'] + HUD)
# fi_interpolate with the previous frame's HUD coverage too (ffx-hudprev.patch on top of the HUD patch): for the console on
# the atlas (fihp, <pass>_atlas_hudprev) and for lavapipe on the mip chain (fihmp, <pass>_hudprev); FSR_HUDPREV=1
HUDPREV = HUD + ['-DFFX_FRAMEINTERPOLATION_HUD_PREVIOUS=1']
HUDPREV_PATCH = ('ffx-atlas.patch', 'ffx-hud.patch', 'ffx-hudprev.patch')
GROUPS['fihp'] = dict(GROUPS['fih'], suffix='_atlas_hudprev', patch=HUDPREV_PATCH, defs=GROUPS['fia']['defs'] + HUDPREV, only=['pass'])
GROUPS['fihmp'] = dict(GROUPS['fih'], suffix='_hudprev', patch=HUDPREV_PATCH, defs=GROUPS['fi']['defs'] + HUDPREV, only=['pass'])
# and the current frame's pixel where one frame is on the HUD and the other off screen (ffx-hudfall.patch on top): fihf,
# <pass>_atlas_hudfall for the console (FSR_HUDFALL=1), and fihmf, <pass>_hudfall for the PC
HUDFALL = HUDPREV + ['-DFFX_FRAMEINTERPOLATION_HUD_FALLBACK=1']
GROUPS['fihf'] = dict(GROUPS['fihp'], suffix='_atlas_hudfall', patch=HUDPREV_PATCH + ('ffx-hudfall.patch',), defs=GROUPS['fia']['defs'] + HUDFALL)
GROUPS['fihmf'] = dict(GROUPS['fihmp'], suffix='_hudfall', patch=HUDPREV_PATCH + ('ffx-hudfall.patch',), defs=GROUPS['fi']['defs'] + HUDFALL)
# the interpolation with the frame's edge left out (ffx-edge.patch, on top of the others): <pass>_edge (PC, mip chain),
# _atlas_edge (console), _hud_edge (PC, HUD layer), _atlas_hud_edge (console, HUD layer); FSR_EDGE=1 of sequence.py
EDGE = ['-DFFX_FRAMEINTERPOLATION_EDGE_TEXELS=2']
EDGE_PATCH = ('ffx-atlas.patch', 'ffx-hud.patch', 'ffx-edge.patch')
GROUPS['fie'] = dict(GROUPS['fi'], name='fi', suffix='_edge', patch=EDGE_PATCH, optional=True, defs=GROUPS['fi']['defs'] + EDGE, only=['pass'])
GROUPS['fiae'] = dict(GROUPS['fia'], suffix='_atlas_edge', patch=EDGE_PATCH, defs=GROUPS['fia']['defs'] + EDGE, only=['pass'])
GROUPS['fihme'] = dict(GROUPS['fihm'], suffix='_hud_edge', patch=EDGE_PATCH, defs=GROUPS['fihm']['defs'] + EDGE, only=['pass'])
GROUPS['fihe'] = dict(GROUPS['fih'], suffix='_atlas_hud_edge', patch=EDGE_PATCH, defs=GROUPS['fih']['defs'] + EDGE, only=['pass'])
# fi_disocclusion_mask with its off-screen test on the half vector (ffx-dm.patch): <pass>_dm (PC, mip chain) and
# _atlas_dm (console; the mask has no HUD variant, so it serves FSR_HUD=layer too); FSR_DM=1 of sequence.py
DM = ['-DFFX_FRAMEINTERPOLATION_DISOCCLUSION_HALF_VECTOR=1']
GROUPS['fidm'] = dict(GROUPS['fi'], name='fi', suffix='_dm', patch='ffx-dm.patch', optional=True, defs=GROUPS['fi']['defs'] + DM,
                      only=['disocclusion_mask_pass'])
GROUPS['fiadm'] = dict(GROUPS['fia'], suffix='_atlas_dm', patch=('ffx-atlas.patch', 'ffx-dm.patch'), defs=GROUPS['fia']['defs'] + DM,
                       only=['disocclusion_mask_pass'])
# fi_disocclusion_mask with a depth estimate from the field entry where the current frame left none (ffx-sil.patch, on
# top of ffx-dm.patch): <pass>_dm_sil for the PC (mip chain) and _atlas_dm_sil for the console; FSR_SIL=1 of sequence.py
SIL = ['-DFFX_FRAMEINTERPOLATION_SILHOUETTE=1']
GROUPS['fisil'] = dict(GROUPS['fidm'], suffix='_dm_sil', patch=('ffx-dm.patch', 'ffx-sil.patch'), defs=GROUPS['fidm']['defs'] + SIL)
GROUPS['fiasil'] = dict(GROUPS['fiadm'], suffix='_atlas_dm_sil', patch=('ffx-atlas.patch', 'ffx-dm.patch', 'ffx-sil.patch'),
                        defs=GROUPS['fiadm']['defs'] + SIL)
# and the previous frame rejected where its sample lands on something that stands still on screen (ffx-still.patch, on top
# of ffx-dm.patch, with or without ffx-sil.patch); FSR_STILL=1 of sequence.py
STILL = ['-DFFX_FRAMEINTERPOLATION_STILL_OCCLUDER=1']
GROUPS['fistill'] = dict(GROUPS['fidm'], suffix='_dm_still', patch=('ffx-dm.patch', 'ffx-still.patch'), defs=GROUPS['fidm']['defs'] + STILL)
GROUPS['fiastill'] = dict(GROUPS['fiadm'], suffix='_atlas_dm_still', patch=('ffx-atlas.patch', 'ffx-dm.patch', 'ffx-still.patch'),
                          defs=GROUPS['fiadm']['defs'] + STILL)
GROUPS['fisilstill'] = dict(GROUPS['fisil'], suffix='_dm_sil_still', patch=('ffx-dm.patch', 'ffx-sil.patch', 'ffx-still.patch'),
                            defs=GROUPS['fisil']['defs'] + STILL)
GROUPS['fiasilstill'] = dict(GROUPS['fiasil'], suffix='_atlas_dm_sil_still',
                             patch=('ffx-atlas.patch', 'ffx-dm.patch', 'ffx-sil.patch', 'ffx-still.patch'), defs=GROUPS['fiasil']['defs'] + STILL)
# fi_interpolate with the zero-motion hypothesis where tools/fsr/shadow_decide.comp found the picture standing still on
# screen under moving vectors (ffx-shadow.patch, on top of the others): fis, <pass>_shadow (PC, mip chain, no HUD);
# fihmfs, <pass>_hudfall_shadow (PC, on the HUD fallback kernel); fihfs, <pass>_atlas_hudfall_shadow (console); FSR_SHADOW=1
SHADOW = ['-DFFX_FRAMEINTERPOLATION_STILL_SHADOW=1']
GROUPS['fis'] = dict(GROUPS['fi'], name='fi', suffix='_shadow', patch='ffx-shadow.patch', optional=True, defs=GROUPS['fi']['defs'] + SHADOW, only=['pass'])
GROUPS['fihfs'] = dict(GROUPS['fihf'], suffix='_atlas_hudfall_shadow', patch=GROUPS['fihf']['patch'] + ('ffx-shadow.patch',), defs=GROUPS['fihf']['defs'] + SHADOW)
GROUPS['fihmfs'] = dict(GROUPS['fihmf'], suffix='_hudfall_shadow', patch=GROUPS['fihmf']['patch'] + ('ffx-shadow.patch',), defs=GROUPS['fihmf']['defs'] + SHADOW)
# the hold where content stands still on screen under moving vectors, per pixel (ffx-hold.patch, on top of the others; FSR_HOLD=1):
# fi_disocclusion_mask stores the gate's depth part as bits, fisilstillh <pass>_dm_sil_still_hold (PC) and fiasilstillh
# <pass>_atlas_dm_sil_still_hold (console); fi_interpolate holds, fiho <pass>_hold (PC, no HUD), fihmfh <pass>_hudfall_hold
# (PC) and fihfh <pass>_atlas_hudfall_hold (console). Every group carries the whole chain of patches the hold's hunks sit on.
HOLD = ['-DFFX_FRAMEINTERPOLATION_HOLD=1']
HOLD_PATCH = HUDPREV_PATCH + ('ffx-hudfall.patch', 'ffx-dm.patch', 'ffx-sil.patch', 'ffx-still.patch', 'ffx-hold.patch')
GROUPS['fisilstillh'] = dict(GROUPS['fisilstill'], suffix='_dm_sil_still_hold', patch=HOLD_PATCH, defs=GROUPS['fisilstill']['defs'] + HOLD)
GROUPS['fiasilstillh'] = dict(GROUPS['fiasilstill'], suffix='_atlas_dm_sil_still_hold', patch=HOLD_PATCH, defs=GROUPS['fiasilstill']['defs'] + HOLD)
GROUPS['fiho'] = dict(GROUPS['fi'], name='fi', suffix='_hold', patch=HOLD_PATCH, optional=True, defs=GROUPS['fi']['defs'] + HOLD, only=['pass'])
GROUPS['fihmfh'] = dict(GROUPS['fihmf'], suffix='_hudfall_hold', patch=HOLD_PATCH, defs=GROUPS['fihmf']['defs'] + HOLD)
GROUPS['fihfh'] = dict(GROUPS['fihf'], suffix='_atlas_hudfall_hold', patch=HOLD_PATCH, defs=GROUPS['fihf']['defs'] + HOLD)
# fi_disocclusion_mask with FSR_STILL's test by the projection on the texel's motion (ffx-still2.patch on top of
# ffx-still.patch; FSR_STILL=2): fisilstill2 <pass>_dm_sil_still2 (PC), fiasilstill2 <pass>_atlas_dm_sil_still2 (console), and
# with the hold's gate (FSR_STILL=2 FSR_HOLD=1) fisilstill2h <pass>_dm_sil_still2_hold, fiasilstill2h <pass>_atlas_dm_sil_still2_hold
STILL2 = STILL + ['-DFFX_FRAMEINTERPOLATION_STILL_OCCLUDER2=1']
STILL2_PATCH = ('ffx-dm.patch', 'ffx-sil.patch', 'ffx-still.patch', 'ffx-still2.patch')
GROUPS['fisilstill2'] = dict(GROUPS['fisil'], suffix='_dm_sil_still2', patch=STILL2_PATCH, defs=GROUPS['fisil']['defs'] + STILL2)
GROUPS['fiasilstill2'] = dict(GROUPS['fiasil'], suffix='_atlas_dm_sil_still2', patch=('ffx-atlas.patch',) + STILL2_PATCH, defs=GROUPS['fiasil']['defs'] + STILL2)
GROUPS['fisilstill2h'] = dict(GROUPS['fisil'], suffix='_dm_sil_still2_hold', patch=HOLD_PATCH[:-1] + ('ffx-still2.patch', 'ffx-hold.patch'),
                              defs=GROUPS['fisil']['defs'] + STILL2 + HOLD)
GROUPS['fiasilstill2h'] = dict(GROUPS['fiasil'], suffix='_atlas_dm_sil_still2_hold', patch=HOLD_PATCH[:-1] + ('ffx-still2.patch', 'ffx-hold.patch'),
                               defs=GROUPS['fiasil']['defs'] + STILL2 + HOLD)
# fi_disocclusion_mask reading the previous list's kept depth and vectors (ffx-prevz.patch on top of ffx-still.patch, with
# or without FFX_FRAMEINTERPOLATION_STILL_OCCLUDER; FSR_PREVZ=2): fisilpz <pass>_dm_sil_prevz and fisilstillpz
# <pass>_dm_sil_still_prevz (PC), fiasilpz <pass>_atlas_dm_sil_prevz and fiasilstillpz <pass>_atlas_dm_sil_still_prevz
# (console); both tests. For scoring them apart (PC only): ..._prevza (test a, the kept depth) and ..._prevzb (test b, the
# kept vector), groups fisilpza, fisilpzb, fisilstillpza, fisilstillpzb.
PREVZ = ['-DFFX_FRAMEINTERPOLATION_PREVZ=1']
PREVZ_A, PREVZ_B = ['-DFFX_FRAMEINTERPOLATION_PREVZ_VELOCITY=0'], ['-DFFX_FRAMEINTERPOLATION_PREVZ_DEPTH=0']
PREVZ_PATCH = ('ffx-dm.patch', 'ffx-sil.patch', 'ffx-still.patch', 'ffx-prevz.patch')
for base, still in (('sil', False), ('silstill', True)):
    for t_, d in (('', []), ('a', PREVZ_A), ('b', PREVZ_B)):
        GROUPS['fi%spz%s' % (base, t_)] = dict(GROUPS['fi' + base], suffix='_dm_%s_prevz%s' % ('sil_still' if still else 'sil', t_),
                                              patch=PREVZ_PATCH, defs=GROUPS['fi' + base]['defs'] + PREVZ + d)
    GROUPS['fia%spz' % base] = dict(GROUPS['fia' + base], suffix='_atlas_dm_%s_prevz' % ('sil_still' if still else 'sil'),
                                    patch=('ffx-atlas.patch',) + PREVZ_PATCH, defs=GROUPS['fia' + base]['defs'] + PREVZ)
# fi_interpolate carrying the shading of what stands still on screen onto a one-sided sample (ffx-shade.patch on top of
# ffx-hudfall.patch; FSR_SHADE=1): fishade <pass>_shade (PC, no HUD), fihfshade <pass>_atlas_hudfall_shade (console)
SHADE = ['-DFFX_FRAMEINTERPOLATION_SHADE=1']
GROUPS['fishade'] = dict(GROUPS['fi'], name='fi', suffix='_shade', patch=HUDPREV_PATCH + ('ffx-hudfall.patch', 'ffx-shade.patch'), optional=True,
                         defs=GROUPS['fi']['defs'] + SHADE, only=['pass'])
GROUPS['fihfshade'] = dict(GROUPS['fihf'], suffix='_atlas_hudfall_shade', patch=GROUPS['fihf']['patch'] + ('ffx-shade.patch',),
                           defs=GROUPS['fihf']['defs'] + SHADE)
# fi_game_motion_vector_field with primary entries continued past the edge the picture leaves through (ffx-edgefield.patch;
# FSR_EDGEFIELD=1): fief, <pass>_edgefield, for the PC and the console alike (the pass has no atlas or HUD variant)
EDGEFIELD = ['-DFFX_FRAMEINTERPOLATION_EDGE_FIELD=1']
GROUPS['fief'] = dict(GROUPS['fi'], name='fi', suffix='_edgefield', patch='ffx-edgefield.patch', optional=True,
                      defs=GROUPS['fi']['defs'] + EDGEFIELD, only=['game_motion_vector_field_pass'])
# and a thing that stands still on screen kept where it is (ffx-stillfield.patch on top; FSR_STILLFIELD=1): fiefs,
# <pass>_edgefield_stillfield (the car's lower rim no longer drawn as the road that comes out from under it)
STILLFIELD = ['-DFFX_FRAMEINTERPOLATION_STILL_FIELD=1']
GROUPS['fiefs'] = dict(GROUPS['fief'], suffix='_edgefield_stillfield', patch=('ffx-edgefield.patch', 'ffx-stillfield.patch'),
                       defs=GROUPS['fief']['defs'] + STILLFIELD)
# fi_interpolate giving a game sample the light of the pixel where the light stands still on screen (ffx-light.patch on top
# of ffx-hudfall.patch; FSR_LIGHT=1): filight <pass>_light (PC, no HUD), fihflight <pass>_atlas_hudfall_light (console)
LIGHT = ['-DFFX_FRAMEINTERPOLATION_LIGHT=1']
GROUPS['filight'] = dict(GROUPS['fi'], name='fi', suffix='_light', patch=HUDPREV_PATCH + ('ffx-hudfall.patch', 'ffx-light.patch'), optional=True,
                         defs=GROUPS['fi']['defs'] + LIGHT, only=['pass'])
GROUPS['fihflight'] = dict(GROUPS['fihf'], suffix='_atlas_hudfall_light', patch=GROUPS['fihf']['patch'] + ('ffx-light.patch',),
                           defs=GROUPS['fihf']['defs'] + LIGHT)
# FSR_LIGHT's rule gated by depth (ffx-lightz.patch on top of ffx-light.patch and the mask's ffx-still.patch; FSR_LIGHTZ=1):
# fi_disocclusion_mask writes the gate's bits behind light.comp's words, fisilstilllz <pass>_dm_sil_still_lightz (PC) and
# fiasilstilllz <pass>_atlas_dm_sil_still_lightz (console); fi_interpolate reads them, filightz <pass>_lightz (PC, no HUD) and
# fihflightz <pass>_atlas_hudfall_lightz (console). Every group carries the whole chain of patches the hunks sit on.
LIGHTZ = ['-DFFX_FRAMEINTERPOLATION_LIGHT_GATE=1']
LIGHTZ_PATCH = HUDPREV_PATCH + ('ffx-hudfall.patch', 'ffx-dm.patch', 'ffx-sil.patch', 'ffx-still.patch', 'ffx-light.patch', 'ffx-lightz.patch')
GROUPS['fisilstilllz'] = dict(GROUPS['fisilstill'], suffix='_dm_sil_still_lightz', patch=LIGHTZ_PATCH, defs=GROUPS['fisilstill']['defs'] + LIGHTZ)
GROUPS['fiasilstilllz'] = dict(GROUPS['fiasilstill'], suffix='_atlas_dm_sil_still_lightz', patch=LIGHTZ_PATCH,
                               defs=GROUPS['fiasilstill']['defs'] + LIGHTZ)
GROUPS['filightz'] = dict(GROUPS['filight'], suffix='_lightz', patch=LIGHTZ_PATCH, defs=GROUPS['filight']['defs'] + LIGHTZ)
GROUPS['fihflightz'] = dict(GROUPS['fihflight'], suffix='_atlas_hudfall_lightz', patch=LIGHTZ_PATCH, defs=GROUPS['fihflight']['defs'] + LIGHTZ)
# FSR_LIGHTZ's mask with FSR_PREVZ's velocity test alone (ffx-prevz.patch on top of ffx-lightz.patch; FSR_PREVZ=3): the
# previous frame rejected where the previous list's kept vector at its sample is another surface's (a vehicle that slid on
# screen in a turn). fisilstilllzpzb <pass>_dm_sil_still_lightz_prevzb (PC), fiasilstilllzpzb
# <pass>_atlas_dm_sil_still_lightz_prevzb (console).
PREVZ_LZ_PATCH = LIGHTZ_PATCH + ('ffx-prevz.patch',)
GROUPS['fisilstilllzpzb'] = dict(GROUPS['fisilstilllz'], suffix='_dm_sil_still_lightz_prevzb', patch=PREVZ_LZ_PATCH,
                                 defs=GROUPS['fisilstilllz']['defs'] + PREVZ + PREVZ_B)
GROUPS['fiasilstilllzpzb'] = dict(GROUPS['fiasilstilllz'], suffix='_atlas_dm_sil_still_lightz_prevzb', patch=PREVZ_LZ_PATCH,
                                  defs=GROUPS['fiasilstilllz']['defs'] + PREVZ + PREVZ_B)
# and the velocity test only where FSR keeps the current frame (FSR_PREVZ=4; never a texel with neither frame):
# fisilstilllzpzh <pass>_dm_sil_still_lightz_prevzh (PC), fiasilstilllzpzh <pass>_atlas_dm_sil_still_lightz_prevzh (console)
PREVZ_HERE = ['-DFFX_FRAMEINTERPOLATION_PREVZ_HERE=1']
GROUPS['fisilstilllzpzh'] = dict(GROUPS['fisilstilllz'], suffix='_dm_sil_still_lightz_prevzh', patch=PREVZ_LZ_PATCH,
                                 defs=GROUPS['fisilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE)
GROUPS['fiasilstilllzpzh'] = dict(GROUPS['fiasilstilllz'], suffix='_atlas_dm_sil_still_lightz_prevzh', patch=PREVZ_LZ_PATCH,
                                  defs=GROUPS['fiasilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE)
# and only where the current frame also shows at the texel the surface of the field entry (FSR_PREVZ=5): fisilstilllzpzv
# <pass>_dm_sil_still_lightz_prevzv (PC), fiasilstilllzpzv <pass>_atlas_dm_sil_still_lightz_prevzv (console)
PREVZ_HERE2 = ['-DFFX_FRAMEINTERPOLATION_PREVZ_HERE=2']
GROUPS['fisilstilllzpzv'] = dict(GROUPS['fisilstilllz'], suffix='_dm_sil_still_lightz_prevzv', patch=PREVZ_LZ_PATCH,
                                 defs=GROUPS['fisilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE2)
GROUPS['fiasilstilllzpzv'] = dict(GROUPS['fiasilstilllz'], suffix='_atlas_dm_sil_still_lightz_prevzv', patch=PREVZ_LZ_PATCH,
                                  defs=GROUPS['fiasilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE2)
# and only where the previous frame's kept field jumps between the texel's place and the landing (FSR_PREVZ=6: a change of
# the camera's motion moves the whole kept field alike): fisilstilllzpzj <pass>_dm_sil_still_lightz_prevzj (PC),
# fiasilstilllzpzj <pass>_atlas_dm_sil_still_lightz_prevzj (console); *_prevzk the same with the relative bound 0.35
PREVZ_HERE3 = ['-DFFX_FRAMEINTERPOLATION_PREVZ_HERE=3']
PREVZ_REL35 = ['-DFFX_FRAMEINTERPOLATION_PREVZ_REL=0.35f']
GROUPS['fisilstilllzpzj'] = dict(GROUPS['fisilstilllz'], suffix='_dm_sil_still_lightz_prevzj', patch=PREVZ_LZ_PATCH,
                                 defs=GROUPS['fisilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE3)
GROUPS['fiasilstilllzpzj'] = dict(GROUPS['fiasilstilllz'], suffix='_atlas_dm_sil_still_lightz_prevzj', patch=PREVZ_LZ_PATCH,
                                  defs=GROUPS['fiasilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE3)
GROUPS['fisilstilllzpzk'] = dict(GROUPS['fisilstilllz'], suffix='_dm_sil_still_lightz_prevzk', patch=PREVZ_LZ_PATCH,
                                 defs=GROUPS['fisilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE3 + PREVZ_REL35)
GROUPS['fiasilstilllzpzk'] = dict(GROUPS['fiasilstilllz'], suffix='_atlas_dm_sil_still_lightz_prevzk', patch=PREVZ_LZ_PATCH,
                                  defs=GROUPS['fiasilstilllz']['defs'] + PREVZ + PREVZ_B + PREVZ_HERE3 + PREVZ_REL35)
# FSR_PERF2=1: the distortion field read as the 0 it is (ffx-nodist.patch; LPZ binds its black image there), so the depth and
# vector loads no longer wait for a texture sample: find fi_reconstruct_previous_depth_nd, fisilstilllzpzknd
# <pass>_dm_sil_still_lightz_prevzk_nd (PC), fiasilstilllzpzknd <pass>_atlas_dm_sil_still_lightz_prevzk_nd (console, int18's mask)
NODIST = ['-DFFX_FRAMEINTERPOLATION_NO_DISTORTION_FIELD=1']
GROUPS['find'] = dict(GROUPS['fi'], name='fi', suffix='_nd', patch='ffx-nodist.patch', optional=True, defs=GROUPS['fi']['defs'] + NODIST,
                      only=['reconstruct_previous_depth_pass'])
GROUPS['fisilstilllzpzknd'] = dict(GROUPS['fisilstilllzpzk'], suffix='_dm_sil_still_lightz_prevzk_nd', patch=PREVZ_LZ_PATCH + ('ffx-nodist.patch',),
                                   defs=GROUPS['fisilstilllzpzk']['defs'] + NODIST)
GROUPS['fiasilstilllzpzknd'] = dict(GROUPS['fiasilstilllzpzk'], suffix='_atlas_dm_sil_still_lightz_prevzk_nd',
                                    patch=PREVZ_LZ_PATCH + ('ffx-nodist.patch',), defs=GROUPS['fiasilstilllzpzk']['defs'] + NODIST)
# FSR_LIGHT's stillness with a small slide (ffx-slide.patch on top of ffx-lightz.patch; FSR_SLIDE=1): a vehicle's shadow that
# slides a few pixels on screen with it still counts as still. filightzs <pass>_lightz_slide (PC, no HUD) and fihflightzs
# <pass>_atlas_hudfall_lightz_slide (console); the mask is FSR_LIGHTZ's.
SLIDE = ['-DFFX_FRAMEINTERPOLATION_LIGHT_SLIDE=5.0f']
SLIDE_PATCH = LIGHTZ_PATCH + ('ffx-slide.patch',)
GROUPS['filightzs'] = dict(GROUPS['filightz'], suffix='_lightz_slide', patch=SLIDE_PATCH, defs=GROUPS['filightz']['defs'] + SLIDE)
GROUPS['fihflightzs'] = dict(GROUPS['fihflightz'], suffix='_atlas_hudfall_lightz_slide', patch=SLIDE_PATCH, defs=GROUPS['fihflightz']['defs'] + SLIDE)
# and the same with the HUD on the mip chain for lavapipe: fihmflightzs <pass>_hudfall_lightz_slide, int16's fi_interpolate as
# tools/fsr/fichain.py runs it with hud=, hud_prev=, hud_fall=, lightz= and slide= (tools/fsr/check-ovclean.py)
GROUPS['fihmflightzs'] = dict(GROUPS['fihmf'], suffix='_hudfall_lightz_slide', patch=SLIDE_PATCH,
                              defs=GROUPS['fihmf']['defs'] + LIGHT + LIGHTZ + SLIDE)
# fi_interpolate with its HUD tests made only where tools/fsr/hud_coarse.comp's bits say they can be true (ffx-hudcoarse.patch
# on top of ffx-slide.patch; FSR_HUDCOARSE=1): the same picture with fewer fetches. fihflightzsc
# <pass>_atlas_hudfall_lightz_slide_hc (console), fihmflightzsc <pass>_hudfall_lightz_slide_hc (PC)
HUDCOARSE = ['-DFFX_FRAMEINTERPOLATION_HUD_COARSE=1']
HUDCOARSE_PATCH = SLIDE_PATCH + ('ffx-hudcoarse.patch',)
GROUPS['fihflightzsc'] = dict(GROUPS['fihflightzs'], suffix='_atlas_hudfall_lightz_slide_hc', patch=HUDCOARSE_PATCH,
                              defs=GROUPS['fihflightzs']['defs'] + HUDCOARSE)
GROUPS['fihmflightzsc'] = dict(GROUPS['fihmflightzs'], suffix='_hudfall_lightz_slide_hc', patch=HUDCOARSE_PATCH,
                               defs=GROUPS['fihmflightzs']['defs'] + HUDCOARSE)
# FSR_OVCLEAN=1: LPZ's counter box and menu panel at 4K (lpz/source/lsfg/mklsfg.py's OVX, OVY, OVW_, OVH_ and MNX, MNY, MNW_,
# MNH_; tools/fsr/sequence.py asserts they are equal), compiled into light_ov and pxl_mean[_rgb]_ov (a pass holds six push
# dwords, and those kernels use all six), which read the previous frame there from the clean copies saved under them
OV_RECTS = ((48, 256, 273, 112), (1184, 536, 1472, 1088))  # FSR counter and menu in mklsfg.py
OV_DEFS = ['-DOV_A=ivec4(%d,%d,%d,%d)' % OV_RECTS[0], '-DOV_B=ivec4(%d,%d,%d,%d)' % OV_RECTS[1]]
# and the two field passes reading the previous frame from the same copies where the box changed it (ffx-ovclean.patch):
# fiefsov fi_game_motion_vector_field_edgefield_stillfield_ov (int16's game vector field: FSR_OVCLEAN=1 needs FSR_EDGEFIELD=1
# FSR_STILLFIELD=1) and fiov fi_optical_flow_vector_field_ov, for the PC and the console alike (neither pass has an atlas or
# HUD variant)
OV_HLSL = ['-DFFX_FRAMEINTERPOLATION_OV_CLEAN=1', '-DFFX_FRAMEINTERPOLATION_OV_A=int4(%d,%d,%d,%d)' % OV_RECTS[0],
           '-DFFX_FRAMEINTERPOLATION_OV_B=int4(%d,%d,%d,%d)' % OV_RECTS[1]]
GROUPS['fiefsov'] = dict(GROUPS['fiefs'], suffix='_edgefield_stillfield_ov', patch=GROUPS['fiefs']['patch'] + ('ffx-ovclean.patch',),
                         defs=GROUPS['fiefs']['defs'] + OV_HLSL)
GROUPS['fiov'] = dict(GROUPS['fi'], name='fi', suffix='_ov', patch='ffx-ovclean.patch', optional=True, defs=GROUPS['fi']['defs'] + OV_HLSL,
                      only=['optical_flow_vector_field_pass'])
# FSR_STILLLAND=1, 2 or 3 (with FSR_STILLFIELD=1): the still thing also kept where its own half vector lands (bit 1) and the
# surface also taken as come out from behind by a relative colour test (bit 2) (ffx-stillland.patch on top of
# ffx-stillfield.patch): fiefsl<k> <pass>_edgefield_stillfield_land<k> and, with FSR_OVCLEAN=1's previous frame, fiefsl<k>ov
# <pass>_edgefield_stillfield_land<k>_ov, for the PC and the console alike (the plate's lower edge in a turn)
for _k in (1, 2, 3):
    _land = ['-DFFX_FRAMEINTERPOLATION_STILL_FIELD_LAND=%d' % _k]
    GROUPS['fiefsl%d' % _k] = dict(GROUPS['fiefs'], suffix='_edgefield_stillfield_land%d' % _k,
                                   patch=GROUPS['fiefs']['patch'] + ('ffx-stillland.patch',), defs=GROUPS['fiefs']['defs'] + _land)
    GROUPS['fiefsl%dov' % _k] = dict(GROUPS['fiefsov'], suffix='_edgefield_stillfield_land%d_ov' % _k,
                                     patch=GROUPS['fiefsov']['patch'] + ('ffx-stillland.patch',), defs=GROUPS['fiefsov']['defs'] + _land)
# FSR_STRADDLE=1 (with FSR_LIGHTZ=1 FSR_SLIDE=1): FSR_LIGHT's rule also where both samples are painted and of the same light
# but straddle a still shadow narrower than the vector (the notch in a cab shadow's lobe), gated by a second bit plane the
# mask writes behind hud_coarse's words in the light buffer (ffx-straddle.patch). The patch sits on build-test.sh's whole
# union (a hunk in ffx-slide.patch's context; it does not apply on the mask's own chain), so every group carries that union in
# its order, and build-test.sh lists them last: fihflightzscst <pass>_atlas_hudfall_lightz_slide_hc_straddle (console),
# fihmflightzscst <pass>_hudfall_lightz_slide_hc_straddle and filightzsst <pass>_lightz_slide_straddle (PC); the mask
# fiasilstilllzpzkndst <pass>_atlas_dm_sil_still_lightz_prevzk_nd_straddle (console, int24's mask), fisilstilllzpzkst
# <pass>_dm_sil_still_lightz_prevzk_straddle (PC, as tools/fsr/fichain.py runs int24's) and fisilstilllzst
# <pass>_dm_sil_still_lightz_straddle (PC, check-fg.py's synthetic self-test, which has no kept image)
STRADDLE_UNION = ('ffx-atlas.patch', 'ffx-hud.patch', 'ffx-hudprev.patch', 'ffx-edge.patch', 'ffx-dm.patch', 'ffx-sil.patch',
                  'ffx-still.patch', 'ffx-hudfall.patch', 'ffx-shadow.patch', 'ffx-hold.patch', 'ffx-still2.patch', 'ffx-shade.patch',
                  'ffx-edgefield.patch', 'ffx-light.patch', 'ffx-lightz.patch', 'ffx-slide.patch', 'ffx-hudcoarse.patch',
                  'ffx-lightmv.patch', 'ffx-stillfield.patch', 'ffx-prevz.patch', 'ffx-ovclean.patch', 'ffx-msad.patch',
                  'ffx-nodist.patch', 'ffx-stillland.patch')
STRADDLE_PATCH = STRADDLE_UNION + ('ffx-straddle.patch',)
STRADDLE_FI = ['-DFFX_FRAMEINTERPOLATION_LIGHT_STRADDLE=3', '-DFFX_FRAMEINTERPOLATION_STRADDLE_GATE=1']   # K = 4, bound 0.01: the patch's defaults
STRADDLE_DM = ['-DFFX_FRAMEINTERPOLATION_STRADDLE_GATE=1']
GROUPS['fihflightzscst'] = dict(GROUPS['fihflightzsc'], suffix='_atlas_hudfall_lightz_slide_hc_straddle', patch=STRADDLE_PATCH,
                                defs=GROUPS['fihflightzsc']['defs'] + STRADDLE_FI)
GROUPS['fihmflightzscst'] = dict(GROUPS['fihmflightzsc'], suffix='_hudfall_lightz_slide_hc_straddle', patch=STRADDLE_PATCH,
                                 defs=GROUPS['fihmflightzsc']['defs'] + STRADDLE_FI)
GROUPS['filightzsst'] = dict(GROUPS['filightzs'], suffix='_lightz_slide_straddle', patch=STRADDLE_PATCH, defs=GROUPS['filightzs']['defs'] + STRADDLE_FI)
GROUPS['fiasilstilllzpzkndst'] = dict(GROUPS['fiasilstilllzpzknd'], suffix='_atlas_dm_sil_still_lightz_prevzk_nd_straddle', patch=STRADDLE_PATCH,
                                      defs=GROUPS['fiasilstilllzpzknd']['defs'] + STRADDLE_DM)
GROUPS['fisilstilllzpzkst'] = dict(GROUPS['fisilstilllzpzk'], suffix='_dm_sil_still_lightz_prevzk_straddle', patch=STRADDLE_PATCH,
                                   defs=GROUPS['fisilstilllzpzk']['defs'] + STRADDLE_DM)
GROUPS['fisilstilllzst'] = dict(GROUPS['fisilstilllz'], suffix='_dm_sil_still_lightz_straddle', patch=STRADDLE_PATCH,
                                defs=GROUPS['fisilstilllz']['defs'] + STRADDLE_DM)
# FSR_STRADDLE=2: fi_interpolate's moved test on the larger side, unless the other side changed the opposite way (notch3's mxa,
# FFX_FRAMEINTERPOLATION_STRADDLE_MOVED 3), against the side mirror's loop beside the cab's shadow; only fi_interpolate changes
# (the mask is fiasilstilllzpzkndst's / fisilstilllzpzkst's): fihflightzscst2 <pass>_atlas_hudfall_lightz_slide_hc_straddle2
# (console), fihmflightzscst2 <pass>_hudfall_lightz_slide_hc_straddle2 and filightzsst2 <pass>_lightz_slide_straddle2 (PC)
STRADDLE_FI2 = STRADDLE_FI + ['-DFFX_FRAMEINTERPOLATION_STRADDLE_MOVED=3']
GROUPS['fihflightzscst2'] = dict(GROUPS['fihflightzscst'], suffix='_atlas_hudfall_lightz_slide_hc_straddle2',
                                 defs=GROUPS['fihflightzsc']['defs'] + STRADDLE_FI2)
GROUPS['fihmflightzscst2'] = dict(GROUPS['fihmflightzscst'], suffix='_hudfall_lightz_slide_hc_straddle2',
                                  defs=GROUPS['fihmflightzsc']['defs'] + STRADDLE_FI2)
GROUPS['filightzsst2'] = dict(GROUPS['filightzsst'], suffix='_lightz_slide_straddle2', defs=GROUPS['filightzs']['defs'] + STRADDLE_FI2)
# FSR_UIMOTION=1 (with FSR_STRADDLE=2): fi_interpolate leaves the current HUD layer's pixels of a MOVING tile to the scene (a
# bit a tile in the light buffer's tail, tools/fsr/ui_motion.comp; the idea is ps5-mvfg's PR #163), without FSR_LIGHT's rule
# and FSR_HUDFALL's fallback there (ffx-uimotion.patch on top of STRADDLE_PATCH): fihflightzscst2uim
# <pass>_atlas_hudfall_lightz_slide_hc_straddle2_uim (console), fihmflightzscst2uim <pass>_hudfall_lightz_slide_hc_straddle2_uim
# (PC); fihmflightzscst2uimk <pass>_hudfall_lightz_slide_hc_straddle2_uimk keeps both rules at those pixels, a fault for
# tools/fsr/check-ui.py's self-test (PC only; tools/fsr/build-test.sh builds all three with FSR_UIMOTION=1)
UIMOTION_PATCH = STRADDLE_PATCH + ('ffx-uimotion.patch',)
UIMOTION_FI = ['-DFFX_FRAMEINTERPOLATION_UI_MOTION=1']
GROUPS['fihflightzscst2uim'] = dict(GROUPS['fihflightzscst2'], suffix='_atlas_hudfall_lightz_slide_hc_straddle2_uim', patch=UIMOTION_PATCH,
                                    defs=GROUPS['fihflightzscst2']['defs'] + UIMOTION_FI)
GROUPS['fihmflightzscst2uim'] = dict(GROUPS['fihmflightzscst2'], suffix='_hudfall_lightz_slide_hc_straddle2_uim', patch=UIMOTION_PATCH,
                                     defs=GROUPS['fihmflightzscst2']['defs'] + UIMOTION_FI)
GROUPS['fihmflightzscst2uimk'] = dict(GROUPS['fihmflightzscst2uim'], suffix='_hudfall_lightz_slide_hc_straddle2_uimk', optional=True,
                                      defs=GROUPS['fihmflightzscst2uim']['defs'] + ['-DFFX_FRAMEINTERPOLATION_UI_MOTION_KEEP_RULES=1'])
# FSR_WHEEL (experimental, no build-test.sh define; out/keep/run102/wheel/REPORT.md, not in the repository): the still
# tests of the mask (FSR_STILL) and of the game vector field (FSR_STILLFIELD, FSR_STILLLAND) read a wheel texel's carrier,
# the vector of the body it turns on, from a wheel buffer (r_wheel) a classifier pass would write; that pass is not
# written (on the PC the buffer is made in numpy). ffx-wheel.patch on top of the whole union, UIMOTION_PATCH:
# fiasilstilllzpzkndstwh <pass>_atlas_dm_sil_still_lightz_prevzk_nd_straddle_wheel (console, int28b's mask),
# fisilstilllzpzkstwh <pass>_dm_sil_still_lightz_prevzk_straddle_wheel (PC, as fichain.py runs int28b's),
# fisilstilllzstwh <pass>_dm_sil_still_lightz_straddle_wheel (PC, no kept image), fiefsl3ovwh
# <pass>_edgefield_stillfield_land3_ov_wheel (console and PC) and fiefsl3wh <pass>_edgefield_stillfield_land3_wheel (PC, no box)
WHEEL_PATCH = UIMOTION_PATCH + ('ffx-wheel.patch',)
WHEEL = ['-DFFX_FRAMEINTERPOLATION_WHEEL=1']
for _g in ('fiasilstilllzpzkndst', 'fisilstilllzpzkst', 'fisilstilllzst', 'fiefsl3ov', 'fiefsl3'):
    GROUPS[_g + 'wh'] = dict(GROUPS[_g], suffix=GROUPS[_g]['suffix'] + '_wheel', patch=WHEEL_PATCH, defs=GROUPS[_g]['defs'] + WHEEL)
# and the same kernels without the define, built on that union: equal to int28b's byte for byte (the patch is inert without it)
for _g in ('fiasilstilllzpzkndst', 'fiefsl3ov'):
    GROUPS[_g + 'whu'] = dict(GROUPS[_g], suffix=GROUPS[_g]['suffix'] + '_wheelunion', patch=WHEEL_PATCH)
# FSR_PERF4=1: fi_interpolate with batched interior colour taps, reuse for equal vectors and an early light gate
# (ffx-perf4.patch). The PC's reference kernels stay as they were.
GROUPS['fihflightzscst2uimp4'] = dict(GROUPS['fihflightzscst2uim'], suffix='_atlas_hudfall_lightz_slide_hc_straddle2_uim_p4',
                                      patch=UIMOTION_PATCH + ('ffx-perf4.patch',), optional=True,
                                      defs=GROUPS['fihflightzscst2uim']['defs'] + ['-DFFX_FRAMEINTERPOLATION_PERF4=1'])
GROUPS['fiadaptive'] = dict(GROUPS['fihflightzscst2uimp4'], suffix='_atlas_hudfall_lightz_slide_hc_straddle2_uim_p4a',
                            defs=GROUPS['fihflightzscst2uimp4']['defs'] + ['-DFFX_FRAMEINTERPOLATION_ADAPTIVE=1'])
GROUPS['fisetupadaptive'] = dict(GROUPS['fi'], name='fi', suffix='_adaptive', only=['setup_pass'],
                                 patch='ffx-adaptive-setup.patch', optional=True,
                                 defs=GROUPS['fi']['defs'] + ['-DFFX_FRAMEINTERPOLATION_ADAPTIVE=1'])
# FSR_PERF2=1: the optical flow's search with its sums of absolute differences on the masked SAD instruction and an exact
# correction where a pixel byte is 0 (ffx-msad.patch): ofm, of_compute_optical_flow_advanced_v5_msad (the console). For
# tools/fsr/check-same.py msad on lavapipe, the stock search and that one with their reductions through LDS (any wave size):
# oftl, of_compute_optical_flow_advanced_v5_ldsr, and ofml, of_compute_optical_flow_advanced_v5_msad_ldsr
MSAD = ['-DFFX_OPTICALFLOW_SAD_MSAD=1']
GROUPS['offused'] = dict(GROUPS['of'], name='of', suffix='_fused', patch='ffx-fused-luma.patch',
                         optional=True, defs=GROUPS['of']['defs'] + ['-DFFX_OPTICALFLOW_FUSED_LUMA=1'],
                         only=['compute_luminance_pyramid_pass'])
LDSR = ['-DFFX_OPTICALFLOW_TEST_LDS_REDUCE=1']
GROUPS['ofm'] = dict(GROUPS['of'], name='of', suffix='_msad', patch='ffx-msad.patch', optional=True, defs=GROUPS['of']['defs'] + MSAD,
                     only=['compute_optical_flow_advanced_pass_v5'])
GROUPS['oftl'] = dict(GROUPS['ofm'], suffix='_ldsr', defs=GROUPS['of']['defs'] + LDSR)
GROUPS['ofml'] = dict(GROUPS['ofm'], suffix='_msad_ldsr', defs=GROUPS['of']['defs'] + MSAD + LDSR)
GROUPS['ofa'] = dict(GROUPS['ofm'], suffix='_adaptive', defs=GROUPS['ofm']['defs'] + ['-DFFX_OPTICALFLOW_ADAPTIVE=1'])
GROUPS['ofal'] = dict(GROUPS['ofa'], suffix='_adaptive_ldsr', defs=GROUPS['ofa']['defs'] + LDSR)
GROUPS['hc'] = dict(glsl=True, optional=True)             # tools/fsr/*.comp
# hc: a kernel built from another one's source with defines (name -> source, defines); the source's own kernel is built
# as before, without them
HC_VARIANTS = {'gate_copy_cut': ('gate_copy.comp', ['-DGATE_CUT=1']),   # FSR_CUT=1: the gate also shows a camera cut
               # FSR_MVCHECK=1: and a list whose copied vectors mv_check.comp found invalid (NaN, Inf, longer than 4000 px)
               'gate_copy_mv': ('gate_copy.comp', ['-DGATE_MVCHECK=1']),
               'gate_copy_cut_mv': ('gate_copy.comp', ['-DGATE_CUT=1', '-DGATE_MVCHECK=1']),
               # FSR_RES_PCT=50: the same two with mv_check's threshold for its 240 x 135 grid of a 1920 x 1080 copy
               'gate_copy_mv_r50': ('gate_copy.comp', ['-DGATE_MVCHECK=1', '-DMV_MIN_N=36u']),
               'gate_copy_cut_mv_r50': ('gate_copy.comp', ['-DGATE_CUT=1', '-DGATE_MVCHECK=1', '-DMV_MIN_N=36u']),
               # 2112 x 1188 has 264 x 148 complete 8x8 cells. The partial bottom cell has no centre in bounds.
               'gate_copy_mv_r55': ('gate_copy.comp', ['-DGATE_MVCHECK=1', '-DMV_MIN_N=43u']),
               'gate_copy_cut_mv_r55': ('gate_copy.comp', ['-DGATE_CUT=1', '-DGATE_MVCHECK=1', '-DMV_MIN_N=43u']),
               'pxl_apply_hud': ('pxl_apply.comp', ['-DPXL_HUD=1']),   # FSR_PXLIGHT=1 with FSR_HUD=layer: HUD pixels left alone
               # FSR_PXBAND=1: the light per colour channel and pxl_apply's band rule at the edge one sample lies beyond
               'pxl_mean_rgb': ('pxl_mean.comp', ['-DPXL_RGB=1']),
               'pxl_apply_band': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1']),
               'pxl_apply_band_hud': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_HUD=1']),
               # FSR_OVCLEAN=1: and the previous frame's samples on LPZ's counter box or menu (ov_mark.comp's marks) left out
               'pxl_apply_hud_ov': ('pxl_apply.comp', ['-DPXL_HUD=1', '-DPXL_OV=1']),
               'pxl_apply_band_hud_ov': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_HUD=1', '-DPXL_OV=1']),
               # FSR_PXSPLIT=1: pxl_apply_band[_hud[_ov]] as two passes, the step rule alone on pxl_mean_rgb's image
               # (pxl_apply_rgb[_hud[_ov]]: the band rule's code left out, so the registers of the plain kernel) and the band
               # rule alone (pxl_band[_hud[_ov]]), each pixel written by at most one of them
               'pxl_apply_rgb': ('pxl_apply.comp', ['-DPXL_RGB=1']),
               'pxl_apply_rgb_hud': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_HUD=1']),
               'pxl_apply_rgb_hud_ov': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_HUD=1', '-DPXL_OV=1']),
               'pxl_band': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_BAND_ONLY=1']),
               'pxl_band_hud': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_BAND_ONLY=1', '-DPXL_HUD=1']),
               'pxl_band_hud_ov': ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_BAND_ONLY=1', '-DPXL_HUD=1', '-DPXL_OV=1']),
               # and the light and pxl_mean's light with the previous frame inside those rectangles from SAVE_OV, SAVE_MN
               'light_ov': ('light.comp', ['-DLIGHT_OV=1'] + OV_DEFS),
               'pxl_mean_ov': ('pxl_mean.comp', ['-DPXL_OV=1'] + OV_DEFS),
               'pxl_mean_rgb_ov': ('pxl_mean.comp', ['-DPXL_RGB=1', '-DPXL_OV=1'] + OV_DEFS),
               # FSR_PLACE=1: the light of the place below a still vehicle (pxl_place.comp: the apply pass, pxl_place, is the
               # source's own kernel; PLACE_MEAN its block light; PLACE_HUD with the HUD layer and the kept coverage)
               'pxl_place_mean': ('pxl_place.comp', ['-DPLACE_MEAN=1']),
               'pxl_place_hud': ('pxl_place.comp', ['-DPLACE_HUD=1']),
               'pxl_place_mean_hud': ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_HUD=1']),
               # FSR_PERF2=1: hud_coarse with each batch of its fetches issued before the batch's first comparison
               'hud_coarse_batch': ('hud_coarse.comp', ['-DHC_BATCH=1']),
               # FSR_PERF3=1: the place passes, every value they write the same, for less time (PLACE_FAST: the block
               # sums in 128 threads at once; (1)'s places fetched together behind a bound on |v|, (6) before the light)
               'pxl_place_fast': ('pxl_place.comp', ['-DPLACE_FAST=1']),
               'pxl_place_hud_fast': ('pxl_place.comp', ['-DPLACE_HUD=1', '-DPLACE_FAST=1']),
               'pxl_place_mean_fast': ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_FAST=1']),
               'pxl_place_mean_hud_fast': ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_HUD=1', '-DPLACE_FAST=1']),
               # FSR_PLACEGATE=1 (with FSR_PERF3=1): pxl_place_need[_hud] marks the 16 x 16 blocks the apply can read in a
               # list; the *_fast kernels with PLACE_GATE compute the block light only there and run the apply only there
               'pxl_place_need': ('pxl_place.comp', ['-DPLACE_NEED=1']),
               'pxl_place_need_hud': ('pxl_place.comp', ['-DPLACE_NEED=1', '-DPLACE_HUD=1']),
               'pxl_place_need_strict': ('pxl_place.comp', ['-DPLACE_NEED=1', '-DPLACE_NEED_STRICT=1']),   # PC only: check-fg.py
               'pxl_place_gate': ('pxl_place.comp', ['-DPLACE_FAST=1', '-DPLACE_GATE=1']),
               'pxl_place_hud_gate': ('pxl_place.comp', ['-DPLACE_HUD=1', '-DPLACE_FAST=1', '-DPLACE_GATE=1']),
               'pxl_place_mean_gate': ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_FAST=1', '-DPLACE_GATE=1']),
               'pxl_place_mean_hud_gate': ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_HUD=1', '-DPLACE_FAST=1', '-DPLACE_GATE=1'])}
# FSR_UIMOTION=1: UI the game anchors in the world moves with it (tools/fsr/ui_motion.comp; the idea is ps5-mvfg's PR #163 by
# VibePorter): its four passes; the source without a define is ui_tiles again (built as ui_motion, which nothing runs). hcui:
# only these kernels of tools/fsr/*.comp (they are in hc as well)
UI_HC = {'ui_pack': ('ui_motion.comp', ['-DUI_PACK=1']), 'ui_tiles': ('ui_motion.comp', ['-DUI_TILES=1']),
         'ui_vote': ('ui_motion.comp', ['-DUI_VOTE=1']), 'ui_draw': ('ui_motion.comp', ['-DUI_DRAW=1'])}
HC_VARIANTS.update(UI_HC)
HC_VARIANTS.update(sharp_apply=('sharpen.comp', ['-DSHARP_APPLY=1']),
                   sharp_apply_hdr_ref=('sharpen.comp', ['-DSHARP_APPLY=1', '-DSHARP_HDR_REF=1']))
# FSR_NFILL (PC only so far, tools/fsr/ffx-nfill.patch on top of ffx-slide.patch, and pxl_apply.comp's PXL_NFILL): the fill
# where neither frame is painted because one sample lies off screen and the mask rejects the other (the band below a vehicle
# the road leaves the screen through). Fill 1 the current frame's own pixel (int18's), 2 the mean of both frames' own pixels
# here, 3 FSR's inpainting; ramp r: mixed from the off-screen frame's edge pixel over r display pixels beyond the edge, as far
# as that pixel's light matches the light here.
# Per (fill, ramp), suffix _nf<fill>[r<ramp>]: filightzsnf.. <pass>_lightz_slide_nf.. (PC, no HUD), fihmflightzsnf..
# <pass>_hudfall_lightz_slide_nf.. (PC, HUD), fihflightzsnf.. <pass>_atlas_hudfall_lightz_slide_nf.. (console), and in hcnf
# pxl_apply_band_nf.. (PC), pxl_apply_band_hud_nf.. (PC, HUD) and pxl_apply_band_hud_ov_nf.. (console). Fill 1 without a ramp is int18 itself: no group. Not in tools/fsr/build-test.sh.
NFILL_VARIANTS = ((1, 8), (1, 16), (2, 0), (2, 8), (2, 16), (3, 0), (3, 8), (3, 16))
NFILL_PATCH = SLIDE_PATCH + ('ffx-nfill.patch',)


def nfill_suffix(fill, ramp):
    return '_nf%d' % fill + ('r%d' % ramp if ramp else '')


NFILL_HC = {}
for _f, _r in NFILL_VARIANTS:
    _s = nfill_suffix(_f, _r)
    _d = ['-DFFX_FRAMEINTERPOLATION_NEITHER_FILL=%d' % _f, '-DFFX_FRAMEINTERPOLATION_NEITHER_RAMP=%d.0f' % _r]
    GROUPS['filightzs' + _s[1:]] = dict(GROUPS['filightzs'], suffix='_lightz_slide' + _s, patch=NFILL_PATCH, defs=GROUPS['filightzs']['defs'] + _d)
    GROUPS['fihflightzs' + _s[1:]] = dict(GROUPS['fihflightzs'], suffix='_atlas_hudfall_lightz_slide' + _s, patch=NFILL_PATCH,
                                          defs=GROUPS['fihflightzs']['defs'] + _d)
    GROUPS['fihmflightzs' + _s[1:]] = dict(GROUPS['fihmflightzs'], suffix='_hudfall_lightz_slide' + _s, patch=NFILL_PATCH,
                                           defs=GROUPS['fihmflightzs']['defs'] + _d)
    _p = ['-DPXL_NFILL=%d' % _f, '-DPXL_NRAMP=%d.0' % _r]
    NFILL_HC['pxl_apply_band' + _s] = ('pxl_apply.comp', HC_VARIANTS['pxl_apply_band'][1] + _p)
    NFILL_HC['pxl_apply_band_hud' + _s] = ('pxl_apply.comp', HC_VARIANTS['pxl_apply_band_hud'][1] + _p)
    NFILL_HC['pxl_apply_band_hud_ov' + _s] = ('pxl_apply.comp', HC_VARIANTS['pxl_apply_band_hud_ov'][1] + _p)
GROUPS['hcnf'] = dict(glsl=True, optional=True, variants=NFILL_HC)   # only these kernels of tools/fsr/*.comp
# FSR_LIGHTMV=1: FSR_SLIDE's slide (ffx-lightmv.patch on top of ffx-slide.patch) and pxl_apply's step rule (pxl_apply.comp's
# PXL_MV) only where the pixel's own motion is large, ramped in over LIGHTMV_RAMP display pixels of the whole vector: the
# followed vehicle's own content (its licence plate, a few to twenty pixels a frame) is no longer taken for still light.
# filightzsmv <pass>_lightz_slide_mv (PC, no HUD), fihmflightzsmv <pass>_hudfall_lightz_slide_mv (PC, HUD), fihflightzsmv
# <pass>_atlas_hudfall_lightz_slide_mv (console), with FSR_HUDCOARSE=1 fihflightzsmvc <pass>_atlas_hudfall_lightz_slide_mv_hc
# (console) and fihmflightzsmvc <pass>_hudfall_lightz_slide_mv_hc (PC); in hcmv every pxl_apply*_mv (the step rule's kernels).
LIGHTMV_RAMP = (16.0, 32.0)
LIGHTMV = ['-DFFX_FRAMEINTERPOLATION_LIGHT_SLIDE_MV_NONE=%.1ff' % LIGHTMV_RAMP[0],
           '-DFFX_FRAMEINTERPOLATION_LIGHT_SLIDE_MV_FULL=%.1ff' % LIGHTMV_RAMP[1]]
LIGHTMV_PATCH = SLIDE_PATCH + ('ffx-lightmv.patch',)
GROUPS['filightzsmv'] = dict(GROUPS['filightzs'], suffix='_lightz_slide_mv', patch=LIGHTMV_PATCH, defs=GROUPS['filightzs']['defs'] + LIGHTMV)
GROUPS['fihmflightzsmv'] = dict(GROUPS['fihmflightzs'], suffix='_hudfall_lightz_slide_mv', patch=LIGHTMV_PATCH,
                                defs=GROUPS['fihmflightzs']['defs'] + LIGHTMV)
GROUPS['fihflightzsmv'] = dict(GROUPS['fihflightzs'], suffix='_atlas_hudfall_lightz_slide_mv', patch=LIGHTMV_PATCH,
                               defs=GROUPS['fihflightzs']['defs'] + LIGHTMV)
GROUPS['fihflightzsmvc'] = dict(GROUPS['fihflightzsmv'], suffix='_atlas_hudfall_lightz_slide_mv_hc', patch=LIGHTMV_PATCH + ('ffx-hudcoarse.patch',),
                                defs=GROUPS['fihflightzsmv']['defs'] + HUDCOARSE)
GROUPS['fihmflightzsmvc'] = dict(GROUPS['fihmflightzsmv'], suffix='_hudfall_lightz_slide_mv_hc', patch=LIGHTMV_PATCH + ('ffx-hudcoarse.patch',),
                                 defs=GROUPS['fihmflightzsmv']['defs'] + HUDCOARSE)
PXL_MV = ['-DPXL_MV=1', '-DPXL_MV_NONE=%.1f' % LIGHTMV_RAMP[0], '-DPXL_MV_FULL=%.1f' % LIGHTMV_RAMP[1]]
MV_HC = dict({'pxl_apply_mv': ('pxl_apply.comp', PXL_MV)},
             **{_k + '_mv': ('pxl_apply.comp', _v[1] + PXL_MV) for _k, _v in HC_VARIANTS.items() if _k.startswith('pxl_apply')})
GROUPS['hcmv'] = dict(glsl=True, optional=True, variants=MV_HC)     # only these kernels of tools/fsr/*.comp
GROUPS['hcui'] = dict(glsl=True, optional=True, variants=UI_HC)     # FSR_UIMOTION=1's kernels alone
RADV_ENV = dict(RADV_PERFTEST='cswave32', RADV_FORCE_FAMILY='navi21')


def run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)


def git(*args):
    r = run(['git', '-C', SDK] + list(args))
    if r.returncode: raise SystemExit('git %s: %s' % (' '.join(args), r.stdout.strip()))
    return r.stdout.strip()


def fetch_sdk(extra=()):
    """The FSR sources at a fixed commit, only the directories needed (about 4 MB), with our patch applied, then the
    patches in extra."""
    if not os.path.isdir(os.path.join(SDK, '.git')):
        os.makedirs(SDK, exist_ok=True)
        git('init', '-q')
        git('remote', 'add', 'origin', SDK_URL)
        git('sparse-checkout', 'set', '--no-cone', '/Kits/FidelityFX/api/internal/gpu/',
            '/Kits/FidelityFX/framegeneration/fsr3/', '/Kits/FidelityFX/upscalers/fsr3/', '/docs/license.md')
    if run(['git', '-C', SDK, 'rev-parse', '-q', '--verify', 'HEAD']).stdout.strip() != SDK_COMMIT:
        git('fetch', '-q', '--depth', '1', '--filter=blob:none', 'origin', SDK_COMMIT)
        git('checkout', '-q', '-f', 'FETCH_HEAD')
    git('checkout', '-q', '--', '.')                             # back to the SDK's own text, then ours on top
    for p in dict.fromkeys(('ffx-glslang.patch',) + tuple(extra)):    # each once, in order (fia and fih share one)
        git('apply', os.path.join(HERE, p))


def radv(spv_path, types, push_bytes, stem, lanes=None):
    """SPIR-V -> stem.txt (RADV's shader dump), stem.bin (the code) and stem.cache (the pipeline cache).
    lanes: the wave size to require. cswave32 alone is not enough: FSR's optical flow search (subgroup operations, 64
    threads a group) came out for 64 lanes with it, and LPZ's injector starts every kernel with 32."""
    icd = [f for f in sorted(os.listdir('/usr/share/vulkan/icd.d')) if f.startswith('radeon_icd')]
    if not icd: raise SystemExit('no RADV in /usr/share/vulkan/icd.d: run this in the container (docker-build.sh)')
    env = dict(os.environ, VK_ICD_FILENAMES='/usr/share/vulkan/icd.d/' + icd[0], **RADV_ENV)
    if lanes: env['RADVC_SUBGROUP_SIZE'] = str(lanes)
    cmd = [sys.executable, '-I', os.path.join(LPZ, 'shaders', 'radvc.py'), spv_path, ','.join(map(str, types)),
           str(push_bytes), '']
    r = run(cmd, env=dict(env, RADV_DEBUG='shaders', MESA_SHADER_CACHE_DISABLE='true'))
    open(stem + '.txt', 'w').write(r.stdout)
    if r.returncode or 'disasm:' not in r.stdout:
        return (r.stdout.strip().splitlines() or ['RADV died (signal %d)' % -r.returncode])[-1]
    # "repeats": with the instructions RADV's listing folds into "(then repeated N times)" (the padding in front of a
    # loop). Cut without them, every branch across that place is off by N instructions: FSR_EDGE=1's fi_interpolate and
    # a first hud_keep.comp with a loop hung the console's GPU that way (stream-measure.md, "The folded padding").
    run([sys.executable, '-I', os.path.join(LPZ, 'shaders', 'disasm2bin.py'), stem + '.txt', stem + '.bin', 'repeats'])
    run(cmd, env=dict(env, RADVC_CACHE=stem + '.cache'))
    # the cut code must be what RADV itself keeps: its pipeline cache holds the shader's code as one run of bytes
    if open(stem + '.cache', 'rb').read().find(open(stem + '.bin', 'rb').read()) < 0:
        return 'the code cut from the listing is not in RADV\'s cache (%s.bin)' % os.path.basename(stem)
    return None


def calibrate():
    stem = os.path.join(OUT, '_calibration')
    err = radv(os.path.join(LPZ, 'mihawk', 'rcas.spv'), [3, 3], 4, stem)
    want = open(os.path.join(LPZ, 'mihawk', 'rcas.bin'), 'rb').read()
    same = not err and open(stem + '.bin', 'rb').read() == want
    if same:                                                     # the cache too: accept() reads words in it
        a, b = (open(f, 'rb').read() for f in (stem + '.cache', os.path.join(LPZ, 'mihawk', 'rcas.cache')))
        same = len(a) == len(b) and a[:16] == b[:16] and a[32:] == b[32:]      # bytes 16..31 are a build id
        if not same: err = 'same code, different pipeline cache'
    if not same:
        raise SystemExit('this RADV does not reproduce lpz/source/mihawk/rcas.bin (%s): its code would not match '
                         "LPZ's kernels. The kernels in lpz/ were built with Mesa 25.2.8." % (err or 'different code'))


def accept(stem, meta):
    """The conditions lpz/source/lsfg/mklsfg.py asserts for a kernel, plus the limits of its pass table."""
    code = open(stem + '.bin', 'rb').read()
    cache = open(stem + '.cache', 'rb').read()
    dis = open(stem + '.txt').read().split('disasm:', 1)[1]
    at = cache.find(code[:32])
    if at <= 0: return ['code not found in the pipeline cache'], {}
    word = lambda o: struct.unpack_from('<I', cache, at - 1320 + o)[0]
    rsrc2, npush = word(0xd0), meta['push_bytes'] // 4
    why = []
    if 'scratch_load' in dis or 'scratch_store' in dis: why.append('flat scratch')
    if rsrc2 & 1: why.append('scratch, %d bytes a wave' % word(200))
    if (rsrc2 >> 10) & 1: why.append('needs TG_SIZE')
    if (rsrc2 >> 1) & 31 != 3 + npush: why.append('%d user SGPRs, not %d' % ((rsrc2 >> 1) & 31, 3 + npush))
    if len(meta['bindings']) > MAX_BINDINGS: why.append('%d bindings, limit %d' % (len(meta['bindings']), MAX_BINDINGS))
    if any(b['count'] > 1 for b in meta['bindings']): why.append('descriptor arrays')
    table = sum(DESCRIPTOR_BYTES.get(b['kind'], 16) for b in meta['bindings'])
    if table > TABLE_BYTES: why.append('descriptor table %d bytes, limit %d' % (table, TABLE_BYTES))
    if npush > 8: why.append('%d push dwords, limit 8' % npush)
    whole = open(stem + '.txt').read()                    # ACO's listing: a 64-lane kernel keeps its lane masks in two registers
    if re.search(r's2: %\d+:exec', whole) or 'cluster_size:64' in whole: why.append('compiled for 64 lanes')
    return why, dict(code_bytes=len(code), lds=len(re.findall(r'\bds_', dis)), rsrc1=word(0xcc), rsrc2=rsrc2)


def build(group, name, src, defs=()):
    g = GROUPS[group]
    stem = os.path.join(OUT, name)
    if g.get('glsl'):
        cmd = [GLSLANG, '-V', '--target-env', 'vulkan1.1'] + list(defs) + [src, '-o', stem + '.raw.spv']
    else:
        inc = ['-I' + os.path.join(KIT, 'api', 'internal', 'gpu'), '-I' + os.path.join(KIT, g['dir'], 'include', 'gpu')]
        cmd = [GLSLANG, '-D', '-V', '--source-entrypoint', 'CS', '-e', 'main', '-S', 'comp', '--target-env', 'vulkan1.1',
               '--shift-texture-binding', '0', '--shift-image-binding', '100', '--shift-uav-binding', '100',
               '--shift-cbuffer-binding', '200', '--shift-sampler-binding', '300', '--shift-ssbo-binding', '400'] \
            + inc + COMMON + g['defs'] + [src, '-o', stem + '.raw.spv']
    r = run(cmd)
    if r.returncode:
        err = [l for l in r.stdout.splitlines() if 'ERROR' in l]
        return ['glslang: ' + (err[0].split(': ', 1)[-1][-100:] if err else 'died (signal %d)' % -r.returncode)], None
    meta = spv.dense(stem + '.raw.spv', stem + '.spv')
    os.remove(stem + '.raw.spv')
    err = radv(stem + '.spv', [b['vk'] for b in meta['bindings']], meta['push_bytes'], stem, lanes=32)
    if err: return ['RADV: ' + err[-100:]], meta
    why, info = accept(stem, meta)
    meta.update(info)
    meta['rejected'] = why                                # tools/fsr/sequence.py refuses a kernel with a reason here
    json.dump(meta, open(stem + '.json', 'w'), indent=1)
    return why, meta


def main():
    want = sys.argv[1:] or [g for g in GROUPS if not GROUPS[g].get('optional')]
    if set(want) - set(GROUPS): raise SystemExit('unknown group: %s' % ' '.join(sorted(set(want) - set(GROUPS))))
    os.makedirs(OUT, exist_ok=True)
    patches = [GROUPS[g]['patch'] for g in want if 'patch' in GROUPS[g]]
    fetch_sdk([q for p in patches for q in ((p,) if isinstance(p, str) else p)])
    calibrate()
    bad = total = 0
    for group in want:
        g = GROUPS[group]
        if g.get('glsl') and 'variants' in g:
            jobs = [(v, os.path.join(HERE, f), tuple(d)) for v, (f, d) in sorted(g['variants'].items())]
        elif g.get('glsl'):
            jobs = [(f[:-len('.comp')], os.path.join(HERE, f), ()) for f in sorted(os.listdir(HERE)) if f.endswith('.comp')]
            jobs += [(v, os.path.join(HERE, f), tuple(d)) for v, (f, d) in sorted(HC_VARIANTS.items())]
        else:
            d = os.path.join(KIT, g['dir'], 'internal', 'shaders')
            jobs = []
            for f in sorted(os.listdir(d)):
                if not (f.startswith(g['prefix']) and f.endswith('.hlsl')): continue
                stem = f[len(g['prefix']):-len('.hlsl')]          # "..._pass" or "..._pass_v5"; "pass" alone is the interpolation
                if 'only' in g and stem not in g['only']: continue
                jobs.append((g.get('name', group) + '_' + ('interpolate' if stem == 'pass' else stem.replace('_pass', '')) + g.get('suffix', ''),
                             os.path.join(d, f), ()))
        for name, src, defs in jobs:
            why, m = build(group, name, src, defs)
            total += 1; bad += bool(why)
            if m and 'code_bytes' in m:
                b = m['bindings']
                print('%-46s %-4s %6d B  %-9s binds %-2d lds %-3d ubo %-9s img %s%s' % (
                    name, 'FAIL' if why else 'ok', m['code_bytes'], 'x'.join(map(str, m['local_size'])), len(b),
                    m['lds'], '+'.join(str(x['bytes']) for x in b if x['kind'] == 'uniform') or '-',
                    ','.join(sorted(set(x['fmt'] for x in b if x['kind'] == 'image'))) or '-',
                    '   <- ' + '; '.join(why) if why else ''))
            else:
                print('%-46s FAIL  %s' % (name, '; '.join(why)))
    print('%d passes, %d accepted, %d not' % (total, total - bad, bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())

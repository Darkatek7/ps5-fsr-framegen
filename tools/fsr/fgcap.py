# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR 3's frame interpolation on the console (FSR_SEQ=fg of tools/fsr/sequence.py) and its check on the PC
(tools/fsr/check-fg.py): what both have to agree on.

  record(game)          the interpolation's passes as tools/fsr/fichain.py schedules them, recorded and not run:
                        their order, groups, bindings by name and constant blocks. The console's pass list is made from
                        this, so the two cannot drift apart.
  STAGES                the passes a capture can check, with the resources each reads and writes
  ITEMS                 the resources a capture can hold, and how (a window, whole, in parts of the pyramid atlas)
  plan(...)             which images a capture of some stages holds, and where in its resource each lies
  atlas_layout(W, H)    the inpainting pyramid as one image (ffx-atlas.patch), as tools/fsr/check-atlas.py lays it out

A capture is taken at the end of a frame's sequence, once, in the frame /data/lpz/capturar asks for: copies of what the
passes left (every resource here is written once a frame, so what is left is what its readers read), except two that a
later pass overwrites, which the capture section computes again from inputs that are still there:
  pyramid_game   the game vector field's pyramid shares the atlas with the colour pyramid (as in the SDK) and is gone
                 by the end of the frame: the capture runs its pass again, after the colour pyramid has been copied
  interpolated   fi_interpolate's picture is in the display buffer until fi_inpainting changes it in place: the capture
                 runs fi_interpolate again into the same display buffer, after the final picture has been copied
                 (and the inpainting mask is copied after that run: fi_inpainting sets it to 1 where it inpaints, so
                 the frame's mask at the end is not what the colour pyramid and fi_inpainting read)
Both are deterministic in their inputs. That the second run gives what the first gave is checked where it can be: away
from the inpainting mask fi_inpainting writes nothing, so there the two copies of the display buffer must be equal.
The generated frame of the capture frame then stays without inpainting for its 33 ms on screen. FSR_PXLIGHT=1 and
FSR_PLACE=1 go on from that picture in the same way: pxl_apply (stage pxl) and pxl_place_mean and pxl_place (stages
placemean, place) run again on it, each on what the capture holds of its inputs (PLACE_ITEMS: the picture they read, the
block images and the picture after pxl_place; with FSR_PXBAND=1 the block images may lie in pxl_mean's memory, so the
section runs pxl_mean again first when no stage holds pxl_mean)."""
import importlib.util, os

HERE = os.path.dirname(os.path.abspath(__file__))

# a stage: the pass it checks (fichain's label), what it reads and what it writes, by item name
STAGES = [
    ('dilate', 'fi_reconstruct_and_dilate', ['game_vectors', 'game_depth'],
     ['dilated_depth', 'dilated_motion_vectors', 'reconstructed_depth_previous_frame']),
    ('recon', 'fi_reconstruct_previous_depth', ['dilated_motion_vectors', 'dilated_depth'], ['reconstructed_depth_interpolated_frame']),
    ('gfield', 'fi_game_motion_vector_field', ['dilated_motion_vectors', 'dilated_depth', 'previous', 'current'],
     ['game_motion_vector_field_x', 'game_motion_vector_field_y']),
    ('gpyr', 'fi_compute_game_vector_field_inpainting_pyramid', ['game_motion_vector_field_x', 'game_motion_vector_field_y'], ['pyramid_game']),
    ('ofield', 'fi_optical_flow_vector_field', ['optical_flow', 'dilated_depth', 'previous', 'current'],
     ['optical_flow_motion_vector_field_x', 'optical_flow_motion_vector_field_y']),
    ('disocc', 'fi_disocclusion_mask', ['game_motion_vector_field_x', 'game_motion_vector_field_y', 'reconstructed_depth_previous_frame',
                                        'dilated_depth', 'reconstructed_depth_interpolated_frame', 'pyramid_game'], ['disocclusion_mask']),
    ('interp', 'fi_interpolate', ['game_motion_vector_field_x', 'game_motion_vector_field_y', 'optical_flow_motion_vector_field_x',
                                  'optical_flow_motion_vector_field_y', 'previous', 'current', 'disocclusion_mask', 'pyramid_game'],
     ['interpolated', 'inpainting_mask']),
    ('cpyr', 'fi_compute_inpainting_pyramid', ['interpolated', 'inpainting_mask'], ['pyramid_color']),
    ('inpaint', 'fi_inpainting', ['pyramid_color', 'current', 'interpolated', 'inpainting_mask'], ['output']),
]


# FSR_SHADOW=1: tools/fsr/shadow_decide.comp, which runs before fi_interpolate (fichain's label 'shadow_decide'), on the
# optical flow's luma pyramids (levels 3 and 4 of both frames) and the dilated vectors, into the buffer fi_interpolate's
# *_shadow variant reads (tools/fsr/ffx-shadow.patch)
SHADOW_STAGE = ('shadow', 'shadow_decide', ['luma_prev_4', 'luma_cur_4', 'luma_prev_3', 'luma_cur_3', 'dilated_motion_vectors'], ['still_shadow'])
# FSR_HOLD=1: the gate's depth bits, which fi_disocclusion_mask's *_hold variant writes besides the mask (the same pass as
# the stage 'disocc', judged by its other output) and fi_interpolate's *_hold variant reads (tools/fsr/ffx-hold.patch)
HOLD_STAGE = ('hold', 'fi_disocclusion_mask', ['hold_gate'])
# FSR_LIGHT=1: tools/fsr/light.comp, the low-frequency light of both frames (one word a 16 x 16 block), which runs before
# fi_interpolate (fichain's label 'light') and which fi_interpolate's *_light variant reads (tools/fsr/ffx-light.patch)
LIGHT_STAGE = ('light', 'light', ['previous', 'current'], ['light'])
# FSR_LIGHTZ=1: the depth gate's bits, which fi_disocclusion_mask's *_lightz variant writes behind light.comp's words in the
# same buffer (tools/fsr/ffx-lightz.patch): the same pass as the stage 'disocc', judged by the buffer's rows from
# light_grid's light rows on (check-fg.py); the stage 'light' is judged by the rows before them
LIGHTZ_STAGE = ('lightz', 'fi_disocclusion_mask', ['light'])
# FSR_STRADDLE=1: the mask's second bit plane, which fi_disocclusion_mask's *_straddle variant writes behind hud_coarse's words in
# the light buffer (fichain.straddle_base to straddle_end; tools/fsr/ffx-straddle.patch) and fi_interpolate's *_straddle variant
# reads: the same pass as the stage 'disocc', judged by those words of the buffer (check-fg.py); with it the item 'light' holds
# the buffer's rows through the plane (light_grid)
STRADDLE_STAGE = ('straddle', 'fi_disocclusion_mask', ['light'])
# FSR_PXLIGHT=1: tools/fsr/pxl_mean.comp (both frames' local light, one RG16F texel a 4 x 4 block) and pxl_apply.comp, which
# runs after fi_inpainting and changes the generated frame in place. The capture section runs pxl_apply again on the second
# run of fi_interpolate's picture ('interpolated', captured before it) and captures the result as 'pxlout': one pass whose
# every input the capture holds (the stage 'pxl'); 'pxlmean' judges pxl_mean on the frames' window
PXLMEAN_STAGE = ('pxlmean', 'pxl_mean', ['previous', 'current'], ['pxl_mean'])
PXL_STAGE = ('pxl', 'pxl_apply', ['previous', 'current', 'game_motion_vector_field_x', 'game_motion_vector_field_y', 'disocclusion_mask',
                                  'pxl_mean', 'interpolated'], ['pxlout'])
# FSR_PLACE=1: tools/fsr/pxl_place.comp's two passes after pxl_apply (fichain's labels 'pxl_place_mean', 'pxl_place'). The
# picture they read in the frame (FSR's after pxl_apply) is gone by the capture section, so the capture runs both again, on
# the picture of its second run of fi_interpolate and of pxl_apply ('placein', captured just before): 'placemean' judges
# pxl_place_mean's two block images, 'place' pxl_place's picture ('placeout'), each from the console's own inputs
PLACEMEAN_STAGE = ('placemean', 'pxl_place_mean', ['previous', 'current', 'placein', 'dilated_motion_vectors'], ['place4', 'place16'])
PLACE_STAGE = ('place', 'pxl_place', ['game_motion_vector_field_x', 'game_motion_vector_field_y', 'disocclusion_mask', 'dilated_motion_vectors',
                                      'place4', 'place16', 'placein', 'dilated_depth'], ['placeout'])
PLACE_ITEMS = ('placein', 'place4', 'place16', 'placeout')   # what the capture section computes again (sequence.py)
# FSR_PLACEGATE=1: pxl_place_need's bitmap (a bit a 16 x 16 block the apply can read in the list), which the console's gated
# pxl_place_mean and pxl_place read: an input of both stages above, and the output of 'placeneed', which judges the bitmap
# one way (every block the PC's pxl_place_need marks from the pixels the capture determines must be marked on the console;
# the console may mark more: pixels outside the window mark blocks inside it)
PLACENEED_STAGE = ('placeneed', 'pxl_place_need', ['game_motion_vector_field_x', 'game_motion_vector_field_y', 'dilated_motion_vectors',
                                                   'dilated_depth'], ['placeneed'])


def light_grid(W, H, render=None, straddle=False):
    """FSR_LIGHT=1: ((row pitch in words, rows), blocks a row) of light.comp's buffer: one word a 16 x 16 block of the
    display, rows of the grid's width rounded up to 64 words (fichain's 'light'). render: (RW, RH) with FSR_LIGHTZ=1, whose
    gate bits follow in further rows of the same pitch (fichain.light_words); light.comp's rows are cd(H, 16) of them.
    straddle: FSR_STRADDLE=1 (with render), the rows through the mask's second bit plane (fichain.straddle_words: 715 at 4K),
    hud_coarse's words between them included."""
    gw, gh = cd(W, 16), cd(H, 16)
    pitch = (gw + 63) & ~63
    if render: gh = cd(gh * pitch + cd(render[0], 8) * cd(render[1], 8) * 2, pitch)
    if straddle:
        import fichain
        assert render, 'FSR_STRADDLE=1: its plane lies behind FSR_LIGHTZ\'s bits'
        gh = fichain.straddle_words(W, H, render[0], render[1]) // pitch
    return (pitch, gh), gw


def stage_table(still=False, shadow=False, hold=False, light=False, lightz=False, pxlight=False, place=False, placegate=False, straddle=False):
    """STAGES by name. still: FSR_STILL=1 or 2, whose mask kernel (ffx-still.patch) also reads the dilated motion vectors.
    shadow: FSR_SHADOW=1, with the stage 'shadow' before 'interp', whose kernel then also reads its decision. hold:
    FSR_HOLD=1, with the stage 'hold' (the mask's pass, its gate bits) before 'interp', whose kernel then also reads them.
    light: FSR_LIGHT=1, with the stage 'light' (light.comp) before 'interp', whose kernel then also reads its buffer.
    lightz: FSR_LIGHTZ=1, with the stage 'lightz' (the mask's pass, its gate bits in the light buffer) before 'light'.
    pxlight: FSR_PXLIGHT=1, with the stages 'pxlmean' and 'pxl' (pxl_mean, pxl_apply) last. place: FSR_PLACE=1, with the
    stages 'placemean' and 'place' (pxl_place_mean, pxl_place) after them; placegate: FSR_PLACEGATE=1, with the stage
    'placeneed' (pxl_place_need) before them, whose bitmap they read too. straddle: FSR_STRADDLE=1 (with lightz), with the stage
    'straddle' (the mask's pass, its second bit plane in the light buffer) after 'lightz'."""
    t = {}
    for s in STAGES:
        if shadow and s[0] == 'interp': t['shadow'] = dict(label=SHADOW_STAGE[1], inputs=list(SHADOW_STAGE[2]), outputs=SHADOW_STAGE[3])
        if hold and s[0] == 'interp': t['hold'] = dict(label=HOLD_STAGE[1], inputs=list(t['disocc']['inputs']), outputs=HOLD_STAGE[2])
        if lightz and s[0] == 'interp': t['lightz'] = dict(label=LIGHTZ_STAGE[1], inputs=list(t['disocc']['inputs']), outputs=LIGHTZ_STAGE[2])
        if straddle and s[0] == 'interp': t['straddle'] = dict(label=STRADDLE_STAGE[1], inputs=list(t['disocc']['inputs']), outputs=STRADDLE_STAGE[2])
        if light and s[0] == 'interp': t['light'] = dict(label=LIGHT_STAGE[1], inputs=list(LIGHT_STAGE[2]), outputs=LIGHT_STAGE[3])
        t[s[0]] = dict(label=s[1], inputs=list(s[2]), outputs=s[3])
    if still: t['disocc']['inputs'].append('dilated_motion_vectors')
    if shadow: t['interp']['inputs'].append('still_shadow')
    if hold: t['interp']['inputs'].append('hold_gate')
    if light: t['interp']['inputs'].append('light')
    if pxlight:
        for st in (PXLMEAN_STAGE, PXL_STAGE): t[st[0]] = dict(label=st[1], inputs=list(st[2]), outputs=st[3])
    if place:
        if placegate: t[PLACENEED_STAGE[0]] = dict(label=PLACENEED_STAGE[1], inputs=list(PLACENEED_STAGE[2]), outputs=PLACENEED_STAGE[3])
        for st in (PLACEMEAN_STAGE, PLACE_STAGE): t[st[0]] = dict(label=st[1], inputs=list(st[2]) + (['placeneed'] if placegate else []), outputs=st[3])
    return t


STAGE = stage_table()                                 # check-fg.py replaces it by stage_table(still, shadow) for its capture


def stages_of(of='full', shadow=False, hold=False, light=False, lightz=False, pxlight=False, place=False, placegate=False, straddle=False):
    """The stages a build with FSR_OF=of runs: with 'off' fi_optical_flow_vector_field does not run (its field stays as
    the clears leave it, which is what it leaves on a zero flow), so there is no 'ofield' stage. shadow: FSR_SHADOW=1
    (stage 'shadow'). hold: FSR_HOLD=1 (stage 'hold'). light: FSR_LIGHT=1 (stage 'light'). lightz: FSR_LIGHTZ=1 ('lightz').
    pxlight: FSR_PXLIGHT=1 ('pxlmean', 'pxl'). place: FSR_PLACE=1 ('placemean', 'place'). placegate: FSR_PLACEGATE=1
    ('placeneed'). straddle: FSR_STRADDLE=1 ('straddle')."""
    return [s for s in stage_table(shadow=shadow, hold=hold, light=light, lightz=lightz, pxlight=pxlight, place=place, placegate=placegate, straddle=straddle)
            if not (of == 'off' and s == 'ofield')]
# item: (fichain's resource, its space, format, how it is captured). win: a window of the space (FSR_WIN), whole with
# FSR_WIN=full; full: always whole (small, or read by a kernel that cannot take a window); game/color: the pyramid atlas
# in two parts, level 0 (a window, as the other images) and the column of levels 1.. beside it (whole)
ITEMS = {
    'previous': ('prev_color', 'display', 'rgba8', 'win'),
    'current': ('cur_color', 'display', 'rgba8', 'win'),
    'game_vectors': ('game_vectors', 'render', 'raw_mv', 'full'),          # rawmvf: the RG16F texels' bits in RGBA8
    'game_depth': ('game_depth', 'render', 'raw_depth', 'full'),           # rawdpf: the R32F texels' bits in RGBA8
    'dilated_depth': ('dilated_depth', 'render', 'r32f', 'win'),
    'dilated_motion_vectors': ('dilated_motion_vectors', 'render', 'rg16f', 'win'),
    'reconstructed_depth_previous_frame': ('reconstructed_depth_previous_frame', 'render', 'r32ui', 'win'),
    'reconstructed_depth_interpolated_frame': ('reconstructed_depth_interpolated_frame', 'render', 'r32ui', 'win'),
    'game_motion_vector_field_x': ('game_motion_vector_field_x', 'render', 'r32ui', 'win'),
    'game_motion_vector_field_y': ('game_motion_vector_field_y', 'render', 'r32ui', 'win'),
    'disocclusion_mask': ('disocclusion_mask', 'render', 'rg8', 'win'),
    'optical_flow': ('optical_flow', 'flow', 'rg16i', 'full'),
    'optical_flow_motion_vector_field_x': ('optical_flow_motion_vector_field_x', 'flow', 'r32ui', 'full'),
    'optical_flow_motion_vector_field_y': ('optical_flow_motion_vector_field_y', 'flow', 'r32ui', 'full'),
    'pyramid_game': ('inpainting_pyramid', 'atlas', 'rgba16f', 'game'),
    'interpolated': ('output', 'display', 'rgba8', 'win'),
    'inpainting_mask': ('inpainting_mask', 'display', 'r8', 'win'),
    'pyramid_color': ('inpainting_pyramid', 'atlas', 'rgba16f', 'color'),
    'output': ('output', 'display', 'rgba8', 'win'),
    # FSR_SHADOW=1: what shadow_decide reads (levels 3 and 4 of the frame's own luma pyramid, the optical flow's, per history
    # variant on the console, and of the previous frame, made from it by shadow_luma.comp) and the decision it writes, one
    # word a 16 x 16 block, rows of the grid's width rounded up to 64 words (space 'shadow'), all small and whole
    'luma_prev_4': ('shadow_prev_4', 'luma4', 'r8ui', 'full'),
    'luma_cur_4': ('luma_cur_4', 'luma4', 'r8ui', 'full'),
    'luma_prev_3': ('shadow_prev_3', 'luma3', 'r8ui', 'full'),
    'luma_cur_3': ('luma_cur_3', 'luma3', 'r8ui', 'full'),
    'still_shadow': ('still_shadow', 'shadow', 'r32ui', 'full'),
    # FSR_HOLD=1: the gate's depth part, one bit per render texel, a word per 8 x 4 texels (fichain.hold_gate_words; space
    # 'hold': rows of ceil(render width / 8) words), small and whole
    'hold_gate': ('hold_gate', 'hold', 'r32ui', 'full'),
    # FSR_LIGHT=1: light.comp's words, two 16-bit floats (previous, current) a 16 x 16 block (space 'light': light_grid's
    # rows of 64-word multiples; with FSR_LIGHTZ=1 the gate's bits in the rows behind them), small and whole
    'light': ('light', 'light', 'r32ui', 'full'),
    # FSR_PXLIGHT=1: pxl_mean's image (space 'pxlmean': a texel a 4 x 4 display block), whole; pxl_apply's result on the
    # capture's second run of fi_interpolate (the display buffer, a window)
    'pxl_mean': ('pxl_mean', 'pxlmean', 'rg16f', 'full'),   # FSR_PXBAND=1: rgba16f, twice as wide (set_pxband)
    'pxlout': ('output', 'display', 'rgba8', 'win'),
    # FSR_PLACE=1: the picture the capture's second run of pxl_place_mean and pxl_place reads (the display buffer, a window),
    # pxl_place_mean's block images (place4: a texel a 4 x 4 display block, the display window's blocks and one more around
    # them, what pxl_place's bilinear read of them at the window's pixels takes; place16: a texel a 16 x 16 block, whole,
    # 0.25 MiB, since pxl_place reads it up to two vectors away) and pxl_place's result (the display buffer, a window)
    'placein': ('output', 'display', 'rgba8', 'win'),
    'place4': ('place4', 'place4', 'rgba16f', 'win'),
    'place16': ('place16', 'place16', 'rgba16f', 'full'),
    'placeout': ('output', 'display', 'rgba8', 'win'),
    # FSR_PLACEGATE=1: pxl_place_need's bitmap, a bit a 16 x 16 block (fichain.place_need_words: rows of 64 words), whole
    'placeneed': ('place_need', 'placeneed', 'r32ui', 'full'),
}
# what wrote an item that no stage writes
SOURCE = dict(previous='game', current='game', game_vectors='game', game_depth='game', optical_flow='optical flow',
              luma_prev_4='shadow luma', luma_cur_4='optical flow', luma_prev_3='shadow luma', luma_cur_3='optical flow',
              placein='capture: fi_interpolate and pxl_apply again')
ATLAS_KERNELS = ('fi_compute_game_vector_field_inpainting_pyramid', 'fi_compute_inpainting_pyramid', 'fi_disocclusion_mask',
                 'fi_interpolate', 'fi_inpainting')       # the console runs <name>_atlas (tools/fsr/ffx-atlas.patch)
HUD_KERNELS = ('fi_interpolate', 'fi_compute_inpainting_pyramid')   # <name>_hud on the PC, <name>_atlas_hud on the console (ffx-hud.patch)
DM_KERNELS = ('fi_disocclusion_mask',)               # <name>_dm on the PC, <name>_atlas_dm on the console (ffx-dm.patch)
                                                     # and <name>_dm_sil, <name>_atlas_dm_sil with ffx-sil.patch on top,
                                                     # and either with _still behind it with ffx-still.patch on top
HUDPREV_KERNELS = ('fi_interpolate',)                 # <name>_hudprev on the PC, <name>_atlas_hudprev on the console (ffx-hudprev.patch)
                                                     # and <name>_hudfall, <name>_atlas_hudfall with ffx-hudfall.patch on top
EDGE_KERNELS = ('fi_interpolate',)                    # <name>[_hud]_edge on the PC, <name>_atlas[_hud]_edge on the console (ffx-edge.patch)


def console_kernel(name):
    """FSR_HOLD=1 and FSR_STILL=2: fichain's *_hold and *_still2 are the console's kernel of the name before them with the
    same ending. FSR_SHADOW=1: fichain's fi_interpolate*_shadow is the console's kernel of the name before it with _shadow behind.
    The kernel the console runs for fichain's: the *_atlas variant where the pyramid is bound, *_atlas_hud for a
    HUD variant (fichain's <name>_hud), and *_edge behind either for the edge variant (fichain's <name>[_hud]_edge,
    tools/fsr/ffx-edge.patch), and *_dm behind the atlas for the half-vector mask (fichain's <name>_dm, ffx-dm.patch).
    FSR_STRADDLE=1: fichain's *_straddle is the console's kernel of the name before it with _straddle behind (behind _nd too:
    tools/fsr/sequence.py's perf2_kernel); FSR_STRADDLE=2's fi_interpolate*_straddle2 likewise."""
    if name.endswith('_uim') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_uim')]) + '_uim'   # FSR_UIMOTION=1
    if name.endswith('_straddle2') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_straddle2')]) + '_straddle2'
    if name.endswith('_straddle') and name.startswith(('fi_interpolate', 'fi_disocclusion_mask')): return console_kernel(name[:-len('_straddle')]) + '_straddle'
    if name.endswith(('_prevzh', '_prevzv', '_prevzj', '_prevzk')) and name.startswith('fi_disocclusion_mask'): return console_kernel(name[:-len('_prevzh')]) + name[-len('_prevzh'):]
    if name.endswith('_hold'): return console_kernel(name[:-len('_hold')]) + '_hold'
    if name.endswith('_shade') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_shade')]) + '_shade'
    if name.endswith('_light') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_light')]) + '_light'
    if name.endswith('_hc') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_hc')]) + '_hc'
    if name.endswith('_mv') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_mv')]) + '_mv'
    if name.endswith('_slide') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_slide')]) + '_slide'
    if name.endswith('_lightz') and name.startswith(('fi_interpolate', 'fi_disocclusion_mask')): return console_kernel(name[:-len('_lightz')]) + '_lightz'
    if name.endswith('_still2'): return console_kernel(name[:-1]) + '2'
    if name.endswith('_shadow') and name.startswith('fi_interpolate'): return console_kernel(name[:-len('_shadow')]) + '_shadow'
    if name.endswith('_still') and (name[:-len('_still')].endswith('_dm') or name[:-len('_still')].endswith('_dm_sil')):
        return console_kernel(name[:-len('_still')]) + '_still'
    if name.endswith('_dm_sil') and name[:-len('_dm_sil')] in DM_KERNELS: return console_kernel(name[:-len('_sil')]) + '_sil'
    if name.endswith('_hudprev') and name[:-len('_hudprev')] in HUDPREV_KERNELS: return console_kernel(name[:-len('_hudprev')]) + '_hudprev'
    if name.endswith('_hudfall') and name[:-len('_hudfall')] in HUDPREV_KERNELS: return console_kernel(name[:-len('_hudfall')]) + '_hudfall'
    if name.endswith('_dm') and name[:-len('_dm')] in DM_KERNELS: return console_kernel(name[:-len('_dm')]) + '_dm'
    if name.endswith('_edge'):
        base = name[:-len('_edge')]
        if (base[:-len('_hud')] if base.endswith('_hud') else base) in EDGE_KERNELS: return console_kernel(base) + '_edge'
    hud = name.endswith('_hud') and name[:-4] in HUD_KERNELS
    base = name[:-4] if hud else name
    return base + ('_atlas' if base in ATLAS_KERNELS else '') + ('_hud' if hud else '')


def cd(a, b): return (a + b - 1) // b


_atlas = None
def atlas_layout(W, H):
    """((width, height), [(x, y, w, h) of level 0, 1, ...]): tools/fsr/check-atlas.py's layout, which it proves to be
    the one the shaders compute."""
    global _atlas
    if _atlas is None:
        spec = importlib.util.spec_from_file_location('check_atlas', os.path.join(HERE, 'check-atlas.py'))
        _atlas = importlib.util.module_from_spec(spec); spec.loader.exec_module(_atlas)
    return _atlas.layout(W, H)


def windows(W, H, RW, RH, window):
    """The render window (x, y, w, h) and the display window over the same part of the picture. window: (w, h) of the
    render window, centred, or None for the whole picture; (w, h, y): its top at render row y instead (FSR_WINY), still
    centred across; (w, h, y, x): and its left at render column x (FSR_WINX; y None: centred down). The display window's
    edges are on multiples of 16."""
    if window is None: return (0, 0, RW, RH), (0, 0, W, H)
    rw, rh = min(window[0], RW), min(window[1], RH)
    rx, ry = (RW - rw) // 2, (RH - rh) // 2
    if len(window) > 2 and window[2] is not None: ry = max(0, min(window[2], RH - rh))
    if len(window) > 3: rx = max(0, min(window[3], RW - rw))
    dx, dy = rx * W // RW // 16 * 16, ry * H // RH // 16 * 16
    dw, dh = min(W - dx, cd(cd((rx + rw) * W, RW) - dx, 16) * 16), min(H - dy, cd(cd((ry + rh) * H, RH) - dy, 16) * 16)
    return (rx, ry, rw, rh), (dx, dy, dw, dh)


def shadow_grid(W, H):
    """FSR_SHADOW=1's decision buffer as an image: (row pitch in words, rows), and the grid's width."""
    return ((cd(W, 16) + 63) & ~63, cd(H, 16)), cd(W, 16)


def hold_grid(RW, RH):
    """FSR_HOLD=1's gate buffer as a linear R32UI image of rows of 64 words (256 bytes, as a linear image's rows must be):
    (64, rows), at least fichain.hold_gate_words(RW, RH) words. The kernels address it as a buffer, by their own rows."""
    return (64, cd(cd(RW, 8) * cd(RH, 8) * 2, 64))


def placeneed_rows(W, H):
    """FSR_PLACEGATE=1's bitmap as a linear R32UI image of rows of 64 words (fichain.place_need_words)"""
    return cd(8 * cd(H, 16), 64)


def set_pxband(on):
    """FSR_PXBAND=1: pxl_mean is pxl_mean_rgb's image (RGBA16F, two texels a 4 x 4 block: previous, current)."""
    ITEMS['pxl_mean'] = ('pxl_mean', 'pxlmean', 'rgba16f' if on else 'rg16f', 'full')


def plan(W, H, RW, RH, stages, window, of='full', still=False, shadow=False, hold=False, light=False, lightz=False, pxlight=False,
         place=False, placegate=False, straddle=False):
    """The items a capture of these stages holds: every item a stage reads or writes, once. Per item a list of parts
    (part name, x, y, w, h) in its space (display, render, flow: cd(W, 8) x cd(H, 8), or the atlas). of: FSR_OF (stages_of).
    still: FSR_STILL=1 or 2, shadow: FSR_SHADOW=1, hold: FSR_HOLD=1, light: FSR_LIGHT=1, lightz: FSR_LIGHTZ=1, pxlight:
    FSR_PXLIGHT=1, place: FSR_PLACE=1, placegate: FSR_PLACEGATE=1, straddle: FSR_STRADDLE=1 (stage_table)."""
    STAGE = stage_table(still, shadow, hold, light, lightz, pxlight, place, placegate, straddle)
    runs = stages_of(of, shadow, hold, light, lightz, pxlight, place, placegate, straddle)
    assert set(stages) <= set(runs), 'FSR_OF=%s runs no stage %s' % (of, ', '.join(sorted(set(stages) - set(runs))))
    names = []
    for s in stages:
        for n in STAGE[s]['inputs'] + STAGE[s]['outputs']:
            if n not in names: names.append(n)
    R, D = windows(W, H, RW, RH, window)
    (aw, ah), rects = atlas_layout(W, H)
    out = []
    for n in sorted(names, key=list(ITEMS).index):
        res, space, fmt, how = ITEMS[n]
        if how == 'full':
            size = dict(render=(RW, RH), flow=(cd(W, 8), cd(H, 8)), luma3=(W >> 3, H >> 3), luma4=(W >> 4, H >> 4),
                        shadow=shadow_grid(W, H)[0], hold=hold_grid(RW, RH), light=light_grid(W, H, (RW, RH) if lightz else None, straddle)[0],
                        pxlmean=(W // 4 * (2 if ITEMS['pxl_mean'][2] == 'rgba16f' else 1), H // 4),
                        place16=(cd(W, 16), cd(H, 16)), placeneed=(64, placeneed_rows(W, H)))[space]
            parts = [('all', 0, 0) + size]
        elif how == 'win' and space == 'place4':
            # the display window's 4 x 4 blocks (its edges are on multiples of 16) and one more on each side, within the image
            x0, y0 = max(0, D[0] // 4 - 1), max(0, D[1] // 4 - 1)
            x1, y1 = min(cd(W, 4), (D[0] + D[2]) // 4 + 1), min(cd(H, 4), (D[1] + D[3]) // 4 + 1)
            parts = [('all', x0, y0, x1 - x0, y1 - y0)]
        elif how == 'win':
            parts = [('all',) + (R if space == 'render' else D)]
        else:
            # level 0: the window, halved (the pyramid's level 0 is the picture at half size); the column: whole. The
            # game vector field's pyramid covers the render size (its readers address RenderSize() >> (level + 1)).
            win, full = (R, (RW, RH)) if how == 'game' else (D, (W, H))
            x, y = win[0] // 2, win[1] // 2
            l0 = (x, y, min(cd(win[0] + win[2], 2), full[0] // 2) - x, min(cd(win[1] + win[3], 2), full[1] // 2) - y)
            col = (rects[1][0], 0, min(aw - rects[1][0], cd(full[0], 4)), ah)
            parts = [('level0',) + l0, ('column',) + col]
        writer = [s for s, d in STAGE.items() if n in d['outputs'] and s in runs]
        if not writer and n.startswith('optical_flow_motion_vector_field'): writer = ['clear']   # FSR_OF=off: only the clear
        out.append(dict(name=n, resource=res, space=space, fmt=fmt, how=how, parts=parts,
                        producer=writer[0] if writer else SOURCE[n],
                        consumers=[s for s in stages if n in STAGE[s]['inputs']]))
    return out


def record(game, log=None, hdr=False, hud=False, edge=False, dm=False, of='full', hudprev=False, sil=False, hudfall=False, still=False,
           shadow=False, hold=False, shade=False, edgefield=False, light=False, lightz=False, slide=False, stillfield=False,
           pxlight=False, prevzh=False, pxband=False, ovclean=False, pxsplit=False, hudcoarse=False, place=False, lightmv=False, placegate=False,
           stillland=0, straddle=False, uimotion=False):
    """fichain's interpolation for this game (fichain.GAME with these values), recorded and not run: a Chain whose
    .passes are dict(name, label, groups, binds, src) for a dispatch and dict(name='clear', resource, value) for a
    clear, in the host's order (also in .recorded), and whose .res, .cb_fi, .cb_pyr_rows are fichain's. hdr: the frames and the
    output are the display's 10-bit words (fichain.Chain). hud: with the HUD layer (fichain's hud=; the passes are then
    fi_interpolate_hud and fi_compute_inpainting_pyramid_hud, with 'r_hud_layer' bound to 'hud_layer'). edge: fi_interpolate as its
    edge variant (fichain's edge=, tools/fsr/ffx-edge.patch). dm: fi_disocclusion_mask as its half-vector variant (fichain's
    dm=, tools/fsr/ffx-dm.patch); sil: and its depth estimate from the field entry (fichain's sil=, ffx-sil.patch); still: and
    its test against still occluders (fichain's still=, ffx-still.patch). of: fichain's of= (FSR_OF): with 'off' there is no fi_optical_flow_vector_field and no
    optical flow image. hudprev: fi_interpolate as fi_interpolate_hudprev with 'r_hud_previous' bound to 'hud_prev' (fichain's
    hud_prev=, tools/fsr/ffx-hudprev.patch; needs hud); hudfall: as fi_interpolate_hudfall (fichain's hud_fall=,
    tools/fsr/ffx-hudfall.patch; needs hudprev). shadow: shadow_decide and fi_interpolate*_shadow (fichain's shadow=,
    tools/fsr/ffx-shadow.patch); the luma pyramid levels it reads are then made too (empty), for a pass run afterwards. hold:
    the mask and the interpolation as their *_hold variants (fichain's hold=, tools/fsr/ffx-hold.patch). still=2: the mask's
    *_still2 variant (ffx-still2.patch). shade: fi_interpolate as its *_shade variant (fichain's shade=, tools/fsr/ffx-shade.patch). edgefield: fi_game_motion_vector_field as its *_edgefield variant (fichain's edgefield=, ffx-edgefield.patch). light: light.comp and fi_interpolate as its *_light variant (fichain's light=, ffx-light.patch). lightz: the mask and fi_interpolate as their *_lightz variants (fichain's lightz=, ffx-lightz.patch). slide: fi_interpolate as its *_lightz_slide variant (fichain's slide=, ffx-slide.patch). lightmv: fi_interpolate as its *_lightz_slide_mv variant and pxl_apply* as pxl_apply*_mv (fichain's lightmv=, ffx-lightmv.patch, FSR_LIGHTMV). stillfield: fi_game_motion_vector_field as its *_edgefield_stillfield variant (fichain's stillfield=, ffx-stillfield.patch). stillland: 1, 2 or 3, fi_game_motion_vector_field as its *_edgefield_stillfield_land<k> variant (fichain's stillland=, ffx-stillland.patch, FSR_STILLLAND; with stillfield). straddle: the mask and fi_interpolate as their *_straddle variants, the mask writing a second bit plane into 'light' (fichain's straddle=, ffx-straddle.patch, FSR_STRADDLE; with lightz and slide); 2: fi_interpolate as *_straddle2 (FSR_STRADDLE=2). uimotion: ui_pack, ui_tiles, ui_vote three times (labels ui_vote1, ui_vote2, ui_hold) after hud_coarse, fi_interpolate as *_straddle2_uim and ui_draw last (fichain's uimotion=, ffx-uimotion.patch, FSR_UIMOTION=1; with hudcoarse and straddle=2). pxlight: pxl_mean and pxl_apply (or pxl_apply_hud) after fi_inpainting (fichain's pxlight=). pxsplit: pxl_apply_band as pxl_apply_rgb (label 'pxl_apply') and pxl_band (label 'pxl_band') (fichain's pxsplit=, FSR_PXSPLIT=1). hudcoarse: hud_coarse (label 'hud_coarse') before the mask and fi_interpolate as its *_hc variant (fichain's hudcoarse=, ffx-hudcoarse.patch; FSR_HUDCOARSE=1). prevzh: the mask as its *_lightz_prevzh variant ('h' or True; 'v': *_lightz_prevzv), with 'r_prevz_kept' bound to 'prevz_kept' (fichain's prevz= with prevz_test='h' or 'v', tools/fsr/ffx-prevz.patch; FSR_PREVZ=4 or 5). ovclean: light, pxl_mean and pxl_apply as light_ov, pxl_mean[_rgb]_ov and pxl_apply[_band]_hud_ov, with 'save_ov', 'save_mn' and 'hud_prev' bound, and both field passes as their *_ov variants (ffx-ovclean.patch) with 'hud_prev', 'save_ov' and 'save_mn' bound (fichain's ovclean=, with stillfield; FSR_OVCLEAN=1). place: pxl_place_mean and pxl_place (or their _hud variants) after pxl_apply (fichain's place=, FSR_PLACE=1). placegate: a clear of 'place_need' and pxl_place_need (or its _hud variant) before them (fichain's placegate=, FSR_PLACEGATE=1). The optical flow is not recorded (the console's is tools/fsr/sequence.py's, proven by tools/fsr/check-of.py). fichain.Chain.dispatch(c, ...) runs one
    of the passes afterwards."""
    import numpy as np
    import fichain

    class Recorder(fichain.Chain):
        def dispatch(self, kernel, groups, binds, label=None, src='', push=None):
            self.passes.append(dict(name=kernel, label=label or kernel, groups=tuple(groups), binds=dict(binds), src=src,
                                    **({'push': list(push)} if push is not None else {})))

        def clear(self, name, value=0, src=''):
            self.passes.append(dict(name='clear', label='clear ' + name, resource=name, value=value, src=src))

    g = dict(fichain.GAME, **(game or {}))
    (dw, dh), (rw, rh) = g['display'], g['render']
    frame = (lambda: np.zeros((dh, dw), np.uint32)) if hdr else (lambda: np.zeros((dh, dw, 4), np.uint8))   # hdr: 10-bit words
    c = Recorder(frame(), frame(), np.zeros((rh, rw, 2), np.float16),
                 np.zeros((rh, rw), np.float32), game=game, given={'optical_flow': np.zeros((cd(dh, 8), cd(dw, 8), 2), np.int16)},
                 log=log or (lambda *a: None), snapshots=False, hud=np.zeros((dh, dw, 4), np.uint8) if hud else None, edge=edge, dm=dm, of=of, sil=sil,
                 **({'still': still if still == 2 else True} if still else {}), **({'hold': True} if hold else {}), **({'shade': True} if shade else {}), **({'edgefield': True} if edgefield else {}), **({'light': True} if light else {}), **({'lightz': True} if lightz else {}), **({'slide': True} if slide else {}), **({'stillfield': True} if stillfield else {}), **({'pxlight': True} if pxlight else {}), **({'pxband': True} if pxband else {}), **({'pxsplit': True} if pxsplit else {}), **({'hudcoarse': True} if hudcoarse else {}), **({'lightmv': True} if lightmv else {}), **({'prevz': np.zeros((cd(rh, 2), cd(rw, 2), 4), np.float16), 'prevz_test': prevzh if prevzh in ('h', 'v', 'j', 'k') else 'h'} if prevzh else {}), **({'shadow': True} if shadow else {}), **({'hud_prev': np.zeros((dh // 2, dw // 2), np.uint8)} if hudprev else {}), **({'hud_fall': True} if hudfall else {}), **({'ovclean': True} if ovclean else {}), **({'place': True} if place else {}), **({'placegate': True} if placegate else {}), **({'stillland': stillland} if stillland else {}), **({'straddle': straddle} if straddle else {}), **({'uimotion': uimotion} if uimotion else {}))
    c.run()                                               # the optical flow is given: only its image is made
    if shadow:                                            # what shadow_decide reads of it (fichain makes them only for a flow it runs)
        for l in (3, 4): c.img('luma_cur_%d' % l, 'r8ui', size=(dw >> l, dh >> l))
    c.recorded = list(c.passes)                           # .passes grows when a pass is run afterwards
    return c

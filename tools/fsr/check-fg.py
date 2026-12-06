#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check FSR 3's frame interpolation as the console ran it (FSR_SEQ=fg) against the same passes on the PC.

  tools/fsr/check-fg.py [--hdr] <folder with the /data/lpz/fsr/* of one capture> [out/fsr/fsr_manifest.json]
  tools/fsr/check-fg.py --selftest [--hdr] [<folder of an FSR_SEQ=in capture> <its manifest> [<manifest of an FSR_SEQ=fg build>]]
      FG_TEST=<folder for its output>  FG_FAULTS=<comma list of FAULTS, or none>  FG_GAME=<JSON, e.g. {"rect_inset": 2}>
      FG_DM=1 (the chain and the judge with fi_disocclusion_mask_dm, as a manifest of FSR_DM=1 says)
      FG_OF=lite|off (the chain and the judge as a manifest of FSR_OF=lite or off says)

Needs the kernels the console ran (LSFG_FSR_DIR, as for tools/fsr/ref.py: the build of "fi of fia" the payload was
made from, with "fidm" for a manifest with "dm": 1, an FSR_DM=1 build) and runs in the container of
tools/fsr/Dockerfile (lavapipe, numpy).

Per stage (tools/fsr/fgcap.py STAGES; the manifest says which ones the capture holds), the pass runs on the PC
(fichain's dispatch of it: kernel, groups, bindings, constants) on the console's captured inputs of that stage, and
its outputs are compared with the console's. So a difference stays in the stage that made it: each stage starts from
what the console had, not from what the PC computed before.

Most images are captured as a window (FSR_WIN). Outside it an input is unknown: the pass runs twice, with the unknown
texels 0 and with noise, and only output texels equal in both runs are compared ("determined"); the share is printed.
The pyramids' upper levels depend on the whole picture and are mostly undetermined unless FSR_WIN=full.

What "equal" means, per output (RULES, limits in LIMITS, fixed before any console run; gfield_model below is not):
  exact   bit for bit. Dilated depth is a copy of one input texel; the reconstructed depths are atomic maxima of such
          copies at positions computed in float, so a texel can move where a position sits on a texel edge (limit 99.5%).
  f16     16-bit floats computed in 32 bits: the console converts towards zero (pack_half_2x16_rtz in RADV's dump of
          FSR's kernels; for image stores the hardware's conversion, not looked up), lavapipe to the nearest. Accepted:
          the PC's value, or the one a step nearer to zero (what truncation gives where rounding went up). The share
          within 4 steps is printed and limited too: averages (the pyramids) may differ in the last bit of 32.
  field   the packed vector fields (two r32ui images): priorities in the high 16 bits exact, the 16-bit float of the
          vector in the low 16 bits by the f16 rule. The optical flow's field is also judged by check-fi.py's
          field_bounds, the test the console's field of FSR_SEQ=fi passed: where a block's position or priority sits
          on a cut, the last bit decides, and that test gives such blocks both outcomes.
  unorm   8-bit outputs (the picture, the masks): within 1 code for 99.5% and within 2 for 99.9% (check-fi.py's limits;
          the texture unit filters with weights of its own precision).
The game vector field has a second test, gfield_model, and passes if either holds. It was written AFTER the first
console capture (run27, a camera turn, 2026-11-30), whose game vector field failed the rule above: priorities equal in
74% (x) and 70% (y) of the cells. Why: the low priority of an entry is round(31 * the luma ratio of two colours the
pass samples with the texture unit's bilinear filter), and lavapipe filters RGBA8 in 8.8 fixed point, rounding each
lerp to 8 bits (texture_filter 'lavapipe': equal to lavapipe's field of run27 in every determined cell), where the
console filters in float with weights on a 1/256 grid (texture_filter 'console'). The low priority then differs by 1
in 21% of the cells, and the atomic maximum picks another block's vector in many of them. gfield_model is the pass in
numpy with the console's filter; on run27 it agrees with the console's field in 99.97% of 118096 cells (36 of the 37
others are cells where a low priority sits within 0.05 of a cut), with lavapipe's field in 69.80%. Deliberately wrong
fields on run27: 3% of high priorities +1 (the self-test's fault) 94.71%, 3% of low priorities +1 96.86%, moved by one
cell 37.56%, x and y swapped 13.38%, vectors x1.01 13.38%; the model with previous and current swapped 15.09%, with near
x3 13.38%, with the dilated vectors x1.05 13.01% (13% are cells where neither field has a primary entry). The console
filter was picked from about twenty variants on that one capture (x entries equal to the model's with truncated
16-bit vectors: weights rounded to 1/256 99.97%, exact float weights 99.47%, rounded to 1/512 99.24%, cut to 1/256
99.00%, rounded to 1/128 98.43%, 1/64 97.79%), so it is fitted to run27. On run27's optical flow field (check-fi.py's
model, not fitted) it gives the console's priorities in 97.4% of the cells against 60% for lavapipe's filter, and
lavapipe's filter gives lavapipe's priorities in 99.98%. The self-test judges its captures (made on lavapipe) with
gfield_model on lavapipe's filter (FILTER): on the synthetic scene clean 100%, fault gfield 94.65%, stale 9.46%; from run20 (4K) 99.99%, 93.99%, 0.01%.
The disocclusion mask has a second test, mask_variant (added with FSR_DM=1, 2026-12-01, before any console run of it):
stock fi_disocclusion_mask and its half-vector variant (ffx-dm.patch) differ only in a strip near the edges at fast
motion, far too few texels for the unorm rule, so the other variant runs on the same inputs and, where the two differ
in at least 100 determined texels, the console must equal the manifest's kernel in 90% of them.
The game vector field has a kernel variant test too, field_variant (2026-12-03, written for FSR_STILLFIELD=1 before any
console run of it): its kernel without its last option (FSR_STILLFIELD's against FSR_EDGEFIELD's, FSR_EDGEFIELD's
against stock; stock against FSR_EDGEFIELD's) runs on the same inputs, and where the two hold different entries in at
least 100 determined cells (a primary entry against none, or both primary with vectors over 2 render pixels apart) the
console must agree with the manifest's kernel (the primary bit, and the vector within one render pixel) in 90% of
them; the low priority, which the filters move, is not compared. When the manifest's kernel is the one with the option,
those cells are left out of gfield_model, which models neither option. On run 75's and 76's HDR captures while driving
(stock kernel on the console; judged with FSR_EDGEFIELD=1 FSR_STILLFIELD=1 in the manifest) the two kernels differ in
334 to 8003 cells in ten of twelve, and the console agrees with the kernel without FSR_STILLFIELD in 100% of them and
with FSR_STILLFIELD's in 0%; with those cells replaced by the PC's FSR_STILLFIELD output (two captures) the other way
round. FSR_STILLLAND=1, 2 or 3 (the manifest's "stillland", 2026-12-04, before any console run of it): the field is judged
with fi_game_motion_vector_field_edgefield_stillfield_land<k> (the console runs its *_ov with FSR_OVCLEAN=1), against
FSR_STILLFIELD's kernel as the one without its last option; the cells left out of gfield_model are those where the
recorded kernel differs from FSR_STILLFIELD's or from FSR_EDGEFIELD's (it models neither option).
FSR_OF (the manifest's "of", 2026-12-01, before any console run of it): with "lite" the optical flow FSR reads is level
1's scale output, level 1's vectors doubled, so every component of the captured flow must be even ("flow"; a full flow
has odd ones wherever level 0's search moved a block by an odd offset). The ofield stage is judged as before, from the
captured flow: it does not care how the flow was made. Which flow the console computed is check-of.py's to judge, on an
FSR_SEQ=of FSR_OF=lite capture. With "off" there is no flow and no ofield stage, and the optical flow's vector field,
which fi_interpolate reads, must be 0 wherever captured: the clear's, which is what fi_optical_flow_vector_field leaves
on a zero flow (no vector there is longer than a pixel, so it stores nothing). The self-test adds a fault for each.
FSR_SHADOW=1 (the manifest's "shadow", 2026-12-02, before any console run of it): the stage 'shadow' is
tools/fsr/shadow_decide.comp, one word per 16 x 16 display block (bytes: R the weight 255 w, G and B the two frames'
level-4 luma texels). Rule "shadow": G and B equal and R within one code, for 99.5% of the determined blocks (R is a
ramp of floats computed with log2, which may differ in the last bit between the console and lavapipe). G and B alone
tell that the kernel ran on this frame's pyramids (a buffer it did not write holds zeros, or another frame's luma); how
many blocks the rule fired in (R above 0) is printed, and a capture without a still shadow under moving vectors fires
in none, which is no failure. Fewer than 100 compared blocks: inconclusive. With FSR_SHADOW the interp stage reads the
decision as well (fi_interpolate*_shadow, tools/fsr/ffx-shadow.patch).
FSR_HOLD=1 (the manifest's "hold", 2026-12-02, before any console run of it): the stage 'hold' is fi_disocclusion_mask's
*_hold variant judged by its second output, the gate's depth bits (one per render texel, a word per 8 x 4 texels;
tools/fsr/ffx-hold.patch). Rule "gate": the words equal in 99.5% of the determined words (a bit is a test of a depth
decoded from a priority against two bounds, which may fall the other way in the last bit of a float); how many bits are
set is printed, and a capture with none set (no near surface under moving vectors) is no failure. Fewer than 100
compared words: inconclusive. With FSR_HOLD the interp stage reads the bits as well (fi_interpolate*_hold). FSR_STILL=2
(the manifest's "still": 2): the mask is judged with its *_still2 kernel, and mask_variant runs the *_still one beside it.
FSR_LIGHT=1 (the manifest's "light"): the stage 'light' is tools/fsr/light.comp, one word a 16 x 16 display block (two
16-bit float means); rule "light": both halves within two 16-bit steps in 99% of the determined words (the sums run in
another order); fewer than 100 compared words: inconclusive. FSR_LIGHTZ=1 (the manifest's "lightz", 2026-12-02, before
any console run of it): fi_disocclusion_mask's *_lightz variant writes FSR_HOLD's layout of gate bits into the light
buffer's rows behind light.comp's (tools/fsr/ffx-lightz.patch); the stage 'lightz' judges those rows by rule "gate", the
stage 'light' the rows before them, and the interp stage reads both (fi_interpolate*_lightz). A capture of 'disocc' and
'light' holds every item 'lightz' reads and writes, so 'lightz' is judged then even when FSR_CAP does not name it.
FSR_STRADDLE=1 (the manifest's "straddle", 2026-12-04, before any console run of it): fi_disocclusion_mask's *_straddle
variant also writes a second bit plane into the light buffer, behind hud_coarse's words (fichain.straddle_base to
straddle_end, one word per 8 x 8 render texels; tools/fsr/ffx-straddle.patch), and the item 'light' then holds the buffer's
rows through it (fgcap.light_grid: 715 at 4K). The stage 'straddle' judges those words by rule "gate", only words whose
every bit the capture determines (straddle_determined: the field entry and dilated depth at each texel, and the segment
from t - h to t + h the test reads, inside the captured window); 'lightz' then judges only the gate's own rows (not
hud_coarse's words or the plane). The plane does not read FSR_PREVZ's kept image, so without FSR_CAP=prevz the stage runs on a
zero one. A capture of 'disocc' and 'light' holds every item 'straddle' reads and writes, so it is judged then too. The
interp stage is judged with fi_interpolate*_straddle, and where it and the kernel without the option differ by more than one
code (straddle_variant) the console must be within one code of the first. FSR_STRADDLE=2 (the manifest's "straddle": 2,
2026-12-05, before any console run of it): the same mask and plane, fi_interpolate*_straddle2 (the term's moved test on the
larger side, notch3's mxa); straddle_variant then tells it from FSR_STRADDLE=1's fi_interpolate*_straddle.
FSR_PXLIGHT=1 (the manifest's "pxlight"): the stage 'pxlmean' is pxl_mean (rule f16), the stage 'pxl' pxl_apply (and
FSR_PXSPLIT's pxl_band) run again in the capture on the picture of its second run of fi_interpolate (rule unorm).
FSR_PLACE=1 (the manifest's "place", 2026-12-04, written before any console run of it): the stage 'placemean' is
pxl_place_mean, the stage 'place' pxl_place, both run again in the capture on the picture of its second run of
fi_interpolate and pxl_apply ('placein'). Rule "block" for place4 and place16 (ln of 4 x 4 and 16 x 16 means, a 16-bit float
each, and the flag w): the three light channels within two 16-bit steps and w equal, in 99% of the determined texels
(log() is the GPU's on the console and llvmpipe's on the PC, and either may land on the other side of a rounding); fewer
than 100 compared blocks: inconclusive. 'placeout' by rule unorm. Determined: for placemean the blocks whose every pixel
and dilated vector the capture holds, for place the pixels whose every read the capture holds (place_determined: the walk
along the half vector reads up to four half vectors away, towards the still content), on top of the fills' agreement. How
many pixels the rule changed is printed; none (no followed vehicle in the window) is no failure, but then only the
rule's early returns were compared. Both are judged with the kernels without the HUD layer: a window with no HUD and
none of LPZ's boxes in it.
FSR_PLACEGATE=1 (the manifest's "placegate", 2026-12-04, before any console run): pxl_place_need's bitmap (item
'placeneed', whole: a bit a 16 x 16 block) is captured with the place stages, and the stage 'placeneed' is judged whenever
'place' is: pxl_place_need_strict (the apply's first tests as the apply runs them, with its thresholds, (6) only at the
first place where (1) holds; the console's need pass is 1% looser and tests every place; without the HUD layer, as the
place stages) on the capture's inputs, its field entries cleared at every render texel one of whose display pixels the capture does not
determine (placeneed_alive), so its bits come from determined pixels alone; rule "needbits": every block it marks is
marked on the console (which may mark more: pixels outside the window mark blocks inside it). No block marked by the PC:
inconclusive (on foot the rule never acts). 'placemean' compares only the blocks the captured bitmap marks (the gated pass
writes no other); 'place' runs pxl_place_gate on the captured bitmap, as the console ran it.
A stage is inconclusive when it is not exercised: too little motion, too few determined texels, no inpainting.
Also checked: the constant slots are fichain's for the manifest's game, the counters run, the picture's alpha is 1,
and the second run of fi_interpolate in the capture section gives the frame's picture where fi_inpainting writes
nothing (fgcap.py: the capture computes two images again).

--hdr: a capture taken with the console in HDR. The two frames, the interpolated picture and the output are then the
display's packed 10-bit words (2:10:10:10, R in bits 0..9), not RGBA8: the passes on the PC get them as such (fichain
with rgb10a2 images), the numpy models get the decoded values (code / 1023), and "unorm" compares within one and two
10-bit codes. What is not validated in HDR: gfield_model's console filter was fitted to an 8-bit capture, so a game
vector field that passes only by gfield_model is reported inconclusive, with a note. A capture of FSR_MV=copy (c4) reads
the game's vectors from the copy taken right after the game's upscaler call; its 'game_vectors' is that copy as FSR's
passes read it, so the stages are fed with what the console had in HDR too (the texture at the flip, garbage in HDR, is
'flip_vectors', which only tools/fsr/check-copy.py reads).

--selftest: the whole chain on the PC (fichain) makes a capture as the console would write it, from a synthetic scene
(two layers moving differently over a textured background: disocclusion, inpainting) or from an FSR_SEQ=in capture,
with a console-like truncation of every 16-bit float the chain stores (a random 30% of them a step nearer to zero,
before the next pass reads them). The check must accept it. Then one fault at a time, put into the chain at its pass so
that everything after it is consistent with it, as a broken kernel on the console would be, and the check must reject
that stage and only that one. Output under the folder given by FG_TEST (default ./fgtest). With --hdr the synthetic
scene's frames are 10-bit words (8-bit values scaled, with a code of noise) and the capture is written as the console
writes an HDR one."""
import glob, importlib.util, json, os, re, struct, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fichain, fgcap, ref

HDR = False                                                # --hdr (set by check and selftest)
NUM = dict(rgba8=56, r8=1, r8ui=5, rg8=14, rg16f=29, rgba16f=71, r32f=22, r32ui=20, rg16i=28, raw_mv=56, raw_depth=56)   # hardware format numbers
RULES = dict(dilated_depth='exact', dilated_motion_vectors='f16', reconstructed_depth_previous_frame='exact',
             reconstructed_depth_interpolated_frame='exact', game_motion_vector_field_x='field', game_motion_vector_field_y='field',
             pyramid_game='f16', optical_flow_motion_vector_field_x='field', optical_flow_motion_vector_field_y='field',
             disocclusion_mask='unorm', interpolated='unorm', inpainting_mask='unorm', pyramid_color='f16', output='unorm',
             still_shadow='shadow', hold_gate='gate', light='light', pxl_mean='f16', pxlout='unorm', place4='block', place16='block',
             placeout='unorm', placeneed='needbits')
LIMITS = dict(exact=0.999, exact_reprojected=0.995, f16=0.99, f16_within4=0.999, field=0.99, unorm1=0.995, unorm2=0.999,
              rerun=0.9999, min_texels=1000, min_moving=200, dm_kernel=0.9, dm_min=100, shadow=0.995, shadow_min=100,
              gate=0.995, gate_min=100, light=0.99, light_min=100,   # light_min: words (a block's light each; 32400 at 4K)
              block=0.99, block_min=100)   # FSR_PLACE's block light: texels (place16 has 32400 at 4K, a few hundred in a window)
FILLS = 3                                                  # runs of a stage whose inputs have unknown texels
MARGIN = 2              # texels next to an undetermined one are not compared either: three fills do not catch every
                        # dependence on the unknown texels (in the self-tests a few masks' texels of 0.02% did differ)


def grow(mask, r):
    """mask, and every texel within r (Chebyshev) of it."""
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dy or dx:
                s = np.zeros_like(mask)
                s[max(0, dy):mask.shape[0] + min(0, dy), max(0, dx):mask.shape[1] + min(0, dx)] = \
                    mask[max(0, -dy):mask.shape[0] + min(0, -dy), max(0, -dx):mask.shape[1] + min(0, -dx)]
                out |= s
    return out
REPROJECTED = ('reconstructed_depth_previous_frame', 'reconstructed_depth_interpolated_frame')


def rgb(a):
    """Colour channels as int32 (..., 3) and the full-scale code: RGBA8 (..., 4) uint8, or HDR words (..., 1) uint32."""
    if a.dtype == np.uint32:
        w = a[..., 0] if a.shape[-1:] == (1,) else a
        return np.stack([(w >> s) & 1023 for s in (0, 10, 20)], -1).astype(np.int32), 1023
    return a[..., :3].astype(np.int32), 255


def opaque(a):
    """Whether alpha is full: 255, or 3 in the words' two top bits."""
    if a.dtype == np.uint32: return ((a[..., 0] if a.shape[-1:] == (1,) else a) >> 30) == 3
    return a[..., 3] == 255


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


class Item:
    """An item of the capture in its resource's layout (fichain's), with the texels the capture has."""
    def __init__(self, name, proto):
        self.name, self.proto = name, proto                # proto: an array of the resource's shape and type
        self.a = np.zeros_like(proto); self.known = np.zeros(proto.shape[:2], bool)

    def put(self, x, y, v):
        if v.ndim == 2: v = v[..., None]
        h, w = v.shape[:2]
        self.a[y:y + h, x:x + w] = v; self.known[y:y + h, x:x + w] = True

    def filled(self, fill, seed, rects=None):
        """The texels, the unknown ones 0 (fill 0), noise of the item's kind (fill 1), or the nearest known texel's
        (fill 2: what a picture or a vector field that goes on past the window looks like; without it a pan that carries
        texels from outside into the window goes unseen). rects: the regions the edge is taken in (pyramid levels)."""
        if fill == 0 or self.known.all(): return self.a.copy()
        if fill == 2:
            a = self.a.copy()
            for x, y, w, h in rects or [(0, 0, a.shape[1], a.shape[0])]:
                k = self.known[y:y + h, x:x + w]
                if not k.any() or k.all(): continue
                ys, xs = np.nonzero(k)
                y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
                assert k[y0:y1 + 1, x0:x1 + 1].all(), 'the known texels of %s are no rectangle' % self.name
                iy, ix = np.clip(np.arange(h), y0, y1), np.clip(np.arange(w), x0, x1)
                a[y:y + h, x:x + w] = a[y:y + h, x:x + w][iy][:, ix]
            return a
        rng = np.random.default_rng(seed)
        a, dt, sh = self.a.copy(), self.a.dtype, self.a.shape
        if dt == np.uint8: n = rng.integers(0, 256, sh, dtype=np.uint8)
        elif dt == np.uint32: n = rng.integers(0, 2 ** 32, sh, dtype=np.uint64).astype(np.uint32)
        elif dt == np.int16: n = rng.integers(-64, 64, sh).astype(np.int16)
        elif dt == np.float32: n = rng.uniform(0, 0.05, sh).astype(np.float32)
        else:
            n = rng.uniform(-0.05, 0.05, sh)
            if sh[-1] == 4: n[..., 2:] = rng.uniform(0, 1, sh[:-1] + (2,))    # the pyramids: priority/weight, low priority
            n = n.astype(dt)
        if self.name in ('previous', 'current', 'interpolated', 'output', 'pxlout', 'placein', 'placeout'):
            if n.dtype == np.uint32: n |= np.uint32(3 << 30)
            else: n[..., 3] = 255
        a[~self.known] = n[~self.known]
        return a


def f16_steps(a, b):
    """Per component, for 16-bit float bits a (console) and b (PC): equal (or both NaN), a the step of b nearer to
    zero, and the distance in steps."""
    a, b = a.astype(np.int32), b.astype(np.int32)
    nan = lambda x: ((x & 0x7c00) == 0x7c00) & ((x & 0x3ff) != 0)
    eq = (a == b) | (nan(a) & nan(b)) | (((a | b) & 0x7fff) == 0)
    toward = ((b & 0x7fff) != 0) & (a == b - 1) & ~nan(b)
    o = lambda x: np.where(x & 0x8000, -(x & 0x7fff), x & 0x7fff)
    return eq, toward, np.abs(o(a) - o(b))


def compare(rule, con, pc):
    """con, pc: arrays (n, c) of the compared texels. Returns the shares the rule's limits are on, and whether it holds."""
    s = {}
    if rule in ('exact',):
        s['equal'] = (con == pc).reshape(len(con), -1).all(1).mean()
        return s
    if rule == 'f16':
        eq, tw, d = f16_steps(con.view(np.uint16).reshape(len(con), -1), pc.view(np.uint16).reshape(len(pc), -1))
        s['equal'] = eq.all(1).mean(); s['rule'] = (eq | tw).all(1).mean(); s['within4'] = (d <= 4).all(1).mean()
        return s
    if rule == 'shadow':                                   # shadow_decide's words: R the weight, G and B the luma
        con, pc = con.reshape(-1).astype(np.uint32), pc.reshape(-1).astype(np.uint32)
        r = np.abs((con & 255).astype(np.int32) - (pc & 255).astype(np.int32))
        gb = (con >> 8) == (pc >> 8)
        s['equal'] = (con == pc).mean(); s['luma'] = gb.mean(); s['rule'] = (gb & (r <= 1)).mean()
        s['fired'] = int(((con & 255) > 0).sum())
        return s
    if rule == 'gate':                                     # FSR_HOLD's gate words: 32 bits each
        con, pc = con.reshape(-1).astype(np.uint32), pc.reshape(-1).astype(np.uint32)
        bits = lambda x: np.unpackbits(x.view(np.uint8)).astype(bool)
        s['equal'] = (con == pc).mean(); s['bits'] = (bits(con) == bits(pc)).mean()
        s['set'] = int(bits(con).sum())
        return s
    if rule == 'light':                                    # FSR_LIGHT's words: two 16-bit float means, summed in another order
        con, pc = con.reshape(-1).astype(np.uint32), pc.reshape(-1).astype(np.uint32)
        ok = np.ones(len(con), bool)
        for sh in (0, 16):
            eq, _, d = f16_steps(((con >> sh) & 0xffff).astype(np.uint16), ((pc >> sh) & 0xffff).astype(np.uint16))
            ok &= eq | (d <= 2)
        s['equal'] = (con == pc).mean(); s['rule'] = ok.mean()
        return s
    if rule == 'needbits':                                 # FSR_PLACEGATE's bitmap, one way: con, pc a bool a 16 x 16 block
        con, pc = con.reshape(-1).astype(bool), pc.reshape(-1).astype(bool)
        s['missing'] = int((pc & ~con).sum()); s['pc'] = int(pc.sum()); s['console'] = int(con.sum())
        return s
    if rule == 'block':                                    # FSR_PLACE's block light: three ln of means (16-bit floats) and the flag
        a, b = con.view(np.uint16).reshape(len(con), -1), pc.view(np.uint16).reshape(len(pc), -1)
        eq, _, d = f16_steps(a, b)
        s['equal'] = eq.all(1).mean(); s['rule'] = ((eq | (d <= 2))[:, :3].all(1) & eq[:, 3]).mean()
        s['valid'] = int(((a[:, 3] & 0x7fff) == 0).sum())
        return s
    if rule == 'field':
        con, pc = con.reshape(-1).astype(np.uint32), pc.reshape(-1).astype(np.uint32)
        eq, tw, _ = f16_steps((con & 0xffff).astype(np.uint16), (pc & 0xffff).astype(np.uint16))
        s['equal'] = (con == pc).mean(); s['rule'] = (((con >> 16) == (pc >> 16)) & (eq | tw)).mean()
        return s
    if con.dtype == np.uint32: con, pc = rgb(con)[0], rgb(pc)[0]      # HDR words: per channel, in 10-bit codes
    d = np.abs(con.astype(np.int32) - pc.astype(np.int32)).reshape(len(con), -1)[:, :3].max(1)
    s['equal'] = (d == 0).mean(); s['within1'] = (d <= 1).mean(); s['within2'] = (d <= 2).mean(); s['worst'] = int(d.max()) if len(d) else 0
    return s


def holds(rule, s, name):
    if rule == 'exact': return s['equal'] >= LIMITS['exact_reprojected' if name in REPROJECTED else 'exact']
    if rule == 'f16': return s['rule'] >= LIMITS['f16'] and s['within4'] >= LIMITS['f16_within4']
    if rule == 'field': return s['rule'] >= LIMITS['field']
    if rule == 'shadow': return s['rule'] >= LIMITS['shadow']
    if rule == 'gate': return s['equal'] >= LIMITS['gate']
    if rule == 'light': return s['rule'] >= LIMITS['light']
    if rule == 'block': return s['rule'] >= LIMITS['block']
    if rule == 'needbits': return s['missing'] == 0
    return s['within1'] >= LIMITS['unorm1'] and s['within2'] >= LIMITS['unorm2']


class Capture:
    """A capture as the manifest describes it, in fichain's layouts."""
    def __init__(self, folder, M, rec):
        self.M, self.rec = M, rec
        W, H = M['width'], M['height']
        (aw, ah), self.rects = fgcap.atlas_layout(W, H)
        self.items, self.ok = {}, True
        for e in M['images']:
            if 'item' not in e: continue                  # not of the chain: the copy's images, the flip read (check-copy.py)
            n = e['item']
            if n not in self.items:
                r = rec.res[e['resource'] if e['resource'] in rec.res else fgcap.ITEMS[n][0]]   # g2's luma_prev_*: now shadow_luma's
                proto = np.zeros((ah, aw, 4), np.float16) if n.startswith('pyramid_') else \
                    np.zeros((e['h'], e['w'], 1), np.uint32) if isinstance(r, ref.Buf) else r.levels[0]   # FSR_SHADOW's decision
                self.items[n] = Item(n, proto)
            v = self.read(folder, e)
            self.items[n].put(e['x'], e['y'], v)

    @staticmethod
    def read(folder, e):
        img = ref.console(folder, e)
        fmt = img.fmt
        v = img.levels[0]
        if e['kind'] == 'raw_mv': return np.ascontiguousarray(v).view('<f2').reshape(e['h'], e['w'], 2)
        if e['kind'] == 'raw_depth': return np.ascontiguousarray(v).view('<f4').reshape(e['h'], e['w'], 1)
        if fmt == 'rgb10a2':
            if not HDR: raise SystemExit('%s is 10-bit: an HDR capture; check it with --hdr (and FSR_MV=copy, or the game\'s vectors are garbage)' % e['name'])
            if e['kind'] != 'rgba8': raise SystemExit('%s: 10-bit, but the manifest says %s' % (e['name'], e['kind']))
            return v
        if HDR and e['kind'] == 'rgba8': raise SystemExit('%s is 8-bit: an SDR capture, but --hdr was given' % e['name'])
        if fmt != e['kind']: raise SystemExit('%s: format %s, the manifest says %s' % (e['name'], fmt, e['kind']))
        return v

    def levels(self, name, a=None, missing=0.0):
        """A pyramid item as fichain's mip chain, and per level the texels the capture has. fichain's chain has
        fichain.PYR_MIPS levels; an atlas of a display below 2048 wide has fewer (the shaders' chain of ffx-atlas.patch
        stops at 1x1), and the levels it lacks are unknown here (at 3840x2160 both have 11)."""
        it = self.items[name]
        a = it.a if a is None else a
        lv = [a[y:y + h, x:x + w] for x, y, w, h in self.rects]
        kn = [it.known[y:y + h, x:x + w] for x, y, w, h in self.rects]
        for l in range(len(lv), fichain.PYR_MIPS):
            lv.append(np.full((1, 1, 4), missing, np.float16)); kn.append(np.zeros((1, 1), bool))
        return lv, kn


KEPT_PREV = [None]                                         # FSR_PREVZ=4: the capture's kept previous frame (check)


def run_stage(rec, stage, cap, counters, fill, kernel=None):
    """The stage's pass on the PC with the capture's inputs (the unknown texels by fill). Returns its outputs by item.
    kernel: another kernel than the recorded one, with the same bindings (the mask's other variant, see judge)."""
    d = fgcap.STAGE[stage]
    e = [p for p in rec.recorded if p['label'] == d['label']]
    assert len(e) == 1, d['label']
    e = e[0]
    bound = set()
    for k, v in e['binds'].items():
        if isinstance(v, tuple): bound.add(v[0])
        elif isinstance(v, str): bound.add(v)
    if stage in ('placemean', 'place'):                   # FSR_PLACE=1: a binding the stage's items do not hold (one added to
        held = {fgcap.ITEMS[n][0] for n in d['inputs'] + d['outputs']}   # pxl_place.comp later) must not be read as zeros
        held.add('ui')                                    # LPZ's UI words: word 2 is g_hdr on the console, fichain's hdr (--hdr) here
        assert bound <= held, 'stage %s: %s binds %s, which no item of the stage holds (fgcap.PLACE*_STAGE, ITEMS)' % (
            stage, e['name'], ', '.join(sorted(bound - held)))
    for n in bound:                                       # what the pass reads and the capture does not have: 0 (the
        r = rec.res[n]                                    # zero image, cleared images, images every texel of which is written)
        if isinstance(r, ref.Buf): continue
        for l in r.levels: l[...] = 0
    rec.res['counters'] = ref.Buf(struct.pack('<2I', *counters))
    if stage == 'placeneed':                              # FSR_PLACEGATE=1: the list clears the bitmap before the pass
        rec.res['place_need'] = ref.Buf(bytes(len(rec.res['place_need'].data)))
    if 'prevz_kept' in bound:                             # FSR_PREVZ=4: the kept image the capture list read
        if KEPT_PREV[0] is None:                          # FSR_STRADDLE=1's plane (and FSR_LIGHTZ's bits) do not read it
            assert stage == 'straddle', 'stage %s reads the kept previous frame: capture it with FSR_CAP=prevz' % stage
            rec.res['prevz_kept'].levels[0][...] = 0
        else: rec.res['prevz_kept'].levels[0][...] = KEPT_PREV[0].reshape(rec.res['prevz_kept'].levels[0].shape)
    for i, n in enumerate(d['inputs']):
        it = cap.items[n]
        pyr = n.startswith('pyramid_')
        a = it.filled(fill, 1000 * list(fgcap.STAGE).index(stage) + i, cap.rects if pyr else None)
        res = fgcap.ITEMS[n][0]
        if pyr: rec._set(res, cap.levels(n, a, (0.0, 0.5, 0.25)[fill])[0])
        else: rec._set(res, a)
    if stage == 'placeneed':                              # only the pixels the capture determines mark blocks (placeneed_alive)
        alive = placeneed_alive(cap)
        for n in ('game_motion_vector_field_x', 'game_motion_vector_field_y'):
            a = rec.get(n); a.reshape(alive.shape + (-1,))[~alive] = 0; rec._set(n, a)
    t = time.time()
    fichain.Chain.dispatch(rec, kernel or e['name'], e['groups'], e['binds'], e['label'], e['src'], e.get('push'))
    if stage == 'pxl':                                    # FSR_PXSPLIT=1: the band rule's pass after the step rule's, as the capture ran it
        for b in [p for p in rec.recorded if p['label'] == 'pxl_band']:
            fichain.Chain.dispatch(rec, b['name'], b['groups'], b['binds'], b['label'], b['src'], b.get('push'))
    out = {n: rec.get(fgcap.ITEMS[n][0]) for n in d['outputs']}
    out = {n: v.reshape(cap.items[n].a.shape) if isinstance(rec.res[fgcap.ITEMS[n][0]], ref.Buf) else v for n, v in out.items()}
    return out, time.time() - t


def judge(rec, cap, stage, counters, log):
    """Runs a stage and compares. Returns 'ok', 'FAIL' or 'inconclusive'."""
    d = fgcap.STAGE[stage]
    needs_fill = any(not cap.items[n].known.all() for n in d['inputs'])
    # FSR_PLACEGATE=1: the stage place runs the console's gated apply (without the HUD layer) on the captured bitmap, so the
    # blocks it leaves alone are left alone here too; whether the bitmap holds what the apply reads is the stage placeneed's
    # The stage placeneed runs pxl_place_need_strict, the need pass with the apply's own tests as the apply runs them: its
    # bitmap lies inside the console's loosened one by their margins, whatever lavapipe and the console round
    kern = 'pxl_place_gate' if stage == 'place' and getattr(rec, 'placegate', False) else 'pxl_place_need_strict' if stage == 'placeneed' else None
    runs = [run_stage(rec, stage, cap, counters, f, kern) for f in (range(FILLS) if needs_fill else [0])]
    r0 = runs[0][0]
    log('%s (%s): ran in %.1f s%s' % (stage, d['label'], sum(r[1] for r in runs),
                                       ', %d times (unknown inputs 0, noise, the nearest known texel)' % FILLS if needs_fill else ''))
    verdict, notes, masks = 'ok', [], {}
    for n in d['outputs']:
        rule = 'gate' if stage in ('lightz', 'straddle') else RULES[n]   # FSR_LIGHTZ's and FSR_STRADDLE's bits: in the light buffer, judged as FSR_HOLD's
        if n.startswith('pyramid_'):
            cl, kl = cap.levels(n)
            con, pc, per = [], [], []
            RW, RH = cap.M['render']
            for l, (c, k, p) in enumerate(zip(cl, kl, r0[n])):
                m = k.copy()
                if n == 'pyramid_game':                    # its readers address RenderSize() >> (level + 1) (LoadInpaintedGameFieldMv);
                    m[RH >> (l + 1):] = False; m[:, RW >> (l + 1):] = False    # the rest of the shared atlas is the colour pyramid
                for r, _ in runs[1:]: m &= (p.view(np.uint16) == r[n][l].view(np.uint16)).all(-1)
                con.append(c[m]); pc.append(p[m]); per.append('%d:%d/%d' % (l, m.sum(), k.sum()))
            con, pc = np.concatenate(con), np.concatenate(pc)
            extra = ' per level (compared/captured) ' + ' '.join(per)
            if n == 'pyramid_game': extra += ' (captured: the whole part; compared: what its readers address)'
            moving = int((con[:, 2] > 0).sum()) if n == 'pyramid_game' else len(con)
        else:
            it = cap.items[n]
            flat = lambda x: x.reshape(x.shape[:2] + (-1,))
            p = flat(r0[n])
            same = np.ones(p.shape[:2], bool)
            for r, _ in runs[1:]: same &= (p.view(np.uint8) == flat(r[n]).view(np.uint8)).all(-1)
            m = it.known & ~grow(~same, MARGIN) if len(runs) > 1 else it.known.copy()
            if rule == 'gate' and len(runs) > 1: m = it.known & same   # words of 8 x 4 texels, not a picture: no margin
            if n == 'light' and 'lightz' in fgcap.STAGE:   # FSR_LIGHTZ=1: light.comp's rows, then the gate's
                lr = fgcap.cd(cap.M['height'], 16)
                if stage == 'lightz':
                    m[:lr] = False
                    if 'straddle' in fgcap.STAGE:          # FSR_STRADDLE=1: the item holds hud_coarse's words and the plane too
                        m[fgcap.light_grid(cap.M['width'], cap.M['height'], cap.M['render'])[0][1]:] = False
                elif stage == 'straddle':                  # FSR_STRADDLE=1: the plane's words that the capture determines
                    det = straddle_determined(cap).reshape(m.shape)
                    log('   %-40s %d of the plane\'s %d words determined: the field entry and dilated depth at each texel of the word '
                        'and the segment its test reads are in the capture' % ('', det.sum(), straddle_words_total(cap)))
                    m &= det
                else: m[lr:] = False
            if rule == 'shadow':                           # only blocks whose every vector tap the capture has (see shadow_determined)
                det = shadow_determined(cap)
                m &= det
                log('   %-40s %d blocks determined: every dilated vector they and their 3 x 3 neighbours read is in the capture' % ('', det.sum()))
            if n in ('place4', 'place16'):                 # only blocks whose every pixel the capture has (see placemean_determined)
                det = placemean_determined(cap)[n]
                m &= det
                log('   %-40s %d blocks determined: every pixel of the block and its dilated vector are in the capture' % ('', det.sum()))
                if 'placeneed' in cap.items:               # FSR_PLACEGATE=1: the gated pass writes only the blocks the bitmap marks
                    mk = placeneed_marked(cap)[n]
                    m &= mk
                    log('   %-40s %d of them marked in the captured bitmap (the others hold whatever lies in that memory: with place4 and '
                        'place16 in pxl_mean\'s, this list\'s pxl_mean texels)' % ('', (det & mk).sum()))
            if n == 'placeout':                            # only pixels whose every read the capture has (see place_determined)
                det = place_determined(cap)
                m &= det
                log('   %-40s %d pixels determined: the field, mask and depth at the pixel, the dilated vectors and depths its walk '
                    'along the half vector reads, and the block light around it are in the capture' % ('', det.sum()))
            con, pc = it.a[m], p[m]
            if rule == 'needbits':                         # the bitmap's words as blocks, the whole grid: the PC's bits come only
                W_, H_ = cap.M['width'], cap.M['height']   # from the pixels the capture determines (placeneed_alive)
                con = fichain.place_need_blocks(it.a.reshape(-1), W_, H_).reshape(-1)
                pc = fichain.place_need_blocks(p.reshape(-1), W_, H_).reshape(-1)
                if any(r[n].tobytes() != r0[n].tobytes() for r, _ in runs[1:]):
                    notes.append('%s: the PC\'s bitmap differs between the fills (placeneed_alive let an undetermined pixel through)' % n)
            masks[n] = m
            extra = ''
            moving = len(con)
            if rule == 'field': moving = int((con != 0).sum())
            if rule == 'shadow': moving = len(con)               # G and B are exercised in every block; R is counted below
            if rule == 'gate': moving = len(con)                 # every word is written; how many bits are set is printed below
            if n == 'disocclusion_mask' and len(con):
                vals, cnt = np.unique(con.reshape(len(con), -1), axis=0, return_counts=True); moving = len(con) - int(cnt.max())
            if n == 'output' and 'inpainting_mask' in cap.items:
                mk = cap.items['inpainting_mask']; moving = int((m & mk.known & (mk.a[..., 0] > 0)).sum())
        s = compare(rule, con, pc) if len(con) else {}
        ok = bool(s) and holds(rule, s, n)
        log('   %-40s %-5s compared %8d texels (%5.1f%% of the captured)  %s%s' % (
            n, rule, len(con), 100.0 * len(con) / max(1, len(con) if rule == 'needbits' else sum(k.sum() for k in (cap.levels(n)[1] if n.startswith('pyramid_') else [cap.items[n].known]))),
            '  '.join('%s %s' % (k, ('%.4f%%' % (100 * v)) if isinstance(v, float) else v) for k, v in s.items()), extra))
        if rule == 'shadow':
            if len(con) < LIMITS['shadow_min']: notes.append('%s: %d blocks compared' % (n, len(con)))
            elif s: log('   %-40s the rule fired in %d of the compared blocks (the console), %d (the PC)%s' % (
                '', s['fired'], int(((pc.reshape(-1) & 255) > 0).sum()), '' if s['fired'] else ': no still shadow under moving vectors here'))
        elif rule == 'gate':
            if len(con) < LIMITS['gate_min']: notes.append('%s: %d words compared' % (n, len(con)))
            elif s: log('   %-40s %d gate bits set (the console), %d (the PC)%s' % (
                '', s['set'], int(np.unpackbits(pc.reshape(-1).astype('<u4').view(np.uint8)).sum()),
                '' if s['set'] else ': no near surface under moving vectors here'))
        elif rule == 'light':
            if len(con) < LIMITS['light_min']: notes.append('%s: %d words compared' % (n, len(con)))
        elif rule == 'needbits':
            if s: log('   %-40s %d blocks marked by the PC from the pixels the capture determines, %d on the console (%.1f%% of the '
                      'grid), %d of the PC\'s not on the console' % ('', s['pc'], s['console'], 100.0 * s['console'] / max(1, len(con)), s['missing']))
            if s and not s['pc']: notes.append('%s: no pixel the capture determines passes the apply\'s tests (on foot the rule never acts); '
                                               'nothing compared' % n)
        elif rule == 'block':
            if len(con) < LIMITS['block_min']: notes.append('%s: %d blocks compared' % (n, len(con)))
            elif s: log('   %-40s %d of the compared blocks valid (w = 0: some pixel of the block counts) on the console, %d on the PC'
                        % ('', s['valid'], int(((pc.view(np.uint16).reshape(len(pc), -1)[:, 3] & 0x7fff) == 0).sum())))
        elif len(con) < LIMITS['min_texels']: notes.append('%s: %d texels compared' % (n, len(con)))
        elif moving < LIMITS['min_moving']: notes.append('%s: only %d texels where the stage does something' % (n, moving))
        if n == 'placeout' and len(con):               # whether the rule fired: pixels pxl_place changed against its input
            pin = rgb(cap.items['placein'].a[m])[0]
            ch_con, ch_pc = int((rgb(con)[0] != pin).any(-1).sum()), int((rgb(pc)[0] != pin).any(-1).sum())
            log('   %-40s the rule changed %d of the compared pixels (the console), %d (the PC)%s' % (
                '', ch_con, ch_pc, '' if ch_con or ch_pc else ': it acts below a followed vehicle; here only its early returns are compared'))
        if s and not ok: verdict = 'FAIL'
    if stage == 'dilate':
        mv = cap.items['game_vectors'].a
        if (np.abs(mv.astype(np.float32)) > 0.25).any(-1).mean() < 0.01: notes.append('the game\'s vectors are below a quarter pixel nearly everywhere')
    if stage == 'interp':
        p, c = cap.items['previous'], cap.items['current']
        k = p.known & c.known
        (pa, top), ca = rgb(p.a[k]), rgb(c.a[k])[0]
        if (np.abs(pa - ca).max(-1) > 2 * top / 255).mean() < 0.05: notes.append('the two frames are nearly equal')
    if stage == 'shadow':
        verdict = shadow_pairs(cap, log, verdict, notes)
    if stage == 'disocc':
        verdict = mask_variant(rec, cap, counters, masks['disocclusion_mask'], r0['disocclusion_mask'], log, verdict)
    if stage == 'interp' and os.environ.get('FSR_VARIANT_DIR'):
        verdict = interp_variant(rec, cap, counters, masks['interpolated'], r0['interpolated'], log, verdict)
    if stage == 'interp' and [p for p in rec.recorded if p['label'] == d['label']][0]['name'].endswith(('_straddle', '_straddle2')):
        verdict = straddle_variant(rec, cap, counters, masks['interpolated'], r0['interpolated'], log, verdict)
    if stage == 'ofield':                                  # either its rule against lavapipe or check-fi.py's test
        verdict = ofield_bounds(cap, log, verdict, notes)
    if stage == 'gfield':                                  # either its rule against lavapipe or the model with the console's filter
        nx, ny = d['outputs']
        kernel_ok, option = field_variant(rec, cap, counters, masks[nx] & masks[ny], r0, log)
        det = masks[nx] & masks[ny] & (~option if option is not None else True)   # what the option changes is field_variant's
        share, n, empty = gfield_test(cap, det, cap.items[nx].a[..., 0].astype(np.uint32), cap.items[ny].a[..., 0].astype(np.uint32))
        log('   gfield_model (%s filter): %d cells the inputs determine (%d of them without a primary entry), %.4f%% agree (limit %.0f%%)%s'
            % (FILTER, n, empty, 100 * share, 100 * LIMITS['field'],
               '; the %d cells where the recorded kernel\'s option changes the field left out' % option.sum() if option is not None else ''))
        if n < LIMITS['min_texels']: notes.append('gfield_model: %d cells compared' % n)
        elif share >= LIMITS['field']:
            if HDR and verdict != 'ok':
                notes.append('the field passes only by gfield_model, whose console filter was fitted to an 8-bit capture: not validated on 10-bit frames')
            verdict = 'ok'
        if kernel_ok is False: verdict = 'FAIL'

    if verdict == 'ok' and notes: verdict = 'inconclusive'
    for t in notes: log('   NOTE  ' + t)
    log('   -> %s' % verdict)
    return verdict


def flow_mode(cap, of, log):
    """FSR_OF: what the capture says about how the flow was made. 'ok', 'FAIL', 'inconclusive', or None (nothing to judge:
    a full build, or no flow image and no flow field in the capture). lite: every component of the captured flow even
    (level 1's scale pass doubles); full: the share of odd ones only printed. off: the flow field 0 wherever captured."""
    if of == 'off':
        names = [n for n in ('optical_flow_motion_vector_field_x', 'optical_flow_motion_vector_field_y') if n in cap.items]
        if not names: return None
        bad = sum(int((cap.items[n].a[cap.items[n].known] != 0).sum()) for n in names)
        n = sum(int(cap.items[n].known.sum()) for n in names)
        log('flow (FSR_OF=off): the optical flow\'s vector field is 0 in %d of %d captured cells%s' % (n - bad, n, '' if not bad else '   <-- not the clear\'s'))
        log('   -> %s' % ('ok' if not bad else 'FAIL'))
        return 'ok' if not bad else 'FAIL'
    if 'optical_flow' not in cap.items: return None
    f = cap.items['optical_flow'].a.reshape(-1, 2).astype(np.int32)
    moving = (f != 0).any(-1); odd = (f % 2 != 0).any(-1)
    log('flow: %d of %d blocks move, %d of them with an odd component%s' % (moving.sum(), len(f), odd.sum(),
                                                                           ' (FSR_OF=lite: must be 0)' if of == 'lite' else ''))
    if of != 'lite': return None
    v = 'FAIL' if odd.any() else 'ok' if moving.sum() >= LIMITS['min_moving'] else 'inconclusive'
    log('   -> %s%s' % (v, '' if v != 'inconclusive' else ' (too few moving blocks to tell a lite flow from a full one)'))
    return v


def straddle_words_total(cap):
    RW, RH = cap.M['render']
    return fgcap.cd(RW, 8) * fgcap.cd(RH, 8)


def straddle_determined(cap):
    """FSR_STRADDLE=1: the light item's words (as a flat bool array of its rows) that are words of the plane whose every bit
    the capture determines. A cell's bit is set from the field entry at its two texels (FSR_LIGHTZ's bit and the entry's
    vector h, in render texels) and from the dilated depth at t and on the segment from t - h to t + h (rounded, its end
    points on screen): determined where the entry is known and either holds no entry (both words 0: no bit) or the box of
    that segment, a texel wider, lies inside the captured rectangle of the field and the dilated depth. The fills of the
    unknown texels may agree on a bit by chance (a constant depth is a plane), so their agreement alone proves nothing."""
    W, H = cap.M['width'], cap.M['height']
    RW, RH = cap.M['render']
    fx, fy, dd = (cap.items[n] for n in ('game_motion_vector_field_x', 'game_motion_vector_field_y', 'dilated_depth'))
    known = fx.known & fy.known & dd.known
    out = np.zeros(cap.items['light'].known.size, bool)
    if not known.any(): return out
    ys, xs = np.nonzero(known)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    rect = np.zeros_like(known); rect[y0:y1 + 1, x0:x1 + 1] = True
    if (rect != known).any(): return out                 # not one rectangle: nothing claimed
    x, y = fx.a[..., 0].astype(np.uint32), fy.a[..., 0].astype(np.uint32)
    hx = np.abs((x & 0xffff).astype(np.uint16).view(np.float16).astype(np.float64)) * RW
    hy = np.abs((y & 0xffff).astype(np.uint16).view(np.float16).astype(np.float64)) * RH
    qy, qx = np.mgrid[0:RH, 0:RW]
    with np.errstate(invalid='ignore'):
        inside = (qx - hx - 1 >= x0) & (qx + hx + 1 <= x1) & (qy - hy - 1 >= y0) & (qy + hy + 1 <= y1)   # NaN: not inside
    det = known & (((x == 0) & (y == 0)) | inside)
    gw, gh = fgcap.cd(RW, 8), fgcap.cd(RH, 8)
    pad = np.zeros((gh * 8, gw * 8), bool); pad[:RH, :RW] = det
    words = pad.reshape(gh, 8, gw, 8).all((1, 3)).reshape(-1)
    b0 = fichain.straddle_base(W, H, RW, RH)
    out[b0:b0 + gw * gh] = words
    return out


def shadow_determined(cap):
    """FSR_SHADOW=1: the decision's blocks (rows of the item; the grid's width, the padding columns left out) that the
    capture determines. shadow_decide reads the dilated vectors at five taps of every block (its centre and +-7.2 display
    pixels diagonally, each the render texel under it) and votes over the 3 x 3 neighbours (clamped to the grid): a block
    is determined only if all 45 taps lie in the captured part of the dilated vectors. The pass on the PC fills the rest
    three ways, and three fills that agree on a weight of 0 prove nothing (run 65: every disagreement outside the window's
    block rows was one-sided, the console fired and the PC did not)."""
    W, H = cap.M['width'], cap.M['height']
    RW, RH = cap.M['render']
    gw, gh = -(-W // 16), -(-H // 16)
    dk = cap.items['dilated_motion_vectors'].known
    f = np.float32
    by, bx = np.mgrid[0:gh, 0:gw]
    qx, qy = (bx * 16 + 8).astype(f), (by * 16 + 8).astype(f)
    tap = np.ones((gh, gw), bool)
    for k in range(5):
        ox = 0 if k == 4 else (7.2 if k & 1 else -7.2); oy = 0 if k == 4 else (7.2 if k & 2 else -7.2)
        tx = np.clip(((qx + f(ox)) * f(RW) / f(W)).astype(np.int64), 0, RW - 1)       # ivec2(x * vec2(rw, rh) / vec2(dw, dh))
        ty = np.clip(((qy + f(oy)) * f(RH) / f(H)).astype(np.int64), 0, RH - 1)
        tap &= dk[ty, tx]
    tp = np.pad(tap, 1, mode='edge')
    det = np.all([tp[1 + dy:1 + dy + gh, 1 + dx:1 + dx + gw] for dy in (-1, 0, 1) for dx in (-1, 0, 1)], 0)
    it = cap.items['still_shadow']
    out = np.zeros(it.known.shape, bool)
    out[:gh, :gw] = det
    return out


def placemean_determined(cap):
    """FSR_PLACE=1: the texels of pxl_place_mean's images that the capture determines, by item name. A texel of place4 is
    the light of a 4 x 4 display block (its pixels' previous, current and input picture, each counted by its own dilated
    vector against the largest of the 4 x 4), a texel of place16 that of a 16 x 16 block: determined only if every pixel of
    the block (clamped to the display, as the kernel clamps) and the render texel of its dilated vector are in the capture."""
    W, H = cap.M['width'], cap.M['height']
    RW, RH = cap.M['render']
    f = np.float32
    ok = cap.items['previous'].known & cap.items['current'].known & cap.items['placein'].known
    dk = cap.items['dilated_motion_vectors'].known
    for ax, n, r in ((1, W, RW), (0, H, RH)):              # t = floor((p + 0.5) * r / n): both neighbours where it sits on a cut
        p = (np.arange(n) + f(0.5)) * f(r) / f(n)
        lo, hi = np.clip(np.floor(p - f(0.01)).astype(np.int64), 0, r - 1), np.clip(np.floor(p + f(0.01)).astype(np.int64), 0, r - 1)
        dk = (np.take(dk, lo, ax) & np.take(dk, hi, ax))
    ok &= dk
    out = {}
    for n, b in (('place4', 4), ('place16', 16)):
        gw, gh = -(-W // b), -(-H // b)
        a = np.pad(ok, ((0, gh * b - H), (0, gw * b - W)), mode='edge')     # min(p, dims - 1)
        det = a.reshape(gh, b, gw, b).all((1, 3))
        it = cap.items[n]
        o = np.zeros(it.known.shape, bool)
        o[:gh, :gw] = det[:it.known.shape[0], :it.known.shape[1]]
        out[n] = o
    return out


def place_determined(cap):
    """FSR_PLACE=1: the pixels of pxl_place's picture that the capture determines. At a pixel x pxl_place reads the game
    vector field at its render texel t (no entry: it returns), then walks x + k f (f the half vector, k = 1..4, while on
    screen) reading the dilated vector there until FSR_STILL's test holds (the zone); only then the mask and the dilated
    depth at t, the dilated depth at the walk's last texel, place16 bilinearly at x, x +- f and x +- 2 f and place4 at x. A
    pixel is determined only if all of these lie in the captured parts: t, every texel the walk reaches (a step whose test
    holds only by a hair, or whose position sits on a texel's edge or the screen's, counts as read on both sides), and
    place4's and place16's 2 x 2 texels at the five points. The fills of run_stage cannot stand in for this: three fills
    that agree on an early return prove nothing (shadow_determined says why)."""
    W, H = cap.M['width'], cap.M['height']
    RW, RH = cap.M['render']
    f32 = np.float32
    names = ('game_motion_vector_field_x', 'game_motion_vector_field_y', 'disocclusion_mask', 'dilated_motion_vectors', 'dilated_depth')
    kr = np.logical_and.reduce([cap.items[n].known for n in names])
    out = cap.items['placeout'].known & cap.items['placein'].known
    ys, xs = np.nonzero(out)
    x, y = xs.astype(f32) + f32(0.5), ys.astype(f32) + f32(0.5)
    rsx, rsy = f32(RW) / f32(W), f32(RH) / f32(H)
    tx, ty = np.clip(np.floor(x * rsx).astype(np.int64), 0, RW - 1), np.clip(np.floor(y * rsy).astype(np.int64), 0, RH - 1)
    det = kr[ty, tx]
    fx = cap.items['game_motion_vector_field_x'].a[..., 0].astype(np.uint32)[ty, tx]
    fy = cap.items['game_motion_vector_field_y'].a[..., 0].astype(np.uint32)[ty, tx]
    half = lambda w: (w & 0xffff).astype(np.uint16).view(np.float16).astype(f32)
    hx, hy = half(fx) * f32(W), half(fy) * f32(H)           # the half vector, display px
    vx, vy = f32(2) * hx, f32(2) * hy
    lv = np.sqrt(vx * vx + vy * vy)
    dmv = cap.items['dilated_motion_vectors'].a.astype(f32)
    going = det & (((fx >> 21) & 1023) != 0)
    for k in range(1, 5):
        qx, qy = x + f32(k) * hx, y + f32(k) * hy
        going &= ~((qx < -1) | (qy < -1) | (qx > W + 1) | (qy > H + 1))    # surely off screen: the walk stops before reading
        need = np.ones(len(x), bool)
        for ex in (-0.01, 0.01):
            for ey in (-0.01, 0.01):
                sx = np.clip(np.floor(qx * rsx + f32(ex)).astype(np.int64), 0, RW - 1)
                sy = np.clip(np.floor(qy * rsy + f32(ey)).astype(np.int64), 0, RH - 1)
                need &= kr[sy, sx]
        det &= ~(going & ~need)
        going &= need
        sx, sy = np.clip(np.floor(qx * rsx).astype(np.int64), 0, RW - 1), np.clip(np.floor(qy * rsy).astype(np.int64), 0, RH - 1)
        dqx, dqy = dmv[sy, sx, 0] * f32(W), dmv[sy, sx, 1] * f32(H)
        ld = np.sqrt(dqx * dqx + dqy * dqy)
        ap = np.sqrt(((vx - dqx) * rsx) ** 2 + ((vy - dqy) * rsy) ** 2)
        going &= ~((ld < f32(0.15) * lv * f32(0.999)) & (ap > f32(8.0 * 1.001)))   # the zone surely found: no further step
    for nm, b in (('place4', 4), ('place16', 16)):         # the block light the pixel reads (the zone's pixels; all, to be safe)
        k_ = cap.items[nm].known
        gh, gw = k_.shape
        pts = [(x, y)] if nm == 'place4' else [(x, y), (x + hx, y + hy), (x - hx, y - hy), (x + vx, y + vy), (x - vx, y - vy)]
        for px, py in pts:
            zx = np.clip(px / f32(b) - f32(0.5), 0, gw - 1 - 0.001).astype(f32)
            zy = np.clip(py / f32(b) - f32(0.5), 0, gh - 1 - 0.001).astype(f32)
            ix, iy = np.floor(zx).astype(np.int64), np.floor(zy).astype(np.int64)
            det &= k_[iy, ix] & k_[iy, np.minimum(ix + 1, gw - 1)] & k_[np.minimum(iy + 1, gh - 1), ix] & k_[np.minimum(iy + 1, gh - 1), np.minimum(ix + 1, gw - 1)]
    o = np.zeros(out.shape, bool)
    o[ys, xs] = det
    return o


def placeneed_alive(cap):
    """FSR_PLACEGATE=1: the render texels whose field entry the stage placeneed keeps (the others are set to no entry, so
    their pixels mark nothing): those whose every display pixel the capture determines for pxl_place_need_strict. At a
    pixel x that kernel reads the game vector field at its render texel t, then walks x + k f (k = 1..4, f the half vector)
    as the apply does: the dilated vector at each place until (1) holds (the zone) or a place lies off screen, then the
    dilated depth at t and at the zone's texel. A pixel is determined when all of these are in the capture; a place within
    0.01 px of a texel's edge counts as read on both sides, the walk stops only a pixel beyond the screen's edge, and it
    ends at a place only where (1) holds there by a margin at every texel the place can read. (The kernel fetches the later
    places too; their values do not enter its result.) So the PC's bitmap comes from determined pixels alone, and every
    block it marks must be marked on the console (the console marks more: pixels outside the window)."""
    W, H = cap.M['width'], cap.M['height']
    RW, RH = cap.M['render']
    f32 = np.float32
    names = ('game_motion_vector_field_x', 'game_motion_vector_field_y', 'dilated_motion_vectors', 'dilated_depth')
    kr = np.logical_and.reduce([cap.items[n].known for n in names])
    rsx, rsy = f32(RW) / f32(W), f32(RH) / f32(H)
    tx_ = np.clip(np.floor((np.arange(W, dtype=f32) + f32(0.5)) * rsx).astype(np.int64), 0, RW - 1)
    ty_ = np.clip(np.floor((np.arange(H, dtype=f32) + f32(0.5)) * rsy).astype(np.int64), 0, RH - 1)
    ys, xs = np.nonzero(kr[ty_][:, tx_])
    x, y = xs.astype(f32) + f32(0.5), ys.astype(f32) + f32(0.5)
    tx, ty = tx_[xs], ty_[ys]
    fx = cap.items['game_motion_vector_field_x'].a[..., 0].astype(np.uint32)[ty, tx]
    fy = cap.items['game_motion_vector_field_y'].a[..., 0].astype(np.uint32)[ty, tx]
    half = lambda w: (w & 0xffff).astype(np.uint16).view(np.float16).astype(f32)
    hx, hy = half(fx) * f32(W), half(fy) * f32(H)
    vx, vy = f32(2) * hx, f32(2) * hy
    lv = np.sqrt(vx * vx + vy * vy)
    dmv = cap.items['dilated_motion_vectors'].a.astype(f32)
    det = np.ones(len(xs), bool)
    going = ((fx >> 21) & 1023) != 0                       # no entry: the pixel reads nothing more
    for k in range(1, 5):
        qx, qy = x + f32(k) * hx, y + f32(k) * hy
        going &= ~((qx < -1) | (qy < -1) | (qx > W + 1) | (qy > H + 1))    # surely off screen: the walk ends before reading
        found = going.copy()
        for ex in (-0.01, 0.01):
            for ey in (-0.01, 0.01):
                sx = np.clip(np.floor(qx * rsx + f32(ex)).astype(np.int64), 0, RW - 1)
                sy = np.clip(np.floor(qy * rsy + f32(ey)).astype(np.int64), 0, RH - 1)
                det &= ~going | kr[sy, sx]
                dqx, dqy = dmv[sy, sx, 0] * f32(W), dmv[sy, sx, 1] * f32(H)
                ld = np.sqrt(dqx * dqx + dqy * dqy)
                ap = np.sqrt(((vx - dqx) * rsx) ** 2 + ((vy - dqy) * rsy) ** 2)
                found &= (ld < f32(0.15) * lv * f32(0.999)) & (ap > f32(8.0 * 1.001))
        going &= det & ~found                              # the zone surely found here: no further place enters the result
    dead = np.zeros((RH, RW), bool)
    dead[ty[~det], tx[~det]] = True
    return kr & ~dead


def placeneed_marked(cap):
    """FSR_PLACEGATE=1: the texels of place4 and place16 whose 16 x 16 block the captured bitmap marks, by item name"""
    W, H = cap.M['width'], cap.M['height']
    b = fichain.place_need_blocks(cap.items['placeneed'].a.reshape(-1), W, H)
    out = {}
    for n, s in (('place4', 4), ('place16', 1)):
        k = cap.items[n].known
        g = np.repeat(np.repeat(b, s, 0), s, 1) if s > 1 else b
        o = np.zeros(k.shape, bool)
        o[:min(k.shape[0], g.shape[0]), :min(k.shape[1], g.shape[1])] = g[:k.shape[0], :k.shape[1]]
        out[n] = o
    return out


def frame_luma_levels(a, known):
    """Levels 3 and 4 of a captured frame's luma as FSR's optical flow makes them (of_prepare_luma with transfer function 0:
    floor(255 (0.2126 r + 0.7152 g + 0.0722 b)) a pixel, float32 in that order; level l the floor of the mean over 2^l x
    2^l pixels), and which texels the capture has whole."""
    c, top = rgb(a)
    f = np.float32
    c = c.astype(f) / f(top)
    l0 = np.floor((f(0.2126) * c[..., 0] + f(0.7152) * c[..., 1] + f(0.0722) * c[..., 2]) * f(255)).astype(np.int64)
    out = {}
    for l in (3, 4):
        b = 1 << l
        h, w = l0.shape[0] >> l, l0.shape[1] >> l
        s = l0[:h * b, :w * b].reshape(h, b, w, b)
        out[l] = ((s.sum(axis=(1, 3)) >> (2 * l)), known[:h * b, :w * b].reshape(h, b, w, b).all(axis=(1, 3)))
    return out


def shadow_pairs(cap, log, verdict, notes):
    """FSR_SHADOW=1: are the luma levels shadow_decide read those of the frames fi_interpolate blends? The decision's
    rule above compares the console with the PC on the same inputs and cannot tell; on the console (run 65) the "previous"
    levels, the optical flow's pyramid of the history variant before, were a frame or more older than the previous frame
    in 8 of 11 captures. Where a capture has the frames ('previous' and 'current', the interp stage's), their levels 3 and
    4 are made here from them and compared with the captured luma_prev_* and luma_cur_*: equal, or within 1 where the
    previous frame was captured 8-bit in HDR (builds before the fix of sequence.py's capture image)."""
    if not all(n in cap.items for n in ('previous', 'current')):
        log('   luma pairs: the capture has no frames (the interp stage\'s): not checked'); return verdict
    for which, frame in (('prev', 'previous'), ('cur', 'current')):
        it = cap.items[frame]
        if not it.known.any(): continue
        c10 = rgb(it.a[it.known])[0] if HDR and it.a.dtype == np.uint32 else None
        # an 8-bit capture of a 10-bit frame, read as such or widened again (every code rint(v 1023 / 255) of an 8-bit v)
        rough = HDR and (c10 is None or bool((np.rint(np.rint(c10 * 255.0 / 1023) * 1023 / 255) == c10).all()))
        lv = frame_luma_levels(it.a, it.known)
        for l in (3, 4):
            want, k = lv[l]
            got = cap.items['luma_%s_%d' % (which, l)]
            g = got.a.reshape(got.a.shape[:2]).astype(np.int64)[:want.shape[0], :want.shape[1]]
            k = k & got.known[:want.shape[0], :want.shape[1]]
            if k.sum() < 100: notes.append('luma pairs: %s level %d: %d texels' % (which, l, k.sum())); continue
            d = np.abs(g[k] - want[k])
            share = (d <= (1 if rough else 0)).mean()
            ok = share >= 0.999
            log('   luma pairs: luma_%s_%d against the captured %s frame: %d texels, equal %.4f%%, within 1 %.4f%%, mean |d| %.2f%s  %s' % (
                which, l, frame, k.sum(), 100 * (d == 0).mean(), 100 * (d <= 1).mean(), d.mean(),
                ' (8-bit capture of a 10-bit frame: within 1 is the rule)' if rough else '', 'ok' if ok else 'FAIL: shadow_decide read another frame'))
            if not ok: verdict = 'FAIL'
    return verdict


def mask_variant(rec, cap, counters, m, mine, log, verdict):
    """Which of the mask's two kernels the console ran. Stock fi_disocclusion_mask and its half-vector variant
    (ffx-dm.patch, FSR_DM=1) differ only in a strip near the edges at fast motion, a share too small for the unorm rule
    to notice. So the other variant runs too, on the same inputs, and where the two differ (determined texels) the
    console must equal the manifest's kernel in dm_kernel of them. Fewer than dm_min such texels: not told apart
    (said, not a failure: a capture without fast motion cannot tell). Without the other kernel in the build: skipped."""
    e = [p for p in rec.recorded if p['label'] == fgcap.STAGE['disocc']['label']][0]
    name = e['name'][:-len('_hold')] if e['name'].endswith('_hold') else e['name']   # FSR_HOLD=1: its mask is the kernel's without it
    if name.endswith('_straddle'): name = name[:-len('_straddle')]       # FSR_STRADDLE=1: its mask is the kernel's without it (only the plane differs)
    prevz = re.search(r'_prevz[abhvjk]$', name)
    if prevz:                                                               # FSR_PREVZ: against the kernel without the velocity test
        other = name[:prevz.start()]
    else:
        if name.endswith('_lightz'): name = name[:-len('_lightz')]          # FSR_LIGHTZ=1: likewise
        other = name[:-len('_dm')] if name.endswith('_dm') else name + '_dm'
        if name.endswith('_dm_sil'): other = name[:-len('_sil')]            # FSR_SIL=1: against the plain half-vector kernel
        if name.endswith('_still'): other = name[:-len('_still')]           # FSR_STILL=1: against the kernel without it
        if name.endswith('_still2'): other = name[:-1]                      # FSR_STILL=2: against FSR_STILL=1's kernel
    if not os.path.exists(os.path.join(ref.FSR_DIR, other + '.json')):
        log('   kernel variant: %s is not in %s, not compared' % (other, ref.FSR_DIR)); return verdict
    theirs = run_stage(rec, 'disocc', cap, counters, 0, other)[0]['disocclusion_mask']
    flat = lambda x: x.reshape(x.shape[:2] + (-1,))
    con, a, b = flat(cap.items['disocclusion_mask'].a), flat(mine), flat(theirs)
    diff = m & (a != b).any(-1)
    n = int(diff.sum())
    if prevz:                                                               # what the velocity test adds: the previous frame rejected
        add = m & (con[..., 0] == 0) & (b[..., 0] > 0)
        log('   %s: the console rejects the previous frame in %d of %d determined texels (%.2f%%) that %s keeps'
            % (prevz.group(0)[1:], int(add.sum()), int(m.sum()), 100 * add.sum() / max(int(m.sum()), 1), other))
        if os.environ.get('FSR_MASK_EXTRA'):                                # another velocity-test kernel on the same inputs
            ex = run_stage(rec, 'disocc', cap, counters, 0, os.environ['FSR_MASK_EXTRA'])[0]['disocclusion_mask']
            ex = flat(np.asarray(ex).reshape(cap.items['disocclusion_mask'].a.shape))
            addx = m & (ex[..., 0] == 0) & (b[..., 0] > 0)
            log('   %s: rejects the previous frame in %d of %d determined texels (%.2f%%) that %s keeps'
                % (os.environ['FSR_MASK_EXTRA'], int(addx.sum()), int(m.sum()), 100 * addx.sum() / max(int(m.sum()), 1), other))
        if os.environ.get('FSR_VARIANT_DUMP'):                              # the three masks and the inputs' names, for a look
            os.makedirs(os.environ['FSR_VARIANT_DUMP'], exist_ok=True)
            np.savez(os.path.join(os.environ['FSR_VARIANT_DUMP'], 'mask_variant.npz'), console=con, mine=a, theirs=b, determined=m,
                     **{k: np.asarray(v.a) for k, v in cap.items.items() if hasattr(v, 'a') and np.asarray(v.a).ndim >= 2})
    if n < LIMITS['dm_min']:
        log('   kernel variant: %s and %s differ in %d determined texels: not told apart by this capture' % (e['name'], other, n))
        return verdict
    sa, sb = (con[diff] == a[diff]).all(-1).mean(), (con[diff] == b[diff]).all(-1).mean()
    ok = sa >= LIMITS['dm_kernel']
    log('   kernel variant: where %s and %s differ (%d determined texels) the console equals %s in %.2f%%, %s in %.2f%% (limit %.0f%%)%s'
        % (e['name'], other, n, e['name'], 100 * sa, other, 100 * sb, 100 * LIMITS['dm_kernel'], '' if ok else ': the console ran the other one'))
    return verdict if ok else 'FAIL'


def straddle_variant(rec, cap, counters, m, mine, log, verdict):
    """FSR_STRADDLE=1: which fi_interpolate the console ran, the recorded *_straddle one or the kernel without it (int24's,
    in the same folder), on the same inputs. Where the two pictures differ by more than one code (determined pixels) the
    console must be within one code of the recorded kernel in dm_kernel of them. Fewer than dm_min such pixels: not told
    apart (said, not a failure: the term acts only where both samples straddle a still shadow and the plane's bit is set).
    FSR_STRADDLE=2: the recorded *_straddle2 against FSR_STRADDLE=1's *_straddle (they differ only where the term's moved test
    decides: fewer pixels still)."""
    e = [p for p in rec.recorded if p['label'] == fgcap.STAGE['interp']['label']][0]
    other = straddle_other(e['name'])
    if not os.path.exists(os.path.join(ref.FSR_DIR, other + '.json')):
        log('   kernel variant: %s is not in %s, not compared' % (other, ref.FSR_DIR)); return verdict
    theirs = run_stage(rec, 'interp', cap, counters, 0, other)[0]['interpolated']
    flat = lambda x: rgb(x.reshape(x.shape[:2] + (-1,)))[0].astype(np.int64)    # colour codes (8-bit, or 10-bit words)
    con, a, b = flat(cap.items['interpolated'].a), flat(mine), flat(theirs)
    diff = m & (np.abs(a - b) > 1).any(-1)
    n = int(diff.sum())
    if n < LIMITS['dm_min']:
        log('   kernel variant: %s and %s differ by more than one code in %d determined pixels: not told apart by this capture'
            % (e['name'], other, n))
        return verdict
    sa = (np.abs(con[diff] - a[diff]) <= 1).all(-1).mean()
    sb = (np.abs(con[diff] - b[diff]) <= 1).all(-1).mean()
    ok = sa >= LIMITS['dm_kernel']
    log('   kernel variant: where %s and %s differ by more than one code (%d determined pixels) the console is within one code '
        'of the first in %.2f%%, of the second in %.2f%% (limit %.0f%%)%s'
        % (e['name'], other, n, 100 * sa, 100 * sb, 100 * LIMITS['dm_kernel'], '' if ok else ': the console ran the other one'))
    return verdict if ok else 'FAIL'


def straddle_other(name):
    """The fi_interpolate straddle_variant tells the recorded one from: FSR_STRADDLE=2's *_straddle2 from FSR_STRADDLE=1's
    *_straddle, that one from the kernel without the option"""
    return name[:-len('_straddle2')] + '_straddle' if name.endswith('_straddle2') else name[:-len('_straddle')]


def interp_variant(rec, cap, counters, m, mine, log, verdict):
    """FSR_VARIANT_DIR=<another build's kernel folder>: which of two builds' fi_interpolate the console ran, where two
    builds print the same log line and manifest (int6 and int7, 2026-12-03: the same pass list, only FSR_SLIDE's
    thresholds differ). The same kernel name from that folder runs on the same inputs; where the two pictures differ by
    more than one code (determined pixels) the console must be within one code of the recorded kernel in dm_kernel of
    them. Fewer than dm_min such pixels: not told apart (said, not a failure)."""
    e = [p for p in rec.recorded if p['label'] == fgcap.STAGE['interp']['label']][0]
    alt = os.environ['FSR_VARIANT_DIR']
    if not os.path.exists(os.path.join(alt, e['name'] + '.json')):
        log('   kernel variant: %s is not in %s, not compared' % (e['name'], alt)); return verdict
    keep = ref.FSR_DIR
    try:
        ref.FSR_DIR = alt
        theirs = run_stage(rec, 'interp', cap, counters, 0)[0]['interpolated']
    finally:
        ref.FSR_DIR = keep
    flat = lambda x: rgb(x.reshape(x.shape[:2] + (-1,)))[0].astype(np.int64)    # colour codes (8-bit, or 10-bit words)
    con, a, b = flat(cap.items['interpolated'].a), flat(mine), flat(theirs)
    diff = m & (np.abs(a - b) > 1).any(-1)
    n = int(diff.sum())
    if os.environ.get('FSR_VARIANT_DUMP'):                 # the pictures for a look (game frames: under out/ only)
        out = os.environ['FSR_VARIANT_DUMP']; os.makedirs(out, exist_ok=True)
        for k, v in dict(console=con, recorded=a, variant=b, determined=m, previous=flat(cap.items['previous'].a),
                         current=flat(cap.items['current'].a)).items(): np.save(os.path.join(out, k + '.npy'), v)
    if n < LIMITS['dm_min']:
        log('   kernel variant: %s here and in %s differ by more than one code in %d determined pixels: not told apart by this capture'
            % (e['name'], alt, n))
        return verdict
    sa = (np.abs(con[diff] - a[diff]) <= 1).all(-1).mean()
    sb = (np.abs(con[diff] - b[diff]) <= 1).all(-1).mean()
    ok = sa >= LIMITS['dm_kernel']
    log('   kernel variant: where %s of %s and of %s differ by more than one code (%d determined pixels) the console is within '
        'one code of the first in %.2f%%, of the second in %.2f%% (limit %.0f%%)%s'
        % (e['name'], ref.FSR_DIR, alt, n, 100 * sa, 100 * sb, 100 * LIMITS['dm_kernel'], '' if ok else ': the console ran the other one'))
    return verdict if ok else 'FAIL'


def field_variant(rec, cap, counters, m, mine, log):
    """Which of two game vector field kernels the console ran: the recorded one without its last option (FSR_STILLFIELD=1
    against FSR_EDGEFIELD=1's kernel, FSR_EDGEFIELD=1 against stock) or, for stock, the edgefield kernel. Neither rule
    against lavapipe nor gfield_model can tell them apart: they differ in a few hundred cells (a vehicle's rim, the band
    the picture leaves through), and lavapipe's filter already moves 26 to 30% of the low priorities. So the other
    kernel runs on the same inputs, and in the determined cells where the two hold different entries (one a primary
    entry and the other not, or both primary with vectors more than 2 render pixels apart) the console must agree with
    the recorded kernel (the primary bit the same and, for a primary entry, its vector within 1 render pixel) in
    dm_kernel of them. Only the primary bit and the vector are compared: the low priority comes from the filtered frames.
    Fewer than dm_min such cells: not told apart (said, not a failure). Without the other kernel in the build: skipped.
    Returns (True, False or None: told apart and right, wrong, or not told apart; the cells where the two differ when the
    recorded kernel is the one with the option, else None: gfield_model models neither option, so those cells are this
    test's alone)."""
    e = [p for p in rec.recorded if p['label'] == fgcap.STAGE['gfield']['label']][0]
    name = e['name']
    land = re.search(r'_land[123]$', name)                 # FSR_STILLLAND: against FSR_STILLFIELD's kernel
    optioned = bool(land) or name.endswith(('_stillfield', '_edgefield'))
    other = (name[:land.start()] if land else name[:-len('_stillfield')] if name.endswith('_stillfield')
             else name[:-len('_edgefield')] if name.endswith('_edgefield') else name + '_edgefield')
    if not os.path.exists(os.path.join(ref.FSR_DIR, other + '.json')):
        log('   kernel variant: %s is not in %s, not compared' % (other, ref.FSR_DIR)); return None, None
    theirs = run_stage(rec, 'gfield', cap, counters, 0, other)[0]
    nx, ny = fgcap.STAGE['gfield']['outputs']
    RW, RH = cap.M['render']
    flat = lambda x: x.reshape(x.shape[:2] + (-1,))[..., 0].astype(np.uint32)
    def entry(fx, fy):
        prim = fx >= 0x80000000
        v = lambda f, s: (f & 0xffff).astype(np.uint16).view(np.float16).astype(np.float32) * np.float32(s)
        return prim, np.stack([v(fx, RW), v(fy, RH)], -1)
    pc, vc = entry(flat(cap.items[nx].a), flat(cap.items[ny].a))
    pa, va = entry(flat(mine[nx]), flat(mine[ny]))
    pb, vb = entry(flat(theirs[nx]), flat(theirs[ny]))
    far = lambda u, w, t: ~(np.abs(u - w) <= t).all(-1)        # a NaN or an infinity counts as far
    diff = m & ((pa != pb) | (pa & pb & far(va, vb, 2.0)))
    n = int(diff.sum())
    option = diff if optioned else None                     # the cells gfield_model leaves to this test
    base = other[:-len('_stillfield')] if land and other.endswith('_stillfield') else None
    if base and os.path.exists(os.path.join(ref.FSR_DIR, base + '.json')):   # FSR_STILLLAND: and FSR_STILLFIELD's cells
        b2 = run_stage(rec, 'gfield', cap, counters, 0, base)[0]
        p2, v2 = entry(flat(b2[nx]), flat(b2[ny]))
        option = diff | (m & ((pa != p2) | (pa & p2 & far(va, v2, 2.0))))
        log('   kernel variant: %s and %s differ in %d determined cells more (left out of gfield_model too)'
            % (name, base, int((option & ~diff).sum())))
    if os.environ.get('FSR_VARIANT_DUMP'):                 # where the two kernels differ, for a look (under out/ only)
        out = os.environ['FSR_VARIANT_DUMP']; os.makedirs(out, exist_ok=True)
        for k, v in dict(field_differ=diff, field_differ_all=(pa != pb) | (pa & pb & far(va, vb, 2.0)), determined=m,
                         field_console=vc, field_recorded=va, field_variant=vb).items(): np.save(os.path.join(out, k + '.npy'), v)
    if n < LIMITS['dm_min']:
        log('   kernel variant: %s and %s differ in %d determined cells: not told apart by this capture' % (name, other, n))
        return None, option
    agree = lambda pk, vk: (pc == pk) & (~pk | ~far(vc, vk, 1.0))
    sa, sb = agree(pa, va)[diff].mean(), agree(pb, vb)[diff].mean()
    ys = np.nonzero(diff)[0]
    ok = bool(sa >= LIMITS['dm_kernel'])
    log('   kernel variant: where %s and %s differ (%d determined cells, render rows %d to %d) the console agrees with %s in '
        '%.2f%%, %s in %.2f%% (limit %.0f%%)%s' % (name, other, n, ys.min(), ys.max(), name, 100 * sa, other, 100 * sb,
                                                   100 * LIMITS['dm_kernel'], '' if ok else ': the console ran the other one'))
    return ok, option


def ofield_bounds(cap, log, verdict, notes):
    """check-fi.py's test of the optical flow's vector field (its numpy model with both outcomes of every cut)."""
    fi = module('check_fi', 'check-fi.py')
    M, C = cap.M, cap.M['constants']
    W, H = M['width'], M['height']
    flow = cap.items['optical_flow'].a
    cfx, cfy = cap.items['optical_flow_motion_vector_field_x'].a[..., 0], cap.items['optical_flow_motion_vector_field_y'].a[..., 0]
    def win(n):
        it = cap.items[n]
        ys, xs = np.nonzero(it.known)
        y0, x0 = ys.min(), xs.min()
        c, top = rgb(it.a[y0:ys.max() + 1, x0:xs.max() + 1])
        return fi.Window(c.astype(np.float32) / np.float32(top), int(x0), int(y0), W, H)
    prev, cur = win('previous'), win('current')
    mfx, mfy, taint, n = fi.vector_field(flow, prev, cur, C)
    good, cmp_ = fi.field_bounds(flow, prev, cur, C, cfx, cfy)
    cmp_ = cmp_ & ~taint
    have = cmp_ & ((cfx != 0) | (cfy != 0) | (mfx != 0) | (mfy != 0))
    nh = int(have.sum())
    share = (have & good).sum() / max(1, nh)
    log('   check-fi.py field_bounds: %d comparable cells with a vector, %.2f%% hold an entry its model allows (limit %.0f%%)'
        % (nh, 100 * share, 100 * fi.LIMITS['field']))
    if nh < LIMITS['min_moving']: notes.append('field_bounds: %d comparable cells with a vector' % nh); return verdict
    return 'ok' if share >= fi.LIMITS['field'] else verdict


F = np.float32
FILTER = 'console'          # the texture unit gfield_model assumes; the self-test's captures are lavapipe's


def texture_filter(img, known, u, v, how, top=255):
    """SampleLevel(s_LinearClamp, uv) of a UNORM texture (img: its colour channels as integer codes, top the full
    code: 255, or 1023 for the 10-bit display buffers of HDR): the colour (0..1) and whether its four texels are known.
    Both kinds cut the coordinate to 1/256 of a texel (rounded); then
      console   the four weights in float (a 1/256 grid of weights; checked on run27 only, see gfield_model)
      lavapipe  llvmpipe's 8.8 fixed point: a lerp in x, then in y, each rounded to 8 bits (equal to lavapipe's
                fi_game_motion_vector_field on run27 in every determined cell)"""
    H, W = img.shape[:2]
    px = np.rint(u * F(W) * F(256)).astype(np.int64) - 128
    py = np.rint(v * F(H) * F(256)).astype(np.int64) - 128
    bx, by, wx, wy = px >> 8, py >> 8, px & 255, py & 255
    t, kn = {}, True
    for ox, oy in TAPS:
        tx, ty = np.clip(bx + ox, 0, W - 1), np.clip(by + oy, 0, H - 1)
        kn = kn & known[ty, tx]
        t[ox, oy] = img[ty, tx, :3].astype(np.int64)
    if how == 'lavapipe':
        L = lambda a, b, w: a + (((b - a) * w[..., None] + 128) >> 8)
        return (L(L(t[0, 0], t[1, 0], wx), L(t[0, 1], t[1, 1], wx), wy).astype(F) / F(top)), kn
    fx, fy = wx.astype(F) / F(256), wy.astype(F) / F(256)
    w = [(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy]
    return sum((t[o].astype(F) / F(top)) * w[i][..., None] for i, o in enumerate(TAPS)).astype(F), kn


TAPS = ((0, 0), (1, 0), (0, 1), (1, 1))


def gfield_model(cap, how):
    """fi_game_motion_vector_field's primary entries in numpy (ffx_frameinterpolation_game_motion_vector_field.h,
    computeGameFieldMvs; the distortion field is zero): per render texel of the window of the dilated inputs a block
    with its depth's high priority, the luma ratio of the two frames' filtered colours as low priority, and its half
    vector (16-bit float, to the nearest), atomically maxed into the four cells around where it lands.
    Returns the two fields, the cells it cannot know (a block with unknown colours lands there, or a block from outside
    the window could: within the largest half vector of the window, plus 2, of a window edge inside the image)."""
    fi = module('check_fi', 'check-fi.py')
    C = cap.M['constants']
    RW, RH = C['renderSize']; W, H = C['displaySize']
    base, size = np.array(C['colorRectBase'], F) / F([W, H]), np.array(C['colorRectSize'], F) / F([W, H])
    dmv, dd = cap.items['dilated_motion_vectors'], cap.items['dilated_depth']
    ys, xs = np.nonzero(dmv.known)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    gy, gx = np.mgrid[y0:y1, x0:x1]
    u, v = (gx.astype(F) + F(0.5)) / F(RW), (gy.astype(F) + F(0.5)) / F(RH)
    mv = dmv.a[y0:y1, x0:x1].astype(F)
    half = mv * F(0.5)
    f = C['fDeviceToViewDepth']
    view = (F(f[1]) / (dd.a[y0:y1, x0:x1].reshape(y1 - y0, x1 - x0).astype(F) - F(f[0]))).astype(F)
    p = np.power(view, F(0.33)).astype(F)
    high = np.maximum(1, np.floor((F(1) - p * (F(1) / (F(1) + p))) * F(1023))).astype(np.uint32)
    cu, cv = base[0] + u * size[0], base[1] + v * size[1]
    pu, pv = cu + mv[..., 0] * size[0], cv + mv[..., 1] * size[1]
    prev, cur = cap.items['previous'], cap.items['current']
    (pc_, top), cc_ = rgb(prev.a), rgb(cur.a)[0]
    cp, kp = texture_filter(pc_, prev.known, pu, pv, how, top)
    cc, kc = texture_filter(cc_, cur.known, cu, cv, how, top)
    lp, lc = F(0.001) + fi.luma(cp), F(0.001) + fi.luma(cc)
    mx = np.maximum(lp, lc)
    ratio = np.where(mx != 0, np.minimum(lp, lc) / np.where(mx != 0, mx, 1), 0).astype(F)
    low = np.rint(ratio * F(31)).astype(np.uint32) * ((pu > 0) & (pu < 1) & (pv > 0) & (pv < 1))
    prio = np.uint32(0x80000000) | ((high & 1023) << 21) | ((low & 31) << 16)
    ex = prio | half[..., 0].astype(np.float16).view(np.uint16).astype(np.uint32)
    ey = prio | half[..., 1].astype(np.float16).view(np.uint16).astype(np.uint32)
    known = kp & kc
    bx = np.floor((u + half[..., 0]) * F(RW) - F(0.5)).astype(np.int32)
    by = np.floor((v + half[..., 1]) * F(RH) - F(0.5)).astype(np.int32)
    fx, fy, unknown = np.zeros((RH, RW), np.uint32), np.zeros((RH, RW), np.uint32), np.zeros((RH, RW), bool)
    for ox, oy in TAPS:
        tx, ty = bx + ox, by + oy
        on = (tx >= 0) & (tx < RW) & (ty >= 0) & (ty < RH)
        a, b = on & known, on & ~known
        np.maximum.at(fx, (ty[a], tx[a]), ex[a]); np.maximum.at(fy, (ty[a], tx[a]), ey[a])
        unknown[ty[b], tx[b]] = True
    r = int(np.ceil(np.abs(half * F([RW, RH])).max())) + 2
    inner = np.zeros((RH, RW), bool)
    inner[y0 + (r if y0 > 0 else 0):y1 - (r if y1 < RH else 0), x0 + (r if x0 > 0 else 0):x1 - (r if x1 < RW else 0)] = True
    return fx, fy, unknown | ~inner


def gfield_test(cap, determined, cx, cy, how=None):
    """The game vector field against gfield_model: in every cell the inputs determine (determined: the PC's runs with
    every fill agree there; and gfield_model knows every block that may land there), where the model has a primary
    entry the console's x and y entries have its priority bits and, in the low 16 bits, its 16-bit vector or the one
    a step nearer to zero (f16_steps); where it has none, the console holds no primary entry either (the secondary
    entries' walk stops on what the atomics return, so they are not modelled). The mask depends on the inputs alone.
    Returns (share of agreeing cells, cells compared, of those without a primary entry in the model)."""
    mx, my, unknown = gfield_model(cap, how or FILTER)
    k = determined & ~unknown
    prim = mx >= 0x80000000
    def ok(c, m):
        eq, tw, _ = f16_steps((c & 0xffff).astype(np.uint16), (m & 0xffff).astype(np.uint16))
        return np.where(prim, ((c >> 16) == (m >> 16)) & (eq | tw), c < 0x80000000)
    good = ok(cx, mx) & ok(cy, my) & k
    n = int(k.sum())
    return good.sum() / max(1, n), n, int((k & ~prim).sum())


def record_options(M):
    """fgcap.record's keywords for the options a manifest names: what check runs the stages with, and what the self-test's
    capture section runs again."""
    still = M.get('still', 0) or False
    prevzh = M.get('prevzh', 0)
    o = dict(dm=bool(M.get('dm', 0)), of=M.get('of', 'full'), sil=bool(M.get('sil', 0)), still=2 if still == 2 else bool(still),
             shadow=bool(M.get('shadow', 0)), hold=bool(M.get('hold', 0)), shade=bool(M.get('shade', 0)), edgefield=bool(M.get('edgefield', 0)),
             light=bool(M.get('light', 0)), lightz=bool(M.get('lightz', 0)), slide=bool(M.get('slide', 0)), stillfield=bool(M.get('stillfield', 0)),
             pxlight=bool(M.get('pxlight', 0)))
    if prevzh: o['prevzh'] = 'h' if prevzh in (1, True) else prevzh
    for k in ('pxband', 'pxsplit', 'place', 'lightmv', 'placegate'):          # lightmv: FSR_LIGHTMV=1, fi_interpolate*_lightz_slide_mv and pxl_apply*_mv
        if M.get(k, 0): o[k] = True
    if M.get('stillland', 0): o['stillland'] = int(M['stillland'])         # FSR_STILLLAND: the field's *_edgefield_stillfield_land<k>
    if M.get('straddle', 0): o['straddle'] = int(M['straddle'])            # FSR_STRADDLE: the mask's and fi_interpolate's *_straddle (2: *_straddle2)
    return o


def judged_stages(M):
    """The stages check judges on a capture of manifest M: its own, and those whose every item another stage's capture
    holds: lightz (FSR_LIGHTZ=1) and straddle (FSR_STRADDLE=1) with disocc and light, placeneed (FSR_PLACEGATE=1) with place."""
    stages = list(M['stages'])
    if M.get('lightz', 0) and 'lightz' not in stages and 'disocc' in stages and 'light' in stages:
        stages.insert(stages.index('light'), 'lightz')
    if M.get('straddle', 0) and 'straddle' not in stages and 'disocc' in stages and 'light' in stages:
        stages.insert(stages.index('light'), 'straddle')
    if M.get('placegate', 0) and 'placeneed' not in stages and 'place' in stages:
        stages.insert(stages.index('placemean') if 'placemean' in stages else stages.index('place'), 'placeneed')
    return stages


def ui_stage(folder, M, log):
    """FSR_UIMOTION=1's capture (FSR_CAP=ui, tools/fsr/sequence.py): the ui_motion buffer whole, the copy's vectors in a
    render window, the previous, current and generated frame and the HUD layer in the display window over it, and
    hud_previous_pairs. Judged against tools/fsr/uimotion.py, which equals the four kernels bit for bit on lavapipe
    (tools/fsr/check-ui.py): ui_pack's planes against hud_pair's two coverages (whole: B is this frame's coverage, A the kept
    one without ov_mark's marks, ov the tiles with a mark); ui_tiles on the tiles whose vector samples lie in the window; both
    vote rounds, the element's hold and the lists, whole (the hold is a function of round 2's records and round 2 of round
    1's, which the buffer keeps in arrays 2, 0 and 1; round 1 of the records ui_tiles wrote, which round 1 keeps but where
    it voted); the counters against the records; ui_draw on the
    destination pixels of the window whose every candidate source lies in it (each drawn pixel is the current frame's at
    its source, every other one is not drawn); and the old places (the current layer's pixels of a MOVING tile that nothing
    draws over) not left as the current frame where the scene changed. -> 'ok', 'FAIL' or 'inconclusive' (no MOVING tile
    in the window, or a list the gate showed the current frame in)."""
    import uimotion as um
    U, C = M['uimotion'], M['uimotion']['capture']
    W, H = M['width'], M['height']
    RW, RH = M['render']
    E = {e['name']: e for e in M['images']}
    load = lambda n: ref.console(folder, E[n]).levels[0]
    L = um.lay(W, H)
    g = um.unpack(load(C['motion']).reshape(-1)[:U['words']], W, H)
    B, A, ov, rec0, rec1, recf, lists, ctr = g['B'], g['A'], g['ov'], g['rec0'], g['rec1'], g['recf'], g['lists'], g['ctr']
    res = []
    def need(what, good, text=''):
        res.append(good)
        log(('   ok    ' if good else '   FAIL  ') + 'ui: ' + what + (': ' + text if text else ''))
    # ui_pack: hud_pair's bits of the same list (this frame's coverage, the kept one as read: > 1/2)
    now, read = fichain.unpack_hud_pairs(load(C['kept'])[..., 0], W // 2)
    h2 = min(now.shape[0], B.shape[0])
    need('B is hud_pair\'s coverage of this frame', bool((B[:h2] == now[:h2]).all()), '%d of %d texels differ' % (int((B[:h2] != now[:h2]).sum()), B[:h2].size))
    marks = read[:h2] & ~A[:h2]
    need('A lies inside the kept coverage hud_pair read', bool(not (A[:h2] & ~read[:h2]).any()), '%d texels of A outside it' % int((A[:h2] & ~read[:h2]).sum()))
    mp = np.zeros((L['ty'] * 16, L['tx'] * 16), bool); mp[:h2, :marks.shape[1]] = marks
    ovm = mp.reshape(L['ty'], 16, L['tx'], 16).any(axis=(1, 3)).ravel()
    need('ov is the tiles where the kept coverage holds what A has not (ov_mark\'s marks)', bool((ov.astype(bool) == ovm).all()),
         '%d tiles with ov, %d by the marks, %d differ' % (int(ov.astype(bool).sum()), int(ovm.sum()), int((ov.astype(bool) != ovm).sum())))
    P = um.Planes(B, A)
    st0, st1, stf = rec0[:, 2] & 15, rec1[:, 2] & 15, recf[:, 2] & 15
    fl0, fl1, flf = rec0[:, 2] >> 4 & um.FLAGS, rec1[:, 2] >> 4 & um.FLAGS, recf[:, 2] >> 4 & um.FLAGS
    voted1 = (fl1 & um.F_VOTED1) != 0
    # round 1's input as ui_tiles wrote it: round 1 keeps every record it does not vote, and a voted one was UNSURE, without
    # the flags the vote adds (voted, and held by the hold test where it holds what it adopted) and with a best misfit of 0
    # (the vote writes its own)
    src = rec1.copy()
    src[voted1, 0] = 0; src[voted1, 1] = 0
    src[voted1, 2] = (rec1[voted1, 2] & np.uint32(0xfff0 & ~((um.F_VOTED1 | um.F_HOLD) << 4))) | um.UNSURE
    c_ = np.zeros(16, np.int64)
    r1, _, _ = um.vote(src, B, A, W, H, c_, False, True, False, P)
    bad1 = np.nonzero((r1 != rec1).any(axis=1))[0]
    need('vote round 1 (whole, from the records it keeps)', len(bad1) == 0, '%d tiles voted, %d differ%s' % (int(voted1.sum()), len(bad1), ' (first %s)' % bad1[:5].tolist() if len(bad1) else ''))
    r0, _, _ = um.vote(rec1, B, A, W, H, c_, True, True, False, P)
    bad0 = np.nonzero((r0 != rec0).any(axis=1))[0]
    need('vote round 2 (whole, from round 1\'s records)', len(bad0) == 0, '%d tiles voted, %d differ' % (int(((fl0 & um.F_VOTED2) != 0).sum()), len(bad0)))
    rf, lists_m, bits_m = um.vote(rec0, B, A, W, H, c_, False, False, True, P, 0, True)
    badf = np.nonzero((rf != recf).any(axis=1))[0]
    need('the element\'s hold (whole, from round 2\'s records)', len(badf) == 0,
         '%d tiles held with their element, %d by the hold test, %d differ' % (int(((flf & um.F_HELD) != 0).sum()), int(((flf & um.F_HOLD) != 0).sum()), len(badf)))
    badl = um.compare_lists(lists, lists_m)
    need('the lists (whole)', not badl, '%d destination tiles with entries, %d differ' % (sum(1 for s_, c in lists_m if c), len(badl)))
    over = sum(max(c - um.K, 0) for s_, c in lists_m)
    want = {um.C_UI: int((st1 != um.NONE).sum()), um.C_MOVING: int((stf == um.MOVING).sum()), um.C_UNSURE: int((stf == um.UNSURE).sum()),
            um.C_VOTED: int(voted1.sum()) + int(((fl0 & um.F_VOTED2) != 0).sum()), um.C_OVER: over,
            um.C_STEP2: int(((fl1 & um.F_STEP2) != 0).sum()), um.C_SEARCHED: int(((fl1 & um.F_SEARCHED) != 0).sum()),
            um.C_EARLY: int(((fl1 & um.F_EARLY) != 0).sum()), um.C_HELD: int((stf == um.HELD).sum()),
            um.C_HOLD: int(((flf & um.F_HOLD) != 0).sum())}
    got = {k: int(ctr[k]) for k in want}
    need('the list\'s counters agree with its records', got == want, ', '.join('%s %d%s' % (um.COUNTERS[k], got[k], '' if got[k] == want[k] else ' (records: %d)' % want[k]) for k in sorted(want)))
    # ui_tiles on the tiles whose vector samples (render texel q * RW // W of q in the tile) lie in the captured window
    (rx, ry, rw, rh), (dx, dy, dw, dh) = C['render'], C['display']
    V = np.full((RH, RW, 2), np.nan, np.float16)
    V[ry:ry + rh, rx:rx + rw] = load(C['vectors']).reshape(rh, rw, 2)
    win_t = {ty * L['tx'] + tx for ty in range(L['ty']) for tx in range(L['tx'])
             if rx <= tx * 32 * RW // W and (tx * 32 + 31) * RW // W < rx + rw and ry <= ty * 32 * RH // H and (ty * 32 + 31) * RH // H < ry + rh}
    rt, _ = um.tiles(B, A, ov, V, W, H, P=P, only=win_t)
    wt = sorted(t for t in win_t if st1[t] != um.NONE or rt[t, 2] & 15)
    badt = [t for t in wt if not ((rt[t] == src[t]).all() if not voted1[t] else
                                  ((rt[t, 2] & 15) == um.UNSURE and (rt[t, 2] & 0xfff0) == (src[t, 2] & 0xfff0) and rt[t, 3] == src[t, 3]))]
    nmov = int(sum(1 for t in wt if stf[t] == um.MOVING))
    need('ui_tiles on the %d tiles with UI whose vectors the window holds' % len(wt), not badt,
         '%d differ%s; %d of them MOVING in the end (%d voted)' % (len(badt), ' (first %s)' % [divmod(t, L['tx'])[::-1] for t in badt[:5]] if badt else '',
                                                                   nmov, int(sum(1 for t in wt if voted1[t] or fl0[t] & um.F_VOTED2))))
    # ui_draw in the display window
    cur, out, prv = (load(C[k]) for k in ('current', 'output', 'previous'))
    lay_ = load(C['layer'])
    word = lambda a: a.reshape(a.shape[0], a.shape[1], -1).view(np.uint32)[..., 0] if a.dtype == np.uint8 else a.reshape(a.shape[0], a.shape[1])
    cw, ow, pw = word(cur), word(out), word(prv)
    lm = (lay_.max(axis=2).astype(np.float32) / np.float32(255.0)) > np.float32(um.LAYER_T)
    if (cw == ow).all():
        log('   NOTE  ui: the generated frame is the current one in the whole window (the gate showed it: no fresh copy in this list)')
        return 'FAIL' if not all(res) else 'inconclusive'
    drawn = np.zeros((dh, dw), bool); known = np.zeros((dh, dw), bool); src_y = np.zeros((dh, dw), np.int64); src_x = np.zeros((dh, dw), np.int64)
    for D in range(L['nt']):
        es, cnt = lists[D]
        gy, gx = divmod(D, L['tx'])
        y0, x0 = gy * 32, gx * 32
        if not es or y0 < dy or x0 < dx or y0 + 32 > dy + dh or x0 + 32 > dx + dw or cnt > um.K: continue
        yy, xx = np.mgrid[y0:y0 + 32, x0:x0 + 32]
        done = np.zeros((32, 32), bool); det = np.ones((32, 32), bool); sy = np.zeros((32, 32), np.int64); sx = np.zeros((32, 32), np.int64)
        for rnd in (0, 1):
            for t in sorted(es):
                d = um.motion(recf[t])
                px, py = (32 * xx + d[0] + 16) >> 5, (32 * yy + d[1] + 16) >> 5
                inw = (px >= dx) & (py >= dy) & (px < dx + dw) & (py < dy + dh)
                ins = (px >= 0) & (py >= 0) & (px < W) & (py < H)
                tb = (py >> 5) * L['tx'] + (px >> 5)
                ok_ = ins & ((tb == t) if rnd == 0 else (stf[np.clip(tb, 0, L['nt'] - 1)] == um.MOVING))
                det &= done | ~ok_ | inw                      # a candidate the window cannot judge, before the pixel is decided
                hit = np.zeros((32, 32), bool)
                hit[inw & ok_] = lm[(py - dy)[inw & ok_], (px - dx)[inw & ok_]]
                new = hit & ~done
                sy[new], sx[new] = py[new] - dy, px[new] - dx
                done |= new
        sl = (slice(y0 - dy, y0 - dy + 32), slice(x0 - dx, x0 - dx + 32))
        drawn[sl], known[sl], src_y[sl], src_x[sl] = done, det, sy, sx
    kd = known & drawn
    eq = ow[kd] == cw[src_y[kd], src_x[kd]]
    need('ui_draw: every drawn pixel the window determines is the current frame\'s at its source', bool(eq.all()),
         '%d drawn of %d determined pixels, %d not the source\'s' % (int(kd.sum()), int(known.sum()), int((~eq).sum())))
    # the old places: the current layer's pixels in a MOVING tile that nothing draws over: FSR's scene, not the current frame
    # where the scene changed between the frames
    mt = np.zeros((L['ty'] * 32, L['tx'] * 32), bool)
    mt[:, :] = np.repeat(np.repeat((stf == um.MOVING).reshape(L['ty'], L['tx']), 32, 0), 32, 1)
    gone = lm & mt[dy:dy + dh, dx:dx + dw] & known & ~drawn & (pw != cw)
    surv = float((ow[gone] == cw[gone]).mean()) if gone.any() else 0.0
    need('the old places: the current frame left in at most 3%% of %d pixels' % int(gone.sum()), surv <= 0.03, '%.2f%%' % (100 * surv))
    if not all(res): return 'FAIL'
    if not nmov:
        log('   NOTE  ui: no MOVING tile in the window: the draw and the old places are not exercised')
        return 'inconclusive'
    return 'ok'


def check(folder, manifest, log=print, hdr=False):
    global HDR
    HDR = hdr
    M = json.load(open(manifest)) if isinstance(manifest, str) else manifest
    if M.get('seq') != 'fg': raise SystemExit('the manifest is of FSR_SEQ=%s, not fg' % M.get('seq'))
    game = {k: tuple(v) if isinstance(v, list) else v for k, v in M['game'].items()}
    dm = bool(M.get('dm', 0))                              # FSR_DM=1: the mask stage runs fi_disocclusion_mask_dm (ffx-dm.patch)
    of = M.get('of', 'full')                               # FSR_OF: lite (no level-0 search and filter) or off (no flow)
    sil = bool(M.get('sil', 0))                            # FSR_SIL=1: fi_disocclusion_mask_dm_sil (ffx-sil.patch)
    still = M.get('still', 0) or False                     # FSR_STILL=1: fi_disocclusion_mask_dm[_sil]_still (ffx-still.patch); 2: _still2
    still = 2 if still == 2 else bool(still)
    shadow = bool(M.get('shadow', 0))                      # FSR_SHADOW=1: shadow_decide and fi_interpolate*_shadow (ffx-shadow.patch)
    hold = bool(M.get('hold', 0))                          # FSR_HOLD=1: the mask's and the interpolation's *_hold (ffx-hold.patch)
    light = bool(M.get('light', 0))                        # FSR_LIGHT=1: light.comp and fi_interpolate*_light (ffx-light.patch)
    lightz = bool(M.get('lightz', 0))                      # FSR_LIGHTZ=1: the mask's and the interpolation's *_lightz (ffx-lightz.patch)
    stillfield = bool(M.get('stillfield', 0))              # FSR_STILLFIELD=1: the field's *_edgefield_stillfield (ffx-stillfield.patch)
    slide = bool(M.get('slide', 0))                        # FSR_SLIDE=1: the interpolation's *_lightz_slide (ffx-slide.patch)
    pxlight = bool(M.get('pxlight', 0))                    # FSR_PXLIGHT=1: pxl_mean and pxl_apply after fi_inpainting (stages pxlmean, pxl)
    pxband = bool(M.get('pxband', 0))                      # FSR_PXBAND=1: pxl_mean_rgb and pxl_apply_band
    fgcap.set_pxband(pxband)
    pxsplit = bool(M.get('pxsplit', 0))                    # FSR_PXSPLIT=1: pxl_apply_rgb and pxl_band in pxl_apply_band's place
    # FSR_HUDCOARSE=1 (M['hudcoarse']): fi_interpolate_*_hc behind hud_coarse's bits computes what the kernel without them
    # computes (tools/fsr/check-same.py hudcoarse), and its bits are not in the captured light rows: the stage interp is
    # judged by the kernel without them, recorded as before
    prevzh = M.get('prevzh', 0)                            # FSR_PREVZ=4, 5: the mask's *_prevzh, *_prevzv on the kept image (FSR_CAP=prevz's prevz_prev)
    prevzh = 'h' if prevzh in (1, True) else prevzh
    place = bool(M.get('place', 0))                        # FSR_PLACE=1: pxl_place_mean and pxl_place after pxl_apply (stages placemean, place)
    placegate = bool(M.get('placegate', 0))                # FSR_PLACEGATE=1: pxl_place_need first (stage placeneed), the gated passes
    straddle = int(M.get('straddle', 0))                   # FSR_STRADDLE=1: the mask's and fi_interpolate's *_straddle, the plane (stage straddle); 2: *_straddle2
    fgcap.STAGE = fgcap.stage_table(still, shadow, hold, light, lightz, pxlight, place, placegate, straddle)   # whose mask stage also reads the dilated motion vectors
    shade = bool(M.get('shade', 0))                        # FSR_SHADE=1: fi_interpolate*_shade (ffx-shade.patch)
    edgefield = bool(M.get('edgefield', 0))                # FSR_EDGEFIELD=1: fi_game_motion_vector_field_edgefield (ffx-edgefield.patch)
    rec = fgcap.record(game, hdr=hdr, **record_options(M))
    if pxlight: log('FSR_PXLIGHT=1: stage pxlmean is pxl_mean on the frames\' window, stage pxl is %s run again in the capture on the second run of fi_interpolate\'s picture'
                    % ' and '.join(p['name'] for p in rec.recorded if p['label'] in ('pxl_apply', 'pxl_band')))
    if place: log('FSR_PLACE=1: stage placemean is %s, stage place %s, both run again in the capture on the picture of its second run of '
                  'fi_interpolate%s; judged with the kernels without the HUD layer (the console runs %s with FSR_HUD=layer), which compute '
                  'the same where the window holds no HUD and none of LPZ\'s boxes'
                  % (tuple(p['name'] for p in rec.recorded if p['label'] in ('pxl_place_mean', 'pxl_place')) + (' and pxl_apply' if pxlight else '',
                     ', '.join(p['name'] + '_hud' for p in rec.recorded if p['label'] in ('pxl_place_mean', 'pxl_place')))))
    if placegate: log('FSR_PLACEGATE=1: stage placeneed is %s\'s bitmap, judged one way: every 16 x 16 block the PC\'s pass marks from the '
                      'pixels the capture determines must be marked on the console (which may mark more: pixels outside the window '
                      'mark blocks inside it); placemean compares only the blocks the captured bitmap marks (the gated pass writes no '
                      'other); place runs pxl_place_gate on the captured bitmap (the console runs pxl_place_hud_gate)'
                      % [p['name'] for p in rec.recorded if p['label'] == 'pxl_place_need'][0])
    if M.get('hudcoarse', 0): log('FSR_HUDCOARSE=1: stage interp is judged by %s (the kernel without hud_coarse\'s bits, which computes the same)'
                                  % [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0])
    if lightz: log('FSR_LIGHTZ=1: stage lightz is the gate bits of %s in the light buffer\'s rows from %d on, stage light the rows before them'
                   % ([p['name'] for p in rec.recorded if p['label'] == 'fi_disocclusion_mask'][0], fgcap.cd(M['height'], 16)))
    if straddle: log('FSR_STRADDLE=%d: stage straddle is the second bit plane of %s in the light buffer\'s words %d to %d (only those the '
                     'capture determines), stage lightz the gate\'s rows alone; fi_interpolate is judged as %s and told from %s'
                     % (int(straddle), [p['name'] for p in rec.recorded if p['label'] == 'fi_disocclusion_mask'][0],
                        fichain.straddle_base(M['width'], M['height'], *M['render']), fichain.straddle_end(M['width'], M['height'], *M['render']),
                        [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0],
                        straddle_other([p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0])))
    if light: log('FSR_LIGHT=1: stage light is light.comp\'s buffer, and fi_interpolate is judged as %s'
                  % [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0])
    stillland = int(M.get('stillland', 0))                 # FSR_STILLLAND=1..3: the field's *_edgefield_stillfield_land<k> (ffx-stillland.patch)
    if edgefield: log('FSR_EDGEFIELD=1%s%s: fi_game_motion_vector_field is judged as %s; gfield_model does not model the continuation past '
                      'the leaving edge%s, so a field passes there only by its rule against lavapipe'
                      % (', FSR_STILLFIELD=1' if stillfield else '', ', FSR_STILLLAND=%d' % stillland if stillland else '',
                         [p['name'] for p in rec.recorded if p['label'] == fgcap.STAGE['gfield']['label']][0],
                         ' nor the entries FSR_STILLFIELD%s leaves out' % (' and FSR_STILLLAND' if stillland else '') if stillfield else ''))
    if shade: log('FSR_SHADE=1: fi_interpolate is judged as %s' % [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0])
    if hold: log('FSR_HOLD=1: stage hold is the gate bits of %s, and fi_interpolate is judged as %s'
                 % ([p['name'] for p in rec.recorded if p['label'] == 'fi_disocclusion_mask'][0],
                    [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0]))
    if shadow: log('FSR_SHADOW=1: stage shadow is shadow_decide (tools/fsr/shadow_decide.comp), and fi_interpolate is judged as %s'
                   % [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0])
    if still: log('FSR_STILL=%d: the disocclusion mask is judged with its still-occluder kernel (%s), which reads the dilated motion vectors too'
                  % (int(still), [p['name'] for p in rec.recorded if p['label'] == fgcap.STAGE['disocc']['label']][0]))
    if sil: log('FSR_SIL=1: the disocclusion mask is judged with fi_disocclusion_mask_dm_sil (the depth estimate from the field entry)')
    if dm: log('FSR_DM=1: the disocclusion mask is judged with its half-vector kernel (fi_disocclusion_mask_dm)')
    if M.get('border'): log('FSR_BORDER=%s: the frames as captured are the repaired ones, what every stage read (the repair runs '
                            'first in the list; tools/fsr/check-border.py)' % M['border']['mode'])
    if M.get('ovclean'): log('FSR_OVCLEAN=1: every stage is judged with the kernels without the option (%s run as their *_ov variants on the '
                             'console), which compute the same where nothing is marked: a capture taken with LPZ\'s counter off and '
                             'its menu closed (tools/fsr/check-ovclean.py)' % ', '.join(M['ovclean'].get('kernels', [])))
    if of != 'full': log('FSR_OF=%s: %s' % (of, 'the flow is level 1\'s scale output: every vector even' if of == 'lite' else
                                             'no optical flow; its vector field must be the clear\'s, 0'))
    if M.get('copy', {}).get('feed'): log('FSR_MV=copy: FSR\'s passes read the copy of the game\'s vectors; game_vectors is that copy as they read it')
    elif hdr: log('NOTE  HDR without FSR_MV=copy: FSR\'s passes read the game\'s vectors at the flip, which hold no vector field in HDR')
    if hdr: log('HDR: the frames, the interpolated picture and the output are 10-bit words; unorm compares 10-bit codes')
    cap = Capture(folder, M, rec)
    KEPT_PREV[0] = None
    if prevzh and {'disocc', 'lightz', 'hold'} & set(M['stages']):   # FSR_PREVZ=4: the kept image the mask read (FSR_CAP=prevz)
        if not M.get('prevz', {}).get('capture'): raise SystemExit('FSR_PREVZ=4 or 5: the mask reads the kept previous frame; capture it with FSR_CAP=prevz')
        e = [x for x in M['images'] if x['name'] == 'prevz_prev'][0]          # as check-prevz.py's load
        f = glob.glob(os.path.join(folder, 'img%d_*.bin' % e['index']))[0]
        a = np.fromfile(f, '<f2')[:e['stored_w'] * e['stored_h'] * 4].reshape(e['stored_h'], e['stored_w'], 4)
        KEPT_PREV[0] = np.ascontiguousarray(a[:e['h'], :e['w']])
        log('FSR_PREVZ=%d: the disocclusion mask is judged as %s, on the kept image the capture list read (prevz_prev)'
            % ({'h': 4, 'v': 5, 'k': 6}[prevzh], [p['name'] for p in rec.recorded if p['label'] == fgcap.STAGE['disocc']['label']][0]))
    results, ok = {}, True
    consts = open(os.path.join(folder, 'consts.bin'), 'rb').read()
    word = lambda s, n: struct.unpack_from('<%dI' % n, consts, s * 48)
    want = rec.cb_fi
    same = consts[M['const_slot'] * 48:M['const_slot'] * 48 + len(want)] == want
    for key, s in M.get('pyramid_slots', {}).items():
        m = fichain.uniform_members('fi_compute_inpainting_pyramid_atlas', 1)
        same = same and consts[s * 48:s * 48 + m['bytes']] == fichain.pack(m['members'], m['bytes'], rec.cb_pyr_rows[key][1])
    log('constants: cbFI and cbInpaintingPyramid in slots %d, %s %s fichain\'s for the manifest\'s game'
        % (M['const_slot'], M.get('pyramid_slots'), 'equal' if same else 'DIFFER FROM'))
    counters = word(M['counter_slot'], 2)
    log('counters: SPD %d, frames since the last reset %d' % counters)
    gen = [('constants', same), ('SPD counter back at 0', counters[0] == 0),
           ('past FSR\'s first ten frames (in them the flow is ignored)', counters[1] >= 10)]
    if 'output' in cap.items:
        o = cap.items['output']; a = opaque(o.a[o.known])
        gen.append(('alpha of the picture is 1 everywhere (%d texels not)' % int((~a).sum()), bool(a.all())))
    if {'output', 'interpolated', 'inpainting_mask'} <= set(cap.items):
        o, i, mk = cap.items['output'], cap.items['interpolated'], cap.items['inpainting_mask']
        m = o.known & i.known & mk.known & (mk.a[..., 0] == 0)
        share = (o.a[m] == i.a[m]).all(-1).mean() if m.any() else 0.0
        log('second run of fi_interpolate: equal to the frame\'s picture in %.4f%% of %d pixels outside the inpainting mask' % (100 * share, m.sum()))
        gen.append(('the capture\'s second run of fi_interpolate reproduces the frame\'s', share >= LIMITS['rerun']))
    for what, good in gen:
        log(('   ok    ' if good else '   FAIL  ') + what); ok = ok and good
    stages = judged_stages(M)
    if 'lightz' in stages and 'lightz' not in M['stages']:   # its items are disocc's inputs and the light buffer, all captured
        log('FSR_LIGHTZ=1: stage lightz judged as well (a capture of disocc and light holds every item it reads and writes)')
    if 'straddle' in stages and 'straddle' not in M['stages']:
        log('FSR_STRADDLE=1: stage straddle judged as well (a capture of disocc and light holds every item it reads and writes)')
    if prevzh and 'straddle' in stages and KEPT_PREV[0] is None:
        log('FSR_STRADDLE=1: no kept image captured (FSR_CAP=prevz): stage straddle runs the mask on a zero one, which its plane does not read')
    if 'placeneed' in stages and 'placeneed' not in M['stages']:
        log('FSR_PLACEGATE=1: stage placeneed judged as well (a capture of place holds every item it reads and writes)')
    for stage in stages:
        results[stage] = judge(rec, cap, stage, counters, log)
    if (M.get('uimotion') or {}).get('capture'):               # FSR_UIMOTION=1 with FSR_CAP=ui
        log('ui: FSR_UIMOTION=1\'s capture, judged against tools/fsr/uimotion.py (window: render %s, display %s; fi_interpolate is %s)'
            % (M['uimotion']['capture']['render'], M['uimotion']['capture']['display'], M['uimotion']['kernel']))
        results['ui'] = ui_stage(folder, M, log)
    elif M.get('uimotion') and 'interp' in stages:
        log('NOTE  FSR_UIMOTION=1: stage interp runs %s without the MOVING bits (not captured without FSR_CAP=ui): it equals the console '
            'only where no tile was MOVING' % [p['name'] for p in rec.recorded if p['label'] == 'fi_interpolate'][0])
    v = flow_mode(cap, of, log)
    if v: results['flow'] = v
    log('RESULT: ' + ', '.join('%s %s' % kv for kv in results.items()))
    fails = [s for s, v in results.items() if v == 'FAIL']
    overall = 'MISMATCH' if fails or not ok else 'inconclusive' if any(v != 'ok' for v in results.values()) else 'every stage is what the PC computes from the console\'s inputs'
    log('OVERALL: ' + overall)
    return results, ok


# ---- self-test
class Sim(fichain.Chain):
    """fichain with what happens after a pass on the console: hooks by pass label change what it wrote, in place,
    before the next pass reads it."""
    hooks = {}
    kernel_map = {}                                         # FSR_PLACEGATE=1: the console's kernels for fichain's

    def dispatch(self, kernel, groups, binds, label=None, src='', push=None):
        super().dispatch(self.kernel_map.get(kernel, kernel), groups, binds, label, src, push)
        for h in self.hooks.get(label or kernel, ()): h(self)
        if self.snapshots and (label or kernel) in self.after:
            self.after[label or kernel] = {w: self.get(w) for w in self.after[label or kernel]}


def truncate(c, name, rng, share=0.3, channels=None):
    """A random share of the 16-bit floats of a resource (the low halves of a packed field) a step nearer to zero; of its
    first channels only, if given."""
    r = c.res[name]
    for l in r.levels:
        if l.dtype == np.uint32:
            lo = (l & 0xffff).astype(np.int64)
            pick = (rng.random(l.shape) < share) & ((lo & 0x7fff) != 0) & ((lo & 0x7c00) != 0x7c00) & (l != 0)
            l[pick] -= np.uint32(1)
        else:
            b = l.view(np.uint16)
            pick = (rng.random(b.shape) < share) & ((b & 0x7fff) != 0) & ((b & 0x7c00) != 0x7c00)
            if channels is not None: pick[..., channels:] = False
            b[pick] -= np.uint16(1)


def scene(W, H, RW, RH, seed=5, still=False):
    """Two frames, the game's vectors and depth: a textured background panning, a near textured block moving the other
    way (it uncovers background: disocclusion, inpainting) with a slit in it, a sky band of depth 0. still (FG_PLACEGATE=1):
    also small patches right of the block that stand still on screen at the background's depth, where pxl_place's zone and
    depth test hold for the background beside them, so that pxl_place_need marks blocks."""
    rng = np.random.default_rng(seed)
    def tex(h, w):
        t = rng.random((h, w, 3))
        for _ in range(4): t = (t + np.roll(t, 1, 0) + np.roll(t, 1, 1) + np.roll(t, (1, 1), (0, 1))) / 4
        t = (t - t.min()) / (t.max() - t.min())
        return (t * 255).astype(np.uint8)
    M = 96
    bg = tex(H + 2 * M, W + 2 * M)
    b, m = (14, -6), (-40, 18)                              # display pixels a frame: background, block
    ow, oh = W // 4, H // 3
    o0 = (W // 3, H // 3)
    obj = tex(oh, ow)
    sx, sw = ow // 2, 32                                    # a slit in the block, narrower than the motion between the two
    ps = 20
    pts = [(x, y) for y in range(56, H - 40, 56) for x in range(W // 2 + 40, W - 48, 56)] if still else []
    ptex = tex(ps, ps) if still else None
    def frame(t):                                           # layers: background seen in neither frame (inpainting even
        f = bg[M - b[1] * t:M - b[1] * t + H, M - b[0] * t:M - b[0] * t + W].copy()     # where FSR_SIL accepts more)
        for x, y in pts: f[y:y + ps, x:x + ps] = ptex
        x, y = o0[0] + m[0] * t, o0[1] + m[1] * t
        f[y:y + oh, x:x + sx] = obj[:, :sx]
        f[y:y + oh, x + sx + sw:x + ow] = obj[:, sx + sw:]
        return np.concatenate([f, np.full((H, W, 1), 255, np.uint8)], -1)
    prev, cur = frame(0), frame(1)
    qx, qy = np.meshgrid((np.arange(RW) + 0.5) * W / RW, (np.arange(RH) + 0.5) * H / RH)
    x1, y1 = o0[0] + m[0], o0[1] + m[1]
    inobj = (qx >= x1) & (qx < x1 + ow) & (qy >= y1) & (qy < y1 + oh) & ~((qx >= x1 + sx) & (qx < x1 + sx + sw))
    mv = np.zeros((RH, RW, 2), np.float32)
    mv[..., 0] = np.where(inobj, -m[0], -b[0]) * RW / W; mv[..., 1] = np.where(inobj, -m[1], -b[1]) * RH / H
    for x, y in pts: mv[(qx >= x) & (qx < x + ps) & (qy >= y) & (qy < y + ps) & ~inobj] = 0
    depth = np.where(inobj, 0.03, 0.004 + 0.002 * qy / H).astype(np.float32)
    depth[qy < H * 0.12] = 0.0
    return prev, cur, mv.astype(np.float16), depth


FAULTS = {                                                  # name: (stage that must fail, pass label, hook) or a game
    'dilate': ('dilate', 'fi_reconstruct_and_dilate', 'away'),
    'constant': ('dilate', None, dict(mv_scale=(-1.0, -1.0))),        # also in the constant slots: that check fails too
    'recon': ('recon', 'fi_reconstruct_previous_depth', 'plus1'),
    'gfield': ('gfield', 'fi_game_motion_vector_field', 'priority'),
    'stale': ('gfield', 'fi_game_motion_vector_field', 'stale'),
    'gpyr': ('gpyr', 'fi_compute_game_vector_field_inpainting_pyramid', 'level2'),
    'ofield': ('ofield', 'fi_optical_flow_vector_field', 'shift'),
    'ofodd': ('flow', 'of_scale (level 1)', 'odd'),                   # FSR_OF=lite only: a flow that is not level 1's doubled
    'ofnonzero': ('flow', 'fi_compute_game_vector_field_inpainting_pyramid', 'offield'),   # FSR_OF=off only: a field not cleared
    'disocc': ('disocc', 'fi_disocclusion_mask', 'codes'),
    'shadow': ('shadow', 'shadow_decide', 'unwritten'),             # FSR_SHADOW=1 only: the decision buffer as nothing wrote it
    'shadowr': ('shadow', 'shadow_decide', 'weight'),               # FSR_SHADOW=1 only: 5% of the weights three codes off
    'shadowp': ('shadow', 'shadow_luma', 'stalep'),                 # FSR_SHADOW=1 only: the previous luma of another frame
    'hold': ('hold', 'fi_disocclusion_mask', 'gatebit'),            # FSR_HOLD=1 only: one bit flipped in 3% of the gate's words
    'light': ('light', 'light', 'lightword'),                       # FSR_LIGHT=1 only: 5% of the light words three 16-bit steps off
    'lightz': ('lightz', 'fi_disocclusion_mask', 'lightbit'),       # FSR_LIGHTZ=1 only: one bit flipped in 3% of the gate's words
    'straddle': ('straddle', 'fi_disocclusion_mask', 'straddlebit'),  # FSR_STRADDLE=1 only: one bit flipped in 3% of the plane's words
    'interp': ('interp', 'fi_interpolate', 'codes'),
    'cpyr': ('cpyr', 'fi_compute_inpainting_pyramid', 'level1'),
    'inpaint': ('inpaint', 'fi_inpainting', 'skip'),
    'pxlmean': ('pxlmean', 'pxl_mean', 'pxlword'),                 # FSR_PXLIGHT=1 only: 5% of pxl_mean's texels three 16-bit steps off
    'pxl': ('pxl', 'pxl_apply', 'speckle'),                         # FSR_PXLIGHT=1 only: 3% of pxl_apply's pixels three codes off
    'placemean': ('placemean', 'pxl_place_mean', 'placeword'),      # FSR_PLACE=1 only: 5% of place4's texels three 16-bit steps off
    'placeflag': ('placemean', 'pxl_place_mean', 'placeflag'),      # FSR_PLACE=1 only: the flag of 3% of place16's texels flipped
    'place': ('place', 'pxl_place', 'speckle'),                     # FSR_PLACE=1 only: 3% of pxl_place's pixels three codes off
    'placeneed': ('placeneed', 'pxl_place_need', 'needdrop'),       # FSR_PLACEGATE=1 only: 40% of the bitmap's set bits cleared
}
FAULT_OF = dict(ofield=('full', 'lite'), ofodd=('lite',), ofnonzero=('off',))   # the faults a mode can have (others: all)
SHADOW_FAULTS = ('shadow', 'shadowr', 'shadowp')                       # only with FSR_SHADOW=1
HOLD_FAULTS = ('hold',)                                                # only with FSR_HOLD=1
LIGHT_FAULTS = ('light',)                                              # only with FSR_LIGHT=1
LIGHTZ_FAULTS = ('lightz',)                                            # only with FSR_LIGHTZ=1
STRADDLE_FAULTS = ('straddle',)                                        # only with FSR_STRADDLE=1
FAULT_WINDOW = [None]                                                  # the capture's windows (manifest 'window'), for 'codes'
PXLIGHT_FAULTS = ('pxlmean', 'pxl')                                    # only with FSR_PXLIGHT=1
PLACE_FAULTS = ('placemean', 'placeflag', 'place')                     # only with FSR_PLACE=1
PLACEGATE_FAULTS = ('placeneed',)                                      # only with FSR_PLACEGATE=1


def chain_options(M):
    """fichain.Chain's keywords for the options a manifest names beyond simulate's own: FSR_SHADE, FSR_EDGEFIELD, FSR_SLIDE,
    FSR_STILLFIELD, FSR_STILLLAND, FSR_PXLIGHT, FSR_PXBAND, FSR_PXSPLIT, FSR_PLACE, FSR_PLACEGATE, FSR_LIGHTMV, FSR_STRADDLE and FSR_PREVZ=4..6 (on a zero kept image,
    as fgcap.record has it). No HUD layer: check runs every stage with the kernels without it."""
    o = {k: True for k in ('shade', 'edgefield', 'slide', 'stillfield', 'pxlight', 'pxband', 'pxsplit', 'place', 'lightmv', 'placegate', 'straddle')
         if M.get(k, 0)}
    if M.get('stillland', 0): o['stillland'] = int(M['stillland'])
    if M.get('straddle', 0): o['straddle'] = int(M['straddle'])           # FSR_STRADDLE=2: fi_interpolate*_straddle2
    if M.get('prevzh'):
        rw, rh = M['render']
        o.update(prevz=np.zeros((-(-rh // 2), -(-rw // 2), 4), np.float16), prevz_test='h' if M['prevzh'] in (1, True) else M['prevzh'])
    return o


def simulate(inputs, game, fault, rng, log, dm=False, of='full', sil=False, still=False, shadow=False, hold=False, light=False,
             lightz=False, **more):
    """The chain on the PC with the console's truncation and the fault. Returns the Chain. dm: the mask's half-vector
    kernel (ffx-dm.patch). of: FSR_OF (fichain's of=). sil: FSR_SIL=1's mask kernel (ffx-sil.patch). still: FSR_STILL=1's
    (ffx-still.patch), 2 FSR_STILL=2's. shadow: FSR_SHADOW=1 (shadow_decide, ffx-shadow.patch). hold: FSR_HOLD=1 (ffx-hold.patch).
    light: FSR_LIGHT=1 (light.comp, ffx-light.patch). lightz: FSR_LIGHTZ=1 (ffx-lightz.patch). more: chain_options'."""
    prev, cur, mv, dp = inputs
    T = {'fi_reconstruct_and_dilate': ['dilated_motion_vectors'], 'fi_game_motion_vector_field': ['game_motion_vector_field_x', 'game_motion_vector_field_y'],
         'fi_optical_flow_vector_field': ['optical_flow_motion_vector_field_x', 'optical_flow_motion_vector_field_y'],
         'fi_compute_game_vector_field_inpainting_pyramid': ['inpainting_pyramid'], 'fi_compute_inpainting_pyramid': ['inpainting_pyramid'],
         'pxl_mean': ['pxl_mean'], 'pxl_place_mean': ['place4', 'place16']}
    # place4 and place16: the three light channels; the flag w is 0 or 1, which every conversion keeps
    hooks = {k: [lambda c, v=v: [truncate(c, n, rng, channels=3 if n.startswith('place') else None) for n in v]] for k, v in T.items()}
    g = dict(game)
    stale = None
    if fault:
        stage, label, how = FAULTS[fault]
        if isinstance(how, dict): g.update(how)
        else:
            def hurt(c, how=how):
                pick = lambda shape, share: rng.random(shape) < share
                if how == 'away':                           # one step away from zero: what neither rounding gives
                    b = c.res['dilated_motion_vectors'].levels[0].view(np.uint16)
                    p = pick(b.shape, 0.03) & ((b & 0x7fff) != 0); b[p] += np.uint16(1)
                elif how == 'plus1':
                    a = c.res['reconstructed_depth_interpolated_frame'].levels[0]; a[pick(a.shape, 0.03) & (a != 0)] += np.uint32(1)
                elif how == 'priority':
                    for n in ('game_motion_vector_field_x', 'game_motion_vector_field_y'):
                        a = c.res[n].levels[0]; a[(a != 0) & pick(a.shape, 0.03) & ((a >> 21) & 1023 < 1023)] += np.uint32(1 << 21)
                elif how == 'stale':
                    for n in ('game_motion_vector_field_x', 'game_motion_vector_field_y'): c._set(n, stale.get(n))
                elif how in ('level1', 'level2'):
                    l = c.res['inpainting_pyramid'].levels[int(how[-1])]
                    l[...] = (l.astype(np.float32) * np.float32(1.02) + np.float32(0.002)).astype(np.float16)
                elif how == 'shift':
                    for n in ('optical_flow_motion_vector_field_x', 'optical_flow_motion_vector_field_y'):
                        c._set(n, np.roll(c.get(n), 1, 1))
                elif how == 'codes':
                    n = 'disocclusion_mask' if label == 'fi_disocclusion_mask' else 'output'
                    a = c.res[n].levels[0]; h, w = a.shape[:2]
                    y0, x0, hh, ww = h // 3, w // 3, h // 8, w // 8
                    win = FAULT_WINDOW[0] and FAULT_WINDOW[0]['render' if n == 'disocclusion_mask' else 'display']
                    if win and not (x0 < win[0] + win[2] and win[0] < x0 + ww and y0 < win[1] + win[3] and win[1] < y0 + hh):
                        # a capture window that misses the picture's third (a low one, FSR_WINY): the same patch in the window's
                        x0, y0, ww, hh = win[0] + win[2] // 3, win[1] + win[3] // 3, max(1, win[2] // 8), max(1, win[3] // 8)
                    p = np.zeros((h, w), bool); p[y0:y0 + hh, x0:x0 + ww] = True
                    if a.dtype == np.uint32:                # HDR words: three codes more in each channel
                        ch = np.clip(rgb(a[p])[0] + 3, 0, 1023).astype(np.uint32)
                        a[p, 0] = (a[p, 0] & np.uint32(3 << 30)) | ch[:, 0] | (ch[:, 1] << 10) | (ch[:, 2] << 20)
                    else: a[p, :min(3, a.shape[2])] = np.clip(a[p, :min(3, a.shape[2])].astype(np.int32) + 3, 0, 255).astype(np.uint8)
                elif how == 'unwritten':
                    r = c.res['still_shadow']; r.data = bytes(len(r.data))
                elif how == 'stalep':                       # what run 65 had: shadow_decide on levels the frames do not match
                    for l, d in ((4, 3), (3, 6)): c._set('shadow_prev_%d' % l, np.roll(c.get('shadow_prev_%d' % l), d, 1))
                elif how == 'weight':
                    a = c.get('still_shadow'); p = pick(a.shape, 0.05)
                    a[p] = (a[p] & ~np.uint32(255)) | ((a[p] & 255) + 3) % 256; c._set('still_shadow', a)
                elif how == 'gatebit':                      # what a bit's other outcome in 3% of the words would be
                    a = c.get('hold_gate'); p = pick(a.shape, 0.03)
                    a[p] ^= np.uint32(1) << rng.integers(0, 32, int(p.sum())).astype(np.uint32); c._set('hold_gate', a)
                elif how in ('lightword', 'lightbit', 'straddlebit'):   # FSR_LIGHT's words before the gate's, FSR_LIGHTZ's bits behind
                    (dw, dh), (rw, rh) = c.g['display'], c.g['render']     # them, FSR_STRADDLE's plane behind hud_coarse's words
                    n = fichain.light_words(dw, dh, rw, rh, False)
                    a = c.get('light').reshape(-1).copy()
                    if how == 'lightword':
                        p = np.zeros(len(a), bool); p[:n] = pick(n, 0.05)
                        a[p] = (a[p] & ~np.uint32(0xffff)) | (((a[p] & 0xffff) + 3) & 0x7fff)
                    else:
                        lo, hi = (n, fichain.light_words(dw, dh, rw, rh, True)) if how == 'lightbit' else \
                            (fichain.straddle_base(dw, dh, rw, rh), fichain.straddle_end(dw, dh, rw, rh))
                        p = np.zeros(len(a), bool); p[lo:hi] = pick(hi - lo, 0.03)
                        a[p] ^= np.uint32(1) << rng.integers(0, 32, int(p.sum())).astype(np.uint32)
                    c._set('light', a)
                elif how == 'skip':
                    c._set('output', c.after['fi_interpolate']['output'])
                elif how == 'speckle':                     # 3% of the picture's pixels three codes more in each channel
                    a = c.res['output'].levels[0]; p = pick(a.shape[:2], 0.03)
                    if a.dtype == np.uint32:
                        ch = np.clip(rgb(a[p])[0] + 3, 0, 1023).astype(np.uint32)
                        a[p, 0] = (a[p, 0] & np.uint32(3 << 30)) | ch[:, 0] | (ch[:, 1] << 10) | (ch[:, 2] << 20)
                    else: a[p, :3] = np.clip(a[p, :3].astype(np.int32) + 3, 0, 255).astype(np.uint8)
                elif how in ('pxlword', 'placeword'):       # one channel of 5% of the texels three 16-bit steps away from zero
                    n = 'pxl_mean' if how == 'pxlword' else 'place4'
                    a = c.get(n); b = a.view(np.uint16)
                    p = pick(b.shape[:2], 0.05) & ((b[..., 0] & 0x7c00) != 0x7c00)
                    b[p, 0] = (b[p, 0] & 0x8000) | ((b[p, 0] & 0x7fff) + 3); c._set(n, a)
                elif how == 'placeflag':                    # place16's flag w the other way: a valid block invalid and back
                    a = c.get('place16'); b = a.view(np.uint16); p = pick(b.shape[:2], 0.03)
                    b[p, 3] = np.where((b[p, 3] & 0x7fff) == 0, 0x3c00, 0).astype(np.uint16); c._set('place16', a)
                elif how == 'needdrop':                     # what a need pass that misses blocks would leave
                    a = c.get('place_need'); b = np.unpackbits(a.view(np.uint8), bitorder='little')
                    on = np.nonzero(b)[0]; b[on[rng.random(len(on)) < 0.4]] = 0
                    c._set('place_need', np.packbits(b, bitorder='little').view('<u4'))
                elif how == 'odd':                          # one display pixel more in x for 3% of the blocks
                    a = c.res['optical_flow'].levels[0]; a[pick(a.shape[:2], 0.03), 0] += np.int16(1)
                elif how == 'offield':                      # entries in 3% of the optical flow field's cells: a vector of 0.01 in x
                    x = c.get('optical_flow_motion_vector_field_x'); y = c.get('optical_flow_motion_vector_field_y')
                    p = pick(x.shape, 0.03)
                    x[p] = (1 << 31) | (1023 << 21) | (31 << 16) | int(np.float16(0.01).view(np.uint16)); y[p] = (1 << 31) | (1023 << 21) | (31 << 16)
                    c._set('optical_flow_motion_vector_field_x', x); c._set('optical_flow_motion_vector_field_y', y)
            hooks.setdefault(label, []).append(hurt)
            if how == 'stale':                              # another frame pair's fields: the background moved differently
                sp, sc = np.roll(prev, 9, 1), np.roll(cur, -5, 0)
                s = Sim(sp, sc, mv[::-1].copy(), dp, game=g, log=lambda *a: None, dm=dm, of=of, sil=sil, still=still, shadow=shadow, hold=hold,
                        light=light, lightz=lightz, **more); s.hooks = {}
                s.run(); stale = s
    c = Sim(prev, cur, mv, dp, game=g, log=lambda *a: None, dm=dm, of=of, sil=sil, still=still, shadow=shadow, hold=hold, light=light, lightz=lightz,
            **more)
    if more.get('placegate'):
        # FSR_PLACEGATE=1: the console runs pxl_place_mean_gate and pxl_place_gate (here without the HUD layer, as check runs
        # them), and the blocks the gated pass leaves hold whatever lies in that memory (pxl_mean's texels of the list, or an
        # earlier list's block light): here lights the pass could write, w 0
        c.kernel_map = {'pxl_place_mean': 'pxl_place_mean_gate', 'pxl_place': 'pxl_place_gate'}
        def leftover(c, r=np.random.default_rng(99)):
            for n in ('place4', 'place16'):
                a = r.uniform(-4.0, 1.5, c.get(n).shape).astype(np.float16); a[..., 3] = 0; c._set(n, a)
        hooks.setdefault('pxl_place_need', []).insert(0, leftover)
    c.hooks = hooks
    return c.run()


def capture_section(c, rec, have):
    """What the console's capture section computes again after chain c's passes (tools/fsr/sequence.py; fgcap.py says
    why), for a capture of the items have: fi_interpolate's picture and mask (c's own, from its snapshot: the pass is
    deterministic in its inputs); with FSR_PXLIGHT=1 pxl_apply (and FSR_PXSPLIT's pxl_band) on that picture, pxl_mean again
    first where no item is pxl_mean; with FSR_PLACE=1 pxl_place_mean and pxl_place on the result. The passes as rec (fgcap's
    record of the manifest's options) has them, run by c.dispatch, so the self-test's hooks act on these runs as on the
    frame's. Returns the items by name."""
    out = {}
    place = [n for n in fgcap.PLACE_ITEMS if n in have]
    if not ('interpolated' in have or place): return out
    out['interpolated'], out['inpainting_mask'] = c.after['fi_interpolate']['output'], c.after['fi_interpolate']['inpainting_mask']
    c._set('output', out['interpolated']); c._set('inpainting_mask', out['inpainting_mask'])
    def again(label):
        for e in [p for p in rec.recorded if p['label'] == label]:
            c.dispatch(e['name'], e['groups'], e['binds'], e['label'], e['src'], e.get('push'))
    if 'pxlout' in have or (place and c.pxlight):
        if 'pxl_mean' not in have: again('pxl_mean')
        again('pxl_apply'); again('pxl_band')
        out['pxlout'] = c.get('output')
    if place:
        out['placein'] = c.get('output')
        again('pxl_place_mean'); out['place4'], out['place16'] = c.get('place4'), c.get('place16')
        again('pxl_place'); out['placeout'] = c.get('output')
    return out


def synthetic(c, M, folder, rec):
    """Writes what the console's capture of chain c would hold into folder, as the injector writes it
    (img<index>_<stored w>x<stored h>_f<format>.bin, rows padded as the linear images are, and consts.bin). rec: fgcap's
    record of the manifest's options, for the passes the capture section runs again (capture_section)."""
    def shared():                                           # the console's atlas after the capture's second game pyramid
        RW, RH = M['render']                                # pass: its levels where it writes, the colour pyramid elsewhere
        out = [l.copy() for l in c.get('inpainting_pyramid')]
        for l, g in enumerate(c.after['fi_compute_game_vector_field_inpainting_pyramid']['inpainting_pyramid']):
            out[l][:RH >> (l + 1), :RW >> (l + 1)] = g[:RH >> (l + 1), :RW >> (l + 1)]
        return out
    have = {e['item'] for e in M['images'] if 'item' in e}
    frame = {n: c.get(fgcap.ITEMS[n][0]) for n in have if n not in ('pyramid_game',) + fgcap.PLACE_ITEMS + ('interpolated', 'pxlout')}
    pyr = shared() if 'pyramid_game' in have else None
    again = capture_section(c, rec, have)                  # after what the frame's passes left (the section's order)
    (aw, ah), rects = fgcap.atlas_layout(M['width'], M['height'])
    def read(e):
        n = e['item']
        v = pyr if n == 'pyramid_game' else again[n] if n in again else frame[n]
        if isinstance(c.res[fgcap.ITEMS[n][0]], ref.Buf): v = v.reshape(e['stored_h'], e['stored_w'])   # FSR_SHADOW's decision, FSR_HOLD's gate
        if n.startswith('pyramid_'):
            a = np.zeros((ah, aw, 4), np.float16)
            for (x, y, w, h), l in zip(rects, v): a[y:y + h, x:x + w] = l
            v = a
        v = v[e['y']:e['y'] + e['h'], e['x']:e['x'] + e['w']]
        return v
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder): os.remove(os.path.join(folder, f))
    for e in M['images']:
        if 'item' not in e: continue                      # not of the chain: the copy's images (check-copy.py)
        v = np.ascontiguousarray(read(e))
        v = v.reshape(e['h'], e['w'], -1).view(np.uint8).reshape(e['h'], e['w'] * (v.size // (e['h'] * e['w'])) * v.itemsize)
        raw = np.zeros((e['stored_h'], v.shape[1] // e['w'] * e['stored_w']), np.uint8)
        raw[:e['h'], :v.shape[1]] = v
        fmt = 50 if HDR and e['kind'] == 'rgba8' else e['fmt']   # in HDR the injector names the display copies' files by 2_10_10_10
        raw.tofile(os.path.join(folder, 'img%d_%dx%d_f%d.bin' % (e['index'], e['stored_w'], e['stored_h'], fmt)))
    consts = bytearray(48 * (M['counter_slot'] + 1))
    consts[48 * M['const_slot']:48 * M['const_slot'] + len(c.cb_fi)] = c.cb_fi
    for key, s in M.get('pyramid_slots', {}).items():
        rows = c.cb_pyr_rows[key][1]; m = fichain.uniform_members('fi_compute_inpainting_pyramid_atlas', 1)
        consts[48 * s:48 * s + m['bytes']] = fichain.pack(m['members'], m['bytes'], rows)
    struct.pack_into('<2I', consts, 48 * M['counter_slot'], *np.frombuffer(c.res['counters'].data, '<u4')[:2])
    open(os.path.join(folder, 'consts.bin'), 'wb').write(bytes(consts))


def manifest(W, H, RW, RH, stages, window, game, dm=False, of='full', sil=False, still=False, shadow=False, hold=False, light=False,
             lightz=False, pxlight=False, pxband=False, pxsplit=False, place=False, placegate=False, slide=False, straddle=False):
    """A manifest as tools/fsr/sequence.py writes it for FSR_SEQ=fg (the console's image numbers aside)."""
    imgs, i = [], 0
    for it in fgcap.plan(W, H, RW, RH, stages, window, of, still, shadow, hold, light, lightz, pxlight, place, placegate, straddle):
        for part, x, y, w, h in it['parts']:
            i += 1
            imgs.append(dict(index=i, name=it['name'] if part == 'all' else '%s.%s' % (it['name'], part), w=w, h=h, stored_w=w, stored_h=h,
                             fmt=NUM[it['fmt']],
                             x=x, y=y, item=it['name'], part=part, resource=it['resource'], space=it['space'], kind=it['fmt'],
                             producer=it['producer'], consumers=it['consumers']))
    rows = fichain.fi_constants(dict(fichain.GAME, **game))
    return dict(seq='fg', width=W, height=H, images=imgs, render=[RW, RH], const_slot=8, counter_slot=14, stages=stages,
                pyramid_slots=dict(game=12, color=13), dm=1 if dm else 0,
                game={k: list(v) if isinstance(v, tuple) else v for k, v in dict(fichain.GAME, **game).items()},
                constants={r[0]: list(r[1]) for r in rows}, **({} if of == 'full' else dict(of=of)), **(dict(sil=1) if sil else {}),
                **(dict(still=2 if still == 2 else 1) if still else {}), **(dict(shadow=1) if shadow else {}), **(dict(hold=1) if hold else {}),
                **(dict(light=1) if light else {}), **(dict(lightz=1) if lightz else {}), **(dict(pxlight=1) if pxlight else {}),
                **(dict(pxband=1) if pxband else {}), **(dict(pxsplit=1) if pxsplit else {}), **(dict(place=1) if place else {}),
                **(dict(placegate=1) if placegate else {}), **(dict(slide=1) if slide else {}), **(dict(straddle=int(straddle)) if straddle else {}))


def to10(a, rng):
    """RGBA8 frames as the display's 10-bit words (2:10:10:10, R low): the 8-bit values scaled, with a code of noise."""
    ch = np.clip(np.rint(a[..., :3].astype(np.float64) * 1023 / 255) + rng.integers(-1, 2, a.shape[:2] + (3,)), 0, 1023).astype(np.uint32)
    return ch[..., 0] | (ch[..., 1] << 10) | (ch[..., 2] << 20) | np.uint32(3 << 30)


def selftest(args, hdr=False):
    """args: none (a synthetic scene, 640x360), or an FSR_SEQ=in capture folder and its manifest (4K: minutes on
    lavapipe), optionally followed by the manifest of an FSR_SEQ=fg build, whose images the capture then has.
    FG_FAULTS: the faults to try (comma list; "none" for the clean capture alone). FG_GAME (JSON): values of fichain.GAME
    for the synthetic capture, e.g. {"rect_inset": 2} for the constants of FSR_INSET=2. FG_DM=1: the chain and the
    manifest with the mask's half-vector kernel (FSR_DM=1), FG_SIL=1 with FSR_SIL=1's (needs FG_DM=1), FG_STILL=1 with
    FSR_STILL=1's (needs FG_DM=1; FG_STILL=2: FSR_STILL=2's, needs FG_SIL=1), FG_SHADOW=1 with FSR_SHADOW=1's decision pass
    and interpolation (not with FG_OF=off), FG_HOLD=1 with FSR_HOLD=1's mask and interpolation (needs FG_SIL=1 and FG_STILL,
    not with FG_SHADOW=1), FG_LIGHT=1 with FSR_LIGHT=1's light.comp and interpolation (not with FG_HOLD=1 or FG_SHADOW=1),
    FG_LIGHTZ=1 with FSR_LIGHTZ=1's mask and interpolation (needs FG_LIGHT=1, FG_SIL=1 and FG_STILL=1), FG_PXLIGHT=1 with
    FSR_PXLIGHT=1's pxl_mean and pxl_apply (FG_PXBAND=1: FSR_PXBAND=1's, needs FG_PXLIGHT=1; FG_PXSPLIT=1: FSR_PXSPLIT=1's two
    passes, needs FG_PXBAND=1), FG_PLACE=1 with FSR_PLACE=1's pxl_place_mean and pxl_place; with FG_PXLIGHT=1 or FG_PLACE=1
    the stage inpaint is left out (the console's capture of the output is the picture after those passes); FG_PLACEGATE=1
    with FSR_PLACEGATE=1's need pass and gated passes (needs FG_PLACE=1; the scene then has small patches that stand still on
    screen, so that the need pass marks blocks); FG_SLIDE=1 with FSR_SLIDE=1's interpolation (needs FG_LIGHTZ=1), FG_STRADDLE=1
    with FSR_STRADDLE=1's mask and interpolation and the stage straddle (needs FG_SLIDE=1; FG_STRADDLE=2: FSR_STRADDLE=2's
    interpolation). A given fg
    manifest decides them by its "dm", "sil", "still", "shadow", "hold", "light", "lightz", "pxlight", "pxband", "pxsplit",
    "place" and "placegate" (and runs the chain with its "shade", "edgefield", "slide", "stillfield", "stillland", "lightmv"
    and "prevzh" too: chain_options),
    and the capture holds its stages; the faults of stages it does not hold are left out."""
    global FILTER, HDR
    FILTER = 'lavapipe'                                     # the captures here are lavapipe's (texture_filter)
    HDR = hdr
    out = os.environ.get('FG_TEST', 'fgtest')
    os.makedirs(out, exist_ok=True)
    if args:
        prev, cur, mv, dp = module('proto_fi', 'proto-fi.py').load_capture(args[0], args[1])
        H, W = prev.shape[:2]; RH, RW = dp.shape
        window = (640, 400)
    else:
        W, H, RW, RH = 640, 360, 384, 216
        prev, cur, mv, dp = scene(W, H, RW, RH, still=os.environ.get('FG_PLACEGATE', '') not in ('', '0'))
        window = (256, 160)
    if hdr:
        r10 = np.random.default_rng(7)
        prev, cur = to10(prev, r10), to10(cur, r10)
    game = dict(render=(RW, RH), display=(W, H))
    game.update({k: tuple(v) if isinstance(v, list) else v for k, v in json.loads(os.environ.get('FG_GAME') or '{}').items()})
    if len(args) > 2:
        M = json.load(open(args[2]))
        assert M['seq'] == 'fg' and (M['width'], M['height'], tuple(M['render'])) == (W, H, (RW, RH)), 'the fg manifest is of other sizes'
        game = {k: tuple(v) if isinstance(v, list) else v for k, v in M['game'].items()}
        dm = bool(M.get('dm', 0)); of = M.get('of', 'full'); sil = bool(M.get('sil', 0)); still = M.get('still', 0)
        still = 2 if still == 2 else bool(still)
        shadow = bool(M.get('shadow', 0)); hold = bool(M.get('hold', 0))
        light = bool(M.get('light', 0)); lightz = bool(M.get('lightz', 0)); straddle = int(M.get('straddle', 0))
        fgcap.set_pxband(bool(M.get('pxband', 0)))
    else:
        dm = os.environ.get('FG_DM', '') not in ('', '0')
        sil = os.environ.get('FG_SIL', '') not in ('', '0')
        assert dm or not sil, 'FG_SIL=1 needs FG_DM=1'
        still = os.environ.get('FG_STILL', '') not in ('', '0')
        assert dm or not still, 'FG_STILL=1 needs FG_DM=1'
        if os.environ.get('FG_STILL') == '2': still = 2; assert sil, 'FG_STILL=2 needs FG_SIL=1'
        of = os.environ.get('FG_OF') or 'full'
        assert of in ('full', 'lite', 'off'), 'FG_OF: full, lite or off'
        shadow = os.environ.get('FG_SHADOW', '') not in ('', '0')
        assert not shadow or of != 'off', 'FG_SHADOW=1 needs the optical flow (its luma pyramids)'
        hold = os.environ.get('FG_HOLD', '') not in ('', '0')
        assert not hold or (sil and still and not shadow), 'FG_HOLD=1 needs FG_SIL=1 and FG_STILL, not FG_SHADOW=1'
        light = os.environ.get('FG_LIGHT', '') not in ('', '0')
        assert not light or not (hold or shadow), 'FG_LIGHT=1 is not built with FG_HOLD=1 or FG_SHADOW=1'
        lightz = os.environ.get('FG_LIGHTZ', '') not in ('', '0')
        assert not lightz or (light and sil and still is True), 'FG_LIGHTZ=1 needs FG_LIGHT=1, FG_SIL=1 and FG_STILL=1'
        pxlight = os.environ.get('FG_PXLIGHT', '') not in ('', '0')
        pxband = os.environ.get('FG_PXBAND', '') not in ('', '0')
        assert not pxband or pxlight, 'FG_PXBAND=1 needs FG_PXLIGHT=1'
        pxsplit = os.environ.get('FG_PXSPLIT', '') not in ('', '0')
        assert not pxsplit or pxband, 'FG_PXSPLIT=1 needs FG_PXBAND=1'
        place = os.environ.get('FG_PLACE', '') not in ('', '0')
        placegate = os.environ.get('FG_PLACEGATE', '') not in ('', '0')
        assert not placegate or place, 'FG_PLACEGATE=1 needs FG_PLACE=1'
        slide = os.environ.get('FG_SLIDE', '') not in ('', '0')
        assert not slide or lightz, 'FG_SLIDE=1 needs FG_LIGHTZ=1'
        assert os.environ.get('FG_STRADDLE', '') in ('', '0', '1', '2'), 'FG_STRADDLE: 1, 2, 0 or nothing'
        straddle = int(os.environ.get('FG_STRADDLE') or 0)
        assert not straddle or slide, 'FG_STRADDLE needs FG_SLIDE=1'
        fgcap.set_pxband(pxband)
        stages = [st for st in fgcap.stages_of(of, shadow, hold, light, lightz, pxlight, place, placegate, straddle) if not ((pxlight or place) and st == 'inpaint')]
        M = manifest(W, H, RW, RH, stages, window, game, dm, of, sil, still, shadow, hold, light, lightz, pxlight, pxband, pxsplit, place, placegate,
                     slide, straddle)
        json.dump(M, open(os.path.join(out, 'manifest.json'), 'w'), indent=1)
    rec = fgcap.record({k: tuple(v) if isinstance(v, list) else v for k, v in M['game'].items()}, hdr=hdr, **record_options(M))
    more = chain_options(M)
    FAULT_WINDOW[0] = M.get('window')
    rng = np.random.default_rng(11)
    bad = []
    faults = os.environ.get('FG_FAULTS')
    faults = list(FAULTS) if faults is None else [] if faults == 'none' else faults.split(',')
    faults = [f for f in faults if of in FAULT_OF.get(f, (of,)) and (shadow or f not in SHADOW_FAULTS) and (hold or f not in HOLD_FAULTS)
              and (light or f not in LIGHT_FAULTS) and (lightz or f not in LIGHTZ_FAULTS)   # what this build can have
              and (straddle or f not in STRADDLE_FAULTS)
              and (M.get('pxlight') or f not in PXLIGHT_FAULTS) and (M.get('place') or f not in PLACE_FAULTS)
              and (M.get('placegate') or f not in PLACEGATE_FAULTS)
              and FAULTS[f][0] in set(judged_stages(M)) | {'flow'}]                # and what the capture judges
    for fault in [None] + faults:
        t = time.time()
        c = simulate((prev, cur, mv, dp), game, fault, rng, print, dm, of, sil, still, shadow, hold, light, lightz, **more)
        folder = os.path.join(out, 'capture-%s' % (fault or 'clean'))
        synthetic(c, M, folder, rec)
        lines = []
        results, gen_ok = check(folder, M, log=lines.append, hdr=hdr)
        open(os.path.join(out, 'check-%s.txt' % (fault or 'clean')), 'w').write('\n'.join(lines) + '\n')
        failed = sorted(s for s, v in results.items() if v == 'FAIL')
        want = [] if fault is None else [FAULTS[fault][0]]
        others = sorted(s for s, v in results.items() if v == 'inconclusive')
        good = failed == want and gen_ok == (fault != 'constant') and not others
        print('%-9s %-5s failed: %-18s inconclusive: %-10s (%.0f s)%s' % (fault or 'clean', 'ok' if good else 'WRONG', ','.join(failed) or '-',
                                                                        ','.join(others) or '-', time.time() - t,
                                                                        '' if good else '  see ' + os.path.join(out, 'check-%s.txt' % (fault or 'clean'))))
        if fault is None:
            print('\n'.join('    ' + l for l in lines if l.lstrip().startswith(('ok', 'FAIL', 'NOTE', '->', 'dilate', 'recon', 'gfield', 'gpyr', 'ofield', 'disocc', 'shadow', 'hold', 'lightz', 'straddle', 'light', 'interp', 'cpyr', 'inpaint', 'pxl', 'place', 'check-fi', 'gfield_model', 'second', 'constants', 'counters', 'flow', 'FSR_OF', 'luma pairs')) or 'compared' in l or 'determined' in l))
        if not good: bad.append(fault or 'clean')
    print('selftest%s%s%s%s%s%s%s %s' % (' (HDR)' if hdr else '', ' (FSR_DM=1)' if dm else '', ' (FSR_SIL=1)' if sil else '', ' (FSR_STILL=%d)' % int(still) if still else '', ' (FSR_SHADOW=1)' if shadow else '', ' (FSR_HOLD=1)' if hold else '', (' (FSR_LIGHT=1)' if light else '') + (' (FSR_LIGHTZ=1)' if lightz else '') + ('' if of == 'full' else ' (FSR_OF=%s)' % of)
                                         + ''.join(' (FSR_%s=%d)' % (k.upper(), int(M[k])) for k in ('slide', 'straddle', 'pxlight', 'pxband', 'pxsplit', 'place', 'placegate') if M.get(k)), 'ok: the clean capture passes every stage, each fault fails its stage and only that' if not bad else 'FAILED: ' + ', '.join(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    args = sys.argv[1:]
    hdr = '--hdr' in args
    args = [a for a in args if a != '--hdr']
    if args and args[0] == '--selftest': sys.exit(selftest(args[1:], hdr))
    folder = args[0] if args else '.'
    man = args[1] if len(args) > 1 else os.path.join(HERE, '..', '..', 'out', 'fsr', 'fsr_manifest.json')
    results, ok = check(folder, man, hdr=hdr)
    if json.load(open(man)).get('prevz', {}).get('capture'):    # FSR_CAP=prevz: the kept previous frame (check-prevz.py)
        sp = importlib.util.spec_from_file_location('check_prevz', os.path.join(HERE, 'check-prevz.py'))
        cp = importlib.util.module_from_spec(sp); sp.loader.exec_module(cp)
        results['prevz'] = 'ok' if cp.judge(*cp.load(folder, man))[0] else 'FAIL'
    sys.exit(0 if ok and all(v == 'ok' for v in results.values()) else 1)

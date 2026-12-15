#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Do kernels built to be cheaper compute exactly what the kernels they replace compute? The old pass and the new passes
run on lavapipe on the same inputs, and every texel they write is compared byte for byte.

  tools/fsr/check-same.py pxsplit [--fuzz N] [--big N] [--scenes DIR ...] [--neg]
  tools/fsr/check-same.py hudcoarse --scenes DIR ... [--huds N] [--neg]
  tools/fsr/check-same.py adaptive [--trace] [--scenes DIR ...]  # disabled vs stock, Ultra vs CPU decision per group
  tools/fsr/check-same.py msad [--big 1] [--scenes DIR ...] [--neg]
  tools/fsr/check-same.py nodist --scenes DIR ... [--neg]
  tools/fsr/check-same.py hcbatch [--huds N] [--neg]
  tools/fsr/check-same.py placefast [--fuzz N] [--big N] [--scenes DIR ...] [--neg]
  tools/fsr/check-same.py placegate [--fuzz N] [--big N] [--scenes DIR ...] [--neg]
  tools/fsr/check-same.py perf4 [--fuzz N] [--big N] [--big50 N] [--big55 N] [--scenes DIR ...] [--neg] [--trace]
  tools/fsr/check-same.py uimotion [--captures DIR ... --manifest M]

Subjects (the old pass -> the new passes):
  pxsplit   FSR_PXSPLIT=1: pxl_apply_band[_hud[_ov]] -> pxl_apply_rgb[_hud[_ov]] (the step rule alone) and then
            pxl_band[_hud[_ov]] (the band rule alone, its 3 x 3 grids read only where they can matter)
  hudcoarse FSR_HUDCOARSE=1: fi_interpolate_hudfall_lightz_slide -> hud_coarse (two bits a cell of 8 x 8 pixels in the
            light buffer) and then fi_interpolate_hudfall_lightz_slide_hc (the HUD tests only where a bit is set);
            both outputs (the picture and the inpainting mask) compared
  msad      FSR_PERF2=1: of_compute_optical_flow_advanced_v5 -> *_msad (ffx-msad.patch). lavapipe's waves are 8 or 16 lanes
            wide and the search reduces across 32, so both run as their test kernels with the block's sum and the
            search's minimum through LDS (*_ldsr and *_msad_ldsr, FFX_OPTICALFLOW_TEST_LDS_REDUCE): each level's vectors
            compared with each other and the stock one with check-of.py's model (which equals the console's kernel), on
            synthetic luma (texture, dark, black and white, zeros in noise, all 0; 1920 x 1080, 1000 x 604, --big 1 also
            3840 x 2160; hints from the model's chain or random) and on lab scenes through fichain's optical flow (its
            luma, pyramid and scale passes the kernels, its search the model). What lavapipe cannot show: that the console's
            v_mqsad_u32_u8 masks the operand NIR's msad_4x8 masks (a capture with zero luma bytes, check-of.py, shows it)
  nodist    FSR_PERF2=1: fi_reconstruct_previous_depth and int18's mask (PC kernel *_dm_sil_still_lightz_prevzk) ->
            their *_nd variants (ffx-nodist.patch), on int18's chain on lab scenes; every image and buffer they write. The
            console's mask (*_atlas_dm_sil_still_lightz_prevzk) and its _nd as well, on the same inputs with the pyramid as
            its atlas
  hcbatch   FSR_PERF2=1: hud_coarse -> hud_coarse_batch (HC_BATCH), on HUD layers and kept coverages made to find a wrong
            bit (as hudcoarse's --huds) at four sizes, none, and HUD everywhere; every word of the buffer
  placefast FSR_PERF3=1: pxl_place_mean[_hud] -> pxl_place_mean[_hud]_fast (the block sums in parallel, each in the old
            order) and pxl_place[_hud] -> pxl_place[_hud]_fast (an early return where the zone cannot hold, the zone's
            four texels fetched together, (6) before the lights), PLACE_FAST in pxl_place.comp. Both place images (every
            texel, filled with a pattern first) and then the output of both applies on the old block light. --fuzz cases
            at 1920 x 1080 and 1000 x 604 (six kinds in turn: field motion up to 8, 60, 250 and 700 px, the whole vector
            at the early return's bound, a followed vehicle with its depth on both sides of (6)'s bounds), SDR and HDR in
            turn (LPZ's UI word 2), with and without the HUD; --scenes through int18's chain with FSR_PLACE=1, both
            pairs on the inputs it gave the _hud pair (a 4K scene takes about 0.86 GB: one scene a process under a
            memory limit, since one process over many grows)
  placegate FSR_PLACEGATE=1: pxl_place_mean[_hud]_fast and pxl_place[_hud]_fast -> pxl_place_need[_hud] (a bitmap of the
            16 x 16 blocks the apply can read), pxl_place_mean[_hud]_gate (only those blocks; place4 and place16 filled
            first with NaN and +-65504, and in a second run with finite lights, as unmarked blocks may hold anything) and
            pxl_place[_hud]_gate (only the groups whose block is marked). The final picture of both chains compared, the
            marked blocks of the block light too, and the blocks the apply really reads at the pixels that pass (6)
            (trace kernels: pxl_place[_hud]_fast storing a mark there) against the bitmap. Also proven for every pixel
            coordinate of the sizes: light4's 2 x 2 at x lie in 16 x 16 blocks of light16's 2 x 2 at x, and x's own block is
            one of them. The inputs as placefast's (--fuzz, --big, --scenes); --neg: twelve need or gate kernels with one
            change, each must make the picture differ or leave a read block unmarked (light4's mark dropped cannot, by the
            proof), and a list without the bitmap's clear (a second case on the first's bitmap), which only adds bits and
            shows at the bitmap
  perf4     FSR_PERF4=1: the console's fi_interpolate_*_uim against *_uim_p4 on the same atlas, in both display formats
            with uncovered pixels, held and moving HUD, and light and straddle gates. Compare output and mask. --trace
            reports path coverage with an instrumented copy of the old kernel. --fuzz uses 960 x 544. --scenes also accepts lab-converted
            console captures. --neg checks faults in the tap order, gates, HUD and reuse of the game samples.
  uimotion  FSR_UIMOTION=1 (an addition, not a cheaper kernel): int26's chain against int26 + ui_pack, ui_tiles, ui_vote,
            fi_interpolate_*_uim and ui_draw, through fichain on lavapipe, with screen-fixed HUD only, where nothing may
            change: the output equal bit for bit, no tile MOVING, the ui_motion words and the draw equal to uimotion.py's
            model (tools/fsr/uiselftest.py identity). Synthetic scenes (a minimap whose inside turns and whose edge blips
            slide, money text, bars under LPZ's counter box, a fading box; panning and turning, SDR and HDR, the counter off
            and on) and --captures (FSR_SEQ=in, both frames whole, with that HUD composited; each with the counter off and
            on). The negative control: a world-anchored icon in a synthetic scene must change the output, only at its places

Inputs:
  --fuzz N    N random cases per kernel variant at 1920 x 1080 (render 1152 x 648), SDR and HDR alternately: frames of
              8-pixel blocks under a light map with hard shadows that slide between the frames, a game vector field of
              smooth motion up to several hundred pixels with steps and holes (no entry), a mask with every combination,
              FSR's picture as a blend of its two samples (or one, or noise), pxl_mean_rgb[_ov] run on the frames, a HUD
              layer with texels on both sides of its threshold and a kept coverage with LPZ's box marks (0.75). Made to
              drive every branch; the census says how many pixels each one took.
  --big N     N more fuzz cases at the console's size (3840 x 2160, render 2304 x 1296).
  --big50 N   (pxsplit, placefast, placegate, perf4) N more at an FSR_RES_PCT=50 build's size (render 1920 x 1080), after those.
  --big55 N   (perf4) N cases at 2112 x 1188 with 4K output.
  --small50 N (placefast, placegate) N more at 1000 x 604 rendered at 500 x 302, FSR_RES_PCT=50's ratio at a size the
              negative controls take (placegate's --neg pool holds the small cases; run with --small50 alone, every
              control must be caught on 50% cases).
  --chain C   (placefast, placegate) the chain --scenes run: int18 (default) or v111, v1.1.1's (int18 and FSR_PXSPLIT,
              FSR_HUDCOARSE, FSR_PLACE, FSR_STILLLAND=3, FSR_STRADDLE=2, FSR_UIMOTION=1: the place passes on the inputs the
              released chain gives them).
  --render50 or --render55 (placefast, placegate, perf4) resample scene inputs to 50% or 55% with nearest texels
              and scaled motion vectors. Use a stand-in for the kept image.
  --scenes    lab scenes (the frame generation lab's format; its reader is imported from $LAB, default
              ~/ps5-framegen-testlab): the whole chain of int18 runs on the scene (tools/fsr/fichain.py, with a synthetic
              HUD layer, its kept coverage and LPZ's counter box drawn into the previous frame) and the old and new passes
              run on the inputs the chain gave the old one.
  --huds N    hudcoarse: on each scene, the chain's own HUD and N more layers and kept coverages made to find a wrong
              bit: isolated texels on cell borders and the display's edges, texel values on both sides of the thresholds
              (bytes 5 and 6 of the layer, 127 and 128 of the coverage, LPZ's marks 191), thin lines and rectangles.
              The chain's own case runs with the bits the chain wrote (fichain's hud_coarse, as the console's list).
  --neg       negative controls: kernels with one threshold or one test changed must differ from the old pass in some
              case, or the check could not have caught that change. msad and nodist build theirs from the SDK at
              build.py's commit with the group's patches (git archive of out/ffx-sdk), nodist also runs the stock kernels
              with the distortion field not 0.

The kernels are the ones in $LSFG_FSR_DIR (default out/fsr; tools/fsr/build.py builds them). What this cannot show: that
RADV's code for the new kernels rounds as RADV's code for the old one does. The new kernels evaluate the old expressions
unchanged (only moved behind branches, or their code left out), so ACO sees the same arithmetic; see stream-measure.md
(for placefast also "Cheaper place passes (FSR_PERF3=1)": the float operations of both listings compared).
Needs numpy and lavapipe: the image ps5fg-shaders."""
import argparse, glob, json, os, subprocess, sys, tempfile, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ref, spv

F = np.float32


# ---- inputs at the pass level (fuzz)

def smooth(rng, h, w, cells, lo=0.0, hi=1.0):
    """A smooth random field (h, w): a coarse grid of cells x cells values upsampled bilinearly."""
    gh, gw = max(2, cells * h // max(h, w) + 2), max(2, cells * w // max(h, w) + 2)
    g = rng.uniform(lo, hi, (gh, gw)).astype(F)
    y = np.linspace(0, gh - 1.001, h, dtype=F); x = np.linspace(0, gw - 1.001, w, dtype=F)
    y0, x0 = y.astype(int), x.astype(int); fy, fx = (y - y0)[:, None], (x - x0)[None, :]
    a, b = g[y0][:, x0], g[y0][:, x0 + 1]; c, d = g[y0 + 1][:, x0], g[y0 + 1][:, x0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def blocks(rng, h, w, lo=30, hi=226):
    c = np.repeat(np.repeat(rng.integers(lo, hi, (h // 8 + 2, w // 8 + 2, 3)), 8, 0), 8, 1)[:h, :w].astype(F)
    return (c + np.roll(c, 1, 0) + np.roll(c, 1, 1) + np.roll(c, (1, 1), (0, 1))) / 4


def shadows(rng, h, w, n, dx=0, dy=0):
    """A light map in (0, 1]: n hard-edged ellipses of 0.15 to 0.6, moved by (dx, dy), and a smooth glow."""
    L = np.ones((h, w), F)
    yy, xx = np.mgrid[0:h, 0:w].astype(F)
    for _ in range(n):
        cx, cy = rng.uniform(0, w) + dx, rng.uniform(0, h) + dy
        ax, ay = rng.uniform(w / 20, w / 4), rng.uniform(h / 20, h / 4)
        inside = ((xx - cx) / ax) ** 2 + ((yy - cy) / ay) ** 2 < 1
        L[inside] *= rng.uniform(0.15, 0.6)
    return L


def pack(rgb, hdr):
    """(h, w, 3) float 0..1 -> the display buffer's texels: RGBA8 (alpha 255) or 2:10:10:10 words (alpha 3)."""
    if not hdr:
        o = np.full(rgb.shape[:2] + (4,), 255, np.uint8)
        o[..., :3] = np.clip(np.rint(rgb * 255), 0, 255).astype(np.uint8)
        return o
    q = np.clip(np.rint(rgb * 1023), 0, 1023).astype(np.uint32)
    return q[..., 0] | (q[..., 1] << 10) | (q[..., 2] << 20) | np.uint32(3 << 30)


def unpack(t, hdr):
    if not hdr: return t[..., :3].astype(F) / 255
    return np.stack([((t >> s) & 1023).astype(F) / 1023 for s in (0, 10, 20)], -1)


def bilerp(img, x, y):
    """img (h, w, c) sampled at display positions (texel centres at i + 0.5), clamped: what pxl_apply's BILERP does."""
    h, w = img.shape[:2]
    X = np.clip(x - 0.5, 0, w - 1.001); Y = np.clip(y - 0.5, 0, h - 1.001)
    i, j = X.astype(int), Y.astype(int); fx, fy = (X - i)[..., None], (Y - j)[..., None]
    i1, j1 = np.minimum(i + 1, w - 1), np.minimum(j + 1, h - 1)
    return (img[j, i] * (1 - fx) + img[j, i1] * fx) * (1 - fy) + (img[j1, i] * (1 - fx) + img[j1, i1] * fx) * fy


def field_words(rng, f, rw, rh, dw, dh, holes):
    """f (rh, rw, 2) display pixels -> the two R32UI words: priority in bits 21..30 (0 where holes), the vector in UV
    units as a half float in the low 16 bits."""
    pr = rng.integers(1, 1024, (rh, rw)).astype(np.uint32)
    pr[holes] = 0
    hx = (f[..., 0] / dw).astype(np.float16).view(np.uint16).astype(np.uint32)
    hy = (f[..., 1] / dh).astype(np.float16).view(np.uint16).astype(np.uint32)
    lo = rng.integers(0, 32, (rh, rw)).astype(np.uint32) << 16
    return (pr << 21) | lo | hx, (pr << 21) | lo | hy


def fuzz_case(rng, dw, dh, rw, rh, hdr, kind):
    """Inputs of pxl_apply (dict of ref resources by binding name, without pxl_mean) and a description."""
    amp = [8.0, 60.0, 250.0, 700.0][kind % 4]                    # display pixels of the field's motion
    P = 64
    tex = blocks(rng, dh + 2 * P, dw + 2 * P)
    sh = int(rng.integers(-P // 2, P // 2)), int(rng.integers(-P // 2, P // 2))
    Lc = shadows(rng, dh, dw, 6) * smooth(rng, dh, dw, 6, 0.4, 1.0)
    Lp = shadows(np.random.default_rng(rng.integers(1 << 30)), dh, dw, 6, rng.uniform(-40, 40), rng.uniform(-40, 40)) * smooth(rng, dh, dw, 6, 0.4, 1.0)
    cur = tex[P:P + dh, P:P + dw] / 255 * Lc[..., None]
    prev = tex[P + sh[1]:P + sh[1] + dh, P + sh[0]:P + sh[0] + dw] / 255 * Lp[..., None]
    # the field: smooth motion, a step (a vehicle), holes
    f = np.stack([smooth(rng, rh, rw, 5, -amp, amp), smooth(rng, rh, rw, 5, -amp, amp) * 0.6], -1)
    y0, x0 = int(rng.integers(0, rh // 2)), int(rng.integers(0, rw // 2))
    f[y0:y0 + rh // 3, x0:x0 + rw // 3] = rng.uniform(-amp / 4, amp / 4, 2)
    holes = smooth(rng, rh, rw, 40) > 0.93
    fxw, fyw = field_words(rng, f, rw, rh, dw, dh, holes)
    # the mask: blocks of every combination, mostly both frames kept
    mb = rng.choice(np.array([[255, 255]] * 6 + [[0, 255], [255, 0], [0, 0], [128, 255], [255, 128]], np.uint8), (rh // 16 + 1, rw // 16 + 1))
    mask = np.repeat(np.repeat(mb, 16, 0), 16, 1)[:rh, :rw]
    # FSR's picture: its two samples blended (t 0.5, or one of them), noise in places
    ff = np.stack([np.repeat(np.repeat(f[..., k], 1, 0), 1, 1) for k in range(2)], -1)
    ty = np.clip(((np.arange(dh) + 0.5) * rh / dh).astype(int), 0, rh - 1); tx = np.clip(((np.arange(dw) + 0.5) * rw / dw).astype(int), 0, rw - 1)
    fd = (ff[ty][:, tx].astype(np.float16).astype(F) / F([dw, dh])).astype(np.float16).astype(F) * F([dw, dh])
    yy, xx = np.mgrid[0:dh, 0:dw].astype(F) + 0.5
    ps, cs = bilerp(prev, xx + fd[..., 0], yy + fd[..., 1]), bilerp(cur, xx - fd[..., 0], yy - fd[..., 1])
    t = rng.choice(np.array([0.5, 0.5, 0.5, 0.0, 1.0, 0.3], F), (dh // 32 + 1, dw // 32 + 1))
    t = np.repeat(np.repeat(t, 32, 0), 32, 1)[:dh, :dw, None]
    out = ps * (1 - t) + cs * t
    noise = smooth(rng, dh, dw, 30) > 0.85
    out[noise] = rng.uniform(0, 1, (int(noise.sum()), 3))
    # the HUD layer: rectangles, some just below and just above the threshold (bytes 5 and 6 of 255 around 0.02)
    hud = np.zeros((dh, dw, 4), np.uint8)
    for k in range(12):
        w_, h_ = int(rng.integers(8, dw // 8)), int(rng.integers(8, dh // 8))
        x_, y_ = int(rng.integers(0, dw - w_)), int(rng.integers(0, dh - h_))
        v = [255, 6, 5, 0, 40][k % 5]
        hud[y_:y_ + h_, x_:x_ + w_, k % 4] = v
    # the kept coverage of the previous frame: another layer's, and LPZ's box marks (191) in places
    import fichain
    prevhud = np.roll(hud, (int(rng.integers(-40, 40)), int(rng.integers(-40, 40))), (0, 1))
    kept = fichain.keep_hud(prevhud)
    for _ in range(4):
        w_, h_ = int(rng.integers(8, dw // 10)), int(rng.integers(8, dh // 10))
        x_, y_ = int(rng.integers(0, dw // 2 - w_)), int(rng.integers(0, dh // 2 - h_))
        kept[y_:y_ + h_, x_:x_ + w_][rng.uniform(0, 1, (h_, w_)) < 0.7] = 191
    fmt = 'rgb10a2' if hdr else 'rgba8'
    res = dict(prev_color=ref.Img(fmt, pack(prev, hdr)), cur_color=ref.Img(fmt, pack(cur, hdr)),
               game_motion_vector_field_x=ref.Img('r32ui', fxw), game_motion_vector_field_y=ref.Img('r32ui', fyw),
               disocclusion_mask=ref.Img('rg8', mask), rw_output=ref.Img(fmt, pack(out, hdr)),
               hud_layer=ref.Img('rgba8', hud), hud_prev=ref.Img('r8', kept))
    saves = [ref.Img(fmt, pack(rng.uniform(0, 1, (h, w, 3)).astype(F), hdr)) for (x, y, w, h) in fichain.OV_RECTS]
    return res, saves, 'fuzz %dx%d %s motion %g' % (dw, dh, 'HDR' if hdr else 'SDR', amp)


def with_mean(res, saves, ov, dw, dh):
    """pxl_mean_rgb[_ov] on the case's frames, as fichain dispatches it."""
    mw, mh = dw // 4, dh // 4
    m = ref.Img('rgba16f', size=(2 * mw, mh))
    b = dict(prev_color=res['prev_color'], cur_color=res['cur_color'], rw_pxl_mean=m)
    if ov: b.update(save_ov=saves[0], save_mn=saves[1])
    ref.run('pxl_mean_rgb' + ('_ov' if ov else ''), (cdiv(mw, 8), cdiv(mh, 8), 1), b, [dw, dh, mw, mh, 4, 0])
    res['pxl_mean'] = m


def cdiv(a, b): return (a + b - 1) // b


def copy_res(res):
    out = {}
    for k, r in res.items():
        if isinstance(r, ref.Img):
            c = ref.Img.__new__(ref.Img); c.__dict__.update(r.__dict__); c.levels = [l.copy() for l in r.levels]; out[k] = c
        elif isinstance(r, ref.Buf): out[k] = ref.Buf(r.data)
        else: out[k] = r
    return out


# ---- subjects

def pxsplit_variants():
    """(old kernel, [new kernels], bindings it takes beyond the plain ones)"""
    return [('pxl_apply_band', ['pxl_apply_rgb', 'pxl_band'], ()),
            ('pxl_apply_band_hud', ['pxl_apply_rgb_hud', 'pxl_band_hud'], ('hud_layer',)),
            ('pxl_apply_band_hud_ov', ['pxl_apply_rgb_hud_ov', 'pxl_band_hud_ov'], ('hud_layer', 'hud_prev'))]


PX_BINDS = ('prev_color', 'cur_color', 'game_motion_vector_field_x', 'game_motion_vector_field_y', 'disocclusion_mask', 'pxl_mean', 'rw_output')


def run_pass(names, res, groups, push):
    """Run kernels one after another on a copy of res; -> the copy."""
    r = copy_res(res)
    for n in names:
        meta = json.load(open(os.path.join(ref.FSR_DIR, n + '.json')))
        ref.run(n, groups, {b['name']: r[b['name']] for b in meta['bindings']}, push)
    return r


def band_pixels(res, dw, dh, rw, rh):
    """Pixels where the field has an entry and exactly one of FSR's two samples lies off screen (pxl_apply's band)."""
    fx, fy = res['game_motion_vector_field_x'].data, res['game_motion_vector_field_y'].data
    x = np.arange(dw, dtype=F) + F(0.5); y = np.arange(dh, dtype=F) + F(0.5)
    tx = np.clip(np.floor(x * F(rw) / F(dw)).astype(int), 0, rw - 1); ty = np.clip(np.floor(y * F(rh) / F(dh)).astype(int), 0, rh - 1)
    wx, wy = fx[ty][:, tx], fy[ty][:, tx]
    valid = ((wx >> 21) & 1023) != 0
    f = np.stack([(wx & 0xffff).astype(np.uint16).view(np.float16).astype(F) * F(dw), (wy & 0xffff).astype(np.uint16).view(np.float16).astype(F) * F(dh)], -1)
    X = np.stack(np.meshgrid(x, y), -1)
    dims = F([dw, dh])
    offC = ((X - f) < 0).any(-1) | ((X - f) > dims).any(-1)
    offP = ((X + f) < 0).any(-1) | ((X + f) > dims).any(-1)
    return valid & (offC != offP), valid


class Tally:
    def __init__(self): self.cases = self.fails = 0; self.lines = []; self.census = {}

    def add(self, key, n):
        self.census[key] = self.census.get(key, 0) + int(n)


def compare_px(old, new, res, dw, dh, rw, rh, tally, what):
    a, b = old['rw_output'].data, new['rw_output'].data
    same = a.tobytes() == b.tobytes()
    before = res['rw_output'].data
    chg = (a != before) if a.ndim == 2 else (a != before).any(-1)
    band, valid = band_pixels(res, dw, dh, rw, rh)
    diff = (a != b) if a.ndim == 2 else (a != b).any(-1)
    tally.cases += 1; tally.fails += not same
    tally.add('pixels', dw * dh); tally.add('pixels with a field entry', valid.sum()); tally.add('band pixels', band.sum())
    tally.add('changed by the old pass, band', (chg & band).sum()); tally.add('changed by the old pass, step rule', (chg & ~band).sum())
    print('  %-58s %s  band %7d  changed: band %6d step %7d%s' % (
        what, 'same' if same else 'DIFFERENT', band.sum(), (chg & band).sum(), (chg & ~band).sum(),
        '' if same else '  (%d pixels differ, %d in the band)' % (diff.sum(), (diff & band).sum())), flush=True)
    return same


def pxsplit_fuzz(args, tally, sizes):
    import fichain
    for vi, (old, new, extra) in enumerate(pxsplit_variants()):
        for ci, (dw, dh, rw, rh) in enumerate(sizes):
            seed = 1000 * vi + ci
            rng = np.random.default_rng(seed)
            hdr = ci % 2 == 1
            res, saves, what = fuzz_case(rng, dw, dh, rw, rh, hdr, ci)
            with_mean(res, saves, 'hud_prev' in extra, dw, dh)
            keep = {k: res[k] for k in PX_BINDS + tuple(extra)}
            push, groups = [dw, dh, rw, rh, dw // 4, dh // 4], (cdiv(dw, 8), cdiv(dh, 8), 1)
            o = run_pass([old], keep, groups, push)
            n = run_pass(new, keep, groups, push)
            compare_px(o, n, keep, dw, dh, rw, rh, tally, '%s, %s (seed %d)' % (old, what, seed))


# ---- whole chains on lab scenes

INT18 = dict(dm=True, sil=True, still=True, hud_fall=True, edgefield=True, stillfield=True, light=True, lightz=True,
             slide=True, pxlight=True, pxband=True, border=True, of='lite', prevz_test='k', ovclean=True)
# v1.1.1's chain (int31b; its GPU lists are int28b's, v1.0.0): int18 and FSR_PXSPLIT, FSR_HUDCOARSE, FSR_PLACE, FSR_STILLLAND=3,
# FSR_STRADDLE=2, FSR_UIMOTION=1 (uiselftest.INT26 and the UI motion). FSR_PERF2's and FSR_PERF3's console kernels are not
# fichain's; each is proven to write what the kernel it replaces writes (msad, nodist, hcbatch, placefast)
CHAINS = dict(int18=INT18, v111=dict(INT18, pxsplit=True, hudcoarse=True, place=True, stillland=3, straddle=2, uimotion=True))


def resample_render(p, sc, pct):
    """A scene's pair with its render-size inputs resampled to pct percent of the display size:
    nearest texel, the vectors (render pixels) scaled by the size ratio. -> (pair, render size)"""
    rh, rw = p['depth'].shape
    nw, nh = sc.display[0] * pct // 100, sc.display[1] * pct // 100
    ix = np.minimum(((np.arange(nw) + 0.5) * rw / nw).astype(int), rw - 1)
    iy = np.minimum(((np.arange(nh) + 0.5) * rh / nh).astype(int), rh - 1)
    mv = p['mv'][iy][:, ix].astype(F) * np.array([nw / rw, nh / rh], F)
    return dict(p, mv=mv.astype(p['mv'].dtype), depth=np.ascontiguousarray(p['depth'][iy][:, ix])), (nw, nh)


def scene_inputs(path, labels, chain='int18', render_pct=None, adaptive=False, **extra):
    """The whole chain of int18 (chain='v111': v1.1.1's; and the chain options in extra) on a lab scene, with a synthetic HUD
    and LPZ's counter box in the previous frame; render_pct: resample the render inputs (the kept image then
    the stand-in made from them); -> {label: (kernel, groups, resources the pass was given, push)} for the labels asked,
    and a description."""
    lab = os.environ.get('LAB', os.path.expanduser('~/ps5-framegen-testlab'))
    sys.path.insert(0, lab)
    from lab import scene as S
    import fichain
    sc = S.Scene(path)
    p = sc.pair()
    dw, dh = sc.display; rw, rh = sc.render
    if render_pct: p, (rw, rh) = resample_render(p, sc, render_pct)
    hdr = p['prev'].dtype == np.uint32
    rng = np.random.default_rng(7)
    hud = np.zeros((dh, dw, 4), np.uint8)                 # a minimap frame, an icon, a faint glow below the threshold
    hud[120:600, 3000:3640, :3] = 200; hud[120:600, 3000:3640, 3] = 255; hud[132:588, 3012:3628] = 0
    hud[1800:1900, 200:700, 3] = 160; hud[1800:1900, 200:700, :3] = 230
    hud[1000:1400, 1600:2200, 3] = 5
    prevhud = np.roll(hud, (6, -10), (0, 1))
    kept = fichain.keep_hud(prevhud)
    prev = p['prev'].copy()
    sv = []
    for (x, y, w, h) in fichain.OV_RECTS[:1]:              # the counter box drawn into the previous frame, marked
        sv.append(prev[y:y + h, x:x + w].copy())
        if hdr: prev[y + 10:y + h - 10, x + 10:x + w - 10] = np.uint32(0xC0000000) | np.uint32(900 << 10)
        else: prev[y + 10:y + h - 10, x + 10:x + w - 10, :3] = (40, 220, 90)
        d = np.zeros((dh, dw), bool); d[y:y + h, x:x + w] = (prev[y:y + h, x:x + w] != sv[-1]).reshape(h, w, -1).any(-1)
        kept[d[:2 * (dh // 2), :2 * (dw // 2)].reshape(dh // 2, 2, dw // 2, 2).any((1, 3))] = 191
    (x, y, w, h) = fichain.OV_RECTS[1]
    sv.append(prev[y:y + h, x:x + w].copy())
    taps, seen = {}, []

    class Tap(fichain.Chain):
        def search_model(self, l, groups, binds, fsize):
            if l != 1 or not adaptive:
                return super().search_model(l, groups, binds, fsize)
            out = binds['rw_optical_flow']
            vectors, _ = of_search('of_compute_optical_flow_advanced_v5_adaptive_ldsr',
                                   self.res['luma_cur_1'].data, self.res['luma_prev_1'].data,
                                   self.res[out].data, dw, dh, l, options=1024)
            self._set(out, vectors.astype(np.int16))

        def dispatch(self, kernel, groups, binds, label=None, src='', push=None):
            lab_ = label or kernel
            seen.append(kernel)
            if lab_ in labels:
                res = {}
                for k, v in binds.items():
                    if isinstance(v, bytes): res[k] = v
                    elif isinstance(v, tuple): res[k] = (self.res[v[0]], v[1])
                    else: res[k] = self.res[v]
                taps[lab_] = (kernel, tuple(groups) + (1,) * (3 - len(groups)), copy_res(res), push)
            return super().dispatch(kernel, groups, binds, label, src, push)

    game = dict(render=(rw, rh), display=tuple(sc.display), **sc.camera)
    kw = dict(CHAINS[chain], **extra)
    from lab import methods as M
    M._fichain = fichain                                  # this checkout's chain, not the lab's $LAB_SISTER
    kept_img, how = M.kept_image(p, sc, game, 'standin' if render_pct else None)
    c = Tap(prev, p['cur'], p['mv'], p['depth'], game=game, log=lambda *a: None, snapshots=False, hud=hud, hud_prev=kept,
            ov_saves=tuple(sv), prevz=kept_img, **kw)
    c.run()
    if 'final_image' in labels: taps['final_image'] = c.get('output')
    fi = [k for k in seen if k.startswith('fi_interpolate')]
    return taps, '%s (%s, %s\'s chain: %d passes, %s%s, render %dx%d%s)' % (
        sc.name, 'HDR' if hdr else 'SDR', chain, len(seen), fi[-1] if fi else 'no fi_interpolate', ', ui_draw' if 'ui_draw' in seen else '',
        rw, rh, ', kept image: ' + how if how else '')


def pxsplit_scenes(args, tally):
    for path in args.scenes:
        t = time.time()
        taps, what = scene_inputs(path, ('pxl_apply',))
        kernel, groups, res, push = taps['pxl_apply']
        assert kernel == 'pxl_apply_band_hud_ov', kernel
        new = [n for o, n, _ in pxsplit_variants() if o == kernel][0]
        o = run_pass([kernel], res, groups, push)
        n = run_pass(new, res, groups, push)
        dw, dh, rw, rh = push[:4]
        compare_px(o, n, res, dw, dh, rw, rh, tally, '%s, %s (%.0f s)' % (kernel, what, time.time() - t))


def hud_variant(rng, dw, dh):
    """A HUD layer (dh, dw, 4) uint8 and a kept coverage (dh/2, dw/2) uint8 made to find a wrong bit of hud_coarse."""
    hud = np.zeros((dh, dw, 4), np.uint8)
    n = 4000
    ys, xs = rng.integers(0, dh, n), rng.integers(0, dw, n)
    hud[ys, xs, rng.integers(0, 4, n)] = rng.choice(np.array([255, 6, 5, 40, 7, 3], np.uint8), n)
    # on the cells' borders: the first column or row of a cell, the extra pixel of the cell before it
    k = 3000
    xs = 8 * rng.integers(0, dw // 8, k); ys = rng.integers(0, dh, k)
    hud[ys, xs, rng.integers(0, 4, k)] = rng.choice(np.array([255, 6, 5], np.uint8), k)
    xs = rng.integers(0, dw, k); ys = 8 * rng.integers(0, dh // 8, k)
    hud[ys, xs, rng.integers(0, 4, k)] = rng.choice(np.array([255, 6, 5], np.uint8), k)
    # the display's edges
    for _ in range(200):
        e = rng.integers(0, 4)
        y, x = (0, rng.integers(0, dw)) if e == 0 else (dh - 1, rng.integers(0, dw)) if e == 1 else (rng.integers(0, dh), 0) if e == 2 else (rng.integers(0, dh), dw - 1)
        hud[y, x, rng.integers(0, 4)] = rng.choice(np.array([255, 6], np.uint8))
    # thin lines and a few rectangles
    for _ in range(20):
        y, x = rng.integers(0, dh), rng.integers(0, dw - 400)
        hud[y, x:x + int(rng.integers(20, 400)), 3] = 200
        y, x = rng.integers(0, dh - 400), rng.integers(0, dw)
        hud[y:y + int(rng.integers(20, 400)), x, 0] = 6
    for _ in range(4):
        w_, h_ = int(rng.integers(8, dw // 10)), int(rng.integers(8, dh // 10))
        x_, y_ = int(rng.integers(0, dw - w_)), int(rng.integers(0, dh - h_))
        hud[y_:y_ + h_, x_:x_ + w_, 3] = 255
    import fichain
    kept = fichain.keep_hud(np.roll(hud[..., ::-1], (int(rng.integers(-30, 30)), int(rng.integers(-30, 30))), (0, 1)) if rng.integers(0, 2) else
                            np.zeros_like(hud))
    m = n // 2
    ys, xs = rng.integers(0, dh // 2, m), rng.integers(0, dw // 2, m)
    kept[ys, xs] = rng.choice(np.array([255, 191, 128, 127, 100], np.uint8), m)
    xs = 4 * rng.integers(0, dw // 8, m // 2); ys = rng.integers(0, dh // 2, m // 2)
    kept[ys, xs] = rng.choice(np.array([191, 128, 127], np.uint8), m // 2)
    kept[:, -1][rng.uniform(0, 1, dh // 2) < 0.05] = 255; kept[-1, :][rng.uniform(0, 1, dw // 2) < 0.05] = 255
    return hud, kept


def coarse_run(res, push, groups, hud=None, kept=None, coarse=True):
    """fi_interpolate on a copy of the tapped resources, with another HUD layer and kept coverage where given; coarse: first
    hud_coarse into a fresh copy of the light buffer (its bits' words zeroed: a word it failed to write would read "no
    HUD"), then the _hc kernel; else the old kernel. -> the copy."""
    import fichain
    r = copy_res(res)
    if hud is not None: r['r_hud_layer'] = ref.Img('rgba8', hud); r['r_hud_previous'] = ref.Img('r8', kept)
    dw, dh = push['display']; rw, rh = push['render']
    if coarse:
        base, end = fichain.hud_coarse_base(dw, dh, rw, rh), fichain.hud_coarse_end(dw, dh, rw, rh)
        words = np.frombuffer(r['r_light'].data, '<u4').copy()
        assert len(words) >= end, (len(words), end)
        words[base:end] = 0
        r['r_light'] = ref.Buf(words.tobytes())
        if push.get('rebuild', True):
            cw, ch = cdiv(dw, 8), cdiv(dh, 8)
            ref.run(push.get('coarse_kernel', 'hud_coarse'), (cdiv(cw, 16), ch, 1),
                    dict(hud_layer=r['r_hud_layer'], hud_prev=r['r_hud_previous'], rw_coarse=r['r_light']), [dw, dh, base, cdiv(cw, 16), cw, ch])
        ref.run('fi_interpolate_hudfall_lightz_slide_hc', groups, r, None)
    else:
        ref.run('fi_interpolate_hudfall_lightz_slide', groups, r, None)
    return r


def compare_fi(old, new, tally, what, hud=None):
    same = all(old[k].data.tobytes() == new[k].data.tobytes() for k in ('rw_output', 'rw_inpainting_mask'))
    a, b = old['rw_output'].data, new['rw_output'].data
    diff = (a != b) if a.ndim == 2 else (a != b).any(-1)
    m = (old['rw_inpainting_mask'].data != new['rw_inpainting_mask'].data)
    m = m if m.ndim == 2 else m.any(-1)
    tally.cases += 1; tally.fails += not same
    px = a.shape[0] * a.shape[1]
    tally.add('pixels', px)
    if hud is not None:
        hl = hud.max(-1) > 5
        tally.add('HUD texels of the layer', hl.sum())
    print('  %-70s %s%s' % (what, 'same' if same else 'DIFFERENT',
                            '' if same else '  (%d pixels of the picture differ, %d of the mask)' % (diff.sum(), m.sum())), flush=True)
    return same


def hudcoarse_scenes(args, tally):
    for si, path in enumerate(args.scenes):
        t = time.time()
        taps, what = scene_inputs(path, ('fi_interpolate',), hudcoarse=True)
        kernel, groups, res, _ = taps['fi_interpolate']
        assert kernel == 'fi_interpolate_hudfall_lightz_slide_hc', kernel
        sc = scene_dims(res)
        # the chain's own case: the bits fichain's hud_coarse wrote
        o = coarse_run(res, sc, groups, coarse=False)
        n = copy_res(res); ref.run(kernel, groups, n, None)
        compare_fi(o, n, tally, '%s, the chain\'s HUD and bits (%.0f s)' % (what, time.time() - t))
        rng = np.random.default_rng(100 + si)
        for k in range(args.huds):
            t = time.time()
            hud, kept = hud_variant(rng, *sc['display'])
            o = coarse_run(res, sc, groups, hud, kept, coarse=False)
            n = coarse_run(res, sc, groups, hud, kept, coarse=True)
            compare_fi(o, n, tally, '%s, HUD variant %d (%.0f s)' % (what.split(' ')[0], k, time.time() - t), hud)


def scene_dims(res):
    """display and render size of a tapped fi_interpolate (the output's and the game field's sizes)"""
    o, f = res['rw_output'], res['r_game_motion_vector_field_x']
    return dict(display=(o.w, o.h), render=(f.w, f.h))


# ---- negative controls: one change in a new kernel's source must be seen

NEG = {'pxsplit': [
    # (source, defines of the variant, the change: old text -> new text, what it would mean)
    ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_BAND_ONLY=1', '-DPXL_HUD=1', '-DPXL_OV=1'],
     ('live = live || (ramp(aa, B_TAU0, B_TAU1) > 0.0 && (1.0 - ramp(sd[k], B_K0 * aa, B_K1 * aa)) > 0.0);',
      'live = live || (ramp(aa, B_TAU0, B_TAU1) > 0.25 && (1.0 - ramp(sd[k], B_K0 * aa, B_K1 * aa)) > 0.0);'),
     'pxl_band_hud_ov', 'the first early exit too eager (ramp(|a|) > 0.25)'),
    ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_BAND_ONLY=1', '-DPXL_HUD=1', '-DPXL_OV=1'],
     ('ramp(max(rx[k], rq[k]), B_K0 * aa, B_K1 * aa) > 0.0);', 'ramp(max(rx[k], rq[k]), B_K0 * aa, B_K1 * aa) > 0.1);'),
     'pxl_band_hud_ov', 'the second early exit too eager (the road factor > 0.1)'),
    ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_HUD=1', '-DPXL_OV=1'],
     ('const float TAU0 = 0.10, TAU1 = 0.25;', 'const float TAU0 = 0.10, TAU1 = 0.26;'),
     'pxl_apply_rgb_hud_ov', 'the step rule\'s full weight at 0.26, not 0.25'),
    ('pxl_apply.comp', ['-DPXL_RGB=1', '-DPXL_BAND=1', '-DPXL_BAND_ONLY=1', '-DPXL_HUD=1', '-DPXL_OV=1'],
     ('if (max(max(h.a, h.r), max(h.g, h.b)) > 0.02) return;\n#endif\n#ifdef PXL_BAND_ONLY',
      'if (max(max(h.a, h.r), max(h.g, h.b)) > 0.024) return;\n#endif\n#ifdef PXL_BAND_ONLY'),
     'pxl_band_hud_ov', 'the band rule\'s HUD threshold 0.024 (byte 6 of 255, 0.0235, no longer HUD)'),
]}
NEG['hudcoarse'] = [
    ('hud_coarse.comp', [], ('return xr % s == 0 && xr > 0 ? b | (bit << (2 * (xr / s - 1))) : b;', 'return b;'),
     'hud_coarse', 'a cell\'s range without its extra pixel (8 c to 8 c + 7)'),
    ('hud_coarse.comp', [], ('if (max(v.a, max(v.r, max(v.g, v.b))) > 0.02)', 'if (max(v.a, max(v.r, max(v.g, v.b))) > 0.024)'),
     'hud_coarse', 'the layer\'s threshold 0.024 (byte 6 of 255, 0.0235, no longer HUD)'),
    ('hud_coarse.comp', [], ('last >> 1), 0).r > 0.5)', 'last >> 1), 0).r > 0.75)'),
     'hud_coarse', 'the kept coverage\'s threshold 0.75 (LPZ\'s marks, 191 of 255, no longer HUD)'),
    ('hud_coarse.comp', [], ('min(ivec2(g.x * 128 + xr, g.y * 8 + yr), last)', 'min(ivec2(g.x * 128 + xr, g.y * 8 + yr), last - 1)'),
     'hud_coarse', 'the layer\'s last column and row left out'),
]


def build_variant(src, defs, change, name, into):
    """A kernel from this directory's source with one text change, as build.py's hc group builds it (SPIR-V only: lavapipe
    runs the SPIR-V)."""
    text = open(os.path.join(HERE, src)).read()
    a, b = change
    assert text.count(a) == 1, (src, a)
    tmp = os.path.join(into, 'neg_' + src)
    open(tmp, 'w').write(text.replace(a, b))
    raw = os.path.join(into, name + '.raw.spv')
    r = subprocess.run(['glslangValidator', '-V', '--target-env', 'vulkan1.1'] + defs + [tmp, '-o', raw], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    if r.returncode: raise SystemExit('glslang: ' + r.stdout[-400:])
    meta = spv.dense(raw, os.path.join(into, name + '.spv'))
    json.dump(meta, open(os.path.join(into, name + '.json'), 'w'))


def hudcoarse_negatives(args, tally):
    """hud_coarse.comp with one change: on the first scene's fi_interpolate inputs, with HUD variants, until one differs"""
    taps, what = scene_inputs(args.scenes[0], ('fi_interpolate',), hudcoarse=True)
    kernel, groups, res, _ = taps['fi_interpolate']
    sc = scene_dims(res)
    real = ref.FSR_DIR
    with tempfile.TemporaryDirectory() as tmp:
        for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tmp, os.path.basename(f)))
        for src, defs, change, name, what_ in NEG['hudcoarse']:
            build_variant(src, defs, change, 'neg_' + name, tmp)
            print('negative control: %s (%s)' % (what_, name))
            caught = False
            rng = np.random.default_rng(3000)
            t = Tally()
            for k in range(max(args.huds, 3)):
                hud, kept = hud_variant(rng, *sc['display'])
                ref.FSR_DIR = real
                o = coarse_run(res, sc, groups, hud, kept, coarse=False)
                ref.FSR_DIR = tmp
                n = coarse_run(res, dict(sc, coarse_kernel='neg_' + name), groups, hud, kept, coarse=True)
                ref.FSR_DIR = real
                if not compare_fi(o, n, t, '%s, HUD variant %d' % (what.split(' ')[0], k)): caught = True; break
            print('  %s' % ('caught' if caught else 'NOT CAUGHT: the check would not have seen this change'))
            tally.cases += 1; tally.fails += not caught
        ref.FSR_DIR = real


def negatives(subject, tally, sizes):
    real = ref.FSR_DIR
    with tempfile.TemporaryDirectory() as tmp:
        for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tmp, os.path.basename(f)))
        for src, defs, change, name, what in NEG[subject]:
            os.unlink(os.path.join(tmp, name + '.spv')); os.unlink(os.path.join(tmp, name + '.json'))
            build_variant(src, defs, change, name, tmp)
            ref.FSR_DIR = tmp
            t = Tally()
            print('negative control: %s (%s)' % (what, name))
            caught = False
            for ci, (dw, dh, rw, rh) in enumerate(sizes):
                rng = np.random.default_rng(2000 + ci)
                res, saves, desc = fuzz_case(rng, dw, dh, rw, rh, ci % 2 == 1, ci)
                ref.FSR_DIR = real
                with_mean(res, saves, True, dw, dh)
                ref.FSR_DIR = tmp
                push, groups = [dw, dh, rw, rh, dw // 4, dh // 4], (cdiv(dw, 8), cdiv(dh, 8), 1)
                o = run_pass(['pxl_apply_band_hud_ov'], res, groups, push)
                n = run_pass(['pxl_apply_rgb_hud_ov', 'pxl_band_hud_ov'], res, groups, push)
                if not compare_px(o, n, res, dw, dh, rw, rh, t, desc): caught = True; break
            print('  %s' % ('caught' if caught else 'NOT CAUGHT: the check would not have seen this change'))
            tally.cases += 1; tally.fails += not caught
            os.unlink(os.path.join(tmp, name + '.spv')); os.unlink(os.path.join(tmp, name + '.json'))
            for ext in ('.spv', '.json'): os.symlink(os.path.join(real, name + ext), os.path.join(tmp, name + ext))
        ref.FSR_DIR = real


# ---- msad: FSR_PERF2's optical-flow search (ffx-msad.patch)

OF_OLD, OF_NEW = 'of_compute_optical_flow_advanced_v5_ldsr', 'of_compute_optical_flow_advanced_v5_msad_ldsr'


def check_of():
    import importlib.util
    s = importlib.util.spec_from_file_location('check_of', os.path.join(HERE, 'check-of.py'))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
    return m


def of_search(kernel, cur, prv, hint, W, H, level, options=None):
    """one search pass on lavapipe as the console's list runs it (fichain.Chain.optical_flow): the two luma levels, the
    vector image holding the scale pass's hint (it is read and then overwritten), cbOF of this level"""
    import fichain
    lh, lw = cur.shape
    cb = fichain.uniform_members(kernel)
    res = {'r_optical_flow_input': ref.Img('r8ui', cur.astype(np.uint8)), 'r_optical_flow_previous_input': ref.Img('r8ui', prv.astype(np.uint8)),
           'rw_optical_flow': ref.Img('rg16i', hint.astype(np.int16)), 'rw_optical_flow_scd_output': ref.Img('r32ui', size=(3, 1)),
           'cb0': fichain.pack(cb['members'], cb['bytes'], fichain.of_constants(dict(fichain.GAME, display=(W, H)), level))}
    if options is not None:
        res['r_ui'] = ref.Buf(np.array([0, 0, 1, options], '<u4').tobytes())
    ref.run(kernel, (cdiv(cdiv(lw, 4) * 16, 64), cdiv(lh, 16), 1), res)
    return res['rw_optical_flow'].data.astype(np.int32).copy(), res['rw_optical_flow_scd_output'].data.copy()


def zero_blocks(co, cur, fsize):
    """blocks whose 8 x 8 current-frame pixels (the reference words of the masked SAD) hold a zero byte: the correction runs"""
    fw, fh = fsize
    by, bx = np.mgrid[0:fh, 0:fw]; d8 = np.arange(8)
    c = co.fetch(cur, (by * 8)[..., None, None] + d8[:, None], (bx * 8)[..., None, None] + d8[None, :])
    return int((c == 0).any(axis=(2, 3)).sum())


def msad_levels(co, levels, W, H, tally, what, hints=None, kernels=(OF_OLD, OF_NEW), model=True, quiet=False):
    """levels: [(level, cur, prv, hint)]. Both kernels on each; equal to each other bit for bit, and the stock one to
    check-of.py's model (which equals the console's kernel, so the test reduction stands in for the wave reductions)."""
    _, fs = co.sizes(W, H)
    ok = True
    for l, cur, prv, hint in levels:
        o, so = of_search(kernels[0], cur, prv, hint, W, H, l)
        n, sn = of_search(kernels[1], cur, prv, hint, W, H, l)
        same = np.array_equal(o, n) and np.array_equal(so, sn)
        diff = int((o != n).any(-1).sum())
        line = '  %-58s level %d %4dx%-4d blocks %6d, with a zero byte %6d, moving %6d: %s' % (
            what, l, fs[l][0], fs[l][1], o.shape[0] * o.shape[1], zero_blocks(co, cur, fs[l]), int((o != 0).any(-1).sum()),
            'same' if same else '%d blocks DIFFERENT' % diff)
        if model:
            # the blocks the dispatch reaches: a group searches 2 x 2 blocks (16 x 16 luma pixels), and FSR's group count
            # leaves a last row of blocks out where the level's height is a multiple of 16 but its flow is not (1080 at
            # level 6: 16 rows, 3 rows of blocks); there the image keeps the hint
            lh, lw = cur.shape
            ry, rx = min(fs[l][1], 2 * cdiv(lh, 16)), min(fs[l][0], 2 * cdiv(cdiv(lw, 4) * 16, 64))
            m = hint.copy(); m[:ry, :rx] = co.search(cur.astype(np.int32), prv.astype(np.int32), hint, fs[l], l == 0)[:ry, :rx]
            md = int((o != m).any(-1).sum())
            line += ', the stock kernel %s the model%s' % ('equals' if md == 0 else 'differs from (%d blocks)' % md,
                                                       '' if (ry, rx) == (fs[l][1], fs[l][0]) else ' (%d x %d blocks dispatched)' % (rx, ry))
            if md: same = False
        if not quiet: print(line)
        tally.cases += 1; tally.fails += not same; ok = ok and same
        tally.add('blocks with a zero byte', zero_blocks(co, cur, fs[l]))
    return ok


def msad_chain_levels(co, cur0, prv0, rng=None, random_hints=False):
    """the levels as check-of.py's chain makes them (the model's filter and scale give the next level's hint), or with
    random hints up to 48 luma pixels, so the windows reach past every edge (not on the top level: the search does not
    read its image there, as fichain's chain passes no hint)"""
    h, w = cur0.shape
    _, fs = co.sizes(w, h)
    cur = [co.pyramid(cur0, l) for l in range(co.LEVELS)]; prv = [co.pyramid(prv0, l) for l in range(co.LEVELS)]
    out, hint = [], None
    for l in range(co.LEVELS - 1, -1, -1):
        fw, fh = fs[l]
        if random_hints and l < co.LEVELS - 1: hint = rng.integers(-48, 49, (fh, fw, 2)).astype(np.int32)
        elif hint is None: hint = np.zeros((fh, fw, 2), np.int32)
        out.append((l, cur[l], prv[l], hint))
        if l and not random_hints:
            hint = co.scale(co.filt(co.search(cur[l], prv[l], hint, fs[l], False)), cur[l], prv[l], fs[l - 1])
    return out


def msad_synthetic(rng, W, H, kind):
    """two luma pictures of W x H: texture moved by a vector; dark (most bytes 0, so the correction runs nearly
    everywhere); black and white; zeros scattered in noise with no motion to find; everything 0"""
    pad = 64
    if kind == 'texture':
        base = np.kron(rng.integers(0, 256, (H // 4 + pad, W // 4 + pad)), np.ones((4, 4)))[:H + 2 * pad, :W + 2 * pad]
        pic = np.clip(base * 0.75 + rng.integers(0, 64, base.shape), 0, 255)
    elif kind == 'dark':
        base = np.kron(rng.integers(0, 256, (H // 2 + pad, W // 2 + pad)), np.ones((2, 2)))[:H + 2 * pad, :W + 2 * pad]
        pic = np.clip(base - 200, 0, 255) * 4
    elif kind == 'binary':
        pic = 255 * (np.kron(rng.integers(0, 2, (H // 2 + pad, W // 2 + pad)), np.ones((2, 2)))[:H + 2 * pad, :W + 2 * pad])
    elif kind == 'speckle':
        a = rng.integers(0, 256, (H, W)) * (rng.random((H, W)) > 0.3); b = rng.integers(0, 256, (H, W)) * (rng.random((H, W)) > 0.3)
        return a.astype(np.int32), b.astype(np.int32)
    elif kind == 'zero':
        return np.zeros((H, W), np.int32), np.zeros((H, W), np.int32)
    pic = np.clip(pic, 0, 255).astype(np.int32)
    mx, my = int(rng.integers(-40, 41)), int(rng.integers(-40, 41))
    cur = pic[pad:pad + H, pad:pad + W]
    prv = pic[pad - my:pad - my + H, pad - mx:pad - mx + W]
    return cur, prv


def msad_scene_levels(path):
    """a lab scene (a console capture or a synthetic one) through the optical flow of fichain.Chain on lavapipe:
    of_prepare_luma, the luminance pyramid and the scale passes are the kernels, the search between them check-of.py's
    model; -> the inputs each level's search was given"""
    lab = os.environ.get('LAB', os.path.expanduser('~/ps5-framegen-testlab'))
    sys.path.insert(0, lab)
    from lab import scene as S
    import fichain
    sc = S.Scene(path)
    p = sc.pair()
    got = []

    class Tap(fichain.Chain):
        def search_model(self, l, groups, binds, fsize):
            hint = None if l == fichain.OF_LEVELS - 1 else self.res[binds['rw_optical_flow']].data.astype(np.int32)
            cur = self.res['luma_cur_%d' % l].data.astype(np.int32); prv = self.res['luma_prev_%d' % l].data.astype(np.int32)
            got.append((l, cur, prv, np.zeros(tuple(fsize[::-1]) + (2,), np.int32) if hint is None else hint))
            return super().search_model(l, groups, binds, fsize)

    game = dict(render=tuple(sc.render), display=tuple(sc.display), **sc.camera)
    c = Tap(p['prev'], p['cur'], p['mv'], p['depth'], game=game, log=lambda *a: None, snapshots=False, border=True, of='full')
    c.repair_border()
    c.optical_flow()
    return got, tuple(sc.display), '%s (%s)' % (sc.name, 'HDR' if p['prev'].dtype == np.uint32 else 'SDR')


NEG['msad'] = [
    # (the change in the patched ffx_opticalflow_compute_optical_flow_v5.h, what it would mean)
    (('const FfxUInt32 full = 0xffu * countbits(t);', 'const FfxUInt32 full = 0xfeu * countbits(t);'),
     'the correction\'s full byte 254, not 255'),
    (('    if (zeroAny != 0u)\n', '    if (zeroAny == 0xffffffffu)\n'),
     'the correction left out (the hardware\'s masked sum, as FSR\'s msad4 path would give it without its +1)'),
    (('if (HasZeroByte(b1) != 0u) sad = SadCorrection(a1, a2, b1, sad);', 'if (HasZeroByte(b1) != 0u) sad = SadCorrection(a0, a1, b1, sad);'),
     'the second word\'s correction on the first word\'s window'),
    (('    const FfxUInt32 z = (t >> 7) * 0xffu;', '    const FfxUInt32 z = (t >> 7) * 0xfeu;'),
     'the correction\'s mask 0xfe at the zero bytes'),
]


def sdk_tree(group, into):
    """the SDK's sources at build.py's commit with ffx-glslang.patch and the group's patches applied, as build.py applies
    them, in a folder of its own (out/ffx-sdk's working tree is whatever build.py's last run left)"""
    import build
    tree = os.path.join(into, 'sdk-' + group)
    if os.path.isdir(tree): return tree
    os.makedirs(tree)
    paths = ['Kits/FidelityFX/api/internal/gpu', 'Kits/FidelityFX/framegeneration/fsr3', 'Kits/FidelityFX/upscalers/fsr3']
    a = subprocess.run(['git', '-C', build.SDK, 'archive', build.SDK_COMMIT] + paths, stdout=subprocess.PIPE, check=True).stdout
    subprocess.run(['tar', '-x', '-C', tree], input=a, check=True)
    p = build.GROUPS[group].get('patch', ())
    for q in dict.fromkeys(('ffx-glslang.patch',) + ((p,) if isinstance(p, str) else tuple(p))):
        r = subprocess.run(['git', 'apply', os.path.join(HERE, q)], cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode: raise SystemExit('%s: %s' % (q, r.stdout[-300:]))
    return tree


def hlsl_variant(group, stem, header, change, name, into, *extra_changes):
    """a kernel of build.py's group (its pass <stem>.hlsl) with text changes in one header, compiled as build.py
    compiles that group (SPIR-V only: lavapipe runs the SPIR-V)"""
    import build
    g = build.GROUPS[group]
    kit = os.path.join(sdk_tree(group, into), 'Kits', 'FidelityFX')
    path = os.path.join(kit, g['dir'], 'include', 'gpu', header)
    text = open(path).read()
    changed = text
    for a, b in (change,) + extra_changes:
        if changed.count(a) != 1: raise SystemExit('%s: %r not found once' % (header, a))
        changed = changed.replace(a, b)
    open(path, 'w').write(changed)
    src = os.path.join(kit, g['dir'], 'internal', 'shaders', g['prefix'] + stem + '.hlsl')
    raw = os.path.join(into, name + '.raw.spv')
    cmd = [build.GLSLANG, '-D', '-V', '--source-entrypoint', 'CS', '-e', 'main', '-S', 'comp', '--target-env', 'vulkan1.1',
           '--shift-texture-binding', '0', '--shift-image-binding', '100', '--shift-uav-binding', '100',
           '--shift-cbuffer-binding', '200', '--shift-sampler-binding', '300', '--shift-ssbo-binding', '400',
           '-I' + os.path.join(kit, 'api', 'internal', 'gpu'), '-I' + os.path.join(kit, g['dir'], 'include', 'gpu')] \
        + build.COMMON + g['defs'] + [src, '-o', raw]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    open(path, 'w').write(text)
    if r.returncode: raise SystemExit('glslang: ' + r.stdout[-400:])
    json.dump(spv.dense(raw, os.path.join(into, name + '.spv')), open(os.path.join(into, name + '.json'), 'w'))


def msad_variant(change, name, into):
    """the msad test kernel (msad + test reduction, group ofml) with one text change in the patched header"""
    hlsl_variant('ofml', 'compute_optical_flow_advanced_pass_v5', os.path.join('opticalflow', 'ffx_opticalflow_compute_optical_flow_v5.h'),
                 change, name, into)


def msad_negatives(co, tally, cases):
    """each change must make the msad kernel differ from the stock one on one of the cases"""
    real = ref.FSR_DIR
    with tempfile.TemporaryDirectory() as tmp:
        for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tmp, os.path.basename(f)))
        for k, (change, what) in enumerate(NEG['msad']):
            name = 'neg%d_%s' % (k, OF_NEW)
            msad_variant(change, name, tmp)
            ref.FSR_DIR = tmp
            print('negative control: %s' % what)
            caught = False
            for W, H, levels, desc in cases:
                t = Tally()
                if not msad_levels(co, levels, W, H, t, desc, kernels=(OF_OLD, name), model=False, quiet=True):
                    caught = True; print('  caught on %s' % desc); break
            if not caught: print('  NOT CAUGHT: the check would not have seen this change')
            tally.cases += 1; tally.fails += not caught
        ref.FSR_DIR = real


def adaptive_main(args, tally, neg):
    """Test the level-1 search on lavapipe against a CPU gate and the stock LDS search."""
    co = check_of()
    def compare(cur, prv, hint, label):
        h, w = cur.shape
        y, x = np.indices(cur.shape)
        vectors = hint[y // 8, x // 8]
        predicted = co.fetch(prv, y + vectors[..., 1], x + vectors[..., 0])
        ny, nx = h // 16, w // 16
        error = np.abs(cur.astype(np.int32) - predicted)[:ny * 16, :nx * 16]
        skip = (error.reshape(ny, 16, nx, 4, 4).sum(axis=4) <= 16).all(axis=(1, 3))
        keep = np.zeros(hint.shape[:2], bool)
        keep[:ny * 2, :nx * 2] = skip.repeat(2, 0).repeat(2, 1)
        inputs = cur, prv, hint, 2 * w, 2 * h, 1
        stock, scd = of_search(OF_OLD, *inputs)
        speed = np.abs(vectors[:ny*16, :nx*16:4]).max(axis=2)
        limits = np.where(speed <= 4, 24, 16).reshape(ny, 16, nx, 4)
        plus = (error.reshape(ny, 16, nx, 4, 4).sum(axis=4) <= limits).all(axis=(1, 3))
        plus_keep = np.zeros_like(keep)
        plus_keep[:ny*2, :nx*2] = plus.repeat(2, 0).repeat(2, 1)
        if label == 'one bad tap': assert plus.sum() > skip.sum()
        for opts in (1023, 1024, 1024 | 511, 2048, 3072, 4096, 5120, 7168):
            actual, result = of_search('of_compute_optical_flow_advanced_v5_adaptive_ldsr', *inputs, options=opts)
            expected = np.where((plus_keep if opts & 4096 else keep)[..., None], hint, stock) if opts & 1024 else stock
            if opts & 2048: expected = hint
            mismatch = np.count_nonzero((actual != expected).any(axis=2))
            if mismatch: print(label, opts, mismatch, 'wrong vectors')
            tally.cases += 1
            tally.fails += int(mismatch != 0 or not np.array_equal(result, scd))
        changed = np.count_nonzero(keep & (stock != hint).any(axis=2))
        print('%s: %d / %d groups skip refinement, %d vectors differ from stock' %
              (label, skip.sum(), cdiv(w, 16) * cdiv(h, 16), changed))
        tally.add('skipped groups', int(skip.sum()))
        return int(skip.sum()), changed

    # A shift of four luma codes is just inside the gate. A single extra
    # code must reject its entire group. The last half row is always refined.
    cur = np.tile(np.arange(64, dtype=np.int32), (40, 1))
    prv = cur + 4
    hint = np.zeros((5, 8, 2), np.int32)
    count, changed = compare(cur, prv, hint, 'at threshold')
    assert count == 8 and changed
    prv[15, 15] += 1
    assert compare(cur, prv, hint, 'one bad tap')[0] == 7
    hint[..., 0] = -4
    assert compare(cur, prv + 4, hint, 'moving prediction')[0] > 0
    assert compare(cur, prv + 80, hint, 'scene mismatch')[0] == 0
    for path in args.scenes:
        levels, _, what = msad_scene_levels(path)
        _, cur, prv, hint = next(level for level in levels if level[0] == 1)
        compare(cur, prv, hint, what)
        if args.trace:
            # Image differences are expected. Compare the final displayed RGB codes
            # after inpainting and HUD compositing, with both Slim light passes off.
            def image(adaptive):
                taps, _ = scene_inputs(path, ('final_image',), adaptive=adaptive, pxlight=False, pxband=False,
                                       hudcoarse=True, straddle=2, uimotion=True, stillland=3)
                pic = taps['final_image']
                return unpack(pic, pic.dtype == np.uint32)
            base = image(False)
            delta = np.max(np.abs(base - image(True)), axis=-1)
            assert np.isfinite(delta).all()
            print('  RGB changed %.3f%%, >1%% of code range %.4f%%, peak %.4f' %
                  (100 * (delta > 0).mean(), 100 * (delta > 0.01).mean(), delta.max()))


def msad_main(args, tally, neg):
    co = check_of()
    rng = np.random.default_rng(11)
    cases = []
    print('synthetic luma pictures (kernels from %s):' % ref.FSR_DIR)
    sizes = [(1920, 1080), (1000, 604)] + [(3840, 2160)] * (args.big > 0)
    for W, H in sizes:
        for kind in ('texture', 'dark', 'binary', 'speckle', 'zero'):
            cur, prv = msad_synthetic(rng, W, H, kind)
            for hints in ('chain', 'random'):
                if kind == 'zero' and hints == 'random': continue
                levels = msad_chain_levels(co, cur, prv, rng, hints == 'random')
                desc = '%s %dx%d, %s hints' % (kind, W, H, hints)
                msad_levels(co, levels, W, H, tally, desc)
                if W == 1000 and hints == 'chain': cases.append((W, H, levels, desc))
    for path in args.scenes:
        t = time.time()
        levels, (W, H), what = msad_scene_levels(path)
        print('%s, the luma and hints of fichain\'s optical flow (%.0f s):' % (what, time.time() - t))
        msad_levels(co, levels, W, H, tally, what)
    if args.neg: msad_negatives(co, neg, cases)


# ---- nodist: FSR_PERF2's distortion field read as the 0 LPZ binds (ffx-nodist.patch)

# fichain's pass label, the pass's file stem, build.py's PC group of the _nd kernel
ND_PASSES = (('fi_reconstruct_previous_depth', 'reconstruct_previous_depth_pass', 'find'),
             ('fi_disocclusion_mask', 'disocclusion_mask_pass', 'fisilstilllzpzknd'))
ND_HEADER = os.path.join('frameinterpolation', 'ffx_frameinterpolation_callbacks_hlsl.h')
NEG['nodist'] = [
    (('        return FfxFloat32x2(0.0f, 0.0f);\n#else', '        return FfxFloat32x2(0.0f, 0.002f);\n#else'),
     'the field read as (0, 0.002): one or two render pixels down'),
    (('        return FfxFloat32x2(0.0f, 0.0f);\n#else', '        return FfxFloat32x2(-0.001f, 0.0f);\n#else'),
     'the field read as (-0.001, 0): one or two render pixels left (the int() of a negative offset rounds towards 0)'),
]


def written(res):
    return {k: (v.data if isinstance(v, ref.Buf) else v.data.tobytes()) for k, v in res.items() if k.startswith('rw_')}


def nodist_compare(kernel, res, groups, new, what, tally):
    o = copy_res(res); ref.run(kernel, groups, o, None)
    n = copy_res(res); ref.run(new, groups, n, None)
    wo, wn = written(o), written(n)
    bad = [k for k in wo if wo[k] != wn[k]]
    tally.cases += 1; tally.fails += bool(bad)
    for k in wo:
        a = o[k]
        if not isinstance(a, ref.Buf): tally.add('texels written (%s)' % k, a.w * a.h)
    print('  %-90s %s' % (what, 'same' if not bad else 'DIFFERENT: ' + ', '.join(bad)), flush=True)
    return not bad, o


def console_atlas(kernel):
    """the console's *_atlas kernel for fichain's, when it differs and both it and its _nd are built"""
    import fgcap
    ak = fgcap.console_kernel(kernel)
    ok = ak != kernel and all(os.path.exists(os.path.join(ref.FSR_DIR, k + '.json')) for k in (ak, ak + '_nd'))
    return ak if ok else None


def atlas_res(res):
    """the tapped resources with the mip chain of r_inpainting_pyramid laid out as ffx-atlas.patch's atlas
    (check-atlas.py's layout, which equals the chain bit for bit on lavapipe)"""
    import importlib.util
    sp = importlib.util.spec_from_file_location('check_atlas', os.path.join(HERE, 'check-atlas.py'))
    ca = importlib.util.module_from_spec(sp); sp.loader.exec_module(ca)
    pyr = res['r_inpainting_pyramid']
    (aw, ah), rects = ca.layout(2 * pyr.w, 2 * pyr.h)
    atlas = np.zeros((ah, aw, pyr.levels[0].shape[2]), pyr.levels[0].dtype)
    for l, (x, y, w, h) in enumerate(rects[:pyr.mips]): atlas[y:y + h, x:x + w] = pyr.levels[l]
    r = copy_res(res); r['r_inpainting_pyramid'] = ref.Img(pyr.fmt, atlas)
    return r


def nodist_main(args, tally, neg):
    if not args.scenes: raise SystemExit('nodist: --scenes')
    real = ref.FSR_DIR
    first = None
    for path in args.scenes:
        t = time.time()
        taps, what = scene_inputs(path, tuple(p[0] for p in ND_PASSES))
        print('%s, int18\'s chain (%.0f s):' % (what, time.time() - t))
        for label, stem, group in ND_PASSES:
            kernel, groups, res, _ = taps[label]
            d = res['r_input_distortion_field']
            assert not d.data.any(), 'the chain\'s distortion field is not 0'
            ok, o = nodist_compare(kernel, res, groups, kernel + '_nd', '%s -> %s_nd' % (kernel, kernel), tally)
            if first is None or label not in first: first = dict(first or {}, **{label: (kernel, groups, res, stem, group, o)})
            ak = console_atlas(kernel)
            if ak:                                         # the console's kernel pair: the same inputs, the pyramid as its atlas
                nodist_compare(ak, atlas_res(res), groups, ak + '_nd', '%s -> %s_nd' % (ak, ak), tally)
        # the same with the field not 0 must differ: the stock kernel given 1 / 255 in x (9 render pixels at 2304)
        for label, (kernel, groups, res, stem, group, o) in list(first.items()) if path == args.scenes[0] else []:
            r = copy_res(res); r['r_input_distortion_field'] = ref.Img('rg8', np.array([[[1, 0]]], np.uint8))
            ref.run(kernel, groups, r, None)
            caught = written(r) != written(o)
            print('  control: %s with the field at (1/255, 0) %s' % (kernel, 'differs' if caught else 'is THE SAME: the check could not see an offset'))
            neg.cases += 1; neg.fails += not caught
    if args.neg:
        with tempfile.TemporaryDirectory() as tmp:
            for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tmp, os.path.basename(f)))
            for k, (change, why) in enumerate(NEG['nodist']):
                for label, (kernel, groups, res, stem, group, o) in first.items():
                    name = 'neg%d_%s_nd' % (k, kernel)
                    hlsl_variant(group, stem, ND_HEADER, change, name, tmp)
                    ref.FSR_DIR = tmp
                    r = copy_res(res); ref.run(name, groups, r, None)
                    ref.FSR_DIR = real
                    caught = written(r) != written(o)
                    print('negative control: %s, %s: %s' % (why, kernel, 'caught' if caught else 'NOT CAUGHT: the check would not have seen this change'))
                    neg.cases += 1; neg.fails += not caught


# ---- hcbatch: FSR_PERF2's hud_coarse with its fetches batched (hud_coarse.comp's HC_BATCH)

NEG['hcbatch'] = [
    ('hud_coarse.comp', ['-DHC_BATCH=1'], ('if (k < 129u * 9u && max(', 'if (k < 128u * 9u && max('),
     'hud_coarse_batch', 'the layer\'s last nine texels of a span not compared'),
    ('hud_coarse.comp', ['-DHC_BATCH=1'], ('if (k < 65u * 5u && c[i] > 0.5)', 'if (k < 65u * 5u && c[i] > 0.75)'),
     'hud_coarse_batch', 'the kept coverage\'s threshold 0.75 (LPZ\'s marks, 191 of 255, no longer HUD)'),
    ('hud_coarse.comp', ['-DHC_BATCH=1'], ('c[i] = texelFetch(hud_prev, min(ivec2(g.x * 64 + int(k % 65u)', 'c[i] = texelFetch(hud_prev, min(ivec2(g.x * 64 + int(k % 64u)'),
     'hud_coarse_batch', 'the coverage\'s span read as 64 texels a row, not 65'),
]


def hcbatch_run(kernel, hud, kept, base=37):
    dh, dw = hud.shape[:2]
    cw, ch = cdiv(dw, 8), cdiv(dh, 8); pitch = cdiv(cw, 16)
    buf = ref.Buf(np.full(base + ch * pitch + 5, 0xa5a5a5a5, '<u4').tobytes())     # a word not written keeps the pattern
    ref.run(kernel, (pitch, ch, 1), dict(hud_layer=ref.Img('rgba8', hud), hud_prev=ref.Img('r8', kept), rw_coarse=buf),
            [dw, dh, base, pitch, cw, ch])
    return np.frombuffer(buf.data, '<u4')


def hcbatch_cases(args):
    rng = np.random.default_rng(31)
    for dw, dh in [(3840, 2160)] * max(1, args.huds) + [(1920, 1080), (1000, 604), (1928, 1090)]:
        hud, kept = hud_variant(rng, dw, dh)
        yield '%dx%d, a HUD made to find a wrong bit' % (dw, dh), hud, kept
    for dw, dh in ((3840, 2160), (1000, 604)):
        yield '%dx%d, no HUD' % (dw, dh), np.zeros((dh, dw, 4), np.uint8), np.zeros((dh // 2, dw // 2), np.uint8)
        yield '%dx%d, HUD everywhere' % (dw, dh), np.full((dh, dw, 4), 255, np.uint8), np.full((dh // 2, dw // 2), 255, np.uint8)


def hcbatch_main(args, tally, neg):
    cases = []
    print('hud_coarse -> hud_coarse_batch (kernels from %s):' % ref.FSR_DIR)
    for what, hud, kept in hcbatch_cases(args):
        o, n = hcbatch_run('hud_coarse', hud, kept), hcbatch_run('hud_coarse_batch', hud, kept)
        same = np.array_equal(o, n)
        tally.cases += 1; tally.fails += not same
        tally.add('words', len(o)); tally.add('cells with bit 0', int(sum(bin(int(w) & 0x55555555).count('1') for w in o if w != 0xa5a5a5a5)))
        tally.add('cells with bit 1', int(sum(bin(int(w) & 0xaaaaaaaa).count('1') for w in o if w != 0xa5a5a5a5)))
        print('  %-60s %s' % (what, 'same' if same else 'DIFFERENT in %d words' % int((o != n).sum())), flush=True)
        if 'wrong bit' in what and len(cases) < 3: cases.append((what, hud, kept, o))
    if args.neg:
        real = ref.FSR_DIR
        with tempfile.TemporaryDirectory() as tmp:
            for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tmp, os.path.basename(f)))
            for src, defs, change, name, why in NEG['hcbatch']:
                build_variant(src, defs, change, 'neg_' + name, tmp)
                ref.FSR_DIR = tmp
                caught = any(not np.array_equal(hcbatch_run('neg_' + name, hud, kept), o) for _, hud, kept, o in cases)
                ref.FSR_DIR = real
                print('negative control: %s: %s' % (why, 'caught' if caught else 'NOT CAUGHT: the check would not have seen this change'))
                neg.cases += 1; neg.fails += not caught


# ---- placefast: FSR_PERF3's place passes (pxl_place.comp's PLACE_FAST)

# (old block light, new block light, old apply, new apply, with the HUD layer and the kept coverage)
PLACE_PAIRS = [('pxl_place_mean', 'pxl_place_mean_fast', 'pxl_place', 'pxl_place_fast', False),
               ('pxl_place_mean_hud', 'pxl_place_mean_hud_fast', 'pxl_place_hud', 'pxl_place_hud_fast', True)]
PLACE_KINDS = ('motion 8', 'motion 60', 'motion 250', 'motion 700', 'at the bound', 'a followed vehicle')
PLACE_APART, PLACE_STILL, PLACE_BOUND = 8.0, 0.15, 1.25          # pxl_place.comp's APART, STILL and ZONE_BOUND


def place_case(rng, dw, dh, rw, rh, hdr, kind):
    """Inputs of pxl_place_mean[_hud] and pxl_place[_hud] (ref resources by binding name) and a description. The kinds
    (PLACE_KINDS): smooth motion of the game field (half vectors up to 8, 60, 250, 700 display px) with steps and holes; the
    whole vector's |v| max(rs) around APART / (1 + STILL), where the zone can just hold, and ZONE_BOUND's margin (the still
    patches' vectors anti-parallel and up to STILL |v| long); a followed vehicle (the road moving down the screen, the
    vehicle and its shadow standing still, its depth on either side of (6)'s bounds). Everywhere: still patches in the
    dilated vectors (some at FSTILL's ratio and the 8-render-px floor of pxl_place_mean), lights that differ between the
    frames by about the rule's thresholds, the mask in every combination, a HUD layer and a kept coverage."""
    import fichain
    sx, sy = rw / dw, rh / dh
    mr = max(sx, sy)
    P = 64
    tex = blocks(rng, dh + 2 * P, dw + 2 * P)
    sh = int(rng.integers(-P // 2, P // 2)), int(rng.integers(-P // 2, P // 2))
    # the game field's half vector (display px) and the dilated vectors' whole one (display px), on the render grid
    if kind < 4:
        amp = [8.0, 60.0, 250.0, 700.0][kind]
        f = np.stack([smooth(rng, rh, rw, 5, -amp, amp), smooth(rng, rh, rw, 5, -amp, amp) * 0.6], -1)
        y0, x0 = int(rng.integers(0, rh // 2)), int(rng.integers(0, rw // 2))
        f[y0:y0 + rh // 3, x0:x0 + rw // 3] = rng.uniform(-amp / 4, amp / 4, 2)
    elif kind == 4:
        ang = smooth(rng, rh, rw, 3, 0.0, 2 * np.pi)
        mag = PLACE_APART / (1 + PLACE_STILL) / mr * smooth(rng, rh, rw, 6, 0.85, 1.2) / 2
        f = np.stack([mag * np.cos(ang), mag * np.sin(ang)], -1)
    else:
        f = np.stack([smooth(rng, rh, rw, 3, -8.0, 8.0), smooth(rng, rh, rw, 3, 20.0, 120.0)], -1)
    holes = smooth(rng, rh, rw, 40) > 0.93
    dv = 2 * f.copy()
    depth = smooth(rng, rh, rw, 6, 0.01, 0.2)
    still = np.zeros((rh, rw), bool)
    for k in range(10 if kind != 5 else 3):                       # still patches: vehicles, characters
        w_, h_ = int(rng.integers(rw // 30, rw // 5)), int(rng.integers(rh // 30, rh // 5))
        x_, y_ = int(rng.integers(0, rw - w_)), int(rng.integers(0, rh - h_))
        if kind == 5: x_, y_ = int(rw * rng.uniform(0.25, 0.6)), int(rh * rng.uniform(0.35, 0.6))
        sl = (slice(y_, y_ + h_), slice(x_, x_ + w_))
        c = [rng.uniform(0, PLACE_STILL), PLACE_STILL * 0.999, PLACE_STILL * 1.001, 0.0][k % 4]
        if kind == 4: c = rng.uniform(0.12, PLACE_STILL)
        dv[sl] = -c * 2 * f[sl] if k % 2 == 0 else c * 2 * f[sl] * rng.uniform(-1, 1, 2)
        if k % 5 == 4: dv[sl] = rng.uniform(-1, 1, 2) * 8.0 / np.array([sx, sy]) * rng.uniform(0.9, 1.1)   # about the 8-px floor
        depth[sl] *= np.exp(rng.choice([-0.5, 0.0, 0.1, 0.2, 0.25, 0.3, 0.5]))   # (6): farther, equal, inside and beyond its bounds
        still[sl] = True
    # the frames: a texture moving with the field, under lights that move with it, stand still, or step between the frames
    Lc = shadows(rng, dh, dw, 6) * smooth(rng, dh, dw, 6, 0.4, 1.0)
    Lp = Lc * np.exp(smooth(rng, dh, dw, 4, -0.45, 0.45)) if kind >= 4 else \
        shadows(np.random.default_rng(rng.integers(1 << 30)), dh, dw, 6, rng.uniform(-40, 40), rng.uniform(-40, 40)) * smooth(rng, dh, dw, 6, 0.4, 1.0)
    cur = tex[P:P + dh, P:P + dw] / 255 * Lc[..., None]
    prev = tex[P + sh[1]:P + sh[1] + dh, P + sh[0]:P + sh[0] + dw] / 255 * Lp[..., None]
    ty = np.clip(((np.arange(dh) + 0.5) * rh / dh).astype(int), 0, rh - 1); tx = np.clip(((np.arange(dw) + 0.5) * rw / dw).astype(int), 0, rw - 1)
    fd = (f[ty][:, tx].astype(np.float16).astype(F) / F([dw, dh])).astype(np.float16).astype(F) * F([dw, dh])
    Y, X = np.mgrid[0:dh, 0:dw].astype(F) + 0.5
    ps, cs = bilerp(prev, X + fd[..., 0], Y + fd[..., 1]), bilerp(cur, X - fd[..., 0], Y - fd[..., 1])
    t = rng.choice(np.array([0.5, 0.5, 0.0, 1.0, 0.3], F), (dh // 32 + 1, dw // 32 + 1))
    t = np.repeat(np.repeat(t, 32, 0), 32, 1)[:dh, :dw, None]
    out = ps * (1 - t) + cs * t
    pick = rng.choice(np.array([0, 0, 1, 2]), (dh // 64 + 1, dw // 64 + 1))       # FSR's picture, or one frame here (5)
    pick = np.repeat(np.repeat(pick, 64, 0), 64, 1)[:dh, :dw, None]
    out = np.where(pick == 1, prev, np.where(pick == 2, cur, out))
    noise = smooth(rng, dh, dw, 30) > 0.9
    out[noise] = rng.uniform(0, 1, (int(noise.sum()), 3))
    fxw, fyw = field_words(rng, f, rw, rh, dw, dh, holes)
    mb = rng.choice(np.array([[255, 255]] * 4 + [[0, 255], [255, 0], [0, 0], [128, 255], [255, 128]], np.uint8), (rh // 16 + 1, rw // 16 + 1))
    mask = np.repeat(np.repeat(mb, 16, 0), 16, 1)[:rh, :rw]
    dvu = (dv / F([dw, dh])).astype(np.float16)                              # RG16F, the whole vector in UV
    # the HUD layer (bytes 5 and 6 of 255 around its threshold) and the kept coverage with LPZ's box marks
    hud = np.zeros((dh, dw, 4), np.uint8)
    for k in range(10):
        w_, h_ = int(rng.integers(8, dw // 8)), int(rng.integers(8, dh // 8))
        x_, y_ = int(rng.integers(0, dw - w_)), int(rng.integers(0, dh - h_))
        hud[y_:y_ + h_, x_:x_ + w_, k % 4] = [255, 6, 5, 0, 40][k % 5]
    kept = fichain.keep_hud(np.roll(hud, (int(rng.integers(-40, 40)), int(rng.integers(-40, 40))), (0, 1)))
    for _ in range(4):
        w_, h_ = int(rng.integers(8, dw // 10)), int(rng.integers(8, dh // 10))
        x_, y_ = int(rng.integers(0, dw // 2 - w_)), int(rng.integers(0, dh // 2 - h_))
        kept[y_:y_ + h_, x_:x_ + w_][rng.uniform(0, 1, (h_, w_)) < 0.7] = 191
    fmt = 'rgb10a2' if hdr else 'rgba8'
    res = dict(prev_color=ref.Img(fmt, pack(prev, hdr)), cur_color=ref.Img(fmt, pack(cur, hdr)), output=ref.Img(fmt, pack(out, hdr)),
               dilated_motion_vectors=ref.Img('rg16f', dvu), game_motion_vector_field_x=ref.Img('r32ui', fxw),
               game_motion_vector_field_y=ref.Img('r32ui', fyw), disocclusion_mask=ref.Img('rg8', mask),
               dilated_depth=ref.Img('r32f', depth.astype(F)), hud_layer=ref.Img('rgba8', hud), hud_prev=ref.Img('r8', kept),
               ui=ref.Buf(np.array([0, 0, 1 if hdr else 0, 0], '<u4').tobytes()))
    return res, 'fuzz %dx%d (render %dx%d) %s %s' % (dw, dh, rw, rh, 'HDR' if hdr else 'SDR', PLACE_KINDS[kind])


def place_push(dw, dh, rw, rh):
    return [dw, dh, rw, rh, cdiv(dw, 4), cdiv(dh, 4)]


def place_mean_run(kernel, res, dims):
    """pxl_place_mean[_hud][_fast] on res (bindings by fichain's resource names): -> (place4, place16), each first filled with a
    pattern no kernel writes, so a texel left unwritten shows"""
    dw, dh, rw, rh = dims
    p4 = ref.Img('rgba16f', np.full((cdiv(dh, 4), cdiv(dw, 4), 4), 0x7d5a, '<u2').view('<f2'))
    p16 = ref.Img('rgba16f', np.full((cdiv(dh, 16), cdiv(dw, 16), 4), 0x7d5a, '<u2').view('<f2'))
    b = dict(prev_color=res['prev_color'], cur_color=res['cur_color'], r_output=res['output'],
             dilated_motion_vectors=res['dilated_motion_vectors'], rw_place4=p4, rw_place16=p16, ui=res['ui'])
    if 'hud' in kernel: b['hud_prev'] = res['hud_prev']
    ref.run(kernel, (cdiv(dw, 16), cdiv(dh, 16), 1), b, place_push(dw, dh, rw, rh))
    return p4, p16


def place_apply_run(kernel, res, dims, p4, p16):
    """pxl_place[_hud][_fast] on a copy of the output: -> the output's texels"""
    dw, dh, rw, rh = dims
    o = ref.Img(res['output'].fmt, res['output'].levels[0].copy())
    b = dict(game_motion_vector_field_x=res['game_motion_vector_field_x'], game_motion_vector_field_y=res['game_motion_vector_field_y'],
             disocclusion_mask=res['disocclusion_mask'], dilated_motion_vectors=res['dilated_motion_vectors'], place4=p4, place16=p16,
             rw_output=o, dilated_depth=res['dilated_depth'], ui=res['ui'])
    if 'hud' in kernel: b['hud_layer'] = res['hud_layer']
    ref.run(kernel, (cdiv(dw, 8), cdiv(dh, 8), 1), b, place_push(dw, dh, rw, rh))
    return o.data


def place_census(res, dims, before, after, tally):
    """what the old apply did: pixels it changed, and of those the ones whose |v| max(rs) lies in ZONE_BOUND's margin, where an
    early return with a bound of 1 (or anything under 1 + STILL) would have left them as they were"""
    dw, dh, rw, rh = dims
    fx, fy = res['game_motion_vector_field_x'].data, res['game_motion_vector_field_y'].data
    tx = np.clip(np.floor((np.arange(dw, dtype=F) + F(0.5)) * F(rw / dw)).astype(int), 0, rw - 1)
    ty = np.clip(np.floor((np.arange(dh, dtype=F) + F(0.5)) * F(rh / dh)).astype(int), 0, rh - 1)
    wx, wy = fx[ty][:, tx], fy[ty][:, tx]
    valid = ((wx >> 21) & 1023) != 0
    hx = (wx & 0xffff).astype(np.uint16).view(np.float16).astype(F) * F(dw)
    hy = (wy & 0xffff).astype(np.uint16).view(np.float16).astype(F) * F(dh)
    vb = 2 * np.hypot(hx, hy) * max(rw / dw, rh / dh)
    chg = (before != after) if before.ndim == 2 else (before != after).any(-1)
    tally.add('pixels', dw * dh); tally.add('pixels with a field entry', valid.sum())
    tally.add('left by the bound (|v| max(rs) 1.25 <= 8)', (valid & (vb * PLACE_BOUND <= PLACE_APART)).sum())
    tally.add('relit by the old pass', chg.sum())
    m = chg & (vb <= PLACE_APART)
    tally.add('relit with |v| max(rs) in (8 / 1.15, 8]', m.sum())
    return chg.sum(), m.sum()


def place_compare(pair, res, dims, tally, what, keep=None):
    """the old and the new block light, then the old and the new apply on the old block light; every texel compared"""
    mo, mn, ao, an, _ = pair
    t = time.time()
    o4, o16 = place_mean_run(mo, res, dims)
    n4, n16 = place_mean_run(mn, res, dims)
    same_mean = o4.data.tobytes() == n4.data.tobytes() and o16.data.tobytes() == n16.data.tobytes()
    before = res['output'].data
    oo = place_apply_run(ao, res, dims, o4, o16)
    on = place_apply_run(an, res, dims, o4, o16)
    same_apply = oo.tobytes() == on.tobytes()
    tally.cases += 2; tally.fails += (not same_mean) + (not same_apply)
    n, nb = place_census(res, dims, before, oo, tally)
    tally.add('block texels (4 x 4 and 16 x 16)', o4.w * o4.h + o16.w * o16.h)
    print('  %-66s mean %s, apply %s  relit %7d (%d in the bound\'s margin)  %.0f s' % (
        what, 'same' if same_mean else 'DIFFERENT (%d / %d texels)' % ((o4.data != n4.data).any(-1).sum(), (o16.data != n16.data).any(-1).sum()),
        'same' if same_apply else 'DIFFERENT (%d pixels)' % int(((oo != on) if oo.ndim == 2 else (oo != on).any(-1)).sum()), n, nb, time.time() - t), flush=True)
    if keep is not None: keep.append((pair, res, dims, what, o4.data.tobytes() + o16.data.tobytes(), oo.tobytes(), (o4, o16)))
    return same_mean and same_apply


def place_sizes(args):
    """args.fuzz cases at 1920x1080 and 1000x604 (two of each in turn), then args.big at 3840x2160, args.big50 at 3840x2160
    rendered at 50%, then args.small50 at 1000x604 rendered at 50% (500 x 302: FSR_RES_PCT=50's ratio at a size the
    negative controls take)"""
    small = [(1920, 1080, 1152, 648), (1000, 604, 600, 362)]
    return [small[(i // 2) % 2] for i in range(args.fuzz)] + [(3840, 2160, 2304, 1296)] * args.big + [(3840, 2160, 1920, 1080)] * args.big50 + \
        [(1000, 604, 500, 302)] * args.small50


def placefast_main(args, tally, neg):
    keep = []
    if args.fuzz or args.big or args.big50 or args.small50:
        print('fuzz (kernels from %s):' % ref.FSR_DIR)
        for pi, pair in enumerate(PLACE_PAIRS):
            for ci, (dw, dh, rw, rh) in enumerate(place_sizes(args)):
                kind, hdr = ci % len(PLACE_KINDS), (ci // len(PLACE_KINDS) + ci) % 2 == 1
                seed = 5000 + 100 * pi + ci
                res, what = place_case(np.random.default_rng(seed), dw, dh, rw, rh, hdr, kind)
                place_compare(pair, res, (dw, dh, rw, rh), tally, '%s, %s (seed %d)' % (pair[2], what, seed), keep if dw < 1200 else None)
                del res
    for path in args.scenes:
        t = time.time()
        taps, what = scene_inputs(path, ('pxl_place_mean', 'pxl_place'), chain=args.chain, render_pct=args.render_pct, place=True)
        km, _, rm, pm = taps['pxl_place_mean']; ka, _, ra, pa = taps['pxl_place']
        pair = [p for p in PLACE_PAIRS if p[0] == km][0]
        assert pair[2] == ka and pm == pa, (km, ka, pm, pa)
        res = dict(prev_color=rm['prev_color'], cur_color=rm['cur_color'], output=rm['r_output'], ui=rm['ui'],
                   **{k: ra[k] for k in ('dilated_motion_vectors', 'game_motion_vector_field_x', 'game_motion_vector_field_y',
                                         'disocclusion_mask', 'dilated_depth')},
                   **({'hud_prev': rm['hud_prev'], 'hud_layer': ra['hud_layer']} if pair[4] else {}))
        assert ra['rw_output'].data.tobytes() == rm['r_output'].data.tobytes(), 'the apply reads another picture than the mean'
        print('%s, with FSR_PLACE=1 (%.0f s):' % (what, time.time() - t))
        place_compare(pair, res, tuple(pm[:4]), tally, '%s on the chain\'s inputs' % ka)
        other = PLACE_PAIRS[0]                          # and the kernels without the HUD layer on the same inputs
        place_compare(other, res, tuple(pm[:4]), tally, '%s on the same inputs (no HUD bindings)' % other[2])
    if args.neg:
        real = ref.FSR_DIR
        with tempfile.TemporaryDirectory() as tmp:
            for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tmp, os.path.basename(f)))
            for src, defs, change, name, why in NEG['placefast']:
                build_variant(src, defs, change, 'neg_' + name, tmp)
                ref.FSR_DIR = tmp
                caught = False
                for pair, res, dims, what, mean_bytes, apply_bytes, (o4, o16) in keep:
                    if ('hud' in name) != pair[4]: continue
                    if 'mean' in name:
                        n4, n16 = place_mean_run('neg_' + name, res, dims)
                        caught = n4.data.tobytes() + n16.data.tobytes() != mean_bytes
                    else:
                        caught = place_apply_run('neg_' + name, res, dims, o4, o16).tobytes() != apply_bytes
                    if caught: break
                ref.FSR_DIR = real
                print('negative control: %s (%s): %s' % (why, name, 'caught (%s)' % what if caught else 'NOT CAUGHT: the check would not have seen this change'), flush=True)
                neg.cases += 1; neg.fails += not caught


PF = ['-DPLACE_FAST=1']
NEG['placefast'] = [
    ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_HUD=1'] + PF,
     ('const float mm = sMk[b * 16 + j], lv = sL[cl][b * 16 + j];', 'const float mm = sMk[b * 16 + 15 - j], lv = sL[cl][b * 16 + 15 - j];'),
     'pxl_place_mean_hud_fast', 'each block\'s sums in the order j = 15..0 (only the rounding changes)'),
    ('pxl_place.comp', ['-DPLACE_MEAN=1'] + PF,
     ('s += vec4(sSum[1][j][0], sSum[1][j][1], sSum[1][j][2], sSum[1][j][3]);', 's += vec4(sSum[1][15 - j][0], sSum[1][15 - j][1], sSum[1][15 - j][2], sSum[1][15 - j][3]);'),
     'pxl_place_mean_fast', 'the 16 x 16 sum over the blocks in the order 15..0 (only the rounding changes)'),
    ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_HUD=1'] + PF,
     ('for (int j = 0; j < 16; j++) m16 = max(m16, sMx4[j]);', 'for (int j = 0; j < 15; j++) m16 = max(m16, sMx4[j]);'),
     'pxl_place_mean_hud_fast', 'the 16 x 16 block\'s largest vector without its last 4 x 4 block'),
    ('pxl_place.comp', ['-DPLACE_HUD=1'] + PF, ('const float ZONE_BOUND = 1.25;', 'const float ZONE_BOUND = 1.0;'),
     'pxl_place_hud_fast', 'the early return at |v| max(rs) <= APART (a bound of 1, under 1 + STILL)'),
    ('pxl_place.comp', PF, ('const ivec2 ts = !o1 && s1 ? t1 : !o2 && s2 ? t2 :', 'const ivec2 ts = !o2 && s2 ? t2 : !o1 && s1 ? t1 :'),
     'pxl_place_fast', 'the still texel of the second place before the first'),
    ('pxl_place.comp', ['-DPLACE_HUD=1'] + PF, ('if (wz == 0.0) return;', 'if (wz < 0.5) return;'),
     'pxl_place_hud_fast', '(6)\'s early return where its factor is under 0.5, not 0'),
    ('pxl_place.comp', PF, ('if (!(!o1 && (s1 || !o2 && (s2 ||', 'if (!(!o1 && (s1 || (s2 ||'),
     'pxl_place_fast', 'the zone\'s walk on past an off-screen second place'),
]


# ---- placegate: FSR_PLACEGATE's gated place passes (pxl_place.comp's PLACE_NEED and PLACE_GATE)

# (need pass, fast block light, fast apply, gated block light, gated apply, with the HUD layer)
GATE_SETS = [('pxl_place_need', 'pxl_place_mean_fast', 'pxl_place_fast', 'pxl_place_mean_gate', 'pxl_place_gate', False),
             ('pxl_place_need_hud', 'pxl_place_mean_hud_fast', 'pxl_place_hud_fast', 'pxl_place_mean_hud_gate', 'pxl_place_hud_gate', True)]
# the apply's text where a pixel has passed (6) and goes on to read the block light: the trace kernels store a mark there
TRACE_AT = 'if (wz == 0.0) return;'


def need_run(kernel, res, dims, words=None):
    """pxl_place_need[_hud] on res into a bitmap buffer (cleared, or the given words: a list without its clear) -> the words"""
    import fichain
    dw, dh, rw, rh = dims
    buf = ref.Buf(np.zeros(fichain.place_need_words(dw, dh), '<u4').tobytes() if words is None else np.asarray(words, '<u4').tobytes())
    b = dict(game_motion_vector_field_x=res['game_motion_vector_field_x'], game_motion_vector_field_y=res['game_motion_vector_field_y'],
             dilated_motion_vectors=res['dilated_motion_vectors'], dilated_depth=res['dilated_depth'], rw_place_need=buf)
    if 'hud' in kernel: b['hud_layer'] = res['hud_layer']
    ref.run(kernel, (cdiv(dw, 16), cdiv(dh, 16), 1), b, place_push(dw, dh, rw, rh))
    return np.frombuffer(buf.data, '<u4').copy()


def stale_fill(shape, how, seed):
    """what an unmarked block of place4 / place16 holds on the console: whatever lies in that memory (with place4 and
    place16 in pxl_mean's memory, as in int23, that list's pxl_mean texels; else an earlier list's block light). 'nan': NaN,
    +-65504 and the flag w set, by texel; 'finite': lights from -4 to 1.5 with w = 0, as pxl_place_mean writes them"""
    rng = np.random.default_rng(seed)
    if how == 'nan':
        pat = np.array([[0x7e00] * 4, [0x7bff, 0xfbff, 0x7bff, 0x0000], [0x3c00, 0xbc00, 0x3800, 0x3c00], [0xfe00, 0x7e00, 0, 0x7e00]], '<u2')
        a = pat[rng.integers(0, len(pat), shape[:2])]
        return a.view('<f2')
    a = rng.uniform(-4.0, 1.5, shape).astype(np.float16)
    a[..., 3] = 0
    return a


def gated_mean_run(kernel, res, dims, words, how, seed):
    """pxl_place_mean[_hud]_gate on res with place4 and place16 filled first by stale_fill(how): -> (place4, place16)"""
    dw, dh, rw, rh = dims
    p4 = ref.Img('rgba16f', stale_fill((cdiv(dh, 4), cdiv(dw, 4), 4), how, seed))
    p16 = ref.Img('rgba16f', stale_fill((cdiv(dh, 16), cdiv(dw, 16), 4), how, seed + 1))
    b = dict(prev_color=res['prev_color'], cur_color=res['cur_color'], r_output=res['output'],
             dilated_motion_vectors=res['dilated_motion_vectors'], rw_place4=p4, rw_place16=p16, ui=res['ui'],
             place_need=ref.Buf(np.asarray(words, '<u4').tobytes()))
    if 'hud' in kernel: b['hud_prev'] = res['hud_prev']
    ref.run(kernel, (cdiv(dw, 16), cdiv(dh, 16), 1), b, place_push(dw, dh, rw, rh))
    return p4, p16


def gated_apply_run(kernel, res, dims, p4, p16, words):
    """pxl_place[_hud]_gate on a copy of the output: -> the output's texels"""
    dw, dh, rw, rh = dims
    o = ref.Img(res['output'].fmt, res['output'].levels[0].copy())
    b = dict(game_motion_vector_field_x=res['game_motion_vector_field_x'], game_motion_vector_field_y=res['game_motion_vector_field_y'],
             disocclusion_mask=res['disocclusion_mask'], dilated_motion_vectors=res['dilated_motion_vectors'], place4=p4, place16=p16,
             rw_output=o, dilated_depth=res['dilated_depth'], ui=res['ui'], place_need=ref.Buf(np.asarray(words, '<u4').tobytes()))
    if 'hud' in kernel: b['hud_layer'] = res['hud_layer']
    ref.run(kernel, (cdiv(dw, 8), cdiv(dh, 8), 1), b, place_push(dw, dh, rw, rh))
    return o.data


def px_changed(a, b):
    return (a != b) if a.ndim == 2 else (a != b).any(-1)


def win(y, s, n):
    """pxl_place.comp's LIGHT: the lower corner of the 2 x 2 texels read at display coordinate y (float32), s x s blocks, n
    of them along the axis; the same float32 operations as the kernels (y / s is exact: s a power of two)"""
    z = np.clip(y / F(s) - F(0.5), F(0), F(n - 1) - F(0.001)).astype(F)
    return np.floor(z).astype(np.int64)


def required_blocks(res, dims, past):
    """The 16 x 16 blocks pxl_place_fast's reads can touch at the pixels past (6) (past: from the trace kernels, lavapipe's
    own decision): light16's 2 x 2 texels at x always, at x +- f where neither lies off screen, at x + v and x - v where
    each lies on screen, and the blocks of light4's 2 x 2 texels at x. The positions are the kernel's float32 operations
    (a half float times the display size, one add or subtract). -> (bool grid (rows, columns), own blocks covered)"""
    dw, dh, rw, rh = dims
    qw, qh, mw, mh = cdiv(dw, 16), cdiv(dh, 16), cdiv(dw, 4), cdiv(dh, 4)
    ys, xs = np.nonzero(past)
    req = np.zeros((qh, qw), bool)
    if not len(xs): return req, True
    x, y = xs.astype(F) + F(0.5), ys.astype(F) + F(0.5)
    rsx, rsy = F(rw) / F(dw), F(rh) / F(dh)
    tx = np.clip(np.floor(x * rsx).astype(np.int64), 0, rw - 1); ty = np.clip(np.floor(y * rsy).astype(np.int64), 0, rh - 1)
    half = lambda w: (w & 0xffff).astype(np.uint16).view(np.float16).astype(F)
    fx = half(res['game_motion_vector_field_x'].data[ty, tx].astype(np.uint32)) * F(dw)
    fy = half(res['game_motion_vector_field_y'].data[ty, tx].astype(np.uint32)) * F(dh)
    vx, vy = F(2) * fx, F(2) * fy
    off = lambda px, py: (px < 0) | (py < 0) | (px > F(dw)) | (py > F(dh))
    both = ~off(x + fx, y + fy) & ~off(x - fx, y - fy)
    pts = [(x, y, np.ones(len(x), bool)), (x + fx, y + fy, both), (x - fx, y - fy, both),
           (x + vx, y + vy, ~off(x + vx, y + vy)), (x - vx, y - vy, ~off(x - vx, y - vy))]
    for px, py, on in pts:
        ix, iy = win(px[on], 16, qw), win(py[on], 16, qh)
        for ox in (0, 1):
            for oy in (0, 1): req[iy + oy, ix + ox] = True
    ix, iy = win(x, 4, mw), win(y, 4, mh)
    for ox in (0, 1):
        for oy in (0, 1): req[(iy + oy) >> 2, (ix + ox) >> 2] = True
    a0x, a0y = win(x, 16, qw), win(y, 16, qh)
    own = ((xs // 16 == a0x) | (xs // 16 == a0x + 1)) & ((ys // 16 == a0y) | (ys // 16 == a0y + 1))
    return req, bool(own.all())


def window_proofs(sizes):
    """For every pixel coordinate along an axis of the sizes the cases use: light4's 2 x 2 texels at x lie in 16 x 16
    blocks of light16's 2 x 2 at x (so the need pass's light4 mark adds nothing), and x's own block is one of light16's 2 x 2
    at x (pxl_place_gate's group gate). -> list of failures"""
    bad = []
    for n in sorted({d for s in sizes for d in s[:2]}):
        p = np.arange(n)
        x = p.astype(F) + F(0.5)
        a16, a4 = win(x, 16, cdiv(n, 16)), win(x, 4, cdiv(n, 4))
        for c in (a4 >> 2, (a4 + 1) >> 2):
            if not ((c == a16) | (c == a16 + 1)).all(): bad.append('light4 outside light16 at %d px' % n)
        if not ((p // 16 == a16) | (p // 16 == a16 + 1)).all(): bad.append('own block outside light16 at %d px' % n)
        if not ((a16 >= 0) & (a16 + 1 <= cdiv(n, 16) - 1)).all(): bad.append('light16 window outside the grid at %d px' % n)
    return bad


def trace_kernels(into):
    """pxl_place[_hud]_fast with a mark stored where a pixel passes (6) (and nothing else written): two marks, so that a pixel
    whose picture holds one of them already still shows"""
    out = {}
    for hud in (False, True):
        defs = ['-DPLACE_FAST=1'] + (['-DPLACE_HUD=1'] if hud else [])
        for i, m in enumerate(('vec4(1.0, 0.0, 1.0, 1.0)', 'vec4(0.0, 1.0, 0.0, 1.0)')):
            name = 'trace%d_pxl_place%s_fast' % (i, '_hud' if hud else '')
            build_variant('pxl_place.comp', defs, (TRACE_AT, TRACE_AT + ' imageStore(rw_output, p, %s); return;' % m), name, into)
            out[(hud, i)] = name
    return out


def placegate_case(gs, res, dims, tally, what, traces, tdir, seed, neg=None):
    """One case: the ungated fast chain (pxl_place_mean*_fast, pxl_place*_fast) against the gated one (pxl_place_need*, then
    pxl_place_mean*_gate and pxl_place*_gate with place4 and place16 first filled by both stale fills); the final picture
    compared, and the blocks the apply reads (trace kernels) against the bitmap. neg: (need, gated mean, gated apply)
    kernels of a negative control in place of the set's. -> (picture equal for both fills, required blocks marked)"""
    import fichain
    need_k, mean_f, apply_f, mean_g, apply_g, hud = gs
    if neg: need_k, mean_g, apply_g = neg
    dw, dh, rw, rh = dims
    t = time.time()
    real = ref.FSR_DIR
    r4, r16 = place_mean_run(mean_f, res, dims)
    ref_out = place_apply_run(apply_f, res, dims, r4, r16)
    before = res['output'].data
    ref.FSR_DIR = tdir
    words = need_run(need_k, res, dims)
    past = np.zeros(before.shape[:2], bool)
    for i in (0, 1): past |= px_changed(place_apply_run(traces[(hud, i)], res, dims, r4, r16), before)
    ref.FSR_DIR = real
    marked = fichain.place_need_blocks(words, dw, dh)
    req, own = required_blocks(res, dims, past)
    covered = not (req & ~marked).any() and own
    same, mean_same = True, True
    for k, how in enumerate(('nan', 'finite')):
        ref.FSR_DIR = tdir
        g4, g16 = gated_mean_run(mean_g, res, dims, words, how, seed + 10 * k)
        out = gated_apply_run(apply_g, res, dims, g4, g16, words)
        ref.FSR_DIR = real
        same &= out.tobytes() == ref_out.tobytes()
        if k == 0:                                    # the marked blocks hold what the fast pass writes there
            m16 = marked
            m4 = np.repeat(np.repeat(marked, 4, 0), 4, 1)[:r4.h, :r4.w]
            mean_same = (g16.data.view('<u2')[m16] == r16.data.view('<u2')[m16]).all() and (g4.data.view('<u2')[m4] == r4.data.view('<u2')[m4]).all()
    if neg is None:
        tally.cases += 1; tally.fails += not (same and covered and mean_same)
        tally.add('pixels', dw * dh); tally.add('relit', px_changed(ref_out, before).sum()); tally.add('past (6)', past.sum())
        tally.add('blocks', marked.size); tally.add('blocks marked', marked.sum()); tally.add('blocks read', req.sum())
        print('  %-64s picture %s, blocks read %5d marked %5d of %5d%s%s  relit %7d  past (6) %7d  %.0f s' % (
            what, 'same' if same else 'DIFFERENT', req.sum(), marked.sum(), marked.size,
            '' if covered else '  BLOCKS READ NOT MARKED (%d%s)' % ((req & ~marked).sum(), '' if own else ', own block'),
            '' if mean_same else '  MARKED BLOCKS DIFFER', px_changed(ref_out, before).sum(), past.sum(), time.time() - t), flush=True)
    return same and mean_same, covered


def skip_clear(gs, cases, tdir):
    """The list clears the bitmap before the need pass. Without the clear the bitmap of a list holds the bits of the lists
    before: two cases in a row, the second on the first's bitmap. A missing clear only adds bits (the picture cannot change),
    so it shows at the bitmap: -> whether the second bitmap differs from its own on a cleared buffer"""
    (ra, da), (rb, db) = cases[0], cases[1]
    real = ref.FSR_DIR; ref.FSR_DIR = tdir
    wa = need_run(gs[0], ra, da)
    if da != db: return None
    fresh = need_run(gs[0], rb, db)
    stale = need_run(gs[0], rb, db, wa)
    ref.FSR_DIR = real
    return fresh.tobytes() != stale.tobytes()


def placegate_main(args, tally, neg):
    sizes = place_sizes(args)
    bad = window_proofs(sizes + [(1920, 1080), (3840, 2160)])
    print('window proofs (every pixel coordinate at %s): %s' % (', '.join(str(n) for n in sorted({d for s in sizes + [(1920, 1080), (3840, 2160)] for d in s[:2]})),
                                                            'light4\'s blocks inside light16\'s 2 x 2 at x, x\'s own block among them, '
                                                            'inside the grid' if not bad else 'FAIL: ' + '; '.join(bad)))
    tally.cases += 1; tally.fails += bool(bad)
    keep = []
    with tempfile.TemporaryDirectory() as tdir:
        real = ref.FSR_DIR
        for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')): os.symlink(f, os.path.join(tdir, os.path.basename(f)))
        traces = trace_kernels(tdir)
        if args.fuzz or args.big or args.big50 or args.small50:
            print('fuzz (kernels from %s):' % real)
            for gi, gs in enumerate(GATE_SETS):
                for ci, (dw, dh, rw, rh) in enumerate(sizes):
                    kind, hdr = ci % len(PLACE_KINDS), (ci // len(PLACE_KINDS) + ci) % 2 == 1
                    seed = 5000 + 100 * gi + ci
                    res, what = place_case(np.random.default_rng(seed), dw, dh, rw, rh, hdr, kind)
                    placegate_case(gs, res, (dw, dh, rw, rh), tally, '%s, %s (seed %d)' % (gs[4], what, seed), traces, tdir, seed)
                    if dw < 1200 and gi == 1 and len(keep) < 12: keep.append((gs, res, (dw, dh, rw, rh), what, seed))
                    del res
        for path in args.scenes:
            t = time.time()
            taps, what = scene_inputs(path, ('pxl_place_mean', 'pxl_place'), chain=args.chain, render_pct=args.render_pct, place=True)
            km, _, rm, pm = taps['pxl_place_mean']; ka, _, ra, pa = taps['pxl_place']
            assert km == 'pxl_place_mean_hud' and ka == 'pxl_place_hud' and pm == pa, (km, ka, pm, pa)
            res = dict(prev_color=rm['prev_color'], cur_color=rm['cur_color'], output=rm['r_output'], ui=rm['ui'], hud_prev=rm['hud_prev'],
                       **{k: ra[k] for k in ('dilated_motion_vectors', 'game_motion_vector_field_x', 'game_motion_vector_field_y',
                                             'disocclusion_mask', 'dilated_depth', 'hud_layer')})
            print('%s, with FSR_PLACE=1 (%.0f s):' % (what, time.time() - t))
            for gs in (GATE_SETS[1], GATE_SETS[0]):
                placegate_case(gs, res, tuple(pm[:4]), tally, '%s on the chain\'s inputs%s' % (gs[4], '' if gs[5] else ' (no HUD bindings)'),
                               traces, tdir, 77)
            del res, taps
        if args.neg:
            for src, defs, change, name, why, expect in NEG['placegate']:
                build_variant(src, defs, change, 'neg_' + name, tdir)
                caught, how = False, ''
                for gs, res, dims, what, seed in keep:
                    if ('hud' in name) != gs[5]: continue
                    k = ['neg_' + name if name == n else n for n in (gs[0], gs[3], gs[4])]
                    same, covered = placegate_case(gs, res, dims, Tally(), what, traces, tdir, seed, neg=k)
                    if not same or not covered:
                        caught, how = True, '%s%s%s' % (what, '' if same else ', the picture differs', '' if covered else ', blocks read not marked'); break
                ok = caught == expect
                print('negative control: %s (%s): %s' % (why, name, ('caught (%s)' % how if caught else
                      'not caught, as proven above (the window proofs)' if not expect else 'NOT CAUGHT: the check would not have seen this change')), flush=True)
                neg.cases += 1; neg.fails += not ok
            sc = [(r, d) for gs, r, d, w, s in keep]
            c = None
            for i in range(len(sc) - 1):
                c = skip_clear(GATE_SETS[1], sc[i:i + 2], tdir)
                if c: break
            print('negative control: the bitmap not cleared between two lists (the second case on the first\'s bitmap): %s' % (
                'caught at the bitmap (it differs from the second case\'s own; the picture cannot change: bits are only added)' if c else 'NOT CAUGHT'))
            neg.cases += 1; neg.fails += not c
        ref.FSR_DIR = real


NG, NH = ['-DPLACE_NEED=1'], ['-DPLACE_NEED=1', '-DPLACE_HUD=1']
GT = ['-DPLACE_FAST=1', '-DPLACE_GATE=1']
# (source, defines, change, kernel replaced, what, whether the check must catch it)
NEG['placegate'] = [
    ('pxl_place.comp', NH, ('mark(pass && !off_surely(x - v), b2, b2 + 1);', 'mark(false, b2, b2 + 1);'),
     'pxl_place_need_hud', 'light16\'s mark at x - v dropped', True),
    ('pxl_place.comp', NH, ('mark(pass && !off_surely(x + v), b1, b1 + 1);', 'mark(false, b1, b1 + 1);'),
     'pxl_place_need_hud', 'light16\'s mark at x + v dropped', True),
    ('pxl_place.comp', NH, ('mark(pass && both, ap, ap + 1);', 'mark(false, ap, ap + 1);'),
     'pxl_place_need_hud', 'light16\'s mark at x + f dropped', True),
    ('pxl_place.comp', NH, ('mark(pass && both, ac, ac + 1);', 'mark(false, ac, ac + 1);'),
     'pxl_place_need_hud', 'light16\'s mark at x - f dropped', True),
    ('pxl_place.comp', NH, ('mark(pass, a0, a0 + 1);', 'mark(false, a0, a0 + 1);'),
     'pxl_place_need_hud', 'light16\'s mark at x dropped', True),
    ('pxl_place.comp', NH, ('mark(pass, a4 >> 2, (a4 + 1) >> 2);', 'mark(false, a4 >> 2, (a4 + 1) >> 2);'),
     'pxl_place_need_hud', 'light4\'s mark dropped (inside light16\'s at x: cannot be caught)', False),
    ('pxl_place.comp', NH, ('mark_row(on, lo.y, lo.x, hi.x); mark_row(on && hi.y > lo.y, hi.y, lo.x, hi.x); }', 'mark_row(on, lo.y, lo.x, hi.x); }'),
     'pxl_place_need_hud', 'every 2 x 2 mark shrunk to its upper row', True),
    ('pxl_place.comp', NH, ('lmark(on, w, (x1 > x0 ? 3u : 1u) << s);', 'lmark(on, w, 1u << s);'),
     'pxl_place_need_hud', 'every 2 x 2 mark shrunk to its left column', True),
    ('pxl_place.comp', NH, ('N_STILL = STILL * 1.01,', 'N_STILL = STILL * 0.99,'),
     'pxl_place_need_hud', 'the zone\'s still test 1% tighter than the apply\'s', True),
    ('pxl_place.comp', NH, ('const float N_BOUND = 1.3,', 'const float N_BOUND = 1.0,'),
     'pxl_place_need_hud', 'the bound at 1.0 (on from |v| max(rs) 8; the apply\'s 1.25 goes on from 6.4, (1) holds from 6.96)', True),
    ('pxl_place.comp', ['-DPLACE_HUD=1'] + GT, ('const ivec2 gb = ivec2(gl_WorkGroupID.xy) >> 1;', 'const ivec2 gb = (ivec2(gl_WorkGroupID.xy) + 1) >> 1;'),
     'pxl_place_hud_gate', 'the apply\'s group gate on the block half a block on', True),
    ('pxl_place.comp', ['-DPLACE_MEAN=1', '-DPLACE_HUD=1'] + GT,
     ('if ((place_need.w[g.y * NEED_PITCH + (g.x >> 5)] & (1u << (g.x & 31))) == 0u) return;',
      'if ((place_need.w[g.y * NEED_PITCH + ((g.x + 1) >> 5)] & (1u << ((g.x + 1) & 31))) == 0u) return;'),
     'pxl_place_mean_hud_gate', 'the block light\'s gate on the next block\'s bit', True),
]


# ---- perf4: FSR_PERF4's interpolation on the same atlas and inputs

FI_OLD = 'fi_interpolate_atlas_hudfall_lightz_slide_hc_straddle2_uim'
FI_NEW = FI_OLD + '_p4'
FI_HEADER = os.path.join('frameinterpolation', 'ffx_frameinterpolation.h')


def perf4_case(rng, dw, dh, rw, rh, hdr, hud_mode, frame_index):
    """Pass inputs with long and short motion, field holes, and still and moving light and HUD."""
    import struct
    import fichain
    fmt = 'rgb10a2' if hdr else 'rgba8'
    prev = pack(rng.uniform(0, 1, (dh, dw, 3)).astype(F), hdr)
    cur = pack(rng.uniform(0, 1, (dh, dw, 3)).astype(F), hdr)
    # A thin still shadow between the two sample places, and a wide one with a light step.
    prev[:, dw // 2 - 16:dw // 2 + 16] = cur[:, dw // 2 - 16:dw // 2 + 16] = 3 << 30 if hdr else [0, 0, 0, 255]
    motion = np.zeros((rh, rw, 2), F)
    motion[rh // 5:, :, 0] = 64
    motion[3 * rh // 5:] = rng.uniform((-180, -96), (180, 96), size=2)
    motion[rh // 5:2 * rh // 5, rw // 2:, 0] = 0.125
    holes = rng.random((rh, rw)) < 0.025
    gx, gy = field_words(rng, motion, rw, rh, dw, dh, holes)
    fw, fh = cdiv(dw, 8), cdiv(dh, 8)
    flow = rng.uniform(-12, 12, (fh, fw, 2)).astype(F)
    flow[:fh // 5 - 1] = 0                      # exact matches with the valid zero game vectors
    fx, fy = field_words(rng, flow, fw, fh, dw, dh, np.zeros((fh, fw), bool))
    choices = np.array([[255, 255]] * 6 + [[0, 255], [255, 0], [0, 0], [128, 255], [255, 128]], np.uint8)
    mask = np.repeat(np.repeat(choices[rng.integers(len(choices), size=(cdiv(rh, 16), cdiv(rw, 16)))], 16, 0), 16, 1)[:rh, :rw]
    mask[:rh // 5] = 255
    mask[:, :rw // 12] = 255                    # a usable previous tap on HUD, with the current one off screen
    hud = np.zeros((dh, dw, 4), np.uint8)
    kept = np.zeros((dh // 2, dw // 2), np.uint8)
    if hud_mode:
        hud[dh // 4:dh // 2, dw // 2 - 96:dw // 2 + 96, 3] = 255
        hud[::29, :, 3] = 5
        hud[:, ::137, 3] = 6
        kept[dh // 8:dh // 4, 33:62] = 191
        kept[::31, ::37] = 128

    pitch = (cdiv(dw, 16) + 63) & ~63
    lh = cdiv(dh, 16)
    light = np.zeros(fichain.ui_motion_end(dw, dh, rw, rh), '<u4')
    p = light[:pitch * lh].reshape(lh, pitch)
    def light_pair(a, b):
        return np.array([a, b], '<f2').view('<u4')[0]
    p[:] = light_pair(0.65, 0.65)
    p[:, dw // 32 - 1:dw // 32 + 1] = light_pair(0.06, 0.06)
    p[:, dw // 64:dw // 64 + 5] = light_pair(0.20, 0.20)
    p[3 * lh // 4:, :dw // 16] = rng.choice([light_pair(.18, .35), light_pair(.5, .5), light_pair(.5, .85)],
                                          size=(lh - 3 * lh // 4, dw // 16))
    gate = light[pitch * lh:pitch * lh + cdiv(rw, 8) * cdiv(rh, 8) * 2]
    gate[:] = 0xffffffff
    gate.reshape(-1, cdiv(rw, 8))[:, ::5] = 0
    base = fichain.straddle_base(dw, dh, rw, rh)
    plane = light[base:fichain.straddle_end(dw, dh, rw, rh)]
    # Each straddle bit covers two rows and is set only when both light-gate bits can be set.
    plane.reshape(-1, cdiv(rw, 8))[:] = np.where(gate.reshape(-1, cdiv(rw, 8))[::2] != 0, 0xffffffff, 0)
    if hud_mode == 2:
        light[fichain.ui_motion_base(dw, dh, rw, rh):] = 0x55555555
    light_buf = ref.Buf(light.tobytes())
    hud_img, kept_img = ref.Img('rgba8', hud), ref.Img('r8', kept)
    cw, ch = cdiv(dw, 8), cdiv(dh, 8)
    ref.run('hud_coarse_batch', (cdiv(cw, 16), ch, 1),
            dict(hud_layer=hud_img, hud_prev=kept_img, rw_coarse=light_buf),
            [dw, dh, fichain.hud_coarse_base(dw, dh, rw, rh), cdiv(cw, 16), cw, ch])
    game = dict(fichain.GAME, render=(rw, rh), display=(dw, dh))
    cb = fichain.uniform_members(FI_OLD)
    constants = fichain.pack(cb['members'], cb['bytes'], fichain.fi_constants(game))
    import fgcap
    size, rects = fgcap.atlas_layout(dw, dh)
    atlas = np.zeros((size[1], size[0], 4), np.float16)
    # Some holes fill on the first level, some need the second, and the rest have no entry.
    for level, (x, y, w, h) in enumerate(rects[:2]):
        atlas[y:y + h, x:x + w, :2] = rng.uniform(-.02, .02, (h, w, 2))
        atlas[y:y + h, x:x + w // (3 - level), 2:] = .5
    return dict(r_game_motion_vector_field_x=ref.Img('r32ui', gx), r_game_motion_vector_field_y=ref.Img('r32ui', gy),
                r_optical_flow_motion_vector_field_x=ref.Img('r32ui', fx), r_optical_flow_motion_vector_field_y=ref.Img('r32ui', fy),
                r_previous_interpolation_source=ref.Img(fmt, prev), r_current_interpolation_source=ref.Img(fmt, cur),
                r_disocclusion_mask=ref.Img('rg8', mask), r_inpainting_pyramid=ref.Img('rgba16f', atlas),
                r_hud_layer=hud_img, r_hud_previous=kept_img, rw_output=ref.Img(fmt, size=(dw, dh)),
                rw_inpainting_mask=ref.Img('r8', np.full((dh, dw), 165, np.uint8)), cb0=constants,
                r_counters=ref.Buf(struct.pack('<2I', 0, frame_index)), r_light=light_buf)


def perf4_run(kernel, res, groups):
    r = dict(res)
    for k in ('rw_output', 'rw_inpainting_mask'):
        r[k] = ref.Img(res[k].fmt, res[k].levels[0].copy())
    ref.run(kernel, groups, r)
    return r


FI_FAULTS = (
    (('iBasePos + bilinearInfo.iOffsets[i]', 'iBasePos + bilinearInfo.iOffsets[(i + 1) % 4]'), 'interior taps reordered'),
    (('LoadLightGate(iRenderPos))', 'false)'), 'depth gate vetoes every light correction'),
    (('LoadLightGate(iRenderPos))', 'true)'), 'depth gate ignored'),
    (('&& LoadStraddleGate(FfxInt32x2(fUvInUpscalerOutputSpace * FfxFloat32x2(RenderSize())))', '&& false'), 'straddle vetoed'),
    (('if (bHudFallback)', 'if (false && bHudFallback)'), 'HUD fallback suppressed'),
    (('else if (IsHudPixelHeld(iPxPos))', 'else if (IsHudPixelCoarse(iPxPos))'), 'moving UI held'),
    (('[branch] if (!bAgreed && all(fDisocclusionFactor > 0.0f) && FrameIndexSinceLastReset() >= 10)', '[branch] if (false)'), 'skip every flow hypothesis'),
    (('!all(asuint(ofMv.fMotionVector) == asuint(gameMv.fMotionVector))', 'false'), 'reuse even for unequal vectors'),
)

# Path bits in an R32F image in place of the mask in an instrumented copy of the old kernel.
FI_TRACE = [
    ('struct InterpolationSourceColor', 'static FfxUInt32 s_uPath = 0;\n\nstruct InterpolationSourceColor'),
    ('''    else
#endif
    for (FfxInt32 iSampleIndex = 0; iSampleIndex < 4; iSampleIndex++) {''',
     '''    else
    {
        s_uPath |= 2u;
#endif
    for (FfxInt32 iSampleIndex = 0; iSampleIndex < 4; iSampleIndex++) {'''),
    ('    //normalize colors', '    }\n\n    //normalize colors'),
    ('    VectorFieldEntry gameMv;', '    s_uPath |= 1u | ((LoadHudCoarse(iPxPos) & 1u) != 0u ? 2u : 0u);\n    VectorFieldEntry gameMv;'),
    ('    SampleOpticalFlowMotionVectorField(fUvInScreenSpace, ofMv);',
     '''    SampleOpticalFlowMotionVectorField(fUvInScreenSpace, ofMv);
    if (all(asuint(ofMv.fMotionVector) == asuint(gameMv.fMotionVector))) s_uPath |= 32u;
    if (s_bUiGone) s_uPath |= 128u;'''),
    ('            // what is painted: both samples where the mask keeps both, else the one it keeps',
     '''            s_uPath |= 256u;
            if (!s_bUiGone && !LoadLightGate(FfxInt32x2(fUvInUpscalerOutputSpace * FfxFloat32x2(RenderSize()))))
                s_uPath |= 2048u;
            // what is painted: both samples where the mask keeps both, else the one it keeps'''),
    ('                    FfxFloat32 fStillWorst = FFX_FI_LIGHT_STILL_AT(fUvInScreenSpace, fHere);',
     '''                    s_uPath |= 512u;
                    if (!LoadLightGate(FfxInt32x2(fUvInUpscalerOutputSpace * FfxFloat32x2(RenderSize())))) s_uPath |= 1024u;
                    FfxFloat32 fStillWorst = FFX_FI_LIGHT_STILL_AT(fUvInScreenSpace, fHere);'''),
    ('    // Disocclusion logic',
     """    if (!all(fDisocclusionFactor > 0.0f) || FrameIndexSinceLastReset() < 10) s_uPath |= 4096u;
    // Disocclusion logic"""),
    ('        // Inpaint in bi-directional disocclusion areas',
     '''        if (all(fDisocclusionFactor > 0) && fPrevColorGame.fBilinearWeightSum > 0 && fCurrColorGame.fBilinearWeightSum > 0)
            s_uPath |= 4u;
        if (all(fDisocclusionFactor == 1.0f) && fPrevColorGame.fBilinearWeightSum > 0.0f &&
            fCurrColorGame.fBilinearWeightSum > 0.0f && all(fPrevColorGame.fRaw == fCurrColorGame.fRaw) &&
            NormalizedDot3(fPrevColorGame.fRaw, fCurrColorGame.fRaw) >= 1.0f)
            s_uPath |= 4096u;
        if (bHudFallback) s_uPath |= 64u;
        if (fLightSel > 0) s_uPath |= 8u;
        // Inpaint in bi-directional disocclusion areas'''),
    ('        fInterpolatedColor = ffxLerp(ofColor, fInterpolatedColor, ffxSaturate(fGameMvBias));',
     '''        if (fGameMvBias >= 1.0f) s_uPath |= 16u;
        fInterpolatedColor = ffxLerp(ofColor, fInterpolatedColor, ffxSaturate(fGameMvBias));'''),
    ('FfxFloat32x4(fColor, fInPaintingWeight)', 'FfxFloat32x4(fColor, FfxFloat32(s_uPath))'),
]


def perf4_compare(res, groups, what, tally, trace, faults, caught):
    old = perf4_run(FI_OLD, res, groups)
    new = perf4_run(FI_NEW, res, groups)
    compare_fi(old, new, tally, what)
    if trace:
        mask = res['rw_inpainting_mask']
        trace_res = dict(res, rw_inpainting_mask=ref.Img('r32f', size=(mask.w, mask.h)))
        p = perf4_run(trace, trace_res, groups)['rw_inpainting_mask'].data.astype(np.uint32)
        plain = (p & (1 | 2 | 4 | 8 | 64 | 128)) == (1 | 4)
        counts = [('interpolating', (p & 1) != 0), ('plain with both game samples and no HUD cell', plain),
                  ('plain with full game bias', plain & ((p & 16) != 0)), ('matching vectors', (p & 32) != 0),
                  ('flow lookup skipped', (p & 4096) != 0), ('light rule', (p & 8) != 0), ('HUD fallback', (p & 64) != 0), ('moving UI', (p & 128) != 0),
                  ('light sample tests', (p & 256) != 0), ('light path reads', (p & 512) != 0),
                  ('light path with depth veto', (p & 1024) != 0), ('early depth skips', (p & 2048) != 0)]
        counts = [(k, int(v.sum())) for k, v in counts]
        print('    ' + ', '.join('%s %d (%.1f%%)' % (k, n, 100 * n / p.size) for k, n in counts), flush=True)
        for k, n in counts:
            tally.add(k, n)
    for kernel, why in faults:
        if kernel in caught:
            continue
        bad = perf4_run(kernel, res, groups)
        if any(old[k].data.tobytes() != bad[k].data.tobytes() for k in ('rw_output', 'rw_inpainting_mask')):
            caught.add(kernel)
            print('    negative control caught: ' + why, flush=True)


def perf4_main(args, tally, neg):
    real = ref.FSR_DIR
    with tempfile.TemporaryDirectory() as tmp:
        faults, caught = [], set()
        trace = 'perf4_trace' if args.trace else None
        for f in glob.glob(os.path.join(real, '*.json')) + glob.glob(os.path.join(real, '*.spv')):
            os.symlink(os.path.abspath(f), os.path.join(tmp, os.path.basename(f)))
        def variant(group, change, name, *extra):
            hlsl_variant(group, 'pass', FI_HEADER, change, name, tmp, *extra)
        if trace:
            variant('fihflightzscst2uim', FI_TRACE[0], trace, *FI_TRACE[1:])
        if args.neg:
            for i, (change, why) in enumerate(FI_FAULTS):
                name = 'perf4_fault%d' % i
                variant('fihflightzscst2uimp4', change, name)
                faults.append((name, why))
        ref.FSR_DIR = tmp
        try:
            # Cycle display format, HUD state and MOVING bits independently of the size.
            sizes = [(960, 544, 576, 326)] * max(args.fuzz, 3 if args.neg else 0)
            sizes += [(3840, 2160, 2304, 1296)] * args.big + [(3840, 2160, 1920, 1080)] * args.big50
            sizes += [(3840, 2160, 2112, 1188)] * args.big55
            for i, (dw, dh, rw, rh) in enumerate(sizes):
                hdr, hud = bool(i % 2), i % 3
                frame_index = (10, 30, 30, 1, 0, 10, 9)[i % 7] if dw < 3840 else 30
                res = perf4_case(np.random.default_rng(7630 + i), dw, dh, rw, rh, hdr, hud, frame_index)
                desc = 'seed %d, %dx%d / %dx%d %s, %s, frame %d' % (7630 + i, dw, dh, rw, rh, 'HDR' if hdr else 'SDR',
                       ('no HUD', 'held HUD', 'mixed held and moving HUD')[hud], frame_index)
                perf4_compare(res, (cdiv(dw, 8), cdiv(dh, 8), 1), desc, tally, trace, faults, caught)
                del res
            for path in args.scenes:
                taps, what = scene_inputs(path, ('fi_interpolate',), render_pct=args.render_pct, hudcoarse=True, straddle=2, uimotion=True, stillland=3)
                _, groups, res, _ = taps.pop('fi_interpolate')
                perf4_compare(atlas_res(res), groups, what, tally, trace, faults, caught)
                del res
        finally:
            ref.FSR_DIR = real
        neg.cases = len(faults)
        neg.fails = len(faults) - len(caught)
        for name, why in faults:
            if name not in caught:
                print('negative control NOT CAUGHT: ' + why, flush=True)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('subject', choices=['pxsplit', 'hudcoarse', 'adaptive', 'msad', 'nodist', 'hcbatch', 'placefast', 'placegate', 'perf4', 'uimotion'])
    ap.add_argument('--captures', nargs='*', default=[], help='uimotion: folders of FSR_SEQ=in captures (frames whole)')
    ap.add_argument('--manifest', default=None, help='uimotion: the manifest of the build that took them (out/fsrtest_in3_manifest.json)')
    ap.add_argument('--huds', type=int, default=2)
    ap.add_argument('--fuzz', type=int, default=0)
    ap.add_argument('--big', type=int, default=0)
    ap.add_argument('--big55', type=int, default=0, help='perf4 cases at 2112x1188 with 4K output')
    ap.add_argument('--big50', type=int, default=0)
    ap.add_argument('--small50', type=int, default=0)
    ap.add_argument('--chain', choices=sorted(CHAINS), default='int18')
    resolution = ap.add_mutually_exclusive_group()
    for pct in (50, 55):
        resolution.add_argument(f'--render{pct}', dest='render_pct', action='store_const', const=pct)
    ap.add_argument('--scenes', nargs='*', default=[])
    ap.add_argument('--neg', action='store_true')
    ap.add_argument('--trace', action='store_true', help='perf4: old kernel census, adaptive: final RGB differences on scenes')
    args = ap.parse_args(argv)
    t0 = time.time()
    small = [(1920, 1080, 1152, 648)] * args.fuzz
    big = [(3840, 2160, 2304, 1296)] * args.big + [(3840, 2160, 1920, 1080)] * args.big50
    assert not args.big55 or args.subject == 'perf4', '--big55: perf4 only'
    assert not args.big50 or args.subject in ('pxsplit', 'placefast', 'placegate', 'perf4'), \
        '--big50: only pxsplit, placefast, placegate, perf4 have render sizes'
    assert not args.render_pct or args.subject in ('placefast', 'placegate', 'perf4'), 'unsupported scene resampling'
    assert not (args.small50 or args.chain != 'int18') or args.subject in ('placefast', 'placegate'), \
        '--small50, --chain: placefast and placegate only'
    tally = Tally()
    if args.subject == 'pxsplit':
        if small or big:
            print('fuzz (kernels from %s):' % ref.FSR_DIR)
            pxsplit_fuzz(args, tally, small + big)
        if args.scenes:
            print('lab scenes, the whole chain of int18:')
            pxsplit_scenes(args, tally)
        print('census over the compared cases: ' + ', '.join('%s %d' % kv for kv in tally.census.items()))
        neg = Tally()
        if args.neg:
            negatives('pxsplit', neg, [(1920, 1080, 1152, 648)] * 6)
    if args.subject == 'hudcoarse':
        if not args.scenes: raise SystemExit('hudcoarse: --scenes')
        print('lab scenes, the whole chain of int18 with FSR_HUDCOARSE=1 (kernels from %s):' % ref.FSR_DIR)
        hudcoarse_scenes(args, tally)
        print('census over the compared cases: ' + ', '.join('%s %d' % kv for kv in tally.census.items()))
        neg = Tally()
        if args.neg: hudcoarse_negatives(args, neg)
    if args.subject == 'uimotion':
        # FSR_UIMOTION=1 (tools/fsr/ui_motion.comp, ffx-uimotion.patch): with screen-fixed HUD only, int26's chain and int26 +
        # FSR_UIMOTION=1 give the same output bit for bit (tools/fsr/uiselftest.py identity; DESIGN.md 5.1.2): synthetic scenes
        # (a minimap whose inside turns and whose edge blips slide, money text, bars under LPZ's counter box, a fading box;
        # panning and turning, SDR and HDR, the counter off and on) and console captures with that HUD composited, then the
        # negative control (a world-anchored icon must make them differ). The captures are those the lab's "in" scenes are
        # made of (FSR_SEQ=in, both frames whole), read directly with their manifest.
        import uiselftest
        print('int26\'s chain against int26 + FSR_UIMOTION=1 (kernels from %s):' % ref.FSR_DIR)
        assert not args.captures or args.manifest, 'uimotion: --captures needs --manifest'
        n, f = uiselftest.identity(print, captures=args.captures, manifest=args.manifest)
        tally.cases += n; tally.fails += f
        neg = Tally()
    if args.subject in ('adaptive', 'msad', 'nodist', 'hcbatch', 'placefast', 'placegate', 'perf4'):
        neg = Tally()
        dict(adaptive=adaptive_main, msad=msad_main, nodist=nodist_main, hcbatch=hcbatch_main, placefast=placefast_main, placegate=placegate_main, perf4=perf4_main)[args.subject](args, tally, neg)
        print('census: %s' % ', '.join('%s %d' % kv for kv in tally.census.items()))
        args.neg = args.neg or neg.cases > 0
    ok =tally.fails == 0 and (not args.neg or neg.fails == 0)
    print('%d cases compared, %d different%s; %.0f s: %s' % (
        tally.cases, tally.fails, ', %d negative controls, %d not caught' % (neg.cases, neg.fails) if args.neg else '', time.time() - t0,
        'IDENTICAL' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

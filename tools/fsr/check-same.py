#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Do kernels built to be cheaper compute exactly what the kernels they replace compute? The old pass and the new passes
run on lavapipe on the same inputs, and every texel they write is compared byte for byte.

  tools/fsr/check-same.py pxsplit [--fuzz N] [--big N] [--scenes DIR ...] [--neg]
  tools/fsr/check-same.py hudcoarse --scenes DIR ... [--huds N] [--neg]
  tools/fsr/check-same.py msad [--big 1] [--scenes DIR ...] [--neg]
  tools/fsr/check-same.py nodist --scenes DIR ... [--neg]
  tools/fsr/check-same.py hcbatch [--huds N] [--neg]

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

Inputs:
  --fuzz N    N random cases per kernel variant at 1920 x 1080 (render 1152 x 648), SDR and HDR alternately: frames of
              8-pixel blocks under a light map with hard shadows that slide between the frames, a game vector field of
              smooth motion up to several hundred pixels with steps and holes (no entry), a mask with every combination,
              FSR's picture as a blend of its two samples (or one, or noise), pxl_mean_rgb[_ov] run on the frames, a HUD
              layer with texels on both sides of its threshold and a kept coverage with LPZ's box marks (0.75). Made to
              drive every branch; the census says how many pixels each one took.
  --big N     N more fuzz cases at the console's size (3840 x 2160, render 2304 x 1296).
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
unchanged (only moved behind branches, or their code left out), so ACO sees the same arithmetic; see stream-measure.md.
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


def scene_inputs(path, labels, **extra):
    """The whole chain of int18 (and the chain options in extra) on a lab scene, with a synthetic HUD and LPZ's counter
    box in the previous frame; -> {label: (kernel, groups, resources the pass was given, push)} for the labels asked, and
    a description."""
    lab = os.environ.get('LAB', os.path.expanduser('~/ps5-framegen-testlab'))
    sys.path.insert(0, lab)
    from lab import scene as S
    import fichain
    sc = S.Scene(path)
    p = sc.pair()
    dw, dh = sc.display; rw, rh = sc.render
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
    taps = {}

    class Tap(fichain.Chain):
        def dispatch(self, kernel, groups, binds, label=None, src='', push=None):
            lab_ = label or kernel
            if lab_ in labels:
                res = {}
                for k, v in binds.items():
                    if isinstance(v, bytes): res[k] = v
                    elif isinstance(v, tuple): res[k] = (self.res[v[0]], v[1])
                    else: res[k] = self.res[v]
                taps[lab_] = (kernel, tuple(groups) + (1,) * (3 - len(groups)), copy_res(res), push)
            return super().dispatch(kernel, groups, binds, label, src, push)

    game = dict(render=tuple(sc.render), display=tuple(sc.display), **sc.camera)
    kw = dict(INT18, **extra)
    from lab import methods as M
    M._fichain = fichain                                  # this checkout's chain, not the lab's $LAB_SISTER
    kept_img, how = M.kept_image(p, sc, game, None)
    c = Tap(prev, p['cur'], p['mv'], p['depth'], game=game, log=lambda *a: None, snapshots=False, hud=hud, hud_prev=kept,
            ov_saves=tuple(sv), prevz=kept_img, **kw)
    c.run()
    return taps, '%s (%s%s)' % (sc.name, 'HDR' if hdr else 'SDR', ', kept image: ' + how if how else '')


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


def of_search(kernel, cur, prv, hint, W, H, level):
    """one search pass on lavapipe as the console's list runs it (fichain.Chain.optical_flow): the two luma levels, the
    vector image holding the scale pass's hint (it is read and then overwritten), cbOF of this level"""
    import fichain
    lh, lw = cur.shape
    cb = fichain.uniform_members(kernel)
    res = {'r_optical_flow_input': ref.Img('r8ui', cur.astype(np.uint8)), 'r_optical_flow_previous_input': ref.Img('r8ui', prv.astype(np.uint8)),
           'rw_optical_flow': ref.Img('rg16i', hint.astype(np.int16)), 'rw_optical_flow_scd_output': ref.Img('r32ui', size=(3, 1)),
           'cb0': fichain.pack(cb['members'], cb['bytes'], fichain.of_constants(dict(fichain.GAME, display=(W, H)), level))}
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


def hlsl_variant(group, stem, header, change, name, into):
    """a kernel of build.py's group (its pass <stem>.hlsl) with one text change in one header, compiled as build.py
    compiles that group (SPIR-V only: lavapipe runs the SPIR-V)"""
    import build
    g = build.GROUPS[group]
    kit = os.path.join(sdk_tree(group, into), 'Kits', 'FidelityFX')
    path = os.path.join(kit, g['dir'], 'include', 'gpu', header)
    text = open(path).read()
    a, b = change
    if text.count(a) != 1: raise SystemExit('%s: %r not found once' % (header, a))
    open(path, 'w').write(text.replace(a, b))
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


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('subject', choices=['pxsplit', 'hudcoarse', 'msad', 'nodist', 'hcbatch'])
    ap.add_argument('--huds', type=int, default=2)
    ap.add_argument('--fuzz', type=int, default=0)
    ap.add_argument('--big', type=int, default=0)
    ap.add_argument('--scenes', nargs='*', default=[])
    ap.add_argument('--neg', action='store_true')
    args = ap.parse_args(argv)
    t0 = time.time()
    small = [(1920, 1080, 1152, 648)] * args.fuzz
    big = [(3840, 2160, 2304, 1296)] * args.big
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
    if args.subject in ('msad', 'nodist', 'hcbatch'):
        neg = Tally()
        dict(msad=msad_main, nodist=nodist_main, hcbatch=hcbatch_main)[args.subject](args, tally, neg)
        print('census: %s' % ', '.join('%s %d' % kv for kv in tally.census.items()))
        args.neg = args.neg or neg.cases > 0
    ok =tally.fails == 0 and (not args.neg or neg.fails == 0)
    print('%d cases compared, %d different%s; %.0f s: %s' % (
        tally.cases, tally.fails, ', %d negative controls, %d not caught' % (neg.cases, neg.fails) if args.neg else '', time.time() - t0,
        'IDENTICAL' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

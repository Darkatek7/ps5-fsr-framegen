#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_OVCLEAN=1 on the PC: with LPZ's counter box and menu panel left in the previous frame (no restore of the frame on
screen), do the marks in the kept HUD coverage (tools/fsr/ov_mark.comp) and the saves under the boxes keep every pixel of
them out of the generated frame, and does the option change nothing when there is no box?

  tools/fsr/check-ovclean.py --selftest

Synthetic frames at the console's size (3840x2160, render 2304x1296): a textured scene moving by a whole number of display
pixels a frame (the game's vectors say so exactly, depth flat), the game's HUD layer (a static frame and an icon that
moves, composited from each frame's layer as the game does), in some cases an object with a motion of its own, and in the
previous frame LPZ's box drawn over all of that as overlay.comp draws it (its rectangle mixed with black by 0.6, glyph
strokes in white and green) and in one case the menu panel as menu.comp does (0.88 of a dark panel, an accent border, lines
of text), both at mklsfg.py's rectangles. The whole interpolation of int16 runs on lavapipe (tools/fsr/fichain.py with
FSR_DM, SIL, STILL, HUDPREV, HUDFALL, EDGEFIELD, STILLFIELD, LIGHT, LIGHTZ, SLIDE, PXLIGHT, PREVZ=6 and the border repair;
the optical flow computed once from the clean frames and given to every run, as the console's flow never sees the box:
its previous luma is the clean current frame of the list before). The kept coverage is hud_keep's of the previous frame's
layer (fichain.keep_hud); ov_mark.comp runs on lavapipe against the clean pixels under each rectangle (the saves, SAVE_OV
and SAVE_MN on the console) and must equal its numpy model. Per case six runs:
  oracle  the previous frame clean, the option off: what int16 makes with its restore (the box never reaches FSR);
  neg     the box in the previous frame, no marks, the option off: the restore simply left out (must show the box);
  ov      the box, the marks and the saves, FSR_OVCLEAN=1 (light_ov, pxl_mean[_rgb]_ov, both field passes' *_ov,
          pxl_apply[_band]_hud_ov);
  twin    the previous frame clean with the same marks and saves, FSR_OVCLEAN=1: what ov must make if no pixel of the
          box is read anywhere;
  nobox   the previous frame clean, no marks, FSR_OVCLEAN=1: must be oracle bit for bit;
  leak    ov with pxl_apply_hud in place of pxl_apply_hud_ov (the guard alone taken away, on ov's own inputs).
Every pass of ov must write what the same pass of twin writes, bit for bit (a digest of each pass's snapshot; the border
repair of the previous frame aside, which writes that frame itself), the generated frame included, and ov's light and
pxl_mean (the decisions that read the previous frame inside the boxes) must equal oracle's. The cost of the option, ov
against oracle, is the previous frame's taps on the box left out and the field passes' filter computed in the shader there:
reported, and every pixel of it must lie within twice the motion's half vector plus 4 pixels of a rectangle. "fragments"
are the pixels more than 2 pixels away from the rectangles where neg and oracle differ by more than 16 of 255. The cases:
the scene moving left, moving right and down, a nearer object under the menu, an object standing still on screen at the
background's depth across the counter's rectangle and across its right edge with the scene moving right (the game vector
field reads the previous frame's colour for its low priority and FSR_STILLFIELD's test, and writes half the motion from where
it reads), and a fast turn with int17's band rule (FSR_PXBAND: pxl_mean_rgb_ov, pxl_apply_band_hud_ov) where the previous
frame's sample of the screen's left band lies on the counter. In the first case also a run with stale saves (the current
frame's pixels under the rectangles, so both are marked whole): every pass must be twin's with those saves pasted into the
clean previous frame (the box still never read; a stale save only misleads the decisions), and every pixel that differs
from oracle must lie within twice the half vector plus 4 pixels of a rectangle.
Finally ov_mark alone with the kept image stored 2048 wide (1920 used) and both rectangles, the padding untouched.
Needs numpy, lavapipe and the kernels tools/fsr/build-test.sh builds (the image ps5fg-shaders); about 4 minutes."""
import gc, hashlib, os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fichain, ref

F = np.float32
W, H, RW, RH = 3840, 2160, 2304, 1296
GAME = dict(display=(W, H), render=(RW, RH))
FRAG = 16                                                  # of 255: "differs"
MARK = 191                                                 # ov_mark.comp's 0.75 as the R8 image stores it
COUNTER, MENU = fichain.OV_RECTS                           # mklsfg.py's OVX, OVY, OVW_, OVH_ and MNX, MNY, MNW_, MNH_
INT16 = dict(dm=True, sil=True, still=True, hud_fall=True, edgefield=True, stillfield=True, light=True, lightz=True,
             slide=True, pxlight=True, border=True, of='lite', prevz_test='k')
EXEMPT = ('border_repair (prev)',)                         # writes the previous frame itself, with or without the box
quiet = lambda *a: None


def grow(m, r):
    """A boolean mask grown by r pixels (a square of 2r + 1), by a separable running maximum."""
    def run1(a, axis):
        c = np.cumsum(np.moveaxis(a, axis, 0).astype(np.int32), 0)
        c = np.concatenate([np.zeros_like(c[:1]), c], 0)
        n = c.shape[0] - 1
        lo, hi = np.clip(np.arange(n) - r, 0, n), np.clip(np.arange(n) + r + 1, 0, n)
        return np.moveaxis((c[hi] - c[lo]) > 0, 0, axis)
    return run1(run1(m, 0), 1)


def bbox(m):
    ys, xs = np.nonzero(m)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None


def blocks(rng, h, w, lo=30, hi=226):
    """A texture of 8-pixel blocks, blurred once (check-hudprev.py's scene at twice its size)."""
    c = np.repeat(np.repeat(rng.integers(lo, hi, (h // 8 + 2, w // 8 + 2, 3)), 8, 0), 8, 1)[:h, :w].astype(F)
    return (c + np.roll(c, 1, 0) + np.roll(c, 1, 1) + np.roll(c, (1, 1), (0, 1))) / 4


def disc(L, cx, cy, r, col):
    """A round icon with a soft edge and a white core into the RGBA8 layer L (check-hudprev.py's), in its bounding box."""
    x0, y0, x1, y1 = cx - r - 2, cy - r - 2, cx + r + 3, cy + r + 3
    ys, xs = np.mgrid[y0:y1, x0:x1].astype(F)
    d = np.hypot(xs - cx, ys - cy)
    S = L[y0:y1, x0:x1]
    for rad, c in ((r, col), (r * 0.45, (255, 255, 255))):
        a = np.clip(rad + 0.5 - d, 0, 1)
        m = a > 0
        S[..., :3][m] = np.rint(np.asarray(c, F) * a[m, None] + S[..., :3][m] * (1 - a[m, None]))
        S[..., 3][m] = np.maximum(S[..., 3][m], np.rint(a[m] * 255)).astype(np.uint8)


def hud_layer(icon):
    L = np.zeros((H, W, 4), np.uint8)
    L[120:600, 3000:3640, :3] = 200; L[120:600, 3000:3640, 3] = 255; L[132:588, 3012:3628] = 0    # a static frame
    disc(L, icon[0], icon[1], 44, (230, 40, 40))
    return L


def composite(frame, layer):
    a = layer[..., 3:4].astype(F) / 255
    o = frame.copy()
    o[..., :3] = np.rint(layer[..., :3].astype(F) * a + frame[..., :3].astype(F) * (1 - a))
    return o


def scene(rng, m, obj=None):
    """(prev, cur) RGBA8 without any HUD, the game's vectors (render pixels, towards the previous frame) and depth. m: the
    background's motion, cur(p) = prev(p + m) in display pixels; obj: (x0, y0, w, h, mo, depth), a textured rectangle at
    (x0, y0) in the current frame, cur(p) = prev(p + mo) on it (reversed depth: the background is 0.01)."""
    P = 300
    can = blocks(rng, H + 2 * P, W + 2 * P)
    mx, my = m
    cur, prev = can[P:P + H, P:P + W].copy(), can[P - my:P - my + H, P - mx:P - mx + W].copy()
    rx = (np.arange(RW) + 0.5) * W / RW; ry = (np.arange(RH) + 0.5) * H / RH
    mv = np.empty((RH, RW, 2), F); mv[..., 0] = mx * RW / W; mv[..., 1] = my * RH / H
    dp = np.full((RH, RW), 0.01, F)
    if obj:
        x0, y0, w, h, (ox, oy), depth = obj
        t = blocks(rng, h, w, 120, 255)
        cur[y0:y0 + h, x0:x0 + w] = t
        prev[y0 + oy:y0 + oy + h, x0 + ox:x0 + ox + w] = t
        on = ((ry >= y0) & (ry < y0 + h))[:, None] & ((rx >= x0) & (rx < x0 + w))[None, :]
        mv[on] = (ox * RW / W, oy * RH / H); dp[on] = depth
    f = lambda c: np.concatenate([np.rint(c).astype(np.uint8), np.full(c.shape[:2] + (1,), 255, np.uint8)], -1)
    return f(prev), f(cur), mv.astype(np.float16), dp


def draw_counter(frame, rect):
    """overlay.comp's box: the rectangle mixed with black by 0.6, glyph strokes white (the first line) and green."""
    x, y, w, h = rect
    o = frame.copy()
    r = np.rint(o[y:y + h, x:x + w, :3].astype(F) * F(0.4))
    for k in range(6):                                     # digits: vertical and horizontal strokes of 4 pixels
        gx = 16 + 40 * k
        if gx + 24 > w: break
        col = (255, 255, 255) if k < 3 else (89, 255, 115)
        for yy in (12, 60):
            r[yy:yy + 4, gx:gx + 24] = col; r[yy:yy + 36, gx:gx + 4] = col; r[yy + 16:yy + 20, gx:gx + 24] = col
    o[y:y + h, x:x + w, :3] = r.astype(np.uint8)
    return o


def draw_menu(frame, rect):
    """menu.comp's panel: 0.88 of a dark gradient, a border mixed 0.85 towards the accent, lines of text."""
    x, y, w, h = rect
    o = frame.copy()
    bg = o[y:y + h, x:x + w, :3].astype(F) / 255
    gy = (np.arange(h, dtype=F) / max(1, h - 1))[:, None, None]
    c = bg * F(0.12) + ((1 - gy) * F([0.035, 0.045, 0.07]) + gy * F([0.015, 0.02, 0.03])) * F(0.88)
    edge = np.zeros((h, w), bool); edge[:3] = edge[-3:] = True; edge[:, :3] = edge[:, -3:] = True
    c[edge] = c[edge] * F(0.15) + F([0.20, 0.62, 1.00]) * F(0.85)
    for li in range(1, h // 48):                           # text: dashes on every line
        c[li * 48:li * 48 + 12, 48:w - 48:12] = F([0.62, 0.74, 0.88])
    o[y:y + h, x:x + w, :3] = np.rint(c * 255).astype(np.uint8)
    return o


def saves(frame):
    """The pixels under the two rectangles, as mklsfg.py's tail saves them into SAVE_OV and SAVE_MN."""
    return tuple(frame[y:y + h, x:x + w].copy() for x, y, w, h in (COUNTER, MENU))


def pasted(frame, sv):
    """frame with the saves sv in the two rectangles: what FSR_OVCLEAN=1 may read of the previous frame."""
    o = frame.copy()
    for (x, y, w, h), s_ in zip((COUNTER, MENU), sv): o[y:y + h, x:x + w] = s_
    return o


def digests(c):
    """(pass label, resource) -> a digest of what the pass wrote, from a chain run with snapshots, in the chain's order."""
    def h(v):                                              # an image, a buffer's words, or a mip chain's levels
        d = hashlib.sha1()
        for l in (v if isinstance(v, (list, tuple)) else [v]): d.update(np.ascontiguousarray(l).tobytes())
        return d.hexdigest()
    return {(st, k): h(v) for st, d in c.after.items() for k, v in d.items()}


def stages_differ(a, b):
    """The (pass, resource) whose snapshots differ between two chains' digests, in the chain's order, EXEMPT aside;
    a pass in one chain only counts as differing."""
    return [k for k in list(a) + [k for k in b if k not in a] if k[0] not in EXEMPT and a.get(k) != b.get(k)]


def mark_model(prev, clean, rect, kept):
    """ov_mark.comp in numpy: the kept texel q at MARK where one of its display pixels 2q + (0..1, 0..1) inside the
    rectangle differs from the clean copy (clean: the rectangle's pixels); other texels untouched."""
    x, y, w, h = rect
    k = kept.copy()
    kh, kw = k.shape
    d = np.zeros((2 * kh, 2 * kw), bool)
    d[y:y + h, x:x + w] = (prev[y:y + h, x:x + w] != clean).any(-1)
    k[d.reshape(kh, 2, kw, 2).any((1, 3))] = MARK
    return k


def mark_gpu(prev, clean, rect, kept, used):
    """ov_mark.comp on lavapipe, as sequence.py dispatches it (push rx, ry, rw, rh, kw, kh); kept is the stored image."""
    x, y, w, h = rect
    img = ref.Img('r8', kept)
    gx, gy = ((x + w - 1) >> 1) - (x >> 1) + 1, ((y + h - 1) >> 1) - (y >> 1) + 1
    ref.run('ov_mark', (fichain.cd(gx, 8), fichain.cd(gy, 8), 1),
            {'prev_color': ref.Img('rgba8', prev), 'clean': ref.Img('rgba8', clean), 'kept': img}, push=[x, y, w, h, used[0], used[1]])
    return img.data.copy()


def leak_run(c, band):
    """pxl_apply without its guard (pxl_apply[_band]_hud) on chain c's own inputs: c's output as fi_inpainting left it,
    c's pxl_mean, field, mask and HUD layer, as fichain dispatches pxl_apply."""
    (dw, dh), (rw, rh) = c.g['display'], c.g['render']
    c._set('output', c.after['fi_inpainting']['output'])
    c.dispatch('pxl_apply' + ('_band' if band else '') + '_hud', (fichain.cd(dw, 8), fichain.cd(dh, 8)),
               {'prev_color': 'prev_color', 'cur_color': 'cur_color', 'game_motion_vector_field_x': 'game_motion_vector_field_x',
                'game_motion_vector_field_y': 'game_motion_vector_field_y', 'disocclusion_mask': 'disocclusion_mask',
                'pxl_mean': 'pxl_mean', 'rw_output': 'output', 'hud_layer': 'hud_layer'},
               'pxl_apply (no guard)', push=[dw, dh, rw, rh, dw // 4, dh // 4])
    return c.get('output')[..., :3].astype(np.int32)


def selftest():
    rng = np.random.default_rng(23)
    bad = []
    def need(cond, what):
        print('  %s: %s' % ('ok' if cond else 'FAIL', what))
        if not cond: bad.append(what)
    cases = [('counter, the scene moving left', (48, 0), None, [COUNTER], False),
             ('counter, the scene moving right and down', (-48, -32), None, [COUNTER], False),
             ('menu and counter, a nearer object under the menu', (64, 16), (2400, 1200, 600, 500, (-20, 0), 0.05), [COUNTER, MENU], False),
             ('counter, an object standing still on screen across it', (48, 0), (200, COUNTER[1] + 32, 300, 140, (0, 0), 0.01), [COUNTER], False),
             ('counter, a still object across its right edge, the scene moving right', (-48, 0), (250, COUNTER[1] + 32, 300, 140, (0, 0), 0.01), [COUNTER], False),
             ('counter at a fast turn, the band rule (FSR_PXBAND)', (240, 0), None, [COUNTER], True)]
    leaks, t0 = 0, time.time()
    for ci, (name, m, obj, rects, band) in enumerate(cases):
        t = time.time()
        s_prev, s_cur, mv, dp = scene(rng, m, obj)
        Lp, Lc = hud_layer((1400, 800)), hud_layer((1400, 832))         # the icon moves 32 pixels down
        clean = composite(s_prev, Lp); cur = composite(s_cur, Lc)
        boxed = clean
        for r in rects: boxed = (draw_menu if r == MENU else draw_counter)(boxed, r)
        sv = saves(clean)
        K = fichain.keep_hud(Lp)                                         # hud_keep's coverage of the previous frame
        Ks = np.pad(K, ((0, 0), (0, 2048 - K.shape[1])))                 # stored 2048 wide, as on the console
        M, Mclean = Ks, Ks
        for r, s_ in zip((COUNTER, MENU), sv):                          # the console runs both passes in every list
            M2 = mark_gpu(boxed, s_, r, M, K.shape[::-1])
            need(np.array_equal(M2, mark_model(boxed, s_, r, M)), '%s: ov_mark is its model (rectangle %s)' % (name, r))
            M, Mclean = M2, mark_gpu(clean, s_, r, Mclean, K.shape[::-1])
        need(np.array_equal(Mclean, Ks), '%s: ov_mark on a previous frame without the box writes nothing' % name)
        need(not M[:, K.shape[1]:].any(), '%s: ov_mark leaves the padding alone' % name)
        KM = M[:, :K.shape[1]].copy()
        base = fichain.Chain(clean, cur, mv, dp, game=GAME, log=quiet, snapshots=False, dm=True, of='lite'); base.optical_flow()
        flow = base.get('optical_flow')
        pz = fichain.keep_prevz(dp, mv.astype(F))
        def chain(p, kept, ov, sv_=None, snap=False, given=None):
            g = {'optical_flow': flow}; g.update(given or {})
            c = fichain.Chain(p, cur, mv, dp, game=GAME, log=quiet, snapshots=snap, given=g, hud=Lc, hud_prev=kept, prevz=pz,
                              pxband=band, **INT16, **({'ovclean': True, 'ov_saves': sv_ or sv} if ov else {}))
            return c.run()
        out = lambda c: c.get('output')[..., :3].astype(np.int32)
        co = chain(clean, K, False, snap=True)
        o = dict(oracle=out(co)); lo = {st: co.after[st] for st in ('light', 'pxl_mean')}; del co
        cv = chain(boxed, KM, True, snap=True)
        o['ov'] = out(cv); lv = {st: cv.after[st] for st in ('light', 'pxl_mean')}; hv = digests(cv)
        o['leak'] = leak_run(cv, band); del cv
        ct = chain(clean, KM, True, snap=True)
        o['twin'] = out(ct); ht = digests(ct); del ct
        gc.collect()
        o['neg'], o['nobox'] = out(chain(boxed, K, False)), out(chain(clean, K, True))
        R = np.zeros((H, W), bool)
        for x, y, w, h in rects: R[y:y + h, x:x + w] = True
        away = ~grow(R, 2)
        f = int(np.ceil(np.hypot(*m) / 2))
        print('%s (motion %s px%s, rectangles %s): %d texels marked, %d runs in %.0f s'
              % (name, m, ', object %s' % (obj,) if obj else '', rects, int((KM == MARK).sum()), len(o) + 1, time.time() - t))
        for st in ('light', 'pxl_mean'):
            k = list(lv[st])[0]
            need(np.array_equal(lv[st][k], lo[st][k]), '%s: %s_ov on the boxed frame with the saves is %s on the clean frame, bit for bit' % (name, st, st))
        dn = np.abs(o['neg'] - o['oracle']).max(-1)
        frag = (dn > FRAG) & away
        print('  neg (no restore, no marks): %d fragment pixels outside the rectangles%s, largest %d'
              % (frag.sum(), ' in %s' % (bbox(frag),) if frag.any() else '', int(dn[away].max())))
        need(frag.sum() >= 100, '%s: the box left in the previous frame shows in the generated frame without the option' % name)
        dl = np.abs(o['leak'] - o['twin']).max(-1)
        leaks += int((dl > FRAG).sum())
        print('  leak (pxl_apply without its guard): %d pixels over %d (%d outside the rectangles), largest %d'
              % ((dl > FRAG).sum(), FRAG, ((dl > FRAG) & away).sum(), int(dl.max())))
        do = np.abs(o['ov'] - o['twin']).max(-1)
        print('  ov (FSR_OVCLEAN=1) against twin: generated frame %s' % ('bit for bit' if not do.any() else '%d pixels differ (%d over %d, %d outside the rectangles), largest %d'
              % ((do > 0).sum(), (do > FRAG).sum(), FRAG, ((do > 0) & away).sum(), int(do.max()))))
        sd = stages_differ(hv, ht)
        if ci == 0: print('  the passes compared: %s' % ', '.join(dict.fromkeys(k[0] for k in hv)))
        print('  ov against twin, pass by pass: %d snapshots of %d passes, %s' % (len(hv), len({k[0] for k in hv}),
              'all equal (but %s)' % ', '.join(EXEMPT) if not sd else 'differ: %s' % ', '.join('%s %s' % k for k in sd[:6])))
        need(not do.any() and not sd, '%s: no pixel of the box is read: every pass of ov writes what it writes in twin, bit for bit' % name)
        dr = np.abs(o['ov'] - o['oracle']).max(-1)
        res = dr > FRAG
        near = grow(R, 2 * f + 4)
        print('  cost, ov against oracle: %d pixels over %d%s (%d inside the rectangles), largest %d; %d differ at all; %s within %d pixels of a rectangle'
              % (res.sum(), FRAG, ' in %s' % (bbox(res),) if res.any() else '', (res & R).sum(), int(dr.max()), (dr > 0).sum(),
                 'all' if not ((dr > 0) & ~near).any() else 'NOT all', 2 * f + 4))
        need(not ((dr > 0) & ~near).any(), '%s: the option changes the picture only next to the box' % name)
        same = np.array_equal(o['nobox'], o['oracle'])
        print('  nobox: %s oracle' % ('bit for bit' if same else '%d pixels differ from' % (o['nobox'] != o['oracle']).any(-1).sum()))
        need(same, '%s: without the box the option changes nothing' % name)
        if ci == 0:                                                      # stale saves: the current frame's pixels under the boxes
            st_sv = saves(cur)
            Ms = Ks
            for r, s_ in zip((COUNTER, MENU), st_sv): Ms = mark_gpu(boxed, s_, r, Ms, K.shape[::-1])
            Ms = Ms[:, :K.shape[1]].copy()
            cs = chain(boxed, Ms, True, st_sv, snap=True); hs = digests(cs); os_ = out(cs); del cs
            cw = chain(pasted(clean, st_sv), Ms, True, st_sv, snap=True); hw = digests(cw); ow = out(cw); del cw
            gc.collect()
            sd = stages_differ(hs, hw)
            print('  stale saves against twin with them pasted in, pass by pass: %s' % (
                'all %d snapshots equal' % len(hs) if not sd and np.array_equal(os_, ow) else 'differ: %s' % ', '.join('%s %s' % k for k in sd[:6])))
            need(not sd and np.array_equal(os_, ow), '%s: with stale saves no pixel of the box is read either' % name)
            ds = np.abs(os_ - o['oracle']).max(-1)
            RB = np.zeros((H, W), bool)                                  # both saves are stale: both rectangles are marked
            for x, y, w, h in (COUNTER, MENU): RB[y:y + h, x:x + w] = True
            far = (ds > 0) & ~grow(RB, 2 * f + 4)
            print('  stale saves, cost against oracle: %d texels marked, %d pixels differ (%d over %d, %d inside the rectangles, '
                  'largest %d); %d more than %d pixels from a rectangle%s, largest there %d'
                  % (int((Ms == MARK).sum()), (ds > 0).sum(), (ds > FRAG).sum(), FRAG, ((ds > 0) & RB).sum(), int(ds.max()),
                     far.sum(), 2 * f + 4, ' in %s' % (bbox(far),) if far.any() else '', int(ds[far].max()) if far.any() else 0))
            need(not far.any(), '%s: stale saves change the picture only next to the rectangles' % name)
    print('pxl_apply without its guard, on the option\'s own inputs: %d pixels over %d in all cases' % (leaks, FRAG))
    # ov_mark with a kept image of random coverage, both rectangles
    cl = np.concatenate([np.rint(blocks(rng, H, W)).astype(np.uint8), np.full((H, W, 1), 255, np.uint8)], -1)
    bx = draw_menu(draw_counter(cl, COUNTER), MENU)
    k1 = np.pad((rng.random((H // 2, W // 2)) < 0.05).astype(np.uint8) * 255, ((0, 0), (0, 2048 - W // 2)))
    for r, s_ in zip((COUNTER, MENU), saves(cl)):
        g = mark_gpu(bx, s_, r, k1, (W // 2, H // 2))
        need(np.array_equal(g, mark_model(bx, s_, r, k1)), 'ov_mark over a random kept image is its model (rectangle %s)' % (r,))
        k1 = g
    need(not k1[:, W // 2:].any(), 'ov_mark leaves the padding alone')
    print('self-test %s (%.0f s)' % ('passed' if not bad else 'FAILED: %s' % '; '.join(bad), time.time() - t0))
    return 1 if bad else 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(selftest())
    raise SystemExit(__doc__)

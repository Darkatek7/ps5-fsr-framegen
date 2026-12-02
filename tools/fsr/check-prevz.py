#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_PREVZ=1, FSR_CAP=prevz: is the kept image a capture list reads a plausible previous frame?

  tools/fsr/check-prevz.py <capture folder> <manifest>
  tools/fsr/check-prevz.py --selftest      prevz_keep.comp on lavapipe against a numpy model; the test on synthetic
                                           kept images: the right previous frame, one a frame older, zeros

The capture holds two kept images (tools/fsr/prevz_keep.comp, half the render size, RGBA16F: the dilated vector in UV
pointing to the previous frame, the nearest and the farthest dilated depth of 2 x 2 render texels): prevz_cur, which the
capture list wrote from its own frame, and prevz_prev, the one it reads as the previous frame's (written by the list
before, if the history variants paired right; stream-measure.md, "Which frames the history variants pair (d1)").
Test: every moving texel p of the current one (at least 2 kept texels of motion) is carried by its vector to q = p + v;
it agrees with the kept previous frame when the nearest depth there is within 3% and the vector there within 1 + 0.2 |v|
kept texels (the same surface, moving alike). The same is measured with the previous frame one more frame's motion away
(q = p + 2 v): a right previous frame agrees at q and worse at p + 2 v; a frame one older agrees better at p + 2 v; zeros
agree nowhere. Verdict "plausible": at least 2000 moving texels, agreement 70% or more at q, and 15 points more than at
p + 2 v.
"""
import glob, json, os, sys
import numpy as np

MIN_MOVE, MIN_N, OK, GAIN = 2.0, 2000, 0.70, 0.15


def load(cap, man):
    m = json.load(open(man))
    E = {e['name']: e for e in m['images']}
    def img(n):
        e = E[n]
        f = glob.glob(os.path.join(cap, 'img%d_*.bin' % e['index']))
        assert f, 'no file for %s in %s' % (n, cap)
        a = np.fromfile(f[0], '<f2')[:e['stored_w'] * e['stored_h'] * 4].reshape(e['stored_h'], e['stored_w'], 4)
        return a[:e['h'], :e['w']].astype(np.float32)
    return img('prevz_cur'), img('prevz_prev')


def agree(C, P, k):
    """share of moving texels of C that P agrees with at p + k v; and their count"""
    H, W = C.shape[:2]
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    v = C[..., :2] * np.array([W, H], np.float32)        # kept texels
    mv = np.hypot(v[..., 0], v[..., 1])
    qx, qy = np.rint(x + k * v[..., 0]).astype(int), np.rint(y + k * v[..., 1]).astype(int)
    m = (mv >= MIN_MOVE) & (qx >= 0) & (qx < W) & (qy >= 0) & (qy < H) & np.isfinite(C).all(-1)
    for kk in (1, 2):                                    # the same texels for both distances
        ax, ay = np.rint(x + kk * v[..., 0]).astype(int), np.rint(y + kk * v[..., 1]).astype(int)
        m &= (ax >= 0) & (ax < W) & (ay >= 0) & (ay < H)
    if not m.any(): return 0.0, 0
    p = P[qy[m], qx[m]]
    c = C[m]
    dz = np.abs(p[:, 2] - c[:, 2]) <= 0.03 * np.maximum(c[:, 2], 1e-4) + 2e-6
    dv = np.hypot(*((p[:, :2] - c[:, :2]) * np.array([W, H], np.float32)).T) <= 1 + 0.2 * mv[m]
    return float((dz & dv).mean()), int(m.sum())


def judge(C, P, out=print):
    a1, n = agree(C, P, 1)
    a2, _ = agree(C, P, 2)
    zero = not np.any(P)
    ok = n >= MIN_N and a1 >= OK and a1 - a2 >= GAIN and not zero
    out('prevz: %d moving texels; the kept previous frame agrees at p + v in %.1f%%, at p + 2 v in %.1f%%%s: %s' % (
        n, 100 * a1, 100 * a2, ' (the kept image is all zero)' if zero else '',
        'plausible (the previous frame)' if ok else 'inconclusive (too little motion)' if n < MIN_N else
        'NOT the previous frame%s' % (': it agrees better one frame further (older)' if a2 > a1 else '')))
    return ok, a1, a2, n


def synth(k, H=324, W=576, seed=3):
    """kept image of frame k of a scene: a background whose depth has structure, panning 9 texels a frame, and a nearer
    box moving the other way at 5 texels a frame"""
    rng = np.random.default_rng(seed)
    big = rng.random((H, W + 400)).astype(np.float32)
    for _ in range(4): big = (big + np.roll(big, 1, 0) + np.roll(big, 1, 1) + np.roll(big, -1, 0) + np.roll(big, -1, 1)) / 5
    bg = 0.008 + 0.01 * (big - big.min()) / np.ptp(big)
    K = np.zeros((H, W, 4), np.float32)
    off = 200 - 9 * k
    K[..., 2] = K[..., 3] = bg[:, off:off + W]
    K[..., 0] = -9.0 / W                                  # to the previous frame: content moved right by 9 texels a frame
    bx = 150 + 5 * k
    K[100:220, bx:bx + 120, 2] = K[100:220, bx:bx + 120, 3] = 0.05 + 0.002 * np.arange(120)[None, :] / 120
    K[100:220, bx:bx + 120, 0] = -5.0 / W
    return K.astype(np.float16).astype(np.float32)


def keep_model(depth, mv):
    """prevz_keep.comp in numpy: per 2 x 2 render texels (clamped at the edge) the vector of the nearest (the largest
    depth, the first in the order (0, 0), (1, 0), (0, 1), (1, 1) on a tie), the largest depth and the smallest"""
    H, W = depth.shape
    KH, KW = (H + 1) // 2, (W + 1) // 2
    y, x = np.mgrid[0:KH, 0:KW]
    taps = [(np.minimum(2 * y + dy, H - 1), np.minimum(2 * x + dx, W - 1)) for dy, dx in ((0, 0), (0, 1), (1, 0), (1, 1))]
    d = np.stack([depth[t] for t in taps])
    best = np.zeros((KH, KW), int)
    for i in range(1, 4): best = np.where(d[i] > d[best, y, x], i, best)
    v = np.stack([mv[t] for t in taps])[best, y, x]
    return np.concatenate([v, d.max(0)[..., None], d.min(0)[..., None]], -1)


def half(x, rtz):
    """float32 to float16, to nearest or towards zero (the console's kernels truncate; CLAUDE.md, f32tof16)"""
    n = x.astype(np.float16)
    if rtz: n = np.where(np.abs(n.astype(np.float32)) > np.abs(x), np.nextafter(n, np.float16(0)), n)
    return n


def kernel_test():
    """prevz_keep.comp on lavapipe (tools/fsr/ref.py) against keep_model, on an odd render size"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ref
    rng = np.random.default_rng(5)
    RW, RH = 101, 67
    depth = (rng.random((RH, RW)) * 0.05).astype(np.float32)
    depth[10:20, 10:20] = 0.02                                       # ties
    mv = ((rng.random((RH, RW, 2)) - 0.5) * 0.02).astype(np.float16)
    KW, KH = (RW + 1) // 2, (RH + 1) // 2
    kept = ref.Img('rgba16f', size=(KW, KH))
    ref.run('prevz_keep', ((KW + 7) // 8, (KH + 3) // 4, 1), {'dilated_depth': ref.Img('r32f', depth), 'dilated_mv': ref.Img('rg16f', mv),
            'kept': kept}, push=[RW, RH, KW, KH, 2, 2])
    want = keep_model(depth, mv.astype(np.float32))
    got = kept.levels[0].view(np.uint16)
    rule = [r for r in (False, True) if np.array_equal(got, half(want, r).view(np.uint16))]
    print('  prevz_keep on lavapipe: %s (%dx%d from %dx%d)' % ('equal to the model, the depths rounded %s' % ('towards zero' if rule[0] else 'to nearest')
                                                               if rule else 'NOT equal to the model', KW, KH, RW, RH))
    return bool(rule)


def selftest():
    fails = 0 if kernel_test() else 1
    C = synth(10)
    for name, P, want in (('right', synth(9), True), ('stale by one', synth(8), False), ('zeros', np.zeros_like(C), False)):
        ok, a1, a2, n = judge(C, P, out=lambda s: print('  %s: %s' % (name, s)))
        good = ok == want and (name != 'stale by one' or a2 > a1)
        print('  %s: %s' % ('ok' if good else 'FAIL', name)); fails += not good
    print('selftest: %s' % ('PASS' if not fails else '%d FAILED' % fails))
    return not fails


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(0 if selftest() else 1)
    if len(sys.argv) != 3: sys.exit(__doc__)
    judge(*load(*sys.argv[1:]))

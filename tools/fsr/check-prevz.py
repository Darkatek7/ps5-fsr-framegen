#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_PREVZ=1, FSR_CAP=prevz: is the kept image a capture list reads the previous frame, and how old is it?

  tools/fsr/check-prevz.py <capture folder> <manifest>
  tools/fsr/check-prevz.py --selftest      prevz_keep.comp on lavapipe against a numpy model; the test on kept images
                                           rendered from a 3D scene (turns, a walker, standing, stale, accelerating, zeros)

The capture holds two kept images (tools/fsr/prevz_keep.comp, half the render size, RGBA16F: the dilated vector in UV
pointing to the previous frame, the nearest and the farthest dilated depth of 2 x 2 render texels): prevz_cur, which the
capture list wrote from its own frame (C), and prevz_prev, the one it reads as the previous frame's (P).

The test (stream-measure.md, "What the kept image is (run 70)"): for each age k = 0..3, where the point at texel p of C
was k frames ago and how deep it was there, from C alone; then how well P agrees with that.
  - Where: k steps of the point's own motion (q1 = p + v(p), q_k+1 = q_k + v(p) + c(q_k) - c(p), c the camera's part of
    the motion, from the homography below: a point that moves with the background follows the turn, one that moves on its
    own keeps its velocity; steady motion beyond one frame). Age 0 is P = C at p (the keep pass overwrote what the list
    was to read).
  - How deep: a camera turn keeps a point's distance from the camera and changes its view depth z = distance / |ray|,
    |ray| = sqrt(1 + (x / f)^2 + (y / f)^2) from the centre; reversed depth d = near / z, so d at q_k = d(p) |ray(q_k)| /
    |ray(p)|. The focal length f comes from C's vectors alone: a homography fitted to them (robustly; the camera's turn),
    and the f for which it is closest to a rotation (a vertical field of view 0.92 to 0.95 rad at run 70's fast turns);
    below 1 degree of turn, where f hardly matters, a field of view of 0.9 rad. A point that moves with the camera (the
    character in a third-person orbit) keeps its distance too, and its own vector says where it was.
  - Which texels: depth above 0 (not sky), at least 1 kept texel of motion, every q_k inside the image, and C's own depth
    differing by more than TOL within one frame's motion of p (only there can a wrong age show; flat ground agrees at any
    age). Agreement: |log d_P(q_k) - log d_pred| <= TOL, P sampled bilinearly.
Verdict: all-zero P: NOT; fewer than NMIN such texels: inconclusive (too little motion); the best age less than MARGIN
ahead of the second: inconclusive (the ages are not told apart); the best age 1 with OK or more: plausible; otherwise NOT
(and the age it fits better, in frames of the CURRENT motion: an older image under a camera that accelerated fits a
smaller age than its number of lists). Constants: TOL 3% (half floats 0.05%; the camera walking 5 cm in a frame changes the
depth of a point 10 m away by 0.5%, 1.7 m away by 3%), NMIN 500 (the binomial error of an agreement then at most 2.3
points, under a quarter of MARGIN), MARGIN 10 points, OK 50%. They were fixed before the test first ran on a capture and
not changed after; the depth model was (the homography's z ratio first, then the distance, after the orbiting character
of run 70's capture 2 missed by it).
When the capture holds FSR_CAP=pair's luma levels, a second line says which of them the kept images' depth edges match
(normalised correlation of the edge strength of log depth and of log luma at level 3, sky left out): independent of the
motion model; KEPT[j] and PYR[j] are written by the same list. It is information, not part of the verdict.
"""
import glob, json, os, sys
import numpy as np

TOL, NMIN, MARGIN, OK, AGES, FOV0 = 0.03, 500, 0.10, 0.50, (0, 1, 2, 3), 0.9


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


def bil(A, x, y):
    H, W = A.shape[:2]
    x = np.clip(x, 0, W - 1.001); y = np.clip(y, 0, H - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    if A.ndim == 3: fx, fy = fx[..., None], fy[..., None]
    return A[y0, x0] * (1 - fx) * (1 - fy) + A[y0, x0 + 1] * fx * (1 - fy) + A[y0 + 1, x0] * (1 - fx) * fy + A[y0 + 1, x0 + 1] * fx * fy


def nearest(A, x, y):
    H, W = A.shape[:2]
    return A[np.clip(np.rint(y).astype(int), 0, H - 1), np.clip(np.rint(x).astype(int), 0, W - 1)]


def homography(C, seed=1):
    """p -> p + v fitted to C's vectors (kept texels, origin at the centre), reweighted 8 times against what moves
    otherwise (inliers: within 3 median residuals); and the share of inliers"""
    H, W = C.shape[:2]
    y, x = np.mgrid[0:H, 0:W].astype(np.float64)
    v = C[..., :2].astype(np.float64) * [W, H]
    idx = np.flatnonzero((C[..., 2] > 0) & np.isfinite(v).all(-1) & (np.abs(v) < W).all(-1))
    if idx.size < 100: return np.eye(3), 0.0
    idx = np.random.default_rng(seed).choice(idx, min(40000, idx.size), replace=False)
    X, Y = (x.flat[idx] - W / 2) / W, (y.flat[idx] - H / 2) / W
    U, V = X + v[..., 0].flat[idx] / W, Y + v[..., 1].flat[idx] / W
    w, o, z = np.ones_like(X), np.ones_like(X), np.zeros_like(X)
    for _ in range(8):
        A = np.concatenate([np.stack([X, Y, o, z, z, z, -U * X, -U * Y], 1), np.stack([z, z, z, X, Y, o, -V * X, -V * Y], 1)])
        ww = np.concatenate([w, w])
        h = np.linalg.lstsq(A * ww[:, None], np.concatenate([U, V]) * ww, rcond=None)[0]
        Hm = np.append(h, 1).reshape(3, 3)
        q = Hm @ np.stack([X, Y, o])
        r = np.hypot(q[0] / q[2] - U, q[1] / q[2] - V) * W
        w = (r < max(3 * np.median(r), 0.5)).astype(float)
    S = np.diag([W, W, 1.0])                               # back to kept texels, origin at the centre
    return S @ Hm @ np.linalg.inv(S), float(w.mean())


def focal(C):
    """f in kept texels from C's vectors, the turn in degrees and the field of view it implies (vertical)"""
    H, W = C.shape[:2]
    Hm, _ = homography(C)
    best = None
    for fov in np.linspace(0.2, 2.0, 361):
        f = (H / 2) / np.tan(fov / 2)
        K = np.diag([f, f, 1.0])
        M = np.linalg.inv(K) @ Hm @ K
        M = M / np.cbrt(np.linalg.det(M))
        e = np.abs(M.T @ M - np.eye(3)).sum()
        if best is None or e < best[0]: best = (e, fov, f, M)
    _, fov, f, M = best
    a = np.array([M[2, 1] - M[1, 2], M[0, 2] - M[2, 0], M[1, 0] - M[0, 1]]) / 2   # sin of the angle times the axis
    turn = float(np.degrees(np.arcsin(min(1.0, np.linalg.norm(a)))))   # (the trace clips small angles of a near-rotation)
    if turn < 1: fov, f = FOV0, (H / 2) / np.tan(FOV0 / 2)
    return f, turn, fov, Hm


def ages(C, P, f=None):
    """agreement of P with C carried back by k = 0..3 frames; the texels counted; f, the turn, the field of view"""
    H, W = C.shape[:2]
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    turn = fov = None
    if f is None: f, turn, fov, Hm = focal(C)
    else: Hm = homography(C)[0]
    def cam(X, Y):                                         # the camera's part of the motion at (X, Y): the homography's
        q = np.einsum('ij,jyx->iyx', Hm, np.stack([X - W / 2, Y - H / 2, np.ones_like(X)]))
        return q[0] / q[2] + W / 2 - X, q[1] / q[2] + H / 2 - Y
    ray = lambda X, Y: np.sqrt(1 + ((X - W / 2) / f) ** 2 + ((Y - H / 2) / f) ** 2)
    v = C[..., :2] * np.array([W, H], np.float32)
    v = np.where(np.isfinite(v), v, 1e9)
    d = C[..., 2]
    ld = np.log(np.maximum(d, 1e-7))
    Q, inside = {}, np.ones((H, W), bool)
    cx0, cy0 = cam(x, y)
    for k in AGES:
        qx, qy = x.copy(), y.copy()
        for s in range(k):                                 # the point's own motion, plus how the camera's changes on the way
            ux, uy = cam(qx, qy)
            qx, qy = qx + v[..., 0] + ux - cx0, qy + v[..., 1] + uy - cy0
        Q[k] = qx, qy
        inside &= (qx >= 0) & (qx <= W - 1) & (qy >= 0) & (qy <= H - 1)
    struct = np.zeros((H, W), bool)
    for s in (-1, 1): struct |= np.abs(nearest(ld, x + s * v[..., 0], y + s * v[..., 1]) - ld) > TOL
    m = inside & (d > 0) & (np.hypot(v[..., 0], v[..., 1]) >= 1) & struct & (np.abs(v) < W).all(-1)
    n, a = int(m.sum()), {}
    for k, (qx, qy) in Q.items():
        if not n: a[k] = 0.0; continue
        got = P[..., 2][m] if k == 0 else bil(P[..., 2], qx[m], qy[m])
        want = d[m] * ray(qx[m], qy[m]) / ray(x[m], y[m])
        a[k] = float((np.abs(np.log(np.maximum(got, 1e-7)) - np.log(want)) <= TOL).mean())
    qx, qy = Q[1]                                         # information only: the other channels at age 1
    ux, uy = cam(qx, qy)
    m1 = (qx >= 0) & (qx <= W - 1) & (qy >= 0) & (qy <= H - 1) & (d > 0) & (np.hypot(v[..., 0], v[..., 1]) >= 1) & (np.abs(v) < W).all(-1)
    info = None
    if m1.any():
        pv = bil(P[..., :2], qx[m1], qy[m1]) * np.array([W, H], np.float32)
        want = np.stack([v[..., 0] + ux - cx0, v[..., 1] + uy - cy0], -1)[m1]
        okv = np.hypot(*(pv - want).T) <= 1 + 0.2 * np.hypot(*v[m1].T)
        far = bil(P[..., 3], qx[m1], qy[m1]); wf = C[..., 3][m1] * ray(qx[m1], qy[m1]) / ray(x[m1], y[m1])
        okf = np.abs(np.log(np.maximum(far, 1e-7)) - np.log(np.maximum(wf, 1e-7))) <= TOL
        info = int(m1.sum()), float(okv.mean()), float(okf.mean())
    return a, n, f, turn, fov, info


def judge(C, P, out=print, f=None):
    """(plausible, agreement at age 1, at age 2, texels, the verdict's word, the best age); check-fg.py uses [0]"""
    a, n, f, turn, fov, info = ages(C, P, f)
    zero = not np.any(P)
    best = max(AGES, key=lambda k: a[k])
    lead = a[best] - max(a[k] for k in AGES if k != best)
    if zero: word, why = 'NOT', 'NOT the previous frame (the kept image is all zero)'
    elif n < NMIN: word, why = 'inconclusive', 'inconclusive (too little motion)'
    elif lead < MARGIN: word, why = 'inconclusive', 'inconclusive (the ages are not told apart: the best, %d, leads by %.1f points)' % (best, 100 * lead)
    elif best == 1 and a[1] >= OK: word, why = 'plausible', 'plausible (the previous frame; %.1f points ahead of the next age)' % (100 * lead)
    elif best == 1: word, why = 'NOT', 'NOT the previous frame: it agrees at no age'
    else: word, why = 'NOT', 'NOT the previous frame: it fits %s better (%.1f points ahead)' % (
        'the current frame itself (age 0)' if best == 0 else '%d frames of the current motion' % best, 100 * lead)
    out('prevz: %d moving texels; the kept previous frame agrees at p + v in %.1f%%, at p + 2 v in %.1f%% (as the current '
        'frame %.1f%%, 3 frames %.1f%%)%s: %s' % (n, 100 * a[1], 100 * a[2], 100 * a[0], 100 * a[3],
                                                 '' if turn is None else '; turn %.2f deg, field of view %.2f rad%s' % (turn, fov, ' (assumed)' if turn < 1 else ''), why))
    if info: out('prevz: information, at age 1 over all %d moving texels: the nearest depth is what the verdict reads; the farthest '
                 'depth agrees in %.1f%%, the vector (the same steady motion, within 1 + 0.2 |v|) in %.1f%%' % (info[0], 100 * info[2], 100 * info[1]))
    return word == 'plausible', a[1], a[2], n, word, best


def luma(cap, man, C, P, out=print):
    """which of the pair stage's luma levels (level 3) the kept images' depth edges match; None without them"""
    m = json.load(open(man))
    E = {e['name']: e for e in m['images']}
    names = ['pair_cur_3', 'pair_prev_3'] + ['pair_pyr%d_3' % j for j in range(3)]
    if not all(nm in E for nm in names): return None
    def lum(nm):
        e = E[nm]
        f = glob.glob(os.path.join(cap, 'img%d_*.bin' % e['index']))
        a = np.fromfile(f[0], 'u1')[:e['stored_w'] * e['stored_h']].reshape(e['stored_h'], e['stored_w'])
        return a[:e['h'], :e['w']].astype(np.float32)
    def edge(a):
        g = np.zeros_like(a)
        g[1:-1, 1:-1] = np.hypot(a[1:-1, 2:] - a[1:-1, :-2], a[2:, 1:-1] - a[:-2, 1:-1])
        return g
    L = {nm: edge(np.log(lum(nm) + 4)) for nm in names}
    h, w = next(iter(L.values())).shape
    res = {}
    for which, A in (('current', C), ('previous', P)):
        s = A.shape[1] / w
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        d = bil(A[..., 2], (x + 0.5) * s - 0.5, (y + 0.5) * s - 0.5)
        k = d > 0
        for _ in range(3):                                 # sky and three texels around it left out
            k[1:] &= k[:-1].copy(); k[:-1] &= k[1:].copy(); k[:, 1:] &= k[:, :-1].copy(); k[:, :-1] &= k[:, 1:].copy()
        e = edge(np.log(np.maximum(d, 1e-6)))
        def ncc(b):
            p, q = e[k] - e[k].mean(), b[k] - b[k].mean()
            return float((p * q).sum() / max(np.sqrt((p * p).sum() * (q * q).sum()), 1e-12))
        res[which] = {nm: ncc(b) for nm, b in L.items()}
    nice = {'pair_cur_3': 'current buffer', 'pair_prev_3': 'previous buffer', 'pair_pyr0_3': 'PYR[0]', 'pair_pyr1_3': 'PYR[1]', 'pair_pyr2_3': 'PYR[2]'}
    out('luma: depth edges against luma edges (level 3): ' + '; '.join('%s kept image best %s (%s)' % (
        which, nice[max(r, key=r.get)], ', '.join('%s %.3f' % (nice[nm], c) for nm, c in r.items())) for which, r in res.items()))
    return res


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



def scene(W=576, H=324, fov=0.6, near=0.05):
    """a still world seen from one point: distance by direction (a far wall with relief, pillars 2 to 15 m away, a ledge);
    the field of view other than the check's assumed FOV0, so that the fit has to find it"""
    f = (H / 2) / np.tan(fov / 2)
    rng = np.random.default_rng(7)
    pil = [(a, rng.uniform(0.015, 0.06), rng.uniform(2, 15)) for a in np.linspace(-1.5, 3.0, 40) + rng.uniform(-0.04, 0.04, 40)]
    def dist(az, el):
        D = 40 + 8 * np.sin(5 * az) * np.cos(3 * el) + 4 * np.sin(23 * az + 2 * el)
        D = np.where((el > 0.05) & (el < 0.09), 8.0, D)
        for a, wd, r in pil:
            D = np.where((np.abs(az - a) < wd) & (el > -0.6) & (el < 0.4 - 0.01 * r), r, D)
        return D
    return f, near, dist


def render(sc, yaw, yaw_prev, W=576, H=324, walker=None):
    """kept image of a camera turned by yaw (rad) whose previous frame was at yaw_prev: vector in UV to the previous frame,
    nearest and farthest depth alike; walker: (x0, step) a figure 2.5 m away, 60 x 200 texels, moving step texels a frame"""
    f, near, dist = sc
    y, x = np.mgrid[0:H, 0:W].astype(np.float64)
    cx, cy = x - W / 2, y - H / 2
    r = np.sqrt(cx ** 2 + cy ** 2 + f ** 2)
    def world(yw, X, Y, Z):
        c, s = np.cos(yw), np.sin(yw)
        return c * X + s * Z, Y, -s * X + c * Z
    wx, wy, wz = world(yaw, cx, cy, np.full_like(cx, f))
    az, el = np.arctan2(wx, wz), np.arcsin(wy / r)
    D = dist(az, el)
    px, py, pz = world(-yaw_prev, wx, wy, wz)
    vx, vy = f * px / pz + W / 2 - x, f * py / pz + H / 2 - y
    d = near / (D * f / r)
    if walker is not None:
        x0, step = walker
        fig = (x >= x0) & (x < x0 + 60) & (y >= 100) & (y < 300)
        d = np.where(fig, near / (2.5 - 0.15 * np.cos((x - x0) / 60 * np.pi)), d)
        vx, vy = np.where(fig, -step, vx), np.where(fig, 0.0, vy)
    K = np.stack([vx / W, vy / H, d, d], -1)
    return K.astype(np.float16).astype(np.float32)


def selftest():
    fails = 0 if kernel_test() else 1
    sc = scene()
    def turn(w, t, k=1):                                   # the kept image of frame t - k + 1 under a steady turn w rad a frame
        return render(sc, w * (t - k + 1), w * (t - k))
    acc = lambda t: 0.004 * max(t, 0) ** 2                  # still until t = 0, then turning faster each frame
    walk = lambda t: render(sc, 0, 0, walker=(150 + 6 * t, 6))
    C_f, C_m, C_s = turn(0.08, 10), turn(0.006, 10), render(sc, 0, 0)
    cases = (
        ('fast turn, the previous frame', C_f, turn(0.08, 10, 2), 'plausible'),
        ('fast turn, the current frame itself (age 0)', C_f, C_f, 'NOT'),
        ('fast turn, two frames old', C_f, turn(0.08, 10, 3), 'NOT'),
        ('moderate turn, the previous frame', C_m, turn(0.006, 10, 2), 'plausible'),
        ('moderate turn, two frames old', C_m, turn(0.006, 10, 3), 'NOT'),
        ('a walker before a still background, the previous frame', walk(10), walk(9), 'plausible'),
        ('a walker, age 0', walk(10), walk(10), 'NOT'),
        ('a walker, two frames old', walk(10), walk(8), 'NOT'),
        ('standing, the previous frame', C_s, C_s, 'inconclusive'),
        ('an accelerating turn, three frames old', render(sc, acc(3), acc(2)), render(sc, acc(0), acc(-1)), 'NOT'),
        ('fast turn, zeros', C_f, np.zeros_like(C_f), 'NOT'))
    for name, C, P, want in cases:
        r = judge(C, P, out=lambda s: print('  %s: %s' % (name, s)))
        good = r[4] == want
        print('  %s: %s (want %s)' % ('ok' if good else 'FAIL', name, want)); fails += not good
    print('selftest: %s' % ('PASS' if not fails else '%d FAILED' % fails))
    return not fails


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(0 if selftest() else 1)
    if len(sys.argv) != 3: sys.exit(__doc__)
    C, P = load(*sys.argv[1:])
    judge(C, P)
    luma(sys.argv[1], sys.argv[2], C, P)

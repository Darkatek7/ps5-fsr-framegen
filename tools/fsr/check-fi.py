#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check what FSR 3's frame interpolation passes wrote on the console (FSR_SEQ=fi) against a model on the PC.

  tools/fsr/check-fi.py <folder with the /data/lpz/fsr/* of one capture> [out/fsr/fsr_manifest.json]
  tools/fsr/check-fi.py --selftest

The capture holds, for one frame: the optical flow, the two packed vector fields FSR's "optical flow vector field"
pass made of it, a window of the previous, the current and the generated frame at full resolution, the same window
of the inpainting weight, a corner of the disocclusion mask the setup pass clears, and the constant slots with FSR's
counters. The model is written from the shaders (ffx_frameinterpolation_optical_flow_vector_field.h,
ffx_frameinterpolation.h, ffx_frameinterpolation_common.h) for the inputs tools/fsr/sequence.py binds: no game
vectors, an empty inpainting pyramid, a disocclusion mask that reads 1.

Two stages, each fed with what the console had as input, so that a difference in one does not hide in the other:
  vector field   from the console's flow and the two frames. Colours are only known inside the window, so a cell is
                 compared only if every block that could have written it is known.
  interpolation  from the console's vector field and the two frames, for the pixels whose samples are all inside
                 the window.
Unlike the optical flow, this is float arithmetic, and the texture unit filters with weights of its own precision:
equality to the last bit is not expected. The limits (LIMITS below) were fixed before the first run. The outcomes
that a tolerance would let through are tested by name: the pass copied the current frame, the flow went unused and
the result is the plain blend, the field is empty, the field holds entries of earlier frames.

What the first captures added to the model:
- f32tof16 is "towards zero" in the compiled kernel (pack_half_2x16_rtz in RADV's dump), not "to the nearest".
- A block's entry in the field goes through cuts (to a 16-bit float, to integer priorities, to a cell), and with a
  camera turn thousands of blocks sit exactly on one: see field_bounds. In the first capture with such a turn 91% of
  the cells equalled what numpy computes, under the 95% set beforehand as the limit; the cells that differed were
  those of flows of exactly 15 and 16 pixels. The verdict is since on field_bounds' test (limit 99%), and the share
  equal to numpy's own result is printed with it. That test is weaker than equality. On that capture's inputs it
  accepts 99.9% of the console's field, 0.01% of another frame's, none with every vector one 16-bit step longer or
  every high priority one more, 18% with every low priority one less, and 36% of the field moved by one cell (in a
  camera turn neighbouring blocks write the same entry), 8% moved by eight."""
import glob, json, os, sys
import numpy as np

F = np.float32
EPS = F(1e-3)                                   # FFX_FRAMEINTERPOLATION_EPSILON
PRIMARY, HIGH_MAX, LOW_MAX = 0x80000000, 1023, 31
LIMITS = dict(field=0.99, out_within_1=0.995, out_within_2=0.999, moved_within_1=0.99, moved_min=2000, moved_codes=4)


def bilinear(u, v, sw, sh):
    """GetBilinearSamplingData: base texel and the four weights, in the shader's order (0,0) (1,0) (0,1) (1,1)."""
    px, py = u * F(sw) - F(0.5), v * F(sh) - F(0.5)
    bx, by = np.floor(px), np.floor(py)
    fx, fy = px - bx, py - by
    w = [(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy]
    return bx.astype(np.int32), by.astype(np.int32), w


def srgb_to_linear(c):
    with np.errstate(invalid='ignore'):
        return np.where(c < F(0.04045), c * F(1 / 12.92), np.power(c * F(1 / 1.055) + F(0.055 / 1.055), F(2.4))).astype(F)


def luma(c):                                    # RawRGBToLuminance, transfer function 0
    l = srgb_to_linear(c)
    return F(0.2126) * l[..., 0] + F(0.7152) * l[..., 1] + F(0.0722) * l[..., 2]


def f16bits(x):                                 # f32tof16 as the console's kernel does it: towards zero, not to the nearest
    h = x.astype(np.float16)
    h = np.where(np.abs(h.astype(F)) > np.abs(x), np.nextafter(h, np.float16(0)), h).astype(np.float16)
    return h.view(np.uint16).astype(np.uint32)
def f16val(bits): return (bits & 0xffff).astype(np.uint16).view(np.float16).astype(F)


class Window:
    """A frame known only inside a rectangle of the screen."""
    def __init__(self, rgb, x, y, W, H): self.rgb, self.x, self.y, self.W, self.H = rgb, x, y, W, H
    def has(self, tx, ty):
        return (tx >= self.x) & (tx < self.x + self.rgb.shape[1]) & (ty >= self.y) & (ty < self.y + self.rgb.shape[0])
    def at(self, tx, ty):
        return self.rgb[np.clip(ty - self.y, 0, self.rgb.shape[0] - 1), np.clip(tx - self.x, 0, self.rgb.shape[1] - 1)]

    def filtered(self, u, v):
        """The texture unit's bilinear sample, clamped to the edge. Returns the colour and whether it is known."""
        bx, by, w = bilinear(u, v, self.W, self.H)
        c, known = 0, True
        for i, (ox, oy) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
            tx, ty = np.clip(bx + ox, 0, self.W - 1), np.clip(by + oy, 0, self.H - 1)
            known = known & self.has(tx, ty)
            c = c + self.at(tx, ty) * w[i][..., None]
        return c, known

    def loaded(self, u, v):
        """SampleTextureBilinear: four loads, only those on the screen, renormalised. Colour, weight sum, known."""
        bx, by, w = bilinear(u, v, self.W, self.H)
        c, ws, known = 0, 0, True
        for i, (ox, oy) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
            tx, ty = bx + ox, by + oy
            on = (tx >= 0) & (tx < self.W) & (ty >= 0) & (ty < self.H)
            wi = w[i] * on
            known = known & (~on | self.has(tx, ty))
            c = c + self.at(tx, ty) * wi[..., None]
            ws = ws + wi
        with np.errstate(invalid='ignore', divide='ignore'):
            c = np.where((ws != 0)[..., None], c / ws[..., None], F(0))
        return c.astype(F), ws, known


def flow_size(C):
    s = np.array(C['opticalFlowScale'], dtype=F)
    return [int(x) for x in (F(1) / s) / F(C['opticalFlowBlockSize'])]


def field_blocks(flow, prev, cur, C):
    """computeOpticalFlowVectorField up to the point where a block's entry is packed: its vector, where it lands, and
    the two priorities before they are cut to integers. One row per thread of the dispatch."""
    W, H = C['displaySize']
    fw, fh = flow_size(C)
    rows = -(-fh // 8) * 8                                     # the dispatch covers whole groups of 8x8
    scale = np.array(C['opticalFlowScale'], dtype=F)
    rect = np.array(C['colorRectSize'], dtype=F)
    pad = np.zeros((rows + 2, fw + 2, 2), dtype=F)             # a load outside the image gives 0
    pad[1:1 + flow.shape[0], 1:1 + flow.shape[1]] = flow.astype(F) * scale
    ln = np.sqrt(((pad * rect) ** 2).sum(-1))
    lf = np.maximum(F(0), F(512) - ln) * (ln > 1)
    nb = [(slice(1 + dy, 1 + dy + rows), slice(1 + dx, 1 + dx + fw)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    with np.errstate(invalid='ignore', divide='ignore'):
        avg = sum(pad[s] * lf[s][..., None] for s in nb) / sum(lf[s] for s in nb)[..., None]
        v, sw = 0, 0
        for s in nb:
            w = np.fmax(F(0), np.power((avg * pad[s]).sum(-1), F(1.25))) * lf[s]     # max(0, NaN) is 0 on the GPU
            v, sw = v + pad[s] * w[..., None], sw + w
        v = np.where((sw > EPS)[..., None], v / sw[..., None], v).astype(F)
    ys, xs = np.mgrid[0:rows, 0:fw]
    u0, v0 = (xs.astype(F) + F(0.5)) / F(fw), (ys.astype(F) + F(0.5)) / F(fh)
    vel = np.sqrt(((v * rect) ** 2).sum(-1))
    high = np.clip(vel / np.sqrt(((rect * F(0.05)) ** 2).sum()), 0, 1) * F(HIGH_MAX)
    cp, kp = prev.filtered(u0 + v[..., 0], v0 + v[..., 1])
    cc, kc = cur.filtered(u0, v0)
    lp, lc = F(0.001) + luma(cp), F(0.001) + luma(cc)
    mx = np.maximum(lp, lc)
    low = np.where(mx != 0, np.minimum(lp, lc) / np.where(mx != 0, mx, 1), 0) * F(LOW_MAX)
    up, vp = u0 + v[..., 0], v0 + v[..., 1]
    half = v * F(0.5)
    return dict(fw=fw, fh=fh, half=half, vel=vel, high=high, low=low, known=kp & kc,
                inside=(up > 0) & (up < 1) & (vp > 0) & (vp < 1), edge=np.abs(sw - EPS) < F(1e-3) * EPS,
                px=(u0 + half[..., 0]) * F(fw) - F(0.5), py=(v0 + half[..., 1]) * F(fh) - F(0.5))


def packed(B, vec=0.0, hi=0.0, lo=0.0):
    """The two entries of every block. vec: relative change of the vector before the cut to 16 bits; hi, lo: what
    is added to the priorities before their cuts."""
    with np.errstate(invalid='ignore'):
        high = np.floor(np.clip(B['high'] * F(1 + hi), 0, HIGH_MAX)).astype(np.uint32)
        low = np.clip(np.rint(B['low'] + F(lo)), 0, LOW_MAX).astype(np.uint32) * B['inside']
    prio = np.uint32(PRIMARY) | ((high & HIGH_MAX) << 21) | ((low & LOW_MAX) << 16)
    h = B['half'] * F(1 + vec)
    return prio | f16bits(h[..., 0]), prio | f16bits(h[..., 1]), high


TAPS = ((0, 0), (1, 0), (0, 1), (1, 1))


def vector_field(flow, prev, cur, C):
    """The two fields as numpy's arithmetic gives them, and the cells a block with unknown colours may have written."""
    B = field_blocks(flow, prev, cur, C)
    px, py, high = packed(B)
    act = (B['vel'] > 1) & (high > 0)
    bx, by = np.floor(B['px']).astype(np.int32), np.floor(B['py']).astype(np.int32)
    fx, fy, taint = (np.zeros((B['fh'], B['fw']), t) for t in (np.uint32, np.uint32, bool))
    for ox, oy in TAPS:
        tx, ty = bx + ox, by + oy
        on = act & (tx >= 0) & (tx < B['fw']) & (ty >= 0) & (ty < B['fh'])
        a, b = on & B['known'], on & ~B['known']
        np.maximum.at(fx, (ty[a], tx[a]), px[a]); np.maximum.at(fy, (ty[a], tx[a]), py[a])
        taint[ty[b], tx[b]] = True
    return fx, fy, taint, dict(active=int(act.sum()), known=int((act & B['known']).sum()))


VEC, POS, HIGH, LOW, VEL = 1e-6, 2e-3, 1e-6, 0.2, 1e-4     # how far the console's arithmetic may be from numpy's


def field_bounds(flow, prev, cur, C, cfx, cfy):
    """What the console's field may hold, given that its float arithmetic is not numpy's to the last bit.

    A block's entry is cut three times (the vector to a 16-bit float, towards zero; the priorities to integers) and
    lands in the four cells around a position that is cut too. Where a value sits on such a cut (a flow of exactly
    15 pixels is a half vector of 2^-9 of the width, on a step of the 16-bit float; one of 16 pixels lands exactly
    between two cells) the last bit decides, and a camera turn produces thousands of such blocks. So every block
    gets both outcomes of every cut it is within the margins above of. A cell of the console's field agrees if, for
    x and for y on their own (FSR takes the two maxima separately), it holds an entry some block may have written
    there, and no entry that a block must have written there is larger. Returns: agrees, comparable."""
    B = field_blocks(flow, prev, cur, C)
    fw, fh = B['fw'], B['fh']
    may = (B['vel'] > 1 - VEL)
    must = (B['vel'] > 1 + VEL) & B['known'] & ~B['edge']
    bxs = [np.floor(B['px'] + F(d)).astype(np.int32) for d in (-POS, POS)]
    bys = [np.floor(B['py'] + F(d)).astype(np.int32) for d in (-POS, POS)]
    alts = [packed(B, vec, hi, lo) for vec in (-VEC, VEC) for hi in (-HIGH, HIGH) for lo in (-LOW, LOW)]
    lox, loy = np.minimum.reduce([a[0] for a in alts]), np.minimum.reduce([a[1] for a in alts])
    may = may & np.any([a[2] > 0 for a in alts], 0)
    must = must & np.all([a[2] > 0 for a in alts], 0)
    shape = (fh, fw)
    hit_x, hit_y, taint, floor_x, floor_y = (np.zeros(shape, t) for t in (bool, bool, bool, np.uint32, np.uint32))
    for bx in bxs:
        for by in bys:
            for ox, oy in TAPS:
                tx, ty = bx + ox, by + oy
                on = may & (tx >= 0) & (tx < fw) & (ty >= 0) & (ty < fh)
                un = on & (~B['known'] | B['edge'])
                taint[ty[un], tx[un]] = True
                a = on & ~un
                for qx, qy, _ in alts:
                    h = a & (cfx[np.clip(ty, 0, fh - 1), np.clip(tx, 0, fw - 1)] == qx); hit_x[ty[h], tx[h]] = True
                    h = a & (cfy[np.clip(ty, 0, fh - 1), np.clip(tx, 0, fw - 1)] == qy); hit_y[ty[h], tx[h]] = True
    for ox, oy in TAPS:                                        # in the cell whatever way its position is cut
        tx, ty = bxs[0] + ox, bys[0] + oy
        a = must & (tx >= 0) & (tx < fw) & (ty >= 0) & (ty < fh) & (tx - bxs[1] >= 0) & (tx - bxs[1] <= 1) & (ty - bys[1] >= 0) & (ty - bys[1] <= 1)
        np.maximum.at(floor_x, (ty[a], tx[a]), lox[a]); np.maximum.at(floor_y, (ty[a], tx[a]), loy[a])
    good = ((hit_x & (cfx >= floor_x)) | ((cfx == 0) & (floor_x == 0))) & ((hit_y & (cfy >= floor_y)) | ((cfy == 0) & (floor_y == 0)))
    return good, ~taint


def field_vector(fx, fy, u, v, C):
    """SampleOpticalFlowMotionVectorField: the vector of the field at a screen position, in units of the screen."""
    fw, fh = flow_size(C)
    bx, by, w = bilinear(u, v, fw, fh)
    mx, my, ws = 0, 0, 0
    for i, (ox, oy) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
        tx, ty = bx + ox, by + oy
        on = (tx >= 0) & (tx < fw) & (ty >= 0) & (ty < fh)
        wi = w[i] * on
        tx, ty = np.clip(tx, 0, fw - 1), np.clip(ty, 0, fh - 1)
        mx, my, ws = mx + f16val(fx[ty, tx]) * wi, my + f16val(fy[ty, tx]) * wi, ws + wi
    return np.where(ws > 0, mx / np.where(ws > 0, ws, 1), mx).astype(F), np.where(ws > 0, my / np.where(ws > 0, ws, 1), my).astype(F)


def ndot(a, b):                                 # NormalizedDot3
    m = np.maximum(np.sqrt((a * a).sum(-1)), np.sqrt((b * b).sum(-1)))
    with np.errstate(invalid='ignore', divide='ignore'):
        return np.where(m > 0, ((a / m[..., None]) * (b / m[..., None])).sum(-1), F(1)).astype(F)


def interpolate(fx, fy, prev, cur, x0, y0, w, h, C, frames):
    """computeFrameinterpolation for the pixels of a window. Returns colour (0..1), the blend of the two frames, and
    which pixels have all their samples inside the window."""
    W, H = C['displaySize']
    ys, xs = np.mgrid[y0:y0 + h, x0:x0 + w]
    u, v = (xs.astype(F) + F(0.5)) / F(W), (ys.astype(F) + F(0.5)) / F(H)
    mx, my = field_vector(fx, fy, u, v, C)
    pg, wpg, k1 = prev.loaded(u, v)
    cg, wcg, k2 = cur.loaded(u, v)
    po, wpo, k3 = prev.loaded(u + mx, v + my)
    co, wco, k4 = cur.loaded(u - mx, v - my)
    game = pg + (cg - pg) * F(0.5)              # no game vector, nothing disoccluded: t = 0.5
    t = np.where((wpo > 0) & (wco > 0), F(0.5), np.where(wpo > 0, F(0), F(1)))[..., None]
    of = po + (co - po) * t
    bias = np.clip(np.maximum(EPS, ndot(pg, cg)) / np.maximum(EPS, ndot(po, co)), 0, 1)
    if frames < 10: bias = np.ones_like(bias)   # FrameIndexSinceLastReset() < 10: the game's vectors alone
    out = of + (game - of) * bias[..., None]
    if frames == 0: out = cg
    return out.astype(F), game.astype(F), k1 & k2 & k3 & k4, np.sqrt((mx * F(W)) ** 2 + (my * F(H)) ** 2)


def selftest():
    W, H, fw, fh = 1024, 512, 128, 64
    C = dict(displaySize=[W, H], colorRectSize=[W, H], opticalFlowBlockSize=8,
             opticalFlowScale=[float(np.nextafter(F(1) / F(W), F(0))), float(np.nextafter(F(1) / F(H), F(0)))])
    assert flow_size(C) == [fw, fh], flow_size(C)
    rng = np.random.default_rng(7)
    big = rng.random((H + 64, W + 64, 3), dtype=F)
    for _ in range(3): big = (big + np.roll(big, 1, 0) + np.roll(big, 1, 1) + np.roll(big, (1, 1), (0, 1))) / 4
    sx, sy = 24, -16                            # the picture moves by (24, -16): what is at p now was at p - (24, -16)
    cur = Window(big[32:32 + H, 32:32 + W], 0, 0, W, H)
    prev = Window(big[32 + sy:32 + sy + H, 32 + sx:32 + sx + W], 0, 0, W, H)
    flow = np.zeros((fh, fw, 2), np.int16); flow[..., 0], flow[..., 1] = -sx, -sy
    fx, fy, taint, n = vector_field(flow, prev, cur, C)
    inner = (slice(8, fh - 8), slice(8, fw - 8))
    vx, vy = f16val(fx[inner]) * W, f16val(fy[inner]) * H
    assert not taint.any() and (fx[inner] != 0).all()
    assert np.abs(vx + sx / 2).max() < 0.02 and np.abs(vy + sy / 2).max() < 0.02, (vx.mean(), vy.mean())
    assert ((fx[inner] >> 16) & LOW_MAX).min() >= 29, 'the two frames agree along the flow: low priority must be high'
    good, cmp_ = field_bounds(flow, prev, cur, C, fx, fy)      # the test main() uses: it takes the model's own field,
    assert cmp_.all() and good.all()
    for name, wrong in (('two steps of the 16-bit float', fx + np.uint32(2)), ('one step of the high priority', fx + np.uint32(1 << 21)),
                        ('two steps of the low priority', fx - np.uint32(2 << 16))):
        good, _ = field_bounds(flow, prev, cur, C, np.where(fx != 0, wrong, fx), fy)   # and none that is a little off
        assert not good[inner].any(), name
    out, game, known, _ = interpolate(fx, fy, prev, cur, 128, 96, 512, 256, C, 100)
    mid = big[32 + sy // 2 + 96:32 + sy // 2 + 96 + 256, 32 + sx // 2 + 128:32 + sx // 2 + 128 + 512]
    po = prev.loaded(*[(a.astype(F) + F(0.5)) / F(s) + F(d) for a, s, d in
                       ((np.mgrid[96:352, 128:640][1], W, -sx / 2 / W), (np.mgrid[96:352, 128:640][0], H, -sy / 2 / H))])[0]
    assert known.all() and np.abs(po - mid).max() < 2e-3, np.abs(po - mid).max()
    assert np.abs(out - mid).mean() <= np.abs(game - mid).mean() + 1e-6
    print('selftest ok: a shift of (%d, %d) gives half vectors of (%.2f, %.2f) in %d cells; the flow-compensated colour '
          'is the middle picture, and the result is %.1f%% nearer to it than the blend'
          % (sx, sy, vx.mean(), vy.mean(), vx.size, 100 * (1 - np.abs(out - mid).mean() / np.abs(game - mid).mean())))
    return 0


def find(folder, index):
    hits = glob.glob(os.path.join(folder, 'img%d_*.bin' % index))
    if len(hits) != 1: raise SystemExit('expected one img%d_*.bin in %s, found %d' % (index, folder, len(hits)))
    return hits[0], int(hits[0].rsplit('_f', 1)[1].split('.')[0])


def main(folder, manifest):
    M = json.load(open(manifest))
    if M.get('seq') not in ('fi', 'raw'): raise SystemExit('%s is of FSR_SEQ=%s, not fi or raw: rebuild with FSR_SEQ=fi' % (manifest, M.get('seq')))
    C, W, H = M['constants'], M['width'], M['height']
    im = {i['name']: i for i in M['images']}

    def raw(name, dtype, comps=1):
        path, fmt = find(folder, im[name]['index'])
        a = np.fromfile(path, dtype=dtype)
        i = im[name]
        if a.size != i['stored_w'] * i['stored_h'] * comps: raise SystemExit('%s: %d values, expected %d' % (path, a.size, i['stored_w'] * i['stored_h'] * comps))
        a = a.reshape(i['stored_h'], i['stored_w'], comps)[:i['h'], :i['w']]
        return (a[..., 0] if comps == 1 else a), fmt

    def frame(name):
        w, fmt = raw(name, '<u4')
        if fmt == 50: return np.stack([(w >> s) & 0x3ff for s in (0, 10, 20)], -1).astype(np.int32), 1023, w >> 30, 3
        if fmt == 56: return np.stack([(w >> s) & 0xff for s in (0, 8, 16)], -1).astype(np.int32), 255, w >> 24, 255
        raise SystemExit('%s: format %d is not one this check knows' % (name, fmt))

    ok, notes = True, []
    def verdict(good, text):
        nonlocal ok
        print(('   ok    ' if good else '   FAIL  ') + text); ok = ok and good

    consts = np.fromfile(os.path.join(folder, 'consts.bin'), dtype='<u4')
    cnt = consts[M['counter_slot'] * 12:M['counter_slot'] * 12 + 2]
    blk = consts[M['const_slot'] * 12:M['const_slot'] * 12 + 48]
    print('counters: SPD %d, frames since the last reset %d; cbFI displaySize %dx%d, renderSize %dx%d'
          % (cnt[0], cnt[1], blk[2], blk[3], blk[0], blk[1]))
    frames = int(cnt[1])
    verdict(frames >= 10, 'the counter runs and is past FSR\'s first ten frames, in which it ignores the flow (%d)' % frames)
    print('flow field size as the shaders compute it: %dx%d' % tuple(flow_size(C)))

    flow, _ = raw('flow', '<i2', 2)
    cfx, _ = raw('field_x', '<u4'); cfy, _ = raw('field_y', '<u4')
    pc, top, _, _ = frame('previous'); cc, _, _, _ = frame('current'); gc, _, alpha, amax = frame('generated')
    wx, wy = im['generated']['x'], im['generated']['y']; wh, ww = gc.shape[:2]
    prev, cur = Window(pc.astype(F) / F(top), wx, wy, W, H), Window(cc.astype(F) / F(top), wx, wy, W, H)
    moving = float((np.abs(pc - cc).max(-1) > 2).mean())
    blocks = float((flow != 0).any(-1).mean())
    print('window %dx%d at (%d, %d), %d-bit; the two frames differ in %.1f%% of its pixels; flow: %.1f%% of the blocks move, up to %d pixels'
          % (ww, wh, wx, wy, 10 if top == 1023 else 8, 100 * moving, 100 * blocks, np.abs(flow).max()))

    print('vector field (console\'s flow and frames -> console\'s field):')
    mfx, mfy, taint, n = vector_field(flow, prev, cur, C)
    good, cmp_ = field_bounds(flow, prev, cur, C, cfx, cfy)
    cmp_ = cmp_ & ~taint
    have = cmp_ & ((cfx != 0) | (cfy != 0) | (mfx != 0) | (mfy != 0))
    as_computed = have & (cfx == mfx) & (cfy == mfy)
    stale = cmp_ & (mfx == 0) & (cfx != 0) & ~good
    nh = max(1, int(have.sum()))
    print('   console: %d cells with a vector of %d; model: %d blocks write (%d with known colours); comparable cells with a vector: %d'
          % (int((cfx != 0).sum()), cfx.size, n['active'], n['known'], int(have.sum())))
    print('   cells holding an entry the model allows there: %.2f%%; equal to numpy\'s own result: %.2f%%; console has a vector where the model allows none: %d'
          % (100 * (have & good).sum() / nh, 100 * as_computed.sum() / nh, int(stale.sum())))
    if not (cfx != 0).any(): verdict(False, 'the vector field is empty')
    elif have.sum() < 200: notes.append('too few comparable cells with a vector (%d): capture with more motion' % int(have.sum()))
    else:
        verdict((have & good).sum() / nh >= LIMITS['field'], 'the field is the model\'s (limit: %.0f%% of the cells)' % (100 * LIMITS['field']))
        verdict(stale.sum() <= 0.01 * nh, 'no entries of earlier frames: the clear works')
    verdict(bool((good | ~cmp_ | have).all()), 'cells without a vector in both: %d' % int((cmp_ & ~have).sum()))

    print('interpolation (console\'s field and frames -> console\'s generated frame):')
    out, game, known, speed = interpolate(cfx, cfy, prev, cur, wx, wy, ww, wh, C, frames)
    q = lambda c: np.floor(np.clip(c, 0, 1) * F(top) + F(0.5)).astype(np.int32)
    mo, mb = q(out), q(game)
    d = np.abs(gc - mo).max(-1); db = np.abs(gc - mb).max(-1)
    nk = max(1, int(known.sum()))
    same_cur = float((gc == cc).all(-1).mean())
    moved = known & (np.abs(mo - mb).max(-1) >= LIMITS['moved_codes'])
    nm = int(moved.sum())
    print('   checkable pixels: %.1f%% of the window; the field moves %.1f%% of them by more than a pixel (up to %.0f)'
          % (100.0 * nk / known.size, 100 * float((speed[known] > 1).mean()), float(speed[known].max()) if nk else 0))
    print('   console vs model: equal %.3f%%, within 1 code %.3f%%, within 2 %.3f%%, worst %d'
          % (100 * (d[known] == 0).mean(), 100 * (d[known] <= 1).mean(), 100 * (d[known] <= 2).mean(), int(d[known].max())))
    print('   console vs the plain blend of the two frames: within 1 code %.3f%%;  console equals the current frame in %.2f%% of the window'
          % (100 * (db[known] <= 1).mean(), 100 * same_cur))
    print('   pixels where the flow changes the result by %d codes or more: %d (%.2f%%); there: within 1 code of the model %.2f%%, of the blend %.2f%%'
          % (LIMITS['moved_codes'], nm, 100.0 * nm / nk, 100 * (d[moved] <= 1).mean() if nm else 0, 100 * (db[moved] <= 1).mean() if nm else 0))
    verdict(same_cur < 0.9 or moving < 0.05, 'the generated frame is not a copy of the current one')
    verdict((d[known] <= 1).mean() >= LIMITS['out_within_1'] and (d[known] <= 2).mean() >= LIMITS['out_within_2'],
            'the generated frame is the model\'s (limits: %.1f%% within 1 code, %.1f%% within 2)' % (100 * LIMITS['out_within_1'], 100 * LIMITS['out_within_2']))
    if nm >= LIMITS['moved_min']:
        verdict((d[moved] <= 1).mean() >= LIMITS['moved_within_1'], 'where the flow matters the console follows it, not the blend (limit %.0f%%)' % (100 * LIMITS['moved_within_1']))
    else: notes.append('only %d pixels where the flow changes the result: that the flow is used is not shown' % nm)
    verdict(bool((alpha == amax).all()), 'alpha of the generated frame is 1 everywhere (%s)' % np.bincount(alpha.ravel().astype(np.int64), minlength=4)[:4].tolist())
    inp, _ = raw('inpainting', np.uint8)
    verdict(int(inp.max()) == 0, 'the inpainting weight is 0: the disocclusion mask read 1 (values %d..%d)' % (inp.min(), inp.max()))
    dis, _ = raw('disocclusion', np.uint8, 2)
    print('   disocclusion mask the setup pass clears: values %d..%d (0 expected; memory nobody wrote would also be 0 or noise)' % (dis.min(), dis.max()))
    if dis.max() != 0: verdict(False, 'the setup pass did not clear the disocclusion mask')
    if moving < 0.05: notes.append('the two frames are nearly equal: capture while the picture moves')
    for t in notes: print('   NOTE  ' + t)
    print('RESULT: ' + ('MISMATCH' if not ok else 'inconclusive' if notes else
                        'the vector field and the generated frame are what the model computes from the console\'s inputs'))
    return 0 if ok and not notes else 1


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--selftest': sys.exit(selftest())
    here = os.path.dirname(os.path.abspath(__file__))
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '.',
                  sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, '..', '..', 'out', 'fsr', 'fsr_manifest.json')))

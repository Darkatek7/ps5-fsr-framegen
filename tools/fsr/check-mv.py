#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads the game's motion vector and depth conventions from one capture of FSR_SEQ=mv, raw, in or tri.

  tools/fsr/check-mv.py <folder with the /data/lpz/fsr/* of one capture> [out/fsr/fsr_manifest.json] [--png out.png]

FSR's frame interpolation wants, for every render pixel, where that pixel was in the previous frame, as a fraction of
the screen: uv_previous = uv + vector * fMotionVectorScale. This script finds the scale (with its signs) for which
that holds: it fetches the previous frame at uv + vector * scale for every candidate and compares with the current
frame. The right one leaves a small part of the difference the unmoved frames have; the others leave more than that.
The frames are the final pictures (HUD, post-processing, 10-bit HDR code values), so "small" is not zero.

A capture may hold the vector texture read in several ways (see sequence.py); each is judged on its own, and a reading
that is not a vector field at all (texels that are no numbers, or longer than the screen) is called that.

It also prints what the depth looks like (range, how much is 0 = the far plane of a reversed depth buffer) and how far
the drawn area reaches into the textures, since the game may render to a part of them (dynamic resolution).
--png writes the readings, the depth and the current frame side by side, half size, for a look.

Capture while the camera moves. The files are game frames: keep them out of the repository. Needs numpy."""
import glob, json, os, struct, sys, zlib
import numpy as np

F = np.float32
VECTORS = ('game_vectors', 'game_vectors_up0', 'game_vectors_up1', 'game_vectors_up2', 'game_vectors_plain', 'game_vectors_v1', 'game_vectors_v2')


def load(folder, entry, dtype, channels=1):
    hits = glob.glob(os.path.join(folder, 'img%d_*.bin' % entry['index']))
    if len(hits) != 1: raise SystemExit('expected one img%d_*.bin in %s' % (entry['index'], folder))
    a = np.fromfile(hits[0], dtype=dtype)
    return a.reshape(entry['stored_h'], entry['stored_w'], channels)[:entry['h'], :entry['w']]


def luma10(words):                                   # 2:10:10:10 words -> a luma of the stored code values, 0..1
    r, g, b = (words & 1023).astype(F), ((words >> 10) & 1023).astype(F), ((words >> 20) & 1023).astype(F)
    return (F(0.25) * r + F(0.5) * g + F(0.25) * b) / F(1023)


def luma8(words):                                    # 8:8:8:8 words (SDR) -> the same
    r, g, b = (words & 255).astype(F), ((words >> 8) & 255).astype(F), ((words >> 16) & 255).astype(F)
    return (F(0.25) * r + F(0.5) * g + F(0.25) * b) / F(255)


def frame_luma(folder, entry):                       # a display buffer's copy: 10-bit words in HDR (file format 50), bytes in SDR (56)
    hit = glob.glob(os.path.join(folder, 'img%d_*.bin' % entry['index']))
    hdr = len(hit) == 1 and hit[0].endswith('_f50.bin')
    return (luma10 if hdr else luma8)(load(folder, entry, '<u4')[..., 0])


class Frame:
    """A frame, or a window of one: sample(x, y) in display pixels (texel centres at .5), and where that is known."""
    def __init__(self, img, x0=0, y0=0): self.img, self.x0, self.y0 = img, x0, y0
    def known(self, x, y):
        h, w = self.img.shape
        return (x >= self.x0 + 0.5) & (x <= self.x0 + w - 0.5) & (y >= self.y0 + 0.5) & (y <= self.y0 + h - 0.5)
    def sample(self, x, y):
        h, w = self.img.shape
        x, y = np.clip(x - self.x0 - F(0.5), 0, w - 1), np.clip(y - self.y0 - F(0.5), 0, h - 1)
        xa, ya = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
        xb, yb = np.minimum(xa + 1, w - 1), np.minimum(ya + 1, h - 1)
        fx, fy = (x - xa).astype(F), (y - ya).astype(F)
        i = self.img
        return (i[ya, xa] * (1 - fx) + i[ya, xb] * fx) * (1 - fy) + (i[yb, xa] * (1 - fx) + i[yb, xb] * fx) * fy


def png(path, rgb):
    h, w = rgb.shape[:2]
    raw = b''.join(b'\0' + rgb[y].tobytes() for y in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                           + ch(b'IDAT', zlib.compress(raw, 3)) + ch(b'IEND', b''))


def judge(name, raw, prev, cur, W, H, flow):
    """One reading of the vector texture. Returns the share of the frames' difference its best scale leaves, or None."""
    EH, EW = raw.shape[:2]
    mv = raw.astype(F)
    print('\n%s:' % name)
    if not raw.view(np.uint16).any(): print('   all zero: the game has no such descriptor, or nothing was read'); return None
    fin = np.isfinite(mv).all(-1) & (np.abs(mv).max(-1) < 4096)        # a vector longer than the texture is no vector
    mv = np.where(fin[..., None], mv, F(0))
    mag = np.hypot(mv[..., 0], mv[..., 1])
    print('   plausible texels %.2f%%; x %.2f..%.2f, y %.2f..%.2f; |v| mean %.2f, 99%% %.2f, max %.2f; zero in %.1f%%'
          % (100 * fin.mean(), mv[..., 0].min(), mv[..., 0].max(), mv[..., 1].min(), mv[..., 1].max(),
             mag[fin].mean(), np.percentile(mag[fin], 99), mag.max(), 100 * (mag == 0).mean()))
    smooth = (np.abs(np.diff(mv, axis=1)).max(-1) < 0.5).mean()
    print('   texels within half a pixel of their right neighbour: %.1f%%  (a vector field is smooth; noise is not)' % (100 * smooth))
    if fin.mean() < 0.99 or smooth < 0.5:
        print('   NOT a motion vector field as read this way'); return None
    yy, xx = np.mgrid[0:EH, 0:EW].astype(F)
    u, v = (xx + F(0.5)) / F(EW), (yy + F(0.5)) / F(EH)
    here = cur.known(u * W, v * H) & prev.known(u * W, v * H)
    c = cur.sample(u * W, v * H)
    still = np.abs(c - prev.sample(u * W, v * H))
    moving = here & (mag >= 1)
    print('   texels with a vector of a pixel or more, inside the captured frames: %.1f%%; the frames differ there by %.4f (of 1)'
          % (100 * moving.mean(), still[moving].mean() if moving.any() else 0))
    if moving.mean() < 0.03: print('   NOTE  little motion in this capture: the candidates will be hard to tell apart')
    best = None
    for sname, sx, sy in (('+1/w, +1/h', 1, 1), ('-1/w, -1/h', -1, -1), ('+1/w, -1/h', 1, -1), ('-1/w, +1/h', -1, 1)):
        for unit, (dw, dh) in (('texture', (EW, EH)), ('display', (W, H)), ('ndc', (2, -2))):
            pu, pv = u + mv[..., 0] * F(sx / dw), v + mv[..., 1] * F(sy / dh)
            inside = moving & prev.known(pu * W, pv * H)
            if inside.sum() < 1000: continue
            d = np.abs(c - prev.sample(pu * W, pv * H))
            res, base = d[inside].mean(), still[inside].mean()
            print('   scale (%s) of the %-8s leaves %6.1f%% of the difference (%.4f of %.4f), better in %5.1f%% of %d texels'
                  % (sname, unit, 100 * res / base, res, base, 100 * (d[inside] < still[inside]).mean(), inside.sum()))
            if best is None or res / base < best[0]: best = (res / base, sname, unit)
    if best: print('   best: scale (%s) of the %s, leaving %.1f%%' % (best[1], best[2], 100 * best[0]))
    if flow is not None:                              # FSR's optical flow of the same two frames, display pixels per 8x8 block
        fh, fw = flow.shape[:2]
        gy, gx = ((np.arange(fh) + F(0.5)) * EH / fh).astype(int), ((np.arange(fw) + F(0.5)) * EW / fw).astype(int)
        g = mv[gy][:, gx]
        both = (np.abs(flow).max(-1) >= 4) & (np.hypot(g[..., 0], g[..., 1]) >= 2)
        if both.sum() >= 200:
            for a, nm in ((0, 'x'), (1, 'y')):
                k = (flow[..., a][both] * g[..., a][both]).sum() / max(1e-9, (g[..., a][both] ** 2).sum())
                print('   optical flow %s = %+.3f * vector %s (least squares, %d blocks; the sizes\' ratio is %.3f)'
                      % (nm, k, nm, both.sum(), (W / EW, H / EH)[a]))
    return best[0] if best else None


def main(folder, manifest, picture):
    M = json.load(open(manifest))
    if M.get('seq') not in ('mv', 'raw', 'in', 'tri'):          # tri: game_vectors are frame k + 1's, previous_full k
        raise SystemExit('%s is of FSR_SEQ=%s, not mv, raw, in or tri' % (manifest, M.get('seq')))
    E = {i['name']: i for i in M['images']}
    W, H = M['width'], M['height']
    full = 'previous_full' in E
    pe, ce = (E['previous_full'], E['current_full']) if full else (E['previous'], E['current'])
    prev, cur = (Frame(frame_luma(folder, e), e.get('x', 0), e.get('y', 0)) for e in (pe, ce))
    dp = load(folder, E['game_depth'], '<f4')[..., 0]               # rawdpf: the float's bits
    EH, EW = dp.shape
    print('textures %dx%d, display %dx%d, frames captured: %dx%d at (%d, %d)' % (EW, EH, W, H, pe['w'], pe['h'], pe.get('x', 0), pe.get('y', 0)))
    print('depth: %.3g..%.3g; exactly 0 in %.1f%%; above 1 in %.2f%%; negative in %.2f%%; median %.4g'
          % (dp.min(), dp.max(), 100 * (dp == 0).mean(), 100 * (dp > 1).mean(), 100 * (dp < 0).mean(), np.median(dp)))
    ys, xs = np.nonzero(dp != 0)
    if len(xs): print('  last column and row with a depth: %d, %d (the drawn area, if smaller than the texture)' % (xs.max() + 1, ys.max() + 1))
    rows = dp[:EH // 8 * 8].reshape(8, EH // 8, EW).mean((1, 2))
    print('  mean depth by eighths of the height, top to bottom: ' + ' '.join('%.4f' % r for r in rows)
          + '   (reversed depth: 0 is far, so the sky is small and the ground before the camera large)')
    flow = load(folder, E['flow'], '<i2', 2).astype(F) if 'flow' in E else None
    readings, result = {}, {}
    for name in VECTORS:
        if name not in E: continue
        readings[name] = load(folder, E[name], '<f2', 2)            # rawmvf: the two halfs as they are
        result[name] = judge(name, readings[name], prev, cur, W, H, flow)
    names = list(readings)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if readings[a].view(np.uint16).any() and readings[b].view(np.uint16).any():
                print('%s and %s: equal in %.2f%% of the texels' % (a, b, 100 * (readings[a].view(np.uint16) == readings[b].view(np.uint16)).all(-1).mean()))
    good = {k: v for k, v in result.items() if v is not None}
    print('\nRESULT: ' + ('; '.join('%s is a vector field (best scale leaves %.0f%%)' % (k, 100 * v) for k, v in good.items())
                          if good else 'no reading of the vector texture is a vector field'))
    if picture:
        g = lambda v: np.repeat(np.clip(v, 0, 255).astype(np.uint8)[..., None], 3, 2)
        tiles = []
        for name in names:                             # x and y as grey around 128, 8 units a pixel
            m = readings[name][::2, ::2].astype(F); m = np.nan_to_num(m, nan=0, posinf=0, neginf=0)
            tiles += [g(128 + 8 * m[..., 0]), g(128 + 8 * m[..., 1])]
        tiles.append(g(np.sqrt(np.sqrt(np.clip(dp[::2, ::2], 0, 1))) * 255))
        sx, sy = np.arange(EW // 2) * 2 * W // EW, np.arange(EH // 2) * 2 * H // EH      # the current frame at the same scale
        yy, xx = np.meshgrid(sy, sx, indexing='ij')
        tiles.append(g(np.where(cur.known(xx + 0.5, yy + 0.5), cur.sample((xx + 0.5).astype(F), (yy + 0.5).astype(F)) * 255, 0)))
        if len(tiles) % 2: tiles.append(np.zeros_like(tiles[0]))
        png(picture, np.concatenate([np.concatenate(tiles[i:i + 2], 1) for i in range(0, len(tiles), 2)], 0))
        print('picture: %s (per reading: x, y; then depth and the current frame)' % picture)


if __name__ == '__main__':
    args = sys.argv[1:]
    picture = None
    if '--png' in args: i = args.index('--png'); picture = args[i + 1]; del args[i:i + 2]
    if not args: raise SystemExit(__doc__)
    here = os.path.dirname(os.path.abspath(__file__))
    main(args[0], args[1] if len(args) > 1 else os.path.join(here, '..', '..', 'out', 'fsr', 'fsr_manifest.json'), picture)

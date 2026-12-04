#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check FSR 3's optical flow as the console computed it against a model of the same passes on the PC.

  tools/fsr/check-of.py <folder with the /data/lpz/fsr/*.bin of one capture> [out/fsr/fsr_manifest.json]
  tools/fsr/check-of.py --selftest          the model alone, on a picture moved by a known amount (FSR_OF full and lite)

The capture (tools/fsr/sequence.py, FSR_SEQ=of) holds, for one frame: both luma pyramids (current and previous frame,
levels 0 to 6), what the search and the filter wrote on each level, and the previous frame's luma computed once more
from the game's previous buffer. The model below is written from FSR's shaders (FidelityFX SDK 2.4.0,
framegeneration/fsr3/include/gpu/opticalflow), not derived from the console's output:

  pyramid   level n is the mean of 2^n x 2^n texels of level 0, rounded down (SPD keeps the sums in floats, exactly).
  search    per 8x8 block: the sum of absolute differences against the previous frame at the block's position, moved by
            the vector handed down from the level above plus each of 16x16 offsets (-8..7). The smallest sum wins; on a
            tie the smaller |dy|, then |dx|, then dy, then dx. Level 0 keeps no vector if not moving is as good.
            Positions clamp to the picture. (The plain sums are used: the header drops FSR's msad4 path unless
            FFX_PREFER_WAVE64 is defined before it, and glslang has no msad4.)
  filter    of the 3x3 vectors around a block, the one with the least sum of squared distances to the other eight.
  scale     a block of the finer level takes, of the 4 coarse vectors around it, the one whose 4x4 luma block (on the
            coarse level) matches best, doubled.
A texel outside an image reads 0 and a store outside is dropped: FSR's passes rely on both.

Each stage is compared from the console's own inputs to that stage, so a difference names one pass. The scale pass's
output is overwritten by the search of the level below, so it is checked through that search.

FSR_OF=lite (the manifest's "of"): the descent stops after level 1. Level 0's search and filter do not run, and level
1's scale pass writes FSR's flow (a capture image "scaled_0"), which is compared with the scale model of the console's
level-1 filter output, and the whole lite chain with the two level-0 pictures alone. Its vectors are the level-1 ones
doubled: even, in display pixels on level 0's grid."""
import glob, json, os, sys
import numpy as np

LEVELS = 7


def sizes(w, h):
    ls = [(w >> l, h >> l) for l in range(LEVELS)]
    fs = [((w + 7) // 8, (h + 7) // 8)]
    for _ in range(1, LEVELS): fs.append(((fs[-1][0] + 1) // 2, (fs[-1][1] + 1) // 2))
    return ls, fs


def pyramid(l0, n):
    b = 1 << n; h, w = l0.shape[0] >> n, l0.shape[1] >> n
    return (l0[:h * b, :w * b].reshape(h, b, w, b).astype(np.int64).sum(axis=(1, 3)) >> (2 * n)).astype(np.int32)


def fetch(img, y, x):                       # luma as the search and the scale pass read it: the position clamps
    h, w = img.shape
    return img[np.clip(y, 0, h - 1), np.clip(x, 0, w - 1)].astype(np.int16)


def search(cur, prv, hint, fsize, level0):
    fw, fh = fsize
    by, bx = np.mgrid[0:fh, 0:fw]
    vec = np.zeros((fh, fw, 2), np.int32) if hint is None else hint.astype(np.int32)
    d8 = np.arange(8); d24 = np.arange(24) - 8
    c = fetch(cur, (by * 8)[..., None, None] + d8[:, None], (bx * 8)[..., None, None] + d8[None, :])
    win = fetch(prv, (by * 8 + vec[..., 1])[..., None, None] + d24[:, None], (bx * 8 + vec[..., 0])[..., None, None] + d24[None, :])
    best = np.full((fh, fw), 0xffffffff, np.uint32)
    for oy in range(16):
        for ox in range(16):
            sad = np.abs(c - win[..., oy:oy + 8, ox:ox + 8]).sum(axis=(2, 3), dtype=np.uint32)
            np.minimum(best, (sad << 16) | (abs(oy - 8) << 12) | (abs(ox - 8) << 8) | (oy << 4) | ox, out=best)
    new = vec + np.stack([(best & 15).astype(np.int32) - 8, ((best >> 4) & 15).astype(np.int32) - 8], axis=-1)
    if level0:
        still = np.abs(c - fetch(prv, (by * 8)[..., None, None] + d8[:, None], (bx * 8)[..., None, None] + d8[None, :])).sum(axis=(2, 3), dtype=np.uint32)
        new[still <= (best >> 16)] = 0
    return new


def filt(src):
    fh, fw = src.shape[:2]
    pad = np.zeros((fh + 2, fw + 2, 2), np.int64); pad[1:-1, 1:-1] = src
    n = [pad[1 + yy:1 + yy + fh, 1 + xx:1 + xx + fw] for xx in (-1, 0, 1) for yy in (-1, 0, 1)]
    best = np.full((fh, fw), 0xffffffff, np.int64)
    for i in range(9):
        tmp = sum(((n[i] - n[j]) ** 2).sum(axis=-1) for j in range(9)) & 0xffffffff
        best = np.minimum(best, ((tmp << 4) & 0xffffffff) | i)
    pick = best & 15
    out = np.zeros((fh, fw, 2), np.int32)
    for i in range(9): out[pick == i] = n[i][pick == i]
    return out


def scale(flow, cur, prv, nsize):
    nfw, nfh = nsize; fh, fw = flow.shape[:2]
    gy, gx = np.mgrid[0:nfh, 0:nfw]
    d4 = np.arange(4)
    c = fetch(cur, (gy * 4)[..., None, None] + d4[:, None], (gx * 4)[..., None, None] + d4[None, :])
    best = np.full((nfh, nfw), 0xffffffff, np.uint32); out = np.zeros((nfh, nfw, 2), np.int32)
    for k in range(4):
        sx, sy = gx // 2 + (k % 2) - 1 + gx % 2, gy // 2 + (k // 2) - 1 + gy % 2
        inside = (sx >= 0) & (sx < fw) & (sy >= 0) & (sy < fh)
        v = np.where(inside[..., None], flow[np.clip(sy, 0, fh - 1), np.clip(sx, 0, fw - 1)], 0).astype(np.int32)
        p = fetch(prv, (gy * 4 + v[..., 1])[..., None, None] + d4[:, None], (gx * 4 + v[..., 0])[..., None, None] + d4[None, :])
        sad = np.abs(c - p).sum(axis=(2, 3), dtype=np.uint32)
        take = sad < best
        best[take] = sad[take]; out[take] = v[take] * 2
    return out


def chain(cur0, prv0, of='full'):
    """The whole model from two luma pictures: (search, filter) per level; filter[0] is FSR's optical flow. of='lite'
    (FSR_OF=lite): no search or filter on level 0, and filter[0] is level 1's scale output, which FSR then reads."""
    h, w = cur0.shape; ls, fs = sizes(w, h)
    cur = [pyramid(cur0, l) for l in range(LEVELS)]; prv = [pyramid(prv0, l) for l in range(LEVELS)]
    se, fi, hint = [None] * LEVELS, [None] * LEVELS, None
    for l in range(LEVELS - 1, -1 if of == 'full' else 0, -1):
        se[l] = search(cur[l], prv[l], hint, fs[l], l == 0)
        fi[l] = filt(se[l])
        if l: hint = scale(fi[l], cur[l], prv[l], fs[l - 1])
    if of == 'lite': fi[0] = hint
    return se, fi


def selftest():
    rng = np.random.default_rng(1)
    h, w, move = 1088, 1920, (37, -21)
    base = rng.integers(0, 256, (h // 4 + 64, w // 4 + 64)).astype(np.float64)
    base = np.kron(base, np.ones((8, 8)))                        # texture at several scales, so every level has something to match
    fine = rng.integers(0, 64, base.shape)
    pic = np.clip(base * 0.75 + fine, 0, 255).astype(np.int32)
    cur = pic[100:100 + h, 100:100 + w]
    prv = pic[100 - move[1]:100 - move[1] + h, 100 - move[0]:100 - move[0] + w]   # prv[p + move] == cur[p]
    se, fi = chain(cur, prv)
    flow = fi[0][8:-8, 8:-8].reshape(-1, 2)
    hit = float((flow == move).all(axis=1).mean())
    print('selftest: a picture moved by %s; %.2f%% of the inner blocks found exactly that' % (move, 100 * hit))
    # FSR_OF=lite: level 1's vectors doubled, so an odd move is found within one display pixel per axis, and the vectors
    # are even everywhere
    lflow = chain(cur, prv, 'lite')[1][0]
    inner = lflow[8:-8, 8:-8].reshape(-1, 2)
    lhit = float((np.abs(inner - move) <= 1).all(axis=1).mean())
    even = bool((lflow % 2 == 0).all())
    print('selftest, FSR_OF=lite: %.2f%% of the inner blocks within one pixel of it, every vector even: %s' % (100 * lhit, even))
    return 0 if hit > 0.98 and lhit > 0.98 and even else 1


def report(name, got, want, edge=2):
    ok = (got == want) if got.ndim == 2 else (got == want).all(axis=-1)
    inner = ok[edge:-edge, edge:-edge] if min(ok.shape) > 2 * edge else ok[:0, :0]
    n_in, n_edge = inner.size, ok.size - inner.size
    bad_in, bad_edge = int((~inner).sum()), int((~ok).sum()) - int((~inner).sum())
    print('  %-22s %4dx%-4d  inside %7d of %7d differ, edge %5d of %5d%s'
          % (name, got.shape[1], got.shape[0], bad_in, n_in, bad_edge, n_edge, '' if ok.all() else '   <-- DIFFERENT'))
    return bool(ok.all())


def main(folder, manifest):
    man = json.load(open(manifest))
    if man['seq'] != 'of': raise SystemExit('%s describes the "%s" sequence, not "of": rebuild with tools/fsr/build-test.sh' % (manifest, man['seq']))
    of = man.get('of', 'full')                              # FSR_OF=lite: no level-0 search and filter, scaled_0 is the flow
    if of not in ('full', 'lite'): raise SystemExit('FSR_OF=%s: no optical flow to check' % of)
    img = {}
    for e in man['images']:
        hits = glob.glob(os.path.join(folder, 'img%d_%dx%d_f%d.bin' % (e['index'], e['stored_w'], e['stored_h'], e['fmt'])))
        if len(hits) != 1: raise SystemExit('image %d (%s) is not in %s: capture and manifest are from different builds?' % (e['index'], e['name'], folder))
        if e['fmt'] == 5: a = np.fromfile(hits[0], np.uint8).reshape(e['stored_h'], e['stored_w'])[:e['h'], :e['w']].astype(np.int32)
        else: a = np.fromfile(hits[0], '<i2').reshape(e['stored_h'], e['stored_w'], 2)[:e['h'], :e['w']].astype(np.int32)
        img[e['name']] = a
    ls, fs = sizes(man['width'], man['height'])
    cur = [img['cur_%d' % l] for l in range(LEVELS)]; prv = [img['prev_%d' % l] for l in range(LEVELS)]
    lv = range(LEVELS) if of == 'full' else range(1, LEVELS)
    se = [img.get('search_%d' % l) for l in range(LEVELS)]; fi = [img.get('filter_%d' % l) for l in range(LEVELS)]
    ok = True
    if of == 'lite': print('FSR_OF=lite: level 0 has no search and no filter; FSR\'s flow is level 1\'s scale output (scaled_0)')

    print('the two frames')
    changed = float((cur[0] != prv[0]).mean())
    print('  luma %d..%d (current), %d..%d (previous); %.1f%% of the texels differ between them'
          % (cur[0].min(), cur[0].max(), prv[0].min(), prv[0].max(), 100 * changed))
    ok &= report('previous is previous', prv[0], img['prev_luma_again'])
    if man.get('perf2'):
        # FSR_PERF2=1: the search runs on v_mqsad_u32_u8 (ffx-msad.patch), whose sums leave a byte out where the block's
        # byte is 0, and the kernel adds those back. Only zero bytes tell that apart from the plain sum (or a mask on the
        # other operand), so the capture shows it only as far as the frames have them on the searched levels.
        d8 = np.arange(8); zc = zp = 0
        for l in lv:
            by, bx = np.mgrid[0:fs[l][1], 0:fs[l][0]]
            c = fetch(cur[l], (by * 8)[..., None, None] + d8[:, None], (bx * 8)[..., None, None] + d8[None, :])
            n, m = int((c == 0).any(axis=(2, 3)).sum()), int((prv[l] == 0).sum())
            zc += n; zp += m
            print('  FSR_PERF2: level %d, %d of %d blocks with a zero luma byte in the current frame, %d zero texels in the previous'
                  % (l, n, fs[l][0] * fs[l][1], m))
        if zc == 0 and zp == 0:
            print('  NOTE: no zero luma byte on any searched level: this capture cannot show the masked sums\' correction (capture a dark scene)')
    print('pyramid: each level against level 0')
    for l in range(1, LEVELS):
        ok &= report('current, level %d' % l, cur[l], pyramid(cur[0], l), 1)
        ok &= report('previous, level %d' % l, prv[l], pyramid(prv[0], l), 1)
    print('search and filter: each against the model fed with what the console had before that pass')
    for l in reversed(lv):
        hint = None if l == LEVELS - 1 else scale(fi[l + 1], cur[l + 1], prv[l + 1], fs[l])
        ok &= report('search%s, level %d' % ('' if hint is None else ' (and scale)', l), se[l], search(cur[l], prv[l], hint, fs[l], l == 0))
        ok &= report('filter, level %d' % l, fi[l], filt(se[l]))
    if of == 'lite':
        fi[0] = img['scaled_0']
        ok &= report('scale, level 1 -> 0', fi[0], scale(fi[1], cur[1], prv[1], fs[0]))
        odd = int((fi[0] % 2 != 0).any(axis=-1).sum())
        print('  the flow\'s vectors: %d blocks with an odd component (lite doubles level 1\'s: must be 0)%s' % (odd, '' if not odd else '   <-- DIFFERENT'))
        ok &= odd == 0
    print('the whole chain from the two level 0 pictures alone')
    ok &= report('optical flow', fi[0], chain(cur[0], prv[0], of)[1][0])

    flow = fi[0]; moving = float((flow != 0).any(axis=-1).mean())
    mag = np.abs(flow).max(axis=-1)
    print('the flow: %.1f%% of the %d blocks move; vectors %d..%d in x, %d..%d in y; median of the moving ones %.0f px'
          % (100 * moving, flow.shape[0] * flow.shape[1], flow[..., 0].min(), flow[..., 0].max(), flow[..., 1].min(), flow[..., 1].max(),
             float(np.median(mag[mag > 0])) if moving else 0.0))
    empty = changed < 0.05 or moving < 0.02
    if empty: print('WARNING: the two frames are (nearly) the same, so equal results prove little. Capture while the picture moves.')
    print('RESULT: ' + ('the console computed what the model computes' if ok and not empty else 'inconclusive' if ok else 'DIFFERENT'))
    return 0 if ok and not empty else 1


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--selftest': sys.exit(selftest())
    here = os.path.dirname(os.path.abspath(__file__))
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '.',
                  sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, '..', '..', 'out', 'fsr', 'fsr_manifest.json')))

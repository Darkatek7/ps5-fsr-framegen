#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_BORDER=repair (tools/fsr/border_repair.comp; tools/fsr/stream-measure.md, "The frame's border repaired") on the PC.

  tools/fsr/check-border.py --selftest
  tools/fsr/check-border.py --pc [--dm] <folder of an FSR_SEQ=in capture> <its manifest>

--selftest: the kernel (out/fsr/border_repair.spv, or LSFG_FSR_DIR) on lavapipe, on random frames of RGBA8 texels and
of the display's 2:10:10:10 words (every alpha value among them), at the display size and at two small odd sizes. Each
result must equal numpy's replication (the texel at (clamp(x, 2, w-3), clamp(y, 2, h-3))) in every texel: the outer two
rows and columns take the third, the corners its corner, and no other texel changes. A second run on the result must
change nothing (idempotent).

--pc: tools/fsr/fichain.py on a capture's frames, vectors and depth, three times: stock on the frames as captured, with
the repair (border=True: the kernel on lavapipe first, then every pass as it is), and stock on frames repaired by numpy
beforehand. The second and the third must be equal bit for bit in every image every pass left (the repair changes
nothing but the frames). Against stock: tools/fsr/check-hud.py's edge-line measure on its window (the display's top
right), the border of the generated frame (its outer rows and columns against the third), and the pixels changed by
more than 1 and 4 codes more than 40 pixels from an edge, also with the stock run's optical flow given to the repair
run (what changes through the flow, whose luma pyramid sees the border, and what through the other passes). --dm: every run with fi_disocclusion_mask_dm (FSR_DM=1).
The frames are game frames: nothing of them is written. Needs numpy and the container of tools/fsr/Dockerfile."""
import importlib.util, os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
K = 2                                                     # the rows and columns replaced at every edge


def repair(a):
    """numpy's replication: every texel takes the one at (clamp(x, K, w-1-K), clamp(y, K, h-1-K))."""
    h, w = a.shape[:2]
    return a[np.clip(np.arange(h), K, h - 1 - K)][:, np.clip(np.arange(w), K, w - 1 - K)]


def kernel(a, fmt):
    import ref
    h, w = a.shape[:2]
    img = ref.Img(fmt, a)
    ref.run('border_repair', (-(-(w + h) // 64), 1, 1), {'rw_frame': img}, push=[w, h])
    return img.data


def selftest():
    rng = np.random.default_rng(11)
    bad = 0
    for w, h in ((3840, 2160), (101, 37), (5, 5)):
        for fmt in ('rgba8', 'rgb10a2'):
            a = rng.integers(0, 256, (h, w, 4), dtype=np.uint8) if fmt == 'rgba8' else rng.integers(0, 2 ** 32, (h, w), dtype=np.uint64).astype(np.uint32)
            want = repair(a)
            t = time.time()
            got = kernel(a, fmt)
            again = kernel(got, fmt)
            texel = (lambda x: x.reshape(h, w, -1)) if fmt == 'rgba8' else (lambda x: x.reshape(h, w, 1))
            diff = np.any(texel(got) != texel(want), -1)
            moved = np.any(texel(got) != texel(a), -1)
            inner = np.zeros((h, w), bool); inner[K:h - K, K:w - K] = True
            ok = not diff.any() and not (moved & inner).any() and np.array_equal(again, got)
            print('%-7s %4dx%-4d replication %s (%d texels differ), %d texels changed, none inside: %s, a second run changes %d (%.1f s)%s' % (
                fmt, w, h, 'exact' if not diff.any() else 'WRONG', diff.sum(), moved.sum(), not (moved & inner).any(),
                np.any(texel(again) != texel(got), -1).sum(), time.time() - t, '' if ok else '  FAIL'))
            bad += not ok
    print('self-test %s' % ('passed' if not bad else 'FAILED (%d cases)' % bad))
    return 1 if bad else 0


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def pc(folder, manifest, dm=False):
    import fichain
    proto, hud = module('proto_fi', 'proto-fi.py'), module('check_hud', 'check-hud.py')
    prev, cur, mv, dp = proto.load_capture(folder, manifest)
    H, W = prev.shape[:2]
    quiet = lambda *a: None
    runs = {}
    for name, p, c, border in (('stock', prev, cur, False), ('repair', prev, cur, True), ('prerepaired', repair(prev), repair(cur), False)):
        t = time.time()
        runs[name] = fichain.Chain(p, c, mv, dp, log=quiet, snapshots=name != 'stock', border=border, dm=dm).run()
        print('%s: the chain in %.0f s' % (name, time.time() - t))
    a, b = runs['repair'], runs['prerepaired']
    labels = [k for k in a.after if not k.startswith('border_repair')]
    assert labels == list(b.after), (labels, list(b.after))
    eq = lambda x, y: (len(x) == len(y) and all(np.array_equal(p, q) for p, q in zip(x, y))) if isinstance(x, list) else np.array_equal(x, y)
    differ = [(l, r) for l in labels for r in a.after[l] if not eq(a.after[l][r], b.after[l][r])]
    same_frames = all(np.array_equal(a.get(n), b.get(n)) for n in ('prev_color', 'cur_color'))
    print('the repair against stock on frames repaired beforehand: %s (%d passes, every image they wrote; frames %s)'
          % ('bit for bit' if not differ and same_frames else 'DIFFERENT: %s' % differ[:6], len(labels), 'equal' if same_frames else 'DIFFER'))
    so, ro = runs['stock'].get('output'), a.get('output')
    WIN = (W - 1536, 0, 1536, 1024)
    vec = hud.window_vectors(mv, WIN, (W, H))
    sl = (slice(0, 1024), slice(W - 1536, W))
    lay = np.zeros((1024, 1536, 4), np.uint8)
    for name, out, frame, mode in (('stock', so, cur, None), ('repair', ro, repair(cur), dict(mode='repair'))):
        hud.edge_line(dict(output=out[sl], current=frame[sl], hud_layer=lay), WIN, (W, H), vec, 0, 0, mode)
        for n, img in (('current', frame), ('output', out)): hud.border_line(img[sl], WIN, (W, H), n, mode)
    yy, xx = np.mgrid[0:H, 0:W]
    dist = np.minimum(np.minimum(xx, W - 1 - xx), np.minimum(yy, H - 1 - yy))
    far = dist >= 40
    d = np.abs(ro[..., :3].astype(np.int32) - so[..., :3]).max(-1)
    print('repair against stock: %d pixels differ by more than 1 code more than 40 pixels from an edge, %d by more than 4 '
          '(%d and %d within 40; %d pixels)' % ((d > 1)[far].sum(), (d > 4)[far].sum(), (d > 1)[~far].sum(), (d > 4)[~far].sum(), d.size))
    for lo, hi in ((0, 1), (2, 39), (40, 199), (200, 10 ** 6)):
        m = (dist >= lo) & (dist <= hi)
        print('  at %d..%s pixels from an edge: %d of %d pixels differ by more than 4 codes' % (lo, hi if hi < 10 ** 6 else '', (d > 4)[m].sum(), m.sum()))
    # how much of that comes through the optical flow: the repair once more with the stock run's flow given
    fl = fichain.Chain(prev, cur, mv, dp, log=quiet, snapshots=False, border=True, dm=dm, given={'optical_flow': runs['stock'].get('optical_flow')}).run()
    d2 = np.abs(fl.get('output')[..., :3].astype(np.int32) - so[..., :3]).max(-1)
    print('  the same with the stock run\'s optical flow given to the repair run: %d and %d more than 40 pixels from an edge, '
          '%d by more than 4 more than 200 from an edge' % ((d2 > 1)[far].sum(), (d2 > 4)[far].sum(), (d2 > 4)[dist >= 200].sum()))
    return 0 if not differ and same_frames else 1


if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['--selftest']: sys.exit(selftest())
    if a[:1] == ['--pc']:
        dm = '--dm' in a; a = [x for x in a[1:] if x != '--dm']
        if len(a) != 2: raise SystemExit(__doc__)
        sys.exit(pc(*a, dm=dm))
    raise SystemExit(__doc__)

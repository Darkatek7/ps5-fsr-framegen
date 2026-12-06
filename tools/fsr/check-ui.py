#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_UIMOTION=1's checks on the PC (tools/fsr/ui_motion.comp, tools/fsr/uimotion.py, ffx-uimotion.patch). The idea is
ps5-mvfg's UI motion (PR #163 by VibePorter, f590735); out/keep/run100/uimotion/DESIGN.md has the design.

  check-ui.py --lavapipe <capture folder>...   the four kernels (six passes: ui_pack, ui_tiles, ui_vote as round 1, round
                                               2 and the element's hold, ui_draw) on lavapipe against the model, on console
                                               captures' HUD coverages (hud_pair.comp's) and game vectors: a layer and a
                                               kept image made from them, every plane bit, record, list, MOVING bit and
                                               counter equal
  check-ui.py --fuzz [n [WxH]]                 the same on synthetic planes (moving elements, still HUD, marks, overflows,
                                               still and popping-in UI beside moving elements, a long element held from
                                               one end), the vectors at WxH (default 2304x1296; 1920x1080 for
                                               FSR_RES_PCT=50), with the production settings and with parts of the rules off
  check-ui.py --selftest [case...]            synthetic scenes through fichain's whole chain (pass cases, negative
                                               controls, injected faults); exit 0 only if every case passes and every
                                               fault is caught, 1 on a failed case or a missed fault, 2 if the only
                                               failures are known limits (each pinned to the criteria it may fail)
  check-ui.py --fg-selftest <manifest> <dir>   check-fg.py's stage ui on synthetic captures written into <dir> (a 60%
                                               FSR_CAP=ui manifest, e.g. int28bm's): three scenes pass (one in HDR), the
                                               icon held whole beside a still label is inconclusive,
                                               twelve faults fail

The kernels are LSFG_FSR_DIR's (out/fsr by default; build.py's group hcui builds them); --selftest also needs the chain's
kernels there. Needs the container of tools/fsr/Dockerfile (lavapipe, numpy). Captures are game frames: read, never copied."""
import glob, json, os, struct, sys, zlib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ref, uimotion as um

DW, DH = 3840, 2160


def cd(a, b): return (a + b - 1) // b


def fbits(x): return struct.unpack('<I', struct.pack('<f', x))[0]


def coarse_base(dw, dh, rw, rh):
    g = (cd(dw, 16), cd(dh, 16)); pitch = (g[0] + 63) & ~63
    gate = (cd(rw, 8), cd(rh, 8))
    return (pitch * g[1] + gate[0] * gate[1] * 2 + pitch + 63) & ~63


def find(d, idx):
    f = glob.glob(os.path.join(d, 'img%d_*.bin' % idx))
    return f[0] if f else None


def capture_inputs(d):
    """a capture's coverages and vectors: (B, A, vectors) or None. The screen builds (h4s, h9s, h10s): pairs in image 60;
    h10 (run 63, SDR): image 61; vectors in image 55, the game's at 2304 x 1296"""
    for pi in (60, 61):
        p, v = find(d, pi), find(d, 55)
        if p and p.endswith('_512x1080_f5.bin') and v and '_2304x1296_' in v: break
    else: return None
    b = np.fromfile(p, np.uint8).reshape(1080, 512)
    cur = np.zeros((1080, 2048), bool); prev = np.zeros((1080, 2048), bool)
    for i in range(4):
        cur[:, i::4] = (b >> (2 * i)) & 1; prev[:, i::4] = (b >> (2 * i + 1)) & 1
    V = np.fromfile(v, '<f2').reshape(1296, 2304, 2)
    return cur[:, :1920], prev[:, :1920], V


def make_layer(B, rng):
    """a 4K RGBA8 layer whose hud_keep coverage is B: in a covered texel one random pixel of its 2 x 2 above the threshold
    (a random channel 6..255), the rest at or below it (0..5) everywhere"""
    h2, w2 = B.shape
    lay = rng.integers(0, 6, size=(2 * h2, 2 * w2, 4), dtype=np.uint8) * (rng.random((2 * h2, 2 * w2, 1)) < 0.3)
    ys, xs = np.nonzero(B)
    py, px = 2 * ys + rng.integers(0, 2, ys.size), 2 * xs + rng.integers(0, 2, xs.size)
    lay[py, px, rng.integers(0, 4, ys.size)] = rng.integers(6, 256, ys.size, dtype=np.uint8)
    return lay.astype(np.uint8)


def make_kept(A, rng, marks=()):
    """the kept image (R8, 2048 wide) whose texels above 0.9 are A, with values that set hud_coarse's bit 1 but are no mark
    (0.55) or neither (0.39), and marks (191, ov_mark's 0.75) in the given rectangles (x, y, w, h in texels)"""
    h2, w2 = A.shape
    k = np.zeros((h2, 2048), np.uint8)
    r = rng.random((h2, w2))
    k[:, :w2] = np.where(r < 0.02, 140, np.where(r < 0.04, 100, 0))
    k[:, :w2][A] = 255
    for x, y, w, h in marks: k[y:y + h, x:x + w] = 191
    return k


def settings(rules=um.RULES, vote_rounds=2, vote_hold=um.HOLD_S | um.HOLD_U, flood=True, hold_max=um.HOLD_MAX):
    import fichain
    return dict(fichain.UIMOTION, tiles_rules=rules, votes=vote_rounds, vote_hold=vote_hold, flood=int(flood), hold_max=hold_max)


def run_passes(layer, kept, V, rules=um.RULES, vote_rounds=2, cur=None, out=None, draw=None, seed_light=0, vote_hold=um.HOLD_S | um.HOLD_U, flood=True,
               hold_max=um.HOLD_MAX):
    """hud_coarse, ui_pack, ui_tiles, ui_vote three times (round 1, round 2, the element's hold) and (with cur, out) ui_draw
    on lavapipe: the ui_motion words, the light buffer's tail and the output"""
    import fichain
    u = settings(rules, vote_rounds, vote_hold, flood, hold_max)
    dw, dh = DW, DH
    rh, rw = V.shape[:2]
    L = um.lay(dw, dh)
    cw, ch = cd(dw, 8), cd(dh, 8)
    cbase = coarse_base(dw, dh, rw, rh)
    tail = cbase + cd(cw, 16) * ch + 4096
    light = ref.Buf(np.random.default_rng(seed_light).integers(0, 2 ** 32, tail + um.tail_words(dw, dh) + 64, dtype=np.uint64).astype('<u4').tobytes()
                    if seed_light else bytes(4 * (tail + um.tail_words(dw, dh) + 64)))
    lay_img, kept_img = ref.Img('rgba8', layer), ref.Img('r8', kept)
    ref.run('hud_coarse', (cd(cw, 16), ch, 1), {'hud_layer': lay_img, 'hud_prev': kept_img, 'rw_coarse': light},
            [dw, dh, cbase, cd(cw, 16), cw, ch])
    uim = ref.Buf(np.random.default_rng(7).integers(0, 2 ** 32, L['words'], dtype=np.uint64).astype('<u4').tobytes())   # garbage: every word read must be written first
    ref.run('ui_pack', (L['pw'], L['ty'], 1), {'hud_layer': lay_img, 'hud_prev': kept_img, 'light': light, 'rw_uim': uim},
            [dw, dh, cbase, cd(cw, 16), fbits(um.A_T), fbits(um.M_T)])
    ref.run('ui_tiles', (L['tx'], L['ty'], 1), {'game_vectors': ref.Img('rg16f', V), 'rw_uim': uim, 'rw_light': light},
            [dw, dh, rw | rh << 16, tail, fichain.ui_tiles_rules(u), fbits(um.LIMIT * um.LIMIT)])
    after_tiles = np.frombuffer(uim.data, '<u4').copy()
    ref.run('ui_vote', (L['tx'], L['ty'], 1), {'rw_uim': uim, 'rw_light': light}, [dw, dh, L['t0'], L['t1'], fichain.ui_vote_flags(u, 1), tail])
    ref.run('ui_vote', (L['tx'], L['ty'], 1), {'rw_uim': uim, 'rw_light': light}, [dw, dh, L['t1'], L['t0'], fichain.ui_vote_flags(u, 2), tail])
    ref.run('ui_vote', (L['tx'], L['ty'], 1), {'rw_uim': uim, 'rw_light': light}, [dw, dh, L['t0'], L['t2'], fichain.ui_vote_flags(u, 3), tail])
    words = np.frombuffer(uim.data, '<u4').copy()
    lw = np.frombuffer(light.data, '<u4')
    res = dict(words=words, after_tiles=after_tiles, tail=lw[tail:tail + um.tail_words(dw, dh)].copy())
    if cur is not None:
        o = ref.Img(draw.get('fmt', 'rgba8'), out)
        ctl = ref.Buf(bytes(64))
        ref.run('ui_draw', (L['tx'], L['ty'], 1), {'cur_color': ref.Img(draw.get('fmt', 'rgba8'), cur), 'hud_layer': lay_img, 'uim': uim,
                                                  'rw_output': o, 'rw_ctl': ctl},
                [dw, dh, 0, draw.get('tn', 1), draw.get('rules', 3), fbits(um.LAYER_T)])
        res['out'] = o.data.copy(); res['ctl'] = np.frombuffer(ctl.data, '<u4').copy()
    return res


def model(layer, kept, V, rules=um.RULES, vote_rounds=2, vote_hold=um.HOLD_S | um.HOLD_U, flood=True, hold_max=um.HOLD_MAX):
    dw, dh = DW, DH
    rh, rw = V.shape[:2]
    B, A, ov = um.pack(layer, kept)
    P = um.Planes(B, A)
    rec_t, ctr = um.tiles(B, A, ov, V, dw, dh, rules=rules | hold_max << 8, P=P)
    recf, rec0, rec1, lists, bits = um.votes(rec_t, B, A, dw, dh, ctr, rounds=vote_rounds, P=P, hold_what=vote_hold, flood=flood, hold_max=hold_max)
    return dict(B=B, A=A, ov=ov, rec_t=rec_t, rec0=rec0, rec1=rec1, recf=recf, lists=lists, bits=bits, ctr=ctr)


def compare(got, want, what, log):
    """every part of the buffer: the number of differing items, 0 is equal"""
    dw, dh = DW, DH
    L = um.lay(dw, dh)
    g = um.unpack(got['words'], dw, dh)
    gt = um.unpack(got['after_tiles'], dw, dh)
    bad = {}
    bad['B'] = int((g['B'] != want['B']).sum()); bad['A'] = int((g['A'] != want['A']).sum())
    bad['ov'] = int((g['ov'] != want['ov']).sum())
    bad['tiles'] = int((gt['rec0'] != want['rec_t']).any(axis=1).sum())
    bad['vote1'] = int((g['rec1'] != want['rec1']).any(axis=1).sum())
    bad['vote2'] = int((g['rec0'] != want['rec0']).any(axis=1).sum())
    bad['final'] = int((g['recf'] != want['recf']).any(axis=1).sum())
    bad['lists'] = len(um.compare_lists(g['lists'], want['lists']))
    bad['tail'] = int((got['tail'] != want['bits']).sum())
    bad['counters'] = int((g['ctr'][:um.NCTR] != want['ctr'][:um.NCTR]).sum())
    st = want['recf'][:, 2] & 15
    fl = (want['recf'][:, 2] >> 4) & um.FLAGS
    ok = not any(bad.values())
    log('%-34s %s  ui %4d still %4d moving %3d (voted %d, searched %d) unsure %3d held %3d (%d by the test) overflows %d  %s' % (
        what, 'EQUAL' if ok else 'DIFFER', (st > 0).sum(), (st == um.STILL).sum(), (st == um.MOVING).sum(), want['ctr'][um.C_VOTED],
        want['ctr'][um.C_SEARCHED], (st == um.UNSURE).sum(), (st == um.HELD).sum(), ((fl & um.F_HOLD) != 0).sum(), want['ctr'][um.C_OVER],
        '' if ok else ' '.join('%s %d' % kv for kv in bad.items() if kv[1])))
    if not ok and bad['final']:
        for t in np.nonzero((g['recf'] != want['recf']).any(axis=1))[0][:5]:
            log('    tile %d (%d, %d): console-side %s model %s' % (t, t % L['tx'], t // L['tx'], g['recf'][t].tolist(), want['recf'][t].tolist()))
    return ok, bad


def moving_summary(want):
    L = um.lay(DW, DH)
    out = []
    for t in np.nonzero(np.isin(want['recf'][:, 2] & 15, (um.MOVING, um.HELD)))[0]:
        d = um.motion(want['recf'][t])
        fl = (want['recf'][t, 2] >> 4) & um.FLAGS
        out.append('%s (%d, %d) d (%.1f, %.1f)%s%s%s' % ('MOVING' if (want['recf'][t, 2] & 15) == um.MOVING else 'HELD  ',
                                                     t % L['tx'] * 32, t // L['tx'] * 32, d[0] / 16, d[1] / 16,
                                                     ' voted' if fl & (um.F_VOTED1 | um.F_VOTED2) else '', ' by the hold test' if fl & um.F_HOLD else '',
                                                     ' with its element' if fl & um.F_HELD else ''))
    return out


def lavapipe(folders, log=print):
    """5.1.1: model against kernels on the captures (each once as it is, once with marks and the zero-fit rule off)"""
    fails = 0
    for d in folders:
        inp = capture_inputs(d)
        if inp is None: log('%s: no coverages and vectors (skipped)' % d); continue
        B, A, V = inp
        name = os.path.basename(d.rstrip('/'))
        rng = np.random.default_rng(zlib.crc32(name.encode()))
        layer, kept = make_layer(B, rng), make_kept(A, rng)
        want = model(layer, kept, V)
        assert (want['B'] == B).all() and (want['A'] == A).all(), 'the synthetic layer or kept image does not give the capture\'s coverages'
        ok, _ = compare(run_passes(layer, kept, V), want, name, log)
        fails += not ok
        for m in moving_summary(want): log('    %s' % m)
        if (want['recf'][:, 2] & 15).any():
            # marks near the UI and both zero rules off (rules 2 with the hold test's unexplained count alone, the vote's
            # still count alone, a count of 2): the other paths of the same kernels
            ys, xs = np.nonzero(B)
            sel = rng.choice(ys.size, min(3, ys.size), replace=False)
            marks = [(int(xs[i]) - 4, int(ys[i]) - 4, 9, 9) for i in sel]
            kept2 = make_kept(A, np.random.default_rng(1), marks)
            r2 = dict(rules=um.R_STEP2 | um.R_HOLDU, vote_hold=um.HOLD_S, hold_max=2)
            want2 = model(layer, kept2, V, **r2)
            ok2, _ = compare(run_passes(layer, kept2, V, seed_light=3, **r2), want2, name + ' (marks, rules 2+U, vote S, count 2)', log)
            fails += not ok2
    return fails


def blob(rng, h, w):
    """an icon-like shape: an ellipse with holes"""
    yy, xx = np.mgrid[:h, :w]
    m = ((yy - h / 2) / (h / 2)) ** 2 + ((xx - w / 2) / (w / 2)) ** 2 < 1
    return m & (rng.random((h, w)) > 0.15)


def fuzz_scene(rng, rw=2304, rh=1296):
    """planes and vectors: a camera pan everywhere and regions of their own motion (NaN, Inf and (-10000, -10000) among the
    vectors), still HUD (bars, the minimap), elements moving with the world, lagging it, with their own motion, still and
    popping in, and a ring of tiles whose motions all land on one destination tile (more than K entries: an overflow)"""
    h2, w2 = DH // 2, DW // 2
    sx, sy = rw / DW, rh / DH                                  # render px a display px
    B = np.zeros((h2, w2), bool); A = np.zeros((h2, w2), bool)
    V = np.zeros((rh, rw, 2), np.float32); V[...] = rng.normal(0, 40, 2)
    for _ in range(3):
        y0, x0 = rng.integers(0, rh - 100), rng.integers(0, rw - 100)
        V[y0:y0 + rng.integers(100, 500), x0:x0 + rng.integers(100, 700)] = rng.normal(0, 60, 2)
    for bad in (np.nan, np.inf, -10000.0):
        V[rng.integers(0, rh, 30), rng.integers(0, rw, 30)] = bad
    B[30:90, 40:260] = A[30:90, 40:260] = rng.random((60, 220)) > 0.3          # bars
    mm = rng.random((180, 300)) > 0.5
    B[880:1060, 40:340] = mm; A[880:1060, 40:340] = mm                           # the minimap (#163's box)
    def put(s, y, x, d):                                       # s at (y, x) in B, at (y, x) - d (texels) in A
        h, w = s.shape
        B[y:y + h, x:x + w] |= s
        ya, xa = y - d[1], x - d[0]
        if d is not None and 0 <= ya < h2 - h and 0 <= xa < w2 - w: A[ya:ya + h, xa:xa + w] |= s
    for _ in range(rng.integers(8, 16)):
        h, w = rng.integers(10, 50, 2)
        s = blob(rng, h, w)
        y, x = int(rng.integers(100, h2 - 120)), int(rng.integers(400, w2 - 120))
        wv = V[min(rh - 1, int((2 * y + h) * sy)), min(rw - 1, int((2 * x + w) * sx))]
        d = -wv / sx / 2 if np.all(np.isfinite(wv)) and np.abs(wv).max() < 4000 else np.zeros(2)   # the world, texels
        kind = rng.integers(0, 6)
        if kind == 1: d = d * 0.7                              # lags the world (a turn)
        if kind == 2: d = rng.normal(0, 20, 2)                 # its own motion
        if kind == 3: d = np.zeros(2)                          # still
        if kind == 4: B[y:y + h, x:x + w] |= s; continue       # pops in
        put(s, y, x, (int(round(d[0])), int(round(d[1]))))
    # FSR_UIMOTION's hold: elements moving with the world with still UI (in A and B) or UI popping in (B only) a few texels
    # beside them, and a long bar (up to 9 tiles across) with a still blob at one end: the element's hold across its tiles
    for _ in range(rng.integers(2, 5)):
        h, w = rng.integers(12, 30, 2)
        s = blob(rng, h, w)
        y, x = int(rng.integers(100, h2 - 120)), int(rng.integers(400, w2 - 160))
        wv = V[min(rh - 1, int((2 * y + h) * sy)), min(rw - 1, int((2 * x + w) * sx))]
        d = -wv / sx / 2 if np.all(np.isfinite(wv)) and np.abs(wv).max() < 4000 else np.zeros(2)
        put(s, y, x, (int(round(d[0])), int(round(d[1]))))
        lb = blob(rng, int(rng.integers(3, 10)), int(rng.integers(3, 10)))
        ly, lx = y + int(rng.integers(0, max(1, h - lb.shape[0]))), x + w + int(rng.integers(1, 8))
        B[ly:ly + lb.shape[0], lx:lx + lb.shape[1]] |= lb
        if rng.random() < 0.5: A[ly:ly + lb.shape[0], lx:lx + lb.shape[1]] |= lb       # still, else it pops in
    y, x = int(rng.integers(100, h2 - 120)), int(rng.integers(400, w2 - 200))
    bw = int(rng.integers(60, 150))
    bar = np.ones((12, bw), bool); bar[:, ::7] = False
    wv = V[min(rh - 1, int((2 * y + 6) * sy)), min(rw - 1, int((2 * x + bw) * sx))]
    d = -wv / sx / 2 if np.all(np.isfinite(wv)) and np.abs(wv).max() < 4000 else np.zeros(2)
    put(bar, y, x, (int(round(d[0])), int(round(d[1]))))
    B[y + 2:y + 8, x - 8:x - 2] = A[y + 2:y + 8, x - 8:x - 2] = True               # the still blob at its left end
    # the ring: tile T with d = 2 (T - D) lands on D at t = 1/2; its vectors over the tile are that motion
    D = (int(rng.integers(8, 110)), int(rng.integers(8, 58)))
    ring = [(D[0] + 2 * i, D[1] + 2 * j) for i in range(-2, 3) for j in range(-2, 3) if i or j]   # 2 tiles apart: no window sees another
    for k in rng.permutation(len(ring))[:int(rng.integers(6, 17))]:
        T = ring[k]
        d = (64 * (T[0] - D[0]) + int(rng.integers(-3, 4)), 64 * (T[1] - D[1]) + int(rng.integers(-3, 4)))   # display px
        V[int(T[1] * 32 * sy):int((T[1] * 32 + 32) * sy) + 1, int(T[0] * 32 * sx):int((T[0] * 32 + 32) * sx) + 1] = \
            -np.array(d, np.float32) * sx
        put(blob(rng, 10, 10), T[1] * 16 + 3, T[0] * 16 + 3, (d[0] // 2, d[1] // 2))
    return B, A, V.astype(np.float16)


def fuzz(n, log=print, render=(2304, 1296)):
    """render: the vectors' size (FSR_RES_PCT=50: 1920 x 1080; ui_tiles scales them by its push word)"""
    fails = 0
    for i in range(n):
        rng = np.random.default_rng(1000 + i + (0 if render == (2304, 1296) else 5000))
        B, A, V = fuzz_scene(rng, *render)
        layer, kept = make_layer(B, rng), make_kept(A, rng, [(int(x), int(y), 6, 6) for x, y in rng.integers(0, 1900, (3, 2)) % [1900, 1060]])
        # production; neither zero rule, the still count alone, the vote's unexplained count alone, a count of 3; #163's order
        # (a fitting zero not STILL) without the hold (v1); the production rules without the element's hold, a count of 4
        r = (dict(), dict(rules=um.R_STEP2 | um.R_HOLDS, vote_hold=um.HOLD_U, hold_max=3), dict(rules=3, vote_hold=0, flood=False),
             dict(flood=False, hold_max=4))[i % 4]
        want = model(layer, kept, V, **r)
        cur = rng.integers(0, 256, (DH, DW, 4), dtype=np.uint8)
        out = rng.integers(0, 256, (DH, DW, 4), dtype=np.uint8)
        got = run_passes(layer, kept, V, cur=cur, out=out, draw={}, **r)
        ok, _ = compare(got, want, 'fuzz %d%s %s' % (i, '' if render == (2304, 1296) else ' (%dx%d)' % render, r or 'production'), log)
        # the draw: tiles whose list overflowed are not judged (their entries are any K of them)
        L = um.lay(DW, DH)
        over = {D for D, (s, c) in enumerate(want['lists']) if c > um.K}
        mo, drawn = um.draw(out, cur, layer, want['recf'], want['lists'], DW, DH)
        diff = (got['out'] != mo).any(axis=2)
        for D in over: diff[D // L['tx'] * 32:D // L['tx'] * 32 + 32, D % L['tx'] * 32:D % L['tx'] * 32 + 32] = False
        ctl_ok = (got['ctl'][:2 + um.NCTR] == um.control(want['ctr'])).all()
        log('    draw: %d pixels drawn, %d differ (%d overflowed tiles left out); control words %s' % (
            drawn.sum(), diff.sum(), len(over), 'equal' if ctl_ok else 'DIFFER %s %s' % (got['ctl'][:2 + um.NCTR].tolist(), um.control(want['ctr']))))
        fails += (not ok) + bool(diff.sum()) + (not ctl_ok)
    return fails


def main():
    a = sys.argv[1:]
    if a[:1] == ['--lavapipe']:
        n = lavapipe(a[1:])
        print('%d failed' % n); return 1 if n else 0
    if a[:1] == ['--fuzz']:
        n = fuzz(int(a[1]) if len(a) > 1 else 6, render=tuple(int(x) for x in a[2].split('x')) if len(a) > 2 else (2304, 1296))
        print('%d failed' % n); return 1 if n else 0
    if a[:1] == ['--selftest']:
        import uiselftest
        return uiselftest.main(a[1:])
    if a[:1] == ['--fg-selftest'] and len(a) == 3:
        import uiselftest
        return 1 if uiselftest.capture_selftest(a[1], a[2]) else 0
    print(__doc__); return 2


if __name__ == '__main__':
    sys.exit(main())

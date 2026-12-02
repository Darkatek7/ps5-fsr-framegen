#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_CAP=pair: which frames the optical flow's history variants pair, from one capture.

  tools/fsr/check-pair.py <capture folder> <manifest>      a capture of a build with FSR_CAP=pair (d1)
  tools/fsr/check-pair.py --selftest                       pair_stamp.comp on lavapipe against a numpy model, and
                                                           synthetic captures: right, previous two lists old, out of
                                                           turn, a rebuild that kept hist

What a capture holds (tools/fsr/sequence.py, FSR_CAP=pair; stream-measure.md, "Which frames the history variants pair
(d1)"):
  pair_ring         the list stamp's ring (tools/fsr/pair_stamp.comp) and state as the capture list left them: the
                    capture list's number n, its variant h, the tags (list numbers) of the three luma pyramids, and for
                    each of the last 64 lists its variant, the last list's variant and how many lists old the pyramid
                    its flow read as the previous frame's was
  pair_ring_live    the same, dumped by the injector about 400 ms later (later lists)
  pair_pyr<j>_<l>   level l (3, 4) of the luma pyramid of variant j, as the capture list found them after its passes
  pair_cur_<l>, pair_prev_<l>   the same levels made in the capture list from the current and the previous display
                    buffer (shadow_luma.comp: FSR's arithmetic, equal to the pyramid's on lavapipe)
  pair_cpu.txt      the injector: LPZ's hist, flip calls, generated frames and the stamp's state before the capture's
                    rebuild, after it, when the capture list had run, and at the last rebuild's publish; the routine's
                    ring of the last 32 flip calls (the display buffer index the game flipped)
  consts.bin        the constant slots, the stamp's state among them (dumped with pair_ring_live)

It prints which pyramid equals the current frame's luma, which the previous display buffer's, which neither (and its
age in frames by the camera's motion, estimated from a global shift of level 4 against the current frame's), the three
tags and the list's own number, hist and the flips' display buffer indices, and one verdict line per hypothesis:
  H1  hist went up by more than one between two lists that ran (or a list was emitted and never ran)
  H2  lists ran in another order than emitted, or one ran twice
  H3  the game flipped the same display buffer twice, so "the other buffer" is not the previous frame
  H4  the capture misleads (what is copied in the capture list against what the injector dumps later)
  H5  the capture's own rebuild of the lists set hist to 0 (pipe_publish), so the capture list is variant 0 whatever
      the turn was, and pairs its frame with the pyramid one, two or three lists old (1 + hist % 3 at the publish)
Numbers of frames are game frames: one list a game frame.
"""
import glob, json, os, struct, sys, tempfile
import numpy as np

EQ = 0.97          # a pyramid "equals" a luma level made from a frame when this share of level 3's texels is equal
                   # (LPZ's overlay box and menu may differ; the rest is the same arithmetic)


def load(cap, man):
    m = json.load(open(man))
    E = {e['name']: e for e in m['images']}
    assert 'pair' in m, 'the manifest has no "pair": not a build with FSR_CAP=pair'
    def img(name, dt):
        e = E[name]
        fs = glob.glob(os.path.join(cap, 'img%d_*.bin' % e['index']))
        assert fs, 'no file for %s (image %d) in %s' % (name, e['index'], cap)
        a = np.fromfile(fs[0], dt)
        return a[:e['stored_w'] * e['stored_h']].reshape(e['stored_h'], e['stored_w'])[:e['h'], :e['w']]
    P = m['pair']
    D = dict(P=P, ring=img(P['ring'], '<u4'), live=img(P['live'], '<u4'))
    for l in P['levels']:
        for j in range(P['nvar']): D['pyr%d_%d' % (j, l)] = img('pair_pyr%d_%d' % (j, l), 'u1')
        D['cur_%d' % l], D['prev_%d' % l] = img('pair_cur_%d' % l, 'u1'), img('pair_prev_%d' % l, 'u1')
    cb = os.path.join(cap, 'consts.bin')
    D['consts'] = np.frombuffer(open(cb, 'rb').read()[P['state_slot'] * 48:P['state_slot'] * 48 + 48], '<u4') if os.path.exists(cb) else None
    D['cpu'] = cpu(os.path.join(cap, 'pair_cpu.txt'))
    return D


def cpu(path):
    if not os.path.exists(path): return None
    C, flips = {}, []
    for ln in open(path):
        w = ln.split()
        if not w: continue
        if w[0] == 'flip': flips.append(dict(zip(w[2::2], map(int, w[3::2]))))
        elif w[0] in ('before', 'after_rebuild', 'at_capture', 'last_rebuild'):
            d = dict(zip(w[1:7:2], map(int, w[2:7:2]))); d['gpu'] = list(map(int, w[8:20])); C[w[0]] = d
        elif w[0] == 'rebuild': C['rebuild'], C['keep'], C['keep_hist'] = int(w[1]), int(w[3]), int(w[5]) if len(w) > 5 else 0
        elif w[0] == 'rebuilds': C['rebuilds'] = int(w[1])
        elif w[0] == 'state': C['state'] = dict(zip(w[1::2], map(int, w[2::2])))
    C['flips'] = flips
    return C


def records(ring, P):
    """the ring's records by list number: n -> (h, last h, age, previous tag, own tag before); and the state row"""
    r = ring.reshape(-1)
    R = {}
    for i in range(P['records']):
        n, w1, pt, ot = (int(x) for x in r[i * P['words']:(i + 1) * P['words']])
        if n and n % P['records'] == i and (w1 >> 16) == P['tag']:
            R[n] = dict(h=w1 & 15, lh=(w1 >> 4) & 15, age=(w1 >> 8) & 15, prev=pt, own=ot)
    s = [int(x) for x in r[P['records'] * P['words']:P['records'] * P['words'] + 12]]
    return R, s


def shift(a, b, R=32):
    """the integer shift d (level-4 texels) for which b(p + d) best matches a(p), by the mean absolute difference over
    the middle; and how much better it is than no shift"""
    a, b = a.astype(np.float32), b.astype(np.float32)
    H, W = a.shape
    ca = a[R:H - R, R:W - R]
    best, d0 = None, None
    for dy in range(-R, R + 1):
        for dx in range(-R, R + 1):
            e = float(np.abs(ca - b[R + dy:H - R + dy, R + dx:W - R + dx]).mean())
            if dx == 0 and dy == 0: d0 = e
            if best is None or e < best[0]: best = (e, dx, dy)
    return (best[1], best[2]), best[0], d0


def judge(D, out=print):
    P, nv = D['P'], D['P']['nvar']
    R, s = records(D['ring'], P)
    RL, sl = records(D['live'], P)
    n, h, tags = s[0], s[4], s[1:1 + nv]
    rec = R.get(n)
    out('capture list: GPU list %d, variant h %d; tags of PYR[0..%d] %s (ages %s lists); its record: %s' % (
        n, h, nv - 1, tags, [n - t if t else None for t in tags], rec))
    ok = {}
    # luma: which pyramid is which frame
    eq = {}
    for j in range(nv):
        for f in ('cur', 'prev'):
            eq[(j, f)] = float((D['pyr%d_3' % j] == D['%s_3' % f]).mean())
    jc = [j for j in range(nv) if eq[(j, 'cur')] >= EQ]
    jp = [j for j in range(nv) if eq[(j, 'prev')] >= EQ]
    for j in range(nv):
        out('  PYR[%d] (tag %d, %s lists old): equal to the current frame\'s luma in %.2f%%, to the previous display buffer\'s in %.2f%%%s' % (
            j, tags[j], n - tags[j] if tags[j] else '-', 100 * eq[(j, 'cur')], 100 * eq[(j, 'prev')],
            ' (the variant\'s own)' if j == h else ' (read as the previous frame\'s)' if j == (h + nv - 1) % nv else ''))
    (mx, my), e1, e0 = shift(D['cur_4'], D['prev_4'])
    moving = abs(mx) + abs(my) >= 1 and e1 < 0.8 * e0
    out('  camera: the previous display buffer is the current frame shifted by (%d, %d) level-4 texels (16 px each)%s' % (
        mx, my, '' if moving else ': too little motion to estimate ages by it'))
    ages = {}
    for j in range(nv):
        if moving and j not in jc:
            (dx, dy), e, e0j = shift(D['cur_4'], D['pyr%d_4' % j])
            ages[j] = (dx * mx + dy * my) / float(mx * mx + my * my)
            out('  PYR[%d] against the current frame: shift (%d, %d), about %.2f frames of the camera\'s motion' % (j, dx, dy, ages[j]))
    pj = (h + nv - 1) % nv
    right = h in jc and pj in jp
    out('pairing: the flow of the capture list read PYR[%d] as the previous frame: %s' % (
        pj, 'the previous display buffer (right)' if right else 'NOT the previous display buffer (%s)' % (
            'equal to the current frame' if pj in jc else 'about %.1f frames old' % ages[pj] if pj in ages else 'another frame')))
    # the ring: the 64 lists before and with the capture list
    ns = sorted(k for k in R if k <= n)
    gaps = [b - a for a, b in zip(ns, ns[1:]) if b - a != 1]
    odd = [(k, R[k]) for k in ns if R[k]['age'] != 1 or (R[k]['lh'] < nv and R[k]['h'] != (R[k]['lh'] + 1) % nv)]
    seq_ok = all(R[b]['lh'] == R[a]['h'] for a, b in zip(ns, ns[1:]) if b == a + 1)
    out('ring: %d lists (GPU lists %d..%d), %d odd: %s' % (len(ns), ns[0] if ns else 0, ns[-1] if ns else 0, len(odd),
                                                           ', '.join('list %d h %d after %d, %d lists old' % (k, r['h'], r['lh'], r['age']) for k, r in odd[-6:]) or 'none'))
    C = D['cpu']
    if C:
        b, a1, a2, rb = C.get('before'), C.get('after_rebuild'), C.get('at_capture'), C.get('last_rebuild')
        out('cpu: rebuild %d (capture without it: %d); hist %d before, %d after, %d at the capture; GPU list %d, %d, %d; last rebuild at hist %d, GPU list %d; rebuilds %d' % (
            C.get('rebuild', -1), C.get('keep', -1), b['hist'], a1['hist'], a2['hist'], b['gpu'][0], a1['gpu'][0], a2['gpu'][0],
            rb['hist'] if rb else -1, rb['gpu'][0] if rb else -1, C.get('rebuilds', -1)))
        idx = [x['idx'] for x in C['flips'] if x.get('tsc')]
        rep = sum(1 for x, y in zip(idx, idx[1:]) if x == y)
        out('cpu: the last %d flip calls\' display buffer index: %s; the same twice in a row: %d' % (len(idx), ''.join(map(str, idx)), rep))
        dg, dl = a2['gen'] - b['gen'], a2['gpu'][0] - b['gpu'][0]
        out('cpu: from before the rebuild to the capture: %d generated frames, %d lists stamped on the GPU' % (dg, dl))
    else:
        idx = []
        out('cpu: no pair_cpu.txt')
    # verdicts
    reset = C is not None and C.get('rebuild') == 1 and C.get('last_rebuild') is not None and not C.get('keep_hist')
    # the list before the reset had variant (H - 1) % 3 for the hist H read right before the publish, or H % 3 when one
    # more list was emitted between that read and the publish; the age follows from the one that matches
    H = C['last_rebuild']['hist'] if reset else 0
    late = reset and rec is not None and rec['lh'] != (H - 1) % nv and rec['lh'] == H % nv
    first = reset and rec is not None and h == 0 and (rec['lh'] == (H - 1) % nv or late)
    pred = 1 + (H + late) % nv if reset else None
    v = {}
    v['H5'] = ('CONFIRMED: the capture list is the first after the rebuild (variant 0 after %d) and its previous pyramid is %d lists old, as 1 + hist %% 3 = 1 + %d %% 3 predicts%s' % (rec['lh'], rec['age'], H + late, ' (one list emitted between the read of hist and the publish)' if late else '')
               if first and rec['age'] == pred else
               'contradicted: the first list after the rebuild should pair %d lists apart, the capture list (variant %d after %d) pairs %d' % (pred, h, rec['lh'], rec['age'])
               if first else
               'not this capture: no rebuild before it' if C and not C.get('rebuild') else
               'not this capture: the rebuild kept hist (/data/lpz/fsr_keep_hist)%s' % (': and the capture list paired right, as the cure should' if right else ': yet the capture list did NOT pair right') if C and C.get('keep_hist') else
               'not this capture: the capture list is not the first after the rebuild' if reset else 'undecided (no pair_cpu.txt)')
    others = [o for o in odd if not (reset and o[0] == n and first)]
    v['H1'] = ('seen: %d odd lists in the ring besides a rebuild\'s first' % len(others) if others else
               'not seen: every list in the ring read the pyramid of the list right before it, in turn') + (
               '; the ring has gaps (%s)' % gaps if gaps else '')
    cnt = (C is not None and C.get('before') and C.get('at_capture') and (C['at_capture']['gen'] - C['before']['gen']) - (C['at_capture']['gpu'][0] - C['before']['gpu'][0]))
    turn = [k for k, r in odd if r['lh'] < nv and r['h'] != (r['lh'] + 1) % nv and not (reset and k == n and first)]
    v['H2'] = (('seen: %d lists ran out of the variants\' turn (a variant skipped or repeated: hist jumped, H1, or the lists ran in another '
                'order than emitted; the stamp alone cannot tell those apart)' % len(turn)) if turn or not seq_ok else
               'not seen: the ring\'s lists ran in turn') + ('' if cnt is None or cnt is False else
               '; generated frames %+d against GPU lists from before the rebuild to the capture (two reads a few ms apart: '
               '0 to 2 is no list lost or run twice)' % cnt)
    if C and idx:
        v['H3'] = ('seen: the game flipped the same buffer twice in a row %d times' % rep if rep else
                   'not seen: the flips alternate the display buffer') + ('; the previous buffer is the previous list\'s frame' if pj in jp else
                   '; the previous buffer equals no pyramid' if not jp else '')
    else:
        v['H3'] = 'undecided (no flip ring: the routine records it only with sceVideoOutGetFlipStatus)'
    live_ok = all(RL[k] == R[k] for k in R if k in RL)
    v['H4'] = ('not seen: the luma made in the capture list from the current buffer is PYR[h], and the later dump agrees with the capture where both hold a list' if h in jc and live_ok and sl[0] >= n else
               'SEEN: %s' % ('PYR[h] is not the current frame\'s luma' if h not in jc else 'the later dump disagrees with the capture' if not live_ok else 'the later dump has an older list number'))
    for k in ('H1', 'H2', 'H3', 'H4', 'H5'): out('%s %s' % (k, v[k]))
    return dict(right=right, first=first, pred=pred, age=rec['age'] if rec else None, odd=len(others), seq_ok=seq_ok, h4=v['H4'].startswith('not'), rep=rep if C else None)


# ---- self test: synthetic captures ----
def synth(dirn, kind):
    """a capture folder and its manifest. kind: right (steady state, no rebuild), reset2 (the capture's rebuild at hist
    % 3 == 1: the capture list pairs two lists apart), order (a list ran out of turn in the ring), keephist (a rebuild
    that kept hist: the capture pairs right)."""
    nv, RN, RW, TAG = 3, 64, 4, 0x5052
    W3, H3, W4, H4 = 480, 270, 240, 135
    rng = np.random.default_rng(7)
    big = rng.integers(0, 256, size=(H3 + 400, W3 + 400)).astype(np.float32)
    for _ in range(3): big = (big + np.roll(big, 1, 0) + np.roll(big, 1, 1) + np.roll(big, -1, 0) + np.roll(big, -1, 1)) / 5
    big = ((big - big.min()) / (np.ptp(big) + 1e-6) * 255).astype(np.uint8)
    step = 32                                            # level-3 texels a frame (256 display pixels): 2 level-4 texels
    def frame(k): return big[200:200 + H3, 200 - step * (k % 6):200 - step * (k % 6) + W3].copy()   # pans; six frames fit
    def lv4(a): return (a.reshape(H4, 2, W4, 2).astype(np.uint32).sum((1, 3)) // 4).astype(np.uint8)
    N0 = 5000                                            # the capture list's number
    H_reset = 1000                                       # reset2: hist at the publish, % 3 == 1
    h, last, tags, seq = (1 - 200) % nv, 3, [0, 0, 0], []   # steady state: the capture list N0 would be variant 1
    for k in range(N0 - 200, N0 + 1):
        if kind == 'reset2' and k == N0: h = 0           # the first list after pipe_publish's hist = 0
        elif kind == 'order' and k == N0 - 10: h = (h + 1) % nv   # one variant skipped
        prev = tags[(h + nv - 1) % nv]
        own = tags[h]; tags[h] = k
        seq.append((k, h, last, k - prev if prev else 0, prev, own))
        last, h = h, (h + 1) % nv
    seq = seq[-RN:]
    ring = np.zeros((2, RN * RW), np.uint32)
    for k, h_, last, age, prev, own in seq:
        i = k % RN
        ring[0, i * RW:(i + 1) * RW] = [k, h_ | (last << 4) | (min(age, 15) << 8) | (TAG << 16), prev, own]
    cap = seq[-1]
    st = [N0] + tags + [cap[1], 0, 0, 0, 0, 0, 0, 0]
    ring.reshape(-1)[RN * RW:RN * RW + 12] = st
    # frames: list k shows frame k (one list a game frame); pyramid j holds the frame of its tag
    imgs, man = {}, []
    def add(name, a, fmt):
        idx = len(man) + 1
        man.append(dict(index=idx, name=name, w=a.shape[1], h=a.shape[0], stored_w=a.shape[1], stored_h=a.shape[0], fmt=fmt))
        a.tofile(os.path.join(dirn, 'img%d_%dx%d_f%d.bin' % (idx, a.shape[1], a.shape[0], fmt)))
    add('pair_ring', ring.reshape(2, RN * RW), 20); add('pair_ring_live', ring.reshape(2, RN * RW), 20)
    for j in range(nv):
        f3 = frame(tags[j]); add('pair_pyr%d_3' % j, f3, 5); add('pair_pyr%d_4' % j, lv4(f3), 5)
    c3, p3 = frame(N0), frame(N0 - 1)
    add('pair_cur_3', c3, 5); add('pair_cur_4', lv4(c3), 5); add('pair_prev_3', p3, 5); add('pair_prev_4', lv4(p3), 5)
    open(os.path.join(dirn, 'consts.bin'), 'wb').write(bytes(48 * 15) + struct.pack('<12I', *st))
    with open(os.path.join(dirn, 'pair_cpu.txt'), 'w') as o:
        z = ' '.join(['0'] * 12)
        rb = kind in ('reset2', 'keephist')
        o.write('pair_cpu 1\nrebuild %d keep %d keep_hist %d\n' % (1 if rb else 0, 0 if rb else 1, kind == 'keephist'))
        o.write('before hist %d calls 9000 gen 8000 gpu %d %s\n' % (H_reset - 15, N0 - 16, ' '.join(['0'] * 11)))
        o.write('after_rebuild hist %d calls 9015 gen 8015 gpu %d %s\n' % (0 if kind == 'reset2' else H_reset, N0 - 1, ' '.join(['0'] * 11)))
        o.write('at_capture hist %d calls 9017 gen 8017 gpu %d %s\n' % (2 if rb else H_reset + 2, N0 + 1, ' '.join(['0'] * 11)))
        o.write('rebuilds %d\nlast_rebuild hist %d calls 9015 gen 8015 gpu %d %s\n' % (1 if rb else 0, H_reset if rb else 0, N0 - 1 if rb else 0, ' '.join(['0'] * 11)))
        for i in range(32): o.write('flip %d tsc %d flips %d idx %d curbuf 0 pending 1\n' % (i, 1000 + i, 500 + i, i % 2))
    mp = os.path.join(dirn, 'manifest.json')
    json.dump(dict(images=man, pair=dict(state_slot=15, records=RN, words=RW, tag=TAG, nvar=nv, ring='pair_ring', live='pair_ring_live', levels=[3, 4])), open(mp, 'w'))
    return mp


def stamp_model(s, r, h, nv=3, rn=64, rw=4, tag=0x5052):
    """pair_stamp.comp in numpy, one list of variant h: s the twelve state dwords, r the ring's dwords (both changed)"""
    n = (s[0] + 1) & 0xffffffff
    prev, own, lh = s[1 + (h + nv - 1) % nv], s[1 + h], s[4]
    age = (n - prev) & 0xffffffff if prev else 0
    turn = lh >= nv or h == (lh + 1) % nv
    w1 = h | (lh << 4) | (tag << 16)
    s[0], s[1 + h], s[4] = n, n, h
    b = 5 if age == 1 else 6 if age == 2 else 7 if age == 3 else 8
    s[b] += 1
    if not turn: s[9] += 1
    if age != 1 or not turn: s[10], s[11] = n, w1 | (min(age, 15) << 8)
    at = (n % rn) * rw
    r[at:at + 4] = [n, w1 | (min(age, 15) << 8), prev, own]
    r[rn * rw:rn * rw + 12] = [n, s[1], s[2], s[3], h] + s[5:12]


def kernel_test():
    """pair_stamp.comp on lavapipe (tools/fsr/ref.py), list after list, against stamp_model: variants in turn, then a
    reset to 0 at hist % 3 == 1 and a variant skipped"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ref
    s = [0, 0, 0, 0, 3, 0, 0, 0, 0, 0, 0, 0]; r = [0] * (64 * 4 * 2)
    st, rg = ref.Buf(struct.pack('<12I', *s)), ref.Buf(bytes(4 * len(r)))
    hs = [k % 3 for k in range(70)] + [0, 1, 2, 0] + [2, 0, 1, 2]       # list 71 (variant 0 after 0): a reset; list 75: a skip
    same = True
    for h in hs:
        ref.run('pair_stamp', (1, 1, 1), {'st': st, 'rg': rg}, push=[h, 3, 64, 4, 1, 0x5052])
        stamp_model(s, r, h)
        same &= list(struct.unpack('<12I', st.data)) == s and list(struct.unpack('<%dI' % len(r), rg.data)) == r
    print('  pair_stamp on lavapipe: %s the model over %d lists (counts 1/2/3/other %s, out of turn %d)' % (
        'equal to' if same else 'NOT equal to', len(hs), s[5:9], s[9]))
    return same and s[0] == len(hs) and s[9] == 2


def selftest():
    fails = 0 if kernel_test() else 1
    def need(c, what):
        nonlocal fails
        print('  %s: %s' % ('ok' if c else 'FAIL', what)); fails += not c
    for kind in ('right', 'reset2', 'order', 'keephist'):
        with tempfile.TemporaryDirectory() as d:
            mp = synth(d, kind)
            print('== %s' % kind)
            r = judge(load(d, mp), out=lambda s: print('   ' + s))
            if kind == 'right':
                need(r['right'] and r['odd'] == 0 and r['seq_ok'] and r['h4'] and not r['first'], 'right: paired right, no odd list, H5 not this capture')
            elif kind == 'reset2':
                need(not r['right'] and r['first'] and r['age'] == 2 and r['pred'] == 2 and r['odd'] == 0, 'reset2: H5 confirmed, two lists apart, nothing else odd')
            elif kind == 'order':
                need(r['odd'] >= 1 and not r['first'], 'order: the out-of-turn list is seen (H1/H2)')
            else:
                need(r['right'] and r['odd'] == 0 and not r['first'], 'keephist: a rebuild that keeps hist pairs right')
    print('selftest: %s' % ('PASS' if not fails else '%d FAILED' % fails))
    return fails == 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(0 if selftest() else 1)
    if len(sys.argv) != 3: sys.exit(__doc__)
    judge(load(sys.argv[1], sys.argv[2]))

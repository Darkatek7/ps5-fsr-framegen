#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_GATE=1 (tools/fsr/gate_copy.comp: in a list without a fresh copy of the game's vectors the generated frame is the
current one) and FSR_CUT=1 (the same source built with GATE_CUT, gate_copy_cut: and in a list whose newest copy is of a
camera cut) on the PC.

  tools/fsr/check-gate.py --selftest [fsr_manifest.json]

The copy's size and mv_check's threshold come from the manifest of the build under test (default: the kernel folder's own
fsr_manifest.json): 2304 x 1296 and 52, 2112 x 1188 and 43 (_r55), or 1920 x 1080 and 36 (_r50). Without a manifest that has FSR_MVCHECK's entry, 2304 x 1296 and 52.

--selftest: both kernels (out/fsr/gate_copy.spv and gate_copy_cut.spv, or LSFG_FSR_DIR) on lavapipe, with a control area
laid out as uphook.h says (both slots' tags at FSR_CP_GPU + 16 + 64 s, the tags the list before found after its clear at
FSR_CP_CLEARED, the counters at FSR_CP_GATE, the copy routine's records, struct fsr_cp_rec, at FSR_CP_REC + 64 (n % 32),
each written here: its n, and pad[0], the upscaler's input qword +0x38 whose byte 5 is the game's reset) and the push
constants tools/fsr/sequence.py gives the pass. On random RGBA8 texels and random 2:10:10:10 words (every alpha value
among them), at the display size and at an odd small size, each case must give exactly what the rule says:
  fresh (the newest tag now newer than the newest after the clear; the injector's rule, upinject.h fsr_cp_fresh_sample)
  and not a cut: the generated frame unchanged in every texel;
  stale (not newer, or no valid tag now, or nothing written at all), or, gate_copy_cut only, a cut (fresh, and the record
  of the newest tag's n holds that n and a non-zero byte 5 in pad[0]): the generated frame equal to the current frame in
  every texel, bit for bit;
and the first counter one more, the second one more exactly when stale, the third (gate_copy_cut only) one more exactly
when cut (from any value, across the wrap), with no other byte of the control area changed. A tag counts only with its
own high word (FSR_CP_TAG | slot). The records are written in every case, so that a record says "cut" where the rule
must not cut: the byte in the older copy's record, a record 32 appends old, one not yet complete (n 0), every other byte
of pad[0] 0xff with byte 5 zero; and gate_copy, which reads no record, never cuts.
FSR_MVCHECK=1 (gate_copy.comp built with GATE_MVCHECK: gate_copy_mv and gate_copy_cut_mv, and mv_check.comp before them):
  every case above again on both, with the sixteen words of mv_check at FSR_CP_MVCHECK clean (count 0): what gate_copy and
  gate_copy_cut do, and the fourth to sixth counters as the rule below says;
  mv_check alone on copy images of the console's size (2304 x 1296, or the manifest's) and of 200 x 88 (a grid smaller than one batch), with valid
  vectors everywhere (up to 3990 px, zero, exactly 4000 px and (2828, 2828), the (-10000, -10000) marker on and off the
  grid, invalid texels off the grid): each group's word equal to a model of the rule (sample i in group (i % 4096) / 256,
  NaN or Inf | longer than 4000 px << 16), every other word of the control area unchanged;
  mv_check then the gate, chained on lavapipe as the list runs them, at the display size and an odd small one, RGBA8 and
  2:10:10:10: invalid counts at the threshold (52; 36 at 50%) spread over the groups so no group alone reaches it, one below it,
  NaN in either half, Inf in one channel only, (4002, 0) and (2830, 2830), the bound itself (4000, 0) and (2828, 2828)
  not counted, letterbox bars of the marker (not counted), of (-10000, 0) and of (10000, 10000) (counted), thousands of
  invalid texels off the grid (not counted), invalid with a stale copy and with a cut; the picture the current frame
  exactly where the count reaches the threshold (or the copy is stale or cut), the fourth counter one more there (with a stale or a
  cut copy too), the largest count (sum | FSR_CP_MVTAG << 16) and its split written where the count exceeds the one the
  word holds, a word without the tag counting as 0.
Where the kernel folder holds the list its build generated (lsfg_pipe_ft.h, tools/fsr/build-test.sh; the one beside the
manifest instead where there is one: FSR_RES_PCT=toggle's 50% sequence, <kernel folder>/r50/fsr_manifest.json), its gate and
mv_check passes must have the groups and push constants used here (mv_check's grid on the console's 2304 x 1296), mv_check
before the gate, and the gate's kernel a _mv one exactly when mv_check is in the list.
Needs numpy and the container of tools/fsr/Dockerfile."""
import os, re, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def layout():
    uh = open(os.path.join(HERE, 'uphook.h')).read()
    cp = {k: int(v, 0) for k, v in re.findall(r'#define\s+(FSR_CP_\w+)\s+(0x[0-9a-fA-F]+|\d+)(?:ULL|u)?\b', uh)}
    assert re.search(r'struct fsr_cp_gpu\s*\{\s*uint64_t c0, c1, tag;\s*uint32_t sync, pad\[9\];\s*\}', uh), 'uphook.h: struct fsr_cp_gpu changed'
    # gate_copy_cut's constants: record n % 32 at FSR_CP_REC + 64 (n % 32), n its first dword, pad[0] at +40
    assert re.search(r'struct fsr_cp_rec \{[^}]*uint32_t n, hist;[^}]*uint64_t flips, ctx, up;[^}]*uint32_t at, flags;[^}]*uint64_t pad\[3\];', uh), \
        'uphook.h: struct fsr_cp_rec changed'
    assert cp['FSR_CP_NSLOT'] == 2 and cp['FSR_CP_REC'] == 0 and cp['FSR_CP_NREC'] == 32
    # GATE_MVCHECK's constants: the words' place and number, the threshold, the tag (as tools/fsr/sequence.py checks them)
    gs = open(os.path.join(HERE, 'gate_copy.comp')).read()
    m = re.search(r'const uint MV = (\d+)u, MV_GROUPS = (\d+)u;.*\n.*const uint MV_MIN = MV_MIN_N;.*\n.*const uint MV_TAG = (0x[0-9a-f]+)u;', gs)
    assert m and (int(m.group(1)), int(m.group(2)), int(m.group(3), 16)) == (cp['FSR_CP_MVCHECK'] // 4, cp['FSR_CP_MVGROUPS'], cp['FSR_CP_MVTAG']), \
        'gate_copy.comp (GATE_MVCHECK): other constants than uphook.h'
    # the threshold each _mv kernel is built with: the source's default, or its build.py variant's MV_MIN_N
    import build
    dflt = int(re.search(r'#ifndef MV_MIN_N.*\n#define MV_MIN_N (\d+)u', gs).group(1))
    for k in MV_KERNELS:
        got = [int(d[len('-DMV_MIN_N='):-1]) for d in build.HC_VARIANTS[k][1] if d.startswith('-DMV_MIN_N=')] or [dflt]
        assert got == [MV_MIN], '%s: threshold %s, not %d' % (k, got, MV_MIN)
    assert MV_MIN == round(64 * MV_GW * MV_GH / (320 * 180)), 'MV_MIN is not ps5-mvfg\'s 64 of 320 x 180 on this grid'
    return cp


# FSR_MVCHECK=1: mv_check.comp's grid on the console's copy (tools/fsr/sequence.py), the gate's threshold and the gate
# kernels that have it; set_size() takes another build's from its manifest (FSR_RES_PCT=50)
MV_RW, MV_RH, MV_STEP, MV_MIN, MV_LIMIT = 2304, 1296, 8, 52, 4000.0
MV_GW, MV_GH = MV_RW // MV_STEP, MV_RH // MV_STEP
MV_SUFFIX = ''
MV_KERNELS = ('gate_copy_mv', 'gate_copy_cut_mv')


def set_size(manifest):
    """the copy's size, mv_check's grid and the gate's threshold from a build's fsr_manifest.json; without one, or without
    FSR_MVCHECK's entry in it, the console's 60%"""
    global MV_RW, MV_RH, MV_MIN, MV_GW, MV_GH, MV_SUFFIX, MV_KERNELS
    import json
    M = json.load(open(manifest)) if os.path.exists(manifest) else {}
    gate = M.get('copy', {}).get('gate', {})
    mv = gate.get('mvcheck')
    if not mv:
        print('size: %s has no FSR_MVCHECK entry: %d x %d, threshold %d' % (manifest, MV_RW, MV_RH, MV_MIN))
        return
    MV_RW, MV_RH = M['copy']['size']
    assert M['render'] == [MV_RW, MV_RH] and mv['step'] == MV_STEP and mv['limit'] == MV_LIMIT, (M['render'], mv)
    MV_GW, MV_GH = MV_RW // MV_STEP, MV_RH // MV_STEP
    assert mv['grid'] == [MV_GW, MV_GH] and mv['samples'] == MV_GW * MV_GH, mv
    MV_MIN = mv['min']
    MV_SUFFIX = '_r%d' % M['res_pct'] if M.get('res_pct', 60) != 60 else ''
    MV_KERNELS = ('gate_copy_mv' + MV_SUFFIX, 'gate_copy_cut_mv' + MV_SUFFIX)
    assert gate['kernel'] in MV_KERNELS, ('the build\'s gate kernel is not one for its size', gate['kernel'], MV_KERNELS)
    print('size from %s: copy %d x %d, grid %d x %d, threshold %d, %s' % (manifest, MV_RW, MV_RH, MV_GW, MV_GH, MV_MIN, ' and '.join(MV_KERNELS)))
MARKER = 0xf0e2f0e2                                       # (-10000, -10000), the game's no-motion marker


def mv_push(cp, rw, rh, step=MV_STEP):                    # as tools/fsr/sequence.py gives them
    import struct
    return [(rw // step) | (rh // step) << 16, rw, step, cp['FSR_CP_MVGROUPS'], cp['FSR_CP_MVCHECK'] // 4,
            struct.unpack('<I', struct.pack('<f', MV_LIMIT * MV_LIMIT))[0]]


def mv_words(cp, img, step=MV_STEP):
    """the model of mv_check.comp: each group's word (NaN or Inf | longer than the limit << 16) for a copy image of words"""
    rh, rw = img.shape
    gw, gh = rw // step, rh // step
    w = img[step // 2::step, step // 2::step][:gh, :gw].reshape(-1)
    lo, hi = (w & 0xffff).astype(np.uint16), (w >> 16).astype(np.uint16)
    nf = ((lo & 0x7c00) == 0x7c00) | ((hi & 0x7c00) == 0x7c00)
    with np.errstate(invalid='ignore', over='ignore'):
        x, y = lo.view(np.float16).astype(np.float64), hi.view(np.float16).astype(np.float64)
        lg = ~nf & (x * x + y * y > MV_LIMIT * MV_LIMIT)
    j = np.where(w == MARKER, 0, np.where(nf, 1, np.where(lg, 0x10000, 0))).astype(np.uint64)
    g = (np.arange(len(w)) % (cp['FSR_CP_MVGROUPS'] * 256)) // 256
    return np.bincount(g, weights=j, minlength=cp['FSR_CP_MVGROUPS']).astype(np.uint64).astype(np.uint32)


def halves(x, y):                                         # RG16F texel words from two float arrays (or values)
    return np.asarray(x, np.float16).view(np.uint16).astype(np.uint32) | np.asarray(y, np.float16).view(np.uint16).astype(np.uint32) << 16


def push(cp, w, h):                                       # as tools/fsr/sequence.py gives them (FSR_GATE=1)
    return [w | h << 16, (cp['FSR_CP_GPU'] + 16) // 4, 64 // 4, cp['FSR_CP_CLEARED'] // 4, cp['FSR_CP_GATE'] // 4, cp['FSR_CP_TAG']]


RESET = 1 << 40                                           # byte 5 of the input's qword +0x38: +0x3d, the game's reset
OTHER = 0xffff00ffffffffff                                # every other byte of the qword set, the reset byte 0


def area(cp, now, cleared, count, recs, mv=None):
    """the control area up to the counters: now and cleared are two (high word, n) pairs each, count the three counters,
    recs {record index: (n, pad0)} the routine's records (the others random); mv (FSR_MVCHECK=1): (the sixteen words at
    FSR_CP_MVCHECK, or None to leave them random, and the counters 3 to 5), the area then up to behind those words"""
    n = (cp['FSR_CP_GATE'] + 64) // 4 if mv is None else (cp['FSR_CP_MVCHECK'] + 4 * cp['FSR_CP_MVGROUPS'] + 64) // 4
    a = np.random.default_rng(5).integers(0, 2 ** 32, n, dtype=np.uint64).astype(np.uint32)
    for s in range(2):
        at = (cp['FSR_CP_GPU'] + 16 + 64 * s) // 4
        a[at], a[at + 1] = now[s][1], now[s][0]
        at = (cp['FSR_CP_CLEARED'] + 8 * s) // 4
        a[at], a[at + 1] = cleared[s][1], cleared[s][0]
    for i, (n, pad0) in recs.items():
        at = (cp['FSR_CP_REC'] + 64 * i) // 4
        a[at] = n
        a[at + 10], a[at + 11] = pad0 & 0xffffffff, pad0 >> 32
    g = cp['FSR_CP_GATE'] // 4
    a[g:g + 3] = count
    if mv is not None:
        if mv[0] is not None: a[cp['FSR_CP_MVCHECK'] // 4:cp['FSR_CP_MVCHECK'] // 4 + cp['FSR_CP_MVGROUPS']] = mv[0]
        a[g + 3:g + 6] = mv[1]
    return a


def want_area(cp, ctl0, fresh, cut, cutk, mvk, mv=None):
    """what the gate leaves in the control area it was given: the counters one more as the rule says, nothing else changed;
    FSR_MVCHECK=1: the invalid lists' counter, the largest count and its split (mv: the groups' words as they are then)"""
    a = ctl0.copy()
    g = cp['FSR_CP_GATE'] // 4
    inc = lambda i: a.__setitem__(i, (int(a[i]) + 1) & 0xffffffff)
    inc(g)
    if not fresh: inc(g + 1)
    if cut: inc(g + 2)
    if mvk:
        if mv is None: mv = ctl0[cp['FSR_CP_MVCHECK'] // 4:cp['FSR_CP_MVCHECK'] // 4 + cp['FSR_CP_MVGROUPS']]
        m = sum(int(x) for x in mv) & 0xffffffff; bad = (m & 0xffff) + (m >> 16)
        if bad >= MV_MIN: inc(g + 3)
        elif fresh and not cut: inc(g + 6)
        top = int(a[g + 4]); top = top & 0xffff if top >> 16 == cp['FSR_CP_MVTAG'] else 0
        if bad > top: a[g + 4], a[g + 5] = bad | cp['FSR_CP_MVTAG'] << 16, m
    return a


def newest(cp, t): return max([n for s, (hi, n) in enumerate(t) if hi == cp['FSR_CP_TAG'] | s] + [0])   # upinject.h's fsr_cf_newest


def rule(cp, now, cleared, recs, cut_kernel):
    """(fresh, cut): fresh by the injector's rule; cut (gate_copy_cut only) where the newest tag's record holds its n and
    the reset byte"""
    n = newest(cp, now)
    fresh = n > newest(cp, cleared)
    r = recs.get(n % 32, (None, 0))
    return fresh, cut_kernel and fresh and n != 0 and r[0] == n and (r[1] >> 40) & 0xff != 0


def selftest(manifest=None):
    import ref
    set_size(manifest or os.path.join(ref.FSR_DIR, 'fsr_manifest.json'))
    cp = layout()
    T = cp['FSR_CP_TAG']
    M = 0xffffffff
    # name, now (slot 0, slot 1), cleared (slot 0, slot 1), records {index: (n, pad0)}. The name says what gate_copy_cut
    # must do ('cut' only there: gate_copy shows FSR's picture where the copy is fresh). Every case of FSR_GATE's own has
    # the newest tag's record complete with every byte but the reset byte set: no cut, whatever the other bytes hold.
    cases = [
        ('fresh: slot 0 newer', ((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (5, OTHER)}),
        ('fresh: slot 1 newer', ((T, 5), (T | 1, 6)), ((T, 5), (T | 1, 4)), {6: (6, OTHER)}),
        ('fresh: nothing valid after the clear', ((T, 1), (T | 1, 0)), ((0, 0), (0, 0)), {1: (1, OTHER)}),
        ('fresh: the clear\'s tags of the wrong slot', ((T, 9), (T | 1, 8)), ((T | 1, 20), (T, 20)), {9: (9, OTHER)}),
        ('stale: the same tags', ((T, 7), (T | 1, 8)), ((T, 7), (T | 1, 8)), {8: (8, OTHER)}),
        ('stale: older than after the clear', ((T, 7), (T | 1, 6)), ((T, 7), (T | 1, 8)), {7: (7, OTHER)}),
        ('stale: the tags of the wrong slot', ((T | 1, 9), (T, 10)), ((T, 3), (T | 1, 2)), {10: (10, OTHER)}),
        ('stale: another high word', ((T ^ 0x10000, 9), (0, 10)), ((T, 3), (T | 1, 2)), {9: (9, OTHER), 10: (10, OTHER)}),
        ('stale: nothing written', ((0, 0), (0, 0)), ((0, 0), (0, 0)), {}),
        # FSR_CUT=1
        ('cut: slot 0 newer, its record has the byte', ((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (5, RESET), 4: (4, 0)}),
        ('cut: slot 1 newer, the byte alone (0x80)', ((T, 5), (T | 1, 6)), ((T, 5), (T | 1, 4)), {6: (6, 0x80 << 40)}),
        ('cut: every byte of the qword set', ((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (5, 2 ** 64 - 1)}),
        ('cut: n across 32 (record 1)', ((T, 33), (T | 1, 32)), ((T, 31), (T | 1, 30)), {1: (33, RESET), 0: (32, 0)}),
        ('cut: n at the wrap (record 31)', ((T, M - 1), (T | 1, M)), ((T, M - 3), (T | 1, M - 2)), {31: (M, RESET), 30: (M - 1, 0)}),
        ('fresh: the byte only in the older copy\'s record', ((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 2)), {5: (5, OTHER), 4: (4, RESET)}),
        ('fresh: the record 32 appends old', ((T, 37), (T | 1, 36)), ((T, 35), (T | 1, 34)), {5: (5, RESET), 4: (36, 0)}),
        ('fresh: the record not complete (n 0)', ((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (0, RESET)}),
        ('fresh: the next append\'s record has the byte', ((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (5, 0), 6: (6, RESET)}),
        ('stale: the newest record has the byte', ((T, 7), (T | 1, 8)), ((T, 7), (T | 1, 8)), {8: (8, RESET)}),
        ('stale: nothing written, record 0 has the byte', ((0, 0), (0, 0)), ((0, 0), (0, 0)), {0: (0, RESET)}),
    ]
    rng = np.random.default_rng(13)
    bad = 0
    for kern in ('gate_copy', 'gate_copy_cut') + MV_KERNELS:
        cutk, mvk = '_cut' in kern, '_mv' in kern          # gate_copy[_cut]_mv[_r50]: FSR_MVCHECK=1, the groups' words clean here
        for w, h in ((3840, 2160), (101, 37)):
            for fmt in ('rgba8', 'rgb10a2'):
                def frame():
                    return rng.integers(0, 256, (h, w, 4), dtype=np.uint8) if fmt == 'rgba8' else \
                        rng.integers(0, 2 ** 32, (h, w), dtype=np.uint64).astype(np.uint32)
                cur = frame()
                for k, (name, now, cleared, recs) in enumerate(cases):
                    count = (0xffffffff - k % 3, 0xfffffffe + k % 4 & 0xffffffff, 0xffffffff - k % 2)
                    gen0 = frame()
                    ctl0 = area(cp, now, cleared, count, recs,
                                mv=(np.zeros(cp['FSR_CP_MVGROUPS'], np.uint32), ((0xfffffff0 + k) & 0xffffffff, 0x12345678 + k, 0x9abcdef0)) if mvk else None)
                    gen, ctl = ref.Img(fmt, gen0), ref.Buf(ctl0.tobytes())
                    t = time.time()
                    ref.run(kern, (-(-w // 32), -(-h // 32), 1), {'cur': ref.Img(fmt, cur), 'gen': gen, 'ctl': ctl}, push=push(cp, w, h))
                    fresh, cut = rule(cp, now, cleared, recs, cutk)
                    want_name = name.split(':')[0]
                    assert fresh == (want_name in ('fresh', 'cut')), name
                    assert cut == (cutk and want_name == 'cut'), name
                    shown = fresh and not cut                   # FSR's picture
                    got = gen.data
                    want = gen0 if shown else cur
                    differ = int(np.any((got != want).reshape(h, w, -1), -1).sum())
                    c = np.frombuffer(ctl.data, dtype=np.uint32)
                    g = cp['FSR_CP_GATE'] // 4
                    nc = 6 if mvk else 3 if cutk else 2
                    wrong = c != want_area(cp, ctl0, fresh, cut, cutk, mvk)
                    cnt_ok = not wrong[g:g + nc].any()
                    rest = np.concatenate([wrong[:g], wrong[g + nc:]])
                    ok = not differ and cnt_ok and not rest.any()
                    bad += not ok
                    print('%-13s %-7s %4dx%-4d %-48s %s: %d texels differ from the %s frame, counters %s, other words changed %d (%.1f s)%s' % (
                        kern, fmt, w, h, name, 'cut' if cut else 'fresh' if fresh else 'stale', differ, 'generated' if shown else 'current',
                        'right' if cnt_ok else 'WRONG (%s)' % ' '.join('%#x' % x for x in c[g:g + nc]), int(rest.sum()), time.time() - t,
                        '' if ok else '  FAIL'))
    bad += mv_alone(cp, ref, rng)
    bad += mv_chain(cp, ref, rng, T, OTHER)
    own = os.path.join(os.path.dirname(os.path.abspath(manifest)), 'lsfg_pipe_ft.h') if manifest else None
    bad += built_list(cp, own if own and os.path.exists(own) else os.path.join(ref.FSR_DIR, 'lsfg_pipe_ft.h'))
    print('selftest: %s' % ('PASS' if not bad else 'FAIL (%d)' % bad))
    return not bad


ROW = re.compile(r'\{(\d+), (\d+), (\d+), (\d+), (\d+), (\d+), "(\w*)", \{([-\d,]+)\}, \{([\d,]+)\}\}, /\* (fsr_\w+) \*/')


def built_list(cp, path):
    """The list the kernel folder's build generated (lsfg_pipe_ft.h, which tools/fsr/build-test.sh writes beside the
    kernels): the gate's and mv_check's passes must have the groups and push constants this selftest gives the kernels,
    mv_check before the gate and with it the gate's GATE_MVCHECK kernel, so the cases above are the ones the list runs."""
    if not os.path.exists(path):
        print('built list: no %s, not compared' % path)
        return 0
    rows = [(r[9], [int(x) for x in r[:6]], [int(x) for x in r[8].split(',')]) for r in ROW.findall(open(path).read())]
    gates = [(i, r) for i, r in enumerate(rows) if r[0].startswith('fsr_gate_copy')]
    mvs = [(i, r) for i, r in enumerate(rows) if r[0] == 'fsr_mv_check']
    bad = []
    for i, (name, f, pu) in gates:
        w, h = pu[0] & 0xffff, pu[0] >> 16
        if pu != push(cp, w, h) or f[4:6] != [(w + 31) // 32, (h + 31) // 32]: bad.append('%s: groups %s push %s' % (name, f[4:6], pu))
        if ('_mv' in name) != bool(mvs): bad.append('%s with %d mv_check passes' % (name, len(mvs)))
        if '_mv' in name and name[len('fsr_'):] not in MV_KERNELS: bad.append('%s: its threshold is not this size\'s (%s)' % (name, ' or '.join(MV_KERNELS)))
        if any(j > i for j, _ in mvs): bad.append('mv_check after %s' % name)
    for i, (name, f, pu) in mvs:
        if pu != mv_push(cp, MV_RW, MV_RH) or f[4:6] != [cp['FSR_CP_MVGROUPS'], 1]:
            bad.append('%s: groups %s push %s, not %s' % (name, f[4:6], pu, mv_push(cp, MV_RW, MV_RH)))
    print('built list %s: %d gate pass(es) (%s), %d mv_check pass(es): %s' % (
        path, len(gates), ', '.join(sorted({r[0] for _, r in gates})) or '-', len(mvs), '; '.join(bad) + '  FAIL' if bad else 'the same'))
    return len(bad)


def grid_at(i, gw, step=MV_STEP):                   # the copy texel (y, x) of mv_check's sample i
    return (i // gw) * step + step // 2, (i % gw) * step + step // 2


def base_copy(rng, rw, rh):
    """valid vectors everywhere, as mv_check must take them: mostly small, some up to 3990 px, zeros, the bound itself
    (exactly 4000 px, (2828, 2828): not longer) on grid texels, the marker on and off the grid; invalid texels off the grid"""
    x, y = rng.normal(0, 60, (rh, rw)), rng.normal(0, 40, (rh, rw))
    big = rng.random((rh, rw)) < 0.05
    r, a = rng.uniform(0, 3990, (rh, rw)), rng.uniform(0, 2 * np.pi, (rh, rw))
    x, y = np.where(big, r * np.cos(a), x), np.where(big, r * np.sin(a), y)
    img = halves(x, y)
    img[rng.random((rh, rw)) < 0.05] = 0
    gy, gx = np.meshgrid(np.arange(rh) % MV_STEP == MV_STEP // 2, np.arange(rw) % MV_STEP == MV_STEP // 2, indexing='ij')
    on = gy & gx
    pick = rng.random((rh, rw))
    for lo, hi, v in ((0.00, 0.01, halves(4000, 0)), (0.01, 0.02, halves(0, -4000)), (0.02, 0.03, halves(2828, 2828)),
                      (0.03, 0.04, halves(-2828, 2828)), (0.04, 0.05, MARKER)):
        img[on & (pick >= lo) & (pick < hi)] = v
    off = ~on
    for lo, hi, v in ((0.00, 0.01, 0x7e00 | int(halves(3, 0))), (0.01, 0.02, halves(np.inf, 0)), (0.02, 0.03, halves(0, -np.inf)),
                      (0.03, 0.04, halves(30000, 0)), (0.04, 0.05, MARKER), (0.05, 0.06, halves(-10000, 0))):
        img[off & (pick >= lo) & (pick < hi)] = v
    assert not mv_words({'FSR_CP_MVGROUPS': 16}, img).any(), 'base_copy: an invalid sample on the grid'
    return img


def spread(img, n, values, gw=None):
    """n grid samples set to values (cycled), spread over the 16 groups: on the console's grid (46656 samples, 32400 at
    50%; 4096 a batch of the 16 groups, b whole batches: 11, or 7) sample (k % 16) * 256 + (q % b) * 4096 + 7 + 5 (q // b),
    q = k // 16, is group k % 16's, so no group holds more than n / 16 + 1 of them; on a smaller grid sample 7 k modulo its
    size"""
    img = img.copy()
    if gw is None: gw = MV_GW
    ns = gw * (img.shape[0] // MV_STEP)
    b = MV_GW * MV_GH // 4096
    for k in range(n):
        q = k // 16
        i = (k % 16) * 256 + (q % b) * 4096 + 7 + 5 * (q // b) if ns == MV_GW * MV_GH else 7 * k % ns
        assert i < ns and (ns != MV_GW * MV_GH or (i % 4096) // 256 == k % 16)
        y, x = grid_at(i, gw)
        img[y, x] = values[k % len(values)]
    return img


NAN_X, NAN_Y = 0x7e00 | 0x1234 << 16, 0x0000 | 0x7d01 << 16       # a NaN half in x, in y
INF_X, NINF_Y = int(halves(np.inf, 12.5)), int(halves(-3, -np.inf))   # Inf in one channel only


def mv_alone(cp, ref, rng):
    """mv_check alone: each group's word equal to the model, nothing else of the control area changed"""
    bad, G, M = 0, cp['FSR_CP_MVGROUPS'], cp['FSR_CP_MVCHECK'] // 4
    for rw, rh in ((MV_RW, MV_RH), (200, 88)):
        base = base_copy(rng, rw, rh)
        gw = rw // MV_STEP
        for name, img in (('valid vectors only', base),
                          ('every kind once a group, 3 x', spread(base, 3 * 16 * 7, [NAN_X, NAN_Y, INF_X, NINF_Y, int(halves(4002, 0)),
                                                                                      int(halves(-10000, 0)), int(halves(10000, 10000))], gw)
                           if rw == MV_RW else spread(base, 20, [NAN_X, int(halves(0, 4002))], gw))):
            ctl0 = area(cp, ((0, 0), (0, 0)), ((0, 0), (0, 0)), (1, 2, 3), {}, mv=(None, (4, 5, 6)))
            ctl = ref.Buf(ctl0.tobytes())
            t = time.time()
            ref.run('mv_check', (G, 1, 1), {'cp': ref.Buf(img.tobytes()), 'ctl': ctl}, push=mv_push(cp, rw, rh))
            c = np.frombuffer(ctl.data, dtype=np.uint32)
            want = ctl0.copy(); want[M:M + G] = mv_words(cp, img)
            ok = np.array_equal(c, want)
            bad += not ok
            got = c[M:M + G].astype(np.uint64)
            print('mv_check      %4dx%-4d %-40s words: %d NaN or Inf, %d long (model %d, %d); other words changed %d (%.1f s)%s' % (
                rw, rh, name, int((got & 0xffff).sum()), int((got >> 16).sum()), int((want[M:M + G] & 0xffff).sum()),
                int((want[M:M + G] >> 16).sum()), int((np.concatenate([c[:M], c[M + G:]]) != np.concatenate([want[:M], want[M + G:]])).sum()),
                time.time() - t, '' if ok else '  FAIL'))
    return bad


def mv_chain(cp, ref, rng, T, OTHER):
    """mv_check, then the gate, on lavapipe as the list runs them"""
    G, M, TAG = cp['FSR_CP_MVGROUPS'], cp['FSR_CP_MVCHECK'] // 4, cp['FSR_CP_MVTAG']
    base = base_copy(rng, MV_RW, MV_RH)
    bars = lambda v: np.concatenate([np.full((160, MV_RW), v, np.uint32), base[160:-160], np.full((160, MV_RW), v, np.uint32)])
    offgrid = base.copy()
    gy, gx = np.meshgrid(np.arange(MV_RH) % MV_STEP == MV_STEP // 2, np.arange(MV_RW) % MV_STEP == MV_STEP // 2, indexing='ij')
    hit = ~(gy & gx) & (rng.random((MV_RH, MV_RW)) < 0.01)
    offgrid[hit] = np.array([NAN_X, NAN_Y, INF_X, int(halves(9000, 0))], np.uint32)[rng.integers(0, 4, int(hit.sum()))]
    untagged = 0x12345678
    N = MV_MIN
    below_nan = (N - 1) * 30 // 51                # 30 of 51 at the threshold 52
    over = N + 8                                  # 60 at 52
    # name (its first word says what the count must be: invalid, at 52 or more, or valid), copy image, the copy's state,
    # the largest-count word before
    cases = [
        ('valid: clean vectors', base, 'fresh', untagged),
        ('invalid: %d NaN over the 16 groups (none at %d alone)' % (N, N), spread(base, N, [NAN_X, NAN_Y]), 'fresh', untagged),
        ('valid: %d, one below (%d NaN or Inf, %d long)' % (N - 1, below_nan, N - 1 - below_nan),
         spread(base, N - 1, [NAN_X] * below_nan + [int(halves(5000, 0))] * (N - 1 - below_nan)), 'fresh', untagged),
        ('invalid: %d Inf in one channel only' % N, spread(base, N, [INF_X, NINF_Y]), 'fresh', untagged),
        ('invalid: %d long, (4002, 0) (2830, 2830) (0, -65504)' % N, spread(base, N, [int(halves(4002, 0)), int(halves(2830, 2830)),
                                                                                   int(halves(-4002, 0)), int(halves(0, -65504))]), 'fresh', untagged),
        ('valid: 400 at the bound, 4000 px and (2828, 2828)', spread(base, 400, [int(halves(4000, 0)), int(halves(0, -4000)),
                                                                                   int(halves(2828, 2828)), int(halves(-2828, -2828))]), 'fresh', untagged),
        ('valid: letterbox bars of the marker (-10000, -10000)', bars(MARKER), 'fresh', untagged),
        ('invalid: bars of (-10000, 0)', bars(int(halves(-10000, 0))), 'fresh', untagged),
        ('invalid: bars of (10000, 10000)', bars(int(halves(10000, 10000))), 'fresh', untagged),
        ('valid: %d invalid texels off the grid' % int(hit.sum()), offgrid, 'fresh', untagged),
        ('invalid: %d NaN, the copy stale' % N, spread(base, N, [NAN_X]), 'stale', untagged),
        ('invalid: %d NaN, a cut (gate_copy_mv: fresh)' % N, spread(base, N, [NAN_Y]), 'cut', untagged),
        ('invalid: %d, the largest so far %d' % (over, over + 1), spread(base, over, [NAN_X]), 'fresh', (over + 1) | TAG << 16),
        ('invalid: %d, the largest so far %d' % (over, over - 1), spread(base, over, [int(halves(0, 8000))]), 'fresh', (over - 1) | TAG << 16),
        ('valid: none, an untagged largest 0xffffffff', base, 'fresh', 0xffffffff),
        ('invalid: %d, an untagged largest 0xffffffff' % N, spread(base, N, [NAN_X]), 'fresh', 0xffffffff),
    ]
    state = {'fresh': (((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (5, OTHER)}),
             'stale': (((T, 7), (T | 1, 8)), ((T, 7), (T | 1, 8)), {8: (8, OTHER)}),
             'cut': (((T, 5), (T | 1, 4)), ((T, 3), (T | 1, 4)), {5: (5, 1 << 40), 4: (4, 0)})}
    bad = 0
    for kern in MV_KERNELS:
        cutk = '_cut' in kern
        for w, h in ((3840, 2160), (101, 37)):
            for fmt in ('rgba8', 'rgb10a2'):
                def frame():
                    return rng.integers(0, 256, (h, w, 4), dtype=np.uint8) if fmt == 'rgba8' else \
                        rng.integers(0, 2 ** 32, (h, w), dtype=np.uint64).astype(np.uint32)
                cur = frame()
                for k, (name, img, st, top) in enumerate(cases):
                    now, cleared, recs = state[st]
                    ctl0 = area(cp, now, cleared, (0xffffffff - k % 3, 7 + k, 0xfffffffe), recs, mv=(None, (0xffffffff - k % 2, top, 0x55555555)))
                    ctl = ref.Buf(ctl0.tobytes())
                    t = time.time()
                    ref.run('mv_check', (G, 1, 1), {'cp': ref.Buf(img.tobytes()), 'ctl': ctl}, push=mv_push(cp, MV_RW, MV_RH))
                    gen0 = frame()
                    gen = ref.Img(fmt, gen0)
                    ref.run(kern, (-(-w // 32), -(-h // 32), 1), {'cur': ref.Img(fmt, cur), 'gen': gen, 'ctl': ctl}, push=push(cp, w, h))
                    fresh, cut = rule(cp, now, cleared, recs, cutk)
                    words = mv_words(cp, img)
                    m = sum(int(x) for x in words) & 0xffffffff; count = (m & 0xffff) + (m >> 16)
                    invalid = count >= MV_MIN
                    assert invalid == name.startswith('invalid'), (name, count)
                    shown = fresh and not cut and not invalid
                    differ = int(np.any((gen.data != (gen0 if shown else cur)).reshape(h, w, -1), -1).sum())
                    c = np.frombuffer(ctl.data, dtype=np.uint32)
                    w0 = ctl0.copy(); w0[M:M + G] = words
                    wrong = c != want_area(cp, w0, fresh, cut, cutk, True)
                    g = cp['FSR_CP_GATE'] // 4
                    ok = not differ and not wrong.any()
                    bad += not ok
                    print('%-16s %-7s %4dx%-4d %-56s count %5d (%s): %d texels differ from the %s frame, counters %s, other words changed %d (%.1f s)%s' % (
                        kern, fmt, w, h, name, count, 'cut' if cut else 'fresh' if fresh else 'stale', differ, 'generated' if shown else 'current',
                        'right' if not wrong[g:g + 7].any() else 'WRONG (%s)' % ' '.join('%#x' % x for x in c[g:g + 7]),
                        int(np.concatenate([wrong[:g], wrong[g + 7:]]).sum()), time.time() - t, '' if ok else '  FAIL'))
    return bad


if __name__ == '__main__':
    if sys.argv[1:2] == ['--selftest'] and len(sys.argv) <= 3: sys.exit(0 if selftest(*sys.argv[2:]) else 1)
    sys.exit(__doc__)

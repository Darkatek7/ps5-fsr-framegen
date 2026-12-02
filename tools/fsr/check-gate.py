#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_GATE=1 (tools/fsr/gate_copy.comp: in a list without a fresh copy of the game's vectors the generated frame is the
current one) and FSR_CUT=1 (the same source built with GATE_CUT, gate_copy_cut: and in a list whose newest copy is of a
camera cut) on the PC.

  tools/fsr/check-gate.py --selftest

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
    return cp


def push(cp, w, h):                                       # as tools/fsr/sequence.py gives them (FSR_GATE=1)
    return [w | h << 16, (cp['FSR_CP_GPU'] + 16) // 4, 64 // 4, cp['FSR_CP_CLEARED'] // 4, cp['FSR_CP_GATE'] // 4, cp['FSR_CP_TAG']]


RESET = 1 << 40                                           # byte 5 of the input's qword +0x38: +0x3d, the game's reset
OTHER = 0xffff00ffffffffff                                # every other byte of the qword set, the reset byte 0


def area(cp, now, cleared, count, recs):
    """the control area up to the counters: now and cleared are two (high word, n) pairs each, count the three counters,
    recs {record index: (n, pad0)} the routine's records (the others random)"""
    a = np.random.default_rng(5).integers(0, 2 ** 32, (cp['FSR_CP_GATE'] + 64) // 4, dtype=np.uint64).astype(np.uint32)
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
    return a


def newest(cp, t): return max([n for s, (hi, n) in enumerate(t) if hi == cp['FSR_CP_TAG'] | s] + [0])   # upinject.h's fsr_cf_newest


def rule(cp, now, cleared, recs, cut_kernel):
    """(fresh, cut): fresh by the injector's rule; cut (gate_copy_cut only) where the newest tag's record holds its n and
    the reset byte"""
    n = newest(cp, now)
    fresh = n > newest(cp, cleared)
    r = recs.get(n % 32, (None, 0))
    return fresh, cut_kernel and fresh and n != 0 and r[0] == n and (r[1] >> 40) & 0xff != 0


def selftest():
    import ref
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
    for kern in ('gate_copy', 'gate_copy_cut'):
        cutk = kern == 'gate_copy_cut'
        for w, h in ((3840, 2160), (101, 37)):
            for fmt in ('rgba8', 'rgb10a2'):
                def frame():
                    return rng.integers(0, 256, (h, w, 4), dtype=np.uint8) if fmt == 'rgba8' else \
                        rng.integers(0, 2 ** 32, (h, w), dtype=np.uint64).astype(np.uint32)
                cur = frame()
                for k, (name, now, cleared, recs) in enumerate(cases):
                    count = (0xffffffff - k % 3, 0xfffffffe + k % 4 & 0xffffffff, 0xffffffff - k % 2)
                    gen0 = frame()
                    ctl0 = area(cp, now, cleared, count, recs)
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
                    nc = 3 if cutk else 2
                    cnt_ok = c[g] == (count[0] + 1) & 0xffffffff and c[g + 1] == (count[1] + (0 if fresh else 1)) & 0xffffffff
                    if cutk: cnt_ok = cnt_ok and c[g + 2] == (count[2] + (1 if cut else 0)) & 0xffffffff
                    rest = np.concatenate([c[:g], c[g + nc:]]) != np.concatenate([ctl0[:g], ctl0[g + nc:]])
                    ok = not differ and cnt_ok and not rest.any()
                    bad += not ok
                    print('%-13s %-7s %4dx%-4d %-48s %s: %d texels differ from the %s frame, counters %s, other words changed %d (%.1f s)%s' % (
                        kern, fmt, w, h, name, 'cut' if cut else 'fresh' if fresh else 'stale', differ, 'generated' if shown else 'current',
                        'right' if cnt_ok else 'WRONG (%s)' % ' '.join('%#x' % x for x in c[g:g + nc]), int(rest.sum()), time.time() - t,
                        '' if ok else '  FAIL'))
    print('selftest: %s' % ('PASS' if not bad else 'FAIL (%d)' % bad))
    return not bad


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(0 if selftest() else 1)
    sys.exit(__doc__)

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_BARRIER=lean: which barrier each pass of the FT sequence ends with, planned on the PC.

    barrier.py <dir> [--manifest] [--plan] [--kernels <kdir>]
                                       reads <dir>/lsfg_pipe_ft.h (mklsfg.py's output, the final pass list with LPZ's
                                       overlay and menu passes), writes <dir>/fsr_barrier.h; --manifest also records
                                       the plan in <dir>/fsr_manifest.json ("barrier"), --plan as FSR_BARRIER=plan's
                                       (the same places, every barrier the one as before); the FSR kernels' SPIR-V and
                                       json from <kdir>, <dir> by default (FSR_RES_PCT=toggle's out/fsr/r50: out/fsr)

Until now every pass of an LPZ list ended with a CS partial flush and a RELEASE_MEM that writes back and invalidates
the whole GL2 and the shader caches, then a WAIT_REG_MEM on its value (main.c's barrier()): a drain and an L2 flush per
pass, about 55 a list. Shader writes land in GL2, which every CU reads through, so a later compute pass on the same
queue needs the earlier dispatches drained and its own GL0, GL1 and scalar cache invalidated, nothing more; and a pass
that touches nothing an earlier pass of its group wrote, and writes nothing one read, needs no barrier at all (ps5-mvfg's
FSR3 path batches its passes that way, arctco: "58 to 14 GPU barriers"; the idea, not its code).

Per history variant h (the passes of mode 2 and 5 + h, in list order, without the capture section and the copy's
mode 11 passes), from the left: a pass joins the group since the last barrier unless it conflicts with a pass in it,
then the pass before it ends with a lean barrier. Conflict: both touch overlapping memory and one of them writes it
(read after write, write after read, write after write). That places every barrier as late as it can go, which gives
the fewest. The list's last pass ends with the full barrier (the display and the CPU read memory, not GL2).
  0 none   the next pass is independent of the group
  1 lean   EVENT_WRITE CS_PARTIAL_FLUSH; ACQUIRE_MEM GCR_CNTL = GLK_INV | GLV_INV | GL1_INV
  2 full   EVENT_WRITE CS_PARTIAL_FLUSH; RELEASE_MEM CACHE_FLUSH_AND_INV_TS with GLV/GL1 invalidate and GL2 writeback and
           invalidate; WAIT_REG_MEM on its value (the barrier as before); then the same ACQUIRE_MEM
The injector (lsfg_build.h, -DFSR_BARRIER_LEAN) puts a full barrier at the start of the capture section and after every
capture pass, so the section, which runs in a capture frame only, never needs this plan.

Memory a pass touches, from its bindings and what its kernel does with each (tools/fsr/access.py, from the SPIR-V):
an image of ours is its memory range (an entry of no size of its own, an alias, is the whole image it lies in); each of
the three display buffers is one resource; the game's textures are read only (and the zero image when the scan found
none); a uniform block is its bytes in the constants, a storage buffer in a constant slot its 48 bytes. Memory no pass
of the sequence ever reads (and the CPU does not, a tiled image) does not order writes: vg_clear's third buffer.
tools/fsr/listlint.py checks the lists the injector builds from this plan, hazard by hazard, from the descriptors.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import access  # noqa: E402

NONE, LEAN, FULL = 0, 1, 2
GAME = set(range(-26, -19)) | set(range(-47, -39))       # the game's textures (lp_image_desc): read only
DISPLAY = {-1: 'previous', -2: 'current', -3: 'generated'}
UI = -11


def parse_pipe(path):
    """the generated lsfg_pipe_<n>.h: kernels (name), images, passes, and the pipe's null image"""
    t = open(path).read()
    name = re.search(r'static const struct lp_pipe (\w+) = \{', t).group(1)
    sect = lambda what: t.split('static const struct %s %s_%s[] = {' % (what[0], name, what[1]), 1)[1].split('\n};', 1)[0]
    kernels = [m.group(2) for m in re.finditer(r'^\s*\{([^}]*)\}, /\* (\S+) \*/$', sect(('lp_kernel', 'KERNELS')), re.M)]
    images = []
    for m in re.finditer(r'^\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), (\d+), (\d+), (\d+), (\d+)\},?$', sect(('lp_image', 'IMAGES')), re.M):
        off, size, w, h, fmt, sw = (int(x, 0) for x in m.groups())
        images.append(dict(off=off, size=size, w=w, h=h, fmt=fmt, sw=sw))
    passes = []
    for m in re.finditer(r'^\s*\{(\d+), (\d+), (\d+), (\d+), (\d+), (\d+), "(\w*)", \{([-\d,]*)\}, \{([\d,]*)\}\}, /\* (\S+) \*/$',
                         sect(('lp_pass', 'PASSES')), re.M):
        k, mode, nb, cap, gx, gy = (int(x) for x in m.groups()[:6])
        types, refs = m.group(7), [int(x) for x in m.group(8).split(',')][:nb]
        assert len(types) == nb, m.group(0)
        passes.append(dict(k=k, mode=mode, cap=cap, gx=gx, gy=gy, type=types, ref=refs, push=[int(x) for x in m.group(9).split(',') if x], kernel=m.group(10)))
    tail = t.split('static const struct lp_pipe %s = {' % name, 1)[1]
    nums = [int(x, 0) for x in re.findall(r'-?0x[0-9a-f]+|-?\d+', tail.split('{', 1)[0])]
    # nkernels, nimages, npasses, nhipatch, consts_len, code_len; 7 offsets; flow_w, flow_h, null_img, ...
    assert nums[0] == len(kernels) and nums[1] == len(images) and nums[2] == len(passes), (nums[:3], len(kernels), len(images), len(passes))
    return dict(name=name, kernels=kernels, images=images, passes=passes, consts_len=nums[4], null_img=nums[15])


def spv_path(sid, fsr_dir):
    """where mklsfg.py's kpath finds a kernel's SPIR-V"""
    if sid.startswith('fsr_'): return os.path.join(fsr_dir, sid[4:] + '.spv')
    if sid.startswith('vg_'): return os.path.join(ROOT, 'lpz', 'source', 'vg', 'out', sid + '.spv')
    return os.path.join(ROOT, 'lpz', 'source', 'mihawk', {'overlay': 'overlay_fsr'}.get(sid, sid) + '.spv')   # mklsfg's KFILE


def uniform_bytes(sid, fsr_dir):
    """the uniform blocks' sizes of a kernel, in binding order (FSR's json; LPZ's kernels have none in this sequence)"""
    p = os.path.join(fsr_dir, sid[4:] + '.json') if sid.startswith('fsr_') else None
    if not p or not os.path.exists(p): return []
    j = json.load(open(p))
    return [b['bytes'] for b in sorted(j['bindings'], key=lambda b: b['new']) if b['kind'] == 'uniform']


def accesses(pipe, fsr_dir):
    """per pass: [(space, lo, hi, 'r' | 'w' | 'rw', binding type)], the memory it touches"""
    images, null = pipe['images'], pipe['null_img']

    def img_range(i):
        im = images[i]
        if im['size']: return im['off'], im['off'] + im['size']
        host = [x for x in images if x['size'] and x['off'] <= im['off'] < x['off'] + x['size']]
        assert len(host) == 1, 'image %d (an alias) lies in %d images' % (i, len(host))
        return host[0]['off'], host[0]['off'] + host[0]['size']

    kacc = {}
    out = []
    for i, p in enumerate(pipe['passes']):
        sid = p['kernel']
        if sid not in kacc:
            got, notes = access.ordered(spv_path(sid, fsr_dir))
            kacc[sid] = (got, uniform_bytes(sid, fsr_dir))
        acc, ub = kacc[sid]
        assert len(acc) == len(p['type']), 'pass %d (%s): %d bindings, its kernel has %d' % (i, sid, len(p['type']), len(acc))
        items, nu = [], 0
        for c, ref, a in zip(p['type'], p['ref'], acc):
            if c == 'U':                                                    # counted even when unused: ub is per U binding
                n = ub[nu] if nu < len(ub) else 48; nu += 1
            if c == 'P' or not a: continue
            if c in 'TS': assert 'w' not in a, 'pass %d (%s): a texture written' % (i, sid)
            if c == 'U':
                assert a == 'r', 'pass %d (%s): a uniform block written' % (i, sid)
                slot = -100 - ref
                items.append(('const', slot * 48, slot * 48 + n, a, c)); continue
            if c == 'B' and ref <= -100:                                    # a storage buffer in a constant slot
                slot = -100 - ref; items.append(('const', slot * 48, slot * 48 + 48, a, c)); continue
            if c == 'B' and ref == UI:
                assert a == 'r', 'pass %d (%s): LPZ\'s menu buffer written' % (i, sid)
                items.append(('ui', 0, 1, a, c)); continue
            if ref in DISPLAY: items.append(('display ' + DISPLAY[ref], 0, 1, a, c)); continue
            if ref in GAME:
                assert 'w' not in a, 'pass %d (%s): the game\'s texture %d written' % (i, sid, ref)
                items.append(('game', 0, 1, a, c))
                items.append(('image',) + img_range(null) + (a, c))       # the zero image when the scan found none
                continue
            assert ref >= 0, 'pass %d (%s): binding ref %d unknown' % (i, sid, ref)
            items.append(('image',) + img_range(ref) + (a, c))
        out.append(items)
    return out


def sinks(pipe, acc):
    """our images no pass ever reads and the CPU does not read (tiled): writes to them need no order"""
    read = [(lo, hi) for items in acc for sp, lo, hi, a, c in items if sp == 'image' and 'r' in a]
    return {(im['off'], im['off'] + im['size']) for im in pipe['images']
            if im['size'] and im['sw'] and not any(lo < im['off'] + im['size'] and im['off'] < hi for lo, hi in read)}


def conflict(x, y, sink):
    """memory both touch, one of them writing it: the item pairs (empty: independent)"""
    out = []
    for sa, la, ha, aa, ca in x:
        for sb, lb, hb, ab, cb in y:
            if sa != sb or not (la < hb and lb < ha): continue
            if 'w' not in aa and 'w' not in ab: continue
            if sa == 'image' and (la, ha) in sink and (lb, hb) in sink and 'r' not in aa + ab: continue
            out.append(((sa, la, ha, aa, ca), (sb, lb, hb, ab, cb)))
    return out


def order(pipe, h):
    """the passes of history variant h's list outside the capture section, in list order (lp_build_stream)"""
    return [i for i, p in enumerate(pipe['passes']) if p['mode'] in (2, 5 + h) and not p['cap']]


def plan(pipe, acc, nvar=3):
    sink = sinks(pipe, acc)
    n = len(pipe['passes'])
    bars, why = [[FULL] * n for _ in range(nvar)], [dict() for _ in range(nvar)]
    for h in range(nvar):
        seq, group = order(pipe, h), []
        for j, i in enumerate(seq):
            hit = [(g, c) for g in group for c in conflict(acc[g], acc[i], sink)]
            if hit:
                bars[h][seq[j - 1]] = LEAN
                why[h][seq[j - 1]] = (i, hit[0][0], hit[0][1])
                group = []
            group.append(i)
            bars[h][i] = NONE
        bars[h][seq[-1]] = FULL
    return bars, why, sink


def header(pipe, bars):
    n = len(pipe['passes'])
    rows = ',\n'.join('  {%s}' % ','.join(str(b) for b in row) for row in bars)
    return ('/* written by tools/fsr/barrier.py for FSR_BARRIER=lean: the barrier after pass i in history variant h,\n'
            ' * 0 none, 1 lean (drain; GL0, GL1, K$ invalidated), 2 full (drain, GL2 written back; the same invalidation) */\n'
            '#pragma once\n#include <stdint.h>\n#define FSR_BAR_NPASS %d\n'
            'static const uint8_t FSR_BAR[%d][%d] = {\n%s\n};\n' % (n, len(bars), n, rows))


def main():
    a = sys.argv[1:]
    man = '--manifest' in a
    mode = 'plan' if '--plan' in a else 'lean'
    a = [x for x in a if x not in ('--manifest', '--plan')]
    kd = None
    if '--kernels' in a:
        i = a.index('--kernels'); kd = a[i + 1]; del a[i:i + 2]
    if len(a) != 1: sys.exit(__doc__)
    d = a[0]
    pipe = parse_pipe(os.path.join(d, 'lsfg_pipe_ft.h'))
    acc = accesses(pipe, kd or d)
    bars, why, sink = plan(pipe, acc)
    open(os.path.join(d, 'fsr_barrier.h'), 'w').write(header(pipe, bars))
    summary = []
    for h, row in enumerate(bars):
        seq = order(pipe, h)
        lean = sum(1 for i in seq if row[i] == LEAN); full = sum(1 for i in seq if row[i] == FULL)
        summary.append(dict(variant=h, passes=len(seq), lean=lean, full=full, none=len(seq) - lean - full))
    print('barrier plan: %s; per list %s' % (
        ', '.join('h%d %d passes: %d barriers (%d lean, %d full), %d none' % (s['variant'], s['passes'], s['lean'] + s['full'], s['lean'], s['full'], s['none'])
                  for s in summary),
        'before: %d full barriers' % summary[0]['passes']))
    if man:
        mp = os.path.join(d, 'fsr_manifest.json')
        m = json.load(open(mp))
        m['barrier'] = dict(mode=mode, values='0 none, 1 lean, 2 full: after pass i in variant h; the capture section full'
                            if mode == 'lean' else '0 none, 1 and 2 the barrier as before: after pass i in variant h; the capture section as before',
                            plan=bars, lists=summary)
        json.dump(m, open(mp, 'w'), indent=1)


if __name__ == '__main__':
    main()

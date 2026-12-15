#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_RES_PCT=toggle (tools/fsr/build-test.sh): one injector with three FSR sequences.

  restoggle.py <dir60> <dir50> <dir55> <boot3 main.c>

Each folder holds a standalone build. Write <dir60>/lsfg_pipe_ft_res.h with
FT60, FT50, FT55, a working copy FT and a table of their render sizes and motion
thresholds. Compare each smaller sequence with the 60% build before combining.
The injector is compiled once, against <dir60>'s fsr_copy.h and fsr_barrier.h. So everything else the folders hold
for the injector must be the same; refused otherwise (exit 1):
  fsr_copy.h     the same lines but FSR_CP_W, FSR_CP_H, FSR_MV_MIN, FSR_MV_SAMPLES and FSR_MVCHECK's comment (the gate
                 kernel's name): those four the injector takes from FSR_RES_SEQ at run time
  fsr_barrier.h  the same bytes (one shared barrier plan), or in neither folder
  the passes     the same number, and each the same kernel, mode, bindings and capture flag (only the group counts and
                 push constants may differ): the pass and image indices fsr_copy.h names hold for both
  the images     the same number, formats and tiling (sizes and places differ)
  the kernels    the same number, registers and thread counts; their names the same but the gate's "_r50"/"_r55"
Also the TAA2U fix tools/fsr/resseq.h decodes must be boot3's (its address, the game's bytes, the patch's tail).
"""
import hashlib, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ('KERNELS', 'IMAGES', 'PASSES', 'HIPATCH', 'CONSTS', 'CODE', 'XPUSH', 'INIT')


def fail(msg):
    print('restoggle: ' + msg, file=sys.stderr)
    sys.exit(1)


def read(path):
    with open(path) as f: return f.read()


def section(text, what):
    m = re.search(r'static const struct %s FT_%s\[\] = \{\n(.*?)\n\};' % what, text, re.S)
    if not m: fail('lsfg_pipe_ft.h: no FT_%s' % what[1])
    return m.group(1).split('\n')


def body(text, n):
    """the header's declarations after its includes, every FT name made FT<n>"""
    head = '#include "lsfg_types.h"\n'
    if head not in text: fail('lsfg_pipe_ft.h: not as mklsfg.py writes it')
    b = text.split(head, 1)[1]
    b = re.sub(r'\bFT_(%s)\b' % '|'.join(NAMES), r'FT%s_\1' % n, b)
    b, k = re.subn(r'^static const struct lp_pipe FT = \{$', 'static const struct lp_pipe FT%s = {' % n, b, flags=re.M)
    if k != 1: fail('lsfg_pipe_ft.h: its lp_pipe FT not found once')
    left = re.findall(r'\bFT(?:_[A-Z]+)?\b', b)
    if left: fail('lsfg_pipe_ft.h: names left after renaming: %s' % sorted(set(left)))
    return b


def copy_defs(text):
    d = {}
    for name in ('FSR_CP_W', 'FSR_CP_H', 'FSR_MV_MIN', 'FSR_MV_SAMPLES'):
        m = re.search(r'^#define %s (\d+)u?$' % name, text, re.M)
        d[name] = int(m.group(1)) if m else None
    return d


def check_variant(d60, h60, c60, directory, header, copy, pct):
    # fsr_copy.h: line for line the same but the size and the gate's threshold
    l60, lines = c60.split('\n'), copy.split('\n')
    if len(l60) != len(lines): fail('fsr_copy.h: %d lines at 60%%, %d at alternate size' % (len(l60), len(lines)))
    may = re.compile(r'^(#define (FSR_CP_W|FSR_CP_H) \d+|#define (FSR_MV_MIN|FSR_MV_SAMPLES) \d+u|/\* FSR_MVCHECK=1: .*)$')
    for a, b in zip(l60, lines):
        if a != b and not (may.match(a) and may.match(b)): fail('fsr_copy.h differs beyond the size and the threshold:\n  60: %s\n  alternate: %s' % (a, b))
    v60, v = copy_defs(c60), copy_defs(copy)
    if (v60['FSR_CP_W'], v60['FSR_CP_H']) != (2304, 1296) or (v['FSR_CP_W'], v['FSR_CP_H']) != (3840 * pct // 100, 2160 * pct // 100):
        fail('fsr_copy.h: render sizes %s and %s, unexpected dimensions' % (v60, v))
    if (v60['FSR_MV_MIN'] is None) != (v['FSR_MV_MIN'] is None): fail('fsr_copy.h: FSR_MVCHECK in one of the two')
    # one barrier plan
    has = [os.path.exists(os.path.join(d, 'fsr_barrier.h')) for d in (d60, directory)]   # only with FSR_BARRIER=lean or plan
    if has[0] != has[1]: fail('fsr_barrier.h: in one folder only')
    if has[0] and read(os.path.join(d60, 'fsr_barrier.h')) != read(os.path.join(directory, 'fsr_barrier.h')): fail('fsr_barrier.h: the two plans differ')
    lean = [os.path.join(d, 'fsr_lean.h') for d in (d60, directory)]
    if any(map(os.path.exists, lean)):
        if not all(map(os.path.exists, lean)) or read(lean[0]) != read(lean[1]):
            fail('fsr_lean.h: the two switch layouts differ')
    # the passes, images and kernels
    pr = re.compile(r'^\s*\{(\d+), (\d+), (\d+), (\d+), (\d+), (\d+), "(\w*)", \{([-\d,]*)\}, \{([\d,]*)\}\}, /\* (\S+) \*/$')
    p60, passes = section(h60, ('lp_pass', 'PASSES')), section(header, ('lp_pass', 'PASSES'))
    if len(p60) != len(passes): fail('%d passes at 60%%, %d at alternate size' % (len(p60), len(passes)))
    for i, (a, b) in enumerate(zip(p60, passes)):
        ma, mb = pr.match(a), pr.match(b)
        if not ma or not mb: fail('pass %d: not read' % i)
        ka = ma.group(1, 2, 3, 4, 7, 8); kb = mb.group(1, 2, 3, 4, 7, 8)
        if ka != kb: fail('pass %d: kernel, mode, bindings or capture differ: %s / %s' % (i, ka, kb))
    ir = re.compile(r'^\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), (\d+), (\d+), (\d+), (\d+)\},?$')
    i60, images = section(h60, ('lp_image', 'IMAGES')), section(header, ('lp_image', 'IMAGES'))
    if len(i60) != len(images): fail('%d images at 60%%, %d at alternate size' % (len(i60), len(images)))
    for i, (a, b) in enumerate(zip(i60, images)):
        ma, mb = ir.match(a), ir.match(b)
        if not ma or not mb or ma.group(5, 6) != mb.group(5, 6): fail('image %d: format or tiling differ: %s / %s' % (i, a, b))
    kr = re.compile(r'^\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), (0x[0-9a-f]+), (\d+), (\d+), (\d+), (\d+), (\d+)\}, /\* (\S+) \*/$')
    k60, kernels = section(h60, ('lp_kernel', 'KERNELS')), section(header, ('lp_kernel', 'KERNELS'))
    if len(k60) != len(kernels): fail('%d kernels at 60%%, %d at alternate size' % (len(k60), len(kernels)))
    gates = 0
    for i, (a, b) in enumerate(zip(k60, kernels)):
        ma, mb = kr.match(a), kr.match(b)
        if not ma or not mb or ma.groups()[1:8] != mb.groups()[1:8]: fail('kernel %d: registers differ: %s / %s' % (i, a, b))
        na, nb = ma.group(9), mb.group(9)
        if na != nb:
            if nb != na + '_r%d' % pct or not na.startswith('fsr_gate_copy'): fail('kernel %d: %s at 60%%, %s at alternate size' % (i, na, nb))
            gates += 1
    if gates != (v60['FSR_MV_MIN'] is not None): fail('%d gate kernels told apart, FSR_MVCHECK %s' % (gates, v60['FSR_MV_MIN']))

def main():
    if len(sys.argv) != 5: fail(__doc__)
    dirs = dict(zip((60, 50, 55), sys.argv[1:4]))
    boot3 = sys.argv[4]
    headers = {n: read(os.path.join(d, 'lsfg_pipe_ft.h')) for n, d in dirs.items()}
    copies = {n: read(os.path.join(d, 'fsr_copy.h')) for n, d in dirs.items()}
    for pct, copy in copies.items():
        v = copy_defs(copy)
        if v['FSR_MV_MIN'] is not None or v['FSR_MV_SAMPLES'] is not None:
            cells = (3840 * pct // 800) * (2160 * pct // 800)
            if (v['FSR_MV_MIN'], v['FSR_MV_SAMPLES']) != (round(cells / 900), cells):
                fail(f'{pct}%: invalid motion threshold or sample count')
    for n in (50, 55):
        check_variant(dirs[60], headers[60], copies[60], dirs[n], headers[n], copies[n], n)
    # boot3's TAA2U fix: the address, the game's bytes and the patch's tail as tools/fsr/resseq.h decodes them
    src, rs = read(boot3), read(os.path.join(HERE, 'resseq.h'))
    hexes = lambda s: [int(x, 16) for x in re.findall(r'0x([0-9a-fA-F]{2})\b', s)]
    m = re.search(r'static struct fix_site g_res_fix = \{(0x[0-9a-f]+)u, 18,\s*\{([^}]*)\}', src)
    t = re.search(r'static const uint8_t tail\[13\] = \{([^}]*)\};', src)
    ro = re.search(r'FSR_TAA2U_ORIG\[FSR_TAA2U_LEN\] = \{([^}]*)\};', rs)
    rt = re.search(r'FSR_TAA2U_TAIL\[13\] = \{([^}]*)\};', rs)
    ra = re.search(r'#define FSR_TAA2U_RVA (0x[0-9a-f]+)u', rs)
    if not (m and t and ro and rt and ra): fail('the TAA2U fix not found in %s or resseq.h' % boot3)
    if int(m.group(1), 16) != int(ra.group(1), 16) or hexes(m.group(2)) != hexes(ro.group(1)) or hexes(t.group(1)) != hexes(rt.group(1)):
        fail('resseq.h\'s TAA2U fix is not boot3\'s (address, original bytes or tail)')
    if len(hexes(ro.group(1))) != 18 or len(hexes(rt.group(1))) != 13: fail('the TAA2U fix: 18 bytes, a 13-byte tail')
    bodies = {n: body(h, n) for n, h in headers.items()}
    init = re.search(r'static const struct lp_pipe FT60 = \{\n(.*?)\n\};', bodies[60], re.S)
    if not init: fail("FT60 initializer not found")
    out = ['/* Generated by tools/fsr/restoggle.py. FT starts at 60%. */',
           '#pragma once', '#include <stdint.h>', '#include "lsfg_types.h"', '#include "resseq.h"']
    entries = []
    for n, h in headers.items():
        v = copy_defs(copies[n])
        w, height = v['FSR_CP_W'], v['FSR_CP_H']
        minimum, samples = v['FSR_MV_MIN'] or 0, v['FSR_MV_SAMPLES'] or 0
        out.extend([f'/* FT{n} sha256 {hashlib.sha256(h.encode()).hexdigest()} */', bodies[n].rstrip(),
                    f'#define FSR_RES_W{n} {w}', f'#define FSR_RES_H{n} {height}'])
        entries.append(f'  {{{n}, {w}, {height}, {minimum}, {samples}, &FT{n}}},')
        print(f'restoggle: FT{n} {w}x{height}, motion threshold {minimum} of {samples}')
    out.extend(['static struct lp_pipe FT = {', init.group(1), '};',
                'static const struct fsr_res_seq FSR_RES_SEQ[] = {', *entries, '};', ''])
    with open(os.path.join(dirs[60], 'lsfg_pipe_ft_res.h'), 'w', newline='\n') as f: f.write('\n'.join(out))


if __name__ == '__main__':
    main()

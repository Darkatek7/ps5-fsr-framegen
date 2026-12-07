#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_RES_PCT=toggle (tools/fsr/build-test.sh): one injector with both FSR sequences.

  restoggle.py <dir60> <dir50> <boot3 main.c>

<dir60> and <dir50> hold what tools/fsr/sequence.py generated for the same defines, the game rendered at 60% (FSR_RES_PCT
unset) and at 50% (FSR_RES_PCT=50): lsfg_pipe_ft.h, fsr_copy.h, fsr_barrier.h (barrier.py), fsr_manifest.json. Both are
left as they are. Writes <dir60>/lsfg_pipe_ft_res.h: the two sequences renamed FT60 and FT50, FT (the session's,
lpz/source/mihawk/lsfg_build.h; a copy of FT60 until lp_ft_select) and FSR_RES_SEQ (tools/fsr/resseq.h).

The injector is compiled once, against <dir60>'s fsr_copy.h and fsr_barrier.h. So everything else the two folders hold
for the injector must be the same; refused otherwise (exit 1):
  fsr_copy.h     the same lines but FSR_CP_W, FSR_CP_H, FSR_MV_MIN, FSR_MV_SAMPLES and FSR_MVCHECK's comment (the gate
                 kernel's name): those four the injector takes from FSR_RES_SEQ at run time
  fsr_barrier.h  the same bytes (one barrier plan for both), or in neither folder
  the passes     the same number, and each the same kernel, mode, bindings and capture flag (only the group counts and
                 push constants may differ): the pass and image indices fsr_copy.h names hold for both
  the images     the same number, formats and tiling (sizes and places differ)
  the kernels    the same number, registers and thread counts; their names the same but the gate's "_r50"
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


def main():
    if len(sys.argv) != 4: fail(__doc__)
    d60, d50, boot3 = sys.argv[1:]
    h60, h50 = read(os.path.join(d60, 'lsfg_pipe_ft.h')), read(os.path.join(d50, 'lsfg_pipe_ft.h'))
    c60, c50 = read(os.path.join(d60, 'fsr_copy.h')), read(os.path.join(d50, 'fsr_copy.h'))
    # fsr_copy.h: line for line the same but the size and the gate's threshold
    l60, l50 = c60.split('\n'), c50.split('\n')
    if len(l60) != len(l50): fail('fsr_copy.h: %d lines at 60%%, %d at 50%%' % (len(l60), len(l50)))
    may = re.compile(r'^(#define (FSR_CP_W|FSR_CP_H) \d+|#define (FSR_MV_MIN|FSR_MV_SAMPLES) \d+u|/\* FSR_MVCHECK=1: .*)$')
    for a, b in zip(l60, l50):
        if a != b and not (may.match(a) and may.match(b)): fail('fsr_copy.h differs beyond the size and the threshold:\n  60: %s\n  50: %s' % (a, b))
    v60, v50 = copy_defs(c60), copy_defs(c50)
    if (v60['FSR_CP_W'], v60['FSR_CP_H']) != (2304, 1296) or (v50['FSR_CP_W'], v50['FSR_CP_H']) != (1920, 1080):
        fail('fsr_copy.h: render sizes %s and %s, not 2304x1296 and 1920x1080' % (v60, v50))
    if (v60['FSR_MV_MIN'] is None) != (v50['FSR_MV_MIN'] is None): fail('fsr_copy.h: FSR_MVCHECK in one of the two')
    # one barrier plan
    has = [os.path.exists(os.path.join(d, 'fsr_barrier.h')) for d in (d60, d50)]   # only with FSR_BARRIER=lean or plan
    if has[0] != has[1]: fail('fsr_barrier.h: in one folder only')
    if has[0] and read(os.path.join(d60, 'fsr_barrier.h')) != read(os.path.join(d50, 'fsr_barrier.h')): fail('fsr_barrier.h: the two plans differ')
    lean = [os.path.join(d, 'fsr_lean.h') for d in (d60, d50)]
    if any(map(os.path.exists, lean)):
        if not all(map(os.path.exists, lean)) or read(lean[0]) != read(lean[1]):
            fail('fsr_lean.h: the two switch layouts differ')
    # the passes, images and kernels
    pr = re.compile(r'^\s*\{(\d+), (\d+), (\d+), (\d+), (\d+), (\d+), "(\w*)", \{([-\d,]*)\}, \{([\d,]*)\}\}, /\* (\S+) \*/$')
    p60, p50 = section(h60, ('lp_pass', 'PASSES')), section(h50, ('lp_pass', 'PASSES'))
    if len(p60) != len(p50): fail('%d passes at 60%%, %d at 50%%' % (len(p60), len(p50)))
    for i, (a, b) in enumerate(zip(p60, p50)):
        ma, mb = pr.match(a), pr.match(b)
        if not ma or not mb: fail('pass %d: not read' % i)
        ka = ma.group(1, 2, 3, 4, 7, 8); kb = mb.group(1, 2, 3, 4, 7, 8)
        if ka != kb: fail('pass %d: kernel, mode, bindings or capture differ: %s / %s' % (i, ka, kb))
    ir = re.compile(r'^\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), (\d+), (\d+), (\d+), (\d+)\},?$')
    i60, i50 = section(h60, ('lp_image', 'IMAGES')), section(h50, ('lp_image', 'IMAGES'))
    if len(i60) != len(i50): fail('%d images at 60%%, %d at 50%%' % (len(i60), len(i50)))
    for i, (a, b) in enumerate(zip(i60, i50)):
        ma, mb = ir.match(a), ir.match(b)
        if not ma or not mb or ma.group(5, 6) != mb.group(5, 6): fail('image %d: format or tiling differ: %s / %s' % (i, a, b))
    kr = re.compile(r'^\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), (0x[0-9a-f]+), (\d+), (\d+), (\d+), (\d+), (\d+)\}, /\* (\S+) \*/$')
    k60, k50 = section(h60, ('lp_kernel', 'KERNELS')), section(h50, ('lp_kernel', 'KERNELS'))
    if len(k60) != len(k50): fail('%d kernels at 60%%, %d at 50%%' % (len(k60), len(k50)))
    gates = 0
    for i, (a, b) in enumerate(zip(k60, k50)):
        ma, mb = kr.match(a), kr.match(b)
        if not ma or not mb or ma.groups()[1:8] != mb.groups()[1:8]: fail('kernel %d: registers differ: %s / %s' % (i, a, b))
        na, nb = ma.group(9), mb.group(9)
        if na != nb:
            if nb != na + '_r50' or not na.startswith('fsr_gate_copy'): fail('kernel %d: %s at 60%%, %s at 50%%' % (i, na, nb))
            gates += 1
    if gates != (v60['FSR_MV_MIN'] is not None): fail('%d gate kernels told apart, FSR_MVCHECK %s' % (gates, v60['FSR_MV_MIN']))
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
    # the header
    b60, b50 = body(h60, 60), body(h50, 50)
    init = re.search(r'static const struct lp_pipe FT60 = \{\n(.*?)\n\};', b60, re.S)
    if not init: fail('FT60\'s initializer not found')
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
    out = ['/* written by tools/fsr/restoggle.py for FSR_RES_PCT=toggle: the two FSR sequences as mklsfg.py generated them, renamed',
           ' * FT60 (%s/lsfg_pipe_ft.h, sha256 %s)' % (os.path.basename(os.path.normpath(d60)), sha(h60)),
           ' * FT50 (%s/lsfg_pipe_ft.h, sha256 %s)' % (os.path.basename(os.path.normpath(d50)), sha(h50)),
           ' * and FT, the session\'s (lpz/source/mihawk/lsfg_build.h, lp_ft_select): FT60\'s copy until then */',
           '#pragma once', '#include <stdint.h>', '#include "lsfg_types.h"', '#include "resseq.h"',
           b60.rstrip('\n'), b50.rstrip('\n'),
           'static struct lp_pipe FT = {', init.group(1), '};',
           '#define FSR_RES_W60 %d' % v60['FSR_CP_W'], '#define FSR_RES_H60 %d' % v60['FSR_CP_H'],
           '#define FSR_RES_W50 %d' % v50['FSR_CP_W'], '#define FSR_RES_H50 %d' % v50['FSR_CP_H'],
           'static const struct fsr_res_seq FSR_RES_SEQ[2] = {',
           '  {60, %d, %d, %d, %d, &FT60},' % (v60['FSR_CP_W'], v60['FSR_CP_H'], v60['FSR_MV_MIN'] or 0, v60['FSR_MV_SAMPLES'] or 0),
           '  {50, %d, %d, %d, %d, &FT50},' % (v50['FSR_CP_W'], v50['FSR_CP_H'], v50['FSR_MV_MIN'] or 0, v50['FSR_MV_SAMPLES'] or 0),
           '};', '']
    with open(os.path.join(d60, 'lsfg_pipe_ft_res.h'), 'w', newline='\n') as f: f.write('\n'.join(out))
    print('restoggle: FT60 and FT50: %d passes, %d images, %d kernels each; fsr_copy.h and fsr_barrier.h one; 60%% %dx%d'
          ' (FSR_MVCHECK %s of %s), 50%% %dx%d (%s of %s); boot3\'s TAA2U fix as resseq.h decodes it' % (
              len(p60), len(i60), len(k60), v60['FSR_CP_W'], v60['FSR_CP_H'], v60['FSR_MV_MIN'], v60['FSR_MV_SAMPLES'],
              v50['FSR_CP_W'], v50['FSR_CP_H'], v50['FSR_MV_MIN'], v50['FSR_MV_SAMPLES']))


if __name__ == '__main__':
    main()

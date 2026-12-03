#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""ACO's own static figures of kernels as tools/fsr/build.py builds them (RADV, gfx1030, 32 lanes): registers, waves a
SIMD can hold, instructions by kind, and ACO's estimates of latency and inverse throughput (cycles, every block counted
once: a kernel's branches are not weighted by how often they run, so compare like with like). In the container of
tools/fsr/Dockerfile:

  tools/fsr/kstats.py out/fsr/pxl_apply_band_hud_ov [out/fsr-x/fi_interpolate_atlas ...]     built kernels (.spv, .json)
  tools/fsr/kstats.py --glsl tools/fsr/pxl_apply.comp -DPXL_RGB=1 -DPXL_BAND=1 ...           a GLSL source with defines
  tools/fsr/kstats.py --skip 0x200 out/fsr/fi_interpolate_atlas_hudfall_lightz_slide_hc   a path's instructions

--skip counts the instructions of build.py's listing (stem.txt) that run where no fetch through the descriptors at the
given offsets of the pass's table (0x40 a binding) runs: the block an exec-zero branch skips around such a fetch is left
out, if it is less than a quarter of the listing (else the fetch is taken to run on every path, as int18's
fi_interpolate fetches its HUD layer). fi_interpolate's HUD layer is 0x200: what runs where no HUD is near. Static counts
along that path, every other branch's blocks counted once; a rough figure for comparing two kernels.

A built kernel's figures are its .spv compiled again the way build.py compiles it (the same SPIR-V gives the same code:
build.py's calibration). Nothing is written outside a temporary directory."""
import json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import spv

KEYS = ('VGPRs', 'SGPRs', 'Pre-Sched VGPRs', 'Subgroups per SIMD', 'Code size', 'Instructions', 'Branches', 'VALU', 'SALU',
        'VMEM', 'SMEM', 'VMEM Clause', 'Latency', 'Inverse Throughput')


def stats(spv_path, types, push_bytes):
    icd = [f for f in sorted(os.listdir('/usr/share/vulkan/icd.d')) if f.startswith('radeon_icd')]
    if not icd: raise SystemExit('no RADV in /usr/share/vulkan/icd.d: run this in the container (tools/fsr/Dockerfile)')
    env = dict(os.environ, VK_ICD_FILENAMES='/usr/share/vulkan/icd.d/' + icd[0], RADV_PERFTEST='cswave32',
               RADV_FORCE_FAMILY='navi21', RADVC_SUBGROUP_SIZE='32', RADV_DEBUG='shaderstats', MESA_SHADER_CACHE_DISABLE='true')
    r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'lpz', 'source', 'shaders', 'radvc.py'), spv_path,
                        ','.join(map(str, types)), str(push_bytes), ''], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = {}
    for k in KEYS:
        m = re.search(r'^%s: (\d+)' % re.escape(k), r.stdout, re.M)
        if m: out[k] = int(m.group(1))
    if 'VGPRs' not in out: raise SystemExit('%s: no statistics (%s)' % (spv_path, r.stdout.strip()[-300:]))
    return out


def built(stem):
    j = json.load(open(stem + '.json'))
    return stats(stem + '.spv', [b['vk'] for b in j['bindings']], j['push_bytes'])


def glsl(src, defs):
    with tempfile.TemporaryDirectory() as tmp:
        raw, dense = os.path.join(tmp, 'k.raw.spv'), os.path.join(tmp, 'k.spv')
        r = subprocess.run(['glslangValidator', '-V', '--target-env', 'vulkan1.1'] + defs + [src, '-o', raw],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode: raise SystemExit('glslang: %s' % r.stdout.strip()[-400:])
        meta = spv.dense(raw, dense)
        return stats(dense, [b['vk'] for b in meta['bindings']], meta['push_bytes'])


def show(name, s):
    print('%-52s vgpr %3d (pre %3d) waves %2d  code %6d  instr %5d valu %5d vmem %4d smem %3d br %3d  lat %6d  ithr %5d' % (
        name[-52:], s['VGPRs'], s.get('Pre-Sched VGPRs', 0), s.get('Subgroups per SIMD', 0), s['Code size'], s['Instructions'],
        s['VALU'], s['VMEM'], s['SMEM'], s['Branches'], s['Latency'], s['Inverse Throughput']))


def path_counts(txt, offsets):
    """--skip: instructions by kind in the listing, without the blocks that an exec-zero branch skips around a fetch through
    a descriptor loaded from s[2:3] at one of offsets"""
    t = open(txt).read()
    lines = [l.split(';')[0].rstrip() for l in t[t.index('disasm:'):].splitlines()[1:]]
    label = {l[:-1]: i for i, l in enumerate(lines) if re.match(r'^BB\d+:$', l)}
    pat = re.compile(r's\[2:3\], (%s)\b' % '|'.join(re.escape(o) for o in offsets))
    skip = []
    for h, l in enumerate(lines):
        if not pat.search(l) or any(a <= h < b for a, b in skip): continue
        for i in range(h - 1, -1, -1):                     # the nearest exec-zero branch before it that jumps past it
            m = re.match(r'\s*s_cbranch_execz (BB\d+)', lines[i])
            if m and label[m.group(1)] > h:
                if label[m.group(1)] - i < len(lines) // 4: skip.append((i + 1, label[m.group(1)]))
                break
    c = dict(instr=0, valu=0, vmem=0, salu=0, smem=0)
    for i, l in enumerate(lines):
        op = l.split()[0] if l.strip() and not l.endswith(':') else ''
        if not op or op == 's_endpgm' or any(a <= i < b for a, b in skip): continue
        c['instr'] += 1
        k = 'valu' if op.startswith('v_') else 'vmem' if op.startswith(('image_', 'buffer_', 'global_')) else \
            'smem' if op.startswith(('s_load', 's_buffer_load')) else 'salu'
        c[k] += 1
    return c, len(skip)


def main(argv):
    if argv[:1] == ['--skip']:
        offs = argv[1].split(',')
        for stem in argv[2:]:
            c, n = path_counts((stem[:-5] if stem.endswith('.json') else stem) + '.txt', offs)
            print('%-52s without %d skipped regions: instr %5d valu %5d vmem %4d salu %4d smem %3d' % (
                os.path.basename(stem)[-52:], n, c['instr'], c['valu'], c['vmem'], c['salu'], c['smem']))
        return 0
    if argv[:1] == ['--glsl']:
        src, defs = argv[1], [a for a in argv[2:] if a.startswith('-D')]
        show(os.path.basename(src) + ' ' + ' '.join(d[2:].split('=')[0] for d in defs), glsl(src, defs))
        return 0
    for stem in argv:
        show(os.path.basename(stem), built(stem[:-5] if stem.endswith('.json') else stem))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

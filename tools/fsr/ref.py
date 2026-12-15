# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs a pass of FSR's on the PC, as the reference for what the console computed with the same inputs.

The pass is the SPIR-V that tools/fsr/build.py also gave to RADV (out/fsr/<pass>.spv), executed by lavapipe through
tools/fsr/fsrref.c. So this checks the console's execution (code generation, descriptors, formats, memory), not
anybody's reading of the shader. What it cannot show: that the inputs mean what FSR takes them for (a motion vector's
sign or scale), since both sides would agree on a wrong one.

    out = run('fi_setup', (288, 162, 1), {'rw_disocclusion_mask': mask, 'cb0': block, 'rw_counters': counters, ...})

Every binding of the pass must be given, by the name in its json; constant buffers are 'cb0', 'cb1' in binding order.
  Img(fmt, array)            an image with its texels; Img(fmt, size=(w, h)) one of zeros. fmt: a name of FORMATS.
  (img, level)               a storage binding to one level of an image with mips (Img(..., mips=n))
  bytes                      a constant buffer; Buf(bytes) a storage buffer
push= a list of push-constant dwords, for a kernel that has them (tools/fsr/*.comp).
Samplers need not be given. After the call every Img holds what the pass left in it (.levels[i]) and every Buf its
bytes (.data). Needs the container of tools/fsr/Dockerfile (lavapipe, gcc, the Vulkan headers)."""
import glob, json, os, subprocess, tempfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FSR_DIR = os.environ.get('LSFG_FSR_DIR', os.path.join(HERE, '..', '..', 'out', 'fsr'))
# name -> numpy type of a component, components
FORMATS = {'r8': (np.uint8, 1), 'r8ui': (np.uint8, 1), 'rg8': (np.uint8, 2), 'rg16i': ('<i2', 2), 'rg16f': ('<f2', 2),
           'r32ui': ('<u4', 1), 'r32f': ('<f4', 1), 'rgba8': (np.uint8, 4), 'rgb10a2': ('<u4', 1), 'rgba16f': ('<f2', 4)}
# the hardware's format numbers (the console's files carry them in their names) -> the names above
GFX = {1: 'r8', 5: 'r8ui', 14: 'rg8', 28: 'rg16i', 29: 'rg16f', 20: 'r32ui', 22: 'r32f', 56: 'rgba8', 50: 'rgb10a2', 71: 'rgba16f'}


class Img:
    def __init__(self, fmt, data=None, size=None, mips=1):
        self.fmt, self.mips = fmt, mips
        dt, c = FORMATS[fmt]
        if data is None: data = np.zeros((size[1], size[0], c), dtype=dt)
        data = np.ascontiguousarray(data, dtype=dt)
        if data.ndim == 2: data = data[..., None]
        assert data.shape[2] == c, (fmt, data.shape)
        self.h, self.w = data.shape[:2]
        self.levels = [data] + [np.zeros((max(1, self.h >> l), max(1, self.w >> l), c), dtype=dt) for l in range(1, mips)]

    @property
    def data(self): return self.levels[0][..., 0] if self.levels[0].shape[2] == 1 else self.levels[0]


class Buf:
    def __init__(self, data): self.data = bytes(data)


_binary = None
def binary():
    global _binary
    if _binary is None:
        exe = os.path.join(tempfile.gettempdir(), 'fsrref-%d' % os.getuid())
        src = os.path.join(HERE, 'fsrref.c')
        if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
            subprocess.run(['gcc', '-O1', '-o', exe, src, '-lvulkan'], check=True)
        _binary = exe
    return _binary


def run(name, groups, res, push=None):
    run_batch([(name, groups, res, push)])
    return res


def run_batch(stages):
    """Submit ordered dispatches together. Reuse Img/Buf objects for shared bindings."""
    if not stages:
        raise ValueError('empty GPU batch')
    icd = glob.glob('/usr/share/vulkan/icd.d/lvp_icd*.json')
    if not icd: raise SystemExit('no lavapipe in /usr/share/vulkan/icd.d: run this in the container of tools/fsr/Dockerfile')
    with tempfile.TemporaryDirectory() as tmp:
        job, names, outs, keep = [], {}, [], []
        def declare(r):
            if id(r) in names: return names[id(r)]
            keep.append(r)  # prevent id reuse for temporary uniform buffers
            nm = names[id(r)] = 'r%d' % len(names)
            f = os.path.join(tmp, nm + '.in')
            if isinstance(r, Img):
                with open(f, 'wb') as fh:
                    for lv in r.levels: fh.write(lv.tobytes())
                job.append('image %s %d %d %s %d %s' % (nm, r.w, r.h, r.fmt, r.mips, f))
                for l in range(r.mips): job.append('out %s %d %s' % (nm, l, os.path.join(tmp, '%s.%d' % (nm, l)))); outs.append((r, l, nm))
            else:
                open(f, 'wb').write(r.data)
                job.append('buffer %s %d %s' % (nm, len(r.data), f))
                job.append('outbuf %s %s' % (nm, os.path.join(tmp, nm + '.out'))); outs.append((r, None, nm))
            return nm
        for index, (name, groups, res, push) in enumerate(stages):
            if index:
                job.append('next')
            ncb = 0
            meta = json.load(open(os.path.join(FSR_DIR, name + '.json')))
            job += ['spv %s' % os.path.join(FSR_DIR, name + '.spv'), 'dispatch %d %d %d' % tuple(groups)]
            if meta.get('push_bytes', 0) != 4 * len(push or ()):
                raise SystemExit('%s takes %d bytes of push constants, %d given' % (name, meta.get('push_bytes', 0), 4 * len(push or ())))
            if push: job.append('push %d %s' % (len(push), ' '.join('%d' % (x & 0xffffffff) for x in push)))
            for b in meta['bindings']:
                key = b['name']
                if b['kind'] == 'uniform': key = 'cb%d' % ncb; ncb += 1
                if b['kind'] == 'sampler': job.append('bind %d sampler' % b['new']); continue
                if key not in res: raise SystemExit('%s: no resource given for binding "%s"' % (name, key))
                r = res[key]
                if b['kind'] == 'uniform':
                    if not isinstance(r, Buf):
                        r = Buf(bytes(r).ljust(b['bytes'], b'\0'))
                    if len(r.data) < b['bytes']:
                        raise ValueError('short shared uniform buffer')
                    job.append('bind %d uniform %s' % (b['new'], declare(r)))
                elif b['kind'] == 'buffer': job.append('bind %d ssbo %s' % (b['new'], declare(r)))
                elif b['kind'] == 'texture': job.append('bind %d texture %s' % (b['new'], declare(r)))
                else:
                    r, level = r if isinstance(r, tuple) else (r, 0)
                    job.append('bind %d storage %s %d' % (b['new'], declare(r), level))
        open(os.path.join(tmp, 'job'), 'w').write('\n'.join(job) + '\n')
        p = subprocess.run([binary(), os.path.join(tmp, 'job')], env=dict(os.environ, VK_ICD_FILENAMES=icd[0]),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode: raise SystemExit('%s on the PC: %s' % (name, p.stdout.strip()[-400:] or 'died (%d)' % p.returncode))
        for r, l, nm in outs:
            if l is None: r.data = open(os.path.join(tmp, nm + '.out'), 'rb').read()
            else: r.levels[l] = np.fromfile(os.path.join(tmp, '%s.%d' % (nm, l)), dtype=r.levels[l].dtype).reshape(r.levels[l].shape)


def console(folder, entry):
    """An image of a capture as the manifest names it: its texels (true size) and the fsrref format of its file."""
    hits = glob.glob(os.path.join(folder, 'img%d_*.bin' % entry['index']))
    if len(hits) != 1: raise SystemExit('expected one img%d_*.bin in %s, found %d' % (entry['index'], folder, len(hits)))
    fmt = GFX[int(hits[0].rsplit('_f', 1)[1].split('.')[0])]
    dt, c = FORMATS[fmt]
    a = np.fromfile(hits[0], dtype=dt)
    if a.size != entry['stored_w'] * entry['stored_h'] * c: raise SystemExit('%s: %d values, expected %d' % (hits[0], a.size, entry['stored_w'] * entry['stored_h'] * c))
    return Img(fmt, a.reshape(entry['stored_h'], entry['stored_w'], c)[:entry['h'], :entry['w']])

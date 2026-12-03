# SPDX-License-Identifier: GPL-3.0-or-later
"""What a compute kernel does with each of its descriptor bindings, read from its SPIR-V: 'r' (it loads, samples or
fetches), 'w' (it stores), 'rw' (both, or an atomic), '' (bound and never touched).

    access.py <kernel.spv> ...       prints each binding's access
    access.py --selftest             checks the walker on LPZ's and FSR's kernels whose sources say what they do

tools/fsr/barrier.py plans the FSR sequence's barriers from it and tools/fsr/listlint.py checks them with it: a pass
that only reads an image does not need a barrier against another reader. The walker follows every id derived from a
binding's variable (loads of image handles, access chains, texel pointers, copies, phis, selects) to the instructions
that use it. Anything it does not know (a call that takes such an id, a store of a pointer, an unknown opcode with
such an operand) counts as 'rw', so an unknown never makes a binding look read-only. The kernels here are flat: no
function takes a resource."""
import os
import struct
import sys

# opcodes (SPIR-V 1.6 unified spec)
LOAD, STORE, COPY_MEMORY = 61, 62, 63
CHAIN = (65, 66, 67, 70)                      # OpAccessChain, OpInBoundsAccessChain, OpPtrAccessChain, OpInBoundsPtrAccessChain
COPY_OBJECT, BITCAST = 83, 124
TEXEL_POINTER = 60
SAMPLED_IMAGE, IMAGE = 86, 100
IMAGE_READS = set(range(87, 99)) | set(range(305, 321)) | {4500}   # sample, fetch, gather, read (and sparse ones)
IMAGE_WRITE = 99
IMAGE_QUERIES = set(range(101, 108))          # format, order, size, lod, levels, samples: no memory access
ATOMIC_LOAD, ATOMIC_STORE = 227, 228
ATOMIC_RMW = set(range(229, 243)) | {6035, 5614, 5615}   # exchange ... xor, float add, min, max
ARRAY_LENGTH = 68
FUNCTION_CALL = 57
PHI, SELECT = 245, 169
SKIP = (set(range(0, 53)) - {12}) | {71, 72, 73, 74, 75, 330, 331, 332, 400, 401, 402}   # debug, types, constants, decorations (not OpExtInst)
NO_RESULT = {STORE, COPY_MEMORY, IMAGE_WRITE, ATOMIC_STORE, 224, 225, 246, 247, 249, 250, 251, 252, 253, 254, 255, 56}
NON_WRITABLE, NON_READABLE = 24, 25


def access(path):
    """{binding: 'r' | 'w' | 'rw' | ''} of the kernel's SPIR-V at path (descriptor set 0), and notes on what forced 'rw'"""
    raw = open(path, 'rb').read()
    w = struct.unpack('<%dI' % (len(raw) // 4), raw)
    assert w[0] == 0x07230203, '%s: not SPIR-V' % path
    inst, types, ptr_to, binding, var_class, decor = [], {}, {}, {}, {}, {}
    o = 5
    while o < len(w):
        ln, op = w[o] >> 16, w[o] & 0xffff
        assert ln, '%s: an instruction of length 0 at word %d' % (path, o)
        a = w[o + 1:o + ln]
        inst.append((op, a))
        if op == 71 and a[1] == 33: binding[a[0]] = a[2]
        elif op == 71 and a[1] in (NON_WRITABLE, NON_READABLE): decor.setdefault(a[0], set()).add(a[1])
        elif op == 25: types[a[0]] = 'image'
        elif op == 26: types[a[0]] = 'sampler'
        elif op == 27: types[a[0]] = 'sampled_image'
        elif op == 32: ptr_to[a[0]] = a[2]
        elif op == 59: var_class[a[1]] = a[2]
        o += ln
    tracked = {v: b for v, b in binding.items() if v in var_class}
    acc = {b: set() for b in tracked.values()}
    notes = []

    def touch(b, what, why=None):
        if not what <= acc[b]:
            acc[b] |= what
            if why: notes.append('binding %d: %s' % (b, why))
            return True
        return False

    def track(i, b):
        if tracked.get(i) is None:
            tracked[i] = b
            return True
        return False

    changed = True
    while changed:                                                    # to a fixed point (phis can come before their sources)
        changed = False
        for op, a in inst:
            if op in SKIP or op == 59: continue
            if op == LOAD:
                b = tracked.get(a[2])
                if b is None: continue
                if types.get(a[0]) in ('image', 'sampler', 'sampled_image'): changed |= track(a[1], b)   # a handle
                else: changed |= touch(b, {'r'})
            elif op == STORE:
                if a[0] in tracked: changed |= touch(tracked[a[0]], {'w'})
                if a[1] in tracked: changed |= touch(tracked[a[1]], {'r', 'w'}, 'stored somewhere')
            elif op == COPY_MEMORY:
                if a[0] in tracked: changed |= touch(tracked[a[0]], {'w'})
                if a[1] in tracked: changed |= touch(tracked[a[1]], {'r'})
            elif op in CHAIN or op in (COPY_OBJECT, BITCAST, TEXEL_POINTER, SAMPLED_IMAGE, IMAGE):
                if a[2] in tracked: changed |= track(a[1], tracked[a[2]])
            elif op in IMAGE_READS:
                if a[2] in tracked: changed |= touch(tracked[a[2]], {'r'})
            elif op == IMAGE_WRITE:
                if a[0] in tracked: changed |= touch(tracked[a[0]], {'w'})
            elif op in IMAGE_QUERIES or op == ARRAY_LENGTH:
                continue
            elif op == ATOMIC_LOAD:
                if a[2] in tracked: changed |= touch(tracked[a[2]], {'r'})
            elif op == ATOMIC_STORE:
                if a[0] in tracked: changed |= touch(tracked[a[0]], {'w'})
            elif op in ATOMIC_RMW:
                if a[2] in tracked: changed |= touch(tracked[a[2]], {'r', 'w'})
            elif op in (PHI, SELECT):
                srcs = a[2::2] if op == PHI else a[3:5]
                for s in srcs:
                    if s in tracked: changed |= track(a[1], tracked[s])
            else:                                                     # unknown use: read and write
                ids = a if op in NO_RESULT else a[2:]
                for x in ids:
                    if x in tracked: changed |= touch(tracked[x], {'r', 'w'}, 'opcode %d' % op)
    out = {}
    for v, b in binding.items():
        if v not in var_class: continue
        s = acc[b]
        if NON_WRITABLE in decor.get(v, ()) and 'w' in s: notes.append('binding %d: written but NonWritable' % b)
        out[b] = ''.join(c for c in 'rw' if c in s)
    return out, notes


def ordered(path):
    """the accesses in binding order: entry i belongs to the kernel's i-th binding (the order of a pass's bindings)"""
    acc, notes = access(path)
    return [acc[b] for b in sorted(acc)], notes


def disasm_writes(txt):
    """does RADV's listing of the kernel (stem.txt) store to memory: image or buffer stores, atomics, global stores"""
    dis = open(txt).read().split('disasm:', 1)[-1]
    return any(k in dis for k in ('image_store', 'image_atomic', 'buffer_store', 'buffer_atomic', 'global_store',
                                  'global_atomic', 'flat_store', 'flat_atomic', 'tbuffer_store'))


def selftest():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.join(here, '..', '..')
    fsr = os.path.join(root, 'out', 'fsr')
    want = {                                                          # what each kernel's source says it does
        os.path.join(root, 'lpz', 'source', 'mihawk', 'boxcopy.spv'): ['r', 'w'],
        os.path.join(root, 'lpz', 'source', 'mihawk', 'overlay.spv'): ['rw'],
        os.path.join(root, 'lpz', 'source', 'mihawk', 'menu.spv'): ['rw', 'r'],
        os.path.join(root, 'lpz', 'source', 'vg', 'out', 'vg_clear.spv'): ['w', 'w', 'w'],
        os.path.join(root, 'lpz', 'source', 'mihawk', 'rawmvf.spv'): ['r', 'w'],
        os.path.join(fsr, 'border_repair.spv'): ['rw'],
        os.path.join(fsr, 'hud_keep.spv'): ['r', 'w'],
        os.path.join(fsr, 'ov_mark.spv'): ['r', 'r', 'w'],
        os.path.join(fsr, 'light_ov.spv'): ['r', 'r', 'w', 'r', 'r'],
        os.path.join(fsr, 'pxl_mean_ov.spv'): ['r', 'r', 'w', 'r', 'r'],
        os.path.join(fsr, 'hud_coarse.spv'): ['r', 'r', 'w'],           # FSR_HUDCOARSE=1: the layer, the kept coverage, the light buffer
        # FSR_OVCLEAN=1's field passes (ffx-ovclean.patch): the marks and both saves read, nothing more written
        os.path.join(fsr, 'fi_game_motion_vector_field_edgefield_stillfield_ov.spv'): ['r'] * 8 + ['rw', 'rw', 'r', ''],
        os.path.join(fsr, 'fi_optical_flow_vector_field_ov.spv'): ['r', 'r', '', 'r', 'r', 'r', 'r', 'r', 'rw', 'rw', 'r', ''],
    }
    bad = 0
    for p, exp in want.items():
        if not os.path.exists(p): print('selftest: %s missing' % p); bad += 1; continue
        got, notes = ordered(p)
        ok = got == exp
        print('selftest: %-28s %-22s %s' % (os.path.basename(p), ' '.join(x or '-' for x in got), 'ok' if ok else 'WANT ' + ' '.join(exp)))
        bad += not ok
    # FSR's kernels: an r_ binding is never written; a kernel writes memory exactly when RADV's code stores
    n = 0
    # the kernels the sequence in that folder runs, when its manifest is there: a folder can also hold kernels of other
    # groups (the upscaler's, from tools/fsr/docker-build.sh up), which no list here binds
    used = None
    if os.path.exists(os.path.join(fsr, 'fsr_manifest.json')):
        import json
        used = {p['kernel'][4:] for p in json.load(open(os.path.join(fsr, 'fsr_manifest.json')))['passes']
                if p['kernel'].startswith('fsr_')}
    for f in sorted(os.listdir(fsr)) if os.path.isdir(fsr) else []:
        if not f.endswith('.json') or f.startswith('_') or f == 'fsr_manifest.json': continue
        if used is not None and f[:-5] not in used: continue
        stem = os.path.join(fsr, f[:-5])
        if not os.path.exists(stem + '.spv') or not os.path.exists(stem + '.txt'): continue
        import json
        j = json.load(open(stem + '.json'))
        if 'bindings' not in j: continue
        got, notes = ordered(stem + '.spv')
        if len(got) != len(j['bindings']): print('selftest: %s: %d bindings, the json has %d' % (f, len(got), len(j['bindings']))); bad += 1; continue
        for b, g in zip(sorted(j['bindings'], key=lambda b: b['new']), got):
            if b['kind'] in ('texture', 'uniform', 'sampler') and 'w' in g:
                print('selftest: %s: %s binding %s is written' % (f, b['kind'], b['name'])); bad += 1
        if any('w' in g for g in got) != disasm_writes(stem + '.txt'):
            print('selftest: %s: the SPIR-V %s, RADV\'s code %s' % (f, 'writes' if any('w' in g for g in got) else 'does not write',
                                                                    'stores' if disasm_writes(stem + '.txt') else 'does not store')); bad += 1
        n += 1
    print('selftest: %d FSR kernels checked against their json and RADV\'s code: %s' % (n, 'ok' if not bad else '%d FAILED' % bad))
    return bad


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(1 if selftest() else 0)
    if not sys.argv[1:]: sys.exit(__doc__)
    for p in sys.argv[1:]:
        got, notes = ordered(p)
        print('%s: %s%s' % (p, ' '.join(x or '-' for x in got), ''.join('\n  note: ' + n for n in notes)))

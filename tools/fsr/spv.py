# SPDX-License-Identifier: GPL-3.0-or-later
"""SPIR-V helpers for the FSR pass build.

dense(src, dst) renumbers a compute shader's descriptor bindings 0..n-1 in (set, binding) order and returns what a
port needs to know about it. lpz/source/shaders/radvc.py gives entry i of its type list binding i, and FSR numbers
its bindings sparsely (textures from 0, images from 100, constant buffers from 200, samplers from 300, buffers from
400), so the SPIR-V has to be renumbered before RADV sees it."""
import struct

FORMATS = {0: 'unknown', 1: 'rgba32f', 2: 'rgba16f', 3: 'r32f', 4: 'rgba8', 6: 'rg32f', 7: 'rg16f', 8: 'r11g11b10f',
           9: 'r16f', 11: 'rgb10a2', 12: 'rg16', 13: 'rg8', 14: 'r16', 15: 'r8', 21: 'rgba32i', 24: 'r32i',
           25: 'rg32i', 26: 'rg16i', 30: 'rgba32ui', 33: 'r32ui', 35: 'rg32ui', 36: 'rg16ui', 38: 'r16ui', 39: 'r8ui'}
# VkDescriptorType, as radvc.py takes them
SAMPLER, TEXTURE, IMAGE, UNIFORM, BUFFER = 0, 2, 3, 6, 7


def dense(src, dst):
    raw = open(src, 'rb').read()
    w = list(struct.unpack('<%dI' % (len(raw) // 4), raw))
    types, ptrs, var, names, consts, mname = {}, {}, {}, {}, {}, {}
    bind_at, dset, block, moff, stride, local = {}, {}, {}, {}, {}, None

    def text(words):
        return struct.pack('<%dI' % len(words), *words).split(b'\0', 1)[0].decode()

    o = 5
    while o < len(w):
        ln, op = w[o] >> 16, w[o] & 0xffff
        a = w[o + 1:o + ln]
        if op == 5: names[a[0]] = text(a[1:])                               # OpName
        elif op == 6: mname.setdefault(a[0], {})[a[1]] = text(a[2:])        # OpMemberName
        elif op == 16 and a[1] == 17: local = a[2:5]                        # OpExecutionMode LocalSize
        elif op == 71:                                                      # OpDecorate
            if a[1] == 33: bind_at[a[0]] = o + 3                            # Binding
            elif a[1] == 34: dset[a[0]] = a[2]                              # DescriptorSet
            elif a[1] in (2, 3): block[a[0]] = a[1]                         # Block, BufferBlock
            elif a[1] == 6: stride[a[0]] = a[2]                             # ArrayStride
        elif op == 72 and a[2] == 35: moff.setdefault(a[0], {})[a[1]] = a[3]   # OpMemberDecorate Offset
        elif op == 21: types[a[0]] = ('int', a[1])
        elif op == 22: types[a[0]] = ('float', a[1])
        elif op == 23: types[a[0]] = ('vec', a[1], a[2])
        elif op == 24: types[a[0]] = ('mat', a[1], a[2])
        elif op == 25: types[a[0]] = ('img', a[6], a[7])                    # sampled (1 texture, 2 storage), format
        elif op == 26: types[a[0]] = ('sampler',)
        elif op == 28: types[a[0]] = ('array', a[1], a[2])
        elif op == 29: types[a[0]] = ('rtarray', a[1])
        elif op == 30: types[a[0]] = ('struct', a[1:])
        elif op == 32: ptrs[a[0]] = a[2]                                    # OpTypePointer -> pointee
        elif op == 43: consts[a[1]] = a[2]                                  # OpConstant
        elif op == 59: var[a[1]] = (a[0], a[2])                             # OpVariable: pointer type, storage class
        o += ln

    def size(t):
        ty = types[t]
        if ty[0] in ('int', 'float'): return ty[1] // 8
        if ty[0] in ('vec', 'mat'): return size(ty[1]) * ty[2]
        if ty[0] == 'array': return stride.get(t, size(ty[1])) * consts[ty[2]]
        if ty[0] == 'struct': return max(moff[t][i] + size(m) for i, m in enumerate(ty[1])) if ty[1] else 0
        return 0

    res, push = [], 0
    for v, (pt, sc) in var.items():
        t = ptrs[pt]
        if sc == 9: push = size(t); continue                               # PushConstant
        if v not in bind_at: continue
        ty, count = types[t], 1
        if ty[0] == 'array': count = consts[ty[2]]; t = ty[1]; ty = types[t]
        r = dict(name=names.get(v, ''), set=dset.get(v, 0), old=w[bind_at[v]], count=count, at=bind_at[v])
        if ty[0] == 'sampler': r.update(kind='sampler', vk=SAMPLER)
        elif ty[0] == 'img' and ty[1] == 1: r.update(kind='texture', vk=TEXTURE)
        elif ty[0] == 'img': r.update(kind='image', vk=IMAGE, fmt=FORMATS.get(ty[2], str(ty[2])))
        elif ty[0] == 'struct' and (sc == 12 or block.get(t) == 3): r.update(kind='buffer', vk=BUFFER)
        elif ty[0] == 'struct':                                             # members: where the host has to put each value
            r.update(kind='uniform', vk=UNIFORM, bytes=size(t),
                     members={mname.get(t, {}).get(i, str(i)): moff[t][i] for i in range(len(ty[1]))})
        else: raise SystemExit('%s: binding %d has a type this tool does not know' % (src, r['old']))
        res.append(r)
    res.sort(key=lambda r: (r['set'], r['old']))
    for i, r in enumerate(res):
        w[r.pop('at')] = i
        r['new'] = i
    open(dst, 'wb').write(struct.pack('<%dI' % len(w), *w))
    return dict(local_size=local, push_bytes=push, bindings=res)

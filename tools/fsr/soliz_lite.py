# SPDX-License-Identifier: GPL-3.0-or-later
"""Read only the tested SOLIZ Lite compute graphs of windystrife's ViceFX F7c.

The source of the table layout is native/m3b3/fsr4/{gen_f4_h.py,fsr4_f4.inc}
in https://github.com/windystrife/ps5-vicefx. The generated data header is
not shipped in the source tree. No executable code from the PS5 runs here.
Keep the model and its generated files local.
"""
import hashlib
import json
import os
from pathlib import Path
import struct
import spv

URL = ('https://github.com/windystrife/ps5-vicefx/releases/download/'
       'fsr4-f7c-20261213/ps5-fg-f7c.elf')
# The 2026-12-14 rebuild replaced the asset at the same URL. Both files
# contain identical Lite model regions. Preserve verified local copies.
RELEASES = {
    '91feaf6f6b4e79e63dd6322d3dc819aa92a6db5be421717fce4f7e0b7de26d14': 34568400,
    '8c0d47904fc623d8fa53721719f6e84cbfbab01a60a7f8d4350f4a9ce7fb4c62': 42089832,
}
MAX_RELEASE_BYTES = max(RELEASES.values())
KERNELS = 'pre d1 l2a0 l2a1 d2 l30 l31 l32 u3 l2b0 l2b1 u2 head'.split()
ROLES = 'history velocity depth color recurrent exposure reproject scratch cb0 sampler output'.split()
KINDS = 'buffer uniform image texture sampler'.split()

# Shader and weight data ranges in this specific release only. S3 reuses
# some stages with distinct trained weights. The full model is not used.
GRAPHS = {
    (1080, 1440): (33398808, 21006472, 0,
           (8235080, 8277576, 8299096, 8407768, 8516440, 8590120, 8867608,
            8590120, 9145096, 8407768, 8299096, 9219560, 9241736)),
    (1080, 2160): (33399976, 21125160, 12,
           (9265752, 9308248, 9329768, 9438440, 9547112, 9620792, 9898280,
            9620792, 10175768, 9438440, 9329768, 10250232, 10272408)),
}


# S3_stu4q has a different pre-pass and uses the original S3 checkpoint.
# The other twelve shader programs are shared with the 1080p to 4K graph.
GRAPHS[1440, 2160] = (33401144, 21006472, 0, (10296424, *GRAPHS[1080, 2160][3][1:]))


def read_release(path):
    with Path(path).open('rb') as stream:
        data = stream.read(MAX_RELEASE_BYTES + 1)
    if RELEASES.get(hashlib.sha256(data).hexdigest()) != len(data):
        raise ValueError('Unverified ViceFX F7c file. Expected SHA256 ' + ' or '.join(RELEASES))
    return data


def prepare(path, height, directory, render=1080):
    data = read_release(path)
    table, weights, first_weight, shaders = GRAPHS[render, height]
    family, w, h, iw, ih, scratch, count = struct.unpack_from('<7I', data, table + 16)
    if (family, w, h, iw, ih, count) != (0, height*16//9, height, render*16//9, render, 13):
        raise ValueError('Unexpected student graph')
    # F7c shares the exposure and post-sharpening shaders across resolutions.
    for name, start, size in (('exposure', 20979288, 10324), ('rcas', 20989624, 16688)):
        shader = directory / (name + '.spv')
        shader.write_bytes(data[start:start+size])
        meta = spv.dense(shader, shader)
        if meta['local_size'] != [8, 8, 1] or meta['push_bytes']:
            raise ValueError('Unexpected workgroup in ' + name)
        shader.with_suffix('.json').write_text(json.dumps(meta))
    stages = []
    for i, (name, start) in enumerate(zip(KERNELS, shaders)):
        kernel = table + 48 + i*80
        words, x, y, n = struct.unpack_from('<4I', data, kernel + 16)
        bindings = dict()
        weight = None
        for j in range(n):
            key, kind, role = struct.unpack_from('<HBB', data, kernel + 32 + j*4)
            if role >= len(ROLES):
                index = role - len(ROLES)
                if index != first_weight + i - 1:
                    raise ValueError('Wrong Lite checkpoint')
                size, = struct.unpack_from('<I', data, 33427336 + 24*index + 16)
                weight = data[weights:weights+size]
                weights += size
                bindings[key] = ('buffer', 'weight')
            else:
                bindings[key] = (KINDS[kind], ROLES[role])
        shader = directory / (name + '.spv')
        shader.write_bytes(data[start:start+words*4])
        meta = spv.dense(shader, shader)
        if len(meta['bindings']) != n or meta['push_bytes'] or bool(i) != bool(weight):
            raise ValueError('Unexpected Lite resources in ' + name)
        for b in meta['bindings']:
            kind, role = bindings[b['old']]
            if b['kind'] != kind or b['count'] != 1 or b['set'] != 0:
                raise ValueError('Unexpected descriptor in ' + name)
            b['name'] = role
        shader.with_suffix('.json').write_text(json.dumps(meta))
        stages.append((name, (x, y, 1), weight))
    if (render, height) == (1080, 1440):
        (directory / 'pre_original.spv').write_bytes((directory / 'pre.spv').read_bytes())
        (directory / 'pre_original.json').write_bytes((directory / 'pre.json').read_bytes())
        if os.environ.get('SOLIZ_VGUARD', '1') == '1':  # 0: as F7c (console test 2026-12-15: no change in the speckle)
            guard_velocity(directory / 'pre.spv')
    return (w, h), scratch, stages


def guard_velocity(shader):
    """Use the LPZ 4000-render-pixel radius in the pinned Lite prepass.

    The original positive-only comparison on scaled velocity misses negative
    outliers. Reuse its invalid-history path and its NaN/Inf checks. Check
    raw pixel displacement before the model's scale, without another pass.
    """
    raw = shader.read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    out = list(words[:5])
    i, seen = 5, set()
    # Exact instructions in the SHA-pinned, densely bound S3_stuq shader.
    expected = {(95, 814): (45, 814, 812, 813, 2, 24),
                (79, 815): (26, 815, 814, 814, 0, 1),
                (43, 836): (9, 836, 0x49742400),
                (186, 838): (822, 838, 835, 837),
                (154, 839): (108, 839, 838)}
    while i < len(words):
        n, op = words[i] >> 16, words[i] & 65535
        if not n or i+n > len(words):
            raise ValueError('Malformed Lite prepass')
        a = words[i+1:i+n]
        key = (op, a[1]) if len(a) > 1 else None
        if key in expected:
            if key in seen or expected[key] != a:
                raise ValueError('Unexpected Lite velocity instruction')
            seen.add(key)
        if key == (43, 836):
            out.extend((4 << 16 | 43, 9, 836, 0x4b742400))  # 4000 squared
        elif key == (186, 838):
            out.extend((5 << 16 | 148, 9, 838, 815, 815))  # OpDot raw.xy
        elif key == (154, 839):
            out.extend((5 << 16 | 186, 108, 839, 838, 836))
        else:
            out.extend(words[i:i+n])
        i += n
    if seen != expected.keys():
        raise ValueError('Lite velocity guard mismatch')
    shader.write_bytes(struct.pack('<%dI' % len(out), *out))


def constants(w, h, reset, jitter=(0, 0), sharpness=0, render=1080):
    """F7c smooth exposure and ungraded linear RGB. Jitter is in game render pixels."""
    iw, ih = render*16//9, render
    jx, jy = jitter
    # Word 23 must stay zero even when sharpening. Only RCAS reads word 24.
    return struct.pack('<16f5I2fIf3I', 1/w, 1/h, w/iw, h/ih, iw/w, ih/h, -jx, -jy,
                       1/iw, 1/ih, w, h, iw, ih, 0, 0, w, h, int(reset), iw, ih,
                       1, 1, 0, sharpness, 0, 1, 0)


def lower_head(shader):
    """Express LocalInvocationIndex using the existing GlobalInvocationId.

    In a fixed 8x8x1 workgroup this is (x & 7) + ((y & 7) << 3).
    On gfx1030 this avoids the extra TG_SIZE input required by RADV's
    multi-wave linear index lowering. Leave the barrier and all LDS intact.
    """
    raw = shader.read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    out = list(words[:5])
    constants, builtins, types = {}, {}, {}
    i, replaced = 5, 0
    size = None
    while i < len(words):
        n, op = words[i] >> 16, words[i] & 65535
        if not n or i+n > len(words):
            raise ValueError('Malformed SPIR-V')
        a = words[i+1:i+n]
        if op == 16 and a[1] == 17:  # OpExecutionMode LocalSize
            size = a[2:]
        elif op == 71 and a[1] == 11:  # BuiltIn decoration
            builtins[a[2]] = a[0]
        elif op == 43 and len(a) == 3:
            constants[a[0], a[2]] = a[1]
        elif op == 32:  # OpTypePointer
            types[a[0]] = a[2]
        elif op == 59:  # OpVariable
            types[a[1]] = types[a[0]]
        if op == 61 and a[2] == builtins.get(29):  # OpLoad LocalInvocationIndex
            if size != (8, 8, 1) or len(a) != 3:
                raise ValueError('Unexpected head shader layout')
            t, result, _ = a
            gid = builtins[28]
            xyz, x, y, lx, ly, row = range(out[3], out[3]+6)
            out[3] += 6
            out.extend((4 << 16 | 61, types[gid], xyz, gid))
            for component, scalar, local in ((0, x, lx), (1, y, ly)):
                out.extend((5 << 16 | 81, t, scalar, xyz, component))  # CompositeExtract
                out.extend((5 << 16 | 199, t, local, scalar, constants[t, 7]))  # BitwiseAnd
            out.extend((5 << 16 | 196, t, row, ly, constants[t, 3]))  # ShiftLeftLogical
            out.extend((5 << 16 | 128, t, result, lx, row))  # IAdd
            replaced += 1
        else:
            out.extend(words[i:i+n])
        i += n
    if replaced != 1:
        raise ValueError('Expected exactly one linear invocation index')
    shader.write_bytes(struct.pack('<%dI' % len(out), *out))


def owned_head(shader, dest):
    """Produce opaque scene colour in the last-use reprojection surface.

    Only for the pinned 1080p -> 1440p Lite graph. Each invocation reads
    one texel at its own output coordinate, then writes the same texel once.
    Both operations must use the SAME storage image. There is no sampled
    image alias, no previous output read, and no dependency on game alpha.
    Keep the binding indices stable for the external-target variant.
    """
    raw = shader.read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    ops = []
    i = 5
    while i < len(words):
        n = words[i] >> 16
        if not n or i+n > len(words):
            raise ValueError('Malformed Lite head')
        ops.append((words[i] & 65535, *words[i+1:i+n]))
        i += n
    required = [(71, 320, 33, 2), (71, 361, 33, 4), (43, 14, 74, 0x3f800000),
                (61, 22, 322, 26), (61, 22, 363, 26), (61, 331, 362, 361),
                (99, 362, 363, 375)]
    edits = {
        (61, 318, 321, 320): (61, 331, 321, 361),     # load storage image
        (95, 71, 323, 321, 322, 2, 159): (98, 71, 323, 321, 322),
        (61, 331, 368, 361): (), (61, 22, 369, 26): (),
        (98, 71, 370, 368, 369): (), (81, 14, 371, 370, 3): (),
        (80, 71, 375, 372, 373, 374, 371): (80, 71, 375, 372, 373, 374, 74),
    }
    if (any(ops.count(op) != 1 for op in [*required, *edits]) or
            sum(op[0] == 61 and op[3] == 320 for op in ops) != 1 or
            sum(op[0] == 98 for op in ops) != 1 or
            sum(op[0] == 99 for op in ops) != 3):
        raise ValueError('Unexpected Lite head access pattern')
    out = list(words[:5])
    for op in ops:
        instr = edits.get(op, op)
        if instr:
            out.extend((len(instr) << 16 | instr[0], *instr[1:]))
    dest.write_bytes(struct.pack('<%dI' % len(out), *out))


def bound_head(shader, dest):
    """Limit F7c history to the current 3x3 neighbourhood in model space.

    The head already reads all nine colour samples from shared memory.
    Track their RGB bounds in the same loop. Only the temporal result is
    constrained, before either history or display conversion. A small margin
    in log colour preserves subpixel detail. Invalid lanes use a finite bound.
    """
    raw = shader.read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    out = list(words[:5])
    expected = {(22, 14, 32), (23, 227, 14, 3), (32, 228, 7, 227),
                (44, 227, 231, 230, 230, 230), (61, 71, 296, 295),
                (12, 227, 330, 1, 50, 326, 328, 329)}
    def emit(op, ty, *args):
        result = out[3]
        out[3] += 1
        out.extend(((len(args)+3) << 16 | op, ty, result, *args))
        return result

    def store(ptr, value):
        out.extend((3 << 16 | 62, ptr, value))

    def splat(value):
        s = emit(43, 14, struct.unpack('<I', struct.pack('<f', value))[0])
        return emit(44, 227, s, s, s)

    # Exact anchors in the densely bound, pinned 1080p -> 1440p head.
    anchors = [(248, 32), (62, 229, 231), (79, 227, 297, 296, 296, 0, 1, 2), (62, 317, 330)]
    i, stage, constants_added = 5, 0, False
    while i < len(words):
        n, op = words[i] >> 16, words[i] & 65535
        if not n or i+n > len(words):
            raise ValueError('Malformed Lite head')
        ins = (op, *words[i+1:i+n])
        expected.discard(ins)
        if op == 54 and not constants_added:
            large, margin = splat(65504.), splat(.001)
            constants_added = True
        if ins in anchors:
            if stage >= len(anchors) or ins != anchors[stage] or not constants_added:
                raise ValueError('Unexpected Lite head neighbourhood')
            if stage < 3:
                out.extend(words[i:i+n])
            if stage == 0:
                lo, hi = emit(59, 228, 7), emit(59, 228, 7)
            elif stage == 1:
                store(lo, large)
                store(hi, 231)
            elif stage == 2:
                store(lo, emit(12, 227, 1, 37, emit(61, 227, lo), 297))  # FMin
                store(hi, emit(12, 227, 1, 40, emit(61, 227, hi), 297))  # FMax
            else:
                floor = emit(12, 227, 1, 40, emit(131, 227, emit(61, 227, lo), margin), 231)
                ceiling = emit(129, 227, emit(61, 227, hi), margin)
                # GLSL.std.450 NMax/NMin select the numeric operand on NaN.
                store(317, emit(12, 227, 1, 79, emit(12, 227, 1, 80, 330, floor), ceiling))
            stage += 1
        else:
            out.extend(words[i:i+n])
        i += n
    if expected or stage != len(anchors):
        raise ValueError('Unexpected Lite head colour path')
    dest.write_bytes(struct.pack('<%dI' % len(out), *out))


def history_head(shader, dest):
    """External RCAS mode writes history and recurrent state only.

    The game target is still needed as a same-frame reference by the final
    resolve. Leave the standalone 14-pass and owned-output heads untouched.
    """
    raw = shader.read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    out = list(words[:5])
    stores = []
    i = 5
    while i < len(words):
        n, op = words[i] >> 16, words[i] & 65535
        if not n or i+n > len(words):
            raise ValueError('Malformed Lite head')
        if op == 99:
            stores.append(words[i+1:i+n])
        if op != 99 or words[i+1:i+n] != (362, 363, 375):
            out.extend(words[i:i+n])
        i += n
    if stores != [(86, 87, 90), (334, 335, 340), (362, 363, 375)]:
        raise ValueError('Unexpected Lite head stores')
    dest.write_bytes(struct.pack('<%dI' % len(out), *out))


def guard_rcas(shader, dest):
    """Resolve the pinned RCAS result against the same-pixel TAA sample.

    The top and left edges can contain dark speckles. Elsewhere reject
    extreme luminance disagreements in linear HDR, allowing black level
    noise. The original early returns also leave Game TAA intact.
    """
    raw = shader.read_bytes()
    words = struct.unpack('<%dI' % (len(raw)//4), raw)
    out = list(words[:5])
    expected = {(20, 22), (21, 12, 32, 1), (23, 13, 12, 2), (23, 15, 6, 3),
                (23, 94, 6, 4), (43, 12, 104, 8), (98, 94, 635, 633, 634),
                (79, 15, 638, 637, 637, 0, 1, 2), (12, 15, 704, 1, 43, 703, 87, 430)}
    def emit(op, ty, *args):
        result = out[3]
        out[3] += 1
        out.extend(((len(args)+3) << 16 | op, ty, result, *args))
        return result

    def scalar(value):
        return emit(43, 6, struct.unpack('<I', struct.pack('<f', value))[0])

    i, inserted, replaced, unsharp = 5, False, 0, 0
    while i < len(words):
        n, op = words[i] >> 16, words[i] & 65535
        if not n or i+n > len(words):
            raise ValueError('Malformed RCAS shader')
        args = words[i+1:i+n]
        expected.discard((op, *args))
        if op == 43 and args == (6, 333, 0xbe400000):
            # FSR_RCAS_LIMIT (-0.1875), the lobe's only clamp: 0 leaves the
            # model colour unsharpened. RCAS at 0.65 amplified the model's
            # per-frame noise into visible grain; F7c's own default is OFF.
            out.extend((words[i], 6, 333, 0))
            unsharp += 1
            i += n
            continue
        if op == 54 and not inserted:
            bool4 = out[3]
            out[3] += 1
            out.extend((4 << 16 | 23, bool4, 22, 4))
            coeff = emit(44, 15, scalar(.2126), scalar(.7152), scalar(.0722))
            ratio, bias = scalar(1.5), scalar(.001)
            inserted = True
        if op == 99 and args == (701, 702, 711):
            # Compare luma instead of RGB channels so a saturated edge can
            # change hue. Ordered comparisons reject non-finite candidates.
            src = emit(148, 6, 638, coeff)
            dst = emit(148, 6, 704, coeff)
            def limit(v):
                return emit(129, 6, emit(133, 6, v, ratio), bias)
            valid = emit(167, 22, emit(186, 22, limit(dst), src),
                         emit(186, 22, limit(src), dst))
            x = emit(81, 12, 702, 0)
            y = emit(81, 12, 702, 1)
            interior = emit(167, 22, emit(175, 22, x, 104), emit(175, 22, y, 104))
            use = emit(167, 22, valid, interior)
            mask = emit(80, bool4, use, use, use, use)
            chosen = emit(169, 94, mask, 711, 635)
            out.extend((words[i], 701, 702, chosen))
            replaced += 1
        else:
            out.extend(words[i:i+n])
        i += n
    if expected or not inserted or replaced != 1 or unsharp != 1:
        raise ValueError('Unexpected F7c RCAS resolve')
    dest.write_bytes(struct.pack('<%dI' % len(out), *out))

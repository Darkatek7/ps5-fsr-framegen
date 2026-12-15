#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile the Lite graph to LPZ kernel/pass records and a local, immutable GPU asset."""
import argparse
import json
from pathlib import Path
import re
import struct
from tempfile import TemporaryDirectory

import build
import spv
from soliz_lite import prepare, lower_head, constants, owned_head, guard_rcas, history_head, bound_head


def append(blob, data):
    blob.extend(bytes(-len(blob) % 256))
    offset = len(blob)
    blob.extend(data)
    return offset


def generate(asset, folder, header, synthetic=False):
    build.OUT = str(folder)
    build.calibrate()
    (w, h), scratch, stages = prepare(asset, 1440, folder)
    lower_head(folder / 'head.spv')
    stages = [('exposure', (1, 1, 1), None), *stages, ('rcas', (w//8, h//8, 1), None)]
    owned_head(folder / 'head.spv', folder / 'head_owned.spv')
    (folder / 'head_owned.json').write_bytes((folder / 'head.json').read_bytes())
    # Compile a second head against the same slots and weights. Only one
    # head runs per frame and the model itself is stored just once.
    variants = [*stages, ('head_owned', stages[13][1], None)]
    bound_head(folder / 'head.spv', folder / 'head_bounded.spv')
    history_head(folder / 'head_bounded.spv', folder / 'head_history.spv')
    if synthetic:
        # The sky test bypasses the final TAA comparison. Exercise the same
        # history limit and display its result directly in the 14th pass.
        (folder / 'head.spv').write_bytes((folder / 'head_bounded.spv').read_bytes())
    (folder / 'head_history.json').write_bytes((folder / 'head.json').read_bytes())
    guard_rcas(folder / 'rcas.spv', folder / 'rcas_guard.spv')
    (folder / 'rcas_guard.json').write_bytes((folder / 'rcas.json').read_bytes())
    kernels, passes, weights, patches = [], [], [], []
    payload, programs = bytearray(), {}
    aliases = {'src': 'color', 'state': 'exposure', 'ubo': 'cb0', 'r_rcas_input': 'history',
               'r_input_exposure': 'exposure', 'rw_rcas_output': 'output', '': 'cb0'}
    types = dict(texture='T', image='I', buffer='B', sampler='P', uniform='U')
    for name, grid, weight in [*variants, ('head_history', stages[13][1], None), ('rcas_guard', stages[14][1], None)]:
        stem = str(folder / name)
        meta = json.loads((folder / (name + '.json')).read_text())
        binds = meta['bindings']
        err = build.radv(stem + '.spv', [b['vk'] for b in binds], 0, stem, lanes=32)
        if err:
            raise ValueError(f'{name}: {err}')
        why, info = build.accept(stem, meta)
        if why or grid[2] != 1:
            raise ValueError(f'{name}: {why}')
        code = (folder / (name + '.bin')).read_bytes()
        key = (code, info['rsrc1'], info['rsrc2'], *meta['local_size'])
        if key not in programs:
            off = append(payload, code)
            # Same descriptor high-word relocation used by mklsfg.py. Reject
            # literal collisions instead of treating arbitrary data as code.
            words = struct.unpack('<%dI' % (len(code)//4), code)
            hits = [i for i, v in enumerate(words) if v & 0xff80ffff == 0xb0008000]
            asm = (folder / (name + '.txt')).read_text().split('disasm:', 1)[1]
            if len(hits) != len(re.findall(r's_movk_i32 s\d+, 0x8000\b', asm)):
                raise ValueError(f'{name}: ambiguous descriptor relocation')
            patches.extend(off//4 + i for i in hits)
            programs[key] = len(kernels)
            kernels.append('{%d,%d,%d,%d,%d,%d,0,0}' % (off, *key[1:]))
        if name == 'head_history':
            history_kernel = programs[key]
            continue
        if name == 'rcas_guard':
            guarded_kernel = programs[key]
            continue
        if name == 'head_owned':
            owned_kernel = programs[key]
            continue
        roles = ['SL_' + aliases.get(b['name'], b['name']).upper() for b in binds]
        layout = ''.join(types[b['kind']] for b in binds)
        if (weight is not None) != ('SL_WEIGHT' in roles):
            raise ValueError(f'{name}: invalid weight binding')
        weights.append('{%d,%d}' % (append(payload, weight), len(weight)) if weight else '{0,0}')
        passes.append('{%d,11,%d,0,%d,%d,"%s",{%s},{0}}' %
                      (programs[key], len(binds), grid[0], grid[1], layout, ','.join(roles)))
    # Embed the exact same guarded SPIR-V for a Vulkan graphics host. Keep
    # one program per unique byte stream, with per-pass weight offsets.
    vk = ['/* Generated locally. */', '#pragma once']
    shaders = {}
    ids = []
    for name, _, _ in variants:
        program = (folder / (name + '.spv')).read_bytes()
        if program not in shaders:
            index = len(shaders)
            shaders[program] = index
            words = struct.unpack('<%dI' % (len(program)//4), program)
            vk.append(f'static const uint32_t sl_spv_{index}[] = {{')
            vk.extend(','.join(map(str, words[i:i+24])) + ',' for i in range(0, len(words), 24))
            vk.append('};')
        ids.append(shaders[program])
    vk.append(f'#define SL_SPV_OWNED {len(ids)-1}u')
    vk.append('static const struct { const uint32_t *words; size_t size; } sl_spv[] = {')
    vk.extend(f'{{sl_spv_{i}, sizeof sl_spv_{i}}},' for i in ids)
    vk.append('};')
    header.with_name('soliz_spv.h').write_text('\n'.join(vk) + '\n')
    checksum = 2166136261
    for byte in payload + constants(w, h, True):
        checksum = ((checksum ^ byte) * 16777619) & 0xffffffff
    lines = ['/* Local SOLIZ Lite data generated by build-soliz.py. */', '#pragma once',
             f'#define SL_HISTORY_KERNEL {history_kernel}u',
             f'#define SL_GUARD_KERNEL {guarded_kernel}u',
             f'#define SL_OWNED_KERNEL {owned_kernel}u',
             f'#define SL_CHECKSUM {checksum}u',
             f'#define SL_SCRATCH_BYTES {scratch}u',
             'static const struct lp_kernel sl_kernel[] = {' + ',\n'.join(kernels) + '};',
             'static const struct lp_pass sl_pass[] = {' + ',\n'.join(passes) + '};',
             'static const struct sl_span sl_weight[] = {' + ','.join(weights) + '};',
             'static const uint32_t sl_reloc[] = {' + ','.join(map(str, patches)) + '};']
    for symbol, data in [('sl_constants', constants(w, h, True)), ('sl_asset', payload)]:
        lines.append('static const unsigned char ' + symbol + '[] = {')
        lines.extend(','.join(map(str, data[i:i+48])) + ',' for i in range(0, len(data), 48))
        lines.append('};')
    header.write_text('\n'.join(lines) + '\n')
    print(f'SOLIZ Lite: {len(passes)} LPZ passes, {len(kernels)} distinct kernels, '
          f'{len(patches)} relocations, {len(payload)} bytes including weights')


def synth(folder, header):
    """FSR_SOLIZ_SYNTH=1 only: tools/fsr/soliz_synth.comp (a generated panning sky in place of the game's inputs) as one
    more LPZ kernel, in a header of its own. The injector puts this code in its own span behind the second
    uniform page and dispatches it before exposure. The diagnostic graph uses the bounded display head."""
    src = Path(__file__).with_name('soliz_synth.comp')
    stem = str(folder / 'soliz_synth')
    r = build.run([build.GLSLANG, '-V', '--target-env', 'vulkan1.1', str(src), '-o', stem + '.raw.spv'])
    if r.returncode:
        raise ValueError('soliz_synth: glslang: ' + r.stdout[-300:])
    meta = spv.dense(stem + '.raw.spv', stem + '.spv')
    binds = meta['bindings']
    if [b['kind'] for b in binds] != ['uniform', 'image', 'image', 'image'] or meta['push_bytes'] or \
            meta['local_size'] != [8, 8, 1]:
        raise ValueError('soliz_synth: unexpected interface %r' % meta)
    err = build.radv(stem + '.spv', [b['vk'] for b in binds], 0, stem, lanes=32)
    if err:
        raise ValueError(f'soliz_synth: {err}')
    why, info = build.accept(stem, meta)
    if why:
        raise ValueError(f'soliz_synth: {why}')
    code = (folder / 'soliz_synth.bin').read_bytes()
    words = struct.unpack('<%dI' % (len(code)//4), code)
    hits = [i for i, v in enumerate(words) if v & 0xff80ffff == 0xb0008000]
    asm = (folder / 'soliz_synth.txt').read_text().split('disasm:', 1)[1]
    if not hits or len(hits) != len(re.findall(r's_movk_i32 s\d+, 0x8000\b', asm)):
        raise ValueError('soliz_synth: ambiguous descriptor relocation')
    lines = ['/* Local SOLIZ synth-sky kernel generated by build-soliz.py --synth (FSR_SOLIZ_SYNTH=1). */', '#pragma once',
             f'#define SL_SYNTH_CODE_BYTES {len(code)}u',
             'static const struct lp_kernel sl_synth_kernel = {0,%d,%d,%d,%d,%d,0,0};' %
             (info['rsrc1'], info['rsrc2'], *meta['local_size']),
             'static const struct lp_pass sl_synth_pass = {0,11,4,0,240,135,"UIII",'
             '{SL_CB0,SL_COLOR,SL_VELOCITY,SL_DEPTH},{0}};',
             'static const uint32_t sl_synth_reloc[] = {' + ','.join(map(str, hits)) + '};',
             'static const unsigned char sl_synth_code[] = {']
    lines.extend(','.join(map(str, code[i:i+48])) + ',' for i in range(0, len(code), 48))
    lines.append('};')
    header.write_text('\n'.join(lines) + '\n')
    print(f'SOLIZ synth sky: {len(code)} bytes, {len(hits)} relocations, rsrc1 {info["rsrc1"]:#x} rsrc2 {info["rsrc2"]:#x}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('asset', type=Path)
    parser.add_argument('header', type=Path)
    parser.add_argument('--synth', type=Path, help='also write the FSR_SOLIZ_SYNTH kernel header here')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        generate(args.asset, Path(tmp), args.header, bool(args.synth))
        if args.synth:
            synth(Path(tmp), args.synth)

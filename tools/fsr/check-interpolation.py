#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Lavapipe regression check for the adaptive interpolation and setup variants.
Run after the development build. Optional lab scene directories follow the command.
"""
import importlib.util
import os
from pathlib import Path
import struct
import sys
import tempfile

import numpy as np

spec = importlib.util.spec_from_file_location('same', Path(__file__).with_name('check-same.py'))
same = importlib.util.module_from_spec(spec)
spec.loader.exec_module(same)
ref = same.ref


def setup(cb):
    for ui in (0, 1023, 1024, 2047, 4096, 5120, 8191):
        words = np.full(12, 0xabad1dea, '<u4')
        words[1] = 24
        args = dict(r_optical_flow_scd=ref.Img('r32ui', size=(4, 1)), cb0=cb,
                    rw_counters=ref.Buf(words.tobytes()), rw_disocclusion_mask=ref.Img('rg8', size=(8, 8)),
                    r_ui=ref.Buf(struct.pack('<4I', 0, 0, 1, ui)))
        for kind in ('game_motion', 'optical_flow_motion'):
            for axis in 'xy':
                args['rw_' + kind + '_vector_field_' + axis] = ref.Img('r32ui', size=(8, 8))
        ref.run('fi_setup_adaptive', (1, 1, 1), args)
        words[:3] = 0, 25, ui & 5120
        assert np.array_equal(np.frombuffer(args['rw_counters'].data, '<u4'), words)
    print('Setup: reset count and counter slot padding preserved, only the Ultra and Ultra+ bits copied')


def compare(inputs, groups, label):
    def run(kernel, flags, poison=False):
        buf = inputs['r_counters'].data[:8] + struct.pack('<I', flags)
        r = dict(inputs, r_counters=ref.Buf(buf))
        if poison:
            # Pair builds store sharpening deltas here after inpainting.
            r['rw_inpainting_mask'] = ref.Img('r8', np.bitwise_not(r['rw_inpainting_mask'].data))
        return same.perf4_run(kernel, r, groups)

    base = run(same.FI_NEW, 0)
    off = run(same.FI_NEW + 'a', 0, poison=True)
    for k in ('rw_output', 'rw_inpainting_mask'):
        assert base[k].data.tobytes() == off[k].data.tobytes(), (label, k)
    counts = []
    for mode, flags in [(' Ultra', 1024), (' Ultra+', 5120)]:
        on = run(same.FI_NEW + 'a', flags, poison=True)
        assert np.array_equal(on['rw_inpainting_mask'].data, base['rw_inpainting_mask'].data)
        a, b = base['rw_output'].data, on['rw_output'].data
        hdr = a.dtype == np.uint32
        codes = 1023 if hdr else 255
        delta = np.rint(codes * np.abs(same.unpack(a, hdr) - same.unpack(b, hdr))).max(axis=2)
        assert delta.max() <= (2 if hdr else 1), (label, delta.max())
        marked = run('adaptive_trace', flags)['rw_inpainting_mask'].data
        skipped = int((marked == 127).sum())
        # Individual lanes can skip a texture read while the rest of the
        # wave still executes it. Count complete 8x8 groups as a conservative
        # spatial proxy independent of the test GPU's subgroup size.
        h, w = marked.shape[:2]
        blocks = marked.reshape(h // 8, 8, w // 8, 8)
        saved = np.any(blocks == 127, axis=(1, 3)) & ~np.any(blocks == 255, axis=(1, 3))
        if struct.unpack_from('<I', inputs['r_counters'].data, 4)[0] < 10:
            assert skipped == 0 and not delta.any()
        print('%s: extra flow skips %d (%.2f%%), complete groups %d, changed %.4f%%, max %d/%d' %
              (label + mode, skipped, skipped * 100 / delta.size, saved.sum(),
               100 * (delta != 0).mean(), delta.max(), codes))
        counts.append(skipped)
    assert counts[1] >= counts[0]
    return counts


def main():
    directory = Path(ref.FSR_DIR).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        for path in directory.iterdir():
            if path.suffix in ('.json', '.spv'):
                os.symlink(path, Path(tmp) / path.name)
        same.hlsl_variant('fiadaptive', 'pass', same.FI_HEADER, (
            'struct InterpolationSourceColor', 'static float sTrace = 0.0f;\nstruct InterpolationSourceColor'),
            'adaptive_trace', tmp,
            ('bAgreed = bAgreed || ((flags & 1024u) != 0u && bQuiet);',
             'if (!bAgreed && all(fDisocclusionFactor > 0) && FrameIndexSinceLastReset() >= 10) '
             'sTrace = bQuiet && (flags & 1024u) != 0u ? 127.0f / 255.0f : 1.0f;'),
            ('FfxFloat32x4(fColor, fInPaintingWeight)', 'FfxFloat32x4(fColor, sTrace)'))
        ref.FSR_DIR = tmp
        total = 0
        for i in range(8):
            hdr = i % 2 == 1
            r = same.perf4_case(np.random.default_rng(128 + i), 960, 544, 576, 326, hdr, i % 3, 9 if i < 2 else 30)
            if i == 0:
                setup(r['cb0'])
            # Large flat regions interspersed with random colours and fast pans.
            for k in ('r_previous_interpolation_source', 'r_current_interpolation_source'):
                pic = r[k].levels[0]
                pic[:96, :400] = 0xffffffff if hdr else [230, 230, 230, 255]
                pic[96:160, :400] = pic[:64, :400]
            total += compare(r, (120, 68, 1), 'seed %d' % (128 + i))[0]
        assert total > 0, 'synthetic cases must exercise the adaptive branch'
        # Isolate the moderate-pan shortcut. Distinct HDR samples one code
        # apart rule out the existing exact-match path. Fill all motion cells
        # so inpainting cannot substitute short vectors into the 36 px case.
        rng = np.random.default_rng(136)
        r = same.perf4_case(rng, 960, 544, 576, 326, True, 0, 30)
        # NormalizedDot3 divides both colours by the longer vector.
        # Swapping codes preserves magnitude. A two-code drop in green
        # fails the stricter similarity gate despite the small channel gap.
        r['r_previous_interpolation_source'].levels[0][:] = (3 << 30) | (720 << 20) | (720 << 10) | 721
        for distance, green, ultra, plus in [(24, 720, True, True), (36, 720, False, True),
                                             (24, 719, True, True), (24, 718, False, True),
                                             (36, 718, False, False), (52, 720, False, False),
                                             (24, 712, False, False)]:
            r['r_current_interpolation_source'].levels[0][:] = (3 << 30) | (721 << 20) | (green << 10) | 720
            motion = np.zeros((326, 576, 2), np.float32)
            motion[..., 0] = distance
            words = same.field_words(rng, motion, 576, 326, 960, 544, np.zeros((326, 576), bool))
            for axis, field in zip('xy', words):
                r['r_game_motion_vector_field_' + axis] = ref.Img('r32ui', field)
            count = compare(r, (120, 68, 1), 'pan %d px, green %d' % (distance, green))
            assert [c > 0 for c in count] == [ultra, plus], (distance, green, count)
        for scene in sys.argv[1:]:
            taps, label = same.scene_inputs(scene, ('fi_interpolate',), hudcoarse=True, straddle=2,
                                            uimotion=True, stillland=3, adaptive=True)
            _, groups, inputs, _ = taps.pop('fi_interpolate')
            compare(same.atlas_res(inputs), groups, label)
            del inputs
    print('Adaptive interpolation OK')


if __name__ == '__main__':
    main()

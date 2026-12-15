#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the 13 SOLIZ Lite inference stages in the local Vulkan reference runner."""
import argparse
import hashlib
import io
import subprocess
import json
import os
import shutil
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

import numpy as np
import ref
from soliz_lite import GRAPHS, constants, prepare, lower_head, history_head, guard_rcas, bound_head


def compile_graph(stages, folder):
    import build
    build.OUT = str(folder)
    build.calibrate()
    size = 0
    for name, _, _ in stages:
        stem = str(folder / name)
        meta = json.loads((folder / (name + '.json')).read_text())
        error = build.radv(stem + '.spv', [b['vk'] for b in meta['bindings']], 0, stem, lanes=32)
        if error:
            raise RuntimeError(f'{name}: {error}')
        why, info = build.accept(stem, meta)
        if why:
            raise RuntimeError(f'{name}: {why}')
        size += info['code_bytes']
    print(f'{len(stages)} stages accepted by RADV and LPZ kernel checks, {size} bytes before deduplication')


def expose(color, state, cb):
    # The exposure shader can request a reset on a fresh history. Forward
    # its actual output to inference, including the updated reset flag.
    ubo = ref.Buf(cb)
    ref.run('exposure', (1, 1, 1), dict(src=color, state=state, ubo=ubo))
    return ubo.data


def check_exposure(w, h, render):
    src = ref.Img('rgba16f', size=(256, 256))
    state = ref.Img('r32f', size=(4, 1))
    # A new state raises reset, brightness changes converge without a reset,
    # and a cut should accept the new exposure immediately.
    for light, cut, ev, mean, reset in (
            (12, False, 0.015, 12, 1),
            (24, False, 0.015 * (12/13.5)**(1/16), 13.5, 0),
            (0.5, True, 1, 0.5, 1),
            (0, True, 1, 0, 1)):
        src.data.fill(light)
        cb = expose(src, state, constants(w, h, cut, render=render))
        np.testing.assert_allclose(state.data[0], [ev, mean, mean, 1], rtol=2e-6)
        assert struct.unpack_from('<I', cb, 72)[0] == reset
    print('Exposure initialisation, HDR transition, cut and black frame passed')


def sharpen(r, grid):
    ref.run('rcas', grid, dict(r_rcas_input=r['history'], r_input_exposure=r['exposure'],
                               rw_rcas_output=r['output'], cb0=r['cb0']))


def check_resolve(folder):
    """Test the external target variant with a known, nonuniform TAA image."""
    for name, variant, transform in [('head', 'head_bounded', bound_head),
                                     ('head_bounded', 'head_history', history_head),
                                     ('rcas', 'rcas_guard', guard_rcas)]:
        transform(folder / (name + '.spv'), folder / (variant + '.spv'))
        shutil.copyfile(folder / (name + '.json'), folder / (variant + '.json'))
    size = (64, 32)
    history = ref.Img('rgba16f', size=size)
    history.data.fill(.5)
    history.data[16, 8, :3] = 0
    history.data[16, 32, :3] = 1
    exposure = ref.Img('r32f', size=(4, 1))
    exposure.data.fill(1)
    target = ref.Img('rgba16f', size=size)
    target.data[..., :3] = np.linspace(.36, .4, size[0])[None, :, None]
    target.data[..., 3] = .75
    original = target.data.copy()
    ref.run('rcas_guard', (8, 4, 1), dict(r_rcas_input=history, r_input_exposure=exposure,
            rw_rcas_output=target, cb0=constants(*size, False, sharpness=.65)))
    assert np.array_equal(target.data[:8], original[:8])
    assert np.array_equal(target.data[:, :8], original[:, :8])
    assert np.array_equal(target.data[16, [8, 32]], original[16, [8, 32]])
    assert np.all(target.data[8:, 50, 0] > .4)
    assert np.array_equal(target.data[..., 3], original[..., 3])
    print('Guarded RCAS preserved border, dark and bright outliers and alpha, resolved valid RGB')


def check_motion_guard(r, grid):
    """Compare prepass state with the shipped shader on a warm history."""
    def sample(name, velocity):
        case = dict(r)
        case['velocity'] = ref.Img('rg16f', r['velocity'].data.copy())
        case['velocity'].data[128:384, 128:384] = velocity
        case['scratch'] = ref.Buf(bytes(len(r['scratch'].data)))
        case['reproject'] = ref.Img('rgba16f', size=(2560, 1440))
        ref.run(name, grid, case)
        return tuple(hashlib.sha256(data).digest() for data in
                     (case['scratch'].data, case['reproject'].data))
    for valid in ((-1, 0), (700, -200), (0, 4000)):
        assert sample('pre', valid) == sample('pre_original', valid), valid
    invalid = sample('pre_original', (np.nan, 0))
    for velocity in ((-10000, -10000), (0, -4096), (3000, 3000), (4096, 0), (0, np.inf)):
        assert sample('pre', velocity) == invalid, velocity
    assert sample('pre', (-1, 0)) != invalid
    print('Motion guard: valid movement unchanged, invalid samples use cold history')


def submit_frame(r, stages, cb, rcas_grid):
    """Exposure, temporal reconstruction and optional RCAS share one queue submission."""
    ubo = ref.Buf(cb)
    job = [('exposure', (1, 1, 1), dict(src=r['color'], state=r['exposure'], ubo=ubo), None)]
    for name, grid, weights in stages:
        binds = dict(r, cb0=ubo)
        if weights is not None:
            binds['weight'] = ref.Buf(weights)
        job.append((name, grid, binds, None))
    if struct.unpack_from('<f', cb, 96)[0]:
        job.append(('rcas', rcas_grid, dict(r_rcas_input=r['history'], r_input_exposure=r['exposure'],
                                            rw_rcas_output=r['output'], cb0=ubo), None))
    ref.run_batch(job)
    return ubo.data


def infer(r, stages):
    for name, grid, weights in stages:
        if weights is not None:
            r['weight'] = ref.Buf(weights)
        if name == 'head':
            # The head writes three storage images. Compare every bit,
            # including alpha and both outputs carried to the next frame.
            expected = r.copy()
            for key in ('output', 'history', 'recurrent'):
                expected[key] = ref.Img(r[key].fmt, r[key].data.copy())
            ref.run('original', grid, expected)
            if (Path(ref.FSR_DIR) / 'head_history.spv').is_file():
                guarded = r.copy()
                for key in ('output', 'history', 'recurrent'):
                    guarded[key] = ref.Img(r[key].fmt, r[key].data.copy())
                ref.run('head_history', grid, guarded)
                assert np.array_equal(guarded['output'].data, r['output'].data)
                assert np.array_equal(guarded['recurrent'].data, expected['recurrent'].data)
                assert np.isfinite(guarded['history'].data).all()
        ref.run(name, grid, r)
        print(name, end=' ', flush=True)
    for key in ('output', 'history', 'recurrent'):
        assert np.array_equal(expected[key].data.view(np.uint8), r[key].data.view(np.uint8)), key


def check_history_bounds(r, grid):
    """The diagnostic and live heads must repair the same history samples."""
    data = r.copy()
    for key in ('color', 'reproject', 'output', 'history', 'recurrent'):
        data[key] = ref.Img(r[key].fmt, r[key].data.copy())
    data['color'].data[..., :3] = (2, 4, 8)
    # Alternate corrupted blocks of the same size as a head invocation.
    for start, value in enumerate((0, 100, -100, np.nan)):
        data['reproject'].data[:, 2*start::8, :3] = value
        data['reproject'].data[:, 2*start+1::8, :3] = value
    ref.run('head_history', grid, data)
    assert np.array_equal(data['output'].data, r['output'].data)
    repaired = data['history'].data.copy()
    assert np.isfinite(repaired).all()
    data['history'].data.fill(0)
    ref.run('head_bounded', grid, data)
    assert np.array_equal(repaired, data['history'].data)
    assert np.array_equal(data['output'].data[..., 3], r['output'].data[..., 3])
    rgb = data['output'].data[..., :3].astype(np.float32)
    assert np.max(np.abs(rgb / (2, 4, 8) - 1)) < .02
    print('Bounded history and direct display agree on dark, bright and NaN blocks')


def downsample(rgb, render):
    """Exact area average in linear light at 2:1, 3:2 or 4:3."""
    if render == 1440:
        assert rgb.shape[:2] == (2160, 3840)
        for axis in (0, 1):
            a = np.moveaxis(rgb, axis, 0)
            reduced = np.empty((len(a)*2//3, *a.shape[1:]), dtype=a.dtype)
            reduced[0::2] = (2*a[0::3] + a[1::3])/3
            reduced[1::2] = (a[1::3] + 2*a[2::3])/3
            rgb = np.moveaxis(reduced, 0, axis)
        return rgb
    if rgb.shape[:2] == (2160, 3840):
        return rgb.reshape(1080, 2, 1920, 2, 3).mean(axis=(1, 3))
    assert rgb.shape[:2] == (1440, 2560)
    for axis in (0, 1):
        a = np.moveaxis(rgb, axis, 0)
        reduced = np.empty((len(a)*3//4, *a.shape[1:]), dtype=a.dtype)
        reduced[0::3] = 0.75*a[0::4] + 0.25*a[1::4]
        reduced[1::3] = 0.50*a[1::4] + 0.50*a[2::4]
        reduced[2::3] = 0.25*a[2::4] + 0.75*a[3::4]
        rgb = np.moveaxis(reduced, 0, axis)
    return rgb


def scene_test(path, r, stages):
    # A spatial proxy only. These are resolved SDR frames after game post.
    # Reset for each one, never treat two unrelated stills as a sequence.
    with np.load(path, allow_pickle=False) as scene:
        cur = scene['cur']
    if cur.dtype != np.uint8 or cur.shape != (2160, 3840, 4):
        raise ValueError(f'{path}: expected a 3840x2160 RGBA8 cur array')
    h, w = r['output'].data.shape[:2]
    y, x = (2160-h)//2, (3840-w)//2
    target = cur[y:y+h, x:x+w, :3].astype(np.float32)
    rgb = target/255
    linear = np.where(rgb <= 0.04045, rgb/12.92, ((rgb+0.055)/1.055)**2.4)
    render = r['color'].h
    r['color'].data[..., :3] = downsample(linear, render)
    r['color'].data[..., 3] = 1
    r['velocity'].data.fill(0)
    r['output'].data[..., :3] = 0
    r['cb0'] = submit_frame(r, stages, constants(w, h, True, render=render), (w//8, h//8, 1))
    unsharp = r['output'].data
    print(path.stem, 'single-frame SDR proxy, mean / p99 absolute RGB error (8-bit codes)')
    for strength in (0, 0.35, 0.70, 0.95):
        if strength:
            r['output'] = ref.Img('rgba16f', unsharp.copy())
            r['cb0'] = constants(w, h, True, sharpness=strength, render=render)
            sharpen(r, (w//8, h//8, 1))
        dst = r['output'].data
        assert np.isfinite(dst).all() and (dst[..., 3] == 0.75).all()
        v = np.clip(dst[..., :3].astype(np.float32), 0, 1)
        error = np.abs(255*np.where(v <= 0.0031308, 12.92*v, 1.055*v**(1/2.4)-0.055) - target)
        print(f'  RCAS {strength:.2f}  {error.mean():.3f} / {np.percentile(error, 99):.3f}')


def lpz_recording(header, folder):
    source = Path(__file__).resolve().parent
    binary = folder / 'soliz-replay'
    shared = ['-DSL_SHARED_TEST'] if (header.parent / 'soliz_fg_layout.h').exists() else []
    subprocess.run(['cc', '-std=c11', '-O2', '-I' + str(header.parent), *shared,
                    '-I' + str(source.parents[1] / 'lpz/source/lsfg'),
                    '-I' + str(source.parents[1] / 'lpz/source/mihawk'),
                    str(source / 'soliz-replay.c'), '-o', str(binary)], check=True)
    return io.BytesIO(subprocess.check_output([binary]))


def lpz_frame(stream, folder, stages, cb, rcas_grid):
    roles = 'color velocity depth output history recurrent reproject exposure scratch cb0 weight sampler'.split()
    aliases = {'src': 'color', 'state': 'exposure', 'ubo': 'cb0', 'r_rcas_input': 'history',
               'r_input_exposure': 'exposure', 'rw_rcas_output': 'output', '': 'cb0'}
    actual = stream.read(112)
    assert actual == cb, 'LPZ jitter, reset or exposure constants differ'
    expected = [('exposure', (1, 1, 1), None), *stages]
    if struct.unpack_from('<f', cb, 96)[0]:
        expected.append(('rcas', rcas_grid, None))
    result = []
    for name, grid, weights in expected:
        x, y, n, size = struct.unpack('<4I', stream.read(16))
        refs = struct.unpack(f'<{n}h', stream.read(n * 2))
        meta = json.loads((folder / (name + '.json')).read_text())
        assert all(0 <= i < len(roles) for i in refs)
        assert [roles[i] for i in refs] == [aliases.get(b['name'], b['name']) for b in meta['bindings']], name
        data = stream.read(size) or None
        assert data == weights and (x, y, 1) == grid, name
        result.append((name, (x, y, 1), data))
    return actual, result[1:14]


def run_graph(path, height, folder, compile_ps5, scenes, render, header=None):
    ref.FSR_DIR = str(folder)
    os.environ['FSR_REF_FP16'] = '1'
    (w, h), scratch, stages = prepare(path, height, folder, render)
    for suffix in ('.spv', '.json'):
        shutil.copyfile(folder / ('head' + suffix), folder / ('original' + suffix))
    lower_head(folder / 'head.spv')
    iw, ih = render*16//9, render
    print(f'SOLIZ Lite {iw}x{ih} to {w}x{h}, scratch {scratch} bytes')
    rcas_grid = (w//8, h//8, 1)
    if compile_ps5:
        compile_graph([('exposure', (1, 1, 1), None), *stages, ('rcas', rcas_grid, None)], folder)
    if (render, height) == (1080, 1440):
        check_resolve(folder)
    check_exposure(w, h, render)
    recording = lpz_recording(header, folder) if header else None
    inputs = (iw, ih)
    output = (w, h)
    r = dict(history=ref.Img('rgba16f', size=output), recurrent=ref.Img('rgba8', size=output),
             reproject=ref.Img('rgba16f', size=output), output=ref.Img('rgba16f', size=output),
             velocity=ref.Img('rg16f', size=inputs), depth=ref.Img('r32f', size=inputs),
             color=ref.Img('rgba16f', size=inputs), exposure=ref.Img('r32f', size=(4, 1)),
             scratch=ref.Buf(bytes(scratch)))
    r['depth'].data.fill(0.5)
    r['output'].data[..., 3] = 0.75
    if scenes:
        for scene in scenes:
            scene_test(scene, r, stages)
        return
    color = np.empty_like(r['color'].data)
    color[..., 0] = np.linspace(0.1, 0.7, iw)
    color[..., 1] = np.linspace(0.2, 0.6, ih)[:, None]
    color[..., 2] = 0.3
    color[..., 3] = 1
    # Linear HDR input, one pixel of motion and a brightness change.
    # Include detail finer than a workgroup to expose incorrect lane ordering.
    # Repeat the first frame after a cut without clearing either temporal
    # image. A reset must produce exactly the same state as a cold start.
    for step, frame in enumerate((0, 1, 0)):
        r['color'].data[:] = color
        r['color'].data[128:384, 128:384, 2] = 0.1
        r['color'].data[128:384:3, 128+frame:384:5, 2] = 0.9
        r['color'].data[192:256, 192+frame:256+frame, 2] = 0.9
        r['velocity'].data[128:384, 128:384, 0] = -float(frame)
        r['output'].data[..., :3] = 0
        gain = (32, 36)[frame]
        r['color'].data[..., :3] *= gain
        cb = constants(w, h, frame == 0, jitter=(0.25, -0.25) if frame else (0, 0),
                       sharpness=0.35 if frame else 0, render=render)
        dispatches = stages
        if recording:
            cb, dispatches = lpz_frame(recording, folder, stages, cb, rcas_grid)
        if recording:
            batched = {k: ref.Img(v.fmt, v.data.copy()) for k, v in r.items() if isinstance(v, ref.Img)}
            batched['scratch'] = ref.Buf(np.random.default_rng(42 + step).bytes(scratch))
            batch_cb = submit_frame(batched, dispatches, cb, rcas_grid)
        r['cb0'] = expose(r['color'], r['exposure'], cb)
        if recording and frame:
            check_motion_guard(r, dispatches[0][1])
        ev = float(r['exposure'].data[0, 0])
        assert 0 < ev < 0.1 and struct.unpack_from('<I', r['cb0'], 72)[0] == int(frame == 0)
        if recording:
            # FG can leave arbitrary values in transient storage. Compare
            # every output bit with a private zero-initialised buffer.
            private = r.copy()
            for key in ('output', 'history', 'recurrent', 'reproject'):
                private[key] = ref.Img(r[key].fmt, r[key].data.copy())
            private['scratch'] = ref.Buf(bytes(scratch))
            infer(private, dispatches)
            r['scratch'] = ref.Buf(np.random.default_rng(42 + step).bytes(scratch))
        infer(r, dispatches)
        if step == 0 and (render, height) == (1080, 1440):
            check_history_bounds(r, dispatches[-1][1])
        if recording:
            for key in ('output', 'history', 'recurrent', 'reproject'):
                assert np.array_equal(private[key].data.view(np.uint8), r[key].data.view(np.uint8)), key
            print('Transient scratch matched private scratch', end=' ')
            del private
        # RCAS should be a no-op at zero and affect only output RGB at Low.
        unsharp = r['output'].data
        history = r['history'].data
        if recording and not frame:
            r['output'] = ref.Img('rgba16f', unsharp.copy())
        else:
            sharpen(r, rcas_grid)
        dst = r['output'].data
        if recording:
            assert batch_cb == r['cb0']
            for key in ('output', 'history', 'recurrent', 'exposure', 'reproject'):
                assert np.array_equal(batched[key].data.view(np.uint8), r[key].data.view(np.uint8)), key
            print('Single submission matched isolated dispatches', end=' ')
            del batched
        changed = np.count_nonzero(unsharp[..., :3] != dst[..., :3])
        print('frame', step, 'exposure', ev, 'center', dst[h//2, w//2], 'RCAS changes', changed, flush=True)
        assert bool(changed) == bool(frame)
        assert np.array_equal(history, r['history'].data)
        assert np.isfinite(dst).all() and (dst[..., 3] == 0.75).all()
        assert np.any(r['history'].data) and np.any(r['recurrent'].data)
        assert abs(float(dst[h//2, w//2, 0])/gain-0.4) < 0.04
        assert dst[h//2, 3*w//4, 0] - dst[h//2, w//4, 0] > 0.25*gain
        assert np.min(dst[..., 0]) > 0 and np.max(dst[..., 2]) > 0.45*gain
        if frame == 0:
            digest = {k: hashlib.sha256(r[k].data).digest()
                      for k in ('output', 'history', 'recurrent', 'exposure')}
            if step == 0:
                cold = digest
            else:
                assert digest == cold, [k for k in cold if cold[k] != digest[k]]
    if recording:
        assert not recording.read(), 'Unconsumed LPZ dispatches'
        print('LPZ pass sequence, model weights, bindings and frame constants matched')
    print('Reset, history and cut passed, output, history and recurrent state byte-identical')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path)
    parser.add_argument('--height', type=int, choices=(1440, 2160), default=1440)
    parser.add_argument('--render', type=int, choices=(1080, 1440), default=1080)
    parser.add_argument('--compile', action='store_true', help='also cross-compile and check the LPZ shader ABI')
    parser.add_argument('--lpz-header', type=Path, help='replay the generated LPZ soliz_graph.h through Vulkan')
    parser.add_argument('--scene', type=Path, action='append',
                        help='test a 4K RGBA8 cur array in an NPZ instead of the synthetic sequence (repeatable)')
    args = parser.parse_args()
    if args.lpz_header and (args.scene or args.render != 1080 or args.height != 1440 or args.lpz_header.name != 'soliz_graph.h'):
        parser.error('LPZ replay expects soliz_graph.h and the 1080p to 1440p synthetic sequence')
    if (args.render, args.height) not in GRAPHS:
        parser.error('1440p input requires --height 2160 for the 4K Quality model')
    with TemporaryDirectory() as tmp:
        run_graph(args.release, args.height, Path(tmp), args.compile, args.scene, args.render, args.lpz_header)

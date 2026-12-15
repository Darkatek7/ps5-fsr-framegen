#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_SOLIZ_SYNTH=1: run tools/fsr/soliz_synth.comp on lavapipe and compare its colour, velocity and depth with the PC
harness's render() (a sky.py that defines sky_world / render(t, pan, jit)), point-sampled, no jitter, for several frames
and pans. The frame t is given as the hook gives it (n, at byte 112 of the uniform), the pan at byte 116.
Run in the ps5fg-shaders image:  python3 tools/fsr/check-soliz-synth.py <sky.py> [--frames 0,5,1000003] [--pans 12,0,-7]"""
import argparse
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ref  # noqa: E402
import spv  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('sky', help='the harness (sky.py) whose render() is the reference')
    ap.add_argument('--frames', default='0,5,1000003')
    ap.add_argument('--pans', default='12,0,-7')
    a = ap.parse_args()
    spec = importlib.util.spec_from_file_location('sky', a.sky)
    sky = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sky)
    with tempfile.TemporaryDirectory() as tmp:
        stem = os.path.join(tmp, 'soliz_synth')
        r = subprocess.run([os.environ.get('GLSLANG', 'glslangValidator'), '-V', '--target-env', 'vulkan1.1',
                            os.path.join(HERE, 'soliz_synth.comp'), '-o', stem + '.raw.spv'],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode: raise SystemExit(r.stdout)
        meta = spv.dense(stem + '.raw.spv', stem + '.spv')
        json.dump(meta, open(stem + '.json', 'w'))
        ref.FSR_DIR = tmp
        bad = 0
        for pan in map(int, a.pans.split(',')):
            for t in map(int, a.frames.split(',')):
                res = dict(color=ref.Img('rgba16f', size=(1920, 1080)), velocity=ref.Img('rg16f', size=(1920, 1080)),
                           depth=ref.Img('r32f', size=(1920, 1080)),
                           cb0=ref.Buf(bytes(112) + struct.pack('<Ii', t & 0xffffffff, pan) + bytes(8)))
                ref.run_batch([('soliz_synth', (240, 135, 1), res, None)])
                # sky.py in float64 here: its float32 coordinates lose the half pixel beyond 2^23 (large t)
                xs = np.arange(1920, dtype=np.float64) + 0.5 + pan * t
                ys = np.arange(1080, dtype=np.float64) + 0.5
                X, Y = np.meshgrid(xs, ys)
                v = sky.sky_world(X, Y).astype(np.float64)
                want = np.stack([v * 0.80, v * 0.92, v * 1.0], -1)
                if abs(pan * t) < 1 << 20:          # where float32 is exact, also the harness's own render() itself
                    direct = sky.render(t, float(pan), (0.0, 0.0)).astype(np.float64)
                    assert np.abs(direct - want).max() < 1e-5, 'the harness in float64 differs from its float32 render()'
                got = res['color'].data.astype(np.float64)
                err = np.abs(got[..., :3] - want) / np.maximum(np.abs(want), 2.0 ** -14)
                vel, dep = res['velocity'].data.astype(np.float64), res['depth'].data
                same = (res['color'].data[..., :3] == want.astype(np.float16)).mean()
                ok = (err.max() <= 2.0 ** -10 and (got[..., 3] == 1).all() and (vel[..., 0] == pan).all() and
                      (vel[..., 1] == 0).all() and (dep == np.float32(0.001)).all())
                bad += not ok
                print('pan %4d t %8d: colour max relative error %.2e (one fp16 ulp %.2e), %.4f%% equal to fp16(reference), '
                      'alpha 1 %s, velocity (%g..%g, %g..%g), depth %s: %s' % (pan, t, err.max(), 2.0 ** -10, 100 * same,
                                        (got[..., 3] == 1).all(), vel[..., 0].min(),
                                        vel[..., 0].max(), vel[..., 1].min(), vel[..., 1].max(),
                                        'all 0.001' if (dep == np.float32(0.001)).all() else 'NOT 0.001',
                                        'ok' if ok else 'FAIL'))
        sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()

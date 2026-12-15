#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the actual Lite optical flow inputs, including the bottom partial tile.

Run in ps5fg-shaders after building the 'of' and 'offused' groups. Optional
NPZs hold saved 4K game frames as cur (RGBA8 or packed RGB10A2).
"""
import argparse
from pathlib import Path
import struct

import numpy as np
from ref import Img, run


def compare(src, label):
    h, w = src.shape[:2]
    frame = Img('rgba8' if src.ndim == 3 else 'rgb10a2', src)
    groups = ((w+63)//64, (h+63)//64, 1)
    count = groups[0]*groups[1]
    cb = struct.pack('<iiIIIIff', w, h, 0, 7, 100, 0, 0, 1000)
    spd = struct.pack('<8I', 4, count, 0, 0, count, 0, 0, 0)
    base = Img('r8ui', size=(w, h))
    run('of_prepare_luma', ((w+31)//32, (h+31)//32, 1),
        dict(r_input_color=frame, rw_optical_flow_input=base, cb0=cb))

    def pyramid(fill):
        images = {}
        for level in range(1, 7):
            img = Img('r8ui', size=(w >> level, h >> level))
            img.data.fill(fill)
            images['rw_optical_flow_input_level_%d' % level] = img
        return images

    expected, actual = pyramid(0), pyramid(255)
    run('of_compute_luminance_pyramid', groups,
        dict(expected, rw_optical_flow_input=base, cb0=cb, cb1=spd))
    run('of_compute_luminance_pyramid_fused', groups,
        dict(actual, r_input_color=frame, cb0=cb, cb1=spd))
    for k in expected:
        a, b = expected[k].data, actual[k].data
        if not np.array_equal(a, b):
            y, x = np.argwhere(a != b)[0]
            raise AssertionError(f'{label} {k} mismatch at {x},{y}: {a[y,x]} vs {b[y,x]} '
                                 f'({np.count_nonzero(a != b)} texels)')
    print(f'{label}: {frame.fmt}, all six levels identical ({sum(im.data.size for im in actual.values())} texels)')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scenes', nargs='*', type=Path)
    args = parser.parse_args()
    rng = np.random.default_rng(2160)
    compare(rng.integers(0, 256, (2160, 3840, 4), dtype=np.uint8), 'random SDR')
    compare(rng.integers(0, 2**32, (2160, 3840), dtype=np.uint32), 'random 10-bit')
    # Quantisation boundaries, black and white, high contrast, odd bottom tile.
    ramp = np.broadcast_to(np.arange(3840, dtype=np.uint8)[None, :, None], (2160, 3840, 4)).copy()
    ramp[-8::2] = 255
    ramp[-7::2] = 0
    compare(ramp, 'grey ramp and bottom stripes')
    for path in args.scenes:
        with np.load(path, allow_pickle=False) as scene:
            cur = scene['cur']
        if (cur.dtype, cur.shape) not in ((np.uint8, (2160, 3840, 4)), (np.uint32, (2160, 3840))):
            parser.error(f'{path}: expected a 4K RGBA8 or packed RGB10A2 frame')
        compare(cur, path.stem)

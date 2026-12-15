#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check a 4K HDR capture of the generated FSR_SOLIZ_SYNTH sky.

This is not a test for natural scenes. Requires JxrDecApp and NumPy.
Keep the same central patch across runs. The right edge is tested separately
because motion can expose a striped band there. Avoid notification overlays.
"""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

import numpy as np


def green(path):
    with tempfile.TemporaryDirectory() as folder:
        decoded = Path(folder) / 'frame.tif'
        subprocess.run(['JxrDecApp', '-i', str(path), '-o', str(decoded)], check=True)
        data = decoded.read_bytes()
    # JxrDecApp's native little-endian 10:10:10 RGB TIFF, one packed strip.
    if data[:4] != b'II*\0':
        raise ValueError('Expected little-endian TIFF')
    offset, = struct.unpack_from('<I', data, 4)
    n, = struct.unpack_from('<H', data, offset)
    tags = {}
    for i in range(n):
        tag, kind, count, value = struct.unpack_from('<HHII', data, offset + 2 + i*12)
        if count == 1 and kind in (3, 4):
            tags[tag] = value
        elif (tag, kind, count) == (258, 3, 3):
            tags[tag] = struct.unpack_from('<3H', data, value)
    expected = {256: 3840, 257: 2160, 258: (10, 10, 10), 259: 1, 262: 2,
                277: 3, 279: 3840*2160*4}
    if 273 not in tags or any(tags.get(k) != v for k, v in expected.items()):
        raise ValueError('Expected a 3840x2160 10-bit RGB gallery capture')
    raw = np.frombuffer(data, '<u4', 3840*2160, tags[273]).reshape(2160, 3840)
    return ((raw >> 10) & 1023).astype(np.int16)


def measure(frame):
    # A speck has less than half the code value of all four nearby samples.
    patch = frame[40:1950, 220:3100]
    if np.percentile(patch, 5) <= 55:
        raise ValueError('Sky too dark or obstructed')
    mask = np.ones_like(patch, dtype=bool)
    for dy, dx in ((0, -9), (0, 9), (-9, 0), (9, 0)):
        adjacent = frame[40+dy:1950+dy, 220+dx:3100+dx]
        mask &= (adjacent > 55) & (patch*2 < adjacent)
    # A smooth gradient across rows is normal. Look for large horizontal
    # steps in the rightmost 60 columns, below the capture notification.
    jumps = np.abs(np.diff(frame[400:1000, -60:], axis=1))
    return int(mask.sum()), int((jumps > 32).sum())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('captures', nargs='+', type=Path)
    failed = False
    for path in parser.parse_args().captures:
        dark, jumps = measure(green(path))
        print(f'{path.name}  dark pixels {dark}  right-edge jumps {jumps}')
        failed |= bool(dark or jumps)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())

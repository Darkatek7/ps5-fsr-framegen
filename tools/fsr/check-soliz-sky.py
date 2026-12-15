#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare a bright sky patch in matched 1080p SOLIZ / TAA / SOLIZ captures.

Use a region without trees, birds, HUD or other silhouettes. The default patch
is valid only for the stationary side view used in the daylight regression.
This detects dark outliers in the JPEGs. It cannot diagnose their source.
"""
import argparse
from pathlib import Path
import numpy as np
from PIL import Image


def measure(image, box):
    x, y, w, h = box
    if image.size != (1920, 1080) or min(x, y) < 0 or w <= 0 or h < 12 or x+w > 1920 or y+h > 1080:
        raise ValueError('Need a valid sky box within a 1920x1080 capture')
    patch = np.asarray(image.convert('L'))[y:y+h, x:x+w]
    if np.percentile(patch, 10) < 130:
        raise ValueError('Patch too dark or obstructed for this test')
    return int((patch[:4] < 100).sum()), int((patch[4:] < 100).sum())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path, help='prefix of -on-0.jpg, -taa-0.jpg, -back-0.jpg etc.')
    parser.add_argument('--box', type=int, nargs=4, default=(0, 0, 600, 102), metavar=('X', 'Y', 'W', 'H'))
    args = parser.parse_args()
    groups = {}
    for mode in ('on', 'taa', 'back'):
        counts = []
        for i in range(3):
            with Image.open(f'{args.prefix}-{mode}-{i}.jpg') as im:
                counts.append(measure(im, args.box))
        groups[mode] = counts
        print(f'{mode:4s}  dark pixels in first 4 rows / remaining rows: {counts}')
    if any(a or b for a,b in groups['taa']):
        parser.error('Reference contains dark pixels. Choose an unobstructed sky patch.')
    if any(a or b for mode in ('on','back') for a,b in groups[mode]):
        raise SystemExit('Dark outliers remain in the SOLIZ captures')
    print('No dark outliers in the selected sky patch')


if __name__ == '__main__':
    main()

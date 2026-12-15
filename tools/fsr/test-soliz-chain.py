#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render opaque SOLIZ scenes, then consume them with FSR 3 on lavapipe.
The synthetic display transform stands in for a host engine's tone mapper.
No game capture, device connection or temporary TAA target is involved.
"""
import glob
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import fichain
import ref


def display(image):
    # Scene-linear -> bounded display values. Bilinear 1440p -> 2160p.
    result = np.full((2160, 3840), 3 << 30, dtype=np.uint32)
    for channel in range(3):
        value = image[..., channel].astype(np.float32)
        value = np.sqrt(np.maximum(value, 0) / (1 + np.maximum(value, 0)))
        for axis, length in enumerate(result.shape):
            pos = np.clip((np.arange(length, dtype=np.float32)+.5)*(2/3)-.5,
                          0, value.shape[axis]-1)
            lo = pos.astype(np.int32)
            hi = np.minimum(lo+1, value.shape[axis]-1)
            t = (pos-lo).astype(np.float32).reshape((-1,1) if axis == 0 else (1,-1))
            value = (1-t)*value.take(lo, axis=axis) + t*value.take(hi, axis=axis)
        result |= np.rint(value*1023).astype(np.uint32) << (10*channel)
    return result


def centroid(pixels):
    # Measure the red rectangle well away from its upper and lower edges.
    values = (pixels.reshape(2160,3840)[930:1030,900:2300] & 1023) > 720
    y, x = np.where(values)
    assert 48000 < x.size < 54000, x.size
    return x.mean() + 900


def exercise(headers, folder):
    here = Path(__file__).resolve().parent
    src = here.parents[1] / 'lpz/source/mihawk'
    os.environ['VK_ICD_FILENAMES'] = glob.glob('/usr/share/vulkan/icd.d/lvp_icd*.json')[0]
    subprocess.run(['cc','-std=c11','-O2','-I'+str(src),'-I'+str(headers),
                    str(here/'test-soliz-vk.c'), str(src/'soliz_vk.c'), '-lvulkan',
                    '-o', str(folder/'render')], check=True)
    for i in range(2):
        rgb = np.empty((1080,1920,4), np.float16)
        depth = np.full((1080,1920), .1, np.float32)
        motion = np.zeros((1080,1920,2), np.float16)
        rgb[:] = (.06,.2,.3,1)
        left = 640 + 24*i
        rect = np.s_[360:650, left:left+256]
        rgb[rect] = (12,.08,.2,1)
        rgb[390:615:9, left+4:left+252:8, 1] = 2
        depth[rect] = .75
        motion[rect] = (-24*i, 0)
        for key, value in [('color',rgb),('velocity',motion),('depth',depth)]:
            value.tofile(folder/f'{i}-{key}.bin')
    subprocess.run([folder/'render','chain'],cwd=folder,check=True)
    images = []
    for i in range(2):
        rgba = np.fromfile(folder/f'{i}-owned.bin',np.float16).reshape(1440,2560,4)
        assert np.isfinite(rgba).all() and (rgba[...,3] == 1).all()
        images.append(display(rgba))
    a,b = map(centroid, images)
    assert abs(b-a-48) <= 1, (a,b)
    print(f'SOLIZ scene motion {a:.2f} -> {b:.2f} px in the 4K display buffers', flush=True)
    chain = fichain.Chain(*images, motion, depth, game=dict(render=(1920,1080)),
                          of='lite', dm=True, snapshots=False, log=lambda *_: None)
    middle = chain.run().get('output')
    mid = centroid(middle)
    print(f'FSR 3 generated centre {mid:.2f} px, expected {(a+b)/2:.2f}, {len(chain.passes)} passes')
    assert abs(mid-(a+b)/2) < 2, (a,mid,b)


if __name__ == '__main__':
    headers, fg = (Path(arg).resolve() for arg in sys.argv[1:])
    ref.FSR_DIR = str(fg)
    with tempfile.TemporaryDirectory() as tmp:
        exercise(headers, Path(tmp))

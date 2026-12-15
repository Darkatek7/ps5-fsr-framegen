#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare persistent LPZ Vulkan output against the isolated reference graph."""
import glob
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

import numpy as np
import ref
from soliz_lite import constants, lower_head, prepare

here = Path(__file__).resolve().parent
submit_frame = runpy.run_path(str(here / 'check-soliz.py'))['submit_frame']
release, headers = (Path(arg).resolve() for arg in sys.argv[1:])
src = here.parents[1] / 'lpz/source/mihawk'
os.environ['FSR_REF_FP16'] = '1'
os.environ['VK_ICD_FILENAMES'] = glob.glob('/usr/share/vulkan/icd.d/lvp_icd*.json')[0]
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    ref.FSR_DIR = tmp
    subprocess.run(['cc', '-std=c11', '-O2', '-I'+str(src), '-I'+str(headers),
                    str(here/'test-soliz-vk.c'), str(src/'soliz_vk.c'), '-lvulkan',
                    '-o', str(work/'render')], check=True)
    (w,h), scratch, stages = prepare(release, 1440, work)
    lower_head(work/'head.spv')
    inp = 1920, 1080
    r = dict(color=ref.Img('rgba16f',size=inp), velocity=ref.Img('rg16f',size=inp),
             depth=ref.Img('r32f',size=inp), exposure=ref.Img('r32f',size=(4,1)),
             history=ref.Img('rgba16f',size=(w,h)), recurrent=ref.Img('rgba8',size=(w,h)),
             output=ref.Img('rgba16f',size=(w,h)), reproject=ref.Img('rgba16f',size=(w,h)),
             scratch=ref.Buf(bytes(scratch)))
    # ViceFX F4e observes non-opacity data in the fourth channel. Alternate
    # spatial patterns across adjacent frames so that keeping a previous
    # target, clamping alpha or sampling the wrong texel fails the test.
    y,x = np.ogrid[:h, :w]
    def target_alpha(step):
        codes = np.array([0, .125, .75, 1, 16, 512, 4700, 64000], np.float16)
        return codes[(x + 3*y + 5*step) % len(codes)]

    for i, shift in enumerate((0,1,0)):
        r['color'].data[:] = (1, 4, 8, 1)
        r['color'].data[120:800:3,200+shift:820+shift:4,0] = 24
        r['depth'].data.fill(.5)
        r['velocity'].data[...,0] = -shift
        r['output'].data[..., :3] = 0
        r['output'].data[..., 3] = target_alpha(i)
        for key in ('color','velocity','depth','output'):
            r[key].data.tofile(work / f'{i}-{key}.bin')
        cb = constants(w,h,not shift,jitter=(.25*shift,-.25*shift),sharpness=.35*shift)
        submit_frame(r,stages,cb,(w//8,h//8,1))
        r['output'].data.tofile(work / f'{i}-expected.bin')
    subprocess.run([work/'render'],cwd=tmp,check=True)
    for i in range(3):
        data = np.fromfile(work/f'{i}-rendered.bin',np.float16).reshape(h,w,4)
        print(i, 'finite', np.isfinite(data).all(), 'alpha', data[...,3].min(), data[...,3].max(), 'red', data[...,0].max(), 'exact', data.tobytes() == (work/f'{i}-expected.bin').read_bytes())
        assert np.isfinite(data).all() and data[...,0].max()>1
        assert data[...,3].tobytes() == target_alpha(i).tobytes(), ('stale or changed alpha', i)
        assert data.tobytes() == (work/f'{i}-expected.bin').read_bytes(), i
        print(f'LPZ Vulkan frame {i}: all RGBA16F bytes match, alpha preserved')
    def rendered_rgb(step):
        return np.fromfile(work/f'{step}-rendered.bin',np.float16).reshape(h,w,4)[...,:3].tobytes()

    assert rendered_rgb(0) == rendered_rgb(2)
    assert rendered_rgb(0) != rendered_rgb(1)
    subprocess.run([work/'render', 'owned'],cwd=tmp,check=True)
    for i in range(3):
        data = np.fromfile(work/f'{i}-owned.bin',np.float16).reshape(h,w,4)
        expected = np.fromfile(work/f'{i}-expected.bin',np.float16).reshape(h,w,4)
        assert np.isfinite(data).all() and (data[...,3] == 1).all()
        assert data[...,:3].tobytes() == expected[...,:3].tobytes(), i
        print(f'LPZ owned scene frame {i}: all RGB bytes match without an external target, alpha 1')

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check that the FG dilation writes every logical pixel after scratch reuse."""
from pathlib import Path
import re
import struct
import sys
import numpy as np
import ref


def check(folder):
    ref.FSR_DIR = str(folder)
    header = (folder / 'r50/lsfg_pipe_ft.h').read_text()
    constants = bytes(map(int, re.search(r'FT_CONSTS\[\d+\] = \{([^}]+)', header)[1].split(',')))
    cb = constants[8*48:12*48]
    w, h = struct.unpack_from('<II', cb)
    assert (w, h) == (1920, 1080)
    rng = np.random.default_rng(1080)
    depth = ref.Img('r32f', rng.uniform(.01, 1, (h, w)))
    mv = ref.Img('rg16f', rng.uniform(-.05, .05, (h, w, 2)))

    def dispatch(poison):
        d = ref.Img('r32f', size=(w, h))
        v = ref.Img('rg16f', size=(w, h))
        z = ref.Img('r32ui', size=(w, h))  # LPZ clears this atomic target before dispatch
        if poison:
            d.data.fill(np.nan)
            v.data.fill(np.nan)
        ref.run('fi_reconstruct_and_dilate', (w//8, h//8, 1), dict(
            cb0=cb, r_input_depth=depth, r_input_motion_vectors=mv,
            rw_reconstructed_depth_previous_frame=z, rw_dilated_depth=d,
            rw_dilated_motion_vectors=v))
        assert np.isfinite(d.data).all() and np.isfinite(v.data).all()
        assert np.any(d.data) and np.any(v.data) and np.any(z.data)
        return tuple(a.data.tobytes() for a in (d, v, z))

    assert dispatch(False) == dispatch(True)
    print('FG dilation and reconstructed depth byte-identical after poisoned scratch, including borders')


if __name__ == '__main__':
    check(Path(sys.argv[1]))

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the actual FPS shader against a sentinel image using lavapipe."""
import json
from pathlib import Path
import subprocess
import tempfile
import numpy as np
import ref


def render(word, real=298, shown=596):
    src = np.full((400, 360, 4), 147, dtype=np.uint8)
    dst = ref.Img('rgba8', src.copy())
    ref.run('overlay', (35, 14, 1), dict(target=dst), [real, shown, word])
    changed = np.any(src != dst.data, axis=2)
    box = changed[256:368, 48:321]
    assert changed.sum() == box.sum()
    if not word:
        assert not box.any()
    elif word & 15 == 5:
        assert box[:30, :252].all() and box.sum() == 30 * 252
    elif word == 1:
        assert box.any() and not box[35:].any()
    else:
        assert box.all()
    return dst.data[256:368, 48:321, :3]


with tempfile.TemporaryDirectory() as tmp:
    ref.FSR_DIR = tmp
    src = Path(__file__).resolve().parents[2] / 'lpz/source/mihawk/overlay_fsr.comp'
    subprocess.run(['glslangValidator', '-V', str(src), '-o', tmp + '/overlay.spv'], check=True)
    Path(tmp, 'overlay.json').write_text(json.dumps(dict(push_bytes=12,
        bindings=[dict(name='target', kind='image', new=0)])))
    for mode in range(3):
        render(mode)
    empty = render(3)
    for row, value in enumerate((58, 333, 265), 1):
        output = render(3 | (value << (2 + 10 * (row - 1))))
        diff = np.any(output != empty, axis=2)
        assert diff.any() and diff.sum() == diff[28 * row:28 * (row + 1), 80:160].sum()
    slim = render(5 | (57 << 4) | (60 << 14))
    for value, lo, hi in [(63 << 4 | 60 << 14, 102, 162), (57 << 4 | 55 << 14, 210, 234)]:
        diff = np.any(render(5 | value) != slim, axis=2)
        assert diff.any() and diff.sum() == diff[6:21, lo:hi].sum()
    assert render(5 | (3 << 21))[28, 4, 0] == 255
    graph = render(4)
    bars = render(4 | (3 << 4) | (7 << 24), 298 | (4 << 12), 596 | (15 << 28))
    assert np.array_equal(graph[:28], bars[:28])
    for i, height, channel in [(0, 15, 1), (5, 35, 0), (6, 20, 1), (15, 75, 0)]:
        x = 8 + 16*i
        assert bars[104-height, x, channel] == 255 and bars[103-height, x, channel] < 255
        assert np.array_equal(bars[28:, x+14], graph[28:, x+14])
    print('Off/Compact/Full/Stats/Graph/Slim, independent readings and 273x112 bounds OK')

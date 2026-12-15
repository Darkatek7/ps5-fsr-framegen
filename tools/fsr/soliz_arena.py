# SPDX-License-Identifier: GPL-3.0-or-later
"""Find disposable FG storage for one serialized Lite invocation at 1080p."""
from pathlib import Path
import sys
from barrier import parse_pipe


def candidate(pipe):
    images, passes = pipe['images'], pipe['passes']
    # Select by semantic output bindings, never by fixed image number.
    dilate, = [p for p in passes if p['kernel'] == 'fsr_fi_reconstruct_and_dilate']
    if dilate['type'] != 'TTIIIUP' or (dilate['gx'], dilate['gy']) != (240, 135):
        raise ValueError('unsupported dilation')
    first = dilate['ref'][4]
    expected = [22, 29, 20, 20, 20, 20]
    owners = range(first, first + len(expected))
    if first < 0 or owners.stop > len(images) or dilate['ref'][2:5] != [first+2, first+1, first]:
        raise ValueError('unexpected depth or velocity layout')
    start = end = images[first]['off']
    for i, fmt in zip(owners, expected):
        im = images[i]
        if (im['off'], im['w'], im['h'], im['fmt'], im['sw'], im['size']) != (end, 1920, 1080, fmt, 27, 0x870000):
            raise ValueError('unsupported tiling or gap')
        end += im['size']
    for i, im in enumerate(images):
        if i not in owners and im['off'] < end and im['off'] + max(1, im['size']) > start:
            raise ValueError('alias inside scratch')
    ready = set()
    for p in passes:
        for j, (ty, i) in enumerate(zip(p['type'], p['ref'])):
            if ty not in 'TIBS' or i not in owners:
                continue
            if not p['cap'] and p['mode'] in (5, 6, 7) and ty == 'T' and i in ready:
                continue
            if p['cap'] or p['mode'] != 2:
                raise ValueError('conditional or capture access')
            if p is dilate and j in (3, 4):
                ready.add(i)
            elif (p['kernel'] == 'vg_clear' and j < 2 and ty == 'B' and
                  (p['gx'], p['gy']) == (64, 540) and p['push'][:2] == [512, 4320]):
                ready.add(i)
            elif p['kernel'] == 'fsr_fi_setup_adaptive' and ty == 'I' and i in (first+4, first+5):
                continue  # setup stores, then the unconditional full-size clear runs
            elif i not in ready:
                raise ValueError('access before initialization')
    if ready != set(owners):
        raise ValueError('incomplete scratch initialization')
    return first, start, end-start


def generate(folder):
    header = folder / 'r50/lsfg_pipe_ft.h'
    first, off, size = candidate(parse_pipe(header))
    (folder / 'soliz_fg_layout.h').write_text(
        '/* Generated from this build 1080p FG sequence. Offsets relative to off_images. */\n'
        f'#define SL_FG_FIRST {first}u\n#define SL_FG_OFF {off}u\n#define SL_FG_BYTES {size}u\n')
    print(f'SOLIZ serialized scratch candidate: {size} bytes, FG images {first}..{first+5}')


if __name__ == '__main__':
    generate(Path(sys.argv[1]))

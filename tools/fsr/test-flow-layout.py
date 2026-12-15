#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check lifetime and history separation in the generated LPZ headers."""
import json
from pathlib import Path
import sys

from barrier import parse_pipe


def check(folder):
    manifest = json.loads((folder / 'fsr_manifest.json').read_text())
    pipe = parse_pipe(folder / 'lsfg_pipe_ft.h')
    images, passes = pipe['images'], pipe['passes']
    w, h = manifest['width'], manifest['height']
    if manifest.get('fused_luma'):
        assert manifest['of'] in ('lite', 'lite2') and manifest['game']['transfer'] == 0
        assert not any(p['kernel'] in ('fsr_of_prepare_luma', 'fsr_of_compute_luminance_pyramid')
                       for p in passes)
        fused = [p for p in passes if p['kernel'] == 'fsr_of_compute_luminance_pyramid_fused']
        assert sorted(p['mode'] for p in fused) == [5, 6, 7]
        levels = set()
        for p in fused:
            assert not p['cap'] and p['type'] == 'TIIIIIIUU'
            assert p['ref'][0] == -2 and p['ref'][-2:] == [-100, -107]
            assert (p['gx'], p['gy']) == ((w+63)//64, (h+63)//64)
            for level, ref in enumerate(p['ref'][1:7], 1):
                im = images[ref]
                assert (im['w'], im['h'], im['fmt']) == (w >> level, h >> level, 5)
                assert im['size'] and im['off'] not in levels
                levels.add(im['off'])
    sharp = manifest.get('sharpen', {})
    if 'alias_of' in sharp:
        scratch, mask = sharp['scratch'], sharp['alias_of']
        a, b = images[scratch], images[mask]
        assert a['size'] == 0 and b['size'] > 0 and (a['fmt'], b['fmt']) == (5, 1)
        assert all(a[k] == b[k] for k in ('off', 'w', 'h', 'sw'))
        assert (a['w'], a['h']) == (w, h)
        # Work from the generated bindings, not the indices in the manifest.
        def uses(ref):
            return [i for i, p in enumerate(passes)
                    if any(kind in 'TIB' and n == ref for kind, n in zip(p['type'], p['ref']))]
        owners, filters = uses(mask), uses(scratch)
        assert passes[owners[0]]['kernel'].startswith('fsr_fi_interpolate_')
        assert passes[owners[-1]]['kernel'].startswith('fsr_fi_inpainting_')
        assert owners[-1] < filters[0] and filters == sharp['passes']
        assert [passes[i]['kernel'] for i in filters] == ['fsr_sharpen', 'fsr_sharp_apply']
        assert all(passes[i]['mode'] == 2 and not passes[i]['cap'] for i in owners + filters)
    print(f"{folder.name}: {sum(i['size'] for i in images)/2**20:.3f} MiB in images, "
          f"fused luma {bool(manifest.get('fused_luma'))}, mask reuse {'alias_of' in sharp}")


def check_shared(folder):
    from copy import deepcopy
    from soliz_arena import candidate
    pipe = parse_pipe(folder / 'r50/lsfg_pipe_ft.h')
    first, off, size = candidate(pipe)
    assert size >= 51609600
    generated = (folder / 'soliz_fg_layout.h').read_text()
    for name, value in [('FIRST', first), ('OFF', off), ('BYTES', size)]:
        assert f'#define SL_FG_{name} {value}u' in generated
    for case in ('hole', 'alias', 'partial', 'conditional', 'early', 'capture'):
        bad = deepcopy(pipe)
        passes = bad['passes']
        clear = next(p for p in passes if p['kernel'] == 'vg_clear' and first+2 in p['ref'])
        if case == 'hole':
            bad['images'][first+1]['off'] += 65536
        if case == 'alias':
            bad['images'].append(dict(off=off+256, size=0))
        if case == 'partial':
            clear['push'][1] -= 1
        if case == 'conditional':
            clear['mode'] = 5
        if case in ('early', 'capture'):
            passes.insert(0 if case == 'early' else len(passes),
                          dict(mode=2, kernel='test', type='T', ref=[first], cap=int(case == 'capture')))
        try:
            candidate(bad)
        except ValueError:
            continue
        raise AssertionError('unsafe FG scratch accepted: ' + case)
    print('SOLIZ shared layout rejected aliased, partial, conditional, early and capture accesses')


if __name__ == '__main__':
    root = Path(sys.argv[1])
    if (root / 'soliz_fg_layout.h').exists():
        check_shared(root)
    for directory in (root, root/'r50', root/'r55'):
        check(directory)

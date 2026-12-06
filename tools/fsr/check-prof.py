#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Labels a GPU profile of the FT sequence (FSR_PROF=1) with the passes of its manifest.

usage: tools/fsr/check-prof.py <fsr_prof.txt> <manifest.json> [--top N]

The injector of an FSR_PROF build writes /data/lpz/fsr_prof.txt when /data/lpz/fsr_prof is created
(tools/fsr/upinject.h, fsr_prof_tick): per pass index of the sequence the lists it ran in, the mean and the
maximum time in ms (its GPU clock less the latest clock before it in the same list), then the lists' mean and
maximum total and the sum of the passes' means per list. The manifest of the same build (sequence.py, `passes`)
names every index; indices past the manifest's are the passes mklsfg.py adds (LPZ's overlay and menu).

A pass's time is when its end was seen by the clock, not how long its waves ran: dispatches without a barrier
between them overlap, and the time of the one that ends later carries both. With FSR_BARRIER=lean or plan most passes
end without one (the manifest's "barrier" says where), so there the per-pass figures are a group's, not a pass's. The clocks are written only after
passes outside the capture section, so a capture frame is not profiled apart.
"""
import json
import sys
from collections import defaultdict


def parse(path):
    rows, total, tsum = [], None, None
    for line in open(path):
        w = line.split()
        if not w or w[0].startswith('#'):
            continue
        if w[0] == 'pass':
            rows.append(dict(index=int(w[1]), n=int(w[2]), mean=float(w[3]), max=float(w[4])))
        elif w[0] == 'total':
            total = dict(lists=int(w[1]), mean=float(w[2]), max=float(w[3]))
        elif w[0] == 'sum_of_passes_per_list':
            tsum = float(w[1])
    if total is None:
        sys.exit('%s: no "total" line: not a complete profile' % path)
    return rows, total, tsum


def group(kernel):
    k = kernel.replace('fsr_', '')
    for p in ('of_', 'fi_', 'ui_'):
        if k.startswith(p):
            return {'of_': 'optical flow', 'fi_': 'interpolation', 'ui_': 'UI motion (FSR_UIMOTION)'}[p]
    return {'vg_clear': 'clears', 'boxcopy': 'copies', 'hud_window': 'captures', 'border_repair': 'border repair'}.get(k, k)


def main():
    a, top = sys.argv[1:], 12
    if '--top' in a:
        i = a.index('--top'); top = int(a[i + 1]); del a[i:i + 2]
    if len(a) != 2:
        sys.exit(__doc__)
    rows, total, tsum = parse(a[0])
    man = json.load(open(a[1]))
    if not man.get('prof'):
        print('note: the manifest is not of an FSR_PROF build; the indices may not match')
    if man.get('barrier'):
        print('note: FSR_BARRIER=%s: only %s; the clocks of one group overlap, so per pass the figures are not comparable '
              'with a build without it (compare the list total, or the list clocks of the play builds)' % (
                  man['barrier']['mode'], ', '.join('h%d %d barriers' % (x['variant'], x['lean'] + x['full']) for x in man['barrier']['lists'])))
    names = {p['index']: p for p in man.get('passes', [])}
    lists = total['lists']
    by = defaultdict(float)
    print('%4s %-44s %4s %6s %8s %8s' % ('pass', 'kernel', 'mode', 'lists', 'mean ms', 'max ms'))
    for r in rows:
        p = names.get(r['index'])
        name = p['kernel'] if p else "(LPZ's own)"
        mode = str(p['mode']) if p else '-'
        print('%4d %-44s %4s %6d %8.4f %8.4f' % (r['index'], name, mode, r['n'], r['mean'], r['max']))
        by[group(name) if p else "LPZ's overlay and menu"] += r['mean'] * r['n'] / lists
    print('\nper list (a pass of one history variant counts in a third of the lists):')
    for g, v in sorted(by.items(), key=lambda kv: -kv[1]):
        print('  %-28s %7.3f ms' % (g, v))
    print('\nlist total: %.3f ms mean, %.3f ms max over %d lists; the passes sum to %.3f ms per list (%.0f%%)'
          % (total['mean'], total['max'], lists, tsum, 100 * tsum / total['mean'] if total['mean'] else 0))
    print('\nthe %d largest:' % top)
    for r in sorted(rows, key=lambda r: -r['mean'] * r['n'])[:top]:
        p = names.get(r['index'])
        print('  %4d %-44s %7.3f ms per list' % (r['index'], p['kernel'] if p else "(LPZ's own)", r['mean'] * r['n'] / lists))


if __name__ == '__main__':
    main()

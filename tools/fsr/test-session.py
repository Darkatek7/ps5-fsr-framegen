#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Session summaries across partial windows, mode changes and DRS recovery."""
from pathlib import Path
import runpy

session = runpy.run_path(str(Path(__file__).with_name('check-session.py')))
windows, summary = session['windows'], session['summary']


def interval(t, tier='ultra+', n=900, ms=34.0):
    return [
        f'GPU our list: {tier}, mean 5.57 ms, max 6.72 ms, part with vectors (+counter) 0.00 ms ({n} frames; ...)',
        f'fsr: gate: {n} lists ran the gate, 2 of them without a fresh copy: current; 1 at a camera cut',
        'fsr: mvcheck: 1 lists with invalid game vectors',
        f't={t} game time (frame gen ON, {tier}): mean {ms} ms, max 66.7 ms, late 10.0% ({n//10} of {n})',
        f't={t} stumbles: 9 in 870 game frames (1.0%), fila_max=3, extra frames: 0',
    ]


def test_benchmarks():
    run = ['FSR benchmark: 60.01 s, 1782 game frames, 29.70 FPS',
           'FSR detail: 0.1% low 15.09 FPS, >=50ms 8, Ultra+ 1572',
           'FSR pacing: 42/1782 intervals with flips != 2, limit 2 on 0, waited on 1278, mixed settings 0']
    wait = ('FSR waits: requested sleep mean 2000 us per wait, peak 14000 us, '
            '>=4ms 100, timeouts 0, spikes with >=4ms wait 2/8')
    extract = session['benchmarks']
    report = session['benchmark_summary']
    runs = list(extract(run[:2] + run + run + [wait] + run + ['gap', wait]))
    assert len(runs) == 3 and [len(r) for r in runs] == [3, 4, 3]
    assert 'unavailable' in list(report(runs[0]))[-1]
    text = list(report(runs[1]))
    assert '2/100 (2.00%)' in text[-2] and '6/1682 (0.36%)' in text[-1]
    zero = wait.replace('>=4ms 100', '>=4ms 0').replace('2/8', '0/8').replace('14000', '3500')
    assert 'no samples' in list(report(run + [zero]))[-2]
    for bad in (wait.replace('2/8', '2/9'), wait.replace('2/8', '9/8')):
        try:
            list(report(run + [bad]))
        except ValueError:
            continue
        raise AssertionError('inconsistent spike count')
    cadence = 'FSR cadence: timed 1770/1782, queue crossings 37, delayed 4 (two flips 2), flags 7'
    old_new = list(extract(run + [wait] + run + [wait, cadence] + run))
    assert [len(r) for r in old_new] == [4, 5, 3]
    assert '7/1782 (0.39%)' in list(report(old_new[1]))[-1]
    try:
        list(report(run + [wait, cadence.replace('flags 7', 'flags 6')]))
    except ValueError:
        pass
    else:
        raise AssertionError('inconsistent cadence count')
    assert not list(extract(run[:2]))


def test_evidence():
    note = session['startup_note']
    built = 'SOLIZ Lite: native 1080p to 1440p scene lists built'
    startup = 'SOLIZ Lite: graph verified, scene inputs and GPU queue unbound. Game upscale active.'
    assert note([built]) is None
    assert 'game upscaler active' in note([built, startup])
    assert note(interval(30) + [startup]) is None
    pad = 't=35 pad (every 60 s): buttons seen '
    def report(values):
        rows = interval(30) + [pad + v for v in values] + interval(60)
        return list(summary(list(windows(rows))))[-1]
    assert 'no buttons in 2 reports' in report(['0', '0'])
    assert 'no buttons' not in report(['0', '0x10'])
    assert 'no buttons' not in report([])


def main():
    test_evidence()
    test_benchmarks()
    log = ['fsr: DRS Auto, launch 60%, control available'] + interval(30) + interval(60)
    log += ['t=75 fsr: DRS request 60% -> 55%, launch 60%',
            't=75 fsr: DRS 55% active, 2112x1188, GPU copies verified in 412 ms, warming history']
    log += interval(90) + interval(120, 'lean')
    log += ['t=123 fsr: DRS request 55% -> 50%, launch 60%',
            't=123 fsr: DRS 55% active, 2112x1188, warming history (rolled back, Auto paused)']
    log += interval(150) + interval(180, n=300, ms=36.0) + interval(240) + interval(270)[:-1]
    result = list(windows(log))
    assert [r[5] for r in result] == [60, 'transition', 55, 'transition', 55]
    text = list(summary([r for r in result if isinstance(r[5], int)]))
    assert 'render mixed' in text[0]
    assert 'FG ON ultra+  28.99 game FPS  34.50 ms' in text[2]
    assert 'late 120/1200' in text[2] and 'GPU ultra+' in text[4]
    assert 'stumbles 27/2610' in text[5]
    assert '2100 lists  stale 6  cuts 3  invalid 3' in text[6]
    failed = ['t=242 fsr: DRS request 55% -> 50%, launch 60%',
              't=242 fsr: DRS recovery incomplete, interpolation disabled, guard retained']
    assert [r[5] for r in windows(interval(240) + failed + interval(270) + interval(300))] == ['transition', None]
    assert not list(windows(interval(30) + interval(90)))
    try:
        list(windows(interval(60) + interval(30)))
    except ValueError:
        pass
    else:
        raise AssertionError('session restart went undetected')
    print('Session timing, Ultra+, mixed modes, DRS transitions, rollback and gaps OK')


if __name__ == '__main__':
    main()

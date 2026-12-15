#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize complete pacing windows of a single local mihawk.txt session.

t is the log loop counter. GPU batches and game windows have independent
boundaries. Their rounded means are weighted separately by sample count.
"""
import argparse
from collections import defaultdict
from pathlib import Path
import re

TIMING = r'([a-z0-9_+]+)\): mean ([\d.]+) ms, max ([\d.]+) ms'
GAME = re.compile(r't=(\d+) game time \(frame gen (ON|off), ' + TIMING + r', late [\d.]+% \((\d+) of (\d+)\)')
GPU = re.compile(r'GPU our list: ([a-z0-9_+]+), mean ([\d.]+) ms, max ([\d.]+) ms, .*?\((\d+) frames;')
END = re.compile(r't=(\d+) stumbles: (\d+) in (\d+) game frames')
GATE = re.compile(r'fsr: gate: (\d+) lists ran the gate, (\d+) of them without a fresh copy')
CUT = re.compile(r'; (\d+) at a camera cut')
BAD = re.compile(r'fsr: mvcheck: (\d+) lists with invalid')
LAUNCH = re.compile(r'fsr: DRS (?:Auto50|Auto|Off), launch (\d+)%')
ACTIVE = re.compile(r't=\d+ fsr: DRS (\d+)% active,')
SWITCH = re.compile(r't=\d+ fsr: DRS (?:request|recovery incomplete)')


BENCH = re.compile(r'FSR benchmark: [\d.]+ s, (\d+) game frames, ')
DETAIL = re.compile(r'FSR detail: .*?, >=50ms (\d+), ')
PACING = re.compile(r'FSR pacing: (\d+)/(\d+) intervals with flips != 2, limit 2 on (\d+), '
                    r'waited on (\d+), mixed settings (\d+)')
WAITS = re.compile(r'FSR waits: requested sleep mean (\d+) us per wait, peak (\d+) us, '
                   r'>=4ms (\d+), timeouts (\d+), spikes with >=4ms wait (\d+)/(\d+)')

CADENCE = re.compile(r'FSR cadence: timed (\d+)/(\d+), queue crossings (\d+), delayed (\d+) '
                     r'\(two flips (\d+)\), flags (\d+)')


def benchmarks(lines):
    """Read adjacent result records only. Never pair a wait count with another run."""
    run = []
    for line in lines:
        if len(run) == 3 and WAITS.match(line):
            run.append(line.strip())
            continue
        if len(run) >= 3:
            if len(run) == 4 and CADENCE.match(line):
                run.append(line.strip())
            yield run
            run = []
        if BENCH.match(line):
            run = [line.strip()]
        elif (len(run) == 1 and DETAIL.match(line)) or (len(run) == 2 and PACING.match(line)):
            run.append(line.strip())
        else:
            run = []
    if len(run) >= 3:
        yield run


def benchmark_summary(run):
    n = int(BENCH.match(run[0])[1])
    spikes = int(DETAIL.match(run[1])[1])
    uneven, total, low, waited, mixed = map(int, PACING.match(run[2]).groups())
    if not n or n != total or max(spikes, uneven, low, waited) > n:
        raise ValueError('Inconsistent benchmark counters')
    yield run[0]
    yield run[1]
    yield f'Uneven {uneven}/{n} ({100*uneven/n:.2f}%)  queue 2 on {low}  waits {waited}'
    if mixed:
        yield 'Mixed settings, exclude from profile comparisons'
    if len(run) == 3:
        yield 'Wait duration unavailable'
        return
    mean, peak, long, timeouts, both, check = map(int, WAITS.match(run[3]).groups())
    if (check != spikes or both > min(long, spikes) or spikes - both > n - long
            or not timeouts <= long <= waited or not mean <= peak <= 40000):
        raise ValueError('Inconsistent wait counters')
    yield f'Requested sleep per wait {mean} us  peak {peak} us  timeouts {timeouts}'
    # Include the population at risk for both groups. A count of long waits
    # among slow frames alone says little when waits happen on most frames.
    for label, count, size in (('>=4 ms', both, long), ('<4 ms or none', spikes - both, n - long)):
        rate = f'{100*count/size:.2f}%' if size else 'no samples'
        yield f'50 ms+ frames with wait {label}  {count}/{size} ({rate})'

    if len(run) == 5:
        timed, total, crossings, delayed, pairs, flags = map(int, CADENCE.match(run[4]).groups())
        if (total != n or timed > n or crossings + delayed > timed or crossings > uneven
                or pairs > min(delayed, n-uneven) or delayed-pairs > uneven-crossings
                or flags != uneven-crossings+pairs):
            raise ValueError('Inconsistent cadence counters')
        yield f'60 Hz timing {timed}/{n}  queue crossings {crossings}  delayed {delayed} (two flips {pairs})'
        yield f'Quality policy flags {flags}/{n} ({100*flags/n:.2f}%)'


def startup_note(lines):
    """Report startup evidence separately from per-window FG statistics."""
    for line in lines:
        if END.match(line):
            break
        if line.startswith('SOLIZ Lite:') and 'Game upscale active' in line:
            return 'Startup  game upscaler active. FG timing does not measure SOLIZ.'
    return None


def windows(lines):
    start = None
    batch = []
    scale = None
    changing = False
    for line in lines:
        if m := LAUNCH.match(line):
            scale = int(m[1])
        elif SWITCH.match(line):
            # A request alone does not establish a new active resolution.
            scale = None
            changing = True
        elif m := ACTIVE.match(line):
            scale = int(m[1])
            changing = True
        end = END.match(line)
        if not end:
            batch.append(line)
            continue
        t, misses, count = map(int, end.groups())
        if start is not None and t <= start:
            raise ValueError('Use one session with increasing pacing markers')
        # A missing marker (e.g. FG switched off) cannot contribute a
        # complete pacing window, even if the game timings were logged.
        if start is not None and t - start == 30 and count and any(GAME.match(row) for row in batch):
            yield start, t, misses, count, batch, 'transition' if changing else scale
        start, batch, changing = t, [], False


def summary(blocks):
    game, gpu = defaultdict(list), defaultdict(list)
    pad_reports = []
    misses = frames = stale = cuts = invalid = total = 0
    for _, t, bad, n, rows, _ in blocks:
        misses += bad
        frames += n
        for line in rows:
            if m := GAME.match(line):
                if int(m[1]) != t:
                    raise ValueError('Incomplete pacing window at t=%d' % t)
                game[m[2], m[3]].append((int(m[7]), float(m[4]), float(m[5]), int(m[6])))
            elif m := GPU.match(line):
                gpu[m[1]].append((int(m[4]), float(m[2]), float(m[3])))
            elif m := GATE.match(line):
                total += int(m[1])
                stale += int(m[2])
                if cut := CUT.search(line):
                    cuts += int(cut[1])
            elif ' pad (' in line and (m := re.search(r'buttons seen (\S+)', line)):
                pad_reports.append(m[1])
            elif m := BAD.match(line):
                invalid += int(m[1])
    scales = {b[5] for b in blocks}
    scale = scales.pop() if len(scales) == 1 else 'mixed'
    render = f'{scale}%' if isinstance(scale, int) else scale or 'unknown'
    yield f't={blocks[0][0]}..{blocks[-1][1]} ({len(blocks)} complete pacing windows, render {render})'
    for (state, tier), rows in sorted(game.items()):
        n = sum(r[0] for r in rows)
        mean = sum(r[0]*r[1] for r in rows)/n
        late = sum(r[3] for r in rows)
        yield (f'FG {state} {tier}  {1000/mean:.2f} game FPS  {mean:.2f} ms  '
               f'peak {max(r[2] for r in rows):.1f} ms  late {late}/{n} ({100*late/n:.1f}%)')
    for tier, rows in sorted(gpu.items()):
        n = sum(r[0] for r in rows)
        mean = sum(r[0]*r[1] for r in rows)/n
        yield f'GPU {tier}  {mean:.2f} ms  peak {max(r[2] for r in rows):.2f} ms  {n} lists'
    yield f'All modes  stumbles {misses}/{frames} ({100*misses/frames:.1f}%)'
    if total:
        yield f'Gate  {total} lists  stale {stale}  cuts {cuts}  invalid {invalid} (reasons can overlap)'
    if pad_reports and all(value == '0' for value in pad_reports):
        yield f'Pad  no buttons in {len(pad_reports)} reports. Stick motion and gameplay load unknown.'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    parser.add_argument('--after', type=int, default=0, help='minimum start marker')
    parser.add_argument('--until', type=int, help='maximum end marker')
    parser.add_argument('--last', type=int, help='only the most recent N complete windows')
    parser.add_argument('--benchmarks', action='store_true', help='show complete benchmark records and limiter overlap')
    parser.add_argument('--split', action='store_true', help='show each complete pacing window separately')
    parser.add_argument('--scale', type=int, choices=(50, 55, 60),
                        help='only windows at this confirmed render scale, excluding transitions')
    args = parser.parse_args()
    if args.last is not None and args.last <= 0:
        parser.error('--last must be positive')
    try:
        with args.log.open(errors='replace') as f:
            note = startup_note(f)
            f.seek(0)
            if args.benchmarks:
                if args.split or args.after or args.until is not None or args.scale:
                    parser.error('only --last can be combined with --benchmarks')
                runs = list(benchmarks(f))
                if not runs:
                    parser.error('no complete benchmark records')
                if note:
                    print(note)
                for run in runs[-args.last:] if args.last else runs:
                    print(*benchmark_summary(run), sep='\n')
                return
            selected = [w for w in windows(f) if w[0] >= args.after and (args.until is None or w[1] <= args.until)
                        and (args.scale is None or w[5] == args.scale)]
        if not selected:
            parser.error('no complete pacing windows with game timings matching the selection')
        if note:
            print(note)
        selected = selected[-args.last:] if args.last else selected
        for group in ([[w] for w in selected] if args.split else [selected]):
            for line in summary(group):
                print(line)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify ViceFX F7c or analyse local SOLIZ Lite and frame generation logs."""
import argparse
from pathlib import Path
import re
import tempfile
import urllib.request

from soliz_lite import MAX_RELEASE_BYTES, URL, read_release

RELEASE = Path(__file__).resolve().parents[2] / 'out/soliz/ps5-fg-f7c.elf'
CHAIN = re.compile(r'15 s: chain (\S+) \(([^)]*)\) render (\d+x\d+) output (\d+x\d+) '
                   r'\| applies (\d+), inserted (\d+),')
GPU = re.compile(r'\bGPU [\d.]+ ms min ([\d.]+) ms avg \((\d+) blocks\)')
TAA = re.compile(r"15 s TAA: the game's TAA on the GPU [\d.]+ ms min ([\d.]+) ms avg "
                 r"\((\d+) blocks: upscaler start -> block head\) \| upscaler start -> block end ([\d.]+) ms avg")
SKIP = re.compile(r"15 s TAA skip: Game TAA under FSR4 = (RUN|SKIP) \([^)]+\) \| "
                  r"frames with the TAA's dispatches skipped (\d+) \(\d+ dispatch packets\), "
                  r"frames with our block where the TAA still ran because its words did not pass the list (\d+)")
PAIRS = {'S3_stuq': ('1920x1080', '2560x1440'), 'S3_stu4': ('1920x1080', '3840x2160'),
         'S3_stu4q': ('2560x1440', '3840x2160'), 'S3_stun': ('2560x1440', '2560x1440')}
FG_TIME = re.compile(r'F4s: FG block ms \((MOTION|FSR3), the last (\d+) s, (\d+) active blocks\): '
                     r'([\d.]+) avg / [\d.]+ min / ([\d.]+) p95')


def fetch(target):
    if target.exists():
        read_release(target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        asset = Path(tmp) / target.name
        with urllib.request.urlopen(URL, timeout=60) as response:
            asset.write_bytes(response.read(MAX_RELEASE_BYTES + 1))
        read_release(asset)
        asset.rename(target)


def report(lines):
    # A menu selection or a scheduled block alone cannot prove execution.
    # Avoid merging different modes or counting another chain after a switch.
    found = 0
    active = False
    for line in lines:
        if '15 s: chain ' not in line:
            if active:
                # F7c emits these records after the chain line. GPU timings are
                # snapshots of the last ring slots, not a 15-second average.
                timing = TAA.search(line)
                if timing and int(timing[2]) > 0:
                    print(f'  Before SOLIZ {timing[1]} ms, combined {timing[3]} ms ({timing[2]} pairs)')
                skip = SKIP.search(line)
                if skip:
                    mode, skipped, refused = skip.groups()
                    print(f'  TAA setting {mode}, skipped {skipped} frames, refused {refused}')
                    active = False
            continue
        active = False
        chain = CHAIN.search(line)
        gpu = GPU.search(line)
        if not chain:
            raise ValueError('Unrecognised or partial chain record')
        name, phase, src, dst, calls, inserted = chain.groups()
        if PAIRS.get(name) != (src, dst) or phase != 'ready':
            print(f'Excluded {name} ({phase}) {src} -> {dst}')
            continue
        if not gpu or not (0 < int(inserted) <= int(calls)) or not int(gpu[2]) or not float(gpu[1]) > 0:
            print(f'{name} {src} -> {dst} has no confirmed GPU sample')
            continue
        found += 1
        active = True
        note = '  native AA' if name == 'S3_stun' else ''
        if src == '2560x1440':
            note += '  real frames only (F7c)'
        if int(calls) != int(inserted):
            note += f'  {int(calls)-int(inserted)} applies without SOLIZ'
        print(f'SOLIZ Lite {src} -> {dst}  submitted {inserted}/{calls}  '
              f'GPU {gpu[1]} ms ({gpu[2]} samples){note}')
    if not found:
        raise ValueError('No active supported SOLIZ Lite window with GPU measurements')
    return src, dst


def session(directory, require_fsr3=False):
    log = (directory / 'ps5-fsr4-f4.txt').read_text(errors='replace')
    # Do not reuse timings from an earlier launch in a concatenated log.
    log = log.rpartition('F4b (FSR4 fork)')[2]
    line = (directory / 'ps5-fg-status.txt').read_text().strip()
    if '\n' in line or not line.startswith('v=1 '):
        raise ValueError('Expected one F7c status record')
    status = dict(item.split('=', 1) for item in line.split())
    run = (directory / 'ps5-lsfg-run.txt').read_text(errors='replace')
    # Only the last chain is relevant to the status snapshot, even after a switch.
    _, marker, chain = log.rpartition('15 s: chain ')
    if not marker:
        raise ValueError('Missing SOLIZ chain record')
    src, dst = report((marker + chain).splitlines())
    if (status.get('ups'), status.get('rin'), status.get('rout')) != ('fsr4', src, dst):
        raise ValueError('SOLIZ chain and status disagree')
    eng = status.get('eng')
    if status.get('fg') != '1' or eng not in ('mvfg', 'fsr3') or src == '2560x1440':
        raise ValueError('No supported live generator for this SOLIZ snapshot')
    name = 'FSR3' if eng == 'fsr3' else 'MOTION'
    gens = int(status.get('gens', '0'))
    real, total = (int(status.get(key, '0')) for key in ('real', 'total'))
    if gens not in (1, 2, 3) or not 0 < real < total:
        raise ValueError('Missing measured real and generated flips')
    if gens > 1 and (eng == 'mvfg' or dst == '3840x2160'):
        raise ValueError('Unsupported F7c generator multiplier')
    print(f'Status sample: {name} x{gens + 1}, real {real/100:.2f} FPS, submitted {total/100:.2f} FPS')
    # The FSR3 counter also includes dry benchmark blocks. F4s times only shown
    # generators in its background records. Require both sources and live status.
    rows = re.findall(rf'^{eng}: .*', run, re.M)
    if len(rows) != 1:
        raise ValueError(f'Expected a single {name} counter record')
    row = re.search(r'\bready 1 .*\bgenerating ([0-9]+)', rows[0])
    if not row or not int(row[1]) or (eng == 'fsr3' and 'fi_ready 1' not in row[0]):
        raise ValueError(f'No matching {name} generation counters')
    times = [m for m in FG_TIME.finditer(log) if m[1] == name]
    if not times or not all(float(value) > 0 for value in times[-1].groups()[1:]):
        raise ValueError(f'No completed {name} GPU timing record')
    _, seconds, blocks, avg, p95 = times[-1].groups()
    print(f'Last {name} GPU record: {blocks} blocks in {seconds} s, {avg} ms avg, {p95} ms p95')
    if eng == 'mvfg':
        waits = re.findall(r'F4s: the FSR3 build waits: the kernel has (.*)', log)
        if waits and 'fi_ready 1' not in run:
            print(f'Last FSR3 memory wait: {waits[-1]}')
    if require_fsr3 and (eng != 'fsr3' or gens != 1):
        raise ValueError('Expected live FSR3 x2')


def snapshot(path):
    run = path.read_text(errors='replace')
    fields = {}
    for key in ('elapsed_ms', 'now_tsc', 'tsc_hz', 'real_flips', 'ok', 'vo_flips', 'late_drops',
                'guard_timeouts', 'flip_retries', 'label_timeouts', 'fallbacks', 'mv_corrupt', 'gens changes'):
        values = re.findall(rf'\b{key}[= ](\d+)\b', run)
        if len(values) != 1:
            raise ValueError(f'Expected one {key} counter in {path}')
        fields[key] = int(values[0])
    counts = re.search(r'made by gens: 0:(\d+) 1:(\d+) 2:(\d+) 3:(\d+)', run)
    if not counts:
        raise ValueError(f'Missing generator histogram in {path}')
    fields.update(zip(('real only', 'x2', 'x3', 'x4'), map(int, counts.groups())))
    for engine, name in (('mvfg', 'MOTION'), ('fsr3', 'FSR3')):
        blocks = re.findall(rf'^{engine}: .*\bgenerating (\d+)\b', run, re.M)
        if len(blocks) != 1:
            raise ValueError(f'Expected one {name} generation counter in {path}')
        fields[name] = int(blocks[0])
    return fields


def window(start, end):
    a, b = snapshot(start), snapshot(end)
    d = {key: b[key] - value for key, value in a.items()}
    seconds = d['elapsed_ms'] / 1000
    if (seconds <= 0 or min(d.values()) < 0 or not d['real_flips'] or not d['now_tsc']
            or not a['tsc_hz'] or d['tsc_hz']
            or abs(d['now_tsc'] / a['tsc_hz'] - seconds) > 0.1):
        raise ValueError('Expected two advancing snapshots from the same run')
    # Matches F7c real= and total=. vo_flips is sampled separately and can
    # differ slightly with presents in flight at either end of the interval.
    real = d['real_flips']
    total = real + d['ok']
    print(f'{seconds:.3f} s: real {real/seconds:.2f} FPS, submitted {total/seconds:.2f} FPS '
          f'({real} real + {d["ok"]} generated, {d["vo_flips"]} video flips)')
    print(f'  Generation blocks recorded: FSR3 {d["FSR3"]}, MOTION {d["MOTION"]}')
    for keys in (('real only', 'x2', 'x3', 'x4', 'gens changes'),
                 ('late_drops', 'guard_timeouts', 'flip_retries', 'label_timeouts', 'fallbacks', 'mv_corrupt')):
        print('  ' + ', '.join(f'{key} {d[key]}' for key in keys))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--log', type=Path, help='local ViceFX F7c upscaler log')
    mode.add_argument('--fetch', action='store_true', help='download the release only if absent')
    mode.add_argument('--session', type=Path, help='directory with matching upscaler, status and run logs')
    mode.add_argument('--window', nargs=2, type=Path, metavar=('START', 'END'), help='two ps5-lsfg-run.txt snapshots')
    parser.add_argument('--require-fsr3', action='store_true', help='require live FSR3 x2 in --session')
    args = parser.parse_args()
    if args.require_fsr3 and not args.session:
        parser.error('--require-fsr3 needs --session')
    try:
        if args.session:
            session(args.session, args.require_fsr3)
        elif args.window:
            window(*args.window)
        elif args.log:
            with args.log.open(errors='replace') as f:
                report(f)
        else:
            if args.fetch:
                fetch(RELEASE)
            else:
                read_release(RELEASE)
            print('Verified ViceFX F7c', RELEASE)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()

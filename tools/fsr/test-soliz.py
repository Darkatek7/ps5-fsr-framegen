#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-only checks. No network, GPU, console or model needed."""
import contextlib
import io
from pathlib import Path
import struct
import tempfile
from soliz import report, fetch, session, window
from soliz_lite import constants


def reject(function, *args):
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError(f'Unexpected success: {function.__name__}')


def verify_session(tmp, record):
    log = tmp / 'ps5-fsr4-f4.txt'
    status = tmp / 'ps5-fg-status.txt'
    run = tmp / 'ps5-lsfg-run.txt'
    timings = 'F4s: FG block ms (FSR3, the last 60 s, 1700 active blocks): 5.60 avg / 4.01 min / 6.10 p95'
    sample = 'v=1 fg=1 eng=fsr3 gens=1 real=2995 total=5990 ups=fsr4 rin=1920x1080 rout=2560x1440'
    counters = ('mvfg: ON ready 1 switches 1 blocks 105 generating 101\n'
                'fsr3: off (FI+OF) ready 1 fi_ready 1 switches 0 blocks 1742 generating 1740')
    log.write_text(record + '\n' + timings)
    status.write_text(sample)
    run.write_text(counters)
    session(tmp, True)
    for bad in (sample.replace('real=', 'base='), sample.replace('total=', 'out='),
                sample.replace('gens=1', 'gens=2'), sample.replace('2560', '3840'),
                sample.replace('ups=fsr4', 'ups=fsr4full'), sample.replace('eng=fsr3', 'eng=mvfg')):
        status.write_text(bad)
        reject(session, tmp, True)
    status.write_text(sample)
    for bad in (counters.replace('fi_ready 1', 'fi_ready 0'), counters.replace('1740', '0'),
                counters + '\n' + counters):
        run.write_text(bad)
        reject(session, tmp, True)
    run.write_text(counters)
    for bad in (record, timings + '\nF4b (FSR4 fork)\n' + record,
                timings + '\n' + record + '\n' + record.replace('S3_stuq', 'P5h_q')):
        log.write_text(bad)
        reject(session, tmp, True)
    # A previous FSR3 measurement, including a nonzero counter, must not
    # override a switch back to MOTION.
    log.write_text(record + '\n' + timings + '\n' + timings.replace('FSR3', 'MOTION'))
    status.write_text(sample.replace('eng=fsr3', 'eng=mvfg'))
    session(tmp)
    reject(session, tmp, True)


def verify_window(tmp):
    first, last = tmp / 'start', tmp / 'end'
    frame = ('ok=100 elapsed_ms=4000 now_tsc 4000000 tsc_hz 1000000 real_flips 120 vo_flips 220 '
             'late_drops 0 guard_timeouts 0 flip_retries 0 label_timeouts 0 fallbacks 0 mv_corrupt 0 '
             'gens changes 1 made by gens: 0:20 1:100 2:0 3:0')
    second = ('ok=160 elapsed_ms=6000 now_tsc 6000000 tsc_hz 1000000 real_flips 180 vo_flips 340 '
              'late_drops 0 guard_timeouts 0 flip_retries 0 label_timeouts 0 fallbacks 0 mv_corrupt 0 '
              'gens changes 1 made by gens: 0:20 1:160 2:0 3:0')
    frame += '\nmvfg: ON generating 57\nfsr3: off (FI+OF) generating 43'
    second += '\nmvfg: ON generating 57\nfsr3: off (FI+OF) generating 103'
    first.write_text(frame)
    last.write_text(second)
    window(first, last)
    reject(window, last, first)
    for bad in (second.replace('6000000', '8500000'), second.replace('ok=160', 'ok=1'),
                second.replace('tsc_hz', 'unknown'), second.replace('generating 57', 'generating 0'),
                second.replace('fsr3:', 'missing:'), second + '\n' + second):
        last.write_text(bad)
        reject(window, first, last)


def check():
    cb = constants(2560, 1440, True, jitter=(0.25, -0.5), sharpness=0.70)
    assert len(cb) == 112 and struct.unpack_from('<2f', cb, 24) == (-0.25, 0.5)
    assert struct.unpack_from('<5I', cb, 64) == (2560, 1440, 1, 1920, 1080)
    assert cb[84:] == struct.pack('<2fIf3I', 1, 1, 0, 0.70, 0, 1, 0)
    assert struct.unpack_from('<I', constants(3840, 2160, False), 72) == (0,)
    quality = constants(3840, 2160, False, render=1440)
    assert struct.unpack_from('<2f', quality, 8) == (1.5, 1.5)
    assert struct.unpack_from('<2I', quality, 76) == (2560, 1440)
    record = ('15 s: chain S3_stuq (ready) render 1920x1080 output 2560x1440 | applies 430, inserted 420, '
              'skipped: not ready 10, other images 0, no room 0 | block 100 words, GPU 2.01 ms min 2.32 ms avg (400 blocks)')
    with contextlib.redirect_stdout(io.StringIO()) as result:
        four_k = record.replace('stuq', 'stu4').replace('2560x1440', '3840x2160')
        timing = ("15 s TAA: the game's TAA on the GPU 1.10 ms min 1.34 ms avg "
                  "(8 blocks: upscaler start -> block head) | upscaler start -> block end 3.66 ms avg")
        skip = ("15 s TAA skip: Game TAA under FSR4 = SKIP (experimental) | "
                "frames with the TAA's dispatches skipped 410 (820 dispatch packets), "
                "frames with our block where the TAA still ran because its words did not pass the list 10")
        report([record, timing, skip, four_k, four_k.replace('stu4', 'stu4q').replace('1920x1080', '2560x1440'),
                record.replace('stuq', 'P5h_q'), timing, skip])
        for bad in ('', record.replace('S3_stuq', 'P5h_q'), record.replace('ready', 'building'),
                    record.replace('420', '0'), record.replace('400 blocks', '0 blocks'),
                    record.replace('GPU ', 'GPU (no timestamps) '), record.replace('1920', '1280'),
                    four_k.replace('stu4', 'stu4q'), four_k.replace('1920x1080', '2560x1440')):
            try:
                report([bad])
            except ValueError:
                continue
            raise AssertionError('Accepted unconfirmed inference')
    assert result.getvalue().count('submitted 420/430') == 3
    assert result.getvalue().count('real frames only') == 1
    assert result.getvalue().count('combined 3.66 ms') == 1
    assert result.getvalue().count('skipped 410 frames, refused 10') == 1
    assert result.getvalue().count('10 applies without SOLIZ') == 3
    with contextlib.redirect_stdout(io.StringIO()) as native:
        report([record.replace('stuq', 'stun').replace('1920x1080', '2560x1440')])
    assert 'native AA  real frames only' in native.getvalue()
    with tempfile.TemporaryDirectory() as tmp:
        with contextlib.redirect_stdout(io.StringIO()) as checks:
            verify_session(Path(tmp), record)
            verify_window(Path(tmp))
        assert 'MOTION x2' in checks.getvalue() and 'FSR3 x2' in checks.getvalue()
        assert 'real 30.00 FPS, submitted 60.00 FPS' in checks.getvalue()
        assert 'FSR3 60, MOTION 0' in checks.getvalue()
        asset = Path(tmp) / 'test.elf'
        asset.write_bytes(b'wrong version')
        try:
            fetch(asset)
        except ValueError:
            assert asset.read_bytes() == b'wrong version'
        else:
            raise AssertionError('Unverified release')
    print('SOLIZ release, Lite graph, resolution, live generator and timing checks passed')


if __name__ == '__main__':
    check()

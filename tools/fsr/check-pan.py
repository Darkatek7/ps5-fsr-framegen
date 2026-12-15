#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check that a ViceFX F4s HDR freeze pair actually contains a camera pan."""
import argparse
from pathlib import Path
import tempfile
import numpy as np


def tile_order():
    # 32-bit SW_64KB_R_X, as in windystrife/ps5-vicefx native/tools/detile_frames.py.
    # Bit contributions in pixels, low coordinate bit first. Only one 128x128 tile.
    def offsets(bits):
        x = np.arange(128)
        return np.bitwise_xor.reduce([((x >> i) & 1) * mask for i, mask in enumerate(bits)])
    x = offsets([1, 2, 32, 64, 128 | 2048, 512, 256 | 8192])
    y = offsets([4, 8, 16, 64 | 1024, 128, 256, 512 | 4096])
    return (x[None, :] ^ y[:, None]).ravel()


def capture_files(directory):
    records = [dict(word.split('=', 1) for word in line.split() if '=' in word)
               for line in (directory / 'manifest.txt').read_text().splitlines() if line.strip()]
    if len(records) != 4:
        raise ValueError('Expected a complete two-image freeze capture')
    info, gen, real, done = records
    engine = info.get('gen')
    if engine not in ('FSR3', 'MOTION'):
        raise ValueError('Expected FSR3 or MOTION')
    size = 3840 * 2176 * 4
    expected = dict(set='fgfz', hdr='1', tile='64KB_R_X', w='3840', h='2160', alloc_h='2176',
                    build='F4s', shown='1', bytes=str(size))
    if not expected.items() <= info.items() or not dict(done='1', images='2', failed='0').items() <= done.items():
        raise ValueError('Need a successful, shown 4K HDR freeze pair')
    seq = int(info.get('seq', '-1'))
    paths = []
    for i, (row, kind, name) in enumerate(((gen, 'gen', f'00-{engine.lower()}-generated.raw'),
                                           (real, 'real', '01-p-real-next.raw'))):
        required = dict(img=f'{i:02}', kind=kind, file=name, gen=engine, fg='1', gens='1',
                        seq=str(seq + i), bytes=str(size))
        if seq < 0 or not required.items() <= row.items():
            raise ValueError('Expected the x2 generated frame followed by the real frame')
        path = directory / name
        if path.stat().st_size != size:
            raise ValueError(f'Bad image size in {path}')
        paths.append(path)
    return paths


def load_pair(directory):
    order = tile_order()
    frames = []
    for path in capture_files(directory):
        tiles = np.fromfile(path, dtype='<u4').reshape(17, 30, -1)
        packed = tiles[:, :, order].reshape(17, 30, 128, 128).transpose(0, 2, 1, 3).reshape(2176, 3840)
        # Green is in the middle ten bits for both red/blue channel orders.
        frames.append(((packed[:2160] >> 10) & 1023).astype(np.float32))
    return frames


def displacement(a, b, taper):
    # Phase correlation. Ignore featureless areas and ambiguous repeated peaks.
    if min(a.std(), b.std()) < 4:
        return None
    fa, fb = (np.fft.rfft2((v - v.mean()) * taper) for v in (a, b))
    cross = fb * fa.conj()
    corr = np.fft.irfft2(cross / np.maximum(abs(cross), 1e-8), s=a.shape)
    peak = np.unravel_index(corr.argmax(), corr.shape)
    strength = corr[peak]
    y, x = np.indices((7, 7)) - 3
    corr[(peak[0] + y) % len(a), (peak[1] + x) % len(a)] = 0
    if strength < max(0.035, 1.6 * corr.max()):
        return None
    dy, dx = (np.array(peak) + len(a) // 2) % len(a) - len(a) // 2
    return int(dx), int(dy)


def isolated_samples(frame):
    # A spatial diagnostic only. The actual LPZ shader also checks both
    # reprojected inputs, which are missing from a ViceFX freeze pair.
    c = frame[1:-1, 1:-1]
    sides = (frame[1:-1, 2:], frame[1:-1, :-2], frame[:-2, 1:-1], frame[2:, 1:-1])
    lo, hi = np.minimum.reduce(sides), np.maximum.reduce(sides)
    return np.count_nonzero((hi - lo < 36) & (np.maximum(c - hi, lo - c) > 80))


def test_manifests():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manifest = root / 'manifest.txt'
        for engine in ('FSR3', 'MOTION'):
            generated = f'00-{engine.lower()}-generated.raw'
            names = (generated, '01-p-real-next.raw')
            for name in names:
                with (root / name).open('wb') as f:
                    f.truncate(33423360)
            valid = (f'build=F4s set=fgfz hdr=1 w=3840 h=2160 alloc_h=2176 bytes=33423360 '
                     f'tile=64KB_R_X gen={engine} seq=42 shown=1\n'
                     f'img=00 file={generated} kind=gen fg=1 gens=1 seq=42 gen={engine} bytes=33423360\n'
                     f'img=01 file=01-p-real-next.raw kind=real fg=1 gens=1 seq=43 gen={engine} bytes=33423360\n'
                     'done=1 images=2 failed=0\n')
            manifest.write_text(valid)
            assert capture_files(root) == [root / name for name in names]
            for bad in (valid.replace('seq=43', 'seq=44'), valid.replace('shown=1', 'shown=0'),
                        valid.replace('failed=0', 'failed=1'), valid.replace('gens=1', 'gens=2'),
                        valid.replace('gen=' + engine, 'gen=UNKNOWN', 1), valid.replace('img=01', 'img=00')):
                manifest.write_text(bad)
                try:
                    capture_files(root)
                except ValueError:
                    continue
                raise AssertionError('Accepted mismatched capture metadata')


def analyse(a, b):
    # Exclude bottom HUD and centre foreground vehicle. Require spatial support
    # across multiple columns so movement of a small object cannot pass alone.
    size = 512
    taper = np.outer(np.hanning(size), np.hanning(size))
    votes = []
    for y in (128, 640, 1152):
        for col, x in enumerate(range(128, 3201, 512)):
            if y == 1152 and 2 <= col <= 4:
                continue
            shift = displacement(a[y:y+size, x:x+size], b[y:y+size, x:x+size], taper)
            if shift is not None:
                votes.append((col, *shift))
    print(f'{len(votes)}/18 regions with a distinct peak')
    for sign in (-1, 1):
        moving = [(col, dx, dy) for col, dx, dy in votes if sign * dx >= 3 and abs(dx) > abs(dy)]
        if len(moving) >= 5 and len({v[0] for v in moving}) >= 3 and len(moving) > len(votes) / 2:
            print(f'Horizontal pan supported in {len(moving)} regions, '
                  f'median generated-to-real shift {np.median([v[1] for v in moving]):+.1f} px')
            return True
    print(f'No clear horizontal pan. {sum(dx == dy == 0 for _, dx, dy in votes)} stationary peaks')
    return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        test_manifests()
        assert np.array_equal(np.sort(tile_order()), np.arange(16384))
        plain = np.full((32, 32), 300, dtype=np.float32)
        plain[8, 8], plain[12, 12], plain[16:25, 16] = 100, 500, 500
        assert isolated_samples(plain) == 2
        image = np.random.default_rng(42).integers(0, 1024, (2160, 3840), dtype=np.uint16).astype(np.float32)
        assert not analyse(image, image)
        assert analyse(image, np.roll(image, (3, -45), axis=(0, 1)))
        assert analyse(image, np.roll(image, 73, axis=1))
        patch = image.copy()
        patch[:1024, :1024] = np.roll(patch[:1024, :1024], 20, axis=1)
        assert not analyse(image, patch)
        assert not analyse(image, np.zeros_like(image))
    elif args.directory:
        try:
            gen, real = load_pair(args.directory)
            print(f'Isolated green samples: generated {isolated_samples(gen)}, next real {isolated_samples(real)}')
            if not analyse(gen, real):
                raise SystemExit(1)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    else:
        parser.error('specify a capture directory or --self-test')

#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check what FSR's "prepare luma" pass wrote on the console against the same arithmetic on the PC.

  tools/fsr/check-luma.py <folder with the /data/lpz/fsr/*.bin of one capture>

The FSR test sequence (mklsfg.py, FSRT) captures in one frame:
  img5  the game's frame as the display buffer holds it (3840x2160, format 56 = 8:8:8:8, or 50 = 2:10:10:10 in HDR)
  img4  the pass's output for that frame with constant buffer 0 (3840x2176, 8-bit unsigned): transfer function 0
  img6  the same with constant buffer 1: transfer function 2 (scRGB), minMaxLuminance = (0, 160)
img3 is the output of the copy of the pass that runs every frame, so it belongs to a later frame.

Transfer function 0:  uint(255 * Y),  Y = 0.2126 r + 0.7152 g + 0.0722 b  on the stored unorm values.
Transfer function 2:  Y of rgb / 2, then CIE L* / 100 of it:  uint(255 * 0.01 * (Y <= 216/24389 ? Y * 24389/27
                      : 116 * Y^(1/3) - 16)).
A buffer of zeros would also give the first picture, so only the second one proves that the pass reads its constants.
The GPU contracts sums into multiply-adds and has its own pow, so a value at an integer step may differ by one."""
import glob, os, sys
import numpy as np

W, H, LH = 3840, 2160, 2176
F = np.float32


def find(folder, index):
    hits = glob.glob(os.path.join(folder, 'img%d_*.bin' % index))
    if len(hits) != 1: raise SystemExit('expected one img%d_*.bin in %s, found %d' % (index, folder, len(hits)))
    return hits[0], int(hits[0].rsplit('_f', 1)[1].split('.')[0])


def luma(c): return F(0.2126) * c[0] + F(0.7152) * c[1] + F(0.0722) * c[2]


def tf0(c): return np.floor(luma(c) * F(255))


def tf2(c):
    y = luma([x / F(2) for x in c])
    lstar = np.where(y <= F(216.0 / 24389.0), y * F(24389.0 / 27.0), np.power(y, F(1.0 / 3.0)) * F(116) - F(16))
    return np.floor(lstar * F(0.01) * F(255))


def compare(folder, index, want):
    path, fmt = find(folder, index)
    got = np.fromfile(path, dtype=np.uint8).astype(np.int32)
    if got.size != W * LH: raise SystemExit('%s: %d bytes, expected %d' % (path, got.size, W * LH))
    got = got.reshape(LH, W)
    d = np.abs(got[:H] - want.astype(np.int32).reshape(H, W))
    n = W * H
    exact, near = int((d == 0).sum()), int((d <= 1).sum())
    print('%s: format %d, values %d..%d, mean %.1f' % (os.path.basename(path), fmt, got[:H].min(), got[:H].max(), got[:H].mean()))
    print('   exact %.4f%%   within 1: %.4f%%   worst %d   rows below the frame: %d..%d'
          % (100.0 * exact / n, 100.0 * near / n, int(d.max()), got[H:].min(), got[H:].max()))
    return near == n and exact > 0.99 * n, got[:H]


def main(folder):
    path, fmt = find(folder, 5)
    words = np.fromfile(path, dtype='<u4')
    if words.size != W * H: raise SystemExit('%s: %d pixels, expected %d' % (path, words.size, W * H))
    if fmt == 56:   rgb = [((words >> s) & 0xff).astype(F) / F(255) for s in (0, 8, 16)]
    elif fmt == 50: rgb = [((words >> s) & 0x3ff).astype(F) / F(1023) for s in (0, 10, 20)]
    else: raise SystemExit('input format %d is not one this check knows' % fmt)
    colours = np.unique(words).size
    print('%s: %s, %d distinct colours' % (os.path.basename(path), 'HDR 2:10:10:10' if fmt == 50 else 'SDR 8:8:8:8', colours))
    ok0, got0 = compare(folder, 4, tf0(rgb))
    ok2, got2 = compare(folder, 6, tf2(rgb))
    differ = float((got0 != got2).mean())
    print('the two outputs differ in %.2f%% of the pixels' % (100 * differ))
    if not ok0:   # a wrong channel order would show here: say so instead of only "mismatch"
        swapped = tf0(rgb[::-1]).astype(np.int32).reshape(H, W)
        print('with the channels reversed: within 1 in %.4f%%' % (100.0 * float((np.abs(got0 - swapped) <= 1).mean())))
    flat = colours < 16
    if flat: print('WARNING: the frame is almost one colour; this capture proves little. Capture a picture with detail.')
    ok = ok0 and ok2 and differ > 0.5 and not flat
    print('RESULT: ' + ('both pictures are what the PC computes; the pass read its constant buffer' if ok else
                        'inconclusive' if flat and ok0 and ok2 else 'MISMATCH'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '.'))

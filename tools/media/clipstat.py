#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""What a recording of the console's output says about frame generation, second by second.

  ffmpeg -v error -i clip.webm -an -vf scale=480:272:flags=area,format=gray -f rawvideo - | tools/media/clipstat.py

Needs numpy (the ps5fg-shaders image has it). Reads 480x272 8-bit grey frames from stdin; the upper half of the
picture is judged (the scene, not the car or the character). One line a second of the recording:

  rate    how many of the 60 recorded frames a second are new pictures. 60: the game at 30 with a generated frame in
          between. 30 with frame generation on: every flip takes two refreshes and the game runs at 15 (run 72, the
          display's flip rate back at 30 Hz behind LPZ).
  motion  mean difference between the frames two apart, in codes of 255.
  soft    sharpness of the softer half of the frames (the generated ones while the picture moves) against their
          neighbours: about 0.95 and more for an interpolated frame, 0.7 where it is a mix of the two.
  mix     how near the softer frames are to the plain mean of their neighbours, as a share of the motion: an
          interpolated frame reads like a real one (the column `real`, about 0.4 to 0.6), a blend reads far lower
          (0.2: frame generation running without the game's vectors, as in the first minute before the copy is armed).

The verdict column names what the numbers fit. It is a reading aid: decide from the columns.
"""
import sys
import numpy as np

W, H = 480, 272


def main():
    fs = []
    while True:
        b = sys.stdin.buffer.read(W * H)
        if len(b) < W * H:
            break
        fs.append(np.frombuffer(b, np.uint8).reshape(H, W)[10:150].astype(np.float32))
    n = len(fs)
    if n < 120:
        sys.exit('clipstat: fewer than 120 frames on stdin (480x272 grey expected)')
    sh = np.array([np.abs(np.diff(f, axis=1)).mean() + np.abs(np.diff(f, axis=0)).mean() for f in fs])
    step = np.array([0.0] + [np.abs(fs[i] - fs[i - 1]).mean() for i in range(1, n)])
    print('  s  rate motion  soft   mix  real  verdict')
    for s in range(0, n - 2, 60):
        idx = range(max(1, s), min(n - 1, s + 60))
        st = step[s + 1:s + 61]
        moving = st[st > 0.15]
        thr = max(0.15, 0.25 * np.median(moving)) if len(moving) else 0.15
        rate = int(round(60 * np.mean(st > thr)))
        r, q, m = [], [], []
        for i in idx:
            mi = np.abs(fs[i + 1] - fs[i - 1]).mean()
            r.append(sh[i] / (0.5 * (sh[i - 1] + sh[i + 1]) + 1e-6))
            q.append(np.abs(fs[i] - 0.5 * (fs[i - 1] + fs[i + 1])).mean() / (mi + 1e-3))
            m.append(mi)
        r, q, m = np.array(r), np.array(q), np.array(m)
        lo = r < np.median(r)
        soft, mix, real, mot = np.median(r[lo]), np.median(q[lo]), np.median(q[~lo]), np.median(m)
        if mot < 1.0:
            v = 'still'
        elif rate <= 36:
            v = '30 new frames a second: no generated frame, or the game at 15 (two refreshes a flip)'
        elif soft < 0.9 and mix < 0.6 * real:
            v = 'generated frames are a mix of their neighbours (no vectors?)'
        else:
            v = 'interpolated'
        print('%3d  %4d  %5.1f  %.2f  %.2f  %.2f  %s' % (s // 60, rate, mot, soft, mix, real, v))


if __name__ == '__main__':
    main()

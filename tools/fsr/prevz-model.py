#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the real previous frame's depth and vectors (FSR_PREVZ=1) would buy for the car's rear on the road: an
estimate on a model, not a run of FSR's kernels (stream-measure.md, "The previous frame's depth and vectors kept").

  tools/fsr/prevz-model.py

The chase camera's case, one screen column at render resolution (the car is wide; every column of it alike): the car's
rear stands nearly still on screen (rows y0..y1, sliding s render rows a frame, positive down), the road below it moves
down by V rows a frame and is nearer to the camera than the car's rear just above it (CLAUDE.md: 4.00 against 4.40 m).
The interpolated frame's texel at row y shows road where the car has gone at half time (y >= y1 + s / 2). Its previous
sample is y - V / 2 (FSR samples along the field's half vector, the road's); where the previous frame shows the car
there, taking that sample draws a copy of the car's rear on the road (the owner's "mirroring"). Counted per variant,
the rows of that band where the previous sample is taken anyway:
  stock    fi_disocclusion_mask's depth test against the reconstructed previous depth: the road is scattered along its
           vectors in front of the car, so the sample passes (as on the console: stream-measure.md, "The car's rear")
  still    FSR_STILL=1 (ffx-still.patch): the CURRENT frame's vector at the sample shorter than 0.15 of the texel's and
           more than 4 render texels different: rejects where the car covers the sample position in the current frame
  prevz    a test on the kept previous frame (prevz_keep.comp: half the render size, per 2 x 2 texels the nearest's
           vector): reject where the previous frame's vector at the sample differs from the texel's by more than
           max(4, 0.25 |V|) render texels (ps5-mvfg's velocity test, in spirit)
It also counts the rows the prevz test rejects where the sample is road (a loss: there the previous frame was right).
"""
import numpy as np


def band(V, s, y0=300, y1=500, rows=1296):
    y = np.arange(rows) + 0.5
    road_mid = y >= y1 + s / 2                         # the car has gone from there at half time
    q = y - V / 2                                      # the previous sample (the road's half vector)
    car_prev = (q >= y0 - s) & (q < y1 - s)            # the car in the previous frame: s rows higher
    ghost = road_mid & car_prev & (q >= 0)
    # stock: the road scattered along its vectors covers the sample with a depth nearer than the car's: passes
    stock = ghost
    # still: the current frame's vector at the sample (car where the car is now, road elsewhere)
    car_cur = (q >= y0) & (q < y1)
    still_rej = car_cur & (abs(s) / 2 < 0.15 * V / 2) & (abs(V - s) / 2 > 4)
    still = ghost & ~still_rej
    # prevz: the kept previous frame at half resolution; a kept texel takes the vector of its nearest render texel, and
    # the road is nearer than the car at their border, so a border texel that holds any road row says "road"
    kt = np.floor(q / 2).astype(int)
    rows_k = np.stack([2 * kt, 2 * kt + 1]) + 0.5
    car_k = ((rows_k >= y0 - s) & (rows_k < y1 - s)).all(0)          # all of its rows car: the car's vector
    v_prev = np.where(car_k, s, V)                                   # down positive, rows a frame
    prevz_rej = np.abs(v_prev - V) > max(4.0, 0.25 * V)
    prevz = ghost & ~prevz_rej
    loss = road_mid & ~car_prev & prevz_rej & (q >= 0)
    return int(ghost.sum()), int(stock.sum()), int(still.sum()), int(prevz.sum()), int(loss.sum())


print('rows of the band below the car where the previous frame\'s copy of the car is taken (one column; V and s in render rows a frame)')
print('%6s %6s | %5s | %5s %5s %5s | %s' % ('V', 's', 'band', 'stock', 'still', 'prevz', 'prevz loss'))
for V in (16, 32, 64, 128):
    for s in (-8, -4, -2, 0, 2, 4, 8):
        b = band(V, s)
        print('%6d %6d | %5d | %5d %5d %5d | %d' % ((V, s) + b))

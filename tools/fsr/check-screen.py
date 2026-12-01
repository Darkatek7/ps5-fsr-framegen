#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Looks at one capture of FSR_CAP=screen: the whole screen at every second pixel, to sort out what is wrong where.

  tools/fsr/check-screen.py [--hdr] <folder with the /data/lpz/fsr/* of one capture> <its manifest> [--png <dir>]
  tools/fsr/check-screen.py --selftest [--hdr]

The capture (tools/fsr/sequence.py, FSR_CAP=screen with FSR_HUD=layer) holds texel (2x, 2y) of the previous and the
current frame, of the generated frame as the list left it (after inpainting) and of the game's HUD layer (-22), 1920x1080
each, and the game's vectors as FSR read them, whole. In HDR (--hdr) the three frames are the display's 10-bit words; the
layer is RGBA8 bits. Colours are compared by their three colour channels (FSR's output stores alpha 1). Every position
printed is in display pixels. Elements one display pixel wide can fall between the samples.

  regions    the layer's coverage (the shader's rule, ffx-hud.patch: a channel of the layer above 0.02) in connected
             regions (8 capture pixels = 16 display pixels a cell; regions whose cells touch are one). Per region: its
             box, size, mean alpha; the share of its pixels where the output equals the current frame exactly, equals
             the previous frame exactly, or neither; and previous against current (an element that stays the same, or
             one whose content changes). The HUD variant copies the current frame: anything far from 100% is not that.
  uncovered  HUD-like content the layer does not cover: pixels at least a cell away from the coverage where previous and
             current agree within one 8-bit code (4 in 10-bit), the current frame has contrast (3x3 range of 8/255 or more: flat sky is not
             counted) and the game's vectors there move (4 display pixels a frame or more), in connected areas of 200
             capture pixels (800 display pixels) or more. Per area: box, and the share where output equals current (or
             previous). Inconclusive when under 5% of the screen moves that fast.
  trouble    per tile of an 8x6 grid, outside the coverage: the motion (median and maximum vector length, display pixels a
             frame), "far" (the share where the output is more than t from both frames, though they are within t of each
             other: something neither frame shows) and "outside" (the share where a channel of the output lies outside
             [min(prev, cur) - t, max(prev, cur) + t]); t = 16 of 255, 64 of 1023. Sorted by far, then outside. A hint
             where to look, not a verdict: motion alone puts the output outside the per-pixel range at moving edges.
  previous   only for a build with FSR_HUDPREV=1 (the manifest's hud.previous): the two HUD coverages of the captured
             frame as tools/fsr/hud_pair.comp stored them in the capture frame (hud_previous_pairs): the frame's own
             (hud_keep.comp's rule) and the one its fi_interpolate read (the kept image: the frame before's). Capture
             pixel (x, y) is display pixel (2x, 2y), the corner of kept texel (x, y): (a) the keep rule against the captured layer: where the layer's
             captured texel is HUD the kept texel must be (else "missed"); kept where it is not is allowed (one of the
             other three texels of the block), and counted; (b) "HUD only in the previous frame": kept as read, not on
             the current layer, 4 display pixels or more away from it: how many, and the shares where the output equals the
             current frame, the previous one, or neither by more than t from both while they agree. The output there
             is interpolated scene, not a copy: with motion "= current" is not expected; what would be wrong is the
             previous frame's HUD carried to p - v/2, which (b) cannot see and the PNG prevhud.png (the coverage read,
             grey, the current one white) helps to look for.
  pockets    scene between a HUD element and a screen edge, or between two elements, at fast motion (stream-measure.md, "The
             strip beside the minimap"): the pixels two capture pixels or more from the coverage where, by the game's
             vector v at the pixel, both p + v/2 (previous frame; with FSR_HUDPREV=1 the coverage read counts too) and
             p - v/2 (current frame) are off screen or on the HUD, one at least on the HUD. ffx-hud.patch rejects both frames
             there and the pixel is inpainted. Per connected area (cells of 4 capture pixels, 100 capture pixels or more):
             which samples, the frames' texture there (mean neighbour difference of the summed channels, 8-bit codes), the
             output's texture against it ("ratio"; under 0.5 "flat", not judged where the frames' texture is under 1) and the
             share where the output equals the current frame; the same ratio over all other scene pixels for comparison. A
             prediction: FSR samples with its scattered vector field, not with the vector at the pixel. pockets.png: the
             coverage white, the pockets grey.
  --png      previous, current, output (in HDR the 10-bit codes >> 2, nothing else), the coverage, |output - current|
             and |output - previous| (summed over the channels, in 8-bit codes, x 4). Game pictures: they go to the
             folder given, never into the repository.

--selftest: a synthetic screen panning at 20 display pixels a frame, with four cases: a covered HUD element that the
output copies (passes), the same with the output ghosting it (flagged), an element the layer does not cover over the
moving scene (found), and no motion at all (inconclusive); and two of FSR_HUDPREV=1's kept coverage, the element moved
between the frames: kept as hud_keep.comp keeps it (consistent, HUD only in the previous frame found) and kept one
texel off (not consistent); and two pockets: a pan of 100 display pixels a frame past a translucent panel 24 pixels
from the left edge, the strip left of it inpainted flat (found, flat) or the current frame (found, textured, = current).
Each written as a capture, read back through a manifest.
Needs numpy (the image ps5fg-shaders)."""
import importlib.util, json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_spec = importlib.util.spec_from_file_location('check_hud', os.path.join(HERE, 'check-hud.py'))
hud = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(hud)
rgb, png, hud_mask, shown, to10 = hud.rgb, hud.png, hud.hud_mask, hud.shown, hud.to10

F = np.float32
CELL = 8                                                  # capture pixels a cell (16 display pixels at step 2)
COPIED = 0.99                                             # out == cur share for "the current frame"
STATIC = 0.90                                             # prev == cur share for "stays the same"
MOVE = 4.0                                                # display pixels a frame: "the scene moves" here
MOVING = 0.05                                             # share of the screen that must move, or "inconclusive"
CONTRAST = 8                                              # 3x3 range in 8-bit codes: not flat
MIN_AREA = 200                                            # capture pixels of an uncovered static area
TILES = (8, 6)
POCKET_CELL = 4                                           # capture pixels a cell when pockets are grouped into areas
POCKET_MIN = 100                                          # capture pixels of an area that is listed
POCKET_REF = 1.0                                          # texture of the frames (8-bit codes) below which an area is not judged
POCKET_FLAT = 0.5                                         # texture ratio under which an area counts as flat


# --- helpers --------------------------------------------------------------------------------------------------------

def screen_vectors(vectors, size, display, step):
    """The game's vectors (render pixels, towards the previous frame) at every captured pixel, in display pixels."""
    w, h = size
    W, H = display
    rh, rw = vectors.shape[:2]
    xs = np.minimum(((np.arange(w) * step + 0.5) * rw / W).astype(np.int32), rw - 1)
    ys = np.minimum(((np.arange(h) * step + 0.5) * rh / H).astype(np.int32), rh - 1)
    v = vectors.astype(F)[ys[:, None], xs[None, :]]
    v = np.where(np.isfinite(v), v, 0)
    return v * F([W / rw, H / rh])


def cells(mask, cell=CELL):
    """Per cell of cell x cell pixels: does any pixel of the mask lie in it."""
    h, w = mask.shape
    ch, cw = -(-h // cell), -(-w // cell)
    m = np.zeros((ch * cell, cw * cell), bool); m[:h, :w] = mask
    return m.reshape(ch, cell, cw, cell).any((1, 3))


def label(grid):
    """Connected components (8 neighbours) of a boolean grid: (labels, count); labels 0 is background."""
    lab = np.zeros(grid.shape, np.int32)
    n = 0
    for y0, x0 in zip(*np.nonzero(grid)):
        if lab[y0, x0]: continue
        n += 1; lab[y0, x0] = n; todo = [(y0, x0)]
        while todo:
            y, x = todo.pop()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < grid.shape[0] and 0 <= xx < grid.shape[1] and grid[yy, xx] and not lab[yy, xx]:
                        lab[yy, xx] = n; todo.append((yy, xx))
    return lab, n


def grow(grid, r=1):
    g = grid.copy()
    for _ in range(r):
        h = g.copy(); h[1:] |= g[:-1]; h[:-1] |= g[1:]
        g = h.copy(); g[:, 1:] |= h[:, :-1]; g[:, :-1] |= h[:, 1:]
    return g


def pixels_of(lab, k, shape, cell=CELL):
    """The pixels of the cells labelled k."""
    return np.kron(lab == k, np.ones((cell, cell), bool))[:shape[0], :shape[1]]


def box(m, step):
    ys, xs = np.nonzero(m)
    return xs.min() * step, ys.min() * step, (xs.max() + 1) * step, (ys.max() + 1) * step


def range3(c):
    """3x3 range (max - min) of the colour channels, the largest channel's."""
    p = np.pad(c, ((1, 1), (1, 1), (0, 0)), mode='edge')
    h, w = c.shape[:2]
    win = [p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)]
    return (np.max(win, 0) - np.min(win, 0)).max(-1)


# --- the judge ------------------------------------------------------------------------------------------------------

def dilate(m, r):
    """A boolean mask grown by r pixels (a square of 2r + 1)."""
    out, pad = m.copy(), np.pad(m, r)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1): out |= pad[r + dy:r + dy + m.shape[0], r + dx:r + dx + m.shape[1]]
    return out


def judge_previous(prev, cur, out, layer, now, read, log=print, pngdir=None):
    """FSR_HUDPREV=1's two coverages of the captured frame, (h, w) bool each on the capture's grid (fichain.unpack_hud_pairs
    of hud_pair.comp's image): its own and the one its fi_interpolate read. The frames as for judge."""
    P, full = rgb(prev); C, _ = rgb(cur); O, _ = rgb(out)
    t = 16 * full / 255
    m = hud_mask(layer)
    missed = m & ~now
    r = dict(kept=float(now.mean()), read=float(read.mean()), missed=int(missed.sum()), extra=int((now & ~m).sum()))
    log('kept HUD coverage (FSR_HUDPREV=1): this frame %.2f%%, as read (the frame before) %.2f%%' % (100 * r['kept'], 100 * r['read']))
    r['keep'] = 'consistent' if not missed.any() else 'NOT consistent'
    log('  (a) the keep rule against the captured layer: %s: %d captured HUD texels not kept%s, %d kept beside the captured texel '
        '(another texel of the 2 x 2 block)' % (r['keep'], r['missed'], ' (e.g. at display %s)' % (box(missed, 2)[:2],) if missed.any() else '', r['extra']))
    only = read & ~dilate(m, 2)                           # two capture pixels (4 display pixels) from the current layer
    eq_oc, eq_op = (O == C).all(-1), (O == P).all(-1)
    dc, dp, dpc = np.abs(O - C).max(-1), np.abs(O - P).max(-1), np.abs(P - C).max(-1)
    far = (dc > t) & (dp > t) & (dpc <= t)
    n = int(only.sum())
    r['only_previous'] = dict(pixels=n * 4, out_cur=float(eq_oc[only].mean()) if n else None, out_prev=float(eq_op[only].mean()) if n else None,
                              far=float(far[only].mean()) if n else None)
    if n:
        log('  (b) HUD only in the previous frame (read, 4 display pixels or more from the current layer): %d display pixels in %s; output = current %.1f%%, '
            '= previous %.1f%%, far from both %.1f%%' % (n * 4, '%d,%d-%d,%d' % box(only, 2), 100 * r['only_previous']['out_cur'],
                                                        100 * r['only_previous']['out_prev'], 100 * r['only_previous']['far']))
    else:
        log('  (b) HUD only in the previous frame: none (the HUD did not move away from where it is now)')
    if pngdir:
        os.makedirs(pngdir, exist_ok=True)
        png(os.path.join(pngdir, 'prevhud.png'), np.where(m, 255, np.where(read, 128, 0)).astype(np.uint8))
    return r


def gradient(c, m):
    """Mean |difference| of the summed colour channels between horizontal and vertical neighbours that both lie in m:
    how much texture the picture has there."""
    s = c.sum(-1).astype(F)
    gx, mx = np.abs(s[:, 1:] - s[:, :-1]), m[:, 1:] & m[:, :-1]
    gy, my = np.abs(s[1:] - s[:-1]), m[1:] & m[:-1]
    n = int(mx.sum() + my.sum())
    return float((gx[mx].sum() + gy[my].sum()) / n) if n else 0.0


def pockets(m, vec, read=None):
    """Scene pixels (two capture pixels or more from the coverage m) where fi_interpolate, by the game's vector v at the
    pixel, finds both frames' samples gone: the previous frame's at p + v/2 and the current frame's at p - v/2 each off
    screen or on the HUD (the previous one also on read, the coverage it read with FSR_HUDPREV=1), and at least one of them
    on the HUD. ffx-hud.patch then rejects both frames and the pixel is inpainted. vec: capture pixels a frame. Returns
    the mask and, per pixel, which (previous off screen, previous on HUD, current off screen, current on HUD)."""
    h, w = m.shape
    ys, xs = np.mgrid[0:h, 0:w].astype(F)
    def lost(sx, sy, cov):
        xi, yi = np.floor(sx).astype(np.int64), np.floor(sy).astype(np.int64)
        off = (xi < 0) | (yi < 0) | (xi >= w) | (yi >= h)
        on = np.zeros_like(off)
        on[~off] = cov[yi[~off], xi[~off]]
        return off, on
    p_off, p_hud = lost(xs + vec[..., 0] / 2, ys + vec[..., 1] / 2, m if read is None else m | read)
    c_off, c_hud = lost(xs - vec[..., 0] / 2, ys - vec[..., 1] / 2, m)
    pk = (p_off | p_hud) & (c_off | c_hud) & (p_hud | c_hud) & ~dilate(m, 2)
    return pk, (p_off, p_hud, c_off, c_hud)


def judge_pockets(prev, cur, out, layer, vec, step=2, read=None, log=print, pngdir=None):
    """The scene between a HUD element and a screen edge (or another element) at fast motion: tools/fsr/stream-measure.md,
    "The strip beside the minimap". pockets() predicts the pixels from the game's vectors; per area of them, how much
    texture the output has against the two frames there (flat = inpainted), and how much of it is the current frame."""
    P, full = rgb(prev); C, _ = rgb(cur); O, _ = rgb(out)
    k8 = full / 255
    m = hud_mask(layer)
    pk, (p_off, p_hud, c_off, c_hud) = pockets(m, vec / step, read)
    ctrl = ~dilate(m, 2) & ~dilate(pk, 4)
    ref = lambda a: (gradient(P, a) + gradient(C, a)) / 2
    rc = ref(ctrl)
    r = dict(pixels=int(pk.sum()) * step * step, control=gradient(O, ctrl) / rc if rc else None, areas=[])
    eq_oc = (O == C).all(-1)
    lab, n = label(cells(pk, POCKET_CELL))
    for k in range(1, n + 1):
        px = pixels_of(lab, k, pk.shape, POCKET_CELL) & pk
        cnt = int(px.sum())
        if cnt < POCKET_MIN: continue
        g = ref(px)
        kind = '%s off + %s on the HUD' % (('previous', 'current') if p_off[px].mean() >= c_off[px].mean() else ('current', 'previous'))
        if p_off[px].mean() < 0.5 and c_off[px].mean() < 0.5: kind = 'both on the HUD'
        ratio = gradient(O, px) / g if g >= POCKET_REF * k8 else None
        r['areas'].append(dict(box=box(px, step), pixels=cnt * step * step, kind=kind, reference=g / k8, ratio=ratio,
                               out_cur=float(eq_oc[px].mean()),
                               verdict='too little texture to judge' if ratio is None else 'flat' if ratio < POCKET_FLAT else 'textured'))
    r['areas'].sort(key=lambda d: -d['pixels'])
    allg = ref(pk) if pk.any() else 0
    r['ratio'] = gradient(O, pk) / allg if allg >= POCKET_REF * k8 else None
    r['out_cur'] = float(eq_oc[pk].mean()) if pk.any() else None
    if not pk.any():
        log('pockets: none (no scene pixel has both frames\' samples off screen or on the HUD by the game\'s vectors)')
        return r
    log('pockets (scene where both frames\' samples p +- v/2 are off screen or on the HUD, one at least on the HUD: inpainted by '
        'ffx-hud.patch): %d display pixels; texture of the output against the frames (1 = as much): %s there, %.2f elsewhere; output = '
        'current %.1f%%' % (r['pixels'], '%.2f' % r['ratio'] if r['ratio'] is not None else 'n/a', r['control'] or 0, 100 * r['out_cur']))
    log('  %-24s %8s  %-34s %9s %7s %8s  %s' % ('box x0,y0-x1,y1', 'pixels', 'samples', 'texture', 'ratio', 'out=cur', 'verdict'))
    for d in r['areas'][:20]:
        log('  %-24s %8d  %-34s %9.1f %7s %7.1f%%  %s' % ('%d,%d-%d,%d' % d['box'], d['pixels'], d['kind'], d['reference'],
            '%.2f' % d['ratio'] if d['ratio'] is not None else '-', 100 * d['out_cur'], d['verdict']))
    if len(r['areas']) > 20: log('  ... %d more' % (len(r['areas']) - 20))
    if pngdir:
        os.makedirs(pngdir, exist_ok=True)
        png(os.path.join(pngdir, 'pockets.png'), np.where(m, 255, np.where(pk, 128, 0)).astype(np.uint8))
    return r


def judge(prev, cur, out, layer, vec, step=2, log=print, pngdir=None, tiles_shown=None):
    """prev, cur, out: the captured frames (RGBA8 or 10-bit words); layer: RGBA8 (h, w, 4); vec: (h, w, 2) display pixels
    a frame at each captured pixel. Returns a dict: regions, uncovered, moving, trouble."""
    P, full = rgb(prev); C, _ = rgb(cur); O, _ = rgb(out)
    h, w = P.shape[:2]
    k8 = full / 255
    m = hud_mask(layer)
    eq_oc = (O == C).all(-1); eq_op = (O == P).all(-1); eq_pc = (P == C).all(-1)
    speed = np.hypot(vec[..., 0], vec[..., 1])
    r = dict(regions=[], uncovered=[])
    log('coverage: %.2f%% of the screen; motion: median %.1f, max %.1f display pixels a frame, %.1f%% of the screen at %g or more'
        % (100 * m.mean(), np.median(speed), speed.max(), 100 * (speed >= MOVE).mean(), MOVE))
    # regions of the coverage
    cm = cells(m)
    lab, n = label(cm)
    rows = []
    for k in range(1, n + 1):
        px = pixels_of(lab, k, m.shape) & m
        cnt = int(px.sum())
        if cnt < 8: continue
        rows.append(dict(box=box(px, step), pixels=cnt * step * step, alpha=float(layer[..., 3][px].mean()),
                         out_cur=float(eq_oc[px].mean()), out_prev=float(eq_op[px].mean()),
                         neither=float((~eq_oc & ~eq_op)[px].mean()), prev_cur=float(eq_pc[px].mean())))
    rows.sort(key=lambda d: -d['pixels'])
    for d in rows:
        d['verdict'] = 'the current frame' if d['out_cur'] >= COPIED else 'NOT the current frame'
        d['content'] = 'stays the same' if d['prev_cur'] >= STATIC else 'changes'
    r['regions'] = rows
    log('covered regions: %d (merged at %d display pixels; regions under 8 captured pixels left out)' % (len(rows), CELL * step))
    if rows:
        log('  %-24s %9s %6s  %8s %8s %8s  %8s  %s' % ('box x0,y0-x1,y1', 'pixels', 'alpha', 'out=cur', 'out=prev', 'neither', 'prev=cur', 'verdict'))
    for d in rows[:40]:
        log('  %-24s %9d %6.1f  %7.2f%% %7.2f%% %7.2f%%  %7.2f%%  %s (content %s)'
            % ('%d,%d-%d,%d' % d['box'], d['pixels'], d['alpha'], 100 * d['out_cur'], 100 * d['out_prev'], 100 * d['neither'],
               100 * d['prev_cur'], d['verdict'], d['content']))
    if len(rows) > 40: log('  ... %d more' % (len(rows) - 40))
    # uncovered HUD-like content
    moving = (speed >= MOVE).mean()
    r['moving'] = float(moving)
    far_from_hud = ~grow(cm).repeat(CELL, 0).repeat(CELL, 1)[:h, :w]      # a cell or more away from the coverage
    still = np.abs(P - C).max(-1) <= max(1, round(k8))
    textured = range3(C) >= CONTRAST * k8
    cand = still & textured & (speed >= MOVE) & far_from_hud
    if moving < MOVING:
        r['uncovered'] = None
        log('uncovered: inconclusive: %.1f%% of the screen moves %g display pixels a frame or more (needs %g%%)' % (100 * moving, MOVE, 100 * MOVING))
    else:
        ch, cw = -(-h // CELL), -(-w // CELL)
        cp = np.zeros((ch * CELL, cw * CELL), bool); cp[:h, :w] = cand
        cnt_cell = cp.reshape(ch, CELL, cw, CELL).sum((1, 3))        # cells with an eighth or more of their pixels
        lab2, n2 = label(cnt_cell >= CELL * CELL // 8)
        areas = []
        for k in range(1, n2 + 1):
            px = pixels_of(lab2, k, m.shape) & cand
            cnt = int(px.sum())
            if cnt < MIN_AREA: continue
            areas.append(dict(box=box(px, step), pixels=cnt * step * step, out_cur=float(eq_oc[px].mean()), out_prev=float(eq_op[px].mean()),
                              speed=float(np.median(speed[px]))))
        areas.sort(key=lambda d: -d['pixels'])
        r['uncovered'] = areas
        log('uncovered: %d area(s) where the frames stay the same (within one 8-bit code), with contrast, although the game\'s vectors move '
            '(%d captured pixels or more; flat areas not counted)' % (len(areas), MIN_AREA))
        for d in areas[:20]:
            log('  %-24s %9d display pixels, vectors %.0f px a frame, output = current %.1f%%, = previous %.1f%%'
                % ('%d,%d-%d,%d' % d['box'], d['pixels'], d['speed'], 100 * d['out_cur'], 100 * d['out_prev']))
    # trouble map
    t = 16 * k8
    dc = np.abs(O - C).max(-1); dp = np.abs(O - P).max(-1); dpc = np.abs(P - C).max(-1)
    far = (dc > t) & (dp > t) & (dpc <= t)
    outside = ((O < np.minimum(P, C) - t) | (O > np.maximum(P, C) + t)).any(-1)
    scene = far_from_hud
    tiles = []
    tw, th = -(-w // TILES[0]), -(-h // TILES[1])
    for ty in range(TILES[1]):
        for tx in range(TILES[0]):
            sl = (slice(ty * th, (ty + 1) * th), slice(tx * tw, (tx + 1) * tw))
            s = scene[sl]
            if s.sum() == 0: continue
            sp = speed[sl][s]
            tiles.append(dict(tile=(tx, ty), box=(tx * tw * step, ty * th * step, min(w, (tx + 1) * tw) * step, min(h, (ty + 1) * th) * step),
                              median=float(np.median(sp)), max=float(sp.max()), far=float(far[sl][s].mean()), outside=float(outside[sl][s].mean())))
    tiles.sort(key=lambda d: (-d['far'], -d['outside']))
    r['trouble'] = tiles
    log('trouble map (a hint, not a verdict: motion alone puts the output outside the range at moving edges), t = %d of %d, the HUD\'s cells left out:' % (t, full))
    log('  %-6s %-24s %8s %8s %8s %8s' % ('tile', 'box', 'median', 'max', 'far', 'outside'))
    for d in tiles[:tiles_shown]:
        log('  %-6s %-24s %8.1f %8.1f %7.2f%% %7.2f%%' % ('%d,%d' % d['tile'], '%d,%d-%d,%d' % d['box'], d['median'], d['max'], 100 * d['far'], 100 * d['outside']))
    if pngdir:
        os.makedirs(pngdir, exist_ok=True)
        for nm, c in (('previous', P), ('current', C), ('output', O)):
            png(os.path.join(pngdir, nm + '.png'), shown(c, full))
        png(os.path.join(pngdir, 'coverage.png'), m.astype(np.uint8) * 255)
        png(os.path.join(pngdir, 'diff_cur.png'), np.abs(O - C).sum(-1) / k8 * 4)
        png(os.path.join(pngdir, 'diff_prev.png'), np.abs(O - P).sum(-1) / k8 * 4)
        log('PNGs in %s' % pngdir)
    return r


# --- a capture --------------------------------------------------------------------------------------------------------

def load(folder, manifest, hdr):
    import ref
    M = json.load(open(manifest))
    if M.get('seq') != 'fg' or M.get('capture') != 'screen':
        raise SystemExit('%s is no manifest of a build with FSR_CAP=screen' % manifest)
    E = {e['name']: e for e in M['images']}
    out = {}
    for n in ('previous', 'current', 'output', 'hud_layer'):
        i = ref.console(folder, E[n])
        if n != 'hud_layer':
            if i.fmt == 'rgb10a2' and not hdr: raise SystemExit('%s is 10-bit: an HDR capture; check it with --hdr' % n)
            if i.fmt == 'rgba8' and hdr: raise SystemExit('%s is 8-bit: an SDR capture, but --hdr was given' % n)
        else: assert i.fmt == 'rgba8', i.fmt
        out[n] = i.levels[0]
    if 'hud_previous_pairs' in E:                         # FSR_HUDPREV=1 (absent in other builds)
        import fichain
        out['hud_now'], out['hud_read'] = fichain.unpack_hud_pairs(ref.console(folder, E['hud_previous_pairs']).data, M['hud']['previous']['size'][0])
    v = ref.console(folder, E['game_vectors']).levels[0]
    out['vectors'] = np.ascontiguousarray(v).view('<f2').reshape(E['game_vectors']['h'], E['game_vectors']['w'], 2)
    return M, E, out


def check(folder, manifest, hdr, pngdir, log=print, tiles_shown=None):
    M, E, c = load(folder, manifest, hdr)
    step = E['current']['step']
    h, w = c['current'].shape[:2]
    log('capture %s: %dx%d, display pixel (%d x, %d y) of %dx%d%s' % (folder, w, h, step, step, M['width'], M['height'], ', HDR' if hdr else ''))
    vec = screen_vectors(c['vectors'], (w, h), (M['width'], M['height']), step)
    r = judge(c['previous'], c['current'], c['output'], c['hud_layer'], vec, step=step, log=log, pngdir=pngdir, tiles_shown=tiles_shown)
    if 'hud_now' in c: assert step == 2 and c['hud_now'].shape == (h, w), (step, c['hud_now'].shape)
    r['pockets'] = judge_pockets(c['previous'], c['current'], c['output'], c['hud_layer'], vec, step=step, read=c.get('hud_read'),
                                 log=log, pngdir=pngdir)
    if M.get('hud', {}).get('fallback'):
        log('  FSR_HUDFALL=1 (ffx-hudfall.patch): where one frame\'s sample is on the HUD and the other\'s off screen or on the HUD too, '
            'the output is the current frame: expect out=cur near 100% in every area above ("previous off", "current off", "both on '
            'the HUD") and none flat; the prediction uses the game\'s vector at the pixel, FSR its scattered field, so not exactly 100%')
    if 'hud_now' in c:
        assert step == 2 and c['hud_now'].shape == (h, w), (step, c['hud_now'].shape)   # kept texel (x, y) = capture pixel (x, y)
        r['previous'] = judge_previous(c['previous'], c['current'], c['output'], c['hud_layer'], c['hud_now'], c['hud_read'], log=log, pngdir=pngdir)
    return r


# --- self-test --------------------------------------------------------------------------------------------------------

def selftest(hdr):
    import tempfile
    rng = np.random.default_rng(7)
    W, H, RW, RH, step = 1920, 1080, 1152, 648, 2              # a smaller display: the capture is 960x540
    w, h = W // step, H // step
    sh = 10                                                    # capture pixels a frame: 20 display pixels
    canvas = np.repeat(np.repeat(rng.integers(0, 256, (h // 4 + 1, (w + 2 * sh) // 4 + 1, 4), np.uint8), 4, 0), 4, 1)[:h, :w + 2 * sh]
    canvas[..., 3] = 255
    prev, cur, mid = canvas[:, 0:w].copy(), canvas[:, sh:sh + w].copy(), canvas[:, sh // 2:sh // 2 + w].copy()   # cur(p) = prev(p + v)
    def element(a, x0, y0, colour):                            # a text-like static pattern: glyph blocks with strokes
        for i in range(6):
            g = a[y0 + (i % 2) * 6:y0 + (i % 2) * 6 + 10, x0 + i * 12:x0 + i * 12 + 8, :3]
            g[:] = colour; g[1::3, 1:-1] = 30
    def lay(x0, y0):
        L = np.zeros((h, w, 4), np.uint8); element(L, x0, y0, (240, 240, 240)); L[..., 3] = np.where(L[..., :3].max(-1) > 0, 255, 0); return L
    def scene(x0, y0, base):
        a = base.copy(); element(a, x0, y0, (240, 240, 240)); return a
    HX, HY = 700, 40                                           # the covered element
    UX, UY = 120, 400                                          # the uncovered one
    mv_move = np.broadcast_to(F([2 * sh * RW / W, 0]), (RH, RW, 2))
    cases = []
    # 1: covered, output copies it
    p, c = scene(HX, HY, prev), scene(HX, HY, cur)
    o = mid.copy(); o[lay(HX, HY)[..., 3] > 0] = c[lay(HX, HY)[..., 3] > 0]
    cases.append(('covered, copied', p, c, o, lay(HX, HY), mv_move, lambda r: r['regions'] and r['regions'][0]['verdict'] == 'the current frame' and r['uncovered'] == []))
    # 2: covered, output ghosted: the element drawn half-way (the stock pass) instead of copied
    o2 = mid.copy(); element(o2, HX + sh // 2, HY, (240, 240, 240))
    cases.append(('covered, ghosted', p, c, o2, lay(HX, HY), mv_move, lambda r: r['regions'] and r['regions'][0]['verdict'] == 'NOT the current frame'))
    # 3: an uncovered static element over the moving scene (no layer at all)
    p3, c3 = scene(UX, UY, prev), scene(UX, UY, cur)
    o3 = mid.copy(); element(o3, UX, UY, (240, 240, 240))
    def found(r):
        u = r['uncovered'] or []
        return not r['regions'] and len(u) == 1 and u[0]['box'][0] <= UX * step + 4 and u[0]['box'][2] >= (UX + 70) * step - 4 and u[0]['out_cur'] > 0.99
    cases.append(('uncovered static element', p3, c3, o3, np.zeros((h, w, 4), np.uint8), mv_move, found))
    # 4: no motion
    cases.append(('no motion', c, c, c, lay(HX, HY), np.zeros((RH, RW, 2), F), lambda r: r['uncovered'] is None))
    # 5, 6: FSR_HUDPREV=1, the element 8 capture pixels lower in the previous frame; the output copies the current layer
    pm = scene(HX, HY + 8, prev)
    om = mid.copy(); om[lay(HX, HY)[..., 3] > 0] = c[lay(HX, HY)[..., 3] > 0]
    def kept(now, read):                                       # hud_pair.comp's bytes
        b = np.zeros((h, -(-w // 4) * 4), np.uint8); b[:, :w] = now.astype(np.uint8) | (read.astype(np.uint8) << 1)
        return (b.reshape(h, -1, 4) << np.array([0, 2, 4, 6], np.uint8)).sum(-1).astype(np.uint8)
    good_k = kept(hud_mask(lay(HX, HY)), hud_mask(lay(HX, HY + 8)))
    cases.append(('kept coverage, moved element', pm, c, om, lay(HX, HY), mv_move,
                  lambda r: r['previous']['keep'] == 'consistent' and r['previous']['only_previous']['pixels'] > 0, good_k))
    cases.append(('kept coverage one texel off', pm, c, om, lay(HX, HY), mv_move,
                  lambda r: r['previous']['keep'] == 'NOT consistent', kept(hud_mask(lay(HX + 1, HY)), hud_mask(lay(HX, HY + 8)))))
    # 7, 8: a fast pan (100 display pixels a frame) past a translucent panel 24 display pixels from the left edge: the strip
    # left of it has the previous frame's sample on the panel and the current one's off screen. Inpainted flat (stock
    # ffx-hud.patch) it is a flat pocket; as the current frame (FSR_HUDFALL=1) a textured one
    sf = 50
    fast = np.repeat(np.repeat(rng.integers(0, 256, (h // 2 + 1, (w + 2 * sf) // 2 + 1, 4), np.uint8), 2, 0), 2, 1)[:h, :w + 2 * sf]
    fast[..., 3] = 255
    fp, fc, fm = fast[:, 0:w].copy(), fast[:, sf:sf + w].copy(), fast[:, sf // 2:sf // 2 + w].copy()
    LP = np.zeros((h, w, 4), np.uint8); LP[300:400, 12:160] = (30, 60, 40, 160)
    panel = LP[..., 3] > 0
    for a in (fp, fc, fm): a[panel, :3] = np.rint(a[panel, :3] * (95 / 255) + LP[panel, :3] * (160 / 255)).astype(np.uint8)
    mv_fast = np.broadcast_to(F([2 * sf * RW / W, 0]), (RH, RW, 2))
    strip = np.zeros((h, w), bool); strip[300:400, 0:12] = True
    of = fm.copy(); of[panel] = fc[panel]; of[strip, :3] = fm[strip, :3].reshape(-1, 3).mean(0).astype(np.uint8)
    oc = of.copy(); oc[strip] = fc[strip]
    def pocket_is(verdict, cur_share):
        def ok(r):
            a = r['pockets']['areas']
            return len(a) >= 1 and a[0]['box'][0] == 0 and a[0]['box'][1] <= 300 * step + 8 and a[0]['box'][3] >= 400 * step - 8 \
                and a[0]['kind'] == 'current off + previous on the HUD' and a[0]['verdict'] == verdict and a[0]['out_cur'] >= cur_share
        return ok
    cases.append(('pocket left of a panel, inpainted', fp, fc, of, LP, mv_fast, pocket_is('flat', 0)))
    cases.append(('pocket left of a panel, the current frame', fp, fc, oc, LP, mv_fast, pocket_is('textured', 0.99)))
    bad = 0
    for name, p_, c_, o_, l_, mv, ok, *k_ in cases:
        with tempfile.TemporaryDirectory() as tmp:
            imgs = []
            def put(nm, a, fmt, **more):
                a = np.ascontiguousarray(a)
                hh, ww = a.shape[:2]
                imgs.append(dict(index=len(imgs) + 3, name=nm, w=ww, h=hh, stored_w=ww, stored_h=hh, fmt=56, **more))
                a.tofile(os.path.join(tmp, 'img%d_%dx%d_f%d.bin' % (imgs[-1]['index'], ww, hh, fmt)))
            put('game_vectors', np.ascontiguousarray(mv.astype(np.float16)).view(np.uint8).reshape(RH, RW, 4), 56, kind='raw_mv')
            for nm, a in (('previous', p_), ('current', c_), ('output', o_)):
                put(nm, to10(a) if hdr else a, 50 if hdr else 56, x=0, y=0, step=step, kind='frame')
            put('hud_layer', l_, 56, x=0, y=0, step=step, kind='rgba8')
            if k_: put('hud_previous_pairs', k_[0], 5, x=0, y=0, step=2, kind='hud_pairs')
            man = os.path.join(tmp, 'manifest.json')
            json.dump(dict(seq='fg', capture='screen', width=W, height=H, images=imgs, hud=dict(previous=dict(size=[w, h]))), open(man, 'w'))
            print('%s:' % name)
            pd = os.path.join(tmp, 'png') if not bad and name == cases[0][0] else None    # the PNGs once
            r = check(tmp, man, hdr, pd, log=lambda s: print('  ' + s), tiles_shown=3)
            good = bool(ok(r)) and (pd is None or len(os.listdir(pd)) in (6, 7))   # pockets.png only where there are pockets
            print('  %s' % ('ok' if good else 'FAIL'))
            bad += not good
    print('self-test %s' % ('passed' if not bad else 'FAILED (%d cases)' % bad))
    return 1 if bad else 0


if __name__ == '__main__':
    a = sys.argv[1:]
    hdr = '--hdr' in a; a = [x for x in a if x != '--hdr']
    if a[:1] == ['--selftest']: sys.exit(selftest(hdr))
    pngdir = None
    if '--png' in a:
        i = a.index('--png'); pngdir = a[i + 1]; del a[i:i + 2]
    if len(a) != 2: raise SystemExit(__doc__)
    check(a[0], a[1], hdr, pngdir)

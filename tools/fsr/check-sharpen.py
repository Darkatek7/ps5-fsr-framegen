#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the two image correction passes on lavapipe after building hc. Optional: --captures out/keep/cap
uses the run60 sampled HDR outputs and HUD layers, plus run62's full-size SDR input frames.
"""
import argparse
from pathlib import Path
import numpy as np
from ref import Buf, Img, run, FSR_DIR


def cd(x, y):
    return (x + y - 1) // y


def mask(layer, previous):
    h, w = layer.shape[:2]
    base, pitch = 7, cd(w, 128)
    coarse = Buf(bytes(4 * (base + pitch * cd(h, 8))))
    run('hud_coarse_batch', (pitch, cd(h, 8), 1),
        dict(hud_layer=Img('rgba8', layer), hud_prev=Img('r8', previous), rw_coarse=coarse),
        [w, h, base, pitch, cd(w, 8), cd(h, 8)])
    return coarse


def channels(frame):
    if frame.ndim == 3:
        return frame.astype(np.int16)
    return np.stack([(frame >> n) & 1023 for n in (0, 10, 20, 30)], axis=-1).astype(np.int16)


def check(frame, opts, coarse=None, pair=None, motion=None, layer=None):
    hdr = frame.ndim == 2
    h, w = frame.shape[:2]
    groups = (cd(w, 8), cd(h, 8), 1)
    ui = Buf(np.array([0, 0, hdr, opts], '<u4').tobytes())
    src = Img('rgb10a2' if hdr else 'rgba8', frame.copy())
    scratch = Img('r8ui', np.full((h, w), 207, dtype=np.uint8))
    if coarse is None:
        coarse = Buf(bytes(4 * (7 + cd(w, 128) * cd(h, 8))))
    if pair is None:
        pair = (np.zeros_like(frame), frame)
    prev, cur = (Img(src.fmt, x) for x in pair)
    if motion is None:
        motion = (np.zeros((1, 1), np.uint32), np.zeros((1, 1), np.uint32), np.zeros((1, 1, 2), np.uint8))
    if layer is None: layer = np.zeros((h, w, 4), np.uint8)
    fx, fy, visibility = motion
    rh, rw = fx.shape
    run('sharpen', groups, dict(ui=ui, src=src, rw_correction=scratch, coarse=coarse,
                                prev_color=prev, cur_color=cur, field_x=Img('r32ui', fx),
                                field_y=Img('r32ui', fy), visibility=Img('rg8', visibility), hud_layer=Img('rgba8', layer)),
        [w, h, 7, cd(w, 128), rw, rh])
    assert np.array_equal(src.data, frame)
    assert np.array_equal(prev.data, pair[0]) and np.array_equal(cur.data, pair[1])
    run('sharp_apply_hdr_ref' if hdr else 'sharp_apply', groups,
        dict(ui=ui, correction=scratch, rw_output=src), [w, h])
    if not opts & (3 | 448 | 512):
        assert np.all(scratch.data == 207) and np.array_equal(src.data, frame)
        return
    limit = 2 * (1 + (opts >> 4 & 3)) if hdr else 6
    if opts & 448:
        limit = 20 if hdr else 10
    correction = scratch.data.astype(np.int16) - 128
    assert np.max(np.abs(correction)) <= limit
    original = channels(frame)
    diff = channels(src.data) - original
    assert not diff[..., 3].any()
    if opts & (8 | 448):
        assert not correction[layer[..., 3] != 0].any()
    if opts & 1028 == 1028 and not opts & 448:
        assert np.max(np.abs(correction)) <= (2 if hdr else 1)
    rgb = original[..., :3]
    shift = np.clip(correction, -rgb.min(axis=-1), (1023 if hdr else 255) - rgb.max(axis=-1))
    assert np.all(diff[..., :3] == shift[..., None])
    if opts & 448:
        return shift  # Repair uses the reprojected source range, not the generated local bounds.
    # Measure in source codes, independently of the shader's normalized arithmetic.
    l = rgb.astype(np.float32) @ np.array([.2126, .7152, .0722], np.float32)
    padded = np.pad(l, 1, mode='edge')
    taps = (l, padded[2:, 1:-1], padded[:-2, 1:-1], padded[1:-1, 2:], padded[1:-1, :-2])
    assert np.all(l + shift <= np.maximum.reduce(taps) + .001)
    assert np.all(l + shift >= np.minimum.reduce(taps) - .001)
    return shift


def synthetic():
    rng = np.random.default_rng(16)
    h, w = 35, 155   # Partial workgroups, crossing a 16-cell word boundary.
    hud = np.zeros((h, w, 4), np.uint8)
    hud[15, 127, 3] = 255
    prev = np.zeros((cd(h, 2), cd(w, 2)), np.uint8)
    prev[11, 3] = 255
    coarse = mask(hud, prev)
    for hdr in (False, True):
        raw = rng.integers(65, 155, (h, w, 4), dtype=np.uint32)
        frame = ((raw[..., 0] << 2) | (raw[..., 1] << 12) | (raw[..., 2] << 22) |
                 ((raw[..., 3] & 3) << 30)) if hdr else raw.astype(np.uint8)
        check(frame, 28, coarse)
        low, med, high = [np.abs(check(frame, 16 | level)) for level in (1, 2, 3)]
        assert np.all(low <= med) and np.all(med <= high) and 0 < low.sum() < med.sum() < high.sum()
        protected = check(frame, 16 | 8 | 3, coarse)
        for y, x in [(8, 120), (16, 0)]:
            assert high[y:y+8, x:x+8].any() and not protected[y:y+8, x:x+8].any()
            assert not protected[y:y+8, x+8].any() and not protected[y+8, x:x+8].any()
        assert protected[:, 32:96].any()
        adaptive = np.abs(check(frame, 16 | 4 | 3))
        assert np.all(adaptive <= high) and 0 < adaptive.sum() < high.sum()
        # Rapid midpoint travel reduces adaptive detail even without repairs.
        fx = np.array([[(1 << 21) | int(np.float16(42 / w).view(np.uint16))]], np.uint32)
        field = fx, np.zeros_like(fx), np.full((1, 1, 2), 255, np.uint8)
        pan = np.abs(check(frame, 23, motion=field))
        assert np.all(pan <= adaptive) and pan.sum() < adaptive.sum()
        # Adaptive mode should never introduce a difference in a static frame.
        assert not check(frame, 23, pair=(frame, frame)).any()
        assert np.array_equal(high, np.abs(check(frame, 19, pair=(frame, frame))))
        if hdr:
            sums = [np.abs(check(frame, 3 | (i << 4))).sum() for i in range(4)]
            assert all(a < b for a, b in zip(sums, sums[1:]))
        else:
            assert np.array_equal(high, np.abs(check(frame, 3)))
    # Same texture near peak code and in the midtones. Keep the two source
    # codes close to isolate exposure from the transient guard.
    tex = rng.integers(0, 48, (32, 64), dtype=np.uint32)
    def gray(v):
        return v | (v << 10) | (v << 20) | (3 << 30)
    for offset in (400, 925):
        image = gray(tex + offset)
        pair = gray(tex + offset - 30), gray(tex + offset + 30)
        change = np.abs(check(image, 55, pair=pair))
        assert bool(change.any()) == (offset == 400)
    # Same min, max and four-neighbour sum. Only the first patch has
    # a thin ridge with both vertical neighbours below its center.
    stripes = np.full((8, 12, 4), 110, np.uint8)
    for x in (3, 8):
        stripes[4, x-1] = 120
        stripes[4, x+1] = 90
    stripes[3, 3] = stripes[5, 3] = 100
    stripes[3, 8] = 90
    pair = stripes - 10, stripes + 10
    plain = check(stripes, 3, pair=pair)
    adaptive = check(stripes, 7, pair=pair)
    assert plain[4, 3] == plain[4, 8] and 0 < adaptive[4, 3] < adaptive[4, 8]
    # Ultra should keep some detail while rejecting a static picture and
    # fine translucent overlays below the coarse mask's six-code threshold.
    for image, sources in [(stripes, pair), (gray(tex + 400), (gray(tex + 370), gray(tex + 430)))]:
        opts = 1024 | 61
        lite = check(image, opts, pair=sources)
        assert lite.any() and np.abs(lite).max() <= (1 if image.ndim == 3 else 2)
        assert not check(image, opts, pair=(image, image)).any()
        overlay = np.zeros((*image.shape[:2], 4), np.uint8)
        overlay[..., 3] = 2
        assert not check(image, opts, pair=sources, layer=overlay).any()
    # Flat patches, a hard step and an isolated bright pixel must not ring.
    hard = np.full((31, 37, 4), 71, np.uint8)
    hard[:, 18:] = 199
    hard[8, 8] = 140
    assert not check(hard, 3).any()
    grain = rng.integers(113, 120, (32, 32, 1), dtype=np.uint8).repeat(4, axis=-1)
    assert check(grain, 3).any() and not check(grain, 7).any()
    print('SDR/HDR, rapid pans, exposure, thin lines, stable pixels, levels, alpha, grain, edges and HUD OK')


def temporal():
    # A generated detail already outside both originals must not pulse
    # harder every other frame. Exercise dark and bright excursions and
    # also ensure genuine resolved detail can still be sharpened.
    rng = np.random.default_rng(907)
    luma = rng.integers(80, 146, (43, 62), dtype=np.int32)
    for hdr in (False, True):
        def pack(y):
            if hdr:
                v = y.astype(np.uint32) * 4
                return v | (v << 10) | (v << 20) | (3 << 30)
            return np.repeat(y.astype(np.uint8)[..., None], 4, axis=-1)
        frame = pack(luma)
        for opts in (31, 1024 | 29, 5120 | 29):
            spread = check(frame, opts, pair=(pack(luma - 12), pack(luma + 12)))
            assert np.any(spread > 0) and np.any(spread < 0)
            for excursion in (-9, 9):
                fixed = pack(luma - excursion)
                d = check(frame, opts, pair=(fixed, fixed))
                assert not np.any(d * excursion > 0), (hdr, opts, excursion)
        if not hdr:
            # Moving gradient with a blend of in-range and out-of-range
            # intermediate samples. Test bounds in independent integer codes.
            x = luma + rng.integers(-15, 16, luma.shape)
            y = luma + rng.integers(-15, 16, luma.shape)
            d = check(frame, 1024 | 29, pair=(pack(x), pack(y)))
            changed = d != 0
            assert changed.any()
            for v in (luma, luma + d):
                assert np.all(v[changed] >= np.minimum(x, y)[changed])
                assert np.all(v[changed] <= np.maximum(x, y)[changed])
    print('Temporal sharpening: stationary pulses, signed detail and moving SDR bounds OK')


def pan_sequence():
    """Translate a known texture through 12 midpoints at four speeds."""
    y, x = np.indices((140, 320))
    phase = np.arange(12)[:, None, None]
    interior = (y % 35 > 0) & (y % 35 < 34) & (x > 0) & (x < 319)

    def at(offset):
        u = x + (0.2 + (y // 35) * 0.6) * (phase + offset)
        return (120 + 15*np.sin(.41*u) + 10*np.sin(.67*y + .16*u)
                + 13*np.sin(2.17*u + .9*y) + 7*np.sin(1.34*u - 1.11*y))

    a, b, mid = at(-.5), at(.5), at(0)
    for hdr in (False, True):
        scale = 4 if hdr else 1

        def pack(sequence):
            v = np.rint(sequence * scale).astype(np.uint32).reshape(-1, x.shape[1])
            if hdr:
                return v | (v << 10) | (v << 20) | np.uint32(3 << 30)
            return np.repeat(v[..., None], 4, axis=-1).astype(np.uint8)

        # Stack frames to test one dispatch per setting. The masked border
        # keeps spatial taps from sampling another speed or another frame.
        original = np.rint(a * scale)
        agree = original == np.rint(b * scale)
        for opts in (29, 1024 | 29):
            for soft in (False, True):
                source = .75*mid + .125*(a+b) if soft else mid
                shift = check(pack(source), opts, pair=(pack(a), pack(b))).reshape(source.shape)
                value = np.rint(source * scale)
                assert not np.any((agree & ((value-original)*shift > 0))[:, interior])
                if soft:
                    error = value - np.rint(mid * scale)
                    assert np.abs(error+shift)[:, interior].sum() < np.abs(error)[:, interior].sum()
    print('Four pan speeds: no amplification at agreeing endpoints, detail recovered on blurred midpoints')


def repairs():
    # A horizontal motion of 12 display pixels. The three rows simulate a partially
    # blended ghost, a flickering thin line and a displaced dark road shadow.
    h, w, x = 56, 64, 32
    fx = np.full((h // 2, w // 2), (1 << 21) | int(np.float16(6 / w).view(np.uint16)), np.uint32)
    fy = np.zeros_like(fx)
    visible = np.full((*fx.shape, 2), 255, np.uint8)
    visible[4, :, 0] = 0
    visible[8, :, 1] = 0
    motion = (fx, fy, visible)
    layer = np.zeros((h, w, 4), np.uint8)
    layer[24, x + 6, 3] = 255
    coarse = mask(layer, np.zeros((h // 2, w // 2), np.uint8))
    for hdr in (False, True):
        def pack(y):
            if hdr:
                v = y.astype(np.uint32) * 4
                return v | (v << 10) | (v << 20) | (2 << 30)
            return np.repeat(y[..., None], 4, axis=-1)
        frame = np.full((h, w), 48, np.uint8)
        prev = frame.copy()
        cur = frame.copy()
        frame[8, x] = frame[16, x] = 88
        prev[8, x + 6] = cur[16, x - 6] = 128
        frame[24, x] = 120
        prev[24, x] = prev[24, x + 6] = cur[24, x - 6] = 140
        frame[32, x] = 68
        prev[32, x + 6] = 88
        frame[40, x] = 28
        cur[40, x - 6] = 8
        target = pack(frame)
        pair = (pack(prev), pack(cur))
        def trial(opts, field=motion, hud=None):
            return check(target, opts, hud, pair, field)
        ghost = trial(64)
        edge = trial(128)
        night = trial(256)
        # A fast pan exposes an isolated highlight and a hole on a flat
        # surface. A real line, contradictory reprojection and HUD stay intact.
        fast = (np.full_like(fx, (1 << 21) | int(np.float16(14 / w).view(np.uint16))), fy, visible)
        flat = np.full_like(frame, 96)
        specks = flat.copy()
        specks[24, x], specks[30, x] = 160, 32
        specks[34:37, x] = 160
        both = (pack(flat), pack(flat))
        delta = check(pack(specks), 128, pair=both, motion=fast)
        assert delta[24, x] == (-20 if hdr else -10) and delta[30, x] == (20 if hdr else 10)
        assert not delta[34:37, x].any()
        assert not check(pack(specks), 128, pair=both, motion=motion).any()
        assert not check(pack(specks), 128, coarse, both, fast)[24, x]
        conflict = flat.copy()
        conflict[24, x + 14] = 160
        assert not check(pack(specks), 128, pair=(pack(conflict), both[1]), motion=fast)[24, x]
        flash = cur.copy()
        flash[8, x] = 220
        real = prev.copy()
        real[8, x] = 80
        assert not check(target, 64, pair=(pack(real), pack(flash)), motion=motion)[8, x]
        # A fast isolated motion vector on a moving contour. With no
        # supporting vector on either side, keep the generated result.
        wheel = fx.copy()
        wheel[4, x//2] = (1 << 21) | int(np.float16(14 / w).view(np.uint16))
        rim = prev.copy()
        rim[8, x + 14] = 128
        rim[8, x] = 130
        assert not check(target, 64, pair=(pack(rim), pair[1]), motion=(wheel, fy, visible))[8, x]
        wheel[4, x//2 + 1] = wheel[4, x//2]
        assert check(target, 64, pair=(pack(rim), pair[1]), motion=(wheel, fy, visible))[8, x] < 0
        assert ghost[8, x] < 0 and ghost[16, x] < 0
        # Both originals agree at the thin line. A moving or absent line
        # must not be copied from only one original.
        line = frame.copy()
        line[12, x] = 105
        wire = line.copy()
        wire[12, x] = 100
        assert check(pack(line), 128, pair=(pack(wire), pack(wire)))[12,x] < 0
        assert not check(pack(line), 128, pair=(pack(wire), pack(frame)))[12,x]
        # Matching luma, very different chroma: leave a transient coloured
        # layer over an otherwise correctable double contour alone.
        if not hdr:
            red, green = pack(prev), pack(cur)
            red[8, x, :3], green[8, x, :3] = [220,0,0], [0,65,0]
            assert not check(target, 64, pair=(red, green), motion=motion)[8,x]
        else:
            dark = frame.copy()
            dark[8, x] = 3
            dark_p, dark_c = prev.copy(), cur.copy()
            dark_p[8, x + 6] = 60
            dark_p[8, x] = dark_c[8, x] = dark_c[8, x-6] = 0
            assert not check(pack(dark), 64, pair=(pack(dark_p), pack(dark_c)), motion=motion)[8,x]
        # A bright light displaced over a stable road, beyond the usual 0.12 threshold.
        road = frame.copy()
        road[32, x] = 82
        beam = prev.copy()
        beam[32, x + 6] = 145
        trail = check(pack(road), 256, pair=(pack(beam), pair[1]), motion=motion)
        assert (trail[32, x] < 0) == (not hdr)
        # A three-code dip can be a real shadow. Avoid pumping it upwards
        # in SDR. The HDR correction uses the original symmetric gain.
        dip = frame.copy()
        dip[40, x] = 45
        lift = check(pack(dip), 256, pair=pair, motion=motion)[40, x]
        assert lift > 0 if hdr else lift == 0
        if not hdr:
            # An equal-sized positive excursion is a possible light smear.
            dip[32, x] = 51
            assert check(pack(dip), 256, pair=pair, motion=motion)[32, x] == -2
        assert edge[24, x] > 0 and night[32, x] < 0 and night[40, x] > 0
        assert not ghost[24:, x].any() and not edge[:24, x].any() and not night[:32, x].any()
        assert np.array_equal(trial(448), ghost + edge + night)
        assert not trial(448, hud=coarse)[24, x]
        # Both originals oppose the valid projected side at the output pixel.
        against = prev.copy(), cur.copy()
        for source in against:
            source[8, x] = 100
        assert check(target, 64, pair=tuple(map(pack, against)), motion=motion)[8, x] == 0
        # At a stationary pixel even a plausible but wrong field must not create flicker.
        stable = check(target, 448, pair=(target, target), motion=motion)
        assert not stable.any()
        assert not trial(512).any()  # Auto paused, scratch initialized despite a poisoned prior frame
        assert not trial(448, (fx, fy, np.zeros_like(visible))).any()
        assert not trial(448, (np.zeros_like(fx), fy, visible)).any()
        assert not trial(448, (fx | 0x7e00, fy, visible)).any()
        assert not trial(448, (np.full_like(fx, (1 << 21) | 0x3c00), fy, visible)).any()
    print('Ghost, edge, shadow, bright trail, HUD, invalid vectors, missing samples and paused Auto: OK')


def captures(root):
    paths = sorted(root.glob('run60-*/img58_1920x1080_f50.bin')) + sorted(root.glob('run62-drive-*/img6_3840x2160_f56.bin'))
    assert paths, 'no matching captures'
    for path in paths:
        coarse = layer = None
        if 'f50' in path.name:
            frame = np.fromfile(path, '<u4').reshape(1080, 1920)
            layer = np.fromfile(path.parent / 'img59_1920x1080_f56.bin', np.uint8).reshape(1080, 1920, 4)
            coarse = mask(layer, np.zeros((540, 960), np.uint8))
            pair = tuple(np.fromfile(path.parent / ('img%d_1920x1080_f50.bin' % n), '<u4').reshape(frame.shape)
                         for n in (56, 57))
        else:
            frame = np.fromfile(path, np.uint8).reshape(2160, 3840, 4)
            pair = (np.fromfile(path.parent / 'img5_3840x2160_f56.bin', np.uint8).reshape(frame.shape), frame)
        check(frame, 28, coarse, pair, layer=layer)
        delta = check(frame, 29, coarse, pair, layer=layer)  # Low, adaptive, HUD, 50% HDR
        if coarse:
            assert not delta[layer.max(axis=-1) > 5].any()
            assert not delta[(frame == pair[0]) & (frame == pair[1])].any()
        print('%s Low: %d / %d changed, max %d codes' %
              (path.parent.name, np.count_nonzero(delta), delta.size, np.abs(delta).max()))


def replay(frame, pair, motion, layer, kept, truth, options):
    """Measure only the filter contribution on an immutable interpolated input."""
    coarse = mask(layer, kept)
    stable = (frame == pair[0]) & (frame == pair[1])
    if stable.ndim == 3:
        stable = stable[..., :3].all(-1)
    for opts, name in options:
        shift = check(frame, opts, coarse, pair, motion, layer)
        assert not shift[stable].any() and not shift[layer.max(axis=-1) > 5].any()
        sel = shift != 0
        print(name, 'changed', int(sel.sum()), 'peak', np.abs(shift).max())
        if opts & 1024 and not opts & 448 and frame.ndim == 3:
            # Use integer luma here to avoid mirroring the GPU's rounding.
            weights = np.array([2126, 7152, 722], np.int32)
            a, b = (source[sel, :3] @ weights for source in pair)
            value = frame[sel, :3] @ weights
            result = value + shift[sel].astype(np.int32) * 10000
            for sample in (value, result):
                assert np.all(sample >= np.minimum(a, b) - 1)
                assert np.all(sample <= np.maximum(a, b) + 1)
        if truth is not None:
            assert frame.shape == truth.shape and frame.dtype == truth.dtype
            err = channels(frame)[sel, :3] - channels(truth)[sel, :3]
            gain = np.abs(err).sum(axis=-1) - np.abs(err + shift[sel, None]).sum(axis=-1)
            print('  RGB absolute error reduction', int(gain.sum()), 'better', int((gain > 0).sum()), 'worse', int((gain < 0).sum()))


def saved_test(path):
    with np.load(path, allow_pickle=False) as data:
        print(path.name)
        replay(data['frame'], (data['prev'], data['cur']), (data['fx'], data['fy'], data['mask']),
               data['hud'], data['kept'], data.get('truth'),
               [(448, 'combined'), (477, 'combined + adaptive Low'), (1053, 'Ultra adaptive Low')])


def scene_test(path):
    """Reuse the lab taps immediately before lighting and marker redraw."""
    import runpy
    same = runpy.run_path(str(Path(__file__).with_name('check-same.py')))
    taps, what = same['scene_inputs'](str(path), ('pxl_apply', 'ui_draw'), 'v111')
    print(what)
    from lab import scene
    source = scene.Scene(str(path))
    truth = source.frame('mid') if source.has_frame('mid') else None
    r = taps['pxl_apply'][2]
    frame = taps['ui_draw'][2]['rw_output'].data
    pair = (r['prev_color'].data, r['cur_color'].data)
    motion = tuple(r[k].data for k in ('game_motion_vector_field_x', 'game_motion_vector_field_y', 'disocclusion_mask'))
    layer = r['hud_layer'].data
    replay(frame, pair, motion, layer, r['hud_prev'].data, truth,
           [(64, 'ghost'), (128, 'edges'), (256, 'night'), (448, 'combined'), (477, 'combined + adaptive Low')])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--captures', type=Path)
    parser.add_argument('--scene', action='append', type=Path, help='optional framegen lab scene, requires the full v111 chain')
    parser.add_argument('--replay', nargs='+', type=Path, help='saved NPZ inputs with optional reference middle frame')
    args = parser.parse_args()
    # Vulkan needs two storage formats. Both variants must emit identical console code.
    output = Path(FSR_DIR)
    assert (output / 'sharp_apply.bin').read_bytes() == (output / 'sharp_apply_hdr_ref.bin').read_bytes()
    repairs()
    synthetic()
    temporal()
    pan_sequence()
    if args.captures:
        captures(args.captures)
    for path in args.scene or []:
        scene_test(path)
    for path in args.replay or []:
        saved_test(path)

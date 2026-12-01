#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR 3's complete frame interpolation on one capture of the game (FSR_SEQ=in), on the PC, with pictures and numbers.

  tools/fsr/proto-fi.py <capture folder> <manifest> <output folder> [--set name=value ...] [--no-variants] [--check-given]

The capture holds frame k-1 and k (8:8:8:8, SDR), the game's motion vectors and depth of frame k at render size
(the bits of two 16-bit floats and of one 32-bit float, in the RGBA8 texels of rawmvf and rawdpf). tools/fsr/fichain.py
runs the optical flow and all passes of the interpolation through ref.py (lavapipe); --set overrides a value of
fichain.GAME (near=0.15, fov_axis='horizontal', mv_scale=(-1,-1), ...).

Writes to the output folder (game frames: keep it out of the repository):
  generated.png, blend.png, prev.png, cur.png              full size; *_half.png the same at half size
  estimate.png                                             frame k-1 and k warped half-way with the game's vectors (numpy)
  crop_<what>.png                                          1:1 windows: prev | cur | blend | generated | estimate
  dilated_vectors.png, game_vector_field.png, optical_flow_vector_field.png, optical_flow.png
                                                           vectors as colour (hue: direction, brightness: length)
  disocclusion_mask.png (red: visible in k-1, green: visible in k), inpainting_mask.png (before inpainting),
  pyramid_game.png, pyramid_color.png                      the inpainting pyramid's levels 0..4, as each pass left it
and prints per pass the groups and time, per stage what it did, the comparison with the blend and with the estimate,
and (unless --no-variants) how much the output moves when what is not known about the game is changed.

The estimate is no ground truth: it takes the vector at the output pixel, so it is wrong at the edges of moving
objects and wherever the game's vectors are wrong (the HUD has none of its own). It is used only where the two warped
frames agree with each other and the vectors are smooth."""
import ast, json, os, struct, sys, time, zlib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fichain, ref

F = np.float32


def png(path, rgb):
    rgb = np.ascontiguousarray(rgb, np.uint8)
    if rgb.ndim == 2: rgb = np.repeat(rgb[..., None], 3, 2)
    h, w = rgb.shape[:2]
    raw = b''.join(b'\0' + rgb[y].tobytes() for y in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                           + ch(b'IDAT', zlib.compress(raw, 3)) + ch(b'IEND', b''))


def half(a): return ((a[0::2, 0::2].astype(F) + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2]) / 4 + 0.5).astype(np.uint8)


def vec_rgb(v, full=32.0):
    """Vectors (.., 2) in pixels as colour: hue = direction, value = length (full at `full` pixels), white = none."""
    ang = (np.arctan2(v[..., 1], v[..., 0]) / (2 * np.pi)) % 1.0
    mag = np.clip(np.hypot(v[..., 0], v[..., 1]) / full, 0, 1)
    h6 = ang * 6; i = np.floor(h6).astype(int) % 6; f = h6 - np.floor(h6)
    q, t = 1 - f, f
    lut = [(1, t, 0), (q, 1, 0), (0, 1, t), (0, q, 1), (t, 0, 1), (1, 0, q)]
    rgb = np.zeros(v.shape[:2] + (3,), F)
    for k, (r, g, b) in enumerate(lut):
        m = i == k
        for c, x in enumerate((r, g, b)): rgb[..., c][m] = (x[m] if isinstance(x, np.ndarray) else x)
    return (255 * (1 - mag[..., None] + mag[..., None] * rgb)).astype(np.uint8)


def bilinear(img, x, y):
    """img (h, w, c) float at pixel positions x, y (texel centres at .5), clamped to the edge."""
    h, w = img.shape[:2]
    x, y = np.clip(x - 0.5, 0, w - 1), np.clip(y - 0.5, 0, h - 1)
    x0, y0 = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[..., None].astype(F), (y - y0)[..., None].astype(F)
    return (img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy) + (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy


def load_capture(folder, manifest):
    M = json.load(open(manifest))
    E = {e['name']: e for e in M['images']}
    raw = lambda n: ref.console(folder, E[n]).levels[0]              # the texels as stored: RGBA8 words
    prev, cur = raw('previous_full'), raw('current_full')
    mv = np.ascontiguousarray(raw('game_vectors')).view('<f2').reshape(E['game_vectors']['h'], E['game_vectors']['w'], 2)
    dp = np.ascontiguousarray(raw('game_depth')).view('<f4').reshape(E['game_depth']['h'], E['game_depth']['w'])
    return prev, cur, mv, dp


class Look:
    """Per display pixel: the game's vector (display pixels, towards k-1), the half-way estimate and where it holds."""
    def __init__(self, prev, cur, mv):
        H, W = prev.shape[:2]; h, w = mv.shape[:2]
        self.H, self.W = H, W
        ys, xs = np.mgrid[0:H, 0:W]
        tx, ty = ((xs + 0.5) * w / W).astype(np.int32), ((ys + 0.5) * h / H).astype(np.int32)
        v = mv.astype(F)[ty, tx] * F([W / w, H / h])
        self.v, self.mag = v, np.hypot(v[..., 0], v[..., 1])
        p, c = prev[..., :3].astype(F), cur[..., :3].astype(F)
        px, py = xs + 0.5 + v[..., 0] / 2, ys + 0.5 + v[..., 1] / 2
        cx, cy = xs + 0.5 - v[..., 0] / 2, ys + 0.5 - v[..., 1] / 2
        wp, wc = bilinear(p, px, py), bilinear(c, cx, cy)
        self.estimate = (wp + wc) / 2
        inside = (px >= 0) & (px < W) & (py >= 0) & (py < H) & (cx >= 0) & (cx < W) & (cy >= 0) & (cy < H)
        self.outside = ~inside
        agree = np.abs(wp - wc).mean(-1) < 12                          # the two warped frames tell the same story
        m = mv.astype(F)                                               # smooth: the vector moves < 1 render pixel in 5x5
        pad = np.pad(m, ((2, 2), (2, 2), (0, 0)), mode='edge')
        spread = np.zeros(m.shape[:2], F)
        for dy in range(5):
            for dx in range(5): spread = np.maximum(spread, np.abs(pad[dy:dy + h, dx:dx + w] - m).max(-1))
        smooth = spread[ty, tx] < 1
        self.static = (prev[..., :3] == cur[..., :3]).all(-1)
        self.reliable = (self.mag >= 4) & inside & agree & smooth & ~self.static
        self.edges = (self.mag >= 4) & ~smooth                         # vector discontinuities: moving edges
        self.hud = self.static & (self.mag >= 2)                        # unchanged although the game's vector says it moves (HUD, or flat colour)
        self.warp_gap = np.abs(wp - wc).mean(-1)                         # how far the two half-way warps disagree
        self.frame_gap = np.abs(p - c).mean(-1)

    def flow_estimate(self, prev, cur, flow):
        """The same half-way estimate from FSR's optical flow (display pixels per 8x8 block, nearest block): built from
        the pictures alone, so independent of the game's vectors."""
        H, W = self.H, self.W
        ys, xs = np.mgrid[0:H, 0:W]
        f = flow.astype(F)[np.minimum(ys // 8, flow.shape[0] - 1), np.minimum(xs // 8, flow.shape[1] - 1)]
        wp = bilinear(prev[..., :3].astype(F), xs + 0.5 + f[..., 0] / 2, ys + 0.5 + f[..., 1] / 2)
        wc = bilinear(cur[..., :3].astype(F), xs + 0.5 - f[..., 0] / 2, ys + 0.5 - f[..., 1] / 2)
        return (wp + wc) / 2


def diff(a, b): return np.abs(a[..., :3].astype(F) - b[..., :3].astype(F)).mean(-1)


def stats(c, prev, cur, look, log):
    im = c.images
    g = c.g
    rw, rh = g['render']; dw, dh = g['display']
    log('\nstages:')
    dm = im['dilated_motion_vectors'].astype(F) * F([rw, rh])
    log('  dilated vectors: |v| mean %.2f, max %.1f render px; dilated depth: %.1f%% exactly 0 (sky), max %.4g'
        % (np.hypot(*dm.transpose(2, 0, 1)).mean(), np.hypot(*dm.transpose(2, 0, 1)).max(), 100 * (im['dilated_depth'] == 0).mean(), im['dilated_depth'].max()))
    for n in ('reconstructed_depth_previous_frame', 'reconstructed_depth_interpolated_frame'):
        d = im[n].view(F)
        log('  %s: written (non-zero) in %.1f%% of texels' % (n, 100 * (d != 0).mean()))
    f = fichain.unpack_field(im['game_motion_vector_field_x'], im['game_motion_vector_field_y'])
    v2 = f['vector'] * 2 * F([rw, rh])
    log('  game vector field: %.1f%% of cells valid (%.1f%% primary, %.1f%% secondary); |2v| mean %.2f render px in valid cells'
        % (100 * f['valid'].mean(), 100 * (f['valid'] & f['primary']).mean(), 100 * (f['valid'] & ~f['primary']).mean(), np.hypot(*v2[f['valid']].T).mean()))
    # a primary entry sits half-way along its source's vector: the dilated vector at cell - v must be 2v
    ys, xs = np.nonzero(f['valid'] & f['primary'])
    if len(xs):
        hv = f['vector'][ys, xs] * F([rw, rh])
        sx, sy = np.clip(np.round(xs + 0.5 - hv[:, 0] - 0.5).astype(int), 0, rw - 1), np.clip(np.round(ys + 0.5 - hv[:, 1] - 0.5).astype(int), 0, rh - 1)
        near = np.hypot(*(dm[sy, sx] - 2 * hv).T) < 1.0
        log('    primary cells whose source texel (cell - v) has the dilated vector 2v within 1 px: %.1f%%' % (100 * near.mean()))
    o = fichain.unpack_field(im['optical_flow_motion_vector_field_x'], im['optical_flow_motion_vector_field_y'])
    log('  optical flow vector field: %.1f%% of cells valid (%dx%d)' % (100 * o['valid'].mean(), o['valid'].shape[1], o['valid'].shape[0]))
    fl = im['optical_flow'].astype(F)                                  # display pixels per 8x8 block
    fh, fw = fl.shape[:2]
    gy, gx = ((np.arange(fh) + 0.5) * rh / fh).astype(int), ((np.arange(fw) + 0.5) * rw / fw).astype(int)
    gm = c.res['game_vectors'].data.astype(F)[gy][:, gx]
    both = (np.abs(fl).max(-1) >= 4) & (np.hypot(gm[..., 0], gm[..., 1]) >= 2)
    if both.sum() > 100:
        k = [(fl[..., a][both] * gm[..., a][both]).sum() / (gm[..., a][both] ** 2).sum() for a in (0, 1)]
        log('  optical flow vs game vectors (least squares over %d blocks): x %+.3f, y %+.3f (expected %+.3f, %+.3f: display / render)'
            % (both.sum(), k[0], k[1], dw / rw, dh / rh))
    log('  optical flow: %.1f%% of blocks moving, |v| max %.0f display px' % (100 * (np.abs(fl).max(-1) > 0).mean(), np.hypot(fl[..., 0], fl[..., 1]).max()))
    mx, my = im['disocclusion_mask'][..., 0], im['disocclusion_mask'][..., 1]
    log('  disocclusion mask (render size): both 1 (visible in k-1 and k) %.1f%%; only in k-1 %.2f%%; only in k %.2f%%; neither %.2f%%; values %s'
        % (100 * ((mx == 255) & (my == 255)).mean(), 100 * ((mx == 255) & (my != 255)).mean(), 100 * ((mx != 255) & (my == 255)).mean(),
           100 * ((mx != 255) & (my != 255)).mean(), sorted(set(np.unique(mx)) | set(np.unique(my)))[:6]))
    ipm = c.after['fi_interpolate']['inpainting_mask']
    log('  inpainting weight after the interpolation: > 0 in %.3f%% of pixels, 1 in %.3f%%' % (100 * (ipm > 0).mean(), 100 * (ipm == 255).mean()))
    before, after = c.after['fi_interpolate']['output'], im['output']
    touched = (before != after).any(-1)
    log('  inpainting changed %d pixels (%.3f%%)' % (touched.sum(), 100 * touched.mean()))
    for key, lab in (('game vector field', 'fi_compute_game_vector_field_inpainting_pyramid'), ('colour', 'fi_compute_inpainting_pyramid')):
        lv = c.after[lab]['inpainting_pyramid']
        log('  %s pyramid: share of non-zero texels per level 0..10: %s' % (key, ' '.join('%.2f' % (np.abs(x.astype(F)).max(-1) > 0).mean() for x in lv)))
    log('  counters after the chain: SPD %d, frames since reset %d' % tuple(im['counters'][:2]))
    out = im['output']
    blend = ((prev.astype(F) + cur) / 2)
    d_blend, d_cur, d_prev = diff(out, blend), diff(out, cur), diff(out, prev)
    log('\noutput:')
    log('  vs the 50%% blend: mean %.2f codes, > 4 codes in %.1f%% of pixels; vs frame k: %.2f; vs frame k-1: %.2f; alpha %s'
        % (d_blend.mean(), 100 * (d_blend > 4).mean(), d_cur.mean(), d_prev.mean(), np.unique(out[..., 3])))
    return dict(d_blend=d_blend, touched=touched, field=f)


def judge(out, look, prev, cur, log, flow_est=None):
    blend = (prev.astype(F) + cur) / 2
    r = look.reliable
    log('  the game\'s vectors explain the motion: the two half-way warps differ by %.2f codes where the frames differ by %.2f'
        ' (moving pixels inside the screen); they agree within 12 codes in %.1f%% of all pixels'
        % (look.warp_gap[look.mag >= 4].mean(), look.frame_gap[look.mag >= 4].mean(), 100 * (look.warp_gap < 12).mean()))
    if flow_est is not None:
        eo, eb = diff(out, flow_est), diff(blend, flow_est)
        log('  against the estimate from the optical flow (independent of the game vectors), moving smooth pixels: output %.2f, blend %.2f;'
            ' all pixels: output %.2f, blend %.2f' % (eo[r].mean(), eb[r].mean(), eo.mean(), eb.mean()))
    e_out, e_blend = diff(out, look.estimate), diff(blend, look.estimate)
    e_cur, e_prev = diff(cur, look.estimate), diff(prev, look.estimate)
    res = {}
    for name, m in (('moving, smooth, warps agree', r), ('moving edges (vector discontinuities)', look.edges),
                    ('unchanged pixels the vectors call moving', look.hud)):
        if m.sum() < 100: continue
        res[name] = (e_out[m].mean(), e_blend[m].mean())
        log('  %-40s %5.1f%% of pixels: distance to the estimate %6.2f (blend %6.2f, frame k %6.2f, k-1 %6.2f); closer than the blend in %.0f%%'
            % (name, 100 * m.mean(), e_out[m].mean(), e_blend[m].mean(), e_cur[m].mean(), e_prev[m].mean(), 100 * (e_out[m] < e_blend[m]).mean()))
    hud = look.hud
    if hud.sum() >= 100:
        log('  unchanged pixels the vectors call moving (a HUD would be here; so is flat colour): output differs from frame k by %.2f, > 4 codes in %.1f%%'
            % (diff(out, cur)[hud].mean(), 100 * (diff(out, cur)[hud] > 4).mean()))
    H, W = out.shape[:2]
    t = look.static[:H // 16 * 16, :W // 16 * 16].reshape(H // 16, 16, W // 16, 16).mean((1, 3))
    log('  16x16 tiles unchanged between the frames (a HUD, an fps counter): %d' % (t > 0.5).sum())
    b = np.zeros(out.shape[:2], bool); b[:32] = b[-32:] = True; b[:, :32] = b[:, -32:] = True
    log('  screen border (32 px): vs blend %.2f, vs estimate %.2f (blend %.2f) where reliable'
        % (diff(out, blend)[b].mean(), e_out[b & r].mean() if (b & r).any() else float('nan'), e_blend[b & r].mean() if (b & r).any() else float('nan')))
    gone = look.outside & (look.mag >= 4)
    if gone.sum():
        log('  pixels whose half-way vector leaves the screen in one frame (%d, %.2f%%): output vs frame k %.2f, vs k-1 %.2f, vs blend %.2f'
            % (gone.sum(), 100 * gone.mean(), diff(out, cur)[gone].mean(), diff(out, prev)[gone].mean(), diff(out, blend)[gone].mean()))
    return res


def crops(out_dir, prev, cur, out, look, d_blend, mask, touched):
    """1:1 windows where something happens, side by side: prev | cur | blend | generated | estimate."""
    H, W = out.shape[:2]; T = 384
    blend = ((prev.astype(F) + cur) / 2 + 0.5).astype(np.uint8)
    est = np.clip(look.estimate + 0.5, 0, 255).astype(np.uint8)
    tiles = lambda m: m[:H // T * T, :W // T * T].reshape(H // T, T, W // T, T).mean((1, 3))
    picks = {}
    picks['fastest'] = np.unravel_index(np.argmax(tiles(look.mag * ~look.static)), (H // T, W // T))
    picks['edges'] = np.unravel_index(np.argmax(tiles(look.edges.astype(F))), (H // T, W // T))
    picks['unchanged'] = np.unravel_index(np.argmax(tiles(look.hud.astype(F))), (H // T, W // T))
    picks['most_changed'] = np.unravel_index(np.argmax(tiles(d_blend)), (H // T, W // T))
    dis = (mask != 255).any(-1)                                        # disocclusion, render size -> display
    dis = dis[(np.arange(H) * mask.shape[0] // H)][:, (np.arange(W) * mask.shape[1] // W)]
    picks['disocclusion'] = np.unravel_index(np.argmax(tiles(dis.astype(F))), (H // T, W // T))
    picks['farthest_from_estimate'] = np.unravel_index(np.argmax(tiles(diff(out, look.estimate) * ~look.edges)), (H // T, W // T))
    picks['inpainted'] = np.unravel_index(np.argmax(tiles(touched.astype(F))), (H // T, W // T))
    picks['leaving_screen'] = np.unravel_index(np.argmax(tiles((look.outside & (look.mag >= 4)).astype(F))), (H // T, W // T))
    picks['top_left'] = (0, 0)
    names = []
    for k, (ty, tx) in picks.items():
        y, x = ty * T, tx * T
        sl = (slice(y, y + T), slice(x, x + T))
        row = np.concatenate([prev[sl][..., :3], cur[sl][..., :3], blend[sl][..., :3], out[sl][..., :3], est[sl]], 1)
        png(os.path.join(out_dir, 'crop_%s.png' % k), row)
        names.append('crop_%s.png (x %d, y %d)' % (k, x, y))
    return names


def pictures(c, out_dir, prev, cur, look):
    im = c.images
    rw, rh = c.g['render']
    out = im['output']
    blend = ((prev.astype(F) + cur) / 2 + 0.5).astype(np.uint8)
    for n, a in (('generated', out[..., :3]), ('blend', blend[..., :3]), ('prev', prev[..., :3]), ('cur', cur[..., :3]),
                 ('estimate', np.clip(look.estimate + 0.5, 0, 255).astype(np.uint8))):
        png(os.path.join(out_dir, n + '.png'), a); png(os.path.join(out_dir, n + '_half.png'), half(a))
    png(os.path.join(out_dir, 'dilated_vectors.png'), vec_rgb(im['dilated_motion_vectors'].astype(F) * F([rw, rh])))
    f = fichain.unpack_field(im['game_motion_vector_field_x'], im['game_motion_vector_field_y'])
    g = vec_rgb(f['vector'] * 2 * F([rw, rh])); g[~f['valid']] = (0, 0, 0)
    png(os.path.join(out_dir, 'game_vector_field.png'), g)
    dw, dh = c.g['display']
    o = fichain.unpack_field(im['optical_flow_motion_vector_field_x'], im['optical_flow_motion_vector_field_y'])
    g = vec_rgb(o['vector'] * 2 * F([dw, dh]) * F([rw / dw, rh / dh])); g[~o['valid']] = (0, 0, 0)
    png(os.path.join(out_dir, 'optical_flow_vector_field.png'), np.repeat(np.repeat(g, 4, 0), 4, 1))
    png(os.path.join(out_dir, 'optical_flow.png'), np.repeat(np.repeat(vec_rgb(im['optical_flow'].astype(F) * F([rw / dw, rh / dh])), 4, 0), 4, 1))
    m = im['disocclusion_mask']
    png(os.path.join(out_dir, 'disocclusion_mask.png'), np.concatenate([m, np.zeros_like(m[..., :1])], -1))
    png(os.path.join(out_dir, 'inpainting_mask.png'), half(np.repeat(c.after['fi_interpolate']['inpainting_mask'][..., None], 3, 2)))
    gp = c.after['fi_compute_game_vector_field_inpainting_pyramid']['inpainting_pyramid']
    cp = c.after['fi_compute_inpainting_pyramid']['inpainting_pyramid']
    def strip(levels, fn):
        h = levels[0].shape[0]; tiles = []
        for l in range(5):
            t = fn(levels[l].astype(F))
            t = np.repeat(np.repeat(t, 1 << l, 0), 1 << l, 1)[:h]
            tiles.append(np.pad(t, ((0, h - t.shape[0]), (0, 0), (0, 0))))
        return np.concatenate(tiles, 1)[::2, ::2]
    # the game field's pyramid holds (vector in UV, high, low priority); the vector is shown in render pixels
    png(os.path.join(out_dir, 'pyramid_game.png'), strip(gp, lambda a: np.where((a[..., 2:3] > 0), vec_rgb(a[..., :2] * 2 * F([rw, rh])), 0).astype(np.uint8)))
    png(os.path.join(out_dir, 'pyramid_color.png'), strip(cp, lambda a: (np.clip(a[..., :3], 0, 1) * 255 * (a[..., 3:4] > 0)).astype(np.uint8)))


def main(argv):
    sets, variants = {}, True
    args = []
    i = 0
    while i < len(argv):
        if argv[i] == '--set': k, v = argv[i + 1].split('=', 1); sets[k] = ast.literal_eval(v); i += 2
        elif argv[i] == '--no-variants': variants = False; i += 1
        elif argv[i] == '--check-given': sets['__check_given'] = True; i += 1
        else: args.append(argv[i]); i += 1
    if len(args) != 3: raise SystemExit(__doc__)
    folder, manifest, out_dir = args
    os.makedirs(out_dir, exist_ok=True)
    check_given = sets.pop('__check_given', False)
    prev, cur, mv, dp = load_capture(folder, manifest)
    print('capture: frames %dx%d, vectors and depth %dx%d; depth 0..%.4g, %.1f%% exactly 0; |vector| max %.1f render px'
          % (prev.shape[1], prev.shape[0], mv.shape[1], mv.shape[0], dp.max(), 100 * (dp == 0).mean(), np.hypot(*mv.astype(F).transpose(2, 0, 1)).max()))
    t = time.time()
    c = fichain.Chain(prev, cur, mv, dp, game=sets).run()
    print('the chain: %.1f s on lavapipe' % (time.time() - t))
    print('\ncbFI (192 bytes):')
    for n, v, _, src in c.cb_fi_rows: print('  %-28s %-40s %s' % (n, ', '.join('%.9g' % x if isinstance(x, float) else str(x) for x in v), src))
    print('cbInpaintingPyramid: game vector field %s, colour %s' % tuple(
        '%s groups %dx%d' % (', '.join('%s=%s' % (n, ','.join(map(str, v))) for n, v, _, _ in rows), *g) for g, rows in (c.cb_pyr_rows['game'], c.cb_pyr_rows['color'])))
    for k, rows in c.cb_of_rows.items(): print('%s: %s' % (k, '; '.join('%s=%s' % (n, ','.join(map(str, v))) for n, v, _, _ in rows)))
    print('\nresources (name, size, format, mips):')
    for n, r in c.res.items():
        if isinstance(r, ref.Buf): print('  %-40s buffer, %d bytes' % (n, len(r.data)))
        else: print('  %-40s %5dx%-5d %-8s %d' % (n, r.w, r.h, r.fmt, r.mips))
    print('passes (label: groups; binding -> resource):')
    for e in c.passes:
        print('  %s: %s%s; %s' % (e['label'], 'x'.join(map(str, e['groups'])) if e['groups'] else '-', ' [numpy model]' if e.get('model') else '',
                                ', '.join('%s->%s' % (k, v if isinstance(v, str) else ('%s[%d]' % v if isinstance(v, tuple) else v)) for k, v in e['binds'])))
    look = Look(prev, cur, mv)
    s = stats(c, prev, cur, look, print)
    print('\nagainst the half-way estimate (codes of 255, mean over the channels):')
    base = judge(c.images['output'], look, prev, cur, print, look.flow_estimate(prev, cur, c.images['optical_flow']))
    pictures(c, out_dir, prev, cur, look)
    for n in crops(out_dir, prev, cur, c.images['output'], look, s['d_blend'], c.images['disocclusion_mask'], s['touched']): print('  ' + n)
    print('pictures in %s' % out_dir)
    if check_given:
        print('\ngiven= self-test: each interpolation pass replaced by its own snapshot must leave the output bit for bit:')
        of = c.images['optical_flow']
        for e in c.passes:
            if e['name'] == 'clear' or not e['label'].startswith('fi_'): continue
            cv = fichain.Chain(prev, cur, mv, dp, game=sets, given={'optical_flow': of, e['label']: c.after[e['label']]}, log=lambda *a: None, snapshots=False).run()
            print('  %-50s %s' % (e['label'], 'same' if (cv.images['output'] == c.images['output']).all() else 'DIFFERENT'))
    if not variants: return
    print('\nvariants (the optical flow is the same for all and is given; each row: output against the base output, then'
          ' against the estimate where reliable, the game field, the mask):')
    of = c.images['optical_flow']
    ref_out = c.images['output']
    rows = [('base: ' + ', '.join('%s=%s' % kv for kv in sets.items()) if sets else 'base', {}),
            ('near 0.15', dict(near=0.15)), ('near 0.5', dict(near=0.5)),
            ('far plane 10000 (not infinite)', dict(infinite=False)),
            ('fov 0.72 vertical', dict(fov=0.72)), ('fov 0.86 vertical', dict(fov=0.86)),
            ('fov 0.73 horizontal', dict(fov=0.73, fov_axis='horizontal')), ('fov 0.86 horizontal', dict(fov=0.86, fov_axis='horizontal')),
            ('vectors flipped', dict(mv_scale=(-1.0, -1.0))), ('vectors read as display pixels (x0.6)', dict(mv_scale=(0.6, 0.6))),
            ('vectors zero', 'zero'), ('frames since reset 5 (no optical flow)', dict(frames_since_reset=5)),
            ('frames since reset 1 (game vectors only, first frame)', dict(frames_since_reset=1))]
    for name, extra in rows[1:]:
        g = dict(sets, **(extra if isinstance(extra, dict) else {}))
        v = mv * 0 if extra == 'zero' else mv
        cv = fichain.Chain(prev, cur, v, dp, game=g, given={'optical_flow': of}, log=lambda *a: None, snapshots=False).run()
        o = cv.images['output']
        d = diff(o, ref_out)
        e = diff(o, look.estimate)[look.reliable].mean()
        f = fichain.unpack_field(cv.images['game_motion_vector_field_x'], cv.images['game_motion_vector_field_y'])
        mm = cv.images['disocclusion_mask']
        fx = (cv.images['game_motion_vector_field_x'] != c.images['game_motion_vector_field_x']).mean()
        print('  %-52s vs base: mean %5.2f, > 4 codes %8d px, max %3d;  vs estimate %5.2f (base %.2f);  field cells changed %5.1f%%;  mask texels flipped %6d'
              % (name, d.mean(), (d > 4).sum(), np.abs(o[..., :3].astype(int) - ref_out[..., :3]).max(), e, base['moving, smooth, warps agree'][0],
                 100 * fx, (mm != c.images['disocclusion_mask']).any(-1).sum()))


if __name__ == '__main__':
    main(sys.argv[1:])

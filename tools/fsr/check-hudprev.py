#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_HUDPREV=1 on the PC: does keeping the previous frame's HUD coverage take the moved, faded or vanished HUD out of
the generated frame, and change nothing else?

  tools/fsr/check-hudprev.py --selftest

Synthetic frames at 1920x1080 (render 1152x648): a textured scene panning 24 display pixels a frame to the left (the
game's vectors say so exactly, depth flat), a static HUD element (in both frames' layers) and an icon, composited over
the scene from each frame's layer as the game does. Three cases: the icon MOVED (place A in the previous frame, place B
16 pixels lower in the current one, as the minimap's blips do), FADED (only in the previous frame, at A) and APPEARED
(only in the current frame, at B). Each case runs the whole interpolation on lavapipe (tools/fsr/fichain.py, the optical
flow computed once from the case's frames and given to every run, FSR_DM's mask) as
  hud       fi_interpolate_hud, FSR_HUD=layer as released (the current frame's layer for both frames);
  hudprev   fi_interpolate_hudprev with the previous frame's coverage as hud_keep.comp keeps it (fichain.keep_hud);
  and each again on the same frames with the previous frame's icon left out (the scene there instead): "clean" for hud,
  "hudprev clean" for hudprev (the same kept coverage).
and reports per run: at B (the current layer) the share of output pixels equal to the current frame; "fragments", the
pixels away from the current layer (more than 2 pixels) where the previous frame's icon changes the output by more than
16 of 255 (the run against its clean twin); the residue, hudprev against the clean hud run (what leaving the previous
frame's taps out costs where they are scene: those output pixels come from the current frame alone, or from a tap of
small weight next to the coverage, renormalized as the SDK does at the picture's edge); and where hudprev and hud differ
at all (count, and whether every such pixel lies within half the motion plus 2 pixels of the previous frame's coverage). The MOVED case also runs hudprev with an all-zero
kept image (must be hud bit for bit) and with the current layer's own coverage kept (the HUD that does not move: the
pixels that differ from hud, which can only be next to the HUD, where the 2 x 2 coverage is wider than the layer).
The MOVED case's hudprev run also gives fi_interpolate_atlas_hudprev (the console's kernel, the pyramid as one image)
the same inputs: its output and inpainting mask must equal fi_interpolate_hudprev's bit for bit.
Finally hud_keep.comp and hud_pair.comp themselves on lavapipe against fichain.keep_hud and fichain.hud_pairs, on a
layer of random discs with texels just under and just over the threshold and a kept image of random coverage (stored
2048 wide, as on the console; hud_keep must leave the padding alone).
Needs numpy, lavapipe and the kernels of build.py's groups fi, fihm, fihmp, fidm and hc (the image ps5fg-shaders;
tools/fsr/build-test.sh builds them all)."""
import os, struct, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fichain, fgcap, ref

F = np.float32
W, H, RW, RH = 1920, 1080, 1152, 648
V = 24                                                     # display pixels a frame, to the left
GAME = dict(display=(W, H), render=(RW, RH))
FRAG = 16                                                  # of 255: "differs" for fragments


def disc(L, cx, cy, r, col):
    """A round icon with a soft edge and a white core into the RGBA8 layer L (straight alpha, over what is there)."""
    ys, xs = np.mgrid[0:H, 0:W].astype(F)
    d = np.hypot(xs - cx, ys - cy)
    for rad, c in ((r, col), (r * 0.45, (255, 255, 255))):
        a = np.clip(rad + 0.5 - d, 0, 1)
        m = a > 0
        L[..., :3][m] = np.rint(np.asarray(c, F) * a[m, None] + L[..., :3][m] * (1 - a[m, None]))
        L[..., 3][m] = np.maximum(L[..., 3][m], np.rint(a[m] * 255)).astype(np.uint8)


def frame_box(L, x0, y0, x1, y1):
    """The static element: a frame of 6 pixels, grey, opaque, with a soft outer edge."""
    L[y0:y1, x0:x1, :3] = 200; L[y0:y1, x0:x1, 3] = 255
    L[y0 + 6:y1 - 6, x0 + 6:x1 - 6] = 0


def composite(frame, layer):
    a = layer[..., 3:4].astype(F) / 255
    o = frame.copy()
    o[..., :3] = np.rint(layer[..., :3].astype(F) * a + frame[..., :3].astype(F) * (1 - a))
    return o


def hud_px(layer): return (layer.astype(F) / F(255)).max(-1) > F(0.02)


def grow(m, r):
    """A boolean mask grown by r pixels (a square of 2r + 1)."""
    out = m.copy()
    pad = np.pad(m, r)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= pad[r + dy:r + dy + m.shape[0], r + dx:r + dx + m.shape[1]]
    return out


def bbox(m):
    ys, xs = np.nonzero(m)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None


def atlas_equal(c):
    """fi_interpolate_atlas_hudprev (the console's) on the inputs fi_interpolate_hudprev had in the chain c (as
    check-hud.py's atlas_equal does for the HUD kernels): output and inpainting mask bit for bit."""
    (aw, ah), rects = fgcap.atlas_layout(W, H)
    a = ref.Img('rgba16f', size=(aw, ah))
    for (x, y, w, h), lv in zip(rects, c.after['fi_compute_game_vector_field_inpainting_pyramid']['inpainting_pyramid']):
        a.levels[0][y:y + h, x:x + w] = lv
    want = c.after['fi_interpolate']
    outimg, maskimg = ref.Img(c.res['output'].fmt, size=(W, H)), ref.Img('r8', size=(W, H))
    b = {k: c.res[v] for k, v in (('r_game_motion_vector_field_x', 'game_motion_vector_field_x'), ('r_game_motion_vector_field_y', 'game_motion_vector_field_y'),
                                  ('r_optical_flow_motion_vector_field_x', 'optical_flow_motion_vector_field_x'),
                                  ('r_optical_flow_motion_vector_field_y', 'optical_flow_motion_vector_field_y'),
                                  ('r_previous_interpolation_source', 'prev_color'), ('r_current_interpolation_source', 'cur_color'),
                                  ('r_disocclusion_mask', 'disocclusion_mask'), ('r_hud_layer', 'hud_layer'), ('r_hud_previous', 'hud_prev'))}
    b.update(r_inpainting_pyramid=a, rw_output=outimg, rw_inpainting_mask=maskimg, cb0=c.cb_fi,
             r_counters=ref.Buf(struct.pack('<2I', 0, max(0, c.g['frames_since_reset']))))
    ref.run('fi_interpolate_atlas_hudprev', (fichain.cd(W, 8), fichain.cd(H, 8), 1), b)
    got = outimg.levels[0]
    ok = np.array_equal(got, np.asarray(want['output']).reshape(got.shape)) and np.array_equal(maskimg.levels[0][..., 0], want['inpainting_mask'])
    print('  fi_interpolate_atlas_hudprev against fi_interpolate_hudprev on the same inputs: %s'
          % ('bit for bit' if ok else '%d output texels differ' % np.sum(got != np.asarray(want['output']).reshape(got.shape))))
    return ok


def selftest():
    rng = np.random.default_rng(11)
    # the scene: blocks of 4 pixels, blurred once so the half-way samples of the pan are close to the frames' own
    canvas = np.repeat(np.repeat(rng.integers(30, 226, (H // 4 + 1, (W + 2 * V) // 4 + 1, 3)), 4, 0), 4, 1)[:H, :W + 2 * V].astype(F)
    canvas = (canvas + np.roll(canvas, 1, 0) + np.roll(canvas, 1, 1) + np.roll(canvas, (1, 1), (0, 1))) / 4
    sc = np.zeros((H, W + 2 * V, 4), np.uint8); sc[..., :3] = np.rint(canvas); sc[..., 3] = 255
    s_prev, s_cur = sc[:, 0:W].copy(), sc[:, V:V + W].copy()          # cur(p) = prev(p + V): the scene moves left
    mv = np.broadcast_to(F([V * RW / W, 0]), (RH, RW, 2)).astype(np.float16)   # render pixels, towards the previous frame
    dp = np.full((RH, RW), 0.01, F)
    A, B = (700, 400), (700, 416)                                      # the icon: previous and current place
    static = np.zeros((H, W, 4), np.uint8); frame_box(static, 1500, 60, 1820, 300)
    def layer(at):
        L = static.copy()
        if at: disc(L, at[0], at[1], 22, (230, 40, 40))
        return L
    cases = [('moved', A, B), ('faded', A, None), ('appeared', None, B)]
    quiet = lambda *a: None
    bad = []
    def need(cond, what):
        print('  %s: %s' % ('ok' if cond else 'FAIL', what))
        if not cond: bad.append(what)
    for name, pa, ca in cases:
        Lp, Lc = layer(pa), layer(ca)
        prev, cur = composite(s_prev, Lp), composite(s_cur, Lc)
        clean_prev = composite(s_prev, layer(None))                     # the previous frame without its icon
        t = time.time()
        base = fichain.Chain(prev, cur, mv, dp, game=GAME, log=quiet, snapshots=False, dm=True, of='lite'); base.optical_flow()
        flow = base.get('optical_flow')
        kept = fichain.keep_hud(Lp)
        chains = {}
        def run(p, hp, snap=False):
            c = fichain.Chain(p, cur, mv, dp, game=GAME, log=quiet, snapshots=snap, given={'optical_flow': flow}, hud=Lc, dm=True,
                              **({} if hp is None else {'hud_prev': hp}))
            if snap: chains['snap'] = c
            return c.run().get('output')[..., :3].astype(np.int32)
        out = dict(hud=run(prev, None), hudprev=run(prev, kept, name == 'moved'), clean=run(clean_prev, None), hudprev_clean=run(clean_prev, kept))
        if name == 'moved':
            out['zero'] = run(prev, np.zeros_like(kept))
            out['static'] = run(prev, fichain.keep_hud(Lc))
        print('%s (icon %s -> %s): %d runs in %.0f s' % (name, pa, ca, len(out), time.time() - t))
        mc, mp = hud_px(Lc), (kept > 127).repeat(2, 0).repeat(2, 1)     # the current layer; the kept coverage, at display size
        only_prev = mp & ~mc
        away = ~grow(mc, 2)
        C = cur[..., :3].astype(np.int32)
        frag = {}
        for r, twin in (('hud', 'clean'), ('hudprev', 'hudprev_clean')):
            o = out[r]
            atB = (o[mc] == C[mc]).all(-1).mean() if mc.any() else 1.0
            d = np.abs(o - out[twin]).max(-1)
            f = (d > FRAG) & away
            frag[r] = int(f.sum())
            print('  %-8s on the current layer %.2f%% = current frame; fragments %d pixels%s (largest change by the icon %d)'
                  % (r, 100 * atB, frag[r], ' in %s' % (bbox(f),) if f.any() else '', int(d[away].max())))
            need(atB == 1.0, '%s/%s: the current layer is the current frame' % (name, r))
        d = np.abs(out['hudprev'] - out['clean']).max(-1)
        res = (d > FRAG) & away
        print('  residue, hudprev against the clean hud run: %d pixels over %d%s, largest %d; %d over 4'
              % (res.sum(), FRAG, ' in %s' % (bbox(res),) if res.any() else '', int(d[away].max()), ((d > 4) & away).sum()))
        icon = hud_px(layer(pa)) & ~hud_px(static) if pa else None
        diff = (out['hudprev'] != out['hud']).any(-1)
        near = grow(only_prev | (mp & mc), V // 2 + 2)
        print('  hudprev against hud: %d pixels differ%s, %s within %d pixels of the previous frame\'s coverage'
              % (diff.sum(), ' in %s' % (bbox(diff),) if diff.any() else '', 'all' if not (diff & ~near).any() else 'NOT all', V // 2 + 2))
        need(not (diff & ~near).any(), '%s: hudprev changes nothing away from the previous frame\'s HUD' % name)
        need(frag['hudprev'] == 0, '%s: no fragments with hudprev' % name)
        if pa:
            need(frag['hud'] >= 0.25 * icon.sum(), '%s: hud shows the defect (fragments %d, icon %d pixels)' % (name, frag['hud'], icon.sum()))
        else:
            need(frag['hud'] == 0 and not diff.any(), '%s: nothing in the previous frame, nothing changes' % name)
        if name == 'moved':
            same = np.array_equal(out['zero'], out['hud'])
            need(same, 'an all-zero kept image gives fi_interpolate_hud\'s output bit for bit')
            ds = (out['static'] != out['hud']).any(-1)
            print('  the current layer\'s own coverage kept (a HUD that does not move): %d pixels differ from hud%s'
                  % (ds.sum(), ', all within %d pixels of the layer' % (V // 2 + 2) if not (ds & ~grow(mc, V // 2 + 2)).any() else ', NOT all near the layer'))
            need(not (ds & ~grow(mc, V // 2 + 2)).any(), 'a static HUD kept changes nothing away from the HUD')
            need(atlas_equal(chains['snap']), 'fi_interpolate_atlas_hudprev is fi_interpolate_hudprev')
    # hud_keep.comp against fichain.keep_hud
    lay = np.zeros((H, W, 4), np.uint8)
    for k in range(60):
        disc(lay, *rng.integers(0, [W, H]), int(rng.integers(3, 30)), tuple(int(x) for x in rng.integers(0, 256, 3)))
    lay[rng.random((H, W)) < 0.002] = (5, 5, 5, 5)                   # just under the threshold (5 / 255 < 0.02)
    lay[rng.random((H, W)) < 0.002] = (0, 0, 6, 0)                   # just over it, by colour alone
    old = (rng.random((H // 2, W // 2)) < 0.3).astype(np.uint8) * 255
    old_s = np.pad(old, ((0, 0), (0, 2048 - W // 2)))                  # stored 2048 wide, as on the console
    pairs = ref.Img('r8ui', size=(512, H // 2))
    ref.run('hud_pair', (fichain.cd(W // 8, 8), fichain.cd(H // 2, 8), 1), {'layer': ref.Img('rgba8', lay), 'kept': ref.Img('r8', old_s),
            'pairs': pairs}, push=[0, 0, 2, 2, W // 2, H // 2])
    want_p = fichain.hud_pairs(lay, old)
    same_p = np.array_equal(pairs.data[:, :W // 8], want_p) and not pairs.data[:, W // 8:].any()
    now, read = fichain.unpack_hud_pairs(pairs.data[:, :W // 8], W // 2)
    print('hud_pair on lavapipe: %s fichain.hud_pairs (this frame %.2f%%, as read %.2f%%; unpacked %s keep_hud and the kept image)'
          % ('equal to' if same_p else 'NOT equal to', 100 * now.mean(), 100 * read.mean(),
             'equal to' if np.array_equal(now, fichain.keep_hud(lay) > 127) and np.array_equal(read, old > 127) else 'NOT equal to'))
    need(same_p, 'hud_pair.comp is fichain.hud_pairs')
    kept = ref.Img('r8', old_s)
    ref.run('hud_keep', (fichain.cd(W // 2, 8), fichain.cd(H // 2, 8), 1), {'layer': ref.Img('rgba8', lay), 'kept': kept},
            push=[0, 0, 2, 2, W // 2, H // 2])
    got, want = kept.data, fichain.keep_hud(lay)
    same = np.array_equal(got[:, :W // 2], want) and not got[:, W // 2:].any()
    print('hud_keep on lavapipe: %s fichain.keep_hud (values %s), the padding untouched' % ('equal to' if same else 'NOT equal to', sorted(set(np.unique(got).tolist()))))
    need(same, 'hud_keep.comp is fichain.keep_hud')
    print('self-test %s' % ('passed' if not bad else 'FAILED: %s' % '; '.join(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']: sys.exit(selftest())
    raise SystemExit(__doc__)

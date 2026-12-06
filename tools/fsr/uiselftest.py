# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_UIMOTION=1 (tools/fsr/ui_motion.comp, ffx-uimotion.patch) through fichain's whole chain with int26's options, on
synthetic scenes with a true mid frame: tools/fsr/check-ui.py --selftest, and the identity of tools/fsr/check-same.py
uimotion. The idea is ps5-mvfg's UI motion (PR #163 by VibePorter, f590735); out/keep/run100/uimotion/DESIGN.md, section
5.1, lists the cases.

A scene: a textured background the camera pans by v display px a frame (zones of their own motion on top of it, nearer),
the game's vectors and depth that say so, and HUD elements composited over it in both frames and in the mid frame (the
truth): world-anchored icons that move by d from the previous frame to the current one, and screen-fixed HUD (a minimap
whose inside turns and whose edge blips slide along its border, money text, bars, a fading box). The HUD layer is the
current frame's elements, the kept coverage hud_keep's rule on the previous frame's layer; LPZ's counter box can be drawn
into the previous frame and marked there (ov_mark), as on the console with the counter on.

Each scene runs twice through fichain.Chain: int26's chain (the base) and the same with uimotion=True. Judged:

  moving   the element's core at the mid place: its error against the truth at most a quarter of the base's (the base
           holds it at the current place) and small; its old place (the current place minus the mid place): at most 3% of
           the pixels that differ from the truth by over 24 codes still show the current frame's element there, and the
           error at most half the base's; the screen-fixed HUD the current frame's pixel in 100%; the element's tiles
           MOVING with the true motion within 1 px.
  model    the chain's ui_motion words (planes, records, lists, MOVING bits) and its drawn pixels equal uimotion.py's model
           at the production settings on the chain's own inputs (a list that overflowed left out of the draw).
  held     (negative controls) the output equal to the base's bit for bit, no MOVING tile: an element the classifier
           cannot explain whole stays where int27 holds it (the hold test and the element's hold, FSR_UIMOTION's b).

Faults (fichain's uimotion= overrides) must fail the case they are meant for."""
import os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ref, fichain, uimotion as um

F = np.float32
DW, DH, RW, RH = 3840, 2160, 2304, 1296
INT26 = dict(dm=True, sil=True, still=True, hud_fall=True, edgefield=True, stillfield=True, light=True, lightz=True,
             slide=True, pxlight=True, pxband=True, border=True, of='lite', prevz_test='k', ovclean=True,
             hudcoarse=True, pxsplit=True, place=True, stillland=3, straddle=2)
MINIMAP = (370.0, 1940.0, 170.0)                       # centre and radius, inside #163's box (x < 720, y + 32 > 1720 at 4K)


# ---------------------------------------------------------------- the picture
def grid(x0, y0, x1, y1):
    Y, X = np.mgrid[y0:y1, x0:x1].astype(F)
    return X + F(0.5), Y + F(0.5)


def texture(X, Y, seed):
    """a smooth texture with soft edges, continuous in (X, Y) (a fractional shift is exact): (h, w, 3) float in 0..1"""
    rng = np.random.default_rng(seed)
    out = np.full(X.shape + (3,), 0.10, F)
    for _ in range(5):
        k = F(2 * np.pi / rng.uniform(30, 220)); a = rng.uniform(0, 2 * np.pi)
        ph = F(rng.uniform(0, 2 * np.pi)); col = rng.uniform(0.04, 0.18, 3).astype(F)
        out += col * (F(0.5) + F(0.5) * np.sin(k * (F(np.cos(a)) * X + F(np.sin(a)) * Y) + ph))[..., None]
    p, q = rng.uniform(140, 220, 2)
    c = F(0.5) + F(0.5) * np.tanh(F(4) * np.sin(F(2 * np.pi / p) * X + F(1.3)) * np.sin(F(2 * np.pi / q) * Y + F(0.4)))
    out += (F(0.25) * c)[..., None] * rng.uniform(0.3, 1, 3).astype(F)
    return np.clip(out, 0, 1)


def sd_box(X, Y, cx, cy, hw, hh, r):
    qx = np.abs(X - F(cx)) - F(hw - r); qy = np.abs(Y - F(cy)) - F(hh - r)
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - F(r)


def glyphs(seed, n):
    """n characters of 5 x 7 random bits with a column between them: (7, 6n) bool"""
    g = np.random.default_rng(seed).random((7, 6 * n)) > 0.45
    g[:, 5::6] = False
    return g


class Elem:
    """A HUD element. centre(t) = c - (1 - t) d: it moves by d (display px) from the previous frame (t = 0) to the current
    one (t = 1), unless prev_c places it elsewhere in the previous frame. alpha: (at t = 0, at t = 1), linear between.
    kind: icon (a rounded box with an opaque core, an antialiased edge, a half-transparent rim of 3 px, a dark bar and a
    dot; glow= a faint halo), box, text (white 5 x 7 glyphs at 4 px, text= (seed at t = 0, seed at t = 1)), disc (the
    minimap: a textured disc that turns by rot rad a frame, a white ring), blip (a dot on the minimap's ring at angle
    phi + t dphi)."""

    def __init__(self, name, kind, c=(0, 0), d=(0, 0), size=(60, 50), alpha=(1.0, 1.0), seed=0, glow=0.0, prev_c=None,
                 text=None, rot=0.0, phi=0.0, dphi=0.0, col=None, world=True):
        self.name, self.kind, self.c, self.d, self.size, self.alpha = name, kind, tuple(map(float, c)), tuple(map(float, d)), size, alpha
        self.seed, self.glow, self.prev_c, self.text, self.rot, self.phi, self.dphi = seed, glow, prev_c, text, rot, phi, dphi
        self.world = world                                      # anchored in the world (judged as moving) or screen-fixed
        rng = np.random.default_rng(seed + 77)
        self.col = np.array(col if col is not None else rng.uniform(0.55, 1.0, 3), F)
        self.col2 = np.array(rng.uniform(0.0, 0.25, 3), F)

    def centre(self, t):
        if self.kind == 'blip':
            mx, my, r = MINIMAP
            a = self.phi + t * self.dphi
            return (mx + r * np.cos(a), my + r * np.sin(a))
        if t == 0 and self.prev_c is not None: return tuple(map(float, self.prev_c))
        return (self.c[0] - (1 - t) * self.d[0], self.c[1] - (1 - t) * self.d[1])

    def half(self):
        if self.kind == 'disc': return (MINIMAP[2] + 2, MINIMAP[2] + 2)
        if self.kind == 'blip': return (11, 11)
        if self.kind == 'text': return (12 * self.size[0] + 2, 16)
        return (self.size[0] / 2, self.size[1] / 2)

    def bbox(self, t):
        cx, cy = self.centre(t)
        hw, hh = self.half()
        m = 4 + (12 if self.glow else 0)
        x0, y0 = int(np.floor(cx - hw - m)), int(np.floor(cy - hh - m))
        x1, y1 = int(np.ceil(cx + hw + m)), int(np.ceil(cy + hh + m))
        return max(x0, 0), max(y0, 0), min(x1, DW), min(y1, DH)

    def shade(self, X, Y, t):
        """colour (h, w, 3) and alpha (h, w) at t"""
        cx, cy = self.centre(t)
        fa = F(self.alpha[0] + (self.alpha[1] - self.alpha[0]) * t)
        col = np.broadcast_to(self.col, X.shape + (3,)).copy()
        if self.kind in ('icon', 'box'):
            hw, hh = self.size[0] / 2, self.size[1] / 2
            sd = sd_box(X, Y, cx, cy, hw, hh, 10.0 if self.kind == 'icon' else 0.0)
            a = np.clip(F(0.5) - sd, 0, 1)
            if self.kind == 'icon':
                a = a * np.where(sd > -3, F(0.5), F(1))
                bar = (np.abs(Y - F(cy + 4)) < 4) & (np.abs(X - F(cx)) < hw / 2)
                dot = np.hypot(X - F(cx - hw / 3), Y - F(cy - hh / 3)) < 6
                col[bar | dot] = self.col2
            if self.glow: a = np.maximum(a, F(self.glow) * np.exp(-np.maximum(sd, 0) / F(3)) * (sd > 0))
        elif self.kind == 'text':
            g = glyphs(self.text[0] if t == 0 else self.text[1], self.size[0])
            gx = np.floor((X - F(cx) + F(g.shape[1] * 2)) / F(4)).astype(int); gy = np.floor((Y - F(cy) + F(14)) / F(4)).astype(int)
            ok = (gx >= 0) & (gx < g.shape[1]) & (gy >= 0) & (gy < 7)
            a = np.zeros(X.shape, F); a[ok] = g[gy[ok], gx[ok]]
        elif self.kind == 'disc':
            r = np.hypot(X - F(cx), Y - F(cy))
            a = np.clip(F(MINIMAP[2] + 0.5) - r, 0, 1)
            th = F(self.rot * t)
            u = F(np.cos(th)) * (X - F(cx)) - F(np.sin(th)) * (Y - F(cy)); w = F(np.sin(th)) * (X - F(cx)) + F(np.cos(th)) * (Y - F(cy))
            col = texture(u, w, self.seed)
            col[r > MINIMAP[2] - 6] = (0.95, 0.95, 0.95)
        elif self.kind == 'blip':
            a = np.clip(F(10.5) - np.hypot(X - F(cx), Y - F(cy)), 0, 1)
        return col, a * fa


class Zone:
    """a rectangle of the current frame (x0, y0, x1, y1) nearer than the background, moving by m display px a frame"""

    def __init__(self, rect, m, seed):
        self.rect, self.m, self.seed = rect, tuple(map(float, m)), seed


class Scene:
    def __init__(self, name, v, elems, zones=(), hdr=False, counter=False, seed=1, still_hud=True, kept_shift=None, zoom=0.0):
        self.name, self.v, self.zones, self.hdr, self.counter, self.seed = name, tuple(map(float, v)), list(zones), hdr, counter, seed
        self.zoom = zoom                                      # the background's horizontal motion v[0] + zoom (x - 1920) at current x
        self.elems = (still_elems() if still_hud else []) + list(elems)
        self.kept_shift = kept_shift                          # the kept coverage moved by (dx, dy) texels (a fault of the inputs)

    def background(self, t):
        X, Y = grid(0, 0, DW, DH)
        s = 1 - t
        # the point p of the current frame is at p - s m(p) at t: so the screen point q shows p = (q + s (v0 - 1920 k)) / (1 - s k)
        k = self.zoom
        img = texture((X + F(s * (self.v[0] - 1920 * k))) / F(1 - s * k), Y + F(s * self.v[1]), self.seed)
        for z in self.zones:
            x0, y0, x1, y1 = z.rect
            ox, oy = s * z.m[0], s * z.m[1]                 # the zone at t: its current rectangle moved back by (1 - t) m
            bx0, by0 = max(int(np.floor(x0 - ox)), 0), max(int(np.floor(y0 - oy)), 0)
            bx1, by1 = min(int(np.ceil(x1 - ox)), DW), min(int(np.ceil(y1 - oy)), DH)
            if bx0 >= bx1 or by0 >= by1: continue
            Xz, Yz = grid(bx0, by0, bx1, by1)
            ins = (Xz + F(ox) >= x0) & (Xz + F(ox) < x1) & (Yz + F(oy) >= y0) & (Yz + F(oy) < y1)
            tz = texture(Xz + F(ox), Yz + F(oy), z.seed)
            sub = img[by0:by1, bx0:bx1]
            sub[ins] = tz[ins]
        return img

    def compose(self, t):
        img = self.background(t)
        lay = np.zeros((DH, DW, 4), F)
        cover = {}
        for e in self.elems:
            x0, y0, x1, y1 = e.bbox(t)
            if x0 >= x1 or y0 >= y1: cover[e.name] = None; continue
            X, Y = grid(x0, y0, x1, y1)
            col, a = e.shade(X, Y, t)
            sl = (slice(y0, y1), slice(x0, x1))
            img[sl] = img[sl] * (1 - a)[..., None] + col * a[..., None]
            lay[sl + (slice(0, 3),)] = lay[sl + (slice(0, 3),)] * (1 - a)[..., None] + col * a[..., None]
            lay[sl + (3,)] = lay[sl + (3,)] * (1 - a) + a
            cover[e.name] = ((x0, y0, x1, y1), a, float(e.alpha[0] + (e.alpha[1] - e.alpha[0]) * t))
        return img, lay, cover

    def frame(self, img):
        if not self.hdr:
            o = np.empty((DH, DW, 4), np.uint8)
            o[..., :3] = np.round(img * 255); o[..., 3] = 255
            return o
        q = np.round(img * 1023).astype(np.uint32)
        return q[..., 0] | q[..., 1] << 10 | q[..., 2] << 20 | np.uint32(3 << 30)

    def build(self):
        t0 = time.time()
        imgs, lays, self.cover = {}, {}, {}
        for t in (0, 0.5, 1):
            img, lay, cov = self.compose(t)
            imgs[t] = self.frame(img); self.cover[t] = cov
            if t != 0.5: lays[t] = np.round(lay * 255).astype(np.uint8)
            del img, lay
        self.prev, self.truth, self.cur = imgs[0], imgs[0.5], imgs[1]
        self.layer = lays[1]
        self.kept = fichain.keep_hud(lays[0])
        if self.kept_shift:
            self.kept = np.roll(self.kept, (self.kept_shift[1], self.kept_shift[0]), (0, 1))
        # LPZ's counter box drawn into the previous frame and marked (ov_mark), the clean pixels under both boxes saved
        sv = []
        prev = self.prev.copy()
        for i, (x, y, w, h) in enumerate(fichain.OV_RECTS):
            sv.append(prev[y:y + h, x:x + w].copy())
            if i == 0 and self.counter:
                if self.hdr: prev[y + 10:y + h - 10, x + 10:x + w - 10] = np.uint32(0xC0000000) | np.uint32(900 << 10)
                else: prev[y + 10:y + h - 10, x + 10:x + w - 10, :3] = (40, 220, 90)
                d = np.zeros((DH, DW), bool)
                d[y:y + h, x:x + w] = (prev[y:y + h, x:x + w] != sv[-1]).reshape(h, w, -1).any(-1)
                self.kept[d.reshape(DH // 2, 2, DW // 2, 2).any((1, 3))] = 191
        self.prev, self.saves = prev, tuple(sv)
        # the game's vectors (render px, current -> previous) and depth (reversed): the zones nearer
        ys, xs = (np.arange(RH, dtype=F) + F(0.5)) * F(DH / RH), (np.arange(RW, dtype=F) + F(0.5)) * F(DW / RW)
        X, Y = np.meshgrid(xs, ys)
        m = np.empty((RH, RW, 2), F); m[..., 0] = F(self.v[0]) + F(self.zoom) * (X - F(1920)); m[..., 1] = self.v[1]
        self.depth = np.full((RH, RW), F(0.02))
        for z in self.zones:
            x0, y0, x1, y1 = z.rect
            ins = (X >= x0) & (X < x1) & (Y >= y0) & (Y < y1)
            m[ins] = z.m; self.depth[ins] = F(0.1)
        self.mv = (-m * np.array([RW / DW, RH / DH], F)).astype(np.float16).astype(F)
        self.build_s = time.time() - t0
        return self

    def mask(self, name, t, thr):
        """the element's alpha above thr at t, whole frame"""
        out = np.zeros((DH, DW), bool)
        c = self.cover[t].get(name)
        if c is None: return out
        (x0, y0, x1, y1), a, fa = c
        out[y0:y1, x0:x1] = a > thr
        return out

    def shape(self, name, t, thr=0.99):
        """the element's shape at t (its alpha over its fade factor above thr): its opaque core whatever the fade"""
        out = np.zeros((DH, DW), bool)
        c = self.cover[t].get(name)
        if c is None: return out
        (x0, y0, x1, y1), a, fa = c
        if fa > 0: out[y0:y1, x0:x1] = a > F(thr * fa)
        return out

    def world_x(self, x0, x1):
        """the background's horizontal motion over display columns x0..x1 (a zoom: v[0] + zoom (x - 1920))"""
        m = [self.v[0] + self.zoom * (x - 1920) for x in (x0, x1)]
        return min(m), max(m)

    def elem(self, name): return [e for e in self.elems if e.name == name][0]


def still_elems(fade=True):
    """the screen-fixed HUD of every scene: the minimap (its inside turns, two blips slide along its ring), bars at the top
    left (under LPZ's counter box), money text at the top right, a box that fades"""
    mx, my, r = MINIMAP
    e = [Elem('minimap', 'disc', (mx, my), seed=91, rot=0.12, world=False),
         Elem('blip1', 'blip', phi=0.3, dphi=0.09, col=(1.0, 0.85, 0.1), world=False),
         Elem('blip2', 'blip', phi=2.2, dphi=-0.06, col=(0.2, 0.9, 1.0), world=False),
         Elem('bar1', 'box', (304, 80), size=(480, 36), col=(0.85, 0.15, 0.15), world=False),
         Elem('bar2', 'box', (304, 150), size=(480, 36), col=(0.15, 0.75, 0.25), world=False),
         Elem('bar3', 'box', (230, 205), size=(330, 22), col=(0.9, 0.9, 0.9), world=False),
         Elem('money', 'text', (3480, 130), size=(14, 0), text=(5, 5), world=False)]
    if fade:
        e.append(Elem('fader', 'box', (1800, 1940), size=(220, 70), alpha=(0.9, 0.45), glow=0.1, col=(0.9, 0.8, 0.5), world=False))
    return e


# ---------------------------------------------------------------- the chain
def kept_image(sc):
    """FSR_PREVZ's kept image: the lab's stand-in (the current frame moved back along its vectors), as check-same.py's
    scenes without the previous frame's own field"""
    lab = os.environ.get('LAB', os.path.expanduser('~/ps5-framegen-testlab'))
    if lab not in sys.path: sys.path.insert(0, lab)
    from lab import methods as M
    M._fichain = fichain
    pair = dict(prev=sc.prev, cur=sc.cur, mv=sc.mv, depth=sc.depth)
    k, _ = M.kept_image(pair, None, dict(render=(RW, RH), display=(DW, DH)), 'standin')
    return k


class Run:
    """one chain on a scene; uim: False (int26), True or a dict of fichain's uimotion overrides"""

    def __init__(self, sc, uim):
        taps = {}

        class Tap(fichain.Chain):
            def dispatch(self, kernel, groups, binds, label=None, src='', push=None):
                lab = label or kernel
                if lab == 'ui_draw': taps['before_draw'] = self.get('output')
                if kernel.startswith('fi_interpolate'): taps['fi'] = kernel
                r = super().dispatch(kernel, groups, binds, label, src, push)
                if lab == 'ui_hold':
                    taps['uim'] = self.get('ui_motion')
                    base = fichain.ui_motion_base(DW, DH, RW, RH)
                    taps['bits'] = self.get('light')[base:base + um.tail_words(DW, DH)]
                return r

        t = time.time()
        if getattr(sc, 'kept_img', None) is None: sc.kept_img = kept_image(sc)
        c = Tap(sc.prev, sc.cur, sc.mv, sc.depth, game=dict(render=(RW, RH), display=(DW, DH)), log=lambda *a: None, snapshots=False,
                hud=sc.layer, hud_prev=sc.kept, ov_saves=sc.saves, prevz=sc.kept_img, uimotion=uim, **INT26)
        c.run()
        self.out = c.get('output')
        self.ctl = c.get('ui_ctl') if uim else None
        self.taps, self.uim, self.sec = taps, uim, time.time() - t
        self.hud_prev = c.get('hud_prev')


def rgb(img, hdr):
    if not hdr: return img[..., :3].astype(np.int32)
    w = img.astype(np.uint32)
    return np.stack([(w >> s) & 1023 for s in (0, 10, 20)], -1).astype(np.int32)


def err(a, b, m, hdr):
    if not m.any(): return float('nan')
    return float(np.abs(rgb(a, hdr)[m] - rgb(b, hdr)[m]).mean())


def model_check(sc, r):
    """the chain's ui_motion words and drawn pixels against uimotion.py's model at the production settings, on the chain's
    own inputs: (ok, text)"""
    B, A, ov = um.pack(sc.layer, r.hud_prev)
    P = um.Planes(B, A)
    rec_t, ctr = um.tiles(B, A, ov, sc.mv.astype(np.float16), DW, DH, P=P)
    recf, rec0, rec1, lists, bits = um.votes(rec_t, B, A, DW, DH, ctr, P=P)
    g = um.unpack(r.taps['uim'], DW, DH)
    bad = []
    if (g['B'] != B).any() or (g['A'] != A).any() or (g['ov'] != ov).any(): bad.append('planes')
    for k, want in (('rec1', rec1), ('rec0', rec0), ('recf', recf)):
        if (g[k] != want).any(): bad.append('records %s (%d tiles)' % (k, int((g[k] != want).any(axis=1).sum())))
    if um.compare_lists(g['lists'], lists): bad.append('lists')
    if (r.taps['bits'] != bits).any(): bad.append('MOVING bits')
    L = um.lay(DW, DH)
    over = [D for D, (s, c) in enumerate(lists) if c > um.K]
    mo, drawn = um.draw(r.taps['before_draw'], sc.cur, sc.layer, recf, lists, DW, DH)
    diff = (mo != r.out) if sc.hdr else (mo != r.out).any(axis=2)
    for D in over: diff[D // L['tx'] * 32:D // L['tx'] * 32 + 32, D % L['tx'] * 32:D % L['tx'] * 32 + 32] = False
    if diff.any(): bad.append('draw (%d pixels)' % int(diff.sum()))
    if (r.ctl[:2 + um.NCTR] != np.array(um.control(ctr), np.uint32)).any(): bad.append('control words')
    st = recf[:, 2] & 15
    fl = (recf[:, 2] >> 4) & um.FLAGS
    text = 'moving %d (voted %d, searched %d) unsure %d held %d (%d by the hold test, %d with their element), %d drawn, overflows %d' % (
        (st == um.MOVING).sum(), ctr[um.C_VOTED], ctr[um.C_SEARCHED], (st == um.UNSURE).sum(), (st == um.HELD).sum(),
        ((fl & um.F_HOLD) != 0).sum(), ((fl & um.F_HELD) != 0).sum(), drawn.sum(), ctr[um.C_OVER])
    return not bad, text + ('' if not bad else '; DIFFERS from the model: ' + ', '.join(bad)), recf, ctr


def tiles_of(m):
    """the tiles (index list) holding pixels of the mask"""
    L = um.lay(DW, DH)
    ys, xs = np.nonzero(m)
    return sorted(set(((ys >> 5) * L['tx'] + (xs >> 5)).tolist()))


def judge_moving(sc, base, r, names, log, step2=False, voted=False, tol=1.0, fading=False, world=False, seam=False):
    """the pass criteria of a moving element (and of several, names): -> list of failed criteria"""
    fails = []
    hdr, big = sc.hdr, (24 if not sc.hdr else 96)
    allcur = np.zeros((DH, DW), bool); allmid = np.zeros((DH, DW), bool)
    for e in sc.elems:
        allcur |= sc.mask(e.name, 1, 0.02); allmid |= sc.mask(e.name, 0.5, 0.01)
    ok_m, mtext, recf, ctr = model_check(sc, r)
    log('    model: %s' % mtext)
    if not ok_m: fails.append('model')
    recf = um.unpack(r.taps['uim'], DW, DH)['recf']          # the criteria judge the run's own records (the model's at production)
    for n in names:
        e = sc.elem(n)
        others_c = np.zeros((DH, DW), bool); others_m = np.zeros((DH, DW), bool)
        for o in sc.elems:
            if o.name != n: others_c |= sc.mask(o.name, 1, 0.02); others_m |= sc.mask(o.name, 0.5, 0.01)
        core = sc.shape(n, 0.5) & ~others_c & ~others_m
        old = sc.mask(n, 1, 0.1) & ~sc.mask(n, 0.5, 0.01) & ~others_c & ~others_m
        want = sc.truth
        if fading:
            # a fading element: the draw copies the current frame's element (B's pixels), not the mid frame's half-faded
            # one, so the core is compared with the current frame at P + d/2
            dx, dy = int(np.floor(e.d[0] / 2 + 0.5)), int(np.floor(e.d[1] / 2 + 0.5))
            want = np.roll(sc.cur, (-dy, -dx), (0, 1))
        em_u, em_b = err(r.out, want, core, hdr), err(base.out, want, core, hdr)
        off = (np.abs(rgb(r.out, hdr) - rgb(want, hdr)) > (48 if not hdr else 192)).any(-1) & core
        eo_u, eo_b = err(r.out, sc.truth, old, hdr), err(base.out, sc.truth, old, hdr)
        vis = old & (np.abs(rgb(sc.cur, hdr) - rgb(sc.truth, hdr)) > big).any(-1)
        def surv(o): return float((np.abs(rgb(o, hdr) - rgb(sc.cur, hdr)) <= (2 if not hdr else 8)).all(-1)[vis].mean()) if vis.any() else 0.0
        su_u, su_b = surv(r.out), surv(base.out)
        # its tiles: those of its opaque core in the current frame
        ts = tiles_of(sc.shape(n, 1))
        st = recf[ts, 2] & 15
        mot = np.array([um.motion(recf[t]) for t in ts], np.float64) / 16.0
        good = (st == um.MOVING) & (np.abs(mot - np.array(e.d)).max(axis=1) <= tol)
        if world:                                             # or the world's motion under the tile, which the tile may take
            L = um.lay(DW, DH)
            for i, t in enumerate(ts):
                lo, hi = sc.world_x((t % L['tx']) * 32, (t % L['tx']) * 32 + 32)
                good[i] |= st[i] == um.MOVING and lo - tol <= mot[i, 0] <= hi + tol and abs(mot[i, 1] - sc.v[1]) <= tol
        flags = recf[ts, 2] >> 4 & um.FLAGS
        log('    %-8s core at mid: %.2f (base %.2f); old place: %.2f (base %.2f), current element left in %.1f%% (base %.1f%%) of %d pixels;'
            ' tiles %d/%d MOVING within %.1f px of (%.1f, %.1f)%s, %d by step 2, %d voted (%d in round 2); core pixels off by over 48 codes: %d of %d' % (
                n, em_u, em_b, eo_u, eo_b, 100 * su_u, 100 * su_b, vis.sum(), good.sum(), len(ts), tol, *e.d, ' or of the world under it' if world else '',
                ((flags & um.F_SEARCHED) != 0).sum(), ((flags & (um.F_VOTED1 | um.F_VOTED2)) != 0).sum(), ((flags & um.F_VOTED2) != 0).sum(),
                off.sum(), core.sum()))
        if not (em_u <= 0.25 * em_b and em_u <= (8 if not hdr else 32)): fails.append('%s: core at mid' % n)
        if not (su_u <= 0.03 and (eo_u <= 0.5 * eo_b or not old.any())): fails.append('%s: old place' % n)
        if not good.all(): fails.append('%s: tiles' % n)
        if step2 and not ((flags & um.F_SEARCHED) != 0).any(): fails.append('%s: not by step 2' % n)
        if voted and not ((flags & um.F_VOTED2) != 0).any(): fails.append('%s: no tile by round 2' % n)
        if seam and off.sum() > 0.002 * core.sum(): fails.append('%s: seam (core pixels off by over 48 codes)' % n)
    still = np.zeros((DH, DW), bool)
    for e in sc.elems:
        if not e.world: still |= sc.mask(e.name, 1, 0.02)
    moving = np.zeros((DH, DW), bool)
    for n in names: moving |= sc.mask(n, 1, 0.01) | sc.mask(n, 0.5, 0.01)
    still &= ~moving
    eq = (r.out == sc.cur) if hdr else (r.out == sc.cur).all(-1)
    f = float(eq[still].mean()) if still.any() else 1.0
    log('    screen-fixed HUD: the current frame in %.4f%% of %d pixels' % (100 * f, still.sum()))
    if f < 1.0: fails.append('screen-fixed HUD')
    return fails


def judge_held(sc, base, r, log):
    ok_m, mtext, recf, ctr = model_check(sc, r)
    recf = um.unpack(r.taps['uim'], DW, DH)['recf']          # the run's own records (the model's at production)
    same = r.out.tobytes() == base.out.tobytes()
    n = int(((recf[:, 2] & 15) == um.MOVING).sum())
    diff = (r.out != base.out) if sc.hdr else (r.out != base.out).any(-1)
    log('    model: %s; output %s the base%s' % (mtext, 'equal to' if same else 'DIFFERS from', '' if same else ' (%d pixels)' % diff.sum()))
    fails = []
    if not ok_m: fails.append('model')
    if not same: fails.append('output not the base\'s')
    if n: fails.append('%d MOVING tiles' % n)
    return fails


# ---------------------------------------------------------------- the scenes
def icon(name, c, d, **kw):
    return Elem(name, 'icon', c, d, **kw)


def scenes():
    """(name, scene factory, kind, judge options, faults)"""
    v = (-150.0, -20.0)
    S = []
    # pass cases
    S.append(('moving', lambda: Scene('moving', v, [icon('icon', (1500, 900), v, seed=3)]), 'moving', dict(names=['icon']),
              [('ui_draw at t = 0 (tn 2: draws where the element was in the previous frame)', dict(tn=2)),
               ('fi_interpolate without the gone test (the base kernel: a second element at the current place)', dict(fi=''))]))
    S.append(('moving-hdr', lambda: Scene('moving-hdr', v, [icon('icon', (1500, 900), v, seed=3)], hdr=True), 'moving', dict(names=['icon']),
              [('ui_draw at t = 0 (tn 2)', dict(tn=2))]))
    vt = (-216.0, -2.0)
    S.append(('lagging', lambda: Scene('lagging', vt, [icon('icon', (2300, 800), (0.7 * vt[0], 0.7 * vt[1]), seed=4)]), 'moving',
              dict(names=['icon'], step2=True), []))
    S.append(('fading', lambda: Scene('fading', v, [icon('icon', (1200, 1300), v, alpha=(0.35, 1.0), glow=0.12, seed=5)]), 'moving',
              dict(names=['icon'], fading=True,
                   limit=(['icon: tiles'],
                          'NOT what DESIGN.md asks (a fading icon must pass; the owner\'s decision 1): every tile is MOVING and the '
                          'drawn pixels are B\'s, but the kept coverage of the half-transparent element is 2 texels (4 display px) '
                          'narrower on each side across than the current one (measured: B x -18..17, A x -16..15 half-size texels '
                          'around the element; 1036 against 868 texels), so at its sides step 2 finds a shift of 4 px toward its '
                          'centre that fits better than the world\'s motion: two tiles move 4 px off, and the drawn element has a '
                          'tear of about 2 px for one generated frame')), []))
    # two elements whose mid places share a tile, from two zones of other motions: tile (64, 24) at 4K px (2048, 768)
    m1, m2 = (-180.0, 0.0), (0.0, 170.0)
    # a: mid (2058, 784), current (1968, 784); b: mid (2084, 790), current (2084, 875); each current place more than a
    # misfit window away from the other element in either frame
    S.append(('two', lambda: Scene('two', (60.0, 0.0), [icon('a', (1968, 784), m1, size=(24, 24), seed=6),
                                                        icon('b', (2084, 875), m2, size=(24, 24), seed=7)],
                                   zones=[Zone((1700, 560, 2040, 840), m1, 31), Zone((2041, 841, 2400, 1120), m2, 32)]),
              'moving', dict(names=['a', 'b']), []))
    # a tall marker whose lower tiles lie over a zone moving the other way: their own candidates point away from the
    # element and step 2 finds no element in its window, so the vote must carry the motion down two rows
    mv_ = (-110.0, 0.0)
    S.append(('vote', lambda: Scene('vote', mv_, [icon('icon', (2600, 1100 + 4), mv_, size=(56, 116), seed=8)],
                                    zones=[Zone((2350, 1104, 3000, 1400), (330.0, 0.0), 33)]), 'moving', dict(names=['icon'], voted=True),
              [('a vote of one round', dict(votes=1)),
               ('STILL without the zero-fit test (tiles_rules 6)', dict(tiles_rules=um.R_STEP2 | um.R_ZEROFIT)),
               ('a fitting zero not STILL, #163\'s order (tiles_rules 3: the fading box moves with the world)', dict(tiles_rules=um.R_STILLFIT | um.R_STEP2))]))
    # the edge the picture leaves through: the current place within half a vector of the left edge
    # HUDFALL's fallback fires where the current frame's tap is off screen and the previous frame's lies on the kept element:
    # at a gone pixel P that needs P < |v|/2 and P + |v|/2 inside the previous place, so an element that lags the world
    ve = (-200.0, 0.0)
    S.append(('edge', lambda: Scene('edge', ve, [icon('icon', (32, 1000), (0.7 * ve[0], 0.0), seed=9)]), 'moving', dict(names=['icon'], step2=True),
              [('fi_interpolate_uim keeping HUDFALL\'s fallback and the light rule at gone pixels (_uimk)', dict(fi='_uimk'))]))
    # a seam: one wide element over vectors that grow across it (a zoom), so its tiles' motions differ by fractions of a pixel
    kz = 0.02
    S.append(('seam', lambda: Scene('seam', (-150.0, -20.0), [icon('wide', (2400, 700), (-150.0 + kz * 480, -20.0), size=(220, 40), seed=12)], zoom=kz),
              'moving', dict(names=['wide'], world=True, seam=True,
                             limit=(['wide: seam (core pixels off by over 48 codes)'],
                                    'a known limit (v1\'s, unchanged by the hold): each tile is a translation of B\'s pixels by its own d / 2 rounded to a '
                                   'display px, and the tiles of a rigid element take the world\'s motion under them (here 4.5 px '
                                   'apart across 220 px): the element is stretched by about 1 px at its ends and a band of a tile '
                                   'is 0.6 px off the rigid shift, which the bound (0.2% of the core off by over 48 codes) does not '
                                   'allow; a fractional d gives that much on its own (lagging: 0.8%, not bounded there). ui_draw '
                                   'without round 0\'s tile test changes 188 drawn pixels here but not the count, so no picture '
                                   'criterion of this scene separates it: it is caught only by the model. With the hold test no '
                                   'other scene can: a pixel an entry reaches outside its own tile lies in that tile\'s misfit '
                                   'window, where every texel of UI is explained by its motion (or the tile is held), so without '
                                   'the tile test only UI that the entry\'s motion explains too is drawn: a neighbouring MOVING tile\'s '
                                   '(here motions 0.6 px apart) or a sliver of the same element in a tile that is not MOVING')),
              [('ui_draw without round 0\'s tile test (draw rules 2)', dict(draw_rules=2))]))
    # negative controls
    # an icon moving with the world shares a tile with a still 20 x 20 label (100 texels): the hold test holds the tiles whose
    # windows hold the label (still UI the icon's motion does not explain, v1 moved it with the icon), the element's hold the
    # icon's other tiles, so the icon is held whole, as int27 holds it
    S.append(('shared', lambda: Scene('shared', v, [icon('icon', (1500, 900), v, seed=3),
                                                     Elem('label', 'box', (1500 + 44, 900 - 10), size=(20, 20), col=(1, 1, 1), world=False)]),
              'held', {},
              [('neither the hold test nor the element\'s hold (v1: tiles_rules 7, vote_hold 0, flood 0)', dict(tiles_rules=7, vote_hold=0, flood=0)),
               ('without the element\'s hold (flood 0: the icon torn, the tiles without the label moved)', dict(flood=0))]))
    # a still speck of 4 x 4 px (4 texels of A and B) beside a moving icon, in a tile of its own inside the icon's windows: one
    # texel the icon's motion does not explain holds (the dilations are the hold test's tolerance, not a count)
    S.append(('speck', lambda: Scene('speck', v, [icon('icon', (1500, 900), v, seed=3),
                                                   Elem('speck', 'box', (1542, 892), size=(4, 4), col=(1, 1, 1), world=False)]),
              'held', {},
              [('the hold test allowing 4 texels (hold_max 4: the speck\'s tile moves with the icon)', dict(hold_max=4))]))
    # a 20 x 20 label popping in beside a moving icon (B only, nothing of it in A): the unexplained count
    S.append(('popin-beside', lambda: Scene('popin-beside', v, [icon('icon', (1500, 900), v, seed=3),
                                                                 Elem('label', 'box', (1544, 890), size=(20, 20), col=(1, 1, 1), alpha=(0.0, 1.0), world=False)]),
              'held', {},
              [('the hold test without its unexplained count (tiles_rules 15, vote_hold 1)', dict(tiles_rules=15, vote_hold=1))]))
    # an icon lagging the world by 30% at 21 px a frame: its tiles take motions up to 6 px apart (v1 drew it torn); the still
    # count (its old place overlaps its new one) holds it, whole
    S.append(('slow-lag', lambda: Scene('slow-lag', (-21.0, -7.0), [icon('icon', (1500, 900), (-15.0, -5.0), seed=3)]),
              'held', {},
              [('the hold test without its still count (tiles_rules 23, vote_hold 2)', dict(tiles_rules=23, vote_hold=2))]))
    S.append(('subtitle', lambda: Scene('subtitle', (-200.0, 0.0), [Elem('sub', 'text', (1920, 1800), size=(30, 0), text=(11, 12), world=False)]),
              'held', {}, []))
    S.append(('minimap-blip', lambda: Scene('minimap-blip', v, [Elem('wblip', 'icon', (MINIMAP[0] + 120, MINIMAP[1] - 60), v, size=(26, 26), seed=10)]),
              'held', {}, []))
    S.append(('pop-in', lambda: Scene('pop-in', v, [icon('icon', (1500, 900), v, alpha=(0.0, 1.0), seed=3)]), 'held', {}, []))
    S.append(('ov-mark', lambda: Scene('ov-mark', v, [icon('icon', (300, 24), v, size=(60, 28), seed=3)], counter=True), 'held', {}, []))
    S.append(('other-frame', lambda: Scene('other-frame', v, [icon('icon', (1500, 900), v, prev_c=(1900, 1250), seed=3)]), 'held', {}, []))
    S.append(('jitter', lambda: Scene('jitter', v, [Elem('icon', 'icon', (1500, 900), prev_c=(1502, 900), seed=3, world=False)]), 'held', {}, []))
    return S


def identity_scenes():
    """5.1.2 on synthetic scenes: screen-fixed HUD only, panning and turning, with LPZ's counter off and on"""
    return [('pan', lambda: Scene('pan', (-150.0, -40.0), [], seed=2)),
            ('turn, counter on', lambda: Scene('turn-counter', (-260.0, 0.0), [], counter=True, seed=3)),
            ('turn, HDR, counter on', lambda: Scene('turn-hdr', (220.0, 10.0), [], hdr=True, counter=True, seed=4)),
            ('still camera, counter on', lambda: Scene('still', (0.0, 0.0), [], counter=True, seed=5))]


def run_case(name, make, kind, opts, faults, log):
    """-> (the case's failed criteria, its known limit or None, [(fault, the criteria that caught it)]). A fault counts as
    caught only by a criterion the case passes without it, never by 'model': the model runs at the production settings, so
    it differs from every fault of a push word by construction (said, not counted)."""
    opts = dict(opts)
    limit = opts.pop('limit', None)                 # (the criteria it allows to fail, fnmatch patterns; why), or None
    sc = make().build()
    log('%s (%s, v (%.0f, %.0f)%s): scene %.0f s' % (name, 'SDR' if not sc.hdr else 'HDR', *sc.v, ', counter on' if sc.counter else '', sc.build_s))
    base = Run(sc, False)
    r = Run(sc, True)
    log('    chains: %.0f s and %.0f s (%s)' % (base.sec, r.sec, r.taps['fi']))
    judge = (lambda rr, lg: judge_moving(sc, base, rr, log=lg, **opts)) if kind == 'moving' else (lambda rr, lg: judge_held(sc, base, rr, lg))
    fails = judge(r, log)
    import fnmatch
    other = [f for f in fails if not (limit and any(fnmatch.fnmatchcase(f, a) for a in limit[0]))]
    log('  %s: %s%s' % (name, 'PASS' if not fails else 'FAIL (%s)' % '; '.join(fails),
                        '' if not fails else ': ' + limit[1] if limit and not other else ''))
    if limit and fails and other: log('    criteria outside the known limit: %s' % '; '.join(other))
    if limit and fails and not other: fails = ['LIMIT'] + fails
    fres = []
    for what, over in faults:
        rf = Run(sc, over)
        ff = judge(rf, lambda s: log('  ' + s))
        caught = [f for f in ff if f not in fails and f != 'model']   # ('LIMIT' never comes from a judge)
        log('    fault "%s": %s%s' % (what, 'caught (%s)' % '; '.join(caught) if caught else 'NOT CAUGHT',
                                    ' (the model differs too)' if 'model' in ff else ''))
        fres.append((what, caught))
    return fails, limit, fres


def main(argv):
    log = lambda s: print(s, flush=True)
    sel = [a for a in argv if not a.startswith('-')]
    fails, limits, missed, n, nf = 0, 0, 0, 0, 0
    for name, make, kind, opts, faults in scenes():
        if sel and name not in sel: continue
        f, limit, fr = run_case(name, make, kind, opts, faults, log)
        n += 1; nf += len(fr); missed += sum(1 for _, ff in fr if not ff)
        if f and f[0] == 'LIMIT': limits += 1          # failed only by the criteria its limit allows
        elif f: fails += 1
    log('%d cases, %d failed, %d failed as a known limit; %d of %d faults not caught' % (n, fails, limits, missed, nf))
    return 1 if fails or missed else 2 if limits else 0     # a known limit is not a pass (DESIGN.md asks for them)


class CapScene(Scene):
    """A console capture with both frames whole (FSR_SEQ=in; out/fsrtest_in3_manifest.json names its images): its frames,
    vectors and depth, with the screen-fixed HUD of still_elems() composited into both frames as the layer says (the game's
    own HUD in those frames has no layer here: it is scene to the chain, as on the console where the layer misses it)"""

    def __init__(self, folder, manifest, counter=False):
        Scene.__init__(self, os.path.basename(folder.rstrip('/')), (0.0, 0.0), [], counter=counter)
        self.folder, self.manifest = folder, manifest

    def build(self):
        import json
        t0 = time.time()
        M = json.load(open(self.manifest))
        E = {e['name']: e for e in M['images']}
        raw = lambda n: ref.console(self.folder, E[n]).levels[0]
        prev, cur = raw('previous_full'), raw('current_full')
        assert prev.dtype == np.uint8 and prev.shape == (DH, DW, 4), 'an SDR capture of 3840 x 2160 frames'
        self.mv = np.ascontiguousarray(raw('game_vectors')).view('<f2').reshape(RH, RW, 2).astype(F)
        self.depth = np.ascontiguousarray(raw('game_depth')).view('<f4').reshape(RH, RW)
        lays, self.cover = {}, {}
        for t, fr in ((0, prev), (1, cur)):
            img = fr[..., :3].astype(F) / F(255)
            lay = np.zeros((DH, DW, 4), F)
            cov = {}
            for e in self.elems:
                x0, y0, x1, y1 = e.bbox(t)
                X, Y = grid(x0, y0, x1, y1)
                col, a = e.shade(X, Y, t)
                sl = (slice(y0, y1), slice(x0, x1))
                img[sl] = img[sl] * (1 - a)[..., None] + col * a[..., None]
                lay[sl + (slice(0, 3),)] = lay[sl + (slice(0, 3),)] * (1 - a)[..., None] + col * a[..., None]
                lay[sl + (3,)] = lay[sl + (3,)] * (1 - a) + a
                cov[e.name] = ((x0, y0, x1, y1), a, float(e.alpha[0] + (e.alpha[1] - e.alpha[0]) * t))
            if t == 0: self.prev = self.frame(img)
            else: self.cur = self.frame(img)
            lays[t] = np.round(lay * 255).astype(np.uint8); self.cover[t] = cov
        self.truth, self.layer, self.kept = None, lays[1], fichain.keep_hud(lays[0])
        sv, prev = [], self.prev.copy()
        for i, (x, y, w, h) in enumerate(fichain.OV_RECTS):
            sv.append(prev[y:y + h, x:x + w].copy())
            if i == 0 and self.counter:
                prev[y + 10:y + h - 10, x + 10:x + w - 10, :3] = (40, 220, 90)
                d = np.zeros((DH, DW), bool)
                d[y:y + h, x:x + w] = (prev[y:y + h, x:x + w] != sv[-1]).reshape(h, w, -1).any(-1)
                self.kept[d.reshape(DH // 2, 2, DW // 2, 2).any((1, 3))] = 191
        self.prev, self.saves = prev, tuple(sv)
        self.build_s = time.time() - t0
        return self


def identity(log, sel=(), captures=(), manifest=None):
    """check-same.py uimotion: int26's chain and int26 + FSR_UIMOTION=1 on scenes with screen-fixed HUD only, which must
    give the same output bit for bit with no MOVING tile: the synthetic scenes, then console captures (captures: folders of
    FSR_SEQ=in captures, manifest: their build's), each with LPZ's counter off and on. Then the negative control: a
    world-anchored icon in the same scene must make the outputs differ. -> (cases, fails)"""
    cases = fails = 0
    todo = [('synthetic, ' + n, mk) for n, mk in identity_scenes() if not sel or n in sel]
    for d in captures:
        for counter in (False, True):
            todo.append(('%s, counter %s' % (os.path.basename(d.rstrip('/')), 'on' if counter else 'off'),
                         (lambda d=d, counter=counter: CapScene(d, manifest, counter))))
    for name, make in todo:
        sc = make().build()
        base, r = Run(sc, False), Run(sc, True)
        f = judge_held(sc, base, r, lambda s: log('    ' + s))
        log('  %-58s %s  (%.0f + %.0f s)' % (name, 'same' if not f else 'DIFFERENT: ' + '; '.join(f), base.sec, r.sec))
        cases += 1; fails += bool(f)
    # the negative control: the pan scene with a world-anchored icon; the outputs must differ, and only by the icon
    sc = Scene('pan-icon', (-150.0, -40.0), [icon('icon', (1500, 900), (-150.0, -40.0), seed=3)], seed=2).build()
    base, r = Run(sc, False), Run(sc, True)
    diff = (r.out != base.out).any(-1)
    near = sc.mask('icon', 1, 0.0) | sc.mask('icon', 0.5, 0.0)
    ys, xs = np.nonzero(near)
    box = np.zeros_like(near); box[max(ys.min() - 2, 0):ys.max() + 3, max(xs.min() - 2, 0):xs.max() + 3] = True
    ok = diff.any() and not (diff & ~box).any()
    log('  %-58s %s  (%d pixels differ, %d outside the icon\'s two places)' % ('control: the pan scene with a moving icon',
                                                                            'differs, as it must' if ok else 'FAILED', diff.sum(), (diff & ~box).sum()))
    cases += 1; fails += not ok
    return cases, fails


# ---------------------------------------------------------------- check-fg.py's stage ui on synthetic captures
def fake_capture(sc, r, M, folder, corrupt=None, cfg=None):
    """the files the injector writes for FSR_CAP=ui (manifest M's entries), from a chain run r of scene sc, as it names
    them (img<index>_<stored w>x<stored h>_f<format>.bin; in HDR the frames' copies, which are no capture images, by
    2_10_10_10 and with the display's words; the layer, a capture image, RGBA8): the ui_motion buffer, the vectors window,
    the frames' and the layer's window, hud_previous_pairs; and consts.bin with the constants and counters check-fg.py's
    check() wants (cfg: the check-fg module). corrupt(name, array): a fault (corrupt(name, None): whether it changes name)."""
    import json
    U = M['uimotion']; C = U['capture']
    E = {e['name']: e for e in M['images']}
    (rx, ry, rw, rh), (dx, dy, dw, dh) = C['render'], C['display']
    words = np.zeros(E[C['motion']]['stored_w'] * E[C['motion']]['stored_h'], np.uint32)
    u = np.asarray(r.taps['uim'], np.uint32).ravel()
    words[:u.size] = u
    win = lambda a: np.ascontiguousarray(a[dy:dy + dh, dx:dx + dw])
    arrays = {C['motion']: words.reshape(E[C['motion']]['stored_h'], -1),
              C['vectors']: sc.mv[ry:ry + rh, rx:rx + rw].astype(np.float16),
              C['previous']: win(sc.prev), C['current']: win(sc.cur), C['output']: win(r.out), C['layer']: win(sc.layer),
              C['kept']: fichain.hud_pairs(sc.layer, r.hud_prev)}
    frames = (C['previous'], C['current'], C['output'])
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder): os.remove(os.path.join(folder, f))
    for n, a in arrays.items():
        if corrupt and corrupt(n, None): a = corrupt(n, a.copy())
        e = E[n]
        fmt = 50 if sc.hdr and n in frames else e['fmt']
        c = {20: 1, 29: 2, 56: 4, 5: 1, 50: 1}[fmt]
        dt = {20: np.uint32, 29: np.float16, 56: np.uint8, 5: np.uint8, 50: np.uint32}[fmt]
        full = np.zeros((e['stored_h'], e['stored_w'], c), dt)
        a = a.reshape(a.shape[0], a.shape[1], -1)
        assert a.dtype == dt and a.shape[2] == c, (n, a.dtype, a.shape)
        full[:min(a.shape[0], e['stored_h']), :min(a.shape[1], e['stored_w'])] = a[:e['stored_h'], :e['stored_w']]
        full.tofile(os.path.join(folder, 'img%d_%dx%d_f%d.bin' % (e['index'], e['stored_w'], e['stored_h'], fmt)))
    if cfg is not None:                                        # as check-fg.py's synthetic(): its record of the manifest's game
        game = {k: tuple(v) if isinstance(v, list) else v for k, v in M['game'].items()}
        rec = cfg.fgcap.record(game, hdr=sc.hdr, **cfg.record_options(M))
        consts = bytearray(48 * (M['counter_slot'] + 1))
        consts[48 * M['const_slot']:48 * M['const_slot'] + len(rec.cb_fi)] = rec.cb_fi
        for key, sl in M.get('pyramid_slots', {}).items():
            m = fichain.uniform_members('fi_compute_inpainting_pyramid_atlas', 1)
            consts[48 * sl:48 * sl + m['bytes']] = fichain.pack(m['members'], m['bytes'], rec.cb_pyr_rows[key][1])
        import struct
        struct.pack_into('<2I', consts, 48 * M['counter_slot'], 0, 100)   # SPD back at 0, 100 frames since the reset
        open(os.path.join(folder, 'consts.bin'), 'wb').write(bytes(consts))
    json.dump(M, open(os.path.join(folder, 'manifest.json'), 'w'))


def capture_selftest(manifest, folder, log=print):
    """check-fg.py's stage ui (ui_stage) on synthetic captures made from the self-test's scenes through fichain's chain: a
    moving icon (SDR and HDR) and a lagging one must pass, the whole check (check-fg.py's check()) too, the icon held whole
    beside a still label (shared) must be inconclusive (no MOVING tile), and every fault must fail the stage (a chain fault,
    or a word of the capture changed)"""
    import json, importlib.util
    M = json.load(open(manifest))
    assert (M['width'], M['height'], tuple(M['render'])) == (DW, DH, (RW, RH)), 'a 60% manifest (3840x2160, 2304x1296)'
    spec = importlib.util.spec_from_file_location('check_fg', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'check-fg.py'))
    cfg = importlib.util.module_from_spec(spec); spec.loader.exec_module(cfg)
    S = {n: mk for n, mk, k, o, f in scenes()}
    L = um.lay(DW, DH)
    bad = 0
    def judge(what, sc, r, want, corrupt=None):
        nonlocal bad
        fake_capture(sc, r, M, folder, corrupt, cfg)
        lines = []
        v = cfg.ui_stage(folder, M, lines.append)
        good = v == want
        bad += not good
        log('  %-64s %-12s %s' % (what, v, 'as it must' if good else 'WRONG (wanted %s)' % want))
        for l in lines:
            if not good or 'FAIL' in l: log('      ' + l.strip())
        if want == 'ok':                                    # and the whole check as a capture is judged (check-fg.py <folder> <manifest>)
            lines = []
            res, ok = cfg.check(folder, os.path.join(folder, 'manifest.json'), lines.append, hdr=sc.hdr)
            good = ok and res == {'ui': 'ok'}
            bad += not good
            log('  %-64s %-12s %s' % ('check-fg.py%s <capture> <manifest>' % (' --hdr' if sc.hdr else ''), lines[-1].split(': ', 1)[-1][:12] if lines else '',
                                     'as it must (%s)' % ', '.join('%s %s' % kv for kv in res.items()) if good else 'WRONG: %s' % res))
            if not good: log('\n'.join('      ' + l for l in lines))
    for name in ('moving', 'moving-hdr', 'lagging', 'shared'):
        sc = S[name]().build()
        r = Run(sc, True)
        log('%s (%s, chain %.0f s):' % (name, 'HDR' if sc.hdr else 'SDR', r.sec))
        if name == 'shared':                                # held whole: nothing MOVING to judge, and the faults that move it
            judge('the capture as the chain wrote it (held: no MOVING tile)', sc, r, 'inconclusive')
            judge('fault: without the element\'s hold (flood 0)', sc, Run(sc, dict(flood=0)), 'FAIL')
            judge('fault: neither the hold test nor the element\'s hold (v1)', sc, Run(sc, dict(tiles_rules=7, vote_hold=0, flood=0)), 'FAIL')
            continue
        judge('the capture as the chain wrote it', sc, r, 'ok')
        if name == 'moving-hdr':
            judge('fault: ui_draw at t = 0 (tn 2)', sc, Run(sc, dict(tn=2)), 'FAIL')
        if name != 'moving': continue
        C = M['uimotion']['capture']
        e = sc.elem('icon')
        bx, by = int(e.c[0]) // 2, int(e.c[1]) // 2                      # a B texel of the icon (half resolution)
        t_ic = (int(e.c[1]) // 32) * L['tx'] + int(e.c[0]) // 32
        def word_fault(fn):
            def f(n, a):
                if a is None: return n == C['motion']
                w = a.reshape(-1); fn(w); return a
            return f
        def flip_b(w): w[L['b'] + by * L['pw'] + (bx >> 5)] ^= np.uint32(1 << (bx & 31))
        def rec1_motion(w): w[L['t1'] + 4 * t_ic] += np.uint32(32)
        def rec0_state(w): w[L['t0'] + 4 * t_ic + 2] = (w[L['t0'] + 4 * t_ic + 2] & np.uint32(~15 & 0xffffffff)) | np.uint32(um.UNSURE)
        def recf_state(w): w[L['t2'] + 4 * t_ic + 2] = (w[L['t2'] + 4 * t_ic + 2] & np.uint32(~15 & 0xffffffff)) | np.uint32(um.HELD)
        def counter(w): w[L['ctr'] + um.C_MOVING] += np.uint32(1)
        def lists(w):
            D = int(np.nonzero(w[L['cnt']:L['cnt'] + L['nt']])[0][0]); w[L['cnt'] + D] += np.uint32(1)
        def out_px(n, a):
            if a is None: return n == C['output']
            (dx, dy, dw, dh) = C['display']
            x, y = int(e.c[0] - e.d[0] / 2) - dx, int(e.c[1] - e.d[1] / 2) - dy     # the icon's middle at t = 1/2
            a[y:y + 3, x:x + 3] ^= np.uint8(0x40); return a
        for what, f in (('one B bit of the icon flipped', word_fault(flip_b)),
                        ('the icon tile\'s motion in round 1\'s record 2 px off', word_fault(rec1_motion)),
                        ('the icon tile\'s state after round 2 UNSURE', word_fault(rec0_state)),
                        ('the icon tile\'s final state HELD', word_fault(recf_state)),
                        ('the MOVING counter one more', word_fault(counter)),
                        ('a list one entry longer', word_fault(lists)),
                        ('nine drawn pixels of the output changed', out_px)):
            judge('fault: ' + what, sc, r, 'FAIL', f)
        for what, over in (('fault: ui_draw at t = 0 (tn 2)', dict(tn=2)), ('fault: fi_interpolate without the gone test', dict(fi=''))):
            judge(what, sc, Run(sc, over), 'FAIL')
    log('stage ui on synthetic captures: %s' % ('every case as it must' if not bad else '%d WRONG' % bad))
    return bad

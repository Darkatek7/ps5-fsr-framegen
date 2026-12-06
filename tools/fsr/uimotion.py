# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_UIMOTION=1's model: tools/fsr/ui_motion.comp's four passes in numpy, bit for bit (the kernel's header says what they
do; the idea and the rules are ps5-mvfg's UI motion, PR #163 by VibePorter, Swordpdf/ps5-mvfg f590735, GPL-3.0-or-later;
out/keep/run100/uimotion/DESIGN.md has the design). Integers throughout, as the kernel computes: motions in 1/16 display px,
shifts at half resolution (d + 16) >> 5. Where the GPU's order is free (the vote's atomics fill a list's slots in any order)
the model gives sets, and ui_draw sorts a list by its tiles first.

    import uimotion as um
    B, A, ov = um.pack(layer, kept)                   # layer (dh, dw, 4) uint8, kept (dh / 2, >= dw / 2) uint8
    rec, ctr = um.tiles(B, A, ov, vectors, dw, dh)    # vectors (rh, rw, 2) float16: the copy FSR reads
    recf, rec0, rec1, lists, bits = um.votes(rec, B, A, dw, dh, ctr)   # both rounds and the element's hold (recf: final)
    out, drawn = um.draw(out, cur, layer, recf, lists, dw, dh)
    um.unpack(words, dw, dh)                          # the ui_motion buffer's words -> the same parts
"""
import numpy as np

K = 8
NONE, STILL, MOVING, UNSURE, HELD = 0, 1, 2, 3, 4
F_EARLY, F_FIXED, F_STEP2, F_SEARCHED, F_VOTED1, F_VOTED2, F_ELEMENT, F_ZEROFIT, F_HOLD, F_HELD = 1, 2, 4, 8, 16, 32, 64, 128, 256, 512
FLAGS = 0xfff                                          # a record's flags: bits 4..15 of its third word
C_UI, C_MOVING, C_VOTED, C_SEARCHED, C_UNSURE, C_OVER, C_STEP2, C_EARLY, C_HELD, C_HOLD = range(10)
NCTR = 10
COUNTERS = ('ui', 'moving', 'voted', 'searched', 'unsure', 'overflows', 'step2', 'early', 'held', 'hold')
R_STILLFIT, R_STEP2, R_ZEROFIT, R_HOLDS, R_HOLDU = 1, 2, 4, 8, 16   # STILL needs a fitting zero; step 2; a fitting zero is
                                                       # STILL; the hold test's still count; its unexplained count
RULES = R_STILLFIT | R_STEP2 | R_ZEROFIT | R_HOLDS | R_HOLDU
HOLD_S, HOLD_U = 1, 2                                  # the hold test's two counts (what=)
HOLD_MAX = 0                                           # texels of unexplained UI a moving tile's window may hold: none (the
                                                       # dilations are the tolerance); a push word (bits 8 to 15 of ui_tiles's
                                                       # rules and ui_vote's flags), check-ui.py's fault 4
HOLD_LINK = 256                                        # the element's hold: adjacent motions within 16 display px per axis
HR, HIT = 7, 14                                        # its reach: a box of 15 x 15 tiles, 14 steps
LIMIT = 4000.0                                         # mv_check.comp's bound on a vector's length, render px
A_T, M_T, LAYER_T = 0.9, 0.6, 0.02                     # A: kept above 0.9; ov_mark's mark 0.6 .. 0.9; IsHudPixel's 0.02
F32 = np.float32


def f32bits(x): return int(np.array(x, F32).view('<u4'))


def lay(dw, dh):
    """the buffer's layout in words (ui_motion.comp's lay)"""
    L = dict(pw=((dw >> 1) + 31) >> 5, h2=dh >> 1, tx=(dw + 31) >> 5, ty=(dh + 31) >> 5)
    L['nt'] = L['tx'] * L['ty']; L['tw'] = (L['tx'] + 31) >> 5
    L['b'] = 0; L['a'] = L['pw'] * L['h2']; L['ov'] = 2 * L['pw'] * L['h2']
    L['t0'] = L['ov'] + L['nt']; L['t1'] = L['t0'] + 4 * L['nt']; L['t2'] = L['t1'] + 4 * L['nt']; L['cnt'] = L['t2'] + 4 * L['nt']
    L['lst'] = L['cnt'] + L['nt']; L['ctr'] = L['lst'] + K * L['nt']; L['words'] = L['ctr'] + 16
    return L


def tail_words(dw, dh): return lay(dw, dh)['ty'] * lay(dw, dh)['tw']        # the MOVING bits in the light buffer


# ---------------------------------------------------------------- ui_pack
def unorm8(k): return np.asarray(k, F32) / F32(255.0)


def pack(layer, kept, a_t=A_T, m_t=M_T):
    """B: the layer's coverage at half resolution (hud_keep.comp's rule), A: kept above a_t, ov: per tile 1 where a kept
    texel lies in (m_t, a_t] (ov_mark's mark)"""
    dh, dw = layer.shape[:2]
    h2, w2 = dh >> 1, dw >> 1
    m = layer[:2 * h2, :2 * w2].max(axis=2).reshape(h2, 2, w2, 2).max(axis=(1, 3))
    B = unorm8(m) > F32(LAYER_T)
    k = unorm8(kept[:h2, :w2])
    A = k > F32(a_t)
    mark = (k > F32(m_t)) & ~A
    L = lay(dw, dh)
    mp = np.zeros((L['ty'] * 16, L['tx'] * 16), bool); mp[:h2, :w2] = mark
    ov = mp.reshape(L['ty'], 16, L['tx'], 16).any(axis=(1, 3)).astype(np.uint32).ravel()
    return B, A, ov


# ---------------------------------------------------------------- the misfit
class Planes:
    """B and A with a zero margin, so that any window is a slice"""
    M = 4200                                          # beyond the largest shift a vector of LIMIT px gives (4000 * 2 * 16 / 32 ... ) and the windows

    def __init__(self, B, A):
        self.h, self.w = B.shape
        m = self.M
        self.B = np.zeros((self.h + 2 * m, self.w + 2 * m), bool); self.B[m:m + self.h, m:m + self.w] = B
        self.A = np.zeros_like(self.B); self.A[m:m + self.h, m:m + self.w] = A

    def win(self, P, y0, x0, nh, nw):
        m = self.M
        y0, x0 = y0 + m, x0 + m
        if y0 < 0 or x0 < 0 or y0 + nh > P.shape[0] or x0 + nw > P.shape[1]:
            out = np.zeros((nh, nw), bool)
            ys, xs = max(y0, 0), max(x0, 0)
            ye, xe = min(y0 + nh, P.shape[0]), min(x0 + nw, P.shape[1])
            if ye > ys and xe > xs: out[ys - y0:ye - y0, xs - x0:xe - x0] = P[ys:ye, xs:xe]
            return out
        return P[y0:y0 + nh, x0:x0 + nw]

    def misfit(self, tx, ty, s):
        y0, x0 = ty * 16 - 16, tx * 16 - 16
        b = self.win(self.B, y0, x0, 48, 48)
        a = self.win(self.A, y0 - s[1], x0 - s[0], 48, 48)
        return int(np.count_nonzero(a ^ b))


def hs(d): return ((d[0] + 16) >> 5, (d[1] + 16) >> 5)
def ge1(d): return abs(d[0]) >= 16 or abs(d[1]) >= 16 or d[0] * d[0] + d[1] * d[1] >= 256


def hold_counts(P, tx, ty, s):
    """the hold test's counts at shift s (texels) over the tile's window: (still, unexplained). still: B's texels that A has
    at the same place and that lie farther than 1 texel (Chebyshev) from A moved by s; unexplained: B's texels farther than
    2 texels from A moved by s"""
    y0, x0 = ty * 16 - 16, tx * 16 - 16
    b = P.win(P.B, y0, x0, 48, 48)
    a0 = P.win(P.A, y0, x0, 48, 48)
    a = P.win(P.A, y0 - s[1] - 2, x0 - s[0] - 2, 52, 52)
    d1 = np.zeros((48, 48), bool); d2 = np.zeros((48, 48), bool)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            sl = a[2 + dy:50 + dy, 2 + dx:50 + dx]
            d2 |= sl
            if abs(dy) <= 1 and abs(dx) <= 1: d1 |= sl
    return int(np.count_nonzero(b & a0 & ~d1)), int(np.count_nonzero(b & ~d2))


def hold(P, tx, ty, d, what, hmax=HOLD_MAX):
    """whether the hold test holds the tile at motion d (1/16 display px); what: HOLD_S | HOLD_U, the counts it applies;
    either count above hmax holds it"""
    if not what: return False
    st, un = hold_counts(P, tx, ty, hs(d))
    return bool((what & HOLD_S and st > hmax) or (what & HOLD_U and un > hmax))


def world(V, q, dw, dh, limit2):
    rh, rw = V.shape[:2]
    rx, ry = min(q[0] * rw // dw, rw - 1), min(q[1] * rh // dh, rh - 1)
    v = V[ry, rx].astype(F32)
    if not np.all(np.isfinite(v)): return (0, 0)
    l2 = F32(v[0] * v[0]) + F32(v[1] * v[1])          # each square exact, the sum rounded once (precise)
    if l2 > limit2: return (0, 0)
    vq = [int(np.trunc(F32(-x) * F32(64.0))) for x in v]
    out = []
    for c, (dn, rn) in zip(vq, ((dw, rw), (dh, rh))):
        a = (abs(c) * dn + 2 * rn) // (4 * rn)
        out.append(-a if c < 0 else a)
    return tuple(out)


def fixed_hud(tx, ty):
    ox, oy = tx * 32, ty * 32
    return (ox + 32 > 1320 and ox < 2520 and oy < 170) or (ox < 720 and oy + 32 > 1720)


def element_motion(P, tx, ty, g):
    y0, x0 = ty * 16 - 56, tx * 16 - 64
    b = P.win(P.B, y0, x0, 128, 144)
    a = P.win(P.A, y0 - g[1], x0 - g[0], 128, 144)
    border = np.ones((128, 144), bool); border[4:-4, 4:-4] = False
    nb, na = int(b.sum()), int(a.sum())
    if ((b | a) & border).any() or nb < 2 or na < 2 or abs(nb - na) * 4 > max(nb, na): return None
    yb, xb = np.nonzero(b); ya, xa = np.nonzero(a)
    mb = [(int(s) * 256 + (nb >> 1)) // nb for s in (xb.sum(), yb.sum())]
    ma = [(int(s) * 256 + (na >> 1)) // na for s in (xa.sum(), ya.sum())]
    return tuple(((mb[i] - ma[i] + 4) >> 3) + 32 * g[i] for i in range(2))


def tiles(B, A, ov, V, dw, dh, rules=RULES, limit=LIMIT, P=None, only=None):
    """ui_tiles: the records of array 0 (nt, 4) uint32 and the counters it adds. only: a set of tile indices, the others
    left NONE (check-fg.py's stage ui, whose capture holds the vectors in a window)"""
    L = lay(dw, dh)
    P = P or Planes(B, A)
    limit2 = F32(limit) * F32(limit)
    rec = np.zeros((L['nt'], 4), np.uint32)
    ctr = np.zeros(16, np.int64)
    bp = np.zeros((L['ty'] * 16, L['tx'] * 16), bool); bp[:B.shape[0], :B.shape[1]] = B
    core = bp.reshape(L['ty'], 16, L['tx'], 16).sum(axis=(1, 3))
    ovp = np.pad(ov.reshape(L['ty'], L['tx']), 1)
    for ty, tx in zip(*np.nonzero(core >= 2)):
        ty, tx = int(ty), int(tx)
        t = ty * L['tx'] + tx
        if only is not None and t not in only: continue
        pop = int(P.win(P.B, ty * 16 - 16, tx * 16 - 16, 48, 48).sum())
        mis0 = P.misfit(tx, ty, (0, 0))
        state, flags, best, bd = STILL, 0, mis0, (0, 0)
        lim8 = max(4, pop // 8)
        if mis0 == 0: flags = F_EARLY
        elif fixed_hud(tx, ty) or ovp[ty:ty + 3, tx:tx + 3].any(): flags = F_FIXED
        elif mis0 <= lim8 and rules & R_ZEROFIT: flags = F_ZEROFIT                 # zero explains the tile: it stays
        else:
            c, mk, has, anyc = [], [], False, False
            for kk in range(1, 6):
                q = (tx * 32 + 16, ty * 32 + 16) if kk == 5 else (tx * 32 + (8 if kk & 1 else 24), ty * 32 + (8 if kk & 2 else 24))
                ck = world(V, q, dw, dh, limit2)
                m = mis0
                if ge1(ck): anyc = True; m = P.misfit(tx, ty, hs(ck))
                c.append(ck); mk.append(m)
                if m < best: best, bd, has = m, ck, True
            b0 = best
            fit = has and best <= lim8 and 2 * best < mis0
            if not fit and anyc and rules & R_STEP2:
                flags |= F_STEP2
                kn = int(np.argmin(mk))                                     # the first of equal misfits
                near = c[kn]
                em = element_motion(P, tx, ty, hs(near))
                if em is not None:
                    flags |= F_ELEMENT
                    m = P.misfit(tx, ty, hs(em))
                    if m < best: best, bd, has = m, em, True
                base = bd if has else near
                bm = P.misfit(tx, ty, hs(base))
                for step in (2, 1):
                    for it in range(2):
                        nb, nm = base, bm
                        for k in range(9):
                            if k == 4: continue
                            dd = (base[0] + 32 * step * (k % 3 - 1), base[1] + 32 * step * (k // 3 - 1))
                            m = P.misfit(tx, ty, hs(dd))
                            if m < nm: nb, nm = dd, m
                        if nm == bm: break
                        base, bm = nb, nm
                if bm < best and ge1(base): best, bd, has = bm, base, True
            searched = best < b0
            if searched: flags |= F_SEARCHED
            if not has and (mis0 <= lim8 or not rules & R_STILLFIT): state = STILL
            elif has and best <= (pop // 10 if searched else lim8) and 2 * best < mis0: state = MOVING
            else: state = UNSURE
            if not has: bd = (0, 0)
            if state == MOVING and hold(P, tx, ty, bd, (rules >> 3) & 3, (rules >> 8) & 255): state, flags = HELD, flags | F_HOLD
        rec[t] = (bd[0] & 0xffffffff, bd[1] & 0xffffffff, state | flags << 4 | min(best, 0xffff) << 16, pop | mis0 << 16)
        ctr[C_UI] += 1
        ctr[C_EARLY] += bool(flags & F_EARLY); ctr[C_STEP2] += bool(flags & F_STEP2); ctr[C_SEARCHED] += bool(flags & F_SEARCHED)
    return rec, ctr


def motion(r): return (int(np.int32(np.uint32(r[0]))), int(np.int32(np.uint32(r[1]))))


def element_held(src, dw, dh):
    """ui_hold's element hold on the records src: the MOVING tiles a HELD tile reaches (HIT steps through 8-adjacent MOVING
    tiles whose motions differ by at most HOLD_LINK per axis), each in the box of 15 x 15 tiles around it: a bool a tile"""
    L = lay(dw, dh)
    tx_, ty_ = L['tx'], L['ty']
    st = (src[:, 2] & 15).reshape(ty_, tx_)
    has = (st == MOVING) | (st == HELD)
    dx = np.where(has, src[:, 0].astype(np.uint32).view(np.int32).reshape(ty_, tx_), 0).astype(np.int64)
    dy = np.where(has, src[:, 1].astype(np.uint32).view(np.int32).reshape(ty_, tx_), 0).astype(np.int64)
    m = HR + 1
    stp = np.pad(np.where(has, st, 0), m); dxp = np.pad(dx, m); dyp = np.pad(dy, m)
    out = np.zeros(L['nt'], bool)
    n = 2 * HR + 1
    for t in np.nonzero(st.ravel() == MOVING)[0]:
        ty, tx = divmod(int(t), tx_)
        y0, x0 = ty + m - HR, tx + m - HR
        bs, bx, by = stp[y0:y0 + n, x0:x0 + n], dxp[y0:y0 + n, x0:x0 + n], dyp[y0:y0 + n, x0:x0 + n]
        r = bs == HELD
        mv = bs == MOVING
        links = []
        for ky in (-1, 0, 1):
            for kx in (-1, 0, 1):
                if not (kx or ky): continue
                # the neighbour j = i + (kx, ky) inside the box, and the link between i and j
                ok = np.zeros((n, n), bool)
                ys, ye = max(0, -ky), n - max(0, ky); xs, xe = max(0, -kx), n - max(0, kx)
                lk = (np.abs(bx[ys:ye, xs:xe] - bx[ys + ky:ye + ky, xs + kx:xe + kx]) <= HOLD_LINK) & \
                     (np.abs(by[ys:ye, xs:xe] - by[ys + ky:ye + ky, xs + kx:xe + kx]) <= HOLD_LINK)
                ok[ys:ye, xs:xe] = lk
                links.append((ky, kx, ok, (ys, ye, xs, xe)))
        for _ in range(HIT):
            nr = r.copy()
            for ky, kx, ok, (ys, ye, xs, xe) in links:
                nb = np.zeros((n, n), bool)
                nb[ys:ye, xs:xe] = r[ys + ky:ye + ky, xs + kx:xe + kx]
                nr |= mv & ok & nb
            r = nr
        out[t] = r[HR, HR]
    return out


def vote(src, B, A, dw, dh, ctr, second=False, do_vote=True, land=False, P=None, hold_what=HOLD_S | HOLD_U, flood=False, hold_max=HOLD_MAX):
    """one ui_vote pass: the records it writes, and with land the lists (sets of tiles a destination) and the MOVING bits.
    hold_what, hold_max: the hold test where it votes; flood: ui_hold's element hold first"""
    L = lay(dw, dh)
    P = P or Planes(B, A)
    dst = src.copy()
    st = src[:, 2] & 15
    if flood:
        eh = element_held(src, dw, dh)
        dst[eh, 2] = (dst[eh, 2] & np.uint32(~15 & 0xffffffff)) | np.uint32(HELD | F_HELD << 4)
    if do_vote:
        for t in np.nonzero(st == UNSURE)[0]:
            t = int(t); ty, tx = divmod(t, L['tx'])
            mis0, pop = int(src[t, 3]) >> 16, int(src[t, 3]) & 0xffff
            best, bd = mis0, None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx, ny = tx + dx, ty + dy
                    if (dx == 0 and dy == 0) or not (0 <= nx < L['tx'] and 0 <= ny < L['ty']): continue
                    n = ny * L['tx'] + nx
                    if st[n] != MOVING: continue
                    d = motion(src[n])
                    m = P.misfit(tx, ty, hs(d))
                    if m < best: best, bd = m, d
            if bd is not None and best <= max(4, pop // 4):
                z = int(src[t, 2])
                h = hold(P, tx, ty, bd, hold_what, hold_max)
                dst[t, 0], dst[t, 1] = bd[0] & 0xffffffff, bd[1] & 0xffffffff
                dst[t, 2] = (z & 0xfff0) | (HELD | F_HOLD << 4 if h else MOVING) | (F_VOTED2 if second else F_VOTED1) << 4 | best << 16
                ctr[C_VOTED] += 1
    lists = moving_bits = None
    if land:
        lists = [set() for _ in range(L['nt'])]
        counts = np.zeros(L['nt'], np.int64)
        moving_bits = np.zeros(L['ty'] * L['tw'], np.uint32)
        fst = dst[:, 2] & 15
        ctr[C_UNSURE] += int((fst == UNSURE).sum())
        ctr[C_HELD] += int((fst == HELD).sum())
        ctr[C_HOLD] += int((((dst[:, 2] >> 4) & F_HOLD) != 0).sum())
        for t in np.nonzero(fst == MOVING)[0]:
            t = int(t); ty, tx = divmod(t, L['tx'])
            ctr[C_MOVING] += 1
            d = motion(dst[t])
            o = (tx * 1024 - d[0], ty * 1024 - d[1])
            a = [max((o[i] - 16) >> 10, 0) for i in range(2)]
            b = [min((o[i] + 1008) >> 10, (L['tx'], L['ty'])[i] - 1) for i in range(2)]
            for y in range(a[1], b[1] + 1):
                for x in range(a[0], b[0] + 1):
                    D = y * L['tx'] + x
                    lists[D].add(t); counts[D] += 1
            moving_bits[ty * L['tw'] + (tx >> 5)] |= np.uint32(1 << (tx & 31))
        over = np.maximum(counts - K, 0)
        ctr[C_OVER] += int(over.sum())
        lists = [(lists[D], int(counts[D])) for D in range(L['nt'])]
    return dst, lists, moving_bits


def votes(rec0, B, A, dw, dh, ctr, rounds=2, P=None, hold_what=HOLD_S | HOLD_U, flood=True, hold_max=HOLD_MAX):
    """the two rounds and the element's hold as the list runs them: array 0 -> 1, 1 -> 0, then 0 -> 2 (ui_hold) with the
    lists: (final records, array 0 after round 2, array 1, lists, MOVING bits). rounds=1: the second round without its vote,
    hold_what=0: the vote without the hold test, flood=False: ui_hold without the element's hold, hold_max: the hold test's
    count (faults of check-ui.py's)"""
    P = P or Planes(B, A)
    r1, _, _ = vote(rec0, B, A, dw, dh, ctr, False, True, False, P, hold_what, hold_max=hold_max)
    r0, _, _ = vote(r1, B, A, dw, dh, ctr, True, rounds >= 2, False, P, hold_what, hold_max=hold_max)
    rf, lists, bits = vote(r0, B, A, dw, dh, ctr, False, False, True, P, 0, flood)
    return rf, r0, r1, lists, bits


# ---------------------------------------------------------------- ui_draw
def covered(layer, p, thr=LAYER_T):
    return unorm8(layer[p[1], p[0]]).max() > F32(thr)


def draw(out, cur, layer, rec, lists, dw, dh, tn=1, rules=3, thr=LAYER_T):
    """ui_draw on whole frames (out, cur: (dh, dw, 4) uint8 or (dh, dw) uint32 words): the new output and a mask of the
    pixels drawn. A list that overflowed (more than K entries) has no defined content: its tile is drawn from the
    entries' first K in tile order, as if they were the ones kept, and the caller must not judge it."""
    L = lay(dw, dh)
    out = out.copy()
    drawn = np.zeros((dh, dw), bool)
    st = rec[:, 2] & 15
    lm = (layer.max(axis=2).astype(F32) / F32(255.0)) > F32(thr)
    for D in range(L['nt']):
        es, cnt = lists[D]
        if not es: continue
        e = sorted(es)[:K]
        gy, gx = divmod(D, L['tx'])
        ds = [motion(rec[t]) for t in e]
        for py in range(gy * 32, min(gy * 32 + 32, dh)):
            for px in range(gx * 32, min(gx * 32 + 32, dw)):
                done = False
                for rnd in (0, 1):
                    if done or (rnd == 1 and not rules & 2): break
                    for t, d in zip(e, ds):
                        pb = ((32 * px + tn * d[0] + 16) >> 5, (32 * py + tn * d[1] + 16) >> 5)
                        if pb[0] < 0 or pb[1] < 0 or pb[0] >= dw or pb[1] >= dh: continue
                        tb = (pb[1] >> 5) * L['tx'] + (pb[0] >> 5)
                        if rnd == 0 and rules & 1 and tb != t: continue
                        if rnd == 1 and st[tb] != MOVING: continue
                        if lm[pb[1], pb[0]]:
                            out[py, px] = cur[pb[1], pb[0]]; drawn[py, px] = True; done = True; break
    return out, drawn


def control(ctr):
    """what ui_draw adds to the copy's control area in one list: lists, lists with moving UI, then the ten counters"""
    return [1, int(ctr[C_MOVING] != 0)] + [int(ctr[i]) for i in range(NCTR)]


# ---------------------------------------------------------------- the buffer
def unpack(words, dw, dh):
    """the ui_motion buffer's words (a capture's, or lavapipe's) -> B, A, ov, rec0 (after round 2), rec1 (after round 1),
    recf (the final records, ui_hold's), lists ((set, count) a tile), ctr"""
    L = lay(dw, dh)
    w = np.asarray(words, np.uint32).ravel()
    def plane(o):
        rows = w[o:o + L['pw'] * L['h2']].reshape(L['h2'], L['pw'])
        bits = np.unpackbits(rows.astype('<u4').view(np.uint8).reshape(L['h2'], L['pw'] * 4), axis=1, bitorder='little')
        return bits[:, :dw >> 1].astype(bool)
    rec0 = w[L['t0']:L['t0'] + 4 * L['nt']].reshape(-1, 4).copy()
    rec1 = w[L['t1']:L['t1'] + 4 * L['nt']].reshape(-1, 4).copy()
    recf = w[L['t2']:L['t2'] + 4 * L['nt']].reshape(-1, 4).copy()
    cnt = w[L['cnt']:L['cnt'] + L['nt']]
    lst = w[L['lst']:L['lst'] + K * L['nt']].reshape(-1, K)
    lists = [(set(int(x) for x in lst[D, :min(int(cnt[D]), K)]), int(cnt[D])) for D in range(L['nt'])]
    return dict(B=plane(L['b']), A=plane(L['a']), ov=w[L['ov']:L['ov'] + L['nt']].copy(), rec0=rec0, rec1=rec1, recf=recf, lists=lists,
                ctr=w[L['ctr']:L['ctr'] + 16].astype(np.int64))


def compare_lists(got, want, entries=True):
    """tiles whose list differs: the counts must be equal; the entries as sets where the count is at most K (an overflowed
    list keeps any K of its entries)"""
    bad = []
    for D, ((gs, gc), (ws, wc)) in enumerate(zip(got, want)):
        if gc != wc: bad.append(D); continue
        if wc <= K and entries and gs != ws: bad.append(D)
        if wc > K and not gs <= ws: bad.append(D)
    return bad

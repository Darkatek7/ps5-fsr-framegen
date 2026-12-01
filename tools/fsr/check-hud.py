#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Judges one capture of FSR_HUD=layer (tools/fsr/stream-measure.md, step 5): does the generated frame leave the HUD alone?

  tools/fsr/check-hud.py [--hdr] <folder with the /data/lpz/fsr/* of one capture> <its manifest> [--png <dir>]
  tools/fsr/check-hud.py --selftest [--hdr]
  tools/fsr/check-hud.py --pc [--edge | --dm] <folder of an FSR_SEQ=in capture> <its manifest> <output dir>

The capture (tools/fsr/sequence.py, FSR_CAP=hud) holds a window at the display's top right of the previous and the
current frame, the generated frame as the list left it (after inpainting) and the game's HUD layer (-22, RGBA8 bits, also
in HDR), and the game's motion vectors as FSR read them and its depth, whole. In HDR (--hdr) the three frames are the
display's 10-bit words. The mask is the shader's test (ffx-hud.patch): a channel of the layer above 0.02.

  layer    is the HUD layer a HUD: the share of the window it covers, and whether its strong texels (alpha >= 230, or
           a channel >= 0.5 in a layer without such alpha) stay still where the scene moves: the share of them where
           previous and current frame agree within 3 8-bit codes, against the same share in the rest of the window.
           "empty" when it is all zero (no layer found, or nothing drawn by the time LPZ's list runs), "not a HUD" when
           it covers most of the window or does not stay still, "inconclusive" when the scene does not move.
  inside   the share of mask pixels whose generated colour equals the current frame's (the HUD variant copies them).
           Where it is far from 100% with a HUD layer, the pass did not read this layer (or not this frame's).
  ghost    the HUD colour the generated frame carries next to the HUD. Per pixel the excess: how far the generated
           colour lies outside the range the two source frames span at that pixel (per channel, summed, in codes). Its
           mean over the band (pixels outside the mask, within half the local vector's length of it, at least 2) and
           over the pixels of the band where a warp by half the vector, either way, lands on the HUD ("prone": there
           the stock pass fetches HUD colour), against the same mean over a control area (pixels at least 2 vector
           half-lengths plus 16 away from the mask, or 256 when that is more): motion alone puts colours outside the
           range everywhere. ghost = prone / control: above 2 "doubled HUD", below 1.5 "no more HUD colour next to the
           HUD than elsewhere" (limits set from the self-test, 4.5 and 1.0, and the PC run, 6.7 and 0.7,
           tools/fsr/stream-measure.md step 5). Blur from inpainting between glyphs is not seen by it.
  --png    previous, current, generated (in HDR the 10-bit codes >> 2, as they are), the HUD layer (rgb, alpha), the
           mask, the regions (mask white, band blue, prone red, control green) and |generated - current| x 4.
           Game pictures: they go to the folder given, never into the repository.
  border   information, not part of the verdict: the game's frames are darker in their outermost two rows and columns
           (15 to 18% and 8 to 9%). For the captured current frame and the generated one, at the window's two display
           edges (top rows 0, 1 against row 2; right columns -1, -2 against -3): how much darker each is (mean colour
           code) and the share of its texels exactly equal to the third row or column. FSR_BORDER=repair (manifest
           "border") replaces them by the third before FSR's passes, so a capture of that build must show the current
           frame "repaired" (every texel equal: 100%, about 0% darker); a stock capture shows the dark border.
  previous information, only for a build with FSR_HUDPREV=1 (the manifest's hud.previous): the captured frame's own
           HUD coverage as tools/fsr/hud_pair.comp stored it in the capture frame, inside the window, against
           hud_keep's rule applied to the captured layer (tools/fsr/fichain.py keep_hud): equal in every texel, or not;
           and how much of the coverage its fi_interpolate read (the frame before's) lies where the current layer has none. A screen capture
           (tools/fsr/check-screen.py) judges the rest.

--selftest: a synthetic window (a textured scene panning, a static HUD of text-like blocks and discs with soft edges)
judged as captured with four layers (the right one, zeros, noise, the right one shifted) and two generated frames (the
stock pass' doubled HUD, modelled as the half-way warp of both frames by the scene's vector everywhere; and the HUD
variant's rule in numpy), at 23 pixels a frame, and the two generated frames again at 122 (a fast turn); the first two
cases once more written as a capture and read back through a manifest. Each must give its expected verdict. The border
line on a window with the game's dark border, with it replaced by the third row and column, and with an unrelated
change: "dark border", "repaired", "not repaired".

--pc: the whole chain on lavapipe (tools/fsr/fichain.py; the kernels of build.py's groups fi, fihm and fih in
LSFG_FSR_DIR) on an FSR_SEQ=in capture (SDR) with a synthetic HUD drawn into both frames and into a layer: stock and HUD
variant, each judged as above; also that the HUD variant with an empty layer gives the stock picture bit for bit, and
that the console's kernels (*_atlas_hud) equal the PC's (*_hud) on the same inputs. Writes PNGs to the output dir.
--edge: every run with the interpolation of ffx-edge.patch (FSR_EDGE=1), its console kernel *_atlas_hud_edge.
--dm: every run with the disocclusion mask of ffx-dm.patch (FSR_DM=1, build.py's fidm and fiadm), and its console kernel
fi_disocclusion_mask_atlas_dm against fi_disocclusion_mask_dm on the chain's inputs.
Needs numpy; --pc needs the container of tools/fsr/Dockerfile (lavapipe)."""
import glob, json, os, struct, sys, zlib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

F = np.float32
THRESHOLD = F(0.02)                                       # IsHudPixel in ffx-hud.patch
STRONG = 230                                              # strong layer texels: alpha this high, the HUD's opaque body
DMAX = 256                                                # mask distances beyond this count as far
GHOST = 2.0                                               # ghost above: HUD colour carried next to the HUD
CLEAN = 1.5                                               # ghost below: no more there than elsewhere
INSIDE = 0.99                                             # inside share for "the HUD is the current frame's"


# --- pictures -------------------------------------------------------------------------------------------------------

def rgb(a):
    """Colour channels as int32 (h, w, 3) and the full-scale code: RGBA8 (h, w, 4), or 10-bit words (h, w[, 1])."""
    if a.dtype == np.uint32:
        w = a[..., 0] if a.ndim == 3 else a
        return np.stack([(w >> s) & 1023 for s in (0, 10, 20)], -1).astype(np.int32), 1023
    return a[..., :3].astype(np.int32), 255


def png(path, a):
    a = np.ascontiguousarray(np.clip(a, 0, 255), np.uint8)
    if a.ndim == 2: a = np.repeat(a[..., None], 3, 2)
    h, w = a.shape[:2]
    raw = b''.join(b'\0' + a[y].tobytes() for y in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                           + ch(b'IDAT', zlib.compress(raw, 3)) + ch(b'IEND', b''))


def shown(c, full):                                       # codes as 8-bit for a PNG: 10-bit >> 2
    return c if full == 255 else c >> 2


def hud_mask(layer):
    return (layer.astype(F) / F(255)).max(-1) > THRESHOLD


def distance(mask, dmax=DMAX):
    """Chebyshev distance of every pixel to the mask, dmax + 1 beyond dmax (and everywhere for an empty mask)."""
    d = np.full(mask.shape, dmax + 1, np.int32)
    cur = mask.copy()
    d[cur] = 0
    for r in range(1, dmax + 1):
        g = cur.copy()
        g[1:] |= cur[:-1]; g[:-1] |= cur[1:]
        g2 = g.copy(); g2[:, 1:] |= g[:, :-1]; g2[:, :-1] |= g[:, 1:]
        d[g2 & ~cur] = r
        cur = g2
        if cur.all(): break
    return d


def window_vectors(vectors, win, display):
    """The game's vectors (render pixels, towards the previous frame) at each window pixel, in display pixels."""
    x0, y0, w, h = win
    W, H = display
    rh, rw = vectors.shape[:2]
    xs = ((np.arange(x0, x0 + w) + 0.5) * rw / W).astype(np.int32)
    ys = ((np.arange(y0, y0 + h) + 0.5) * rh / H).astype(np.int32)
    v = vectors.astype(F)[ys[:, None], xs[None, :]]
    v = np.where(np.isfinite(v), v, 0)
    return v * F([W / rw, H / rh])


# --- the judge ------------------------------------------------------------------------------------------------------

def judge(prev, cur, out, layer, vec, log=print, pngdir=None, tag=''):
    """prev, cur, out: the window of the three frames (RGBA8 or 10-bit words); layer: RGBA8 (h, w, 4); vec: (h, w, 2)
    display pixels towards the previous frame at each window pixel. Returns a dict of numbers and verdicts."""
    P, full = rgb(prev); C, _ = rgb(cur); O, _ = rgb(out)
    tol = 3 if full == 255 else 12                         # "agree": within 3 8-bit codes
    m = hud_mask(layer)
    h, w = m.shape
    r = dict(texels=int(m.size), mask=float(m.mean()))
    # layer
    strong = layer[..., 3] >= STRONG
    if strong.sum() < 200: strong = (layer.astype(F) / F(255)).max(-1) >= 0.5      # a layer without a usable alpha
    d = distance(m)
    agree = np.abs(P - C).max(-1) <= tol
    away = d > 8
    r['moving'] = float(1 - agree[away].mean()) if away.any() else 0.0       # share of the scene that changes
    r['agree_strong'] = float(agree[strong].mean()) if strong.any() else 0.0
    r['agree_away'] = float(agree[away].mean()) if away.any() else 0.0
    if layer.max() == 0: r['layer'] = 'empty'
    elif m.mean() > 0.5: r['layer'] = 'not a HUD: it covers %.0f%% of the window' % (100 * m.mean())
    elif strong.sum() < 200: r['layer'] = 'not a HUD: %d strong texels' % strong.sum()
    elif r['moving'] < 0.2: r['layer'] = 'inconclusive: the scene hardly moves (%.0f%% changes)' % (100 * r['moving'])
    elif r['agree_strong'] >= 0.8 and r['agree_strong'] - r['agree_away'] >= 0.3: r['layer'] = 'a HUD'
    else: r['layer'] = 'not a HUD: it does not stay still where the scene moves'
    log('%slayer: %.2f%% of the window above %.2f (%d strong texels); previous and current agree in %.1f%% of the strong '
        'texels and %.1f%% of the scene away from it (%.1f%% of that changes) -> %s'
        % (tag, 100 * r['mask'], THRESHOLD, strong.sum(), 100 * r['agree_strong'], 100 * r['agree_away'], 100 * r['moving'], r['layer']))
    # inside
    if m.any():
        r['inside_equal'] = float((O == C).all(-1)[m].mean())
        r['inside_within1'] = float((np.abs(O - C).max(-1) <= 1)[m].mean())
        r['inside'] = 'the current frame' if r['inside_equal'] >= INSIDE else 'not the current frame'
        log('%sinside: %.2f%% of the mask pixels equal the current frame (%.2f%% within 1 code) -> %s'
            % (tag, 100 * r['inside_equal'], 100 * r['inside_within1'], r['inside']))
    # ghost
    half = np.hypot(vec[..., 0], vec[..., 1]) / 2
    ex = (np.maximum(O - np.maximum(P, C), 0) + np.maximum(np.minimum(P, C) - O, 0)).sum(-1).astype(F) * F(255 / full)   # 8-bit codes
    band = ~m & (d <= np.minimum(np.maximum(2, np.ceil(half)), DMAX))
    ys, xs = np.mgrid[0:h, 0:w]
    hit = np.zeros_like(m)
    for s in (1, -1):
        qx = np.clip(np.rint(xs + s * vec[..., 0] / 2), 0, w - 1).astype(np.int32)
        qy = np.clip(np.rint(ys + s * vec[..., 1] / 2), 0, h - 1).astype(np.int32)
        hit |= m[qy, qx]
    prone = band & hit
    reach = np.minimum(2 * np.ceil(half) + 16, DMAX)      # a fast turn: the control as far as the distances go
    control = (d > reach) & (d <= DMAX)
    if control.sum() < 1000: control = d > reach
    mean = lambda sel: float(ex[sel].mean()) if sel.any() else float('nan')
    r.update(band=int(band.sum()), prone=int(prone.sum()), control=int(control.sum()),
             excess_band=mean(band), excess_prone=mean(prone), excess_control=mean(control),
             half_vector=float(np.median(half[band])) if band.any() else 0.0)
    ok = prone.sum() >= 200 and control.sum() >= 1000 and r['excess_control'] > 0
    r['ghost'] = r['excess_prone'] / r['excess_control'] if ok else float('nan')
    r['ghost_band'] = r['excess_band'] / r['excess_control'] if ok else float('nan')
    if not m.any() or r['layer'] != 'a HUD': r['verdict'] = 'not judged: no HUD layer (%s)' % r['layer']
    elif not ok: r['verdict'] = 'inconclusive: %d prone and %d control pixels (the HUD needs to move against the scene)' % (prone.sum(), control.sum())
    elif r['ghost'] > GHOST: r['verdict'] = 'HUD colour next to the HUD (doubled HUD)'
    elif r['ghost'] < CLEAN: r['verdict'] = 'no more HUD colour next to the HUD than elsewhere'
    else: r['verdict'] = 'between the limits'
    log('%sghost: excess (8-bit codes, 3 channels summed) %.2f in the band (%d pixels, median half vector %.1f px), %.2f where '
        'the warp lands on the HUD (%d), %.2f in the control area (%d): ghost %.2f (band %.2f) -> %s'
        % (tag, r['excess_band'], r['band'], r['half_vector'], r['excess_prone'], r['prone'], r['excess_control'], r['control'],
           r['ghost'], r['ghost_band'], r['verdict']))
    if pngdir:
        os.makedirs(pngdir, exist_ok=True)
        for nm, a in (('previous', P), ('current', C), ('generated', O)): png(os.path.join(pngdir, tag.strip(': ') + nm + '.png'), shown(a, full))
        png(os.path.join(pngdir, tag.strip(': ') + 'hud_layer.png'), layer[..., :3])
        png(os.path.join(pngdir, tag.strip(': ') + 'hud_alpha.png'), layer[..., 3])
        png(os.path.join(pngdir, tag.strip(': ') + 'mask.png'), m * 255)
        reg = np.zeros((h, w, 3), np.uint8)
        reg[control] = (0, 90, 0); reg[band] = (0, 0, 255); reg[prone] = (255, 0, 0); reg[m] = 255
        png(os.path.join(pngdir, tag.strip(': ') + 'regions.png'), reg)
        png(os.path.join(pngdir, tag.strip(': ') + 'diff.png'), np.abs(O - C) * F(255 / full) * 4)
    return r


# --- a capture --------------------------------------------------------------------------------------------------------

def load(folder, manifest, hdr):
    import ref
    M = json.load(open(manifest))
    if M.get('seq') != 'fg' or not M.get('hud') or not M['hud'].get('window'):
        raise SystemExit('%s is no manifest of an FSR_HUD=layer build with its capture (FSR_CAP=hud)' % manifest)
    E = {e['name']: e for e in M['images']}
    def img(n):
        i = ref.console(folder, E[n])
        return i.fmt, i.levels[0]
    out = {}
    for n in ('previous', 'current', 'output'):
        fmt, a = img(n)
        if fmt == 'rgb10a2' and not hdr: raise SystemExit('%s is 10-bit: an HDR capture; check it with --hdr' % n)
        if fmt == 'rgba8' and hdr: raise SystemExit('%s is 8-bit: an SDR capture, but --hdr was given' % n)
        out[n] = a
    fmt, out['hud_layer'] = img('hud_layer')
    assert fmt == 'rgba8', fmt
    if 'hud_previous_pairs' in E:                         # FSR_HUDPREV=1
        import fichain
        out['hud_pairs'] = fichain.unpack_hud_pairs(ref.console(folder, E['hud_previous_pairs']).data, M['hud']['previous']['size'][0])
    fmt, v = img('game_vectors')
    out['vectors'] = np.ascontiguousarray(v).view('<f2').reshape(E['game_vectors']['h'], E['game_vectors']['w'], 2)
    return M, out


def check(folder, manifest, hdr, pngdir):
    M, c = load(folder, manifest, hdr)
    win = M['hud']['window']
    print('capture %s, window %dx%d at %d,%d of %dx%d%s' % (folder, win[2], win[3], win[0], win[1], M['width'], M['height'], ', HDR' if hdr else ''))
    vec = window_vectors(c['vectors'], win, (M['width'], M['height']))
    print('vectors in the window: median length %.1f display pixels' % np.median(np.hypot(vec[..., 0], vec[..., 1])))
    r = judge(c['previous'], c['current'], c['output'], c['hud_layer'], vec, pngdir=pngdir)
    good = r['layer'] == 'a HUD' and r.get('inside') == 'the current frame' and r['verdict'].startswith('no more')
    print('HUD left alone' if good else 'not shown: %s' % r['verdict'])
    edge_line(c, win, (M['width'], M['height']), vec, M.get('edge', 0), M.get('inset', 0), M.get('border'))
    for n in ('current', 'output'): border_line(c[n], win, (M['width'], M['height']), n, M.get('border'))
    if 'hud_pairs' in c: previous_line(*c['hud_pairs'], c['hud_layer'], win)
    return 0 if good else 1


def previous_line(now, read, layer, win):
    """FSR_HUDPREV=1: the captured frame's coverage (hud_pair.comp, unpacked: (H/2, W/2) bool each) in the window against
    hud_keep's rule on the captured layer (information)."""
    import fichain
    x, y, w, h = win
    assert x % 2 == 0 and y % 2 == 0 and w % 2 == 0 and h % 2 == 0, win
    now, read = now[y // 2:(y + h) // 2, x // 2:(x + w) // 2], read[y // 2:(y + h) // 2, x // 2:(x + w) // 2]
    want = fichain.keep_hud(layer) >= 128
    m = hud_mask(layer)[::2, ::2] | hud_mask(layer)[1::2, ::2] | hud_mask(layer)[::2, 1::2] | hud_mask(layer)[1::2, 1::2]
    print('kept HUD coverage (FSR_HUDPREV=1) in the window: %s hud_keep\'s rule on the captured layer (%d of %d texels differ); '
          '%.2f%% kept, %.2f%% as read (the frame before), %d texels of that where the current layer has none'
          % ('equal to' if np.array_equal(now, want) else 'NOT equal to', int((now != want).sum()), now.size, 100 * now.mean(), 100 * read.mean(),
             int((read & ~m).sum())))


BORDER_ROWS = 2                                           # the game's darker rows and columns at every edge


def border_measure(img, win, display):
    """The window's rows and columns at the display's top and right edge against the third: for each of the outer two,
    (side, index, how much darker in %, share of texels equal to the third's). None where the window does not reach
    that edge. A pixel is a 10-bit word or RGBA8, compared whole."""
    x0, y0, w, h = win
    a = img if img.dtype == np.uint32 else img.view(np.uint32).reshape(img.shape[:2])   # one word a texel
    a = a.reshape(a.shape[0], a.shape[1])
    c, _ = rgb(img)
    lum = c.astype(np.float64).mean(-1)
    out = []
    k = BORDER_ROWS
    if y0 == 0:                                           # the top edge: rows 0, 1 against row 2, columns clear of corners
        xs = slice(k + 1 if x0 == 0 else 0, w - k - 1 if x0 + w == display[0] else w)
        for i in range(k):
            out.append(('top', i, 100 * (1 - lum[i, xs].mean() / max(lum[k, xs].mean(), 1e-9)), np.mean(a[i, xs] == a[k, xs])))
    if x0 + w == display[0]:                              # the right edge: columns -1, -2 against -3
        ys = slice(k + 1 if y0 == 0 else 0, h - k - 1 if y0 + h == display[1] else h)
        for i in range(k):
            out.append(('right', i, 100 * (1 - lum[ys, w - 1 - i].mean() / max(lum[ys, w - 1 - k].mean(), 1e-9)),
                        np.mean(a[ys, w - 1 - i] == a[ys, w - 1 - k])))
    return out


def border_verdict(m):
    if not m: return 'not judged: the window touches no display edge'
    if all(e == 1.0 for *_, e in m): return 'repaired'      # the outer rows/columns are copies of the third
    if all(d > 5 for _, i, d, _ in m if i == 0): return 'dark border'
    return 'not repaired'


def border_line(img, win, display, name, mode=None, log=print):
    """Information, not part of the verdict: the frame's darker outermost rows and columns (FSR_BORDER, sequence.py)."""
    m = border_measure(img, win, display)
    v = border_verdict(m)
    log('border of the %s frame (%s): %s%s' % (name, 'FSR_BORDER=%s' % mode['mode'] if mode else 'stock', v, ''.join(
        '; %s %s darker than the third by %.1f%%, %.1f%% of it equal to it' % (side, ('row %d' if side == 'top' else 'column -%d') % (i if side == 'top' else i + 1), d, 100 * e)
        for side, i, d, e in m)))
    return v


def edge_line(c, win, display, vec, edge, inset=0, border=None):
    """The thin dark line about half the motion inside the edge the picture comes in from (ffx-edge.patch): a column
    of the generated frame darker than the columns four pixels to each side in most of its rows, where the line is
    expected (a quarter to three quarters of the median horizontal motion inside the right edge). The same share in
    the current frame's columns of that band is the control (a pole of the scene is in both). Information only, not
    part of the verdict. The window is flush with the top right: turn so that the picture comes in from the right,
    fast. The HUD is left out."""
    W = display[0]
    m = float(np.median(np.abs(vec[..., 0])))
    lo, hi = int(W - 0.75 * m) - win[0], int(W - 0.25 * m) - win[0]
    lo, hi = max(lo, 8), min(hi, win[2] - 8)
    tag = ', '.join(['FSR_EDGE=%d' % edge] * bool(edge) + ['FSR_INSET=%d' % inset] * bool(inset) +
                    (['FSR_BORDER=%s' % border['mode']] if border else [])) or 'stock'
    if m < 16 or hi - lo < 4:
        print('edge line (%s): not judged: median horizontal motion %.0f display pixels' % (tag, m))
        return
    keep = ~hud_mask(c['hud_layer'])
    def share(img):
        a, full = rgb(img)
        a = a.mean(-1) * (255.0 / full)
        d = (a[:, 4:-4] < a[:, :-8] - 2) & (a[:, 4:-4] < a[:, 8:] - 2) & keep[:, 4:-4]
        s = d.sum(0) / np.maximum(keep[:, 4:-4].sum(0), 1)
        return s[lo - 4:hi - 4]
    so, sc = share(c['output']), share(c['current'])
    x = int(np.argmax(so))
    print('edge line (%s): in the band %d..%d pixels inside the right edge (median motion %.0f), the darkest column of the '
          'generated frame, x=%d, is darker than x-4 and x+4 by more than 2 codes in %.0f%% of its rows (the current '
          'frame\'s darkest column there: %.0f%%)' % (tag, W - win[0] - hi, W - win[0] - lo, m, win[0] + lo + x,
                                                     100 * so[x], 100 * sc.max()))


# --- synthetic HUD ----------------------------------------------------------------------------------------------------

def draw_hud(H, W, x0, y0, x1, y1, seed=3):
    """An RGBA8 HUD layer of the display's size (straight alpha): rows of text-like glyph blocks, round icons and a
    shadow under them, all with soft edges, in the rectangle x0..x1, y0..y1."""
    rng = np.random.default_rng(seed)
    a = np.zeros((H, W), F); col = np.zeros((H, W, 3), F)
    ys, xs = np.mgrid[y0:y1, x0:x1].astype(F)
    def put(alpha, c):
        sub = (slice(y0, y1), slice(x0, x1))
        new = alpha * (1 - a[sub])
        col[sub] = col[sub] + new[..., None] * F(c)
        a[sub] += new
    rows = max(1, (y1 - y0) // 90)
    for row in range(rows):
        cy = y0 + 45 + row * 90
        cx = x1 - 60
        put(np.clip(34.5 - np.hypot(xs - cx, ys - cy), 0, 1) * 0.6, (0, 0, 0))       # shadow (alpha only, black)
        put(np.clip(30.5 - np.hypot(xs - cx, ys - cy), 0, 1), rng.choice([(1, 0.8, 0.1), (0.2, 0.9, 0.3), (0.3, 0.6, 1)]))
        put(np.clip(14.5 - np.hypot(xs - cx, ys - cy), 0, 1), (1, 1, 1))
        gx = cx - 60
        while gx > x0 + 40:                                                              # glyphs, right to left
            gw = rng.integers(14, 26)
            if rng.random() < 0.15: gx -= gw; continue                                    # a space
            soft = lambda lo, hi, t: np.clip(np.minimum(t - lo, hi - t) + 0.5, 0, 1)
            box = soft(gx - gw, gx, xs) * soft(cy - 22, cy + 22, ys)
            hole = soft(gx - gw + 5, gx - 5, xs) * soft(cy - 14 + rng.integers(0, 10), cy + 10, ys) * (rng.random() < 0.6)
            put(np.clip(box - hole, 0, 1), (1, 1, 1) if row % 2 == 0 else (1, 0.85, 0.2))
            gx -= gw + 6
    out = np.zeros((H, W, 4), np.uint8)
    out[..., :3] = np.rint(np.clip(col / np.maximum(a, 1e-6)[..., None], 0, 1) * 255 * (a[..., None] > 0))
    out[..., 3] = np.rint(np.clip(a, 0, 1) * 255)
    return out


def composite(frame, layer):
    """The HUD layer drawn over an RGBA8 frame (straight alpha)."""
    a = layer[..., 3:4].astype(F) / 255
    o = frame.copy()
    o[..., :3] = np.rint(layer[..., :3].astype(F) * a + frame[..., :3].astype(F) * (1 - a))
    return o


def to10(a):                                              # RGBA8 -> 2:10:10:10 words (alpha 3), the codes scaled
    c = np.rint(a[..., :3].astype(F) * F(1023 / 255)).astype(np.uint32)
    return (c[..., 0] | (c[..., 1] << 10) | (c[..., 2] << 20) | (3 << 30)).astype(np.uint32)


def bilinear(img, x, y):
    h, w = img.shape[:2]
    x, y = np.clip(x - 0.5, 0, w - 1), np.clip(y - 0.5, 0, h - 1)
    x0, y0 = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[..., None].astype(F), (y - y0)[..., None].astype(F)
    return (img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy) + (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy


def selftest(hdr):
    h, w = 1024, 1536
    rng = np.random.default_rng(7)
    M = 160
    t = rng.random((h + 2 * M, w + 2 * M, 3))
    for _ in range(5): t = (t + np.roll(t, 1, 0) + np.roll(t, 1, 1) + np.roll(t, (1, 1), (0, 1))) / 4
    t = ((t - t.min()) / (t.max() - t.min()) * 200 + 20).astype(F)
    layer = draw_hud(h, w, 500, 20, w - 20, 300)
    rgba = lambda c: np.concatenate([np.rint(np.clip(c, 0, 255)).astype(np.uint8), np.full((h, w, 1), 255, np.uint8)], -1)
    ys, xs = np.mgrid[0:h, 0:w].astype(F)
    m = hud_mask(layer)
    conv = (lambda a: to10(a)) if hdr else (lambda a: a)
    def frames(v):
        """Both frames, and the two generated frames, for a scene that moves by -v a frame (v points to the previous frame)."""
        scene = lambda s: bilinear(t, xs + 0.5 + M + s * v[0], ys + 0.5 + M + s * v[1])     # the scene at time s (0 previous, 1 current)
        prev, cur = composite(rgba(scene(0)), layer), composite(rgba(scene(1)), layer)
        P, C = prev[..., :3].astype(F), cur[..., :3].astype(F)
        sp, sc = bilinear(P, xs + 0.5 + v[0] / 2, ys + 0.5 + v[1] / 2), bilinear(C, xs + 0.5 - v[0] / 2, ys + 0.5 - v[1] / 2)
        # the stock pass: the half-way warp of both frames by the scene's vector, the HUD's pixels included
        doubled = rgba((sp + sc) / 2)
        # the HUD variant's rule: the current frame on the mask; elsewhere a warped sample counts only if its nearest
        # pixel is not on the HUD; neither: the scene half-way (what inpainting approximates)
        on = lambda s: m[np.clip(np.rint(ys + s * v[1] / 2), 0, h - 1).astype(int), np.clip(np.rint(xs + s * v[0] / 2), 0, w - 1).astype(int)]
        okp, okc = ~on(1)[..., None], ~on(-1)[..., None]
        g = np.where(okp & okc, (sp + sc) / 2, np.where(okp, sp, np.where(okc, sc, scene(0.5))))
        return prev, cur, np.broadcast_to(v, (h, w, 2)).astype(F), doubled, rgba(np.where(m[..., None], C, g))
    noise = rng.integers(0, 256, layer.shape, dtype=np.uint8)
    noise[..., 3] = 255
    shifted = np.roll(layer, (60, -300), (0, 1))
    bad = 0
    for v, layers in ((np.array([22.0, -7.0], F), True), (np.array([118.0, -30.0], F), False)):   # a turn, a fast turn
        prev, cur, vec, doubled, clean = frames(v)
        cases = [('right layer, stock pass', layer, doubled, 'a HUD', 'not the current frame', 'HUD colour'),
                 ('right layer, HUD variant', layer, clean, 'a HUD', 'the current frame', 'no more')]
        if layers:
            cases += [('empty layer', np.zeros_like(layer), clean, 'empty', None, 'not judged'),
                      ('noise layer', noise, clean, 'not a HUD', None, 'not judged'),
                      ('shifted layer', shifted, clean, 'not a HUD', None, 'not judged')]
        for name, lay, gen, want_layer, want_inside, want_verdict in cases:
            print('%s, %.0f pixels a frame:' % (name, np.hypot(*v)))
            r = judge(conv(prev), conv(cur), conv(gen), lay, vec, log=lambda s: print('  ' + s))
            ok = r['layer'].startswith(want_layer) and (want_inside is None or r.get('inside') == want_inside) and r['verdict'].startswith(want_verdict)
            print('  %s' % ('ok' if ok else 'FAIL: expected layer "%s", inside "%s", verdict "%s"' % (want_layer, want_inside, want_verdict)))
            bad += not ok
        if layers: slow = prev, cur, doubled, clean, v
    prev, cur, doubled, clean, v = slow
    # the border line: the scene's current frame with the game's dark border (x0.83, x0.915), that border replaced by
    # the third row and column, and a frame whose outer rows are changed some other way (lighter by 2 codes)
    Wd = 3840
    win_ = [Wd - w, 0, w, h]
    def dark(a):
        f = np.ones(a.shape[:2], F)
        for i, m_ in ((0, 0.83), (1, 0.915)): f[i, :] *= m_; f[:, w - 1 - i] *= m_
        o = a.copy(); o[..., :3] = np.rint(a[..., :3] * f[..., None]).astype(np.uint8); return o
    def fixed(a):
        o = a.copy(); o[:2] = o[2]; o[:, -2:] = o[:, -3:-2]; return o
    lighter = cur.copy(); lighter[:2, :, :3] = np.minimum(cur[:2, :, :3].astype(np.int32) + 2, 255)
    for name, img, want in (('dark border', dark(cur), 'dark border'), ('repaired', fixed(dark(cur)), 'repaired'),
                            ('other change', lighter, 'not repaired')):
        got = border_line(conv(img), win_, (Wd, 2160), name, log=lambda s: print('  ' + s))
        print('  %s' % ('ok' if got == want else 'FAIL: "%s", expected "%s"' % (got, want)))
        bad += got != want
    # the two first cases once more as files of a capture, read back through a manifest as the console writes them
    import tempfile
    W, H, RW, RH = 3840, 2160, 2304, 1296
    win = [W - w, 0, w, h]
    mv = np.ascontiguousarray(np.broadcast_to(v * F([RW / W, RH / H]), (RH, RW, 2)).astype(np.float16))
    for name, gen, want in (('stock pass', doubled, 1), ('HUD variant', clean, 0)):
        with tempfile.TemporaryDirectory() as tmp:
            imgs = []
            def put(nm, a, fmt, **more):
                a = np.ascontiguousarray(a)
                sh, sw = a.shape[:2]
                imgs.append(dict(index=len(imgs) + 3, name=nm, w=sw, h=sh, stored_w=sw, stored_h=sh, fmt=56, **more))
                a.tofile(os.path.join(tmp, 'img%d_%dx%d_f%d.bin' % (imgs[-1]['index'], sw, sh, fmt)))
            put('game_vectors', mv.view(np.uint8).reshape(RH, RW, 4), 56, kind='raw_mv')
            for nm, a in (('previous', prev), ('current', cur), ('output', gen)):
                put(nm, conv(a), 50 if hdr else 56, x=win[0], y=0, kind='frame')
            put('hud_layer', layer, 56, x=win[0], y=0, kind='rgba8')
            man = os.path.join(tmp, 'manifest.json')
            json.dump(dict(seq='fg', width=W, height=H, images=imgs, hud=dict(layer=-22, threshold=0.02, window=win)), open(man, 'w'))
            print('%s, as a capture:' % name)
            got = check(tmp, man, hdr, None)
            print('  %s' % ('ok' if got == want else 'FAIL: exit %d, expected %d' % (got, want)))
            bad += got != want
    print('self-test %s' % ('passed' if not bad else 'FAILED (%d cases)' % bad))
    return 1 if bad else 0


# --- the chain on the PC ----------------------------------------------------------------------------------------------

def pc(folder, manifest, outdir, edge=False, dm=False):
    import time
    import fichain, ref, fgcap
    import importlib.util
    spec = importlib.util.spec_from_file_location('proto_fi', os.path.join(HERE, 'proto-fi.py'))
    proto = importlib.util.module_from_spec(spec); spec.loader.exec_module(proto)
    prev, cur, mv, dp = proto.load_capture(folder, manifest)
    H, W = prev.shape[:2]
    WIN = (W - 1536, 0, 1536, 1024)                         # the console's capture window (sequence.py)
    layer = draw_hud(H, W, W - 1100, 40, W - 40, 220)       # like the game's money display: top right
    hp, hc = composite(prev, layer), composite(cur, layer)
    os.makedirs(outdir, exist_ok=True)
    quiet = lambda *a: None
    print('optical flow (shared by every run; the HUD is in both frames)')
    t = time.time()
    base = fichain.Chain(hp, hc, mv, dp, log=quiet, snapshots=False, edge=edge, dm=dm); base.optical_flow()
    flow = base.get('optical_flow')
    print('  %.0f s' % (time.time() - t))
    runs = {}
    for name, hud in (('stock', None), ('hud', layer), ('hud_empty', np.zeros_like(layer))):
        t = time.time()
        c = fichain.Chain(hp, hc, mv, dp, log=quiet, snapshots=(name == 'hud'), given={'optical_flow': flow}, hud=hud, edge=edge, dm=dm)
        c.run()
        runs[name] = c
        print('%s: the chain in %.0f s (%s)' % (name, time.time() - t, ', '.join(sorted({p['name'] for p in c.passes if '_hud' in p['name'] or p['name'].endswith(('_edge', '_dm'))})) or 'stock kernels'))
    x, y, w, h = WIN
    vec = window_vectors(mv, WIN, (W, H))
    sl = (slice(y, y + h), slice(x, x + w))
    res = {}
    for name in ('stock', 'hud'):
        print('%s:' % name)
        res[name] = judge(hp[sl], hc[sl], runs[name].get('output')[sl], layer[sl], vec, log=lambda s: print('  ' + s),
                          pngdir=outdir, tag=name + '_')
    same = np.array_equal(runs['stock'].get('output'), runs['hud_empty'].get('output'))
    print('HUD variant with an empty layer: %s the stock picture' % ('bit for bit' if same else 'NOT'))
    # where the HUD variant still differs from the current frame next to the HUD, and from the stock picture elsewhere
    o_h, o_s = runs['hud'].get('output').astype(np.int32), runs['stock'].get('output').astype(np.int32)
    m_full = hud_mask(layer)
    d_full = distance(m_full, 64)
    diff = np.abs(o_h - o_s)[..., :3].max(-1) > 4
    for lo, hi in ((0, 0), (1, 8), (9, 32), (33, 64), (65, 10 ** 6)):
        sel = (d_full >= lo) & (d_full <= hi)
        print('  HUD variant against stock, %s: %d of %d pixels differ by more than 4 codes'
              % ('on the mask' if hi == 0 else 'at distance %d..%s' % (lo, hi if hi < 10 ** 6 else ''), (diff & sel).sum(), sel.sum()))
    # the console's kernels against the PC's on the same inputs
    c = runs['hud']
    ok = atlas_equal(c, fichain, ref, fgcap, edge)
    if dm: ok = mask_atlas_equal(c, fichain, ref, fgcap) and ok
    json.dump(res, open(os.path.join(outdir, 'numbers.json'), 'w'), indent=1)
    return 0 if (same and ok) else 1


def atlas_equal(c, fichain, ref, fgcap, edge=False):
    """fi_interpolate_atlas_hud and fi_compute_inpainting_pyramid_atlas_hud (the console's) against fi_interpolate_hud
    and fi_compute_inpainting_pyramid_hud (run in the chain c, on lavapipe), each on the same inputs. With edge the
    interpolation is fi_interpolate_atlas_hud_edge against fi_interpolate_hud_edge (FSR_EDGE=1, ffx-edge.patch)."""
    fi = 'fi_interpolate_atlas_hud' + ('_edge' if edge else '')
    from ref import Img, Buf
    W, H = c.g['display']
    (aw, ah), rects = fgcap.atlas_layout(W, H)
    def atlas(levels):
        a = Img('rgba16f', size=(aw, ah))
        for (x, y, w, h), lv in zip(rects, levels): a.levels[0][y:y + h, x:x + w] = lv
        return a
    gp = c.after['fi_compute_game_vector_field_inpainting_pyramid']['inpainting_pyramid']
    want = c.after['fi_interpolate']
    res = {k: c.res[k] for k in ('game_motion_vector_field_x', 'game_motion_vector_field_y', 'optical_flow_motion_vector_field_x',
                                 'optical_flow_motion_vector_field_y', 'prev_color', 'cur_color', 'disocclusion_mask', 'hud_layer')}
    counters = Buf(struct.pack('<2I', 0, max(0, c.g['frames_since_reset'])))
    outimg = Img(c.res['output'].fmt, size=(W, H)); maskimg = Img('r8', size=(W, H))
    b = dict(r_game_motion_vector_field_x=res['game_motion_vector_field_x'], r_game_motion_vector_field_y=res['game_motion_vector_field_y'],
             r_optical_flow_motion_vector_field_x=res['optical_flow_motion_vector_field_x'],
             r_optical_flow_motion_vector_field_y=res['optical_flow_motion_vector_field_y'],
             r_previous_interpolation_source=res['prev_color'], r_current_interpolation_source=res['cur_color'],
             r_disocclusion_mask=res['disocclusion_mask'], r_inpainting_pyramid=atlas(gp), r_hud_layer=res['hud_layer'],
             rw_output=outimg, rw_inpainting_mask=maskimg, cb0=c.cb_fi, r_counters=counters)
    ref.run(fi, (fichain.cd(W, 8), fichain.cd(H, 8), 1), b)
    ok1 = np.array_equal(outimg.levels[0], np.asarray(want['output']).reshape(outimg.levels[0].shape)) and \
        np.array_equal(maskimg.levels[0][..., 0], want['inpainting_mask'])
    print('%s equals %s: %s' % (fi, fi.replace('_atlas', ''), ('bit for bit' if ok1 else 'NO (%d output texels differ)'
          % np.sum(outimg.levels[0] != np.asarray(want['output']).reshape(outimg.levels[0].shape)))))
    groups, rows = c.cb_pyr_rows['color']
    um = fichain.uniform_members('fi_compute_inpainting_pyramid_atlas_hud', 1)
    cb1 = fichain.pack(um['members'], um['bytes'], rows)
    src = Img(c.res['output'].fmt, np.asarray(want['output']).reshape(outimg.levels[0].shape))
    msk = Img('r8', want['inpainting_mask'])
    at = atlas(gp)                                         # as in the chain: the colour pyramid follows the game's in one resource
    b = dict(r_output=src, r_inpainting_mask=msk, r_hud_layer=res['hud_layer'], rw_inpainting_pyramid_atlas=at, cb0=c.cb_fi, cb1=cb1,
             rw_counters=Buf(struct.pack('<2I', 0, 0)))
    ref.run('fi_compute_inpainting_pyramid_atlas_hud', tuple(groups) + (1,), b)
    cp = c.after['fi_compute_inpainting_pyramid']['inpainting_pyramid']
    bad = [l for l, ((x, y, w, h), lv) in enumerate(zip(rects, cp))
           if not np.array_equal(at.levels[0][y:y + h, x:x + w].view(np.uint16), np.asarray(lv, np.float16).reshape(h, w, 4).view(np.uint16))]
    print('fi_compute_inpainting_pyramid_atlas_hud equals fi_compute_inpainting_pyramid_hud: %s'
          % ('every level bit for bit' if not bad else 'NO, levels %s' % bad))
    return ok1 and not bad


def mask_atlas_equal(c, fichain, ref, fgcap):
    """fi_disocclusion_mask_atlas_dm (the console's, FSR_DM=1) against fi_disocclusion_mask_dm as it ran in the chain c,
    on the same inputs: the chain's game vector pyramid as the atlas, everything else as bound there."""
    from ref import Img
    e = [p for p in c.passes if p['label'] == 'fi_disocclusion_mask'][0]
    W, H = c.g['display']; RW, RH = c.g['render']
    (aw, ah), rects = fgcap.atlas_layout(W, H)
    a = Img('rgba16f', size=(aw, ah))
    for (x, y, w, h), lv in zip(rects, c.after['fi_compute_game_vector_field_inpainting_pyramid']['inpainting_pyramid']):
        a.levels[0][y:y + h, x:x + w] = lv
    out = Img('rg8', size=(RW, RH))
    b = {}
    for k, v in e['binds']:
        b[k] = c.cb_fi if k == 'cb0' else a if k == 'r_inpainting_pyramid' else out if k == 'rw_disocclusion_mask' else c.res[v]
    ref.run('fi_disocclusion_mask_atlas_dm', tuple(e['groups']) + (1,), b)
    want = c.after['fi_disocclusion_mask']['disocclusion_mask']
    ok = e['name'] == 'fi_disocclusion_mask_dm' and np.array_equal(out.levels[0], np.asarray(want).reshape(out.levels[0].shape))
    print('fi_disocclusion_mask_atlas_dm equals %s: %s' % (e['name'], 'bit for bit' if ok else 'NO (%d texels differ)'
          % np.sum(out.levels[0] != np.asarray(want).reshape(out.levels[0].shape))))
    return ok


if __name__ == '__main__':
    a = sys.argv[1:]
    hdr = '--hdr' in a; a = [x for x in a if x != '--hdr']
    if a[:1] == ['--selftest']: sys.exit(selftest(hdr))
    if a[:1] == ['--pc']:
        edge, dm = '--edge' in a, '--dm' in a; a = [x for x in a if x not in ('--edge', '--dm')]
        if len(a) != 4 or (edge and dm): raise SystemExit(__doc__)
        sys.exit(pc(*a[1:], edge=edge, dm=dm))
    pngdir = None
    if '--png' in a:
        i = a.index('--png'); pngdir = a[i + 1]; del a[i:i + 2]
    if len(a) != 2: raise SystemExit(__doc__)
    sys.exit(check(a[0], a[1], hdr, pngdir))

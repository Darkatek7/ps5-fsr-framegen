# SPDX-License-Identifier: GPL-3.0-or-later
"""Renders LPZ's menu on the PC as the console draws it, before and after: upstream's menu.comp and the FSR build's
glass panel (menu_glass.comp: menu_glass_down, then menu_glass), each run from its SPIR-V on lavapipe through
tools/fsr/ref.py, over a synthetic 4K scene (no game frame): a sky with the sun inside the panel, wires, a building
with lit windows, hills, trees, grass and a road. In SDR (RGBA8 holding sRGB) and in HDR (2:10:10:10 holding PQ, the
light in cd/m2 as the console's display buffers have it). The menu's text comes from the injector's own ui_build:
    cc -O2 -Wall -DLPZ_FSR tools/lpz/test-menu.c -lm -o /tmp/test-menu-fsr && /tmp/test-menu-fsr --ui <dir>
then, in the container of tools/fsr/Dockerfile (lavapipe, gcc, numpy):
    python3 -I tools/lpz/menu-preview.py <dir> <out dir> [folder of the kernels' .spv, default lpz/source/mihawk]
Writes <out>/sdr_main.png, sdr_adv.png, hdr_main.png (each: upstream's menu left, the glass right, the panel and 80
px around it at full size; HDR shown with 203 cd/m2 as white and a soft roll-off above) and frame_sdr.png (the whole
frame, half size), and prints what each panel puts out: in HDR its text's and its background's light in cd/m2."""
import json, os, shutil, struct, sys, tempfile, zlib
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'fsr'))
import ref

W, H = 3840, 2160
PW, PH = 44 * 28 + 64, 16 * 64 + 64                     # menu.comp's panel
X0, Y0 = (W - PW) // 2, (H - PH) // 2
MNW, MNH = 44 * 32 + 64, 16 * 64 + 64                   # mklsfg.py's dispatch
WHITE_NITS = 203.0


def srgb(l):
    l = np.clip(l, 0.0, 1.0)
    return np.where(l <= 0.0031308, l * 12.92, 1.055 * np.power(l, 1 / 2.4) - 0.055)
def srgb_inv(c):
    return np.where(c <= 0.04045, c / 12.92, np.power((c + 0.055) / 1.055, 2.4))
M1, M2, C1, C2, C3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
def pq(nits):
    y = np.power(np.clip(nits / 10000.0, 0.0, 1.0), M1)
    return np.power((C1 + C2 * y) / (1 + C3 * y), M2)
def pq_inv(e):
    p = np.power(np.clip(e, 0.0, 1.0), 1 / M2)
    return 10000.0 * np.power(np.maximum(p - C1, 0) / (C2 - C3 * p), 1 / M1)


def scene():
    """linear light relative to 203 cd/m2 (1 = the menu's white in HDR); SDR clips it at 1"""
    rng = np.random.default_rng(7)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    img = np.zeros((H, W, 3), np.float32)
    hor = 1060.0
    t = np.clip(y / hor, 0, 1)[..., None]
    sky = (1 - t ** 1.5) * np.array([0.10, 0.24, 0.62]) + t ** 1.5 * np.array([0.55, 0.68, 0.88])
    img[:] = sky * (2.5 + 3.5 * t)                                         # 500 to 1200 cd/m2
    d = np.hypot(x - 2330, y - 700)[..., None]
    img += np.array([1.0, 0.92, 0.75]) * (8.0 * np.exp(-d / 140.0) + 40.0 * (d < 46))   # the sun, inside the panel
    for (xa, ya, xb, yb) in ((900, 610, 3000, 830), (1000, 650, 3100, 930)):        # two wires across the sky
        dist = np.abs((yb - ya) * x - (xb - xa) * y + xb * ya - yb * xa) / np.hypot(xb - xa, yb - ya)
        img = np.where(((dist < 1.5) & (y < hor))[..., None], np.array([0.02, 0.02, 0.025]), img)
    hill = hor - 130 - 70 * np.sin(x / 310.0) - 35 * np.sin(x / 97.0 + 1.3)
    noise = rng.random((H, W)).astype(np.float32)
    img = np.where(((y > hill) & (y < hor))[..., None], np.stack([0.03 + 0.02 * noise, 0.06 + 0.03 * noise, 0.03 + 0.01 * noise], -1), img)
    gr = (y >= hor)[..., None]                                             # grass: fine noise and blobs
    blob = np.repeat(np.repeat(rng.random((H // 6 + 1, W // 6 + 1)), 6, 0), 6, 1)[:H, :W].astype(np.float32)
    grass = np.stack([0.10 + 0.10 * noise * blob, 0.22 + 0.16 * noise * blob, 0.06 + 0.04 * noise], -1)
    img = np.where(gr, grass, img)
    road = (y >= hor) & (np.abs(x - 1920) < 40 + (y - hor) * 0.9)          # a road with a dashed line
    img = np.where(road[..., None], np.array([0.11, 0.11, 0.12]), img)
    dash = road & (np.abs(x - 1920) < 3 + (y - hor) * 0.012) & (((y - hor) // 40) % 2 == 0)
    img = np.where(dash[..., None], np.array([0.85, 0.85, 0.80]), img)
    bld = (x > 1480) & (x < 1760) & (y > 640) & (y < hor + 20)             # a building with lit windows
    img = np.where(bld[..., None], np.array([0.22, 0.21, 0.20]), img)
    win = bld & ((x - 1490) % 36 < 20) & ((y - 650) % 44 < 26)
    lit = ((x // 36 + y // 44) % 3 == 0)
    img = np.where((win & lit)[..., None], np.array([3.5, 2.8, 1.6]), np.where(win[..., None], np.array([0.03, 0.035, 0.05]), img))
    tree = np.hypot((x - 2420) / 1.3, y - 980) < 150 + 25 * np.sin(np.arctan2(y - 980, x - 2420) * 9) + 20 * noise
    img = np.where(tree[..., None], np.stack([0.02 + 0.05 * noise, 0.05 + 0.08 * noise, 0.02 + 0.02 * noise], -1), img)
    return img


def sdr_frame(lin):
    """the scene as an SDR game shows it: Reinhard with its white at 3 (the sky stays blue), then sRGB"""
    return np.round(srgb(lin * (1 + lin / 9.0) / (1 + lin)) * 255).astype(np.uint8)
def rgba8(rgb):
    return np.concatenate([rgb, np.full(rgb.shape[:2] + (1,), 255, np.uint8)], -1)
def hdr_frame(lin):
    """2:10:10:10 words (R in the low bits, as rgb10a2 / A2B10G10R10)"""
    c = np.round(pq(lin * WHITE_NITS) * 1023).astype(np.uint32)
    return c[..., 0] | (c[..., 1] << 10) | (c[..., 2] << 20) | (np.uint32(3) << 30)
def hdr_codes(words):
    return np.stack([(words >> s) & 1023 for s in (0, 10, 20)], -1).astype(np.float32) / 1023.0


def png(path, rgb):
    h, w, _ = rgb.shape
    raw = b''.join(b'\0' + rgb[r].tobytes() for r in range(h))
    ch = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw, 6)) + ch(b'IEND', b''))


def view_hdr(words):
    """an HDR frame for an SDR screen: 203 cd/m2 as white, a soft roll-off above 0.8 of it"""
    v = pq_inv(hdr_codes(words)) / WHITE_NITS
    v = np.where(v <= 0.8, v, 0.8 + 0.2 * (1 - np.exp(-(v - 0.8) / 0.2)))
    return np.round(srgb(v) * 255).astype(np.uint8)


def main():
    uidir, out = sys.argv[1], sys.argv[2]
    kdir = sys.argv[3] if len(sys.argv) > 3 else os.path.join(HERE, '..', '..', 'lpz', 'source', 'mihawk')
    font = open(os.path.join(HERE, '..', '..', 'lpz', 'source', 'menu', 'font.bin'), 'rb').read()
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp()
    bind = lambda n: {'name': n, 'kind': 'buffer' if n == 'ui' else 'storage'}
    for k, names in (('menu', ('target', 'ui')), ('menu_glass_down', ('target', 'ui', 'glass')), ('menu_glass', ('target', 'ui', 'glass'))):
        shutil.copy(os.path.join(kdir, k + '.spv'), os.path.join(tmp, k + '.spv'))
        json.dump({'push_bytes': 0, 'bindings': [dict(bind(n), new=i) for i, n in enumerate(names)]}, open(os.path.join(tmp, k + '.json'), 'w'))
    ref.FSR_DIR = tmp

    def ui_buf(page, hdr):
        u = bytearray(open(os.path.join(uidir, 'ui_%s.bin' % page), 'rb').read())
        struct.pack_into('<I', u, 8, 1 if hdr else 0)                       # word 2: HDR (menu_logic.h)
        return ref.Buf(bytes(u).ljust(4096, b'\0') + font)

    def draw(kind, frame, page, hdr):
        fmt = 'rgb10a2' if hdr else 'rgba8'
        tgt = ref.Img(fmt, frame.copy())
        if kind == 'old':
            ref.run('menu', (-(-MNW // 8), -(-MNH // 8), 1), {'target': tgt, 'ui': ui_buf(page, hdr)})
        else:
            gl = ref.Img(fmt, size=(64, 48))
            ui = ui_buf(page, hdr)
            ref.run('menu_glass_down', (7, 6, 1), {'target': tgt, 'ui': ui, 'glass': gl})
            ref.run('menu_glass', (-(-MNW // 8), -(-MNH // 8), 1), {'target': tgt, 'ui': ui, 'glass': gl})
        return tgt.data

    lin = scene()
    sdr = rgba8(sdr_frame(lin))
    hdr = hdr_frame(lin)
    pane = (slice(Y0, Y0 + PH), slice(X0, X0 + PW))
    crop = (slice(Y0 - 80, Y0 + PH + 80), slice(X0 - 80, X0 + PW + 80))
    outside = np.ones((H, W), bool); outside[pane] = False
    for page in ('main', 'adv'):
        res = {k: draw(k, sdr, page, False) for k in ('old', 'new')}
        for k, r in res.items():
            assert (r[outside] == sdr[outside]).all(), '%s: pixels outside the panel changed' % k
            assert (r[pane] != sdr[pane]).any(), '%s: the panel was not drawn' % k
        png(os.path.join(out, 'sdr_%s.png' % page), np.concatenate([res['old'][crop][..., :3], np.zeros((PH + 160, 16, 3), np.uint8), res['new'][crop][..., :3]], 1))
        if page == 'main':
            png(os.path.join(out, 'frame_sdr.png'), res['new'][::2, ::2, :3])
            for k, r in res.items():
                v = r[pane][..., :3].astype(np.float32) / 255
                print('SDR %-3s menu: panel mean %.3f, the 99.9th percentile %.3f (sRGB values)' % (k, v.mean(), np.percentile(v.max(-1), 99.9)))
    res = {k: draw(k, hdr, 'main', True) for k in ('old', 'new')}
    for k, r in res.items():
        assert (r[outside] == hdr[outside]).all(), '%s (HDR): pixels outside the panel changed' % k
        nits = pq_inv(hdr_codes(r[pane]))
        lum = nits @ np.array([0.2126, 0.7152, 0.0722])
        print('HDR %-3s menu: text up to %.0f cd/m2 (99.9th percentile of the panel), the panel\'s median %.1f cd/m2, mean %.1f' %
              (k, np.percentile(lum, 99.9), np.median(lum), lum.mean()))
    png(os.path.join(out, 'hdr_main.png'), np.concatenate([view_hdr(res['old'][crop]), np.zeros((PH + 160, 16, 3), np.uint8), view_hdr(res['new'][crop])], 1))
    under = pq_inv(hdr_codes(hdr[pane])) @ np.array([0.2126, 0.7152, 0.0722])
    print('HDR scene under the panel: median %.0f cd/m2, the sun up to %.0f' % (np.median(under), under.max()))
    shutil.rmtree(tmp)


if __name__ == '__main__':
    main()

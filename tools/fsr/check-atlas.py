#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the inpainting pyramid "atlas" (ffx-atlas.patch) against FSR's own passes, on lavapipe (tools/fsr/ref.py).

  docker run ... -e LSFG_FSR_DIR=out/fsr-atlas ps5fg-shaders:latest python3 -I -B tools/fsr/check-atlas.py

LSFG_FSR_DIR (ref.py's, default out/fsr) must hold a build of "fi fia" (tools/fsr/build.py): the original passes and
the *_atlas ones of the same build. Exit status 0 only if every check holds.

Per configuration (display, render): each pyramid pass runs twice on the same inputs, the original on a real mip chain
(13 storage bindings, 11 or 10 levels; the bindings past the chain on a spare image), the atlas variant on one image
without mips whose texels outside every level hold a sentinel that would count as valid data. Then each reader runs
on the pyramid its own kind of pass made: original into original, atlas into atlas.
  levels      every level of the atlas equals the mip chain's, bit for bit
  written     every texel of the region SPD writes changed from its initial pattern, the rest of a level did not:
              both sides ran the whole algorithm, the last group's levels included
  gaps        the atlas outside the levels and the spare image still hold what they held
  counter     SPD's counter is 0 again
  spd         level 0 and 1 against a numpy reduction of the source (lavapipe runs the quad swaps; not bit for bit)
  readers     fi_disocclusion_mask, fi_interpolate, fi_debug_view (game vector pyramid), fi_inpainting (colour
              pyramid): outputs bit for bit equal, and different from a run with an empty pyramid; also
              fi_disocclusion_mask_dm against fi_disocclusion_mask_atlas_dm (ffx-dm.patch, FSR_DM=1) when the build
              holds them (groups fidm, fiadm), and the same for fi_disocclusion_mask_dm_sil (ffx-sil.patch, FSR_SIL=1;
              groups fisil, fiasil) and fi_disocclusion_mask_dm_still, _dm_sil_still (ffx-still.patch, FSR_STILL=1;
              groups fistill, fiastill, fisilstill, fiasilstill), and fi_interpolate_hudfall_shadow against
              fi_interpolate_atlas_hudfall_shadow (ffx-shadow.patch, FSR_SHADOW=1; groups fihmfs, fihfs), whose decision
              buffer here holds random weights and lumas, and which must differ from fi_interpolate_hudfall (its branch ran)
  depends     4K only: per level, how many output texels change when that level of the pyramid is zeroed; each level
              but the pyramid's 1x1 one (on no reader's screen) must change some: 0..9, or 0..8 for the game pyramid
              of a 1920 x 1080 render
The last two cover 50% and 55%. At 55% the final 8-row group has only four valid rows. The second configuration is small and odd so that the atlas' layout formula meets its corner cases: heights that
reach 1 before widths, levels whose height is clamped to 1, levels 1.. stacked higher than level 0.
The inputs are synthetic: a game vector field that is dense, sparse and empty (with holes, secondary vectors, low
priorities of 0), a colour with holes of many sizes and partial weights. The pyramid's colour channels are float16."""
import math, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import numpy as np
import ref
from ref import Img, Buf

# Keep the random inputs of the earlier cases stable by appending new configurations.
# The 55% pyramid has 11 levels like 60%, so skip the second full dependency sweep.
CONFIGS = [('4K', 3840, 2160, 2304, 1296, True), ('odd', 1030, 50, 618, 30, False), ('4K, render 50%', 3840, 2160, 1920, 1080, True),
           ('4K, render 55%', 3840, 2160, 2112, 1188, False)]
SENTINEL = np.array([7.0, -3.0, 0.75, 0.5], np.float16)       # weight and priority > 0: would count if read
FAILS = []


def check(ok, what):
    print('  %-4s %s' % ('ok' if ok else 'FAIL', what))
    if not ok: FAILS.append(what)


def spd_setup(left, top, w, h):
    """ffxSpdSetup (ffx_spd.h, FFX_CPU) with mips = -1, as ffx_frameinterpolation.cpp calls it."""
    off = (left // 64, top // 64)
    groups = ((left + w - 1) // 64 + 1 - off[0], (top + h - 1) // 64 + 1 - off[1])
    mips = int(min(math.floor(math.log2(np.float32(max(w, h)))), 12))
    return groups, (mips, groups[0] * groups[1], off[0], off[1])


def layout(W, H):
    """The atlas for a display W x H: its size and (x, y, w, h) of every level of the chain of (W/2) x (H/2)."""
    w0, h0 = W // 2, H // 2
    n = max(w0, h0).bit_length()
    lv = [(max(1, w0 >> k), max(1, h0 >> k)) for k in range(n)]
    rects, y = [(0, 0) + lv[0]], 0
    for k in range(1, n):
        rects.append((w0, y) + lv[k]); y += lv[k][1]
    return (w0 + (lv[1][0] if n > 1 else 0), max(h0, y)), rects


def block(name, values):
    """A constant buffer of FSR's, by its members' offsets in the SPIR-V (as tools/fsr/sequence.py builds it)."""
    import json
    b = [x for x in json.load(open(os.path.join(ref.FSR_DIR, name + '.json')))['bindings'] if x['kind'] == 'uniform'][0]
    raw = bytearray(b['bytes'])
    for k, v in values.items():
        v = v if isinstance(v, (tuple, list)) else (v,)
        struct.pack_into('<%d%s' % (len(v), 'f' if isinstance(v[0], float) else 'i'), raw, b['members'][k], *v)
    return bytes(raw)


def bits(a): return np.ascontiguousarray(a).view(np.uint16 if a.dtype == np.float16 else np.uint8)


def same(a, b): return a.shape == b.shape and np.array_equal(bits(a), bits(b))


def ndiff(a, b):
    d = bits(a) != bits(b)
    return int(d.reshape(d.shape[0], d.shape[1], -1).any(axis=2).sum())


def f16bits(x): return np.asarray(x, np.float16).view(np.uint16).astype(np.uint32)


def game_field(rng, RW, RH):
    """Packed game vector field (PackVectorFieldEntries): dense on the left with an empty disc, sparse, very sparse,
    then empty to the right edge; secondary vectors, low priorities of 0; junk vectors under invalid entries."""
    y, x = np.mgrid[0:RH, 0:RW].astype(np.float32)
    u, v = (x + 0.5) / RW, (y + 0.5) / RH
    dens = np.select([u < 0.3, u < 0.45, u < 0.55], [0.6, 0.03, 0.002], 0.0)
    dens[(u - 0.15) ** 2 + ((v - 0.5) * RH / RW) ** 2 < 0.08 ** 2] = 0
    valid = rng.random((RH, RW)) < dens
    mx = 0.03 * np.sin(6 * u + 2 * v) + 0.004 * rng.standard_normal((RH, RW))
    my = 0.02 * np.cos(5 * v - 3 * u) + 0.004 * rng.standard_normal((RH, RW))
    junk = rng.uniform(-1, 1, (2, RH, RW))
    mx, my = np.where(valid, mx, junk[0]), np.where(valid, my, junk[1])
    high = np.where(valid, rng.integers(1, 1024, (RH, RW)), 0).astype(np.uint32)
    low = np.where(rng.random((RH, RW)) < 0.1, 0, rng.integers(1, 32, (RH, RW))).astype(np.uint32)
    prio = ((rng.random((RH, RW)) < 0.7).astype(np.uint32) << 31) | (high << 21) | (low << 16)
    return prio | f16bits(mx), prio | f16bits(my)


def colour_source(rng, W, H):
    """r_output (HDR colour) and r_inpainting_mask (r8): holes (255) of radii 3 to 300, partial weights, zeros."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    col = np.stack([2 + 2 * np.sin(x / 97), 1.5 + np.cos(y / 53), 1 + np.sin((x + y) / 211), np.zeros_like(x)], -1)
    col[..., :3] += rng.random((H, W, 3)) * 0.5
    mask = np.where(rng.random((H, W)) < 0.3, rng.integers(0, 256, (H, W)), 0).astype(np.uint8)
    for _ in range(60):
        r = float(np.exp(rng.uniform(np.log(3), np.log(min(300, H / 3)))))
        cx, cy = rng.uniform(0, W), rng.uniform(0, H)
        mask[(x - cx) ** 2 + (y - cy) ** 2 < r * r] = 255
    mask[:, int(W * 0.8):] = 255                                  # a wide hole to the edge
    return col.astype(np.float16), mask


def spd_region(level, groups, size):
    """What SpdDownsample writes of a level: per 64x64 tile 32 >> level texels up to level 5, then the last group's."""
    t = 32 >> level if level <= 5 else 64 >> (level - 5)
    if level > 5: return min(t, size[0]), min(t, size[1])
    return min(groups[0] * t, size[0]), min(groups[1] * t, size[1])


def pyramids(kind, name, src, cbfi, rect, W, H, rng):
    """Runs the original and the atlas pyramid pass; returns (mip chain, atlas)."""
    groups, cbp = spd_setup(*rect)
    (aw, ah), rects = layout(W, H)
    n = len(rects)
    print('%s pyramid (%s): %d x %d groups, cbInpaintingPyramid mips %d numWorkGroups %d workGroupOffset %d,%d; '
          'atlas %d x %d, %d levels' % (kind, name, groups[0], groups[1], cbp[0], cbp[1], cbp[2], cbp[3], aw, ah, n))
    w0, h0 = W // 2, H // 2
    chain = Img('rgba16f', size=(w0, h0), mips=n)
    for l in range(n):
        chain.levels[l][:] = rng.uniform(-4, 4, chain.levels[l].shape).astype(np.float16)
    init = [lv.copy() for lv in chain.levels]
    atlas = Img('rgba16f', np.broadcast_to(SENTINEL, (ah, aw, 4)))
    for l, (x, y, w, h) in enumerate(rects): atlas.levels[0][y:y + h, x:x + w] = init[l]
    atlas_init = atlas.levels[0].copy()
    spare = Img('rgba16f', np.broadcast_to(SENTINEL, (4, 4, 4)))
    cb = struct.pack('<4I', *cbp)
    common = dict(src, cb0=cbfi, cb1=cb)
    a = dict(common, rw_counters=Buf(bytes(64)))
    for l in range(13): a['rw_inpainting_pyramid%d' % l] = (chain, l) if l < n else spare
    b = dict(common, rw_counters=Buf(bytes(64)), rw_inpainting_pyramid_atlas=atlas)
    ref.run(name, (groups[0], groups[1], 1), a)
    ref.run(name + '_atlas', (groups[0], groups[1], 1), b)

    bad = [l for l, (x, y, w, h) in enumerate(rects) if not same(chain.levels[l], atlas.levels[0][y:y + h, x:x + w])]
    check(not bad, 'levels: all %d levels of the atlas equal the mip chain%s' % (n, ', not %s' % bad if bad else ''))
    gaps = np.ones((ah, aw), bool)
    for x, y, w, h in rects: gaps[y:y + h, x:x + w] = False
    check(same(atlas.levels[0][gaps], atlas_init[gaps]), 'gaps: %d atlas texels outside the levels untouched' % gaps.sum())
    check(same(spare.levels[0], np.broadcast_to(SENTINEL, (4, 4, 4))), 'gaps: the spare image for levels %d..12 untouched' % n)
    check(struct.unpack_from('<I', a['rw_counters'].data)[0] == 0 and struct.unpack_from('<I', b['rw_counters'].data)[0] == 0,
          'counter: SPD counter back to 0 on both sides')
    stats, ok = [], True
    for l in range(n):
        ww, hh = spd_region(l, groups, chain.levels[l].shape[1::-1]) if l < cbp[0] else (0, 0)   # SPD writes mips levels
        ch = (bits(chain.levels[l]) != bits(init[l])).any(axis=2)
        ok &= bool(ch[:hh, :ww].all()) and not ch[hh:, :].any() and not ch[:, ww:].any()
        lv = chain.levels[l][:hh, :ww].astype(np.float32)
        stats.append('%d:%dx%d %s' % (l, ww, hh, '%d%%' % round(100 * np.mean((lv[..., 2] if kind == 'game' else lv[..., 3]) > 0))
                                      if lv.size else 'not written (mips %d)' % cbp[0]))
    check(ok, 'written: SPD changed exactly its region of every level (level:region, share with %s > 0)' %
          ('priority' if kind == 'game' else 'weight'))
    print('       ' + '  '.join(stats))
    return chain, atlas, rects


def reduce_check(kind, chain, src_rgbaw, region0):
    """Level 0 and 1 against numpy's reduction of the source (SpdReduce4 of the pass); lavapipe's quad swaps make
    level 1. Not bit for bit (the order of the float sums), so a tolerance."""
    def red(q):                                                   # q: (h, w, 2, 2, 4) -> (h, w, 4)
        q = q.reshape(q.shape[0], q.shape[1], 4, 4).astype(np.float64)
        if kind == 'game':
            wt = (q[..., 2] > 0).astype(np.float64); s = wt.sum(-1)
            return (q * wt[..., None]).sum(2) / np.where(s > 1e-3, s, 1)[..., None]
        wt = q[..., 3]; s = wt.sum(-1)
        return np.where(s[..., None] == 0, 0, (q * wt[..., None]).sum(2) / np.where(s == 0, 1, s)[..., None])
    def quads(a):
        h, w = a.shape[0] // 2, a.shape[1] // 2
        return a[:2 * h, :2 * w].reshape(h, 2, w, 2, 4).transpose(0, 2, 1, 3, 4)
    w0, h0 = region0
    l0 = red(quads(src_rgbaw[:2 * h0, :2 * w0]))
    l1 = red(quads(l0))
    e0 = np.abs(chain.levels[0][:h0, :w0].astype(np.float64) - l0).max()
    e1 = np.abs(chain.levels[1][:h0 // 2, :w0 // 2].astype(np.float64) - l1).max()
    check(e0 < 0.01 and e1 < 0.01, 'spd: levels 0 and 1 within %.4f and %.4f of numpy' % (e0, e1))


def main():
    rng = np.random.default_rng(20261130)
    # Optional offline candidates only. No game resource layout or PS5 list is implied.
    configs = CONFIGS
    if sys.argv[1:] == ['--probe-scales']:
        configs = [('4K, render 52.5%', 3840, 2160, 2016, 1134, False),
                   ('4K, render 57.5%', 3840, 2160, 2208, 1242, False)]
    elif sys.argv[1:]:
        sys.exit('usage: check-atlas.py [--probe-scales]')
    for tag, W, H, RW, RH, deep in configs:
        print('== %s: display %dx%d, render %dx%d' % (tag, W, H, RW, RH))
        cbfi = block('fi_interpolate', dict(
            renderSize=(RW, RH), displaySize=(W, H), displaySizeRcp=(1.0 / W, 1.0 / H), colorRectSize=(W, H),
            colorRectBase=(0, 0), maxRenderSize=(RW, RH), Mode=0, reset=0, HUDLessAttachedFactor=0,
            distortionFieldSize=(1, 1), opticalFlowScale=(1.0 / W, 1.0 / H), opticalFlowBlockSize=8, dispatchFlags=0,
            opticalFlowHalfResMode=0, NumInstances=0, interpolationRectBase=(0, 0), interpolationRectSize=(W, H),
            backBufferTransferFunction=0, minMaxLuminance=(0.0, 1000.0), cameraNear=0.1, cameraFar=1000.0,
            fDeviceToViewDepth=(0.0, 0.1, 1.0, 0.5625), fTanHalfFOV=0.7, deltaTime=33.3))
        gx, gy = game_field(rng, RW, RH)
        field = {'r_game_motion_vector_field_x': Img('r32ui', gx), 'r_game_motion_vector_field_y': Img('r32ui', gy)}
        gchain, gatlas, rects = pyramids('game', 'fi_compute_game_vector_field_inpainting_pyramid', field, cbfi,
                                         (0, 0, RW, RH), W, H, rng)
        # the source as SpdLoadSourceImage gives it: (vector, high, low), high reversed for secondary vectors
        hi = ((gx >> 21) & 1023).astype(np.float32) / 1023; lo = ((gx >> 16) & 31).astype(np.float32) / 31
        hi = np.where((hi > 0) & ((gx >> 31) == 0), 1 - hi, hi)
        mv = lambda p: (p & 0xffff).astype(np.uint16).view(np.float16).astype(np.float32)
        g = spd_setup(0, 0, RW, RH)[0]
        src = np.zeros((g[1] * 64, g[0] * 64, 4), np.float32)
        src[:RH, :RW] = np.stack([mv(gx), mv(gy), hi, lo], -1)
        reduce_check('game', gchain, src, spd_region(0, g, (W // 2, H // 2)))

        col, mask = colour_source(rng, W, H)
        csrc = {'r_output': Img('rgba16f', col), 'r_inpainting_mask': Img('r8', mask)}
        cchain, catlas, _ = pyramids('colour', 'fi_compute_inpainting_pyramid', csrc, cbfi, (0, 0, W, H), W, H, rng)
        g = spd_setup(0, 0, W, H)[0]
        src = np.zeros((g[1] * 64, g[0] * 64, 4), np.float32)
        src[:H, :W, :3] = col[..., :3]
        src[:H, :W, 3] = np.clip(1 - mask.astype(np.float32) / 255, 0, 1)
        reduce_check('colour', cchain, src, spd_region(0, g, (W // 2, H // 2)))
        readers(tag, W, H, RW, RH, cbfi, field, gchain, gatlas, cchain, catlas, rng, deep)
    print('%d checks failed' % len(FAILS) if FAILS else 'all checks hold')
    return 1 if FAILS else 0


def readers(tag, W, H, RW, RH, cbfi, field, gchain, gatlas, cchain, catlas, rng, deep):
    noise = lambda: Img('rgba8', np.dstack([(rng.random((H, W, 3)) * 255).astype(np.uint8), np.full((H, W), 255, np.uint8)]))
    prev, cur, present = noise(), noise(), noise()
    rx = np.mgrid[0:RH, 0:RW]
    depth = (0.02 + 0.3 * (((rx[1] // 37 + rx[0] // 23) % 5) / 5.0) + 0.01 * rng.random((RH, RW))).astype(np.float32)
    disocc_in = np.full((RH, RW, 2), 255, np.uint8)
    disocc_in[(rx[1] // 50 + rx[0] // 50) % 7 == 0] = 0
    of = (Img('r32ui', size=(W // 8, H // 8)), Img('r32ui', size=(W // 8, H // 8)))
    counters = Buf(struct.pack('<16I', 0, 10, *([0] * 14)))
    outmask = (rng.random((H, W)) < 0.6) * rng.uniform(0.01, 1, (H, W))
    outcol = (rng.random((H, W, 4)) * 2).astype(np.float16)
    dispatch_r, dispatch_d = ((RW + 7) // 8, (RH + 7) // 8, 1), ((W + 7) // 8, (H + 7) // 8, 1)
    RUNS = [  # name, groups, pyramid kind, inputs (fresh per run), outputs
        ('fi_disocclusion_mask', dispatch_r, 'game', lambda: dict(field,
            r_reconstructed_depth_previous_frame=Img('r32ui', np.roll(depth, 7, 1).view(np.uint32)),
            r_dilated_depth=Img('r32f', np.roll(depth, -5, 0)),
            r_reconstructed_depth_interpolated_frame=Img('r32ui', depth.view(np.uint32)),
            r_input_distortion_field=Img('rg16f', size=(16, 16)), rw_disocclusion_mask=Img('rg8', size=(RW, RH)), cb0=cbfi),
         ['rw_disocclusion_mask']),
        ('fi_interpolate', dispatch_d, 'game', lambda: dict(field,
            r_optical_flow_motion_vector_field_x=of[0], r_optical_flow_motion_vector_field_y=of[1],
            r_previous_interpolation_source=prev, r_current_interpolation_source=cur,
            r_disocclusion_mask=Img('rg8', disocc_in), rw_output=Img('rgba16f', size=(W, H)),
            rw_inpainting_mask=Img('r32f', size=(W, H)), cb0=cbfi, r_counters=counters),
         ['rw_output', 'rw_inpainting_mask']),
        ('fi_debug_view', dispatch_d, 'game', lambda: dict(field,
            r_optical_flow_motion_vector_field_x=of[0], r_optical_flow_motion_vector_field_y=of[1],
            r_disocclusion_mask=Img('rg8', disocc_in), r_present_backbuffer=present, r_current_interpolation_source=cur,
            r_input_distortion_field=Img('rg16f', size=(16, 16)), rw_output=Img('rgba16f', size=(W, H)), cb0=cbfi),
         ['rw_output']),
        ('fi_inpainting', dispatch_d, 'colour', lambda: dict(
            r_optical_flow_scd=Img('r32ui', size=(4, 4)), r_present_backbuffer=present, r_current_interpolation_source=cur,
            rw_output=Img('rgba16f', outcol), rw_inpainting_mask=Img('r32f', outmask.astype(np.float32)), cb0=cbfi),
         ['rw_output']),
    ]
    if os.path.exists(os.path.join(ref.FSR_DIR, 'fi_disocclusion_mask_dm.json')):      # FSR_DM=1's pair (build.py fidm, fiadm)
        RUNS.append(('fi_disocclusion_mask_dm',) + RUNS[0][1:])
    sil_in = still_in = None
    if os.path.exists(os.path.join(ref.FSR_DIR, 'fi_disocclusion_mask_dm_sil.json')):  # FSR_SIL=1's pair (build.py fisil, fiasil)
        holes = depth.copy(); holes[(rx[1] // 11 + rx[0] // 13) % 4 == 0] = 0     # estimate holes: the branch FSR_SIL adds
        sil_in = lambda: dict(RUNS[0][3](), r_reconstructed_depth_interpolated_frame=Img('r32ui', holes.view(np.uint32)))
        RUNS.append(('fi_disocclusion_mask_dm_sil', dispatch_r, 'game', sil_in, ['rw_disocclusion_mask']))
        RUNS.append(('fi_disocclusion_mask_dm', dispatch_r, 'game', sil_in, ['rw_disocclusion_mask']))
    still_pairs = [(k + '_still', k) for k in ('fi_disocclusion_mask_dm', 'fi_disocclusion_mask_dm_sil')
                   if os.path.exists(os.path.join(ref.FSR_DIR, k + '_still.json'))]    # FSR_STILL=1's (build.py fistill, ...)
    if still_pairs:
        dmv = np.zeros((RH, RW, 2), np.float16)                                    # the current frame's vectors: still in
        dmv[(rx[1] // 29 + rx[0] // 17) % 3 == 0] = np.float16(0.05)                # two thirds, the branch ADDS rejections
        still_in = lambda: dict(RUNS[0][3](), r_dilated_motion_vectors=Img('rg16f', dmv))
        for k, base in still_pairs:
            RUNS.append((k, dispatch_r, 'game', still_in, ['rw_disocclusion_mask']))
            RUNS.append((base, dispatch_r, 'game', still_in, ['rw_disocclusion_mask']))
    shadow_in = None
    if all(os.path.exists(os.path.join(ref.FSR_DIR, k + '.json')) for k in
           ('fi_interpolate_hudfall_shadow', 'fi_interpolate_atlas_hudfall_shadow', 'fi_interpolate_hudfall', 'fi_interpolate_atlas_hudfall')):
        # FSR_SHADOW=1's pair (build.py fihmfs, fihfs): the HUD layer with a few covered texels, no previous HUD, and a
        # decision buffer (one word a 16 x 16 block, rows of the grid's width rounded up to 64) of random weights, half 0
        gw, gh = (W + 15) // 16, (H + 15) // 16
        dec = rng.integers(0, 1 << 24, (gh, (gw + 63) & ~63), dtype=np.uint32)
        dec[rng.random(dec.shape) < 0.5] &= np.uint32(0xffff00)
        hud = np.zeros((H, W, 4), np.uint8); hud[::97, ::89] = 200                  # a few texels of HUD
        shadow_in = lambda: dict(RUNS[1][3](), r_hud_layer=Img('rgba8', hud), r_hud_previous=Img('r8', size=(W // 2, H // 2)),
                                 r_still_shadow=Buf(dec.tobytes()))
        RUNS.append(('fi_interpolate_hudfall_shadow', dispatch_d, 'game', shadow_in, ['rw_output', 'rw_inpainting_mask']))
        RUNS.append(('fi_interpolate_hudfall', dispatch_d, 'game', lambda: {k: v for k, v in shadow_in().items() if k != 'r_still_shadow'},
                     ['rw_output', 'rw_inpainting_mask']))
    shadow_out = None
    sil_out = None
    still_out = {}
    for name, groups, kind, inputs, outs in RUNS:
        chain, atlas = (gchain, gatlas) if kind == 'game' else (cchain, catlas)
        a = ref.run(name, groups, dict(inputs(), r_inpainting_pyramid=chain))
        an = name.replace('fi_disocclusion_mask_dm', 'fi_disocclusion_mask_atlas_dm') if '_dm' in name else \
            'fi_interpolate_atlas' + name[len('fi_interpolate'):] if name.startswith('fi_interpolate_hudfall') else name + '_atlas'
        b = ref.run(an, groups, dict(inputs(), r_inpainting_pyramid=atlas))
        if name == 'fi_interpolate_hudfall_shadow': shadow_out = a
        if name == 'fi_interpolate_hudfall' and shadow_out is not None:
            nd = sum(ndiff(shadow_out[o].levels[0], a[o].levels[0]) for o in outs)
            check(nd > 0, 'readers: fi_interpolate_hudfall_shadow differs from fi_interpolate_hudfall where the decision is above 0 in %d texels (its branch ran)' % nd)
            hm = hud.max(-1) > 0.02 * 255                     # the HUD layer's texels: the current frame's pixel, untouched by the branch
            nh = sum(int((shadow_out[o].levels[0][hm] != a[o].levels[0][hm]).any(-1).sum() if shadow_out[o].levels[0].ndim == 3
                         else (shadow_out[o].levels[0][hm] != a[o].levels[0][hm]).sum()) for o in outs)
            check(nh == 0, 'readers: fi_interpolate_hudfall_shadow equals fi_interpolate_hudfall on the %d HUD texels (%d differ)' % (int(hm.sum()), nh))
        eq = all(same(a[o].levels[0], b[o].levels[0]) for o in outs)
        if name == 'fi_disocclusion_mask_dm_sil' and inputs is sil_in: sil_out = a[outs[0]].levels[0]
        if name.endswith('_still'): still_out[name[:-len('_still')]] = a[outs[0]].levels[0]
        elif inputs is still_in and name in still_out:
            nd = ndiff(still_out[name], a[outs[0]].levels[0])
            check(nd > 0, 'readers: %s_still differs from %s where the current frame stands still in %d texels (its branch ran)' % (name, name, nd))
        if name == 'fi_disocclusion_mask_dm' and inputs is sil_in and sil_out is not None:
            nd = ndiff(sil_out, a[outs[0]].levels[0])
            check(nd > 0, 'readers: fi_disocclusion_mask_dm_sil differs from _dm on estimate holes in %d texels (its branch ran)' % nd)
        empty = Img('rgba16f', size=(chain.w, chain.h), mips=chain.mips)
        z = ref.run(name, groups, dict(inputs(), r_inpainting_pyramid=empty))
        nz = sum(ndiff(a[o].levels[0], z[o].levels[0]) for o in outs)
        check(eq and nz > 0, 'readers: %s, atlas equals original bit for bit (%s); %d texels differ with an empty pyramid'
              % (name, '+'.join(outs), nz))
        if not deep: continue
        per, used = [], []
        for l in range(chain.mips):
            p = Img('rgba16f', size=(chain.w, chain.h), mips=chain.mips)
            p.levels = [lv.copy() for lv in chain.levels]; p.levels[l][:] = 0
            r = ref.run(name, groups, dict(inputs(), r_inpainting_pyramid=p))
            used.append(sum(ndiff(a[o].levels[0], r[o].levels[0]) for o in outs)); per.append('%d:%d' % (l, used[-1]))
        # the pyramid's last level SPD writes is 1x1 and on no reader's screen: levels 0..mips-2 must count. 11 mips for
        # the display and for a render of 2304 x 1296; 10 for the game pyramid of a 1920 x 1080 render
        need = spd_setup(0, 0, *((RW, RH) if kind == 'game' else (W, H)))[1][0] - 1
        check(all(used[:need]), 'depends: %s reads levels 0..%d (level:texels changed when it is zeroed) %s' % (name, need - 1, ' '.join(per)))


if __name__ == '__main__':
    sys.exit(main())

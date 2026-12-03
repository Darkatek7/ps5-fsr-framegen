#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FSR_SEQ=tri (tools/fsr/sequence.py; stream-measure.md, "Three consecutive frames for the lab (FSR_SEQ=tri)") on the PC.

  tools/fsr/check-tri.py --selftest [<dir with lsfg_pipe_ft.h of a tri build>]
  tools/fsr/check-tri.py --replay <dir with lsfg_pipe_ft.h and fsr_manifest.json> <dest> [--fault F] [--hdr]

--selftest: tri_stamp.comp (out/fsr/tri_stamp.spv, or LSFG_FSR_DIR) on lavapipe against this file's model, op by op
(count in both kinds of list, ring, capture, at the sequence's offsets and at others) from random state and random
stamps, every byte of both buffers after every op. Then, given a tri build's generated folder (default out/fsr), the
replay below in memory for every fault: with none the capture holds frames k - 1, k and k + 1, the vectors and depth of
k and k + 1 and both strips exactly, the numbers k - 1, k, k + 1 in a row and the tag; each fault must break exactly the
proof it is there for.

--replay: the build's own pass table (lsfg_pipe_ft.h, as the injector's lp_build_stream picks a list's passes: mode 2 in
frame generation's lists, mode 4 in the "game only" ones, the capture section from its first to its last pass and only
in the capture list) run in numpy over synthetic game frames: a textured scene that moves sideways by a varying step,
its vectors (render pixels, current to previous, RG16F) and depth (R32F), the two game display buffers taking turns.
boxcopy, rawmvf, rawdpf and tri_stamp are modelled exactly; LPZ's overlay and menu draw a different pattern into their
boxes in every list (as if the counter and the menu were on), so a capture that showed one would differ from the frame.
The images start as random words (the pool's memory is not cleared), the constants as uploaded. After the capture list
six more lists run (the injector dumps about 200 ms later), then every linear image is written as fsr_dump writes it
(img<i>_<w>x<h>_f<fmt>.bin, 56 named 50 in HDR for an image that is not a capture image) with consts.bin: a folder the
lab's `bin/lab convert tri <folder> --manifest <manifest>` takes. Faults (the flips around the capture list, k + 1):
  none            every flip runs frame generation's list
  game-only       flip k runs the "game only" list (frame generation off for one frame): a gap in the numbers
  no-list         flip k runs no list at all (mh_live gave up: the wait, the space): no number sees it, the strip of
                  list k does (the ring is list k - 1's)
  no-list-before  flip k - 1 runs no list: the restore under LPZ's menu box leaves an older frame's rectangle in frame
                  k - 1, which only the older strip shows
--hdr: 2:10:10:10 frames (the lab must refuse them: the scan's vectors are not the game's in HDR).
The frames are synthetic; nothing of the game is read. Needs numpy (and lavapipe for --selftest): the container of
tools/fsr/Dockerfile."""
import json, os, re, struct, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(os.path.dirname(HERE))
W, H = 3840, 2160
OV = (48, 48, 9 * 28 + 28 - 7, 2 * 49 + 28 - 14)        # mklsfg.py: the counter's box (OVX, OVY, OVW_, OVH_)
MN = ((W - 1472) // 2, (H - 1088) // 2, 1472, 1088)      # and the menu's (MNX, MNY, MNW_, MNH_)
FAULTS = ('none', 'game-only', 'no-list', 'no-list-before')


# ---- tri_stamp.comp, as a model
def stamp_model(op, cnt, at, ring, tag, strip, s, o):
    """s: the state's 12 dwords, o: the stamps buffer's dwords (numpy uint32, changed in place)"""
    if op == 0:
        s[0] += 1; s[cnt] += 1
    elif op == 1:
        o[ring + 1] = o[ring]; o[ring] = s[0]
    else:
        o[at], o[at + 1], o[at + 2], o[at + 3], o[at + 4], o[at + 5], o[at + 6] = o[ring], s[0], o[ring + 1], s[1], s[2], tag, strip


# ---- the generated sequence
def parse_pipe(path):
    """lsfg_pipe_ft.h: kernels, images, passes with their push, the capture images"""
    t = open(path).read()
    sect = lambda what: t.split('static const struct %s FT_%s[] = {' % what, 1)[1].split('\n};', 1)[0]
    kernels = re.findall(r'^\s*\{[^}]*\}, /\* (\S+) \*/$', sect(('lp_kernel', 'KERNELS')), re.M)
    images = [dict(zip(('off', 'size', 'w', 'h', 'fmt', 'sw'), (int(x, 0) for x in m)))
              for m in re.findall(r'^\s*\{(0x[0-9a-f]+), (0x[0-9a-f]+), (\d+), (\d+), (\d+), (\d+)\},?$', sect(('lp_image', 'IMAGES')), re.M)]
    passes = []
    for m in re.finditer(r'^\s*\{(\d+), (\d+), (\d+), (\d+), (\d+), (\d+), "(\w*)", \{([-\d,]*)\}, \{([\d,]*)\}\}, /\* (\S+) \*/$',
                         sect(('lp_pass', 'PASSES')), re.M):
        k, mode, nb, cap, gx, gy = (int(x) for x in m.groups()[:6])
        passes.append(dict(kernel=m.group(10), mode=mode, cap=cap, gx=gx, gy=gy, type=m.group(7),
                           ref=[int(x) for x in m.group(8).split(',')][:nb], push=[int(x) for x in m.group(9).split(',')]))
    cap = [int(x) for x in re.search(r'\{([-\d,]+)\}, \d+, \d+, \d+, \d+, \d+\s*\n\};', t).group(1).split(',')]
    consts_len = int(re.search(r'FT_CONSTS\[(\d+)\]', t).group(1))
    return dict(kernels=kernels, images=images, passes=passes, cap=[c for c in cap if c], consts_len=consts_len)


def list_passes(P, kind, h, capture):
    """the passes of one list, in order, as lp_build_stream emits them and mh_live leaves them (the capture section a NOP
    outside the capture list)"""
    out = [i for i, p in enumerate(P['passes']) if (kind == 'solo') == (p['mode'] == 4) and p['mode'] not in (8, 9, 11)
           and not (5 <= p['mode'] <= 7 and p['mode'] != 5 + h)]
    caps = [n for n, i in enumerate(out) if P['passes'][i]['cap']]
    if caps and not (capture and kind == 'fg'): out = out[:caps[0]] + out[caps[-1] + 1:]
    return out


# ---- synthetic game frames
def scene(n, hdr, seed=7):
    """n frames moving right by a varying step, their vectors and depth; frames as display words"""
    rng = np.random.default_rng(seed)
    steps = [18 + 3 * (i % 4) for i in range(n)]            # display pixels a flip; the vectors change with it
    off = np.cumsum([0] + steps[1:])
    tw = W + int(off[-1]) + 64
    base = np.zeros((H, tw, 3), np.float32)
    for c in range(3):                                      # smooth texture: a coarse random grid, bilinear, plus fine noise
        g = rng.random((H // 32 + 2, tw // 32 + 2)).astype(np.float32)
        yy, xx = np.arange(H) / 32.0, np.arange(tw) / 32.0
        y0, x0 = yy.astype(int), xx.astype(int); fy, fx = (yy - y0)[:, None], (xx - x0)[None, :]
        base[..., c] = (g[y0][:, x0] * (1 - fy) * (1 - fx) + g[y0 + 1][:, x0] * fy * (1 - fx) + g[y0][:, x0 + 1] * (1 - fy) * fx +
                        g[y0 + 1][:, x0 + 1] * fy * fx) * 0.85 + rng.random((H, tw)).astype(np.float32) * 0.15
    frames, vecs, deps = [], [], []
    for i in range(n):
        x = int(off[-1]) - int(off[i])                      # the content moves right: the window moves left
        rgb = base[:, x:x + W]
        if hdr:
            q = np.round(rgb * 1023).astype(np.uint32)
            frames.append(q[..., 0] | q[..., 1] << 10 | q[..., 2] << 20 | np.uint32(3) << 30)
        else:
            q = np.round(rgb * 255).astype(np.uint32)
            frames.append(q[..., 0] | q[..., 1] << 8 | q[..., 2] << 16 | np.uint32(255) << 24)
        v = np.zeros((1296, 2304, 2), np.float16); v[..., 0] = -steps[i] * 2304 / W
        vecs.append(v.view('<u4')[..., 0].copy())
        deps.append(np.full((1296, 2304), 0.01 + 0.0001 * i, np.float32).view('<u4').copy())
    return frames, vecs, deps


# ---- the replay
class Replay:
    def __init__(self, gen, hdr=False, seed=11):
        self.P = parse_pipe(os.path.join(gen, 'lsfg_pipe_ft.h'))
        self.man = json.load(open(os.path.join(gen, 'fsr_manifest.json')))
        self.hdr = hdr
        rng = np.random.default_rng(seed)
        self.mem = []                                       # each image as words (h, w) for 32-bit formats, bytes otherwise
        for i, im in enumerate(self.P['images']):
            bpp = {1: 1, 5: 1, 14: 2, 71: 8}.get(im['fmt'] & 0xffff, 4)
            a = rng.integers(0, 1 << 32, (im['h'], im['w'] * bpp // 4 or 1), dtype=np.uint32) if bpp >= 4 else \
                rng.integers(0, 256, (im['h'], im['w'] * bpp), dtype=np.uint8)
            self.mem.append(np.zeros_like(a) if i == 0 else a)          # the zero image is uploaded
        self.consts = np.zeros(self.P['consts_len'] // 4, np.uint32)    # tri's slot: zero at upload
        self.game = [np.zeros((H, W), np.uint32), np.zeros((H, W), np.uint32)]
        self.gen = np.zeros((H, W), np.uint32)
        self.lists = 0
        known = {'boxcopy', 'rawmvf', 'rawdpf', 'fsr_tri_stamp', 'overlay', 'menu_glass_down', 'menu_glass'}
        assert set(self.P['kernels']) <= known, 'check-tri.py has no model of %s' % (set(self.P['kernels']) - known)

    def res(self, ref, k, tex):
        if ref == -1: return self.game[1 - k]
        if ref == -2: return self.game[k]
        if ref == -3: return self.gen
        if ref in (-20, -21): return tex[ref]
        if ref <= -100: return ('const', -100 - ref)
        if ref == -11: return None                          # the menu's text and font
        assert ref >= 0, ref
        return self.mem[ref]

    def run_list(self, kind, k, h, capture, tex):
        self.lists += 1
        for i in list_passes(self.P, kind, h, capture):
            p = self.P['passes'][i]; kn = p['kernel']
            R = [self.res(r, k, tex) for r in p['ref']]
            if kn == 'boxcopy':
                sx, sy, dx, dy, w, h_ = p['push']
                src, dst = R
                w, h_ = min(w, p['gx'] * 8, dst.shape[1] - dx), min(h_, p['gy'] * 8, dst.shape[0] - dy)
                blk = np.zeros((h_, w), np.uint32)                 # loads outside the source read 0
                sh_, sw_ = max(0, min(h_, src.shape[0] - sy)), max(0, min(w, src.shape[1] - sx))
                blk[:sh_, :sw_] = src[sy:sy + sh_, sx:sx + sw_]
                dst[dy:dy + h_, dx:dx + w] = blk
            elif kn in ('rawmvf', 'rawdpf'):
                src, dst = R
                th, tw = src.shape                                  # the injector's push: the game texture's size
                hh, ww = min(th, p['gy'] * 8, dst.shape[0]), min(tw, p['gx'] * 8, dst.shape[1])
                dst[:hh, :ww] = src[:hh, :ww]
            elif kn == 'fsr_tri_stamp':
                (_, slot), out = R
                s = self.consts[slot * 12:slot * 12 + 12]
                stamp_model(*p['push'], s, out.reshape(-1))
            elif kn == 'overlay':
                x, y, w, h_ = OV; R[0][y:y + h_, x:x + w] = np.uint32(0x0f000000 + self.lists)
            elif kn == 'menu_glass':
                x, y, w, h_ = MN; R[0][y:y + h_, x:x + w] = np.uint32(0x0e000000 + self.lists)
            # menu_glass_down: writes only the glass image, which nothing here reads

    def dump(self, dest):
        os.makedirs(dest, exist_ok=True)
        for i in range(1, len(self.P['images'])):
            im = self.P['images'][i]
            if im['sw']: continue
            fmt = im['fmt'] & 0xffff
            if self.hdr and fmt == 56 and i not in self.P['cap']: fmt = 50
            self.mem[i].tofile(os.path.join(dest, 'img%d_%dx%d_f%d.bin' % (i, im['w'], im['h'], fmt)))
        self.consts.tofile(os.path.join(dest, 'consts.bin'))


def replay(gen, fault='none', hdr=False, before=6, after=6):
    """flips 0 .. before + 1 + after; the capture is requested at flip c = before + 1 (list k + 1); returns the replay and
    the scene"""
    assert fault in FAULTS, fault
    n = before + 2 + after
    frames, vecs, deps = scene(n, hdr)
    r = Replay(gen, hdr)
    c = before + 1
    kinds = ['fg'] * n
    if fault == 'game-only': kinds[c - 1] = 'solo'
    if fault == 'no-list': kinds[c - 1] = None
    if fault == 'no-list-before': kinds[c - 2] = None
    hist = 0
    for i in range(n):
        k = i % 2                                           # the game's two display buffers take turns
        r.game[k][:] = frames[i]
        if kinds[i] is None: continue
        r.run_list(kinds[i], k, hist % 3, i == c, {-20: vecs[i], -21: deps[i]})
        if kinds[i] == 'fg': hist += 1
    return r, dict(frames=frames, vecs=vecs, deps=deps, c=c, kinds=kinds)


def named(r):
    E = {e['name']: e for e in r.man['images']}
    def img(nm):
        e = E[nm]; return r.mem[e['index']][:e['h'], :e['w']]
    return img


def selftest_replay(gen):
    ok = True
    def check(cond, what):
        nonlocal ok
        print('  %-4s %s' % ('ok' if cond else 'FAIL', what)); ok &= bool(cond)
    T = json.load(open(os.path.join(gen, 'fsr_manifest.json'))).get('tri')
    if not T: raise SystemExit('%s is not a tri build (no "tri" in its manifest)' % gen)
    y, rows = T['strip']['y'], T['strip']['rows']
    for fault in FAULTS:
        r, sc = replay(gen, fault)
        img, F, c = named(r), sc['frames'], sc['c']
        st = img('tri_stamps').reshape(-1)
        rec = 'stamps k-1 %d, k %d, k+1 %d; lists %d + %d "game only"' % (st[2], st[0], st[1], st[3], st[4])
        num = st[2] >= 1 and st[0] == st[2] + 1 and st[1] == st[0] + 1
        sk = np.array_equal(img('tri_strip_k'), img('previous_full')[y:y + rows])
        skm1 = np.array_equal(img('tri_strip_km1'), img('tri_frame_km1')[y:y + rows])
        if fault == 'none':
            check(all(np.array_equal(img(a), b) for a, b in (('tri_frame_km1', F[c - 2]), ('previous_full', F[c - 1]), ('current_full', F[c]),
                                                               ('tri_vectors_k', sc['vecs'][c - 1]), ('game_vectors', sc['vecs'][c]),
                                                               ('tri_depth_k', sc['deps'][c - 1]), ('game_depth', sc['deps'][c]))),
                  'none: the capture holds frames k-1, k, k+1 and the vectors and depth of k and k+1 exactly, without LPZ\'s boxes')
            check(num and sk and skm1 and st[5] == T['stamps']['tag'] and st[6] == y | rows << 16 and st[4] == 0,
                  'none: numbers in a row, both strips equal their frames\' rows, tag and strip place (%s)' % rec)
        elif fault == 'game-only':
            check(not num and st[1] == st[0] + 2 and st[4] == 1, 'game-only: a gap in the numbers (%s)' % rec)
        elif fault == 'no-list':
            check(num and not sk, 'no-list: the numbers in a row, the strip of list k not frame k\'s (%s)' % rec)
        else:
            check(num and sk and not skm1, 'no-list-before: numbers and strip k as without it, the older strip not frame k-1\'s (%s)' % rec)
            x, yy, w, hh = MN
            check(not np.array_equal(img('tri_frame_km1')[yy:yy + hh, x:x + w], F[c - 2][yy:yy + hh, x:x + w]) and
                  np.array_equal(img('tri_frame_km1')[OV[1] + OV[3]:yy], F[c - 2][OV[1] + OV[3]:yy]),
                  'no-list-before: frame k-1 carries an older frame inside the menu box, and is frame k-1 between the boxes (the restore)')
    return ok


def selftest_kernel():
    import ref
    rng = np.random.default_rng(3)
    ok = True
    s = rng.integers(0, 1 << 20, 12, dtype=np.uint32); o = rng.integers(0, 1 << 32, 128, dtype=np.uint32)
    ops = [(0, 1, 0, 64), (0, 2, 0, 64), (1, 1, 0, 64), (2, 1, 0, 64)] * 6 + [(2, 1, 9, 100), (1, 2, 0, 31), (0, 5, 3, 3), (2, 2, 40, 7)]
    rng.shuffle(ops)
    for n, (op, cnt, at, ring) in enumerate(ops):
        push = [op, cnt, at, ring, int(rng.integers(0, 1 << 32)), int(rng.integers(0, 1 << 32))]
        sb, ob = ref.Buf(s.tobytes()), ref.Buf(o.tobytes())
        ref.run('tri_stamp', (1, 1, 1), {'st': sb, 'sb': ob}, push=push)
        stamp_model(*push, s, o)
        same = np.frombuffer(sb.data, np.uint32).tolist() == s.tolist() and np.frombuffer(ob.data, np.uint32).tolist() == o.tolist()
        if not same:
            print('  FAIL op %d %s: lavapipe and the model differ' % (n, push)); ok = False
            s, o = np.frombuffer(sb.data, np.uint32).copy(), np.frombuffer(ob.data, np.uint32).copy()
    print('  %-4s tri_stamp on lavapipe equals the model in every dword of state and stamps after each of %d ops' % ('ok' if ok else 'FAIL', len(ops)))
    return ok


def main(av):
    if not av or av[0] in ('-h', '--help'): print(__doc__); return 0
    if av[0] == '--selftest':
        gen = av[1] if len(av) > 1 else os.path.join(ROOT, 'out', 'fsr')
        ok = selftest_kernel() & selftest_replay(gen)
        print('check-tri selftest:', 'PASS' if ok else 'FAIL')
        return 0 if ok else 1
    if av[0] == '--replay':
        fault = av[av.index('--fault') + 1] if '--fault' in av else 'none'
        r, sc = replay(av[1], fault, '--hdr' in av)
        r.dump(av[2])
        st = named(r)('tri_stamps').reshape(-1)
        print('replay %s%s: %d lists, flips %s around the capture; stamps k-1 %d, k %d, k+1 %d -> %s' % (
            fault, ' (HDR)' if '--hdr' in av else '', r.lists, sc['kinds'][sc['c'] - 2:sc['c'] + 1], st[2], st[0], st[1], av[2]))
        return 0
    print(__doc__); return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

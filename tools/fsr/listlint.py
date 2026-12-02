#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""List lint for the FSR test build: the injector's per-frame lists and descriptor tables of the FT sequence, built on
the PC by the injector's own code (tools/fsr/listlint.c around lpz/source/mihawk/lsfg_build.h) and checked here.

  listlint.py <dir> [--cflags "-DFSR_HOOK_COPY ..."] [--sdr] [--diff <other dir>] [--dump <file>] [--quiet] [--selftest]

<dir> holds what tools/fsr/sequence.py generated for one build (lsfg_pipe_ft.h, fsr_manifest.json, fsr_copy.h);
the kernels' json are read from out/fsr. The defines a build passes to the injector (FSR_HOOK_COPY, FSR_HUD_LAYER,
FSR_PROF, FSR_HOOK_MARKER, ...) come from --cflags; tools/fsr/build-test.sh passes its own. Exit 1 on a finding.

What it checks, for each of the eight lists (two display buffers k times three history variants h, and the two
"game only" lists) and the tables they use:
  framing   every word belongs to a type-3 packet whose count leads exactly to the next header, the list ends exactly
            at its length, every opcode is one LPZ emits and has that opcode's length, the list fits its slot with the
            injector's margin; the capture section and the NOP the injector puts over it start and end on packet
            boundaries; the three overlay words the injector writes every frame lie in a user-data payload.
  addresses every address a packet writes or reads (RELEASE_MEM, WAIT_REG_MEM, COPY_DATA, LOAD_SH_REG with its
            register offset, the dispatch's code and table pointers) lies in the sequence's allocation, in the part
            that kind of access belongs to (marks, control area, code, tables); the copy control area's records are
            only reached where uphook.h places them.
  dispatch  each DISPATCH_DIRECT runs a kernel of the sequence with that kernel's registers (PGM, RSRC1/2, thread
            counts), the table of exactly this list variant and pass, and the pass's group counts; a barrier follows.
  tables    every pass's table decoded at RADV's layout from the kernel's bindings (FSR kernels: their json in
            out/fsr; the types, count and order must be the pass's), and every descriptor checked: buffers and
            uniform blocks inside the allocation with a range that covers the block, images that are one of the
            sequence's images (address, size, format, tiling), a display buffer, or a descriptor the game gave,
            verbatim; storage images not on the game's memory.
With --diff it prints the packets one list has and the other has not, addresses normalised to the allocation.
--selftest injects the faults the console's crashes of runs 39 and 40 were suspected of (a packet count off by one, an
address without the allocation's base, a descriptor at 0x20000, another pass' table, bindings that are not the
kernel's, a capture section off by a word, ...) into this build's lists and tables, one at a time: each must be caught.
"""
import json, os, re, subprocess, sys, tempfile, difflib

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
FSR_DIR = os.path.join(ROOT, 'out', 'fsr')

# Stand-ins for what the console supplies (the values of a run's log of 2026-12-01, HDR): LPZ's allocation, the display
# buffers, and the game's motion vector and depth textures as its own descriptors describe them.
VA = 0x202200000
GAME = (0x1f0000000, 0x1f2000000)          # the game's two display buffers (stand-ins: the log does not print them)
GEN = 0x200200000                          # the third display buffer (boot3)
EXT = {0: 'fba9e600 c1d00000 0143c23f 91b0022c 00000000 00700000 006b0000 00fbaaac',     # -20 motion vectors
       1: '105e8200 c1600000 0143c23f 91800204 00000000 00700000 00280000 00105f7e',     # -21 depth
       2: 'fbdfda00 c3800000 0021c3bf 91b00fac 00000000 00700000 00000000 00000000'}     # -22 the HUD layer (stand-in)
HOOK = {0: 'fba9e600 c1d00000 0143c23f 91b0022c 00000000 00700000 006b0000 00fbaaac'}    # -44, as apply is handed it

OPS = {0x10: 'NOP', 0x15: 'DISPATCH_DIRECT', 0x3c: 'WAIT_REG_MEM', 0x40: 'COPY_DATA', 0x46: 'EVENT_WRITE',
       0x49: 'RELEASE_MEM', 0x58: 'ACQUIRE_MEM', 0x5f: 'LOAD_SH_REG', 0x76: 'SET_SH_REG'}
LEN = {0x15: 5, 0x3c: 7, 0x40: 6, 0x46: 2, 0x49: 8, 0x58: 8, 0x5f: 5}     # whole packet, in dwords
REG = {0xb810: 'START_X', 0xb814: 'START_Y', 0xb818: 'START_Z', 0xb81c: 'NUM_THREAD_X', 0xb820: 'NUM_THREAD_Y',
       0xb824: 'NUM_THREAD_Z', 0xb830: 'PGM_LO', 0xb834: 'PGM_HI', 0xb848: 'PGM_RSRC1', 0xb84c: 'PGM_RSRC2',
       0xb854: 'RESOURCE_LIMITS', 0xb858: 'STATIC_THREAD_MGMT_SE0', 0xb85c: 'STATIC_THREAD_MGMT_SE1', 0xb860: 'TMPRING_SIZE',
       0xb864: 'STATIC_THREAD_MGMT_SE2', 0xb868: 'STATIC_THREAD_MGMT_SE3', 0xb890: 'USER_ACCUM_0', 0xb894: 'USER_ACCUM_1',
       0xb898: 'USER_ACCUM_2', 0xb89c: 'USER_ACCUM_3', 0xb8a0: 'PGM_RSRC3'}
for i in range(16): REG[0xb900 + 4 * i] = 'USER_DATA_%d' % i
BPP = {1: 1, 5: 1, 14: 2, 11: 2, 20: 4, 22: 4, 28: 4, 29: 4, 50: 4, 56: 4, 71: 8, 36: 4, 24: 4}   # bytes a texel
LPZ_TYPES = {'boxcopy': 'II', 'vg_clear': 'BBB', 'rawmvf': 'TI', 'rawdpf': 'TI', 'fsr_hud_window': 'TI'}

class Lint:
    def __init__(self, name): self.name, self.findings = name, []
    def bad(self, where, what): self.findings.append('%s: %s' % (where, what))

def helpers(dst):
    """tdesc, sh, barrier and g_push_at exactly as lpz/source/mihawk/main.c has them"""
    src = open(os.path.join(ROOT, 'lpz', 'source', 'mihawk', 'main.c')).read()
    out = []
    for name in ('tdesc', 'sh', 'barrier'):
        m = re.search(r'^static [^\n]*\b%s\(.*?^}\n' % name, src, re.S | re.M)
        assert m, 'main.c: %s not found' % name
        out.append(m.group(0))
    m = re.search(r'^static uint32_t \*g_push_at;.*\n', src, re.M); assert m
    out.append(m.group(0))
    font = open(os.path.join(ROOT, 'lpz', 'source', 'mihawk', 'font_bin.h')).read(200)
    assert '#define FONT_LEN 98304' in font, 'font_bin.h: FONT_LEN changed; update listlint.c'
    open(os.path.join(dst, 'lint_helpers.h'), 'w').write(''.join(out))

def build(gen, cflags, hdr):
    with tempfile.TemporaryDirectory() as tmp:
        helpers(tmp)
        exe = os.path.join(tmp, 'listlint')
        cc = os.environ.get('CC', 'cc')
        cmd = [cc, '-O1', '-Wall', '-Werror', '-Wno-unused-function', '-Wno-unused-variable', '-DLPZ_FSR'] + cflags.split() + \
              ['-I' + gen, '-I' + tmp, '-I' + os.path.join(ROOT, 'lpz', 'source', 'lsfg'), '-I' + os.path.join(ROOT, 'lpz', 'source', 'mihawk'),
               '-I' + os.path.join(ROOT, 'tools', 'fsr'), os.path.join(ROOT, 'tools', 'fsr', 'listlint.c'), '-o', exe]
        subprocess.run(cmd, check=True)
        args = [exe, hex(VA), hex(GAME[0]), hex(GAME[1]), hex(GEN), '1' if hdr else '0']
        for e, w in EXT.items(): args += ['ext%d' % e] + w.split()
        for e, w in HOOK.items(): args += ['hook%d' % e] + w.split()
        return json.loads(subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout)

def packets(words):
    """[(offset, opcode, packet words)] or raises at the first word that does not frame"""
    out, i = [], 0
    while i < len(words):
        h = words[i]
        if h >> 30 != 3: raise ValueError('word %d: %#010x is not a type-3 header' % (i, h))
        n = ((h >> 16) & 0x3fff) + 2
        if i + n > len(words): raise ValueError('word %d: %s of %d dwords runs past the list\'s end (%d)' % (i, OPS.get((h >> 8) & 0xff, hex((h >> 8) & 0xff)), n, len(words)))
        out.append((i, (h >> 8) & 0xff, words[i:i + n])); i += n
    return out

def a64(lo, hi): return (lo & 0xffffffff) | ((hi & 0xffff) << 32)

def regions(d, man):
    va = d['va']; R = []
    def add(name, off, size, kind): R.append((va + off, va + off + size, name, kind))
    add('code', 0, d['code_len'], 'code')
    add('tables', d['off_tables'], d['off_mark'] - d['off_tables'], 'tables')
    add('marks', d['off_mark'], 0x1000, 'mark')
    add('constants', d['off_const'], d['consts_len'], 'const')
    add('lists', d['off_stream'], 8 * d['stream_slot'], 'lists')
    add('ui', d['off_ui'], 4096 + d['font_len'], 'ui')
    for i, (off, size, w, h, fmt, sw) in enumerate(d['images']):
        if size: add('image %d' % i, d['off_images'] + off, size, 'image')
    return R

def where(R, a, n=1):
    for lo, hi, name, kind in R:
        if lo <= a and a + n <= hi: return name, kind
    return None, None

def norm(d, a):
    """an address as the allocation's part and offset (for diffs)"""
    va = d['va']
    if va <= a < va + d['total']:
        for name, lo in sorted([('code', 0), ('tables', d['off_tables']), ('marks', d['off_mark']), ('consts', d['off_const']),
                                ('lists', d['off_stream']), ('ui', d['off_ui']), ('images', d['off_images'])], key=lambda x: -x[1]):
            if a - va >= lo:
                if name == 'images':
                    for i, im in enumerate(d['images']):
                        lo_i = va + d['off_images'] + im[0]
                        if lo_i <= a < lo_i + max(im[1], 1): return 'img%d+%#x' % (i, a - lo_i)
                return '%s+%#x' % (name, a - va - lo)
    return '%#x' % a

def kname(man, d, k):
    """the kernel id of kernel k: the manifest names every pass' kernel; mklsfg numbers kernels in first use"""
    for p, q in zip(man['passes'], d['passes']):
        if q['k'] == k: return p['kernel']
    return '?%d' % k

def kernel_json(sid):
    if not sid.startswith('fsr_'): return None
    p = os.path.join(FSR_DIR, sid[4:] + '.json')
    return json.load(open(p)) if os.path.exists(p) else None

def table_layout(types):
    """byte offset of each binding, as lp_build_table places them (RADV's two passes)"""
    al = lambda c: 32 if c in 'TIS' else 16
    sz = {'U': 16, 'B': 16, 'P': 16, 'T': 64, 'I': 32, 'S': 0x60}
    first = 16 if types and al(types[-1]) == 32 else 32
    at, off = 0, [None] * len(types)
    for ps in range(2):
        for i, c in enumerate(types):
            if (ps == 0) != (al(c) == first): continue
            if c in 'TIS': at = (at + 31) & ~31
            off[i] = at; at += sz[c]
    return off, at

def tdesc_decode(w):
    base = ((w[0] & 0xffffffff) << 8) | ((w[1] & 0xff) << 40)
    fmt = (w[1] >> 20) & 0x1ff
    wd = (((w[2] & 0x3fff) << 2) | (w[1] >> 30)) + 1
    ht = ((w[2] >> 14) & 0x3fff) + 1
    sw = (w[3] >> 20) & 0x1f; typ = w[3] >> 28; sel = w[3] & 0xfff
    return dict(base=base, fmt=fmt, w=wd, h=ht, sw=sw, type=typ, sel=sel)

def check(d, man, lint, prof):
    va, R = d['va'], regions(d, man)
    npass, tsz = len(d['passes']), d['table_sz']
    ctl = None
    if 'copy' in d:
        c = d['copy']; ci = d['images'][c['ctl_img']]
        ctl = (va + d['off_images'] + ci[0], ci[1])
    game_descs = {tuple(int(x, 16) for x in w.split()) for w in list(EXT.values()) + list(HOOK.values())}
    game_bases = {tdesc_decode(list(g))['base'] for g in game_descs}
    disp = {GAME[0], GAME[1], GEN}
    names = [kname(man, d, k) for k in range(len(d['kernels']))]
    # ---- the tables
    tables = d['tables']; used_rows = set()
    for slot in range(6):
        for i, p in enumerate(d['passes']):
            if p['mode'] == 11 and slot: continue
            base = (slot * npass + i) * tsz // 4
            t = tables[base:base + tsz // 4]
            where_ = 'table k%d h%d pass %d (%s)' % (slot // 3, slot % 3, i, names[p['k']])
            types = p['type']; sid = names[p['k']]
            j = kernel_json(sid)
            if j is not None:
                kinds = {'texture': 'T', 'image': 'I', 'buffer': 'B', 'uniform': 'U', 'sampler': 'P'}
                want = ''.join(kinds[b['kind']] for b in sorted(j['bindings'], key=lambda b: b['new']))
                if want != types: lint.bad(where_, 'bindings %s, the kernel\'s json has %s' % (types, want))
            elif sid in LPZ_TYPES and LPZ_TYPES[sid] != types: lint.bad(where_, 'bindings %s, LPZ\'s kernel takes %s' % (types, LPZ_TYPES[sid]))
            off, size = table_layout(types)
            if size > tsz: lint.bad(where_, 'table of %d bytes, the slot holds %d' % (size, tsz)); continue
            for b, (c, ref) in enumerate(zip(types, p['ref'])):
                w = t[off[b] // 4: off[b] // 4 + (16 if c == 'T' else 8 if c == 'I' else 24 if c == 'S' else 4)]
                bw = '%s binding %d (%s, ref %d)' % (where_, b, c, ref)
                if c in 'UB':
                    a = a64(w[0], w[1]); n = w[2]
                    nm, kind = where(R, a, max(n, 1))
                    if nm is None: lint.bad(bw, 'buffer %#x + %d not inside the allocation' % (a, n))
                    if c == 'U':
                        if kind != 'const': lint.bad(bw, 'uniform block at %s, not in the constants' % norm(d, a))
                        if j is not None:
                            need = [bb for bb in j['bindings'] if bb['kind'] == 'uniform']
                            nb = sorted(need, key=lambda bb: bb['new'])[[x for x in types[:b + 1]].count('U') - 1]['bytes']
                            if n < nb: lint.bad(bw, 'uniform range %d, the block is %d bytes' % (n, nb))
                    if c == 'B' and ref >= 0:
                        im = d['images'][ref]
                        if a != va + d['off_images'] + im[0] or n != im[1]: lint.bad(bw, 'buffer of image %d at %s + %d' % (ref, norm(d, a), n))
                elif c in 'TIS':
                    x = tdesc_decode(w)
                    if tuple(w[:8]) in game_descs or (c == 'T' and x['base'] in game_bases):   # -41: the game's, uncompressed
                        if c == 'I': lint.bad(bw, 'a storage image on the game\'s texture %#x' % x['base'])
                        continue
                    if x['base'] in disp:
                        if (x['w'], x['h']) != (3840, 2160): lint.bad(bw, 'display buffer of %dx%d' % (x['w'], x['h']))
                        continue
                    nm, kind = where(R, x['base'])
                    if kind != 'image': lint.bad(bw, 'image at %#x (%s): not one of the sequence\'s images, a display buffer or a game descriptor' % (x['base'], norm(d, x['base']))); continue
                    k = int(nm.split()[1]); im = d['images'][k]
                    fmt = im[4] & 0xffff
                    if x['w'] * x['h'] * BPP.get(x['fmt'], 4) > im[1] + (1 << 16) and x['sw'] == 0:
                        lint.bad(bw, 'linear %dx%d format %d is larger than image %d (%d bytes)' % (x['w'], x['h'], x['fmt'], k, im[1]))
                    # an alias (an entry of no size of its own) over image k's memory, where its descriptor says
                    rim = d['images'][ref] if ref >= 0 else None
                    if ref >= 0 and ref != k and not (rim[1] == 0 and im[0] <= rim[0] < im[0] + im[1] and x['base'] == va + d['off_images'] + rim[0]):
                        lint.bad(bw, 'describes image %d, the pass binds %d' % (k, ref))
                    if ref >= 0 and (x['w'], x['h']) != (d['images'][ref][2], d['images'][ref][3]):
                        lint.bad(bw, 'size %dx%d, image %d is %dx%d' % (x['w'], x['h'], ref, d['images'][ref][2], d['images'][ref][3]))
                    if x['type'] not in (9, 13): lint.bad(bw, 'image type %d' % x['type'])
            if p['mode'] != 11 or slot == 0: used_rows.add((slot, i))
    # ---- the lists
    for s, L in enumerate(d['lists']):
        words, nm = L['words'], ('list k%d h%d' % (s // 3, s % 3)) if s < 6 else 'list k%d game only' % (s - 6)
        if len(words) * 4 > d['stream_slot']: lint.bad(nm, '%d words, the slot holds %d' % (len(words), d['stream_slot'] // 4))
        try: P = packets(words)
        except ValueError as e: lint.bad(nm, str(e)); continue
        starts = {o for o, _, _ in P}
        co, cl = L['cap']
        if co:
            if co not in starts: lint.bad(nm, 'capture section begins at word %d, inside a packet' % co)
            if co + cl not in starts and co + cl != len(words): lint.bad(nm, 'capture section ends at word %d, inside a packet' % (co + cl))
            if cl < 2: lint.bad(nm, 'capture section of %d words' % cl)
            try: packets(words[:co] + [0xc0001000 | ((cl - 2) << 16)] + words[co + 1:])
            except ValueError as e: lint.bad(nm, 'with the NOP over the capture section: %s' % e)
        regs, val, mk = {}, None, va + d['off_mark']
        user = set()
        pi = 0
        order = [i for i, p in enumerate(d['passes']) if (p['mode'] == 4) == (s >= 6) and p['mode'] != 11 and
                 not (p['mode'] in (5, 6, 7) and p['mode'] != 5 + (s % 3 if s < 6 else 0)) and p['mode'] not in (9,)]
        last_dispatch = None
        for idx, (o, op, w) in enumerate(P):
            name = OPS.get(op)
            if name is None: lint.bad(nm, 'word %d: opcode %#x' % (o, op)); continue
            if op in LEN and len(w) != LEN[op]: lint.bad(nm, 'word %d: %s of %d dwords (%d expected)' % (o, name, len(w), LEN[op]))
            def mem(a, n, what, kinds):
                rn, kind = where(R, a, n)
                if rn is None: lint.bad(nm, 'word %d: %s %s at %#x: outside the allocation' % (o, name, what, a)); return
                if kind not in kinds: lint.bad(nm, 'word %d: %s %s at %s: in %s' % (o, name, what, norm(d, a), rn))
                if ctl and rn == 'image %d' % d['copy']['ctl_img']:
                    r = a - ctl[0]
                    okr = [(d['copy']['gpu'], d['copy']['gpu'] + 128), (d['copy']['flip'], d['copy']['flip'] + 6 * 32),
                           (d['copy']['caprec'], d['copy']['caprec'] + 32), (d['copy']['caplist'], d['copy']['caplist'] + 32),
                           (d['copy']['cleared'], d['copy']['cleared'] + 16), (d['copy']['fresh'], d['copy']['fresh'] + 6 * 64)]
                    if not any(lo <= r and r + n <= hi for lo, hi in okr):
                        lint.bad(nm, 'word %d: %s %s at control area +%#x: not a record of uphook.h' % (o, name, what, r))
            if op == 0x76:
                reg = 0xb000 + 4 * w[1]
                for q, v in enumerate(w[2:]):
                    r = reg + 4 * q
                    if r not in REG: lint.bad(nm, 'word %d: SET_SH_REG of %#x' % (o, r))
                    regs[r] = v
                if reg == 0xb900 and len(w) - 2 >= 6: user.add(o + 2 + 3)   # the push words: USER_DATA_3..5 of a pass
            elif op == 0x49:
                a = a64(w[3], w[4]); mem(a, 8 if (w[2] >> 29) in (2, 3) else 4, 'destination', ('mark', 'image'))
                if (w[2] >> 29) == 1 or (w[2] >> 29) == 2: val = (a, w[5])
            elif op == 0x3c:
                a = a64(w[2], w[3]); mem(a, 4, 'address', ('mark',))
                if (w[1] & 0x10) and val and (a, w[4]) != val: lint.bad(nm, 'word %d: waits for %#x at %s, the release before wrote %#x at %s' % (o, w[4], norm(d, a), val[1], norm(d, val[0])))
            elif op == 0x40:
                ss, ds, n = w[1] & 0xf, (w[1] >> 8) & 0xf, 8 if w[1] & (1 << 16) else 4
                if ss in (1, 2): mem(a64(w[2], w[3]), n, 'source', ('mark', 'image'))
                elif ss == 0:
                    if 0xb000 + 4 * w[2] not in REG and w[2] * 4 + 0xb000 != 0xb860 and w[2] != 0xb860 >> 2: lint.bad(nm, 'word %d: COPY_DATA from register %#x' % (o, w[2]))
                elif ss != 5 and ss != 9: lint.bad(nm, 'word %d: COPY_DATA source select %d' % (o, ss))
                if ds == 5 or ds == 2: mem(a64(w[4], w[5]), n, 'destination', ('mark', 'image'))
                else: lint.bad(nm, 'word %d: COPY_DATA destination select %d' % (o, ds))
            elif op == 0x5f:
                a = a64(w[1], w[2]) + 4 * w[3]   # the packet loads from address + 4 * register offset (stream-measure.md)
                mem(a, 4 * w[4], 'load (address + 4 x register offset)', ('mark',))
            elif op == 0x58:
                if w[1:] != [0, 0xffffffff, 0xffffff, 0, 0, 0xa, 0x380]: lint.bad(nm, 'word %d: ACQUIRE_MEM %s' % (o, ' '.join('%x' % x for x in w[1:])))
            elif op == 0x46:
                if w[1] not in (0x407,): lint.bad(nm, 'word %d: EVENT_WRITE %#x' % (o, w[1]))
            elif op == 0x15:
                if pi >= len(order): lint.bad(nm, 'word %d: a dispatch more than the passes of this list' % o); continue
                i = order[pi]; pi += 1; p = d['passes'][i]; kk = d['kernels'][p['k']]
                pd = 'word %d: dispatch of pass %d (%s)' % (o, i, names[p['k']])
                code = (regs.get(0xb830, 0) << 8) | ((regs.get(0xb834, 0) & 0xff) << 40)
                if code != va + kk[0]: lint.bad(nm, '%s: code at %s, the kernel is at code+%#x' % (pd, norm(d, code), kk[0]))
                if (regs.get(0xb848), regs.get(0xb84c)) != (kk[1], kk[2]): lint.bad(nm, '%s: RSRC1/2 %s' % (pd, (regs.get(0xb848), regs.get(0xb84c))))
                if (regs.get(0xb81c), regs.get(0xb820), regs.get(0xb824)) != tuple(kk[3:6]): lint.bad(nm, '%s: thread counts' % pd)
                if (w[1], w[2], w[3]) != (p['gx'], p['gy'], 1): lint.bad(nm, '%s: groups %s, the pass has %dx%d' % (pd, w[1:4], p['gx'], p['gy']))
                slot = s if s < 6 else (s - 6) * 3
                tb = va + d['off_tables'] + (slot * npass + i) * tsz
                if regs.get(0xb908) != tb & 0xffffffff: lint.bad(nm, '%s: table pointer %#x, its table is %s' % (pd, regs.get(0xb908, 0), norm(d, tb)))
                if (va >> 32) != (tb >> 32): lint.bad(nm, '%s: the table\'s high bits differ from the code\'s patch' % pd)
                if kk[7] and not (regs.get(0xb900) and regs.get(0xb904)): lint.bad(nm, '%s: scratch without its base' % pd)
                if kk[6] == 2 and names[p['k']] == 'vg_clear':
                    ew, eh = regs.get(0xb90c), regs.get(0xb910)
                    if ew * p['gx'] and (p['gx'] * 8 < ew or p['gy'] * 8 < eh): lint.bad(nm, '%s: groups cover less than %dx%d' % (pd, ew, eh))
                    for b, ref in enumerate(p['ref'][:2]):
                        if ref >= 0 and ew * eh * 4 > d['images'][ref][1]: lint.bad(nm, '%s: clears %d words of image %d (%d bytes)' % (pd, ew * eh, ref, d['images'][ref][1]))
                # a barrier: RELEASE_MEM then WAIT_REG_MEM on the same value, after the CS partial flush
                nxt = [q for _, q, _ in P[idx + 1:idx + 4]]
                if nxt[:3] != [0x46, 0x49, 0x3c]: lint.bad(nm, '%s: not followed by the flush and a barrier (%s)' % (pd, [OPS.get(q) for q in nxt]))
        if pi != len(order): lint.bad(nm, '%d dispatches, %d passes in this list' % (pi, len(order)))
        for q in L['ov']:
            if q and q not in user: lint.bad(nm, 'overlay words at %d..%d are not a pass\'s push words (USER_DATA_3..5)' % (q, q + 2))

def sig(d, o, op, w):
    """a packet as text, addresses normalised"""
    name = OPS.get(op, hex(op))
    if op == 0x76:
        reg = 0xb000 + 4 * w[1]
        vals = []
        for q, v in enumerate(w[2:]):
            r = reg + 4 * q
            if r in (0xb830, 0xb908): vals.append('%s=%s' % (REG[r], norm(d, (v << 8) if r == 0xb830 else (d['va'] & ~0xffffffff) | v)))
            else: vals.append('%s=%#x' % (REG.get(r, hex(r)), v))
        return 'SET_SH_REG ' + ' '.join(vals)
    if op == 0x49: return 'RELEASE_MEM %x %x -> %s data %#x' % (w[1], w[2], norm(d, a64(w[3], w[4])), w[5] if (w[2] >> 29) == 1 else 0) if (w[2] >> 29) != 1 or w[5] < 0x1000 else 'RELEASE_MEM %x %x -> %s (barrier value)' % (w[1], w[2], norm(d, a64(w[3], w[4])))
    if op == 0x3c: return 'WAIT_REG_MEM %s (barrier value)' % norm(d, a64(w[2], w[3]))
    if op == 0x40:
        ss = w[1] & 0xf
        src = norm(d, a64(w[2], w[3])) if ss in (1, 2) else 'reg %#x' % (0xb000 + 4 * w[2]) if ss == 0 else '%#x' % w[2]
        return 'COPY_DATA %x %s -> %s' % (w[1], src, norm(d, a64(w[4], w[5])))
    if op == 0x5f: return 'LOAD_SH_REG %s reg %#x n %d' % (norm(d, a64(w[1], w[2])), 0xb000 + 4 * w[3], w[4])
    if op == 0x15: return 'DISPATCH_DIRECT %d %d %d %#x' % tuple(w[1:5])
    return '%s %s' % (name, ' '.join('%x' % x for x in w[1:]))

def diff(a, b, na, nb, slot=0):
    pa = [sig(a, *x) for x in packets(a['lists'][slot]['words'])]
    pb = [sig(b, *x) for x in packets(b['lists'][slot]['words'])]
    wa = {i: len(x[2]) for i, x in enumerate(packets(a['lists'][slot]['words']))}
    wb = {i: len(x[2]) for i, x in enumerate(packets(b['lists'][slot]['words']))}
    sm = difflib.SequenceMatcher(None, pa, pb, autojunk=False)
    na_w = nb_w = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal': continue
        for i in range(i1, i2): print('  - %s: %s' % (na, pa[i])); na_w += wa[i]
        for j in range(j1, j2): print('  + %s: %s' % (nb, pb[j])); nb_w += wb[j]
    print('list %d: %d words only in %s, %d only in %s; %d against %d words' % (slot, na_w, na, nb_w, nb, len(a['lists'][slot]['words']), len(b['lists'][slot]['words'])))

def selftest(d, man):
    """every fault of the kinds the console runs were suspected of, injected into a copy of this build's lists and
    tables, must give a finding; the build itself must give none"""
    import copy
    L0 = Lint('selftest'); check(d, man, L0, man.get('prof'))
    assert not L0.findings, L0.findings[:5]
    va, words = d['va'], d['lists'][0]['words']
    P = packets(words)
    def first(op, cond=lambda w: True): return next(o for o, q, w in P if q == op and cond(w))
    tsz, npass = d['table_sz'], len(d['passes'])
    i_img = next(i for i, p in enumerate(d['passes']) if p['mode'] == 2 and 'T' in p['type'] and all(r >= 0 for r in p['ref']))
    def tword(i, b):                                      # word index of binding b of pass i, list variant 0
        off, _ = table_layout(d['passes'][i]['type']); return (i * tsz + off[b]) // 4
    faults = {
        'a header one dword short': lambda x: x['lists'][0]['words'].__setitem__(first(0x49), words[first(0x49)] - (1 << 16)),
        'a header one dword long': lambda x: x['lists'][0]['words'].__setitem__(first(0x40), words[first(0x40)] + (1 << 16)),
        'a list one word short': lambda x: x['lists'][0]['words'].pop(),
        'an unknown opcode': lambda x: x['lists'][0]['words'].__setitem__(first(0x46), (words[first(0x46)] & ~0xff00) | (0x2d << 8)),
        'RELEASE_MEM outside the allocation': lambda x: x['lists'][0]['words'].__setitem__(first(0x49) + 4, 0),
        'COPY_DATA source unrelocated (no base)': lambda x: (x['lists'][0]['words'].__setitem__(first(0x40, lambda w: w[1] & 0xf in (1, 2)) + 2, 0x20000),
                                                              x['lists'][0]['words'].__setitem__(first(0x40, lambda w: w[1] & 0xf in (1, 2)) + 3, 0)),
        'a table pointer of another pass': lambda x: x['lists'][0]['words'].__setitem__(next(o + 2 + 2 for o, q, w in P if q == 0x76 and w[1] == (0xb900 - 0xb000) // 4), (va + d['off_tables'] + 7 * tsz) & 0xffffffff),
        'a dispatch with other group counts': lambda x: x['lists'][0]['words'].__setitem__(first(0x15) + 1, words[first(0x15) + 1] + 1),
        'a dispatch of another kernel': lambda x: x['lists'][0]['words'].__setitem__(next(o + 2 for o, q, w in P if q == 0x76 and w[1] == (0xb830 - 0xb000) // 4), ((va + d['kernels'][0][0] + 0x100) >> 8) & 0xffffffff),
        'an image descriptor with base 0x20000': lambda x: (x['tables'].__setitem__(tword(i_img, 0), 0x200), x['tables'].__setitem__(tword(i_img, 0) + 1, x['tables'][tword(i_img, 0) + 1] & ~0xff)),
        'an image descriptor of another size': lambda x: x['tables'].__setitem__(tword(i_img, 0) + 2, x['tables'][tword(i_img, 0) + 2] ^ (1 << 14)),
        'a pass whose bindings differ from its kernel': lambda x: x['passes'][i_img].__setitem__('type', x['passes'][i_img]['type'][::-1]),
    }
    if d['lists'][0]['cap'][0]:
        faults['the capture section one word long'] = lambda x: x['lists'][0]['cap'].__setitem__(1, x['lists'][0]['cap'][1] + 1)
    if d['lists'][0]['ov'][0]:
        faults['the overlay words off their payload'] = lambda x: x['lists'][0]['ov'].__setitem__(0, x['lists'][0]['ov'][0] - 1)
    bad = 0
    for name, f in faults.items():
        x = copy.deepcopy(d); f(x); L = Lint(name); check(x, man, L, man.get('prof'))
        print('selftest: %-45s %s' % (name, ('caught: ' + L.findings[0])[:150] if L.findings else 'NOT CAUGHT'))
        bad += not L.findings
    return bad

def main():
    av = sys.argv[1:]
    def opt(name, default=None, flag=False):
        if name in av:
            i = av.index(name)
            if flag: av.pop(i); return True
            v = av[i + 1]; del av[i:i + 2]; return v
        return default
    cflags = opt('--cflags', '')
    sdr = opt('--sdr', flag=True); quiet = opt('--quiet', flag=True); st = opt('--selftest', flag=True)
    other = opt('--diff'); ocflags = opt('--diff-cflags', cflags); dump = opt('--dump')
    if len(av) != 1: print(__doc__); sys.exit(2)
    gen = av[0]
    man = json.load(open(os.path.join(gen, 'fsr_manifest.json')))
    d = build(gen, cflags, not sdr)
    if dump: json.dump(d, open(dump, 'w'))
    if st: sys.exit(1 if selftest(d, man) else 0)
    lint = Lint(gen)
    check(d, man, lint, man.get('prof'))
    words = [len(L['words']) for L in d['lists']]
    print('listlint %s: lists %s words (game only %s), %d passes, tables %d bytes: %s' % (
        os.path.basename(os.path.normpath(gen)), '/'.join(str(w) for w in words[:6]), '/'.join(str(w) for w in words[6:]),
        len(d['passes']), 2 * 3 * len(d['passes']) * d['table_sz'], 'ok' if not lint.findings else '%d FINDINGS' % len(lint.findings)))
    for f in lint.findings[:200 if not quiet else 20]: print('  ' + f)
    if other:
        b = build(other, ocflags, not sdr)
        for slot in (0, 6): diff(d, b, os.path.basename(os.path.normpath(gen)), os.path.basename(os.path.normpath(other)), slot)
    sys.exit(1 if lint.findings else 0)

if __name__ == '__main__':
    main()

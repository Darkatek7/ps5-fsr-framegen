#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""List lint for the FSR test build: the injector's per-frame lists and descriptor tables of the FT sequence, built on
the PC by the injector's own code (tools/fsr/listlint.c around lpz/source/mihawk/lsfg_build.h) and checked here.

  listlint.py <dir> [--cflags "-DFSR_HOOK_COPY ..."] [--sdr] [--diff <other dir>] [--dump <file>] [--quiet] [--selftest]
               [--res 60|50] [--memory <image index>|need[,...]]

<dir> holds what tools/fsr/sequence.py generated for one build (lsfg_pipe_ft.h, fsr_manifest.json, fsr_copy.h);
the kernels' json are read from out/fsr. The defines a build passes to the injector (FSR_HOOK_COPY, FSR_HUD_LAYER,
FSR_PROF, FSR_HOOK_MARKER, ...) come from --cflags; tools/fsr/build-test.sh passes its own. Exit 1 on a finding.
--res: an FSR_RES_PCT=toggle build (--cflags with -DFSR_RES_TOGGLE): the injector is built from <dir>'s
lsfg_pipe_ft_res.h (both sequences) and selects the sequence for that render resolution as it does at run time
(lp_ft_select); the manifest and the pass list are <dir>'s for 60, <dir>/r50's for 50.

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
  placegate FSR_PLACEGATE=1 (the manifest's 'placegate'): the need bitmap's memory (F1[0]'s with FSR_OF=lite) is touched
            in every frame generation list by its clear, pxl_place_need*, pxl_place_mean*_gate and pxl_place*_gate alone,
            once each, in this order, with the access each must have (placegate_check); not in the "game only" lists.
With --diff it prints the packets one list has and the other has not, addresses normalised to the allocation.
With --memory it prints, list by list, every dispatch (any binding, used or not) and CP packet that touches the memory
of image <n> of the sequence, or of the need bitmap's host ('need').
--selftest injects the faults the console's crashes of runs 39 and 40 were suspected of (a packet count off by one, an
address without the allocation's base, a descriptor at 0x20000, another pass' table, bindings that are not the
kernel's, a capture section off by a word, ...) into this build's lists and tables, one at a time: each must be caught.
With FSR_PLACEGATE=1 also: another pass's buffer on the bitmap's memory, the bitmap's clear left out, and the barriers
between the clear, the need pass, the gated block light and the gated apply, each left out.
"""
import json, os, re, subprocess, sys, tempfile, difflib
from itertools import product
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import access, barrier   # noqa: E402  (barrier: the generated header's kernel names and where a kernel's SPIR-V is; not its plan)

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

def build(gen, cflags, hdr, seq=None):
    """seq: the folder of the sequence the lists are of (FSR_RES_PCT=toggle: <dir> or <dir>/r50), gen by default"""
    seq = seq or gen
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
        d = json.loads(subprocess.run(args, check=True, stdout=subprocess.PIPE).stdout)
        d['knames'] = barrier.parse_pipe(os.path.join(seq, 'lsfg_pipe_ft.h'))['kernels']   # every kernel's id, LPZ's too
        d['lean'] = '-DFSR_BARRIER_LEAN' in cflags.split() and '-DFSR_BARRIER_PLAN' not in cflags.split()
        d['planned'] = '-DFSR_BARRIER_LEAN' in cflags.split()      # lean or plan: a pass may end without a barrier
        return d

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
    if 'acb' in d:                                        # FSR_HOOK=acb: the ACBs and their labels, the injector's alone
        a, e = d['acb']['area'], d['acb']['area'] + d['acb']['end']
        add('marks', d['off_mark'], a, 'mark')
        add('ACB area', d['off_mark'] + a, e - a, 'acb')
        add('marks', d['off_mark'] + e, 0x1000 - e, 'mark')
    else:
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

# ---- barriers: the hazards between passes, recomputed from the descriptors the lists' tables hold
# GCR_CNTL fields (Mesa's src/amd/registers/pkt3.json): ACQUIRE_MEM's GCR_CNTL and gfx10's RELEASE_MEM (RELEASE_MEM_OP)
ACQ_BITS = {'GLK_INV': 1 << 7, 'GLV_INV': 1 << 8, 'GL1_INV': 1 << 9, 'GL2_INV': 1 << 14, 'GL2_WB': 1 << 15}
REL_BITS = {'GLV_INV': 1 << 14, 'GL1_INV': 1 << 15, 'GL2_INV': 1 << 20, 'GL2_WB': 1 << 21}
ACQ_OK = ACQ_BITS['GLK_INV'] | ACQ_BITS['GLV_INV'] | ACQ_BITS['GL1_INV']   # 0x380, the one form LPZ's ACQUIRE_MEMs have
DISPLAY_BYTES = 3840 * 2160 * 4

def kernel_access(d, k):
    """the access of each binding of kernel k (tools/fsr/access.py on its SPIR-V) and its uniform blocks' sizes"""
    cache = d.setdefault('_kacc', {})
    if k not in cache:
        sid = d['knames'][k]
        acc, notes = access.ordered(barrier.spv_path(sid, FSR_DIR))
        cache[k] = (acc, barrier.uniform_bytes(sid, FSR_DIR))
    return cache[k]

def pass_memory(d, slot, i, unused=False, widen_aliases=True):
    """[(lo, hi, access, binding type, what)]: the memory pass i of table slot `slot` touches, by its descriptors
    (unused: also the bindings its kernel never touches, with access '')"""
    va, tsz, npass = d['va'], d['table_sz'], len(d['passes'])
    p = d['passes'][i]
    t = d['tables'][(slot * npass + i) * tsz // 4:(slot * npass + i + 1) * tsz // 4]
    acc, ub = kernel_access(d, p['k'])
    off, _ = table_layout(p['type'])
    ours = [(va + d['off_images'] + im[0], va + d['off_images'] + im[0] + im[1], n) for n, im in enumerate(d['images']) if im[1]]
    def widen(lo, hi, what):                             # an image of ours: all of it (an alias is the image it lies in)
        if not widen_aliases: return lo, hi, what
        for a, b, n in ours:
            if a <= lo < b: return a, b, 'image %d' % n
        return lo, hi, what
    out, nu = [], 0
    for b, (c, ref, a) in enumerate(zip(p['type'], p['ref'], acc)):
        w = t[off[b] // 4: off[b] // 4 + 8]
        if c == 'U':
            n = ub[nu] if nu < len(ub) else 48; nu += 1
        if c == 'P' or not (a or unused): continue
        if c in 'UB':
            lo = a64(w[0], w[1]); hi = lo + (n if c == 'U' else w[2])
            if lo >= va + d['off_const'] and hi <= va + d['off_const'] + d['consts_len']:
                out.append((lo, hi, a, c, 'constants +%d' % (lo - va - d['off_const']))); continue
            if lo >= va + d['off_ui'] and lo < va + d['off_ui'] + 4096 + d['font_len']:
                out.append((lo, hi, a, c, 'ui')); continue
            wl, wh, what = widen(lo, hi, 'buffer %#x' % lo); out.append((wl, wh, a, c, what)); continue
        x = tdesc_decode(w)
        if x['base'] in (GAME[0], GAME[1], GEN):
            out.append((x['base'], x['base'] + DISPLAY_BYTES, a, c, 'display %s' % ('generated' if x['base'] == GEN else 'buffer %d' % GAME.index(x['base']))))
            continue
        size = 1 if widen_aliases else x['w'] * x['h'] * BPP.get(x['fmt'], 4)
        label = 'image %d' % ref if ref >= 0 and not widen_aliases else 'game %#x' % x['base']
        lo, hi, what = widen(x['base'], x['base'] + size, label)
        out.append((lo, hi, a, c, what))
    return out

def list_dispatches(d, P):
    """[(packet index, table slot, pass index)] of the dispatches in packets P, by the table pointer each one ran with"""
    va, tsz, npass = d['va'], d['table_sz'], len(d['passes'])
    regs, out = {}, []
    for n, (o, op, w) in enumerate(P):
        if op == 0x76:
            for q, v in enumerate(w[2:]): regs[0xb000 + 4 * (w[1] + q)] = v
        elif op == 0x15:
            tb = (va & ~0xffffffff) | regs.get(0xb908, 0)
            idx = (tb - va - d['off_tables']) // tsz
            out.append((n, idx // npass, idx % npass))
    return out

def sinks(d, reads):
    """images of ours no pass of any list reads and the CPU does not (tiled): writes to them need no order"""
    va = d['va']
    out = set()
    for im in d['images']:
        if not im[1] or not im[5]: continue
        lo, hi = va + d['off_images'] + im[0], va + d['off_images'] + im[0] + im[1]
        if not any(a < hi and lo < b for a, b in reads): out.add((lo, hi))
    return out

def hazard_check(d, lint, nm, P, sink, strict, notes, memory=None):
    """replays the list's synchronisation and checks every pair of dispatches that touch the same memory, one of them
    writing it: the earlier one must be drained before the later starts (an EVENT_WRITE CS_PARTIAL_FLUSH, or a
    RELEASE_MEM and the WAIT_REG_MEM on its value), and for a read of what it wrote, GL0 (GLV) and GL1 invalidated after
    that drain, and the scalar cache (GLK) as well when the reader has it as a uniform block or a storage buffer (s_buffer_load
    reads through it; ACO uses it for a buffer the kernel only reads). A CP packet that copies memory comes after every dispatch before it drained. At the list's end every
    dispatch that wrote is drained and GL2 written back (the display and the CPU read memory)."""
    disp = {n: (slot, i) for n, slot, i in list_dispatches(d, P)}
    names = d['knames']
    live, pending = [], None                              # live: [pass, memory, drained, caches invalidated since]
    for n, (o, op, w) in enumerate(P):
        if op == 0x46 and w[1] == 0x407:
            for D in live:
                if not D[2]: D[2] = True; D[3] = set()
        elif op == 0x49 and (w[2] >> 29) == 1:
            pending = (a64(w[3], w[4]), w[5], {k for k, b in REL_BITS.items() if w[1] & b}, len(live))
        elif op == 0x3c and pending and (a64(w[2], w[3]), w[4]) == pending[:2]:
            for D in live[:pending[3]]:
                if not D[2]: D[2] = True; D[3] = set()
                D[3] |= pending[2]
            pending = None
        elif op == 0x58:
            for D in live:
                if D[2]: D[3] |= {k for k, b in ACQ_BITS.items() if w[7] & b}
        elif op == 0x40:
            und = [D for D in live if not D[2]]
            if und: lint.bad(nm, 'word %d: COPY_DATA while pass %d (%s) may still run' % (o, und[0][0], names[d['passes'][und[0][0]]['k']]))
        elif op == 0x15:
            slot, i = disp[n]
            mem = pass_memory(d, slot, i) if memory is None else memory[slot, i]
            for D in live:
                for la, ha, aa, ca, wa in D[1]:
                    for lb, hb, ab, cb, wb in mem:
                        if not (la < hb and lb < ha) or ('w' not in aa and 'w' not in ab): continue
                        if (la, ha) in sink and (lb, hb) in sink and 'r' not in aa + ab: continue
                        pair = 'pass %d (%s) and pass %d (%s) on %s' % (D[0], names[d['passes'][D[0]]['k']], i, names[d['passes'][i]['k']], wb)
                        if not D[2]: lint.bad(nm, 'word %d: no barrier between %s' % (o, pair)); continue
                        if 'w' in aa and 'r' in ab:
                            # s_buffer_load: a uniform block, or a storage buffer the reader only reads (ACO keeps a
                            # buffer it writes, or uses atomically, on the vector path)
                            need = {'GLV_INV', 'GL1_INV'} | ({'GLK_INV'} if cb == 'U' or (cb == 'B' and ab == 'r') else set())
                            miss = need - D[3]
                            if miss == {'GLK_INV'} and not strict:
                                notes.add('%s: %s read through the scalar cache, not invalidated in between' % (nm, pair)); continue
                            if miss: lint.bad(nm, 'word %d: the barrier between %s does not invalidate %s' % (o, pair, ', '.join(sorted(miss))))
            live.append([i, mem, False, set()])
    for D in live:
        if any('w' in a for _, _, a, _, _ in D[1]) and not (D[2] and 'GL2_WB' in D[3]):
            lint.bad(nm, 'at the list\'s end pass %d (%s) is %s' % (D[0], names[d['passes'][D[0]]['k']], 'not drained' if not D[2] else 'not written back from GL2'))

def barrier_forms(d, lint, nm, P):
    """after a dispatch: the next pass (no barrier), a clock (FSR_PROF), or a barrier: EVENT_WRITE CS_PARTIAL_FLUSH, then
    ACQUIRE_MEM (lean) or RELEASE_MEM and WAIT_REG_MEM (full, as before), the latter optionally with the ACQUIRE_MEM.
    Returns the counts of none, lean and full barriers."""
    cnt = [0, 0, 0]
    for n, (o, op, w) in enumerate(P):
        if op != 0x15: continue
        nxt = [(q, x) for _, q, x in P[n + 1:n + 6]]
        while nxt and (nxt[0][0] == 0x10 or (nxt[0][0] == 0x49 and (nxt[0][1][2] >> 29) == 3)): nxt.pop(0)   # a NOP, FSR_PROF's clock
        ops = [q for q, _ in nxt]
        if not ops or ops[0] == 0x76: cnt[0] += 1
        elif ops[:2] == [0x46, 0x58]: cnt[1] += 1
        elif ops[:3] == [0x46, 0x49, 0x3c] and (nxt[1][1][2] >> 29) == 1: cnt[2] += 1
        else: lint.bad(nm, 'word %d: a dispatch followed by %s: neither the next pass, a clock nor a barrier' % (o, [OPS.get(q, hex(q)) for q in ops[:3]]))
    return cnt

def pass_order(passes, s):
    return [i for i, p in enumerate(passes) if (p['mode'] == 4) == (s >= 6) and p['mode'] != 11 and
             not (p['mode'] in (5, 6, 7) and p['mode'] != 5 + (s % 3 if s < 6 else 0)) and p['mode'] not in (9,)]


def check_packets(d, lint, names, R, ctl, s, L, P, order, nm):
    va, tsz, npass = d['va'], d['table_sz'], len(d['passes'])
    regs, val, written = {}, None, set()
    user = set()
    pi = 0
    for o, op, w in P:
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
                written.add(r)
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
        elif op == 0x58:   # (which caches it invalidates is the barrier check's)
            if w[1:] != [0, 0xffffffff, 0xffffff, 0, 0, 0xa, ACQ_OK]: lint.bad(nm, 'word %d: ACQUIRE_MEM %s' % (o, ' '.join('%x' % x for x in w[1:])))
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
            if 'switches' in L:
                # The per-list SH defaults are common to every path. Each dispatch programs
                # its own shader and table, scratch base and used push constants.
                required = {0xb81c, 0xb820, 0xb824, 0xb830, 0xb834, 0xb848, 0xb84c}
                required.update(0xb900 + 4 * j for j in range(3 + kk[6]))
                if required - written:
                    lint.bad(nm, '%s: SH registers not set by this pass: %s' %
                             (pd, ', '.join(REG[r] for r in sorted(required - written))))
            written.clear()
            if kk[7] and not (regs.get(0xb900) and regs.get(0xb904)): lint.bad(nm, '%s: scratch without its base' % pd)
            if kk[6] == 2 and names[p['k']] == 'vg_clear':
                ew, eh = regs.get(0xb90c), regs.get(0xb910)
                if ew * p['gx'] and (p['gx'] * 8 < ew or p['gy'] * 8 < eh): lint.bad(nm, '%s: groups cover less than %dx%d' % (pd, ew, eh))
                for b, ref in enumerate(p['ref'][:2]):
                    if ref >= 0 and ew * eh * 4 > d['images'][ref][1]: lint.bad(nm, '%s: clears %d words of image %d (%d bytes)' % (pd, ew * eh, ref, d['images'][ref][1]))
            # (the barrier after it, if any, is barrier_forms' and hazard_check's)
    if pi != len(order): lint.bad(nm, '%d dispatches, %d passes in this list' % (pi, len(order)))
    for q in L['ov']:
        if q and q not in user: lint.bad(nm, 'overlay words at %d..%d are not a pass\'s push words (USER_DATA_3..5)' % (q, q + 2))


def check_switches(d, lint, nm, L, P, groups, prof):
    """Verify the switch layout against the full packet stream and the manifest."""
    switches, words = L.get('switches', []), L['words']
    if len(switches) != len(groups):
        lint.bad(nm, 'expected %d switches, got %d' % (len(groups), len(switches)))
        return False
    framed = True
    starts = {o: n for n, (o, _, _) in enumerate(P)}
    dispatches = [(P[n][0], i) for n, slot, i in list_dispatches(d, P)]
    co, cl = L['cap']
    patches = [(o, o + 3) for o in L['ov'] if o]
    if L['rc']: patches.append((L['rc'], L['rc'] + 1))
    if co: patches.append((co, co + cl))
    last = 0
    for (word, count), group in zip(switches, groups):
        if not 1 <= count <= 255:
            lint.bad(nm, 'word %d: lean count %d does not fit in byte 2' % (word, count))
            framed = False
            continue
        end = word + count + 2
        if word not in starts or words[word:word + 2] != [0xc0001000, 0]:
            lint.bad(nm, 'word %d: switch is not a two-word full NOP' % word)
            framed = False
            continue
        if end not in starts:
            lint.bad(nm, 'word %d: lean landing %d is not a packet boundary' % (word, end))
            framed = False
            continue
        if word < last or any(word < hi and lo < end for lo, hi in patches):
            lint.bad(nm, 'word %d: switch overlaps another switch or a blob patch offset' % word)
            framed = False
        last = end
        dispatch = [i for o, i in dispatches if word < o < end]
        if dispatch != group:
            lint.bad(nm, 'word %d: switch covers passes %s, expected %s' % (word, dispatch, group))
        after = starts[end]
        tail = [(op, w) for _, op, w in P[after:after + 4]]
        if tail and tail[0] == (0x46, [0xc0004600, 0x407]):
            acq = 3 if [op for op, _ in tail[:3]] == [0x46, 0x49, 0x3c] else 1
            if len(tail) > acq and tail[acq][0] == 0x58 and tail[acq][1][-1] == ACQ_OK:
                tail = None
        if tail is not None:
            lint.bad(nm, 'word %d: switch landing lacks the unconditional barrier' % end)
        if prof:
            clocks = [a64(w[3], w[4]) for _, op, w in P[starts[word] + 1:after] if op == 0x49 and w[2] >> 29 == 3]
            if clocks != [d['va'] + d['off_mark'] + 0x400 + 8 * i for i in group]:
                lint.bad(nm, 'word %d: switch does not cover exactly its passes\' clocks' % word)
    return framed


def lean_memory(d, lint, nm, order, memory, targets):
    """Every read of a switched output needs a producer on this path of this list.

    Compare binding ranges here so a write to one view of a scratch image does
    not stand in for writing a different view. Hazards still widen aliases.
    """
    writes = set()
    for i in order:
        mem = memory[i]
        for lo, hi, acc, _, what in mem:
            if 'r' in acc and (lo, hi) not in writes and any(a < hi and lo < b for a, b in targets):
                lint.bad(nm, 'pass %d (%s) reads %s without a producer on this path' %
                         (i, d['knames'][d['passes'][i]['k']], what))
        writes.update((lo, hi) for lo, hi, acc, _, _ in mem if 'w' in acc)


def replay_switches(d, lint, names, R, ctl, s, L, P, groups, prof, sink, notes, memory, targets):
    nm = list_label(s)
    if not check_switches(d, lint, nm, L, P, groups, prof): return 0
    cap, length = L['cap']
    order = pass_order(d['passes'], s)
    bindings = {i: pass_memory(d, s, i, widen_aliases=False) for i in order}
    replays = 0
    for states in product((False, True), repeat=len(groups)):
        skipped = {i for on, group in zip(states, groups) if on for i in group}
        for capture in (True, False) if cap else (True,):
            label = '%s (switches %s)%s' % (nm, '/'.join('lean' if on else 'full' for on in states),
                                            '' if capture else ' (no capture)')
            words = L['words'].copy()
            for on, (word, count) in zip(states, L['switches']):
                if on: words[word] |= count << 16
            if not capture: words[cap] = 0xc0001000 | ((length - 2) << 16)
            try: packets_ = packets(words)
            except ValueError as e: lint.bad(label, str(e)); continue
            survive = [i for i in order if i not in skipped and (capture or not d['passes'][i]['cap'])]
            lean_memory(d, lint, label, survive, bindings, targets)
            check_packets(d, lint, names, R, ctl, s, L, packets_, survive, label)
            hazard_check(d, lint, label, packets_, sink, True, notes, memory)
            replays += 1
    return replays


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
                    if kind == 'acb': lint.bad(bw, 'buffer %s + %d in FSR_HOOK=acb\'s ACB area' % (norm(d, a), n))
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
        check_packets(d, lint, names, R, ctl, s, L, P, pass_order(d['passes'], s), nm)
    # ---- the barriers: every hazard between two passes of a list, with the capture section and with the NOP over it
    built = []
    for s, L in enumerate(d['lists']):
        try: built.append(packets(L['words']))
        except ValueError: built.append(None)
    reads = [(lo, hi) for s, P in enumerate(built) if P for n, slot, i in list_dispatches(d, P)
             for lo, hi, a, c, what in pass_memory(d, slot, i) if 'r' in a]
    sink = sinks(d, reads)
    groups = man.get('lean_switches', [])
    targets = {(lo, hi) for s in range(6) for i in set().union(*map(set, groups))
               for lo, hi, a, _, _ in pass_memory(d, s, i, widen_aliases=False) if 'w' in a}
    memory = {(slot, i): pass_memory(d, slot, i) for P in built if P
              for _, slot, i in list_dispatches(d, P)} if groups else None
    d['_replays'] = 0
    notes, d['_bars'] = set(), []
    for s, (L, P) in enumerate(zip(d['lists'], built)):
        if P is None: continue
        nm = ('list k%d h%d' % (s // 3, s % 3)) if s < 6 else 'list k%d game only' % (s - 6)
        bars = barrier_forms(d, lint, nm, P); d['_bars'].append(bars)
        if not d.get('planned') and bars[:2] != [0, 0]: lint.bad(nm, '%d dispatches not followed by the flush and a barrier' % (bars[0] + bars[1]))
        if d.get('planned') and not d.get('lean') and bars[1]: lint.bad(nm, 'FSR_BARRIER=plan with %d lean barriers' % bars[1])
        if groups and s < 6:
            d['_replays'] += replay_switches(d, lint, names, R, ctl, s, L, P, groups, prof, sink, notes, memory, targets)
            continue
        if L.get('switches'): lint.bad(nm, 'unexpected switches')
        if groups:
            order = pass_order(d['passes'], s)
            lean_memory(d, lint, nm, order, {i: pass_memory(d, (s - 6) * 3, i, widen_aliases=False) for i in order}, targets)
        hazard_check(d, lint, nm, P, sink, d.get('lean'), notes)
        co, cl = L['cap']
        if co: hazard_check(d, lint, nm + ' (no capture)', [x for x in P if not co <= x[0] < co + cl], sink, d.get('lean'), notes)
    d['_notes'] = sorted(notes)
    if man.get('placegate'): placegate_check(d, man, lint)

def memory_users(d, lo, hi):
    """Everything of the lists that touches the memory [lo, hi): each dispatch with a descriptor in it (any binding of its
    table, whether its kernel uses it or not, an alias counted as the image it lies in) and each CP packet address in it.
    -> [dict(list, word, cap (in the capture section), pass (None for a CP packet), kernel, access, push)], push: the
    dispatch's USER_DATA_3/4 (vg_clear's words a row and rows). A list that does not frame is left out (check() says so)."""
    out = []
    for s, L in enumerate(d['lists']):
        try: P = packets(L['words'])
        except ValueError: continue
        co, cl = L['cap']
        disp = {n: (slot, i) for n, slot, i in list_dispatches(d, P)}
        regs = {}
        for n, (o, op, w) in enumerate(P):
            cap = bool(co) and co <= o < co + cl
            if op == 0x76:
                for q, v in enumerate(w[2:]): regs[0xb000 + 4 * (w[1] + q)] = v
            elif op == 0x15:
                slot, i = disp[n]
                acc = [a for a_, b_, a, c, what in pass_memory(d, slot, i, unused=True) if a_ < hi and lo < b_]
                if acc:
                    out.append(dict(list=s, word=o, cap=cap, pass_=i, kernel=d['knames'][d['passes'][i]['k']],
                                    access=''.join(sorted(set(''.join(acc)))) or '-', push=(regs.get(0xb90c), regs.get(0xb910))))
            else:
                addrs = []
                if op == 0x49: addrs.append(a64(w[3], w[4]))
                elif op == 0x3c: addrs.append(a64(w[2], w[3]))
                elif op == 0x40:
                    if w[1] & 0xf in (1, 2): addrs.append(a64(w[2], w[3]))
                    if (w[1] >> 8) & 0xf in (2, 5): addrs.append(a64(w[4], w[5]))
                elif op == 0x5f: addrs.append(a64(w[1], w[2]) + 4 * w[3])
                if any(lo <= a < hi for a in addrs):
                    out.append(dict(list=s, word=o, cap=cap, pass_=None, kernel=OPS[op], access='cp', push=None))
    return out

def list_label(s): return ('list k%d h%d' % (s // 3, s % 3)) if s < 6 else 'list k%d game only' % (s - 6)

def memory_report(d, spec):
    """--memory: who touches the memory of image <n> (an image of the sequence, its whole memory), or of the need
    bitmap's host ('need'), in each list: the dispatches in list order with their access, and CP packets"""
    va = d['va']
    if spec == 'need':
        hosts = placegate_host(d)
        if not hosts: print('memory need: no pxl_place_need pass in this build'); return
        (lo, hi, what), = hosts
    else:
        n = int(spec); im = d['images'][n]
        lo, hi, what = va + d['off_images'] + im[0], va + d['off_images'] + im[0] + max(im[1], 1), 'image %d' % n
        print('memory image %d: %dx%d format %d, %d bytes%s' % (n, im[2], im[3], im[4] & 0xffff, im[1], ', tiled' if im[5] else ''))
    users = memory_users(d, lo, hi)
    for s in range(len(d['lists'])):
        mine = [u for u in users if u['list'] == s]
        print('  %s, %s: %s' % (list_label(s), what, ', '.join('%s%s (%s%s)' % ('[cap] ' if u['cap'] else '', u['kernel'],
              u['access'], '' if u['pass_'] is None else ', pass %d' % u['pass_']) for u in mine) or 'nothing'))

# FSR_PLACEGATE=1: the passes that may touch the need bitmap's memory, in this order in every frame generation list
NEED_ROLES = (('the bitmap\'s clear', lambda k: k == 'vg_clear', 'w'),
              ('the need pass', lambda k: k.startswith('fsr_pxl_place_need'), 'rw'),
              ('the gated block light', lambda k: k.startswith('fsr_pxl_place_mean') and k.endswith('_gate'), 'r'),
              ('the gated apply', lambda k: k.startswith('fsr_pxl_place') and not k.startswith('fsr_pxl_place_mean') and k.endswith('_gate'), 'r'))

def placegate_host(d):
    """the memory the need bitmap lies in: the need pass's one buffer binding, widened to the image it lies in (F1[0] with
    FSR_OF=lite, an image of its own otherwise) -> (lo, hi, what)"""
    hosts = set()
    for i, p in enumerate(d['passes']):
        if not d['knames'][p['k']].startswith('fsr_pxl_place_need'): continue
        for slot in range(6):
            hosts |= {(lo, hi, what) for lo, hi, a, c, what in pass_memory(d, slot, i, unused=True) if c == 'B'}
    return hosts

def placegate_check(d, man, lint):
    """FSR_PLACEGATE=1 (the manifest's 'placegate'): the need bitmap's memory, wherever the sequence put it, is touched in
    every frame generation list by exactly the bitmap's clear (vg_clear, both buffers there, at least the bitmap's words),
    pxl_place_need* (read-write: its atomics), pxl_place_mean*_gate and pxl_place*_gate (read only), once each and in this
    order; in the capture section only by those kernels and capture copies reading it; in the "game only" lists and by CP
    packets not at all. So no other pass binds, aliases or relies on that memory, and nothing reads a bitmap of another
    list. (The barriers between them are hazard_check's.)"""
    hosts = placegate_host(d)
    if len(hosts) != 1: lint.bad('placegate', 'the need passes\' bitmap buffers: %s, not one memory' % sorted(hosts)); return
    lo, hi, what = hosts.pop()
    rows = -(-man['height'] // 16)                       # the need pass's words: 8 a row of 16 x 16 blocks
    users = memory_users(d, lo, hi)
    for s, L in enumerate(d['lists']):
        try: packets(L['words'])
        except ValueError: continue                      # (check() reports a list that does not frame)
        nm = '%s, the need bitmap\'s memory (%s)' % (list_label(s), what)
        mine = [u for u in users if u['list'] == s]
        if s >= 6:
            for u in mine: lint.bad(nm, 'word %d: %s (%s) in a "game only" list' % (u['word'], u['kernel'], u['access']))
            continue
        main = [u for u in mine if not u['cap']]
        roles = []
        for u in main:
            r = [j for j, (_, f, _) in enumerate(NEED_ROLES) if f(u['kernel'])]
            if not r or u['pass_'] is None: lint.bad(nm, 'word %d: %s (%s) touches it' % (u['word'], u['kernel'], u['access'])); continue
            roles.append(r[0])
            if u['access'] != NEED_ROLES[r[0]][2]: lint.bad(nm, 'word %d: %s %s it, %s expected' % (u['word'], u['kernel'], u['access'], NEED_ROLES[r[0]][2]))
            if r[0] == 0:
                ew, eh = u['push']
                if not ew or ew * eh < 8 * rows: lint.bad(nm, 'word %d: the clear zeroes %s words, the bitmap has %d' % (u['word'], (ew or 0) * (eh or 0), 8 * rows))
        if roles != list(range(len(NEED_ROLES))):
            lint.bad(nm, 'its users are %s; expected %s, once each, in this order' % (
                [NEED_ROLES[j][0] for j in roles], [x[0] for x in NEED_ROLES]))
        for u in mine:
            if not u['cap']: continue
            if u['pass_'] is None or not (any(f(u['kernel']) for _, f, _ in NEED_ROLES[1:]) or (u['kernel'] == 'boxcopy' and u['access'] == 'r')):
                lint.bad(nm, 'word %d (capture section): %s (%s) touches it' % (u['word'], u['kernel'], u['access']))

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
    i_img = next((i for i, p in enumerate(d['passes']) if p['mode'] == 2 and 'T' in p['type'] and all(r >= 0 for r in p['ref'])),
                 None)
    if i_img is None:                                     # (a capture of other stages has no rawmvf): binding 0 an image of ours
        i_img = next((i for i, p in enumerate(d['passes']) if p['mode'] == 2 and p['type'][0] in 'TI' and p['ref'][0] >= 0 and
                      p['type'] != p['type'][::-1]), None)
    b_img, i_rev = 0, i_img                               # the binding the descriptor faults go to, the pass whose types are swapped
    if i_img is None:                                     # FSR_SEQ=tri, in, mv: images of ours only in boxcopy ("II") and as rawmvf's target
        i_img, b_img = next((i, b) for i, p in enumerate(d['passes']) if p['mode'] == 2
                            for b, (c, r) in enumerate(zip(p['type'], p['ref'])) if c in 'TI' and r >= 0)
        i_rev = next(i for i, p in enumerate(d['passes']) if p['mode'] == 2 and p['type'] != p['type'][::-1])
    long_op = 0x40 if any(q == 0x40 for o, q, w in P) else 0x3c   # FSR_SEQ=tri, in, mv: no COPY_DATA in their lists
    def tword(i, b):                                      # word index of binding b of pass i, list variant 0
        off, _ = table_layout(d['passes'][i]['type']); return (i * tsz + off[b]) // 4
    faults = {
        'a header one dword short': lambda x: x['lists'][0]['words'].__setitem__(first(0x49), words[first(0x49)] - (1 << 16)),
        'a header one dword long': lambda x: x['lists'][0]['words'].__setitem__(first(long_op), words[first(long_op)] + (1 << 16)),
        'a list one word short': lambda x: x['lists'][0]['words'].pop(),
        'an unknown opcode': lambda x: x['lists'][0]['words'].__setitem__(first(0x46), (words[first(0x46)] & ~0xff00) | (0x2d << 8)),
        'RELEASE_MEM outside the allocation': lambda x: x['lists'][0]['words'].__setitem__(first(0x49) + 4, 0),
        'COPY_DATA source unrelocated (no base)': lambda x: (x['lists'][0]['words'].__setitem__(first(0x40, lambda w: w[1] & 0xf in (1, 2)) + 2, 0x20000),
                                                              x['lists'][0]['words'].__setitem__(first(0x40, lambda w: w[1] & 0xf in (1, 2)) + 3, 0)),
        'a table pointer of another pass': lambda x: x['lists'][0]['words'].__setitem__(next(o + 2 + 2 for o, q, w in P if q == 0x76 and w[1] == (0xb900 - 0xb000) // 4), (va + d['off_tables'] + 7 * tsz) & 0xffffffff),
        'a dispatch with other group counts': lambda x: x['lists'][0]['words'].__setitem__(first(0x15) + 1, words[first(0x15) + 1] + 1),
        # the first dispatch's code moved by 0x100 bytes: never its own kernel (kernel 0 + 0x100 was, once FSR_OVCLEAN=1 left
        # boxcopy, a 256-byte kernel 0, out of the list's start)
        'a dispatch of another kernel': (lambda o: lambda x: x['lists'][0]['words'].__setitem__(o, (x['lists'][0]['words'][o] + 1) & 0xffffffff))(
            next(o + 2 for o, q, w in P if q == 0x76 and w[1] == (0xb830 - 0xb000) // 4)),
        'an image descriptor with base 0x20000': lambda x: (x['tables'].__setitem__(tword(i_img, b_img), 0x200), x['tables'].__setitem__(tword(i_img, b_img) + 1, x['tables'][tword(i_img, b_img) + 1] & ~0xff)),
        'an image descriptor of another size': lambda x: x['tables'].__setitem__(tword(i_img, b_img) + 2, x['tables'][tword(i_img, b_img) + 2] ^ (1 << 14)),
        'a pass whose bindings differ from its kernel': lambda x: x['passes'][i_rev].__setitem__('type', x['passes'][i_rev]['type'][::-1]),
    }
    if not any(q == 0x40 and w[1] & 0xf in (1, 2) for o, q, w in P): del faults['COPY_DATA source unrelocated (no base)']
    if 'acb' in d:                                        # FSR_HOOK=acb: a list's label inside the ACB area
        aa = va + d['off_mark'] + d['acb']['area'] + 0x180
        def into_acb(x, o=first(0x49)):
            x['lists'][0]['words'][o + 3] = aa & 0xffffffff
            x['lists'][0]['words'][o + 4] = (x['lists'][0]['words'][o + 4] & ~0xffff) | (aa >> 32)
        faults['acb: a RELEASE_MEM into the ACB area'] = into_acb
    if d['lists'][0]['cap'][0]:
        faults['the capture section one word long'] = lambda x: x['lists'][0]['cap'].__setitem__(1, x['lists'][0]['cap'][1] + 1)
    if d['lists'][0]['ov'][0]:
        faults['the overlay words off their payload'] = lambda x: x['lists'][0]['ov'].__setitem__(0, x['lists'][0]['ov'][0] - 1)
    want = {}                                             # fault: the finding it must give (any finding if not named)
    if d.get('lean'):
        # FSR_BARRIER=lean: the hazard check itself must catch each of these, by its own message (the form checks of
        # barrier_forms and of ACQUIRE_MEM may fire as well; they are not what is tested here)
        co, cl = d['lists'][0]['cap']
        lean = [n for n in range(len(P) - 2) if P[n][1] == 0x15 and P[n + 1][1] == 0x46 and P[n + 2][1] == 0x58]
        acqs = [P[n + 2][0] for n in lean]
        def nop(x, o, n): x['lists'][0]['words'][o:o + n] = [0xc0001000 | ((n - 2) << 16)] + [0] * (n - 1)
        def gcr(v): return lambda x: [x['lists'][0]['words'].__setitem__(o + 7, v) for o in acqs]
        last_rel = max(o for (o, q, w), (_, q2, _) in zip(P, P[1:]) if q == 0x49 and (w[2] >> 29) == 1 and q2 == 0x3c)
        faults['lean: a barrier left out'] = lambda x: nop(x, P[lean[0] + 1][0], 10)
        want['lean: a barrier left out'] = 'no barrier between'
        faults['lean: a barrier without its drain'] = lambda x: nop(x, P[lean[0] + 1][0], 2)
        want['lean: a barrier without its drain'] = 'no barrier between'
        faults['lean: barriers that invalidate only K$'] = gcr(ACQ_BITS['GLK_INV'])
        want['lean: barriers that invalidate only K$'] = 'does not invalidate GL1_INV, GLV_INV'
        faults['lean: barriers that leave K$ alone'] = gcr(ACQ_BITS['GLV_INV'] | ACQ_BITS['GL1_INV'])
        want['lean: barriers that leave K$ alone'] = 'does not invalidate GLK_INV'
        faults['lean: the list ends without GL2 writeback'] = lambda x: x['lists'][0]['words'].__setitem__(last_rel + 1, words[last_rel + 1] & ~REL_BITS['GL2_WB'])
        want['lean: the list ends without GL2 writeback'] = 'not written back from GL2'
        if co:
            # the first barrier behind the capture section: with the section, its full barriers drain what came before
            after = [n for n in lean if P[n + 1][0] >= co + cl]
            if after:
                faults['lean: a barrier only frames without a capture need'] = lambda x: nop(x, P[after[0] + 1][0], 10)
                want['lean: a barrier only frames without a capture need'] = lambda fs: fs and all('(no capture)' in f for f in fs) and any('no barrier between' in f for f in fs)
    if man.get('placegate'):
        # FSR_PLACEGATE=1: placegate_check must see another pass's buffer on the bitmap's memory and a list without the
        # bitmap's clear; hazard_check each barrier between the clear, the need pass, the gated block light and the gated
        # apply left out (the lean faults above take the list's first lean barrier, not these)
        co0 = d['lists'][0]['cap'][0] or len(words)
        disp0 = [(n, i, d['knames'][d['passes'][i]['k']]) for n, slot, i in list_dispatches(d, P) if P[n][0] < co0]
        (hlo, hhi, hwhat), = placegate_host(d)
        at = {o: n for n, (o, q, w) in enumerate(P)}       # the four passes on the bitmap's memory, as (packet, pass, kernel)
        mine = [u for u in memory_users(d, hlo, hhi) if u['list'] == 0 and not u['cap']]
        role = [next((at[u['word']], u['pass_'], u['kernel']) for u in mine if f(u['kernel'])) for _, f, _ in NEED_ROLES]
        def nop_at(x, o, n): x['lists'][0]['words'][o:o + n] = [0xc0001000 | ((n - 2) << 16)] + [0] * (n - 1)
        def no_barriers(a, b):
            def f(x):
                for o, q, w in P[role[a][0] + 1:role[b][0]]:
                    if (q == 0x46 and w[1] == 0x407) or (q == 0x49 and (w[2] >> 29) == 1) or q in (0x3c, 0x58): nop_at(x, o, len(w))
            return f
        def pair_caught(ka, kb): return lambda fs: any('no barrier between' in f and '(%s)' % ka in f and '(%s)' % kb in f for f in fs)
        for a in range(len(NEED_ROLES) - 1):
            nmf = 'placegate: no barrier between %s and %s' % (NEED_ROLES[a][0], NEED_ROLES[a + 1][0])
            faults[nmf] = no_barriers(a, a + 1); want[nmf] = pair_caught(role[a][2], role[a + 1][2])
        faults['placegate: the bitmap\'s clear left out'] = lambda x: nop_at(x, P[role[0][0]][0], len(P[role[0][0]][2]))
        want['placegate: the bitmap\'s clear left out'] = 'need bitmap\'s memory'
        i_b, b_b = next((i, b) for n, i, k in disp0 if not any(f(k) for _, f, _ in NEED_ROLES)
                        for b, c in enumerate(d['passes'][i]['type']) if c == 'B')
        def foreign(x):
            t = tword(i_b, b_b)
            x['tables'][t] = hlo & 0xffffffff; x['tables'][t + 1] = (x['tables'][t + 1] & ~0xffff) | (hlo >> 32)
        faults['placegate: another pass\'s buffer on the bitmap\'s memory'] = foreign
        want['placegate: another pass\'s buffer on the bitmap\'s memory'] = 'touches it'
    if man.get('lean_switches'):
        start, count = d['lists'][0]['switches'][0]
        end = start + count + 2
        group, place = man['lean_switches']
        faults['switch: landing inside a packet'] = lambda x: x['lists'][0]['switches'][0].__setitem__(1, count + 1)
        want['switch: landing inside a packet'] = 'is not a packet boundary'
        faults['switch: overlaps a blob patch offset'] = lambda x: x['lists'][0].__setitem__('rc', start + 2)
        want['switch: overlaps a blob patch offset'] = 'overlaps another switch or a blob patch offset'
        faults['switch: unconditional barrier left out'] = lambda x: nop(x, end, 2)
        want['switch: unconditional barrier left out'] = 'lacks the unconditional barrier'
        faults['switch: count over 255'] = lambda x: x['lists'][0]['switches'][0].__setitem__(1, 256)
        want['switch: count over 255'] = 'does not fit in byte 2'
        # Point a surviving texture reader at pixel light's block stats.
        pi = group[1]
        stats = next(ref for c, ref in zip(d['passes'][group[0]]['type'], d['passes'][group[0]]['ref']) if c == 'I')
        bind = next(b for b, (c, ref) in enumerate(zip(d['passes'][pi]['type'], d['passes'][pi]['ref'])) if c == 'T' and ref == stats)
        readers = sorted(pass_order(d['passes'], 0), key=lambda i: (i <= place[-1], bool(d['passes'][i]['cap'])))
        reader, rb = next((i, b) for i in readers if i not in group and i not in place
                          for b, (c, a) in enumerate(zip(d['passes'][i]['type'], kernel_access(d, d['passes'][i]['k'])[0]))
                          if c == 'T' and 'r' in a)
        def skipped_read(x):
            off, src = tword(reader, rb), tword(pi, bind)
            x['passes'][reader]['ref'][rb] = stats
            x['tables'][off:off + 16] = x['tables'][src:src + 16]
        faults['switch: surviving reader of skipped output'] = skipped_read
        want['switch: surviving reader of skipped output'] = lambda fs: any(
            '(switches lean/' in f and 'without a producer on this path' in f for f in fs)
    bad = 0
    for name, f in faults.items():
        x = copy.deepcopy(d); f(x); L = Lint(name); check(x, man, L, man.get('prof'))
        w = want.get(name)
        if w is None: ok, show = bool(L.findings), L.findings[:1]
        elif callable(w): ok, show = bool(w(L.findings)), L.findings[:1]
        else: show = [f for f in L.findings if w in f][:1]; ok = bool(show)
        print('selftest: %-52s %s' % (name, ('caught: ' + show[0])[:160] if ok else 'NOT CAUGHT' + (' (%d other findings, e.g. %s)' % (len(L.findings), L.findings[0][:100]) if L.findings else '')))
        bad += not ok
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
    res = opt('--res'); mem = opt('--memory')
    if len(av) != 1 or res not in (None, '60', '50'): print(__doc__); sys.exit(2)
    gen = av[0]
    seq = gen
    if res:
        assert '-DFSR_RES_TOGGLE' in cflags.split(), '--res is for an FSR_RES_PCT=toggle build: --cflags with -DFSR_RES_TOGGLE'
        cflags += ' -DLISTLINT_RES=' + res
        seq = gen if res == '60' else os.path.join(gen, 'r50')
    man = json.load(open(os.path.join(seq, 'fsr_manifest.json')))
    d = build(gen, cflags, not sdr, seq)
    if dump: json.dump(d, open(dump, 'w'))
    if st: sys.exit(1 if selftest(d, man) else 0)
    lint = Lint(gen)
    check(d, man, lint, man.get('prof'))
    words = [len(L['words']) for L in d['lists']]
    print('listlint %s: lists %s words (game only %s), %d passes, tables %d bytes, barriers after the passes %s (none/lean/full, '
          'list k0 h0 with its capture section): %s' % (
        os.path.basename(os.path.normpath(gen)) + (' (%s%%)' % res if res else ''), '/'.join(str(w) for w in words[:6]), '/'.join(str(w) for w in words[6:]),
        len(d['passes']), 2 * 3 * len(d['passes']) * d['table_sz'], '/'.join(str(x) for x in d['_bars'][0]) if d.get('_bars') else '?',
        'ok' if not lint.findings else '%d FINDINGS' % len(lint.findings)))
    for f in lint.findings[:200 if not quiet else 20]: print('  ' + f)
    if man.get('lean_switches'):
        print('  %d FT replays of switch and capture states; spans by slot: %s dwords' %
              (d['_replays'], '/'.join('+'.join(str(count) for _, count in L['switches']) for L in d['lists'][:6])))
    for spec in (mem.split(',') if mem else []): memory_report(d, spec)
    if d.get('_notes'):
        print('  note: %d reads through the scalar cache of memory an earlier pass of the list wrote, without a K$ invalidation '
              'between (the barrier as before cannot: gfx10\'s RELEASE_MEM has no field for it; FSR_BARRIER=lean\'s do), e.g.' % len(d['_notes']))
        for x in d['_notes'][:3 if quiet else 20]: print('    ' + x)
    if other:
        b = build(other, ocflags, not sdr)
        for slot in (0, 6): diff(d, b, os.path.basename(os.path.normpath(gen)), os.path.basename(os.path.normpath(other)), slot)
    sys.exit(1 if lint.findings else 0)

if __name__ == '__main__':
    main()

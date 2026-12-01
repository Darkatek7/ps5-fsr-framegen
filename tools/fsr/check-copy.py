#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Judges one capture of FSR_HOOK=copy (tools/fsr/stream-measure.md, steps 3 and 4).

  tools/fsr/check-copy.py [--hdr] <folder with the /data/lpz/fsr/* of one capture> [out/fsr/fsr_manifest.json of the same build]

The capture holds the game's motion vectors twice. Both are rawmvf's output: the bits of the RG16F texels in RGBA8.
  c1..c3 (the manifest's copy entry without "feed"; capture with fsr_copy_cap): the early copy is copy image n % 2 as
    dumped (copy n, tag n in the control area), the late one the fg capture's 'game_vectors', read by LPZ's capture
    section at the next flip through the scan's descriptor. The other copy image (an older copy) is the control: in a
    moving scene it must differ from the flip read, which shows the comparison can tell frames apart.
  c4 (FSR_MV=copy, "feed": FSR's passes read the copy; fsr_copy_cap or /data/lpz/capturar while the copy runs): the
    early copy is 'game_vectors', the copy image read by the capture section through the RG16F alias FSR's passes read
    (so also a test of that descriptor); the late one is 'flip_vectors', the texture read at the flip through the scan's
    descriptor. There is one copy image, so no older copy to compare with: when the image as dumped (after the capture)
    holds a later copy, that one is the control; when it still holds copy n, it must equal the alias read in every texel.
    From c6 on the list's last pass clears the copy image (the manifest's copy entry has clear_pass): the image as
    dumped is then zero unless a later copy landed, and zero is accepted as that.
    The capture section copies the record its flip list made at its start (FSR_CP_CAPLIST): it tells whether a copy
    landed between the start of the list (FSR's passes) and the capture section; if one did, the capture fails.
Without --hdr (SDR, where the flip still sees the vectors) the early copy must equal the flip read in every texel. With
--hdr the flip read is expected to be garbage (in HDR the texture's memory holds something else by then, CLAUDE.md):
the capture passes when the early copy is a vector field, whatever the flip read is ("early copy is a vector field,
flip read is not" is the expected outcome and is said so).

The vector field test is check-mv.py's (plausible numbers, smooth, and the warp of the previous frame onto the current one
with the vectors' convention: the best scale has to leave less than half of the frames' difference). Capture while the
camera turns. The files are game frames: keep them out of the repository. Needs numpy."""
import glob, importlib.util, json, os, struct, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('check_mv', os.path.join(HERE, 'check-mv.py'))
mv = importlib.util.module_from_spec(spec); spec.loader.exec_module(mv)

# the control area (tools/fsr/uphook.h, FSR_CP_*)
REC, GPU, FLIP, CAPREC, CAPLIST, NSLOT, TAG = 0x0, 0x800, 0x900, 0x9c0, 0x9e0, 2, 0x43500000


def raw(folder, entry):
    hits = glob.glob(os.path.join(folder, 'img%d_*.bin' % entry['index']))
    if len(hits) != 1: raise SystemExit('expected one img%d_*.bin in %s' % (entry['index'], folder))
    return open(hits[0], 'rb').read()


def newest(tags):                                    # the newest copy n among both slots' tags (0: none)
    return max([t & 0xffffffff for s, t in enumerate(tags) if t >> 32 == TAG | s] or [0])


def words(folder, entry):
    return mv.load(folder, entry, '<u4')[..., 0]


def list_record(ctl):
    """FSR_MV=copy: the record of the flip list the capture ran in, from the list's start (copied by the capture section,
    FSR_CP_CAPLIST): its newest copy n, or None when it is empty."""
    t0, t1, c = struct.unpack_from('<QQQ', ctl, CAPLIST)
    return newest((t0, t1)) if c else None


VECTOR_FIELD = 0.5                                   # the best scale leaves less than half of the frames' difference


def main(folder, manifest, hdr=False):
    M = json.load(open(manifest))
    if 'copy' not in M: raise SystemExit('%s is not of a FSR_HOOK=copy build' % manifest)
    E = {i['index']: i for i in M['images']}
    N = {i['name']: i for i in M['images']}
    C = M['copy']
    feed = C.get('feed', False)
    ctl = raw(folder, E[C['control']])
    gpu = [struct.unpack_from('<QQQI', ctl, GPU + 64 * s) for s in range(NSLOT)]
    cap = struct.unpack_from('<QQQ', ctl, CAPREC)
    n = newest(cap[:2])
    print('control area: slot 0 holds copy n=%d (tag %#x), slot 1 n=%d (tag %#x); the capture section began after copy n=%d'
          % (gpu[0][2] & 0xffffffff, gpu[0][2], gpu[1][2] & 0xffffffff, gpu[1][2], n))
    if not n: raise SystemExit('RESULT: no copy had run when the capture section began (or the capture is not of fsr_copy_cap)')
    s = n % NSLOT
    for i in range(32):
        r = struct.unpack_from('<IIQQQII', ctl, REC + 64 * i)
        if r[0] == n: print('copy n=%d: worker context %#x, at dword %d of its chunk, LPZ hist %d, CPU flip %d'
                            % (n, r[3], r[5], r[1], r[2]) + ('; GPU time between its clocks %.3f ms' % ((gpu[s][1] - gpu[s][0]) / 1e5)
                                                             if gpu[s][2] & 0xffffffff == n else ''))
    notes = []
    if not feed:
        if gpu[s][2] != (TAG | s) << 32 | n:
            raise SystemExit('RESULT: image %d no longer holds copy n=%d (tag %#x): a later copy overwrote it; capture with fsr_copy_cap only' % (s, n, gpu[s][2]))
        early, late = words(folder, E[C['images'][s]]), words(folder, N['game_vectors'])
        names = ('early copy (image %d, n=%d)' % (s, n), 'the texture read at the flip (game_vectors)')
        other, other_what = words(folder, E[C['images'][1 - s]]), 'the other image (copy n=%d, another frame)' % (gpu[1 - s][2] & 0xffffffff)
    else:
        ln = list_record(ctl)
        if ln is None: notes.append('the record of the list the capture ran in is empty')
        else:
            print('the flip list the capture ran in began after copy n=%d: %s' % (ln, 'the same copy FSR\'s passes read'
                  if ln == n else 'a copy LANDED while FSR\'s passes ran: they may have read copy n=%d, the capture n=%d' % (ln, n)))
            if ln != n: notes.append('copy n=%d landed between the list\'s start and its capture section' % n)
        if C['fed'] not in N or C['flip'] not in N: raise SystemExit('the manifest has no %s or %s: build with FSR_CAP holding dilate' % (C['fed'], C['flip']))
        early, late = words(folder, N[C['fed']]), words(folder, N[C['flip']])
        names = ('early copy as FSR\'s passes read it (%s, through the RG16F alias, n=%d)' % (C['fed'], n), 'the texture read at the flip (%s)' % C['flip'])
        dumped = words(folder, E[C['images'][0]])
        dn = newest([g[2] for g in gpu])                     # the newest copy when the files were written: what the image holds
        if dn == n and C.get('clear_pass') is not None and not dumped.any():
            # c6: the list's last pass zeroes the copy image after its last reader, so with no later copy the file holds zeros
            print('the copy image as written to the file is zero: cleared at the end of the list (c6), no later copy landed')
            other, other_what = None, None
        elif dn == n:
            de = dumped == early
            print('the copy image as written to the file holds copy n=%d too: equal to the alias read in %.4f%% (must be all: the alias '
                  'reads the image\'s bits)' % (n, 100 * de.mean()))
            if not de.all(): notes.append('the alias read differs from the image in %d texels' % (~de).sum())
            other, other_what = None, None
        else: other, other_what = dumped, 'the copy image as written to the file (copy n=%d, a later frame)' % dn
    if early.shape != late.shape: raise SystemExit('sizes differ: %s and %s' % (early.shape, late.shape))
    eq = early == late
    print('\n%s against %s: equal in %d of %d texels (%.4f%%)' % (names[0], names[1], eq.sum(), eq.size, 100 * eq.mean()))
    if not eq.all():
        ys, xs = np.nonzero(~eq)
        print('  different: %d texels, rows %d..%d, columns %d..%d; first at (%d, %d): %08x against %08x'
              % ((~eq).sum(), ys.min(), ys.max(), xs.min(), xs.max(), xs[0], ys[0], early[ys[0], xs[0]], late[ys[0], xs[0]]))
    moving = None
    if other is not None:
        eo = other == (late if not hdr else early)
        print('%s against the %s: equal in %.2f%% (a moving scene makes that small)' % (other_what, 'flip read' if not hdr else 'early copy', 100 * eo.mean()))
        moving = eo.mean() < 0.9
    else: print('no copy of another frame in this capture: nothing shows that the comparison tells frames apart (in a moving scene the vector field test below does)')
    res = {}
    if 'previous' in N and 'current' in N:
        W, H = M['width'], M['height']
        prev, cur = (mv.Frame(mv.frame_luma(folder, N[k]), N[k].get('x', 0), N[k].get('y', 0)) for k in ('previous', 'current'))
        for name, img in (('early copy', early), ('flip read', late)):
            v = mv.judge(name, img.view('<f2').reshape(img.shape + (2,)), prev, cur, W, H, None)
            res[name] = v is not None and v < VECTOR_FIELD
    field = lambda k: ('%s is a vector field' % k) if res.get(k) else ('%s is NOT judged a vector field' % k)
    if not hdr:
        ok = eq.all() and not notes
        text = ('PASS: the early copy equals the texture as read at the flip in every texel' if eq.all() else
                'DIFFERENT in %d texels (the game may have written the texture again between the two reads, or they are not one frame)' % (~eq).sum())
        if eq.all() and notes: text = 'FAIL: ' + '; '.join(notes) + ' (the copies themselves are equal)'
        if moving is False: text += '; NOTE the other copy is nearly equal too: little motion, the comparison does not tell frames apart; capture while turning'
        text += ''.join('; ' + field(k) for k in res)
    else:
        if not res: raise SystemExit('RESULT: FAIL: no previous and current frame in the capture: the copy cannot be judged a vector field')
        ok = bool(res['early copy']) and not notes
        if ok and not res['flip read'] and not eq.all(): text = 'PASS (HDR): early copy is a vector field, flip read is not: the expected HDR outcome'
        elif ok: text = 'PASS (HDR): early copy is a vector field; NOTE the flip read %s and equals it in %.2f%%: not what HDR is expected to give (is the console in SDR?)' \
            % ('is one too' if res['flip read'] else 'is not', 100 * eq.mean())
        else: text = 'FAIL (HDR): ' + '; '.join(([] if res['early copy'] else ['the early copy is NOT judged a vector field (capture while turning)']) + notes)
    print('\nRESULT: ' + text)
    return ok


if __name__ == '__main__':
    args = sys.argv[1:]
    hdr = '--hdr' in args
    args = [a for a in args if a != '--hdr']
    if not args: raise SystemExit(__doc__)
    sys.exit(0 if main(args[0], args[1] if len(args) > 1 else os.path.join(HERE, '..', '..', 'out', 'fsr', 'fsr_manifest.json'), hdr) else 1)

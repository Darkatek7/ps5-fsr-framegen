#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""A side-by-side comparison from ONE recording of the console's output with frame generation on: the left half shows
only the game's own frames (every second frame of the recording, each held for two refreshes: what the game shows at
30 frames a second), the right half every frame of the recording (60 a second). Both halves are the same moment of the
same run, which two separate recordings never are.

  tools/media/compare.py <recording> <out.mp4> [--start S] [--dur S] [--slow N] [--parity 0|1|auto]
                         [--hud X,Y,W,H] [--crop X,Y,W,H | --scale] [--gif out.gif] [--webp out.webp] [--gifw W] [--webpq Q]
                         [--hdr auto|0|1] [--white N] [--keep-repeats]

  --start, --dur   the part of the recording to use, in seconds (default 0 and 4)
  --slow N         every frame is shown N times as long (default 4; 1 is real speed: needs a 60 Hz player)
  --parity         which frames of the part are the game's own: 0 the even ones, 1 the odd ones, auto (default) finds
                   it frame by frame from the HUD: frame generation copies the HUD of the game frame that FOLLOWS a
                   generated frame, so a generated frame's HUD equals the next frame's and differs from the one before.
                   That needs a HUD that changes (a minimap while the camera turns) inside --hud.
  --keep-repeats   a recording repeats a frame now and then: the recorder's own repeats, and the output's stumbles when
                   the game misses a flip. They are left out unless this is given; give it for a comparison that is
                   to show what the screen showed
  --hud X,Y,W,H    the HUD region for that test, in pixels of the recording scaled to 1920x1080 (default the
                   minimap's place, 60,880,620,180)
  --crop X,Y,W,H   the part of the 1920x1080 picture each half shows (default the middle 960x1080: sharp, not scaled);
                   --scale shows the whole picture in each half at half size instead (output 1920x540)
  --gif out.gif    also a GIF of the same, --gifw pixels wide (default 960), at 60 / N unique frames a second
  --webp out.webp  also an animated WebP of the same and of that width, quality --webpq (default 65): a fraction of the
                   GIF's size on game footage, and what the README shows
  --hdr            the recording is PQ / BT.2020 and is tone-mapped to SDR (auto: from the stream's transfer function)
  --white N        the HDR white level for that, in nits (default 200; lower is brighter)

It needs ffmpeg and ffprobe (with zscale and tonemap for an HDR recording) and nothing else. It prints what it found:
the frame rate, how many frames repeat the one before (a recording at 30 a second with doubled frames cannot show frame
generation), and the HUD differences that decide which frames are the game's. Recordings are game footage: keep them out of the
repository."""
import argparse, json, subprocess, sys


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def probe(path):
    out = run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
               'stream=width,height,r_frame_rate,avg_frame_rate,color_transfer,color_primaries,pix_fmt,codec_name,nb_frames,duration',
               '-of', 'json', path], capture_output=True, text=True).stdout
    return json.loads(out)['streams'][0]


def rate(s):
    a, b = s.split('/')
    return float(a) / float(b) if float(b) else 0.0


WHITE = 200


def tonemap(hdr):
    # PQ BT.2020 -> SDR BT.709; the white level (--white, nits) is a matter of taste: lower is brighter
    return ('zscale=t=linear:npl=%d,format=gbrpf32le,' % WHITE + 'zscale=p=bt709,tonemap=hable:desat=0,'
            'zscale=t=bt709:m=bt709:r=tv,format=yuv420p,') if hdr else ''


def gray_frames(path, start, dur, hdr, region, size):
    """The region of every frame as size[0] x size[1] 8-bit grey, a list of bytes objects."""
    x, y, w, h = region
    vf = '%sscale=1920:1080:flags=bicubic,crop=%d:%d:%d:%d,scale=%d:%d:flags=area,format=gray' % (tonemap(hdr), w, h, x, y, size[0], size[1])
    raw = run(['ffmpeg', '-v', 'error', '-ss', str(start), '-t', str(dur), '-i', path, '-vf', vf, '-vsync', 'passthrough',
               '-f', 'rawvideo', '-'], capture_output=True).stdout
    n = size[0] * size[1]
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def sad(a, b):
    return sum(abs(p - q) for p, q in zip(a, b)) / len(a)


def classify(path, start, dur, hdr, hud, parity, keep_repeats):
    """(shown frame numbers, is-the-game's-own flags for them, text). A repeated frame (the recorder's, or a stumble of
    the output) is left out unless keep_repeats; the kinds are decided without the repeats either way. d[i] is the HUD's difference between kept frame i and i + 1: out of a
    generated frame it is small (its HUD is the next game frame's), out of a game frame it is the HUD's change of one
    game frame. A repeat flips which frames are the game's, so the decision is made per frame, from the frames around
    it."""
    fr = gray_frames(path, start, dur, hdr, hud, (124, 36))
    whole = gray_frames(path, start, dur, hdr, (0, 0, 1920, 1080), (96, 54))
    n = min(len(fr), len(whole))
    if n < 16: return None, None, 'only %d frames in that part' % n
    dw = [sad(whole[i], whole[i + 1]) for i in range(n - 1)]
    med = sorted(dw)[len(dw) // 2]
    text = '%d frames; the whole picture changes by %.2f of 255 from frame to frame (median)' % (n, med)
    if med < 0.3: return None, None, text + ': the picture hardly moves in this part, nothing to compare'
    lim = max(0.12, 0.1 * med)
    rep = [i + 1 for i in range(n - 1) if dw[i] < lim]
    if len(rep) > n // 3: return None, None, text + '; %d frames repeat the one before: this recording does not hold 60 different frames a second' % len(rep)
    keep = [i for i in range(n) if i not in set(rep)]            # decided on these; a repeat is its original's kind
    text += '; %d frames repeat the one before%s' % (len(rep), '' if keep_repeats or not rep else ' and are left out')
    m = len(keep)
    def result(own):
        if not keep_repeats: return keep, own, text
        kind, full = dict(zip(keep, own)), []
        for i in range(n): full.append(kind[i] if i in kind else full[-1] if full else False)
        return list(range(n)), full, text
    if parity in ('0', '1'):
        return result([(j % 2) == int(parity) for j in range(m)])
    d = [sad(fr[keep[j]], fr[keep[j + 1]]) for j in range(m - 1)]
    # v > 0: frame j looks generated (large change into it, small one out of it). s > 0: the EVEN kept frames are generated.
    v = [0.0] + [d[j - 1] - d[j] for j in range(1, m - 1)] + [0.0]
    s = [v[j] if j % 2 == 0 else -v[j] for j in range(m)]
    R = 12
    gen_even, sure, flips, last = [], 0, 0, None
    for j in range(m):
        lo, hi = max(0, j - R), min(m, j + R + 1)
        S = sum(s[lo:hi]); A = sum(abs(x) for x in v[lo:hi])
        if A > 0.5 and abs(S) > 0.3 * A: cur = S > 0; sure += 1
        else: cur = last
        if last is not None and cur is not None and cur != last: flips += 1
        gen_even.append(cur); last = cur if cur is not None else last
    first = next((g for g in gen_even if g is not None), None)
    text += '; HUD change out of a frame: %.2f and %.2f of 255 for the two kinds; decided for %d%% of the frames, the kind of frame changes sides %d times' % (
        sum(sorted(d)[:len(d) // 2]) / max(1, len(d) // 2), sum(sorted(d)[len(d) // 2:]) / max(1, len(d) - len(d) // 2), 100 * sure // m, flips)
    if first is None or sure < m // 2:
        return None, None, text + ': the HUD does not tell the two kinds of frames apart here (does it change? try a turn, or give --parity)'
    gen_even = [first if g is None else g for g in gen_even]
    return result([not ((j % 2 == 0) == gen_even[j]) for j in range(m)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('recording'); ap.add_argument('out')
    ap.add_argument('--start', type=float, default=0); ap.add_argument('--dur', type=float, default=4)
    ap.add_argument('--slow', type=int, default=4); ap.add_argument('--parity', default='auto')
    ap.add_argument('--hud', default='60,880,620,180'); ap.add_argument('--crop', default='480,0,960,1080')
    ap.add_argument('--scale', action='store_true'); ap.add_argument('--gif'); ap.add_argument('--gifw', type=int, default=960)
    ap.add_argument('--webp'); ap.add_argument('--webpq', type=int, default=65)
    ap.add_argument('--keep-repeats', action='store_true'); ap.add_argument('--white', type=int, default=200)
    ap.add_argument('--hdr', default='auto'); ap.add_argument('--left', default='30 FPS'); ap.add_argument('--right', default='60 FPS  FSR 3 frame generation')
    a = ap.parse_args()
    global WHITE
    WHITE = a.white
    st = probe(a.recording)
    fps = rate(st.get('avg_frame_rate') or st['r_frame_rate'])
    hdr = st.get('color_transfer') == 'smpte2084' if a.hdr == 'auto' else a.hdr == '1'
    print('%s: %sx%s %s %s, %.3f frames a second, transfer %s%s' % (a.recording, st['width'], st['height'], st['codec_name'], st['pix_fmt'], fps,
                                                                 st.get('color_transfer', '?'), ' (tone-mapped to SDR)' if hdr else ''))
    if not 59 <= fps <= 61: sys.exit('the recording is not at 60 frames a second: it cannot show every generated frame')
    keep, own, text = classify(a.recording, a.start, a.dur, hdr, [int(v) for v in a.hud.split(',')], a.parity, a.keep_repeats)
    print(text)
    if keep is None: sys.exit(1)
    print('%d frames shown, %d of them the game\'s own' % (len(keep), sum(own)))
    if a.scale: crop, hw, hh = 'scale=960:540:flags=lanczos', 960, 540
    else:
        x, y, w, h = [int(v) for v in a.crop.split(',')]
        crop, hw, hh = 'crop=%d:%d:%d:%d' % (w, h, x, y), w, h
    # every frame of the part, one half's size, in order; the halves are put together here: the right half is the frame,
    # the left half the last frame before it that is the game's own
    dec = subprocess.Popen(['ffmpeg', '-v', 'error', '-ss', str(a.start), '-t', str(a.dur), '-i', a.recording, '-vf',
                            '%sscale=1920:1080:flags=bicubic,%s,format=rgb24' % (tonemap(hdr), crop), '-vsync', 'passthrough', '-f', 'rawvideo', '-'],
                           stdout=subprocess.PIPE)
    font = "fontsize=34:fontcolor=white:borderw=3:bordercolor=black@0.8:y=h-64"
    vf = ("drawtext=text='%s':%s:x=28,drawtext=text='%s':%s:x=w/2+28,drawbox=x=iw/2-1:y=0:w=2:h=ih:color=white@0.9:t=fill,fps=60"
          % (a.left, font, a.right, font))
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '%dx%d' % (2 * hw, hh), '-r', '60/%d' % a.slow,
                            '-i', '-', '-vf', vf, '-an', '-c:v', 'libx264', '-preset', 'slow', '-crf', '17', '-pix_fmt', 'yuv420p',
                            '-movflags', '+faststart', a.out], stdin=subprocess.PIPE)
    size, row = hw * hh * 3, hw * 3
    kept = dict((f, j) for j, f in enumerate(keep))
    left, i = None, 0
    while True:
        buf = dec.stdout.read(size)
        if len(buf) < size: break
        j = kept.get(i); i += 1
        if j is None: continue
        if own[j] or left is None: left = buf
        enc.stdin.write(b''.join(left[r:r + row] + buf[r:r + row] for r in range(0, size, row)))
    enc.stdin.close()
    if enc.wait() or dec.wait(): sys.exit('ffmpeg failed')
    o = probe(a.out)
    print('%s: %sx%s, %.1f s at %.0f frames a second' % (a.out, o['width'], o['height'], float(o.get('duration') or 0), rate(o['avg_frame_rate'])))
    if a.gif:
        g = 60 // a.slow
        run(['ffmpeg', '-v', 'error', '-y', '-i', a.out, '-vf',
             'fps=%d,scale=%d:-2:flags=lanczos,split[p][q];[p]palettegen=stats_mode=diff[pal];[q][pal]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle' % (g, a.gifw),
             '-loop', '0', a.gif])
        print('%s: %d wide at %d frames a second' % (a.gif, a.gifw, g))
    if a.webp:
        g = 60 // a.slow
        run(['ffmpeg', '-v', 'error', '-y', '-i', a.out, '-vf', 'fps=%d,scale=%d:-2:flags=lanczos' % (g, a.gifw), '-an', '-c:v', 'libwebp_anim',
             '-lossless', '0', '-q:v', str(a.webpq), '-compression_level', '6', '-loop', '0', a.webp])
        print('%s: %d wide at %d frames a second, quality %d' % (a.webp, a.gifw, g, a.webpq))


if __name__ == '__main__':
    main()

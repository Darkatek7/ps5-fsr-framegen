#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""A side-by-side comparison from ONE recording of the console's output with frame generation on: the left half shows
only the game's own frames (every second frame of the recording, each held for two refreshes: what the game shows at
30 frames a second), the right half every frame of the recording (60 a second). Both halves are the same moment of the
same run, which two separate recordings never are.

  tools/media/compare.py <recording> <out.mp4> [--start S] [--dur S] [--slow N] [--parity 0|1|auto]
                         [--hud X,Y,W,H] [--crop X,Y,W,H | --scale] [--gif out.gif] [--gifw W] [--hdr auto|0|1]

  --start, --dur   the part of the recording to use, in seconds (default 0 and 4)
  --slow N         every frame is shown N times as long (default 4; 1 is real speed: needs a 60 Hz player)
  --parity         which frames of the recording are the game's own: 0 the even ones, 1 the odd ones, auto (default)
                   finds it from the HUD: frame generation copies the HUD of the game frame that FOLLOWS a generated
                   frame, so a generated frame's HUD equals the next frame's and differs from the one before. That needs
                   a HUD that changes (a minimap while the camera turns) inside --hud.
  --hud X,Y,W,H    the HUD region for that test, in pixels of the recording scaled to 1920x1080 (default the
                   minimap's place, 60,880,620,180)
  --crop X,Y,W,H   the part of the 1920x1080 picture each half shows (default the middle 960x1080: sharp, not scaled);
                   --scale shows the whole picture in each half at half size instead (output 1920x540)
  --gif out.gif    also a GIF of the same, --gifw pixels wide (default 960), at 60 / N unique frames a second
  --hdr            the recording is PQ / BT.2020 and is tone-mapped to SDR (auto: from the stream's transfer function)

It needs ffmpeg and ffprobe (with zscale and tonemap for an HDR recording) and nothing else. It prints what it found:
the frame rate, how many consecutive frames are equal (a recording at 30 a second with doubled frames cannot show frame
generation), and the HUD differences that decide the parity. Recordings are game footage: keep them out of the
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


def tonemap(hdr):
    # PQ BT.2020 -> SDR BT.709; the white level is a matter of taste, 200 nits reads like the SDR picture of this game
    return ('zscale=t=linear:npl=200,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,'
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


def find_parity(path, start, dur, hdr, hud):
    """(parity or None, text). d[i] is the HUD's difference between frame i and i + 1; into a game frame (from the
    generated one before it) it is small, out of a game frame it is the HUD's change of one game frame."""
    fr = gray_frames(path, start, dur, hdr, hud, (124, 36))
    whole = gray_frames(path, start, dur, hdr, (0, 0, 1920, 1080), (96, 54))
    if len(fr) < 8: return None, 'only %d frames in that part' % len(fr)
    d = [sad(fr[i], fr[i + 1]) for i in range(len(fr) - 1)]
    dw = [sad(whole[i], whole[i + 1]) for i in range(len(whole) - 1)]
    same = sum(1 for v in dw if v < 0.05)
    ev = sum(d[0::2]) / len(d[0::2]); od = sum(d[1::2]) / len(d[1::2])
    text = ('%d frames; consecutive frames that are equal over the whole picture: %d of %d; HUD difference from an even frame to '
            'the next %.3f, from an odd one %.3f (of 255)' % (len(fr), same, len(dw), ev, od))
    if same > len(dw) // 3: return None, text + ': a third or more of the frames are repeats, this recording does not hold 60 different frames a second'
    lo, hi = min(ev, od), max(ev, od)
    if hi < 0.2 or lo > 0.6 * hi: return None, text + ': the HUD does not tell the two kinds of frames apart here (does it change? try a turn, or give --parity)'
    # small difference even -> odd: the even frame is generated and the odd one is the game's
    return (1 if ev < od else 0), text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('recording'); ap.add_argument('out')
    ap.add_argument('--start', type=float, default=0); ap.add_argument('--dur', type=float, default=4)
    ap.add_argument('--slow', type=int, default=4); ap.add_argument('--parity', default='auto')
    ap.add_argument('--hud', default='60,880,620,180'); ap.add_argument('--crop', default='480,0,960,1080')
    ap.add_argument('--scale', action='store_true'); ap.add_argument('--gif'); ap.add_argument('--gifw', type=int, default=960)
    ap.add_argument('--hdr', default='auto'); ap.add_argument('--left', default='30 FPS'); ap.add_argument('--right', default='60 FPS  FSR 3 frame generation')
    a = ap.parse_args()
    st = probe(a.recording)
    fps = rate(st.get('avg_frame_rate') or st['r_frame_rate'])
    hdr = st.get('color_transfer') == 'smpte2084' if a.hdr == 'auto' else a.hdr == '1'
    print('%s: %sx%s %s %s, %.3f frames a second, transfer %s%s' % (a.recording, st['width'], st['height'], st['codec_name'], st['pix_fmt'], fps,
                                                                 st.get('color_transfer', '?'), ' (tone-mapped to SDR)' if hdr else ''))
    if not 59 <= fps <= 61: sys.exit('the recording is not at 60 frames a second: it cannot show every generated frame')
    if a.parity == 'auto':
        par, text = find_parity(a.recording, a.start, a.dur, hdr, [int(v) for v in a.hud.split(',')])
        print(text)
        if par is None: sys.exit(1)
        print('the game\'s own frames are the %s ones of this part' % ('odd' if par else 'even'))
    else: par = int(a.parity)
    crop = 'scale=960:540:flags=lanczos' if a.scale else 'crop=%s:%s:%s:%s' % tuple(a.crop.split(',')[i] for i in (2, 3, 0, 1))
    font = "fontsize=34:fontcolor=white:borderw=3:bordercolor=black@0.8:x=28:y=h-64"
    # left: the game's frames, each for two refreshes; right: every frame. Both slowed by showing a frame --slow times.
    graph = ('[0:v]%sscale=1920:1080:flags=bicubic,fps=60,%s,setsar=1,split[a][b];'
             '[a]select=\'eq(mod(n\\,2)\\,%d)\',setpts=N/30/TB,fps=60,setpts=%d*PTS,fps=60,drawtext=text=\'%s\':%s[l];'
             '[b]setpts=N/60/TB,setpts=%d*PTS,fps=60,drawtext=text=\'%s\':%s[r];'
             '[l][r]hstack=shortest=1,drawbox=x=iw/2-1:y=0:w=2:h=ih:color=white@0.9:t=fill[v]'
             % (tonemap(hdr), crop, par, a.slow, a.left, font, a.slow, a.right, font))
    src = ['-ss', str(a.start), '-t', str(a.dur), '-i', a.recording]
    run(['ffmpeg', '-v', 'error', '-y'] + src + ['-filter_complex', graph, '-map', '[v]', '-an', '-c:v', 'libx264', '-preset', 'slow', '-crf', '17',
                                                   '-pix_fmt', 'yuv420p', '-movflags', '+faststart', a.out])
    o = probe(a.out)
    print('%s: %sx%s, %.1f s at %.0f frames a second' % (a.out, o['width'], o['height'], float(o.get('duration') or 0), rate(o['avg_frame_rate'])))
    if a.gif:
        g = 60 // a.slow
        run(['ffmpeg', '-v', 'error', '-y', '-i', a.out, '-vf',
             'fps=%d,scale=%d:-2:flags=lanczos,split[p][q];[p]palettegen=stats_mode=diff[pal];[q][pal]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle' % (g, a.gifw),
             '-loop', '0', a.gif])
        print('%s: %d wide at %d frames a second' % (a.gif, a.gifw, g))


if __name__ == '__main__':
    main()

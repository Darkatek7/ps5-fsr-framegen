<p align="center"><img src="assets/icon.svg" width="72" height="72" alt=""></p>

<h1 align="center">ps5-fsr-framegen</h1>

<p align="center">
  <b>AMD FSR 3 frame generation on a jailbroken PS5.</b><br>
  A 30 fps game on a 60 Hz screen, every second frame made by FidelityFX frame interpolation<br>
  on the game's own motion vectors and depth. SDR and HDR.
</p>

<p align="center">
  <a href="https://github.com/Darkatek7/ps5-fsr-framegen/releases"><img alt="release" src="https://img.shields.io/github/v/release/Darkatek7/ps5-fsr-framegen?include_prereleases&label=release&color=0d9488"></a>
  <img alt="licence" src="https://img.shields.io/badge/licence-GPL--3.0--or--later-0d9488">
  <img alt="console" src="https://img.shields.io/badge/console-base%20PS5%2C%20firmware%2013.00-334155">
  <img alt="title" src="https://img.shields.io/badge/title-PPSA38500%2001.002.001-334155">
</p>

<p align="center"><img src="assets/comparison.webp" width="900" alt="Side by side, slowed down four times: on the left only the game's own frames, on the right every frame with the generated ones in between."></p>

<p align="center"><sub>One recording of the console's output with v0.4.0 at 1080p while driving (HDR, tone-mapped here), slowed down four times.<br>
Left: only the game's own frames, as it shows them at 30 a second. Right: every frame, the generated ones in between.</sub></p>

<p align="center"><img src="assets/pipeline.svg" width="900" alt="The game's frames, motion vectors, depth and HUD layer go through FSR 3's optical flow and frame interpolation on the PS5's GPU; the display gets a generated frame between every two game frames."></p>

There is no FSR for the PS5 and no Vulkan on it. This project takes the open part of AMD's FidelityFX SDK (FSR 3's
frame interpolation and optical flow, MIT), compiles its shaders on a PC to machine code for the PS5's GPU and
runs them inside a running game, from GPU command lists the payload writes itself. It is built on
[LPZ-Framegen](https://github.com/Lilpez/LPZ-Framegen), which does the injection, the menu and the display
handling; LPZ runs its own interpolators, and this project puts the FidelityFX passes in that place.

**Experimental.** One title, one title version, tested on one console. It patches the memory of a running game.

## What you get

| | |
|---|---|
| **60 frames on screen** | A generated frame between every two game frames, from all ten passes of FSR 3's frame interpolation and twenty of its optical flow, on every game frame. |
| **HDR** | Works with HDR on, on 10-bit display buffers. In HDR the game's motion vectors are gone by the time a frame is shown, so a small block appended to the game's own command buffer copies them right after the game's upscaler ran. |
| **A HUD that stays put** | The game's HUD layer is neither interpolated nor dragged along with the scene, in the current frame and in the one before. LPZ's own counter and menu do not flicker. |
| **Markers that move with the world** | New in v1.0.0. Icons the game draws over places in the world (a shop, a vehicle) move with the world in the generated frames, instead of at 30 frames a second. Each 32 x 32 tile of the HUD layer is classified on every frame; anything the classifier cannot explain stays held, as before. After ps5-mvfg's UI motion, reimplemented. |
| **Vehicles and their shadows** | Driving, the road moves under things that stand still on screen. Rules on top of FSR's passes keep those things in place: the vehicle's rear is no longer dragged onto the road, its shadow stays put, its lower rim and plate are drawn whole, and fewer light wedges are cut into thin parts of the shadow. No constant of one vehicle. |
| **1080p or 60%** | The game renders at 50% (1920x1080, the release's config) or at 60% (2304x1296), chosen in the menu; a change applies at the next game start. On one drive each, the game took 33.3 to 33.7 ms a frame at 50% and up to 37.5 ms at 60%. |
| **Lighter when the game runs late** | New in v1.2.0. At 60% the game does not always hold its 30 frames a second while driving. In *Auto* the payload sees that within about two seconds and leaves out two groups of passes, the per-pixel light corrections for vehicles and their shadows: about 1.7 ms less GPU time a frame (5.7 against 7.4 ms on one drive). After a light stretch it tries every pass again, and waits longer each time the game turns out late again (20 s, up to 160 s). *Slim* and *Full* in the menu fix one or the other. |
| **Never without the game's vectors** | Frame generation waits until the copy of the game's motion vectors is armed. In menus, while loading, at the game's own camera cuts and wherever the copied vectors are not a vector field (a test taken from ps5-mvfg), the game's current frame is shown, not a frame interpolated without vectors. |
| **Fewer conflicts** | New in v1.1.0, from LPZ-Framegen v1.2 to v1.3.3. A second copy of the payload (an autoload and a send by hand) exits by itself, before it touches anything. Before it writes its display routine, the payload checks that the memory is free, and runs the game without frame generation if another patch uses it. VI-Patch's *1080p* option is taken as the 50% render resolution instead of turning frame generation off. At 120 Hz a toast says so. On the console the second copy (launcher and injector) and the 60 Hz case have run; VI-Patch's 1080p, the refusal and 120 Hz have not. |
| **No line at the edge** | The game's frames have dark outermost rows and columns, which FSR would pull into the picture at camera turns. A small pass repairs them first. |
| **About 6 to 9 ms of GPU time** | Per game frame at 4K while driving (means over ten seconds): 6.6 to 7.3 ms at 50%, 6.6 to 8.9 ms at 60%; about 6 ms standing at 50%; more in dense foliage. The marker motion adds about 0.07 to 0.11 ms. The slim list (above) took 5.7 ms on average on a drive at 60%. |
| **A menu** | LPZ's in-game menu, as a panel of frosted glass: frame generation on or off, the FPS counter (Off, Compact or Full; new in v1.3.0), the render resolution, the GPU load (Auto, Slim or Full; new in v1.2.0), LPZ's graphics setting, latency and shortcuts. Quick taps count, one step each (new in v1.1.0). Hold L1+R1+Right or L3+R3+Right to open it, L1+R1+Left or L3+R3+Left to switch frame generation; a hold no longer breaks on a single controller read without the buttons, which kept the menu shut on a base PS5 on 13.60 (new in v1.1.1). |
| **Checked, stage by stage** | The stages of the chain were captured on the console and compared with the same shaders run on a PC, or with a model of the pass: all of them in SDR; in HDR the optical flow, the vector copy, the game vector field, the disocclusion mask, the interpolated picture, the HUD rule, the border repair and most of the passes for vehicles and shadows (not yet at 50%, nor the rule for thin shadows). The marker motion's passes equal a model of them on the PC, on the console's captures; they have not been captured on the console yet. |

## Requirements

| | |
|---|---|
| Console | A base PS5 (Fat, Slim or Digital), jailbroken, on firmware 1.00 to 13.60 (the range of the payload SDK it is built with). Tested on a Slim on **13.00**; a user reports a Fat on **13.60** working ([issue 1](https://github.com/Darkatek7/ps5-fsr-framegen/issues/1)). No PS5 Pro. |
| Homebrew | kstuff, an ELF loader on port 9021, and a payload manager if the payload is to load by itself. |
| Game | Title **`PPSA38500`, version 01.002.001**. Every address is tied to that title version; anything else is refused or will not work. |
| Display | 60 Hz, SDR or HDR. At 120 Hz a toast says so. |

## Install

1. Take `ps5-fsr-framegen-<version>.elf` and `config.txt` from the
   [latest release](https://github.com/Darkatek7/ps5-fsr-framegen/releases) and check them against `SHA256SUMS`.
2. Copy `config.txt` to `/data/lpz/config.txt` on the console (FTP).
3. Send the payload **with the game closed** (a payload manager's autoload entry, or by hand to port 9021), then
   start the game.

**With [PS5 Payload Manager](https://github.com/itsPLK/ps5-payload-manager)** (since v1.2.1): add the source
`https://raw.githubusercontent.com/Darkatek7/ps5-fsr-framegen/main/payloads.json` once (Settings → Multiple Payload
Sources → Manage Sources → Add Source) and install *ps5-fsr-framegen* from it in place of step 1. It offers every new
release as an update and checks the download against its SHA-256; prereleases are not offered. Copy `config.txt` as in
step 2: Payload Manager installs only the payload. The idea and the format are xorwin's
([issue 3](https://github.com/Darkatek7/ps5-fsr-framegen/issues/3)).

Frame generation comes on about 40 seconds after the game has loaded, once the copy of the game's motion vectors has
armed itself. Until then the game runs at its own 30 frames a second. Do not run another FPS unlocker or frame
generation payload beside it. A second copy of this payload exits by itself; to send another build, kill the running
one first. VI-Patch (as PS Patch System's XML): its *1080p* option works (the game then renders at 50%), its *720p*
option turns frame generation off, and its *Gyro aim* uses memory this payload needs, so frame generation stays off
while it is on. On the console it ran beside eight of VI-Patch's other options (no motion blur, no bloom and the like);
its 1080p, 720p and Gyro aim have not been tried with it.

To remove it: take the payload out of the autoload list and delete `/data/lpz/`.

## Using it

| Hold | |
|---|---|
| **L1 + R1 + Right** | Open or close the menu |
| **L1 + R1 + Left** | Frame generation on or off |

This build runs FSR 3 and nothing else: LPZ's own interpolators, presets and sharpness are not in its menu.
*Advanced settings* have the *Render resolution*: **50%** (1920x1080, as the release's config sets it) or **60%**
(2304x1296). 50% gives the game more time per frame; 60% is sharper. A change is saved at once and applies at the next
game start; the menu shows "(next start)" until then. Keep playing until frame generation has been on for about half a
minute (see the guard files below), then close the game and wait about 20 seconds before starting it again: the payload's launcher sets the resolution only after the
old game is gone, and a game started earlier runs without frame generation. They also keep
LPZ's *Graphics* (*Performance*: lighter shadows and volumetrics; *Native*: as the game ships them), the latency
setting and the shortcuts. The FPS counter is off in the release's config. Its menu row (new in v1.3.0) cycles through **Off**,
**Compact** and **Full**. Compact shows one line, for example `30 → 60` (game FPS → displayed FPS). Full shows both
rates with tenths on two lines. Both styles start 256 pixels from the top of the 4K frame to leave room for three HUD rows. In
`/data/lpz/config.txt`, `fps_na_tela=1` enables the counter and `fps_style=compact` or `fps_style=full` selects
the style. Older configs with the counter enabled use Compact.

*GPU load* (new in v1.2.0), right below the render resolution:

- **Auto** (the default): every pass runs, and the slim list takes over while the game runs late. The row says which
  of the two runs now, for example "Auto (slim)".
- **Slim**: always the slim list. About 1.7 ms less GPU time a frame; some light and shadow corrections for vehicles
  are left out, and lights and fences can show small artefacts.
- **Full**: always every pass, as in v1.1.1.

The choice applies within a second and is saved as `fsr_lean=auto`, `slim` or `full` in the config; a config without
it means Auto. The rest
of the menu is LPZ's: see [`lpz/README.md`](lpz/README.md).

At every start the payload sets `modo=fsrteste`, `preset=4` and `lista_ib=0` and keeps `res_pct` at 50 or 60
(anything else, or no `res_pct` at all, gives 60), whatever the config says (the pass lists are built for render sizes
of 1920x1080 and 2304x1296), notes each correction in `/data/lpz/mihawk.txt` and writes the config again.

Two guard files keep a crash from repeating:

- If the game dies within 15 seconds of a start, `/data/lpz/modo_em_teste` stays behind. The next start then runs
  without frame generation (a toast says so), and the one after tries again.
- If the game is closed before frame generation has run for about a minute, `/data/lpz/fsr_copy_em_teste` stays
  behind. **Frame generation then stays off at every later start until you delete that file.**

## Known limits

- **Heavy scenes.** At 60% the game does not always hold its 30 frames a second with 6 to 9 ms of GPU time taken
  away (up to 37.5 ms a frame while driving), and frame generation cannot hide that. The slim list helps where the
  game is only a little late (at the same place 33.0 to 33.6 ms a frame with it, 35.3 to 37.7 with every pass), but on
  a 12-minute drive the game still took 34.7 ms a frame on average with it, against 33.4 ms with frame generation off.
  At 50% it held its 30 frames on the one drive tried (v0.4.0).
- **Driving in sun.** The vehicle's shadow stays in place, but where a part of it is narrower along the road than
  the road moves in one frame (the lobe of a pickup's cab, its side mirror's shadow), a light wedge can still be cut
  into it in some generated frames: both of FSR's samples land on sunlit road on either side. In bright sun a shadow's
  edge beside the vehicle can tear in single generated frames. v0.4.0's rule for thin shadows fills part
  of it (on the PC about half of a side mirror's shadow loop). Lane markings that pass under the shadow sometimes show
  a faint ghost there.
- **Markers.** Some still move at 30 frames a second, held at the current frame's place as before: a marker with
  other HUD within about 32 pixels (a label, a prompt, the minimap's edge) for those frames, the icons at the
  minimap's edge, and markers the classifier cannot explain (2 of the 7 moving markers in the console's captures
  moved against everything near them). An icon that fades fast can tear by about 2 pixels for one generated frame,
  and a long element during a zoom can stretch by about 1 pixel.
- **Fast camera turns.** Stock FSR 3 leaves artefacts there, and most are still in: a step where the previous
  frame's sample leaves the screen, short dashes and stepped edges beside near objects, blocky patches at the edge
  the picture leaves through. A narrow strip of scene between a HUD element and a screen edge shows the current
  frame (it moves at 30 frames a second there); gaps between two HUD elements have nothing to interpolate from.
- **Not there:** scene change detection, per-frame camera constants, FSR's HDR colour settings, the FSR upscaler.
- **One console.** Everything here was measured on a single PS5 Slim, and the driving fixes on one vehicle. During
  testing the console went down twice while its picture was being streamed to Moonlight (ProsperoSunshine on the
  console): once at the game's logo, once right after the game was closed. No log survived, so the cause is not
  proven; without streaming every start and close ran. Do not stream while the payload runs.
- **Other patches.** VI-Patch's *1080p* option, its *Gyro aim* and a 120 Hz output are handled from what their
  bytes and the display's timing show on the PC; on the console only the 60 Hz case and a second copy of the payload
  have run.
- **The menu.** The game sees L3+R3 too (it switches a grey view), so the second shortcuts do that as well. Two very
  quick taps in the menu can count as one step.
- FSR 4 is not possible this way: it ships only as signed Windows binaries.

## How it works

- **Shaders without Vulkan.** FSR's HLSL passes are compiled with glslang to SPIR-V and with Mesa RADV, on a PC
  without a GPU, to code for the PS5's GPU family. The payload carries that code and runs it through command lists
  it builds itself, at every flip of the game.
- **The game's own data.** Motion vectors, depth and the HUD layer are read through the game's own descriptors.
  A pass-through hook behind the game's upscaler appends a few GPU packets that copy the motion vectors while they
  are still valid; it saves and restores every register it touches and switches itself off when a check fails.
- **Careful with the game's memory.** Before every write the payload compares the bytes it expects and refuses on
  a mismatch.
- **Measured, not assumed.** `tools/fsr/check-*.py` judge a capture from the console stage by stage against the
  PC; `listlint.py` rebuilds every command list on the PC and checks its framing, addresses and descriptors.

[`CLAUDE.md`](CLAUDE.md) is the project's lab notebook (what was measured, on which run, what is open) and
[`tools/fsr/stream-measure.md`](tools/fsr/stream-measure.md) has the experiments one by one.

## Building

Docker is all that is needed.

```sh
tools/docker-build.sh                 # LPZ as upstream builds it -> out/lpz_framegen.elf
FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1 FSR_BORDER=repair FSR_OF=lite \
  FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_SIL=1 FSR_STILL=1 FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_LIGHTZ=1 \
  FSR_SLIDE=1 FSR_STILLFIELD=1 FSR_STILLLAND=3 FSR_WAIT=1 FSR_GATE=1 FSR_CUT=1 FSR_BARRIER=lean \
  FSR_PXLIGHT=1 FSR_PREVZ=6 FSR_PXBAND=1 FSR_OVCLEAN=1 FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 \
  FSR_PERF2=1 FSR_PERF3=1 FSR_CAP=pair FSR_STRADDLE=2 FSR_MVCHECK=1 FSR_RES_PCT=toggle FSR_UIMOTION=1 \
  FSR_LPZ13=1 FSR_PADFIX=2 FSR_PLACEGATE=1 FSR_PERF4=1 FSR_LEAN=1 \
  tools/fsr/build-test.sh                                 # the released build -> out/lpz_framegen_fsrtest.elf
tools/fsr/docker-build.sh fi of up    # optional: every FSR pass alone -> out/fsr/, with a table of which ones fit
```

The second command builds the passes it needs by itself; `tools/fsr/build-test.sh` lists the other options at its
top. The third exits non-zero because three of the 28 passes do not fit LPZ's sequence builder as they are (the
table says which and why). Without `-DLPZ_FSR` the payloads are byte for byte this repository's normal LPZ build.

| Path | What |
|---|---|
| `lpz/` | LPZ-Framegen, imported with `git subtree` (GPL-3.0-or-later), its comments and log texts translated from Portuguese to English. Changes for FSR are behind `LPZ_FSR`. |
| `tools/fsr/` | Building FSR's passes for the PS5's GPU, the pass sequence, the hook behind the game's upscaler, the PC reference and the check scripts. |
| `tools/media/` | The comparison above, from one recording of the console's output; `clipstat.py` reads a recording second by second (output rate, interpolated or mixed frames). |
| `tools/recon/` | Read-only probes. |
| `tools/sdk/`, `tools/radv22/` | Container images for the builds. |

## What is not in this repository

No game files, no dumps or disassembly, no firmware, nothing from Sony's SDK. The payloads are built with the open
[ps5-payload-sdk](https://github.com/ps5-payload-dev/sdk). FSR's sources are fetched from AMD's repository at
build time and patched (`tools/fsr/*.patch`).

This is test software: use it on your own console, with a game you own, at your own risk.

## Credits and licences

- [LPZ-Framegen](https://github.com/Lilpez/LPZ-Framegen) by Lilpez: GPL-3.0-or-later. v1.1.0 adapts changes from its
  v1.2 to v1.3.3; the "one LPZ at a time" design is thegl0w's. v1.1.1's L3+R3 shortcuts are its v1.2.1's.
- xorwin reported the menu that never opened on a base PS5 on 13.60, and tested the fix
  ([issue 1](https://github.com/Darkatek7/ps5-fsr-framegen/issues/1)).
- [PS5_MihawkGen](https://github.com/mihawk-99/PS5_MihawkGen) by mihawk-99, the neural interpolator LPZ runs:
  GPL-3.0-or-later (`lpz/third_party/`).
- [ps5-framegen](https://github.com/Swordpdf/ps5-framegen) and [ps5-mvfg](https://github.com/Swordpdf/ps5-mvfg)
  by Swordpdf: FSR 3's optical flow on PS5 hardware, and the same game's inputs found another way. Read as
  references. Two rules here are ps5-mvfg's, reimplemented: the check of the copied motion vectors (arctco's
  [PR 153](https://github.com/Swordpdf/ps5-mvfg/pull/153)) and the marker motion (VibePorter's UI motion,
  [PR 163](https://github.com/Swordpdf/ps5-mvfg/pull/163)). GPL-3.0-or-later.
- [FidelityFX SDK](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK) by AMD: MIT. Not included; fetched
  at build time. The patches and the pass models here derive from its sources: `tools/fsr/LICENSE-FidelityFX-SDK.txt`.
- [Mesa](https://www.mesa3d.org/) RADV compiles the shaders.

This repository as a whole is licensed under the GNU General Public License, version 3 or later: see `LICENSE`.

"PlayStation" and "PS5" are trademarks of Sony Interactive Entertainment. "AMD", "FidelityFX" and "FSR" are
trademarks of Advanced Micro Devices. This project is not affiliated with or endorsed by either.

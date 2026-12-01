<img src="assets/icon.svg" width="64" height="64" alt="">

# ps5-fsr-framegen

AMD FidelityFX Super Resolution 3 **frame generation** (frame interpolation plus optical flow) injected into a
running game on a jailbroken PS5. Experimental: one title, one firmware, a test build.

It is built on [LPZ-Framegen](https://github.com/Lilpez/LPZ-Framegen), which is imported under `lpz/` and does the
injection, the menu and the display handling. LPZ runs its own interpolators; this project puts the FidelityFX
passes in that place.

## What works

- All of FSR 3's frame interpolation and optical flow (FidelityFX SDK v2.4.0, the MIT part) compiled on a PC to
  code for the PS5's GPU and run on the console on every game frame: 20 optical-flow passes (22 with the full
  flow) and 10 interpolation passes, on the game's own motion vectors and depth.
- SDR and HDR. In HDR the game's motion vectors no longer exist when the frame is shown, so a small block
  appended to the game's own command buffer copies them right after the game's upscaler ran.
- The game's HUD layer is left alone (it is neither interpolated nor dragged along with the scene).
- The game's frames have a darker outermost two rows and columns, which FSR would drag into the picture as a thin
  line at camera turns: a small pass repairs them before FSR reads them.
- The copy of the motion vectors arms itself about 40 s after the game's start, and menus and the console's
  control center recover by themselves (FSR gets zero vectors while the game's upscaler is not called).
- The stages are compared with the same shaders run on the PC (lavapipe) or with a model of the pass
  (`tools/fsr/check-*.py`): all of them in SDR with the full optical flow; in HDR the vector copy, the game
  vector field, the disocclusion mask, the HUD rule and the border repair. Not compared in HDR: the
  interpolation's optical-flow vector field (the cut flow's vectors themselves are as expected on the console).

## What does not

- Tested on **one console**: a PS5 Slim on firmware 13.00, title `PPSA38500` version 01.002.001. Addresses are
  tied to that title version. No PS5 Pro.
- 5.4 to 6 ms of GPU time per game frame at 4K (7 in dense foliage), with the optical flow cut at its second
  finest level (`FSR_OF=lite`; the full flow takes 2 ms more and looks the same on this game). In heavy scenes the
  game still does not hold its 30 frames a second (up to 36 ms a frame at the heaviest places tried).
- At very fast camera turns stock FSR 3 leaves artefacts that are still there: a step where the previous frame's
  sample leaves the screen (half the motion inside the edge the picture comes in from), short dashes and stepped
  edges beside near objects, blocky patches at the edge the picture leaves through, and a faint outline on the
  HUD icons' translucent rings. One of FSR's own inconsistencies in that area is patched (`FSR_DM=1`).
- No scene change detection, fixed camera constants, no FSR upscaler yet, FSR's HDR colour settings untouched.
- FSR 4 is not possible: it ships only as signed Windows binaries.

`CLAUDE.md` is the project's lab notebook: what was measured, on which run, and what is still open.

## Layout

| Path | What |
|---|---|
| `lpz/` | LPZ-Framegen, imported with `git subtree` (GPL-3.0-or-later), its comments and log texts translated from Portuguese to English. Changes for FSR are behind `LPZ_FSR`. |
| `tools/fsr/` | Building FSR's passes for the PS5's GPU, the pass sequence, the hook behind the game's upscaler, the PC reference and the check scripts. |
| `tools/recon/` | Read-only probes. |
| `tools/sdk/`, `tools/radv22/` | Container images for the builds. |

## Building

Docker is all that is needed.

```sh
tools/docker-build.sh                 # LPZ as upstream builds it -> out/lpz_framegen.elf
FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1 FSR_BORDER=repair FSR_OF=lite \
  tools/fsr/build-test.sh             # the released build -> out/lpz_framegen_fsrtest.elf
tools/fsr/docker-build.sh fi of up    # optional: every FSR pass alone -> out/fsr/, with a table of which ones fit
```

The second command builds the passes it needs by itself. The third exits non-zero because three of the 28 passes
do not fit LPZ's sequence builder as they are (the table says which and why).

The test build is LPZ with one more mode (`modo=fsrteste`, `preset=3` in `/data/lpz/config.txt`; the
[releases](https://github.com/Darkatek7/ps5-fsr-framegen/releases) carry the built payload, a config and its
checksum). `tools/fsr/build-test.sh` lists the other options at its top. Without
`-DLPZ_FSR` the payloads are byte for byte this repository's normal LPZ build. See `lpz/README.md` for how LPZ is installed
and started.

## What is not in this repository

No game files, no dumps or disassembly, no frame captures, no firmware, nothing from Sony's SDK. The payloads are
built with the open [ps5-payload-sdk](https://github.com/ps5-payload-dev/sdk). FSR's sources are fetched from
AMD's repository at build time and patched (`tools/fsr/*.patch`).

The payload patches the memory of a running game. It compares the original bytes before every write and refuses
on a mismatch, but it is test software: use it on your own console, with a game you own, at your own risk.

## Credits and licences

- [LPZ-Framegen](https://github.com/Lilpez/LPZ-Framegen) by Lilpez: GPL-3.0-or-later.
- [PS5_MihawkGen](https://github.com/mihawk-99/PS5_MihawkGen) by mihawk-99, the neural interpolator LPZ runs:
  GPL-3.0-or-later (`lpz/third_party/`).
- [ps5-framegen](https://github.com/Swordpdf/ps5-framegen) and [ps5-mvfg](https://github.com/Swordpdf/ps5-mvfg)
  by Swordpdf: FSR 3's optical flow on PS5 hardware, and the same game's inputs found another way. Read as
  references.
- [FidelityFX SDK](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK) by AMD: MIT. Not included; fetched
  at build time. The patches and the pass models here derive from its sources: `tools/fsr/LICENSE-FidelityFX-SDK.txt`.
- [Mesa](https://www.mesa3d.org/) RADV compiles the shaders.

This repository as a whole is licensed under the GNU General Public License, version 3 or later: see `LICENSE`.

"PlayStation" and "PS5" are trademarks of Sony Interactive Entertainment. "AMD", "FidelityFX" and "FSR" are
trademarks of Advanced Micro Devices. This project is not affiliated with or endorsed by either.

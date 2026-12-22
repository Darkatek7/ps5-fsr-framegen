# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Goal: **AMD FSR on a jailbroken PS5**: FSR frame generation and FSR upscaling, injected into a running game. The
prior art injects its own frame generation (a neural interpolator, a hand-written motion-vector interpolator, or
Lossless Scaling); this project wants the FidelityFX algorithms in that place.

Starting point: `lpz/` is [LPZ-Framegen](https://github.com/Lilpez/LPZ-Framegen), imported with `git subtree`
(upstream `927aa04`, full history). It is frame generation for one game, PPSA38500 01.002.001, on a base PS5, and
it builds and is the working base. Nothing outside `lpz/` and `tools/` is project code.

Status of FSR: its passes build to PS5 GPU code on the PC (`tools/fsr/`, see "FSR" below). **FSR 3's optical
flow runs on the console**: luma, pyramid, search, filter and scaling on every game frame inside LPZ's sequence,
with a flow field equal, block for block, to a model of FSR's shaders on the PC. **Its complete frame interpolation runs too, in SDR** (`FSR_SEQ=fg`): all ten passes on the game's motion vectors
and depth, with the inpainting pyramid as one atlas image, writing the generated frame on every game frame at
7.1 ms of GPU time. One capture: every stage agrees with the same kernels on the PC or, where the PC's texture filter is the coarser
one, with a model of the pass ("What ran of the complete interpolation" below). **It runs in HDR as well**
(`FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy`): there the game's vectors are gone at the flip, so a block appended to the
game's command buffer copies them right after the upscaler call and FSR reads the copy ("Still open", HDR). The
copy arms itself through a ladder of checks, the copy image is cleared after use (no stale vectors in menus), and
the game's HUD layer is left alone (`FSR_HUD=layer`). **The release build ("f1": that plus `FSR_DM=1
FSR_BORDER=repair FSR_OF=lite`) ran 30 minutes in HDR** after four launches, through pause menus, LPZ's menu and the
console's control center, with no failed check ("The release build" under "Still open"): the frames' dark border
is repaired before FSR reads it (no thin line at turns), the disocclusion mask tests the half vector (fewer doubled
fragments near the edge), and the optical flow stops at level 1 (the list takes 5.4 to 6.0 ms, 7 in dense
foliage). Not there: scene change detection, per-frame constants (near, field of view), FSR's HDR colour settings,
the upscaler, and a cure for what stock FSR leaves at very fast turns (a step where the previous frame's sample
leaves the screen, dashes beside near silhouettes, blocky patches at the edge the picture leaves through). In heavy
scenes the game still falls below 30 frames a second at 60% (up to 37.5 ms a frame while driving); rendered at 50%
(1920 x 1080, v0.4.0's config) it held 33.3 to 33.7 ms on one drive (run 100). **v1.0.0 (int28b) moves the markers the
game anchors in the world with the world** (`FSR_UIMOTION=1`, ps5-mvfg's UI motion reimplemented): the HUD layer held
them at the current frame's place, so they moved at 30 Hz; whatever its classifier cannot explain stays held. Its passes
took 0.07 to 0.11 ms a list in run 101 (int28bp at 60%; the owner: the markers look good).

The owner writes German: answer in German. Code, comments, commit messages and docs are English. That includes
`lpz/`: its comments and its log, toast and generator strings were translated from upstream's Portuguese on
2026-12-01 (comments first, with every payload byte for byte unchanged; then the strings, with the format
specifiers and the code tokens proven unchanged by script). Still Portuguese, on purpose: identifiers, the config
keys and values (`modo`, `fila_max`, `fsrteste`, ...), the file names on the console (`modo_em_teste`, `capturar`,
`tropecos.txt`, ...) and the normal build's overlay "JOGO" / "TELA" (the shader's font has no other letters, and its kernel
would change; the FSR test build draws "FPS" / "GEN" with `overlay_fsr.comp`, mapped by `mklsfg.py`'s `KFILE`). Keep new text English. The FSR test build calls itself "FSR Framegen" in toasts and in the menu's title
(`lpz/source/name.h`, behind `LPZ_FSR`; same length as upstream's name, and against the build before it the code is
instruction for instruction the same, only the string pool is ordered anew).

## Rules

- **The repo is public.** Never commit:
  game binaries, dumps or disassembly, frame captures, firmware files (PUPs), anything from Sony's SDK,
  `Lossless.dll` or anything derived from it, Remote Play pairing keys, host names, user names or absolute home
  paths. Use `~` and environment variables for local paths.
  One exception, the owner's decision of 2026-12-02: the README's comparison clip (`assets/comparison.webp`, three
  seconds of a recording through `tools/media/compare.py`). Recordings and captures themselves stay under `out/`.
- **The repo is GPL-3.0-or-later in effect**, because `lpz/` is, and so are the other references (ps5vk,
  ps5-mvfg, MihawkGen's `framegen/`, ps5-framegen's `src/`). FSR's shaders and C++ are MIT and compatible. Keep
  every `Copyright` and `SPDX-License-Identifier` header of anything taken over and name the source in the commit.
  The top-level `LICENSE` is the GPL's text (the copy of `lpz/LICENSE`); new source files carry
  `SPDX-License-Identifier: GPL-3.0-or-later`.
- **`lpz/` is upstream's code with its text in English.** Upstream is active; a
  `git subtree pull --prefix=lpz https://github.com/Lilpez/LPZ-Framegen main` now conflicts wherever upstream
  touches a translated comment or string (the owner's decision, 2026-12-01). Resolve by taking upstream's code and
  translating its text again. Still prefer new files over rewrites of upstream ones, and keep FSR changes behind
  `LPZ_FSR`.
- **Never call `ps5_power_off` unless asked.** A full shutdown ends the jailbreak. `ps5_rest` keeps it.
- The payloads patch a running game's memory. LPZ compares the original bytes before every write and refuses on a
  mismatch; keep that property. Probes must be read-only (see `tools/recon/hdrscan.c`).
- **`payloads.json` is PS5 Payload Manager's catalog** (issue #3, since v1.2.1; format in itsPLK/ps5-payload-manager's
  `CUSTOM_REPOSITORIES.md`, `icons.json` beside it). Its `url` is `releases/latest/download/ps5-fsr-framegen.elf`, so
  every normal release carries the payload under that fixed name too (and listed in `SHA256SUMS`); `latest` skips
  prereleases. `checksum` is the SHA-256 Payload Manager checks on every download. For a release with a new payload,
  bump `version`, `last_update` and `checksum` in a commit pushed right **after** the release is published: pushed
  before, the catalog names a file `latest` does not serve yet, and every install fails its checksum until it does.

## Build

```sh
tools/docker-build.sh          # -> out/lpz_framegen.elf (plus out/lpz_boot3.elf, out/lpz_mihawk.elf)
EXTRA_CFLAGS=-DFOO tools/docker-build.sh     # extra defines for all three payloads
LPZ_IMAGE=other:tag tools/docker-build.sh    # another container image
```

- It runs `tools/build-lpz.sh` in the `ps5fg-sdk` image (`tools/sdk/Dockerfile`: Ubuntu 24.04, clang-18,
  ps5-payload-sdk v0.50), which it builds the first time. An image built from that file on 2026-12-01, when it
  still had SDK v0.43, holds the same compiler and SDK files as the image the work was done with.
- The build rewrites three tracked files in `lpz/source/mihawk/`: `blob.bin`, `blob_bin.h`, `blob_off.h`. They
  show as modified after every build. Commit them only together with a change to `blob.c`. It also builds
  `lpz/source/mihawk/ratehook.c` into `out/ratehook_bin.h` (only FSR test builds embed it), linked at two addresses
  that must give the same bytes.
- `out/` is ignored. `lpz/install/payload/lpz_framegen.elf` is upstream's release build, not ours.
- Shaders are not part of that build; their compiled `.bin` files are checked in. Rebuild them with
  `lpz/source/mihawk/compile.sh` and `lpz/source/vg/compile.sh`, which need Mesa RADV and `glslangValidator`.
  **The Mesa version decides the code**: Mesa 25.2.8 (Ubuntu 24.04) reproduces the checked-in kernels byte for
  byte (12 rebuilt from their SPIR-V: MihawkGen's, Guard's, the menu's). That holds for the `.bin` kernels, the
  `.spv` and the disassembly `.txt`; the checked-in `.cache` files carry a pipeline-cache UUID (bytes 16 to 31)
  that this image does not write. Mesa 23.2.1 (`tools/radv22/Dockerfile`, Ubuntu 22.04) emits different code and a different cache
  layout, and `mklsfg.py` reads register words at fixed offsets in that cache. Check with a known kernel first.
- FSR passes: `tools/fsr/docker-build.sh [fi] [of] [up]` builds them into `out/fsr/` and prints which ones
  LPZ's sequence builder would accept (`tools/fsr/build.py` has the steps). It fetches the SDK's FSR sources at
  a fixed commit into `out/ffx-sdk/`, applies `tools/fsr/ffx-glslang.patch`, and first proves its RADV against
  `lpz/source/mihawk/rcas.bin`. It writes nothing under `lpz/`.
- FSR on the console: `tools/fsr/build-test.sh` builds `out/lpz_framegen_fsrtest.elf`, LPZ with one more mode
  (`modo=fsrteste` with `preset=3` in the config) behind `-DLPZ_FSR`. Without that define the payloads are byte for
  byte the normal build; keep it so. **The FSR build offers FSR 3 only, at 60% or, with `FSR_RES_PCT=toggle` (v0.4.0),
  at 60% or 50%** (2026-12-03, after the game crashed at load with `res_pct=67` set in the menu): its menu ("FSR Menu")
  has no mode, preset or sharpness to choose, and a resolution only in a toggle build (Advanced page, "Render resolution",
  60% <-> 50%, written to the file at once, applied at the next game start); `settings_load` pins `modo=fsrteste`,
  `preset=4`, `res_pct=60` (toggle: 50 or 60, anything else or nothing 60; `FSR_RES_PCT=50`: 50) and `lista_ib=0`
  whatever the file says (each correction logged once in `mihawk.txt`, the file then written again), boot3 renders at
  that size whatever else the file says (toggle: the file's 50 or 60), and its mode guard skips frame generation for one
  session instead of falling back to MihawkGen (`menu_logic.h`, `fsr_cfg_pin`; host test `tools/lpz/test-menu.c`). Its menu is a panel of frosted glass
  (`lpz/source/mihawk/menu_glass.comp`: `menu_glass_down` averages the picture under the panel into a 56 x 48 image,
  `menu_glass` draws the panel from it with a cubic B-spline; built by `compile-glass.sh`, bound by `mklsfg.py` under
  `LSFG_FSRT` in place of `menu`; the normal build keeps `menu.bin`). In HDR upstream's `menu.comp` stores its text
  as PQ codes 0.93 to 1.0, thousands of cd/m2; the glass reads UI word 2 (`g_hdr`) and puts its white at 203 cd/m2.
  `tools/lpz/menu-preview.py` renders both menus from their SPIR-V on lavapipe over a synthetic scene, SDR and HDR.
  Not run on the console yet. The sequence is `tools/fsr/sequence.py`, which `mklsfg.py` runs when
  `LSFG_FSRT` names it: `FSR_SEQ=of` (default) is the optical flow, `FSR_SEQ=fi` the flow plus the interpolation
  passes (the only one that changes the picture), `FSR_SEQ=luma` the flow's first pass alone; `mv` and `in` run no
  FSR pass and capture the game's motion vectors and depth (`mv`: read several ways, with a window of both frames;
  `in`: with both frames whole, the inputs for FSR's passes on the PC), and `FSR_PAD_MIB` adds unused memory to
  `in` to try a larger pool cut. `FSR_SEQ=tri` (no FSR pass either; SDR only, the vectors are the scan's) captures three
  consecutive frames k-1, k, k+1 whole with the vectors and depth of k and k+1, for the lab's skip-frame scenes with a real
  truth (`bin/lab convert tri <folder> --manifest out/fsrtest_tri_manifest.json` in ~/ps5-framegen-testlab): every list ends
  with a one-slot ring (its previous frame, its vectors and depth, rows 1072..1087 of its current frame and the ring's older
  strip, its number) that the capture list copies before writing its own; `tri_stamp.comp` numbers every list on the GPU,
  the "game only" ones too. The proof: numbers k-1, k, k+1 in a row and each strip equal to the next frame's rows (a flip
  with no list at all only the strips see). 206 MiB, a 256 MiB cut; not run on the console yet. `check-tri.py --selftest`
  (the kernel on lavapipe, the build's own pass table replayed in numpy with three faults), `--replay` writes a dump the lab
  takes; `check-mv.py` reads a `tri` capture too, the lab's gate (stream-measure.md, "Three consecutive frames for the lab"). `FSR_SEQ=fg` is FSR's complete interpolation (optical flow, all ten
  interpolation passes with the pyramid atlas, four clears; 222 MiB, a 256 MiB cut; SDR only, `lista_ib` off):
  it runs on the console (below). Its pass list is generated from `fichain.py`'s
  (`fgcap.py`), `FSR_CAP`/`FSR_WIN` choose the captured stages and window (`FSR_WINY`: the window's top render row), and `check-fg.py <folder> <manifest>`
  judges a capture stage by stage (`--selftest`: every injected fault fails its own stage; `FSR_VARIANT_DIR=<another
  build's kernel folder>` also tells which of two builds' `fi_interpolate` the console ran, `FSR_VARIANT_DUMP=<dir>` saves
  both pictures; the game vector field's kernel is told from the one without its last option by `field_variant`). `FSR_HOOK=measure`
  builds the experimental upscaler hook and injector diagnostics for recording the game's command buffer.
  The first measuring build read constants from execute-only game code and crashed. The revised hook keeps
  those constants in instructions and has passed a host execute-only test. `FSR_HOOK=marker` appends GPU markers
  after the upscaler call, `FSR_HOOK=copy` (with `FSR_SEQ=fg`) copies the game's vectors there, and with
  `FSR_MV=copy` on top FSR's passes read that copy (`stream-measure.md`, steps 2 to 4; host tests `test-mkhook.c`,
  `test-cphook.c`; `/data/lpz/fsr_copy_auto` arms it, `fsr_copy_off` ends it; `check-copy.py` and `check-fg.py`
  judge a capture, `--hdr` for one taken in HDR). `FSR_HOOK=acb` (acb1, a53eb2d8, 2026-12-07; default
  sequence only; **passed on the console in run 108**: 11 of 11 ACBs ran on queue 0x27, rc 0, every label within
  about 1.6 ms of the call's return, the call 3.7 to 5.5 us, the game unchanged at 33.3 to 33.4 ms, a clean close): performance item 4's first step. `/data/lpz/fsr_acb` submits eleven label-only ACBs, one a second,
  to the idle compute queue 0x27 (`FSR_ACB_QUEUE`) through the game's own `sceAgcDriverSubmitAcb`, called by the
  upscaler hook after apply, and the injector confirms each (rc, the driver's queue entry, three labels in the mark
  page from +0x400, which listlint now keeps every list out of) or sets the kill switch; nothing goes into the game's
  command buffers (host test `test-acbhook.c`; "Async compute: a label-only ACB" in stream-measure.md). On top of
  copy and `FSR_MV=copy`: `FSR_HUD=layer` (the game's HUD layer is left
  alone; `check-hud.py`; with it `FSR_CAP=screen` captures the whole screen at every second pixel in place of the top
  right window: previous, current, output and the layer at 1920x1080 and the game's vectors, no depth;
  `check-screen.py` lists the layer's regions, static content the layer misses and a per-tile trouble map; and
  `FSR_HUDPREV=1`: `hud_keep.comp` keeps each frame's HUD coverage in a half-size R8 image and
  `ffx-hudprev.patch` leaves the previous frame's taps on its own HUD out too, so a HUD element that moved or faded is
  not reprojected as scene; a capture holds both coverages of the frame from `hud_pair.comp`, because the injector
  dumps non-capture images about 400 ms after the capture frame; `check-hudprev.py --selftest` on the PC; ran on the
  console, "The HUD of the previous frame" under "Still open"; and `FSR_HUDFALL=1` on top of that:
  `ffx-hudfall.patch` writes the current frame's pixel where one frame's sample is on the HUD and the other's off
  screen; ran on the console, a trade, see "The strip beside the HUD" there), `FSR_AUTO=0` (arming by trigger file only; the default arms by itself),
  `FSR_CLEAR=0` (no clear of the copy image and no fresh count), `FSR_PROF=1` (a GPU clock after every pass;
  `/data/lpz/fsr_prof` writes `fsr_prof.txt`, `check-prof.py` labels it) and `FSR_EDGE=1` (`ffx-edge.patch`:
  **crashed the game on the console** in the builds before 2026-12-01's fix of the kernel cut, see "Still open"; not
  run since); `FSR_INSET=2` (FSR's rects inset by two texels,
  constants only: removes the edge line, costs accuracy elsewhere), `FSR_DM=1` (`ffx-dm.patch`: the disocclusion
  mask's off-screen test on the half vector), `FSR_SIL=1` on top of that (`ffx-sil.patch`: where no current-frame
  pixel reached a texel, the mask's depth estimate comes from the field entry, against the contour line beside the
  character), `FSR_STILL=1` (`ffx-still.patch`, with `FSR_DM=1`: the mask rejects the previous frame where its sample
  lands on something that stands still on screen, against the copy of the car's rear on the road; the kernel ran on
  the console, the picture while driving is not judged there),
  `FSR_SHADOW=1` (with `FSR_HUDFALL=1` and the optical flow: `shadow_decide.comp` decides per 16 x 16 block on the
  flow's luma pyramids where the picture stands still under moving game vectors, the car's shadow, and
  `ffx-shadow.patch` makes `fi_interpolate` take the matching game sample or the blend there; capture stage `shadow`;
  with `shadow_luma.comp` for the previous frame's levels; ran on the console, cures the shadow on the PC and still
  fires on foot where it should not, see "The car's shadow" under "Still open"),
  `FSR_HOLD=1` (with `FSR_DM=1 FSR_SIL=1 FSR_STILL=1` or 2 and `FSR_HUDFALL=1`, not with `FSR_SHADOW`; `ffx-hold.patch`: a
  per-pixel hold of content that stands still on screen under moving vectors, the idea of ps5-mvfg's shadow hold, arctco,
  reimplemented on FSR's visibility; gate bits from the mask pass in `F2[0]`; capture stage `hold`), `FSR_STILL=2`
  (`ffx-still2.patch`, with `FSR_SIL=1`: the still occluder by the projection of its vector, not its length),
  `FSR_BORDER=repair` (`border_repair.comp`: the game frames' dark
  outer two rows and columns replaced by the third at the start of every list; not with `FSR_EDGE` or
  `FSR_INSET`; `check-border.py`), `FSR_CAP=pair` (with `FSR_HOOK=copy` and the flow: `pair_stamp.comp` numbers every
  list on the GPU and tags each history variant's luma pyramid; the injector prints a ten-second `fsr: pair:` line and
  writes `pair_cpu.txt` at a capture; `/data/lpz/fsr_cap_norebuild` and `/data/lpz/fsr_keep_hist` switch the capture's
  rebuild and its reset of `hist` off; `check-pair.py`, d1), `FSR_PREVZ=1` (with `FSR_HOOK=copy`: `prevz_keep.comp` keeps
  each list's dilated depth and vectors at half the render size, RGBA16F, one image a history variant, for the next
  list, tagged by the list stamp; nothing reads it yet; 17 MiB, so the default HUD capture no longer fits and an
  `FSR_CAP` must be named; `FSR_CAP=prevz` and `check-prevz.py`; `prevz-model.py` estimates what a velocity test on it
  would buy below the car; p1, run 70: it holds the previous frame), `FSR_PREVZ=4`, `5` or `6` (with `FSR_LIGHTZ=1`: the mask also rejects the previous frame where the kept vector at its sample differs from the texel's motion, ps5-mvfg's velocity check reimplemented, `ffx-prevz.patch`; 4 only where FSR keeps the current frame, 5 also where the texel shows the entry's surface (int15: rejects plain ground when the camera's turn rate changes, run 93), 6 also only where the kept field jumps between the texel's place and the landing, bound 0.35 (int16); no `flip_vectors` capture with them; "The previous frame's own vector at the sample" in stream-measure.md), `FSR_OF=lite` or `off` (the optical flow without level 0's search and
  filter, or none at all; pass list only), `FSR_BARRIER=lean` or `plan` (with `FSR_SEQ=fg`: a pass ends with a
  barrier only where a later pass depends on it, and a lighter one; `plan` the same places with the barrier as before;
  `tools/fsr/barrier.py`, `access.py`; "Fewer barriers" under "GPU time"), `FSR_WAIT=1` and `FSR_GATE=1` (with
  `FSR_MV=copy`: frame generation held off until the copy is armed, and a list without a fresh copy shows the current
  frame; "Never a frame interpolated without the game's vectors" under "Still open") and `FSR_CUT=1` on top of
  `FSR_GATE=1` (the gate also shows the current frame at a camera cut of the game: the copy routine keeps the upscaler's
  reset byte, input +0x3d, in its append record and `gate_copy_cut` reads it there; `check-gate.py --selftest`,
  `test-cphook.c` with `-DFSR_CUT`; int4, run 82: every reset the probe saw gave one cut list), `FSR_LIGHTZ=1` (with `FSR_LIGHT=1 FSR_DM=1
  FSR_SIL=1 FSR_STILL=1`: `ffx-lightz.patch`, `FSR_LIGHT`'s rule gated by a depth bit the mask pass writes behind the
  light buffer and by the light over the whole vector; capture stage `lightz`, judged whenever `disocc` and `light` are
  captured; z4, on the console in int5m and int5 (runs 83, 84), "The light rule gated by depth" under "Still open"),
  `FSR_SLIDE=1` (with `FSR_LIGHTZ=1`: `ffx-slide.patch`, the light rule's stillness tolerant of a 5-pixel slide of the
  still light and its thresholds at least 0.35 of the contrast to correct; a vehicle's shadow slides with it; int6 / int7,
  "The light rule's slide" under "Still open"), `FSR_STILLFIELD=1` (with `FSR_EDGEFIELD=1`: `ffx-stillfield.patch`,
  the game vector field keeps a thing standing still on screen where the surface written into it came out from behind it,
  so the road from under a car is no longer drawn over the car's rim; int8, run 90; "The car's rim" under "Still open"),
  `FSR_PXLIGHT=1` (with `FSR_SEQ=fg`: `pxl_mean.comp` and `pxl_apply.comp` after the inpainting, where FSR keeps both
  samples and a light step lies between them, the blend of FSR's own two samples weighted by the frames' light along the
  whole vector, only where FSR's picture is the plain blend of the two (int10); capture stages `pxlmean`, `pxl`; int9, run 91;
  int10, run 92; "The light of the place per pixel" under "Still open"), `FSR_PXBAND=1` (with `FSR_PXLIGHT=1`: `pxl_mean_rgb` keeps
  the 4 x 4 light per colour channel too, `pxl_apply_band` acts in the band where one of FSR's samples lies off screen: where
  that sample brings wide light that stands still at its place and the road's motion does not explain, the medoid of the sample
  and both frames' own pixels by their light; the night bar below the car, run 93; int17; "At night under street lights" in
  stream-measure.md), `FSR_OVCLEAN=1` (with `FSR_HUDPREV=1
  FSR_EDGEFIELD=1 FSR_STILLFIELD=1`, not with `FSR_HOLD`, `FSR_SHADOW`, `FSR_SHADE`: LPZ's boxes in the previous frame
  on screen are no longer written, so the counter and the menu no longer flicker or tear; there is no restore of the
  pixels under them at the list's start and no second drawing at its end (`mklsfg.py`'s `PREV_OVERLAY`). `ov_mark.comp` marks the box in the
  kept HUD coverage, and FSR's HUD-aware passes and `pxl_apply_*_ov` leave it out. `light_ov`, `pxl_mean[_rgb]_ov` and
  both field passes (`ffx-ovclean.patch`) read the clean pixels saved under it; the rectangles are compiled in
  (`build.py`'s `OV_RECTS`). `check-ovclean.py --selftest` on lavapipe: every pass equal to a run without the box, and
  nothing changes without it. On the console in int18 (run 94, SDR): 28 of 28 screenshots of the counter with frame generation on show the box whole (int17g: missing in about one frame in five), the list 6.7 ms; HDR not tried; capture with the counter off and the menu closed. "The counter box
  without a restore" in stream-measure.md), `FSR_PXSPLIT=1` (with `FSR_PXBAND=1`: `pxl_apply_band` as two passes, the
  step rule at 64 VGPRs and the band rule alone, `PXL_BAND_ONLY`) and `FSR_HUDCOARSE=1` (with `FSR_SLIDE=1 FSR_HUDFALL=1`:
  `hud_coarse.comp` writes two bits a cell of 8 x 8 pixels behind the gate's bits, and `ffx-hudcoarse.patch` runs
  `fi_interpolate`'s HUD tests only where a bit is set): both leave the picture bit for bit as it was
  (`check-same.py pxsplit|hudcoarse` on lavapipe, with negative controls); on the console (perf1p against int18p, run 95,
  HDR, the same place) the list 6.35 / 7.20 ms standing / turning against 6.81 / 8.08, no failed check, the picture not
  captured there; "A cheaper list" in stream-measure.md. `FSR_PERF2=1` (with `FSR_SEQ=fg` or `of`; 2026-12-04, on the
  console in run 96): four passes on other kernels, every value they write the same, the passes, bindings and barriers as they
  were. The optical flow's search on the masked SAD instruction (`ffx-msad.patch`, `*_msad`: `v_mqsad_u32_u8`, and a
  correction where a word of the block has a zero byte), `fi_reconstruct_previous_depth` and the mask without their
  samples of the distortion field, which is LPZ's black image (`ffx-nodist.patch`, `*_nd`), and `hud_coarse`'s fetches
  issued in batches (`hud_coarse_batch`). `check-same.py msad|nodist|hcbatch` on lavapipe with negative controls (the
  search through test kernels that reduce in LDS); the correction runs on the hardware only where a frame has a zero
  luma byte, which `check-of.py` counts in a capture. On the console (run 96, HDR): of2 (`FSR_SEQ=of` with it) every stage
  equal to the model in three captures (a fast turn included), the full flow's list 2.0 ms (o1 3.5 to 3.8), no zero luma
  byte in any HDR capture (the darkest pixel reads 2), so the correction never ran there; int21mp (int20m with it and
  `FSR_PROF=1`) the list 0.5 ms cheaper than int20p's (the search 0.76 -> 0.31 ms, `hud_coarse` 0.16 -> 0.11, the `_nd`
  kernels no measurable gain), its place stages equal the PC's; "Another cheaper list" in stream-measure.md. `FSR_PERF3=1` (with `FSR_PLACE=1`; 2026-12-04,
  on the console in run 96): `pxl_place_mean[_hud]` and `pxl_place[_hud]` on their `*_fast` kernels (`pxl_place.comp`'s
  `PLACE_FAST`), every value they write the same, the passes, bindings and barriers as they were (run 96 measured the
  two at about 1.0 ms a list on foot, where the rule never acts). The block light's sums run in 128 threads at once, each
  in the old order (they ran in 16 threads, two dependent LDS reads a pixel, while seven waves waited), with the five
  fetches before the first wait. The apply returns where (1) cannot hold at any place (|v| max(rs) 1.25 <= 8; the bound
  is 1.15), fetches the four places together and tests (6) before the light reads. `check-same.py placefast` on lavapipe:
  fuzz in SDR and HDR with and without the HUD, at the bound, a followed vehicle, and int18's chain on lab drives,
  chases and on foot, every texel equal, seven negative controls caught; int20 rebuilt byte for byte. Estimated 0.35 to
  0.55 ms a list on foot; on the console (int22mp against int21mp, run 96) the apply 0.36 -> 0.10 ms standing and 0.40 -> 0.28
  turning, the mean pass only 0.69 -> 0.64 (its reads), the capture's place stages ok; int22p, int22mp and the play build
  int22 (int20 + `FSR_PERF2=1 FSR_PERF3=1`); "Cheaper place passes (FSR_PERF3=1)"
  in stream-measure.md. `FSR_PLACEGATE=1` (with `FSR_PERF3=1`; 2026-12-04, on the console in run 96, on foot):
  `pxl_place_need[_hud]` (`pxl_place.comp`'s `PLACE_NEED`, after a `vg_clear` of its bitmap, which lies in F1[0]'s memory,
  unused with `FSR_OF=lite`) runs the apply's first tests up to (6), each loosened by 1 to 4%, and marks every 16 x 16 block
  whose block light a pixel past (6) can read; `pxl_place_mean[_hud]_gate` computes only those blocks and
  `pxl_place[_hud]_gate` runs only in them. The picture is the same bit for bit, the block light outside them is not
  (`check-same.py placegate` on lavapipe: placefast's fuzz and 30 lab scenes, every picture equal and every block the apply
  reads marked; of 13 negative controls 12 caught, a missing clear at the bitmap since it only adds bits, and light4's mark
  proven redundant). On the lab's
  on-foot scenes 0 to 3% of the blocks are marked (estimated 0.5 to 0.6 ms a list saved), on its chases 2 to 7% and its
  drives 16 to 64% (at 64% about int22's cost). check-fg: stage `placeneed` (one way, by the PC-only
  `pxl_place_need_strict`, the apply's own tests as it runs them), `placemean` only in the marked
  blocks, `place` with the gated kernel, so the gate's console proof needs a drive. int23 (int22 + it) and int23mp
  (`FSR_CAP=pair,placemean,place FSR_WIN=704x344 FSR_WINY=952 FSR_PROF=1`, exactly the 220 MiB) are built. On the console
  (int23mp, run 96, HDR, about 5.5 hours, every line fresh, no failed check): the place passes 0.74 -> 0.35 ms standing and
  0.93 -> 0.55 turning (the need pass 0.23 / 0.42, about twice its estimate; the list 6.14 / 7.13 against int22mp's 6.45 /
  7.14), one capture at a turn `placeneed` ok (0 of the PC's blocks missing), `placemean` inconclusive (704 blocks, 100% by
  the rule), `place` ok; while driving it may cost from about 0.3 ms less to 0.1 ms more than int22 (16 to 64% of the
  blocks marked, not measured), so int22 stays the play build; "Only the blocks the apply reads (FSR_PLACEGATE=1)" in stream-measure.md.
  On v1.1.1 (2026-12-07, PC only, not run): int32g (v1.1.1 + it) and int32gp (+ `FSR_PROF=1`) are built. listlint's
  `placegate_check` and `--memory need` show that at 60% and at 50% only the clear, the need pass and the gated mean and apply
  touch F1[0]'s memory (the selftest 25 faults, 5 of them the gate's). `pxl_mean` overwrites the stale block light before any
  other pass reads it (`--memory 55`). `check-same.py placegate --chain v111 [--render50]` runs v1.1.1's chain, with the
  render inputs resampled to 50% for the second. On 13 lab scenes at both sizes and on fuzz with 50% cases every picture is
  equal and every block read is marked. The lab drives mark 16 to 64% at both sizes. The model, from run 96's profiles, puts
  the gate while driving between about 0.25 ms saved and 0.4 ms lost; the need pass's cost while driving is not measured. So
  it may lengthen the list. int32gp against int32p decides (passes 90 to 94 against 90 to 92); "On v1.1.1" there.
  - `FSR_LEAN=1` switches off the pixel-light and place passes at 60% and 50%. In int33p (run 106, driving),
    lean took the list from 6.85 to 5.68 ms and the game from 36.6 to 34.9 ms a frame. int34 and int34p start full with
    automatic selection based on fresh game submission intervals. `/data/lpz/fsr_lean` and `/data/lpz/fsr_full` force a
    mode until `/data/lpz/fsr_lean_auto` restores auto. The injector compares the six rebuilt FT lists and their metadata
    to the live lists, uploads all twelve NOP switches in one transfer, and reads back the headers. The flip hook finishes
    the transfer before it copies a list. Game and GPU times are reported per mode. Requires `FSR_SEQ=fg FSR_BARRIER=lean
    FSR_PXLIGHT=1 FSR_PLACE=1`. See "The automatic lean policy (int34)" in stream-measure.md for thresholds, backoff and
    host tests. int35 (99f49a54) and int35p (4ad2e0e8) are int34 and int34p with a row "GPU load" on the menu's Advanced page: Auto, Slim
    (always lean) or Full (always full), saved as `fsr_lean=auto|slim|full` in the config (nothing or another value: auto,
    said once in the log), applied by the injector's loop within a second; a trigger file wins in the same second and sets
    the row too; in auto the row says which list runs ("Auto (slim)"). Host tests `test-menu.c` with `-DFSR_LEAN`,
    `test-leaninject.c`. **int35 on the console** (run 107, 2026-12-07, HDR, 60%, the owner driving about 12 minutes): no
    failed check and no refused transfer; auto went lean at t=47 and stayed lean for 718 of 794 s while driving (six full
    trials, four failed within 2 s: at the same place lean 33.0 to 33.6 ms, full 35.3 to 37.7); the menu's Slim, Full and
    Auto each applied within a second; the GPU list 5.68 ms lean against 7.40 full; heavy stretches still miss in lean.
    The owner: "passt". int34, int34p and int35p have not run.
  `FSR_STILLLAND=1`, `2` or `3` (with `FSR_STILLFIELD=1`; 2026-12-04; int24 on the console in run 97, the owner driving):
  `ffx-stillland.patch` on top of `ffx-stillfield.patch`, against the followed vehicle's plate whose lower edge a fast turn
  draws stepped, with a block of another shade below. `FSR_STILLFIELD`'s still test looks at the target texel, where in a
  turn (the vehicle sliding by about 0.1 of the road's motion) the current frame already shows road, and its colour test
  (0.06) is absolute. The still thing is now the current frame's texel at the place the surface had in the previous frame.
  Bit 1 (`StillFieldLands`): no primary entry on a target onto which that still texel's own half vector lands, unless it is
  clearly farther. Bit 2: a relative colour test (the previous frame there more like the still thing, moved by its own
  vector, than like the surface). Kernels `fi_game_motion_vector_field_edgefield_stillfield_land<k>[_ov]` (build.py's
  `fiefsl<k>[ov]`), the same bindings. On the PC with int22's chain, one pickup, a stand-in kept image for `FSR_PREVZ=6`:
  run 90's HDR capture 7 the plate 4.00 -> 3.73 codes (lowest third 5.43 -> 4.62), capture 6 2.30 -> 2.23; run 62's drive-4
  the band at the plate's lower edge 4.57 -> 1.33, drive-1 11.39 -> 8.03, the other drives within 0.07 (drive-6 159 pixels
  changed, as many nearer as farther); the lab's chases (pixels over 24 codes, nine scenes a shape) car 105560 -> 47399,
  motorbike 50466 -> 27028, truck 274575 -> 73617, boat 111820 -> 63906, up to 230 a scene worse where the vehicle slides
  (boat-140-s6); on foot bit for bit or a few pixels (sky-r2 84). Bit 1 does most of it. int22 rebuilt byte for byte with the
  patch in; the integrated kernels equal the prototype's on lavapipe (`_ov` too, with no box); `field_variant` tells
  `_land<k>` from `_stillfield` (cells where they differ left out of `gfield_model`); listlint and its 20 faults on both
  builds. Static cost: 64 VGPRs (48), 16 waves either way, inverse throughput +17%: estimated +0.03 to 0.09 ms standing and
  +0.05 to 0.15 turning (the field pass 0.52 / 0.76 ms in int23mp). int24 (int22 + `FSR_STILLLAND=3`) and int24m
  (`FSR_CAP=pair,gfield,interp FSR_WIN=640x256 FSR_WINY=960`, 219.8 MiB; take its capture in a turn while driving, with
  `fsr_cap_norebuild`, and judge it with `LSFG_FSR_DIR=out/fsr-int24m`; not run) are built. **int24 on the console** (run
  97, HDR, the owner driving in sun, about seven minutes, eight recordings `out/keep/rec/owner-i/`): armed at t=36, no failed
  check, a clean close, the list 6.3 to 8.3 ms (ten-second means with every list fresh), the game 33.7 to 36.6 ms a frame. The owner's verdict: some ghosting, bars and
  flicker left in the shadow. The main one is a light wedge cut into the lobe of the cab's shadow beside the vehicle (about
  60% of the generated frames). It is stock FSR's blend, and int24's chain leaves about a third of what stock FSR and g1 draw
  there. The lobe is narrower along the motion than the vector, so both samples land on sunlit road and agree, and the light
  rule stands down. A cure in the light rule ("st6") was tried and dropped: it harms a fence at 0.88 of its period a frame on
  foot. int24 is **v0.3.0** (the owner, 2026-12-04). "The plate's lower edge in a turn (FSR_STILLLAND)" in
  stream-measure.md, with "On the console (run 97 ...)" and "The notch in the shadow's lobe" at its end.
  `FSR_STRADDLE=1` or `2` (with `FSR_LIGHTZ=1 FSR_SLIDE=1` on int24's kernels; 2026-12-05; int25, int26): `ffx-straddle.patch`,
  the light rule also where both samples are painted and agree but lie beyond a still shadow narrower than the vector (run
  97's notch), gated by a second bit plane the mask writes behind hud_coarse's words (the dilated depth on one plane along
  the entry's vector); 2 takes the term's moved test on the larger side, for the side mirror's shadow loop (notch3's mxa,
  only `fi_interpolate` changes); capture stage `straddle`. int25 drove in run 99 (the notch at the mirror's lobe still
  showed), int26 in run 100 (the owner: almost perfect); neither capture sibling ran. `FSR_WINX` (the capture window's left
  render column). `FSR_MVCHECK=1` (with `FSR_GATE=1`; int25v): `mv_check.comp` counts the copy's samples that are NaN, Inf
  or longer than 4000 render px (not the game's (-10000, -10000)) on every 8th texel, and `gate_copy[_cut]_mv` shows the
  current frame from 52 of 46656 (36 of 32400 at 50%); ps5-mvfg's test (arctco's PR #153), reimplemented; `fsr: mvcheck:`
  every 10 s; in run 100 never over the threshold (largest 5 of 46656, 4 of 32400). `FSR_RES_PCT=50` (int26r50): the game
  rendered at 1920 x 1080, boot3, the injector and the sequence alike; images 170.4 MiB, the cut pinned at 256 MiB, render-pixel
  thresholds not rescaled. `FSR_RES_PCT=toggle` (int27): both sequences in one payload (`restoggle.py`, each byte for byte
  its own build's), the menu's row, and the injector runs the sequence for the TAA2U patch boot3 wrote (anything else: the
  copy never arms); implies `FSR_DEPTH=hook` (at 50% FSR reads the depth the game hands its upscaler, the scan's other
  candidate there; at 60% only said; still read at the flip). Host tests `tools/fsr/test-res.c`, `listlint.py --res`. On
  the console (run 100, HDR, the owner driving): int26r50 and int27 at 50% armed at t=36, the list 5.7 to 7.3 ms; without
  PS Patch System's unlock int27 at 50% held 33.3 to 33.7 ms a game frame where int26 at 60% took 33.4 to 37.5; the menu's
  switch 50 -> 60 ran (boot3 60%, the 2304x1296 sequence, armed; a close at t=26 right after the switch left
  `fsr_copy_em_teste`, so the next start held frame generation off until `fsr_copy_auto`); the 50% depth at the flip not
  captured. The console went down twice with int27 loaded, both times while the owner streamed the picture to Moonlight
  (ProsperoSunshine on the console): at the game's logo on its first start and right after a close; the starts and
  closes without a stream ran (below, "The console went down"). "The notch, integrated", "Invalid game vectors" and "The render resolution"
  at stream-measure.md's end. `FSR_UIMOTION=1` (int28b, v1.0.0; 2026-12-05; on int26's chain: `FSR_SEQ=fg FSR_HUD=layer
  FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_LIGHT=1 FSR_STRADDLE=2 FSR_GATE=1`, with the optical flow, not with `FSR_SHADE=1`): UI the
  game anchors in the world (a marker over a shop, a vehicle's icon), which `FSR_HUD=layer` held at the current frame's
  place so that it moved at 30 Hz, moves with the world in the generated frame. The idea and the classifier are ps5-mvfg's
  UI motion (PR #163 by VibePorter, f590735), reimplemented. `tools/fsr/ui_motion.comp`, after `hud_coarse`: `ui_pack` (the
  layer's coverage B and the kept coverage A above 0.9 as bit planes at half resolution, a flag a tile at `ov_mark`'s
  marks), `ui_tiles` (every 32 x 32 display tile with UI STILL, MOVING with a motion d, UNSURE or HELD: the misfit at zero,
  STILL at 0 or within max(4, pop / 8), then five world candidates from the copy's vectors, then the PR's element motion and
  a local search; the PR's minimap box and a mark in the 3 x 3 tiles keep a tile STILL), `ui_vote` twice (an UNSURE tile
  takes a MOVING neighbour's motion where it fits within max(4, pop / 4); two rounds, deterministic) and a third time as `ui_hold`, the element's hold (a MOVING tile that a HELD one reaches
  through 8-adjacent MOVING tiles whose motions differ by at most 16 display px, within 7 tiles, is held too, so an element
  moves whole or is held whole; then the destination lists and a MOVING bit a tile behind `FSR_STRADDLE`'s plane in F2[0]),
  `fi_interpolate`'s `_uim` kernel (`ffx-uimotion.patch`: a MOVING tile's layer pixels are no longer held, FSR interpolates
  the scene there, without `FSR_LIGHT`'s and `FSR_HUDFALL`'s fills from the current pixel, which is the icon) and `ui_draw`
  after the `pxl_*` passes and before the gate (output(P) = current(P + d/2), the nearest texel, where the layer covers it).
  The hold test (the owner's rule of 2026-12-05, "rather held than wrong"): a tile that would be MOVING with d is HELD when
  its 48 x 48-texel window holds any texel of UI that d does not explain (still: in B and A at the same place and farther
  than 1 texel from A moved by d/2; unexplained: farther than 2 texels from it), in `ui_tiles` and wherever the vote adopts
  a motion; a held element is int27's picture bit for bit. `ui_motion` is a linear R32UI image of 309248 words (1.18 MiB;
  images 205.4 / 171.6 MiB at 60 / 50%, lists 2869 words); 12 counters at the copy's control area + 0x6280, `fsr: ui:`
  every 10 s (lists, lists with moving UI, then a list's tiles: with UI, moving, unsure, held, held by the hold test, ...).
  `tools/fsr/uimotion.py` models the passes bit for bit; `check-ui.py --lavapipe` (the build's kernels against it on the 34
  console captures with HUD coverages), `--fuzz` (60% and 50%), `--selftest` (`uiselftest.py`: synthetic scenes with a true
  mid frame through fichain's whole chain; 18 cases, 2 known limits, 12 of 13 faults caught, so it exits 1: `ui_draw`
  without its tile test only the model catches) and `--fg-selftest` (`check-fg.py`'s stage `ui`, `FSR_CAP=ui`, int28bm's
  window 672 x 336 render texels at the centre); `check-same.py uimotion` (screen-fixed HUD only: int27's picture bit for
  bit on 14 scenes). Known limits: a fast-fading icon tears by about 2 px for one generated frame, a long element over a
  zoom stretches by about 1 px (tiles 0.6 px apart); a marker with other UI within 32 display px (a label, a prompt, the
  minimap's edge) and the minimap's edge icons stay held as in int27. On the console (run 101, 2026-12-06, HDR, 60%, int28bp
  = int28b + `FSR_PROF=1`, the owner on foot in town): armed at t=57 (the ladder's r1 incomplete because the game made no
  upscaler calls for about a second at a load, asked again after 3 s of steady calls), no failed check, up to 96% of a
  ten-second window's lists with moving UI (314 of 327) and none without a marker in view; the six passes 0.071 ms a list
  with no moving marker and 0.112 ms at one (`check-prof.py`); the owner: "the markers look good". Not run: int28b itself,
  int28bm (stage `ui` on a console capture), anything at 50%. "Floating markers (FSR_UIMOTION=1, int28b, v1.0.0; run 101)"
  at stream-measure.md's end.
  `FSR_LPZ13=1` (int30 = int28b + it; 2026-12-06; reaches all three payloads; ported from LPZ-Framegen v1.2 to v1.3.3, upstream
  624b7f0; the GPU lists are int28b's word for word; without it the build is v1.0.0 byte for byte): (1) VI-Patch's "1080p" bytes
  at TAA2U::Update (RVA 0x62EADC0: the same two fields boot3 writes, 0.5f, then `ret`; `resseq.h`'s `fsr_taa2u_vi`) run the 50%
  sequence instead of turning frame generation off; any other foreign bytes still turn it off, with a toast naming VI-Patch's
  720p. (2) boot3 compares the third buffer's record (0xEBC6F80) and the routine's place (0x936BC00, where VI-Patch's "Gyro
  aim" XML writes 458 bytes) before it writes, and on a mismatch applies only the close and weather fixes and writes
  `/data/lpz/boot3_refused`, which the launcher reads (in the normal build too, `!defined(LPZ_FSR) || defined(FSR_LPZ13)`).
  (3) One LPZ at a time (`lpz/source/single.h`, after upstream 73edd51 and thegl0w's b2b120a): the launcher's stamp
  `/data/lpz/auto.pid` (pid, KERN_BOOTTIME, monotonic second, renewed at least every 5 s in every wait) and the injector's
  `mihawk.pid` (O_EXCL, removed at its end); a second one exits before its log and writes a line to `/data/lpz/dup.txt`. (4) Quick
  taps in LPZ's menu from the blob's `pad_or`. (5) A 120 Hz notice from the flip ring (odd multiples of 8.3 ms between shown
  flips; `hz120.h`, its own TSC calibration over 2 s), read only. (6) A read-only log of the game's second video output byte
  (0xE7BBAAC) and its buffer table (0xE3BEE20). Host tests `test-single.c`, `test-hz.c`, `test-res.c -DFSR_LPZ13`,
  `test-menu.c`. **On the console** (run 103, 2026-12-06, HDR, int30 2b463877, one session on the existing save, an agent at
  the controller): (3) a second launcher sent 11 s after the first exited ("another LPZ launcher runs (pid 109, its stamp 2 s
  old)"), the first's log untouched, a kill and an immediate send started at once, the boot time answers on the PS5; the
  injector cut from int30 and sent alone into the running session exited ("LPZ's call is in the game's hook already"), the
  session's log not rotated, `mihawk.pid` gone after the close; (4) two downward taps of 30 ms held 50 ms apart gave two steps
  (twice), two of 20 ms held 25 ms apart one, the open combination no tap; (5) "60 Hz by the shown flips" at t=11, the clock
  1596.3 MHz; (6) the byte 0, entry 2 of the table our buffer, no change in 220 s; (2) passed with clean memory. Armed at t=115
  (the game sat at "controller disconnected" until then), the list 6.5 to 6.8 ms, no failed check, a clean close. Not met: VI-Patch's
  1080p (off in the owner's PS Patch System XML), boot3's refusal (Gyro aim off), any 120 Hz output. Notes in
  `out/keep/run103/NOTES.txt`. Found there: the console kept an older VI-Patch payload's `/data/vi-patch/vipatch.txt` without a
  "120 Hz" line, which the 120 Hz toast took as VI-Patch's default (on); since then a file without that line names no option,
  and PS Patch System's own 120 Hz output (`apply_120hz_videoout` in `/data/user/patches/!_settings.xml`) is read too and
  named (`lpz_pps_120`). That rebuild (afd19838) is v1.1.0; only the toast's and the log line's text changed against the
  build that ran (2b463877).
  `FSR_PADFIX=1` or `2` (int31a / int31b = int30 + it; 2026-12-07; with `FSR_LPZ13=1`; issue #1, the menu that never
  opens on a Fat 13.60 with OnionHEN, like LPZ-Framegen's #7 and #56): 1 a read-only line `t=.. pad (...)` in mihawk.txt 20 s
  after the pad hook and every 60 s (the import slot, the hook's reads a flip, the last rc, reads the hook hid against reads
  the loop saw, the longest hold, L1+R1 / L3+R3 together, the system's top bit, the buttons seen) and upstream's second
  shortcuts (L3+R3+Right the menu, L3+R3+Left on/off, COMBOS 7 and 8, the family rule; not masked, as upstream 624b7f0); 2
  also a hold that survives single reads (`pad_or` taken and cleared at every read where `pad_seq` advanced, a 100 ms gap,
  a stall of 250 ms restarts it). `lpz/source/mihawk/padfix.h`; test-menu.c's -DFSR_PADFIX builds (27 faults injected, each
  caught). Without it int30 byte for byte. **On the console** (run 104, 2026-12-07, HDR, int31b 7b16daa5, the virtual
  controller only): one controller read 1.00 a flip, the slot ours, rc 0; both shortcuts open and close the menu (the
  longest hold seen 404 ms), 300 ms does not, both on/off shortcuts toggle; the game itself reacts to L3+R3 (a grey view
  with a person marked red); two 30 ms taps of Down gave one step in one try of four. Not met: a second controller, the
  reporter's setup. Released as the prerelease v1.1.1-test.1 for the reporter; on the reporter's Fat 13.60 (kstuff-ng, ShadowMount+,
  OnionHEN, PS Patch System) L1+R1+Right opened the menu at the first try, the controller read once a flip, the slot ours;
  their logs not read here yet. int31b is **v1.1.1** (2026-12-07). Seen, not changed: main.c's exit path writes
  `pad_orig` back into the slot without checking that it still holds LPZ's routine.
  `FSR_PLACE=1` (with `FSR_SEQ=fg`, with `FSR_HUD=layer` also
  `FSR_HUDPREV=1`; int19 is int18 plus it, built 2026-12-03, not run on the console): `pxl_place.comp` after `pxl_apply`.
  `pxl_place_mean` keeps the surface layer's light (a still vehicle's or character's own pixels left out) of the previous,
  current and generated frame per 4 x 4 and 16 x 16 block, in `pxl_mean`'s memory; `pxl_place` relights FSR's picture with
  the mean of both frames' light where content standing still on screen lies within four half vectors along the motion and
  is not nearer than the pixel (the road below a followed vehicle), FSR's samples cannot be trusted for the light, and the
  light here stands still. FSR's texture is kept, so nothing is copied. On the lab's skip-frame drives with a real truth
  the 8 x 8 low-pass error below the vehicle falls by 21 / 21 / 32% (tri-d01 / d02 / d03, d02 held out; relit everywhere
  25 to 38%), and by 22 / 10 / 16% in PQ versions of the same frames. The on-foot scenes are unchanged since the depth
  gate, added after the held-out foot-nf36 had got 16% worse without it, so the rule does not act on foot at all. The three
  drives show one vehicle, the same pickup. The dark copy of the bumper's lower edge stays (it is texture). The HUD kernels
  int19 runs equal the scored ones: the lab's `bin/lab placecheck`. In HDR both kernels read LPZ's UI word 2 (`g_hdr`) and take the PQ codes as the SDR codes of the same light (841d34d, int19h): below the vehicle -32 / -16 / -33% in the PQ versions (int19: -22 / -10 / -16%), SDR bit for bit int19's. On the console (run 96, int20p, on foot) the two passes cost about 1.0 ms a list, where the rule never acts (estimated 0.4 to 0.55); "The light of the place below the
  vehicle (FSR_PLACE=1)" in stream-measure.md. Capture stages `placemean` and `place` (`check-fg.py`; 2026-12-04, not run on the console): int20 (int18 +
  `FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1`) and int20m (`FSR_CAP=pair,placemean,place FSR_WIN=704x344 FSR_WINY=952`, the
  tallest window to the screen bottom that fits) are built; on run 62's drives through int20m's manifest both stages pass
  with the rule firing on 56k to 141k compared pixels, and injected faults fail them; "The place passes captured" there. `FSR_NFILL` (PC only so far, no `build-test.sh` define:
  `fichain.py`'s `nfill='own'|'blend'|'inpaint'` and `nramp=0|8|16`, `build.py`'s groups `filightzsnf<f>[r<r>]`,
  `fihmflightzsnf..`, `fihflightzsnf..` and `hcnf`, from `ffx-nfill.patch` and `pxl_apply.comp`'s `PXL_NFILL`; not with
  `FSR_PXSPLIT` or `FSR_HUDCOARSE`) chooses the fill of the band where neither frame is painted because one sample is off
  screen and the mask rejects the other (below a vehicle at the screen's bottom; int18's light rule and `pxl_apply_band`
  write the current frame's own pixel there): 1 own, 2 the mean of both frames' own pixels, 3 FSR's inpainting; a ramp
  mixes from the off-screen frame's edge pixel within r pixels of the edge, as far as that pixel's light matches the light
  here (unguarded it drew sunlit road into a still shadow). Inert without it (int18 rebuilt byte for byte). On run 95's
  capture 3 the ramp takes the band's top seam from 24 to 2.5 codes (floor 6.8; captures 1, 2 and 4 unchanged), at the
  price of a short smear of vertical streaks (the edge row stretched), and on thirteen synthetic chase scenes with an exact
  mid frame (three in HDR) the blend with the 16-pixel ramp is the best variant against the truth, tied with the plain blend
  where a shadow lies at the border, by small margins; not on the console. "The band where neither frame is painted: its
  fill (FSR_NFILL)" in stream-measure.md. v0.1.0 (f1) is
  `FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1 FSR_BORDER=repair FSR_OF=lite`; v0.2.0 (h10) adds
  `FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_SIL=1`; v0.3.0 (int24) adds `FSR_STILL=1 FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_LIGHTZ=1
  FSR_SLIDE=1 FSR_STILLFIELD=1 FSR_STILLLAND=3 FSR_WAIT=1 FSR_GATE=1 FSR_CUT=1 FSR_BARRIER=lean FSR_PXLIGHT=1 FSR_PREVZ=6
  FSR_PXBAND=1 FSR_OVCLEAN=1 FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 FSR_PERF2=1 FSR_PERF3=1 FSR_CAP=pair`; v0.4.0 (int27)
  adds `FSR_STRADDLE=2 FSR_MVCHECK=1 FSR_RES_PCT=toggle` (and so `FSR_DEPTH=hook`); v1.0.0 (int28b) adds `FSR_UIMOTION=1`
  (without it the build is v0.4.0 byte for byte); v1.1.0 (int30) adds `FSR_LPZ13=1` (without it, v1.0.0 byte for byte); v1.1.1 (int31b) adds `FSR_PADFIX=2` (without it, v1.1.0 byte for byte). v1.2.0 (int35, 99f49a54) adds `FSR_PLACEGATE=1 FSR_PERF4=1 FSR_LEAN=1`. v1.3.0 (fps1, 2026-12-08, run 111) is v1.2.0's defines on commit 328a3cd: the FPS counter's styles Off / Compact ("30 → 60") / Full, below the game's HUD at y=256 (issue #4; `overlay_fsr.comp`, `fps_style=` in the config). That change has no define: every FSR test build from 328a3cd on carries the new counter, so int35 and earlier FSR hashes reproduce only from 6fa3409 or before; the normal build stays 86478f3e. Every test build ends with `listlint.py`, which rebuilds
  the per-frame lists with the injector's own builder on the PC and checks packet framing, every address and every
  pass's descriptors against its kernel, and every hazard between two passes against the barriers between them
  (`--selftest`: 14 injected faults, 20 with `FSR_BARRIER=lean`). The default uses the original
  pass-through hook. Creating
  `/data/lpz/capturar` runs the sequence's capture passes for one frame and makes the injector write its linear
  images and the constant slots to `/data/lpz/fsr/`. `tools/fsr/check-of.py <folder>` (or `check-fi.py`,
  `check-luma.py`) compares them, using `out/fsr/fsr_manifest.json` of the same build; they need numpy, so run them
  in the `ps5fg-shaders` image. `check-mv.py <folder> <manifest> [--png file]` judges a `mv` or `in` capture: is it a
  vector field, and with which sign and unit. `tools/fsr/ref.py` runs any pass's SPIR-V on lavapipe (the reference
  for what the console computed; it rounds float-to-half to nearest, the console truncates). `--selftest` tests a model alone. Capture while the picture moves fast (`ps5_stick`
  with the right stick at 1), or the check says "inconclusive". The files are game frames: keep them out of the
  repo, and delete them on the console.
- Probes: `tools/recon/build.sh file.c out.elf`, inside the SDK container. Their output goes to
  `tools/recon/out/`, which is ignored.
- `tools/media/clipstat.py` reads a recording second by second (new frames a second, and whether the generated frames
  are interpolated or a mix of their neighbours; numpy, so in the `ps5fg-shaders` image; run 72's two faults were
  found with it). `tools/media/compare.py <recording> <out.mp4>` makes the README's comparison from one 60 Hz recording with frame
  generation on: left the game's own frames held twice, right every frame; it finds which frames are the game's from
  the HUD, frame by frame, and leaves a recording's repeated frames out. Tried on a synthetic clip and on one clip
  of the console's recorder. `--webp` writes the animated WebP the README shows (`assets/comparison.webp`: the owner's
  recording `p1` of v0.4.0 (int27 at 50%, run 100) while driving, in HDR from second 12, `--start 12 --dur 3 --white 70
  --slow 4 --hud 40,890,285,155`; 3.5 MiB; for v0.3.0 it was `i4` (int24, run 97) from second 2, before that `a1` of
  v0.2.0).
  Recordings are game footage: under `out/` only.
- Tests are the host programs `tools/fsr/test-*.c` (the hook routines, with a PM4 interpreter),
  `tools/fsr/check-same.py` (a cheaper kernel against the one it replaces on lavapipe, byte for byte),
  `tools/lpz/test-close.c` (the close safety; build it twice, see its header), `tools/lpz/test-ratehook.c` (the
  flip-rate routine in an execute-only mapping, its placement and its install; needs `out/ratehook_bin.h`) and
  `tools/lpz/test-menu.c` (the menu and the config, with and without `LPZ_FSR`; see its header), the check
  scripts' `--selftest` and the list lint. There is no linter.

## How LPZ works

Read `lpz/README.md` ("Building from source") first. What takes several files to see:

- **No Vulkan on the console.** Compute shaders (GLSL) are compiled on the PC to SPIR-V, then by RADV without a
  GPU to machine code for the PS5's GPU family (`RADV_FORCE_FAMILY=navi21`, wave32):
  `source/shaders/radvc.py` builds the pipeline through `libvulkan` and prints RADV's disassembly, and
  `disasm2bin.py` cuts the code words out of it (**the listing folds repeated instructions** into "then repeated N
  times": cut with the argument `repeats`, as `tools/fsr/build.py` does, or the kernel is N words short and every
  branch across the fold lands N instructions off; "The folded padding" under "Still open"). The payload carries these `.bin` files and runs them through GPU
  command lists it writes itself (`source/lsfg/mklsfg.py` generates the sequence). So every new pass, an FSR one
  included, has to go through `radvc.py` with its binding types, push-constant size and spec constants, and what
  the shader may use is what RADV emits for a bare compute pipeline.
- **Three payloads in one ELF.** `source/auto` is the resident launcher and embeds the other two. `source/boot3`
  waits for the game to start, stops the process, shrinks the game's render heap to free direct memory and adds a
  third display buffer to the game's own registration. `source/mihawk` is the injector: it finds the game's
  process, writes a small code blob (`blob.c`, flat code at a fixed address) into it and hooks the flip with it.
  `main.c` holds the menu, the settings and the command lists.
- **Inputs it already reads from the game:** final frames, and through the game's own descriptors the motion
  vectors (RG16F), depth (R32F) and a colour texture without the HUD (`source/mihawk/raw*.comp` dump them for the
  PC). `source/vg` is "Guard" and the game-vector shaders (splat, fill, compose). These are the inputs FSR
  needs, already located for this title.
- **One FidelityFX pass already runs this way:** `source/mihawk/rcas.comp` is FSR 1's RCAS sharpening, ported to
  GLSL and applied to the generated frame. It is the worked example for bringing an FSR pass over.
- Settings are in `/data/lpz/config.txt`, logs in `/data/lpz/*.txt`.
- HDR: the display buffers are then packed 10-bit (`2:10:10:10`). The third buffer is registered with the game's
  own attribute and the injector describes its images as `2_10_10_10`; shaders are unchanged, because the
  hardware converts by the descriptor's format. `hdr=0` in the config leaves the game untouched in HDR.
- The injected routine and its state live in free memory inside the game. Other game patches use the same trick,
  so the injector checks that the areas are zero or its own before writing and refuses otherwise.
- Limits: no Pro. Upstream tested firmware 13.60; this repo's changes are tested on a PS5 Slim on 13.00.

## The console

A jailbroken PS5 on the local network, driven through the `ps5` MCP server (github.com/Darkatek7/ps5-mcp, local
checkout `~/ps5-mcp`, which holds the console's address). Use its tools, not ad-hoc sockets.

- A **PS5 Slim (a base PS5) on firmware 13.00**, with PPSA38500 installed. LPZ runs on it, in SDR and HDR.
- Start with `ps5_selftest`; it changes nothing. When the console does not answer it is off or in rest mode:
  `ps5_boot` wakes it, then wait 120 s before the next call.
- Send a build with `ps5_send_payload(path, log_seconds=N)` (elfldr, port 9021). The loader reports nothing by
  itself: the kernel log (`ps5_klog(seconds=0, since_s=60)`) and the files under `/data/lpz/` are the feedback.
  LPZ is sent with the game closed and waits for it to start (`lpz/README.md`).
- Files go over FTP: `ps5_download`, `ps5_upload`, `ps5_ls`. `ps5_processes` and `ps5_kill_payload` deal with a
  payload that hangs. `ps5_screenshot` returns a 1920x1080 JPEG; inside the game in HDR it comes back
  black more often than not (12 of 16 in one run of 2026-12-01, none in others): judge the picture from captures.
- There is no debugger. Prototype on the PC, then confirm on the console. `tools/recon/peek.c` dumps ranges of the
  game's memory (read-only) when a look is needed.
- After a fresh jailbreak the virtual controller may be unassigned ("Who's using this controller?"): until that is
  answered, `ps5_stick` does not reach the game. The tools run one after another: a screenshot cannot be taken
  while a stick is held, so the moving picture is judged from captures.
- Closing the game leaves LPZ's residents (`payload.elf`, waiting in `nanslp`); kill those before sending another
  build, never the one in state 2 without a wait channel (RemoteEye). After the game closes the old launcher sends
  another boot3 (since the close safety below: once the game has been gone 10 s; before: 2 to 4 s after the close):
  list the processes again after killing and kill that one too, or it races the new build's boot3 (seen once:
  `main pool ... rc=-1` and "start refused cleanly").
- **Close safety** (2026-12-02, ported from LPZ-Framegen d79bc97, c65686d, 6ce95b6, 3336d4c and 46b5c67; all
  builds of `hdr-frame-generation`; ran in runs 79 and 80: `game closing (stat=2 flag=0x10006000): its memory is no
  longer touched`, the next start "previous session: ended normally"). Builds made on other branches before the port
  (z2, z3, z3c) lack it: the console's third fall (after run 81) came at the payload start right after closing such a
  session (z3c), as did runs 59 and 63 before the port; a hypothesis, about sixty closes without it went well. Send only
  builds that have it. The launcher sends boot3 again only after the game has been out of the
  process list for 10 s in a row (`lpz/source/auto/quiet.h`; also when it was started with the game open):
  upstream blames the old 2-second window for kernel panics on close, and it is where this console went down twice
  (runs 59 and 63, "Still open"). Before every copy into or out of the game the injector, the launcher and boot3 ask
  `sysctl(KERN_PROC_PID)` and leave a game alone once it is exiting (`P_WEXIT`, a zombie, or gone); the injector
  also pauses while the game is stopped (rest mode), boot3 and the launcher do not (boot3 stops the game itself).
  `lpz/source/gameguard.h`; host test `tools/lpz/test-close.c`. The injector logs `t=.. game closing (stat= flag=)`,
  `game stopped or suspended: paused` and `running again: resumed`, and `game: no flip since t=..` (whether rest
  mode shows as stopped on 13.00 is not known). A copy watch inside which the game stops or closes ends
  "INCOMPLETE", never FAIL. For runs: **wait at least 10 s after a close before sending a payload by hand** (the fix
  cannot cover a send into the teardown); a game started again within those 10 s runs without frame generation (a
  toast says so once it has run 10 s, never inside the teardown); a close before the mode guard passed (15 s) or before the copy is "armed and healthy" (about
  t=60) still leaves `modo_em_teste` or `fsr_copy_em_teste` (a quit and a crash both exit). The previous logs stay
  as `mihawk_prev.txt`, `auto_prev.txt` and `boot3_prev.txt`; the first line of `mihawk.txt` says whether the
  previous injector session ended its own way (its last line is then `injector: session ended (rc=..)`), so the
  FSR build's variant line is now the second line. `mihawk.txt` is on the disk every 5 s (a line every 60 loops says
  how long the longest of the last 12 flushes took: it holds the loop that ticks the menu), the launcher's lines at once, with a
  monotonic clock on the close, the 10 s wait (and the old game's state then) and boot3's launch. Not taken: 5ae9da8 (boot3 again every 10 min), because the resident boot3 here is built with
  `-DWAIT_FOREVER` and never gives up. Ported the same day, db3dd16: the texture rescans 30 s and 120 s after frame
  generation starts keep the HUD layer chosen before (reference -22, Guard's and `FSR_HUD=layer`'s) while it is still
  a candidate; with the map open the map's texture was picked.
- A capture: create `/data/lpz/capturar` first, then hold the stick about 8 s; shorter holds capture after the
  camera has stopped. The window of the HUD captures is the top right of the screen, so only the top and right
  edges are ever judged.
- **The console's recorder holds the generated frames** (run 61, HDR): a clip is VP9 in WebM, 1920x1088, 10-bit PQ,
  59.94 frames a second, under `/user/av_contents/video/NPXS40087/PPSA38500/<n>/`, and consecutive frames differ: the
  scene moves every frame, the HUD every second one. About every two seconds it repeats a frame (more often than the
  output stumbled by the log); `tools/media/compare.py` leaves those out and decides frame by frame which are the
  game's. Through the MCP: Create, Right, Cross starts a recording, Create, Cross, Circle stops it; a double press
  saves the recent gameplay instead. **While the Create menu is open the game does not call its upscaler**: those
  10-second lines are not fresh, so cut a clip's first and last seconds. Deleting a clip over FTP leaves a blank
  tile in the Media Gallery.
- **The game's code pages are execute-only.** Code put into them (LPZ's routine, the upscaler hook, the flip-rate
  routine) cannot read its own bytes: no tables, no string constants, no `.rodata` next to the code. A hook that indexed two
  three-byte tables crashed the game at its first call (`App Crash`, reason `0xa0020328`), several runs in a row;
  `tools/fsr/uphook.ld` now refuses a routine with `.rodata`. A host test with an execute-only mapping shows it.
- **LPZ's mode guard.** When the game dies within 15 s of a mode's start, `/data/lpz/modo_em_teste` stays and the
  next start falls back to mode 0 and says so in the log ("mode guard: ... falling back to mode 0"). In the FSR test
  build (since 2026-12-03) it falls back to nothing: that session runs without frame generation ("mode guard: ... no
  frame generation in this session", and a toast), and the start after it tries again. Delete the file before a test
  run, or the build under test is not what runs.
- `ps5_klog` returns only the last few hundred lines of a window: to have the lines before a crash, record
  10-second slices back to back from the launch on.

## FSR: what can be used

Checked against FidelityFX SDK **v2.4.0** (2026-10-28), its file tree and `docs/license.md`:

- **MIT, with source:** the FSR 2 and FSR 3.1 upscaler (`Kits/FidelityFX/upscalers/fsr3/`, HLSL passes in
  `internal/shaders/`) and FSR 3 frame generation, which is frame interpolation plus optical flow
  (`Kits/FidelityFX/framegeneration/fsr3/`). `docs/license.md` lists every MIT file; all others fall under a
  binary-only licence.
- **Not usable:** FSR 4 and the other ML parts ship only as signed Windows DLLs. "FSR" here means FSR 2 / 3.1.
- The SDK's host code targets DX12 and Vulkan on Windows. With LPZ's way of running shaders only the HLSL passes
  are of use; the pass order, resources and constants have to be rebuilt by hand from the SDK's C++.

What the algorithms need from the game:

- **Upscaler:** colour, depth and motion vectors at render resolution, the per-frame jitter offset, exposure (or
  auto exposure), optionally a reactive mask. Without sub-pixel jitter in the game's rendering a temporal upscaler
  gains little. Whether this game jitters, and where the offset is, is not known; ps5-mvfg found no jitter in the
  vectors.
- **Frame interpolation:** the two final frames, motion vectors and depth, and a HUD-less colour for UI handling.
  There is no optical-flow-only path in FSR's shaders: `fi_interpolate` reprojects with the game's vector field and
  mixes the flow-compensated colour in by `1 - gameSimilarity / flowSimilarity`, and only where the disocclusion
  mask (made from depth) says nothing was uncovered. With the mask as `fi_setup` clears it, the flow is ignored
  and the result is the blend of the two frames. ps5-framegen rewrote the shader for its flow-only use.

What the build shows (2026-11-30, SDK v2.4.0 with `tools/fsr/ffx-glslang.patch`: 12 lines for glslang, 3 for the
output's alpha):

- **All 28 passes compile to gfx1030 code**: frame interpolation with the game-vector path (11), optical flow
  (7) and the FSR 3.1 upscaler (10). Image atomics, LDS, quad swaps (the pyramids) and wave reductions (the
  optical-flow search) all come through RADV; no pass needs scratch memory. 25 pass every check `mklsfg.py`
  makes on a kernel and fit a pass's descriptor table. Of those, five have run (below). The other three:
  - `of_generate_scd_histogram` needs the thread-group size register (`TG_SIZE`), which the injector never sets;
  - the two `fi_compute_*inpainting_pyramid` passes have 19 bindings (13 mips), and a pass holds 16.
- The passes are built with assumptions about the game taken from ps5-mvfg's notes, not measured on this console:
  vectors and depth at render resolution, reversed depth, no jitter in the vectors (`GROUPS` in `build.py`).
- glslang 16.2.0 crashes on `const` return types followed by a swizzle and cannot pick an `ffxMax` overload for
  `(1, uint)`; that is the patch's first part. The second: the interpolation's output image has three channels in
  FSR's HLSL, so the kernel stored an undefined fourth; the output is a display buffer here, whose alpha the game
  keeps at 1, so the store writes 1.
- **Wave size.** `RADV_PERFTEST=cswave32` did not make every kernel 32 lanes wide: the search pass, the only one
  of the 28 with subgroup operations in RADV's dump (`uses_wide_subgroup_intrinsics`), came out for 64, and the
  injector starts every kernel with 32. On the console it computed garbage. `build.py` now requires 32 lanes for
  every pass
  (`RADVC_SUBGROUP_SIZE` in `lpz/source/shaders/radvc.py`), which selects FSR's own 32-lane path, and rejects a
  kernel compiled for 64. The other six optical-flow kernels are byte for byte the same with and without it.
- glslang has no `msad4`. FSR's header drops its `msad4` path unless `FFX_PREFER_WAVE64` is defined before it,
  which nothing here does, so the plain sums are compiled. Keep it that way.
- Constants are uniform buffers, not push constants: 192 bytes (interpolation), 32 (optical flow), 148 plus 16 or
  24 (upscaler). LPZ's sequence has static 48-byte slots, uploaded once; FSR's blocks go into consecutive slots,
  placed by the member offsets in the SPIR-V (`members` in each pass's json). The buffer descriptor's range has to
  cover the block: LPZ writes 48, and the kernels load through it. Little in the interpolation's block changes per
  frame (reset, frame time, and the render size if the game's resolution is dynamic); its frame counter is a
  storage buffer the GPU keeps itself. The optical flow's frame index only matters for its first five frames.

What ran on the console (2026-11-30, PS5 Slim, 13.00, HDR on, in gameplay):

- **The optical flow of `ffx_opticalflow.cpp`**, without scene change detection: `prepare_luma`, the luminance
  pyramid (SPD, six levels), and from level 6 down to 0 the search, the filter and the scaling to the next level,
  22 passes on every game frame. In two captures, one with slow and one with fast camera motion (42% and 95% of
  the 129600 blocks moving, vectors up to 116 pixels), every image equals `check-of.py`'s model in every texel:
  both pyramids, the search's and the filter's result on each level, and the final 480x270 flow field computed from
  the two luma pictures alone. The model is written from the shaders, and finds a synthetic shift on its own.
- "Previous" really is the previous frame: prepare luma on the game's previous buffer, run in the capture frame,
  equals level 0 of the pyramid kept from the frame before. The three history variants of LPZ's lists (`mode`
  5 to 7) carry that: one pyramid per variant, the one before is "previous". Each capture shows it for the
  variant it happened to hit; which ones those were is not recorded.
- So these work as LPZ's sequence builder emits them: uniform buffers in the sequence's 48-byte slots (one `cbOF`
  per pyramid level, one `cbOF_SPD`), integer images (`8_UINT`, `16_16_SINT`), LDS and barriers across the waves of
  a group (256 threads in the pyramid), wave reductions with 32 lanes, groups of 4x4x4, and FSR's habit of
  addressing texels outside an image: a fetch there gives 0, and a store there does no harm to a tiled image
  (dropped, or landing in the image's padding: not told apart, so do not try it on a linear image).
- **Two-channel images need other channel selects.** With LPZ's descriptor (X, Y, Z, W) every store of two values
  to a `16_16_SINT` image left the second channel 0. With X, Y, 0, 1 it is written. `lp_image_desc` does that for
  the `8_8` and `16_16` formats of the FSR test sequence (only `16_16_SINT` is tried). One-channel images work with
  LPZ's selects. Why the hardware behaves so is not looked up.
- GPU time of the whole per-frame list: 3.8 ms on average, 3.94 ms at most, at 30 game frames a second. The list
  is the 22 passes, one 4K copy and LPZ's overlay and menu passes; in the earlier run with prepare luma as the
  only FSR pass it was 0.5 to 0.8 ms. The passes are not timed one by one. ps5-framegen reports 2.1 to 2.5 ms for
  flow and interpolation together.
- The sequence is 82 MiB: 40 MiB for the three pyramids and the flow images, 32 MiB of captures, the rest LPZ's.
- Earlier the same day `prepare_luma` alone: with transfer function 0 all 8294400 pixels equal the PC's
  arithmetic, with the scRGB path and a white level of 160 all within 1. A buffer of zeros would also give the
  first picture, hence the second.
- What was not exercised: scene change detection (the frame index is fixed above 5 and the result image is zero,
  so FSR never sees a scene change), per-frame constants, and the colour: the passes read the HDR signal as stored
  (PQ) as if it were linear. That is fine for checking arithmetic and poor for matching: see HDR below.

What ran of the interpolation (2026-11-30, same console, HDR on, in gameplay; `FSR_SEQ=fi`):

- **`fi_setup`, `fi_optical_flow_vector_field` and `fi_interpolate`**, after the optical flow and a clear, on every
  game frame, with the interpolation writing the third display buffer: the generated frame on screen comes from
  FSR's kernel. Stand-ins for what the missing passes would supply: the zero image as game vector field and as
  inpainting pyramid, and a disocclusion mask that reads 1 (`sequence.py` says why; with FSR's own cleared mask the
  flow is not used at all).
- Three captures against `check-fi.py`'s model, each stage fed with the console's own inputs. The generated frame:
  every checkable pixel of a 1536x1024 window within one 10-bit code of the model in two captures; in the third
  all within two, and fewer than ten beyond one. That third has a fast camera turn: the flow changes the result by
  four codes or more in 246229 pixels (16%), and all of those follow the model, none the plain blend. The vector
  field: 99.8% and 99.9% of the comparable cells hold an entry the model allows (1048 and 22990 cells; the first
  capture had 87, all equal).
- "Allows", not "equals": a block's entry is cut to a 16-bit float, to integer priorities and to a cell, and a flow
  of exactly 15 or 16 pixels sits on such a cut, where the last bit of a float mean decides. In the fast capture
  91% of the cells equal what numpy computes, under the 95% that was set as the limit before the run. The test was
  replaced after that run: it gives every block both outcomes of a cut it is near. What it still tells apart, on
  that capture's inputs: its own field 99.9% accepted, another frame's field 0.01%, every vector one 16-bit step
  longer or every high priority one more 0%, every low priority one less 18%, the field moved by one cell 36%
  (in a camera turn neighbouring blocks write the same entry), by eight cells 8%.
- **`f32tof16` rounds towards zero** in the compiled kernels (`pack_half_2x16_rtz` in RADV's dump), not to the
  nearest value as numpy does. One step is 0.05% of a vector.
- **FSR's flow size would be one short with FSR's own constant**, by the arithmetic; it was not run that way. The
  shaders take the size as `int((1 / opticalFlowScale) / 8)`, and with `opticalFlowScale = 1.0f / 3840` that is
  479.99997 in exact float arithmetic. `sequence.py` passes the scale one float step smaller; the model with
  480x270 then agrees with the console.
- Slow motion leaves no entry in the field: a block's vector is a mean weighted by `pow(dot, 1.25)` of vectors in
  screen units, normalised only if the weights' sum exceeds 0.001. In the model a uniform flow needs 9 pixels
  horizontally or 5 vertically at 4K to leave one. Two captures with half the blocks moving had vectors in 3% of
  the cells.
- So these work as the sequence builder emits them: a 192-byte uniform buffer across four slots, a storage buffer
  in a constant slot (FSR's counters: zero at upload, 3134 to 6689 in the captures), `32_UINT` images written with
  image atomics, LPZ's `vg_clear` as FSR's clear job, the texture unit's bilinear filter on the display buffers,
  a display buffer as a storage image of FSR's, and a texture whose four channel selects are "one" (the mask).
  Not shown: that `fi_setup` clears its mask, and with it that an `8_8_UNORM` image (and its 256x128 block size in
  `sequence.py`) works: the capture of it is 0, as memory nobody wrote may be.
- Not looked at: the screen itself (HDR, so no screenshot; the picture was judged from the capture window), and the
  screen's edges, which lie outside the window.
- GPU time of the whole list: 6.4 to 6.7 ms on average, 6.9 ms at most (3.8 ms with the flow alone, which had a 4K
  copy in place of these passes). The game kept its 33.3 ms. The sequence is 88 MiB, 22 of them captures.
- The colour is still the stored HDR signal read as if it were sRGB (transfer function 0), in the flow and in the
  interpolation's priorities and similarity.

What the game gives (2026-11-30, same console, 60% render resolution; `FSR_SEQ=mv` and `in`, `check-mv.py`):

- **In HDR the game's motion vectors are gone at the flip.** The texture LPZ's scan picks (RG16F, 2304x1296) holds
  no vector field when the injected list runs: 66 to 75% plausible texels, values to 65504, two reads in one list
  equal in 89 to 91% of the texels. Read without the descriptor's compression, its 64 KiB blocks fit together with
  a pitch of 30 blocks, not 18: by then a 3840-wide four-byte image lives in that memory. So **LPZ's Guard and
  game-vector modes read garbage in HDR** on this console; nothing here tells whether upstream's SDR-only LPZ on
  13.60 differs. Leaving the game's motion blur on (`/data/lpz/fsr_blur`, test build only) changes nothing.
- **In SDR they are valid**: 100% plausible, 96 to 99% within half a pixel of the neighbour, two reads equal in
  every texel. The texture is then elsewhere (`0xfbbe6e0000`; in HDR `0xfba9e60000`). Tested with the console's
  HDR setting off; the game's own HDR switch is not tried.
- **The game's upscaler is hooked** in the test build, as ps5-mvfg does it (`tools/fsr/uphook.c`, a pass-through in
  slot 13 of the fallback upscaler's table, `tools/fsr/upinject.h` for the injector's side). It is called once per
  game frame and is handed one motion vector texture, always the same and the same one the scan finds (words
  equal), the depth the scan finds, and a colour of the render size in RGBA16F (`0x105c660000`: the scene before
  upscaling, so most likely without HUD; not looked at). So the scan's descriptor was never the problem; a valid
  copy in HDR has to be taken inside the frame, right after that call (ps5-mvfg's design names the same remedy; it
  is not built). The input block also gives the frame time, near (0.05 on foot, 0.15 and 0.5 in other cameras),
  far 10000 and a field of view that moves (0.46 to 0.86 rad; vertical or horizontal is not known). Two floats at
  +0x50/+0x54 are zero at rest and non-zero while the camera turns: not a jitter.
- **The vectors' convention**, measured by fetching the previous frame at `uv + v * scale` and counting how much of
  the frames' difference is left: pixels of the vector texture, pointing from the current frame to the previous
  one, `scale = (1/2304, 1/1296)` leaves 20 to 22% over whole frames with the camera moving (every other sign or
  unit 65% or more). For FSR that is `motionVectorScale = (1, 1)` in render pixels.
- **Depth** through the scan's descriptor is right in HDR and SDR: reversed, the sky exactly 0, up to about 0.03
  outdoors (0.18 seen once), the picture of the scene.
- **The SDK writes too much into read-only pages.** `kernel_proc_copyin` of ps5-payload-sdk v0.43 falls back to the
  kernel's direct map there and copies every page whole, also the last one. LPZ's 4425-byte routine at `0x936A600`
  is therefore followed by 2231 bytes of the payload's own data up to `0x936C000`, over the bytes LPZ counts as
  free and over boot3's third-buffer routine at `0x936BC00` (seen in the game's memory; the game runs on because
  that routine is only called when buffers are registered). `copyin_by_page` in
  `lpz/source/mihawk/main.c` writes page by page, in every build since 2026-11-30 (the normal build with it ran
  MihawkGen for five minutes in SDR as before); upstream still has the fault.
- **A 256 MiB cut from the game's pool works** with that fix: a 224 MiB sequence allocated, captured from behind
  128 MiB of padding, the game closed and started again (one run). A 480 MiB cut had taken the console down when the
  game was closed, in a build without the fix; which of the two did it is not known.

FSR's complete interpolation on the PC (2026-11-30; `tools/fsr/fichain.py`, `proto-fi.py <capture> <manifest> <out>`
on an `in` capture taken in SDR):

- **All ten interpolation passes and the optical flow run on lavapipe on the game's own frames, vectors and depth,
  and the result is a believable in-between frame**: where the blend shows a double image (a patterned shirt,
  foliage) it is sharp. Against frame k-1 and k each warped half-way, in moving smooth areas (82% of the picture)
  it is off by 0.3 to 0.5 of 255, the blend by 5.3; at moving edges 2.2 against 10.6. Seen: small steps along the
  character's shoulder, a thin line a few pixels inside the top and right edge while the camera turns. **The line
  is the game's own frame border**: the two outermost rows and columns of every frame are darker (by 15 to 18% and
  8 to 9%), and `fi_interpolate` samples the previous frame at p + v/2, so the border is drawn half the motion
  inside the edge (2026-12-01; first stage with it: `fi_interpolate`; FSR's constants checked against the SDK).
  `ffx-edge.patch` treats a band of two texels as outside the frame: on lavapipe the line's pixels are 2.2 off
  a border-free run in place of 10.1, and nothing more than 40 pixels from an edge changes by over one code.
- The sign and unit of the vectors decide the picture (flipped, zero or in display pixels: a million pixels and
  more change by over 4 codes). Near, far, the field of view and its axis barely do on that frame (hundreds of
  pixels), and the optical flow adds next to nothing where 98.5% of the frame is visible in both. One frame; a
  scene with more disocclusion may care.
- `fichain.py` has the SDK's host order, clears, sizes, group counts and both constant blocks with every member's
  source line; it takes a console capture of any stage in place of its own (`given=`).
- **lavapipe cannot run the optical flow's search kernel**: it reduces across a 32-lane wave and lavapipe's waves
  are 8 or 16 wide. `fichain.py` uses `check-of.py`'s numpy model for that pass (equal to the console's kernel in
  every texel of two captures). So `ref.py` is exact for integer passes except that one.
- Not there: scene change detection (its result image is zero), the HUD (the capture had none in it; FSR's UI
  handling is untested), jitter (zero).

What ran of the complete interpolation (2026-11-30, same console, SDR, in gameplay; `FSR_SEQ=fg`):

- **All of it, on every game frame**: the optical flow's 22 passes, the interpolation's ten (reconstruct and
  dilate on the game's vectors and depth through the game's own descriptors, setup, previous depth, game vector
  field, its pyramid, optical flow field, disocclusion mask, interpolation, colour pyramid, inpainting in place)
  and four clears, with the pyramids in the atlas image. The game ran on for more than five minutes at its 33.3 ms
  (20 to 24% of its frames a little late, as in the other sequences); LPZ's mode guard passed. 222 MiB, a 256 MiB cut.
- **GPU time of the whole list: 7.06 ms on average, 7.2 to 7.5 ms at most** (3015 words). The `fi` list with three
  passes took 6.4 to 6.7 ms: the seven passes more cost about half a millisecond, as expected once the game
  vector field is filled and the interpolation no longer walks the pyramid for every pixel.
- **One capture during a camera turn against `check-fg.py`**, each stage fed with the console's own inputs:
  dilated depth and vectors 100% equal, both reconstructed depths 99.997% and more, the game field's pyramid and
  the colour pyramid within the float-to-half rule in 100%, the disocclusion mask 100% equal, the interpolated
  picture within one code in 99.9998%, the inpainted output within one code in 100%; the optical flow field
  passes `check-fi.py`'s bounds (99.96%). The counters run (8526 frames since the reset) and the constants are
  the generator's.
- **`fi_game_motion_vector_field` against lavapipe: only 74% and 70% of the entries follow the rule, and that is
  lavapipe's filter, not the console.** An entry's low priority is `round(31 * ratio of two lumas)` of colours
  sampled bilinearly from the 8-bit frames; lavapipe filters in 8-bit fixed point (x then y, each rounded, the
  coordinate cut to 1/256), the console with float weights on a rounded 1/256 grid. A numpy model of the pass
  with lavapipe's filter gives lavapipe's field in 100% of the determined cells, with the console's filter and
  float-to-half truncation the console's field in 99.97% (37 of 118096 cells off, 36 of them on a rounding
  cut); each filter gives about 70% on the other's field. What that test still rejects on this capture: 3% of
  the priorities one more 95 to 97%, the field moved by a cell 36 to 38%, vectors 1% longer, near times 3 or the
  frames swapped 13 to 15% (the floor: cells empty in both). **The model's filter was chosen after the capture,
  from about twenty variants**; unfitted evidence is the optical flow field of the same capture (97% of its
  priorities with that filter, 60% with lavapipe's). `check-fg.py` accepts the stage by either test and says so.
  For the picture it hardly matters: the rest of the chain run from lavapipe's field differs from the one run
  from the console's in 0.02% of the pixels by more than 4 codes. Keep in mind for every pass that samples the
  8-bit frames: lavapipe is the coarser one.
- Screenshots (SDR, so they work): the scene looks normal standing still and right after a turn, with and without
  LPZ's fps box (which is on only one kind of frame), no blocks, holes or doubled contours. Nobody has looked at
  the moving picture.
- So these work as the sequence builder emits them: RG16F and RGBA16F storage images written by FSR's kernels,
  two-channel stores to an `8_8_UNORM` image, the counters' atomics from both pyramid passes, the third display
  buffer read as a texture and rewritten in place, and FSR's kernels reading the game's vector and depth textures.

Still open before anything useful runs:

- **HDR.** The complete interpolation needs the game's vectors, and in HDR they are gone at the flip: they have
  to be copied inside the frame, right after the upscaler call, by GPU work appended to the command buffer that
  call writes to. Measured with `FSR_HOOK=measure` (2026-11-30, SDR, in gameplay, two runs, the game unharmed;
  `tools/fsr/stream-measure.md` has the procedure and the remaining steps):
  - **The upscaler call does not run on the flip's context.** It comes once per frame on one of four threads in
    turn, each with a context of its own (`[fs:0 - 0x28]`, the same before and after the call; the same four
    addresses in both runs); the flip's is a fifth. So what the call records goes into a worker's command buffer.
    How that buffer reaches the GPU, and whether its work runs before the game's later passes reuse the vector
    texture's memory, is not measured.
  - **One call recorded: 97 dwords, no kick**, twice the same group (DMA_DATA once; then RELEASE_MEM with a
    counter, SET_UCONFIG_REG 0x342, WAIT_REG_MEM on that counter, ACQUIRE_MEM, LOAD_SH_REG_INDEX, SET_SH_REG from
    0xb900 or 0xb908, DISPATCH_DIRECT 288x162x1: the 2304x1296 picture in groups of 8). `up` moved by 0x184 bytes
    and `down` by 0x458 (the game also allocates from the top of the chunk), in a chunk of about 120 KiB; the flags
    word went from 1 to 0x8001. All four calls of that worker in one second appended 97 dwords without a kick.
  - **Checking a context from outside is racy.** The injector accepts a context when its command buffer names the
    grow routine and itself. Read from outside while the game runs, that held for one of the four workers in one
    of three tries, and in the second run not for the flip's context either (in the first it had). The routine
    reads through a context only when it is in the accepted set, so most calls went unmeasured.
  - **An insert after the call is executed, once, before the next flip's list** (`FSR_HOOK=marker`, 2026-11-30,
    SDR): three RELEASE_MEM writes (a GPU clock and a tag into the FT sequence's mark page from +0x400) appended
    at `up` right after the game's routine returned, read back by LPZ's flip list. Armed for 1 frame, 10 frames,
    then continuously: 4112 appends, the game ran on with a normal picture, no refusal counted. Of 615 markers
    inside a watch window 612 were executed exactly once and 3 fell at a window's end; none twice. In steady
    state the first flip list to hold a marker is the one of the next flip (599 of 604), 1.3 to 3.7 ms after the
    marker; right after arming a marker can come up to 200 ms and two flips ahead. The packets land at dword
    199 of the worker's chunk (102 before the call, its 97, then ours). So the worker's buffer is executed where
    it lies, in order, a few milliseconds before our list at the flip: a copy placed there runs right behind the
    upscaler's own dispatches, which read the vector texture. The checks are made after the call, on the context
    the call just used (reads from outside fail because a kick leaves a buffer closed between frames).
  **The copy runs, in SDR** (`FSR_SEQ=fg FSR_HOOK=copy`, c3, 2026-11-30; `stream-measure.md`, step 3). After the call
  the routine copies a block the injector prepared (up to 1024 dwords, no nested IB: the chunk's IB level is unknown)
  behind apply's words. The block saves the 25 compute SH registers a dispatch of LPZ's sets (and TMPRING) with
  COPY_DATA, sets them, runs rawmvf on the descriptor apply was handed into one of two copy images, waits, puts the
  registers back and tags the image. Armed in a ladder (s: save only, r: set and restore without a dispatch, c: the
  copy; 1 and 10 appends each, then a capture and continuous); any failed check sets the kill switch. The routine
  (1178 bytes) sits at 0x936B750, right behind LPZ's routine; the other variants keep 0x936B800. Host test
  `test-cphook.c` (a PM4 interpreter checks that every register is the game's again).
  - **What ran:** s1, s10, r1, r10, c1, c10 and three captures passed, the game unharmed. Every block was executed
    exactly once, 1.3 to 7 ms before the list of the next flip; after the restore all 26 registers read the game's
    values (S3 against S1: 0 different, in every append); the block takes 0.06 ms of GPU time (0.47 at most).
    `check-copy.py` on the three captures: **the early copy equals the texture read at the flip in every one of the
    2985984 texels** (the other image, a frame older, in 0 to 3%). Only one of the three had the camera moving fast
    enough to be judged a vector field.
  - **Never LOAD_SH_REG.** c2 restored with it, as LPZ restores TMPRING, and the registers came back as zeros. A
    dump of the control area (`peek.c`) showed why: the packet loads from address + 4 * register offset, not from
    the address, and it makes that address the base of the CP's register shadow, so from then on every SH register
    the game set was written into our memory (a whole image of the game's shader registers, changing while it ran).
    The game ran on with a normal picture: it sets what a dispatch needs before each one. c3 uses the game's own
    form: LOAD_SH_REG_INDEX, index 0, word 3 0x80000000, from a table of (register offset in dwords from 0xb000,
    value) pairs. **Its count is in pairs**: the game's tables go on behind the first `count` dwords with
    PGM_RSRC2 and the thread counts that S1 holds. LPZ's own TMPRING restore (`lsfg_build.h`, sequences with
    scratch) uses LOAD_SH_REG with the save's address: by the same rule it loads from 0x860 behind it and moves the
    shadow base into LPZ's mark page. Not looked at on the console; upstream has it.
  - **A chunk is the game's again after about three flips**, and the injector's log is unbuffered: c1 armed, wrote
    a log line and then began to poll, 100 ms late, read the inserted words from a reused chunk and counted a
    failure. The watch now arms itself right before its first poll, writes nothing while it polls, and reads the
    words only within one CPU flip of the append. (The marker run's "up to 200 ms right after arming" was the same
    late start, not the GPU.)
  - **Continuous arming failed c3's check by the check's own race** (280 appends: 277 once, "2 more than once", 1
    at the window's end): a slot is written again two frames later, clocks first and tag last, and a poll in
    between sees the old tag with a new clock. The two odd times in that summary are exactly two frames. With the
    rule of c4 (a second execution counts when a later poll sees it again; the window's last three appends are not
    judged) two continuous windows passed: 282 and 276 appends, each executed once.
  **FSR's passes read the copy, in SDR** (`FSR_MV=copy`, c4, 2026-12-01; `stream-measure.md`, step 4). Every append
  writes one copy image; a second image entry over the same memory describes it as linear RG16F, and
  `fi_reconstruct_and_dilate` binds that in place of the scan's texture. `/data/lpz/fsr_copy_auto` runs the ladder
  and arms the copy for good (about 100 s; it blocks the injector's loop that long). One run: the ladder and both
  watches passed, 8435 appends in all, the game unharmed, screenshots normal standing, turning and walking (one
  frame with the money display smudged: FSR's HUD handling is untested). Three captures while turning:
  `check-copy.py` finds the copy FSR read equal to the texture at the flip in every texel, taken by the same copy
  the list began after (none landed while the passes ran), and `check-fg.py` has `dilate` 100% equal and `gfield`
  99.97% by the console-filter model. So the alias descriptor reads RG16F as the game's own descriptor does.
  Given up, not built around: copy k + 1 writes the image the passes of flip k read (harmless only as long as the
  worker's words never run during LPZ's list; a capture detects it, nothing prevents it), and FSR reads stale
  vectors whenever the copy is not armed or the game does not call its upscaler (menus).
  **And in HDR** (the same payload, the console's HDR on "On When Supported", 2026-12-01, one run): the ladder and
  two continuous windows passed as in SDR (7651 appends, each executed once, the registers the game's again, the
  game unharmed, 33.4 to 35.3 ms a frame). Three captures while turning, `--hdr`: **the early copy is a vector
  field** (100% plausible, 95 to 98% within half a pixel of the neighbour, vectors to 300 pixels, the best scale
  leaving 10 to 43% of the frames' difference) **where the texture read at the flip is not** (71 to 77% plausible,
  values to 4094, equal to the copy in no texel); the copy FSR read was the one its list began after; `dilate`
  100% equal and `gfield` ok by both rules (lavapipe's filter agrees at 99.8% on the 10-bit frames). So the
  texture is valid right behind the upscaler's dispatches in HDR, as assumed. Only `dilate` and `gfield` were
  captured: the later stages, and the picture, are not judged in HDR. The owner's photos of the screen while
  turning: the money display doubled and displaced (no HUD handling), and once sky-coloured dashes over the deck
  below it (cause unknown). A screenshot inside the game worked in that run, against the rule further up.
  **The HUD is left alone** (`FSR_HUD=layer`, c5, 2026-12-01, HDR, one run; `stream-measure.md`, step 5). The
  game composes its HUD from a layer of its own (LPZ's reference -22: 3840x2160 RGBA8, valid at the flip in HDR
  too). `tools/fsr/ffx-hud.patch` gives the interpolation and the colour pyramid that layer: a pixel the layer
  covers (`max(a, r, g, b) > 0.02`) is the current frame's pixel and takes no part in the scene's interpolation
  or inpainting. FSR's own HUD-less path is not usable: the HUD-less colour the scan finds in HDR has another
  format (36). Four captures at a fast turn, `check-hud.py --hdr`: the layer is a HUD (1.7% of the window), inside
  it the generated frame equals the current one in 100.00% of the pixels, around it the ghost measure is 0.2 to
  0.6 ("HUD left alone"); the money display is single and sharp in the windows and in screenshots. The list then
  takes 7.4 to 7.9 ms. In those windows, at about 400 display pixels of motion per game frame: a thin line about
  half the motion inside the edge the picture comes in from (the same line as in the PC prototype, see there),
  short displaced fragments beside it (a piece of a wire drawn twice: most likely the owner's "dashes"), stepped
  silhouettes at depth edges. Screenshots cannot be taken while a stick is held (the tools run one after
  another), so stills right after a turn show none of it. The fragments come from the game-vector path (the same
  with the optical flow field zeroed, on a capture of the inputs at a fast turn); their cause is open.
  **Armed by itself, cleared after use** (c7c, 2026-12-01, HDR; `stream-measure.md`, steps 6 and 6b). Once LPZ's
  mode guard has passed and the upscaler has been called steadily for 3 s with the expected descriptor, the
  injector runs the ladder one stage a second and arms the copy (39 s after its start in four starts of four);
  `/data/lpz/fsr_copy_em_teste` exists from the first block until the copy has run healthy for 20 s, and a start
  that finds it does not arm. No calls (menus, loading) means waiting, never the kill switch. A `vg_clear` at the
  end of every list zeroes the copy image, so a list without a fresh copy gives FSR zero vectors; the list records
  the copy's tags at its start and at the clear, and the log counts every 10 s the lists with and without a fresh
  copy. **One run of 25 minutes** at the deck house and inside it: no failed check, every 10-second line in play
  all fresh (296 to 326 lists, 0 without), a pause menu of 25 s all "without" and fresh again by itself afterwards,
  three captures at 230 to 380 pixels a frame with the HUD left alone, the game closed and started again with the
  residents kept: mode and copy came up by themselves. List 7.5 to 7.8 ms; game 33.8 to 37.8 ms a frame, 23 to
  98% of its frames late.
  - **`FSR_EDGE=1` killed the game on the console, and the cause is found** ("The folded padding" below: its kernel
    was five words short and a forward branch skipped the instruction that completes a descriptor table's address;
    the fixed build has not been run). What was written then: Three builds with the edge kernel (c6, c6prof, c7a) died
    right after frame generation came on, two generated frames in: a GPU page fault read by the texture pipe at
    0x20000 or 0x24000 twice, a GPU hang once. c7a differs from c7b, which runs, in that kernel alone (same list,
    2277 words). On the PC nothing is wrong with it: same bindings, registers and resources as the kernel it
    replaces, no new instruction form, its one loop bounded, and the list lint passes. Not found. A small address
    that moves between runs would fit a texture with base 0 fetched at a texel offset (the scan lists a depth
    candidate with base 0 in the start-up screens), which the stock kernel would then have to skip; a guess.
    The first two crashes cost a run each because c6 changed three things at once: change one piece per build.
  - LPZ's own `payload.elf` (not the game) died with SIGSEGV at almost every launch of the game, at 0x800485090 or
    near it. It was boot3, after its last log line: it returned from `main` right after a toast, the SDK's crt then
    unloads the libraries it loaded for the payload, and a thread in one of them was still running (thread name
    "SceLibcI_Thr"; which library is inferred, not shown). Upstream has the same ending. boot3 now leaves with
    `sleep(1); _exit()`: four launches of four without the fault, boot3's exit logged as `exit_value=0`.
  **The release build** (f1, 2026-12-01, HDR; `stream-measure.md` from "The edge line by constants" on). What the
  day's builds showed, each one change against a build that ran:
  - **The edge line by constants** (`FSR_INSET=2`, c8): runs, and the line goes (the dark column in 2% and 0% of the
    rows, as in the real frame; c7c 20 to 34%). But FSR maps the game's vectors, depth and mask onto the inset rect,
    up to 2 px off: against a true mid frame (a synthetic turn, `out/score` of the day, not in the repository) 13 to
    25% more pixels off in the rest of the frame. Not used.
  - **The displaced fragments** have two causes, both stock FSR. (A) `fi_disocclusion_mask` tests the full vector
    from the interpolated position, though the field holds the half vector and `fi_interpolate` samples with it:
    in the strip from |v|/2 to |v| inside the edge, a frame is forced to "visible" (a wire drawn twice).
    `FSR_DM=1` halves the errors there on the synthetic turn (70780 to 30192 pixels off by more than 24 codes at
    400 px a frame). **A patched kernel can run**: c9 did, and where the two kernels differ the console equals the
    patched one in 100% of 5048 and 6419 texels (c9m, `check-fg.py`'s `mask_variant`). (B) Beside near silhouettes
    FSR rejects a frame when one bilinear tap of four is nearer, and inpaints: no cheap cure (near, field of view,
    dilation, no inpainting: none helps or all are worse). The stepped silhouettes are probably the same.
  - **The border repaired** (`FSR_BORDER=repair`, b1): two passes of a small kernel of ours overwrite the outer two
    rows and columns of the current and the previous game frame with the third. On the PC the chain then equals
    stock FSR on frames without the border, bit for bit. On the console the current frame's border is 0.0% darker
    than the third row in every capture (17% and 8.5% without), the line's measure is the current frame's (8/6,
    7/9, 2/1%; 27/16% without), GPU time unchanged. Only the top and right edges are in the captures. LPZ's own
    passes wrote the game's buffers before (boxcopy, overlay); new was writing their outermost texels.
  - **What the repair uncovers** is stock FSR: a step at x = W - |v|/2, where the previous frame's sample leaves the
    screen and the 50/50 blend becomes the current frame alone. It shows where the two frames disagree under the
    game's vectors; the dark line sat on the same column. No constant moves it. At a turn with a vertical part the
    band at the edge the picture LEAVES through holds blocky patches (the field there has no entry of the current
    frame), in every variant alike. A faint outline on the HUD icons' translucent ring is the current scene showing
    through HUD texels that are copied whole.
  - **A cheaper optical flow** (`FSR_OF`): the flow changes at most 6.6% of a fast turn's pixels on this game. lite
    (no level-0 search and filter) differs from full in 0.004 to 0.4% of the pixels and is equal against the true
    mid frame; off costs 3 to 8% mean error in content the game's vectors do not describe (shadows, water, smoke).
    On the console the list is 7.6 / 8.0 ms (standing / turning) with the full flow, 5.5 / 6.0 with lite, 4.3 / 4.7
    with off. The game's late frames fell standing and walking, not while turning at the deck house (about 35 ms a
    frame either way). Run 88 measured it in one session (int7, by day): with frame generation off the game turns at
    33.4 ms (17 to 24% late), with it on at 35.6 (55%); standing costs nothing. So the list does cost frames while
    turning, about 2.2 ms a frame; without the flow by day (run 87, another session) 35.3.
  - **f1's acceptance run**: four launches (armed at t=39 each time), then 30.8 minutes by the log: 174 of 184
    ten-second lines all fresh, the other ten in two pause menus, LPZ's menu and the console's control center, fresh
    again by itself each time; no failed check. List 5.4 to 6.0 ms on the deck, up to 7.1 (mean) in dense trees;
    game 33.3 to 36.3 ms a frame, 0 to 83% late (worst on a forested island). One capture at 228 px: HUD left alone,
    border repaired, line 5% / 3%. Not judged: the moving picture by eye, a left turn's HUD, the left and bottom
    edges, driving on a road.
  - **f1 in SDR** (one run of 391 s, indoors): no HDR line in the log, 8-bit captures, armed at t=39, all fresh in
    play, a pause menu recovered; the current frame's border repaired (100% equal to the third row and column), the
    HUD pixels 100% the current frame. List 5.0 to 6.1 ms, game 33.3 to 33.7 ms a frame. check-hud's ghost measure
    read "between the limits" (1.75) on a flat indoor scene whose control area is small.
  - **Open: the interpolation's flow vector field in HDR.** A capture build of f1 with `FSR_CAP=ofield` (three
    captures, the game unharmed): `flow` ok (0 odd vectors of 123415 to 128534 moving blocks: the interpolation
    reads level 1's scale output) and the constants ok, but `check-fg.py --hdr` could not judge `ofield`: with
    `FSR_CAP=ofield` alone `sequence.py`'s fallback makes `previous` a capture image, which the injector keeps
    RGBA8 in HDR, so the previous frame arrives rounded to 8 bits. With that frame widened again the field-bounds
    test reads 94, 91 and 85% (limit 99%); added noise of the rounding's size explains most of the first gap and a
    third of the last. That stage was never captured in HDR before, with any flow. Fix the fallback (a capture
    image that is not a display frame, or the 10-bit format for it) and take it again before trusting either the
    stage or the check's filter model on 10-bit frames. The released list and the list that ran 30 minutes are
    the same passes apart from the capture section.
  **After the release** (2026-12-01; `stream-measure.md` from "The HUD of the previous frame" on). The owner's first
  session with f1: many artefacts while moving, and ghosting at the HUD elements away from the top right.
  - **The folded padding.** RADV's listing prints an instruction that repeats as one line and "then repeated N
    times"; ACO pads loop headers with `s_nop` that way. `disasm2bin.py` cut only the listed words and `mklsfg.py`
    counted the same way, so such a kernel was N words short and every branch across the place lands N instructions
    off. A looped kernel of ours hung the GPU by it (an endless loop), `FSR_EDGE=1`'s crash is this (above), and
    **the released optical-flow search kernel is 10 words short** (two forward branches cross the folds; every capture
    equalled the model, so those paths did not run in them). Fixed for everything `tools/fsr/build.py` builds
    (`repeats`, and a kernel must be found byte for byte in RADV's pipeline cache); **the kernels checked in under
    `lpz/` are cut the old way** (`final`, five `conv_*`: 2 to 10 words short, with branches across) and are
    reproduced only that way: upstream's, they run, left as they are. Every FSR test build has another hash since.
    The whole search kernel then ran in an `FSR_SEQ=of` build (o1, HDR, four captures, up to 99.6% of the blocks
    moving, vectors to 346 pixels): every stage equal to the model in every texel, the list 3.5 to 3.8 ms.
  - **The HUD of the previous frame** (`FSR_HUDPREV=1`, h4s, HDR, one run). `ffx-hud.patch` decided "HUD" by the
    current frame's layer alone; the minimap's edge icons slide along its border in a turn, and where the previous
    frame had one that the current layer does not cover it was reprojected as scene (a piece of an icon beside the
    minimap in a whole-screen capture of f1). With the previous frame's coverage kept and its taps left out: 17
    whole-screen captures, the kept coverage consistent with the layer in all, the output never the previous frame's
    icon there (0.0% of 1000 to 2856 display pixels a capture), the covered regions still the current frame in
    100%, no fragment in the crops; the list 5.8 to 6.2 ms. Not caught: an element in the middle of a fade.
  - **The strip beside the HUD** (`FSR_HUDFALL=1`, h9s, HDR, one run of 660 s). With f1 and with `FSR_HUDPREV` the
    strip of scene between a screen edge and a HUD element (64 display pixels left of the minimap) is flat in a turn's
    generated frame: one frame's sample is off screen, the other's on the HUD, and FSR inpaints from nearly nothing.
    The option writes the current frame's pixel there. On the console the strip is textured (output = current in 91
    to 99% of it, seven captures), the list 5.6 to 6.1 ms. **A trade, not a cure:** the strip is a patch of the
    current frame inside an interpolated picture, with a hard step at its end and small islands of the current frame
    beside the top right icons at a fast turn, and against a true mid frame on the PC it scores worse than the flat
    fill in 12 of 14 synthetic runs. Gaps between two HUD elements (both samples on the HUD) stay flat. Which of the
    two is less visible in motion nobody has seen; h8 is the candidate without it. **The owner keeps the strip as it
    is** (2026-12-02): `FSR_HUDFALL=1` stays in the default.
  - **The menu in the first minute, an FSR 3 preset, a mode change** (m3, then the loop's log buffered; runs 59b
    and 60). The owner could not switch the fps box off: while the copy's ladder ran, LPZ's menu lost most button
    presses. The watches were not the cause: **an unbuffered log line is a write of tens of milliseconds**, and 90 of
    them a stage held the loop about 6 s. The injector's log goes through a buffered handle now (flushed once a
    loop), the menu ticks inside the watches (settings and toasts deferred until the watch ends), and 16 of 17
    open/close cycles came through during the ladder. The menu has an "FSR 3" preset and mode entry; leaving FSR
    disarms the copy first (v0.1.0 kept appending blocks into memory the mode switch had freed), and coming back
    arms it again. All behind `LPZ_FSR`. The loop's `t` counts iterations, not seconds.
  - **The contour line beside a near object** (`FSR_SIL=1`, PC only). In its narrowed form (the field entry's depth
    for the previous frame's test only) it removes the repeated outline beside the character in the PC chain on
    console captures; the first form was worse at fences that move faster than the background and must not be
    used. On the console (h10m, HDR, four captures) the mask equals the patched kernel in 100% of the 665 to 1978
    texels a capture where the two kernels differ, and the pass takes 0.33 to 0.42 ms; the picture with it has not
    been judged.
  - **The owner's session with h10** (2026-12-02, HDR, about 15 minutes with four recordings, on foot and driving;
    armed at t=38, no failed check; `out/keep/rec/owner-a/`): "very good by now". **Behind the car while driving**
    the generated frames hold a half-transparent copy of the car's rear (bumper, plate, exhaust) on the road below
    it, displaced by about half the road's motion: the road that comes out from under the car takes the previous
    frame's sample, which is the car. And the car's shadow is unsteady: its edge is doubled, half the road's
    motion apart (`a4.webm` at 30 s). Near stays 0.05 in the chase camera; the field of view is 0.90 to 0.97 there.
  - **The car's rear on the road** (`FSR_STILL=1`, g1, PC only; six SDR `in` captures while driving, run 62). Not
    `FSR_SIL` and not the constants: stock FSR and v0.1.0 have the copy as well, and the field of view or the flow
    change it by under 1% (5% on a slow capture). The mask's previous-frame test compares the road with itself: the
    reconstructed previous depth at the sample is the road scattered from below with its current depth, in front of
    the car (4.00 against 4.40 m), and the car is farther than the road's estimate, so no depth constant helps. `ffx-still.patch` rejects the previous frame where the current frame's dilated vector at the sample is
    near zero against the texel's own and the thing there is not clearly farther; display pixels below the car off by
    more than 24 codes fall from 5004 to 67828 a capture to 57 to 5561 (the oracle's floor), the on-foot captures and
    the synthetic scenes are unchanged or nearly. Left: the car's lower rim drawn as road (stock), and the shadow,
    inherent (the vectors are the road's; the flow does not change it). Builds g1m and g1 for the console
    (`out/fsrtest_g1_READY.txt`); stream-measure.md, "The car's rear on the road". **On the console** (run 64,
    g1m, HDR 40 minutes and SDR 6): the kernel runs (100% of 232 texels where it differs from the one before, on
    foot), the mask pass costs 0.03 to 0.04 ms more (0.36 / 0.46 ms), menus, a pause and a preset change recovered,
    no failed check. **The picture while driving is not judged on the console**: an agent cannot drive through the
    virtual controller (two attempts, the character killed once and arrested once); driving needs the owner.
  - **The car's shadow** (`FSR_SHADOW=1`, g2, PC only; the same six captures). The shadow stands still on screen while
    the game's vectors move, so both game samples land beside it. A decision per 16 x 16 block on the optical flow's luma
    pyramids (levels 4 and 3, log luma, a 3 x 3 vote) and, where it fires, the game sample whose luma matches the still
    content or the blend of the frames. The shadow zone's mean error falls from 16 to 110 codes (`FSR_STILL`) to 1.6
    to 8.6 (the floor 0.25). Costs: false fires on a bridge's railing posts (drive-6), beside a still character when a
    smooth background passes (synthetic h61 and nf36: a few thousand pixels more off), sh61's fence; nothing
    at the HUD layer (drive-2 with a layer over the minimap). Found on the way:
    a capture copies the inpainting mask after its second run of `fi_interpolate`, since `fi_inpainting` sets it to 1
    where it inpaints. Builds g2m
    and g2 (`out/fsrtest_g2_READY.txt`); stream-measure.md, "The car's shadow". **On the console** (run 65,
    g2i with `FSR_CAP=shadow,interp`, HDR, 26 minutes on foot): it runs (a 16-binding pass with a 768-byte table and
    a structured buffer over a raw image binding), `shadow_decide` 0.06 ms, `fi_interpolate` +0.02 to 0.03 ms, the
    decision equal to the PC's where the window lets the PC compute it, and the console's picture follows the
    decision (100% of the pixels where it matters, never the picture without). **But it fires on foot and does harm
    there**: in the gaps of a railing at a fast turn (a smudged copy of a post), on the running character's shorts
    and shirt hem (light blobs), never on a shadow (overcast; running ground motion sits at the 16-pixel gate). g2
    is not a candidate as it is. The check's `shadow` stage compared blocks whose vector taps lie outside the
    captured window (one false FAIL of eleven), and `interp` could not be judged strictly (the 8-bit `previous`).
    **g3** (run 66, HDR, 27 and 12 minutes on foot): `shadow_luma.comp` makes the previous frame's luma levels from
    the previous display buffer in every list, and the rule leaves alone what moves between the frames at the
    samples' landing points (a railing). It runs, every capture "shadow ok, interp ok" with the luma pairs equal in
    100%, and the railing's fires fall from 158 to 10 blocks (one small light patch left). **Still not a default:**
    at a fast turn it fires in large patches of plain sky beside the standing character (595 and 725 blocks, above
    the capture window, so unjudged), and `shadow_luma` costs 0.25 ms (the option 0.35 ms in all). g1 stays the
    build in the Payload Manager; g3 is for the owner to try while driving (`out/fsrtest_g3_READY.txt`).
  - **g1 itself** (run 67, HDR, 9 minutes on foot; until then only its capture sibling g1m had run): the first log
    line names `FSR_STILL=1`, lists 2459 words, the ladder passed, armed at t=42 (the save starts on a couch, the
    upscaler's calls came steadily a few seconds later), 38 of 42 ten-second lines all fresh and the others the
    arming and a pause, two captures at 240 px a frame "HUD left alone" (right and left), the list 5.3 to 6.4 ms,
    the game 33.4 to 35.2 ms a frame, a clean close.
  - **The owner's drive with g1** (run 68, 2026-12-02, HDR, in sun, about five minutes, three recordings in
    `out/keep/rec/owner-b/`, crops `out/keep/png/run68-*`): armed, every ten-second line after that fresh, the list 5.1
    to 6.9 ms, the game 33.4 to 35.1 ms a frame. His verdict: shadow and "mirroring" still broken. **In every generated
    frame the shadow right below the bumper is sunlit road**, a band about half the road's motion high whose lower edge
    has the car's outline (his mirror image), and the shadow's body lies displaced below it: with the previous sample
    rejected, the current sample alone paints it (`b2` at 10 s). **And `FSR_STILL` does not always reject:** at an
    intersection a faint copy of the plate sits below the bumper in some generated frames (`b1` at 24 s). Cause open;
    suspects are the rule's length ratio of 0.15 when the car slides a little on screen, its depth condition with a
    long vehicle, and texels whose field entry is inpainted. Two more recordings on water (`b4` a kayak, `b5` a motor
    boat at speed): the same there, pale shards in the swim platform's colour in the water below the stern and the
    dark area under the hull changing shape, in every generated frame. No capture of a water scene exists.
  - **Negatives on foot** (run 69, the `in3` build, SDR, a sunny beach, 651 s, the game unharmed): eight whole-input
    captures, each a vector field by `check-mv.py`, `out/keep/cap/run69-*`: the character standing or sitting still
    against plain sky at a fast turn (`sky-r2`, `sky-r1`, `sky-l1`: 133 to 142 texture pixels a frame, the case of
    g3's patches), a pier's railing with sky and water through the bars (`railing-1`, `-2`), a beach (`beach-1`),
    running (`run-1`), still water with a moored boat (`water-1`). No capture of a moving vessel: agents steer nothing.
  - **ps5-mvfg v0.7 has an "FSR3" generator** (arctco's PR #128, opened 2026-12-01 04:45 UTC, 72 minutes after this
    repository was created; merged the same day). Nothing points to it being taken from here and the method differs:
    seventeen hand-written GLSL passes on ps5vk (a three-level flow at 480x270, a 1280x720 vector and dual-depth
    field, one 4K resolve pass, HUD boxes with fixed coordinates), against AMD's own passes through RADV and the
    game's HUD layer here. It met the same two faults while driving and had cures a day earlier: a velocity test
    against the car's rear and a per-pixel "screen-stationary shadow hold" gated by depth continuity
    (`native/m3b3/fsr3/fi_resolve.comp`, `docs/fsr3.md` section 7). The owner: adopt what it does better. Under way:
    the hold as `FSR_HOLD` (it needs no extra pass and no luma pyramid). Also there and not here: the co-located
    vector in the field's holes where the picture leaves the screen, a scene-change histogram built on LDS (no
    `TG_SIZE`), a debug view that tints each pixel by the branch that made it. Its gates read the previous frame's
    real depth and vectors, which this chain does not keep.
  - **A per-pixel hold** (`FSR_HOLD=1`, g4 and g4b; the numbers here are the PC's, the console's are in the two
    bullets below; stream-measure.md, "A per-pixel hold"). The car's
    shadow on drive-1..6 2.61 / 7.55 / 2.82 / 2.95 / 2.22 / 1.99 (g4b; g3 1.90 / 9.18 / 6.38 / 4.93 / 2.28 / 5.89), no
    fires in the sky where g3 fires (run 69), but worse than g1 on synthetic scenes (h61 3.18 -> 3.80, beside the still
    character; g4, without the motion-compensated test, 11.44 at a moving fence). Not a default; g4b is for the owner
    to judge the shadow while driving. `FSR_STILL=2` changes nothing on the drive captures; unproven.
  - **The owner's sessions with g4** (runs 71 and 72, 2026-12-02, HDR, six recordings in `out/keep/rec/owner-c/`, read
    with `tools/media/clipstat.py`). Where the copy was armed and the game at 30, the car's shadow stands still in every
    frame (`c2` from 20 s, `c3`; his "no longer mirrored"). Two things spoilt the rest, neither of them the hold.
    **The first minute:** `c1` and `c2` up to 20 s were recorded before the copy was armed (t=41; matched by the clips' lengths against the log's fresh
    phase, the two clocks are not aligned), so FSR had zero
    vectors and every generated frame is nearly the mean of its neighbours: smeared, several copies of trees and wires
    at a turn. Known since c7c, never seen by the owner before. **The flip rate:** from t=265 on the game's submissions
    were 66.7 ms apart for good, two flips each, the flips 33.3 ms apart (`c5`, `c6`: 30 new frames a second in the
    recording). The display took two refreshes a flip, the game ran at 15, and each generated frame bridged twice the
    time: his "hands and hair look odd" on foot and "the mirror is back" while driving. Opening and closing LPZ's menu
    on the still running console brought 33.4 ms back: the rate had gone to 30 Hz behind the routine, which sets it
    only when frame generation comes on. Who set it is not known; it followed a three-second gap of upscaler calls,
    and between `c4` and `c5` the game's time of day jumps to evening (the owner: he was only driving then, no menu,
    no save, no cutscene). Also seen in `c4` (armed, 60 new frames): jagged
    edges on the swinging arm in generated frames, there with g1 as well (`b3`), milder; whether g4 adds to it the
    clips do not tell.
  - **The flip rate watched** (g1r and g4br, run 73, HDR, on foot, 8 minutes). The injector reads the ring of
    submissions once a second: 16 in a row with frame generation on, two flips each and 60 to 73 ms apart, and it
    clears `rate_mode`, so the routine's next flip calls `sceVideoOutSetFlipRate(handle, 0)` again (injector only; the
    routine in the game is unchanged, and has 7 bytes to spare before the copy's hook). `/data/lpz/fsr_rate_stuck`
    makes the faulty state on purpose. Three rounds, each the same: the state made, noticed after 2 s ("16 submissions 66.7
    ms apart"), "cured" 3 s later (33.3 to 33.6 ms), and no `flip rate:` line in five minutes of play, a pause menu
    and LPZ's menu without the trigger. The real trigger has not been met again, so the cure is shown on the made
    state only. g4br (`FSR_HOLD=1`, g4b's kernels) ran there for the first time: armed at t=36, no failed check, 41 of
    44 lines all fresh, the list 6.6 to 8.5 ms (g1 5.1 to 6.9 in run 68, other places), late frames 41 to 74% in dense
    trees at the end; two captures, the HUD not judged (the game showed none). The injector wrote `preset=4` into the
    config again when the menu closed.
  - **The game's own flip-rate calls held** (LPZ-Framegen fb46a6e; every FSR test build since 2026-12-02; installed at
    its usual place in runs 79 to 81, no call of the game's seen there). Upstream found that the game itself calls `sceVideoOutSetFlipRate(1)` in menus, cutscenes,
    missions and with subtitles: the suspected cause of run 72's 30 Hz, not shown. The game's import slot for it (GOT
    `0x400000 + 0xa3eaab8`, upstream's) points at `lpz_rate` (`lpz/source/mihawk/ratehook.c`, 112 bytes) while LPZ
    runs: with LPZ's magic, stage 5, `rate_mode` 1 and no stop asked, a request for any rate but 60 Hz is counted and
    held (returns 0), everything else goes to the system function (upstream's rule). A list rebuild stops LPZ's
    routine and clears `rate_mode`, so it asks for 60 Hz again by itself afterwards. The slot is changed only while it
    holds the system function (else retried every 10 loops) and put back at the end only while it holds ours. The
    routine has no room in LPZ's 0x1600 bytes, so `cave.h` places it in the padding 0x9369300..0x936A400 (zeros on the
    owner's console in run 76; the game's last code byte 0x93692db, another patch's routine from 0x936A400) with
    ps5-mvfg's rule (c07eb20, the idea only): VI-Patch's pieces (`src/patches.h` at a65de04, from the XML the PS Patch
    System loads) are taken whole even while they hold zeros, other bytes that are not zero with 32 bytes around them,
    our own code from an earlier start taken again. **That leaves 128 bytes, at 0x9369380** (between VI-Patch's
    "First person" at 0x93692e0, which the upstream survey's list lacks, and "Unlock hidden settings" at 0x9369400);
    other 0x40-aligned places exist only inside that gap or as 32 bytes at 0x936A200. No room: a log line, no hook, frame generation and the
    flip-rate watch as before. The whole padding is read again after the write (the SDK's whole-page fault, below). Its
    three counters sit behind `ui` in LPZ's state, `LPZ_FSR` only (+0xCE8..0xD00: no byte left before the upscaler
    hook's block). The watch (`fsr_rate_tick`) stays on (upstream's befd27f switched its own re-assert off under the
    hook); its line says when the hook was installed. Log: `flip-rate hook: 112 bytes at 0x9369380 (its usual place;
    ...), the import at 0xa7eaab8 was 0x... (the system function), rc=0, now 0x9369380: installed`, every 10 loops with
    calls `t=.. flip rate: the game called sceVideoOutSetFlipRate N times (last value v), M held at 60 Hz ...`, at the
    end `the import put back`. Host test `tools/lpz/test-ratehook.c`. Behind `LPZ_FSR`; upstream has it in every
    build.
  - **The owner's drive with g4br, and captures of the zone below the car** (runs 74 and 75, 2026-12-02, HDR;
    recordings `out/keep/rec/owner-d/d1` to `d5`, all at 60 new frames and armed). His verdict: it still mirrors.
    **Neither `FSR_STILL=1` nor the hold cures it on the console:** on a concrete bridge every generated frame holds a
    dithered copy of bumper, plate (digits legible) and exhausts below the bumper (`d5` at 9 s); at dusk a dark
    speckled patch there (`d2`); at night lane markings passing under the car break into dark fragments (`d1`). The
    dither is the hold's per-pixel decision. Then six captures while he drove (g4brm: g4br plus
    `FSR_CAP=pair,disocc,hold,interp FSR_WIN=1152x288 FSR_WINY=944`, taken with `fsr_cap_norebuild`,
    `out/keep/cap/run75-g4brm-*`): the first of that zone in HDR. `check-fg.py`: `disocc` and `hold` ok in all six
    (the gate's bits equal, 331258 to 331686 set), `interp` ok in three and FAIL in three (99.2 to 99.8% within one
    code, worst 208 to 223: not looked into). The mask rejects the previous frame in a car-shaped area over bumper and
    road below. The cure is to be built against these captures; **the owner: it has to work for every vehicle**, so
    no constant of this car.
  - **Below the vehicle on the console's captures** (`FSR_SHADE=1`, z1, PC only; run 75's six g4brm captures while
    driving, HDR, one pickup, sun). A branch map of `fi_interpolate` on the console's own inputs names three things: g4b's
    hold switches pixel by pixel between held and current-only samples (the dither); where `FSR_STILL` rejects the
    previous frame the current-only sample comes from sunlit road farther down and lands, in the field's 8 x 8 blocks,
    on the shade under the car (dark fragments, broken lane markings, g1's sunlit band); a legible copy of the plate
    is in none of the six with `FSR_STILL` (v0.2.0's mask has it). `ffx-shade.patch`: where exactly one frame is
    rejected, the frames agree at the pixel and the used sample moved, that sample's colour is scaled by the ratio of
    the frames' local means here and there; no constant of the car. In the region where the frames agree (game motion
    over 16 px), pixels more than 32 codes off the frames' mean: z1 7579 / 14047 / 6551 / 18742 / 5556 / 4610, g1
    16035 / 30340 / 13822 / 36593 / 26508 / 4639, g4b 7227 / 21983 / 3827 / 18340 / 6461 / 4577, and z1 has no dither.
    Cost on the PC's synthetic scenes: +3 to 4% mean error beside a still character (h61, sh61), **about twice the
    error at a still near fence with the background moving** (nf36: 5.57 against 2.85). Built z1 and z1m
    (`out/fsrtest_z1_READY.txt`), not run on the console. stream-measure.md, "Below the vehicle on the console's
    captures (run 75)".
  - **z1 on the console** (run 76, z1m, HDR, the owner driving in sun; six captures, recordings `out/keep/rec/owner-e/`):
    it runs and equals the PC (interp ok in five of six), and **it does not cure it**: below and beside the car every
    generated frame has a tear across the lower screen, the shadow drawn again lower down and flat rectangles (`e2` at
    9 s). Two causes, neither tied to the vehicle. **The edge the picture leaves through:** the game vector field holds
    the current frame's entries only down to where the bottom row scatters to; below, its secondary entries carry about
    the co-located half vector, 25 render pixels shorter than the primary one just above (capture 4), so both frames are
    sampled too short and a displaced, doubled strip with a seam follows. The mask rejects nothing there; every earlier
    check missed it (the window ended at render row 1232, run 75's score counted only pixels with both samples inside).
    **The car's outline:** `FSR_STILL`'s rejected region has the car's lower outline moved down by the half vector, and
    under a shadow standing still on screen the one-sided region and the blended one around it differ in light, so
    their border draws the outline (no pixel of the car copied); z1's weight is above 0.5 in 3% of that band. Next
    builds are judged on whole frames down to the screen bottom (`FSR_WINY=1008`). stream-measure.md, "z1 on the
    console, and the edge the picture leaves through (run 76)".
  - **The edge the picture leaves through** (`FSR_EDGEFIELD=1`, z2a, PC only; run 76 showed z1 does not cure `e2`). Stock
    `fi_game_motion_vector_field` leaves the band the picture leaves through (|v/2| deep) without primaries: the half
    vector jumps at row A (render rows 1179 to 1227 on runs 62 and 76) and the band is sampled with about the co-located
    vector, a tear across the road. `ffx-edgefield.patch` continues each edge pixel along its motion with its half vector
    extrapolated by the gradient, as primaries of low priority; on run 62's six drive captures the field's jump is gone
    (0 rows with over 200 jumping columns, g1 1 to 4) and the road is continuous. **Not a cure alone**: below the bumper
    the still shadow is still drawn displaced, and copied down into the band. Builds z2a, z2am (`out/fsrtest_z2a_READY.txt`);
    stream-measure.md, "The edge the picture leaves through (FSR_EDGEFIELD=1)".
  - **The light of the place** (`FSR_LIGHT=1`, z2 with `FSR_EDGEFIELD=1`, PC only). The rest of `e2`: the shadow stands
    still on screen under the road's vectors, so each game sample carries another place's light (g1: the shadow drawn
    displaced, a sunlit band with the car's outline). `light.comp` keeps both frames' light per 16 x 16 block;
    `ffx-light.patch` takes the sample whose light matches the pixel's where the light is still along the motion's path
    and the painted samples' light differs by a margin (log ratios, no constant). On run 62's six drives and run 76's HDR
    windows the shadow stays in place; the chase scene's shadow error 9.7 -> 3.2. Costs: frond pieces at a very fast turn
    (sky-r2), and the synthetic h61 / sh61 fence (moving nearly one period a frame; equal at other speeds) 3.2 -> 8.4 /
    7.8. Cost: `light` 2.09 ms in z2p (run 78), 0.17 ms since 1cec669 (z3c, run 81: the list 6.0 / 6.2 ms standing /
    turning, about g1 + 0.5). HUD untested. Builds z2, z2m, z2p
    (`out/fsrtest_z2_READY.txt`); idea after ps5-mvfg (arctco); stream-measure.md, "The light of the place (FSR_LIGHT=1)".
    **z3** (2026-12-02): z2p cost 2.1 ms in `light` alone (run 78); light.comp now one 32-thread group a block (0.167 ms,
    z3c, run 81, the list 6.0 / 6.2 ms standing / turning), fi_interpolate reads the light here and the path only where they
    can still matter (exact), the edge continuation steps one render pixel; where neither frame is painted (a sample off
    screen, the other rejected) the pixel's own where the light stands still here (drive-4's grey rectangles gone). Open:
    sky-r2's palm and h61 / sh61 (one frame painted beside an occluder, the light still by coincidence: it needs the current
    depth, no binding left), drive-3's lane dash. Builds z3, z3m (`out/fsrtest_z3_READY.txt`); stream-measure.md, "The
    cost, and the band where neither frame is painted (z3)".
  - **The combined build** (runs 77 to 81, HDR, on foot; stream-measure.md, "The combined build on the console (runs 77
    to 81)"). int1 (g1 + `FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_WAIT=1 FSR_GATE=1`, with the close safety and the flip-rate
    hook), int2 (+ `FSR_BARRIER=lean`) and z3c (the cheaper light) each ran without a failed check. The cut probe: the
    reset byte (+0x3d) set on the call of every camera cut of the game's idle camera (14 field-of-view jumps, each with
    it; once without a jump), on no other call. int3 (int2 + 1cec669) is built, not run: **the console went down right
    after its capture sibling was sent and the game launched** (the third time at a payload's start). The session closed
    just before was z3c, built from a branch without the close safety (its launcher killed before the close, its injector
    ending by itself); int1's and int2's closes, with the port, were clean.
    After the restart the logs show int3m's code never ran (the console went down at the payload's start). **int5**
    (int3 + `FSR_CUT=1 FSR_LIGHTZ=1`) and its steps int4 and int5m ran (runs 82 to 84, HDR, on foot; stream-measure.md,
    "int4, int5m and int5 on the console (runs 82 to 84)"): no failed check, every close clean, the cut lists matching
    the reset byte, both int5m captures equal to the PC at every stage, the HUD left alone at 266 and 376 px a frame, the
    list 5.8 to 6.0 ms standing and 6.8 turning. int5 was the build in the Payload Manager from 2026-12-02 to int7
    (2026-12-03, "The light rule's slide" below). Runs 80 and 81 measured no turn (the MCP's `ps5_stick` ignores
    parameter names it does not know: `right_x` and `duration_ms`, not `stick`, `x`, `duration`).
  - **The light rule's slide** (`FSR_SLIDE=1`, 2026-12-03; stream-measure.md, "The owner's drive with int5, and a slide
    of the still light"). The owner drove int5 (run 85, HDR, sun): dark bars about half the road's motion below the car and
    sunlit patches inside its shadow in many generated frames. Cause, on run 62's drives with int5's kernels: the car and
    its shadow slide a few pixels on screen between the frames (drive-4: 6.5 display px), the 16 x 16 block light at the
    shadow's edges then differs between the frames, and the light rule's path test let go wherever a sample lands near
    that edge; stock FSR painted the shadow copy or the sunlit road. `ffx-slide.patch`: each point's stillness also with
    the current light moved 5 px along either axis, and the still thresholds at least 0.35 of the contrast along the
    vector (a lane marking's edge moving through a block beside the shadow, drive-2). Light error blocks below the car
    over |ln| 0.3: drive-4 98 -> 6, drive-5 59 -> 27, drive-2 21 -> 6, drive-1 82 -> 64; synthetic scenes with a true
    mid frame: +0.23 beside a still silhouette (h61), +0.25 at a near fence (nf36), better with a still shadow at 120 px
    (sh120 4.18 -> 4.09). Tried and dropped: no path test (fences far worse), a trimmed path, an 8-px slide, the current
    frame where unsure, `FSR_NEITHER`, `FSR_PREVZ=2`'s velocity test. Left: a red ground marker standing still behind the
    car drawn twice (drive-6), frond pieces at the leaving edge of a very fast turn (sky-r2). int6 (the slide alone) ran
    on the console in run 86 (int6m: the slide kernel equals the PC's in 100% where it differs from int5's), **int7**
    (both parts, af942c4) in run 88 (int7m: where int7's and int6's kernels differ the console equals int7's in 98.5 to
    100%, int6's in 0%; `check-fg.py` with `FSR_VARIANT_DIR`, since the two builds' logs and manifests are the same).
    Shown on SDR captures of one vehicle; in HDR the relative thresholds act only at the hardest shadow edges (the block
    light's contrast in PQ codes is about 0.7 of SDR's). **int7 is the build in the Payload Manager** (from 2026-12-03).
  - **The car's rim** (`FSR_STILLFIELD=1`, int8, 2026-12-03, PC only; stream-measure.md, "Vehicles with a true mid frame,
    and the car's rim"). A chase scene with an exact mid frame (`out/keep/run89/tpv.py`: car, motorbike, truck and a hull,
    three motions, three slides, 36 scenes) puts int7 ahead of int5 and g1 for every shape, and shows most of what is left
    inside the vehicle: its bottom, half the road's motion high, drawn as road (fi_game_motion_vector_field scatters the
    road from under the car half way into its outline with its current depth, nearer than the car's rear). The patch
    writes no primary where the current frame shows a thing standing still and not clearly farther, if the written
    surface came out from behind it (the previous frame's colour at its vector differs). The whole frame better in all 36
    scenes (pixels over 24 codes: car 24074 -> 12370, motorbike 11134 -> 8838, truck 43950 -> 34590, hull 34414 -> 15176;
    with a sideways slide the area beside the vehicle up to 298 pixels worse), equal with the
    vehicle nearer than the road, a pole passing in front of the character not cut, the on-foot scenes and captures equal;
    on run 62's drive-4 the plate's lower half and the bumper's edge are whole again. In HDR (runs 75 and 76's drive
    captures, the field kernel run on the PC) it fires in ten of twelve, on the exhausts, the bumper's and plate's lower
    edge, keeping the car's half vector (0.4 to 3.6 render px) where the road's (50 to 93) was. `check-fg.py`'s
    `field_variant` tells the two field kernels apart on such a capture (the consoles of runs 75 and 76: 100% the kernel
    without the rule). int8m ran in run 90 (the owner driving: still not fixed in his eyes, worst in turns). Left: a lane dash broken at the shadow's lower edge (block light cannot tell moving
    paint from standing light), the band below the vehicle and the shadow's lower edge, the rim in a turn where the vehicle
    slides on screen faster than 0.15 of the road (the rule off; in run 76's capture 5 the car was nearer than the road
    behind it and stock FSR kept its rim; a form for turns and FSR_STILL=2 were tried on turn scenes and dropped,
    stream-measure.md "In a turn"), and a line about a pixel wide along the flank a vehicle slides away from (the
    synthetic sideways slide's only loss).
  - **The light of the place per pixel** (`FSR_PXLIGHT=1`, int9, 2026-12-03; stream-measure.md, "The light of the place
    per pixel (FSR_PXLIGHT=1, int9)"). What int8 leaves: FSR keeps both samples and they lie on either side of a shadow's
    edge that stands or slides with the vehicle, so the blend draws the edge twice. `pxl_apply` measures the light step
    between FSR's two samples (4 x 4 means of both frames, `pxl_mean`) and, along the whole vector, on which side of it
    the pixel is (the same ground point now and one vector before, so its albedo cancels), and blends FSR's own two
    samples by that; no colour from another place, so nothing can be mirrored. On the PC's chase scenes with a true mid
    frame the pixels more than 8 codes off fall by a third to a half (car in a turn 46610 -> 22986, truck 36486 -> 2326),
    the on-foot scenes equal (sh61 better). On the console (run 91, int9m, HDR, on foot): both kernels equal the PC in
    three captures, 1.5 to 2% of the window changed at the character's silhouette, the list 6.8 to 7.1 ms at the deck.
    **int9 misfires at night in HDR** (run 90's captures, the rule on the PC): the plate lamp's glow below the bumper is
    a smooth gradient, and the single-step model brightened a band there. **int10** (ee6947b) mixes the rule in only where
    FSR's picture is the plain blend of its two samples, so it never overrules FSR's own rules: at night single scattered
    pixels left (capture 3: 1253 -> 70 made off), the chase scenes still better than int8 (car 14247 -> 6432, truck 36486 ->
    14412, the turn 46610 -> 30284), on foot equal. int10m ran in run 92 (HDR, on foot: every stage ok, the console ran
    the guarded kernel, the list 6.8 ms). Not judged while driving yet. stream-measure.md, "At night in HDR, and the
    plain-blend guard (int10, runs 91 and 92)". int10 and int10m are built (`out/lpz_framegen_fsrtest_int10.elf`,
    `..._int10m.elf`). **int11** (88775c9): `pxl_mean` with a compile-time block, the list 6.76 -> 6.2 ms (it took 0.64 to
    0.73 ms; per pass with `FSR_PROF=1` in int10mp, run 92: `fi_interpolate` 2.1 / 2.7 ms standing / turning, the list
    7.0 / 8.0). **int12** (21591e4): the guards by what FSR's picture is (a close single-step fit, FSR's picture on its
    samples' segment, never pulled from a sample FSR took on the rule's own side): turn 30284 -> 25202, truck 14412 ->
    10583 pixels over 8 codes, on foot equal or better, the night band still gone; int12m ran in run 92 (on foot, the
    kernel equal to the PC's). stream-measure.md, "The guards by what FSR's picture is (int12, run 92)".
  - **The previous frame's own vector at the sample** (`FSR_PREVZ=4`, `5`, `6`; int14, int15, int16, 2026-12-03; stream-measure.md, "The previous frame's own vector at the sample"). Capture 7's fragment in a turn (the previous sample on the car's previous footprint, road now) wants the previous frame rejected there; the kept image (`FSR_PREVZ=1`) has the previous frame's vector at the sample. int15 (`5`) removes it on the PC but on the console (run 93) rejects plain ground wherever the camera's turn rate changes between two frames (5.6% of a window at a fast turn; 46.5% of the moving screen in run 70's capture after a rebuild, 70.6% at a pulsed stick). **int16** (`6`) also needs a jump in the kept field between the texel's own place and the landing, bound 0.35 (chosen after seeing the one-surface ratios of the real captures, p99.9 0.25 to 0.45, against the cure's 0.67 to 1.08): on the console (run 93, int16m, on foot) 20 to 58 texels a window more than int12 (0.01 to 0.04%, on depth edges), the kernel equal to the PC's, the list 6.4 to 6.7 ms; on the PC's turn scenes equal to int12 with the vehicle nearer and better with it farther and sliding. Whether it removes the fragment while driving needs the owner: the stand-in kept image of capture 7 has holes outside the window.
  - **The light rule gated by depth** (`FSR_LIGHTZ=1`, z4, 2026-12-02, PC only; stream-measure.md, "The light rule gated
    by depth (FSR_LIGHTZ=1, z4)"). z3's open case: one frame rejected beside an occluder, the light here still by
    coincidence, and the rule paints the occluder. fi_disocclusion_mask writes one bit per render texel (the current depth
    within log ratios -0.25 / +0.5 of the depth the field entry's priority encodes) behind light.comp's words in the same
    buffer (no binding more); fi_interpolate keeps the rule out where the bit is clear, and where the light is the same over
    the whole vector on both sides (one side where the mask keeps one frame and the other side lands on another motion). On
    the PC: the drives keep z3's cure (96.6 to 99.8% of its change, the bottom 400 rows equal to z3's, no seam), run 76's
    windows within 33 pixels of z3; sky-r2's changed pixels 59632 -> 17607 (frond pieces fewer, not gone), h61 / sh61
    8.40 / 7.88 -> 3.66 / 3.79 (g1 3.18 / 3.29; sh61's shadow 6.91, g1 7.51), but the strip beside the still character
    stays (15.7 against g1's 5.6); drive-3's lane dash as z3. Chosen after seeing these scenes (the fence at 25 / 40 / 90 px
    held out); the wider depth bounds keep the chase's shadow cure to 400 px a frame and most of it at 700, where -0.15 /
    +0.25 lost it at 400. Cost on the console about 0.07 ms (int5 against int4 turning, runs 82 and 84). Builds z4 (int3 +
    `FSR_LIGHTZ=1`) and z4m (`out/fsrtest_z4_READY.txt`); its kernels ran in int5m and int5 (runs 83, 84: the depth bits
    and the picture equal to the PC's in two captures; the picture while driving not judged yet).
  - **The capture of `previous` in HDR is fixed** (run 66): a capture without a frame item no longer makes the
    previous display frame capture image 0, which the injector keeps RGBA8. With it `interp` was judged strictly in
    HDR for the first time: equal in 99.40 to 99.65% of the window's pixels, within one code in 99.95 to 100%
    (seven captures). `ofield` in HDR ("Open: the interpolation's flow vector field in HDR" above) can be taken
    again the same way; it has not been.
  - **Found: the stale pairing is the capture's own** (d1, 2026-12-02; stream-measure.md, "Which frames the history
    variants pair (d1)"). Every capture rebuilds the lists, and `pipe_publish` sets `hist` to 0: in all 21 captures of
    runs 65 and 66 the capture list was the first list after that reset (the copy it read was appended at hist 0), so
    variant 0 paired its frame with the pyramid 1 + (hist % 3) lists old; the predicted age fits every capture whose
    flow can be judged. Outside a rebuild (every capture, the copy's arming, a texture change) the CPU's records show
    every list in turn. d1 (`FSR_CAP=pair`, `pair_stamp.comp`, `check-pair.py`) stamps the GPU's side.
    **Confirmed on the console** (run 70, HDR, on foot, d1 490 s and p1 274 s, no crash): of 17179 and 9969 lists
    stamped on the GPU all but 3 and 2 read a previous pyramid one list old, and each of those five is the third
    list after a rebuild line (the copy's arming, a capture), its age 1 + hist % 3. Eight captures of d1: with the
    rebuild two of four paired wrongly, as their `hist` predicts; without it (`/data/lpz/fsr_cap_norebuild`) and with
    the rebuild keeping `hist` (`/data/lpz/fsr_keep_hist`, tried where `hist` would have predicted a wrong pairing)
    all four right. So the released builds' flow pairs right in play, one list after each rebuild aside, and a
    capture of anything that reads a history variant has to be taken with one of the two files (only in builds with
    `FSR_CAP=pair`'s injector code so far).
  - **The previous frame's depth and vectors kept** (`FSR_PREVZ=1`, p1, run 70): it runs (lists 2831 words, armed at
    t=36, the list 5.7 to 6.4 ms, 218.7 of 220 MiB of images; nothing of FSR's reads the kept image yet). **It holds
    the previous frame**, shown on the PC for three of the six captures (the two fast turns and the moderate one, each
    kept image once): the first `check-prevz.py` allowed 3% of depth change, and a camera turn changes a point's view
    depth by its distance from the centre (it read "NOT" everywhere). The repaired check carries C back 0 to 3 frames
    with the depth scaled by |ray(q)| / |ray(p)| (a turn keeps distances; f from C's vectors' homography, a field of
    view of 0.92 to 0.95 rad) and finds age 1 at 82, 84 and 70% against 20 to 45% for every other age (nearest depth; the
    vectors agree with the same steady motion in 88 to 93%); the depth edges match the previous display buffer's luma
    as well. The capture taken with the rebuild (age 3 by the stamp)
    reads NOT (its luma ordering consistent, by a small lead); standing and walking are undecided (every age agrees alike).
    Its selftest renders a 3D scene (turns, a walker, standing, ages 0 and 2, an accelerating turn, zeros). Undecided
    reads FAIL in `check-fg.py`. Not shown: a translating camera (driving). stream-measure.md, "What the kept image is
    (run 70, the repaired check)".
  - **v0.2.0 in SDR** (run 63, h10, two sessions of about 5 minutes): no HDR line, the ladder passed twice, armed
    at t=36, every line in play fresh, the list 5.6 to 6.1 ms, the game 33.3 to 34.0 ms a frame; three captures at a
    fast turn "HUD left alone", the border repaired; screenshots normal. The owner's "the ground mirrors completely"
    (seen in SDR with a capture-only build, so without frame generation): the only mirror-like ground found is the
    varnished floor inside the house, the same with frame generation off, so the game's; no road was reached, and
    `graficos_nativos` 0 against 1 was not comparable (other place and view). The injector writes `preset=4` into
    the config when a setting changes; it reads that as the FSR preset.
  - **The console went down twice at a payload's start** and the cause is not known: in run 59 while a build was
    being sent (the game closed), and in run 63 right after `ps5_close` of the second session, where the last
    kernel-log lines are the ones every payload start prints (`EXEC ... NPXS40112`, elfldr's `recv`): most likely
    the old launcher sending boot3 again. No panic line, no core dump. About sixty other closes and sends went
    well. Until it is understood: as few closes of the game a run as possible. Upstream's cure for that window, the
    launcher's 10-second wait, is in every build since 2026-12-02 ("Close safety" under "The console"). **It does
    not cure it:** the console went down a fourth time after run 93's int17m session (2026-12-03), the first fall
    with the close safety in the session closed and in the launcher. The game was closed, the injector ended
    cleanly (`exit_value=0`), nothing was sent by hand; the kernel log's last lines are ShellCore's memory table
    (the launcher, two `payload.elf`, the jailbreak's own residents) and `EXEC /system/vsh/app/NPXS40112/eboot.bin`:
    most likely the launcher's boot3 after its 10-second wait. The wake chain (`ps5_boot`) did not bring the console
    back; it needed a restart by hand and a new jailbreak. Common to all four falls: a payload started within
    seconds to a minute of a game close, by the launcher (runs 63 and 93) or by hand (run 59, and run 81 with the
    launcher killed before the close), so killing the launcher first does not avoid it either. Not known: whether
    the payload, the jailbreak's other residents (several stay loaded) or the system's own teardown is the part
    that fails. Still: as few closes a run as possible, and a session's last close followed by no payload. Since int18 the FSR
    build's launcher also waits until the old pid is gone from the kernel (ESRCH), then 5 s more, at most 120 s, and logs
    whether the old game was "exiting" or "gone" (`lpz/source/auto/gone.h`; not met on the console yet). Run 94 closed
    int17g with its launcher killed first and sent int18 by hand about 90 s after the close: no fall. **A fall of
    another kind** (run 100, 2026-12-05, int27): sent to a freshly restarted console with no game closed before, it went
    down at the game's logo on the first start, after boot3 had finished and the injector had been spawned; nothing of
    the injector reached the disk (`out/keep/run100/crash-int27/README.txt`). Cause not known; the owner's picture was being
    streamed to Moonlight (ProsperoSunshine on the console) at the time. The second start ran. Later that day the console
    went down again right after a game close, with the stream running again; the starts and closes without a stream ran,
    and the owner puts both falls down to the stream (a correlation; no log survived either).
- **GPU time in heavier scenes.** In the marker run's scene (night, a house with a deck, cutscene cameras) the
  game no longer held 33.3 ms with the `fg` list's 7 ms: 34 to 37 ms on average and 43 to 90% of its frames late,
  from before the first marker was armed. The c4 run at the same house by day: 33.3 ms and 0 to 3% late before
  frame generation came on, then 34 to 37 ms and 36 to 87% late, again from before the copy was armed (the copy
  itself is 0.06 ms). In the daytime scene of the earlier runs it held 33.3 to 33.5 ms. The
  list has to get cheaper, or adapt. Even the capture-only `in` list of 0.5 ms had 8 to 28% late frames there.
  **Per pass** (`FSR_PROF=1`, c7c, HDR, five profiles of about 200 lists; the clocks add nothing measurable):
  the list is 8.1 ms turning fast on the deck, 7.7 standing, 7.0 in the pause menu. Optical flow 3.3 to 3.5 ms,
  of that the search on level 0 alone 2.0 to 2.1 and on level 1 0.53 (the other 20 passes 0.8 together).
  Interpolation 3.2 to 4.5 ms: `fi_interpolate` 1.5 (menu) to 2.1, the game vector field 0.46 to 0.63, the
  disocclusion mask 0.23 to 0.42, inpainting 0.12 to 0.41, the others under 0.25 each. Clears 0.23, LPZ's
  overlay 0.09. So the first cuts to try are the flow's finest level (2 ms; the field would be 240x135) and
  `fi_interpolate`.
- **Per-frame constants.** Near and the field of view change with the camera and would have to come from the
  upscaler hook per frame; the sequence uses fixed values (on foot). The render size was 2304x1296 in every
  capture; LPZ's Guard treats it as changing per frame (`vg_ext` measures the drawn area).
- **Never a frame interpolated without the game's vectors** (`FSR_WAIT=1 FSR_GATE=1` on g1's defines, "gate",
  2026-12-02; ran in runs 79 and 80: frame generation on at t=36, the gate showing the current frame on every list
  of a pause menu without a fresh copy). Until the copy is armed (about 40 s from every
  start: run 72's `c1`, `c2`) and in every list without a fresh copy (menus, loading, any frame without an upscaler
  call) FSR's passes read the cleared copy image, zero vectors, and the generated frame is nearly the mean of its
  neighbours. `FSR_WAIT=1` (`tools/fsr/gateinject.h`, the injector only): `apply_live` keeps `fg_on` at 0 while the
  FSR sequence runs and the copy is not ARMED or HEALTHY (before the first tick, waiting, the ladder, after a mode
  change back, and for good when the arming is off or the upscaler hook is not installed), so the routine runs the
  "game only" list at 30 Hz; once a second
  the injector applies a change of the copy's state (`fsr: wait:` lines, a toast). The ladder passes without FSR's
  list: its verdict rests on what the blocks write (tags, clocks, registers, words); the flip lists' records feed only
  log lines (host test: the whole ladder on "game only" lists). So the FSR list first runs after LPZ's mode guard is
  gone, and `fsr_copy_em_teste` is its only crash guard. That file stays when the game is closed before the copy has
  run healthy for 20 s (about t=60; a quit looks like a crash to the injector), and the next start then keeps frame
  generation off for its whole session (a toast says so) until `/data/lpz/fsr_copy_auto`. A capture is not served while
  held (the "game only" list has no capture section). The first FSR list after the hold reads a luma pyramid and a kept
  HUD coverage no list of this session has written: a frame or two of cold history at the "ON" toast. `FSR_GATE=1` (`tools/fsr/gate_copy.comp`, one pass right after the inpainting, before the
  capture section and the clear): the injector's fresh rule on the GPU, and without a fresh copy the generated frame is
  the current one, bit for bit; it counts its lists at `ctl + FSR_CP_GATE` (`fsr: gate:` every 10 s, next to `fsr:
  copy: ... without`). `check-gate.py --selftest` (lavapipe: 20 cases at two sizes in RGBA8 and 2:10:10:10 on `gate_copy` and
  `gate_copy_cut`, 160 runs; 11 of the cases are `FSR_CUT`'s). 46 words more in a list,
  no image; its GPU time is not measured (estimated a few microseconds with a fresh copy, a 4K copy without).
  **Camera cuts** have a fresh copy, so `FSR_GATE=1` alone lets FSR interpolate across them (a one-frame flash). It
  also logs, read-only, the calls whose input block has byte +0x3d set (the game's reset, by ps5-mvfg's reading) and
  the field of view's (+0x48) jumps over 0.05 rad (`fsr: cut:`, from the routine's published input block, 100 reads a
  second); in runs 79 and 80 the byte was set on the call of every cut (14 jumps) and on no other call but one.
  **`FSR_CUT=1`** (int4, 2026-12-02, PC only; stream-measure.md, "Camera cuts (`FSR_CUT=1`, int4)"): the copy routine
  stores the published input qword +0x38 (`fsr_pub.in[7]`, the copy `fsr_apply` made for this call) in its append record
  (`fsr_cp_rec.pad[0]`, an `sfence`, then n), 14 bytes: the routine is 1192 of its 1200 bytes, to 0x936BBF8 (reading the
  input itself again does not fit: 1218). The gate's kernel `gate_copy_cut` (`gate_copy.comp` with `GATE_CUT`) finds
  the newest copy's n as the fresh rule does and shows the current frame, bit for bit, where record n % 32 holds that n
  and byte 5 of its `pad[0]` is set; it counts those lists at `FSR_CP_GATE + 8` (`fsr: gate: ... K at a camera cut`,
  next to the probe's count). The record is complete before the routine returns to the game, so before the game can hand
  its buffer to the GPU and before the copy's tag; a record not seen reads as no cut. Not without `FSR_GATE=1`; without
  `FSR_CUT` a build is byte for byte what it was (int3 rebuilt). Not shown: anything on the console; the routine reads
  the shared published input (another worker's call during apply would hand over its byte; not seen); FSR's own reset is
  not set at the cut (its passes still run there, so the next list's history is the new view's).
- **Scene change detection.** Its histogram pass needs `TG_SIZE`, and it needs `32_UINT` images, atomics and a
  clear. Without it the interpolation gets no reset on a cut (`FSR_CUT=1` shows the current frame at the game's own
  camera cuts instead, above).
- **Image formats.** `mklsfg.py` knows four (RGBA8, R8, RGBA16F, R32F); `sequence.py` adds `8_UINT`,
  `16_16_SINT`, `32_UINT` and (unproven) `8_8_UNORM`, tiled and linear. FSR also needs RG16F. The numbers are the hardware's, from
  Mesa's `gfx10-rsrc.json`: 8_UINT 5, 8_8 14, 32_UINT 20, 32_FLOAT 22, 16_16_SINT 28, 16_16_FLOAT 29,
  2_10_10_10 50, 8_8_8_8 56, 16_16_16_16_FLOAT 71. A new texel size needs an entry in `BLK`.
- **Mip chains and 19 bindings.** `IMG` has no mips, and the interpolation and the disocclusion mask load
  `r_inpainting_pyramid` at up to 11 levels; the two pyramid passes bind 13 levels one by one, and a pass holds 16.
  **Answered on the PC, not run on the console:** `tools/fsr/ffx-atlas.patch` (group `fia` of `build.py`) keeps the
  whole pyramid in one mip-less RGBA16F image (2880x1080 at 4K: level 0 at the origin, the others stacked at
  x = 1920; the shaders derive the layout from the display size in the constants). The two pyramid passes then have
  7 bindings, and they and the four readers (`..._atlas`) pass every check on a kernel. `check-atlas.py` shows on
  lavapipe that every level equals the real mip chain bit for bit and that the readers give the same output.
- **Memory.** A rough sum by hand from the SDK's resource tables at 3840x2160 output and 2304x1296 render,
  to be scripted before anyone relies on it: about 165 MiB for interpolation plus optical flow (six render-size 32-bit targets, an RGBA16F half-size pyramid, a 4K draft,
  two luma pyramids). The MihawkGen + Guard sequence is 94 MiB inside a 128 MiB cut from the game's main pool
  (`POOL_CUT` in `lpz/source/boot3/main.c`). That pool is 6236 MiB and ps5-mvfg cut 1 GiB from it without
  harm; 256 MiB is tried (above). `tools/fsr/build-test.sh` writes the cut the sequence needs into
  `out/fsr/fsr_pool.h` (`FSR_POOL_CUT`, test build only). The upscaler's targets are not summed yet.
- **GPU time.** ps5-framegen reports 2.1 to 2.5 ms for flow and its own interpolation together; the list here
  takes 7 to 8 ms with the full flow, 5.4 to 6.0 with `FSR_OF=lite` (the release build), 4.3 to 4.7 without a flow.
  Where it goes is measured pass by pass (above, "GPU time in heavier scenes"); what is left is the interpolation
  (3.8 to 4.4 ms, `fi_interpolate` alone 1.8 to 2.0).
  - **Cheaper interpolation** (`FSR_PERF4=1` with `FSR_UIMOTION=1`, int32f and int32fp): the `*_uim_p4` kernel
    batches the four colour reads of each interior HUD-free sample, reuses the game samples for bit-identical optical
    flow vectors and tests the light depth gate before the long path. Both render sizes keep the same passes, bindings
    and barriers. `check-same.py perf4` compares the picture and inpainting mask on lavapipe, with SDR/HDR fuzz, held
    and moving HUD, and lab scenes and captures. The release without it and the normal build reproduce their ELF hashes.
    See "Cheaper interpolation (FSR_PERF4=1)" in stream-measure.md. int32gf (int32g + it) and int32gfp (+ `FSR_PROF=1`,
    the build for the profiling drive at 60%) are built. Their lists differ from int32g's / int32gp's only in
    `fi_interpolate`'s kernel name; the kernel writes only the two images perf4 compares, so the picture is v1.1.1's by the
    two proofs together (no lavapipe run with both). The variant line names `FSR_PERF4=1`. Not run on the console.
  - **Fewer barriers** (`FSR_BARRIER=lean`, l1, 2026-12-02; on the console in int2, run 80: the list 7.0 ms standing
    against int1's 7.4 to 7.9; in int4 and int5 (runs 82, 84) 5.8 to 6.1 standing and 6.6 to 6.8 turning, against int1's
    8.1 to 9.1 turning; the picture of a lean list equals the PC's in int5m's two captures, run 83). Every pass of
    an LPZ list ended with a CS partial flush and `barrier()` of `main.c` (RELEASE_MEM: GL0 and GL1 invalidated, GL2
    written back and invalidated; WAIT_REG_MEM on its value): in each of g1's lists 48 drains and 48 GL2 flushes (55
    with the capture section), one more at the list's start. `tools/fsr/barrier.py` plans on the PC which pass needs
    one: a pass joins the group since the last barrier unless it touches memory a pass of the group wrote or writes
    memory one of them read. What a pass touches comes from its bindings and its kernel's SPIR-V (`tools/fsr/access.py`:
    read, write or both per binding; an alias is the image it lies in, each display buffer one resource, the game's
    textures read only). The barrier is RADV's for compute to compute on gfx10.3 (Mesa 25.2.8, `radv_cs.c`,
    `gfx10_cs_emit_cache_flush` with CS_PARTIAL_FLUSH, INV_VCACHE and INV_SCACHE): EVENT_WRITE CS_PARTIAL_FLUSH and
    ACQUIRE_MEM with GCR_CNTL 0x380 (GLK, GLV, GL1 invalidated: the form every list has begun with), no GL2 operation.
    The list's last pass and the capture section keep the barrier as before, with the ACQUIRE_MEM behind it (the display
    and the CPU read memory, not GL2). g1: 33 lean, 1 full and 14 none a list in place of 48 full; one GL2 flush a list
    in place of 48 (two with the start); 2079 words in place of 2459. Two things differ from RADV and from before: a
    storage-buffer write is not followed by an L2 invalidate as in RADV's `radv_src_access_flush` (one GPU, GL2 is where
    all shader traffic meets), and the scalar cache is now invalidated between passes. gfx10's RELEASE_MEM has no field
    for it, so with the barrier as before `fi_interpolate` reads FSR's counters through a K$ not invalidated since
    `fi_setup` wrote them (listlint notes 24 such pairs); the counter decides only in the first ten frames after a
    reset (`< 10`, `== 0` in `ffx_frameinterpolation.h`), so no pixel should change. listlint replays every list's
    synchronisation, with the capture section and with the NOP over it, and fails a dependent pair without a drain, a
    read without GLV and GL1 (and GLK for a uniform block or a buffer read through K$) since the drain, or a list end
    without GL2 writeback; its `--selftest` injects six barrier faults, one of which only the replay without the
    capture section sees. The lint takes the CS partial flush as a drain (RADV does); on this console every list so far
    had the RELEASE_MEM and its wait behind it, so the console run is the first test of that. The plan rests on
    `access.py`: every storage binding it calls read only or unused in the FT kernels was checked against FSR's source
    (`fi_setup` binds the four vector fields and touches none; the pyramid, search and scale passes only load
    `rw_optical_flow_input` and `rw_optical_flow_scd_output`). Expected gain: about 0.1 to 0.5 ms (a tiny pass with its
    full barrier took 1.3 to 10 µs in run 64's profiles; what overlap and a warm GL2 add is not known), not enough by
    itself for the heavy scenes. The A/B: the "GPU our list" line of l1 against g1, standing and turning (the builds
    print the same first line; "LSFG lists:" tells them apart, 2079 words against 2459); `check-fg.py --hdr` on the
    capture siblings as on g1m. `FSR_BARRIER=plan` (l1q) has the plan's places with the barrier as before, to tell the
    two changes apart. With `FSR_PROF=1` the clocks of a group overlap: compare list totals (`check-prof.py` says so).
- HDR: FSR's passes must see the same colour the display gets. LPZ's descriptor trick covers reading and writing
  the 10-bit buffers; what FSR needs on top (its HDR and tonemapping settings) is not worked out. Prepare luma has
  a PQ path (transfer function 1, with the display's peak luminance); it is not tried.
- Image formats in the SPIR-V are glslang's guesses (`r32f`, `rgba32f`) where FSR's HLSL names none; ps5-framegen
  annotates them. For the optical flow the guesses (`r32ui`, `rg32i`) are harmless: its 8-bit and 16-bit integer
  images are written correctly. The interpolation's and the upscaler's float images are unchecked.

## Roadmap after FSR

Ideas the owner collected (2026-12-01), checked against their primary sources the same day. What every one of them
can reuse: the early copy of the game's vectors (valid in HDR), depth, the two frames, the HUD layer, LPZ's
sequence builder and the check tools. What none of them changes: no Vulkan and no ML runtime on the console, 16
bindings a pass, about 250 MiB, a few milliseconds at 4K. Sorted by what it would cost here.

1. **LPZ's Guard on the early copy, in HDR.** MihawkGen + Guard is what LPZ runs already; in HDR Guard reads the
   garbage vectors of the flip on this console. Binding the copy (the alias image of `FSR_MV=copy`) in place of -20
   gives it valid ones. Small, and it makes the fast neural mode (about 2 ms) usable in HDR.
2. **`mvsplat` and `mvwarp` of [PS5_MihawkGen](https://github.com/mihawk-99/PS5_MihawkGen)** (`framegen/`, GLSL
   compute `sp_*.comp`, GPL-3.0-or-later): a forward splat of the vectors with a depth test, holes filled from the
   background. Its README's table for a base PS5 at 4K: blend 32.8 dB / 0.14 ms, mvwarp 46.1 / 0.44, the neural
   method 46.7 / 2.2, mvsplat 50.7 / 4.7 (a synthetic scene with exact ground truth, not a game). It needs
   colour, depth and backward vectors, all here. A candidate for the heavy scenes where FSR's 7 ms is too much.
   Not the Gaussian-splatting paper of the same name.
3. **An upscaler, after one measurement.** Nothing here upscales yet, and whether this game jitters is not known;
   without jitter a temporal upscaler gains little. Measure that first (the two floats at +0x50/+0x54 of the
   upscaler's input are not it). Then, in the game's upscaler slot the hook already sits in: FSR 3.1's upscaler
   (its ten passes build), [Arm ASR](https://github.com/arm/accuracy-super-resolution-generic-library) (MIT, an
   FSR 2.2.2 fork tuned for cost, with a GLSL path) or [DittoSR](https://github.com/Vancete/DittoSR) (MIT, four
   HLSL compute shaders, grown out of Qualcomm's GSR 2, a FidelityFX-API provider on the PC; its author's own
   synthetic table has it ahead of FSR 3.1.5 on grass, 32.5 against 30.3 dB, and behind on a moving object).
4. **[MAKO FG](https://huggingface.co/eugeniosegala/MAKO-FG)**, as a speed comparison only: SPIR-V compute
   shaders and 211 weights around a motion search that lives in a closed x86 Linux runtime, file formats
   undocumented, no use of vectors or depth, and **CC BY-NC 4.0**: it cannot be checked into this GPL repository.
   The 1.61 ms at 1440p is its own card's figure for a Navi 33 (an older revision; the current one says 1.72).
5. **Not possible this way:** Arm NSS and NFRU (neural networks in VGF form that need Vulkan's ML extensions or
   Arm's emulation layer on top of Vulkan compute) and FSR 4 (signed Windows DLLs, no source).

A common front for all of them is mostly there: a method is a pass list over the same inputs (`FSR_SEQ`), and a
capture of the inputs (`FSR_SEQ=in`, or the copy build's) runs any of them on the PC first. What is missing for a
fair comparison is a score: the checks here say "the console computed what the PC computes", not "the picture is
good". ps5-framegen has scored scenes on lavapipe; PS5_MihawkGen has FrameGen Lab.

## References

Read these before designing; most questions are answered in one of them. They move daily: read upstream with
`gh api`, and treat local checkouts as snapshots.

| Project | What to take from it | Local |
|---|---|---|
| [Swordpdf/ps5-framegen](https://github.com/Swordpdf/ps5-framegen) | **FSR3 optical flow already running on PS5 hardware**, on Vulkan: the HLSL compiled with glslang, the changes that needed (`shaders/README.md`), a pacer, and host tests on lavapipe with scored scenes. Only the optical-flow path is built; FSR3's game-vector field, disocclusion mask and inpainting are not. | `~/ps5-framegen` |
| [Swordpdf/ps5-mvfg](https://github.com/Swordpdf/ps5-mvfg) | The same game injected another way (a Vulkan driver linked into an in-game module). Its README lists what is tied to the game and to the firmware, with 13.00 as its first tested firmware; `docs/base-ps5-11.40/` has the base-PS5 memory and GPU-time measurements. | `~/ps5-mvfg-pr5`: an old snapshot, but the only place with `MVFG-DESIGN.md` (formats and convention of the game's vectors and depth, the timing rule, and in section 4A why porting FSR3 interpolation was put off) |
| [mihawk-99/PS5_MihawkGen](https://github.com/mihawk-99/PS5_MihawkGen) | The neural interpolator LPZ runs. A quality and speed baseline: it reports beating FSR 3.1 at about 2 ms. | not cloned |
| [GPUOpen FidelityFX-SDK](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK) | The FSR source. | not cloned |

One rule from `MVFG-DESIGN.md` applies to any design here: GPU work inserted at frame k+1's flip sees frame k+1's
vectors and depth, so they must be snapshotted per frame.

## Toolchain outside the container

Under `~/rps5/toolchain/`: `ps5-payload-sdk`, `ps5-payload-sdk-v042`, `LLVM-22.1.8-Linux-X64` and `clang18-root`.
ps5-mvfg's build scripts default to these paths. A glslang with HLSL support exists only inside the
`ps5fg-shaders` image that `tools/fsr/docker-build.sh` builds.

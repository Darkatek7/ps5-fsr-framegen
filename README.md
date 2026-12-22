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

**[v1.4.0](https://github.com/Darkatek7/ps5-fsr-framegen/releases/tag/v1.4.0) combines SOLIZ Lite upscaling with FSR 3 frame generation.**
Start at **50%** for a 1920×1080 render and a 2560×1440 SOLIZ target. The game handles the
final 4K output. The release includes the model in the same ELF. Existing configs that select
55% or 60% use Game TAA. Select 50% and restart the game to use SOLIZ.

The new menu groups performance, image quality and diagnostics. It adds a 55% render option,
Ultra and Ultra+ GPU load settings, adaptive sharpening and frame pacing measurements.
The [SOLIZ Lite section](#soliz-lite) describes the sky artifact fix and the 4K checks.

## What you get

| | |
|---|---|
| **Up to 60 FPS at 60 Hz** | FSR 3 uses motion and optical flow to generate one intermediate frame per game frame. The game needs a steady 30 FPS to reach 60. Camera cuts and invalid motion can cause a repeated frame. |
| **HDR** | Works with HDR on, on 10-bit display buffers. In HDR the game's motion vectors are gone by the time a frame is shown, so a small block appended to the game's own command buffer copies them right after the game's upscaler ran. |
| **A HUD that stays put** | The game's HUD layer is neither interpolated nor dragged along with the scene, in the current frame and in the one before. LPZ's own counter and menu do not flicker. |
| **Markers that move with the world** | New in v1.0.0. Icons the game draws over places in the world (a shop, a vehicle) move with the world in the generated frames, instead of at 30 frames a second. Each 32 x 32 tile of the HUD layer is classified on every frame; anything the classifier cannot explain stays held, as before. After ps5-mvfg's UI motion, reimplemented. |
| **Vehicles and their shadows** | Driving, the road moves under things that stand still on screen. Rules on top of FSR's passes keep those things in place: the vehicle's rear is no longer dragged onto the road, its shadow stays put, its lower rim and plate are drawn whole, and fewer light wedges are cut into thin parts of the shadow. No constant of one vehicle. |
| **Render resolution** | Choose 50% (1920×1080, the release default), 55% (2112×1188) or 60% (2304×1296). Changes apply at the next game start. On one drive each, the game took 33.3 to 33.7 ms a frame at 50% and up to 37.5 ms at 60%. |
| **Lighter when the game runs late** | New in v1.2.0. At 60% the game does not always hold its 30 frames a second while driving. In v1.3.0 *Auto* detects this in about two seconds and leaves out two groups of passes, the per-pixel light corrections for vehicles and their shadows: about 1.7 ms less GPU time a frame (5.7 against 7.4 ms on one drive). After a light stretch it tries every pass again, and waits longer each time the game turns out late again (20 s, up to 160 s). *Slim* and *Full* in the menu fix one or the other. |
| **Never without the game's vectors** | Frame generation waits until the copy of the game's motion vectors is armed. In menus, while loading, at the game's own camera cuts and wherever the copied vectors are not a vector field (a test taken from ps5-mvfg), the game's current frame is shown, not a frame interpolated without vectors. |
| **Fewer conflicts** | New in v1.1.0, from LPZ-Framegen v1.2 to v1.3.3. A second copy of the payload (an autoload and a send by hand) exits by itself, before it touches anything. Before it writes its display routine, the payload checks that the memory is free, and runs the game without frame generation if another patch uses it. VI-Patch's *1080p* option is taken as the 50% render resolution instead of turning frame generation off. At 120 Hz a toast says so. On the console the second copy (launcher and injector) and the 60 Hz case have run; VI-Patch's 1080p, the refusal and 120 Hz have not. |
| **No line at the edge** | The game's frames have dark outermost rows and columns, which FSR would pull into the picture at camera turns. A small pass repairs them first. |
| **About 6 to 9 ms of GPU time** | Per game frame at 4K while driving (means over ten seconds): 6.6 to 7.3 ms at 50%, 6.6 to 8.9 ms at 60%; about 6 ms standing at 50%; more in dense foliage. The marker motion adds about 0.07 to 0.11 ms. The slim list (above) took 5.7 ms on average on a drive at 60%. |
| **A menu** | LPZ's in-game menu, as a panel of frosted glass: frame generation on or off, the FPS counter (Off, Compact or Full; new in v1.3.0), the render resolution, the GPU load (Auto, Slim, Full, Ultra or Ultra+; new in v1.2.0), LPZ's graphics setting, latency and shortcuts. Quick taps count, one step each (new in v1.1.0). Hold L1+R1+Right or L3+R3+Right to open it, L1+R1+Left or L3+R3+Left to switch frame generation; a hold no longer breaks on a single controller read without the buttons, which kept the menu shut on a base PS5 on 13.60 (new in v1.1.1). |
| **Checked, stage by stage** | The stages of the chain were captured on the console and compared with the same shaders run on a PC, or with a model of the pass: all of them in SDR; in HDR the optical flow, the vector copy, the game vector field, the disocclusion mask, the interpolated picture, the HUD rule, the border repair and most of the passes for vehicles and shadows (not yet at 50%, nor the rule for thin shadows). The marker motion's passes equal a model of them on the PC, on the console's captures; they have not been captured on the console yet. |

## Requirements

| | |
|---|---|
| Console | A base PS5 (Fat, Slim or Digital), jailbroken, on firmware 1.00 to 13.60 (the range of the payload SDK that v1.4.0 is built with). Builds made with SDK v0.50 also cover 14.00, 14.10, 14.20 and 14.22, not tested on a console. Tested on a Slim on **13.00**; a user reports a Fat on **13.60** working ([issue 1](https://github.com/Darkatek7/ps5-fsr-framegen/issues/1)). No PS5 Pro. |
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

The optional sharpening filter applies to generated frames.
In *Advanced settings*, select *Render resolution*. **50%** (1920x1080) gives the game more time per frame.
**55%** (2112×1188) and **60%** (2304×1296) use Game TAA.
The menu saves your choice immediately and shows "(next start)" until it takes effect.
Keep playing until frame generation has been on for about half a
minute (see the guard files below), then close the game and wait about 20 seconds before starting it again: the payload's launcher sets the resolution only after the
old game is gone, and a game started earlier runs without frame generation. The menu also keeps
LPZ's *Graphics* (*Performance*: lighter shadows and volumetrics; *Native*: as the game ships them), the latency
setting and the shortcuts. The release config enables the Compact FPS counter. Its menu row (new in v1.3.0) cycles through **Off**,
**Compact** and **Full**. Compact shows one line, for example `30 → 60` (game FPS → displayed FPS). Full shows both
rates with tenths on two lines. Both styles start 256 pixels from the top of the 4K frame to leave room for three HUD rows. In
`/data/lpz/config.txt`, `fps_na_tela=1` enables the counter and `fps_style=compact` or `fps_style=full` selects
the style. Older configs with the counter enabled use Compact.

*GPU load* (new in v1.2.0), right below the render resolution:

- **Auto** starts in Full. The menu shows which mode is active. It switches to Slim after
  two consecutive half-second windows averaging at least 34.2 ms per game frame or showing uneven pacing.
  Pacing qualifies when at least 25% of frames exceed 36 ms or at least 40% exceed 34.5 ms.
  Auto also reacts to repeated intervals with one and three display flips where two are expected.
  An isolated pair cannot trigger a switch. When Auto corrections are still running, the controller
  pauses those first and collects fresh samples before deciding whether to switch to Slim.
- **Slim** skips some vehicle lighting and shadow corrections. On one earlier drive it saved about 1.7 ms
  per game frame. Lights and fences may show small artefacts.
- **Full** keeps both lighting passes active regardless of game frame time.
- **Ultra** uses Slim and reduces optical flow work in areas where the predicted
  motion closely matches both frames. Manual Ultra pauses all three corrections. It keeps **Low** sharpening
  with **Adaptive** enabled and pauses other sharpening settings. Saved preferences return when you leave Ultra.
  Ultra can skip a second colour estimate during moderate pans when the game samples agree closely and both
  motion estimates have high confidence. Fine moving detail can change.
- **Ultra+** uses the same filter rules as Ultra. It accepts a wider range of brightness differences
  when checking slow motion predictions, so it can skip more optical flow searches. Watch for
  changes on fine textures during slow pans. It also extends the second colour estimate shortcut
  to faster pans when both visible sources agree and there is no HUD or lighting override.
  Auto only uses Ultra+ while already in Ultra and
  the current GPU budget is 6.0 ms or less. A list time below 5 ms is an experimental goal.

**Auto (ultra)** starts after two consecutive one-second windows in Slim
averaging at least 35 ms or showing uneven pacing. Two further heavy windows in Ultra pause
**adaptive** sharpening. Disable Adaptive sharpening to keep your chosen strength under Auto GPU load.
Corrections set to On stay active. With dynamic resolution enabled, Auto tries the lower GPU settings
before dropping resolution. It restores resolution first. Each set of eight stable windows restores
one step, first paused sharpening if applicable, then Slim. Stable windows average at most 33.6 ms
with at most 10% of frames over 34.5 ms and at most two uneven intervals. A Full trial requires
three more windows at or below 33.8 ms with the same late and uneven limits, plus the cooldown.
During the first two seconds of a Full trial, eight intervals between 35.5 and 60 ms in the last
ten trigger an early return to Slim. If Full fails within 12 seconds, the cooldown doubles up to
160 seconds.

In the first five seconds after switching from Full to Slim, 32 of the last 40 intervals at
35 ms or longer but under 50 ms trigger an earlier switch to Ultra. This rule leaves adaptive
sharpening enabled. A burst of ten game intervals between 38 and 60 ms in the last twelve
can trigger an earlier reduction at any time.
If another burst occurs after Auto reaches Ultra, it can pause adaptive sharpening.
If motion updates stall for at least 150 ms and stale samples arrive, Auto can temporarily reduce optical
flow work and skip image filters. History updates and the final check for fresh motion remain active.

Changes apply within a second. The config key is `fsr_lean` and accepts `auto`, `slim`, `full`,
`ultra` or `ultra_plus`. Missing values default to Auto. See [LPZ's README](lpz/README.md)
for graphics, latency and shortcuts.

### Adaptive latency

Under **Advanced settings → Latency vs smoothness**, select **Auto** to try a shorter queue during
steady play. Auto starts at three pending flips. After three stable 30-frame windows with a deep
queue, it tries two. Slow frames, frequent limiter waits or uneven presentation restore three.
Two intervals with one flip and two with three flips in the last eight are enough for an early fallback.
Six of the last eight intervals at 38 ms or longer also restore three, as do four of the last
twelve intervals that both exceed 34.5 ms and have a flip count other than two.
After a fallback Auto waits eight windows before collecting another three qualifying windows.
Repeated failures extend that wait to 16 and then 32 windows. Thirty stable windows at the
shorter queue reset the delay. The retry history lasts for the current session.
The number in parentheses is the current limit. **Lower lag** fixes it at two, **Smoother** at
three and **Unlimited** disables the limiter. Existing configurations retain their manual setting.

The new key is `fsr_queue_auto=1`. Its default is 0. In Auto the saved `fila_max=3` remains a
fallback for older builds. Queue depth is a proxy for latency. The tool cannot measure the delay
between a button press and the resulting change on the display.

### Dynamic resolution

**Advanced settings → Dynamic resolution → Auto** targets 30 real game FPS while frame generation
is running. The release config selects Auto at the fixed 50% floor. A missing setting defaults to **Off** (`fsr_drs=off`). Auto saves `fsr_drs=auto` and shows the active
scale in parentheses. **Render resolution** still sets the ceiling at the next launch. A 60% start
allows 60%, 55% and 50%. A 55% start allows 55% and 50%. A 50% start or a resolution set by
VI-Patch stays fixed. The output stays at 3840×2160.

**Auto50** (`fsr_drs=auto50`) uses the same timing rules. With a 60% ceiling it goes straight
between 60% and 50%, skipping 55% in both directions. At a 55% ceiling it follows the usual steps.

After the initial motion-vector checks, Auto lowers the scale one step after three slow windows
of 30 game frames each. A window qualifies at 35 ms on average with half the frames over 34.5 ms,
or at 34.2 ms with at least three short and three long flip intervals. It takes at least 15 smooth windows to raise it. Each change includes a
five-second settling period. The GPU load controller gets the first chance to respond to slow
frames. Turning Dynamic resolution off requests the launch scale when gameplay resumes.

**Experimental.** Use a fixed launch scale for gameplay. In two console tests requesting
50% from 55%, motion and depth stayed at 2112×1188 throughout the two-second check.
Both tests restored 55% and verified GPU copies. A live reduction remains unconfirmed. The colour allocation can retain its launch
size. During a switch the game briefly presents real frames alone. If the new textures or GPU copies fail validation, the tool tries to restore the
previous scale and pauses Auto for the session. If recovery fails, restart the game and check
the guard files below. The log records transitions under `fsr: DRS`. See the
[implementation and test notes](tools/fsr/stream-measure.md#live-resolution-feasibility).

### Profiles and measurements

Open **Profile** on the main menu and use left or right to choose a starting point.

| Profile | Render scale | Graphics | GPU load | All three corrections |
|---|---|---|---|---|
| Performance | 50% | Performance | Slim | Off |
| Balanced | 55% | Performance | Auto | Auto |
| Quality | 60% | Native | Full | On |
| Stability | 50% | Performance | Ultra | Off |

All four presets turn sharpening off. **Stability** also sets **Smoother** (three pending flips)
and turns dynamic resolution off. The other presets preserve queue depth and dynamic resolution.
All preserve shortcuts, the FPS counter and frame generation. The menu shows **Custom** when
the settings no longer match a preset. Graphics and the render ceiling apply at the next launch. Check the
active scale in Advanced settings before comparing runs, especially when using VI-Patch.

On **Profile**, press **X** to switch between two personal slots. **Square** saves or replaces the
selected slot and **Triangle** loads it. These slots save render scale, graphics, GPU load, queue,
dynamic resolution, sharpening and all three image corrections in `fsr_personal1` and `fsr_personal2`.
They keep your preferences even when Auto has temporarily paused an effect. Check for the restart
notice when loading another render ceiling or graphics mode.

**FPS counter → Slim** (`fps_style=slim`) shows game and output FPS, frame generation GPU time and
the active render scale in one line. The stripe is amber for late game frames, blue for uneven flips
and red for high GPU time with slow frames, missing motion or suspended DRS.
Highlight the FPS row to see the last symptom. The session log records changes as `FSR health`
and summarizes missing or invalid motion as `FSR incident`. These local reports describe symptoms
and cannot determine the cause of an FPS drop.

**FPS counter → Graph** (`fps_style=graph`) shows the highest game frame time in each group of three
frames, newest on the right. The 16 bars cover 48 intervals. Green means up to 34.5 ms, amber up to
40.5 ms and red above that. The graph updates about ten times per second while measuring gameplay.

**FPS counter → Stats** (`fps_style=stats`) shows game and output FPS, GPU time for frame generation,
game frame time (FT) and the game’s 1% low. The timing rows average up to 30 samples. The 1% low uses
the latest 300 game intervals and appears after 100 valid samples. Dashes mean no reading is available.

With frame generation enabled, press **X** on **Benchmark** and close the menu. Drive the same route
for each profile. The benchmark counts 60 seconds of valid game intervals. Opening the tool menu pauses
it. Press X on the row again to cancel or to start another run after completion. The final row shows
average game FPS and the 1% low. The `FSR benchmark` line in the session log also records frame time,
late frames, GPU time, separate shares of sampled frames in Slim and Ultra, render scale, graphics and HDR.
The `FSR pacing` line counts raw intervals with a flip count other than two, intervals at queue limit two
and intervals with a limiter wait. `FSR waits` reports the requested sleep time per wait, the peak,
the number of waits of at least 4 ms and timeouts at 40 ms. It also shows how many intervals of at
least 50 ms included a wait of at least 4 ms. This measures overlap. The actual sleep time can differ.
At confirmed 60 Hz, `FSR cadence` checks the elapsed display time and queue changes between samples.
A one- or three-flip interval can be a sampling boundary crossing with a full queue. Quality decisions
discount confirmed crossings and flag delayed two-flip intervals. The raw comparison, A/B and queue
controller retain the original counts. Stay in gameplay and keep the settings fixed during a run.
In-game pause screens can still submit frames.

After a clean run, press **Left/Right** on **Benchmark** for the GPU peak, 0.1% low, count of game
intervals of at least 50 ms and **FG kept**. The 0.1% low uses the slowest 0.1% of game intervals
and needs at least 1,000 samples. FG kept counts interpolations that passed the motion and camera
checks out of the observed lists. It cannot confirm which frames reached the display. The
`FSR detail` log line also reports gaps in the counters and the longest game interval.

### Compare Slim and Ultra+ during play

With frame generation on and the regular benchmark stopped, press **Triangle** on **Benchmark** and
close the menu. Drive a repeatable route for about 64 seconds. The test runs Slim, Ultra+, Ultra+,
then Slim. Each leg discards one second of warm-up and measures 15 seconds of valid gameplay.
Both modes run with image filters off. Automatic changes to the queue and resolution pause during
the test. Finishing the test or pressing **Triangle** on the row again restores your settings.
Read game FPS, GPU time, late frames and uneven flips in Slim / Ultra+ order on the row or in
the `FSR A/B` log entries. Scene changes can still affect the comparison.

### Compare regular benchmarks

Highlight **Benchmark** after a second complete run to see changes from the previous valid run in
the same session. FPS and 1% low are in frames per second. Uneven presentation is the change in
percentage points of game intervals with a flip count other than two. Lower is better for that value.
Cancelled runs and runs marked as mixed leave the previous result intact. The tool also suggests
settings based on queue depth, uneven flips, GPU time and late frames. The comparison cannot tell
whether both runs used the same route.

After a complete 60-second run with at least 1,200 samples, highlight **Benchmark** and press
**Square** if a tuning suggestion appears. This saves the suggested settings. The tool suggests a queue-only change
to Smoother when the queue limit was two for at least half the run and either 10% of intervals
had pacing flags or 25% had waits of at least 4 ms. Short waits alone leave the quality budget
unchanged. Moderate pressure selects Smoother and Auto GPU load, limits enabled
sharpening to adaptive Low and moves enabled corrections to Auto. Sustained slow frames select
Smoother and Ultra with all filters off. The graphics preset, render ceiling and DRS stay unchanged.
Repeat the same route to check the effect. Mixed runs and pending graphics or scale changes disable tuning.

After a slow 60-second run, highlight **Benchmark** to see a suggested render scale for the next
game start. A suggestion requires an average game frame time of at least 34.5 ms and at least 30%
late frames. It steps from 60% to 55% or from 55% to 50%. The tool leaves your configuration
unchanged. To try it, select the suggested scale under **Advanced settings → Render resolution**
and restart the game. For a fixed-scale comparison, leave dynamic resolution off. A run that
changes resolution is marked as mixed and produces no next-start suggestion.

### Image corrections

The main menu offers three independent controls. The release config sets all three to **Auto**. Missing settings default to **Off**. **On** keeps a correction active under load except in manual Ultra, manual Ultra+
and the Slim / Ultra+ comparison.

| Control | What it does on generated frames | Config values |
|---|---|---|
| Anti-ghosting | Reduces a double contour where FSR discarded one of the two motion samples. | `fsr_ghost=off`, `auto`, `on` |
| Edge stability | Uses agreement between the two motion-aligned images to correct a flickering edge. | `fsr_edges=off`, `auto`, `on` |
| Night lighting | Reduces displaced shadows and light trails where the lighting stays put over a moving surface. | `fsr_night=off`, `auto`, `on` |

The corrections use the game's motion vectors and FSR's visibility mask. They skip HUD regions and only
change brightness. Large local motion reduces adaptive sharpening during rapid pans. A large brightness
change at a fixed pixel can indicate a particle or flash. If one real frame closely matches the generated pixel,
the filter rejects corrections that move away from the two frames’ average brightness. These are local estimates.
For fast, ambiguous contours such as wheel rims, the filter checks nearby motion vectors before
applying a correction. Night lighting works on dark areas in SDR and HDR. In SDR the filter
reduces bright trails more strongly and leaves small shadow dips largely intact. The extra check for
bright headlights crossing a stationary road is SDR only. It does not reconstruct reflections.

The same controls also handle colour changes at nearly constant brightness, which can indicate
particles or transparency. Edge stability checks both original frames for stationary thin lines
and reduces corrections on fast edges when the motion samples disagree. During fast pans
it also dampens isolated bright or dark pixels when the four neighbours and both
motion-aligned originals agree on the surrounding brightness. In HDR, corrections
taper in deep shadows and bright highlights.

**Advanced settings → GPU load** shows the current budget for a frame-generation list. It starts
at 7.5 ms. Two consecutive 30-frame windows under pressure lower the target by 0.5 ms, down to
5.5 ms. Eight steady windows allow a step back up after the cooldown. Repeated failed retries
extend the cooldown to 64 windows. This history resets each session.

**Auto** corrections use averages of 16 completed GPU samples. Two consecutive windows within
0.7 ms of the budget or above it pause automatic night lighting. Two at or above the budget
pause all automatic corrections. Slim and its variants also pause them. In Full, anti-ghosting
and edge stability resume after a cooldown and six windows at least 1.5 ms below budget.
Night lighting needs four windows at least 1.3 ms below budget with the other corrections available.

### Sharpening

For a crisper picture, try **Low** in *Advanced settings* and leave both protections enabled. The filter only changes generated
frames. The release config selects adaptive Low. If `fsr_sharp` is missing, sharpening defaults to **Off**.

| Setting | Options | Release `config.txt` |
|---|---|---|
| Sharpening | Off, Low, Medium, High | `fsr_sharp=low` |
| Adaptive sharpening | On or Off | `fsr_sharp_adaptive=1` |
| Protect HUD | On or Off | `fsr_sharp_hud=1` |
| HDR strength | 25%, 50%, 75%, 100% of the selected strength | `fsr_sharp_hdr=50` |

Adaptive mode reduces sharpening in grain, at hard edges and where the two game frames and the generated
frame already agree. It also decreases the boost on thin bright or dark lines to limit shimmer
and tapers it in deep HDR shadows and highlights using the pixel’s encoded brightness. HUD protection skips cells covered by the current or previous HUD layer. The filter keeps
luma within the local range and leaves alpha unchanged. A final alpha check protects faint HUD
pixels. Adaptive sharpening suppresses isolated peaks in moving fine detail. In Ultra and Ultra+, adaptive
sharpening without active corrections uses a five-tap filter marked **(lite)**. It limits each
shift to one SDR code or two HDR codes. The HDR setting scales the correction in PQ codes.
When both original frames agree at a pixel, adaptive sharpening avoids amplifying a brightness
excursion in the intermediate frame. The lite SDR filter only sharpens within the brightness
range of the two originals. This can leave more blur on fine moving textures.
High settings can accentuate interpolation errors. Compare Low with Off during a slow pan.

The build command below includes `FSR_SHARP=1`. Omitting it removes both filter passes and both Ultra options.
With `FSR_CAP=pair`, filters reuse the inpainting mask after its last read. Other capture modes keep a separate
scratch image (about 8 MiB) so a late capture can read the original mask.
The corrections share the sharpening passes and their scratch image. Corrections take priority over sharpening
at the same pixel. In the build below, the GPU skips both passes once all four controls are inactive and
the switch completes. This also applies when all selected Auto corrections are paused.
Console GPU cost and visual quality in motion still need testing.

At every start the payload sets `modo=fsrteste`, `preset=4` and `lista_ib=0`. The release accepts `res_pct` of 50, 55 or 60. Missing or unsupported values select 60. The payload logs
corrections in `/data/lpz/mihawk.txt` and writes the corrected config.

Two guard files keep a crash from repeating:

- If the game dies within 15 seconds of a start, `/data/lpz/modo_em_teste` stays behind. The next start then runs
  without frame generation (a toast says so), and the one after tries again.
- If the game is closed before frame generation has run for about a minute, `/data/lpz/fsr_copy_em_teste` stays
  behind. Dynamic resolution also uses this guard during a switch. Wait for the log to confirm
  `armed and healthy` after the last switch before closing the game.
  **Frame generation stays off at later starts while that file exists.**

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
- [SOLIZ Lite](#soliz-lite) requires compatible 1080p inputs and a 1440p target. Game TAA handles other sizes.

## SOLIZ Lite

### Single LPZ build

Follow the release commands under [Building](#building). The build uses the pinned
F7c file as local input data, compiles 15 kernels including alternative
output shaders for up to 15 passes per frame and checks the
model bytes and constants inside `out/lpz_framegen_fsrtest.elf`. No second
launcher is needed to load these assets. Generated model files stay outside the source tree.
The fetcher accepts the original F7c and the [December 14 rebuild](https://github.com/windystrife/ps5-vicefx/blob/6ef7e96c6f3733ac6304fe1ac84f8ce6361bd5a9/repo.json).
Both have pinned checksums. The Lite shaders and weights match for all
three supported resolution pairs, so a verified local copy can be reused.

**PS5 rendering (external target mode).** With `FSR_SOLIZ=1` the payload runs SOLIZ Lite at the
game's TAA/upscaler call: boot3's `TAA2U::Update` patch now writes the render scale `res_pct`
(+0x90) and the game's 2/3 post-chain scale (+0x94, 2560x1440) in one 8-byte store, so the game
renders 1920x1080 and its TAA output target is 2560x1440. SOLIZ writes over that target through
its descriptor (reached from `apply`'s result object: `*(a) -> +8 -> +0x28 -> +0x18`), which the
game's post chain and tone mapping then read. The persistent arena (76,349,440 bytes) follows
the 150 MiB 50% sequence inside LPZ's allocation, and the 51,609,600-byte transient scratch is
shared with the six disposable FG depth/vector images (53,084,160 contiguous bytes). The copy
hook's 1014-word block carries 15 passes between the copy sync and the register
restore. Game TAA runs first. Before storing history, the shared model head limits each RGB
channel to the range of its nine current-frame colour samples, with a margin of 0.001 in
log colour. This reuses the 3×3 samples already in the shader. It prevents extreme values
from persisting across frames in smooth regions. At disocclusions the range can also
reject valid detail from an earlier frame. The recurrent state still uses the model's output.
The final RCAS pass converts that history and reads the same-frame Game TAA result.
Its sharpening lobe stays disabled, as in F7c with Sharpness OFF.
It keeps the original alpha and uses Game TAA for the first eight rows and columns.
Elsewhere it falls back to Game TAA when the brighter luminance is at least 1.5 times
the darker value plus 0.001 in linear HDR.
This avoids stretching the top row across fine detail. The owned-output renderer and the
14-pass path remain independent of this comparison.

Because the block has no room for the full S1/S3 register
saves, 13 key registers are copied back after the restore and checked against the restore's
pairs table (which already holds the game's values). Each call the injector writes the game's
jitter (upscaler +0xf8/+0xfc, negated as `sl_prepare` does) and the reset word into the uniform
page; a reset is written for two calls on a camera cut byte (+0x3d), a field-of-view jump over
0.05 rad, a skipped call or a table rebuild. If the descriptors change to a size other than
1080p -> 1440p or a rebuild is refused, the game's TAA takes over. Compatible motion vectors
allow copy-only blocks. If the motion vector size also changes, the copy waits for stable
matching vectors before running the normal checks again. Descriptor reads between calls reject
implausible targets (zero format, layout nibble, alignment or base) and a changed set must
match on two reads before it triggers a rebuild, because the result object's chain can hit
transient worker-stack data. The 30 s report also prints a classified `pacing:` line beside
the legacy raw `stumbles:` count. The 1080p toggle build's allocation is 224 MiB (sequence + arena),
leaving the third display buffer its 32 MiB inside the 256 MiB pool cut.

**Comparing SOLIZ Lite with Game TAA.** Start the shared SOLIZ build at 50% and wait for
`SOLIZ Lite block: passed` in the session log. Keep the camera, frame generation, sharpening
and HUD settings unchanged. Create an empty `/data/lpz/fsr_soliz_reference` file and wait for
`reference: copy-only blocks armed (game TAA active)` before capturing the reference.
Remove the file and wait for `SOLIZ blocks armed (game TAA retained)` before
capturing SOLIZ again. Allow the temporal history to settle after each switch. The file
persists across launches until removed. Use consecutive frames for motion artifacts.
The menu reports the armed path. The GPU list timing measures frame generation only.

This comparison keeps the same 1080p input and 1440p target. At a 50% launch the DRS
controller is fixed. With live DRS available, 55% and 60% launches reserve space for
the 50% sequence plus the SOLIZ arena. The larger sequences use Game TAA. After a
verified transition to 50% the renderer reinitializes history before enabling SOLIZ.
With DRS Off, the lab marker `/data/lpz/fsr_drs_min` requests 50% through the same
controller. Remove it to request the launch scale. A failed transition pauses DRS.

For a bright, unobstructed sky, save three 1920×1080 JPEGs per phase as
`run-on-0.jpg` through `run-on-2.jpg`, then repeat with `taa` and `back`.
Run `python3 tools/fsr/check-soliz-sky.py run --box 0 0 600 102` with NumPy and Pillow.
Choose a patch clear of HUD, silhouettes and birds in every frame. This measures dark
outliers in the selected patch only. Motion artifacts require a video capture.

**4K HDR sky regression.** For a diagnostic build add `FSR_SOLIZ_SYNTH=1` to the shared
50% setup. This replaces the game inputs with a generated gradient. Its 14-pass path writes
the bounded model result directly to the target, bypassing the TAA comparison. The signed
integer in `/data/lpz/soliz_synth_pan` selects render pixels per frame (default 12).
Wait for the requested pan in the log and let history settle before saving a gallery
screenshot. Remove the file after the test. Use the original 3840×2160 HDR captures.

```sh
python3 tools/fsr/check-soliz-jxr.py still.jxr pan.jxr
```

The [checker](tools/fsr/check-soliz-jxr.py) needs NumPy and JxrDecApp. It counts dark
outliers in a fixed region away from the HUD and large horizontal code changes at the
right edge. Use it only with the generated gradient. Rebuild without the diagnostic flag
to play.

### Native LPZ compute renderer

The toggle build with `FSR_SOLIZ=1` compiles
[soliz_native.h](lpz/source/mihawk/soliz_native.h) into LPZ. It shares the
[compute packet encoder](lpz/source/mihawk/lp_dispatch.h) with frame generation
and needs no Vulkan loader at runtime. The build checks that the renderer
entry points survive linking. Startup can build the lists on the CPU without
writing to a GPU allocation or changing the selected upscaler.

**Opaque scene mode** accepts three 1080p inputs. The alternate final model
shader reads the reprojection texel at its own pixel coordinate through a
storage image, then replaces it with linear HDR RGB and alpha 1. This saves
a separate 28.75 MiB tiled target. History and recurrent state stay separate.

1. Initialize an idle renderer with `sl_scene_init`. Supply the allocation
   base, capacity and a coherent CPU mapping of the persistent suffix.
2. Use `sl_scene_submit` once per real frame with current colour, velocity
   and depth. The callback copies the list into the host's ordered queue.
3. Poll `sl_scene_output` with that frame and surface ID. A GPU release
   at the end of the list publishes the image. A null result means the
   requested image is unavailable. Keep the existing display path in use.
4. After the last reader and frame generation, enqueue `sl_scene_retire`
   on the same queue. Retry a rejected retirement. Wait for
   `sl_scene_idle` before reusing the workspace or tearing the renderer down.

**External target mode** preserves the alpha of a host-provided image.

1. The graphics host calls `sl_native_init` once for a fresh, idle 1080p
   allocation. Supply the actual FG allocation base and capacity and a CPU
   mapping of its persistent suffix. Initialization clears temporal state,
   uploads the kernels and weights once and records both lists.
2. Call `sl_native_submit` for real frames with current colour, velocity,
   depth and a writable 1440p linear HDR target with populated alpha.
   The host must provide the original image views, storage extents and
   an actual GPU completion value. Advance the frame ID across skipped
   frames. Use a new surface ID for a different stream.
3. The enqueue callback copies the entire list, makes host writes visible
   and arranges a completion signal after execution. Return zero if no
   commands were queued. The 14-pass list skips sharpening at zero.
   The 15-pass list adds RCAS. Unchanged bindings only need a 112-byte
   constants update.
4. Reserve the shared scratch with `sl_acquire` for `SL_FRAMEGEN` only
   after the upscale signal completes. Use `sl_release` after submission
   or `sl_cancel` on rejection. Wait for the final signal before teardown.

The shared-layout replay decodes both lists and checks kernel addresses,
bindings, dependencies and workgroup counts. It also exercises 1,200 CPU
submissions with rotating external targets and another 1,200 with an
owned target. The tests simulate completion, delayed consumers, rejected
retirement and 32-bit ticket rollover.

### Vulkan renderer for a graphics host

[soliz_vk.h](lpz/source/mihawk/soliz_vk.h) exposes a persistent renderer to an
application that owns a Vulkan 1.3 device with FP16, a compute queue and the
scene images. Build with `tools/fsr/build-soliz-vk.sh` after fetching F7c.
Set `VULKAN_INC` to the Khronos include folder and `VK_LOADER_DIR` to the
[ps5vk loader](https://github.com/windystrife/ps5-vicefx/tree/d0acba8f9a6800847765e662240c95adeed4f66b/native/m3b3/vkloader)
directory. The script runs the Linux Vulkan test and produces
`out/soliz-vk/liblpz-soliz.ps5.a` for a host linked with that loader. The
relocatable link checks Vulkan entry points. The host supplies the driver,
C/C++ runtimes and device initialization. This archive is a build input.
The current LPZ launcher has no Vulkan host and cannot run this backend.

Use `sl_vk_create_scene` for an opaque target. Pass the returned image as
`frame.output` and consume it on the same queue in GENERAL layout before
submitting another frame. The renderer owns its lifetime. This mode needs
no prior TAA image. Alternatively call `sl_vk_create` for an external target.

Submit one `sl_vk_frame` per real frame, after
scene rendering and before tone mapping, using the same queue. Provide
1920×1080 RGBA16F linear colour, RG16F velocity in render pixels and R32F
depth as sampled views. An external 2560×1440 RGBA16F storage view must
already contain valid alpha. All four images must be disjoint and in GENERAL layout.
Keep the view handles valid while bound and advance the frame ID even
when skipping a frame. Change the surface ID for a new camera stream.
On VK_NOT_READY leave the current game output intact. Poll
`sl_vk_complete(renderer, 0)` before reusing submitted resources.
Call `sl_vk_destroy` at teardown. This backend allocates private history
and scratch once and does not borrow the LPZ FG arena.

The three-frame test submits cold, moving and post-cut frames through
the same renderer instance. The external target uses a changing pattern
in the fourth channel, with values from zero to 64,000. The test checks
this channel against the current frame's input even when RCAS is enabled.
The opaque scene path has a separate contract and writes alpha 1.
The tests also check all four output channels against the separate SPIR-V
reference for external targets, plus rejection of duplicate frames, aliased
targets and invalid velocity formats. Mesa lavapipe runs this test on the
CPU. It provides no console frame-time measurement.

### Combined SOLIZ and FSR 3 host test

The SOLIZ toggle build with `FSR_OF=lite FSR_DM=1` runs
[test-soliz-chain.py](tools/fsr/test-soliz-chain.py). It renders two synthetic
1080p scenes to owned 1440p targets. A test display transform scales them
to 4K and packs ten-bit colour. The FSR 3 reference chain generates the
middle image and checks the centre of a moving rectangle within two pixels.
The optical-flow search uses the CPU model because lavapipe has smaller
subgroups than the PS5. This checks the data path and excludes console timing.

### LPZ graph replay

Replay the LPZ pass records and weight bindings through the Vulkan reference
renderer with synthetic HDR inputs, jitter, sharpening and a camera cut.

```sh
docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:$PWD:ro" -w "$PWD" ps5fg-shaders python3 -B tools/fsr/check-soliz.py \
  out/soliz/ps5-fg-f7c.elf --lpz-header out/fsr/soliz_graph.h
docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:$PWD:ro" -w "$PWD" ps5fg-shaders python3 -B tools/fsr/check-soliz-fg.py out/fsr
```

At 1080p to 1440p the Lite prepass rejects motion longer than 4000 render
pixels in either direction before reprojection. This uses the same radius
as the LPZ frame generation check. The game marker (-10000, -10000) enters
the model's existing invalid-history path. The Vulkan test compares prepass
state with the original shader on valid movement and tests negative, diagonal
and nonfinite outliers against the original invalid-history result.

The Vulkan runner submits exposure, all 13 model passes and optional RCAS
together. It shares the exposure uniform and scratch buffer across dispatches.
For the three test frames, the LPZ replay compares the output, exposure,
reprojection and temporal state byte for byte with isolated dispatches.
The scene test uses the same batch for reconstruction and runs each
sharpening level separately against the resulting history.

This checks the host graph with SPIR-V. PS5 machine code, real game surfaces
and queue ordering require a separate hardware test.

### Earlier standalone measurements

[windystrife's ViceFX F7c](https://github.com/windystrife/ps5-vicefx/releases/tag/fsr4-f7c-20261213)
includes **FSR4-SOLIZ LITE**, a smaller model trained by windystrife. It handles upscaling.
In the separate ViceFX menu the model is **FSR4-SOLIZ**. **FSR4** selects the full model.
Use only one launcher per session. Both projects need the same game rendering paths.

For 60 Hz, the test target is 1080p to 1440p with **30→60** and one generated frame
per real frame. ViceFX can fall back to **MOTION** even with **FSR3** selected.
On the test console the standard **ON** profile reserved space for 4K. At the point
where FSR3 needed 24 MiB free, the log reported only 6–14.5 MiB. The **ON X3**
launch profile reserves space for 1440p output only. **30→60** still limits generation
to one frame per real frame. Return to **ON** and restart the game for 4K output.

**Verified 60 Hz setup on a base PS5 with ViceFX F7c**

- The measured run used Mode **30→60**, Generator **FSR3**, the **ON X3** memory
  layout and Multiplier **X2**. The X3 layout was selected separately before launch.
  The F7c menu shows Frame gen as an on/off switch. Saving another change with X2
  selected can clear that layout for the next launch.
- Use **FSR4-SOLIZ**, Render **1080P**, Output **1440P**, Sharpness **Medium** and
  Color **Off**. The test used HDR and the experimental **SKIP** option described below.
- Allow time for the FSR3 build. In this run MOTION generated the first 57 frames.
  The game started at 1440p and briefly stalled when switching to 1080p.

With 72 MiB available after SOLIZ setup, FSR3 started successfully. During 104 seconds
of camera pans from a stationary car, ViceFX submitted 3,120 real and 3,120 generated
frames. The MOTION counter and late drop count did not increase. This test does not
establish performance in traffic, display cadence or image quality in motion.

**Keeping the 1440p layout across menu saves.** In the F7c source, choosing
**Multiplier X3** with Frame gen **ON**, Generator **FSR3** and Mode **30→60**
requests the X3 layout at launch and still caps generation at one frame per real
frame. This combination has been checked against the menu and scheduling functions
on the PC. It still needs a console restart test. It changes behaviour at 120 Hz.
For 4K, select X2 again with FSR3 in 30→60 mode before restarting.

To reproduce the menu check with the
[ViceFX source](https://github.com/windystrife/ps5-vicefx/tree/d0acba8f9a6800847765e662240c95adeed4f66b)
in `out/soliz-upstream`, run

```sh
g++ -std=c++20 -DG6_FSR4_F4=1 -mavx2 -Iout/soliz-upstream/native/m3b3 \
  tools/fsr/test-soliz-layout.cpp -o out/test-soliz-layout
out/test-soliz-layout
```

F7c also supports 1080p to 4K with x2 generation. Rendering at 1440p gives a choice
of native AA at 1440p or upscaling to 4K, both with real frames only.
With **Game TAA under FSR4** set to **RUN**, SOLIZ supplies the final RGB when ready and
the game keeps its own history and alpha current. **SKIP** is experimental. It saves the
game's TAA work on eligible frames but leaves old alpha and can briefly cause ghosting
if a frame falls back to the game. This setting belongs to ViceFX.

The [reference test](tools/fsr/check-soliz.py) uses the pinned release as a local data file.
The [upstream graph generator](https://github.com/windystrife/ps5-vicefx/blob/main/native/m3b3/fsr4/gen_f4_h.py)
describes the tables. The trained parameters and compiled shaders stay outside this repository.
The test needs the same `ps5fg-shaders` Docker image as the FSR3 checks.

```sh
python3 tools/fsr/soliz.py --fetch
for height in 1440 2160; do
  docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$PWD:$PWD:ro" -w "$PWD" ps5fg-shaders python3 -B tools/fsr/check-soliz.py \
    out/soliz/ps5-fg-f7c.elf --height "$height" --compile
done
docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:$PWD:ro" -w "$PWD" ps5fg-shaders python3 -B tools/fsr/check-soliz.py \
  out/soliz/ps5-fg-f7c.elf --render 1440 --height 2160 --compile
```

This checks the exposure shader, all 13 inference stages and RCAS at each output size.
The synthetic sequence exercises linear HDR colour, motion, jitter and history with flat depth.
On each frame the test compares the output and both history images from the adapted final
stage with the original shader, byte for byte, before sharpening. It also checks that RCAS
preserves alpha and history. The final camera cut repeats the first frame with the previous
history still in memory. Output, exposure and both temporal images must match the cold
start exactly. Separate exposure tests cover a brightness change and a black frame.

For a spatial check, append `--scene path/to/scene.npz` to the container command, once per
scene. This replaces the synthetic sequence with independent stills. Each file needs a
3840×2160 RGBA8 `cur` array. The test assumes sRGB, takes a centre crop at the output
size, downsamples in linear light to the selected render size and compares the reconstruction at each RCAS
level with the crop. Lower mean and 99th-percentile absolute RGB errors are better.
These are resolved SDR frames with zero motion and reset history. This check cannot
predict shimmer or ghosting in gameplay.

Compilation checks the LPZ kernel requirements only. The PC tests do not measure PS5
performance or include the game's tonemapping, live integration or frame generation.

For a **local copy** of a ViceFX upscaling log, run
`python3 tools/fsr/soliz.py --log ps5-fsr4-f4.txt`. A confirmed window needs the correct Lite
chain and resolution, submitted blocks and GPU timestamps. GPU times cover the latest
timestamp samples. The log reader also shows the paired total time, TAA skip counts
and applications without SOLIZ when recorded.

To check the active generator, save **ps5-fsr4-f4.txt**, **ps5-fg-status.txt** and
**ps5-lsfg-run.txt** together during stable gameplay. Allow at least a minute for
the generator timing record. Use two separate copies of the run log from the same
launch for an interval average.

```sh
python3 tools/fsr/soliz.py --session capture/end --require-fsr3
python3 tools/fsr/soliz.py --window capture/start/ps5-lsfg-run.txt capture/end/ps5-lsfg-run.txt
```

`--require-fsr3` fails if the status sample shows MOTION or a multiplier other than x2.
The session check also requires generation counters and a GPU timing record for the
reported generator. That record and the short status sample cover different intervals.
`--window` counts real and successfully submitted generated frames across the entire
interval, including menus and pauses. The generator counters count recorded blocks.
Dry benchmarks can add blocks without presenting them. These counters alone cannot
measure display cadence or identify the generator of each frame.

**Checking motion in an HDR capture.** The 1440p memory profile saves a generated
frame and the following real frame in 4K display buffers. The stick can be masked
while the menu is open. Check that the capture contains horizontal motion before
using it to judge interpolation. Keep captures outside the performance interval
because writing the pair temporarily interrupts generation.

The checker accepts FSR3 and MOTION x2 freeze sets. It validates the generator,
image order and sizes against the manifest. For comparisons, match the scene
and measured displacement. Equal stick input can produce different camera speeds.

```sh
docker run --rm --network none -v "$PWD:$PWD:ro" -w "$PWD" ps5fg-shaders \
  python3 -B tools/fsr/check-pan.py capture/20261214-001745-fgfz-fsr3
```

Pass the folder containing the manifest and both raw images. Exit 0 means phase
correlation found consistent horizontal motion in multiple parts of the scene.
Exit 1 means insufficient evidence of a pan, including still or low-texture scenes.
Exit 2 indicates invalid input. Use `--self-test` in place of the path for synthetic
checks. The isolated sample count flags green-channel values more than 80 ten-bit
steps outside the range of four neighbours that span fewer than 36 steps. Real
detail can also trigger it. A positive pan result alone says nothing about ghosting
or interpolation accuracy.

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

The release build uses Docker and Python 3. The fetch step verifies the ViceFX F7c input before use.

```sh
tools/docker-build.sh                 # LPZ as upstream builds it -> out/lpz_framegen.elf
python3 tools/fsr/soliz.py --fetch
FSR_SOLIZ=1 FSR_SEQ=fg FSR_HOOK=copy FSR_MV=copy FSR_HUD=layer FSR_DM=1 FSR_BORDER=repair FSR_OF=lite FSR_FUSED_LUMA=1 \
  FSR_HUDPREV=1 FSR_HUDFALL=1 FSR_SIL=1 FSR_STILL=1 FSR_EDGEFIELD=1 FSR_LIGHT=1 FSR_LIGHTZ=1 \
  FSR_SLIDE=1 FSR_STILLFIELD=1 FSR_STILLLAND=3 FSR_WAIT=1 FSR_GATE=1 FSR_CUT=1 FSR_BARRIER=lean \
  FSR_PXLIGHT=1 FSR_PREVZ=6 FSR_PXBAND=1 FSR_OVCLEAN=1 FSR_PXSPLIT=1 FSR_HUDCOARSE=1 FSR_PLACE=1 \
  FSR_PERF2=1 FSR_PERF3=1 FSR_CAP=pair FSR_STRADDLE=2 FSR_MVCHECK=1 FSR_RES_PCT=toggle FSR_UIMOTION=1 \
  FSR_LPZ13=1 FSR_PADFIX=2 FSR_PLACEGATE=1 FSR_PERF4=1 FSR_LEAN=1 FSR_SHARP=1 FSR_DRS=1 \
  tools/fsr/build-test.sh                                 # current source -> out/lpz_framegen_fsrtest.elf
tools/fsr/docker-build.sh fi of up    # optional: every FSR pass alone -> out/fsr/, with a table of which ones fit
```

The FSR build compiles the passes it needs. `tools/fsr/build-test.sh` lists the other options at its
top. The optional standalone build exits non-zero because three of the 28 passes do not fit LPZ's sequence builder as they are (the
table says which and why). Without `-DLPZ_FSR` the payloads are byte for byte this repository's normal LPZ build.

`FSR_FUSED_LUMA=1` builds optical flow levels 1 through 6 directly from the display
buffer in the Lite and Lite2 paths with transfer function 0. This removes one dispatch
per generated frame and three tiled 4K images (25.31 MiB). Omit the flag for the
original two passes. The reservation stays at 256 MiB in the toggle build.
To compare the six levels with the original on Vulkan, run the following after building.
Optional 4K RGBA8 or packed RGB10A2 `.npz` captures follow the script name (array `cur`).

```sh
docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:$PWD:ro" -w "$PWD" ps5fg-shaders python3 -B tools/fsr/check-fused-luma.py
```

For GPU diagnostics, add `FSR_PROF=1` to the FSR build command and keep its
`out/fsr/fsr_manifest.json`. Press **Square** on **FPS counter**, close the menu and let frame
generation run for 200 sampled GPU lists. The menu shows the pass with the largest mean
contribution. Copy `/data/lpz/fsr_prof.txt` locally and run
`python3 tools/fsr/check-prof.py fsr_prof.txt out/fsr/fsr_manifest.json --top 10`.
With `FSR_BARRIER=lean`, passes can overlap and a timestamp may include work from adjacent passes.
Use the regular build to measure gameplay performance because instrumentation adds overhead.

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
- [ViceFX F7c](https://github.com/windystrife/ps5-vicefx/releases/tag/fsr4-f7c-20261213)
  by windystrife supplies the SOLIZ Lite graph and model weights. The shared renderer
  adapts the shaders for motion validation, bounded colour history and a Game TAA fallback.
  See the [upstream project](https://github.com/windystrife/ps5-vicefx/tree/6ef7e96c6f3733ac6304fe1ac84f8ce6361bd5a9)
  and its GPL-3.0-or-later licence.
- [Mesa](https://www.mesa3d.org/) RADV compiles the shaders.

This repository as a whole is licensed under the GNU General Public License, version 3 or later: see `LICENSE`.

"PlayStation" and "PS5" are trademarks of Sony Interactive Entertainment. "AMD", "FidelityFX" and "FSR" are
trademarks of Advanced Micro Devices. This project is not affiliated with or endorsed by either.

# LPZ Framegen for GTA VI (PS5)

Frame generation for **Grand Theft Auto VI** on a jailbroken **base PS5**: the game runs at a locked 30 FPS and LPZ Framegen inserts a generated frame between every two real ones, so the TV gets **60 frames per second**.

![30 FPS vs 60 FPS with LPZ Framegen, slowed down](assets/compare.gif)

*Same 2 seconds of driving, slowed down 4x. Left: the game's 30 FPS. Right: 60 FPS with LPZ Framegen. Recorded on a base PS5 with the console's own recorder; the real-speed 60 FPS video is in the [v1.0 release](https://github.com/Lilpez/LPZ-Framegen/releases/tag/v1.0).*

The generated frames come from **MihawkGen**, a small neural network that runs on the PS5's own GPU. On top of it, **Guard** checks every generated pixel against the game's own motion vectors and depth. Pixels the network got wrong (ghosting behind the car, trails behind fast objects, a broken HUD) are replaced with the real image. The HUD, minimap and subtitles stay sharp and in place.

## Requirements

| | |
| --- | --- |
| Console | Base PS5 (Fat or Slim), jailbroken. Tested on firmware 13.60. **PS5 Pro is not supported.** |
| Homebrew | **kstuff** (kernel patches), **elfldr** listening on port **9021**, and **PS5 Payload Manager** to load payloads automatically. |
| Game | GTA VI **PPSA38500, version 01.002.001**. Other regions or versions are untested and will most likely not work. |
| Display | A 60 Hz TV or monitor. SDR or **HDR** (see below). |

**Help test it!** LPZ Framegen has only been tested on one console so far. If you try it, please fill a quick [test report](https://github.com/Lilpez/LPZ-Framegen/issues/new?template=test-report.yml), whether it worked or not.

**On a PS5 Pro?** Check out [ps5-mvfg](https://github.com/Swordpdf/ps5-mvfg) by Sword, with 40 → 120 frame generation for the Pro.

## Installation

LPZ Framegen is a single file: `lpz_framegen.elf`.

1. **Add it to PS5 Payload Manager** as a local payload and enable it for autoload. Put it **after** kstuff and elfldr in the autoload order.
2. **Restart the console** (or load it once by hand), **then start GTA VI.** Always start the game *after* LPZ Framegen is loaded.

No FTP copying is needed. If you installed an earlier build, you can delete the old `/data/lpz/bin/` folder.

When you load into the game you will see *"LPZ Framegen: waiting for the game to load"*, followed a few seconds later by *"LPZ Framegen: ready - frame generation ON"*.

### Game settings applied at launch

LPZ Framegen does not need any other FPS unlocker. When the game starts, it applies what frame generation needs:

- **internal resolution of 60%** (2304x1296 on a 4K output), which can be changed in the menu;
- **motion blur off**, because blur smears the generated frames;
- **lighter shadows and volumetrics** (*Graphics: Performance*, the default), which leaves GPU headroom for frame generation. Choose *Native* in the menu to keep them as the game ships;
- fixes for the **error when closing the game** (CE-108255-1) and for **weather variation**.

Each change is applied only if the game code matches the expected bytes, so a different game version is left untouched. **Do not run another FPS unlocker together with LPZ Framegen**: if one is detected, a notification asks you to remove it from autoload.

## Using it

![The LPZ Framegen in-game menu](assets/menu.jpg)

| Shortcut (hold) | Action |
| --- | --- |
| **L1 + R1 + Right** | Open / close the menu |
| **L1 + R1 + Left** | Turn frame generation on / off |

Both shortcuts can be changed in **Advanced settings**.

### Presets

| Preset | What it does |
| --- | --- |
| **Balanced** *(default)* | MihawkGen + Guard, smoothest frame pacing. Recommended for most players. |
| **Responsive** | MihawkGen + Guard with a shorter frame queue: about 16 ms less input delay, with an occasional uneven frame. |
| **Custom** | Shown automatically when you change something under Advanced settings. |

### Advanced settings

| Option | Notes |
| --- | --- |
| Mode | *MihawkGen + Guard* (recommended) or *MihawkGen (no Guard)*. A mode change applies when the menu closes. |
| Render resolution | The game's internal resolution (50-67%; 50% is 1080p on a 4K output). **60% is the tested value.** Applies the next time the game starts. |
| Graphics | *Performance* (default): lighter shadows and volumetrics. *Native*: shadows and volumetrics as the game ships; in our tests the cost was small. Motion blur stays off in both. Applies the next time the game starts. |
| Sharpness | Sharpening of the final image. |
| Latency vs smoothness | *Smoother* (frame queue of 3), *Lower lag* (2) or *Unlimited*. |
| Menu / On-off shortcut | Change the button combinations. |

The FPS counter is off by default; you can turn it on from the main menu.

## Good to know

- **HDR works** (new, tested on one PS5 Slim on firmware 13.00 so far): with HDR on, the third display buffer and the generated frames are 10-bit like the game's own. The LPZ menu and the FPS counter are drawn at full HDR brightness. If HDR gives you trouble, add `hdr=0` to `/data/lpz/config.txt`: LPZ Framegen then leaves the game untouched while HDR is on.
- **Other game patches**: LPZ Framegen borrows free memory inside the game. If another patch already lives there, frame generation does not start and a notification says so, instead of crashing the game.
- Frame generation **pauses while the LPZ menu is open** (the game behind it runs at 30), and comes back when you close it.
- In the first seconds after loading a save, frame generation waits for the game to finish loading its buffers.
- **Hair** can still look a little soft or doubled in motion, because the game gives no motion vectors for it.
- Settings are saved in `/data/lpz/config.txt`. Diagnostic logs are written to `/data/lpz/*.txt`.
- If a mode crashes the game, the next start switches back to *Balanced* automatically and tells you with a notification.

## Changelog

**Unreleased**
- HDR: frame generation now runs with HDR on (10-bit display buffers). `hdr=0` in the config keeps the old behaviour (game untouched in HDR).
- The injected routine and the third-buffer record moved to memory that other game patches do not use, and LPZ checks that the memory is free before writing to it. Fixes a game crash when a game patch from a patch manager was active.
- A game that closes or crashes while frame generation is starting is left alone (no writes into a dead process).
- Closing the game: LPZ stops touching the game's memory the moment it begins closing, and after a close it waits until the game has been gone for 10 seconds before it gets ready for the next start (a new payload while the system was still tearing the game down could end in a kernel panic). While the game is suspended (rest mode) LPZ pauses and picks up again when it runs. If you start the game again within those 10 seconds it runs without frame generation, and a notification says so once it has run for 10 seconds. Taken from LPZ-Framegen (Lilpez) v1.3 and v1.3.1.
- The previous session's logs are kept (`mihawk_prev.txt`, `auto_prev.txt`, `boot3_prev.txt` in `/data/lpz/`), and the first line of `mihawk.txt` says whether the previous session ended normally. From LPZ-Framegen v1.3.
- The texture searches 30 s and 120 s after frame generation starts keep the HUD layer chosen before while it is still there: with the map open, the map's own texture was picked (a crash upstream). From LPZ-Framegen v1.3.
- MihawkGen + Guard now starts at game launch with 60% resolution: the loading-screen textures (2304x1312) are no longer rejected, and a start that is refused cleanly is no longer mistaken for a crash on the next launch (#11).

**v1.1.1**
- If a mode crashes the game, LPZ now switches back to *Balanced* (MihawkGen + Guard) and shows a notification, instead of silently falling back to MihawkGen without Guard.

**v1.1**
- New *Graphics* option in Advanced settings: *Performance* (default) or *Native* shadows and volumetrics.
- HDR: the game is left untouched and a notification explains it, instead of frame generation silently staying off. Fixes a console freeze when closing the game with HDR on.

**v1.0**
- First release.

## Uninstall

Remove LPZ Framegen from PS5 Payload Manager and delete the `/data/lpz/` folder.

## Building from source

`source/` contains everything needed to rebuild the payloads (no Lossless Scaling code or data):

- `source/mihawk`: the injector (`main.c`, menu, GPU command lists), the in-game blob, and the MihawkGen shaders and network (`network.fgw`).
- `source/vg`: Guard and the game-vector shaders.
- `source/lsfg/mklsfg.py`: builds the GPU sequence (`LSFG_MIHAWK=1 LSFG_NAME=MG python mklsfg.py`).
- `source/boot3`: prepares the game at launch (third display buffer and memory, resolution, graphics settings, close and weather fixes).
- `source/auto`: the resident launcher. It embeds the other two payloads, so the release is a single elf: build boot3 and the injector first, then the launcher with `-DBOOT3_ELF=<path to lpz_boot3.elf> -DMIHAWK_ELF=<path to lpz_mihawk.elf>`.

Shaders are compiled for gfx1030 with Mesa RADV (see `compile.sh`). The payloads build with the [ps5-payload-sdk](https://github.com/ps5-payload-dev/sdk): set `PS5_PAYLOAD_SDK` and compile the injector with `-DMODE=2 -DAUTO -DNO_LSFG`.

## Credits and license

- **MihawkGen** neural frame generation, by **Mihawk**: [github.com/mihawk-99/PS5_MihawkGen](https://github.com/mihawk-99/PS5_MihawkGen) (GPL-3.0-or-later; see `third_party/MihawkGen-LICENSE.md`).
- Game patch locations (resolution scale, motion blur, shadows, volumetrics, close and weather fixes) as documented by the **[GTA VI FPS Unlocker](https://github.com/leomars32012-cyber/ps5-fpsunlocker-gta6-Experimental)** project by **leomars32012-cyber**. No code from that project is included.
- Built with the **ps5-payload-sdk**.

LPZ Framegen is free software, released under the **GNU General Public License v3.0 or later** (see `LICENSE`). It comes with no warranty. Use at your own risk.

#!/bin/sh
# Runs tools/fsr/build.py in the shader container (tools/fsr/Dockerfile), building the image the first time.
# usage (from anywhere):  tools/fsr/docker-build.sh [fi] [of] [up] [fia] [fih] [fihm] [fie] [fiae] [fihme] [fihe] [fidm] [fiadm] [fisil] [fiasil] [fihp] [fihmp] [fistill] [fiastill] [fisilstill] [fiasilstill] [fihf] [fihmf] [hc] [fis] [fihfs] [fihmfs]
#                                                                                             -> out/fsr/
# fia: the interpolation's pyramid passes and their readers with the pyramid as one mip-less image (ffx-atlas.patch).
# fisil, fiasil: fi_disocclusion_mask of fidm, fiadm with ffx-sil.patch (FSR_SIL=1).
# fihf, fihmf: fi_interpolate of fihp, fihmp with ffx-hudfall.patch (FSR_HUDFALL=1; after the other patches).
# fih, fihm: the interpolation and the colour pyramid with the game's HUD layer (ffx-hud.patch), on the atlas and on the
# mip chain; fie, fiae, fihme, fihe: fi_interpolate of fi, fia, fihm, fih with ffx-edge.patch (FSR_EDGE=1); fidm,
# fiadm: fi_disocclusion_mask of fi, fia with ffx-dm.patch (FSR_DM=1); hc: tools/fsr/*.comp.
# FSR_SDK_DIR, FSR_OUT_DIR: other directories for the SDK's sources and the output (relative to the repository).
# SPDX-License-Identifier: GPL-3.0-or-later
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${FSR_IMAGE:-ps5fg-shaders:latest}
docker image inspect "$IMAGE" >/dev/null 2>&1 || docker build -t "$IMAGE" "$ROOT/tools/fsr"
exec docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp ${FSR_SDK_DIR:+-e FSR_SDK_DIR="$FSR_SDK_DIR"} ${FSR_OUT_DIR:+-e FSR_OUT_DIR="$FSR_OUT_DIR"} \
  -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" \
  python3 -I -B tools/fsr/build.py "$@"

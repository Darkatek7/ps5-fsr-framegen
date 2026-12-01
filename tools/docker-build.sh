#!/bin/sh
# Runs tools/build-lpz.sh in the SDK container (tools/sdk/Dockerfile: Ubuntu 24.04, clang-18, ps5-payload-sdk v0.43),
# building the image the first time.  LPZ_IMAGE names another image, EXTRA_CFLAGS adds defines to all three payloads.
# SPDX-License-Identifier: GPL-3.0-or-later
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
IMAGE=${LPZ_IMAGE:-ps5fg-sdk:latest}
docker image inspect "$IMAGE" >/dev/null 2>&1 || docker build -t "$IMAGE" "$ROOT/tools/sdk"
exec docker run --rm -u "$(id -u):$(id -g)" -e EXTRA_CFLAGS="$EXTRA_CFLAGS" -v "$ROOT:$ROOT" -w "$ROOT" "$IMAGE" sh tools/build-lpz.sh

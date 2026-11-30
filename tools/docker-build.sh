#!/bin/sh
# Runs tools/build-lpz.sh in the SDK container. Image: gtavi-ps5-sdk (Ubuntu 24.04, clang-18, ps5-payload-sdk v0.43).
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec docker run --rm -u "$(id -u):$(id -g)" -e EXTRA_CFLAGS="$EXTRA_CFLAGS" -v "$ROOT:$ROOT" -w "$ROOT" "${LPZ_IMAGE:-gtavi-ps5-sdk:latest}" sh tools/build-lpz.sh

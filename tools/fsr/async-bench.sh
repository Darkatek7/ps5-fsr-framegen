#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT

glslangValidator -V -S vert -DVERTEX=1 "$src/async-bench.glsl" -o "$build/draw.vert.spv"
glslangValidator -V -S frag -DFRAGMENT=1 "$src/async-bench.glsl" -o "$build/draw.frag.spv"
glslangValidator -V -S comp "$src/async-bench.glsl" -o "$build/probe.comp.spv"
${CC:-cc} -std=c11 -O2 -Wall -Wextra -Werror "$src/async-bench.c" -lvulkan -o "$build/async-bench"
"$build/async-bench" "$build/draw.vert.spv" "$build/draw.frag.spv" "$build/probe.comp.spv" "$@"

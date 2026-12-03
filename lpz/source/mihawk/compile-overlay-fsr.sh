#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Compiles the FSR build's FPS counter (overlay_fsr.comp: overlay.comp with English labels) for gfx1030 wave32, as
# compile.sh compiles overlay.comp (one storage image, 12 bytes of push constants), with compile-glass.sh's two
# differences: the code is cut with disasm2bin.py's "repeats", and it must be found whole in RADV's pipeline cache.
# Only overlay_fsr's files are written. Needs Mesa RADV 25.2.8 and glslangValidator: the ps5fg-shaders image, e.g.
#   docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:$PWD" -w "$PWD" ps5fg-shaders:latest lpz/source/mihawk/compile-overlay-fsr.sh
set -e
cd "$(dirname "$0")"
export RADV_PERFTEST=cswave32 RADV_FORCE_FAMILY=navi21
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/radeon_icd.json
glslangValidator -V overlay_fsr.comp -o overlay_fsr.spv > /dev/null
RADV_DEBUG=shaders MESA_SHADER_CACHE_DISABLE=true python3 ../shaders/radvc.py overlay_fsr.spv 3 12 "" > overlay_fsr.txt 2>&1
python3 ../shaders/disasm2bin.py overlay_fsr.txt overlay_fsr.bin repeats
RADVC_CACHE=overlay_fsr.cache python3 ../shaders/radvc.py overlay_fsr.spv 3 12 "" > /dev/null 2>&1
python3 -I -c "import sys; b = open(sys.argv[1], 'rb').read(); c = open(sys.argv[2], 'rb').read()
assert b and c.count(b) == 1, '%s: the code is not in the pipeline cache whole' % sys.argv[1]
d = open(sys.argv[3]).read().split('disasm:', 1)[1]
assert 'scratch_' not in d, '%s uses scratch' % sys.argv[1]" overlay_fsr.bin overlay_fsr.cache overlay_fsr.txt
ls -l overlay_fsr.bin

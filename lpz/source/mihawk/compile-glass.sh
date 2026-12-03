#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Compiles the FSR build's glass menu (menu_glass.comp: menu_glass_down and menu_glass) for gfx1030 wave32, as
# compile.sh compiles LPZ's other kernels, with two differences: the code is cut with disasm2bin.py's "repeats" (a
# folded run of s_nop in front of a loop would otherwise leave the kernel short and every branch across it off), and
# each kernel's code must be found whole in RADV's pipeline cache. Only these two kernels' files are written.
# Needs Mesa RADV 25.2.8 and glslangValidator: the ps5fg-shaders image (tools/fsr/docker-build.sh builds it), e.g.
#   docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:$PWD" -w "$PWD" ps5fg-shaders:latest lpz/source/mihawk/compile-glass.sh
set -e
cd "$(dirname "$0")"
export RADV_PERFTEST=cswave32 RADV_FORCE_FAMILY=navi21
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/radeon_icd.json
g() { # name glslang-define
  glslangValidator -V $2 menu_glass.comp -o $1.spv > /dev/null
  RADV_DEBUG=shaders MESA_SHADER_CACHE_DISABLE=true python3 ../shaders/radvc.py $1.spv 3,7,3 0 "" > $1.txt 2>&1
  python3 ../shaders/disasm2bin.py $1.txt $1.bin repeats
  RADVC_CACHE=$1.cache python3 ../shaders/radvc.py $1.spv 3,7,3 0 "" > /dev/null 2>&1
  python3 -I -c "import sys; b = open(sys.argv[1], 'rb').read(); c = open(sys.argv[2], 'rb').read()
assert b and c.count(b) == 1, '%s: the code is not in the pipeline cache whole' % sys.argv[1]
d = open(sys.argv[3]).read().split('disasm:', 1)[1]
assert 'scratch_' not in d, '%s uses scratch' % sys.argv[1]" $1.bin $1.cache $1.txt
}
g menu_glass_down -DGLASS_DOWN
g menu_glass ""
ls -l menu_glass_down.bin menu_glass.bin

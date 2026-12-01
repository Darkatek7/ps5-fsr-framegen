#!/bin/bash
# LPZ Framegen - compiles the shaders of the frame gen with the game's vectors (gfx1030 wave32, RADV without a GPU)
set -e
cd "$(dirname "$0")"
export RADV_PERFTEST=cswave32 RADV_FORCE_FAMILY=navi21
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/radeon_icd.json
mkdir -p out
c() { # name spv bindings push spec
  RADV_DEBUG=shaders MESA_SHADER_CACHE_DISABLE=true python3 ../shaders/radvc.py $2 $3 $4 "$5" > out/$1.txt 2>&1
  python3 ../shaders/disasm2bin.py out/$1.txt out/$1.bin > /dev/null
  RADVC_CACHE=out/$1.cache python3 ../shaders/radvc.py $2 $3 $4 "$5" > /dev/null 2>&1
  printf "%-14s %6s bytes  scratch=%s lds=%s\n" $1 $(stat -c %s out/$1.bin) $(grep -c 'scratch_' out/$1.txt) $(grep -c ' ds_' out/$1.txt)
}
for X in vg_clear vg_ext vg_splat1 vg_splat2 vg_fill vg_compose vg_hybrid vg_guard vg_savedp; do glslangValidator -V --target-env vulkan1.1 $X.comp -o out/$X.spv > /dev/null || { glslangValidator -V --target-env vulkan1.1 $X.comp -o out/$X.spv; exit 1; }; done
c vg_clear   out/vg_clear.spv   7,7,7 8 ""
c vg_ext     out/vg_ext.spv     2,2,2,2,7 8 ""
c vg_splat1  out/vg_splat1.spv  2,2,7,7 8 ""
c vg_splat2  out/vg_splat2.spv  2,2,7,7,7 8 ""
c vg_fill_fg out/vg_fill.spv 2,7,7,7 8 "1,1"
for S in 32 16 8 4 2 1; do c vg_fill_$S out/vg_fill.spv 2,7,7,7 8 "$S,0"; done
c vg_compose out/vg_compose.spv 0,2,2,2,2,2,2,7,7,3 8 ""
c vg_hybrid  out/vg_hybrid.spv  0,2,2,2,2,2,2,7,7,3 8 ""
c vg_guard   out/vg_guard.spv   0,2,2,2,2,2,2,7,7,3 8 ""
c vg_savedp  out/vg_savedp.spv  2,3 8 ""

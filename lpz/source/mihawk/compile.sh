#!/bin/bash
# compiles MihawkGen's shaders (SPIR-V from the repository) for gfx1030 wave32
set -e
cd "$(dirname "$0")"
export RADV_PERFTEST=cswave32 RADV_FORCE_FAMILY=navi21
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/radeon_icd.json
c() { # name spv bindings push spec
  RADV_DEBUG=shaders MESA_SHADER_CACHE_DISABLE=true python3 ../shaders/radvc.py $2 $3 $4 "$5" > $1.txt 2>&1
  python3 ../shaders/disasm2bin.py $1.txt $1.bin
  RADVC_CACHE=$1.cache python3 ../shaders/radvc.py $2 $3 $4 "$5" > /dev/null 2>&1
}
[ -f down.bin ] || c down nn_downsample.comp.spv 1,3 8 "4,4"
[ -f pool.bin ] || c pool nn_pool.comp.spv 1,3 12 ""
glslangValidator -V nn_prep_ns.comp -o nn_prep_ns.spv > /dev/null
c prep nn_prep_ns.spv 1,1,1,1,3 24 ""
[ -f update.bin ] || c update nn_update.comp.spv 3,1,1,3,3 16 ""
[ -f final.bin ] || c final nn_final.comp.spv 1,1,1,1,3,1 36 ""
glslangValidator -V nn_conv_ps5.comp -o nn_conv_ps5.spv > /dev/null
while IFS=, read ig og leaky ogs lds lz; do
  c conv_${ig}_${og}_${leaky}_${ogs}_${lds}_${lz} nn_conv_ps5.spv 3,3,7 16 "$ig,$og,$leaky,$ogs,$lds,$lz"
done < variants.txt
ls *.bin | wc -l
glslangValidator -V copy.comp -o copy.spv > /dev/null
c copy copy.spv 3,3 0 ""
glslangValidator -V capture4.comp -o capture.spv > /dev/null
c capture capture.spv 3 8 ""
for X in A B C; do glslangValidator -V final_$X.comp -o final_$X.spv > /dev/null; c final_$X final_$X.spv 1,1,1,1,3,1 36 ""; done
glslangValidator -V overlay.comp -o overlay.spv > /dev/null
c overlay overlay.spv 3 12 ""
glslangValidator -V rcas.comp -o rcas.spv > /dev/null
c rcas rcas.spv 3,3 4 ""
glslangValidator -V menu.comp -o menu.spv > /dev/null
c menu menu.spv 3,7 0 ""
glslangValidator -V boxcopy.comp -o boxcopy.spv > /dev/null
c boxcopy boxcopy.spv 3,3 24 ""
glslangValidator -V raw32.comp -o raw32.spv > /dev/null
c raw32 raw32.spv 3,3 8 ""
for X in rawmv rawdp; do glslangValidator -V $X.comp -o $X.spv > /dev/null; c $X $X.spv 2,3 8 ""; done
glslangValidator -V down4k.comp -o down4k.spv > /dev/null
c down4k down4k.spv 3,3 0 ""
for X in rawmvf rawdpf; do glslangValidator -V $X.comp -o $X.spv > /dev/null; c $X $X.spv 2,3 8 ""; done
glslangValidator -V rawcol.comp -o rawcol.spv > /dev/null
c rawcol rawcol.spv 2,3 8 ""

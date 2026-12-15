#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build the LPZ graphics library, run the three-frame test and check the
# PS5 loader ABI. No console access or automatic downloads.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
vk=${VULKAN_INC:-"$HOME/build-328/3rdparty/vulkan/include"}
loader=${VK_LOADER_DIR:-"$root/out/soliz-upstream/native/m3b3/vkloader"}
test -f "$vk/vulkan/vulkan.h" || { echo 'Set VULKAN_INC to the Vulkan include directory' >&2; exit 1; }
test -f "$loader/VKLoader.cpp" || { echo 'Set VK_LOADER_DIR to the ps5vk loader directory' >&2; exit 1; }
test -s out/soliz/ps5-fg-f7c.elf || { echo 'Run python3 tools/fsr/soliz.py --fetch first' >&2; exit 1; }
mkdir -p out/soliz-vk
container() {
  docker run --rm --network none -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$root:$root:ro" -v "$root/out/soliz-vk:$root/out/soliz-vk" -w "$root" "$@"
}
container "${FSR_IMAGE:-ps5fg-shaders}" sh -ec '
  python3 -B tools/fsr/build-soliz.py out/soliz/ps5-fg-f7c.elf out/soliz-vk/soliz_graph.h
  python3 -u -B tools/fsr/test-soliz-vk.py out/soliz/ps5-fg-f7c.elf out/soliz-vk
'
container -v "$vk:/vk:ro" -v "$loader:/loader:ro" "${LPZ_IMAGE:-ps5fg-sdk}" sh -ec '
  dir=out/soliz-vk
  "$PS5_PAYLOAD_SDK/bin/prospero-clang" -std=c11 -O2 -Wall -Wextra -Werror \
    -DSL_VK_LOADER -I/loader -I/vk -I"$dir" -c lpz/source/mihawk/soliz_vk.c -o "$dir/soliz_vk.ps5.o"
  "$PS5_PAYLOAD_SDK/bin/prospero-clang++" -std=c++17 -O2 -I/loader -I/vk \
    -c /loader/VKLoader.cpp -o "$dir/vkloader.ps5.o"
  ld.lld-18 -r "$dir/soliz_vk.ps5.o" "$dir/vkloader.ps5.o" -o "$dir/lpz-renderer.ps5.o"
  llvm-nm-18 -u "$dir/lpz-renderer.ps5.o" >"$dir/externals.txt"
  test "$(awk "/ U vk/ {print \$NF}" "$dir/externals.txt")" = vk_icdGetInstanceProcAddr
  llvm-ar-18 rcs "$dir/liblpz-soliz.ps5.a" "$dir/soliz_vk.ps5.o"
  echo "PS5 renderer compiled and Vulkan loader symbols checked"
'

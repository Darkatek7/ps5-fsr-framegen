# The shader toolchain for the FSR passes (tools/fsr/build.py):
#  - glslang 16.2.0 with its HLSL front end. 15.x, which Ubuntu 24.04 ships, cannot parse FSR 3's HLSL.
#  - Mesa RADV, which compiles SPIR-V to code for the PS5's GPU without a GPU (lpz/source/shaders/radvc.py).
#    build.py checks that this Mesa gives the same code as the kernels in lpz/ before it builds anything.
#  - numpy, for tools/fsr/check-*.py.
#  - lavapipe (Mesa's Vulkan on the CPU, in mesa-vulkan-drivers) and a C compiler with the Vulkan headers, for
#    tools/fsr/fsrref.c: it runs an FSR pass on the PC as the reference for what the console computed.
# SPDX-License-Identifier: GPL-3.0-or-later
FROM ubuntu:24.04 AS glslang
ARG GLSLANG_COMMIT=f0bd0257c308b9a26562c1a30c4748a0219cc951
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates cmake make g++ python3 \
 && rm -rf /var/lib/apt/lists/*
RUN git init -q /src && cd /src \
 && git fetch -q --depth 1 https://github.com/KhronosGroup/glslang.git "$GLSLANG_COMMIT" && git checkout -q FETCH_HEAD \
 && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DENABLE_HLSL=ON -DENABLE_OPT=OFF -DALLOW_EXTERNAL_SPIRV_TOOLS=OFF \
      -DGLSLANG_TESTS=OFF -DENABLE_GLSLANG_BINARIES=ON -DBUILD_SHARED_LIBS=OFF \
 && cmake --build build --target glslang-standalone -j"$(nproc)"

FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends mesa-vulkan-drivers libvulkan1 python3 python3-numpy git ca-certificates \
      gcc libc6-dev libvulkan-dev \
 && rm -rf /var/lib/apt/lists/*
COPY --from=glslang /src/build/StandAlone/glslang /usr/local/bin/glslangValidator

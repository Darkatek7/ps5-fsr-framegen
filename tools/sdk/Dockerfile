# The container the payloads are built in: Ubuntu 24.04, clang-18 and ps5-payload-sdk (open source,
# https://github.com/ps5-payload-dev/sdk). tools/docker-build.sh builds this image when it is missing.
#   docker build -t ps5fg-sdk tools/sdk
FROM ubuntu:24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        clang-18 lld-18 llvm-18 llvm-18-dev make wget unzip ca-certificates python3 \
 && rm -rf /var/lib/apt/lists/*
ARG SDK_VERSION=v0.43
RUN wget -q -O /tmp/sdk.zip \
        https://github.com/ps5-payload-dev/sdk/releases/download/${SDK_VERSION}/ps5-payload-sdk.zip \
 && unzip -q -d /opt /tmp/sdk.zip \
 && rm /tmp/sdk.zip
ENV LLVM_CONFIG=/usr/bin/llvm-config-18 PS5_PAYLOAD_SDK=/opt/ps5-payload-sdk
WORKDIR /work

#!/bin/sh
# usage: build.sh file.c out.elf [extra flags]  (runs inside the gtavi-ps5-sdk container)
set -e
S=$PS5_PAYLOAD_SDK
SRC=$1; OUT=$2; shift 2
$S/bin/prospero-clang -Wall -O2 "$@" -o $OUT $SRC -lkernel_web -lSceLibcInternal -lSceNet -lSceNotification

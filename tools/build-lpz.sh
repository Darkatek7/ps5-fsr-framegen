#!/bin/sh
# Build lpz_framegen.elf from lpz/source on Linux, inside the SDK container (tools/sdk/Dockerfile).
# SPDX-License-Identifier: GPL-3.0-or-later
# usage (from the repo root):  tools/docker-build.sh        -> out/lpz_framegen.elf
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC=$ROOT/lpz/source
OUT=$ROOT/out
S=${PS5_PAYLOAD_SDK:?}
CC="$S/bin/prospero-clang"
LIBS="-lkernel_web -lSceLibcInternal -lSceNet -lSceNotification"
mkdir -p "$OUT"
# 1. in-game blob (flat code at 0x936A600) + headers
cd "$SRC/mihawk"
clang-18 -target x86_64-unknown-none -ffreestanding -fno-pic -fno-pie -mno-red-zone -fno-stack-protector -fno-builtin \
  -mgeneral-regs-only -fno-jump-tables -O2 -Wall -c blob.c -o "$OUT/blob.o"
ld.lld-18 -T blob.ld -o "$OUT/blob.elf" "$OUT/blob.o" 2>/dev/null
llvm-objcopy-18 -O binary "$OUT/blob.elf" blob.bin
llvm-nm-18 "$OUT/blob.elf" | awk '$3=="mh_pad"{print "#define BLOB_PAD_OFF (0x" $1 " - 0x936a600)"}' > blob_off.h
grep -q BLOB_PAD_OFF blob_off.h
python3 -I -c "b=open('blob.bin','rb').read();assert len(b)<=0x1600,len(b);open('blob_bin.h','w',newline='\n').write('static const unsigned char BLOB[%d] = {%s};\n'%(len(b),','.join(str(x) for x in b)))"
# 2. injector (MihawkGen + Guard, resident mode, no Lossless code)
$CC -Wall -O2 -DMODE=2 -DAUTO -DNO_LSFG $EXTRA_CFLAGS -o "$OUT/lpz_mihawk.elf" main.c weights.c $LIBS
# 3. boot3 (waits for the game forever when launched by the resident)
cd "$SRC/boot3"
$CC -Wall -O2 -DWAIT_FOREVER $EXTRA_CFLAGS -o "$OUT/lpz_boot3.elf" main.c $LIBS
# 4. resident launcher embedding both
cd "$SRC/auto"
$CC -Wall -O2 $EXTRA_CFLAGS -DBOOT3_ELF="$OUT/lpz_boot3.elf" -DMIHAWK_ELF="$OUT/lpz_mihawk.elf" -o "$OUT/lpz_framegen.elf" main.c $LIBS
ls -l "$OUT"/*.elf

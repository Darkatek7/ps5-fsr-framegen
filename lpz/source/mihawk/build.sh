#!/bin/sh
set -e
S="${PS5_PAYLOAD_SDK:?set PS5_PAYLOAD_SDK to your ps5-payload-sdk folder}"
export PATH="$S/win:$PATH"
python -I mkpipe.py
python -I -c "b=open('../menu/font.bin','rb').read();open('font_bin.h','w',newline='').write('#define FONT_LEN %d\nstatic const unsigned char FONT[%d] = {%s};\n'%(len(b),len(b),','.join(str(x) for x in b)))"
clang -target x86_64-unknown-none -ffreestanding -fno-pic -fno-pie -mno-red-zone -fno-stack-protector -fno-builtin -mgeneral-regs-only -fno-jump-tables -O2 -Wall -c blob.c -o blob.o
ld.lld -T blob.ld -o blob.elf blob.o 2>/dev/null
llvm-objcopy -O binary blob.elf blob.bin
llvm-nm blob.elf | awk '$3=="mh_pad"{print "#define BLOB_PAD_OFF (0x" $1 " - 0x936a600)"}' > blob_off.h
grep -q BLOB_PAD_OFF blob_off.h
python -I -c "b=open('blob.bin','rb').read();assert len(b)<=0x1600,len(b);open('blob_bin.h','w',newline='\n').write('static const unsigned char BLOB[%d] = {%s};\n'%(len(b),','.join(str(x) for x in b)))"
for M in 1 2; do
clang --sysroot="$S" -target x86_64-sie-ps5 -isysroot "$S" -isystem "$S/target/include" -L "$S/target/lib" -L "$S/target/user/homebrew/lib" -fno-stack-protector -fno-plt -femulated-tls -Wall -O2 -DMODE=$M -o menoli_mihawk_m$M.elf main.c weights.c -lc -lkernel_web -lSceLibcInternal -lSceNet -lSceNotification
done
ls -la blob.bin menoli_mihawk_m*.elf

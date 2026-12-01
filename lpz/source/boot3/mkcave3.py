"""LPZ boot3 - routine that replaces the game's call to sceVideoOutRegisterBuffers2 (0x851e0d5): third display buffer.
First call: allocates and maps one 4K buffer (32 MiB). On EVERY call for the same handle/set/start it puts that buffer
into the game's table right after the game's own and registers count+1: the game may register again (HDR does on some
firmwares, a video mode change), and without this our index would stop existing. Then it goes on to the original stub.
The attribute is the game's own, so the third buffer gets the format of the game's buffers: 8-bit (SDR, format 28) or
2:10:10:10 (HDR, format 24 at 0xE7BBA94; the same 32 bits per pixel and the same size).
HDR switched off by the user (bit 0 of +0x7c, written by boot3): in HDR nothing is added (state 3).
State (CAVE_STATE, 0x80 bytes): +0 state (2 = ready, 3 = HDR switched off: nothing done), +4 index of the third buffer,
+8 va, +0x10 phys, +0x18 rc alloc, +0x1c rc map, +0x20 the game's count (latest call), +0x24 reserved (number of our
buffers in the four-buffer build), +0x28 calls seen, +0x2c format byte at the latest call, +0x30 copy of the attribute
(8 qwords, latest call), +0x70 handle (u32), +0x74 set (u16), +0x76 start (u16) of the first call, +0x78 times appended,
+0x7c options.
Assembled with clang (Intel syntax); absolute addresses (eboot at 0x400000). CLANG / OBJCOPY name the tools."""
import os, subprocess, tempfile
B = 0x400000
CAVE = B + 0x8f6bc00
STATE = B + 0xE7C6F80          # 0x80 free bytes just below the frame-gen state (0xE7C7000). It was 0xE7C7F00, but other
                               # game patches keep an 8-byte record of their own there and overwrote ours.
FMT = B + 0xE7BBA94            # format of the game's display buffers: 28 SDR (8-bit), 24 HDR (10-bit)
REG2, ALLOC, MAP, DMSIZE = B + 0x8f678e0, B + 0x8f669f0, B + 0x8f66a10, B + 0x8f66a00
HOOK = B + 0x851e0d5
# stack: [rbp-8] rdi (handle), [rbp-0x10] rsi (set), [rbp-0x18] rdx (start), [rbp-0x20] rcx (table),
#        [rbp-0x28] r8 (count), [rbp-0x30] r9 (attribute); [rsp] phys, [rsp+8] va
src = f"""
.intel_syntax noprefix
push rbp
mov rbp, rsp
push rdi
push rsi
push rdx
push rcx
push r8
push r9
sub rsp, 0x20
movabs rax, {STATE:#x}
inc dword ptr [rax + 0x28]
mov dword ptr [rax + 0x20], r8d
movabs rcx, {FMT:#x}
movzx ecx, byte ptr [rcx]
mov dword ptr [rax + 0x2c], ecx
test r9, r9
jz noattr
xor edx, edx
attrloop:
mov rsi, qword ptr [r9 + rdx*8]
mov qword ptr [rax + rdx*8 + 0x30], rsi
inc edx
cmp edx, 8
jb attrloop
noattr:
cmp dword ptr [rax], 2
je again
cmp dword ptr [rax], 0
jne done
cmp ecx, 24
jne first
test byte ptr [rax + 0x7c], 1
jz first
mov dword ptr [rax], 3
jmp done
first:
mov dword ptr [rax], 1
mov ecx, dword ptr [rbp - 8]
mov dword ptr [rax + 0x70], ecx
mov ecx, dword ptr [rbp - 0x10]
mov word ptr [rax + 0x74], cx
mov ecx, dword ptr [rbp - 0x18]
mov word ptr [rax + 0x76], cx
movabs rax, {DMSIZE:#x}
call rax
xor edi, edi
mov rsi, rax
mov edx, 0x2000000
mov ecx, 0x200000
mov r8d, 11
lea r9, [rsp]
movabs rax, {ALLOC:#x}
call rax
movabs rdx, {STATE:#x}
mov dword ptr [rdx + 0x18], eax
test eax, eax
js done
mov qword ptr [rsp + 8], 0
lea rdi, [rsp + 8]
mov esi, 0x2000000
mov edx, 0x33
xor ecx, ecx
mov r8, qword ptr [rsp]
mov r9d, 0x200000
movabs rax, {MAP:#x}
call rax
movabs rdx, {STATE:#x}
mov dword ptr [rdx + 0x1c], eax
test eax, eax
js done
mov rax, qword ptr [rsp + 8]
mov qword ptr [rdx + 8], rax
mov rcx, qword ptr [rsp]
mov qword ptr [rdx + 0x10], rcx
jmp append
again:
mov ecx, dword ptr [rbp - 8]
cmp ecx, dword ptr [rax + 0x70]
jne done
mov ecx, dword ptr [rbp - 0x10]
cmp cx, word ptr [rax + 0x74]
jne done
mov ecx, dword ptr [rbp - 0x18]
cmp cx, word ptr [rax + 0x76]
jne done
append:
movabs rdx, {STATE:#x}
mov rax, qword ptr [rdx + 8]
mov rcx, qword ptr [rbp - 0x20]
mov r8d, dword ptr [rbp - 0x28]
cmp r8d, 6
ja done
mov dword ptr [rdx + 4], r8d
shl r8, 5
add rcx, r8
mov qword ptr [rcx], rax
mov qword ptr [rcx + 8], 0
mov qword ptr [rcx + 0x10], 0
mov qword ptr [rcx + 0x18], 0
inc dword ptr [rbp - 0x28]
inc dword ptr [rdx + 0x78]
mov dword ptr [rdx], 2
done:
add rsp, 0x20
pop r9
pop r8
pop rcx
pop rdx
pop rsi
pop rdi
pop rbp
"""
CLANG = os.environ.get('CLANG', 'clang')
OBJCOPY = os.environ.get('OBJCOPY', 'llvm-objcopy')
tmp = tempfile.mkdtemp()
s, o, b = (os.path.join(tmp, x) for x in ('c.s', 'c.o', 'c.bin'))
open(s, 'w').write(src)
subprocess.check_call([CLANG, '-target', 'x86_64-unknown-none', '-c', s, '-o', o])
subprocess.check_call([OBJCOPY, '-O', 'binary', '--only-section=.text', o, b])
code = open(b, 'rb').read()
code += b'\xe9' + ((REG2 - (CAVE + len(code) + 5)) & 0xffffffff).to_bytes(4, 'little')   # jmp REG2
hook = b'\xe8' + ((CAVE - (HOOK + 5)) & 0xffffffff).to_bytes(4, 'little')                 # call CAVE
assert len(code) <= 0x400, len(code)                                                     # free space up to the end of the page
old = open('cave_3buf.h').read()
assert ('CAVE_CALL[5] = {%s}' % ','.join(str(x) for x in hook)) in old, 'chamada diferente da versao anterior'
with open('cave.h', 'w', newline='\n') as f:
    f.write('#define CAVE_ADDR %#xULL\n#define CAVE_STATE %#xULL\n#define CAVE_HOOK %#xULL\n' % (CAVE, STATE, HOOK))
    f.write('static const uint8_t CAVE_CODE[%d] = {%s};\n' % (len(code), ','.join(str(x) for x in code)))
    f.write('static const uint8_t CAVE_CALL[5] = {%s};\nstatic const uint8_t CAVE_ORIG[5] = {0xe8, 0x06, 0x98, 0xa4, 0x00};\n' % ','.join(str(x) for x in hook))
print(len(code), 'bytes; chamada', hook.hex())

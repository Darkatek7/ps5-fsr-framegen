"""Menoli boot3 - assembles the routine that replaces the game's call to sceVideoOutRegisterBuffers2
(0x851e0d5). The 1st time: allocates and maps a third 4K display buffer (32 MiB), puts it into the game's
buffer table right after its own and registers count+1 buffers. Then goes on to the original stub.
Absolute addresses (the eboot loads at 0x400000)."""
import keystone
B = 0x400000
CAVE = B + 0x8f6bc00
STATE = B + 0xE7C7F00          # spare room in .bss (last 256 bytes of the state page)
REG2, ALLOC, MAP, DMSIZE = B + 0x8f678e0, B + 0x8f669f0, B + 0x8f66a10, B + 0x8f66a00
HOOK = B + 0x851e0d5
src = f"""
push rbp
mov rbp, rsp
push rdi
push rsi
push rdx
push rcx
push r8
push r9
sub rsp, 0x20
mov rax, {STATE:#x}
cmp dword ptr [rax], 0
jne done
mov dword ptr [rax], 1
mov dword ptr [rax + 0x20], r8d
mov rax, {DMSIZE:#x}
call rax
xor edi, edi
mov rsi, rax
mov edx, 0x2000000
mov ecx, 0x200000
mov r8d, 11
lea r9, [rsp]
mov rax, {ALLOC:#x}
call rax
mov rdx, {STATE:#x}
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
mov rax, {MAP:#x}
call rax
mov rdx, {STATE:#x}
mov dword ptr [rdx + 0x1c], eax
test eax, eax
js done
mov rax, qword ptr [rsp + 8]
mov qword ptr [rdx + 8], rax
mov rcx, qword ptr [rsp]
mov qword ptr [rdx + 0x10], rcx
mov rcx, qword ptr [rbp - 0x20]
mov r8d, dword ptr [rbp - 0x28]
mov dword ptr [rdx + 4], r8d
shl r8, 5
add rcx, r8
mov qword ptr [rcx], rax
mov qword ptr [rcx + 8], 0
mov qword ptr [rcx + 0x10], 0
mov qword ptr [rcx + 0x18], 0
inc dword ptr [rbp - 0x28]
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
jmp {REG2:#x}
"""
ks = keystone.Ks(keystone.KS_ARCH_X86, keystone.KS_MODE_64)
code = bytes(ks.asm(src, CAVE)[0])
hook = bytes(ks.asm(f"call {CAVE:#x}", HOOK)[0])
assert len(hook) == 5
with open('cave.h', 'w', newline='\n') as f:
    f.write('#define CAVE_ADDR %#xULL\n#define CAVE_STATE %#xULL\n#define CAVE_HOOK %#xULL\n' % (CAVE, STATE, HOOK))
    f.write('static const uint8_t CAVE_CODE[%d] = {%s};\n' % (len(code), ','.join(str(x) for x in code)))
    f.write('static const uint8_t CAVE_CALL[5] = {%s};\nstatic const uint8_t CAVE_ORIG[5] = {0xe8, 0x06, 0x98, 0xa4, 0x00};\n' % ','.join(str(x) for x in hook))
print(len(code), 'bytes; chamada', hook.hex())

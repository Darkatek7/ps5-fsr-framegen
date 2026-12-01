"""takes the shader's code out of RADV's pipeline cache (without needing the LLVM disassembler):
looks for code_size (u32) followed, 132 bytes later, by code that ends in s_endpgm."""
import struct, sys
def extract(path):
    d = open(path, 'rb').read(); found = []
    for o in range(0, len(d) - 136, 4):
        n = struct.unpack_from('<I', d, o)[0]
        if n < 64 or n % 4 or o + 132 + n > len(d): continue
        c = d[o + 132:o + 132 + n]
        if struct.unpack_from('<I', c, n - 4)[0] == 0xbf810000: found.append((o, c))
    assert len(found) >= 1, path
    return found[0][1], found[0][0] + 132
if __name__ == '__main__':
    for sid in sys.argv[1:]:
        c, at = extract('out/%s.cache' % sid)
        try:
            old = open('out/%s.bin' % sid, 'rb').read()
        except OSError: old = b''
        print(sid, len(c), 'at', at, 'equal to the .bin' if c == old else ('(no .bin)' if not old else 'DIFFERENT from the .bin %d' % len(old)))
        if len(sys.argv) and '--write' in sys.argv: pass

# tipos de descriptor por shader (VkDescriptorType: 0 sampler, 2 sampled image, 3 storage image, 6 uniform buffer),
# na ordem das bindings (lsfg_*.cpp do lsfg-vk / Eden / PS5SX2)
B = {
 255: [6, 0, 2] + [3] * 7,
 290: [0, 2, 3], 291: [0, 2, 3], 292: [0, 2, 3, 3], 293: [0, 2, 2, 3, 3],
 298: [0] + [2] * 6 + [3, 3], 299: [0, 2, 2, 3, 3], 300: [0, 2, 2, 3, 3], 301: [0, 2, 2, 3, 3], 302: [6, 0, 2, 2] + [3] * 6,
 280: [6, 0, 0] + [2] * 5 + [3] * 3,
 282: [0, 2, 2, 2, 3, 3], 283: [0, 2, 2, 3, 3], 284: [0, 2, 2, 3, 3], 285: [6, 0, 0, 2, 2, 2, 2, 3],
 286: [0, 2, 2, 2, 3, 3], 287: [0, 2, 2, 3, 3], 288: [0, 2, 2, 3, 3], 289: [6, 0, 0, 2, 2, 2, 2, 3],
 281: [6, 0, 0] + [2] * 6 + [3],
 294: [0, 2, 3], 295: [0, 2, 3], 296: [0, 2, 3], 297: [6, 0, 0, 2, 2, 3],
 256: [6, 0, 0] + [2] * 5 + [3],
}
if __name__ == '__main__':
    for k, v in sorted(B.items()): print(k, ','.join(map(str, v)))

def local_size(path):
    import struct
    b = open(path, 'rb').read(); w = struct.unpack('<%dI' % (len(b) // 4), b); o = 5
    while o < len(w):
        ln, op = w[o] >> 16, w[o] & 0xffff
        if op == 16 and w[o + 2] == 17: return tuple(w[o + 3:o + 6])   # OpExecutionMode LocalSize
        if op == 54: break
        o += ln

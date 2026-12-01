"""lists the bindings of a SPIR-V: type (U uniform, P sampler, T sampled image, I storage image) and format"""
import struct, sys
def info(path):
    b = open(path, 'rb').read(); w = struct.unpack('<%dI' % (len(b) // 4), b); o = 5
    types, ptrs, binding, var_type, names, ls = {}, {}, {}, {}, {}, None
    while o < len(w):
        ln, op = w[o] >> 16, w[o] & 0xffff
        a = w[o + 1:o + ln]
        if op == 71 and a[1] == 33: binding[a[0]] = a[2]
        elif op == 25: types[a[0]] = ('img', a[2], a[6], a[7])       # dim, sampled, format
        elif op == 26: types[a[0]] = ('sampler',)
        elif op == 30: types[a[0]] = ('struct',)
        elif op == 28: types[a[0]] = ('array', a[1])
        elif op == 32: ptrs[a[0]] = (a[1], a[2])                      # storage class, type
        elif op == 59: var_type[a[1]] = a[0]
        elif op == 16 and a[1] == 17: ls = tuple(a[2:5])
        o += ln
    out = []
    for v, bnd in sorted(binding.items(), key=lambda x: x[1]):
        sc, t = ptrs[var_type[v]]; ty = types.get(t, ('?',))
        cnt = 1
        if ty[0] == 'array': t = ty[1]; ty = types.get(t, ('?',))
        if ty[0] == 'sampler': out.append('P')
        elif ty[0] == 'struct': out.append('U')
        elif ty[0] == 'img': out.append(('T' if ty[2] == 1 else 'I') + ('' if ty[2] == 1 else '/f%d' % ty[3]))
        else: out.append('?')
    return out, ls
if __name__ == '__main__':
    for p in sys.argv[1:]:
        o, ls = info(p); print(p, ls, ' '.join(o))

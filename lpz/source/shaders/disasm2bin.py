"""Extracts the machine code (hex of the ';' lines) from the disasm section of RADV_DEBUG=shaders."""
import sys, re, struct
lines = open(sys.argv[1]).read().split("disasm:", 1)[1].splitlines()
out = bytearray()
for l in lines:
    m = re.search(r";\s*([0-9a-f]{8}(?:\s+[0-9a-f]{8})*)\s*$", l)
    if m:
        for w in m.group(1).split(): out += struct.pack("<I", int(w, 16))
    if "s_endpgm" in l: break
open(sys.argv[2], "wb").write(out)
print(len(out), "bytes")

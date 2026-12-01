"""Extracts the machine code (hex of the ';' lines) from the disasm section of RADV_DEBUG=shaders.

A third argument "repeats" also counts the instructions the listing folds away: after an instruction that occurs
several times in a row (the s_nop padding in front of a loop) it prints "(then repeated N times)" in place of N more
copies. Without them every branch across that place is off by N instructions. The default leaves them out, as before:
the kernels checked in under lpz/ were cut that way and are reproduced byte for byte only that way."""
import sys, re, struct
lines = open(sys.argv[1]).read().split("disasm:", 1)[1].splitlines()
repeats = len(sys.argv) > 3 and sys.argv[3] == "repeats"
out = bytearray(); last = b""
for l in lines:
    r = re.search(r"\(then repeated (\d+) times\)", l)
    if r:
        if repeats: out += last * int(r.group(1))
        continue
    m = re.search(r";\s*([0-9a-f]{8}(?:\s+[0-9a-f]{8})*)\s*$", l)
    if m:
        last = b"".join(struct.pack("<I", int(w, 16)) for w in m.group(1).split())
        out += last
    if "s_endpgm" in l: break
open(sys.argv[2], "wb").write(out)
print(len(out), "bytes")

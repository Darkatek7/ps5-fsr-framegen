"""Menoli radvc - compiles a SPIR-V compute shader with RADV (ACO) for NAVI21 (gfx1030)
without a GPU (null winsys), and prints the disassembly of RADV_DEBUG=shaders.

usage (in WSL):
  RADV_FORCE_FAMILY=navi21 RADV_DEBUG=shaders MESA_SHADER_CACHE_DISABLE=true \
  VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/radeon_icd.json \
  python3 radvc.py shader.spv "1,1,0,0,0,3" PUSH_BYTES [spec_u32,...]
  bindings: list of types per binding (1=combined image sampler, 3=storage image,
            7=storage buffer, 2=sampled image, 0=sampler)
"""
import ctypes as C, sys, os

vk = C.CDLL("libvulkan.so.1")
P = C.c_void_p
U32 = C.c_uint32

class AppInfo(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("an", C.c_char_p), ("av", U32), ("en", C.c_char_p), ("ev", U32), ("api", U32)]
class ICI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("app", C.POINTER(AppInfo)), ("nl", U32), ("pl", P), ("ne", U32), ("pe", P)]
class DQCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("qfi", U32), ("qc", U32), ("prio", C.POINTER(C.c_float))]
class DCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("nq", U32), ("pq", C.POINTER(DQCI)), ("nl", U32), ("pl", P), ("ne", U32), ("pe", P), ("feat", P)]
class SMCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("size", C.c_size_t), ("code", P)]
class DSLB(C.Structure): _fields_ = [("binding", U32), ("type", C.c_int), ("count", U32), ("stages", U32), ("imm", P)]
class DSLCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("n", U32), ("b", C.POINTER(DSLB))]
class PCR(C.Structure): _fields_ = [("stages", U32), ("offset", U32), ("size", U32)]
class PLCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("ns", U32), ("ps", C.POINTER(P)), ("npc", U32), ("ppc", C.POINTER(PCR))]
class SME(C.Structure): _fields_ = [("id", U32), ("off", U32), ("size", C.c_size_t)]
class SI(C.Structure): _fields_ = [("n", U32), ("m", C.POINTER(SME)), ("size", C.c_size_t), ("data", P)]
class PSSCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("stage", U32), ("module", P), ("name", C.c_char_p), ("spec", C.POINTER(SI))]
class RSS(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("size", U32)]   # VkPipelineShaderStageRequiredSubgroupSizeCreateInfo
class PCCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("size", C.c_size_t), ("data", P)]
class CPCI(C.Structure): _fields_ = [("sType", C.c_int), ("pNext", P), ("flags", U32), ("stage", PSSCI), ("layout", P), ("base", P), ("bi", C.c_int32)]

def ok(r, what):
    if r != 0: raise SystemExit("%s failed: %d" % (what, r))

def main():
    spv = open(sys.argv[1], "rb").read()
    btypes = [int(x) for x in sys.argv[2].split(",") if x != ""]
    push = int(sys.argv[3])
    spec = [int(x, 0) for x in sys.argv[4].split(",")] if len(sys.argv) > 4 and sys.argv[4] else []

    app = AppInfo(0, None, b"radvc", 0, b"radvc", 0, (1 << 22) | (3 << 12))
    inst = P(); ok(vk.vkCreateInstance(C.byref(ICI(1, None, 0, C.pointer(app), 0, None, 0, None)), None, C.byref(inst)), "instance")
    n = U32(1); pd = P(); vk.vkEnumeratePhysicalDevices(inst, C.byref(n), C.byref(pd))
    prio = C.c_float(1.0)
    q = DQCI(2, None, 0, 0, 1, C.pointer(prio))
    dev = P(); ok(vk.vkCreateDevice(pd, C.byref(DCI(3, None, 0, 1, C.pointer(q), 0, None, 0, None, None)), None, C.byref(dev)), "device")

    buf = C.create_string_buffer(spv, len(spv))
    mod = P(); ok(vk.vkCreateShaderModule(dev, C.byref(SMCI(16, None, 0, len(spv), C.cast(buf, P))), None, C.byref(mod)), "module")
    binds = (DSLB * max(1, len(btypes)))(*[DSLB(i, t, 1, 0x20, None) for i, t in enumerate(btypes)])
    dsl = P(); ok(vk.vkCreateDescriptorSetLayout(dev, C.byref(DSLCI(32, None, 0, len(btypes), binds)), None, C.byref(dsl)), "dsl")
    pcr = PCR(0x20, 0, push)
    pl = P(); ok(vk.vkCreatePipelineLayout(dev, C.byref(PLCI(30, None, 0, 1, C.pointer(dsl), 1 if push else 0, C.pointer(pcr) if push else None)), None, C.byref(pl)), "layout")
    sip = None
    if spec:
        ents = (SME * len(spec))(*[SME(i, i * 4, 4) for i in range(len(spec))])
        data = (U32 * len(spec))(*spec)
        si = SI(len(spec), ents, 4 * len(spec), C.cast(data, P)); sip = C.pointer(si)
    stage = PSSCI(18, None, 0, 0x20, mod, b"main", sip)
    if os.environ.get("RADVC_SUBGROUP_SIZE"):   # wave size to require (32 or 64). RADV_PERFTEST=cswave32 alone left FSR's
        rss = RSS(1000225001, None, int(os.environ["RADVC_SUBGROUP_SIZE"]))   # optical flow search, which has subgroup
        stage.pNext = C.cast(C.pointer(rss), P)                               # operations, at 64 lanes; the injector starts 32
    cache = P(); ok(vk.vkCreatePipelineCache(dev, C.byref(PCCI(17, None, 0, 0, None)), None, C.byref(cache)), "cache")
    pipe = P(); ok(vk.vkCreateComputePipelines(dev, cache, 1, C.byref(CPCI(29, None, 0, stage, pl, None, -1)), None, C.byref(pipe)), "pipeline")
    print("OK pipeline criado", file=sys.stderr)
    if os.environ.get("RADVC_CACHE"):
        sz = C.c_size_t(0); vk.vkGetPipelineCacheData(dev, cache, C.byref(sz), None)
        b = C.create_string_buffer(sz.value); vk.vkGetPipelineCacheData(dev, cache, C.byref(sz), b)
        open(os.environ["RADVC_CACHE"], "wb").write(b.raw[:sz.value])
        print("cache", sz.value, "bytes", file=sys.stderr)

main()

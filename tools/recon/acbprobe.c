/* SPDX-License-Identifier: GPL-3.0-or-later */
/* LPZ recon - read-only: which of libSceAgcDriver's and libSceAgc's ACB functions the running game imports, and where
 * it calls the submission and queue functions (the async compute question, out/async-compute-research.md). Writes
 * /data/lpz/acbprobe.txt. Nothing in the game is written: every access is kernel_proc_copyout, through
 * lpz/source/gameguard.h (refused while the game is stopped or leaving; the probe then stops and says so).
 *
 * 1. Every sceAgcDriver* name of the SDK's stub list (v0.44) is resolved in libSceAgcDriver.sprx, and every sceAgcAcb*
 *    name in libSceAgc.sprx, in the game's process.
 * 2. Everything behind the game's code, from DATA_LO to DATA_HI, is scanned for qwords equal to one of those addresses
 *    (a bound import, or a pointer the game keeps). Unreadable chunks are listed as ranges. CONTROL: at least one of
 *    the submission functions must be found, or the scan missed and "not imported" cannot be concluded. The slot the
 *    research names for SubmitAcb (0xa3eb488) is printed whatever it holds.
 * 3. For the submission and queue functions found, plus that slot: the game's code is scanned for `jmp [rip+d]` and
 *    `call [rip+d]` through the slot, then for `call rel32` / `jmp rel32` to each such stub; each site is written with
 *    CTX_BEFORE bytes before it and CTX_AFTER after, as hex, for a look on the PC (keep that out of the repository:
 *    it is the game's code).
 * 4. The first 512 bytes of SubmitAcb, SubmitMultiAcbs, CreateQueue and DestroyQueue in the library, as hex, to read
 *    their argument use on the PC (the same: local only).
 * Host test: tools/recon/test-acbprobe.c (ACBPROBE_HOST: the scans on a fake memory, no main). */
#ifndef ACBPROBE_HOST
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <ps5/kernel.h>
#define LPZ_GUARD_COPIES
#define LPZ_GUARD_PAUSE 1
#include "../../lpz/source/gameguard.h"
typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
#define PROBE_HELD(pid) lpz_game_held(pid)
#endif

#define BASE      0x400000UL
#ifndef TEXT_END
#define TEXT_END  (BASE + 0x9369300UL)   /* the game's last code byte is 0x93692db (cave.h) */
#endif
#ifndef DATA_LO
#define DATA_LO   (BASE + 0x9370000UL)
#define DATA_HI   (BASE + 0x10000000UL)  /* the third buffer's record lies at 0xEBC6F80, the video table at 0xE3BEE20 */
#endif
#define LEAD_SLOT (BASE + 0xa3eb488UL)   /* SubmitAcb by another fork's README: a lead, not verified */
#define RATE_SLOT (BASE + 0xa3eaab8UL)   /* sceVideoOutSetFlipRate: LPZ's own, a control */
#define CHUNK     0x10000UL
#define CTX_BEFORE 1024
#define CTX_AFTER  64

static const char *NAMES[] = {
  "sceAgcDriverAcquireHDRScopesACQ", "sceAgcDriverAcquireRazorACQ", "sceAgcDriverAddEqEvent", "sceAgcDriverAgrSubmitDcb",
  "sceAgcDriverAgrSubmitMultiDcbs", "sceAgcDriverCreateQueue", "sceAgcDriverCwsrResumeAcq", "sceAgcDriverCwsrSuspendAcq",
  "sceAgcDriverDbgReadRegister", "sceAgcDriverDbgWriteRegister", "sceAgcDriverDebugHardwareStatus", "sceAgcDriverDeleteEqEvent",
  "sceAgcDriverDeregisterCaptureInterface", "sceAgcDriverDestroyQueue", "sceAgcDriverFindResourcesPublic",
  "sceAgcDriverGetCoredumpAddress", "sceAgcDriverGetCoredumpMode", "sceAgcDriverGetDefaultOwner", "sceAgcDriverGetEqContextId",
  "sceAgcDriverGetEqEventType", "sceAgcDriverGetExceptionStatus", "sceAgcDriverGetGpuRefClks", "sceAgcDriverGetHsOffchipParam",
  "sceAgcDriverGetOwnerName", "sceAgcDriverGetPaDebugInterfaceVersion", "sceAgcDriverGetRegShadowInfo",
  "sceAgcDriverGetRegShadowInfoAgr", "sceAgcDriverGetReservedDmemForAgc", "sceAgcDriverGetResourceBaseAddressAndSizeInBytes",
  "sceAgcDriverGetResourceName", "sceAgcDriverGetResourceRegistrationMaxNameLength", "sceAgcDriverGetResourceShaderGuid",
  "sceAgcDriverGetResourceType", "sceAgcDriverGetResourceUserData", "sceAgcDriverGetSetFlipPacketSizeInDwords",
  "sceAgcDriverGetSetWorkloadCompletePacketSize", "sceAgcDriverGetSetWorkloadsActivePacketSize",
  "sceAgcDriverGetSetWorkloadStreamInactivePacketSize", "sceAgcDriverGetShaderDebuggingStatus", "sceAgcDriverGetTFRing",
  "sceAgcDriverGetTraceInitiator", "sceAgcDriverGetWaitRenderingPacketSizeInDwords", "sceAgcDriverGetWorkloadStreamInfo",
  "sceAgcDriverHp3dLockEnd", "sceAgcDriverHp3dLockStart", "sceAgcDriverIDHSSubmit", "sceAgcDriverInitResourceRegistration",
  "sceAgcDriverInitResourceRegistrationInterface", "sceAgcDriverIsCaptureInProgress", "sceAgcDriverIsCoredumpValid",
  "sceAgcDriverIsPaDebug", "sceAgcDriverIsSubmitValidationEnabled", "sceAgcDriverIsSuspendPointInFlight",
  "sceAgcDriverIsSuspendPointInFlightDirect", "sceAgcDriverIsTraceInProgress", "sceAgcDriverModuleRegistration",
  "sceAgcDriverNotifyDefaultStates", "sceAgcDriverPassInfoDownward", "sceAgcDriverPatchClearState",
  "sceAgcDriverQueryResourceRegistrationUserMemoryRequirements", "sceAgcDriverRegisterCaptureInterface",
  "sceAgcDriverRegisterDefaultOwner", "sceAgcDriverRegisterGdsResource", "sceAgcDriverRegisterOwner",
  "sceAgcDriverRegisterOwnerForSystem", "sceAgcDriverRegisterResource", "sceAgcDriverRegisterWorkloadStream",
  "sceAgcDriverReleaseHDRScopesACQ", "sceAgcDriverReleaseRazorACQ", "sceAgcDriverRequestCaptureStart",
  "sceAgcDriverRequestCaptureStop", "sceAgcDriverResetGc", "sceAgcDriverSdmaCopyLinearBlocking", "sceAgcDriverSetFlip",
  "sceAgcDriverSetHsOffchipParam", "sceAgcDriverSetHsOffchipParamDirect", "sceAgcDriverSetResourceRegistrationInfo",
  "sceAgcDriverSetResourceUserData", "sceAgcDriverSetTargetRingForDiag", "sceAgcDriverSetTFRing", "sceAgcDriverSetTFRingDirect",
  "sceAgcDriverSetupAsyncGraphics", "sceAgcDriverSetupRegisterShadow", "sceAgcDriverSetValidationDisabled",
  "sceAgcDriverSetWorkloadComplete", "sceAgcDriverSetWorkloadsActive", "sceAgcDriverSetWorkloadStreamInactive",
  "sceAgcDriverSubmitAcb", "sceAgcDriverSubmitCommandBuffer", "sceAgcDriverSubmitDcb", "sceAgcDriverSubmitMultiAcbs",
  "sceAgcDriverSubmitMultiCommandBuffers", "sceAgcDriverSubmitMultiCommandBuffersDirect", "sceAgcDriverSubmitMultiDcbs",
  "sceAgcDriverSubmitToHDRScopesACQ", "sceAgcDriverSubmitToRazorACQ", "sceAgcDriverSuspendPointSubmit",
  "sceAgcDriverSuspendPointSubmitDirect", "sceAgcDriverSysEnableSubmitDone45Exception", "sceAgcDriverSysGetClientNumber",
  "sceAgcDriverSysIsGameClosed", "sceAgcDriverSysSubmitFlipHandleProxy", "sceAgcDriverTmpInitIdhs", "sceAgcDriverTriggerCapture",
  "sceAgcDriverUnregisterAllResourcesForOwner", "sceAgcDriverUnregisterOwnerAndResources", "sceAgcDriverUnregisterResource",
  "sceAgcDriverUnregisterWorkloadStream", "sceAgcDriverUserDataGetPacketSize", "sceAgcDriverUserDataImmediateWrite",
  "sceAgcDriverUserDataImmediateWritePacket", "sceAgcDriverUserDataWritePacket", "sceAgcDriverUserDataWritePopMarker",
  "sceAgcDriverUserDataWritePushMarker", "sceAgcDriverUserDataWriteSetMarker", "sceAgcDriverWaitUntilSafeForRendering",
  /* libSceAgc.sprx from here on (NAGC_FIRST) */
  "sceAgcAcbAcquireMem", "sceAgcAcbAcquireMemGetSize", "sceAgcAcbAtomicGds", "sceAgcAcbAtomicGdsGetSize", "sceAgcAcbAtomicMem",
  "sceAgcAcbAtomicMemGetSize", "sceAgcAcbCondExec", "sceAgcAcbCondExecGetSize", "sceAgcAcbCopyData", "sceAgcAcbCopyDataGetSize",
  "sceAgcAcbDispatchIndirect", "sceAgcAcbDispatchIndirectGetSize", "sceAgcAcbDmaData", "sceAgcAcbDmaDataGetSize",
  "sceAgcAcbEventWrite", "sceAgcAcbEventWriteGetSize", "sceAgcAcbInitializeDefaultHardwareState", "sceAgcAcbJump",
  "sceAgcAcbJumpGetSize", "sceAgcAcbMemSemaphore", "sceAgcAcbPopMarker", "sceAgcAcbPrimeUtcl2", "sceAgcAcbPrimeUtcl2GetSize",
  "sceAgcAcbPushMarker", "sceAgcAcbQueueEndOfShaderActionGetSize", "sceAgcAcbResetQueue", "sceAgcAcbRewind",
  "sceAgcAcbRewindGetSize", "sceAgcAcbSetFlip", "sceAgcAcbSetMarker", "sceAgcAcbSetWorkloadComplete",
  "sceAgcAcbSetWorkloadsActive", "sceAgcAcbSetWorkloadStreamInactive", "sceAgcAcbWaitOnAddressGetSize", "sceAgcAcbWaitRegMem",
  "sceAgcAcbWaitUntilSafeForRendering", "sceAgcAcbWriteData",
};
#define NN (sizeof NAMES / sizeof NAMES[0])
#define NAGC_FIRST 116   /* the first libSceAgc name */
_Static_assert(NN == 116 + 37, "name lists");
/* The ones whose call sites are wanted. */
static const char *WANT[] = { "sceAgcDriverSubmitAcb", "sceAgcDriverSubmitMultiAcbs", "sceAgcDriverCreateQueue",
  "sceAgcDriverDestroyQueue", "sceAgcDriverSubmitDcb", "sceAgcDriverSubmitMultiDcbs", "sceAgcDriverSubmitCommandBuffer",
  "sceAgcDriverSubmitMultiCommandBuffers", "sceAgcDriverSubmitMultiCommandBuffersDirect", "sceAgcDriverAgrSubmitDcb",
  "sceAgcDriverAgrSubmitMultiDcbs", "sceAgcDriverSetupAsyncGraphics", "sceAgcAcbResetQueue", "sceAgcAcbInitializeDefaultHardwareState" };
#define NW (sizeof WANT / sizeof WANT[0])
/* The control: any of these bound means the data scan reached the import table. */
static const char *CONTROL[] = { "sceAgcDriverSubmitDcb", "sceAgcDriverSubmitMultiDcbs", "sceAgcDriverSubmitCommandBuffer",
  "sceAgcDriverSubmitMultiCommandBuffers", "sceAgcDriverSubmitMultiCommandBuffersDirect", "sceAgcDriverWaitUntilSafeForRendering" };
static const char *DUMPFN[] __attribute__((unused)) = { "sceAgcDriverSubmitAcb", "sceAgcDriverSubmitMultiAcbs", "sceAgcDriverCreateQueue",
  "sceAgcDriverDestroyQueue" };

static pid_t g_pid;
static intptr_t g_addr[NN];
static int g_stopped;   /* the game stopped or left during the probe: the scans ended early */
#define MAXSLOT 256
static struct { uint64_t slot, val; int name; } g_slot[MAXSLOT]; static int g_ns, g_ns_over;
#define MAXSTUB 64
static struct { uint64_t at, slot; int kind; } g_stub[MAXSTUB]; static int g_nstub, g_nstub_over;   /* kind 0 jmp [rip], 1 call [rip] */
#define MAXCALL 256
static struct { uint64_t at, target; int kind; } g_call[MAXCALL]; static int g_ncall, g_ncall_over;  /* kind 0 call rel32, 1 jmp rel32 */

static void hex(FILE *f, uint64_t a, const uint8_t *b, size_t n) {
  for (size_t i = 0; i < n; i += 16) { fprintf(f, "  %010lx:", (unsigned long)(a + i));
    for (size_t j = i; j < i + 16 && j < n; j++) fprintf(f, " %02x", b[j]);
    fprintf(f, "\n"); }
}
static void dump(FILE *f, uint64_t a, size_t n) {
  uint8_t *b = malloc(n); if (!b) return;
  int rc = kernel_proc_copyout(g_pid, a, b, n);
  fprintf(f, " @%#lx len %#lx rc=%d\n", (unsigned long)a, (unsigned long)n, rc);
  if (!rc) hex(f, a, b, n);
  free(b);
}
static int name_index(const char *s) { for (size_t i = 0; i < NN; i++) if (!strcmp(NAMES[i], s)) return (int)i; return -1; }
static int name_of(uint64_t v) { for (size_t i = 0; i < NN; i++) if (g_addr[i] > 0 && (uint64_t)g_addr[i] == v) return (int)i; return -1; }
static int wanted(int n) { if (n < 0) return 0; for (size_t i = 0; i < NW; i++) if (!strcmp(NAMES[n], WANT[i])) return 1; return 0; }
static int slot_wanted(uint64_t s) {
  if (s == LEAD_SLOT) return 1;
  for (int i = 0; i < g_ns; i++) if (g_slot[i].slot == s) return wanted(g_slot[i].name);
  return 0;
}
static int is_stub(uint64_t a) { for (int i = 0; i < g_nstub; i++) if (g_stub[i].at == a && g_stub[i].kind == 0) return 1; return 0; }

/* Unreadable chunks, coalesced into ranges for the log. */
static void bad_range(FILE *f, uint64_t *lo, uint64_t *hi, uint64_t a, int flush) {
  if (!flush && *hi == a) { *hi = a + CHUNK; return; }
  if (*hi > *lo) fprintf(f, "    unreadable %#lx..%#lx\n", (unsigned long)*lo, (unsigned long)*hi);
  *lo = a; *hi = flush ? a : a + CHUNK;
}
/* Walks [lo, hi) in chunks with 16 bytes of overlap; fn sees every offset once, with the bytes left to hi. */
static void scan_range(FILE *f, const char *what, uint64_t lo, uint64_t hi, void (*fn)(uint64_t at, const uint8_t *p, size_t left)) {
  uint8_t *b = malloc(CHUNK + 16); unsigned bad = 0; uint64_t blo = 0, bhi = 0; if (!b) return;
  for (uint64_t a = lo; a < hi && !g_stopped; a += CHUNK) {
    size_t n = CHUNK + 16; if (a + n > hi) n = hi - a;
    int rc = kernel_proc_copyout(g_pid, a, b, n);
    if (rc && !PROBE_HELD(g_pid) && n > CHUNK) { n = CHUNK; rc = kernel_proc_copyout(g_pid, a, b, n); }   /* the next chunk unreadable */
    if (rc) {
      if (PROBE_HELD(g_pid)) { g_stopped = 1; break; }
      bad++; bad_range(f, &blo, &bhi, a, 0); continue;
    }
    size_t m = n < CHUNK ? n : CHUNK;
    for (size_t i = 0; i < m; i++) fn(a + i, b + i, n - i);
  }
  bad_range(f, &blo, &bhi, 0, 1);
  fprintf(f, "  (%s scan %#lx..%#lx: %u chunks unreadable%s)\n", what, (unsigned long)lo, (unsigned long)hi, bad,
          g_stopped ? "; STOPPED: the game stopped or is leaving" : "");
  free(b);
}
static void find_slots(uint64_t at, const uint8_t *p, size_t left) {
  if ((at & 7) || left < 8) return;
  uint64_t v; memcpy(&v, p, 8); int n = name_of(v); if (n < 0) return;
  if (g_ns >= MAXSLOT) { g_ns_over++; return; }
  g_slot[g_ns].slot = at; g_slot[g_ns].val = v; g_slot[g_ns].name = n; g_ns++;
}
static void find_stubs(uint64_t at, const uint8_t *p, size_t left) {
  if (left < 6 || p[0] != 0xff || (p[1] != 0x25 && p[1] != 0x15)) return;
  int32_t d; memcpy(&d, p + 2, 4); uint64_t slot = at + 6 + (int64_t)d;
  if (!slot_wanted(slot)) return;
  if (g_nstub >= MAXSTUB) { g_nstub_over++; return; }
  g_stub[g_nstub].at = at; g_stub[g_nstub].slot = slot; g_stub[g_nstub].kind = p[1] == 0x15; g_nstub++;
}
static void find_calls(uint64_t at, const uint8_t *p, size_t left) {
  if (left < 5 || (p[0] != 0xe8 && p[0] != 0xe9)) return;
  int32_t d; memcpy(&d, p + 1, 4); uint64_t t = at + 5 + (int64_t)d;
  if (t < BASE || t >= TEXT_END || !is_stub(t)) return;
  if (g_ncall >= MAXCALL) { g_ncall_over++; return; }
  g_call[g_ncall].at = at; g_call[g_ncall].target = t; g_call[g_ncall].kind = p[0] == 0xe9; g_ncall++;
}
static const char *slot_name(uint64_t s) {
  for (int i = 0; i < g_ns; i++) if (g_slot[i].slot == s && g_slot[i].name >= 0) return NAMES[g_slot[i].name];
  return s == LEAD_SLOT ? "(lead slot 0xa3eb488)" : "?";
}
static int control_found(void) {
  for (size_t k = 0; k < sizeof CONTROL / sizeof CONTROL[0]; k++) {
    int n = name_index(CONTROL[k]);
    for (int i = 0; i < g_ns; i++) if (g_slot[i].name == n) return 1;
  }
  return 0;
}

#ifndef ACBPROBE_HOST
static void resolve(FILE *f, const char *lib, size_t first, size_t end, intptr_t *mb_out) {
  uint32_t h = 0; int hrc = kernel_dynlib_handle(g_pid, lib, &h);
  intptr_t mb = hrc ? 0 : kernel_dynlib_mapbase_addr(g_pid, h); int found = 0;
  for (size_t i = first; i < end; i++) { g_addr[i] = hrc ? 0 : kernel_dynlib_dlsym(g_pid, h, NAMES[i]); if (g_addr[i] > 0) found++; }
  fprintf(f, "%s: handle rc=%d h=%u mapbase=%#lx, resolved %d of %zu names\n", lib, hrc, h, (unsigned long)mb, found, end - first);
  for (size_t i = first; i < end; i++) if (g_addr[i] > 0) fprintf(f, "  %#lx +%#lx %s\n", (unsigned long)g_addr[i], (unsigned long)(g_addr[i] - mb), NAMES[i]);
  *mb_out = mb;
}

int main(void) {
  FILE *f = fopen("/data/lpz/acbprobe.txt", "w"); if (!f) return 1;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t game = -1;
  sysctl(mib, 4, NULL, &sz, NULL, 0); sz += 32768; char *pl = malloc(sz);
  if (pl && !sysctl(mib, 4, pl, &sz, NULL, 0))
    for (char *p = pl; p < pl + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; if (ki->ki_structsize <= 0) break; p += ki->ki_structsize;
      app_info_t ai; memset(&ai, 0, sizeof ai);
      if (!strcmp(ki->ki_comm, "eboot.bin") && !sceKernelGetAppInfo(ki->ki_pid, &ai) && strstr(ai.title_id, "38500")) game = ki->ki_pid; }
  free(pl);
  fprintf(f, "acbprobe: game pid=%d\n", game); fflush(f);
  if (game <= 0 || lpz_game_blocked(game)) { fprintf(f, "acbprobe: no running game, nothing read\n"); fclose(f); return 0; }
  g_pid = game;

  /* 1. the libraries and every name */
  intptr_t mb = 0, mb_agc = 0;
  resolve(f, "libSceAgcDriver.sprx", 0, NAGC_FIRST, &mb);
  resolve(f, "libSceAgc.sprx", NAGC_FIRST, NN, &mb_agc);
  fflush(f);

  /* 2. bound imports and kept pointers */
  scan_range(f, "data", DATA_LO, DATA_HI, find_slots);
  fprintf(f, "qwords equal to a resolved name: %d%s\n", g_ns, g_ns_over ? " (list full, more not kept)" : "");
  for (int i = 0; i < g_ns; i++) fprintf(f, "  slot %#lx (image %#lx) = %#lx %s\n", (unsigned long)g_slot[i].slot,
          (unsigned long)(g_slot[i].slot - BASE), (unsigned long)g_slot[i].val, NAMES[g_slot[i].name]);
  fprintf(f, "CONTROL %s: %s\n", control_found() ? "ok" : "FAILED",
          control_found() ? "a submission function is bound, the scan reached the imports"
                          : "no submission function found; the scan missed the imports, conclude nothing from absence");
  uint64_t lead = 0, rate = 0;
  int lrc = kernel_proc_copyout(game, LEAD_SLOT, &lead, 8), rrc = kernel_proc_copyout(game, RATE_SLOT, &rate, 8);
  int ln = name_of(lead);
  fprintf(f, "lead slot %#lx rc=%d = %#lx (%s)\n", LEAD_SLOT, lrc, (unsigned long)lead,
          ln >= 0 ? NAMES[ln] : (lead >= BASE && lead < TEXT_END) ? "points into the game's code: not bound yet?" : "not a resolved name");
  fprintf(f, "control: flip-rate slot %#lx rc=%d = %#lx\n", RATE_SLOT, rrc, (unsigned long)rate);
  fprintf(f, "  around the lead slot:"); dump(f, LEAD_SLOT - 0x40, 0x80);
  fflush(f);

  /* 3. stubs through the wanted slots, then the calls to them */
  if (!g_stopped) scan_range(f, "code (stubs)", BASE, TEXT_END, find_stubs);
  fprintf(f, "stubs through wanted slots: %d%s\n", g_nstub, g_nstub_over ? " (list full)" : "");
  for (int i = 0; i < g_nstub; i++) {
    fprintf(f, "  stub %#lx (image %#lx) %s [%#lx] %s\n", (unsigned long)g_stub[i].at, (unsigned long)(g_stub[i].at - BASE),
            g_stub[i].kind ? "call" : "jmp", (unsigned long)g_stub[i].slot, slot_name(g_stub[i].slot));
    if (g_stub[i].kind) { fprintf(f, "  direct call site:"); dump(f, g_stub[i].at - CTX_BEFORE, CTX_BEFORE + CTX_AFTER); }
    else { fprintf(f, "  stub bytes:"); dump(f, g_stub[i].at, 16); }
  }
  fflush(f);
  if (!g_stopped && g_nstub) scan_range(f, "code (calls)", BASE, TEXT_END, find_calls);
  fprintf(f, "calls and jumps to those stubs: %d%s\n", g_ncall, g_ncall_over ? " (list full)" : "");
  for (int i = 0; i < g_ncall; i++) {
    uint64_t s = 0; for (int j = 0; j < g_nstub; j++) if (g_stub[j].at == g_call[i].target) s = g_stub[j].slot;
    fprintf(f, "  %s at %#lx (image %#lx) -> stub %#lx %s\n", g_call[i].kind ? "jmp" : "call", (unsigned long)g_call[i].at,
            (unsigned long)(g_call[i].at - BASE), (unsigned long)g_call[i].target, slot_name(s));
    dump(f, g_call[i].at - CTX_BEFORE, CTX_BEFORE + CTX_AFTER);
  }
  fflush(f);

  /* 4. the library's own entry of the ACB and queue functions */
  for (size_t k = 0; k < sizeof DUMPFN / sizeof DUMPFN[0]; k++) {
    int i = name_index(DUMPFN[k]);
    if (i >= 0 && g_addr[i] > 0) { fprintf(f, "%s:", NAMES[i]); dump(f, g_addr[i], 512); }
  }
  fprintf(f, "acbprobe: %s\n", g_stopped ? "ended early, the game stopped or is leaving" : "done");
  fclose(f); return 0;
}
#endif

/* SPDX-License-Identifier: GPL-3.0-or-later
 * Linux host test for tools/recon/acbprobe.c's scans, on a fake game memory: zeros with a few patches, small code and
 * data ranges, one unreadable chunk. Checks a stub and a call that straddle a 64 KiB chunk boundary, the `call [rip]`
 * form, a stub at the very end of the code, slots at the end of a chunk and of the range, an unaligned qword (not a
 * slot), a call to a non-stub, the unreadable range in the log, and a game that stops during a scan.
 *   cc -O2 -Wall -Werror -o /tmp/test-acbprobe tools/recon/test-acbprobe.c && /tmp/test-acbprobe */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/types.h>
#define ACBPROBE_HOST
#define TEXT_END (0x400000UL + 0x30000UL)
#define DATA_LO  (0x400000UL + 0x40000UL)
#define DATA_HI  (0x400000UL + 0x70000UL)
static int g_held_after = -1;   /* the copyout number from which the game counts as stopped (-1: never) */
static int g_copies;
static int g_held;
#define PROBE_HELD(pid) ((void)(pid), g_held)
static int kernel_proc_copyout(pid_t pid, intptr_t addr, void *buf, size_t len);
#include "acbprobe.c"

struct patch { uint64_t at; uint8_t b[8]; size_t n; };
static struct patch P[32]; static int NP;
static void put(uint64_t at, const uint8_t *b, size_t n) { P[NP].at = at; memcpy(P[NP].b, b, n); P[NP].n = n; NP++; }
static void put_q(uint64_t at, uint64_t v) { put(at, (const uint8_t *)&v, 8); }
static void put_ripx(uint64_t at, uint8_t op2, uint64_t slot) {   /* ff 25 / ff 15 disp32 */
  int32_t d = (int32_t)(slot - (at + 6)); uint8_t b[6] = {0xff, op2}; memcpy(b + 2, &d, 4); put(at, b, 6);
}
static void put_rel(uint64_t at, uint8_t op, uint64_t t) {         /* e8 / e9 rel32 */
  int32_t d = (int32_t)(t - (at + 5)); uint8_t b[5] = {op}; memcpy(b + 1, &d, 4); put(at, b, 5);
}
#define BAD_LO (BASE + 0x50000UL)
#define BAD_HI (BASE + 0x60000UL)
static int kernel_proc_copyout(pid_t pid, intptr_t addr, void *buf, size_t len) {
  (void)pid; g_copies++;
  if (g_held_after >= 0 && g_copies > g_held_after) { g_held = 1; return -1; }
  if ((uint64_t)addr < BAD_HI && (uint64_t)addr + len > BAD_LO) return -1;
  memset(buf, 0, len);
  for (int i = 0; i < NP; i++) for (size_t j = 0; j < P[i].n; j++) {
    uint64_t a = P[i].at + j; if (a >= (uint64_t)addr && a < (uint64_t)addr + len) ((uint8_t *)buf)[a - addr] = P[i].b[j];
  }
  return 0;
}

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)
static int slot_at(uint64_t s) { for (int i = 0; i < g_ns; i++) if (g_slot[i].slot == s) return g_slot[i].name; return -2; }
static int stub_at(uint64_t a, int kind) { for (int i = 0; i < g_nstub; i++) if (g_stub[i].at == a && g_stub[i].kind == kind) return 1; return 0; }
static int call_at(uint64_t a, int kind) { for (int i = 0; i < g_ncall; i++) if (g_call[i].at == a && g_call[i].kind == kind) return 1; return 0; }
static void reset(void) {
  memset(g_addr, 0, sizeof g_addr); g_ns = g_ns_over = g_nstub = g_nstub_over = g_ncall = g_ncall_over = 0;
  g_stopped = 0; g_held = 0; g_copies = 0; g_held_after = -1;
}

int main(void) {
  char *log = NULL; size_t logn = 0; FILE *f = open_memstream(&log, &logn);
  int i_dcb = name_index("sceAgcDriverSubmitDcb"), i_acb = name_index("sceAgcDriverSubmitAcb");
  int i_cq = name_index("sceAgcDriverCreateQueue"), i_rq = name_index("sceAgcAcbResetQueue");
  CHECK(i_dcb >= 0 && i_acb >= 0 && i_cq >= 0 && i_rq >= NAGC_FIRST, "names");
  reset();
  g_addr[i_dcb] = 0x900001000; g_addr[i_acb] = 0x900002000; g_addr[i_cq] = 0x900003000; g_addr[i_rq] = 0x900004000;
  uint64_t s_acb = DATA_LO + CHUNK - 8, s_dcb = DATA_LO + 0x100, s_cq = DATA_HI - 8, s_rq = BAD_LO + 0x40;
  put_q(s_acb, 0x900002000); put_q(s_dcb, 0x900001000); put_q(s_cq, 0x900003000);
  put_q(s_rq, 0x900004000);                    /* inside the unreadable chunk: must not be found */
  put_q(DATA_LO + 0x203, 0x900002000);         /* unaligned: not a slot */
  uint64_t st_acb = BASE + CHUNK - 3, st_cq = BASE + 0x100, st_dcb = TEXT_END - 6;
  put_ripx(st_acb, 0x25, s_acb); put_ripx(st_cq, 0x15, s_cq); put_ripx(st_dcb, 0x25, s_dcb);
  put_ripx(BASE + 0x700, 0x25, DATA_LO + 0x300);   /* a stub through a slot nobody wants */
  uint64_t c_acb = BASE + 2 * CHUNK - 2, c_dcb = BASE + 0x500, c_none = BASE + 0x600;
  put_rel(c_acb, 0xe8, st_acb); put_rel(c_dcb, 0xe9, st_dcb); put_rel(c_none, 0xe8, BASE + 0x700 + 1);

  scan_range(f, "data", DATA_LO, DATA_HI, find_slots);
  CHECK(g_ns == 3, "slots %d", g_ns);
  CHECK(slot_at(s_acb) == i_acb, "SubmitAcb slot at a chunk's end");
  CHECK(slot_at(s_dcb) == i_dcb, "SubmitDcb slot");
  CHECK(slot_at(s_cq) == i_cq, "CreateQueue slot at the range's end");
  CHECK(slot_at(s_rq) == -2, "slot in the unreadable chunk");
  CHECK(control_found(), "control");
  scan_range(f, "code (stubs)", BASE, TEXT_END, find_stubs);
  CHECK(g_nstub == 3, "stubs %d", g_nstub);
  CHECK(stub_at(st_acb, 0), "jmp stub across a chunk boundary");
  CHECK(stub_at(st_cq, 1), "call [rip] form");
  CHECK(stub_at(st_dcb, 0), "jmp stub at the code's end");
  scan_range(f, "code (calls)", BASE, TEXT_END, find_calls);
  CHECK(g_ncall == 2, "calls %d", g_ncall);
  CHECK(call_at(c_acb, 0), "call across a chunk boundary");
  CHECK(call_at(c_dcb, 1), "jmp rel32");
  CHECK(!call_at(c_none, 0), "a call to a non-stub");
  CHECK(!g_stopped, "not stopped");
  fflush(f);
  char want[96]; snprintf(want, sizeof want, "unreadable %#lx..%#lx", (unsigned long)BAD_LO, (unsigned long)BAD_HI);
  CHECK(strstr(log, want) != NULL, "the log names the unreadable range: %s", log);

  /* the game stops during the data scan: the scan ends and says so, nothing after it runs */
  reset();
  g_addr[i_dcb] = 0x900001000; g_held_after = 1;
  scan_range(f, "data", DATA_LO, DATA_HI, find_slots);
  CHECK(g_stopped, "stopped");
  CHECK(g_copies == 2, "no copy after the stop (%d)", g_copies);
  fflush(f);
  CHECK(strstr(log, "STOPPED") != NULL, "the log says STOPPED");

  /* no control bound: control_found is 0 */
  reset();
  g_addr[i_acb] = 0x900002000;
  scan_range(f, "data", DATA_LO, DATA_HI, find_slots);
  CHECK(g_ns == 1 && !control_found(), "control without a submission slot (%d)", g_ns);
  fclose(f); free(log);
  printf("%s (%d failed)\n", fails ? "FAILED" : "ok", fails);
  return fails != 0;
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
/* LPZ recon - read-only and quick: the third-buffer registration record (mkcave3.py) and the frame-gen state of the
 * running game, written to /data/lpz/state3.txt. Never writes to the game. */
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <ps5/kernel.h>
typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
#define BASE 0x400000UL
int main(void) {
  FILE *f = fopen("/data/lpz/state3.txt", "w"); if (!f) return 1;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t game = -1;
  sysctl(mib, 4, NULL, &sz, NULL, 0); sz += 32768; char *pl = malloc(sz);
  if (pl && !sysctl(mib, 4, pl, &sz, NULL, 0))
    for (char *p = pl; p < pl + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; if (ki->ki_structsize <= 0) break; p += ki->ki_structsize;
      app_info_t ai; memset(&ai, 0, sizeof ai);
      if (!strcmp(ki->ki_comm, "eboot.bin") && !sceKernelGetAppInfo(ki->ki_pid, &ai) && strstr(ai.title_id, "38500")) game = ki->ki_pid; }
  fprintf(f, "game pid=%d\n", game);
  if (game > 0) {
    uint32_t st[32]; memset(st, 0, sizeof st);
    int rc = kernel_proc_copyout(game, BASE + 0xE7C6F80, st, sizeof st);
    fprintf(f, "record rc=%d: state=%u index=%u va=%#lx phys=%#lx rc_alloc=%#x rc_map=%#x count=%u ours=%u\n", rc, st[0], st[1],
            *(unsigned long *)&st[2], *(unsigned long *)&st[4], st[6], st[7], st[8], st[9]);
    fprintf(f, "  calls=%u format=%u first handle=%#x set=%u start=%u appended=%u options=%#x\n", st[10], st[11], st[28], st[29] & 0xffff, st[29] >> 16, st[30], st[31]);
    fprintf(f, "  attribute:"); for (int i = 12; i < 28; i++) fprintf(f, " %08x", st[i]); fprintf(f, "\n");
    uint64_t tb[16]; memset(tb, 0, sizeof tb); kernel_proc_copyout(game, BASE + 0xE3BEE20, tb, sizeof tb);
    for (int i = 0; i < 4; i++) fprintf(f, "  table[%d] = %#lx %#lx %#lx %#lx\n", i, tb[i * 4], tb[i * 4 + 1], tb[i * 4 + 2], tb[i * 4 + 3]);
    uint32_t cnt = 0; uint8_t fmt = 0, h1[5], h2[5]; kernel_proc_copyout(game, BASE + 0xE7BBAC4, &cnt, 4); kernel_proc_copyout(game, BASE + 0xE7BBA94, &fmt, 1);
    kernel_proc_copyout(game, BASE + 0x851e0d5, h1, 5); kernel_proc_copyout(game, BASE + 0x852213b, h2, 5);
    fprintf(f, "  game count=%u format=%u register call=%02x%02x%02x%02x%02x flip call=%02x%02x%02x%02x%02x\n", cnt, fmt, h1[0], h1[1], h1[2], h1[3], h1[4], h2[0], h2[1], h2[2], h2[3], h2[4]);
    uint64_t ms[8]; memset(ms, 0, sizeof ms); kernel_proc_copyout(game, 0xEBC7000UL, ms, sizeof ms);
    fprintf(f, "  frame-gen state: magic=%#lx\n", ms[0]);
  }
  fclose(f); return 0;
}

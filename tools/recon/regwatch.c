/* SPDX-License-Identifier: GPL-3.0-or-later */
/* LPZ recon - read-only: is the memory LPZ borrows inside the game really unused?
 * Samples the frame-gen state page and the code area of the injected routine several times and
 * writes to /data/lpz/regwatch.txt, per 0x100-byte row: bytes that are not zero in the first sample
 * and bytes that changed between samples. Also prints the page protections. */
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
#define SAMPLES 8
static const struct { uint64_t addr, len; const char *what; } R[] = {
  {0xEBC4000, 0x4000, "last data page (frame-gen state at 0xEBC7000, registration record at 0xEBC6F80)"},
  {0x9368000, 0x4000, "last code page (stubs, injected routine, cave at 0x936BC00)"},
};
int main(void) {
  FILE *f = fopen("/data/lpz/regwatch.txt", "w"); if (!f) return 1;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t game = -1;
  sysctl(mib, 4, NULL, &sz, NULL, 0); sz += 32768; char *pl = malloc(sz);
  if (pl && !sysctl(mib, 4, pl, &sz, NULL, 0))
    for (char *p = pl; p < pl + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; if (ki->ki_structsize <= 0) break; p += ki->ki_structsize;
      app_info_t ai; memset(&ai, 0, sizeof ai);
      if (!strcmp(ki->ki_comm, "eboot.bin") && !sceKernelGetAppInfo(ki->ki_pid, &ai) && strstr(ai.title_id, "38500")) game = ki->ki_pid; }
  fprintf(f, "game pid=%d\n", game);
  if (game <= 0) { fclose(f); return 1; }
  for (unsigned r = 0; r < sizeof R / sizeof R[0]; r++) {
    uint64_t n = R[r].len; uint8_t *first = malloc(n), *cur = malloc(n), *chg = calloc(n, 1);
    fprintf(f, "== %#lx len %#lx: %s\n", (unsigned long)R[r].addr, (unsigned long)n, R[r].what);
    for (uint64_t pg = R[r].addr & ~0x3fffUL; pg < R[r].addr + n; pg += 0x4000)
      fprintf(f, "  page %#lx prot=%d\n", (unsigned long)pg, kernel_get_vmem_protection(game, pg, 0x4000));
    int rc = kernel_proc_copyout(game, R[r].addr, first, n);
    fprintf(f, "  read rc=%d\n", rc);
    if (rc) { free(first); free(cur); free(chg); continue; }
    for (int s = 1; s < SAMPLES; s++) {
      usleep(700000);
      if (kernel_proc_copyout(game, R[r].addr, cur, n)) { fprintf(f, "  sample %d failed\n", s); break; }
      for (uint64_t i = 0; i < n; i++) if (cur[i] != first[i]) chg[i] = 1;
    }
    for (uint64_t row = 0; row < n; row += 0x100) {
      unsigned nz = 0, ch = 0;
      for (uint64_t i = row; i < row + 0x100 && i < n; i++) { nz += first[i] != 0; ch += chg[i]; }
      if (nz || ch) fprintf(f, "  %010lx: nonzero=%u changed=%u\n", (unsigned long)(R[r].addr + row), nz, ch);
    }
    /* the rows LPZ itself uses, in full, when they hold anything */
    for (uint64_t i = 0; i < n; i += 16) {
      uint64_t a = R[r].addr + i; int any = 0;
      for (int j = 0; j < 16; j++) any |= first[i + j] | chg[i + j];
      if (!any || !((a >= 0xEBC6F00 && a < 0xEBC8000) || (a >= 0x9369300 && a < 0x936A400))) continue;
      fprintf(f, "  %010lx:", (unsigned long)a);
      for (int j = 0; j < 16; j++) fprintf(f, " %02x%c", first[i + j], chg[i + j] ? '*' : ' ');
      fprintf(f, "\n");
    }
    free(first); free(cur); free(chg);
  }
  fclose(f); return 0;
}

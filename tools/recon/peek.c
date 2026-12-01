/* SPDX-License-Identifier: GPL-3.0-or-later */
/* LPZ recon - read-only: hex dump of small ranges of the running game's memory to /data/lpz/peek.txt.
 * Ranges come from /data/lpz/peek.cfg, one "address length" pair per line (hex, absolute addresses). */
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
int main(void) {
  FILE *f = fopen("/data/lpz/peek.txt", "w"); if (!f) return 1;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t game = -1;
  sysctl(mib, 4, NULL, &sz, NULL, 0); sz += 32768; char *pl = malloc(sz);
  if (pl && !sysctl(mib, 4, pl, &sz, NULL, 0))
    for (char *p = pl; p < pl + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; if (ki->ki_structsize <= 0) break; p += ki->ki_structsize;
      app_info_t ai; memset(&ai, 0, sizeof ai);
      if (!strcmp(ki->ki_comm, "eboot.bin") && !sceKernelGetAppInfo(ki->ki_pid, &ai) && strstr(ai.title_id, "38500")) game = ki->ki_pid; }
  fprintf(f, "game pid=%d\n", game);
  FILE *c = fopen("/data/lpz/peek.cfg", "r");
  if (game > 0 && c) {
    char l[128]; unsigned long a, n;
    while (fgets(l, sizeof l, c)) {
      if (sscanf(l, "%lx %lx", &a, &n) != 2 || n > 0x10000) continue;
      uint8_t *b = malloc(n); int rc = kernel_proc_copyout(game, a, b, n);
      fprintf(f, "@%#lx len %#lx rc=%d\n", a, n, rc);
      if (!rc) for (unsigned long i = 0; i < n; i += 16) { fprintf(f, "  %010lx:", a + i); for (unsigned long j = i; j < i + 16 && j < n; j++) fprintf(f, " %02x", b[j]); fprintf(f, "\n"); }
      free(b);
    }
  }
  if (c) fclose(c);
  fclose(f); return 0;
}

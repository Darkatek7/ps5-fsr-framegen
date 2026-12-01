/* SPDX-License-Identifier: GPL-3.0-or-later */
/* LPZ HDR recon - read-only: copies data out of the running game (PPSA38500) and writes /data/lpz/hdrscan*.  Never writes to the game. */
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <sys/stat.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <unistd.h>
#include <time.h>
#include <ps5/kernel.h>
typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
#define BASE 0x400000UL
static FILE *f;
static void *proc_list(size_t *psz) {
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) return NULL;
  sz += 32 * 1024; void *buf = malloc(sz);
  if (!buf || sysctl(mib, 4, buf, &sz, NULL, 0)) { free(buf); return NULL; }
  *psz = sz; return buf;
}
static void files_of(pid_t pid) {
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_FILEDESC, pid}; size_t sz = 0;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) { fprintf(f, "    (filedesc: erro)\n"); return; }
  sz = sz * 2 + 4096; char *b = malloc(sz);
  if (!b || sysctl(mib, 4, b, &sz, NULL, 0)) { free(b); fprintf(f, "    (filedesc: erro 2)\n"); return; }
  for (char *p = b; p < b + sz;) { struct kinfo_file *k = (struct kinfo_file *)p; if (k->kf_structsize <= 0) break; p += k->kf_structsize;
    if (k->kf_path[0]) fprintf(f, "    fd %d type %d %s\n", k->kf_fd, k->kf_type, k->kf_path); }
  free(b);
}
static void hexdump(pid_t pid, uint64_t addr, size_t len, const char *what) {
  uint8_t *b = malloc(len); if (!b) return;
  int rc = kernel_proc_copyout(pid, addr, b, len);
  fprintf(f, "%s @%#lx len %#zx rc=%d\n", what, addr, len, rc);
  if (!rc) for (size_t i = 0; i < len; i += 16) { fprintf(f, "  %08lx:", addr + i); for (size_t j = i; j < i + 16 && j < len; j++) fprintf(f, " %02x", b[j]); fprintf(f, "\n"); }
  free(b);
}
static void dumpfile(pid_t pid, uint64_t addr, size_t len, const char *path) {
  uint8_t *b = malloc(len); if (!b) return;
  int rc = kernel_proc_copyout(pid, addr, b, len);
  if (!rc) { FILE *o = fopen(path, "wb"); if (o) { fwrite(b, 1, len, o); fclose(o); } }
  fprintf(f, "dump %s @%#lx len %#zx rc=%d\n", path, addr, len, rc);
  free(b);
}
struct cand { uint64_t base; uint32_t fmt, sw, w, h, n, d[8]; };
static struct cand c[1024]; static int nc;
struct hit { uint32_t d[8]; uint32_t n; uint64_t first; };
static struct hit hits[256]; static int nh;
int main(void) {
  mkdir("/data/lpz", 0777);
  f = fopen("/data/lpz/hdrscan.txt", "w"); if (!f) return 1;
  setvbuf(f, NULL, _IONBF, 0);
  size_t sz = 0; char *pl = proc_list(&sz); pid_t game = -1;
  fprintf(f, "== processos (payloads e jogo)\n");
  for (char *p = pl; pl && p < pl + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; if (ki->ki_structsize <= 0) break; p += ki->ki_structsize;
    int isgame = 0;
    if (!strcmp(ki->ki_comm, "eboot.bin")) { app_info_t ai; memset(&ai, 0, sizeof ai);
      if (!sceKernelGetAppInfo(ki->ki_pid, &ai)) { fprintf(f, "  pid %d eboot.bin title=%s\n", ki->ki_pid, ai.title_id); if (strstr(ai.title_id, "38500")) { game = ki->ki_pid; isgame = 1; } } }
    if (!strcmp(ki->ki_comm, "payload.elf") || isgame) { fprintf(f, "  pid %d %s start=%ld\n", ki->ki_pid, ki->ki_comm, (long)ki->ki_start.tv_sec); if (!isgame) files_of(ki->ki_pid); }
  }
  free(pl);
  fprintf(f, "== jogo pid=%d\n", game);
  if (game < 0) { fclose(f); return 0; }
  hexdump(game, BASE + 0xE7BBA80, 0x80, "formato/contagem");
  hexdump(game, BASE + 0xE3BEE20, 0x100, "tabela de buffers (8 x 32)");
  hexdump(game, BASE + 0xE7C6F80, 0x80, "estado do 3o buffer");
  hexdump(game, BASE + 0x851e0d5, 5, "gancho registro");
  hexdump(game, BASE + 0x852213b, 5, "gancho flip");
  dumpfile(game, BASE + 0x851d000, 0x6000, "/data/lpz/hdrscan_code_851d000.bin");
  dumpfile(game, BASE + 0xE7BB000, 0x2000, "/data/lpz/hdrscan_data_e7bb000.bin");
  dumpfile(game, BASE + 0xE3BE000, 0x2000, "/data/lpz/hdrscan_data_e3be000.bin");
  uint64_t gb[8]; for (int i = 0; i < 8; i++) { uint64_t e[4] = {0}; kernel_proc_copyout(game, BASE + 0xE3BEE20 + i * 32, e, 32); gb[i] = e[0]; }
  /* varredura dos descritores T# (como o ext_scan do LPZ) */
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_VMMAP, game}; size_t msz = 0;
  if (sysctl(mib, 4, NULL, &msz, NULL, 0)) { fprintf(f, "vmmap erro\n"); fclose(f); return 0; }
  msz = msz * 4 / 3; char *map = malloc(msz);
  if (!map || sysctl(mib, 4, map, &msz, NULL, 0)) { fprintf(f, "vmmap erro 2\n"); fclose(f); return 0; }
  const uint32_t CH = 1 << 20; uint8_t *buf = malloc(CH); time_t t0 = time(NULL); uint64_t total = 0;
  fprintf(f, "== mapa de memoria (regioes >= 16 MiB ou que contem os buffers)\n");
  for (char *p = map; p < map + msz;) { struct kinfo_vmentry *e = (struct kinfo_vmentry *)p; if (e->kve_structsize <= 0) break; p += e->kve_structsize;
    uint64_t len = e->kve_end - e->kve_start; int has = 0;
    for (int i = 0; i < 8; i++) if (gb[i] >= e->kve_start && gb[i] < e->kve_end) has = 1;
    if (len >= (16u << 20) || has) fprintf(f, "  %#lx-%#lx %6lu MiB prot %x type %d %s%s\n", e->kve_start, e->kve_end, len >> 20, e->kve_protection, e->kve_type, has ? "[buffer de tela] " : "", e->kve_path);
  }
  for (char *p = map; buf && p < map + msz;) { struct kinfo_vmentry *e = (struct kinfo_vmentry *)p; if (e->kve_structsize <= 0) break; p += e->kve_structsize;
    uint64_t len = e->kve_end - e->kve_start;
    if (!(e->kve_protection & 1) || len > (2ULL << 30) || e->kve_start < 0x1000000000ULL || e->kve_start >= 0x1100000000ULL) continue;
    for (uint64_t off = 0; off < len; off += CH) {
      uint32_t n = len - off < CH ? (uint32_t)(len - off) : CH;
      if (kernel_proc_copyout(game, e->kve_start + off, buf, n)) break;
      total += n;
      const uint32_t *wv = (const uint32_t *)buf;
      for (uint32_t i = 0; i + 8 <= n / 4; i++) {
        uint32_t w1 = wv[i + 1], w2 = wv[i + 2], w3 = wv[i + 3];
        uint64_t base = ((uint64_t)wv[i] << 8) | ((uint64_t)(w1 & 0xff) << 40);
        int isdisp = 0; for (int q = 0; q < 8; q++) if (gb[q] && base == gb[q]) isdisp = 1;
        if (isdisp && wv[i]) {                      /* qualquer descritor que aponta para um buffer de tela */
          int j; for (j = 0; j < nh; j++) if (!memcmp(hits[j].d, wv + i, 32)) { hits[j].n++; break; }
          if (j == nh && nh < 256) { memcpy(hits[nh].d, wv + i, 32); hits[nh].n = 1; hits[nh].first = e->kve_start + off + i * 4ULL; nh++; }
        }
        if ((w3 >> 28) != 9) continue;
        uint32_t fmt = (w1 >> 20) & 0x1ff, sw = (w3 >> 20) & 0x1f;
        uint32_t w = ((w2 & 0x3fff) << 2 | w1 >> 30) + 1, h = ((w2 >> 14) & 0x3fff) + 1;
        if (w < 1280 || h < 720 || w > 3840 || h > 2160 || (long)w * 9 - (long)h * 16 > (long)w / 8 || (long)h * 16 - (long)w * 9 > (long)w / 8) continue;
        if (base < 0x1000000000ULL || base >= 0x1100000000ULL) continue;
        int j; for (j = 0; j < nc; j++) if (c[j].base == base && c[j].fmt == fmt) { c[j].n++; break; }
        if (j == nc && nc < 1024) { c[nc] = (struct cand){base, fmt, sw, w, h, 1, {0}}; memcpy(c[nc].d, wv + i, 32); nc++; }
      }
    }
    if (time(NULL) - t0 > 90) { fprintf(f, "(varredura cortada em 90 s)\n"); break; }
  }
  fprintf(f, "== varredura: %.0f MiB em %ld s\n", total / 1048576.0, (long)(time(NULL) - t0));
  fprintf(f, "== descritores que apontam para buffers de tela: %d\n", nh);
  for (int j = 0; j < nh; j++) { fprintf(f, "  n=%-5u em %#lx:", hits[j].n, hits[j].first); for (int q = 0; q < 8; q++) fprintf(f, " %08x", hits[j].d[q]); fprintf(f, "\n"); }
  fprintf(f, "== texturas de tela (>= 2 referencias): %d candidatas\n", nc);
  for (int j = 0; j < nc; j++) if (c[j].n >= 2) { fprintf(f, "  base=%#lx fmt=%u sw=%u %ux%u n=%u :", c[j].base, c[j].fmt, c[j].sw, c[j].w, c[j].h, c[j].n); for (int q = 0; q < 8; q++) fprintf(f, " %08x", c[j].d[q]); fprintf(f, "\n"); }
  fprintf(f, "== fim\n"); fclose(f);
  return 0;
}

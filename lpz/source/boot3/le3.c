/* Menoli regtest - injector. Log in /data/menoli/regtest.txt */
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <unistd.h>
#include <ps5/kernel.h>
typedef struct { uint32_t app_id; uint64_t u1; uint32_t app_type; char title_id[10]; char u2[0x3c]; } app_info_t;
int sceKernelGetAppInfo(pid_t pid, app_info_t *info);
int sceNotificationSend(int userId, bool isLogged, const char *payload);
static void notify(const char *msg) {
  char buf[512];
  snprintf(buf, sizeof buf, "{\"rawData\":{\"viewTemplateType\":\"InteractiveToastTemplateB\",\"channelType\":\"Downloads\",\"useCaseId\":\"IDC\",\"toastOverwriteType\":\"No\",\"isImmediate\":true,\"priority\":100,\"viewData\":{\"message\":{\"body\":\"%s\"}},\"platformViews\":{}},\"createdDateTime\":\"2026-01-01T00:00:00.000Z\",\"expirationDuration\":0,\"queueType\":\"NotificationQueue\",\"viewTemplateType\":\"InteractiveToastTemplateB\",\"localNotificationId\":\"menoli\"}", msg);
  sceNotificationSend(0xFE, true, buf);
}
static pid_t find_game(void) {
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PROC, 0}; size_t sz = 0; pid_t found = -1;
  if (sysctl(mib, 4, NULL, &sz, NULL, 0)) return -1;
  void *buf = malloc(sz); if (!buf || sysctl(mib, 4, buf, &sz, NULL, 0)) return -1;
  for (char *p = buf; p < (char *)buf + sz;) { struct kinfo_proc *ki = (struct kinfo_proc *)p; p += ki->ki_structsize;
    app_info_t ai; memset(&ai, 0, sizeof ai);
    if (!sceKernelGetAppInfo(ki->ki_pid, &ai) && !strcmp(ki->ki_comm, "eboot.bin") && strstr(ai.title_id, "38500")) { found = ki->ki_pid; break; } }
  free(buf); return found;
}
static intptr_t sym(pid_t pid, const char *lib, const char *name) {
  uint32_t h = 0; if (kernel_dynlib_handle(pid, lib, &h)) return 0; return kernel_dynlib_dlsym(pid, h, name);
}
#define BASE 0x400000
int main(void) {
  FILE *f = fopen("/data/menoli/le3.txt", "w"); if (!f) return 1;
  pid_t pid = find_game(); fprintf(f, "pid=%d\n", pid);
  if (pid < 0) { fclose(f); return 1; }
  uint32_t st[10]; kernel_proc_copyout(pid, BASE + 0xE7C6F80, st, sizeof st);
  fprintf(f, "estado=%u indice=%u va=%#lx phys=%#lx rc_alloc=%#x rc_map=%#x count_entrada=%u\n", st[0], st[1],
          *(uint64_t *)&st[2], *(uint64_t *)&st[4], st[6], st[7], st[8]);
  for (int i = 0; i < 4; i++) fprintf(f, "buf[%d]=%#lx\n", i, kernel_proc_getlong(pid, BASE + 0xE3BEE20 + i * 32));
  fprintf(f, "count=%u\n", kernel_proc_getint(pid, BASE + 0xE7BBAC4));
  uint8_t h[5]; kernel_proc_copyout(pid, BASE + 0x851e0d5, h, 5); fprintf(f, "chamada=%02x%02x%02x%02x%02x\n", h[0], h[1], h[2], h[3], h[4]);
  fclose(f); notify("Menoli: leitura do 3o buffer pronta");
  return 0;
}

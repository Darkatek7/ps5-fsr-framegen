/* Menoli resgate - requests the stop of the interp routine (frees the memory) and restores the hook. */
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
#include "state.h"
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
#define BASE 0x400000
#define HOOK (BASE + 0x852213b)
static const uint8_t ORIG[5] = {0xe8, 0xd0, 0x70, 0xa4, 0x00};
static int write_code(pid_t pid, intptr_t addr, const void *buf, size_t len) {
  if (!kernel_proc_copyin(pid, buf, addr, len)) return 0;
  intptr_t pg = addr & ~0x3fffL; size_t n = ((addr + len + 0x3fff) & ~0x3fffL) - pg;
  int old = kernel_get_vmem_protection(pid, pg, n);
  if (kernel_mprotect(pid, pg, n, PROT_READ | PROT_WRITE | PROT_EXEC)) return -1;
  int rc = kernel_proc_copyin(pid, buf, addr, len);
  kernel_mprotect(pid, pg, n, old);
  return rc;
}
int main(void) {
  FILE *f = fopen("/data/menoli/resgate.txt", "w"); if (!f) return 1;
  setvbuf(f, NULL, _IONBF, 0);
  pid_t pid = find_game(); fprintf(f, "resgate pid=%d\n", pid);
  if (pid < 0) { fclose(f); notify("Menoli resgate: jogo nao esta aberto"); return 1; }
  struct mh_state s; kernel_proc_copyout(pid, MH_STATE_ADDR, &s, sizeof s);
  uint8_t cur[5]; kernel_proc_copyout(pid, HOOK, cur, 5);
  fprintf(f, "antes: magic=%#lx stage=%d calls=%lu va=%#lx gancho=%02x%02x%02x%02x%02x\n", s.magic, s.stage, s.calls, s.va, cur[0], cur[1], cur[2], cur[3], cur[4]);
  if (s.magic == MH_MAGIC && memcmp(cur, ORIG, 5)) {
    int32_t one = 1; kernel_proc_copyin(pid, &one, MH_STATE_ADDR + __builtin_offsetof(struct mh_state, req_stop), 4);
    for (int i = 0; i < 100; i++) { usleep(100000); kernel_proc_copyout(pid, MH_STATE_ADDR, &s, sizeof s); if (s.stage == 9 || s.stage < 0) break; }
    fprintf(f, "parada: stage=%d munmap=%#x release=%#x\n", s.stage, s.rc_munmap, s.rc_release);
  }
  if (memcmp(cur, ORIG, 5)) write_code(pid, HOOK, ORIG, 5);
  kernel_proc_copyout(pid, HOOK, cur, 5);
  fprintf(f, "gancho original=%d\n", !memcmp(cur, ORIG, 5));
  fclose(f);
  notify("Menoli resgate: concluido");
  return 0;
}

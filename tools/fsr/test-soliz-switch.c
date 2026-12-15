/* SPDX-License-Identifier: GPL-3.0-or-later
 * Exercise the production switch with simulated copy control and descriptors. */
#include <assert.h>
#include <stdio.h>
#include <sys/types.h>

enum { FSR_CA_OFF, FSR_CA_WAIT, FSR_CA_HEALTHY, FSR_CP_C, FSR_MK_RUN };
static struct { int st; } g_ca;
static struct { int kit, reference, retry_at, fail_said; } g_soliz;
struct mh_state { int unused; };
struct fsr_cp { int armed, kill; };
struct fsr_cp_req { const char *file, *name; int stage, want, cap, need, give, ms; };
static struct fsr_cp control;
static int compatible, writes, kill_on_prepare, disarm_error;
#define FSR_CP_FIELD(x) control.x
#define fsr_cp_put(pid, field, value, size) (disarm_error ? 1 : ((field) = (value), 0))
#define fsr_cp_ctl_read(pid, p) (*(p) = control, 1)
#define fsr_cp_desc(pid, f, s) (compatible)
#define fsr_ca_start(f, t, why) ((void)(t), g_ca.st = FSR_CA_WAIT)
#define usleep(n) ((void)0)
static int fsr_cp_prepare(pid_t pid, FILE *f, struct mh_state *s, struct fsr_cp_req *q, int n) {
  assert(pid && f && s && !n && !control.armed && !control.kill);
  assert(q->stage == FSR_CP_C && q->want == FSR_MK_RUN);
  writes++;
  control.kill = kill_on_prepare;
  return 1;
}
#include "soliz-switch.h"

int main(void) {
  struct mh_state s = {0};
  FILE *f = tmpfile();
  assert(f);
  g_ca.st = FSR_CA_HEALTHY;
  control.armed = FSR_MK_RUN;
  compatible = g_soliz.kit = 1;
  assert(fsr_soliz_reference(1, f, &s, 1, 1));
  assert(!g_soliz.kit && control.armed == FSR_MK_RUN && writes == 1);
  assert(fsr_soliz_reference(1, f, &s, 2, 1) && writes == 1);
  g_soliz.retry_at = 99;
  g_soliz.fail_said = 1;
  assert(!fsr_soliz_reference(1, f, &s, 3, 0));
  assert(!g_soliz.kit && g_soliz.retry_at == 3 && !g_soliz.fail_said);
  assert(fsr_soliz_blocks(1, f, &s, 1, "rebuilt", 3));
  assert(g_soliz.kit && control.armed == FSR_MK_RUN && writes == 2);
  compatible = -1;
  assert(!fsr_soliz_blocks(1, f, &s, 0, "resize", 4));
  assert(!control.armed && !g_soliz.kit && g_ca.st == FSR_CA_WAIT && writes == 2);
  compatible = 1;
  g_ca.st = FSR_CA_HEALTHY;
  assert(fsr_soliz_blocks(1, f, &s, 1, "restored", 10));
  assert(g_soliz.kit && control.armed == FSR_MK_RUN && writes == 3);
  kill_on_prepare = 1;
  assert(!fsr_soliz_blocks(1, f, &s, 0, "kill during rewrite", 11));
  assert(!control.armed && g_ca.st == FSR_CA_OFF && writes == 4);
  assert(!fsr_soliz_blocks(1, f, &s, 1, "killed", 12) && writes == 4);
  control.kill = 0;
  disarm_error = 1;
  assert(!fsr_soliz_blocks(1, f, &s, 1, "failed disarm", 13) && writes == 4);
  fclose(f);
  puts("PASS SOLIZ reference, release, incompatible vectors, recovery and stop conditions");
}

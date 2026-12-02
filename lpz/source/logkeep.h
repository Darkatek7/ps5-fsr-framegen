/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Keep the previous session's log. Taken from LPZ-Framegen by Lilpez (https://github.com/Lilpez/LPZ-Framegen), 3336d4c:
 * "keep the previous session log (the crash log survived nothing after a kernel panic)". After a kernel panic the
 * console starts again, LPZ is loaded again, and opening the log for writing deleted the very log of the crash. Now
 * it is renamed to `prev` first. Upstream decides from the old log's last kilobyte whether that session ended normally,
 * by its own (Portuguese) close lines; here the injector writes one end line of its own on every way it leaves
 * (`end`), and that is what is looked for.
 */
#ifndef LPZ_LOGKEEP_H
#define LPZ_LOGKEEP_H
#include <stdio.h>
#include <string.h>
/* the injector's end line (lpz/source/mihawk/main.c, log_end), the start of the last line of every session that ends
 * its own way */
#define LPZ_INJECTOR_END "injector: session ended"
/* -1: there was no log; 1: its last 1024 bytes hold `end`; 0: they do not (or `end` is NULL). The log becomes `prev`. */
static int lpz_log_keep(const char *path, const char *prev, const char *end) {
  FILE *o = fopen(path, "rb");
  if (!o) return -1;
  int r = 0;
  if (end) {
    char tail[1025]; size_t n = 0;
    if (!fseek(o, 0, SEEK_END)) {
      long sz = ftell(o);
      if (sz > 0 && !fseek(o, sz > 1024 ? sz - 1024 : 0, SEEK_SET)) n = fread(tail, 1, 1024, o);
    }
    tail[n] = 0;
    for (size_t i = 0; i < n; i++) if (!tail[i]) tail[i] = ' ';   /* a NUL in the file does not end the search */
    r = strstr(tail, end) != NULL;
  }
  fclose(o);
  remove(prev);
  rename(path, prev);
  return r;
}
#endif

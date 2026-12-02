/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * The launcher's wait before it sends boot3 again. Taken from LPZ-Framegen by Lilpez
 * (https://github.com/Lilpez/LPZ-Framegen), d79bc97: "do nothing while the game is closing; boot3 waits again 10 s after
 * it is gone". Upstream: two seconds after the game process left the list the launcher already sent boot3 again, a new
 * payload while the system was still tearing the game down, and closing the game could end in a kernel panic. Now
 * boot3 goes out only after LPZ_QUIET_S seconds in a row without the game.
 *
 * Here the wait follows whether the game was seen since the last boot3, not the cycle's number as upstream does: a
 * launcher started with the game open waits for its close and the quiet seconds too (upstream sends boot3 0 to 2 s
 * after that close). A game started again inside the wait runs without frame generation (boot3 must be waiting before
 * the game starts); `back` counts those, so the launcher can say so.
 *
 * Pure logic, fed one step a second with "the game is in the process list" (tools/lpz/test-close.c).
 */
#ifndef LPZ_QUIET_H
#define LPZ_QUIET_H
#define LPZ_QUIET_S 10
struct lpz_quiet {
  int seen;    /* the game was seen since the last boot3 */
  int quiet;   /* steps in a row without it */
  int left;    /* it was seen and is gone now (set by the launcher too, when it sees the close) */
  int back;    /* times it came back after it had left */
};
/* One step. present: the game is in the process list. 1: boot3 may be sent now (at once when the game was not seen
 * since the last boot3, else after LPZ_QUIET_S steps in a row without it). */
static int lpz_quiet_step(struct lpz_quiet *q, int present) {
  if (present) {
    if (q->left) q->back++;
    q->left = 0; q->seen = 1; q->quiet = 0;
    return 0;
  }
  if (!q->seen) return 1;
  q->left = 1;
  return ++q->quiet >= LPZ_QUIET_S;
}
/* boot3 was sent: a new wait, for the next close */
static void lpz_quiet_sent(struct lpz_quiet *q) { q->seen = 0; q->quiet = 0; q->left = 0; }
#endif

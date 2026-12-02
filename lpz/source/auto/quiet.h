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
 * the game starts); `back` counts those, and lpz_quiet_tell says when such a game has stayed long enough to say so (a
 * toast, never inside the teardown and never for one poll's hiccup of the process list).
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
  int here;    /* steps in a row with it */
  int owed;    /* it came back and has not been told about yet */
};
/* One step. present: the game is in the process list. 1: boot3 may be sent now (at once when the game was not seen
 * since the last boot3, else after LPZ_QUIET_S steps in a row without it). */
static int lpz_quiet_step(struct lpz_quiet *q, int present) {
  if (present) {
    if (q->left) { q->back++; q->owed = 1; }
    q->left = 0; q->seen = 1; q->quiet = 0; q->here++;
    return 0;
  }
  q->here = 0;
  if (!q->seen) return 1;
  q->left = 1;
  return ++q->quiet >= LPZ_QUIET_S;
}
/* boot3 was sent: a new wait, for the next close */
static void lpz_quiet_sent(struct lpz_quiet *q) { q->seen = 0; q->quiet = 0; q->left = 0; q->here = 0; q->owed = 0; }
/* 1 once, when a game that came back inside the wait has stayed LPZ_QUIET_S steps in a row: the time to say that it
 * runs without frame generation (not inside the teardown, not for a hiccup of the process list) */
static int lpz_quiet_tell(struct lpz_quiet *q) {
  if (!q->owed || q->here < LPZ_QUIET_S) return 0;
  q->owed = 0;
  return 1;
}
#endif

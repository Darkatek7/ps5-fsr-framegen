/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The name the payloads show in toasts and in the menu's title. The FSR test build (-DLPZ_FSR) is not
 * upstream's release and must not look like it on screen; without that define the strings, and so the
 * payloads, are byte for byte what they were. Both names have the same length.
 * MENU_TITLE is the menu's title row: upstream's FG_NAME_UP, and in the FSR build "FSR Menu" (the owner's name for
 * it, 2026-12-03). The row has 44 columns and the menu font all of ASCII, so its length is free. */
#ifndef LPZ_NAME_H
#define LPZ_NAME_H
#ifdef LPZ_FSR
#define FG_NAME    "FSR Framegen"
#define FG_NAME_UP "FSR FRAMEGEN"
#define MENU_TITLE "FSR Menu"
#else
#define FG_NAME    "LPZ Framegen"
#define FG_NAME_UP "LPZ FRAMEGEN"
#define MENU_TITLE FG_NAME_UP
#endif
#endif

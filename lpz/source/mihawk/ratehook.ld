/* SPDX-License-Identifier: GPL-3.0-or-later
 * lpz_rate (ratehook.c) as flat code at LPZ_RATE_AT (--defsym; tools/build-lpz.sh links it at two addresses). It runs in
 * the game's execute-only pages: no constant data, no data at all. */
ENTRY(lpz_rate)
SECTIONS {
  . = LPZ_RATE_AT;
  .text : { *(.text.entry) *(.text .text.*) }
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) }
  ASSERT(SIZEOF(.rodata) == 0, "lpz_rate runs in execute-only memory and cannot read constant data")
  .data : { *(.data .data.* .bss .bss.* COMMON) }
  ASSERT(SIZEOF(.data) == 0, "lpz_rate has no data of its own")
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}

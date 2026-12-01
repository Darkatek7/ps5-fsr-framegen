ENTRY(fsr_apply)
SECTIONS {
  . = DEFINED(FSR_HOOK_ADDR) ? FSR_HOOK_ADDR : 0x936B800;   /* build-test.sh: --defsym for FSR_HOOK=copy (uphook.h) */
  .text : { *(.text.entry) *(.text .text.*) }
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) }
  ASSERT(SIZEOF(.rodata) == 0, "uphook runs in execute-only memory and cannot read constant data")
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}

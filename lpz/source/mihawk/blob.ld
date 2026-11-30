SECTIONS { . = 0x936A600; .text : { *(.text.entry) *(.text.pad) *(.text .text.*) } .rodata : { *(.rodata .rodata.*) } /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) } }

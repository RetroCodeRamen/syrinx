# A disposable BIOS text console for verifying focus and independent RAM.
# No filesystem, network, or disk writes.
.code16
.section .text
.global _start
_start:
    cli
    xor %ax,%ax
    mov %ax,%ss
    mov $0x7c00,%sp
    mov %ax,%ds
    cld
    sti
    mov $3,%ax
    int $0x10
    mov $heading,%si
next:
    lodsb
    test %al,%al
    jz read
    call put
    jmp next
read:
    xor %ah,%ah
    int $0x16
    cmp $13,%al
    je newline
    cmp $8,%al
    je erase
    cmp $32,%al
    jb read
    cmp $126,%al
    ja read
    call put
    jmp read
newline:
    call put
    mov $10,%al
    call put
    jmp read
erase:
    mov $3,%ah
    xor %bh,%bh
    int $0x10
    test %dl,%dl
    jz read
    mov $8,%al
    call put
    mov $32,%al
    call put
    mov $8,%al
    call put
    jmp read
put:
    mov $0x0e,%ah
    mov $7,%bx
    int $0x10
    ret
heading:
    .ascii "\r\n   SYRINX   /   INPUT TEST   /   "
.if SIDE == 1
    .ascii "GUEST A"
.else
    .ascii "GUEST B"
.endif
    .ascii "\r\n\r\n   Type a few words here. Switch tabs, type something else, and come back."
    .asciz "\r\n   This console only echoes text. Closing the lab discards it.\r\n\r\n"
.org 510
.word 0xaa55

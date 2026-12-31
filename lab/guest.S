# A disposable BIOS console for verifying focus and independent RAM.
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
    cmp $0x3c,%ah
    je graphics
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
# F2 toggles a mode 13h demo. Preserve the cursor and the 80x25 screen
# above the boot sector so the user can return to the same text.
graphics:
    mov $3,%ah
    xor %bh,%bh
    int $0x10
    push %dx
    push %ds
    pop %es
    mov $0xb800,%ax
    mov %ax,%ds
    xor %si,%si
    mov $0x8000,%di
    mov $2000,%cx
    rep movsw
    push %es
    pop %ds
    mov $0x13,%ax
    int $0x10
    mov $0xa000,%ax
    mov %ax,%es
    mov $4,%al
paint:
    cld
    xor %di,%di
    mov $32000,%cx
    rep stosb
    xor $5,%al
    mov $32000,%cx
    rep stosb
    # Alternate red and blue on the BIOS timer. Sleep between interrupts.
    push %ax
    mov 0x46c,%si
tick:
    sti
    hlt
    mov $1,%ah
    int $0x16
    jz elapsed
    xor %ah,%ah
    int $0x16
    cmp $0x3c,%ah
    je restore
elapsed:
    mov 0x46c,%dx
    sub %si,%dx
    cmp $18,%dx
    jb tick
    pop %ax
    jmp paint
restore:
    pop %ax
    mov $3,%ax
    int $0x10
    mov $0xb800,%ax
    mov %ax,%es
    mov $0x8000,%si
    xor %di,%di
    mov $2000,%cx
    cld
    rep movsw
    pop %dx
    mov $2,%ah
    xor %bh,%bh
    int $0x10
    jmp read
heading:
    .ascii "\r\n   SYRINX   /   INPUT TEST   /   "
.if SIDE == 1
    .ascii "GUEST A"
.else
    .ascii "GUEST B"
.endif
    .ascii "\r\n\r\n   Type here. F2 toggles the graphics demo. Switch tabs and come back."
    .asciz "\r\n   Your text stays in memory. Closing the lab discards it.\r\n\r\n"
.org 510
.word 0xaa55

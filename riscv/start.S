# PicoRV32 start-up: stack at the top of the 8 KB local RAM, then main().
    .section .text.start
    .global _start
_start:
    li   sp, 0x2000
    la   t0, _bss_start
    la   t1, _bss_end
1:  bge  t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:  call main
3:  j    3b

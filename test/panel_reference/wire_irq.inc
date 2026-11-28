// One 99-byte row split into 64 + 35 bytes, as in X3BandTransfer::launch.
    li s3, 0
    li s5, 1 << 12       // GPSPI TRANS_DONE
    la t0, irq_handler
    csrw mtvec, t0
    li t0, 0x600c2000    // C3 interrupt matrix: SPI2 -> CPU interrupt 1
    li t1, 1
    sw t1, 0x4c(t0)
    sw t1, 0x118(t0)    // Priority and threshold
    sw t1, 0x194(t0)
    li t1, 2
    sw t1, 0x104(t0)    // Enable CPU line 1
    li t1, 0x800
    csrs mie, t1
    csrsi mstatus, 8
    sw s5, 0x38(s0)     // Clear the preceding command's completion

    li t0, 0x11111111
    li t1, 16
    li t3, 511
    jal s4, launch
    sw s5, 0x34(s0)     // Enable TRANS_DONE after first launch, as in write()
    li s6, 2
await_irqs:
    bne s3, s6, await_irqs
    li t0, CS           // Task releases CS after ISR completion, no CMD poll
    sw t0, 8(s1)
    sw t0, 0xc(s1)      // Select again for the polled refresh command
    j irq_control_done

.balign 4
irq_handler:
    csrr t0, mcause
    li t1, 0x80000001
    bne t0, t1, fail
    sw s5, 0x38(s0)
    addi s3, s3, 1
    li t0, 1
    bne s3, t0, final_irq
    li t0, 0x77777777
    li t1, 9
    li t3, 279
    jal s4, launch
    mret
final_irq:
    sw zero, 0x34(s0)
    mret

launch:
    addi t2, s0, 0x98
fill_words:
    sw t0, 0(t2)
    addi t2, t2, 4
    addi t1, t1, -1
    bnez t1, fill_words
    sw t3, 0x1c(s0)
    li t1, 1 << 23      // UPDATE/readback happens after FIFO refill
    lw t0, 0(s0)
    or t0, t0, t1
    sw t0, 0(s0)
wait_update:
    lw t0, 0(s0)
    and t0, t0, t1
    bnez t0, wait_update
    lw t0, 0(s0)
    or t0, t0, s2
    sw t0, 0(s0)
    jr s4
irq_control_done:

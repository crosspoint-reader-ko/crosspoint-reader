// Bare X3 guest for test_wire.py. All MMIO goes through the emulated devices.
.set GPIO, 0x60004000
.set SPI,  0x60024000
.set CS,   1 << 21
.set DC,   1 << 4
.set SD,   1 << 12
.set USR,  1 << 24

.macro wait_idle
1:  lw t0, 0(s0)
    and t0, t0, s2
    bnez t0, 1b
.endm

.global _start
_start:
    li s0, SPI
    li s1, GPIO
    li s2, USR
    li t0, CS | SD
    sw t0, 4(s1)
    li t0, CS | SD | DC
    sw t0, 0x20(s1)
    li t0, CS
    sw t0, 0xc(s1)
    li t0, 0x3ff000  // Slow SCLK keeps USR pending through the injected operation.
    sw t0, 0xc(s0)

    li t0, 7
    sw t0, 0x1c(s0)
    li t0, 0x13
    sw t0, 0x98(s0)
    sw s2, 0(s0)
    wait_idle
    lw t0, 0x98(s0)
    li t1, 0xff  // The selected panel returned 0xff to W0.
    bne t0, t1, fail

    li t0, DC
    sw t0, 8(s1)
#ifdef IRQ_REFILL
#include "wire_irq.inc"
#else
#ifndef DROPPED
#ifdef SHORT
    li t0, 31
#else
    li t0, 39
#endif
    sw t0, 0x1c(s0)
    li t0, 0x04030201
    sw t0, 0x98(s0)
    li t0, 5
    sw t0, 0x9c(s0)
    sw s2, 0(s0)
    lw t0, 0(s0)
    and t0, t0, s2
    beqz t0, fail
#ifdef OVERLAP
    li t0, 1 << 12    // An interrupt acknowledgement cannot complete a pending transfer.
    sw t0, 0x38(s0)
    sw t0, 0x98(s0)
#elif defined(BUSY)
    sw s2, 0(s0)
#elif defined(EARLY_CS)
    li t0, CS
    sw t0, 8(s1)
#elif defined(EARLY_DISABLE)
    li t0, CS
    sw t0, 0x28(s1)
#endif
    wait_idle
#if defined(EARLY_CS) || defined(EARLY_DISABLE)
    lw t0, 0x98(s0)
    bnez t0, fail  // No selected SSI peripheral drove a reply at delivery.
#endif
#ifdef STALE
    lw t0, 0x9c(s0)
    li t1, 0xff
    bne t0, t1, fail
    li t0, 0x04030201
    sw t0, 0x98(s0)  // W1 still contains the received byte.
    sw s2, 0(s0)
    wait_idle
#endif
#endif
#endif
    li t0, DC
    sw t0, 0xc(s1)
    li t0, 7
    sw t0, 0x1c(s0)
    li t0, 0x12
    sw t0, 0x98(s0)
    sw s2, 0(s0)
    wait_idle
    li t0, CS
    sw t0, 8(s1)
    li a1, 0x20026  // Semihost SYS_EXIT, ADP_Stopped_ApplicationExit.
    j finish
fail:
    li a1, 0x20023
finish:
    li a0, 0x18
    .balign 16
    slli zero, zero, 31
    ebreak
    srai zero, zero, 7

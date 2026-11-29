/* SPDX-License-Identifier: (GPL-2.0 WITH Linux-syscall-note) OR MIT */
/*
 * ego_ioctl.h - ioctl commands shared by the EGO-XZ7 drivers and their
 * user-space test programs (ledirq.ko, flower_feat.ko, egombox.ko).
 *
 *   _IO(type, nr)          command without data
 *   _IOR(type, nr, T)      driver -> user   (copy_to_user)
 *   _IOW(type, nr, T)      user -> driver   (copy_from_user)
 */
#ifndef EGO_IOCTL_H
#define EGO_IOCTL_H

#ifdef __KERNEL__
#include <linux/types.h>
#include <linux/ioctl.h>
#else
#include <stdint.h>
#include <sys/ioctl.h>
typedef uint32_t __u32;
#endif

/* ---------------- ledirq (led_irq_ctrl, HW4) ---------------- */
struct ledirq_info {
	__u32 id;        /* 0x4C454431 "LED1" */
	__u32 btn;       /* debounced button level */
	__u32 count;     /* hardware COUNT register */
	__u32 events;    /* presses seen by the ISR since open() */
	__u32 irq;       /* Linux irq number */
	__u32 major, minor;
};
#define LEDIRQ_MODE_EVENTS 0   /* read(): "press N (hw count N)\n" lines (default) */
#define LEDIRQ_MODE_REGS   1   /* read()/write() at f_pos = register offset (llseek) */
#define LEDIRQ_IOC_GET_INFO  _IOR('L', 1, struct ledirq_info)
#define LEDIRQ_IOC_SET_LED   _IOW('L', 2, __u32)
#define LEDIRQ_IOC_CLEAR     _IO('L', 3)
#define LEDIRQ_IOC_SET_MODE  _IOW('L', 4, __u32)

/* ---------------- flower_feat v3 (+ AXI DMA) ---------------- */
#define FF_NPIX        (128 * 128)
#define FF_NCNT        236
/* read() returns this "file" (llseek moves inside it), little-endian u32 words:
 *   [0..235]   236 feature counters (same as the v2 driver)
 *   [236]      FG_COUNT
 *   [237..364] ROW_PROJ[0..127]
 *   [365..492] COL_PROJ[0..127]
 *   [493]      mode used (0 CPU copy, 1 DMA)
 *   [494]      transfer time us (pixels into the PL)
 *   [495]      total time us (write() start .. DONE)                      */
#define FF_RES_WORDS   496
#define FF_RES_BYTES   (FF_RES_WORDS * 4)
#define FF_MODE_CPU    0
#define FF_MODE_DMA    1
struct ff_info {
	__u32 id, version;       /* 0x464C5746 "FLWF", 0x00030000 */
	__u32 mode, has_dma;
	__u32 runs, irq_feat, irq_dma, errors;
	__u32 last_xfer_us, last_total_us;
	__u32 fg_cfg;            /* [7:0] C_TH  [15:8] D_TH */
	__u32 major, minor;
};
#define FF_IOC_GET_INFO  _IOR('F', 1, struct ff_info)
#define FF_IOC_SET_MODE  _IOW('F', 2, __u32)
#define FF_IOC_SET_FG    _IOW('F', 3, __u32)

/* ---------------- egombox (ARM <-> RISC-V mailbox) ---------------- */
#define MBOX_WORDS     8
#define MBOX_CAPTURE   1   /* RISC-V -> ARM */
#define MBOX_BUSY      1   /* ARM -> RISC-V */
#define MBOX_RESULT    2
#define MBOX_LEDS      3
#define MBOX_RELEASE   4   /* RISC-V leaves led_irq_ctrl to ledirq.ko */
#define MBOX_TAKE      5
struct mbox_status {
	__u32 heartbeat;   /* RISC-V TX_MSG[7], +1 every 0.5 s */
	__u32 rv_id;       /* RISC-V TX_MSG[6] = led_irq_ctrl ID read by the RISC-V */
	__u32 rv_owns_led; /* RISC-V TX_MSG[5] */
	__u32 rx, tx, lost, seq;
	__u32 major, minor;
};
#define MBOX_IOC_STATUS  _IOR('M', 1, struct mbox_status)

#endif

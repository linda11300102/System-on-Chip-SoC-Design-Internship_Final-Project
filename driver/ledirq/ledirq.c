// SPDX-License-Identifier: GPL-2.0
/*
 * ledirq.c - character device driver for the custom IP "led_irq_ctrl" (HW2-3)
 *
 * Hardware (Vivado, assignment 3):
 *   led_irq_ctrl_0 @ 0x40000000 (AXI4-Lite)
 *     0x00 LED      RW  [1:0]  LED0, LED1
 *     0x04 BTN      RO  [0]    debounced button
 *     0x08 PENDING  RW1C[0]    set on each press, write 1 to clear
 *     0x0C MASK     RW  [0]    1 = interrupt enabled
 *     0x10 COUNT    RW         number of presses (hardware counter), write = clear to 0
 *     0x14 ID       RO         0x4C454431 ("LED1")
 *   irq -> IRQ_F2P[0] = GIC ID 61 = SPI 29 in the device tree
 *
 * User space (v4):
 *   cat  /dev/ledirq         blocks; prints one line per button press
 *                            every open() clears both counters, so a new program starts at 1
 *   echo 3 > /dev/ledirq     writes the LED register (bit0 LED0, bit1 LED1)
 *   ioctl(fd, LEDIRQ_IOC_*)  GET_INFO / SET_LED / CLEAR / SET_MODE  (ego_ioctl.h)
 *   LEDIRQ_MODE_REGS         the device becomes a 24-byte register file:
 *                            lseek(fd, 0x10, SEEK_SET) + read(fd, &v, 4) -> COUNT
 *
 * Inside (what the whiteboard asks for):
 *   1. alloc_chrdev_region()  ask the kernel for a free MAJOR + MINOR ("region request")
 *   2. cdev_init/cdev_add()    register the char device with our file_operations
 *   3. class/device_create()   udev makes /dev/ledirq
 *   4. devm_request_irq()      install the ISR on the device tree interrupt
 *   5. spinlock_t lock         critical section shared by the ISR and read()/open()
 *   6. open() takes inode -> imajor()/iminor(), file_operations read/write/ioctl/llseek/poll
 *
 * The RISC-V co-processor normally owns led_irq_ctrl; before insmod send it
 * RELEASE (mbox_test release), after rmmod TAKE (mbox_test take).
 */
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/io.h>
#include <linux/interrupt.h>
#include <linux/cdev.h>
#include <linux/fs.h>
#include <linux/device.h>
#include <linux/uaccess.h>
#include <linux/wait.h>
#include <linux/poll.h>
#include <linux/spinlock.h>
#include <linux/slab.h>
#include <linux/version.h>
#include "../include/ego_ioctl.h"

#define DRV_NAME     "ledirq"

#define REG_LED      0x00
#define REG_BTN      0x04
#define REG_PENDING  0x08
#define REG_MASK     0x0C
#define REG_COUNT    0x10
#define REG_ID       0x14
#define IP_ID_VALUE  0x4C454431u
#define REGS_BYTES   0x18          /* LED .. ID */

struct ledirq_dev {
	void __iomem      *base;
	int                irq;
	dev_t              devt;
	struct cdev        cdev;
	struct class      *class;
	struct device     *dev;
	wait_queue_head_t  wq;          /* readers sleep here until a press */
	spinlock_t         lock;
	u32                events;      /* presses seen by the ISR */
};

/* each open() keeps its own "last event I already reported" */
struct ledirq_file {
	struct ledirq_dev *ld;
	u32                seen;
	u32                mode;        /* LEDIRQ_MODE_EVENTS / LEDIRQ_MODE_REGS */
};

/* ---------------- interrupt service routine ---------------- */
static irqreturn_t ledirq_isr(int irq, void *data)
{
	struct ledirq_dev *ld = data;
	unsigned long flags;

	if (!(ioread32(ld->base + REG_PENDING) & 0x1))
		return IRQ_NONE;                       /* not our interrupt */

	iowrite32(0x1, ld->base + REG_PENDING);    /* W1C: clear PENDING */

	spin_lock_irqsave(&ld->lock, flags);
	ld->events++;
	spin_unlock_irqrestore(&ld->lock, flags);

	wake_up_interruptible(&ld->wq);            /* wake blocked read()/poll() */
	return IRQ_HANDLED;
}

/* ---------------- file operations ---------------- */
static int ledirq_open(struct inode *inode, struct file *filp)
{
	struct ledirq_dev *ld = container_of(inode->i_cdev, struct ledirq_dev, cdev);
	struct ledirq_file *lf;
	unsigned long flags;

	lf = kzalloc(sizeof(*lf), GFP_KERNEL);
	if (!lf)
		return -ENOMEM;
	lf->ld = ld;
	spin_lock_irqsave(&ld->lock, flags);
	ld->events = 0;                            /* new program: count from 0 */
	lf->seen = 0;
	iowrite32(0x0, ld->base + REG_COUNT);      /* clear the hardware COUNT too */
	spin_unlock_irqrestore(&ld->lock, flags);
	filp->private_data = lf;
	/* the inode carries the device number we got from alloc_chrdev_region() */
	dev_info(ld->dev, "open: major %u minor %u (pid %d)\n",
		 imajor(inode), iminor(inode), task_pid_nr(current));
	return 0;
}

static int ledirq_release(struct inode *inode, struct file *filp)
{
	kfree(filp->private_data);
	return 0;
}

static bool ledirq_has_event(struct ledirq_file *lf)
{
	return READ_ONCE(lf->ld->events) != lf->seen;
}

static ssize_t ledirq_read(struct file *filp, char __user *buf,
			   size_t len, loff_t *off)
{
	struct ledirq_file *lf = filp->private_data;
	struct ledirq_dev *ld = lf->ld;
	char line[64];
	int n, ret;

	if (lf->mode == LEDIRQ_MODE_REGS) {        /* register file: f_pos = offset */
		u32 regs[REGS_BYTES / 4];
		loff_t pos = *off;
		int i;

		if (pos >= REGS_BYTES)
			return 0;                          /* end of file */
		if (len > REGS_BYTES - pos)
			len = REGS_BYTES - pos;
		for (i = 0; i < REGS_BYTES / 4; i++)
			regs[i] = ioread32(ld->base + 4 * i);
		if (copy_to_user(buf, (u8 *)regs + pos, len))
			return -EFAULT;
		*off += len;
		return len;
	}

	if (!ledirq_has_event(lf)) {
		if (filp->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible(ld->wq, ledirq_has_event(lf));
		if (ret)
			return ret;                        /* interrupted by a signal */
	}

	lf->seen = READ_ONCE(ld->events);
	n = scnprintf(line, sizeof(line), "press %u (hw count %u)\n",
		      lf->seen, ioread32(ld->base + REG_COUNT));
	if (len < n)
		return -EINVAL;
	if (copy_to_user(buf, line, n))
		return -EFAULT;
	return n;
}

static ssize_t ledirq_write(struct file *filp, const char __user *buf,
			    size_t len, loff_t *off)
{
	struct ledirq_file *lf = filp->private_data;
	unsigned int val;
	int ret;

	if (lf->mode == LEDIRQ_MODE_REGS) {        /* 4 bytes -> register at f_pos */
		u32 v;

		if (len != 4 || (*off & 3) || *off >= REGS_BYTES)
			return -EINVAL;
		if (copy_from_user(&v, buf, 4))
			return -EFAULT;
		iowrite32(v, lf->ld->base + *off);
		*off += 4;
		return 4;
	}

	ret = kstrtouint_from_user(buf, len, 0, &val);
	if (ret)
		return ret;
	iowrite32(val & 0x3, lf->ld->base + REG_LED);
	return len;
}

static __poll_t ledirq_poll(struct file *filp, poll_table *wait)
{
	struct ledirq_file *lf = filp->private_data;

	poll_wait(filp, &lf->ld->wq, wait);
	return ledirq_has_event(lf) ? (EPOLLIN | EPOLLRDNORM) : 0;
}

/* llseek: in REGS mode the file is the 24-byte register window */
static loff_t ledirq_llseek(struct file *filp, loff_t off, int whence)
{
	struct ledirq_file *lf = filp->private_data;

	if (lf->mode != LEDIRQ_MODE_REGS)
		return noop_llseek(filp, off, whence);
	return fixed_size_llseek(filp, off, whence, REGS_BYTES);
}

static long ledirq_ioctl(struct file *filp, unsigned int cmd, unsigned long arg)
{
	struct ledirq_file *lf = filp->private_data;
	struct ledirq_dev *ld = lf->ld;
	void __user *up = (void __user *)arg;
	struct ledirq_info info;
	unsigned long flags;
	u32 v;

	switch (cmd) {
	case LEDIRQ_IOC_GET_INFO:
		info.id     = ioread32(ld->base + REG_ID);
		info.btn    = ioread32(ld->base + REG_BTN) & 1;
		info.count  = ioread32(ld->base + REG_COUNT);
		info.events = READ_ONCE(ld->events);
		info.irq    = ld->irq;
		info.major  = MAJOR(ld->devt);
		info.minor  = MINOR(ld->devt);
		return copy_to_user(up, &info, sizeof(info)) ? -EFAULT : 0;
	case LEDIRQ_IOC_SET_LED:
		if (get_user(v, (u32 __user *)up))
			return -EFAULT;
		iowrite32(v & 0x3, ld->base + REG_LED);
		return 0;
	case LEDIRQ_IOC_CLEAR:                     /* same as a new open() */
		spin_lock_irqsave(&ld->lock, flags);
		ld->events = 0;
		lf->seen = 0;
		iowrite32(0x0, ld->base + REG_COUNT);
		spin_unlock_irqrestore(&ld->lock, flags);
		return 0;
	case LEDIRQ_IOC_SET_MODE:
		if (get_user(v, (u32 __user *)up))
			return -EFAULT;
		if (v != LEDIRQ_MODE_EVENTS && v != LEDIRQ_MODE_REGS)
			return -EINVAL;
		lf->mode = v;
		filp->f_pos = 0;
		return 0;
	}
	return -ENOTTY;                            /* unknown ioctl */
}

static const struct file_operations ledirq_fops = {
	.owner          = THIS_MODULE,
	.open           = ledirq_open,
	.release        = ledirq_release,
	.read           = ledirq_read,
	.write          = ledirq_write,
	.unlocked_ioctl = ledirq_ioctl,
	.llseek         = ledirq_llseek,
	.poll           = ledirq_poll,
};

/* ---------------- platform driver: probe / remove ---------------- */
static int ledirq_probe(struct platform_device *pdev)
{
	struct ledirq_dev *ld;
	u32 id;
	int ret;

	ld = devm_kzalloc(&pdev->dev, sizeof(*ld), GFP_KERNEL);
	if (!ld)
		return -ENOMEM;
	init_waitqueue_head(&ld->wq);
	spin_lock_init(&ld->lock);

	/* 1. registers: "reg" property of the device tree node */
	ld->base = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(ld->base))
		return PTR_ERR(ld->base);

	id = ioread32(ld->base + REG_ID);
	if (id != IP_ID_VALUE) {
		dev_err(&pdev->dev, "wrong IP ID 0x%08x (expected 0x%08x)\n",
			id, IP_ID_VALUE);
		return -ENODEV;
	}

	/* 2. interrupt: "interrupts" property of the device tree node */
	ld->irq = platform_get_irq(pdev, 0);
	if (ld->irq < 0)
		return ld->irq;

	iowrite32(0x0, ld->base + REG_MASK);       /* mask while setting up */
	iowrite32(0x1, ld->base + REG_PENDING);    /* clear stale PENDING */
	ret = devm_request_irq(&pdev->dev, ld->irq, ledirq_isr, 0, DRV_NAME, ld);
	if (ret)
		return ret;

	/* 3. character device /dev/ledirq */
	ret = alloc_chrdev_region(&ld->devt, 0, 1, DRV_NAME);
	if (ret)
		return ret;
	cdev_init(&ld->cdev, &ledirq_fops);
	ld->cdev.owner = THIS_MODULE;
	ret = cdev_add(&ld->cdev, ld->devt, 1);
	if (ret)
		goto err_region;

#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 4, 0)
	ld->class = class_create(DRV_NAME);
#else
	ld->class = class_create(THIS_MODULE, DRV_NAME);
#endif
	if (IS_ERR(ld->class)) {
		ret = PTR_ERR(ld->class);
		goto err_cdev;
	}
	ld->dev = device_create(ld->class, &pdev->dev, ld->devt, NULL, DRV_NAME);
	if (IS_ERR(ld->dev)) {
		ret = PTR_ERR(ld->dev);
		goto err_class;
	}

	platform_set_drvdata(pdev, ld);
	iowrite32(0x1, ld->base + REG_MASK);       /* 4. unmask: start receiving */

	dev_info(&pdev->dev, "led_irq_ctrl ready: irq %d, /dev/%s (major %d, minor %d)\n",
		 ld->irq, DRV_NAME, MAJOR(ld->devt), MINOR(ld->devt));
	return 0;

err_class:
	class_destroy(ld->class);
err_cdev:
	cdev_del(&ld->cdev);
err_region:
	unregister_chrdev_region(ld->devt, 1);
	return ret;
}

static void ledirq_remove(struct platform_device *pdev)
{
	struct ledirq_dev *ld = platform_get_drvdata(pdev);

	iowrite32(0x0, ld->base + REG_MASK);       /* stop interrupts first */
	iowrite32(0x0, ld->base + REG_LED);
	device_destroy(ld->class, ld->devt);
	class_destroy(ld->class);
	cdev_del(&ld->cdev);
	unregister_chrdev_region(ld->devt, 1);
}

#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 11, 0)
static int ledirq_remove_compat(struct platform_device *pdev)
{
	ledirq_remove(pdev);
	return 0;
}
#endif

/* matched against "compatible" in the device tree */
static const struct of_device_id ledirq_of_match[] = {
	{ .compatible = "ego,led-irq-ctrl" },
	{ }
};
MODULE_DEVICE_TABLE(of, ledirq_of_match);

static struct platform_driver ledirq_driver = {
	.probe  = ledirq_probe,
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 11, 0)
	.remove = ledirq_remove,
#else
	.remove = ledirq_remove_compat,
#endif
	.driver = {
		.name           = DRV_NAME,
		.of_match_table = ledirq_of_match,
	},
};
module_platform_driver(ledirq_driver);

MODULE_AUTHOR("linda (EGO-XZ7)");
MODULE_DESCRIPTION("Char device + ISR driver for led_irq_ctrl (EGO-XZ7), v4");
MODULE_VERSION("4.0");
MODULE_LICENSE("GPL");

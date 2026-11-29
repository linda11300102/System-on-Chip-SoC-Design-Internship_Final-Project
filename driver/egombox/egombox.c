// SPDX-License-Identifier: GPL-2.0
/*
 * egombox.c - EGO-XZ7 ARM <-> RISC-V mailbox driver
 *
 * Hardware: mailbox_0 ARM port (0x4200_0000), irq_a -> IRQ_F2P[3] (GIC 64).
 * Device  : /dev/egombox (char device, major from alloc_chrdev_region)
 *   read()  : blocks until the RISC-V rings, returns 32 bytes = RX_MSG[0..7]
 *             (little-endian u32). O_NONBLOCK -> -EAGAIN when nothing new.
 *   write() : 4..32 bytes -> TX_MSG[0..n-1], then rings the RISC-V.
 *   poll()  : POLLIN when a message is waiting.
 *   ioctl() : MBOX_IOC_STATUS (heartbeat, RISC-V view, counters, major/minor)
 *   llseek  : not supported (-ESPIPE, stream_open()): a mailbox is a stream of
 *             messages, like a pipe; there is no position to move to.
 * sysfs (/sys/class/egombox/egombox/): heartbeat, rv_id, stats.
 * Inside: alloc_chrdev_region + cdev + class, ISR via devm_request_irq,
 *         spinlock around the message the ISR fills and read() empties.
 */
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/io.h>
#include <linux/interrupt.h>
#include <linux/cdev.h>
#include <linux/device.h>
#include <linux/version.h>
#include "../include/ego_ioctl.h"
#include <linux/fs.h>
#include <linux/uaccess.h>
#include <linux/wait.h>
#include <linux/poll.h>
#include <linux/spinlock.h>

#define MB_ID        0x00
#define MB_DOORBELL  0x04
#define MB_RXSTAT    0x08
#define MB_IRQEN     0x0C
#define MB_SEQ       0x10
#define MB_TX(i)     (0x40 + 4 * (i))
#define MB_RX(i)     (0x80 + 4 * (i))
#define MBOX_ID      0x4D424F58      /* "MBOX" */
#define NWORDS       MBOX_WORDS
#define DRV_NAME     "egombox"

struct egombox {
	void __iomem *base;
	int irq;
	dev_t devt;
	struct cdev cdev;
	struct class *class;
	struct device *dev;
	wait_queue_head_t wq;
	spinlock_t lock;
	u32 msg[NWORDS];              /* last message from the RISC-V */
	bool have_msg;
	u32 n_rx, n_tx, n_lost;
};

static irqreturn_t egombox_isr(int irq, void *dev_id)
{
	struct egombox *mb = dev_id;
	unsigned long flags;
	int i;

	if (!(ioread32(mb->base + MB_RXSTAT) & 1))
		return IRQ_NONE;
	spin_lock_irqsave(&mb->lock, flags);
	if (mb->have_msg)
		mb->n_lost++;             /* the reader was too slow: keep the newest */
	for (i = 0; i < NWORDS; i++)
		mb->msg[i] = ioread32(mb->base + MB_RX(i));
	mb->have_msg = true;
	mb->n_rx++;
	iowrite32(1, mb->base + MB_RXSTAT);   /* W1C: drops irq_a */
	spin_unlock_irqrestore(&mb->lock, flags);
	wake_up_interruptible(&mb->wq);
	return IRQ_HANDLED;
}

static struct egombox *to_mb(struct file *f)
{
	return f->private_data;
}

static int egombox_open(struct inode *inode, struct file *f)
{
	struct egombox *mb = container_of(inode->i_cdev, struct egombox, cdev);

	f->private_data = mb;
	stream_open(inode, f);              /* a stream like a pipe: lseek() -> -ESPIPE */
	dev_dbg(mb->dev, "open: major %u minor %u\n", imajor(inode), iminor(inode));
	return 0;
}

static long egombox_ioctl(struct file *f, unsigned int cmd, unsigned long arg)
{
	struct egombox *mb = to_mb(f);
	struct mbox_status st;

	if (cmd != MBOX_IOC_STATUS)
		return -ENOTTY;
	st.heartbeat   = ioread32(mb->base + MB_RX(7));
	st.rv_id       = ioread32(mb->base + MB_RX(6));
	st.rv_owns_led = ioread32(mb->base + MB_RX(5));
	st.rx = mb->n_rx;
	st.tx = mb->n_tx;
	st.lost = mb->n_lost;
	st.seq = ioread32(mb->base + MB_SEQ);
	st.major = MAJOR(mb->devt);
	st.minor = MINOR(mb->devt);
	return copy_to_user((void __user *)arg, &st, sizeof(st)) ? -EFAULT : 0;
}

static ssize_t egombox_read(struct file *f, char __user *buf, size_t len, loff_t *off)
{
	struct egombox *mb = to_mb(f);
	u32 copy[NWORDS];
	unsigned long flags;
	int ret;

	if (len < sizeof(copy))
		return -EINVAL;
	for (;;) {
		spin_lock_irqsave(&mb->lock, flags);
		if (mb->have_msg) {
			memcpy(copy, mb->msg, sizeof(copy));
			mb->have_msg = false;
			spin_unlock_irqrestore(&mb->lock, flags);
			break;
		}
		spin_unlock_irqrestore(&mb->lock, flags);
		if (f->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible(mb->wq, READ_ONCE(mb->have_msg));
		if (ret)
			return ret;
	}
	if (copy_to_user(buf, copy, sizeof(copy)))
		return -EFAULT;
	return sizeof(copy);
}

static ssize_t egombox_write(struct file *f, const char __user *buf, size_t len, loff_t *off)
{
	struct egombox *mb = to_mb(f);
	u32 w[NWORDS] = { 0 };
	int i, n;

	if (len < 4 || len > sizeof(w) || (len & 3))
		return -EINVAL;
	if (copy_from_user(w, buf, len))
		return -EFAULT;
	n = len / 4;
	for (i = 0; i < n; i++)
		iowrite32(w[i], mb->base + MB_TX(i));
	iowrite32(1, mb->base + MB_DOORBELL);
	mb->n_tx++;
	return len;
}

static __poll_t egombox_poll(struct file *f, poll_table *wait)
{
	struct egombox *mb = to_mb(f);

	poll_wait(f, &mb->wq, wait);
	return READ_ONCE(mb->have_msg) ? (EPOLLIN | EPOLLRDNORM) : 0;
}

static const struct file_operations egombox_fops = {
	.owner          = THIS_MODULE,
	.open           = egombox_open,
	.read           = egombox_read,
	.write          = egombox_write,
	.poll           = egombox_poll,
	.unlocked_ioctl = egombox_ioctl,
};

static ssize_t heartbeat_show(struct device *d, struct device_attribute *a, char *buf)
{
	struct egombox *mb = dev_get_drvdata(d);
	return sysfs_emit(buf, "%u\n", ioread32(mb->base + MB_RX(7)));
}
static ssize_t rv_id_show(struct device *d, struct device_attribute *a, char *buf)
{
	struct egombox *mb = dev_get_drvdata(d);
	return sysfs_emit(buf, "0x%08x\n", ioread32(mb->base + MB_RX(6)));
}
static ssize_t stats_show(struct device *d, struct device_attribute *a, char *buf)
{
	struct egombox *mb = dev_get_drvdata(d);
	return sysfs_emit(buf, "rx %u tx %u lost %u seq %u irq %d\n", mb->n_rx, mb->n_tx,
			  mb->n_lost, ioread32(mb->base + MB_SEQ), mb->irq);
}
static DEVICE_ATTR_RO(heartbeat);
static DEVICE_ATTR_RO(rv_id);
static DEVICE_ATTR_RO(stats);
static struct attribute *egombox_attrs[] = {
	&dev_attr_heartbeat.attr, &dev_attr_rv_id.attr, &dev_attr_stats.attr, NULL
};
ATTRIBUTE_GROUPS(egombox);

static int egombox_probe(struct platform_device *pdev)
{
	struct egombox *mb;
	u32 id;
	int ret;

	mb = devm_kzalloc(&pdev->dev, sizeof(*mb), GFP_KERNEL);
	if (!mb)
		return -ENOMEM;
	mb->base = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(mb->base))
		return PTR_ERR(mb->base);
	id = ioread32(mb->base + MB_ID);
	if (id != MBOX_ID) {
		dev_err(&pdev->dev, "bad ID 0x%08x (bitstream without mailbox?)\n", id);
		return -ENODEV;
	}
	mb->irq = platform_get_irq(pdev, 0);
	if (mb->irq < 0)
		return mb->irq;
	init_waitqueue_head(&mb->wq);
	spin_lock_init(&mb->lock);

	iowrite32(1, mb->base + MB_RXSTAT);  /* forget anything from before */
	ret = devm_request_irq(&pdev->dev, mb->irq, egombox_isr, 0, "egombox", mb);
	if (ret)
		return ret;
	iowrite32(1, mb->base + MB_IRQEN);

	/* char device: region request -> cdev -> class -> /dev/egombox */
	ret = alloc_chrdev_region(&mb->devt, 0, 1, DRV_NAME);
	if (ret)
		return ret;
	cdev_init(&mb->cdev, &egombox_fops);
	mb->cdev.owner = THIS_MODULE;
	ret = cdev_add(&mb->cdev, mb->devt, 1);
	if (ret)
		goto err_region;
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 4, 0)
	mb->class = class_create(DRV_NAME);
#else
	mb->class = class_create(THIS_MODULE, DRV_NAME);
#endif
	if (IS_ERR(mb->class)) {
		ret = PTR_ERR(mb->class);
		goto err_cdev;
	}
	mb->dev = device_create_with_groups(mb->class, &pdev->dev, mb->devt, mb,
					    egombox_groups, DRV_NAME);
	if (IS_ERR(mb->dev)) {
		ret = PTR_ERR(mb->dev);
		goto err_class;
	}
	platform_set_drvdata(pdev, mb);
	dev_info(&pdev->dev, "mailbox ready: irq %d, /dev/%s (major %d, minor %d), RISC-V heartbeat %u\n",
		 mb->irq, DRV_NAME, MAJOR(mb->devt), MINOR(mb->devt), ioread32(mb->base + MB_RX(7)));
	return 0;

err_class:
	class_destroy(mb->class);
err_cdev:
	cdev_del(&mb->cdev);
err_region:
	unregister_chrdev_region(mb->devt, 1);
	return ret;
}

static void egombox_remove(struct platform_device *pdev)
{
	struct egombox *mb = platform_get_drvdata(pdev);

	iowrite32(0, mb->base + MB_IRQEN);
	device_destroy(mb->class, mb->devt);
	class_destroy(mb->class);
	cdev_del(&mb->cdev);
	unregister_chrdev_region(mb->devt, 1);
}

static const struct of_device_id egombox_of[] = {
	{ .compatible = "ego,mailbox" },
	{ }
};
MODULE_DEVICE_TABLE(of, egombox_of);

static struct platform_driver egombox_driver = {
	.probe  = egombox_probe,
	.remove = egombox_remove,
	.driver = { .name = DRV_NAME, .of_match_table = egombox_of },
};
module_platform_driver(egombox_driver);
MODULE_AUTHOR("linda (EGO-XZ7)");
MODULE_VERSION("1.0");
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("EGO-XZ7 ARM <-> RISC-V mailbox");

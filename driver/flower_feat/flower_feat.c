// SPDX-License-Identifier: GPL-2.0
/*
 * flower_feat.c - Linux driver for flower_feat v3 + its AXI DMA (EGO-XZ7)
 *
 * character device /dev/flower_feat  (same API as v2, plus ioctl / llseek)
 *   write(fd, buf, 65536)   128x128 pixels, one little-endian u32 0x00RRGGBB each
 *                           DMA mode: copy into a coherent DDR buffer, START flower_feat,
 *                           the AXI DMA reads DDR through HP0 and streams the pixels
 *                           (AXI-Stream) into flower_feat; sleep until DONE + DMA IOC.
 *                           CPU mode: the ARM writes every pixel to PIXEL (v2 path).
 *                           f_pos goes back to 0.
 *   read(fd, buf, n)        the result "file" at f_pos (FF_RES_BYTES = 1984 bytes):
 *                           236 features, FG_COUNT, ROW_PROJ, COL_PROJ, mode, times
 *   lseek(fd, off, whence)  move inside that file (e.g. 944 = FG_COUNT)
 *   ioctl(FF_IOC_GET_INFO / FF_IOC_SET_MODE / FF_IOC_SET_FG)   see ego_ioctl.h
 *
 * Inside: alloc_chrdev_region + cdev + class (/dev node), two ISRs installed with
 * devm_request_irq (flower_feat DONE, DMA IOC/error), spinlock for the flags the ISRs
 * share, mutex for one image at a time (write() may sleep).
 *
 * device tree:
 *   flower-feat@43c00000 {
 *       compatible = "ego,flower-feat-3.0", "ego,flower-feat-1.0";
 *       reg = <0x43c00000 0x1000>, <0x40400000 0x10000>;   // flower_feat, axi_dma
 *       interrupts = <0 30 4>, <0 31 4>;                    // GIC 62, 63
 *   };
 */
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/io.h>
#include <linux/interrupt.h>
#include <linux/cdev.h>
#include <linux/device.h>
#include <linux/fs.h>
#include <linux/uaccess.h>
#include <linux/wait.h>
#include <linux/mutex.h>
#include <linux/spinlock.h>
#include <linux/slab.h>
#include <linux/ktime.h>
#include <linux/math64.h>
#include <linux/dma-mapping.h>
#include <linux/delay.h>
#include <linux/version.h>
#include "../include/ego_ioctl.h"

#define DRV_NAME      "flower_feat"
/* flower_feat registers */
#define REG_CTRL      0x000          /* W bit0 START bit1 IRQ_EN ; R bit0 BUSY bit1 DONE */
#define REG_ID        0x004
#define REG_VERSION   0x008
#define REG_PIXCOUNT  0x00C          /* write: clear DONE */
#define REG_PIXEL     0x010
#define REG_FG_CFG    0x018
#define REG_FG_COUNT  0x01C
#define REG_SUMS      0x040
#define REG_HSV       0x100
#define REG_LBP       0x400
#define REG_GRAD      0x500
#define REG_ROWP      0x600
#define REG_COLP      0x800
#define IP_ID         0x464C5746u
/* AXI DMA (simple mode, MM2S channel) */
#define DMA_CR        0x00
#define DMA_SR        0x04
#define DMA_SA        0x18
#define DMA_LEN       0x28
#define DMA_CR_RS     BIT(0)
#define DMA_CR_RESET  BIT(2)
#define DMA_CR_IOC    BIT(12)
#define DMA_CR_ERR    BIT(14)
#define DMA_SR_HALT   BIT(0)
#define DMA_SR_IOC    BIT(12)
#define DMA_SR_ERRS   (BIT(4) | BIT(5) | BIT(6) | BIT(14))

#define IMG_BYTES     (FF_NPIX * 4)

struct ff_dev {
	void __iomem   *base, *dma;
	int             irq, dma_irq;
	dev_t           devt;
	struct cdev     cdev;
	struct class   *class;
	struct device  *dev;
	struct mutex    lock;            /* one image at a time */
	spinlock_t      slock;           /* flags shared with the ISRs */
	wait_queue_head_t wq;
	bool            done, dma_done;
	u32             dma_sr;
	void           *buf;             /* coherent DDR buffer the DMA reads */
	dma_addr_t      buf_bus;
	u32             res[FF_RES_WORDS];
	bool            have_res;
	u32             mode;
	u32             runs, irq_feat, irq_dma, errors;
	u32             last_xfer_us, last_total_us;
};

/* ---------------- interrupt service routines ---------------- */
static irqreturn_t ff_isr(int irq, void *data)
{
	struct ff_dev *ff = data;
	unsigned long flags;

	if (!(ioread32(ff->base + REG_CTRL) & 0x2))
		return IRQ_NONE;
	iowrite32(0, ff->base + REG_PIXCOUNT);          /* acknowledge: clear DONE */
	spin_lock_irqsave(&ff->slock, flags);
	ff->irq_feat++;
	ff->done = true;
	spin_unlock_irqrestore(&ff->slock, flags);
	wake_up(&ff->wq);
	return IRQ_HANDLED;
}

static irqreturn_t ff_dma_isr(int irq, void *data)
{
	struct ff_dev *ff = data;
	unsigned long flags;
	u32 sr = ioread32(ff->dma + DMA_SR);

	if (!(sr & (DMA_SR_IOC | DMA_SR_ERRS)))
		return IRQ_NONE;
	iowrite32(sr & (DMA_SR_IOC | BIT(14)), ff->dma + DMA_SR);   /* W1C */
	spin_lock_irqsave(&ff->slock, flags);
	ff->irq_dma++;
	ff->dma_sr = sr;
	ff->dma_done = true;
	spin_unlock_irqrestore(&ff->slock, flags);
	wake_up(&ff->wq);
	return IRQ_HANDLED;
}

static void ff_dma_reset(struct ff_dev *ff)
{
	int i;

	iowrite32(DMA_CR_RESET, ff->dma + DMA_CR);
	for (i = 0; i < 1000 && (ioread32(ff->dma + DMA_CR) & DMA_CR_RESET); i++)
		udelay(1);
	iowrite32(DMA_CR_RS | DMA_CR_IOC | DMA_CR_ERR, ff->dma + DMA_CR);
}

static void ff_collect(struct ff_dev *ff)
{
	u32 *r = ff->res;
	int i;

	for (i = 0; i < 6; i++)
		r[i] = ioread32(ff->base + REG_SUMS + 4 * i);
	for (i = 0; i < 162; i++)
		r[6 + i] = ioread32(ff->base + REG_HSV + 4 * i);
	for (i = 0; i < 59; i++)
		r[168 + i] = ioread32(ff->base + REG_LBP + 4 * i);
	for (i = 0; i < 9; i++)
		r[227 + i] = ioread32(ff->base + REG_GRAD + 4 * i);
	r[236] = ioread32(ff->base + REG_FG_COUNT);
	for (i = 0; i < 128; i++) {
		r[237 + i] = ioread32(ff->base + REG_ROWP + 4 * i);
		r[365 + i] = ioread32(ff->base + REG_COLP + 4 * i);
	}
}

/* ---------------- file operations ---------------- */
static int ff_open(struct inode *inode, struct file *f)
{
	struct ff_dev *ff = container_of(inode->i_cdev, struct ff_dev, cdev);

	f->private_data = ff;
	dev_dbg(ff->dev, "open: major %u minor %u\n", imajor(inode), iminor(inode));
	return 0;
}

static ssize_t ff_write(struct file *f, const char __user *buf, size_t len, loff_t *off)
{
	struct ff_dev *ff = f->private_data;
	unsigned long flags;
	u64 t0, t1 = 0;
	long ret;
	bool use_dma;

	if (len != IMG_BYTES)
		return -EINVAL;
	if (mutex_lock_interruptible(&ff->lock))
		return -ERESTARTSYS;
	use_dma = ff->mode == FF_MODE_DMA && ff->dma;
	if (copy_from_user(ff->buf, buf, len)) {
		ret = -EFAULT;
		goto out;
	}
	spin_lock_irqsave(&ff->slock, flags);
	ff->done = false;
	ff->dma_done = false;
	spin_unlock_irqrestore(&ff->slock, flags);
	ff->have_res = false;

	t0 = ktime_get_ns();
	iowrite32(0x3, ff->base + REG_CTRL);            /* START + IRQ_EN */
	if (use_dma) {
		if (ioread32(ff->dma + DMA_SR) & (DMA_SR_HALT | DMA_SR_ERRS))
			ff_dma_reset(ff);
		iowrite32(lower_32_bits(ff->buf_bus), ff->dma + DMA_SA);
		iowrite32(IMG_BYTES, ff->dma + DMA_LEN);    /* writing LENGTH starts it */
		ret = wait_event_timeout(ff->wq, READ_ONCE(ff->dma_done), msecs_to_jiffies(500));
		t1 = ktime_get_ns();
		if (!ret || (ff->dma_sr & DMA_SR_ERRS)) {
			dev_warn(ff->dev, "DMA %s (SR 0x%08x)\n", ret ? "error" : "timeout",
				 ioread32(ff->dma + DMA_SR));
			ff->errors++;
			ff_dma_reset(ff);
			ret = -EIO;
			goto out;
		}
	} else {
		iowrite32_rep(ff->base + REG_PIXEL, ff->buf, FF_NPIX); /* AXI back-pressure paces us */
		t1 = ktime_get_ns();
	}
	ret = wait_event_timeout(ff->wq, READ_ONCE(ff->done), msecs_to_jiffies(500));
	if (!ret) {
		dev_warn(ff->dev, "timeout (pixcount %u)\n", ioread32(ff->base + REG_PIXCOUNT));
		ff->errors++;
		ret = -ETIMEDOUT;
		goto out;
	}
	ff_collect(ff);
	ff->last_xfer_us = div_u64(t1 - t0, 1000);
	ff->last_total_us = div_u64(ktime_get_ns() - t0, 1000);
	ff->res[493] = use_dma ? FF_MODE_DMA : FF_MODE_CPU;
	ff->res[494] = ff->last_xfer_us;
	ff->res[495] = ff->last_total_us;
	ff->have_res = true;
	ff->runs++;
	*off = 0;                                       /* VFS stores *off back into f_pos: next read() starts at the features */
	ret = len;
out:
	mutex_unlock(&ff->lock);
	return ret;
}

static ssize_t ff_read(struct file *f, char __user *buf, size_t len, loff_t *off)
{
	struct ff_dev *ff = f->private_data;
	ssize_t ret;

	if (mutex_lock_interruptible(&ff->lock))
		return -ERESTARTSYS;
	if (!ff->have_res) {
		ret = -ENODATA;
	} else if (*off >= FF_RES_BYTES) {
		ret = 0;
	} else {
		if (len > FF_RES_BYTES - *off)
			len = FF_RES_BYTES - *off;
		if (copy_to_user(buf, (u8 *)ff->res + *off, len)) {
			ret = -EFAULT;
		} else {
			*off += len;
			ret = len;
		}
	}
	mutex_unlock(&ff->lock);
	return ret;
}

static loff_t ff_llseek(struct file *f, loff_t off, int whence)
{
	return fixed_size_llseek(f, off, whence, FF_RES_BYTES);
}

static long ff_ioctl(struct file *f, unsigned int cmd, unsigned long arg)
{
	struct ff_dev *ff = f->private_data;
	void __user *up = (void __user *)arg;
	struct ff_info info;
	u32 v;

	switch (cmd) {
	case FF_IOC_GET_INFO:
		memset(&info, 0, sizeof(info));
		info.id = ioread32(ff->base + REG_ID);
		info.version = ioread32(ff->base + REG_VERSION);
		info.mode = ff->mode;
		info.has_dma = ff->dma != NULL;
		info.runs = ff->runs;
		info.irq_feat = ff->irq_feat;
		info.irq_dma = ff->irq_dma;
		info.errors = ff->errors;
		info.last_xfer_us = ff->last_xfer_us;
		info.last_total_us = ff->last_total_us;
		info.fg_cfg = ioread32(ff->base + REG_FG_CFG);
		info.major = MAJOR(ff->devt);
		info.minor = MINOR(ff->devt);
		return copy_to_user(up, &info, sizeof(info)) ? -EFAULT : 0;
	case FF_IOC_SET_MODE:
		if (get_user(v, (u32 __user *)up))
			return -EFAULT;
		if (v > FF_MODE_DMA || (v == FF_MODE_DMA && !ff->dma))
			return -EINVAL;
		mutex_lock(&ff->lock);
		ff->mode = v;
		mutex_unlock(&ff->lock);
		return 0;
	case FF_IOC_SET_FG:
		if (get_user(v, (u32 __user *)up))
			return -EFAULT;
		mutex_lock(&ff->lock);
		iowrite32(v & 0xFFFF, ff->base + REG_FG_CFG);
		mutex_unlock(&ff->lock);
		return 0;
	}
	return -ENOTTY;
}

static const struct file_operations ff_fops = {
	.owner          = THIS_MODULE,
	.open           = ff_open,
	.read           = ff_read,
	.write          = ff_write,
	.unlocked_ioctl = ff_ioctl,
	.llseek         = ff_llseek,
};

/* /sys/class/flower_feat/flower_feat/stats */
static ssize_t stats_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct ff_dev *ff = dev_get_drvdata(dev);

	return sysfs_emit(buf, "runs %u\nirqs %u\ndma_irqs %u\nerrors %u\nmode %s\n"
			  "last_us %u\nxfer_us %u\nversion 0x%08x\n",
			  ff->runs, ff->irq_feat, ff->irq_dma, ff->errors,
			  ff->mode == FF_MODE_DMA ? "dma" : "cpu", ff->last_total_us,
			  ff->last_xfer_us, ioread32(ff->base + REG_VERSION));
}
static DEVICE_ATTR_RO(stats);

/* echo dma|cpu > .../mode */
static ssize_t mode_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct ff_dev *ff = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%s\n", ff->mode == FF_MODE_DMA ? "dma" : "cpu");
}
static ssize_t mode_store(struct device *dev, struct device_attribute *attr,
			  const char *buf, size_t n)
{
	struct ff_dev *ff = dev_get_drvdata(dev);
	u32 m;

	if (sysfs_streq(buf, "dma") && ff->dma)
		m = FF_MODE_DMA;
	else if (sysfs_streq(buf, "cpu"))
		m = FF_MODE_CPU;
	else
		return -EINVAL;
	mutex_lock(&ff->lock);
	ff->mode = m;
	mutex_unlock(&ff->lock);
	return n;
}
static DEVICE_ATTR_RW(mode);

static struct attribute *ff_attrs[] = { &dev_attr_stats.attr, &dev_attr_mode.attr, NULL };
ATTRIBUTE_GROUPS(ff);

/* ---------------- probe / remove ---------------- */
static int ff_probe(struct platform_device *pdev)
{
	struct ff_dev *ff;
	u32 id;
	int ret;

	ff = devm_kzalloc(&pdev->dev, sizeof(*ff), GFP_KERNEL);
	if (!ff)
		return -ENOMEM;
	mutex_init(&ff->lock);
	spin_lock_init(&ff->slock);
	init_waitqueue_head(&ff->wq);

	ff->base = devm_platform_ioremap_resource(pdev, 0);          /* reg[0] flower_feat */
	if (IS_ERR(ff->base))
		return PTR_ERR(ff->base);
	id = ioread32(ff->base + REG_ID);
	if (id != IP_ID) {
		dev_err(&pdev->dev, "wrong IP ID 0x%08x (bitstream without flower_feat?)\n", id);
		return -ENODEV;
	}
	iowrite32(0, ff->base + REG_CTRL);

	ff->irq = platform_get_irq(pdev, 0);                          /* interrupts[0] */
	if (ff->irq < 0)
		return ff->irq;
	ret = devm_request_irq(&pdev->dev, ff->irq, ff_isr, 0, DRV_NAME, ff);
	if (ret)
		return ret;

	/* reg[1] + interrupts[1] = AXI DMA; without them only CPU mode */
	if (platform_get_resource(pdev, IORESOURCE_MEM, 1) &&
	    (ioread32(ff->base + REG_VERSION) >> 16) >= 3) {
		ff->dma = devm_platform_ioremap_resource(pdev, 1);
		if (IS_ERR(ff->dma))
			return PTR_ERR(ff->dma);
		ff->dma_irq = platform_get_irq(pdev, 1);
		if (ff->dma_irq < 0)
			return ff->dma_irq;
		ret = devm_request_irq(&pdev->dev, ff->dma_irq, ff_dma_isr, 0, DRV_NAME "_dma", ff);
		if (ret)
			return ret;
		ret = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
		if (ret)
			return ret;
		ff_dma_reset(ff);
		ff->mode = FF_MODE_DMA;
	} else {
		ff->dma = NULL;
		ff->mode = FF_MODE_CPU;
	}
	ff->buf = dmam_alloc_coherent(&pdev->dev, IMG_BYTES, &ff->buf_bus, GFP_KERNEL);
	if (!ff->buf)
		return -ENOMEM;

	/* char device: region request -> cdev -> class -> /dev/flower_feat */
	ret = alloc_chrdev_region(&ff->devt, 0, 1, DRV_NAME);
	if (ret)
		return ret;
	cdev_init(&ff->cdev, &ff_fops);
	ff->cdev.owner = THIS_MODULE;
	ret = cdev_add(&ff->cdev, ff->devt, 1);
	if (ret)
		goto err_region;
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 4, 0)
	ff->class = class_create(DRV_NAME);
#else
	ff->class = class_create(THIS_MODULE, DRV_NAME);
#endif
	if (IS_ERR(ff->class)) {
		ret = PTR_ERR(ff->class);
		goto err_cdev;
	}
	ff->dev = device_create_with_groups(ff->class, &pdev->dev, ff->devt, ff, ff_groups, DRV_NAME);
	if (IS_ERR(ff->dev)) {
		ret = PTR_ERR(ff->dev);
		goto err_class;
	}
	platform_set_drvdata(pdev, ff);
	dev_info(&pdev->dev, "flower_feat v%x ready: irq %d, dma %s (irq %d), /dev/%s (major %d, minor %d)\n",
		 ioread32(ff->base + REG_VERSION) >> 16, ff->irq, ff->dma ? "on" : "off",
		 ff->dma_irq, DRV_NAME, MAJOR(ff->devt), MINOR(ff->devt));
	return 0;

err_class:
	class_destroy(ff->class);
err_cdev:
	cdev_del(&ff->cdev);
err_region:
	unregister_chrdev_region(ff->devt, 1);
	return ret;
}

static void ff_remove(struct platform_device *pdev)
{
	struct ff_dev *ff = platform_get_drvdata(pdev);

	iowrite32(0, ff->base + REG_CTRL);
	if (ff->dma)
		iowrite32(0, ff->dma + DMA_CR);            /* stop the DMA */
	device_destroy(ff->class, ff->devt);
	class_destroy(ff->class);
	cdev_del(&ff->cdev);
	unregister_chrdev_region(ff->devt, 1);
}

#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 11, 0)
static int ff_remove_compat(struct platform_device *pdev) { ff_remove(pdev); return 0; }
#endif

static const struct of_device_id ff_of_match[] = {
	{ .compatible = "ego,flower-feat-3.0" },
	{ .compatible = "ego,flower-feat-1.0" },
	{ }
};
MODULE_DEVICE_TABLE(of, ff_of_match);

static struct platform_driver ff_driver = {
	.probe  = ff_probe,
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 11, 0)
	.remove = ff_remove,
#else
	.remove = ff_remove_compat,
#endif
	.driver = { .name = DRV_NAME, .of_match_table = ff_of_match },
};
module_platform_driver(ff_driver);

MODULE_AUTHOR("linda (EGO-XZ7)");
MODULE_DESCRIPTION("flower_feat v3 herb feature extractor + AXI DMA driver");
MODULE_VERSION("3.0");
MODULE_LICENSE("GPL");

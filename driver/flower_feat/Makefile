# Kernel module Makefile (kbuild). On the board:  make   (needs /lib/modules/$(uname -r)/build)
# Cross build on a PC:  make KDIR=<linux tree> ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-
obj-m := flower_feat.o
KDIR  ?= /lib/modules/$(shell uname -r)/build
all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules
clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

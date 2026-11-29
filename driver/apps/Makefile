# User programs. On the board:  make        (gcc)
# Cross build on a PC:          make CC=arm-linux-gnueabihf-gcc LDFLAGS=-static
CC      ?= gcc
CFLAGS  ?= -O2 -Wall -Wextra
all: ledirqtest fftest mboxtest
ledirqtest: ledirq_test.c ../include/ego_ioctl.h
	$(CC) $(CFLAGS) -o $@ ledirq_test.c $(LDFLAGS)
fftest: ff_test.c ../include/ego_ioctl.h
	$(CC) $(CFLAGS) -o $@ ff_test.c $(LDFLAGS)
mboxtest: mbox_test.c ../include/ego_ioctl.h
	$(CC) $(CFLAGS) -o $@ mbox_test.c $(LDFLAGS)
clean:
	rm -f ledirqtest fftest mboxtest

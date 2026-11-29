/*
 * ledirq_test.c - user program for /dev/ledirq (HW4)
 *
 *   ./ledirqtest          HW2-2 behaviour in Linux user space: LED0 toggles every second,
 *                         every BTNC press toggles LED1 (poll() sleeps, the ISR wakes it)
 *   ./ledirqtest info     ioctl(LEDIRQ_IOC_GET_INFO): ID, button, COUNT, irq, major/minor
 *   ./ledirqtest regs     ioctl(SET_MODE REGS) + lseek() + read(): dump the 6 registers
 *   ./ledirqtest led N    ioctl(LEDIRQ_IOC_SET_LED, N)
 * file operations used: open, read, write, poll, ioctl, lseek, close
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#include <stdint.h>
#include "../include/ego_ioctl.h"

static const char *names[] = { "LED", "BTN", "PENDING", "MASK", "COUNT", "ID" };

int main(int argc, char **argv)
{
    int fd = open("/dev/ledirq", O_RDWR);
    if (fd < 0) { perror("open /dev/ledirq"); return 1; }

    if (argc > 1 && !strcmp(argv[1], "info")) {
        struct ledirq_info in;
        if (ioctl(fd, LEDIRQ_IOC_GET_INFO, &in) < 0) { perror("ioctl"); return 1; }
        printf("ID 0x%08x  BTN %u  COUNT %u  events %u  irq %u  major %u minor %u\n",
               in.id, in.btn, in.count, in.events, in.irq, in.major, in.minor);
        return 0;
    }
    if (argc > 1 && !strcmp(argv[1], "regs")) {
        uint32_t mode = LEDIRQ_MODE_REGS, v;
        if (ioctl(fd, LEDIRQ_IOC_SET_MODE, &mode) < 0) { perror("ioctl"); return 1; }
        for (int off = 0x14; off >= 0; off -= 4) {           /* backwards: shows lseek */
            if (lseek(fd, off, SEEK_SET) != off) { perror("lseek"); return 1; }
            if (read(fd, &v, 4) != 4) { perror("read"); return 1; }
            printf("0x%02x %-8s 0x%08x\n", off, names[off / 4], v);
        }
        printf("file size (lseek SEEK_END) = %ld bytes\n", (long)lseek(fd, 0, SEEK_END));
        return 0;
    }
    if (argc > 2 && !strcmp(argv[1], "led")) {
        uint32_t v = strtoul(argv[2], NULL, 0);
        if (ioctl(fd, LEDIRQ_IOC_SET_LED, &v) < 0) { perror("ioctl"); return 1; }
        return 0;
    }

    unsigned led = 0;
    char buf[64];
    struct pollfd p = { .fd = fd, .events = POLLIN };

    printf("LED0 blinks every 1 s, press BTNC to toggle LED1 (Ctrl+C to quit)\n");
    for (;;) {
        int r = poll(&p, 1, 1000);               /* sleep up to 1 s */
        if (r < 0) { perror("poll"); break; }
        if (r == 0) {
            led ^= 0x1;                          /* timeout: toggle LED0 */
        } else if (p.revents & POLLIN) {         /* woken by the ISR */
            ssize_t n = read(fd, buf, sizeof(buf) - 1);
            if (n > 0) { buf[n] = '\0'; printf("%s", buf); fflush(stdout); }
            led ^= 0x2;                          /* toggle LED1 */
        }
        dprintf(fd, "%u", led);                  /* write() -> LED register */
    }
    close(fd);
    return 0;
}

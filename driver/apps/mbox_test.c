/*
 * mbox_test.c - user program for /dev/egombox (ARM <-> RISC-V mailbox)
 *
 *   ./mboxtest status            ioctl(MBOX_IOC_STATUS): RISC-V heartbeat, who owns the LEDs
 *   ./mboxtest listen            read() blocks until the RISC-V rings (press BTNC)
 *   ./mboxtest result CLS CONF   tell the RISC-V a result: LED1 blinks CLS+1 times
 *   ./mboxtest leds N            set LED0/LED1 through the RISC-V
 *   ./mboxtest release | take    give led_irq_ctrl to ledirq.ko (HW4) / back to the RISC-V
 * file operations used: open, read, write, poll (through read), ioctl, close;
 * lseek() returns -ESPIPE: a mailbox is a stream, like a pipe.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdint.h>
#include <errno.h>
#include "../include/ego_ioctl.h"

static int send(int fd, uint32_t cmd, uint32_t a, uint32_t b)
{
    uint32_t w[3] = { cmd, a, b };
    if (write(fd, w, sizeof(w)) != sizeof(w)) { perror("write"); return 1; }
    return 0;
}

int main(int argc, char **argv)
{
    int fd = open("/dev/egombox", O_RDWR);
    if (fd < 0) { perror("open /dev/egombox"); return 1; }
    const char *c = argc > 1 ? argv[1] : "status";

    if (!strcmp(c, "status")) {
        struct mbox_status st;
        if (ioctl(fd, MBOX_IOC_STATUS, &st) < 0) { perror("ioctl"); return 1; }
        printf("RISC-V heartbeat %u  (sees led_irq_ctrl ID 0x%08x)  owns LEDs: %s\n",
               st.heartbeat, st.rv_id, st.rv_owns_led ? "RISC-V" : "ARM (ledirq.ko)");
        printf("messages rx %u tx %u lost %u  doorbells %u  major %u minor %u\n",
               st.rx, st.tx, st.lost, st.seq, st.major, st.minor);
        if (lseek(fd, 0, SEEK_SET) < 0 && errno == ESPIPE)
            printf("lseek -> ESPIPE (stream device)\n");
        return 0;
    }
    if (!strcmp(c, "listen")) {
        uint32_t m[MBOX_WORDS];
        printf("press BTNC (Ctrl+C to quit)\n");
        for (;;) {
            if (read(fd, m, sizeof(m)) != sizeof(m)) { perror("read"); return 1; }
            if (m[0] == MBOX_CAPTURE)
                printf("RISC-V: CAPTURE  press %u  hw COUNT %u\n", m[1], m[2]);
            else
                printf("RISC-V: cmd %u  %u %u\n", m[0], m[1], m[2]);
            fflush(stdout);
            send(fd, MBOX_RESULT, m[1] % 5, 90);    /* answer: LED1 blinks */
        }
    }
    if (!strcmp(c, "result") && argc > 3) return send(fd, MBOX_RESULT, atoi(argv[2]), atoi(argv[3]));
    if (!strcmp(c, "leds") && argc > 2)   return send(fd, MBOX_LEDS, strtoul(argv[2], NULL, 0), 0);
    if (!strcmp(c, "busy"))               return send(fd, MBOX_BUSY, 0, 0);
    if (!strcmp(c, "release"))            return send(fd, MBOX_RELEASE, 0, 0);
    if (!strcmp(c, "take"))               return send(fd, MBOX_TAKE, 0, 0);
    fprintf(stderr, "usage: %s status|listen|result CLS CONF|leds N|busy|release|take\n", argv[0]);
    return 1;
}

/*
 * ff_test.c - user program for /dev/flower_feat (flower_feat v3 + AXI DMA)
 *
 *   ./fftest              test image, CPU copy vs DMA: time, bit-exact compare, bounding box
 *   ./fftest N            same, N runs per mode (average time)
 *   ./fftest info         ioctl(FF_IOC_GET_INFO)
 *   ./fftest img.raw      a 128x128 image file (65536 bytes, u32 0x00RRGGBB), DMA mode
 * file operations used: open, write, read, lseek, ioctl, close
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdint.h>
#include <time.h>
#include "../include/ego_ioctl.h"

static uint32_t img[FF_NPIX], res[FF_RES_WORDS], ref[FF_RES_WORDS];

static void make_test_image(void)
{
    /* light background + a brown ellipse x 30..90, y 40..100 (like the testbench) */
    unsigned s = 7;
    for (int y = 0; y < 128; y++)
        for (int x = 0; x < 128; x++) {
            double dx = (x - 60) / 30.5, dy = (y - 70) / 30.5;
            s = s * 1103515245u + 12345u;
            unsigned n = (s >> 16) & 31;
            uint32_t r, g, b;
            if (dx * dx + dy * dy <= 1.0) { r = 150 + n; g = 60 + n / 2; b = 40 + n / 2; }
            else { r = 225 + n % 25; g = r - n % 6; b = r - n % 8; }
            img[y * 128 + x] = (r << 16) | (g << 8) | b;
        }
}

static double now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static int run(int fd, uint32_t mode, int n, uint32_t *out, double *avg_ms)
{
    double t0;
    if (ioctl(fd, FF_IOC_SET_MODE, &mode) < 0) { perror("ioctl SET_MODE"); return -1; }
    t0 = now_ms();
    for (int i = 0; i < n; i++) {
        if (write(fd, img, sizeof(img)) != sizeof(img)) { perror("write"); return -1; }
        if (read(fd, out, FF_RES_BYTES) != FF_RES_BYTES) { perror("read"); return -1; }
    }
    *avg_ms = (now_ms() - t0) / n;
    return 0;
}

static void bbox(const uint32_t *r)
{
    const uint32_t *rows = r + 237, *cols = r + 365;
    int x0 = -1, x1 = -1, y0 = -1, y1 = -1;
    for (int i = 0; i < 128; i++) {
        if (cols[i] >= 3) { if (x0 < 0) x0 = i; x1 = i; }
        if (rows[i] >= 3) { if (y0 < 0) y0 = i; y1 = i; }
    }
    printf("FG_COUNT %u  bounding box x %d..%d  y %d..%d\n", r[236], x0, x1, y0, y1);
}

int main(int argc, char **argv)
{
    int fd = open("/dev/flower_feat", O_RDWR);
    if (fd < 0) { perror("open /dev/flower_feat"); return 1; }

    struct ff_info in;
    if (ioctl(fd, FF_IOC_GET_INFO, &in) < 0) { perror("ioctl GET_INFO"); return 1; }
    printf("flower_feat ID 0x%08x version 0x%08x  dma %s  major %u minor %u  runs %u errors %u\n",
           in.id, in.version, in.has_dma ? "yes" : "no", in.major, in.minor, in.runs, in.errors);
    if (argc > 1 && !strcmp(argv[1], "info"))
        return 0;

    int n = 1;
    if (argc > 1 && atoi(argv[1]) > 0) {
        n = atoi(argv[1]);
    } else if (argc > 1) {
        FILE *f = fopen(argv[1], "rb");
        if (!f || fread(img, 1, sizeof(img), f) != sizeof(img)) { perror(argv[1]); return 1; }
        fclose(f);
        double ms;
        if (run(fd, in.has_dma ? FF_MODE_DMA : FF_MODE_CPU, 1, res, &ms)) return 1;
        bbox(res);
        printf("write+read %.2f ms (PL transfer %u us, total %u us)\n", ms, res[494], res[495]);
        return 0;
    }
    make_test_image();

    double ms_cpu, ms_dma;
    if (run(fd, FF_MODE_CPU, n, ref, &ms_cpu)) return 1;
    printf("CPU copy : %.3f ms per image (transfer %u us, total %u us)\n", ms_cpu, ref[494], ref[495]);
    if (!in.has_dma) return 0;
    if (run(fd, FF_MODE_DMA, n, res, &ms_dma)) return 1;
    printf("DMA      : %.3f ms per image (transfer %u us, total %u us)\n", ms_dma, res[494], res[495]);

    int diff = 0;
    for (int i = 0; i < 493; i++) diff += res[i] != ref[i];
    printf("236 features + projections, CPU vs DMA: %s (%d words differ)\n",
           diff ? "MISMATCH" : "bit-exact", diff);
    bbox(res);

    /* lseek: read FG_COUNT alone, word 236 of the result file */
    uint32_t fg;
    lseek(fd, 236 * 4, SEEK_SET);
    if (read(fd, &fg, 4) == 4) printf("lseek(944) + read(4) -> FG_COUNT %u\n", fg);
    close(fd);
    return diff ? 2 : 0;
}

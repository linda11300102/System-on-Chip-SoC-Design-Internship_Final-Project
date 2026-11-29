/*
 * EGO-XZ7 RISC-V (PicoRV32) firmware: button + LED co-processor.
 *
 *  BTNC pressed  -> tell the ARM "capture" through the mailbox, LED0 on (busy)
 *  ARM: BUSY     -> LED0 on
 *  ARM: RESULT   -> LED0 off, LED1 blinks (class + 1) times
 *                   (class 0xFF = nothing found: LED1 one long blink)
 *  ARM: LEDS     -> set LED0/LED1 directly (test / demo)
 *  no answer from the ARM within 3 s after a capture -> both LEDs blink fast
 *                   3 times (the board still reacts even if Linux is down)
 *  every 0.5 s   -> heartbeat counter in TX_MSG[7] (ARM can see the RISC-V runs)
 *  ARM: RELEASE  -> the RISC-V stops using led_irq_ctrl (button, LEDs) so the
 *                   ARM driver ledirq.ko (HW4) can own it; ARM: TAKE -> back.
 *                   TX_MSG[5] = 1 while the RISC-V owns led_irq_ctrl, 0 released.
 *
 * The RISC-V polls; no interrupts (PicoRV32 built without IRQ support).
 * Mailbox protocol (word 0 = command):
 *   RISC-V -> ARM : [0]=1 CAPTURE  [1]=press number  [2]=hardware COUNT
 *   ARM -> RISC-V : [0]=1 BUSY | 2 RESULT [1]=class [2]=confidence % | 3 LEDS [1]=value
 *                   | 4 RELEASE | 5 TAKE
 */
#include <stdint.h>

#define LEDC_BASE   0x40000000u          /* led_irq_ctrl */
#define MBOX_BASE   0x42010000u          /* mailbox, RISC-V port */
#define REG(b, o)   (*(volatile uint32_t *)((b) + (o)))

#define LED_REG     REG(LEDC_BASE, 0x00)
#define LED_PENDING REG(LEDC_BASE, 0x08)
#define LED_COUNT   REG(LEDC_BASE, 0x10)
#define LED_ID      REG(LEDC_BASE, 0x14)

#define MB_ID       REG(MBOX_BASE, 0x00)
#define MB_DOORBELL REG(MBOX_BASE, 0x04)
#define MB_RXSTAT   REG(MBOX_BASE, 0x08)
#define MB_TX(i)    REG(MBOX_BASE, 0x40 + 4 * (i))
#define MB_RX(i)    REG(MBOX_BASE, 0x80 + 4 * (i))

#define CMD_CAPTURE 1u
#define CMD_BUSY    1u
#define CMD_RESULT  2u
#define CMD_LEDS    3u
#define CMD_RELEASE 4u
#define CMD_TAKE    5u

#ifdef SIM                                /* fast timing for the testbench */
#define TICKS_MS    50u
#else
#define TICKS_MS    50000u                /* 50 MHz FCLK0 */
#endif

static inline uint32_t now(void)
{
    uint32_t c;
    __asm__ volatile ("rdcycle %0" : "=r"(c));
    return c;
}
static uint32_t ms(uint32_t n)            /* n * TICKS_MS without a multiplier */
{
    uint32_t r = 0, a = TICKS_MS;
    while (n) { if (n & 1) r += a; a <<= 1; n >>= 1; }
    return r;
}

/* LED1 blink engine: 'left' half-periods remain, each 'half' ticks long */
static uint32_t blink_left, blink_half, blink_t0, blink_mask;
static uint32_t leds;                      /* shadow of the LED register */

static void set_leds(uint32_t v) { leds = v & 3u; LED_REG = leds; }
static void start_blink(uint32_t times, uint32_t half_ms, uint32_t mask)
{
    blink_left = times * 2 - 1;           /* the first "on" half is set below */
    blink_half = ms(half_ms);
    blink_mask = mask;
    blink_t0 = now();
    set_leds(leds | mask);
}

int main(void)
{
    uint32_t presses = 0, beat = 0, t_beat = now();
    uint32_t waiting = 0, t_wait = 0, own = 1;
    const uint32_t t_500ms = ms(500), t_3s = ms(3000);

    set_leds(0);
    LED_PENDING = 1;                       /* forget presses from before reset */
    MB_RXSTAT = 1;
    MB_TX(6) = LED_ID;                     /* lets the ARM check our view of the bus */
    MB_TX(5) = own;

    for (;;) {
        uint32_t t = now();

        /* ---- button -> capture request to the ARM (only while we own it) */
        if (own && (LED_PENDING & 1u)) {
            LED_PENDING = 1;
            presses++;
            MB_TX(0) = CMD_CAPTURE;
            MB_TX(1) = presses;
            MB_TX(2) = LED_COUNT;
            MB_DOORBELL = 1;
            blink_left = 0;
            set_leds(1);                   /* LED0 = busy */
            waiting = 1; t_wait = t;
        }

        /* ---- message from the ARM */
        if (MB_RXSTAT & 1u) {
            uint32_t cmd = MB_RX(0), arg = MB_RX(1);
            MB_RXSTAT = 1;
            waiting = 0;
            if (cmd == CMD_BUSY) {
                blink_left = 0; set_leds(1);
            } else if (cmd == CMD_RESULT) {
                set_leds(0);
                if (arg == 0xFFu) start_blink(1, 1000, 2);       /* nothing found */
                else              start_blink(arg + 1, 250, 2);  /* class + 1 blinks */
            } else if (cmd == CMD_LEDS) {
                blink_left = 0; set_leds(arg);
            } else if (cmd == CMD_RELEASE) {
                blink_left = 0; waiting = 0;
                set_leds(0);
                own = 0;                   /* hands off: ledirq.ko owns it now */
            } else if (cmd == CMD_TAKE) {
                own = 1;
                LED_PENDING = 1;           /* forget presses the ARM did not take */
                set_leds(0);
            }
            MB_TX(5) = own;
        }

        /* ---- the ARM did not answer */
        if (own && waiting && t - t_wait > t_3s) {
            waiting = 0;
            set_leds(0);
            start_blink(3, 100, 3);
        }

        /* ---- blink engine (fresh time: start_blink() may have run above) */
        t = now();
        if (own && blink_left && t - blink_t0 >= blink_half) {
            blink_t0 = t;
            blink_left--;
            set_leds(leds ^ blink_mask);
            if (!blink_left) set_leds(leds & ~blink_mask);
        }

        /* ---- heartbeat */
        if (t - t_beat >= t_500ms) {
            t_beat = t;
            MB_TX(7) = ++beat;
        }
    }
    return 0;
}

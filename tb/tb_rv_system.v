// tb_rv_system : PicoRV32 subsystem + mailbox + led_irq_ctrl, firmware built
// with -DSIM (1 ms = 50 clocks). The testbench plays the ARM.
`timescale 1ns / 1ps
module tb_rv_system;
    reg clk = 0, rstn = 0, btn = 0;
    always #10 clk = ~clk;
    integer errors = 0;
    task check(input ok, input [8*48-1:0] what);
        begin if (ok) $display("PASS %0s", what); else begin $display("FAIL %0s", what); errors = errors + 1; end end
    endtask

    // ---------------- RISC-V master
    wire [31:0] m_awaddr, m_wdata, m_araddr, m_rdata; wire [2:0] m_awprot, m_arprot; wire [3:0] m_wstrb;
    wire m_awvalid, m_awready, m_wvalid, m_wready, m_bvalid, m_bready, m_arvalid, m_arready, m_rvalid, m_rready;
    wire trap;
    rv_subsys rv(.aclk(clk), .aresetn(rstn), .rv_resetn(1'b1),
        .m_axi_awaddr(m_awaddr), .m_axi_awprot(m_awprot), .m_axi_awvalid(m_awvalid), .m_axi_awready(m_awready),
        .m_axi_wdata(m_wdata), .m_axi_wstrb(m_wstrb), .m_axi_wvalid(m_wvalid), .m_axi_wready(m_wready),
        .m_axi_bresp(2'b00), .m_axi_bvalid(m_bvalid), .m_axi_bready(m_bready),
        .m_axi_araddr(m_araddr), .m_axi_arprot(m_arprot), .m_axi_arvalid(m_arvalid), .m_axi_arready(m_arready),
        .m_axi_rdata(m_rdata), .m_axi_rresp(2'b00), .m_axi_rvalid(m_rvalid), .m_axi_rready(m_rready),
        .trap(trap));

    // ---------------- 1 master -> 2 slaves decoder (stands in for SmartConnect)
    wire sw = (m_awaddr[31:16] == 16'h4201), sr = (m_araddr[31:16] == 16'h4201);
    wire l_awready, l_wready, l_bvalid, l_arready, l_rvalid; wire [31:0] l_rdata; wire [1:0] l_bresp, l_rresp;
    wire b_awready, b_wready, b_bvalid, b_arready, b_rvalid; wire [31:0] b_rdata; wire [1:0] b_bresp, b_rresp;
    assign m_awready = sw ? b_awready : l_awready;
    assign m_wready  = sw ? b_wready  : l_wready;
    assign m_bvalid  = sw ? b_bvalid  : l_bvalid;
    assign m_arready = sr ? b_arready : l_arready;
    assign m_rvalid  = sr ? b_rvalid  : l_rvalid;
    assign m_rdata   = sr ? b_rdata   : l_rdata;

    wire [1:0] leds; wire led_irq;
    led_irq_ctrl #(.DEBOUNCE_CYCLES(10)) ledc (.s_axi_aclk(clk), .s_axi_aresetn(rstn),
        .s_axi_awaddr(m_awaddr[4:0]), .s_axi_awprot(3'b0), .s_axi_awvalid(m_awvalid & !sw), .s_axi_awready(l_awready),
        .s_axi_wdata(m_wdata), .s_axi_wstrb(m_wstrb), .s_axi_wvalid(m_wvalid & !sw), .s_axi_wready(l_wready),
        .s_axi_bresp(l_bresp), .s_axi_bvalid(l_bvalid), .s_axi_bready(m_bready & !sw),
        .s_axi_araddr(m_araddr[4:0]), .s_axi_arprot(3'b0), .s_axi_arvalid(m_arvalid & !sr), .s_axi_arready(l_arready),
        .s_axi_rdata(l_rdata), .s_axi_rresp(l_rresp), .s_axi_rvalid(l_rvalid), .s_axi_rready(m_rready & !sr),
        .btn_in(btn), .led_out(leds), .irq(led_irq));

    // ---------------- mailbox: port r = RISC-V, port a = ARM (BFM)
    wire [11:0] a_awaddr, a_araddr; wire a_awvalid, a_awready, a_wvalid, a_wready, a_bvalid, a_bready;
    wire a_arvalid, a_arready, a_rvalid, a_rready; wire [31:0] a_wdata, a_rdata; wire [3:0] a_wstrb;
    wire [1:0] a_bresp, a_rresp; wire irq_a, irq_r;
    axil_bfm arm(.clk(clk), .awaddr(a_awaddr), .awvalid(a_awvalid), .awready(a_awready),
        .wdata(a_wdata), .wstrb(a_wstrb), .wvalid(a_wvalid), .wready(a_wready),
        .bresp(a_bresp), .bvalid(a_bvalid), .bready(a_bready),
        .araddr(a_araddr), .arvalid(a_arvalid), .arready(a_arready),
        .rdata(a_rdata), .rresp(a_rresp), .rvalid(a_rvalid), .rready(a_rready));
    mailbox mb(.s_axi_aclk(clk), .s_axi_aresetn(rstn),
        .s_axi_a_awaddr(a_awaddr), .s_axi_a_awprot(3'b0), .s_axi_a_awvalid(a_awvalid), .s_axi_a_awready(a_awready),
        .s_axi_a_wdata(a_wdata), .s_axi_a_wstrb(a_wstrb), .s_axi_a_wvalid(a_wvalid), .s_axi_a_wready(a_wready),
        .s_axi_a_bresp(a_bresp), .s_axi_a_bvalid(a_bvalid), .s_axi_a_bready(a_bready),
        .s_axi_a_araddr(a_araddr), .s_axi_a_arprot(3'b0), .s_axi_a_arvalid(a_arvalid), .s_axi_a_arready(a_arready),
        .s_axi_a_rdata(a_rdata), .s_axi_a_rresp(a_rresp), .s_axi_a_rvalid(a_rvalid), .s_axi_a_rready(a_rready),
        .s_axi_r_awaddr(m_awaddr[11:0]), .s_axi_r_awprot(3'b0), .s_axi_r_awvalid(m_awvalid & sw), .s_axi_r_awready(b_awready),
        .s_axi_r_wdata(m_wdata), .s_axi_r_wstrb(m_wstrb), .s_axi_r_wvalid(m_wvalid & sw), .s_axi_r_wready(b_wready),
        .s_axi_r_bresp(b_bresp), .s_axi_r_bvalid(b_bvalid), .s_axi_r_bready(m_bready & sw),
        .s_axi_r_araddr(m_araddr[11:0]), .s_axi_r_arprot(3'b0), .s_axi_r_arvalid(m_arvalid & sr), .s_axi_r_arready(b_arready),
        .s_axi_r_rdata(b_rdata), .s_axi_r_rresp(b_rresp), .s_axi_r_rvalid(b_rvalid), .s_axi_r_rready(m_rready & sr),
        .irq_a(irq_a), .irq_r(irq_r));

    // LED edge counters
    reg [1:0] leds_q = 0; integer rise0 = 0, rise1 = 0;
    always @(posedge clk) begin
        leds_q <= leds;
        if (leds[0] && !leds_q[0]) rise0 = rise0 + 1;
        if (leds[1] && !leds_q[1]) rise1 = rise1 + 1;
    end
    reg trap_seen = 0; always @(posedge clk) if (trap) trap_seen <= 1;

    task press; begin btn = 1; repeat (60) @(posedge clk); btn = 0; repeat (60) @(posedge clk); end endtask
    task ms(input integer n); begin repeat (n * 50) @(posedge clk); end endtask

    reg [31:0] d, hb0, hb1;
    initial begin
        repeat (10) @(posedge clk); rstn = 1;
        ms(20);
        arm.read(12'h000, d);  check(d == 32'h4D424F58, "mailbox ID from the ARM port");
        arm.read(12'h098, d);  $display("     RX_MSG[6]=%h", d); check(d == 32'h4C454431, "RISC-V read led_irq_ctrl ID over AXI");
        arm.write(12'h00C, 1); // ARM irq enable
        ms(600); arm.read(12'h09C, hb0);
        ms(1000); arm.read(12'h09C, hb1);
        check(hb0 >= 1 && hb1 >= hb0 + 1, "heartbeat counter runs");
        $display("     heartbeat %0d -> %0d", hb0, hb1);

        // ---- press -> CAPTURE
        press; ms(2);
        check(irq_a == 1, "BTNC press -> irq to the ARM");
        arm.read(12'h080, d); check(d == 1, "RX_MSG[0] = CAPTURE");
        arm.read(12'h084, d); check(d == 1, "RX_MSG[1] = press 1");
        arm.read(12'h088, d); check(d == 1, "RX_MSG[2] = hardware COUNT 1");
        check(leds == 2'b01, "LED0 on while busy");
        arm.write(12'h008, 1); @(posedge clk); check(irq_a == 0, "W1C clears the ARM irq");

        // ---- RESULT -> LED0 off, LED1 stays off
        rise0 = 0; rise1 = 0;
        arm.write(12'h040, 2); arm.write(12'h044, 2); arm.write(12'h048, 88);
        arm.write(12'h004, 1);
        arm.read(12'h004, d); $display("     doorbell pending right after ring = %0d", d);
        ms(5); arm.read(12'h004, d); check(d == 0, "RISC-V took the doorbell");
        ms(2000);
        check(rise1 == 0 && leds == 2'b00 && rise0 == 0, "RESULT -> LED0 off, LED1 stays off");
        $display("     LED1 rises %0d, LED0 rises %0d", rise1, rise0);

        // ---- RESULT 0xFF (nothing found) -> the LEDs stay off
        rise1 = 0; arm.write(12'h040, 2); arm.write(12'h044, 32'hFF); arm.write(12'h004, 1);
        ms(2500); check(rise1 == 0 && leds == 0, "RESULT none -> the LEDs stay off");

        // ---- press, the ARM stays silent -> both LEDs blink 3 times after 3 s
        arm.write(12'h00C, 0);
        press; ms(2); arm.read(12'h084, d); check(d == 2, "second press number 2");
        rise0 = 0; rise1 = 0;
        ms(2900); check(leds == 2'b01, "still busy before 3 s");
        ms(1000);
        check(rise0 == 3 && rise1 == 3 && leds == 0, "no answer -> both LEDs blink 3 times");
        arm.write(12'h008, 1);

        // ---- LEDS command
        arm.write(12'h040, 3); arm.write(12'h044, 3); arm.write(12'h004, 1); ms(20);
        check(leds == 2'b11, "LEDS command sets both LEDs");

        arm.read(12'h010, d); check(d == 2, "ARM received 2 doorbells (SEQ)");

        // ---- RELEASE: the RISC-V leaves led_irq_ctrl to the ARM (ledirq.ko, HW4)
        arm.read(12'h094, d); check(d == 1, "TX_MSG[5] own = 1 before RELEASE");
        arm.write(12'h040, 4); arm.write(12'h004, 1); ms(20);
        arm.read(12'h094, d); check(d == 0, "RELEASE -> own = 0");
        check(leds == 2'b00, "RELEASE turns the LEDs off");
        press; ms(3500);
        arm.read(12'h010, d); check(d == 2, "released: a press sends no CAPTURE");
        check(leds == 2'b00, "released: no busy LED, no timeout blink");
        check(ledc.pending_reg == 1'b1, "released: PENDING left for the ARM driver");
        // ---- TAKE: back to the RISC-V
        arm.write(12'h040, 5); arm.write(12'h004, 1); ms(20);
        arm.read(12'h094, d); check(d == 1, "TAKE -> own = 1");
        check(ledc.pending_reg == 1'b0, "TAKE clears the old PENDING");
        press; ms(2);
        arm.read(12'h010, d); check(d == 3, "after TAKE a press sends CAPTURE again");
        arm.read(12'h084, d); check(d == 3, "press number 3");
        check(!trap_seen, "RISC-V never trapped");
        $display("TB_ERRORS %0d", errors);
        $finish;
    end
    initial begin #50000000; $display("FAIL timeout"); $finish; end
endmodule

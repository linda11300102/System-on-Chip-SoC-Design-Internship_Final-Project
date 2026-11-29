// tb_led_irq_ctrl.v - simulate led_irq_ctrl: AXI register access + button interrupt
//   iverilog -g2012 -o tb.vvp tb/tb_led_irq_ctrl.v rtl/led_irq_ctrl.v && vvp tb.vvp
`timescale 1ns / 1ps
module tb;
    reg clk = 0, rstn = 0;
    always #10 clk = ~clk;                       // 50 MHz

    reg  [4:0]  awaddr = 0, araddr = 0;
    reg         awvalid = 0, wvalid = 0, bready = 1, arvalid = 0, rready = 1;
    reg  [31:0] wdata = 0;
    wire        awready, wready, bvalid, arready, rvalid;
    wire [31:0] rdata;
    wire [1:0]  bresp, rresp, led;
    wire        irq;
    reg         btn = 0;

    led_irq_ctrl #(.DEBOUNCE_CYCLES(8)) dut (
        .s_axi_aclk(clk), .s_axi_aresetn(rstn),
        .s_axi_awaddr(awaddr), .s_axi_awprot(3'd0), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wstrb(4'hf), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
        .s_axi_araddr(araddr), .s_axi_arprot(3'd0), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
        .btn_in(btn), .led_out(led), .irq(irq));

    task axi_write(input [4:0] a, input [31:0] d);
        begin
            @(posedge clk); awaddr <= a; wdata <= d; awvalid <= 1; wvalid <= 1;
            wait (awready && wready); @(posedge clk); awvalid <= 0; wvalid <= 0;
            wait (bvalid); @(posedge clk);
        end
    endtask
    task axi_read(input [4:0] a, output [31:0] d);
        begin
            @(posedge clk); araddr <= a; arvalid <= 1;
            wait (arready); @(posedge clk); arvalid <= 0;
            wait (rvalid); d = rdata; @(posedge clk);
        end
    endtask
    task press;   // bouncy press, then hold, then release
        integer i;
        begin
            for (i = 0; i < 3; i = i + 1) begin btn = 1; #40; btn = 0; #40; end
            btn = 1; #600; btn = 0; #600;
        end
    endtask

    reg [31:0] v;
    integer errors = 0;
    task check(input [255:0] what, input [31:0] got, input [31:0] exp);
        begin
            $display("%-12s = 0x%08h  %s", what, got, got == exp ? "OK" : "FAIL");
            if (got != exp) errors = errors + 1;
        end
    endtask

    initial begin
        #100 rstn = 1;
        axi_read(5'h14, v);  check("ID",      v, 32'h4C454431);
        axi_write(5'h00, 3); check("LED pins", {30'd0, led}, 3);
        axi_read(5'h00, v);  check("LED reg",  v, 3);
        axi_write(5'h0C, 1);                                   // enable interrupt
        press;
        check("irq",         {31'd0, irq}, 1);
        axi_read(5'h08, v);  check("PENDING", v, 1);
        axi_read(5'h10, v);  check("COUNT",   v, 1);           // bounces counted once
        axi_write(5'h08, 1);                                   // write-1-to-clear
        check("irq clear",   {31'd0, irq}, 0);
        press; press;
        axi_read(5'h10, v);  check("COUNT x3", v, 3);
        axi_write(5'h0C, 0); axi_write(5'h08, 1); press;
        check("masked irq",  {31'd0, irq}, 0);
        axi_read(5'h10, v);  check("COUNT x4", v, 4);
        axi_write(5'h10, 0);                                   // clear COUNT
        axi_read(5'h10, v);  check("COUNT clr", v, 0);
        press;
        axi_read(5'h10, v);  check("COUNT +1", v, 1);
        if (errors == 0) $display("ALL PASS"); else $display("%0d FAIL", errors);
        $finish;
    end
endmodule

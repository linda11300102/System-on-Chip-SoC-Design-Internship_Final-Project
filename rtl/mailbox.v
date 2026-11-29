//==============================================================================
// mailbox : ARM <-> RISC-V message box with doorbell interrupts (custom IP)
//------------------------------------------------------------------------------
// Two AXI4-Lite slave ports on the same clock:
//   s_axi_a : ARM side   (Vivado address 0x4200_0000, 4 KB)
//   s_axi_r : RISC-V side (Vivado address 0x4201_0000, 4 KB)
// Both ports see the same register map, from their own point of view
// ("TX" = what this side sends, "RX" = what the other side sent):
//   0x00 R   ID         0x4D424F58 "MBOX"
//   0x04 W   DOORBELL   write bit0=1: ring the other side (sets its RX pending)
//        R              bit0: my last doorbell not yet taken by the other side
//   0x08 RW1C RX_STATUS bit0: the other side rang me (pending); write 1 clears
//   0x0C RW  IRQ_EN     bit0: irq_x = RX pending & IRQ_EN
//   0x10 R   SEQ        number of doorbells I have received (wraps)
//   0x40..0x5C RW TX_MSG[0..7]  my message words
//   0x80..0x9C R  RX_MSG[0..7]  the other side's message words
// irq_a goes to the ARM GIC (IRQ_F2P), irq_r to the RISC-V (or is polled).
// If both sides ring in the same clock both pendings are set; a doorbell
// and a W1C of the same pending in the same clock: the doorbell wins.
//==============================================================================
`timescale 1ns / 1ps

// AXI4-Lite slave -> simple register bus (one transaction at a time)
module mbox_axil_if (
    input  wire        clk, rstn,
    input  wire [11:0] awaddr, input wire awvalid, output reg awready,
    input  wire [31:0] wdata,  input wire [3:0] wstrb, input wire wvalid, output reg wready,
    output wire [1:0]  bresp,  output reg bvalid, input wire bready,
    input  wire [11:0] araddr, input wire arvalid, output reg arready,
    output reg  [31:0] rdata,  output wire [1:0] rresp, output reg rvalid, input wire rready,
    output wire        wr_en,  output wire [9:0] wr_idx, output wire [31:0] wr_data,
    output wire [9:0]  rd_idx, input wire [31:0] rd_data
);
    assign bresp = 2'b00;
    assign rresp = 2'b00;
    wire accept = awvalid && wvalid && !awready && !bvalid;
    assign wr_en   = awready && awvalid && wready && wvalid;
    assign wr_idx  = awaddr[11:2];
    assign wr_data = wdata;
    assign rd_idx  = araddr[11:2];
    always @(posedge clk) begin
        if (!rstn) begin
            awready <= 1'b0; wready <= 1'b0; bvalid <= 1'b0;
            arready <= 1'b0; rvalid <= 1'b0; rdata <= 32'h0;
        end else begin
            awready <= accept;
            wready  <= accept;
            if (wr_en) bvalid <= 1'b1;
            else if (bvalid && bready) bvalid <= 1'b0;
            arready <= arvalid && !arready && !rvalid;
            if (arready && arvalid) begin rdata <= rd_data; rvalid <= 1'b1; end
            else if (rvalid && rready) rvalid <= 1'b0;
        end
    end
endmodule

module mailbox (
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_axi_a:s_axi_r, ASSOCIATED_RESET s_axi_aresetn" *)
    input  wire        s_axi_aclk,
    input  wire        s_axi_aresetn,
    // ---- ARM side
    input  wire [11:0] s_axi_a_awaddr, input wire [2:0] s_axi_a_awprot, input wire s_axi_a_awvalid, output wire s_axi_a_awready,
    input  wire [31:0] s_axi_a_wdata,  input wire [3:0] s_axi_a_wstrb,  input wire s_axi_a_wvalid,  output wire s_axi_a_wready,
    output wire [1:0]  s_axi_a_bresp,  output wire s_axi_a_bvalid, input wire s_axi_a_bready,
    input  wire [11:0] s_axi_a_araddr, input wire [2:0] s_axi_a_arprot, input wire s_axi_a_arvalid, output wire s_axi_a_arready,
    output wire [31:0] s_axi_a_rdata,  output wire [1:0] s_axi_a_rresp, output wire s_axi_a_rvalid, input wire s_axi_a_rready,
    // ---- RISC-V side
    input  wire [11:0] s_axi_r_awaddr, input wire [2:0] s_axi_r_awprot, input wire s_axi_r_awvalid, output wire s_axi_r_awready,
    input  wire [31:0] s_axi_r_wdata,  input wire [3:0] s_axi_r_wstrb,  input wire s_axi_r_wvalid,  output wire s_axi_r_wready,
    output wire [1:0]  s_axi_r_bresp,  output wire s_axi_r_bvalid, input wire s_axi_r_bready,
    input  wire [11:0] s_axi_r_araddr, input wire [2:0] s_axi_r_arprot, input wire s_axi_r_arvalid, output wire s_axi_r_arready,
    output wire [31:0] s_axi_r_rdata,  output wire [1:0] s_axi_r_rresp, output wire s_axi_r_rvalid, input wire s_axi_r_rready,
    (* X_INTERFACE_INFO = "xilinx.com:signal:interrupt:1.0 irq_a INTERRUPT" *)
    (* X_INTERFACE_PARAMETER = "SENSITIVITY LEVEL_HIGH" *)
    output wire        irq_a,
    (* X_INTERFACE_INFO = "xilinx.com:signal:interrupt:1.0 irq_r INTERRUPT" *)
    (* X_INTERFACE_PARAMETER = "SENSITIVITY LEVEL_HIGH" *)
    output wire        irq_r
);
    localparam [31:0] MBOX_ID = 32'h4D42_4F58;   // "MBOX"
    wire clk = s_axi_aclk, rstn = s_axi_aresetn;

    wire       a_we, r_we;
    wire [9:0] a_wi, r_wi, a_ri, r_ri;
    wire [31:0] a_wd, r_wd;
    reg  [31:0] a_rd, r_rd;

    mbox_axil_if ia (.clk(clk), .rstn(rstn),
        .awaddr(s_axi_a_awaddr), .awvalid(s_axi_a_awvalid), .awready(s_axi_a_awready),
        .wdata(s_axi_a_wdata), .wstrb(s_axi_a_wstrb), .wvalid(s_axi_a_wvalid), .wready(s_axi_a_wready),
        .bresp(s_axi_a_bresp), .bvalid(s_axi_a_bvalid), .bready(s_axi_a_bready),
        .araddr(s_axi_a_araddr), .arvalid(s_axi_a_arvalid), .arready(s_axi_a_arready),
        .rdata(s_axi_a_rdata), .rresp(s_axi_a_rresp), .rvalid(s_axi_a_rvalid), .rready(s_axi_a_rready),
        .wr_en(a_we), .wr_idx(a_wi), .wr_data(a_wd), .rd_idx(a_ri), .rd_data(a_rd));
    mbox_axil_if ir (.clk(clk), .rstn(rstn),
        .awaddr(s_axi_r_awaddr), .awvalid(s_axi_r_awvalid), .awready(s_axi_r_awready),
        .wdata(s_axi_r_wdata), .wstrb(s_axi_r_wstrb), .wvalid(s_axi_r_wvalid), .wready(s_axi_r_wready),
        .bresp(s_axi_r_bresp), .bvalid(s_axi_r_bvalid), .bready(s_axi_r_bready),
        .araddr(s_axi_r_araddr), .arvalid(s_axi_r_arvalid), .arready(s_axi_r_arready),
        .rdata(s_axi_r_rdata), .rresp(s_axi_r_rresp), .rvalid(s_axi_r_rvalid), .rready(s_axi_r_rready),
        .wr_en(r_we), .wr_idx(r_wi), .wr_data(r_wd), .rd_idx(r_ri), .rd_data(r_rd));

    reg [31:0] a2r [0:7];          // ARM TX = RISC-V RX
    reg [31:0] r2a [0:7];          // RISC-V TX = ARM RX
    reg        pend_a, pend_r;     // pend_a: ARM has something to read (RISC-V rang)
    reg        ien_a, ien_r;
    reg [31:0] seq_a, seq_r;

    assign irq_a = pend_a & ien_a;
    assign irq_r = pend_r & ien_r;

    wire a_ring = a_we && a_wi == 10'h001 && a_wd[0];
    wire r_ring = r_we && r_wi == 10'h001 && r_wd[0];
    wire a_ack  = a_we && a_wi == 10'h002 && a_wd[0];
    wire r_ack  = r_we && r_wi == 10'h002 && r_wd[0];

    integer i;
    always @(posedge clk) begin
        if (!rstn) begin
            pend_a <= 1'b0; pend_r <= 1'b0; ien_a <= 1'b0; ien_r <= 1'b0;
            seq_a <= 32'd0; seq_r <= 32'd0;
            for (i = 0; i < 8; i = i + 1) begin a2r[i] <= 32'd0; r2a[i] <= 32'd0; end
        end else begin
            if (r_ring)      begin pend_a <= 1'b1; seq_a <= seq_a + 32'd1; end
            else if (a_ack)        pend_a <= 1'b0;
            if (a_ring)      begin pend_r <= 1'b1; seq_r <= seq_r + 32'd1; end
            else if (r_ack)        pend_r <= 1'b0;
            if (a_we && a_wi == 10'h003) ien_a <= a_wd[0];
            if (r_we && r_wi == 10'h003) ien_r <= r_wd[0];
            if (a_we && a_wi[9:3] == 7'h02) a2r[a_wi[2:0]] <= a_wd;   // 0x40..0x5C
            if (r_we && r_wi[9:3] == 7'h02) r2a[r_wi[2:0]] <= r_wd;
        end
    end

    always @(*) begin
        case (a_ri)
            10'h000: a_rd = MBOX_ID;
            10'h001: a_rd = {31'd0, pend_r};
            10'h002: a_rd = {31'd0, pend_a};
            10'h003: a_rd = {31'd0, ien_a};
            10'h004: a_rd = seq_a;
            default: a_rd = (a_ri[9:3] == 7'h02) ? a2r[a_ri[2:0]] :
                            (a_ri[9:3] == 7'h04) ? r2a[a_ri[2:0]] : 32'd0;
        endcase
        case (r_ri)
            10'h000: r_rd = MBOX_ID;
            10'h001: r_rd = {31'd0, pend_a};
            10'h002: r_rd = {31'd0, pend_r};
            10'h003: r_rd = {31'd0, ien_r};
            10'h004: r_rd = seq_r;
            default: r_rd = (r_ri[9:3] == 7'h02) ? r2a[r_ri[2:0]] :
                            (r_ri[9:3] == 7'h04) ? a2r[r_ri[2:0]] : 32'd0;
        endcase
    end
endmodule

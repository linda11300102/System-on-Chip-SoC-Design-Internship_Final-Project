//==============================================================================
// rv_subsys : PicoRV32 RISC-V soft core with 8 KB local RAM and an
//             AXI4-Lite master port (custom IP)
//------------------------------------------------------------------------------
// RISC-V address map
//   0x0000_0000 - 0x0000_1FFF  local RAM (firmware from rv_fw_ram.v)
//   everything else            -> m_axi (AXI4-Lite master) -> AXI SmartConnect
//                                 0x4000_0000 led_irq_ctrl
//                                 0x4201_0000 mailbox (RISC-V port)
// RV32I, no multiplier, no interrupts (the firmware polls), cycle counter on.
// rv_resetn can hold the core in reset (tie to 1 if unused).
//==============================================================================
`timescale 1ns / 1ps

module rv_subsys (
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF m_axi, ASSOCIATED_RESET aresetn" *)
    input  wire        aclk,
    input  wire        aresetn,
    input  wire        rv_resetn,
    // AXI4-Lite master
    output wire [31:0] m_axi_awaddr,
    output wire [2:0]  m_axi_awprot,
    output wire        m_axi_awvalid,
    input  wire        m_axi_awready,
    output wire [31:0] m_axi_wdata,
    output wire [3:0]  m_axi_wstrb,
    output wire        m_axi_wvalid,
    input  wire        m_axi_wready,
    input  wire [1:0]  m_axi_bresp,
    input  wire        m_axi_bvalid,
    output wire        m_axi_bready,
    output wire [31:0] m_axi_araddr,
    output wire [2:0]  m_axi_arprot,
    output wire        m_axi_arvalid,
    input  wire        m_axi_arready,
    input  wire [31:0] m_axi_rdata,
    input  wire [1:0]  m_axi_rresp,
    input  wire        m_axi_rvalid,
    output wire        m_axi_rready,
    output wire        trap                // core stopped on an illegal instruction
);
    wire        resetn = aresetn & rv_resetn;
    wire        mem_valid, mem_instr;
    wire [31:0] mem_addr, mem_wdata;
    wire [3:0]  mem_wstrb;
    wire        mem_ready;
    wire [31:0] mem_rdata;

    picorv32 #(
        .ENABLE_COUNTERS     (1),
        .ENABLE_COUNTERS64   (0),
        .ENABLE_REGS_DUALPORT(1),
        .BARREL_SHIFTER      (1),
        .COMPRESSED_ISA      (0),
        .ENABLE_MUL          (0),
        .ENABLE_DIV          (0),
        .ENABLE_IRQ          (0),
        .CATCH_MISALIGN      (1),
        .CATCH_ILLINSN       (1),
        .PROGADDR_RESET      (32'h0000_0000),
        .STACKADDR           (32'h0000_2000)
    ) cpu (
        .clk(aclk), .resetn(resetn), .trap(trap),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata),
        .mem_la_read(), .mem_la_write(), .mem_la_addr(), .mem_la_wdata(), .mem_la_wstrb(),
        .pcpi_valid(), .pcpi_insn(), .pcpi_rs1(), .pcpi_rs2(),
        .pcpi_wr(1'b0), .pcpi_rd(32'h0), .pcpi_wait(1'b0), .pcpi_ready(1'b0),
        .irq(32'h0), .eoi(),
        .trace_valid(), .trace_data()
    );

    // ---------------- local RAM
    wire        is_ram = (mem_addr[31:13] == 19'd0);
    reg         ram_ready;
    wire [31:0] ram_rdata;
    wire        ram_en = mem_valid && is_ram && !ram_ready;
    rv_fw_ram ram (.clk(aclk), .en(ram_en), .we(ram_en ? mem_wstrb : 4'b0),
                   .addr(mem_addr[12:2]), .wdata(mem_wdata), .rdata(ram_rdata));
    always @(posedge aclk) ram_ready <= !resetn ? 1'b0 : ram_en;

    // ---------------- AXI4-Lite master for everything else
    wire        axi_valid = mem_valid && !is_ram;
    wire        axi_ready;
    wire [31:0] axi_rdata;
    picorv32_axi_adapter bridge (
        .clk(aclk), .resetn(resetn),
        .mem_axi_awvalid(m_axi_awvalid), .mem_axi_awready(m_axi_awready),
        .mem_axi_awaddr(m_axi_awaddr), .mem_axi_awprot(m_axi_awprot),
        .mem_axi_wvalid(m_axi_wvalid), .mem_axi_wready(m_axi_wready),
        .mem_axi_wdata(m_axi_wdata), .mem_axi_wstrb(m_axi_wstrb),
        .mem_axi_bvalid(m_axi_bvalid), .mem_axi_bready(m_axi_bready),
        .mem_axi_arvalid(m_axi_arvalid), .mem_axi_arready(m_axi_arready),
        .mem_axi_araddr(m_axi_araddr), .mem_axi_arprot(m_axi_arprot),
        .mem_axi_rvalid(m_axi_rvalid), .mem_axi_rready(m_axi_rready), .mem_axi_rdata(m_axi_rdata),
        .mem_valid(axi_valid), .mem_instr(mem_instr), .mem_ready(axi_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(axi_rdata));

    assign mem_ready = is_ram ? ram_ready : axi_ready;
    assign mem_rdata = is_ram ? ram_rdata : axi_rdata;
endmodule

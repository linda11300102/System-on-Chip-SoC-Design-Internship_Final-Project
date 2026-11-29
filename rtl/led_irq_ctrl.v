//==============================================================================
// led_irq_ctrl : AXI4-Lite button-interrupt / LED controller (custom IP)
//------------------------------------------------------------------------------
// Register map (byte offset from base address)
//   0x00  LED      RW  [1:0]  LED outputs (bit0 = LED0, bit1 = LED1)
//   0x04  BTN      RO  [0]    debounced button level (1 = pressed)
//   0x08  PENDING  RW1C[0]    interrupt status: set on each button press,
//                             write 1 to clear
//   0x0C  MASK     RW  [0]    interrupt enable: 1 = allow IRQ
//   0x10  COUNT    RO  [31:0] number of debounced button presses
//   0x14  ID       RO         0x4C454431 ("LED1"), sanity check
//
// irq = PENDING & MASK  (level-high, connect to Zynq IRQ_F2P)
//==============================================================================
`timescale 1ns / 1ps

module led_irq_ctrl #(
    parameter integer C_S_AXI_DATA_WIDTH = 32,
    parameter integer C_S_AXI_ADDR_WIDTH = 5,
    parameter integer DEBOUNCE_CYCLES    = 1000000   // 20 ms @ 50 MHz
)(
    // ---------------- AXI4-Lite slave ----------------
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_axi, ASSOCIATED_RESET s_axi_aresetn" *)
    input  wire                              s_axi_aclk,
    input  wire                              s_axi_aresetn,
    input  wire [C_S_AXI_ADDR_WIDTH-1:0]     s_axi_awaddr,
    input  wire [2:0]                        s_axi_awprot,
    input  wire                              s_axi_awvalid,
    output reg                               s_axi_awready,
    input  wire [C_S_AXI_DATA_WIDTH-1:0]     s_axi_wdata,
    input  wire [(C_S_AXI_DATA_WIDTH/8)-1:0] s_axi_wstrb,
    input  wire                              s_axi_wvalid,
    output reg                               s_axi_wready,
    output wire [1:0]                        s_axi_bresp,
    output reg                               s_axi_bvalid,
    input  wire                              s_axi_bready,
    input  wire [C_S_AXI_ADDR_WIDTH-1:0]     s_axi_araddr,
    input  wire [2:0]                        s_axi_arprot,
    input  wire                              s_axi_arvalid,
    output reg                               s_axi_arready,
    output reg  [C_S_AXI_DATA_WIDTH-1:0]     s_axi_rdata,
    output wire [1:0]                        s_axi_rresp,
    output reg                               s_axi_rvalid,
    input  wire                              s_axi_rready,

    // ---------------- user ports ----------------
    input  wire                              btn_in,     // raw button
    output wire [1:0]                        led_out,    // LED0, LED1
    (* X_INTERFACE_INFO = "xilinx.com:signal:interrupt:1.0 irq INTERRUPT" *)
    (* X_INTERFACE_PARAMETER = "SENSITIVITY LEVEL_HIGH" *)
    output wire                              irq
);

    localparam [31:0] IP_ID = 32'h4C45_4431;   // "LED1"

    assign s_axi_bresp = 2'b00;   // OKAY
    assign s_axi_rresp = 2'b00;

    //--------------------------------------------------------------------------
    // Registers
    //--------------------------------------------------------------------------
    reg [1:0]  led_reg;
    reg        pending_reg;
    reg        mask_reg;
    reg [31:0] count_reg;

    assign led_out = led_reg;
    assign irq     = pending_reg & mask_reg;

    //--------------------------------------------------------------------------
    // Button: 2-FF synchronizer + debounce + rising-edge detect
    //--------------------------------------------------------------------------
    reg        btn_sync0, btn_sync1;
    reg        btn_stable, btn_stable_d;
    reg [31:0] db_cnt;

    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            btn_sync0    <= 1'b0;
            btn_sync1    <= 1'b0;
            btn_stable   <= 1'b0;
            btn_stable_d <= 1'b0;
            db_cnt       <= 32'd0;
        end else begin
            btn_sync0    <= btn_in;
            btn_sync1    <= btn_sync0;
            btn_stable_d <= btn_stable;
            if (btn_sync1 == btn_stable) begin
                db_cnt <= 32'd0;                       // no change
            end else if (db_cnt >= DEBOUNCE_CYCLES - 1) begin
                btn_stable <= btn_sync1;               // stayed long enough
                db_cnt     <= 32'd0;
            end else begin
                db_cnt <= db_cnt + 32'd1;
            end
        end
    end

    wire btn_press = btn_stable & ~btn_stable_d;      // one clock pulse per press

    //--------------------------------------------------------------------------
    // AXI write channel: accept AW and W together, one response
    //--------------------------------------------------------------------------
    wire wr_en = s_axi_awvalid & s_axi_wvalid & ~s_axi_bvalid
                 & ~s_axi_awready & ~s_axi_wready;
    wire [2:0] wr_idx = s_axi_awaddr[4:2];

    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_awready <= 1'b0;
            s_axi_wready  <= 1'b0;
            s_axi_bvalid  <= 1'b0;
        end else begin
            s_axi_awready <= wr_en;
            s_axi_wready  <= wr_en;
            if (wr_en)
                s_axi_bvalid <= 1'b1;
            else if (s_axi_bready & s_axi_bvalid)
                s_axi_bvalid <= 1'b0;
        end
    end

    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            led_reg     <= 2'b00;
            pending_reg <= 1'b0;
            mask_reg    <= 1'b0;
            count_reg   <= 32'd0;
        end else begin
            // register writes
            if (wr_en && s_axi_wstrb[0]) begin
                case (wr_idx)
                    3'd0: led_reg  <= s_axi_wdata[1:0];
                    3'd3: mask_reg <= s_axi_wdata[0];
                    default: ;
                endcase
            end
            // PENDING: hardware set has priority over software clear
            if (btn_press)
                pending_reg <= 1'b1;
            else if (wr_en && s_axi_wstrb[0] && wr_idx == 3'd2 && s_axi_wdata[0])
                pending_reg <= 1'b0;                   // write-1-to-clear
            // COUNT: a write clears it; a press in the same clock is still counted
            if (wr_en && s_axi_wstrb[0] && wr_idx == 3'd4)
                count_reg <= {31'd0, btn_press};
            else if (btn_press)
                count_reg <= count_reg + 32'd1;
        end
    end

    //--------------------------------------------------------------------------
    // AXI read channel
    //--------------------------------------------------------------------------
    wire rd_en = s_axi_arvalid & ~s_axi_rvalid & ~s_axi_arready;

    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_arready <= 1'b0;
            s_axi_rvalid  <= 1'b0;
            s_axi_rdata   <= 32'd0;
        end else begin
            s_axi_arready <= rd_en;
            if (rd_en) begin
                s_axi_rvalid <= 1'b1;
                case (s_axi_araddr[4:2])
                    3'd0: s_axi_rdata <= {30'd0, led_reg};
                    3'd1: s_axi_rdata <= {31'd0, btn_stable};
                    3'd2: s_axi_rdata <= {31'd0, pending_reg};
                    3'd3: s_axi_rdata <= {31'd0, mask_reg};
                    3'd4: s_axi_rdata <= count_reg;
                    3'd5: s_axi_rdata <= IP_ID;
                    default: s_axi_rdata <= 32'd0;
                endcase
            end else if (s_axi_rready & s_axi_rvalid) begin
                s_axi_rvalid <= 1'b0;
            end
        end
    end

endmodule

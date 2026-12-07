// tb_memcount : counts memory accesses of flower_feat for one 128x128 image (DMA path)
//   * external : AXI-Stream beats (= 32-bit words the DMA reads from DDR), AXI4-Lite reads/writes
//   * on-chip  : reads / writes of every register array, sampled from the pixel FSM state
`timescale 1ns / 1ps
module tb_memcount;
    localparam NIMG = 6, NPIX = 16384;
    reg clk = 0, rstn = 0;
    always #10 clk = ~clk;
    reg [23:0] img [0:NIMG*NPIX-1];
    initial $readmemh("images.hex", img);

    wire [11:0] awaddr, araddr; wire awvalid, awready, wvalid, wready, bvalid, bready;
    wire arvalid, arready, rvalid, rready; wire [31:0] wdata, rdata; wire [3:0] wstrb;
    wire [1:0] bresp, rresp; wire irq;
    reg  [31:0] tdata = 0; reg tvalid = 0, tlast = 0; wire tready;
    axil_bfm m(.clk(clk), .awaddr(awaddr), .awvalid(awvalid), .awready(awready),
        .wdata(wdata), .wstrb(wstrb), .wvalid(wvalid), .wready(wready),
        .bresp(bresp), .bvalid(bvalid), .bready(bready),
        .araddr(araddr), .arvalid(arvalid), .arready(arready),
        .rdata(rdata), .rresp(rresp), .rvalid(rvalid), .rready(rready));
    flower_feat d(.s_axi_aclk(clk), .s_axi_aresetn(rstn),
        .s_axi_awaddr(awaddr), .s_axi_awprot(3'b0), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wstrb(wstrb), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
        .s_axi_araddr(araddr), .s_axi_arprot(3'b0), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
        .s_axis_tdata(tdata), .s_axis_tvalid(tvalid), .s_axis_tready(tready), .s_axis_tlast(tlast),
        .irq(irq));

    // counters: R = read, W = write
    integer beats, axr, axw, cyc;
    integer hsvR, hsvW, lbpR, lbpW, grdR, grdW, dsR, dsW, lb0R, lb0W, lb1R, lb1W, rowR, rowW, colR, colW;
    integer sumRW, clrW, pixFSMcyc;
    task zero; begin
        beats=0; axr=0; axw=0; cyc=0; hsvR=0; hsvW=0; lbpR=0; lbpW=0; grdR=0; grdW=0; dsR=0; dsW=0;
        lb0R=0; lb0W=0; lb1R=0; lb1W=0; rowR=0; rowW=0; colR=0; colW=0; sumRW=0; clrW=0; pixFSMcyc=0;
    end endtask
    localparam [3:0] S_IDLE=0, S_A=1, S_B=2, S_W=3, S_L=4, S_G=5, S_N=6, S_H=7, S_G2=8;
    always @(posedge clk) if (rstn) begin
        cyc = cyc + 1;
        if (tvalid && tready) beats = beats + 1;
        if (arvalid && arready) axr = axr + 1;
        if (awvalid && awready) axw = axw + 1;
        if (d.clearing) begin
            if (d.clr_idx < 162) clrW = clrW + 1;
            if (d.clr_idx < 59)  clrW = clrW + 1;
            if (d.clr_idx < 9)   clrW = clrW + 1;
            if (d.clr_idx < 64)  clrW = clrW + 3;
            if (d.clr_idx < 128) clrW = clrW + 2;
        end else begin
            if (d.st != S_IDLE) pixFSMcyc = pixFSMcyc + 1;
            case (d.st)
                S_A:  sumRW = sumRW + 1;                       // 6 accumulators, registers
                S_B:  if (d.x[0]) begin if (!d.y[0]) dsW = dsW + 1; else dsR = dsR + 1; end
                S_H:  begin hsvR = hsvR + 1; hsvW = hsvW + 1;
                            if (d.fg_r) begin rowR=rowR+1; rowW=rowW+1; colR=colR+1; colW=colW+1; end end
                S_W:  begin lb0R=lb0R+1; lb1R=lb1R+1; lb0W=lb0W+1; lb1W=lb1W+1; end
                S_L:  begin lbpR=lbpR+1; lbpW=lbpW+1; end
                S_G2: begin grdR=grdR+1; grdW=grdW+1; end
                default: ;
            endcase
        end
    end

    task stream_img(input integer im);
        integer p;
        begin
            p = 0;
            @(posedge clk); #1; tvalid = 1; tdata = {8'h00, img[im*NPIX]}; tlast = 0;
            while (p < NPIX) begin
                @(posedge clk);
                if (tvalid && tready) begin
                    p = p + 1; #1;
                    if (p < NPIX) begin tdata = {8'h00, img[im*NPIX + p]}; tlast = (p == NPIX-1); end
                    else begin tvalid = 0; tlast = 0; end
                end else #1;
            end
        end
    endtask
    integer n, i, c0, cstart, cdone, ccollect; reg [31:0] v;
    initial begin
        repeat (5) @(posedge clk); rstn = 1; repeat (5) @(posedge clk);
        $display("img fg beats axil_r axil_w | hsvR hsvW lbpR lbpW grdR grdW dsR dsW lb0R lb0W lb1R lb1W rowR rowW colR colW | clearW | clk_start->done clk_collect");
        for (n = 0; n < NIMG; n = n + 1) begin
            zero;
            m.write(12'h000, 3);                   // START + IRQ_EN (driver ff_write)
            stream_img(n);
            while (!irq) @(posedge clk);
            cdone = cyc;
            // driver ff_irq: read STATUS, write PIXCOUNT (ack)
            m.read(12'h000, v); m.write(12'h00C, 0);
            c0 = cyc;
            // driver ff_collect: 6 + 162 + 59 + 9 + 1 + 128*2 = 493 reads
            for (i = 0; i < 6; i = i + 1)   m.read(12'h040 + 4*i, v);
            for (i = 0; i < 162; i = i + 1) m.read(12'h100 + 4*i, v);
            for (i = 0; i < 59; i = i + 1)  m.read(12'h400 + 4*i, v);
            for (i = 0; i < 9; i = i + 1)   m.read(12'h500 + 4*i, v);
            m.read(12'h01C, v);
            for (i = 0; i < 128; i = i + 1) begin m.read(12'h600 + 4*i, v); m.read(12'h800 + 4*i, v); end
            ccollect = cyc - c0;
            $display("%0d %0d %0d %0d %0d | %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d | %0d | %0d %0d",
                n, d.fg_count, beats, axr, axw, hsvR, hsvW, lbpR, lbpW, grdR, grdW, dsR, dsW,
                lb0R, lb0W, lb1R, lb1W, rowR, rowW, colR, colW, clrW, cdone, ccollect);
        end
        $finish;
    end
endmodule

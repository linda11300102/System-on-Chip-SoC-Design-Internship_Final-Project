// tb_flower_feat : flower_feat v3 vs v2 (bit-exact reference, verified on the
// board) + AXI-Stream input + foreground projections.
// Writes v2.txt / v3s.txt (stream) / v3l.txt (AXI-Lite pixels) / v3c.txt
// (stream, other FG_CFG); check_flower_feat.py compares them.
`timescale 1ns / 1ps
module tb_flower_feat;
    localparam NIMG = 6, NPIX = 16384;
    reg clk = 0, rstn = 0;
    always #10 clk = ~clk;                       // 50 MHz like FCLK0

    reg [23:0] img [0:NIMG*NPIX-1];
    initial $readmemh("images.hex", img);

    // ---------------- v2 (reference)
    wire [11:0] a2_awaddr, a2_araddr; wire a2_awvalid, a2_awready, a2_wvalid, a2_wready, a2_bvalid, a2_bready;
    wire a2_arvalid, a2_arready, a2_rvalid, a2_rready; wire [31:0] a2_wdata, a2_rdata; wire [3:0] a2_wstrb;
    wire [1:0] a2_bresp, a2_rresp; wire irq2;
    axil_bfm m2(.clk(clk), .awaddr(a2_awaddr), .awvalid(a2_awvalid), .awready(a2_awready),
        .wdata(a2_wdata), .wstrb(a2_wstrb), .wvalid(a2_wvalid), .wready(a2_wready),
        .bresp(a2_bresp), .bvalid(a2_bvalid), .bready(a2_bready),
        .araddr(a2_araddr), .arvalid(a2_arvalid), .arready(a2_arready),
        .rdata(a2_rdata), .rresp(a2_rresp), .rvalid(a2_rvalid), .rready(a2_rready));
    flower_feat_v2 d2(.s_axi_aclk(clk), .s_axi_aresetn(rstn),
        .s_axi_awaddr(a2_awaddr), .s_axi_awprot(3'b0), .s_axi_awvalid(a2_awvalid), .s_axi_awready(a2_awready),
        .s_axi_wdata(a2_wdata), .s_axi_wstrb(a2_wstrb), .s_axi_wvalid(a2_wvalid), .s_axi_wready(a2_wready),
        .s_axi_bresp(a2_bresp), .s_axi_bvalid(a2_bvalid), .s_axi_bready(a2_bready),
        .s_axi_araddr(a2_araddr), .s_axi_arprot(3'b0), .s_axi_arvalid(a2_arvalid), .s_axi_arready(a2_arready),
        .s_axi_rdata(a2_rdata), .s_axi_rresp(a2_rresp), .s_axi_rvalid(a2_rvalid), .s_axi_rready(a2_rready),
        .irq(irq2));

    // ---------------- v3 (DUT)
    wire [11:0] a3_awaddr, a3_araddr; wire a3_awvalid, a3_awready, a3_wvalid, a3_wready, a3_bvalid, a3_bready;
    wire a3_arvalid, a3_arready, a3_rvalid, a3_rready; wire [31:0] a3_wdata, a3_rdata; wire [3:0] a3_wstrb;
    wire [1:0] a3_bresp, a3_rresp; wire irq3;
    reg  [31:0] tdata = 0; reg tvalid = 0, tlast = 0; wire tready;
    axil_bfm m3(.clk(clk), .awaddr(a3_awaddr), .awvalid(a3_awvalid), .awready(a3_awready),
        .wdata(a3_wdata), .wstrb(a3_wstrb), .wvalid(a3_wvalid), .wready(a3_wready),
        .bresp(a3_bresp), .bvalid(a3_bvalid), .bready(a3_bready),
        .araddr(a3_araddr), .arvalid(a3_arvalid), .arready(a3_arready),
        .rdata(a3_rdata), .rresp(a3_rresp), .rvalid(a3_rvalid), .rready(a3_rready));
    flower_feat d3(.s_axi_aclk(clk), .s_axi_aresetn(rstn),
        .s_axi_awaddr(a3_awaddr), .s_axi_awprot(3'b0), .s_axi_awvalid(a3_awvalid), .s_axi_awready(a3_awready),
        .s_axi_wdata(a3_wdata), .s_axi_wstrb(a3_wstrb), .s_axi_wvalid(a3_wvalid), .s_axi_wready(a3_wready),
        .s_axi_bresp(a3_bresp), .s_axi_bvalid(a3_bvalid), .s_axi_bready(a3_bready),
        .s_axi_araddr(a3_araddr), .s_axi_arprot(3'b0), .s_axi_arvalid(a3_arvalid), .s_axi_arready(a3_arready),
        .s_axi_rdata(a3_rdata), .s_axi_rresp(a3_rresp), .s_axi_rvalid(a3_rvalid), .s_axi_rready(a3_rready),
        .s_axis_tdata(tdata), .s_axis_tvalid(tvalid), .s_axis_tready(tready), .s_axis_tlast(tlast),
        .irq(irq3));

    integer fd, i, n, seed, beats, cyc0, errors;
    reg [31:0] d;

    task dump2(input integer f, input integer im);
        integer a; reg [31:0] v;
        for (a = 0; a < 12'hA00; a = a + 4) begin m2.read(a, v); $fdisplay(f, "%0d %03x %08x", im, a, v); end
    endtask
    task dump3(input integer f, input integer im);
        integer a; reg [31:0] v;
        for (a = 0; a < 12'hA00; a = a + 4) begin m3.read(a, v); $fdisplay(f, "%0d %03x %08x", im, a, v); end
    endtask

    // stream one image with random gaps; an AXI-Lite status read now and then
    task stream_img(input integer im, input integer gap_pct);
        begin stream_part(im, gap_pct, NPIX); end
    endtask
    task stream_part(input integer im, input integer gap_pct, input integer cnt);
        integer p;
        begin
            p = 0;
            while (p < cnt) begin
                @(posedge clk); #1;
                if (tvalid && !tready_q) ; // hold
                if (!tvalid || tready_q) begin
                    if (tvalid && tready_q) p = p + 1;
                    if (p < cnt && ($random(seed) % 100 + 100) % 100 >= gap_pct) begin
                        tvalid = 1; tdata = {8'h00, img[im*NPIX + p]}; tlast = (p == cnt - 1);
                    end else begin
                        tvalid = 0; tlast = 0;
                    end
                end
            end
            tvalid = 0; tlast = 0;
        end
    endtask
    reg tready_q;   // tready sampled at the clock edge
    always @(posedge clk) tready_q <= tready;
    always @(posedge clk) if (tvalid && tready) beats = beats + 1;

    task wait_irq3; begin while (!irq3) @(posedge clk); end endtask

    initial begin
        seed = 12345; errors = 0; beats = 0;
        repeat (5) @(posedge clk); rstn = 1; repeat (5) @(posedge clk);

        m3.read(12'h004, d); if (d !== 32'h464C5746) begin $display("FAIL ID %h", d); errors = errors + 1; end
        m3.read(12'h008, d); if (d !== 32'h00030000) begin $display("FAIL VERSION %h", d); errors = errors + 1; end
        m3.read(12'h018, d); if (d !== 32'h00006028) begin $display("FAIL FG_CFG reset %h", d); errors = errors + 1; end
        // tready must be low before START
        if (tready !== 1'b0) begin $display("FAIL tready high while idle"); errors = errors + 1; end

        // -------- v2 reference
        fd = $fopen("v2.txt", "w");
        for (n = 0; n < NIMG; n = n + 1) begin
            m2.write(12'h000, 3);
            for (i = 0; i < NPIX; i = i + 1) m2.write(12'h010, {8'h00, img[n*NPIX + i]});
            while (!irq2) @(posedge clk);
            dump2(fd, n);
            m2.write(12'h00C, 0);
        end
        $fclose(fd); $display("v2 done");

        // -------- v3, AXI-Stream (DMA path)
        fd = $fopen("v3s.txt", "w");
        for (n = 0; n < NIMG; n = n + 1) begin
            m3.write(12'h000, 3);
            beats = 0; cyc0 = $time;
            stream_img(n, (n == 0) ? 0 : 30);
            wait_irq3;
            if (n == 0) $display("stream, no gaps: %0d clocks for %0d pixels (%0d.%0d clk/pixel)",
                                 ($time - cyc0) / 20, beats, ($time - cyc0) / 20 / NPIX, (($time - cyc0) / 20 * 10 / NPIX) % 10);
            if (beats != NPIX) begin $display("FAIL beats %0d", beats); errors = errors + 1; end
            if (tready !== 1'b0) begin $display("FAIL tready high after DONE"); errors = errors + 1; end
            dump3(fd, n);
            m3.write(12'h00C, 0);
            if (irq3 !== 1'b0) begin $display("FAIL irq not cleared"); errors = errors + 1; end
        end
        $fclose(fd); $display("v3 stream done");

        // -------- v3, AXI-Lite pixel path (old driver) for images 1 and 2
        fd = $fopen("v3l.txt", "w");
        for (n = 1; n <= 2; n = n + 1) begin
            m3.write(12'h000, 3);
            for (i = 0; i < NPIX; i = i + 1) m3.write(12'h010, {8'h00, img[n*NPIX + i]});
            wait_irq3; dump3(fd, n); m3.write(12'h00C, 0);
        end
        $fclose(fd); $display("v3 lite done");

        // -------- v3, other thresholds (C_TH 20, D_TH 50) on the blob
        fd = $fopen("v3c.txt", "w");
        m3.write(12'h018, 32'h0000_3214);
        m3.write(12'h000, 3); stream_img(1, 10); wait_irq3; dump3(fd, 1); m3.write(12'h00C, 0);
        // EgoDesk v3.7 setting (C_TH 40, D_TH 160: D_TH above 127 checks the unsigned compare) on random1
        m3.write(12'h018, 32'h0000_A028);
        m3.write(12'h000, 3); stream_img(0, 10); wait_irq3; dump3(fd, 0); m3.write(12'h00C, 0);
        $fclose(fd);

        // -------- START in the middle of an image restarts cleanly
        m3.write(12'h018, 32'h0000_6028);
        m3.write(12'h000, 3);
        stream_part(1, 0, 3000);                 // 3000 pixels of image 1 ...
        repeat (20) @(posedge clk);
        m3.read(12'h00C, d);
        if (d !== 3000) begin $display("FAIL PIXCOUNT after 3000 = %0d", d); errors = errors + 1; end
        stream_part(1, 0, 1);                    // one more pixel, still in the FSM ...
        m3.write(12'h000, 3);                    // ... when START comes again
        stream_img(2, 0); wait_irq3;             // and a whole image 2
        fd = $fopen("v3r.txt", "w"); dump3(fd, 2); $fclose(fd); m3.write(12'h00C, 0);

        $display("TB_ERRORS %0d", errors);
        $finish;
    end
    initial begin #200000000; $display("FAIL timeout"); $finish; end
endmodule

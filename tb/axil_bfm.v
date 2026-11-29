// Simple AXI4-Lite master BFM for testbenches (one outstanding transaction).
`timescale 1ns / 1ps
module axil_bfm #(parameter AW = 12) (
    input  wire          clk,
    output reg  [AW-1:0] awaddr, output reg awvalid, input wire awready,
    output reg  [31:0]   wdata,  output reg [3:0] wstrb, output reg wvalid, input wire wready,
    input  wire [1:0]    bresp,  input wire bvalid, output reg bready,
    output reg  [AW-1:0] araddr, output reg arvalid, input wire arready,
    input  wire [31:0]   rdata,  input wire [1:0] rresp, input wire rvalid, output reg rready
);
    initial begin
        awaddr = 0; awvalid = 0; wdata = 0; wstrb = 4'hF; wvalid = 0; bready = 0;
        araddr = 0; arvalid = 0; rready = 0;
    end
    task write(input [AW-1:0] a, input [31:0] d);
        reg aw_done, w_done;
        begin
            @(posedge clk); #1;
            awaddr = a; awvalid = 1; wdata = d; wvalid = 1; bready = 1;
            aw_done = 0; w_done = 0;
            while (!(aw_done && w_done)) begin
                @(posedge clk);
                if (awready && awvalid) aw_done = 1;
                if (wready && wvalid)   w_done  = 1;
                #1;
                if (aw_done) awvalid = 0;
                if (w_done)  wvalid  = 0;
            end
            while (!bvalid) begin @(posedge clk); #1; end
            @(posedge clk); #1; bready = 0;
        end
    endtask
    task read(input [AW-1:0] a, output [31:0] d);
        begin
            @(posedge clk); #1;
            araddr = a; arvalid = 1; rready = 1;
            @(posedge clk);
            while (!arready) @(posedge clk);
            #1; arvalid = 0;
            while (!rvalid) begin @(posedge clk); #1; end
            d = rdata;
            @(posedge clk); #1; rready = 0;
        end
    endtask
endmodule

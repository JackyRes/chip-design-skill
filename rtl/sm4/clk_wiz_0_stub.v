// clk_wiz_0_stub.v — FPGA clock wizard stub
// 空壳替换: 输出 tie 0
`timescale 1ns / 1ps
module clk_wiz_0 (
    output wire clk_out1,
    output wire locked,
    input  wire clk_in1_p,
    input  wire clk_in1_n
);
    assign clk_out1 = 1'b0;
    assign locked  = 1'b0;
endmodule

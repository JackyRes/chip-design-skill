// l1_a.v — 深度 1
module l1_a (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_a,
  output wire [7:0] out_a
);
  wire [7:0] l2_sig_a, l2_sig_b;
  l2_c u_l2c (.clk(clk), .rst_n(rst_n), .in_c(in_a),  .out_c(l2_sig_a));
  l2_d u_l2d (.clk(clk), .rst_n(rst_n), .in_d(in_a),  .out_d(l2_sig_b));
  assign out_a = l2_sig_a + l2_sig_b;
endmodule

// l1_b.v — 深度 1 的另一分支
module l1_b (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_b,
  output wire [7:0] out_b
);
  wire [7:0] l2_sig;
  l2_e u_l2e (.clk(clk), .rst_n(rst_n), .in_e(in_b), .out_e(l2_sig));
  assign out_b = l2_sig;
endmodule

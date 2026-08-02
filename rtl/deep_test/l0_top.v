// l0_top.v — 深层嵌套结构 L0
module l0_top (
  input  wire clk,
  input  wire rst_n,
  input  wire [7:0] in_data,
  output wire [7:0] out_data
);

  wire [7:0] l1_sig;

  l1_a u_l1a (
    .clk      (clk),
    .rst_n    (rst_n),
    .in_a     (in_data),
    .out_a    (l1_sig)
  );

  assign out_data = l1_sig;

endmodule

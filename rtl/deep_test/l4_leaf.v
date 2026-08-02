// l4_leaf.v — 深度 4（叶子节点）
module l4_leaf (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_leaf,
  output wire [7:0] out_leaf
);
  // 简单镜像输出
  assign out_leaf = in_leaf;
endmodule

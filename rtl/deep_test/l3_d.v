// l3_d.v — 深度 3
module l3_d (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_d,
  output wire [7:0] out_d
);
  reg [7:0] l3_data;
  wire [7:0] l4_sig;
  l4_leaf u_l4 (.clk(clk), .rst_n(rst_n), .in_leaf(l3_data), .out_leaf(l4_sig));
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) l3_data <= 8'd0;
    else        l3_data <= in_d;
  end
  assign out_d = l4_sig;
endmodule

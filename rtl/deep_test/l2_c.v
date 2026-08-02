// l2_c.v — 深度 2
module l2_c (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_c,
  output wire [7:0] out_c
);
  wire [7:0] l3_sig;
  l3_d u_l3d (.clk(clk), .rst_n(rst_n), .in_d(l3_sig), .out_d(out_c));
  assign l3_sig = in_c + 8'd1;
endmodule

// l2_d.v — 深度 2 另一分支
module l2_d (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_d,
  output wire [7:0] out_d
);
  reg [7:0] pipe;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) pipe <= 8'd0;
    else        pipe <= in_d;
  end
  assign out_d = pipe;
endmodule

// l2_e.v — 深度 2 第三分支
module l2_e (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] in_e,
  output wire [7:0] out_e
);
  reg [7:0] pipe1, pipe2;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin pipe1 <= 8'd0; pipe2 <= 8'd0; end
    else        begin pipe1 <= in_e;  pipe2 <= pipe1; end
  end
  assign out_e = pipe2;
endmodule

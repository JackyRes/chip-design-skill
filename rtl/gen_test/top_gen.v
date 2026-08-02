// top_gen.v — 测试 generate for + ifdef + 参数化模块
`define USE_ECC

module top_gen #(
  parameter CHANNELS = 4,
  parameter DATA_W   = 8
) (
  input  wire                    clk,
  input  wire                    rst_n,
  input  wire [CHANNELS-1:0]     req_i,
  output wire [CHANNELS-1:0]     gnt_o,
  input  wire [CHANNELS*DATA_W-1:0] data_i,
  output wire [CHANNELS*DATA_W-1:0] data_o
);

  genvar i;
  generate
    for (i = 0; i < CHANNELS; i = i + 1) begin : gen_chan
      gen_fifo #(.W(DATA_W)) u_fifo (
        .clk   (clk),
        .rst_n (rst_n),
        .wr_en (req_i[i]),
        .rd_en (gnt_o[i]),
        .din   (data_i[(i+1)*DATA_W-1 -: DATA_W]),
        .dout  (data_o[(i+1)*DATA_W-1 -: DATA_W])
      );
    end
  endgenerate

  arbiter #(.N(CHANNELS)) u_arb (
    .clk   (clk),
    .rst_n (rst_n),
    .req_i (req_i),
    .gnt_o (gnt_o)
  );

`ifdef USE_ECC
  ecc_encoder #(.W(DATA_W)) u_ecc (
    .clk   (clk),
    .rst_n (rst_n),
    .din   (data_o[DATA_W-1:0]),
    .dout  ()
  );
`endif

endmodule

// gen_fifo — 参数化同步 FIFO（测试参数化模块）
module gen_fifo #(
  parameter W = 8,
  parameter D = 4
) (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       wr_en,
  input  wire       rd_en,
  input  wire [W-1:0] din,
  output wire [W-1:0] dout
);
  reg [W-1:0] mem [0:(1<<D)-1];
  reg [D-1:0] wr_ptr, rd_ptr;
  reg [W-1:0] dout_r;

  assign dout = dout_r;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      wr_ptr <= 0;
      rd_ptr <= 0;
    end else begin
      if (wr_en) wr_ptr <= wr_ptr + 1'b1;
      if (rd_en) rd_ptr <= rd_ptr + 1'b1;
    end
  end

  always @(posedge clk) begin
    if (wr_en)
      mem[wr_ptr] <= din;
    dout_r <= mem[rd_ptr];
  end
endmodule

// arbiter — N 路固定优先级仲裁器
module arbiter #(
  parameter N = 4
) (
  input  wire           clk,
  input  wire           rst_n,
  input  wire [N-1:0]   req_i,
  output reg  [N-1:0]   gnt_o
);
  integer j;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      gnt_o <= {N{1'b0}};
    end else begin
      gnt_o <= {N{1'b0}};
      for (j = 0; j < N; j = j + 1) begin
        if (req_i[j]) begin
          gnt_o[j] <= 1'b1;
          disable arb_loop;
        end
      end
    end
  end
endmodule

// ecc_encoder — 条件编译模块（仅 USE_ECC define 时存在）
module ecc_encoder #(parameter W = 8) (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [W-1:0] din,
  output wire [W+3:0] dout
);
  // Simplified Hamming encoder
  assign dout = {din, 4'b0};  // placeholder
endmodule

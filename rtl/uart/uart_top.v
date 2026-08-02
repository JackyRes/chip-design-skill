// uart_top.v — UART 顶层
// 例化 uart_tx (发送) 和 uart_rx (接收)
module uart_top (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [7:0] tx_data,
  input  wire       tx_start,
  output wire       tx_busy,
  output wire       tx,
  input  wire       rx,
  output wire [7:0] rx_data,
  output wire       rx_valid,
  output wire       rx_error
);

  wire baud_tick;

  baud_gen #(.CLK_FREQ(50000000), .BAUD(115200)) u_baud (
    .clk      (clk),
    .rst_n    (rst_n),
    .baud_tick(baud_tick)
  );

  uart_tx u_tx (
    .clk      (clk),
    .rst_n    (rst_n),
    .baud_tick(baud_tick),
    .tx_data  (tx_data),
    .tx_start (tx_start),
    .tx_busy  (tx_busy),
    .tx       (tx)
  );

  uart_rx u_rx (
    .clk      (clk),
    .rst_n    (rst_n),
    .baud_tick(baud_tick),
    .rx       (rx),
    .rx_data  (rx_data),
    .rx_valid (rx_valid),
    .rx_error (rx_error)
  );

endmodule
// baud_gen — 内嵌子模块（波特率生成器）
module baud_gen #(
  parameter CLK_FREQ = 50000000,
  parameter BAUD     = 115200
) (
  input  wire clk,
  input  wire rst_n,
  output reg  baud_tick
);
  localparam DIV = CLK_FREQ / BAUD;
  reg [15:0] cnt;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      cnt <= 16'd0;
      baud_tick <= 1'b0;
    end else begin
      cnt <= (cnt == DIV - 1) ? 16'd0 : cnt + 1'b1;
      baud_tick <= (cnt == DIV - 1);
    end
  end
endmodule

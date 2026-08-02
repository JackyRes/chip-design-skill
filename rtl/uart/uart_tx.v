// uart_tx.v — UART 发送模块
// 包含 TX FSM: IDLE → START → DATA[0..7] → STOP
module uart_tx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       baud_tick,
  input  wire [7:0] tx_data,
  input  wire       tx_start,
  output reg        tx_busy,
  output reg        tx
);

  localparam IDLE  = 2'd0;
  localparam START = 2'd1;
  localparam DATA  = 2'd2;
  localparam STOP  = 2'd3;

  reg [1:0] state, next_state;
  reg [2:0] bit_cnt;
  reg [7:0] shift_reg;

  // FSM state register
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      state <= IDLE;
    else if (baud_tick)
      state <= next_state;
  end

  // FSM next-state logic
  always @(*) begin
    next_state = state;
    case (state)
      IDLE:  if (tx_start) next_state = START;
      START: if (baud_tick) next_state = DATA;
      DATA:  if (baud_tick && bit_cnt == 3'd7) next_state = STOP;
      STOP:  if (baud_tick) next_state = IDLE;
    endcase
  end

  // TX output + bit counter
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      tx <= 1'b1;
      bit_cnt <= 3'd0;
      shift_reg <= 8'd0;
      tx_busy <= 1'b0;
    end else if (baud_tick) begin
      case (state)
        IDLE: begin
          tx <= 1'b1;
          tx_busy <= 1'b0;
        end
        START: begin
          tx <= 1'b0;
          shift_reg <= tx_data;
          bit_cnt <= 3'd0;
          tx_busy <= 1'b1;
        end
        DATA: begin
          tx <= shift_reg[0];
          shift_reg <= {1'b0, shift_reg[7:1]};
          bit_cnt <= bit_cnt + 1'b1;
        end
        STOP: begin
          tx <= 1'b1;
        end
      endcase
    end
  end

endmodule

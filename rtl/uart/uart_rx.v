// uart_rx.v — UART 接收模块
// 包含 RX FSM: IDLE → START_DET → DATA[0..7] → STOP_DET
module uart_rx (
  input  wire       clk,
  input  wire       rst_n,
  input  wire       baud_tick,
  input  wire       rx,
  output reg  [7:0] rx_data,
  output reg        rx_valid,
  output reg        rx_error
);

  localparam IDLE      = 2'd0;
  localparam START_DET = 2'd1;
  localparam DATA      = 2'd2;
  localparam STOP_DET  = 2'd3;

  reg [1:0] state, next_state;
  reg [2:0] bit_cnt;
  reg [7:0] shift_reg;
  reg       rx_sync;

  // Synchronizer (CDC mitigation — single-bit)
  always @(posedge clk) begin
    rx_sync <= rx;
  end

  // RX FSM state register
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n)
      state <= IDLE;
    else if (baud_tick)
      state <= next_state;
  end

  // RX FSM next-state
  always @(*) begin
    next_state = state;
    case (state)
      IDLE:      if (!rx_sync) next_state = START_DET;
      START_DET: if (baud_tick) next_state = DATA;
      DATA:      if (baud_tick && bit_cnt == 3'd7) next_state = STOP_DET;
      STOP_DET:  if (baud_tick) next_state = rx_sync ? IDLE : START_DET;
    endcase
  end

  // RX data capture + validation
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      rx_data  <= 8'd0;
      rx_valid <= 1'b0;
      rx_error <= 1'b0;
      bit_cnt  <= 3'd0;
      shift_reg <= 8'd0;
    end else if (baud_tick) begin
      case (state)
        IDLE: begin
          rx_valid <= 1'b0;
          bit_cnt  <= 3'd0;
        end
        START_DET: begin
          rx_error <= 1'b0;
          bit_cnt  <= 3'd0;
        end
        DATA: begin
          shift_reg <= {rx_sync, shift_reg[7:1]};
          bit_cnt   <= bit_cnt + 1'b1;
        end
        STOP_DET: begin
          rx_data  <= shift_reg;
          rx_valid <= rx_sync;  // valid if stop bit = 1
          rx_error <= !rx_sync; // error if stop bit = 0
        end
      endcase
    end
  end

endmodule

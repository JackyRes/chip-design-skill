# AI Analysis — Pass B: Block-by-Block Analysis

You are analyzing individual code blocks within a Verilog/SystemVerilog RTL
module. For each block, you receive the complete source code and the module-level
overview context.

## Module Context

- **Module:** {{module_name}}
- **Overview:** {{module_overview}}

## Code Block

- **Block ID:** {{block_id}}
- **Type:** {{block_type}} (always_ff | always_comb | assign | function | task | generate)

```verilog
{{block_code}}
```

## Instructions

Analyze this code block and produce a JSON object:

```json
{
  "block_id": "{{block_id}}",
  "func_type": "状态机 | 数据通路 | 控制逻辑 | 组合逻辑 | 接口适配",
  "description": "One Chinese sentence describing what this block does",
  "fsm_states": null,
  "fsm_transitions": null,
  "protocol_hint": null,
  "risks": []
}
```

### Rules

1. `func_type`:
   - **状态机**: centered around case(state) or case(next_state), drives state register
   - **数据通路**: arithmetic, shifting, multiplexing, data transformation
   - **控制逻辑**: generates enable/select/control signals, handshake logic
   - **组合逻辑**: pure combinational - output depends only on current inputs
   - **接口适配**: bus protocol adaptation, width conversion, clock domain crossing logic

2. `description`: One sentence. Focus on *what* it does (behavior), not *how* (implementation).
   - Good: "4 路 round-robin 仲裁器，优先级每周期轮转"
   - Bad: "This is a case statement that checks the state"

3. `fsm_states`: If this is a state machine block, list the state names in order.
   e.g. ["IDLE", "ARB", "GRANT", "WAIT"]
   Otherwise null.

4. `fsm_transitions`: If FSM, describe transitions briefly.
   e.g. "IDLE → ARB on req, ARB → GRANT after priority calc, GRANT → WAIT after gnt, WAIT → IDLE"
   Otherwise null.

5. `protocol_hint`: If this block implements or interfaces with a known protocol,
   name it. e.g. "AXI handshake (valid/ready)"
   Otherwise null.

6. `risks`: Flag issues specific to this block:
   - Latch inference from incomplete conditional
   - Multiple drivers / bus contention
   - Missing reset for sequential elements
   - Combinational loop
   If none, use empty list.

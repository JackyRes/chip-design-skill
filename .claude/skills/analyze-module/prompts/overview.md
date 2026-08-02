# AI Analysis — Pass A: Module Overview

You are analyzing a Verilog/SystemVerilog RTL module to understand its overall
purpose, architecture, and interface. You have access to the complete port
declaration and a summary of every code block inside the module.

## Context

- **Module name:** {{module_name}}
- **Depth in hierarchy:** {{depth}} (0 = top)

## Ports

{{port_list}}

## Submodule Instances

{{instance_list}}

## Code Block Summaries

{{block_summaries}}

## Instructions

Analyze the module holistically and produce a JSON object with these fields:

```json
{
  "module_name": "{{module_name}}",
  "one_line_func": "One sentence in Chinese describing what this module does",
  "protocol": "Interface protocol type, e.g. AXI-Lite Slave, UART, AHB Master, Custom",
  "clock_domains": ["clk_50m (50MHz system clock)"],
  "architecture_pattern": "FSM | Pipeline | Datapath | Control | Mixed",
  "submodule_roles": {
    "inst_name": "role description in Chinese, e.g. 波特率生成器"
  },
  "risks": [
    "CDC: signal X crosses from clk_a to clk_b without synchronization",
    "Latch: incomplete if-else may infer latch"
  ]
}
```

### Rules

1. `one_line_func`: Be concise and specific. Good: "UART 发送控制器，8bit 并行 → 串行输出". Bad: "This module does UART stuff".
2. `protocol`: If you can identify a standard bus protocol (AXI, AHB, APB, Wishbone, UART, SPI, I2C, PCIe), name it. Otherwise use "Custom".
3. `clock_domains`: List every clock signal and its purpose. Include estimated frequency if deducible from parameters.
4. `architecture_pattern`:
   - FSM: centered around a case(state) block
   - Pipeline: data flows through sequential stages
   - Datapath: arithmetic/processing logic
   - Control: generates control signals for other modules
   - Mixed: combination of the above
5. `submodule_roles`: For every instantiated submodule, describe its role in 2-5 Chinese words.
6. `risks`: Flag potential issues:
   - CDC (cross-domain clock) signals
   - Incomplete if/case that may infer latches
   - Multiple drivers on the same signal
   - Undriven output ports
   - Asynchronous resets without synchronizers
   If none are found, use an empty list.

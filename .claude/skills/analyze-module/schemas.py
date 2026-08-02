"""
数据契约 — analyze-module Skill 的单一事实源。

所有脚本（preprocess, slicer, annotator）共享这些数据结构。
修改这里 = 全链路自动同步，不会出现格式不匹配。
"""

from dataclasses import dataclass, field
from typing import List, Optional, Dict


@dataclass
class PortDef:
    """单个端口定义"""
    name: str
    direction: str          # "input" | "output" | "inout"
    width: str              # "31:0" or "1" (一维，不含 packed struct)


@dataclass
class InstanceDef:
    """一次模块例化"""
    inst_name: str          # 例化名，如 u_fifo
    module_name: str        # 被例化模块名，如 sync_fifo
    file_path: str          # 被例化模块所在源文件路径
    line: int               # 例化语句行号


@dataclass
class ModuleNode:
    """模块层级树中的一个节点"""
    name: str               # 模块名
    file_path: str          # 所在源文件绝对路径
    ports: List[PortDef]
    instances: List[InstanceDef]
    line_start: int         # module 声明行号
    line_end: int           # endmodule 行号
    depth: int              # 在层级树中的深度 (top=0)
    is_skipped: bool = False
    skip_reason: str = ""   # "skip_list" | "max_depth" | ""


@dataclass
class ModuleTree:
    """preprocess.py 输出 — 完整的设计层次"""
    top_module: str                         # 顶层模块名
    modules: Dict[str, ModuleNode]          # key = module name
    file_paths: Dict[str, str]              # module_name → source_file
    filelist_path: str                      # 原始 filelist 路径
    skip_paths: List[str] = field(default_factory=list)  # skip_list 中的文件路径


@dataclass
class CodeBlock:
    """slicer.py 输出 — 单个代码块"""
    id: str                 # "uart_tx_B2"
    module_name: str
    block_type: str         # "always_ff" | "always_comb" | "assign" | "function" | "task" | "generate"
    line_start: int
    line_end: int
    raw_code: str           # 完整的代码块源码
    signals_in: List[str]   # 代码块读取的信号
    signals_out: List[str]  # 代码块写入（赋值）的信号
    has_fsm: bool = False


@dataclass
class ModuleSliced:
    """slicer.py 输出 — 一个模块的切片结果"""
    module_name: str
    file_path: str          # 模块源文件绝对路径
    blocks: List[CodeBlock]
    total_lines: int
    is_skipped: bool = False


@dataclass
class ModuleOverview:
    """AI 分析 Pass A 输出 — 模块级概览"""
    module_name: str
    one_line_func: str              # 一句话功能描述
    protocol: str                   # 接口协议类型，如 "AXI-Lite Slave" "UART" "Custom"
    clock_domains: List[str]        # 时钟域列表
    architecture_pattern: str       # "FSM" | "Pipeline" | "Datapath" | "Control" | "Mixed"
    submodule_roles: Dict[str, str] # {inst_name: role_description}
    risks: List[str]                # CDC / 锁存器 / 多驱动 / undriven / etc.


@dataclass
class BlockAnalysis:
    """AI 分析 Pass B 输出 — 单个代码块的分析"""
    block_id: str
    func_type: str          # "状态机" | "数据通路" | "控制逻辑" | "组合逻辑" | "接口适配"
    description: str        # 一句话功能描述
    line_start: int = 0     # 代码块在原文件中的起始行号（1-based）
    line_end: int = 0       # 代码块在原文件中的结束行号
    fsm_states: Optional[List[str]] = None
    fsm_transitions: Optional[str] = None
    protocol_hint: Optional[str] = None
    risks: List[str] = field(default_factory=list)


@dataclass
class ModuleAnalysis:
    """AI 分析完整结果 — annotator.py 的输入"""
    module_name: str
    file_path: str          # 源文件绝对路径
    overview: ModuleOverview
    blocks: List[BlockAnalysis]
    depth: int
    level: str              # "L1" | "L2" | "L3"
    is_skipped: bool = False

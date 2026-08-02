"""
slicer.py — 代码切片：按模块拆分 RTL 文件，识别 always/assign/function 块。

设计：
  ModuleParser (抽象接口)
    ├── RegexModuleParser (Phase 1 — 当前)
    └── VcsModuleParser  (Phase 2 — 后续)
  共用同一个输出 Schema = List[ModuleSliced]

用法:
  python3 slicer.py <module_tree.json> --output <work_dir>
"""

import json
import os
import re
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schemas import ModuleTree, ModuleNode, PortDef, InstanceDef, CodeBlock, ModuleSliced


# ──────────────────────────────────────────────
# Parser 抽象接口
# ──────────────────────────────────────────────

class ModuleParser(ABC):
    """模块解析器抽象接口 — Phase 1 用 Regex, Phase 2 用 VCS"""

    @abstractmethod
    def parse_file(self, file_path: str) -> Tuple[List[dict], List[dict], List[CodeBlock]]:
        """
        解析一个 RTL 文件，返回 (ports, instances, code_blocks)。

        ports:      端口定义列表 (dict 格式，后续转 PortDef)
        instances:  例化列表 (dict 格式，后续转 InstanceDef)
        blocks:     代码块列表 (CodeBlock)
        """
        ...


# ──────────────────────────────────────────────
# Regex 实现 (Phase 1)
# ──────────────────────────────────────────────

class RegexModuleParser(ModuleParser):
    """基于正则表达式的模块解析器"""

    FSM_PATTERN = re.compile(r'case\s*\(\s*(\w+)\s*\)')

    # always/initial block starters
    ALWAYS_RE = re.compile(
        r'^\s*(always(?:_ff|_comb|_latch)?)\s*(@\s*\([^)]*\)|@\s*\w+|comb|latch|\*)?',
        re.MULTILINE
    )
    INITIAL_RE = re.compile(r'^\s*initial\b', re.MULTILINE)
    ASSIGN_RE = re.compile(r'^\s*assign\s+[^=]+\s*=\s*[^;]+;', re.MULTILINE)
    FUNCTION_RE = re.compile(r'^\s*function\b', re.MULTILINE)
    TASK_RE = re.compile(r'^\s*task\b', re.MULTILINE)

    def parse_file(self, file_path: str) -> Tuple[List[dict], List[dict], List[CodeBlock]]:
        if not os.path.exists(file_path):
            return [], [], []

        with open(file_path) as f:
            content = f.read()

        lines = content.split('\n')
        ports = self._extract_ports(content)
        instances = self._extract_instances(content, lines)
        blocks = self._extract_blocks(content, lines)

        return ports, instances, blocks

    def _extract_ports(self, content: str) -> List[dict]:
        """提取端口列表"""
        ports = []
        # 找 module 声明行到 ); 之间的端口
        m = re.search(r'module\s+\w+\s*(?:#\s*\([^)]*\)\s*)?\s*\(', content)
        if not m:
            return ports

        start = m.end()
        depth = 1
        i = start
        while i < len(content) and depth > 0:
            if content[i] == '(':
                depth += 1
            elif content[i] == ')':
                depth -= 1
            i += 1

        port_text = content[start:i-1]
        # 简单按 input/output/inout 分割
        for line in port_text.split('\n'):
            line = line.strip().rstrip(',').strip()
            if not line:
                continue
            m = re.match(r'(input|output|inout)\s+(?:\[\s*([^\]]+)\s*\]\s*)?(.*)', line)
            if m:
                direction = m.group(1)
                width = m.group(2).strip() if m.group(2) else "1"
                sigs = m.group(3).strip()
                for sig in re.split(r'\s*,\s*', sigs):
                    sig = sig.strip()
                    if sig:
                        ports.append({"name": sig, "direction": direction, "width": width})
        return ports

    def _extract_instances(self, content: str, lines: List[str]) -> List[dict]:
        """提取例化"""
        instances = []
        # 匹配 module_name inst_name ( .port(sig), ... )
        inst_pat = re.compile(
            r'^\s*(\w+)\s+(?:#\s*\([^)]*\)\s*)?'  # module name + optional param override
            r'(\w+)\s*\(\s*\.',                     # inst name + ( .port
            re.MULTILINE
        )
        keywords = {'module', 'endmodule', 'macromodule', 'function', 'endfunction',
                     'task', 'endtask', 'begin', 'end', 'case', 'if', 'else', 'for',
                     'while', 'always', 'initial', 'generate', 'endgenerate',
                     'specify', 'endspecify', 'primitive', 'endprimitive', 'table'}

        for m in inst_pat.finditer(content):
            mod_name = m.group(1)
            inst_name = m.group(2)
            if mod_name in keywords:
                continue
            line_no = content[:m.start()].count('\n') + 1
            instances.append({
                "inst_name": inst_name,
                "module_name": mod_name,
                "file_path": "",
                "line": line_no,
            })
        return instances

    def _extract_blocks(self, content: str, lines: List[str]) -> List[CodeBlock]:
        """逐行扫描提取 always/assign/function/task/initial 代码块"""
        blocks = []
        block_id = 0
        total_lines = len(lines)
        i = 0
        # 跳过 module..endmodule 之外的内容
        # 找到第一个 module 行
        module_start = 0
        module_end = total_lines
        for idx, line in enumerate(lines):
            if re.match(r'^\s*module\s+\w+', line):
                module_start = idx
                break
        # 从后往前找匹配的 endmodule
        depth = 0
        in_module = False
        for idx in range(module_start, total_lines):
            stripped = lines[idx].strip()
            if re.match(r'^\s*module\s+\w+', stripped) and not stripped.startswith('//'):
                in_module = True
                depth += 1
            elif re.match(r'^\s*endmodule\b', stripped) and in_module:
                depth -= 1
                if depth == 0:
                    module_end = idx + 1
                    break

        i = module_start
        while i < module_end:
            line = lines[i]
            stripped = line.strip()

            # 跳过注释和空行
            if not stripped or stripped.startswith('//'):
                i += 1
                continue

            # always 块
            m = self.ALWAYS_RE.match(line)
            if m:
                start_line = i + 1
                # 找下一个 begin 或直接分号
                code_start = []
                j = i
                has_begin = False
                while j < module_end:
                    code_start.append(lines[j])
                    if '{' in lines[j] or re.search(r'\bbegin\b', lines[j]) and not lines[j].strip().startswith('//'):
                        has_begin = True
                        break
                    if ';' in lines[j] and not re.search(r'\bbegin\b', lines[j]):
                        # single-line always, no begin/end
                        j += 1
                        break
                    j += 1

                raw_lines = code_start[:]
                if has_begin:
                    # 找匹配的 end
                    bdepth = 1
                    j += 1
                    while j < module_end and bdepth > 0:
                        raw_lines.append(lines[j])
                        # count begin/end
                        stripped_j = lines[j].strip()
                        if not stripped_j.startswith('//'):
                            begins = len(re.findall(r'\bbegin\b', stripped_j))
                            ends = len(re.findall(r'\bend\b', stripped_j))
                            bdepth += begins - ends
                        j += 1

                raw = '\n'.join(raw_lines)
                end_line = j

                block_type = "always_ff" if "_ff" in m.group(0) else (
                    "always_comb" if "_comb" in m.group(0) else "always"
                )
                has_fsm = bool(self.FSM_PATTERN.search(raw))
                block_id += 1
                blocks.append(CodeBlock(
                    id=f"B{block_id}",
                    module_name="",
                    block_type=block_type,
                    line_start=start_line,
                    line_end=end_line,
                    raw_code=raw.strip(),
                    signals_in=[],
                    signals_out=[],
                    has_fsm=has_fsm,
                ))
                i = j
                continue

            # assign 语句
            m_assign = self.ASSIGN_RE.match(line)
            if m_assign:
                block_id += 1
                blocks.append(CodeBlock(
                    id=f"B{block_id}", module_name="",
                    block_type="assign",
                    line_start=i + 1, line_end=i + 1,
                    raw_code=stripped,
                    signals_in=[], signals_out=[],
                ))
                i += 1
                continue

            # function
            m_func = self.FUNCTION_RE.match(line)
            if m_func:
                start_line = i + 1
                raw_lines = [line]
                j = i + 1
                while j < module_end:
                    raw_lines.append(lines[j])
                    if re.match(r'^\s*endfunction\b', lines[j]):
                        j += 1
                        break
                    j += 1
                block_id += 1
                blocks.append(CodeBlock(
                    id=f"B{block_id}", module_name="",
                    block_type="function",
                    line_start=start_line, line_end=j,
                    raw_code='\n'.join(raw_lines).strip(),
                    signals_in=[], signals_out=[],
                ))
                i = j
                continue

            i += 1

        return blocks


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def load_module_tree(tree_file: str) -> ModuleTree:
    """从 JSON 加载 ModuleTree"""
    with open(tree_file) as f:
        data = json.load(f)

    # JSON → dataclass 转换
    modules = {}
    for name, node_data in data.get("modules", {}).items():
        ports = [PortDef(**p) if isinstance(p, dict) else p for p in node_data.get("ports", [])]
        instances = [InstanceDef(**i) if isinstance(i, dict) else i for i in node_data.get("instances", [])]
        modules[name] = ModuleNode(
            name=node_data["name"],
            file_path=node_data["file_path"],
            ports=ports,
            instances=instances,
            line_start=node_data.get("line_start", 0),
            line_end=node_data.get("line_end", 0),
            depth=node_data.get("depth", -1),
            is_skipped=node_data.get("is_skipped", False),
            skip_reason=node_data.get("skip_reason", ""),
        )

    return ModuleTree(
        top_module=data["top_module"],
        modules=modules,
        file_paths=data.get("file_paths", {}),
        filelist_path=data.get("filelist_path", ""),
        skip_paths=data.get("skip_paths", []),
    )


def slice_all_modules(tree: ModuleTree, parser: ModuleParser = None) -> List[ModuleSliced]:
    """对所有非跳过模块做代码切片"""
    if parser is None:
        parser = RegexModuleParser()

    results: List[ModuleSliced] = []
    total_blocks = 0
    module_count = sum(1 for m in tree.modules.values()
                       if m.depth >= 0 and not m.is_skipped)

    for name, node in tree.modules.items():
        if node.depth < 0:
            continue  # 不在分析范围内的模块（超出深度但未标记）

        if node.is_skipped:
            results.append(ModuleSliced(
                module_name=name,
                file_path=node.file_path,
                blocks=[],
                total_lines=node.line_end - node.line_start + 1,
                is_skipped=True,
            ))
            continue

        ports, instances, blocks = parser.parse_file(node.file_path)

        # 填充 module_name
        for b in blocks:
            b.module_name = name

        total_blocks += len(blocks)
        total_lines = node.line_end - node.line_start + 1

        results.append(ModuleSliced(
            module_name=name,
            file_path=node.file_path,
            blocks=blocks,
            total_lines=total_lines,
            is_skipped=False,
        ))

    print(f"[slicer] Found {total_blocks} code blocks across {module_count} modules.")
    return results


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 slicer.py <module_tree.json> [--parser regex]")
        sys.exit(1)

    tree_file = sys.argv[1]
    tree = load_module_tree(tree_file)

    parser_choice = "regex"
    for i, arg in enumerate(sys.argv):
        if arg == "--parser" and i + 1 < len(sys.argv):
            parser_choice = sys.argv[i + 1]

    if parser_choice == "vcs":
        print("[slicer] VCS parser not yet implemented — falling back to regex")
        parser = RegexModuleParser()
    else:
        parser = RegexModuleParser()

    results = slice_all_modules(tree, parser)

    # 输出 JSON
    output_path = os.path.join(os.path.dirname(tree_file), "sliced_modules.json")
    with open(output_path, "w") as f:
        json.dump(
            {"modules": [r.__dict__ for r in results]},
            f, indent=2, default=lambda o: o.__dict__, ensure_ascii=False
        )
    print(f"[slicer] Output: {output_path}")


if __name__ == "__main__":
    main()

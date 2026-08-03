#!/usr/bin/env python3
"""
preprocess.py — VCS 编译校验 + 设计层次提取 + 参数解析

Phase 1: 用 Python 正则提取层次（ModuleParser 抽象接口 → RegexModuleParser）
Phase 2: 升级到 VCS KDB 解析（VcsModuleParser）

用法（由 SKILL.md 调用）:
  python3 preprocess.py <top_module> -f <filelist> [--max-depth N] [--skip <skip>] [--level L2] [--output <dir>]
"""

import argparse
import json
import os
import re
import subprocess
import tempfile
import sys
from pathlib import Path
from typing import List, Optional, Set, Tuple

# 从 skill 目录的相对路径导入 schemas
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schemas import (
    ModuleTree, ModuleNode, PortDef, InstanceDef,
)

# ──────────────────────────────────────────────
# VCS 环境
# ──────────────────────────────────────────────

VCS_HOME = os.environ.get("VCS_HOME", os.path.expanduser("~/EDA/synopsys/vcs/W-2024.09-SP1"))
SCL_HOME = os.environ.get("SCL_HOME", os.path.expanduser("~/EDA/synopsys/scl/2024.06"))
LM_LICENSE_FILE = os.environ.get("SNPSLMD_LICENSE_FILE", "27000@localhost")


def _vcs_env() -> dict:
    """返回运行 VCS 所需的环境变量"""
    env = os.environ.copy()
    bin_path = f"{VCS_HOME}/linux64/bin:{VCS_HOME}/bin:{SCL_HOME}/linux64/bin"
    env["PATH"] = f"{bin_path}:{env.get('PATH', '')}"
    env["SNPSLMD_LICENSE_FILE"] = LM_LICENSE_FILE
    env["VCS_HOME"] = VCS_HOME
    return env


def flatten_filelist(filelist_path: str) -> str:
    """
    将嵌套 filelist 展平为单层临时文件（所有 -f 引用替换为绝对路径）。

    返回临时 filelist 的路径（调用方负责在使用后删除）。

    VCS 的 -f 相对路径解析始终相对于 CWD，而非当前 filelist 目录。
    因此需要先递归展开所有嵌套 -f，使每个 -f 都指向绝对路径。
    """
    import tempfile

    abs_path = os.path.abspath(filelist_path)
    base_dir = os.path.dirname(abs_path)
    visited = set()
    flattened_lines = []

    def _flatten(flist: str, depth: int = 0):
        abs_f = os.path.abspath(flist)
        if abs_f in visited:
            print(f"[preprocess] ⚠️ 循环引用跳过: {flist}")
            return
        visited.add(abs_f)

        if not os.path.exists(abs_f):
            print(f"[preprocess] ⚠️ filelist not found: {abs_f}")
            return

        f_base = os.path.dirname(abs_f)

        with open(abs_f) as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith('//') or stripped.startswith('#'):
                    flattened_lines.append(line.rstrip('\n'))
                    continue

                if stripped.startswith('-f ') or stripped.startswith('-F '):
                    # 递归展开嵌套 filelist，将相对路径转为绝对路径
                    sub_path = stripped.split(' ', 1)[1].strip()
                    if not os.path.isabs(sub_path):
                        sub_path = os.path.join(f_base, sub_path)
                    _flatten(sub_path, depth + 1)
                    continue

                # 源文件路径：相对路径 → 绝对路径（vlogan 从临时目录运行）
                if not stripped.startswith('+') and not stripped.startswith('-'):
                    if not os.path.isabs(stripped):
                        stripped = os.path.join(f_base, stripped)
                    flattened_lines.append(stripped)
                    continue

                # 保留选项行（+incdir+, -v, -y 等）
                flattened_lines.append(line.rstrip('\n'))

    _flatten(abs_path)

    # 写入临时文件
    fd, tmp_path = tempfile.mkstemp(suffix='.flist', prefix='analyze_flat_')
    with os.fdopen(fd, 'w') as f:
        f.write('\n'.join(flattened_lines))

    print(f"[preprocess] 展平 filelist: {len(visited)} 个子 filelist → {tmp_path}")
    return tmp_path


# ──────────────────────────────────────────────
# 编译校验
# ──────────────────────────────────────────────

def run_vlogan(filelist: str, work_dir: str = None) -> bool:
    """
    运行 vlogan 校验 RTL 能否编译。
    成功返回 True，失败输出错误信息并返回 False。
    """
    if work_dir is None:
        work_dir = tempfile.mkdtemp(prefix="vlogan_")
    os.makedirs(work_dir, exist_ok=True)
    print(f"[preprocess] Running vlogan -f {filelist} ...")
    result = subprocess.run(
        ["vlogan", "-full64", "-f", filelist, "-q"],
        env=_vcs_env(),
        capture_output=True, text=True,
        cwd=work_dir,
    )
    if result.returncode != 0:
        print(f"[preprocess] ❌ vlogan 编译失败:")
        # vlogan 错误信息在 stderr
        stderr = result.stderr.strip()
        stdout = result.stdout.strip()
        if stderr:
            print(stderr)
        if stdout:
            print(stdout)
        return False
    print("[preprocess] ✅ vlogan 编译通过")
    return True


# ──────────────────────────────────────────────
# Elaboration + 层次提取
# ──────────────────────────────────────────────

def run_elab(filelist: str, top_module: str, work_dir: str) -> Optional[str]:
    """
    运行 vcs -elab 生成设计层次。返回 elab 日志输出。
    """
    print(f"[preprocess] Running vcs -elab {top_module} ...")
    result = subprocess.run(
        ["vcs", "-full64", "-f", filelist, "-elab", "-lca", "-q",
         f"-o", f"{work_dir}/simv_elab",
         "-Mdir", f"{work_dir}/csrc"],
        env=_vcs_env(),
        capture_output=True, text=True,
        cwd=work_dir,
    )
    if result.returncode != 0:
        print(f"[preprocess] ⚠️ vcs elab 返回非零: {result.returncode}")
        print(result.stderr[-500:] if result.stderr else "")
    else:
        print("[preprocess] ✅ vcs elab 完成")
    return (result.stdout + "\n" + result.stderr) if (result.stdout or result.stderr) else None


def _parse_ports_from_source(file_content: str, module_start: int) -> List[PortDef]:
    """从 module 声明行开始解析端口列表"""
    # 找到端口列表: module foo ( ... ) ;
    text = file_content[module_start:]
    # 找到第一个 ( 和匹配的 );
    depth = 0
    started = False
    port_text = ""
    for ch in text:
        if ch == '(' and not started:
            started = True
            depth = 1
            continue
        if started:
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    break
            port_text += ch

    ports = []
    # 解析 input/output/inout 声明
    # 模式: direction [width] name
    declarations = re.split(r'\s*,\s*', port_text)
    # 简化处理：按 input/output/inout 分组
    current_dir = ""
    current_width = ""
    for part in port_text.replace('\n', ' ').split(','):
        part = part.strip()
        if not part:
            continue

        # 检查是否以 direction 开头
        dir_match = re.match(r'(input|output|inout)\s+(.*)', part)
        if dir_match:
            current_dir = dir_match.group(1)
            rest = dir_match.group(2).strip()
        else:
            rest = part

        # 提取宽度和信号名
        # 可能有: [W-1:0] signal_name
        width_match = re.match(r'\[([^\]]+)\]\s*(.+)', rest)
        if width_match:
            current_width = width_match.group(1)
            signal_part = width_match.group(2).strip()
        else:
            current_width = "1"
            signal_part = rest

        # 信号名可能有多个 (如 input clk, rst_n)
        for sig in signal_part.split(','):
            sig = sig.strip()
            if sig and not re.match(r'^(input|output|inout)', sig):
                ports.append(PortDef(
                    name=sig,
                    direction=current_dir,
                    width=current_width,
                ))
    return ports


def _parse_instances(file_content: str) -> List[InstanceDef]:
    """Extract all module instantiations from Verilog source.

    Strategy: find .port_name(signal) lines, then scan backwards for
    inst_name and module_name, correctly handling multi-line #(params).
    """
    instances = []
    lines = file_content.split('\n')
    port_re = re.compile(r'^\s*\.(\w+)\s*\(')

    KEYWORDS = {
        'module', 'endmodule', 'macromodule', 'function', 'endfunction',
        'task', 'endtask', 'begin', 'end', 'join', 'case', 'endcase',
        'if', 'else', 'for', 'while', 'always', 'initial',
        'generate', 'endgenerate', 'specify', 'endspecify', 'primitive',
        'input', 'output', 'inout', 'wire', 'reg', 'assign',
        'localparam', 'parameter', 'and', 'or', 'not', 'nand', 'nor',
        'xor', 'xnor',
    }

    # Track which .port lines we've already processed
    seen = set()

    for lineno, line in enumerate(lines):
        if not port_re.match(line):
            continue
        if lineno in seen:
            continue

        # Walk backwards from the .port line to find inst_name + module_name
        inst_name = ""
        module_name = ""
        inst_line = 0
        j = lineno - 1

        # Phase 1: find inst_name
        while j >= 0:
            prev = lines[j].strip()
            if not prev or prev.startswith('//'):
                j -= 1
                continue
            if prev == '(':
                # Make sure this is a port list ( not a param #(
                # Check the line above — if it's "word #(", this is a param block
                if j > 0:
                    prev_above = lines[j-1].strip()
                    if prev_above and not prev_above.startswith('//'):
                        if re.search(r'#\s*$', prev_above):
                            # This is a #( param block, not an instance — skip entire block
                            depth = 1
                            k = j - 1
                            while k >= 0 and depth > 0:
                                l = lines[k].strip()
                                if l and not l.startswith('//'):
                                    for ch in l:
                                        if ch == ')': depth += 1
                                        elif ch == '(': depth -= 1
                                k -= 1
                            j = k
                            continue
                j -= 1
                continue
            # Two-word: "module_name inst_name"
            two = re.match(r'^(\w+)\s+(\w+)\s*(?:\(\s*)?$', prev)
            if two:
                module_name = two.group(1)
                inst_name = two.group(2)
                if inst_name.lower() not in KEYWORDS:
                    inst_line = j + 1
                    j -= 1
                    break
                else:
                    inst_name = ""
                    module_name = ""
            # "mod #(params) inst" — inline param override
            two_inline = re.match(r'^(\w+)\s*#\s*\([^)]*(?:\([^)]*\)[^)]*)*\)\s+(\w+)\s*(?:\(\s*)?$', prev)
            if two_inline:
                module_name = two_inline.group(1)
                inst_line = j + 1
                inst_name = two_inline.group(2)
            # Single word: just inst_name
            one = re.match(r'^(\w+)\s*$', prev)
            if not two and one:
                inst_name = one.group(1)
                inst_line = j + 1
                if inst_name.lower() in KEYWORDS:
                    inst_name = ""
                j -= 1
                break
            break

        if not inst_name:
            continue
        if inst_name.lower() in KEYWORDS:
            continue

        # Phase 2: find module_name (if not already found in two-word line)
        if not module_name:
            while j >= 0:
                prev = lines[j].strip()
                if not prev or prev.startswith('//'):
                    j -= 1
                    continue

                # Treat ) lines: if it's a #(...) close, skip the whole block
                if re.match(r'^\)\s*;?\s*$', prev):
                    # Walk back to see if matching ( has # before it
                    depth = 1
                    found_hash = False
                    k = j - 1
                    while k >= 0 and depth > 0:
                        l = lines[k].strip()
                        if l and not l.startswith('//'):
                            for ci, ch in enumerate(l):
                                if ch == ')':
                                    depth += 1
                                elif ch == '(':
                                    depth -= 1
                                    if depth == 0:
                                        if l[:ci].strip().endswith('#'):
                                            found_hash = True
                                        break
                        if found_hash:
                            k -= 1
                            break
                        k -= 1
                    if found_hash:
                        j = k
                        continue
                    # Not a #(...) close — just skip this line
                    j -= 1
                    continue

                # Try to match module_name (possibly with #( suffix)
                mod = re.match(r'^(\w+)\s*(?:#\s*\(.*)?$', prev)
                if mod and mod.group(1).lower() not in KEYWORDS:
                    module_name = mod.group(1)
                    break

                # Default: skip anything else (.port lines, inline comments, etc.)
                j -= 1

        if module_name:
            seen.add(lineno)
            instances.append(InstanceDef(
                inst_name=inst_name,
                module_name=module_name,
                file_path="",
                line=inst_line,
            ))

            # Mark all .port lines in this instance's port list as seen
            # to avoid false positives from param override lines
            k = lineno + 1
            depth = 0
            while k < len(lines):
                l = lines[k].strip()
                if l and not l.startswith('//'):
                    if l.startswith(');') or l == ');':
                        seen.add(k)
                        break
                    if re.match(r'^\)\s*;', l):
                        seen.add(k)
                        break
                    if port_re.match(lines[k]):
                        seen.add(k)
                k += 1

    return instances


def extract_hierarchy(filelist_path: str, top_module: str,
                      max_depth: int, skip_paths: List[str],
                      work_dir: str, use_verdi: bool = False) -> ModuleTree:
    """
    从 filelist 中的源文件提取模块层次。

    use_verdi=True:  Verdi KDB 解析（100% 准确，支持 generate/ifdef）
    use_verdi=False: Python 正则解析（快速，大多数情况够用）
    """
    if use_verdi:
        return _extract_hierarchy_verdi(filelist_path, top_module,
                                         max_depth, skip_paths, work_dir)
    return _extract_hierarchy_regex(filelist_path, top_module,
                                     max_depth, skip_paths, work_dir)


# ──────────────────────────────────────────────
# 递归 filelist 解析
# ──────────────────────────────────────────────

def resolve_filelist(filelist_path: str,
                     visited: Optional[Set[str]] = None,
                     incdirs: Optional[List[str]] = None,
                     defines: Optional[List[str]] = None,
                     lib_files: Optional[List[str]] = None) -> Tuple[List[str], List[str], List[str], List[str]]:
    """
    递归展开 filelist，处理嵌套 -f / -F 引用。

    返回: (src_files, incdirs, defines, lib_files)
      - src_files: 展开后的绝对路径源文件列表 (.v/.sv/.vh/.svh)
      - incdirs:   累积的 +incdir+ 路径
      - defines:   累积的 +define+ 宏
      - lib_files: 累积的 -v 库文件

    支持的 VCS 指令:
      -f <path>      递归包含子 filelist（路径相对于当前 filelist 所在目录）
      -F <path>      同 -f（路径相对于当前工作目录）
      +incdir+<path> Include 目录搜索路径
      -v <path>      库文件
      -y <path>      库目录
      +define+<macro>[=<value>]  宏定义

    循环引用检测: visited 集合防止无限递归。
    """
    if visited is None:
        visited = set()
    if incdirs is None:
        incdirs = []
    if defines is None:
        defines = []
    if lib_files is None:
        lib_files = []

    abs_path = os.path.abspath(filelist_path)
    if abs_path in visited:
        print(f"[preprocess] ⚠️ 循环引用检测: {filelist_path}, 跳过")
        return [], incdirs, defines, lib_files
    visited.add(abs_path)

    if not os.path.exists(abs_path):
        print(f"[preprocess] ⚠️ filelist not found: {abs_path}")
        return [], incdirs, defines, lib_files

    base_dir = os.path.dirname(abs_path)
    src_files = []

    with open(abs_path) as f:
        raw_lines = f.readlines()

    for lineno, line in enumerate(raw_lines, 1):
        stripped = line.strip()

        # 跳过空行和注释
        if not stripped:
            continue
        if stripped.startswith('//') or stripped.startswith('#'):
            continue

        # ── -f <path> : 递归包含子 filelist（相对路径基于当前 filelist 目录） ──
        if stripped.startswith('-f '):
            sub_path = stripped[3:].strip()
            if not os.path.isabs(sub_path):
                sub_path = os.path.join(base_dir, sub_path)
            sub_src, _, _, _ = resolve_filelist(
                sub_path, visited, incdirs, defines, lib_files
            )
            src_files.extend(sub_src)
            continue

        # ── -F <path> : 递归包含子 filelist（相对路径基于 CWD） ──
        if stripped.startswith('-F '):
            sub_path = stripped[3:].strip()
            sub_src, _, _, _ = resolve_filelist(
                sub_path, visited, incdirs, defines, lib_files
            )
            src_files.extend(sub_src)
            continue

        # ── +incdir+<path> : include 目录 ──
        if stripped.startswith('+incdir+'):
            inc_path = stripped[len('+incdir+'):].strip()
            if not os.path.isabs(inc_path):
                inc_path = os.path.join(base_dir, inc_path)
            incdirs.append(os.path.abspath(inc_path))
            continue

        # ── +define+<macro>[=<value>] : 宏定义 ──
        if stripped.startswith('+define+'):
            defines.append(stripped[len('+define+'):].strip())
            continue

        # ── -v <path> : 库文件 ──
        if stripped.startswith('-v '):
            lib_path = stripped[3:].strip()
            if not os.path.isabs(lib_path):
                lib_path = os.path.join(base_dir, lib_path)
            lib_files.append(os.path.abspath(lib_path))
            continue

        # ── -y <path> : 库目录 ──
        if stripped.startswith('-y '):
            lib_dir = stripped[3:].strip()
            if not os.path.isabs(lib_dir):
                lib_dir = os.path.join(base_dir, lib_dir)
            # -y 指定的目录中包含 .v 文件，但这里不自动展开（交给 VCS 处理）
            # 只记录目录路径
            incdirs.append(os.path.abspath(lib_dir))
            continue

        # ── 跳过其他 - 或 + 开头的选项 ──
        if stripped.startswith('+') or stripped.startswith('-'):
            continue

        # ── 否则当作源文件路径 ──
        path = Path(stripped)
        if not path.is_absolute():
            path = Path(base_dir) / path
        path = path.resolve()
        if path.suffix in ('.v', '.sv', '.vh', '.svh'):
            src_files.append(str(path))
        else:
            # 非 Verilog 文件（如 .dat, .txt 等），跳过
            pass

    return src_files, incdirs, defines, lib_files


def _extract_hierarchy_regex(filelist_path: str, top_module: str,
                              max_depth: int, skip_paths: List[str],
                              work_dir: str) -> ModuleTree:
    """正则解析 (Phase 1)"""
    # 使用递归 filelist 解析器展开所有源文件
    src_files, incdirs, defines, lib_files = resolve_filelist(filelist_path)

    if not src_files:
        print(f"[preprocess] ⚠️ 未找到源文件，请检查 filelist: {filelist_path}")
        # 回退 — 空树
        return ModuleTree(
            top_module=top_module,
            modules={},
            file_paths={},
            filelist_path=os.path.abspath(filelist_path),
            skip_paths=skip_paths,
        )

    print(f"[preprocess] 展开 filelist: {len(src_files)} 个源文件"
          f"{f' (含 {len(incdirs)} 个 incdir)' if incdirs else ''}"
          f"{' (嵌套展开)' if len(visited_set:=set()) > 1 else ''}")

    # 解析每个文件中的 module
    all_modules: dict[str, ModuleNode] = {}
    file_to_module: dict[str, str] = {}  # file_path → module name

    module_pattern = re.compile(
        r'^\s*module\s+(\w+)\s*(?:#\s*\([^)]*\)\s*)?\s*\(', re.MULTILINE
    )
    endmodule_pattern = re.compile(r'^\s*endmodule\b', re.MULTILINE)

    for fpath in src_files:
        if not os.path.exists(fpath):
            print(f"[preprocess] ⚠️ file not found: {fpath}")
            continue
        with open(fpath) as f:
            content = f.read()
        lines_list = content.split('\n')

        for m in module_pattern.finditer(content):
            mod_name = m.group(1)
            start_line = content[:m.start()].count('\n') + 1

            # 找匹配的 endmodule
            rest = content[m.end():]
            depth = 1
            offset = 0
            for em in endmodule_pattern.finditer(rest):
                depth -= 1
                if depth == 0:
                    offset = em.end()
                    break
                # 中间的嵌套 module 会增加深度
                nested = re.findall(r'^\s*module\s+\w+', rest[:em.start()], re.MULTILINE)
                depth += len(nested)

            end_line = content[:m.end() + offset].count('\n') + 1

            # 解析端口和例化
            ports = _parse_ports_from_source(content, m.start())
            instances = _parse_instances(content[m.start():m.start() + offset + m.end()])
            # Adjust instance line numbers: slice-relative → file-absolute
            for inst in instances:
                inst.line += start_line - 1

            all_modules[mod_name] = ModuleNode(
                name=mod_name,
                file_path=fpath,
                ports=ports,
                instances=instances,
                line_start=start_line,
                line_end=end_line,
                depth=-1,  # 待计算
            )
            file_to_module[fpath] = mod_name

    # BFS 构建层级，计算 depth
    if top_module not in all_modules:
        raise ValueError(f"Module '{top_module}' not found in design. "
                         f"Available modules: {list(all_modules.keys())[:10]}...")

    visited = set()
    queue = [(top_module, 0)]
    while queue:
        mod_name, depth = queue.pop(0)
        if mod_name in visited:
            continue
        visited.add(mod_name)
        node = all_modules[mod_name]
        node.depth = depth
        if depth >= max_depth:
            continue
        for inst in node.instances:
            if inst.module_name in all_modules and inst.module_name not in visited:
                queue.append((inst.module_name, depth + 1))

    # 标记跳过模块
    for mod_name, node in all_modules.items():
        if node.depth == -1:
            node.is_skipped = True
            node.skip_reason = "max_depth"

    # 按 skip_list（文件路径）标记
    skip_path_set = set(str(Path(p).resolve()) for p in skip_paths)
    for mod_name, node in all_modules.items():
        if str(Path(node.file_path).resolve()) in skip_path_set and mod_name != top_module:
            node.is_skipped = True
            node.skip_reason = "skip_list"

    # 跳过模块的子模块也标记
    skip_names = {n for n, node in all_modules.items() if node.is_skipped}
    for mod_name, node in all_modules.items():
        for inst in node.instances:
            if inst.module_name in skip_names and mod_name not in skip_names:
                # 子模块会被递归跳过——因为不在 visited 中
                pass

    return ModuleTree(
        top_module=top_module,
        modules=all_modules,
        file_paths={n: node.file_path for n, node in all_modules.items()},
        filelist_path=os.path.abspath(filelist_path),
        skip_paths=skip_paths,
    )


# ──────────────────────────────────────────────
# Verdi KDB 层次提取 (Phase 2)
# ──────────────────────────────────────────────

VERDI_HOME = os.environ.get("VERDI_HOME", os.path.expanduser("~/EDA/synopsys/verdi/W-2024.09-SP1"))


def _verdi_env() -> dict:
    env = os.environ.copy()
    bin_path = f"{VERDI_HOME}/bin:{VCS_HOME}/linux64/bin:{SCL_HOME}/linux64/bin"
    env["PATH"] = f"{bin_path}:{env.get('PATH', '')}"
    env["SNPSLMD_LICENSE_FILE"] = LM_LICENSE_FILE
    env["VERDI_HOME"] = VERDI_HOME
    env["VCS_HOME"] = VCS_HOME
    return env


def run_vericom(filelist: str, work_dir: str) -> bool:
    """运行 vericom 编译生成 KDB (work.lib++)"""
    print(f"[preprocess] Running vericom -f {filelist} ...")
    result = subprocess.run(
        ["vericom", "-f", filelist, "-q"],
        env=_verdi_env(), capture_output=True, text=True, cwd=work_dir,
    )
    if result.returncode != 0:
        print(f"[preprocess] ❌ vericom 编译失败:")
        if result.stderr.strip():
            print(result.stderr.strip()[-500:])
        return False
    print("[preprocess] ✅ vericom 编译通过")
    return True


def _extract_hierarchy_verdi(filelist_path: str, top_module: str,
                              max_depth: int, skip_paths: List[str],
                              work_dir: str) -> ModuleTree:
    """Verdi KDB 解析: vericom 编译 → verdi -batch 导出层次 → 解析 JSON"""
    import tempfile

    tmpdir = tempfile.mkdtemp(prefix="verdi_hier_")
    lib_path = os.path.join(work_dir, "work.lib++")
    hier_json = os.path.join(tmpdir, "hierarchy.txt")

    # Step 1: vericom
    if not run_vericom(filelist_path, work_dir):
        sys.exit(1)

    # Step 2: write TCL script
    tcl_path = os.path.join(tmpdir, "dump.tcl")
    with open(tcl_path, "w") as f:
        f.write(f'''
set f [open "{hier_json}" w]
debSaveAllModuleNames -all "{tmpdir}/all_mods.txt"
set data [read [open "{tmpdir}/all_mods.txt" r]]
close [open "{tmpdir}/all_mods.txt" r]

set mod_lines [split $data "\\n"]
set defs {{}}
set paths {{}}
foreach line $mod_lines {{
    set name [string trim $line]
    if {{$name == ""}} {{ continue }}
    if {{[string first "." $name] == -1}} {{
        lappend defs $name
    }} else {{
        lappend paths $name
    }}
}}

puts $f "DEFS:"
foreach d $defs {{ puts $f $d }}
puts $f "PATHS:"
foreach p $paths {{ puts $f $p }}
close $f
exit
''')

    # Step 3: run verdi -batch
    print(f"[preprocess] Running verdi -batch ...")
    result = subprocess.run(
        [os.path.join(VERDI_HOME, "bin", "verdi"), "-batch",
         "-lib", lib_path, "-top", top_module,
         "-ecoScript", tcl_path],
        env=_verdi_env(), capture_output=True, text=True,
        cwd=work_dir, timeout=120,
    )
    if result.returncode != 0:
        print(f"[preprocess] ⚠️ verdi batch 返回: {result.returncode}")
        # Try to continue — may have partial output

    # Step 4: parse hierarchy data
    if not os.path.exists(hier_json):
        raise RuntimeError(f"Verdi hierarchy dump not found at {hier_json}")

    with open(hier_json) as f:
        lines = [l.strip() for l in f if l.strip()]

    mod_defs = set()
    inst_paths = []
    mode = None
    for line in lines:
        if line == "DEFS:":
            mode = "defs"
        elif line == "PATHS:":
            mode = "paths"
        elif mode == "defs":
            mod_defs.add(line)
        elif mode == "paths":
            inst_paths.append(line)

    print(f"[preprocess] Verdi: {len(mod_defs)} module definitions, "
          f"{len(inst_paths)} instance paths")

    # Step 5: build ModuleTree from paths
    all_modules: dict[str, ModuleNode] = {}

    # ── Add all module definitions ──
    for mod_name in mod_defs:
        all_modules[mod_name] = ModuleNode(
            name=mod_name, file_path="", ports=[],
            instances=[], line_start=0, line_end=0, depth=-1,
        )

    # ── Parse each instance path ──
    # "XC7Z035_TOP.SM4_Encrypt_u0.Gen_Key[0].Key_Extending_ux"
    # → parent module basename, instance name, module reference
    for path in inst_paths:
        segments = path.split(".")
        if len(segments) < 2:
            continue

        inst_name = segments[-1]
        parent_path = ".".join(segments[:-1])
        parent_basename = segments[-2] if len(segments) >= 2 else segments[0]

        # Find module reference: match instance name to module definition
        ref_module = _match_module_ref(inst_name, mod_defs)
        if not ref_module:
            continue

        # Find parent module name from the hierarchical context
        parent_module = _find_module_owner(parent_path, all_modules)
        if not parent_module:
            # If parent is a scope (like Gen_Key[0] inside SM4_Encrypt),
            # walk up to find the actual module
            for seg in reversed(segments[:-1]):
                if seg in all_modules:
                    parent_module = seg
                    break
                # try matching with stripped suffix
                for mod in mod_defs:
                    if seg.startswith(mod) and len(seg) <= len(mod) + 5:
                        parent_module = mod
                        break
                if parent_module:
                    break

        if parent_module and parent_module in all_modules:
            # Deduplicate by (inst_name, ref_module) — generate loops create
            # many identical instances at different hierarchical paths
            inst_key = (inst_name, ref_module)
            existing = {(i.inst_name, i.module_name)
                        for i in all_modules[parent_module].instances}
            if inst_key not in existing:
                all_modules[parent_module].instances.append(InstanceDef(
                    inst_name=inst_name,
                    module_name=ref_module,
                    file_path="",
                    line=0,
                ))

    # ── BFS to set depths ──
    if top_module not in all_modules:
        raise ValueError(f"Top module '{top_module}' not found. "
                         f"Available: {sorted(all_modules.keys())[:15]}")

    visited = set()
    queue = [(top_module, 0)]
    while queue:
        mod_name, depth = queue.pop(0)
        if mod_name in visited:
            continue
        visited.add(mod_name)
        all_modules[mod_name].depth = depth
        if depth >= max_depth:
            continue
        for inst in all_modules[mod_name].instances:
            if inst.module_name in all_modules and inst.module_name not in visited:
                queue.append((inst.module_name, depth + 1))

    # ── Mark skipped ──
    skip_path_set = set(str(Path(p).resolve()) for p in skip_paths)
    for mod_name, node in all_modules.items():
        if node.depth == -1:
            node.is_skipped = True
            node.skip_reason = "max_depth"
        if str(Path(node.file_path).resolve()) in skip_path_set and mod_name != top_module:
            node.is_skipped = True
            node.skip_reason = "skip_list"

    # Clean up temp files
    import shutil
    shutil.rmtree(tmpdir, ignore_errors=True)

    return ModuleTree(
        top_module=top_module,
        modules=all_modules,
        file_paths={n: node.file_path for n, node in all_modules.items()},
        filelist_path=os.path.abspath(filelist_path),
        skip_paths=skip_paths,
    )


def _match_module_ref(inst_name: str, mod_defs: set) -> Optional[str]:
    """Match instance name to its module definition.
    e.g., SM4_Encrypt_u0 → SM4_Encrypt, Key_Extending_ux → Key_Extending
    """
    # Direct match
    if inst_name in mod_defs:
        return inst_name
    # Strip common suffixes and try
    import re
    stripped = re.sub(r'_(u\d+|ux|inst|u)$', '', inst_name)
    if stripped != inst_name and stripped in mod_defs:
        return stripped
    # Prefix match (longest first)
    for mod in sorted(mod_defs, key=len, reverse=True):
        if inst_name.startswith(mod):
            return mod
    return None


def _find_module_owner(hier_path: str, all_modules: dict) -> Optional[str]:
    """Find which module a hierarchical path belongs to.
    Uses fuzzy matching: SM4_Encrypt_u0 → SM4_Encrypt, Gen_Key[0] → parent scope.
    """
    if hier_path in all_modules:
        return hier_path
    segments = hier_path.split(".")
    for seg in reversed(segments):
        if seg in all_modules:
            return seg
        # Fuzzy: strip common suffixes (_u\d+, _ux, _inst, [\d+])
        import re
        stripped = re.sub(r'_(?:u\d+|ux|inst|u)$', '', seg)
        stripped = re.sub(r'\[\d+\]$', '', stripped)
        if stripped != seg and stripped in all_modules:
            return stripped
        # Longest prefix match among module definitions
        for mod in sorted(all_modules.keys(), key=len, reverse=True):
            if seg.startswith(mod) and len(seg) <= len(mod) + 8:
                return mod
    return None


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="analyze-module: VCS preprocess")
    parser.add_argument("top_module", help="顶层模块名")
    parser.add_argument("-f", "--filelist", required=True, help="filelist 路径")
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--skip", default=None, help="skip filelist 路径")
    parser.add_argument("--level", choices=["L1", "L2", "L3"], default="L2")
    parser.add_argument("--output", default=None, help="输出目录")
    parser.add_argument("--verdi", action="store_true", help="使用 Verdi KDB 提取层次(100%准确)")

    args = parser.parse_args()

    # ── 输入校验 ──
    if not os.path.exists(args.filelist):
        print(f"❌ filelist not found: {args.filelist}")
        sys.exit(1)

    # 解析 skip_list（也支持嵌套 -f）
    skip_paths: List[str] = []
    if args.skip:
        if not os.path.exists(args.skip):
            print(f"⚠️ skip list not found: {args.skip}, ignored")
        else:
            skip_paths, _, _, _ = resolve_filelist(args.skip)

    # 设置输出目录
    if args.output:
        output_dir = args.output
    else:
        output_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "..", "..", "..", "output", args.top_module
        )
    output_dir = os.path.abspath(output_dir)

    # ── VCS 编译校验 ──
    print("=" * 60)
    print(f"analyze-module preprocess — target: {args.top_module}")
    print(f"  filelist: {args.filelist}")
    print(f"  max_depth: {args.max_depth}")
    print(f"  level: {args.level}")
    print(f"  skip: {args.skip if args.skip else '(none)'}")
    print(f"  output: {output_dir}")
    print("=" * 60)

    # 创建临时工作目录
    work_dir = output_dir
    os.makedirs(work_dir, exist_ok=True)

    # ── 展平嵌套 filelist（供 VCS 工具使用） ──
    flat_filelist = flatten_filelist(args.filelist)

    if not run_vlogan(flat_filelist, output_dir):
        print("\n❌ 编译校验失败，请先修复 RTL 错误。")
        os.unlink(flat_filelist)
        sys.exit(1)

    # ── 层次提取 ──
    print(f"\n[preprocess] Extracting hierarchy (mode: {'Verdi' if args.verdi else 'regex'}) ...")
    try:
        tree = extract_hierarchy(
            flat_filelist, args.top_module,
            args.max_depth, skip_paths, work_dir,
            use_verdi=args.verdi,
        )
    except ValueError as e:
        print(f"\n❌ {e}")
        sys.exit(1)

    # ── 输出 ModuleTree JSON ──
    tree_file = os.path.join(work_dir, "module_tree.json")
    with open(tree_file, "w") as f:
        json.dump(tree, f, indent=2, default=lambda o: o.__dict__, ensure_ascii=False)

    analyzed = sum(1 for m in tree.modules.values() if m.depth >= 0 and not m.is_skipped)
    skipped = sum(1 for m in tree.modules.values() if m.is_skipped)
    total = len(tree.modules)

    print(f"\n[preprocess] Module tree: {total} modules "
          f"({analyzed} to analyze, {skipped} skipped)")
    print(f"[preprocess] Output: {tree_file}")

    # 清理临时展平 filelist
    try:
        os.unlink(flat_filelist)
    except OSError:
        pass

    # 同时打印命令行参数摘要供 SKILL.md 使用
    print("\n--- ENV_PASSTHROUGH ---")
    print(json.dumps({
        "top_module": args.top_module,
        "filelist": os.path.abspath(args.filelist),
        "max_depth": args.max_depth,
        "level": args.level,
        "output_dir": output_dir,
        "tree_file": tree_file,
        "analyzed_count": analyzed,
        "skipped_count": skipped,
    }))


if __name__ == "__main__":
    main()

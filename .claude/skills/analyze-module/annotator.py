"""
annotator.py — 注释注入引擎。

策略: 内存重建（读原文件 → 构建带注释的 lines[] → 一次性写入）
     避免逐行插入的行号偏移问题。

用法:
  python3 annotator.py <sliced_modules.json> --output <work_dir> --level L2
"""

import json
import os
import sys
import shutil
from pathlib import Path
from typing import List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schemas import ModuleOverview, BlockAnalysis, ModuleAnalysis


# ──────────────────────────────────────────────
# 模块树 Markdown 生成
# ──────────────────────────────────────────────

def generate_module_tree_md(analyses: List[ModuleAnalysis], output_dir: str):
    """生成 module_tree.md"""
    lines = [
        f"# Module Tree",
        "",
        f"**Top Module:** `{analyses[0].module_name}`" if analyses else "",
        f"**Total Modules:** {len(analyses)}",
        f"**Analyzed:** {sum(1 for a in analyses if not a.is_skipped)}",
        f"**Skipped:** {sum(1 for a in analyses if a.is_skipped)}",
        "",
        "```",
    ]

    for a in analyses:
        indent = "  " * a.depth
        status = ""
        if a.is_skipped:
            status = " [SKIPPED]"
        lines.append(f"{indent}├── {a.module_name}{status}")
        if not a.is_skipped and a.overview:
            lines.append(f"{indent}│   {a.overview.one_line_func}")

    lines.append("```")

    path = os.path.join(output_dir, "module_tree.md")
    with open(path, "w") as f:
        f.write("\n".join(lines))
    print(f"[annotator] module_tree.md written")


# ──────────────────────────────────────────────
# 注释注入
# ──────────────────────────────────────────────

def _module_header(analysis: ModuleAnalysis) -> List[str]:
    """生成模块头注释块"""
    ov = analysis.overview
    lines = [
        "// ═══════════════════════════════════════════════════",
        f"// ║ 模块: {analysis.module_name}",
        f"// ║ 功能: {ov.one_line_func}",
    ]
    if ov.protocol:
        lines.append(f"// ║ 协议: {ov.protocol}")
    if ov.clock_domains:
        lines.append(f"// ║ 时钟域: {', '.join(ov.clock_domains)}")
    if ov.architecture_pattern:
        lines.append(f"// ║ 架构模式: {ov.architecture_pattern}")
    if ov.submodule_roles:
        for inst, role in list(ov.submodule_roles.items())[:8]:
            lines.append(f"// ║ 例化: {inst} ({role})")
    for risk in ov.risks:
        lines.append(f"// ║ ⚠️ {risk}")
    lines.append("// ═══════════════════════════════════════════════════")
    return lines


def _block_comment(block: BlockAnalysis, level: str) -> List[str]:
    """生成代码块注释"""
    lines = [
        f"  // ── [{block.block_id}] {block.func_type} ──",
        f"  // 功能: {block.description}",
    ]
    if level in ("L2", "L3") and block.fsm_states:
        lines.append(f"  // 状态: {' → '.join(block.fsm_states)}")
    if level == "L3" and block.fsm_transitions:
        lines.append(f"  // 转移: {block.fsm_transitions}")
    if level == "L3" and block.protocol_hint:
        lines.append(f"  // 协议: {block.protocol_hint}")
    for risk in block.risks:
        lines.append(f"  // ⚠️ {risk}")
    return lines


def _skip_header(analysis: ModuleAnalysis) -> List[str]:
    """生成跳过模块头"""
    return [
        "// ═══════════════════════════════════════════════════",
        f"// ║ 模块: {analysis.module_name}",
        f"// ║ [SKIPPED] 在 skip.flist 中，未进行 AI 分析",
        f"// ║ 深度: {analysis.depth}",
        "// ═══════════════════════════════════════════════════",
    ]


def _instance_comment(inst_name: str, sub_module: str, overview_map: dict) -> List[str]:
    """生成例化处注释"""
    role = ""
    # 尝试从父模块的 submodule_roles 获取角色
    for key, val in overview_map.items():
        if key.startswith("inst:") and key.endswith(f":{inst_name}"):
            role = val
            break
    # 回退到子模块的概览
    if not role:
        role = overview_map.get(sub_module, "")
    if role:
        return [
            f"  // ── [INST] {inst_name} ({sub_module}) ──",
            f"  // 功能: {role}",
        ]
    return [
        f"  // ── [INST] {inst_name} → {sub_module} ──",
    ]


def annotate_file(analysis: ModuleAnalysis, output_dir: str,
                   sliced_module: dict = None,
                   instance_index: dict = None,
                   overview_map: dict = None):
    """
    内存重建方式注入注释。
    1) 读原文件
    2) 按行号定位 → 在目标位置前插入注释块
    3) 一次性写入
    """
    src_path = analysis.file_path
    if not os.path.exists(src_path):
        print(f"[annotator] ⚠️ source not found: {src_path}, skipped")
        return

    with open(src_path) as f:
        original_lines = f.readlines()

    # 构建带注释的新内容
    annotated_lines = []

    # 模块头（在 module 行之前）
    module_start = None
    for i, line in enumerate(original_lines):
        if 'module' in line and not line.strip().startswith('//'):
            # 粗略定位 module 声明
            stripped = line.strip()
            if stripped.startswith('module '):
                module_start = i
                break

    if analysis.is_skipped:
        annotated_lines.extend(_skip_header(analysis))
    else:
        annotated_lines.extend(_module_header(analysis))

    # 构建代码块行号索引: {block_id: block_info}
    block_info_map = {}
    if sliced_module:
        for b in sliced_module.get("blocks", []):
            block_info_map[b.get("id", "")] = {
                "line_start": b.get("line_start", 0),
                "line_end": b.get("line_end", 0),
            }

    # 优先用分析结果中的 line_start，回退到 sliced 模块中的
    block_index = {}
    if not analysis.is_skipped:
        for b in analysis.blocks:
            ls = b.line_start
            if ls <= 0 and b.block_id in block_info_map:
                ls = block_info_map[b.block_id]["line_start"]
            if ls > 0:
                block_index[ls] = b

    # 构建实例行号索引
    inst_idx = instance_index or {}
    ov_map = overview_map or {}

    # 遍历原文件，在目标行前插入注释
    for i, line in enumerate(original_lines):
        line_no = i + 1  # 1-based

        # 检查是否需要在此行前插入实例注释
        if line_no in inst_idx:
            inst_name, sub_module = inst_idx[line_no]
            annotated_lines.append("")  # 空行分隔
            annotated_lines.extend(_instance_comment(inst_name, sub_module, ov_map))

        # 检查是否需要在此行前插入代码块注释
        if line_no in block_index:
            block = block_index[line_no]
            annotated_lines.append("")  # 空行分隔
            annotated_lines.extend(_block_comment(block, analysis.level))

        annotated_lines.append(line.rstrip('\n'))

    # 写入
    dest_name = Path(src_path).name
    dest_path = os.path.join(output_dir, dest_name)
    with open(dest_path, "w") as f:
        f.write('\n'.join(annotated_lines))
    print(f"[annotator] {dest_name} ({len(annotated_lines)} lines)")


# ──────────────────────────────────────────────
# annotated.flist 生成（绝对路径）
# ──────────────────────────────────────────────

def generate_flist(analyses: List[ModuleAnalysis], output_dir: str):
    """生成 annotated.flist，所有文件路径为绝对路径"""
    analyzed_files = []
    skipped_files = []

    for a in analyses:
        dest_name = Path(a.file_path).name
        abs_path = os.path.abspath(os.path.join(output_dir, dest_name))
        if a.is_skipped:
            skipped_files.append(abs_path)
        else:
            analyzed_files.append(abs_path)

    lines = [
        "// annotated.flist — generated by analyze-module",
        f"// Top module: {analyses[0].module_name}" if analyses else "",
        f"// Total modules: {len(analyses)} "
        f"({len(analyzed_files)} analyzed, {len(skipped_files)} skipped)",
        "//",
        "// Usage: vcs -f annotated.flist -o simv && ./simv",
        "//",
        "// Note: all paths are absolute — compile from any directory",
        "",
        "// === Analyzed modules ===",
    ]
    for f in analyzed_files:
        lines.append(f)
    if skipped_files:
        lines.append("")
        lines.append("// === Skipped modules ===")
        for f in skipped_files:
            lines.append(f"// {f}  [SKIPPED: in skip list]")

    flist_path = os.path.join(output_dir, "annotated.flist")
    with open(flist_path, "w") as f:
        f.write("\n".join(lines))
    print(f"[annotator] annotated.flist written ({len(analyzed_files)} + {len(skipped_files)} files)")


# ──────────────────────────────────────────────
# 主入口
# ──────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser(description="analyze-module: annotator")
    parser.add_argument("input", help="sliced_modules.json 或 analysis_results.json")
    parser.add_argument("--output", required=True, help="输出目录")
    parser.add_argument("--sliced", default=None, help="sliced_modules.json (获取行号)")
    parser.add_argument("--tree", default=None, help="module_tree.json (获取例化行号)")
    parser.add_argument("--level", default="L2", choices=["L1", "L2", "L3"])

    args = parser.parse_args()

    with open(args.input) as f:
        data = json.load(f)

    # 重建 ModuleAnalysis 列表
    analyses: List[ModuleAnalysis] = []
    for item in data.get("modules", []):
        # 尝试从不同格式重建
        if "overview" in item:
            ov_data = item["overview"]
            ov = ModuleOverview(
                module_name=ov_data.get("module_name", item.get("module_name", "")),
                one_line_func=ov_data.get("one_line_func", ""),
                protocol=ov_data.get("protocol", ""),
                clock_domains=ov_data.get("clock_domains", []),
                architecture_pattern=ov_data.get("architecture_pattern", ""),
                submodule_roles=ov_data.get("submodule_roles", {}),
                risks=ov_data.get("risks", []),
            )
            blocks = []
            for bd in item.get("blocks", []):
                blocks.append(BlockAnalysis(
                    block_id=bd.get("block_id", ""),
                    func_type=bd.get("func_type", ""),
                    description=bd.get("description", ""),
                    fsm_states=bd.get("fsm_states"),
                    fsm_transitions=bd.get("fsm_transitions"),
                    protocol_hint=bd.get("protocol_hint"),
                    risks=bd.get("risks", []),
                ))
        else:
            # Phase 1 mock: 用一段描述替代 AI 输出
            ov = ModuleOverview(
                module_name=item.get("module_name", ""),
                one_line_func=f"Module {item.get('module_name', '')} — analysis pending (Phase 3)",
                protocol="",
                clock_domains=[],
                architecture_pattern="",
                submodule_roles={},
                risks=[],
            )
            blocks = []
            for b in item.get("blocks", []):
                blocks.append(BlockAnalysis(
                    block_id=b.get("id", ""),
                    func_type=b.get("block_type", "unknown"),
                    description=f"Code block of type {b.get('block_type', 'unknown')}",
                    fsm_states=None,
                    fsm_transitions=None,
                    protocol_hint=None,
                    risks=[],
                ))

        analyses.append(ModuleAnalysis(
            module_name=item.get("module_name", ""),
            file_path=item.get("file_path", ""),
            overview=ov,
            blocks=blocks,
            depth=item.get("depth", 0) if "depth" in item else 0,
            level=args.level,
            is_skipped=item.get("is_skipped", False),
        ))

    os.makedirs(args.output, exist_ok=True)

    # 读 sliced_modules.json 获取行号映射
    sliced_map = {}
    if args.sliced and os.path.exists(args.sliced):
        with open(args.sliced) as f:
            sliced_data = json.load(f)
        for sm in sliced_data.get("modules", []):
            sliced_map[sm["module_name"]] = sm

    # 读 module_tree.json 获取例化行号
    instance_index = {}  # {module_name: {line_no: (inst_name, sub_module_name)}}
    overview_map = {}    # {module_name: one_line_func}
    if args.tree and os.path.exists(args.tree):
        with open(args.tree) as f:
            tree_data = json.load(f)
        for mod_name, node in tree_data.get("modules", {}).items():
            for inst in node.get("instances", []):
                line = inst.get("line", 0)
                if line > 0:
                    instance_index.setdefault(mod_name, {})[line] = (
                        inst["inst_name"], inst["module_name"]
                    )
    # Build overview lookup from analyses
    for a in analyses:
        if a.overview and a.overview.one_line_func:
            overview_map[a.module_name] = a.overview.one_line_func
        if a.overview and a.overview.submodule_roles:
            for inst_name, role in a.overview.submodule_roles.items():
                overview_map[f"inst:{a.module_name}:{inst_name}"] = role

    # 复制 + 注释注入
    for a in analyses:
        sm = sliced_map.get(a.module_name)
        inst_idx = instance_index.get(a.module_name, {})
        annotate_file(a, args.output, sm, inst_idx, overview_map)

    # 生成模块树
    generate_module_tree_md(analyses, args.output)

    # 生成 annotated.flist
    generate_flist(analyses, args.output)

    print(f"[annotator] Done. Output: {args.output}")


if __name__ == "__main__":
    main()

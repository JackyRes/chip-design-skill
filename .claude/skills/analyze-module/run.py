#!/usr/bin/env python3
"""
run.py — 全管道编排脚本。

一键运行: preprocess → slicer → (输出分析清单) → annotator

用法:
  python3 run.py <top_module> -f <filelist> [--max-depth N] [--skip <skip>] [--level L2] [--resume]

--resume: 从中断点恢复，跳过已完成模块
"""

import argparse
import json
import os
import sys
import subprocess
from pathlib import Path

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))


def run_cmd(cmd: list, desc: str) -> subprocess.CompletedProcess:
    print(f"\n{'='*50}")
    print(f"[run] {desc}")
    print(f"[run] {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False, text=True, cwd=SKILL_DIR)
    if result.returncode != 0:
        print(f"[run] ❌ {desc} failed (exit {result.returncode})")
    return result


def main():
    parser = argparse.ArgumentParser(description="analyze-module pipeline runner")
    parser.add_argument("top_module")
    parser.add_argument("-f", "--filelist", required=True)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--skip", default=None)
    parser.add_argument("--level", choices=["L1", "L2", "L3"], default="L2")
    parser.add_argument("--output", default=None)
    parser.add_argument("--resume", action="store_true", help="从中断点恢复")
    parser.add_argument("--verdi", action="store_true", help="使用 Verdi KDB 提取层次")

    args = parser.parse_args()

    # 解析输出目录
    if args.output:
        output_dir = os.path.abspath(args.output)
    else:
        output_dir = os.path.abspath(os.path.join(
            SKILL_DIR, "..", "..", "..", "output", args.top_module
        ))

    os.makedirs(output_dir, exist_ok=True)

    # ── 解析已完成的模块（断点恢复） ──
    analysis_log_path = os.path.join(output_dir, "analysis_log.json")
    completed_modules = set()
    if args.resume and os.path.exists(analysis_log_path):
        with open(analysis_log_path) as f:
            log = json.load(f)
        completed_modules = {
            m for m, info in log.get("modules", {}).items()
            if info.get("status") == "done"
        }
        print(f"[run] ⏭️ Resume mode: {len(completed_modules)} modules already done")

    # ── 输入校验 ──
    if not os.path.exists(args.filelist):
        print(f"❌ filelist not found: {args.filelist}")
        sys.exit(1)

    # ═══════════════════════════════════════════════
    # Step 1: preprocess
    # ═══════════════════════════════════════════════
    preprocess_cmd = [
        sys.executable, os.path.join(SKILL_DIR, "preprocess.py"),
        args.top_module,
        "-f", os.path.abspath(args.filelist),
        "--max-depth", str(args.max_depth),
        "--level", args.level,
        "--output", output_dir,
    ]
    if args.verdi:
        preprocess_cmd.append("--verdi")
    if args.skip and os.path.exists(args.skip):
        preprocess_cmd += ["--skip", os.path.abspath(args.skip)]

    r = run_cmd(preprocess_cmd, "Step 1/4: VCS preprocess")
    if r.returncode != 0:
        print("\n❌ VCS 编译失败，请先修复 RTL 错误。")
        sys.exit(1)

    # ═══════════════════════════════════════════════
    # Step 2: slicer
    # ═══════════════════════════════════════════════
    tree_file = os.path.join(output_dir, "module_tree.json")

    r = run_cmd([
        sys.executable, os.path.join(SKILL_DIR, "slicer.py"), tree_file,
    ], "Step 2/4: Code slicing")

    sliced_file = os.path.join(output_dir, "sliced_modules.json")

    # ── 加载切片结果，打印进度估算 ──
    with open(sliced_file) as f:
        sliced_data = json.load(f)

    modules = sliced_data.get("modules", [])
    to_analyze = [m for m in modules if not m.get("is_skipped", False)]
    total_blocks = sum(len(m.get("blocks", [])) for m in to_analyze)

    print(f"\n{'='*50}")
    print(f"[run] 📊 Analysis plan:")
    print(f"  Modules: {len(modules)} total, {len(to_analyze)} to analyze")
    print(f"  Code blocks: {total_blocks}")
    effective_calls = len(to_analyze) + total_blocks
    print(f"  Estimated AI calls: {len(to_analyze)} (Pass A) + {total_blocks} (Pass B) = "
          f"{effective_calls}")
    print(f"  Estimated time: ~{effective_calls * 2}s")

    # ── 相似度检测: 标记结构相同的模块，减少重复分析 ──
    # 使用 module_tree.json 中的端口和例化信息做比较
    with open(tree_file) as f:
        tree_data = json.load(f)
    tree_modules = tree_data.get("modules", {})

    def _module_signature(mod_name: str) -> tuple:
        """生成模块结构签名: (端口签名, 例化模块集合)"""
        node = tree_modules.get(mod_name, {})
        ports = tuple(
            (p.get("name", ""), p.get("direction", ""), p.get("width", ""))
            for p in sorted(node.get("ports", []), key=lambda x: x.get("name", ""))
        )
        insts = tuple(sorted(
            inst.get("module_name", "") for inst in node.get("instances", [])
        ))
        return (ports, insts)

    # 计算每个模块的签名，标记相似模块
    signatures: dict = {}
    similar_to: dict = {}  # module_name → canonical module_name

    for m in to_analyze:
        mod_name = m["module_name"]
        sig = _module_signature(mod_name)
        if sig in signatures:
            # 找到结构相同的"规范"模块
            similar_to[mod_name] = signatures[sig]
        else:
            signatures[sig] = mod_name

    if similar_to:
        print(f"\n[run] 🔗 Similarity detected ({len(similar_to)} modules share structure):")
        for dup, canon in similar_to.items():
            print(f"  {dup} ≈ {canon} (same ports + submodules)")

    # 批量模式判断
    batch_eligible = len(to_analyze) <= 10
    if batch_eligible:
        print(f"\n[run] ⚡ Batch mode ({len(to_analyze)} modules ≤ 10):")
        print(f"  Small design — use SKILL.md Section A (Batch Mode)")
        print(f"  Similarity optimization: {len(similar_to)} modules reused")

    # ═══════════════════════════════════════════════
    # Step 3: 输出分析清单（供 Claude 执行 AI Pass A+B）
    # ═══════════════════════════════════════════════
    # 生成分析清单 JSON，标注哪些模块待分析
    analysis_items = []
    for m in modules:
        mod_name = m["module_name"]
        status = "pending"
        if args.resume and mod_name in completed_modules:
            status = "done"

        item = {
            "module_name": mod_name,
            "file_path": m.get("file_path", ""),
            "depth": m.get("depth", 0),
            "is_skipped": m.get("is_skipped", False),
            "block_count": len(m.get("blocks", [])),
            "blocks": m.get("blocks", []),
            "status": status,
        }
        # 添加相似度标记
        if mod_name in similar_to:
            item["similar_to"] = similar_to[mod_name]
        analysis_items.append(item)

    analysis_plan_path = os.path.join(output_dir, "analysis_plan.json")
    with open(analysis_plan_path, "w") as f:
        json.dump({
            "top_module": args.top_module,
            "filelist": os.path.abspath(args.filelist),
            "level": args.level,
            "items": analysis_items,
            "total_modules": len(modules),
            "total_blocks": total_blocks,
            "pending": sum(1 for a in analysis_items if a["status"] == "pending"),
            "done": sum(1 for a in analysis_items if a["status"] == "done"),
            "similar_modules": similar_to,
            "batch_eligible": batch_eligible,
            "batch_hint": (
                "Small design (≤10 modules) — use SKILL.md Section A (Batch Mode). "
                "Process all modules in one pass: read all sources, analyze, "
                "write analysis_results.json, save one checkpoint. "
                "Modules with 'similar_to' field share structure — "
                "copy Pass A result and adapt the one-line difference."
            ) if batch_eligible else None,
        }, f, indent=2, ensure_ascii=False)

    print(f"\n[run] ✅ Steps 1-2 complete. Analysis plan written to:")
    print(f"  {analysis_plan_path}")
    print(f"\n[run] 📋 Next: AI analysis (Pass A + Pass B)")
    print(f"  Claude will iterate through analysis_plan.json items,")
    print(f"  read prompts/overview.md and prompts/block.md,")
    print(f"  and produce analysis_results.json for the annotator.")

    # ═══════════════════════════════════════════════
    # 如果有已完成的 AI 结果，跳到 Step 4
    # ═══════════════════════════════════════════════
    analysis_results_path = os.path.join(output_dir, "analysis_results.json")
    if os.path.exists(analysis_results_path):
        print(f"\n[run] 📦 analysis_results.json exists — run annotator to finish:")
        print(f"  python3 {os.path.join(SKILL_DIR, 'annotator.py')} \\")
        print(f"    {analysis_results_path} \\")
        print(f"    --output {output_dir} \\")
        print(f"    --sliced {sliced_file} \\")
        print(f"    --level {args.level}")
    else:
        print(f"\n[run] ⏳ analysis_results.json not yet created.")
        print(f"  After AI analysis, save results to: {analysis_results_path}")
        print(f"  Then run: annotator.py ... (see above)")

    print(f"\n┌{'─'*50}┐")
    print(f"│ ENV_PASSTHROUGH                              │")
    print(f"└{'─'*50}┘")
    print(json.dumps({
        "top_module": args.top_module,
        "output_dir": output_dir,
        "analysis_plan_path": analysis_plan_path,
        "sliced_file": sliced_file,
        "level": args.level,
        "pending_count": sum(1 for a in analysis_items if a["status"] == "pending"),
        "done_count": sum(1 for a in analysis_items if a["status"] == "done"),
        "total_blocks": total_blocks,
    }))


if __name__ == "__main__":
    main()

# analyze-module

RTL 代码意图识别 — VCS 预处理 + AI 语义分析 + 注释注入。

## Usage

```
/analyze-module <top_module> -f <filelist> [--max-depth N] [--skip <skip>] [--level L1|L2|L3] [--verdi] [--prep] [--resume]
```

| Parameter | Default | Description |
|-----------|---------|-------------|
| `<top_module>` | — | 顶层模块名 |
| `-f <filelist>` | — | VCS 格式 filelist 路径 |
| `--max-depth <N>` | 3 | 递归分析深度 |
| `--skip <file>` | — | 跳过文件列表（filelist 格式） |
| `--level <L1\|L2\|L3>` | L2 | 注释深度 |
| `--verdi` | — | 用 Verdi KDB 提取层次（100% 准确，慢 ~60s，不含行号） |
| `--prep` | — | 仅预处理 (preprocess+slicer)，不跑 AI 分析 |
| `--resume` | — | 从中断点恢复，跳过已完成模块 |

## Pipeline Overview

```
Step 1: run.py        → vlogan + hierarchy + slicing (automatic, ~10s regex / ~60s Verdi)
Step 2: AI Pass A     → per-module overview analysis (Claude, ~N modules)
Step 3: AI Pass B     → per-block deep analysis (Claude, ~M blocks)
Step 4: annotator.py  → comment injection + flist generation (automatic, ~1s)
```

## Execution

### Parse arguments

Extract `<top_module>`, `-f <filelist>`, and optional flags from the user's
command. Resolve all paths to absolute.

### Step 0: Input validation

Check that the filelist exists. If `--skip` is provided, check it exists
(warn and continue if not). If `--resume`, check for existing
`analysis_log.json`.

### Step 1: Automated pipeline

Run:

```bash
cd .claude/skills/analyze-module && python3 run.py <top_module> \
  -f <abs_filelist> --max-depth <N> \
  --skip <abs_skip> --level <L> \
  [--verdi] [--resume]
```

默认输出到 `<repo_root>/output/<top_module>/`。可用 `--output <dir>` 覆盖。

- If VCS fails: report errors and **STOP**. Do not continue.
- Parse the `ENV_PASSTHROUGH` JSON block at the end of output to get
  `output_dir`, `analysis_plan_path`, `sliced_file`, `level`,
  `pending_count`, `done_count`, `total_blocks`.

If `--prep` was specified, **STOP** here and report: "Ready for AI analysis.
`pending_count` modules, `total_blocks` blocks. Run again without `--prep`."

### Step 2-3: AI Analysis

Load `analysis_plan.json`. Read `prompts/overview.md` and `prompts/block.md`.

**Mode selection**: Check the `batch_eligible` field in `analysis_plan.json`:

- **`batch_eligible = true`** (≤ 10 modules): Use **Section A: Batch Mode** — analyze all modules in one pass.
- **`batch_eligible = false`** (> 10 modules): Use **Section B: Per-Module Mode** — ONE AT A TIME with incremental checkpoint.

#### Shared: Similar modules optimization

If a module has a `similar_to` field (e.g. `SM4_Decrypt` → `SM4_Encrypt`):

1. Copy the Pass A result from the canonical module, update `one_line_func`
   to reflect the difference (e.g. "解密" vs "加密").
2. Copy the Pass B results, adapting descriptions as needed for the reversed
   logic (e.g. "逆序轮密钥").
3. Still save results for the module (checkpoint in the active mode's style).

This shortcut applies in **both** modes — it reduces redundant work when
encrypt/decrypt or similar mirrored modules share the same structure.

---

#### Section A: Batch Mode (Small Designs, ≤ 10 modules)

When `batch_eligible` is true:

1. Read the source files for **ALL** pending modules (from `file_path` in each item).
2. For each pending module (`status == "pending"`, `is_skipped == false`):
   a. **Pass A**: Fill the overview prompt template with actual data
      (`{{module_name}}`, `{{port_list}}`, `{{instance_list}}`, `{{block_summaries}}`).
      Analyze and produce the overview JSON per the schema below.
   b. **Pass B**: For each block in the module, fill the block prompt template
      (`{{module_name}}`, `{{module_overview}}`, `{{block_id}}`, `{{block_type}}`,
      `{{block_code}}`). Analyze and produce the block JSON per the schema below.
      **IMPORTANT**: `line_start` and `line_end` are required — copy them from
      the block's entry in `analysis_plan.json`.
   c. **Similar modules**: Apply the shared optimization above.
3. Write ALL results to `analysis_results.json` with the top-level `"modules"` key.
   See Step 4 for the exact output format — the same format applies regardless of mode.
4. Save ONE checkpoint to `analysis_log.json` for all completed modules:

   ```bash
   python3 -c "
   import json, os
   log_path = '<output_dir>/analysis_log.json'
   log = {}
   if os.path.exists(log_path):
       with open(log_path) as f: log = json.load(f)
   for mn in ['<mod1>', '<mod2>', '<mod3>', ...]:
       log.setdefault('modules', {})[mn] = {'status': 'done'}
   with open(log_path, 'w') as f: json.dump(log, f, indent=2, ensure_ascii=False)
   "
   ```

5. Report progress as you go: `[N/M] <module_name>: Pass A+B complete`
6. After ALL modules are done, **skip to Step 5** (annotator). Step 4 assembly is
   implicit in batch mode since results were written directly to the final format.

**Characteristics:**
- All analysis in a single conversation turn — fast and cost-efficient.
- Cross-module context improves consistency of descriptions.
- **No mid-analysis resume points.** If interrupted, the full analysis re-runs.
  Small designs typically complete quickly, so this is acceptable.
- If `analysis_results.json` already exists (from `--resume`), load it first and
  only process modules with `status: "pending"`.

---

#### Section B: Per-Module Mode (Large Designs, > 10 modules)

**CRITICAL**: Process modules ONE AT A TIME in a loop. Do NOT batch all modules
into one step. Each module must complete Pass A + Pass B + checkpoint before
moving to the next. This ensures:

- Progress is visible to the user
- Interruption can be resumed with `--resume`
- Large designs don't lose work on mid-analysis failure

For each item where `status == "pending"` and `is_skipped == false`:

#### Pass A: Module Overview

1. Read the module's source file (from `file_path`).
2. Fill the prompt template with actual data:
   - Replace `{{module_name}}` with the actual module name
   - Replace `{{port_list}}` with the port declarations from the source
   - Replace `{{instance_list}}` with submodule instantiation lines
   - Replace `{{block_summaries}}` with `block_id`, `block_type`, and first 60 chars
     of `raw_code` from each block in `analysis_plan.json`
3. Analyze the module holistically. Produce a JSON object with these fields:

```json
{
  "module_name": "<name>",
  "one_line_func": "一句话中文描述这个模块做什么",
  "protocol": "接口协议: AXI-Stream | AXI-Lite | UART | Custom | N/A",
  "clock_domains": ["clk_name (频率/用途)"],
  "architecture_pattern": "FSM | Pipeline | Datapath | Control | Mixed",
  "submodule_roles": { "inst_name": "2-5字中文角色描述" },
  "risks": ["CDC: 信号X跨时钟域", "锁存器: 不完整if-else", ...]
}
```

Report: `[N/M] <module_name>: Pass A ✓`

#### Pass B: Block Analysis (same module, immediately after Pass A)

For each block in the module's `blocks` array:

1. The block's `raw_code` is the complete source of one always/assign/function.
2. The module context is the Pass A result (one_line_func + protocol + risks).
3. Fill the block prompt template: `{{module_name}}`, `{{module_overview}}`,
   `{{block_id}}`, `{{block_type}}`, `{{block_code}}`.
4. Analyze the block. Produce a JSON object:

```json
{
  "block_id": "B1",
  "func_type": "状态机 | 数据通路 | 控制逻辑 | 组合逻辑 | 接口适配",
  "description": "一句话中文描述这段代码的行为",
  "line_start": 41,
  "line_end": 44,
  "fsm_states": ["IDLE", "ACTIVE", ...]  or null,
  "fsm_transitions": "IDLE→ACTIVE on start, ..."  or null,
  "protocol_hint": "AXI valid/ready handshake"  or null,
  "risks": []
}
```

**IMPORTANT**: `line_start` and `line_end` are required fields. Copy them from the
block's entry in `analysis_plan.json` (the `blocks` array in each module item).

**Analysis rules:**
- `func_type`: 状态机 if `case(state)` or `case(next_state)`; 数据通路 if arithmetic/mux/shift/pipe; 控制逻辑 if enable/select generation; 组合逻辑 if pure combinational assign.
- `description`: focus on **what** it does, not how. Prefer active voice in Chinese.
- `fsm_states`: extract state names from `localparam` or `case` branches. Null if not FSM.
- `risks`: flag latch inference, missing reset, combinational loops, CDC.

Report after each block: `[N/M] <module_name>: X/Y blocks`

#### Checkpoint (same module, immediately after Pass B)

Save the module's Pass A + Pass B results to `analysis_results.json` incrementally,
then update `analysis_log.json`:

```bash
python3 -c "
import json, os
log_path = '<output_dir>/analysis_log.json'
log = {}
if os.path.exists(log_path):
    with open(log_path) as f: log = json.load(f)
log.setdefault('modules', {})['<module_name>'] = {'status': 'done'}
with open(log_path, 'w') as f: json.dump(log, f, indent=2, ensure_ascii=False)
"
```

Report: `[N/M] <module_name>: checkpoint saved ✓`

### Design Size Characteristics

#### Small Designs (≤ 10 modules)

For small designs, Batch Mode (Section A) is used:

- **Single-pass efficiency**: all modules analyzed in one AI turn — faster
  results with lower API cost.
- **Cross-module context**: with all source files loaded simultaneously, the AI
  makes better connections and produces more consistent descriptions.
- **Similarity optimization**: modules marked with `similar_to` get adapted
  results from their canonical sibling, further reducing analysis cost.
- **Trade-off**: no mid-analysis resume points. If interrupted, the full batch
  re-runs. Small designs typically complete quickly enough that this is acceptable.

#### Large Designs (> 10 modules)

For large designs, Per-Module Mode (Section B) is used. The per-module
iteration is ESSENTIAL:

- **Never skip checkpoints**: each module saved individually means a crash at
  module 47/60 loses only module 47's work, not modules 1-46.
- **Progress visibility**: user sees `[15/60] foo: checkpoint saved ✓` and
  knows exactly where the analysis stands.
- **Interleaved Pass A+B**: processing each module's Pass B immediately after
  its Pass A means the module's source code and context are still fresh in
  context, producing better analysis quality.
- **Resume support**: `--resume` reads `analysis_log.json` and skips completed
  modules. Essential for long-running analyses that may be interrupted.

### Step 4: Write analysis_results.json

**Batch Mode (Section A)**: This step is already done — the results were written
directly to `analysis_results.json` during the analysis pass. Skip to Step 5.

**Per-Module Mode (Section B)**: All modules have been saved incrementally during
Steps 2-3. Now assemble the final `analysis_results.json` from the per-module
results. For each module from `analysis_plan.json`:

- `module_name`, `file_path`, `depth`, `level`, `is_skipped`: from the plan
- `overview`: Pass A result
- `blocks`: array of Pass B results, **each must include `line_start` and
  `line_end`** from the sliced blocks (match by `block_id`)

**CRITICAL** (both modes): The top-level array key **MUST** be `"modules"` (not `"results"`,
`"items"`, or any other name). annotator.py reads `data.get("modules", [])` —
a wrong key causes silent empty output with no error message.

Write to `<output_dir>/analysis_results.json`.

### Step 5: Comment injection

```bash
cd .claude/skills/analyze-module && python3 annotator.py \
  <output_dir>/analysis_results.json \
  --output <output_dir> \
  --sliced <output_dir>/sliced_modules.json \
  --tree <output_dir>/module_tree.json \
  --level <L>
```

### Step 6: Report

```
✅ Analysis complete!

Top module: <top_module>
Modules: N total, N analyzed, N skipped
Blocks: M total

Output: <output_dir>/
├── <file1>.v          # Annotated source (module headers + instance comments + block comments)
├── <file2>.v          # Annotated source
├── annotated.flist     # VCS-compilable filelist (absolute paths)
├── module_tree.md     # Module hierarchy with one-line descriptions
├── analysis_log.json  # Progress journal (resume support)
└── analysis_plan.json # Analysis plan
```

## --prep mode (skip AI analysis)

When `--prep` is specified, execute only Step 1 and report:

```
✅ Preprocessing complete. Ready for AI analysis.

Output: <output_dir>/
├── module_tree.json     # 8 modules, hierarchy verified
├── sliced_modules.json  # 92 code blocks
└── analysis_plan.json   # 8 pending, 0 done

Next: /analyze-module <top> -f <flist> --resume
```

Use `--prep` when you want to verify VCS compilation and inspect the
hierarchy before committing to the full AI analysis.

## --resume (continue after interruption)

When `--resume` is specified:

1. `run.py` loads `analysis_log.json` and skips modules marked `done` in
   `analysis_plan.json`.
2. During the per-module loop, only process modules with `status: "pending"`.
3. Previously completed module results are preserved — load
   `analysis_results.json` if it exists and merge new results into it.

If `analysis_results.json` exists from a prior run, load it first so completed
modules are preserved. Then update it incrementally as each new module finishes.

## Error Handling

| Scenario | Action |
|----------|--------|
| filelist not found | Print `❌ filelist not found: <path>`, exit |
| vlogan fails | Print vlogan errors, exit |
| module not found | Print available modules, exit |
| skip file not found | Warn, continue |
| interrupted mid-analysis | Re-run with `--resume` |
| annotator fails | Print traceback, report which file failed |

## Notes

- All paths in `annotated.flist` are absolute — compile from any directory.
- 默认输出到 `<repo_root>/output/<top_module>/`，该目录已在 `.gitignore` 中。
- **--verdi**: Use Verdi KDB for 100% accurate hierarchy (supports `generate`,
  `ifdef`, parameterized modules). Slower (~60s for vericom+verdi) and
  doesn't provide line numbers. Without `--verdi`, uses fast regex parser
  (~1s, includes line numbers for instance comments). Default is regex.
  Recommendation: use regex for most cases, `--verdi` for complex
  generate-heavy designs or when hierarchy accuracy is critical.
- For very large blocks (>200 lines), split into sub-blocks to stay within
  prompt limits.
- Skip `clk_wiz_0`-style stubs and standard IP in production runs with
  `--skip`.

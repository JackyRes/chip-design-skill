# chip-design-skill

Claude Code Skill — RTL 代码意图识别与注释生成。

## 功能

给定一个 filelist 和顶层模块名，自动完成：
1. **层次提取** — VCS 编译校验 + 正则/Verdi KDB 模块树解析
2. **代码切片** — 按 always/assign/function 块拆分
3. **AI 语义分析** — 模块功能识别、FSM 检测、协议推断、风险标注
4. **注释注入** — 生成带结构化注释的代码副本 + VCS 可编译 filelist

## 安装

```bash
cp -r .claude/skills/analyze-module ~/your-project/.claude/skills/
```

## 使用

```bash
# 仅预处理（验证编译 + 层次提取）
/analyze-module <top_module> -f <filelist> --prep

# 完整管道（含 AI 分析）
/analyze-module <top_module> -f <filelist>

# Verdi 模式（100% 准确层次，含 generate 完整展开）
/analyze-module <top_module> -f <filelist> --prep --verdi
```

## 依赖

- VCS (vlogan)
- Verdi (vericom + verdi, 可选，`--verdi` 模式需要)
- SCL (license server)
- Python 3.12+

## 目录结构

```
.claude/skills/analyze-module/
├── SKILL.md          # Skill 入口
├── run.py            # 管道编排
├── schemas.py        # 数据契约 (9 dataclasses)
├── preprocess.py     # VCS/Verdi 编译 + 层次提取
├── slicer.py         # 代码块切片
├── annotator.py      # 注释注入 + filelist 生成
└── prompts/
    ├── overview.md   # AI Pass A: 模块概览
    └── block.md      # AI Pass B: 逐块分析

rtl/                  # 测试用例
flists/               # 测试 filelist
```

## 测试

| 用例 | 说明 |
|------|------|
| `rtl/uart/` | UART (3 模块, 含 FSM) |
| `rtl/gen_test/` | generate + ifdef + 参数化 |
| `rtl/deep_test/` | 5 层嵌套 |
| `rtl/sm4/` | SM4 加密工程 (8 模块) |

# CLAUDE.md — chip-design-skill 项目备忘

本文件记录 analyze-module 技能的使用经验和踩坑教训，供 Claude 会话参考。

## 工作流规则

- **禁止自动推送**: 没有用户明确要求，不要执行 `git push`。commit 留在本地即可。
  Cherry-pick、merge、分支操作都在本地完成。

## /analyze-module 关键注意事项

### 1. analysis_results.json 的顶层键名必须是 `"modules"`

annotator.py 第 425 行读取 `data.get("modules", [])`。如果用了 `"results"`、
`"items"` 或其他键名，annotator **不报错但静默输出空内容**（0 analyzed + 0 skipped）。

正确格式:
```json
{
  "top_module": "XC7Z035_TOP",
  "level": "L2",
  "modules": [
    {
      "module_name": "foo",
      "overview": { ... },
      "blocks": [ ... ]
    }
  ]
}
```

❌ 错误: `"results"` `"items"` `"analyses"` — 都会导致静默失败。

### 2. Pass B 的每个 block 必须带 `line_start` / `line_end`

这些字段从 `analysis_plan.json` 的 blocks 数组复制。annotator.py 靠它们定位插入注释的位置。
虽然 annotator 有 fallback（从 sliced_modules 查找），但不健壮。

### 3. 相似模块可以复用分析结果

`analysis_plan.json` 中 `similar_modules` 字段标记了结构相同的模块（如 SM4_Decrypt ≈ SM4_Encrypt）。
Pass A 结果可以直接复制并改写 `one_line_func`，Pass B 的 block 描述也可以批量复用。

### 4. vlogan 编译产物放在 output 目录

预处理后的 AN.DB 目录会生成在 output 目录下，不要提交到 git。
output/ 已在 .gitignore 中。

### 5. $readmemh 路径问题

SM4 设计中的 `S_Box.v` 和 `Key_Extending.v` 使用 Windows 绝对路径初始化 ROM：
`$readmemh("E:/Desktop/Work/Class/Class2_Program/SM4/...")`
跨平台编译前需修改这些路径。

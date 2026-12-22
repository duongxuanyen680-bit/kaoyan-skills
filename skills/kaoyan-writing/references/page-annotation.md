# 习作批改标注格式

用户提交本地 `.md` 习作文件时，在**原文下方**追加批改段，原文一字不改、不移动；仅在对话中粘贴文字时，直接按下面版式输出完整批改内容。

## 本地文件追加规则

- 追加前先读取目标 `.md` 文件最新内容；若已有同日期的 `## 批改 · <日期>` 段（同日重批），仅替换该段，保留更早日期的批改记录以便对比进步。
- 写入后回读核对，确认原文完整未变、新批改段格式齐全。
- 不在习作正文里写入数据库记录键或冗余调试字段。

## 版式（Markdown）

```markdown
---
## 批改 · 2026-10-03
**估分**：6/10（第三档，估计）→ 修改后预计 8/10　**字数**：115 词（要求约 100）

### 一、问题标注
| # | 原句 | 问题 | 类型 |
|---|---|---|---|
| 1 | will begin at 7:00 p.m. in Monday next week | 缺少地点；星期几前用 on | 错误 |

### 二、逐句修改建议
按原文顺序逐句列出（称呼、落款也算一句）。没问题的句子写“保留”并用一句话说明好在哪里，不硬改。

1. **原句**：As an organizer of students' activity, I cordially invite you to our English speech contest.
   **改为**：As a member of the Students' Union, I cordially invite you to our English speech contest.
   **理由**：身份要具体，students' activity 不地道。
2. **原句**：Your presence would be greatly appreciated.
   **保留**：模板句，语气得体。

### 三、修改稿
最小改动版全文，改动处加粗。

### 四、高分范文
<范文全文，亮点处加粗并用 ①②③ 标记>

**亮点说明**
① <结构名称>：<为什么好，模板模式注明出处章节>

### 五、下次练习重点
<一条>
```

## 高分范文要求

- 目标第五档：任务要点全覆盖、语言准确自然、字数分段符合对应考试要求（先跑 `essay_check.py` 核对）。
- 模板模式以仓库预设 [templates-and-bank.md](../../../presets/english/writing-en1/templates-and-bank.md) 或用户自定义模板为骨架，保留合理原意；可补合理细节，不得与题面冲突或编造真实数据与名人名言。
- 每篇标 4–6 个亮点，覆盖结构、句式、用词、衔接与任务细节。
- 遵守模板句式错开原则：Part A 与 Part B 同卷不重复同一高阶句式。

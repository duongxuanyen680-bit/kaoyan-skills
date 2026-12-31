# Efficient Guided Review Session

Use this state machine for daily due-word review and exact date-batch review. The first pass measures durable recall; repair teaches the missed point without rewriting that measurement.

## Resolve and select

- Daily review: run `python -B scripts/review.py select --daily --count 0 --due-only --format tsv` (explicit `--count 0` returns every matching due word; omitting `--count` uses `defaults.vocab_batch_size` from `profile.json`).
- Date batch: resolve the local date and run `python -B scripts/review.py select --count 0 --added-date YYYY-MM-DD --format tsv`.
- The TSV fields `word, meaning, level, error_types` usually suffice for routing. Use a focused CSV lookup or `--format json` when an example, source, collocation or exact review state changes the assessment. Keep selection fields hidden during the quiz.
- Keep exact date batches separate from due, updated, or unprocessed words. Report an empty selection instead of substituting another batch.
- For daily review, include every due word. Risk ranking controls the order only. Split any total into consecutive 10-word first-pass batches, so 35 words become `10 + 10 + 10 + 5`.
- Limit the selection only when the user explicitly asks for a quick review, a fixed word count, or a time-limited session. State the reduced target before asking questions.

Fix the selected list and session ID. Track target count, first-pass position, three result counts, problem words, repair attempts and total recorded attempts. On interrupt or resume, report exact progress (for example: `今天到期 35 个，首轮完成 20 个，剩 15 个，回炉待处理 3 个。下次从第 21 个继续。`), reconcile the fixed list with `review_log.csv` by session, normalized word and phase, and never re-score already graded first-pass words. Distinguish unanswered items (keep pending), missed answers (`missed`), and hedged answers marked with `?` (`uncertain`). Re-running due selection can drop already graded words and change the scope. If the original list cannot be recovered, clarify the missing scope before treating it as complete.

## Mandatory sequence

1. Announce the full due target, first-pass batch size 10, repair batch size 5, and the rule that every due word completes the first pass before repair begins.
2. Ask up to 10 untouched words. Choose the shortest valid type from `quiz-formats.md` and never reveal the answer.
3. Accept numbered answers that restart at `1` each batch. Treat a user-added `?` as evidence for `uncertain` even when the meaning is close.
4. Validate the answered batch and record it immediately with `grade-batch`, one `first` log per answered word. Keep omitted numbers pending unless the user explicitly indicates a blank answer. A duplicate word/session/phase is an error. A `mastered` first pass raises the level and moves the due date only when the word is due and has no earlier first pass that day, in any session. Otherwise the log row and review count are still saved, while level and due date stay as they were. `uncertain` and `missed` always take effect.
5. Report mastered item numbers only. Give one-line corrections for uncertain and missed words, then continue to the next untouched batch.
6. After the complete first pass, report `mastered / uncertain / missed` counts.
7. Repair only uncertain and missed words, at most 5 per batch, with one fresh context, collocation, or contrast prompt.
8. Set `"phase":"repair"` in each repair JSONL record. The single-word `grade` command takes `--phase repair`. Never change level, review count or next-review date from a repair result.
9. Give each problem word at most one repair. If it remains unresolved, defer it to its next due date; do not chase zero errors in the same session.
10. Read back target rows and session logs before the compact completion summary.

## Grade commands and interrupted writes

Use `python -B -X utf8 scripts/review.py grade-batch --input <batch.jsonl>` after each answered batch, before continuing. One UTF-8 JSON object per word:

```json
{"word":"example","result":"uncertain","session_id":"vocab-YYYYMMDD-01","phase":"first","quiz_type":"meaning","answer":"例子？","expected":"例子；实例","error_type":"一词多义"}
```

Required: `word`, `result`. Always supply the session ID during guided review. Optional fields use the single-word defaults: `phase=first`, `quiz_type=meaning`, empty answer/error type, stored meaning as expected answer. Results: `mastered|uncertain|missed`; phases: `first|repair`; quiz types are those in `quiz-formats.md`. Unknown fields/types, missing words, duplicate session/word/phase, or invalid repair reject the whole batch before live writes.

`grade <word> <result> --session-id <id> --phase first|repair --quiz-type <type> --answer <text> --expected <text> --error-type <type>` remains compatible and uses the same grading function. Do not mix first and repair in one guided batch; complete the entire selected first pass before repair.

The paired save stages both CSV files, retains old-file backups and hashes, then replaces and reads back both. A crash may leave `.grade-pending`; this is recovery state, not disposable clutter. Stop other writers and ensure the prior grading process has exited before running `recover-grade`. It accepts a fully committed pair, otherwise restores the old pair only when both current hashes are known old/new states. Unexpected external changes block recovery without overwrite. Retry only after a reported rollback; a committed result must not be graded twice. This local protocol is not a database transaction or a guarantee against hardware loss.

## Optional reply formats

Use the examples to convey the selected scope, the next unanswered items, and the first-pass and repair totals. Adapt the wording and depth to the learner.

### Opening

```markdown
已选出 {N} 个{batch description}。首轮每批 10 个；完成全部首轮后，再把问题词按每批 5 个回炉一次。

第 1 批：

1. {question}
...
10. {question}

按 `1. ... 2. ...` 回答；不确定可在答案后加 `?`。
```

### First-pass feedback

```markdown
本批：{mastered} 掌握 / {uncertain} 模糊 / {missed} 未掌握，已记录。

掌握：{mastered item numbers}

需要修正：
- {item number} `{word}`：{one-line correction}

第 {K} 批：
1. {question}
```

Omit the mastered line when empty and the correction section when there are no problems.

### Repair transition

```markdown
首轮完成：{mastered} 掌握 / {uncertain} 模糊 / {missed} 未掌握。

问题词回炉第 1 组：
1. {fresh question}
```

### Completion

```markdown
今日难词复习完成：

- 首轮：{mastered} 掌握 / {uncertain} 模糊 / {missed} 未掌握
- 回炉：{repair_count} 个；仍未稳 {unresolved_count} 个
- 共作答：{attempt_count} 次
- 下次复习：{dates}

重点只保留：
- `{word}`：{precise blind spot}
```

List at most three useful blind spots.

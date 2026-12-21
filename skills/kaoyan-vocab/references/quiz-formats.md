# Efficient Quiz Formats

Daily review tests English recognition for kaoyan reading. Never require Chinese-to-English spelling.

## Canonical types

Use only these user-facing names and log codes:

| User-facing name | Log code | Use |
| --- | --- | --- |
| 核心义快认 | `meaning` | Recall the core Chinese exam meaning from the word. |
| 语境义定位 | `context` | Identify the tested meaning in one short sentence. |
| 固定搭配识别 | `collocation` | Recognize a phrase, preposition pattern, or whole collocation. |
| 易混项辨析 | `contrast` | Distinguish similar-looking words, near-synonyms, or competing collocations. |

Route by the word's actual difficulty instead of forcing a fixed percentage:

- Ordinary new or fuzzy word -> `meaning`.
- `一词多义` or `熟词僻义` -> `context`; test one relevant sense, not an exhaustive dictionary recital.
- `搭配` -> `collocation`.
- `形近词` or `义近混淆` -> `contrast`.

Do not create `spelling` questions. Pronunciation may support a mnemonic but is not a daily test type.

## First-pass results

- `mastered`: the target meaning is recalled directly and materially correct.
- `uncertain`: directionally correct but hesitant, incomplete, collocationally weak, or marked `?` by the user.
- `missed`: blank, wrong lexeme, wrong target sense, or failure to recognize the tested obscure meaning.

Accept concise Chinese synonyms when they preserve the tested meaning. Do not require every stored meaning unless the prompt explicitly targets a contrast. Grade the first pass for scheduling; repair results are learning evidence only.

## Efficiency rules

- Ask 10 first-pass items per batch.
- List mastered item numbers compactly; do not explain them one by one.
- Explain only uncertain or missed items, in one short line unless a contrast truly needs more.
- Finish all first-pass items before repair.
- Ask at most 5 repair items per batch and at most one repair per problem word.

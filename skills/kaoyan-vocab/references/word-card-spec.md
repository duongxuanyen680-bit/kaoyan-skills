# Word Card Spec

Each difficult word becomes one `data/vocab.csv` row.

## Required fields

- `word`: lowercase dictionary headword unless the word is normally capitalized.
- `meaning`: core考研 Chinese meanings, separated by `;`; put the common exam meaning first.
- `pos`: part of speech such as `n.`, `v.`, `adj.`, `adv.`, `prep.`; use `/` for multiple.
- `level`: default `新词` for new rows.
- `error_types`: one or more of `形近词|义近混淆|一词多义|熟词僻义|搭配|发音`. Do not use `拼写`.
- `source`: one of `单词书`, `App`, `积累本`, `真题`, or the user's explicit source text.
- `mnemonic`: prefer roots and affixes; use a concise association only when roots are not useful.
- `example`: one natural English sentence, ideally 10 to 20 words, showing the core meaning.
- `next_review`: default today in `YYYY-MM-DD`.
- `review_count`: default `0`.
- `added_date` and `updated_date`: today in `YYYY-MM-DD`.

## Processing rules

- Do not invent hidden text from unclear photos. Mark uncertain entries as `识别不确定`.
- Do not add unrelated synonyms or a full dictionary entry unless the user asks.
- Merge duplicate words through `scripts/review.py upsert`; do not hand-edit duplicate rows.
- For familiar-word obscure meanings, explicitly mark `熟词僻义`.
- For polysemy, include all common exam meanings in `meaning`, with high-frequency meanings first.
- For similar-looking words, include the comparison in `mnemonic` and mark `形近词`.
- For near-synonyms, distinguish with collocations or usage context and mark `义近混淆`.
- Do not create Chinese-to-English spelling tasks. Keep spelling variants only as recognition notes when useful.

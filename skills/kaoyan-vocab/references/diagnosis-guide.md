# Diagnosis Guide

Base diagnosis on first-pass durable recall, not same-session repair success.

## Blind spots

- `形近词`: contrast spelling shapes and roots for recognition; do not require spelling production.
- `义近混淆`: compare collocations, register, and context.
- `一词多义`: test one target sense in context and rank senses by exam relevance.
- `熟词僻义`: isolate the obscure sense in a real reading context.
- `搭配`: test the whole phrase or preposition pattern.
- `发音`: use only as optional memory support, not a daily test.

## Steps

1. Run `python -B scripts/review.py stats`.
2. Use recent `first` results marked `uncertain` or `missed`; exclude `repair` results from mastery diagnosis.
3. Prioritize one or two dominant blind spots for a routine review. For a requested breakdown, report each supported category and its sample size. Preserve the distinction between error tags and observed errors.
4. Give one concrete weekly drill with word count and one of the four canonical quiz types.
5. Keep the plan inside the difficult-word bank and leave full repetition to the vocabulary app.

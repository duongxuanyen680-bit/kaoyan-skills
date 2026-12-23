"""Word count + template-trace check for a Kaoyan English essay (English I & II).

Usage: python -X utf8 essay_check.py <file> --part A|B [--exam en1|en2]
"""
import argparse
import re
import sys

WORD = re.compile(r"[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*")
# Lines that are not counted in Part A: salutation, title, sign-off, signature, date.
SKIP = re.compile(
    r"^\s*(dear\b|notice\s*$|yours\b|sincerely|best (wishes|regards)|li ming\s*$|\d{1,2}\s+\w+\s+\d{4}\s*$|\w+\s+\d{1,2},?\s+\d{4}\s*$)",
    re.I,
)
STRUCTURES = {
    "It is…that": r"\bit is\b[^.?!]{1,60}?\bthat\b",
    "Should + 主语 倒装": r"(?:^|[.?!]\s+)should (?:you|we|they|the|this|these|he|she)\b",
    "Not only 倒装": r"\bnot only (?:can|will|would|could|might|do|does|did|is|are|should)\b",
    "Only by…can": r"\bonly by\b",
    "Never should": r"\bnever should\b",
    "were…to": r"\bwere\b[^.?!]{1,40}?\bto\b",
    "What…is 伪分裂": r"(?:^|[.?!;]\s+)what\b[^.?!]{1,60}?\bis\b",
    "Rarely 倒装": r"\brarely\b",
}


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--part", choices=["A", "B"], required=True)
    ap.add_argument("--exam", choices=["en1", "en2"], default="en1")
    a = ap.parse_args()
    with open(a.file, encoding="utf-8-sig") as f:
        text = f.read()

    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    body = []
    for p in paras:
        lines = [l for l in p.splitlines() if l.strip() and not (a.part == "A" and SKIP.match(l))]
        if lines:
            body.append(" ".join(l.strip() for l in lines))

    counts = [len(WORD.findall(p)) for p in body]
    total = sum(counts)
    print(f"正文词数: {total}")
    for i, c in enumerate(counts, 1):
        print(f"  第{i}段: {c}")
    if a.part == "A":
        lo, hi = 90, 110
        print(f"范围 {lo}—{hi}:", "OK" if lo <= total <= hi else "超出")
    else:
        lo, hi = (160, 200) if a.exam == "en1" else (150, 180)
        print(f"范围 {lo}—{hi} ({a.exam}):", "OK" if lo <= total <= hi else "超出", f"| 段数 {len(body)}（应为 3）")

    joined = " ".join(body)
    left = re.findall(r"\[[^\]]*\]", joined)
    if left:
        print("残留标签:", ", ".join(left))
    for name, pat in STRUCTURES.items():
        n = len(re.findall(pat, joined, re.I))
        if n >= 2:
            print(f"重复结构: {name} ×{n}（需人工复核）")


if __name__ == "__main__":
    main()

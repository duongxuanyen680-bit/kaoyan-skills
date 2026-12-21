#!/usr/bin/env python3
"""Fetch verbatim template blocks by code from the built-in or user-supplied recitation handbook."""
import argparse
import os
import re
import sys

DEFAULT_HANDBOOK = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "references",
    "recitation-handbook.md",
)
HEADER_RE = re.compile(r"^###\s+\[(3[4-8]-\d)\]\s+(.+)$")


def parse_handbook(path: str) -> dict[str, str]:
    with open(path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    blocks: dict[str, list[str]] = {}
    current_code: str | None = None
    for line in lines:
        if line.startswith("## ") or line.strip() == "---":
            current_code = None
            continue
        match = HEADER_RE.match(line)
        if match:
            current_code = match.group(1)
            blocks[current_code] = [line]
            continue
        if current_code is not None:
            blocks[current_code].append(line)

    return {code: "\n".join(buf).strip() for code, buf in blocks.items()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Lookup Kaoyan politics essay templates by code.")
    parser.add_argument("--handbook", default=os.environ.get("KAOYAN_POLITICS_ESSAY_HANDBOOK", DEFAULT_HANDBOOK))
    parser.add_argument("--codes", nargs="*", default=[], help="Template codes such as 34-4 37-5")
    parser.add_argument("--list", action="store_true", help="List all available template codes")
    args = parser.parse_args()

    if not os.path.exists(args.handbook):
        print(f"ERROR: handbook not found: {args.handbook}", file=sys.stderr)
        return 2

    blocks = parse_handbook(args.handbook)
    if args.list:
        for code in sorted(blocks):
            first_line = blocks[code].splitlines()[0]
            print(f"{code}\t{first_line}")
        return 0

    if not args.codes:
        parser.error("provide --codes <CODE...> or --list")

    missing = []
    for raw in args.codes:
        code = raw.strip().strip("[]")
        if code in blocks:
            print(blocks[code])
            print("\n" + "=" * 60 + "\n")
        else:
            missing.append(code)

    if missing:
        print(f"ERROR: unknown code(s): {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

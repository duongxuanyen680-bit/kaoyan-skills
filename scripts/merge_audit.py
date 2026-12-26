#!/usr/bin/env python3
"""Validate and merge parallel agent audit-trail TSV shards."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT_HEADER = "ts\tphase\tdecision\twhy\tevidence\tresult"
FORMULA_PREFIXES = ("=", "+", "-", "@")


def _read_raw_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def validate_audit_text(text: str, rel: str) -> list[str]:
    errors: list[str] = []
    if text.startswith("\ufeff"):
        errors.append(f"AUDIT: {rel}: contains UTF-8 BOM (use BOM-free UTF-8)")
        text = text[1:]
    if "\r" in text:
        errors.append(f"AUDIT: {rel}: contains CR (use LF line endings)")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines:
        return errors + [f"AUDIT: {rel}: empty audit file"]
    if lines[0] != AUDIT_HEADER:
        errors.append(f'AUDIT: {rel}:1: header must be exactly "{AUDIT_HEADER}"')
        return errors
    for idx, line in enumerate(lines[1:], 2):
        if line == "":
            continue
        cols = line.split("\t")
        if len(cols) != 6:
            errors.append(f"AUDIT: {rel}:{idx}: expected 6 tab-separated columns, found {len(cols)}")
            continue
        for col_idx, cell in enumerate(cols, 1):
            if cell.startswith(FORMULA_PREFIXES):
                errors.append(f"AUDIT: {rel}:{idx}: column {col_idx} starts with formula char {cell[0]!r}")
    return errors


def list_audit_shards(root: Path) -> list[Path]:
    audit_dir = root / ".audit"
    if not audit_dir.is_dir():
        return []
    return sorted(p for p in audit_dir.glob("*.tsv") if not p.name.endswith(".local.tsv"))


def check_audit_trail(root: Path) -> list[str]:
    errors: list[str] = []
    main_file = root / "decisions.tsv"
    if main_file.is_file():
        errors.extend(validate_audit_text(_read_raw_text(main_file), "decisions.tsv"))
    for shard in list_audit_shards(root):
        rel = shard.relative_to(root).as_posix()
        errors.extend(validate_audit_text(_read_raw_text(shard), rel))
    return errors


def merge_audit_shards(root: Path) -> tuple[int, int]:
    errors = check_audit_trail(root)
    if errors:
        raise ValueError("\n".join(errors))
    main_file = root / "decisions.tsv"
    seen: set[str] = set()
    rows: list[tuple[str, int, str]] = []

    def absorb(path: Path) -> None:
        lines = _read_raw_text(path).split("\n")
        for line in lines[1:]:
            if not line or line in seen:
                continue
            seen.add(line)
            rows.append((line.split("\t", 1)[0], len(rows), line))

    if main_file.is_file():
        absorb(main_file)
    shards = list_audit_shards(root)
    for shard in shards:
        absorb(shard)
    rows.sort(key=lambda item: (item[0], item[1]))
    body = "\n".join(item[2] for item in rows)
    out = f"{AUDIT_HEADER}\n{body}\n" if body else f"{AUDIT_HEADER}\n"
    main_file.write_text(out, encoding="utf-8", newline="\n")
    return len(rows), len(shards)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Validate or merge parallel agent decisions.tsv shards.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="Validate decisions.tsv and .audit/*.tsv")
    group.add_argument("--merge", action="store_true", help="Merge .audit/*.tsv shards into decisions.tsv")
    args = parser.parse_args()
    if args.check:
        errors = check_audit_trail(ROOT)
        if errors:
            for err in errors:
                print(err, file=sys.stderr)
            return 1
        print(f"AUDIT_TRAIL_OK ({len(list_audit_shards(ROOT))} shards)")
        return 0
    row_count, shard_count = merge_audit_shards(ROOT)
    print(f"AUDIT_TRAIL_MERGED ({shard_count} shards -> {row_count} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

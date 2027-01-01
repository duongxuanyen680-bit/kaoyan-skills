#!/usr/bin/env python3
"""Sync or verify shared plumbing blocks across standalone skill scripts.

Usage:
  python -B scripts/sync_shared.py --check
  python -B scripts/sync_shared.py --write
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts" / "shared_plumbing.py"

BLOCK_RE = re.compile(
    r"^# === SHARED_BLOCK: ([a-z0-9_]+) ===\r?\n(.*?)^# === END_SHARED_BLOCK: \1 ===",
    re.M | re.S,
)
TARGET_RE = re.compile(
    r"^(?P<indent>[ \t]*)# >>> SHARED: (?P<name>[a-z0-9_]+) >>>\r?\n"
    r"(?P<body>.*?)"
    r"^(?P=indent)# <<< SHARED: (?P=name) <<<",
    re.M | re.S,
)
PROTECTED_SHARED_DEFS = (
    "_validate_profile_obj",
    "_resolve_tz",
    "_file_lock",
    "_atomic_write_text",
    "_load_active_profile",
    "_load_profile_with_origin",
    "resolve_existing_body_path",
    "find_spoilers",
    "has_spoiler",
    "_validate_manifest_structure",
    "_extract_heading_items",
    "_validate_weekly_page_core",
    "_may_advance",
)


def find_unmarked_duplicates(text: str, rel: str) -> list[str]:
    """Fail if a script defines a protected shared helper outside SHARED markers."""
    stripped = TARGET_RE.sub("", text.replace("\r\n", "\n"))
    hits: list[str] = []
    for name in PROTECTED_SHARED_DEFS:
        if re.search(rf"^[ \t]*def\s+{re.escape(name)}\s*\(", stripped, re.M):
            hits.append(f"UNMARKED_SHARED_DUP: {rel} defines {name}() outside # >>> SHARED: markers")
    return hits


def load_blocks() -> dict[str, str]:
    text = SOURCE.read_text(encoding="utf-8")
    blocks: dict[str, str] = {}
    for m in BLOCK_RE.finditer(text):
        blocks[m.group(1)] = m.group(2).replace("\r\n", "\n")
    if not blocks:
        raise SystemExit(f"No SHARED_BLOCK definitions found in {SOURCE}")
    return blocks


def iter_target_files() -> list[Path]:
    files: list[Path] = []
    for base in (ROOT / "scripts", ROOT / "skills"):
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.py")):
            if p.resolve() in {SOURCE.resolve(), Path(__file__).resolve()}:
                continue
            files.append(p)
    return files


def indent_block(body: str, indent: str) -> str:
    if not indent:
        return body
    lines = body.splitlines(keepends=True)
    return "".join((indent + ln if ln.strip() else ln) for ln in lines)


def process(write: bool) -> list[str]:
    blocks = load_blocks()
    drifts: list[str] = []
    for p in iter_target_files():
        raw = p.read_text(encoding="utf-8")
        text = raw.replace("\r\n", "\n")
        rel = p.relative_to(ROOT).as_posix()
        if not p.name.startswith("test_"):
            drifts.extend(find_unmarked_duplicates(text, rel))
        if "# >>> SHARED:" not in text:
            continue
        unknown: list[str] = []

        def repl(m: re.Match[str]) -> str:
            indent = m.group("indent")
            name = m.group("name")
            if name not in blocks:
                unknown.append(name)
                return m.group(0)
            expected_body = indent_block(blocks[name], indent)
            return f"{indent}# >>> SHARED: {name} >>>\n{expected_body}{indent}# <<< SHARED: {name} <<<"

        updated = TARGET_RE.sub(repl, text)
        for name in unknown:
            drifts.append(f"UNKNOWN_SHARED_BLOCK: {rel} references unknown block {name!r}")
        if updated != text:
            if write:
                p.write_text(updated, encoding="utf-8", newline="\n")
                print(f"SYNCED: {rel}")
            else:
                drifts.append(f"SHARED_DRIFT: {rel} differs from scripts/shared_plumbing.py (run python -B scripts/sync_shared.py --write)")
    return drifts


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Sync or check shared plumbing blocks across scripts.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Exit non-zero if any synced block drifted")
    mode.add_argument("--write", action="store_true", help="Write canonical blocks into marked regions")
    args = ap.parse_args()
    drifts = process(write=args.write)
    if drifts:
        for d in drifts:
            print(d, file=sys.stderr)
        return 1
    print("SHARED_SYNC_OK" if args.check else "SHARED_SYNC_DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

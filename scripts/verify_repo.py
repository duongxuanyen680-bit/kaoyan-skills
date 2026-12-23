#!/usr/bin/env python3
"""Deterministic verification gate for the public kaoyan-skills repository.

Usage:
  python -B scripts/verify_repo.py --scope static [--skills skill1,skill2]
  python -B scripts/verify_repo.py --scope all
"""

from __future__ import annotations

import argparse
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "skills"

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("personal Windows user path", re.compile(r"[A-Za-z]:[/\\]+Users[/\\]+(?!<|your|example|alice|bob|user\b)[A-Za-z0-9._-]+", re.I)),
    ("personal macOS/Linux home path", re.compile(r"(?:/Users/|/home/)(?!<|your|example|alice|bob|user\b)[A-Za-z0-9._-]+[/\\]")),
    ("hardcoded non-system Windows drive path", re.compile(r"(?<![A-Za-z])[D-Z]:[/\\]+[^\s`'\")]+", re.I)),
    ("Notion URL or protocol", re.compile(r"(?:app\.notion\.com|www\.notion\.so|notion\.so/|collection://|notion://|notion-fetch)", re.I)),
    ("third-party source leak", re.compile(r"考研斯基|皮皮考研|刘琦|chinakaoyan\.com|edu\.xaiu\.edu\.cn", re.I)),
    ("personal website lock-in", re.compile(r"背诵网站|研忆")),
    ("Notion workflow remnant", re.compile(r"\bRICH_TEXT\b|数据库题目页|原文页链接|黄色背景高亮句|三个黄色句子")),
    ("private workspace remnant", re.compile(r"本地笔记|研究报告第六节|带手写笔迹的排版\s*PDF|2010—2019合集PDF|本地只有机构答案摘录")),
    ("client-specific path", re.compile(r"(?:\.codex[/\\]|\.gemini[/\\]|openai\.yaml|\$kaoyan-)", re.I)),
    ("hyphenated UUID", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)),
    ("stray 32-hex ID", re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])")),
    ("personal token", re.compile(r"(?:ntn_|ghp_|gho_|sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._-]{15,})")),
    ("leftover local draft filename", re.compile(r"(?:25年真题\.md|勘误说明\.md|external_2024_kaoyan\.pdf|原题核验记录\.md)")),
    ("external OCR tool env leak", re.compile(r"MINERU_(?:API_)?TOKEN")),
]

TEXT_SUFFIXES = {".md", ".py", ".json", ".csv", ".yaml", ".yml", ".txt", ".toml", ".html", ".css", ".js", ".svg", ".tsv", ".jsonl"}
LINK_RE = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)]+)\)")
FENCE_RE = re.compile(r"```.*?```", re.S)
FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", re.S)
SCRIPT_TAG_RE = re.compile(r"<script(?:\s[^>]*)?>(.*?)</script>", re.S | re.I)


def load_local_patterns() -> list[tuple[str, re.Pattern[str]]] :
    extra: list[tuple[str, re.Pattern[str]]] = []
    cfg = ROOT / ".verify-local-patterns.txt"
    if not cfg.is_file():
        return extra
    for line in cfg.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        extra.append(("local custom pattern", re.compile(raw)))
    return extra


def discover_skills() -> list[str]:
    return sorted(d.name for d in SKILLS_DIR.iterdir() if d.is_dir() and not d.name.startswith("."))


def parse_frontmatter(text: str) -> dict[str, str] | None:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None
    fm_lines = m.group(1).splitlines()
    data: dict[str, str] = {}
    key: str | None = None
    for line in fm_lines:
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")) and ":" in line:
            k, v = line.split(":", 1)
            key = k.strip()
            val = v.strip()
            data[key] = "" if val in (">-", ">", "|", "|-") else val.strip('"\'')
        elif key and line.startswith((" ", "\t")):
            data[key] = (data[key] + " " + line.strip()).strip()
    return data


def is_text_file(p: Path) -> bool:
    return p.suffix.lower() in TEXT_SUFFIXES or p.name in {".gitignore", ".gitattributes", "LICENSE"}


def _is_readme_install_hint(rel: str, label: str, line_text: str) -> bool:
    if rel != "README.md" or label != "client-specific path":
        return False
    allowed = ("~/.codex/skills/", "~/.gemini/config/skills/", "~/.gemini/antigravity/skills/", ".codex/skills/")
    return any(tok in line_text for tok in allowed)


def _check_dashboard_js_syntax() -> list[str]:
    tpl = SKILLS_DIR / "kaoyan-dashboard" / "assets" / "template.html"
    if not tpl.is_file():
        return []
    node_bin = shutil.which("node")
    require_node = os.environ.get("KAOYAN_REQUIRE_NODE_CHECK") == "1"
    if not node_bin:
        return ["JS_CHECK: node not found on PATH while KAOYAN_REQUIRE_NODE_CHECK=1"] if require_node else []
    html_text = tpl.read_text(encoding="utf-8")
    scripts = SCRIPT_TAG_RE.findall(html_text)
    if not scripts:
        return ["JS_CHECK: no <script> blocks found in skills/kaoyan-dashboard/assets/template.html"]
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        for idx, body in enumerate(scripts):
            sanitized = body.replace("/*KATEX_JS*/", "").replace("<!--DATA-->", "{}")
            if not sanitized.strip():
                continue
            js_file = Path(td) / f"block_{idx}.js"
            js_file.write_text(sanitized, encoding="utf-8")
            proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip().splitlines()[:3]
                errors.append(f"JS_SYNTAX: template.html script[{idx}]: {' | '.join(err)}")
    return errors


def _check_structured_files() -> list[str]:
    errors: list[str] = []
    profiles_dir = ROOT / "profiles"
    if profiles_dir.is_dir():
        for p in sorted(profiles_dir.glob("*.json")):
            rel = p.relative_to(ROOT).as_posix()
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                errors.append(f"JSON: invalid JSON in {rel}: {exc}")
                continue
            if not isinstance(obj, dict) or not str(obj.get("schema", "")).startswith("kaoyan-skills-profile"):
                errors.append(f"JSON: {rel} missing valid kaoyan-skills-profile schema")
    svg = ROOT / "assets" / "architecture.svg"
    if svg.is_file():
        try:
            ET.fromstring(svg.read_text(encoding="utf-8"))
        except ET.ParseError as exc:
            errors.append(f"SVG: invalid XML in assets/architecture.svg: {exc}")
    wf_dir = ROOT / ".github" / "workflows"
    if wf_dir.is_dir():
        for wf in sorted(wf_dir.glob("*.yml")):
            rel = wf.relative_to(ROOT).as_posix()
            text = wf.read_text(encoding="utf-8")
            if not re.search(r"^name:\s+\S", text, re.M) or not re.search(r"^jobs:\s*$", text, re.M):
                errors.append(f"WORKFLOW: {rel} missing top-level name: or jobs:")
    sync_script = ROOT / "scripts" / "sync_shared.py"
    if sync_script.is_file():
        proc = subprocess.run([sys.executable, "-B", str(sync_script), "--check"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode != 0:
            for line in ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines():
                if line.strip():
                    errors.append(line.strip())
    return errors


def check_static(selected_skills: list[str] | None, full_repo: bool) -> list[str]:
    errors: list[str] = []
    patterns = FORBIDDEN_PATTERNS + load_local_patterns()

    # 1. Cleanliness
    for p in ROOT.rglob("__pycache__"):
        errors.append(f"CLEANLINESS: __pycache__ found: {p.relative_to(ROOT)}")
    for p in ROOT.rglob("*"):
        if not p.is_file() or ".git" in p.relative_to(ROOT).parts:
            continue
        rel = p.relative_to(ROOT).as_posix()
        if p.suffix.lower() in {".pyc", ".pyo", ".pyd"}:
            errors.append(f"CLEANLINESS: compiled file found: {rel}")
        if ".bak" in p.name:
            errors.append(f"CLEANLINESS: backup file found: {rel}")
        if p.name == "openai.yaml":
            parts = p.relative_to(ROOT).parts
            if selected_skills is None or (len(parts) >= 2 and parts[0] == "skills" and parts[1] in selected_skills):
                errors.append(f"FORMAT: Codex-only openai.yaml found: {rel}")
        parts = p.relative_to(ROOT).parts
        if len(parts) >= 3 and parts[0] == "skills" and parts[2] == "data":
            if selected_skills is None or parts[1] in selected_skills:
                errors.append(f"PRIVACY: personal data file under skills/*/data/: {rel}")

    # 2. Dynamic skill discovery
    discovered = discover_skills()
    if not discovered:
        errors.append("STRUCTURE: no skill directories found under skills/")
    target_skills = discovered if selected_skills is None else selected_skills

    # 3. Frontmatter & links per target skill
    md_files_to_check: list[Path] = []
    scan_files: list[Path] = []

    for sname in target_skills:
        sdir = SKILLS_DIR / sname
        if not sdir.is_dir():
            errors.append(f"STRUCTURE: missing skill dir skills/{sname}")
            continue
        skill_md = sdir / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"STRUCTURE: missing skills/{sname}/SKILL.md")
        else:
            fm = parse_frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
            if not fm:
                errors.append(f"FRONTMATTER: invalid or missing YAML frontmatter in skills/{sname}/SKILL.md")
            else:
                if fm.get("name") != sname:
                    errors.append(f"FRONTMATTER: skills/{sname}/SKILL.md name={fm.get('name')!r} != {sname!r}")
                if not fm.get("description", "").strip():
                    errors.append(f"FRONTMATTER: empty description in skills/{sname}/SKILL.md")
        for p in sorted(sdir.rglob("*")):
            if p.is_file():
                scan_files.append(p)
                if p.suffix.lower() == ".md":
                    md_files_to_check.append(p)

    # Include presets/, profiles/, scripts/, .github/, root docs when running full repo check
    self_resolved = Path(__file__).resolve()
    if full_repo:
        for p in sorted(ROOT.rglob("*")):
            if not p.is_file():
                continue
            parts = p.relative_to(ROOT).parts
            if ".git" in parts or parts[0] == "skills":
                continue
            if p.name == ".verify-local-patterns.txt":
                continue
            scan_files.append(p)
            if p.suffix.lower() == ".md":
                md_files_to_check.append(p)

    # 4. Forbidden patterns, BOM check, Python compile check
    py_files: list[Path] = []
    for p in scan_files:
        rel = p.relative_to(ROOT).as_posix()
        raw = p.read_bytes()
        if is_text_file(p) and raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"ENCODING: UTF-8 BOM detected in {rel}")
        if not is_text_file(p):
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"ENCODING: invalid UTF-8 in {rel}: {exc}")
            continue
        if p.suffix.lower() == ".py":
            py_files.append(p)
        if p.resolve() == self_resolved:
            continue
        for label, rx in patterns:
            for m in rx.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                line_text = text.splitlines()[line_no - 1]
                if _is_readme_install_hint(rel, label, line_text):
                    continue
                snippet = m.group(0)[:60]
                errors.append(f"FORBIDDEN [{label}]: {rel}:L{line_no} -> {snippet!r}")

    # 5. Relative markdown links check
    for md in md_files_to_check:
        rel = md.relative_to(ROOT).as_posix()
        text = md.read_text(encoding="utf-8")
        stripped = FENCE_RE.sub("", text)
        for m in LINK_RE.finditer(stripped):
            target = m.group(1).strip()
            if not target or target.startswith(("#", "http://", "https://", "mailto:", "file://")):
                continue
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            target_path = target.split("#", 1)[0].split("?", 1)[0].strip()
            if not target_path or "<" in target_path or ">" in target_path:
                continue
            resolved = (md.parent / target_path).resolve()
            if not resolved.exists():
                errors.append(f"BROKEN_LINK: {rel} -> {target!r}")

    # 6. Python syntax check into temp dir
    with tempfile.TemporaryDirectory() as td:
        for i, pf in enumerate(py_files):
            try:
                py_compile.compile(str(pf), cfile=str(Path(td) / f"{i}.pyc"), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append(f"SYNTAX: {pf.relative_to(ROOT).as_posix()}: {exc}")

    if full_repo:
        errors.extend(_check_structured_files())
        errors.extend(_check_dashboard_js_syntax())
    elif selected_skills and "kaoyan-dashboard" in selected_skills:
        errors.extend(_check_dashboard_js_syntax())

    return errors


def _clean_kaoyan_env(env: dict[str, str] | None = None) -> dict[str, str]:
    merged = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("KAOYAN_") and k != "WRITING_DATA_DIR"
    }
    merged["PYTHONUTF8"] = "1"
    merged["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        merged.update(env)
    return merged


def run_cmd(label: str, cmd: list[str], env: dict[str, str] | None = None, stdin_text: str | None = None) -> tuple[bool, str]:
    merged_env = _clean_kaoyan_env(env)
    proc = subprocess.run(
        cmd,
        env=merged_env,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    ok = proc.returncode == 0
    detail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    summary = " | ".join(detail.splitlines()[-2:]) if detail else "(no output)"
    return ok, f"[{label}] rc={proc.returncode} :: {summary[:240]}"


def run_tests() -> list[str]:
    failures: list[str] = []
    py = sys.executable

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        iso_pointer = tmp / "active-profile.json"
        base_env = {"KAOYAN_PROFILE_POINTER": str(iso_pointer)}

        unit_tests: list[tuple[str, list[str], dict[str, str] | None, str | None]] = []

        for sname in discover_skills():
            scripts_dir = SKILLS_DIR / sname / "scripts"
            if not scripts_dir.is_dir():
                continue
            for tf in sorted(scripts_dir.glob("test_*.py")):
                label = sname if tf.name == f"test_{sname}.py" else f"{sname}/{tf.stem}"
                unit_tests.append((label, [py, "-B", str(tf)], base_env, None))

        unit_tests.append((
            "kaoyan-politics-essay lookup",
            [py, "-B", str(SKILLS_DIR / "kaoyan-politics-essay/scripts/lookup_template.py"), "--codes", "34-4", "37-5"],
            base_env,
            None,
        ))
        unit_tests.append((
            "math-examiner summarize_csv",
            [py, "-B", str(SKILLS_DIR / "math-examiner/scripts/summarize_csv.py")],
            base_env,
            None,
        ))
        sample_politics = '[{"source_id":"demo","year":2025,"number":1,"source_kind":"真题","concept_status":"可判断","concepts":["实践"],"points":1}]'
        unit_tests.append((
            "politics-examiner summarize_questions",
            [py, "-B", str(SKILLS_DIR / "politics-examiner/scripts/summarize_questions.py"), "-"],
            base_env,
            sample_politics,
        ))
        md_sample = tmp / "sample.md"
        md_sample.write_text("# Demo\n\n> Meta\n\n## Section\n\nInline $x^2+1$.\n", encoding="utf-8")
        unit_tests.append((
            "kaoyan-hv-analysis md_to_pdf html-only",
            [py, "-B", str(SKILLS_DIR / "kaoyan-hv-analysis/scripts/md_to_pdf.py"), str(md_sample), "--html-only", "-o", str(tmp / "sample.html")],
            base_env,
            None,
        ))
        unit_tests.append((
            "kaoyan-hv-analysis md_to_pdf offline",
            [py, "-B", str(SKILLS_DIR / "kaoyan-hv-analysis/scripts/md_to_pdf.py"), str(md_sample), "--html-only", "--offline", "-o", str(tmp / "sample-offline.html")],
            base_env,
            None,
        ))
        weekly_tmp = tmp / "weekly-self-test"
        weekly_tmp.mkdir()
        unit_tests.append((
            "kaoyan-weekly-review self-test",
            [py, "-B", str(SKILLS_DIR / "kaoyan-weekly-review/scripts/weekly_review.py"), "self-test"],
            {**base_env, "KAOYAN_WEEKLY_REVIEW_TEST_ROOT": str(weekly_tmp)},
            None,
        ))

        for root_test in sorted((ROOT / "scripts").glob("test_*.py")):
            unit_tests.append((root_test.stem, [py, "-B", str(root_test)], base_env, None))

        ws_dir = tmp / "fresh-workspace"
        init_script = ROOT / "scripts/init_workspace.py"
        if init_script.is_file():
            ok, msg = run_cmd("init_workspace", [py, "-B", str(init_script), "--dir", str(ws_dir)], env=base_env)
            print(msg)
            if not ok:
                failures.append(msg)
            else:
                unit_tests.append((
                    "weekly inspect fresh workspace",
                    [py, "-B", str(SKILLS_DIR / "kaoyan-weekly-review/scripts/weekly_review.py"), "inspect-local", "--config", str(ws_dir / "profile.json"), "--format", "json"],
                    base_env,
                    None,
                ))
        else:
            failures.append("[init_workspace] missing scripts/init_workspace.py")

        for label, cmd, env, stdin_text in unit_tests:
            script_path = Path(cmd[2])
            if not script_path.is_file():
                msg = f"[{label}] missing script {script_path}"
                print(msg)
                failures.append(msg)
                continue
            ok, msg = run_cmd(label, cmd, env=env, stdin_text=stdin_text)
            print(msg)
            if not ok:
                failures.append(msg)

        offline_html = tmp / "sample-offline.html"
        if offline_html.is_file():
            text = offline_html.read_text(encoding="utf-8")
            if "cdn.jsdelivr.net" in text or "<script" in text:
                msg = "[kaoyan-hv-analysis md_to_pdf offline] unexpected CDN or <script> tag in offline HTML"
                print(msg)
                failures.append(msg)

    return failures


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Verify kaoyan-skills repository cleanliness, links, and tests.")
    ap.add_argument("--scope", choices=["static", "all"], default="all")
    ap.add_argument("--skills", help="Comma-separated subset of skill names for static checks")
    args = ap.parse_args()

    selected = [s.strip() for s in args.skills.split(",") if s.strip()] if args.skills else None
    static_errors = check_static(selected, full_repo=(selected is None))
    if static_errors:
        print(f"STATIC CHECK FAILED ({len(static_errors)} issue(s)):")
        for err in static_errors:
            print("  -", err)
        return 1
    print(f"STATIC CHECK PASSED (skills={selected or discover_skills()})")

    if args.scope == "all":
        test_failures = run_tests()
        if test_failures:
            print(f"TEST SUITE FAILED ({len(test_failures)} failure(s)):")
            for fail in test_failures:
                print("  -", fail)
            return 1
        print("TEST SUITE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

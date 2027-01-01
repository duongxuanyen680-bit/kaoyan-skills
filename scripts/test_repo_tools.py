#!/usr/bin/env python3
"""Unit and regression tests for shared_plumbing, sync_shared, init_workspace, and verify_repo."""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import shared_plumbing as sp
import verify_repo as vr

PY = sys.executable


def run_cli(cmd: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("KAOYAN_") and k != "WRITING_DATA_DIR"}
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)


def test_shared_plumbing() -> None:
    p = Path("profile.json")
    assert sp._validate_profile_obj({"schema": "kaoyan-skills-profile-v1", "paths": {}}, p, explicit=True) is not None
    for bad in (
        {"schema": "kaoyan-skills-profile-v1", "paths": ["bad"]},
        {"schema": "kaoyan-skills-profile-v1", "presets": "bad"},
        {"schema": "kaoyan-skills-profile-v1", "weekly_review": 123},
        {"schema": "kaoyan-skills-profile-v1", "enabled_subjects": "math"},
    ):
        assert sp._validate_profile_obj(bad, p, explicit=False) is None
        try:
            sp._validate_profile_obj(bad, p, explicit=True)
            raise AssertionError(f"Expected SystemExit for {bad}")
        except SystemExit:
            pass

    for flags in itertools.product((False, True), repeat=4):
        rule = dict(zip(("correct", "independent", "first_today", "due"), flags))
        assert sp._may_advance(**rule) is all(flags), rule

    assert sp._resolve_tz("UTC") is not None
    assert sp._resolve_tz("Asia/Shanghai") is not None
    assert sp._resolve_tz("Asia/Taipei") is not None
    assert sp._resolve_tz("Etc/GMT+12") is not None
    assert sp._resolve_tz("UTC+08:30") is not None
    assert sp._resolve_tz("+99") is None
    assert sp._resolve_tz("Mars/Olympus") is None

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        lock = tmp / ".test.lock"
        lock.write_text("99999999\n", encoding="utf-8")
        with sp._file_lock(lock, timeout=1.0):
            assert lock.exists()
            assert sp._read_lock_pid(lock) == os.getpid()
        assert not lock.exists()

        target = tmp / "out.txt"
        sp._atomic_write_text(target, "hello\n")
        assert target.read_text(encoding="utf-8") == "hello\n"

        # profile_discovery: precedence (cli > env > cwd > pointer), BOM pointer, strict_explicit, custom error_cls
        class _CustomErr(RuntimeError):
            pass

        old_env = {k: os.environ.get(k) for k in ("KAOYAN_PROFILE", "KAOYAN_PROFILE_POINTER")}
        old_cwd = Path.cwd()
        try:
            p_cli = tmp / "cli.json"
            p_env = tmp / "env.json"
            p_cwd_dir = tmp / "cwd_ws"
            p_cwd_dir.mkdir()
            p_cwd = p_cwd_dir / "profile.json"
            p_ptr_target = tmp / "ptr_target.json"
            p_ptr = tmp / "active-profile.json"
            for f, tag in ((p_cli, "cli"), (p_env, "env"), (p_cwd, "cwd"), (p_ptr_target, "pointer")):
                f.write_text(json.dumps({"schema": "kaoyan-skills-profile-v1", "paths": {}, "defaults": {"tag": tag}}), encoding="utf-8")
            p_ptr.write_bytes(b"\xef\xbb\xbf" + json.dumps({"profile_path": str(p_ptr_target)}).encode("utf-8"))

            os.environ["KAOYAN_PROFILE_POINTER"] = str(p_ptr)
            os.environ.pop("KAOYAN_PROFILE", None)
            os.chdir(tmp)
            cfg, path, origin = sp._load_profile_with_origin()
            assert origin == "pointer" and path == p_ptr_target.resolve() and cfg["defaults"]["tag"] == "pointer"

            os.chdir(p_cwd_dir)
            cfg, path, origin = sp._load_profile_with_origin()
            assert origin == "cwd" and path == p_cwd.resolve() and cfg["defaults"]["tag"] == "cwd"

            os.environ["KAOYAN_PROFILE"] = str(p_env)
            cfg, path, origin = sp._load_profile_with_origin()
            assert origin == "env" and path == p_env.resolve() and cfg["defaults"]["tag"] == "env"

            cfg, path, origin = sp._load_profile_with_origin(str(p_cli))
            assert origin == "cli" and path == p_cli.resolve() and cfg["defaults"]["tag"] == "cli"

            missing = tmp / "does-not-exist.json"
            assert sp._load_profile_with_origin(str(missing), strict_explicit=False) == (None, None, "none")
            try:
                sp._load_profile_with_origin(str(missing), error_cls=_CustomErr)
                raise AssertionError("Expected _CustomErr for missing explicit profile")
            except _CustomErr:
                pass
        finally:
            os.chdir(old_cwd)
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def test_frontmatter_parser() -> None:
    assert vr.parse_frontmatter("---\nname: demo\ndescription: a --- b\n---\nbody\n") == {
        "name": "demo",
        "description": "a --- b",
    }
    assert vr.parse_frontmatter("----\nname: demo\ndescription: x\n---\n") is None
    assert vr.parse_frontmatter("---\nname: demo\n\nno closing fence\n") is None


def test_init_workspace_regressions() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ptr = tmp / "active.json"
        env = {"KAOYAN_PROFILE_POINTER": str(ptr), "KAOYAN_PROFILE": str(tmp / "missing.json")}

        ws = tmp / "ws_env"
        r = run_cli([PY, "-B", str(ROOT / "scripts/init_workspace.py"), "--dir", str(ws), "--subjects", "vocab,reading,politics"], env)
        assert r.returncode == 0, r.stderr

        for bad_args in (
            ["--subjects", "math", "--math-exam", "math1"],
            ["--subjects", "math", "--math-exam", "   "],
            ["--subjects", "vocab", "--math-exam", "数学一"],
            ["--subjects", "vocab", "--exam-date", "2026-12-19GARBAGE"],
            ["--subjects", "vocab", "--timezone", "Mars/Olympus"],
            ["--subjects", "vocab", "--target-year", "-5"],
            ["--subjects", ""],
        ):
            r_bad = run_cli([PY, "-B", str(ROOT / "scripts/init_workspace.py"), "--dir", str(tmp / "ws_bad"), *bad_args], {"KAOYAN_PROFILE_POINTER": str(ptr)})
            assert r_bad.returncode != 0, f"Expected failure for {bad_args}, got rc=0"

        ws_custom = tmp / "ws_custom"
        r1 = run_cli([PY, "-B", str(ROOT / "scripts/init_workspace.py"), "--dir", str(ws_custom), "--subjects", "vocab"], {"KAOYAN_PROFILE_POINTER": str(ptr)})
        assert r1.returncode == 0, r1.stderr
        (ws_custom / "data" / "vocab").rename(ws_custom / "my_vocab")
        prof_path = ws_custom / "profile.json"
        prof = json.loads(prof_path.read_text(encoding="utf-8"))
        prof["paths"]["vocab_dir"] = "./my_vocab"
        prof["presets"] = None
        # A profile created before review_intervals existed gets the key on re-run.
        assert prof["defaults"].pop("review_intervals", None) == [1, 3, 7, 14, 30]
        prof_path.write_text(json.dumps(prof, ensure_ascii=False, indent=2), encoding="utf-8")
        r2 = run_cli([PY, "-B", str(ROOT / "scripts/init_workspace.py"), "--dir", str(ws_custom), "--with-dashboard", "--set-default"], {"KAOYAN_PROFILE_POINTER": str(ptr)})
        assert r2.returncode == 0, r2.stderr
        assert not (ws_custom / "data" / "vocab").exists(), "Spurious default vocab dir created!"
        assert json.loads(prof_path.read_text(encoding="utf-8"))["defaults"]["review_intervals"] == [1, 3, 7, 14, 30]
        assert ptr.is_file()

        ws_empty = tmp / "ws_empty"
        ws_empty.mkdir()
        (ws_empty / "profile.json").write_text("{}", encoding="utf-8")
        r_emp = run_cli([PY, "-B", str(ROOT / "scripts/init_workspace.py"), "--dir", str(ws_empty)], {"KAOYAN_PROFILE_POINTER": str(ptr)})
        assert r_emp.returncode != 0

        r_nm = run_cli([PY, "-B", str(ROOT / "scripts/init_workspace.py"), "--dir", str(ws_custom), "--math-exam", "数学一"], {"KAOYAN_PROFILE_POINTER": str(ptr)})
        assert r_nm.returncode != 0


def test_profile_templates_review_intervals() -> None:
    templates = sorted((ROOT / "profiles").glob("*.json"))
    assert len(templates) == 4, templates
    for path in templates:
        assert json.loads(path.read_text(encoding="utf-8"))["defaults"].get("review_intervals") == [1, 3, 7, 14, 30], path.name


def test_sync_shared_check() -> None:
    r = run_cli([PY, "-B", str(ROOT / "scripts/sync_shared.py"), "--check"])
    assert r.returncode == 0, r.stderr + r.stdout


def test_standalone_skill_isolation() -> None:
    import shutil

    skills_dir = ROOT / "skills"
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ptr = tmp / "no-ptr.json"
        env = {"KAOYAN_PROFILE_POINTER": str(ptr)}

        checks: list[tuple[str, list[str], int]] = [
            ("kaoyan-math-review", ["scripts/local_store.py", "--help"], 0),
            ("kaoyan-vocab", ["scripts/review.py", "--help"], 0),
            ("kaoyan-reading", ["scripts/stats.py", "--help"], 0),
            ("kaoyan-writing", ["scripts/records.py", "--help"], 0),
            ("kaoyan-politics", ["scripts/politics.py", "--help"], 0),
            ("kaoyan-major-recite", ["scripts/review.py", "--help"], 0),
            ("kaoyan-weekly-review", ["scripts/weekly_review.py", "--help"], 0),
            ("kaoyan-dashboard", ["scripts/dashboard.py", "--help"], 0),
            ("kaoyan-hv-analysis", ["scripts/md_to_pdf.py", "--help"], 0),
            ("politics-examiner", ["scripts/summarize_questions.py", "--help"], 0),
            ("math-examiner", ["scripts/summarize_csv.py"], 2),
            ("kaoyan-politics-essay", ["scripts/lookup_template.py", "--list"], 2),
        ]
        for sname, rel_args, expected_rc in checks:
            isolated = tmp / f"iso-{sname}"
            shutil.copytree(skills_dir / sname, isolated)
            cmd = [PY, "-B", str(isolated / rel_args[0]), *rel_args[1:]]
            proc = run_cli(cmd, env)
            assert proc.returncode == expected_rc, (
                f"Standalone {sname} failed: expected rc={expected_rc}, got {proc.returncode}\n"
                f"stdout={proc.stdout}\nstderr={proc.stderr}"
            )


def main() -> int:
    test_shared_plumbing()
    test_frontmatter_parser()
    test_init_workspace_regressions()
    test_profile_templates_review_intervals()
    test_sync_shared_check()
    test_standalone_skill_isolation()
    print("PASS: repo tools (shared_plumbing, sync_shared, frontmatter, init_workspace, standalone-12-skills)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

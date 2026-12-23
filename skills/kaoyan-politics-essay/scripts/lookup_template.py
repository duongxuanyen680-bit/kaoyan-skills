#!/usr/bin/env python3
"""Fetch verbatim template blocks by code from the configured or built-in recitation handbook."""
import argparse
import json
import os
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1] if len(SKILL_ROOT.parents) >= 2 else SKILL_ROOT
REPO_PRESET = REPO_ROOT / "presets/politics/essay-2027/recitation-handbook.md"
LOCAL_PRESET = SKILL_ROOT / "references/recitation-handbook.md"
HEADER_RE = re.compile(r"^###\s+\[(3[4-8]-\d)\]\s+(.+)$")


PROFILE_STRUCTURE_KEYS = {
    "schema", "paths", "enabled_subjects", "exam_profile", "presets",
    "defaults", "weekly_review", "dashboard", "integrations",
}


def _validate_profile_obj(cfg: object, p: Path, *, explicit: bool) -> dict | None:
    if not isinstance(cfg, dict):
        if explicit:
            raise SystemExit(f"错误：显式指定的配置文件内容必须是 JSON 对象：{p}")
        return None
    if "schema" in cfg and cfg["schema"] not in (None, ""):
        if not (isinstance(cfg["schema"], str) and cfg["schema"].startswith("kaoyan-skills-profile")):
            if explicit:
                raise SystemExit(
                    f"错误：{p} 的 schema 为 {cfg['schema']!r}，属于其他工具产物而非工作区 profile.json；请改传工作区的 profile.json。"
                )
            return None
    is_profile = bool(set(cfg) & PROFILE_STRUCTURE_KEYS)
    if "profile_path" in cfg and not is_profile:
        if explicit:
            raise SystemExit(
                f"错误：{p} 是活动配置指针文件（仅含 profile_path），不是 profile.json。"
                f"请将 KAOYAN_PROFILE 指向 {cfg['profile_path']}，或改用 KAOYAN_PROFILE_POINTER。"
            )
        return None
    if not is_profile:
        if explicit:
            raise SystemExit(f"错误：显式指定的配置文件不是有效的 kaoyan-skills profile.json（缺少配置字段）：{p}")
        return None
    return cfg


def _load_profile_handbook() -> Path | None:
    explicit = (os.environ.get("KAOYAN_PROFILE") or "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise SystemExit(f"错误：显式指定的配置文件不存在：{p}")
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"错误：显式指定的配置文件无法解析：{p}（{exc}）") from exc
        cfg = _validate_profile_obj(raw, p, explicit=True)
        val = (cfg.get("presets") or {}).get("politics_essay")
        if val:
            target = Path(str(val)).expanduser()
            return target if target.is_absolute() else (p.resolve().parent / target).resolve()
        return None
    candidates = [Path.cwd() / "profile.json"]
    pointer_env = os.environ.get("KAOYAN_PROFILE_POINTER")
    pointer = Path(pointer_env).expanduser() if pointer_env else Path.home() / ".config/kaoyan-skills/active-profile.json"
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("profile_path"):
                candidates.append(Path(data["profile_path"]).expanduser())
        except (OSError, json.JSONDecodeError):
            pass
    for p in candidates:
        if not p.is_file():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        cfg = _validate_profile_obj(raw, p, explicit=False)
        val = (cfg.get("presets") or {}).get("politics_essay") if cfg is not None else None
        if val:
            target = Path(str(val)).expanduser()
            return target if target.is_absolute() else (p.resolve().parent / target).resolve()
    return None


def resolve_default_handbook() -> Path | None:
    if (os.environ.get("KAOYAN_PROFILE") or "").strip():
        _load_profile_handbook()
    env_path = os.environ.get("KAOYAN_POLITICS_ESSAY_HANDBOOK")
    if env_path:
        return Path(env_path).expanduser()
    prof_path = _load_profile_handbook()
    if prof_path:
        return prof_path
    if REPO_PRESET.is_file():
        return REPO_PRESET
    if LOCAL_PRESET.is_file():
        return LOCAL_PRESET
    return None


def parse_handbook(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks: dict[str, list[str]] = {}
    current_code = None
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
    parser.add_argument("--handbook", default=None, help="Path to recitation handbook Markdown")
    parser.add_argument("--codes", nargs="*", default=[], help="Template codes such as 34-4 37-5")
    parser.add_argument("--list", action="store_true", help="List all available template codes")
    args = parser.parse_args()

    handbook = Path(args.handbook).expanduser() if args.handbook else resolve_default_handbook()
    if handbook is None or not handbook.is_file():
        print(
            "ERROR: 未找到分析题模板手册。请传入 --handbook <路径>、设置 KAOYAN_POLITICS_ESSAY_HANDBOOK、"
            "在 profile.json 配置 presets.politics_essay，或放入 presets/politics/essay-2027/recitation-handbook.md。",
            file=sys.stderr,
        )
        return 2

    blocks = parse_handbook(handbook)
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

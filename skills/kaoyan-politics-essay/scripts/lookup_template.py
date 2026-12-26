#!/usr/bin/env python3
"""Fetch verbatim template blocks by code from the configured or built-in recitation handbook."""
from __future__ import annotations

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
HEADER_RE = re.compile(r"^###\s+\[(3[4-8]-\d+)\]\s+(.+)$")


# >>> SHARED: profile_validation >>>
PROFILE_STRUCTURE_KEYS = {
    "schema", "paths", "enabled_subjects", "exam_profile", "presets",
    "defaults", "weekly_review", "dashboard", "integrations",
}
_PROFILE_DICT_KEYS = (
    "paths", "presets", "exam_profile", "defaults",
    "weekly_review", "dashboard", "integrations",
)


def _validate_profile_obj(
    cfg: object,
    p: Path,
    *,
    explicit: bool,
    error_cls: type[BaseException] = SystemExit,
) -> dict | None:
    if not isinstance(cfg, dict):
        if explicit:
            raise error_cls(f"错误：显式指定的配置文件内容必须是 JSON 对象：{p}")
        return None
    if "schema" in cfg and cfg["schema"] not in (None, ""):
        if not (isinstance(cfg["schema"], str) and cfg["schema"].startswith("kaoyan-skills-profile")):
            if explicit:
                raise error_cls(
                    f"错误：{p} 的 schema 为 {cfg['schema']!r}，属于其他工具产物而非工作区 profile.json；请改传工作区的 profile.json。"
                )
            return None
    is_profile = bool(set(cfg) & PROFILE_STRUCTURE_KEYS)
    if "profile_path" in cfg and not is_profile:
        if explicit:
            raise error_cls(
                f"错误：{p} 是活动配置指针文件（仅含 profile_path），不是 profile.json。"
                f"请将 KAOYAN_PROFILE 指向 {cfg['profile_path']}，或改用 KAOYAN_PROFILE_POINTER。"
            )
        return None
    if not is_profile:
        if explicit:
            raise error_cls(f"错误：显式指定的配置文件不是有效的 kaoyan-skills profile.json（缺少配置字段）：{p}")
        return None
    for k in _PROFILE_DICT_KEYS:
        val = cfg.get(k)
        if val is not None and not isinstance(val, dict):
            if explicit:
                raise error_cls(f"错误：配置文件 {p} 的 {k} 字段必须是 JSON 对象，当前为 {type(val).__name__}")
            return None
    es = cfg.get("enabled_subjects")
    if es is not None and not isinstance(es, list):
        if explicit:
            raise error_cls(f"错误：配置文件 {p} 的 enabled_subjects 字段必须是列表，当前为 {type(es).__name__}")
        return None
    return cfg
# <<< SHARED: profile_validation <<<


# >>> SHARED: profile_discovery >>>
def _default_pointer_path() -> Path:
    pointer_env = (os.environ.get("KAOYAN_PROFILE_POINTER") or "").strip()
    return (
        Path(pointer_env).expanduser()
        if pointer_env
        else Path.home() / ".config/kaoyan-skills/active-profile.json"
    )


def _load_profile_with_origin(
    explicit_path: str | None = None,
    *,
    strict_explicit: bool = True,
    error_cls: type[BaseException] = SystemExit,
) -> tuple[dict | None, Path | None, str]:
    cli_raw = (explicit_path or "").strip() if explicit_path is not None else ""
    env_raw = (os.environ.get("KAOYAN_PROFILE") or "").strip()
    target_raw = cli_raw or env_raw
    if target_raw:
        origin = "cli" if cli_raw else "env"
        label = "命令行 --config" if cli_raw else "环境变量 KAOYAN_PROFILE"
        p = Path(target_raw).expanduser()
        if not p.is_file():
            if strict_explicit:
                raise error_cls(f"错误：显式指定的配置文件不存在：{p}")
            return None, None, "none"
        try:
            cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            if strict_explicit:
                raise error_cls(f"错误：{label}无法解析：{p}（{exc}）") from exc
            return None, None, "none"
        valid = _validate_profile_obj(cfg, p, explicit=strict_explicit, error_cls=error_cls)
        if valid is None:
            return None, None, "none"
        return valid, p.resolve(), origin

    candidates: list[tuple[Path, str]] = [(Path.cwd() / "profile.json", "cwd")]
    pointer = _default_pointer_path()
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict) and data.get("profile_path"):
                candidates.append((Path(str(data["profile_path"])).expanduser(), "pointer"))
        except (OSError, json.JSONDecodeError):
            pass

    seen: set[Path] = set()
    for p, origin in candidates:
        if not p.is_file():
            continue
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        try:
            raw = json.loads(rp.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        valid = _validate_profile_obj(raw, rp, explicit=False, error_cls=error_cls)
        if valid is not None:
            return valid, rp, origin
    return None, None, "none"


def _load_active_profile(
    *,
    strict_explicit: bool = True,
    error_cls: type[BaseException] = SystemExit,
) -> tuple[dict, Path] | None:
    cfg, path, _ = _load_profile_with_origin(
        None,
        strict_explicit=strict_explicit,
        error_cls=error_cls,
    )
    if cfg is None or path is None:
        return None
    return cfg, path
# <<< SHARED: profile_discovery <<<


def _load_profile_handbook() -> Path | None:
    loaded = _load_active_profile()
    if not loaded:
        return None
    cfg, prof_path = loaded
    val = (cfg.get("presets") or {}).get("politics_essay")
    if not val:
        return None
    target = Path(str(val)).expanduser()
    return target if target.is_absolute() else (prof_path.parent / target).resolve()


def resolve_default_handbook() -> Path | None:
    explicit_prof = bool((os.environ.get("KAOYAN_PROFILE") or "").strip())
    explicit_hb = _load_profile_handbook() if explicit_prof else None
    env_path = os.environ.get("KAOYAN_POLITICS_ESSAY_HANDBOOK")
    if env_path:
        return Path(env_path).expanduser()
    prof_path = explicit_hb if explicit_prof else _load_profile_handbook()
    if prof_path:
        return prof_path
    if REPO_PRESET.is_file():
        return REPO_PRESET
    if LOCAL_PRESET.is_file():
        return LOCAL_PRESET
    return None


def parse_handbook(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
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


def _code_sort_key(code: str) -> tuple[int, int]:
    a, b = code.split("-", 1)
    return int(a), int(b)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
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

    try:
        blocks = parse_handbook(handbook)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: 无法读取模板手册 {handbook}：{exc}", file=sys.stderr)
        return 2
    if args.list:
        for code in sorted(blocks, key=_code_sort_key):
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

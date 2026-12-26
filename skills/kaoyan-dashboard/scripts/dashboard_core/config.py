"""Profile discovery and strictly scoped read-only configuration resolution."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ALL_SUBJECTS = ("math", "vocab", "reading", "writing", "politics", "major")
# >>> SHARED: exam_aliases >>>
MATH_EXAM_ALIASES = {"数一": "数学一", "数二": "数学二", "数三": "数学三"}
EN_EXAM_ALIASES = {
    "en1": "en1", "英语一": "en1", "英一": "en1", "201": "en1",
    "en2": "en2", "英语二": "en2", "英二": "en2", "204": "en2",
}
MATH_MODULE_ALIASES = {
    "高数": "高等数学",
    "微积分": "高等数学",
    "高等数学": "高等数学",
    "线代": "线性代数",
    "线性代数": "线性代数",
    "概率": "概率论与数理统计",
    "概率论": "概率论与数理统计",
    "概率统计": "概率论与数理统计",
    "概率论与数理统计": "概率论与数理统计",
}


def _canon_math_exam(raw: str) -> str:
    val = (raw or "").strip()
    return MATH_EXAM_ALIASES.get(val, val)


def _canon_en_exam(raw: str) -> str:
    val = (raw or "").strip()
    return EN_EXAM_ALIASES.get(val) or EN_EXAM_ALIASES.get(val.lower()) or val


def _canon_math_module(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return "其他数学"
    if val in MATH_MODULE_ALIASES:
        return MATH_MODULE_ALIASES[val]
    if "概率" in val or "统计" in val:
        return "概率论与数理统计"
    if "线" in val:
        return "线性代数"
    if "高" in val or "微积分" in val:
        return "高等数学"
    return val
# <<< SHARED: exam_aliases <<<
INTEGRATION_NAMES = ("notion", "obsidian", "anki")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ENV_OVERRIDES: dict[str, tuple[str, ...]] = {
    "math": ("KAOYAN_MATH_DATA_DIR",),
    "vocab": ("KAOYAN_VOCAB_DATA_DIR",),
    "reading": ("KAOYAN_READING_DATA_DIR",),
    "writing": ("KAOYAN_WRITING_DATA_DIR", "WRITING_DATA_DIR"),
    "politics": ("KAOYAN_POLITICS_DATA_DIR",),
    "major": ("KAOYAN_MAJOR_DATA_DIR",),
}

PATH_KEYS: dict[str, str] = {
    "math": "math_dir",
    "vocab": "vocab_dir",
    "reading": "reading_dir",
    "writing": "writing_dir",
    "politics": "politics_dir",
    "major": "major_store",
}


class ConfigError(ValueError):
    """Raised when explicit configuration is missing, unreadable, or invalid."""


def clean(val: Any) -> str:
    return "" if val is None else str(val).strip()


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


# >>> SHARED: resolve_tz >>>
_FIXED_TZ_OFFSETS: dict[str, int] = {
    "UTC": 0,
    "GMT": 0,
    "Etc/UTC": 0,
    "Etc/GMT": 0,
    "Asia/Shanghai": 8,
    "Asia/Chongqing": 8,
    "Asia/Hong_Kong": 8,
    "Asia/Taipei": 8,
    "Asia/Singapore": 8,
    "Asia/Macau": 8,
    "Asia/Tokyo": 9,
    "Asia/Seoul": 9,
    "CST": 8,
    "Pacific/Kiritimati": 14,
}


def _resolve_tz(tz_name: str):
    tz_clean = (tz_name or "").strip()
    if not tz_clean:
        return None
    try:
        return ZoneInfo(tz_clean)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        pass
    if tz_clean in _FIXED_TZ_OFFSETS:
        return timezone(timedelta(hours=_FIXED_TZ_OFFSETS[tz_clean]))
    m = re.fullmatch(r"Etc/GMT([+-])(\d{1,2})", tz_clean)
    if m:
        sign = -1 if m.group(1) == "+" else 1
        hours = int(m.group(2))
        if hours < 24:
            return timezone(timedelta(hours=sign * hours))
        return None
    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", tz_clean, re.I)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        mins = int(m.group(3) or "0")
        total_min = hours * 60 + mins
        if mins < 60 and total_min < 24 * 60:
            return timezone(timedelta(minutes=sign * total_min))
        return None
    return None
# <<< SHARED: resolve_tz <<<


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


def load_profile(explicit: str | None) -> tuple[dict[str, Any], Path, str]:
    """Resolve active profile.json following kaoyan-skills strict precedence."""
    cfg, path, origin = _load_profile_with_origin(explicit, error_cls=ConfigError)
    if cfg is None or path is None:
        raise ConfigError(
            "未找到可用的 profile.json。请传入 --config <路径>、设置 KAOYAN_PROFILE，"
            "或先运行 python -B scripts/init_workspace.py --dir <工作区> --with-dashboard --set-default。"
        )
    return cfg, path, origin


def resolve_as_of(now_arg: str | None, tz_name: str) -> tuple[date, str]:
    """Resolve local benchmark date using profile timezone or explicit --now."""
    if now_arg is not None:
        raw = str(now_arg).strip()
        if not _ISO_DATE_RE.fullmatch(raw):
            raise ConfigError(f"无效的 --now 日期：{now_arg!r}（应为严格 YYYY-MM-DD）")
        try:
            d = date.fromisoformat(raw)
        except ValueError as exc:
            raise ConfigError(f"无效的 --now 日期：{now_arg!r}（应为 YYYY-MM-DD）") from exc
        return d, d.isoformat()
    tz = _resolve_tz(tz_name)
    if tz is None:
        raise ConfigError(
            f"无法解析时区 {tz_name!r}，请显式传入 --now YYYY-MM-DD。"
        )
    now_dt = datetime.now(timezone.utc).astimezone(tz)
    return now_dt.date(), now_dt.strftime("%Y-%m-%d %H:%M")


def _resolve_rel(raw: str | None, base_dir: Path) -> Path | None:
    if not raw or not str(raw).strip():
        return None
    p = Path(str(raw).strip()).expanduser()
    return p.resolve() if p.is_absolute() else (base_dir / p).resolve()


def _parse_exam_date(raw: Any) -> str | None:
    txt = clean(raw)
    if not txt or not _ISO_DATE_RE.fullmatch(txt):
        return None
    try:
        return date.fromisoformat(txt).isoformat()
    except ValueError:
        return None


def _normalize_integrations(raw_cfg: Any, enabled_set: set[str]) -> list[dict[str, Any]]:
    raw = raw_cfg if isinstance(raw_cfg, dict) else {}
    items: list[dict[str, Any]] = []
    for name in INTEGRATION_NAMES:
        entry = raw.get(name) if isinstance(raw.get(name), dict) else {}
        enabled = bool(entry.get("enabled", False))
        mode = clean(entry.get("mode")) or ("mirror" if name == "notion" else "export")
        raw_subjs = entry.get("subjects")
        subjs = (
            [str(s).strip() for s in raw_subjs if str(s).strip() in enabled_set]
            if isinstance(raw_subjs, list)
            else []
        )
        has_target = bool(clean(entry.get("target_ref")))
        items.append(
            {
                "name": name,
                "enabled": enabled,
                "mode": mode,
                "subjects": subjs,
                "has_target_ref": has_target,
                "has_credential_ref": bool(clean(entry.get("credential_ref"))),
                "status": ("configured" if (enabled and has_target) else ("pending_target" if enabled else "disabled")),
            }
        )
    return items


def _normalize_resources(raw_res: Any, base_dir: Path, enabled_set: set[str]) -> list[dict[str, Any]]:
    if not isinstance(raw_res, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_res):
        if not isinstance(item, dict):
            continue
        label = clean(item.get("label"))
        rel_path = clean(item.get("path"))
        subject = clean(item.get("subject")) or "general"
        if subject != "general" and subject not in enabled_set:
            continue
        if not label or not rel_path:
            continue
        # Only allow workspace-relative paths inside resources to prevent leakage/traversal.
        cand = Path(rel_path)
        if cand.is_absolute() or ".." in cand.parts:
            continue
        resolved = (base_dir / cand).resolve()
        if not resolved.is_relative_to(base_dir.resolve()):
            continue
        out.append(
            {
                "id": f"res-{idx}",
                "label": label,
                "kind": clean(item.get("kind")) or "file",
                "subject": subject,
                "rel_path": cand.as_posix(),
                "exists": resolved.exists(),
            }
        )
    return out


def resolve_config(
    *,
    config_path: str | None = None,
    output_override: str | None = None,
    now_arg: str | None = None,
) -> dict[str, Any]:
    raw_cfg, prof_path, origin = load_profile(config_path)
    base_dir = prof_path.parent
    tz_name = clean(raw_cfg.get("timezone")) or "Asia/Shanghai"
    as_of_date, built_at = resolve_as_of(now_arg, tz_name)

    if "enabled_subjects" in raw_cfg and isinstance(raw_cfg["enabled_subjects"], list):
        enabled_subjects = [s for s in dict.fromkeys(str(x).strip() for x in raw_cfg["enabled_subjects"]) if s in ALL_SUBJECTS]
    else:
        enabled_subjects = list(ALL_SUBJECTS)
    enabled_set = set(enabled_subjects)

    raw_paths = raw_cfg.get("paths") if isinstance(raw_cfg.get("paths"), dict) else {}
    stores: dict[str, Path | None] = {}
    path_origins: dict[str, str] = {}
    for subj in ALL_SUBJECTS:
        if subj not in enabled_set:
            # Disabled subjects are never resolved or opened, even when paths remain in profile.json.
            stores[subj] = None
            path_origins[subj] = "disabled"
            continue
        env_hit = None
        for ek in ENV_OVERRIDES[subj]:
            val = (os.environ.get(ek) or "").strip()
            if val:
                env_hit = Path(val).expanduser().resolve()
                path_origins[subj] = f"env:{ek}"
                break
        if env_hit is not None:
            target = env_hit
        else:
            target = _resolve_rel(raw_paths.get(PATH_KEYS[subj]), base_dir)
            path_origins[subj] = "profile" if target is not None else "missing"
        if subj == "major" and target is not None and target.is_dir():
            target = target / "recite-store.json"
        stores[subj] = target

    weekly_out = _resolve_rel(raw_paths.get("weekly_output_dir"), base_dir) or (base_dir / "weekly-reviews").resolve()
    weekly_cfg = raw_cfg.get("weekly_review") if isinstance(raw_cfg.get("weekly_review"), dict) else {}
    cooldown_days = weekly_cfg.get("cooldown_days", 14)
    try:
        cooldown_days = max(0, int(cooldown_days))
    except (TypeError, ValueError):
        cooldown_days = 14
    if isinstance(weekly_cfg.get("enabled_modules"), list):
        weekly_enabled = [str(s).strip() for s in weekly_cfg["enabled_modules"] if str(s).strip() in ALL_SUBJECTS]
    else:
        weekly_enabled = [s for s in enabled_subjects if s != "writing"]
    weekly_conflicts = [s for s in weekly_enabled if s != "writing" and s not in enabled_set]

    ep_raw = raw_cfg.get("exam_profile") if isinstance(raw_cfg.get("exam_profile"), dict) else {}
    raw_math = clean(ep_raw.get("math"))
    raw_en = clean(ep_raw.get("english"))
    exam_profile = {
        "math": MATH_EXAM_ALIASES.get(raw_math, raw_math) if ("math" in enabled_set and raw_math) else None,
        "english": EN_EXAM_ALIASES.get(raw_en, raw_en) if (raw_en and ({"vocab", "reading", "writing"} & enabled_set)) else None,
        "major_name": clean(ep_raw.get("major_name")) if "major" in enabled_set else "",
        "school": clean(ep_raw.get("school")) if "major" in enabled_set else "",
        "target_year": ep_raw.get("target_year"),
        "exam_date": _parse_exam_date(ep_raw.get("exam_date")),
    }

    dash_raw = raw_cfg.get("dashboard") if isinstance(raw_cfg.get("dashboard"), dict) else {}
    cli_out = clean(output_override)
    out_raw = cli_out or clean(dash_raw.get("output")) or "./views/dashboard.html"
    output_path = Path(out_raw).expanduser()
    if not output_path.is_absolute():
        output_path = (base_dir / output_path).resolve()
    else:
        output_path = output_path.resolve()
    if not cli_out and not output_path.is_relative_to(base_dir.resolve()):
        raise ConfigError(
            f"错误：profile.json 中的 dashboard.output 必须位于工作区目录内：{out_raw!r} -> {output_path}"
        )

    saved_views = dash_raw.get("views") if isinstance(dash_raw.get("views"), list) else []
    safe_views = [
        v for v in saved_views
        if isinstance(v, dict) and clean(v.get("label")) and clean(v.get("subject")) in (*enabled_subjects, "weekly")
    ]
    integrations_digest = hashlib.sha256(
        json.dumps(raw_cfg.get("integrations") or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return {
        "profile_path": prof_path,
        "profile_origin": origin,
        "workspace_dir": base_dir.resolve(),
        "workspace_name": clean(dash_raw.get("title")) or base_dir.name or "我的考研学习库",
        "timezone": tz_name,
        "as_of": as_of_date,
        "as_of_str": as_of_date.isoformat(),
        "built_at": built_at,
        "enabled_subjects": enabled_subjects,
        "stores": stores,
        "path_origins": path_origins,
        "weekly_output_dir": weekly_out,
        "weekly_enabled_modules": weekly_enabled,
        "weekly_conflicts": weekly_conflicts,
        "cooldown_days": cooldown_days,
        "filter_current_exam": bool(weekly_cfg.get("filter_current_exam", False)),
        "exam_profile": exam_profile,
        "dashboard": {
            "mode": clean(dash_raw.get("mode")) if clean(dash_raw.get("mode")) in {"static", "serve"} else "static",
            "refresh": clean(dash_raw.get("refresh")) or "manual",
            "output": output_path,
            "resources": _normalize_resources(dash_raw.get("resources"), base_dir, enabled_set),
            "views": safe_views,
        },
        "integrations": _normalize_integrations(raw_cfg.get("integrations"), enabled_set),
        "raw_hash_subset": {
            "profile_origin": origin,
            "enabled_subjects": enabled_subjects,
            "exam_profile": exam_profile,
            "timezone": tz_name,
            "weekly_review": {
                "enabled_modules": weekly_enabled,
                "cooldown_days": cooldown_days,
                "filter_current_exam": bool(weekly_cfg.get("filter_current_exam", False)),
            },
            "dashboard": {
                "title": clean(dash_raw.get("title")),
                "workspace_name": clean(dash_raw.get("title")) or base_dir.name or "我的考研学习库",
                "mode": clean(dash_raw.get("mode")) or "static",
                "refresh": clean(dash_raw.get("refresh")) or "manual",
                "resources": dash_raw.get("resources") or [],
                "views": safe_views,
            },
            "integrations_digest": integrations_digest,
        },
    }

"""Configuration, starter presets, and profile-scoped secret resolution for hermes-pulse.

Credentials NEVER come from reading .env or auth.json files directly (Hermes Catalog Rule 11).
Secrets are read via `agent.secret_scope.get_secret(name)` when running inside Hermes,
falling back to `os.environ.get(name)` only in standalone tests/CLI.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Optional

from .storage import PLUGIN_ID, get_data_dir

CONFIG_FILENAME = "pulse_config.json"

PRESETS: dict[str, dict[str, Any]] = {
    "oss_project": {
        "description": "Open-source project / developer tool (GitHub issues & releases + Reddit + Hacker News + YouTube + optional X).",
        "areas": [
            "install", "docs", "performance", "reliability", "ux",
            "integrations", "security", "pricing", "community", "general",
        ],
        "sources_enabled": {
            "github": True,
            "reddit": True,
            "hackernews": True,
            "youtube": True,
            "x": False,
        },
    },
    "product_brand": {
        "description": "Company, SaaS product, or consumer brand watch (Reddit + Hacker News + YouTube + optional X + optional GitHub).",
        "areas": [
            "onboarding", "features", "reliability", "pricing", "support",
            "competitors", "trust", "integrations", "praise", "general",
        ],
        "sources_enabled": {
            "github": False,
            "reddit": True,
            "hackernews": True,
            "youtube": True,
            "x": False,
        },
    },
    "topic_radar": {
        "description": "Industry trend, technology, or research topic monitor (Reddit + Hacker News + YouTube + optional X).",
        "areas": [
            "releases", "benchmarks", "tooling", "hardware", "adoption",
            "risks", "pricing", "tutorials", "debate", "general",
        ],
        "sources_enabled": {
            "github": False,
            "reddit": True,
            "hackernews": True,
            "youtube": True,
            "x": False,
        },
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "project": {
        "name": "",
        "description": "",
        "preset": "oss_project",
        "competitors": [],
    },
    "sources": {
        "github": {
            "enabled": True,
            "repos": [],
            "include_prs": False,
            "max_issue_pages": 10,
            "max_comment_pages": 12,
        },
        "reddit": {
            "enabled": True,
            "home_subreddits": [],
            "watched_subreddits": [],
            "keywords": [],
            "max_home_post_pages": 6,
            "max_home_comment_pages": 10,
            "max_other_pages": 4,
            "include_comments": True,
        },
        "hackernews": {
            "enabled": True,
            "queries": [],
            "include_comments": True,
            "max_pages": 4,
        },
        "youtube": {
            "enabled": True,
            "queries": [],
            "required_terms": [],
            "exclude_terms": [],
            "context_terms": [],
            "max_videos_per_query": 15,
            "max_comment_pages": 2,
        },
        "x": {
            "enabled": False,
            "query": "",
            "max_posts_per_run": 100,
            "monthly_budget_usd": 10.0,
            "expand_users": False,
        },
    },
    "filters": {
        "bot_handles": [],
        "internal_handles": [],
    },
    "labelling": {
        "enabled": True,
        "batch_size": 10,
        "max_records_per_sync": 200,
        "codebook_version": "v1",
        "min_emerging_users": 3,
    },
    "default_sync_days": 14,
}


def resolve_secret(name: str) -> str:
    """Resolve a profile-scoped secret via Hermes's secret_scope (never reads .env files)."""
    try:
        from agent.secret_scope import get_secret

        val = get_secret(name)
        if val:
            return str(val).strip()
        return ""
    except Exception:
        return os.environ.get(name, "").strip()


def _load_hermes_plugin_settings() -> dict[str, Any]:
    """Read plugins.entries.hermes-pulse.settings via Hermes's read-only config loader."""
    try:
        from hermes_cli.config import load_config_readonly

        cfg = load_config_readonly() or {}
        entries = (cfg.get("plugins") or {}).get("entries") or {}
        entry = entries.get(PLUGIN_ID) or {}
        settings = entry.get("settings") or {}
        return settings if isinstance(settings, dict) else {}
    except Exception:
        return {}


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def config_path(data_dir: Optional[Path] = None) -> Path:
    return get_data_dir(data_dir) / CONFIG_FILENAME


def load_pulse_config(data_dir: Optional[Path] = None) -> dict[str, Any]:
    """Load effective configuration: defaults + Hermes plugin settings + data-dir pulse_config.json."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)

    # Apply Hermes plugin settings (from config_schema / Desktop Settings form / `hermes plugins config`).
    h_settings = _load_hermes_plugin_settings()
    if h_settings.get("project_name"):
        cfg["project"]["name"] = str(h_settings["project_name"]).strip()
    if h_settings.get("preset") in PRESETS:
        cfg["project"]["preset"] = str(h_settings["preset"])
    if h_settings.get("x_monthly_budget_usd") is not None:
        try:
            cfg["sources"]["x"]["monthly_budget_usd"] = float(h_settings["x_monthly_budget_usd"])
        except (TypeError, ValueError):
            pass
    if h_settings.get("x_max_posts_per_run") is not None:
        try:
            cfg["sources"]["x"]["max_posts_per_run"] = int(h_settings["x_max_posts_per_run"])
        except (TypeError, ValueError):
            pass
    if h_settings.get("default_sync_days") is not None:
        try:
            cfg["default_sync_days"] = max(1, int(h_settings["default_sync_days"]))
        except (TypeError, ValueError):
            pass
    if h_settings.get("label_batch_size") is not None:
        try:
            cfg["labelling"]["batch_size"] = max(1, min(25, int(h_settings["label_batch_size"])))
        except (TypeError, ValueError):
            pass

    p = config_path(data_dir)
    if p.exists():
        try:
            disk = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(disk, dict):
                cfg = _deep_merge(cfg, disk)
        except Exception:
            pass

    return cfg


def save_pulse_config(cfg: dict[str, Any], data_dir: Optional[Path] = None) -> Path:
    p = config_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def source_readiness(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Return human-readable readiness status for every connector (never exposes raw secrets)."""
    gh_token = bool(resolve_secret("GITHUB_TOKEN"))
    yt_key = bool(resolve_secret("YOUTUBE_API_KEY"))
    x_token = bool(resolve_secret("X_BEARER_TOKEN"))

    s = cfg.get("sources") or {}
    gh = s.get("github") or {}
    rd = s.get("reddit") or {}
    hn = s.get("hackernews") or {}
    yt = s.get("youtube") or {}
    x = s.get("x") or {}

    return [
        {
            "source": "reddit",
            "tier": "free-no-key",
            "cost": "$0 (Arctic Shift)",
            "enabled": bool(rd.get("enabled", True)),
            "configured": bool(rd.get("home_subreddits") or (rd.get("watched_subreddits") and rd.get("keywords"))),
            "key_env": None,
            "key_present": True,
            "detail": f"{len(rd.get('home_subreddits') or [])} home subs, {len(rd.get('watched_subreddits') or [])} watched subs",
        },
        {
            "source": "hackernews",
            "tier": "free-no-key",
            "cost": "$0 (Algolia HN)",
            "enabled": bool(hn.get("enabled", True)),
            "configured": bool(hn.get("queries")),
            "key_env": None,
            "key_present": True,
            "detail": f"{len(hn.get('queries') or [])} queries",
        },
        {
            "source": "github",
            "tier": "free-key-optional",
            "cost": "$0 (REST public / GraphQL with GITHUB_TOKEN)",
            "enabled": bool(gh.get("enabled", True)),
            "configured": bool(gh.get("repos")),
            "key_env": "GITHUB_TOKEN",
            "key_present": gh_token,
            "detail": f"{len(gh.get('repos') or [])} repos ({'GraphQL' if gh_token else 'public REST'})",
        },
        {
            "source": "youtube",
            "tier": "free-key",
            "cost": "$0 (10k free units/day)",
            "enabled": bool(yt.get("enabled", True)),
            "configured": bool(yt.get("queries")) and yt_key,
            "key_env": "YOUTUBE_API_KEY",
            "key_present": yt_key,
            "detail": f"{len(yt.get('queries') or [])} queries" + ("" if yt_key else " (set YOUTUBE_API_KEY)"),
        },
        {
            "source": "x",
            "tier": "paid-optional",
            "cost": "$0.005/tweet (official API v2, cap enforced)",
            "enabled": bool(x.get("enabled", False)),
            "configured": bool(x.get("query")) and x_token,
            "key_env": "X_BEARER_TOKEN",
            "key_present": x_token,
            "detail": f"cap ${float(x.get('monthly_budget_usd', 10.0)):.2f}/30d" + ("" if x_token else " (optional BYO key)"),
        },
    ]

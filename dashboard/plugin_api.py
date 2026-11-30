"""FastAPI backend routes for the hermes-pulse Web Dashboard tab.

Mounted at `/api/plugins/hermes-pulse/`.
All SQLite read routes use plain `def` handlers so FastAPI runs them in a worker
thread and never blocks the gateway event loop. Sync runs in a background thread.
"""
from __future__ import annotations

import contextvars
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

_PLUGIN_ROOT = Path(__file__).resolve().parent.parent
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

from pulse_core import storage
from pulse_core.config import PRESETS, load_pulse_config, save_pulse_config, source_readiness
from pulse_core.connectors.github import is_valid_github_repo
from pulse_core.query import (
    db_overview,
    list_releases,
    release_impact,
    search_records,
    top_themes,
    top_threads,
    verbatim_quotes,
)
from pulse_core.sync import run_sync
from pulse_core.taxonomy import load_taxonomy, save_taxonomy

router = APIRouter()

_SYNC_LOCK = threading.Lock()
_SYNC_STATES: dict[str, dict[str, Any]] = {}


def _default_sync_state() -> dict[str, Any]:
    return {
        "running": False,
        "started_at": None,
        "finished_at": None,
        "last_result": None,
        "last_error": None,
    }


def _profile_sync_key() -> str:
    return str(storage.get_data_dir())


def _get_sync_state_locked(profile_key: str) -> dict[str, Any]:
    state = _SYNC_STATES.get(profile_key)
    if state is None:
        state = _default_sync_state()
        _SYNC_STATES[profile_key] = state
    return state


def _background_sync(
    profile_key: str,
    sources: Optional[list[str]],
    days: Optional[int],
    label: bool,
) -> None:
    try:
        res = run_sync(sources=sources, days=days, label=label)
        with _SYNC_LOCK:
            state = _get_sync_state_locked(profile_key)
            state["running"] = False
            state["finished_at"] = time.time()
            state["last_result"] = res
            state["last_error"] = None
    except Exception as exc:
        with _SYNC_LOCK:
            state = _get_sync_state_locked(profile_key)
            state["running"] = False
            state["finished_at"] = time.time()
            state["last_error"] = str(exc)


@router.get("/overview")
def get_overview(since: Optional[str] = None, until: Optional[str] = None) -> dict[str, Any]:
    profile_key = _profile_sync_key()
    data = db_overview(since=since, until=until)
    with _SYNC_LOCK:
        data["sync_state"] = dict(_get_sync_state_locked(profile_key))
    return data


@router.get("/themes")
def get_themes(
    group_by: str = "canonical_theme",
    source: Optional[str] = None,
    area: Optional[str] = None,
    kind: Optional[str] = None,
    sentiment: Optional[str] = None,
    canonical_theme: Optional[str] = None,
    theme_tier: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    first_hand_only: bool = True,
    limit: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    return top_themes(
        group_by=group_by,
        source=source,
        area=area,
        kind=kind,
        sentiment=sentiment,
        canonical_theme=canonical_theme,
        theme_tier=theme_tier,
        since=since,
        until=until,
        first_hand_only=first_hand_only,
        limit=limit,
    )


@router.get("/search")
def get_search(
    q: str = Query(..., min_length=1),
    source: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    limit: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    return search_records(q, source=source, since=since, until=until, limit=limit)


@router.get("/quotes")
def get_quotes(
    q: Optional[str] = None,
    canonical_theme: Optional[str] = None,
    source: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    limit: int = Query(15, ge=1, le=50),
) -> dict[str, Any]:
    if not q and not canonical_theme:
        raise HTTPException(status_code=400, detail="provide q or canonical_theme")
    items = verbatim_quotes(
        query=q,
        canonical_theme=canonical_theme,
        source=source,
        since=since,
        until=until,
        limit=limit,
    )
    return {"quotes": items, "count": len(items)}


@router.get("/threads")
def get_threads(
    source: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    limit: int = Query(25, ge=1, le=100),
) -> dict[str, Any]:
    items = top_threads(source=source, since=since, until=until, limit=limit)
    return {"threads": items, "count": len(items)}


@router.get("/releases")
def get_releases(limit: int = Query(30, ge=1, le=100)) -> dict[str, Any]:
    items = list_releases(limit=limit)
    return {"releases": items, "count": len(items)}


@router.get("/release-impact")
def get_release_impact(
    q: str = Query(..., min_length=1),
    target: str = Query(..., min_length=1),
    days_before: int = Query(14, ge=1, le=90),
    days_after: int = Query(14, ge=1, le=90),
    source: Optional[str] = None,
) -> dict[str, Any]:
    return release_impact(q, target, days_before=days_before, days_after=days_after, source=source)


@router.get("/config")
def get_config() -> dict[str, Any]:
    cfg = load_pulse_config()
    preset = (cfg.get("project") or {}).get("preset") or "oss_project"
    return {
        "config": cfg,
        "sources_readiness": source_readiness(cfg),
        "presets": {k: v["description"] for k, v in PRESETS.items()},
        "taxonomy": load_taxonomy(preset),
    }


@router.post("/config")
def post_config(body: dict[str, Any]) -> dict[str, Any]:
    cfg = load_pulse_config()
    if isinstance(body.get("project"), dict):
        p = body["project"]
        if "name" in p:
            cfg["project"]["name"] = str(p["name"]).strip()
        if "description" in p:
            cfg["project"]["description"] = str(p["description"]).strip()
        if p.get("preset") in PRESETS:
            cfg["project"]["preset"] = str(p["preset"])
        if isinstance(p.get("competitors"), list):
            cfg["project"]["competitors"] = [str(c).strip() for c in p["competitors"] if str(c).strip()]

    if isinstance(body.get("sources"), dict):
        src = body["sources"]
        if isinstance(src.get("github"), dict):
            g = src["github"]
            if "enabled" in g:
                cfg["sources"]["github"]["enabled"] = bool(g["enabled"])
            if isinstance(g.get("repos"), list):
                cfg["sources"]["github"]["repos"] = [str(r).strip() for r in g["repos"] if is_valid_github_repo(r)]
        if isinstance(src.get("reddit"), dict):
            r = src["reddit"]
            if "enabled" in r:
                cfg["sources"]["reddit"]["enabled"] = bool(r["enabled"])
            for key in ("home_subreddits", "watched_subreddits", "keywords"):
                if isinstance(r.get(key), list):
                    cfg["sources"]["reddit"][key] = [str(x).strip().removeprefix("r/") for x in r[key] if str(x).strip()]
        if isinstance(src.get("hackernews"), dict):
            h = src["hackernews"]
            if "enabled" in h:
                cfg["sources"]["hackernews"]["enabled"] = bool(h["enabled"])
            if isinstance(h.get("queries"), list):
                cfg["sources"]["hackernews"]["queries"] = [str(q).strip() for q in h["queries"] if str(q).strip()]
        if isinstance(src.get("youtube"), dict):
            y = src["youtube"]
            if "enabled" in y:
                cfg["sources"]["youtube"]["enabled"] = bool(y["enabled"])
            for key in ("queries", "required_terms", "exclude_terms", "context_terms"):
                if isinstance(y.get(key), list):
                    cfg["sources"]["youtube"][key] = [str(x).strip() for x in y[key] if str(x).strip()]
        if isinstance(src.get("x"), dict):
            x = src["x"]
            # x_enabled is strictly owned by Hermes plugin settings; never written via pulse_config.json.
            if "query" in x:
                cfg["sources"]["x"]["query"] = str(x["query"]).strip()
            if "monthly_budget_usd" in x:
                current_budget = float(cfg["sources"]["x"]["monthly_budget_usd"])
                req_budget = max(0.0, float(x["monthly_budget_usd"]))
                if req_budget <= current_budget:
                    cfg["sources"]["x"]["monthly_budget_usd"] = req_budget
            if "max_posts_per_run" in x:
                current_posts = int(cfg["sources"]["x"]["max_posts_per_run"])
                req_posts = max(10, min(500, int(x["max_posts_per_run"])))
                if req_posts <= current_posts:
                    cfg["sources"]["x"]["max_posts_per_run"] = req_posts

    if isinstance(body.get("filters"), dict):
        f = body["filters"]
        for key in ("bot_handles", "internal_handles"):
            if isinstance(f.get(key), list):
                cfg["filters"][key] = [str(x).strip().lstrip("@") for x in f[key] if str(x).strip()]

    if isinstance(body.get("taxonomy"), list) and body["taxonomy"]:
        save_taxonomy(body["taxonomy"])

    save_pulse_config(cfg)
    cfg = load_pulse_config()
    return {"ok": True, "config": cfg, "sources_readiness": source_readiness(cfg)}


@router.post("/sync")
def post_sync(body: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = body or {}
    sources = payload.get("sources")
    days = payload.get("days")
    label = bool(payload.get("label", True))
    profile_key = _profile_sync_key()

    with _SYNC_LOCK:
        state = _get_sync_state_locked(profile_key)
        if state["running"]:
            return {"ok": True, "already_running": True, "sync_state": dict(state)}
        state["running"] = True
        state["started_at"] = time.time()
        state["last_error"] = None

    ctx = contextvars.copy_context()
    t = threading.Thread(
        target=ctx.run,
        args=(_background_sync, profile_key, sources, days, label),
        daemon=True,
    )
    t.start()
    return {"ok": True, "started": True}


@router.get("/sync-status")
def get_sync_status() -> dict[str, Any]:
    profile_key = _profile_sync_key()
    with _SYNC_LOCK:
        return dict(_get_sync_state_locked(profile_key))

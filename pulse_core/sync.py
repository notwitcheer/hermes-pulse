"""Sync orchestrator for hermes-pulse (connectors + ctx.llm labelling + emerging spikes)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from .config import load_pulse_config, resolve_secret
from .connectors.github import sync_github
from .connectors.hackernews import sync_hackernews
from .connectors.reddit import sync_reddit
from .connectors.x_api import sync_x
from .connectors.youtube import sync_youtube
from .labeler import detect_emerging_spikes, label_unlabeled
from .storage import connect, get_db_path

ALL_SOURCES = ("reddit", "hackernews", "github", "youtube", "x")

# Shared ctx.llm reference populated when register(ctx) runs in-process so the dashboard's
# "Sync now" button can optionally trigger labelling too.
_SHARED_LLM: Any = None


def set_shared_llm(llm: Any) -> None:
    global _SHARED_LLM
    _SHARED_LLM = llm


def get_shared_llm() -> Any:
    return _SHARED_LLM


def run_sync(
    *,
    sources: Optional[Iterable[str]] = None,
    days: Optional[int] = None,
    label: bool = True,
    label_limit: Optional[int] = None,
    x_dry_run: bool = False,
    llm: Any = None,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Run requested connectors, then optionally classify new records via ctx.llm."""
    cfg = load_pulse_config(data_dir)
    lookback = max(1, int(days if days is not None else cfg.get("default_sync_days", 14)))
    selected = [s.strip().lower() for s in sources if s and s.strip()] if sources else list(ALL_SOURCES)
    selected = [s for s in selected if s in ALL_SOURCES]

    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    conn = connect(path, readonly=False)
    results: dict[str, Any] = {}
    try:
        for src in selected:
            if src == "reddit":
                results["reddit"] = sync_reddit(conn, cfg, days=lookback)
            elif src == "hackernews":
                results["hackernews"] = sync_hackernews(conn, cfg, days=lookback)
            elif src == "github":
                results["github"] = sync_github(conn, cfg, token=resolve_secret("GITHUB_TOKEN"), days=lookback)
            elif src == "youtube":
                results["youtube"] = sync_youtube(conn, cfg, api_key=resolve_secret("YOUTUBE_API_KEY"), days=max(lookback, 30))
            elif src == "x":
                results["x"] = sync_x(conn, cfg, bearer_token=resolve_secret("X_BEARER_TOKEN"), dry_run=x_dry_run)

        label_res: dict[str, Any] = {"status": "skipped", "reason": "label=False"}
        emerging_res: dict[str, Any] = {"status": "skipped", "clusters": 0}
        effective_llm = llm if llm is not None else _SHARED_LLM
        if label:
            since_iso = (datetime.now(timezone.utc) - timedelta(days=lookback)).strftime("%Y-%m-%dT%H:%M:%SZ")
            label_res = label_unlabeled(
                conn,
                cfg,
                effective_llm,
                since=since_iso,
                limit=label_limit,
                data_dir=data_dir,
            )
            if label_res.get("status") == "ok" and effective_llm is not None:
                codebook = str((cfg.get("labelling") or {}).get("codebook_version") or "v1")
                emerging_res = detect_emerging_spikes(conn, cfg, effective_llm, codebook=codebook)

        total_inserted = sum(int(r.get("inserted") or 0) for r in results.values() if isinstance(r, dict))
        total_cost = round(sum(float(r.get("est_cost_usd") or 0.0) for r in results.values() if isinstance(r, dict)), 4)
        return {
            "ok": True,
            "lookback_days": lookback,
            "total_inserted": total_inserted,
            "total_est_cost_usd": total_cost,
            "sources": results,
            "labelling": label_res,
            "emerging": emerging_res,
        }
    finally:
        conn.close()

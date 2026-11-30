"""Optional Official X API v2 pay-per-use connector for hermes-pulse.

Safety rails built in:
- Disabled by default unless enabled=True, query is set, AND X_BEARER_TOKEN is present.
- expand_users is OFF by default ($0.005/tweet instead of ~$0.015/tweet).
- Automatic since_id checkpointing from SQLite prevents duplicate fetches & double billing.
- Hard rolling 30-day USD spend ceiling enforced before every API request.
"""
from __future__ import annotations

import json
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from ..storage import finish_run, start_run, upsert_record, utc_now_iso
from .http_util import open_same_origin

API_URL = "https://api.x.com/2/tweets/search/recent"
COST_PER_POST = 0.005
COST_PER_USER = 0.010
UA = "hermes-pulse-plugin/0.1"


def monthly_spend_usd(conn: sqlite3.Connection) -> float:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = conn.execute(
        "SELECT COALESCE(SUM(est_cost_usd), 0.0) AS s FROM ingest_runs WHERE source='x' AND started_at >= ?",
        (cutoff,),
    ).fetchone()
    return float(row["s"] or 0.0) if row else 0.0


def _lookup_cached_author(conn: sqlite3.Connection, author_id: str) -> str | None:
    row = conn.execute(
        "SELECT author_handle FROM authors_cache WHERE source='x' AND author_id=?",
        (author_id,),
    ).fetchone()
    return row["author_handle"] if row else None


def _cache_authors(conn: sqlite3.Connection, users: list[dict]) -> None:
    now = utc_now_iso()
    for u in users:
        uid = str(u.get("id") or "")
        uname = u.get("username")
        if uid and uname:
            conn.execute(
                """INSERT INTO authors_cache (source, author_id, author_handle, display_name, updated_at)
                   VALUES ('x', ?, ?, ?, ?)
                   ON CONFLICT(source, author_id) DO UPDATE SET author_handle=excluded.author_handle, updated_at=excluded.updated_at""",
                (uid, uname, u.get("name"), now),
            )


def _latest_x_id(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT MAX(CAST(origin_id AS INTEGER)) AS mx FROM records WHERE source='x' AND origin_id GLOB '[0-9]*'"
    ).fetchone()
    return str(row["mx"]) if (row and row["mx"]) else None


def sync_x(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    *,
    bearer_token: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    xcfg = (cfg.get("sources") or {}).get("x") or {}
    query = str(xcfg.get("query") or "").strip()
    if not xcfg.get("enabled", False) or not query:
        return {"source": "x", "status": "skipped", "reason": "x source disabled or query empty"}
    if not bearer_token:
        return {"source": "x", "status": "skipped", "reason": "X_BEARER_TOKEN not configured"}

    max_posts = max(10, min(500, int(xcfg.get("max_posts_per_run", 100))))
    monthly_budget = max(0.0, float(xcfg.get("monthly_budget_usd", 10.0)))
    expand_users = bool(xcfg.get("expand_users", False))

    spent = monthly_spend_usd(conn)
    est_max = max_posts * (COST_PER_POST + (COST_PER_USER if expand_users else 0.0))
    if spent + est_max > monthly_budget:
        return {
            "source": "x",
            "status": "budget_blocked",
            "spent_30d_usd": round(spent, 3),
            "est_run_max_usd": round(est_max, 3),
            "monthly_budget_usd": monthly_budget,
            "reason": f"30d spend (${spent:.2f}) + run cap (${est_max:.2f}) exceeds budget (${monthly_budget:.2f})",
        }

    since_id = _latest_x_id(conn)
    if dry_run:
        return {
            "source": "x",
            "status": "dry_run",
            "query": query,
            "max_posts": max_posts,
            "since_id": since_id,
            "spent_30d_usd": round(spent, 3),
            "est_run_max_usd": round(est_max, 3),
            "monthly_budget_usd": monthly_budget,
        }

    filters = cfg.get("filters") or {}
    extra_bots = filters.get("bot_handles") or []
    internals = filters.get("internal_handles") or []

    run_id = start_run(conn, "x", f"max_posts={max_posts} since_id={since_id}")
    fetched = inserted = user_reads = 0
    next_token = None
    try:
        while fetched < max_posts:
            remaining = max_posts - fetched
            if remaining < 10 and fetched > 0:
                break
            batch = min(100, max(10, remaining))
            params: dict[str, Any] = {
                "query": query,
                "max_results": batch,
                "tweet.fields": "created_at,author_id,conversation_id,lang,public_metrics",
            }
            if since_id:
                params["since_id"] = since_id
            if expand_users:
                params["expansions"] = "author_id"
                params["user.fields"] = "username,name"
            if next_token:
                params["next_token"] = next_token

            url = API_URL + "?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {bearer_token}", "User-Agent": UA})
            with open_same_origin(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))

            users_by_id: dict[str, str | None] = {}
            includes_users = (data.get("includes") or {}).get("users") or []
            if includes_users:
                user_reads += len(includes_users)
                _cache_authors(conn, includes_users)
                for u in includes_users:
                    users_by_id[str(u["id"])] = u.get("username")

            tweets = data.get("data") or []
            if not tweets:
                break
            for tw in tweets:
                fetched += 1
                tid = str(tw["id"])
                aid = str(tw.get("author_id") or "")
                handle = users_by_id.get(aid) or (_lookup_cached_author(conn, aid) if aid else None)
                pm = tw.get("public_metrics") or {}
                url_path = f"https://x.com/{handle}/status/{tid}" if handle else f"https://x.com/i/status/{tid}"
                if upsert_record(
                    conn,
                    {
                        "id": f"x:{tid}",
                        "source": "x",
                        "record_type": "tweet",
                        "origin_id": tid,
                        "url": url_path,
                        "container_id": str(tw.get("conversation_id") or tid),
                        "author_id": aid,
                        "author_handle": handle,
                        "raw_text": (tw.get("text") or "")[:4000],
                        "detected_lang": tw.get("lang"),
                        "created_at": tw["created_at"],
                        "likes": int(pm.get("like_count") or 0),
                        "replies_count": int(pm.get("reply_count") or 0),
                        "extra": {
                            "retweets": int(pm.get("retweet_count") or 0),
                            "views": int(pm.get("impression_count") or 0),
                        },
                    },
                    extra_bots=extra_bots,
                    internal_handles=internals,
                ):
                    inserted += 1
            conn.commit()
            next_token = (data.get("meta") or {}).get("next_token")
            if not next_token:
                break

        est_cost = fetched * COST_PER_POST + user_reads * COST_PER_USER
        note = f"fetched={fetched} inserted={inserted} user_reads={user_reads} est_cost=${est_cost:.3f}"
        finish_run(conn, run_id, "ok", fetched, inserted, fetched + user_reads, est_cost, note)
        return {
            "source": "x",
            "status": "ok",
            "fetched": fetched,
            "inserted": inserted,
            "user_reads": user_reads,
            "est_cost_usd": round(est_cost, 4),
            "spent_30d_usd": round(spent + est_cost, 4),
            "monthly_budget_usd": monthly_budget,
        }
    except Exception as exc:
        est_cost = fetched * COST_PER_POST + user_reads * COST_PER_USER
        finish_run(conn, run_id, "error", fetched, inserted, fetched + user_reads, est_cost, str(exc))
        return {"source": "x", "status": "error", "error": str(exc), "fetched": fetched, "inserted": inserted, "est_cost_usd": round(est_cost, 4)}

"""Hacker News ingestion connector via Algolia HN Search API ($0, zero API key).

Ingests stories and comments matching configured queries within the lookback window.
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from ..storage import finish_run, start_run, upsert_record

API_URL = "https://hn.algolia.com/api/v1/search_by_date"
UA = "hermes-pulse-plugin/0.1"
_TAG_RE = re.compile(r"<[^>]+>")


def strip_hn_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = raw.replace("<p>", "\n\n").replace("<br>", "\n").replace("<br/>", "\n")
    text = _TAG_RE.sub("", text)
    return html.unescape(text).strip()


def _hn_get(params: dict[str, Any]) -> dict[str, Any]:
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    return {}


def _ingest_query_kind(
    conn: sqlite3.Connection,
    query: str,
    tag: str,
    after_ts: int,
    max_pages: int,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    fetched = inserted = calls = 0
    for page in range(max_pages):
        data = _hn_get({
            "query": query,
            "tags": tag,
            "numericFilters": f"created_at_i>{after_ts}",
            "hitsPerPage": 100,
            "page": page,
        })
        calls += 1
        hits = data.get("hits") or []
        if not hits:
            break
        for h in hits:
            oid = str(h.get("objectID") or "").strip()
            if not oid:
                continue
            author = (h.get("author") or "").strip() or None
            created_ts = h.get("created_at_i") or h.get("created_at")
            if not created_ts:
                continue
            if tag == "story":
                title = (h.get("title") or "").strip()
                body = strip_hn_html(h.get("story_text")) or title
                if not body:
                    continue
                fetched += 1
                rec = {
                    "id": f"hn:{oid}",
                    "source": "hackernews",
                    "record_type": "story",
                    "origin_id": oid,
                    "url": f"https://news.ycombinator.com/item?id={oid}",
                    "container_id": f"hn:{oid}",
                    "container_title": title,
                    "author_id": author or "",
                    "author_handle": author,
                    "title": title,
                    "raw_text": body[:8000],
                    "created_at": created_ts,
                    "likes": int(h.get("points") or 0),
                    "replies_count": int(h.get("num_comments") or 0),
                    "extra": {"external_url": h.get("url") or ""},
                }
            else:
                body = strip_hn_html(h.get("comment_text"))
                if not body:
                    continue
                story_id = str(h.get("story_id") or "")
                story_title = (h.get("story_title") or "").strip()
                fetched += 1
                rec = {
                    "id": f"hn:{oid}",
                    "source": "hackernews",
                    "record_type": "comment",
                    "origin_id": oid,
                    "url": f"https://news.ycombinator.com/item?id={oid}",
                    "container_id": f"hn:{story_id}" if story_id else f"hn:{oid}",
                    "container_title": story_title,
                    "parent_id": f"hn:{story_id}" if story_id else None,
                    "author_id": author or "",
                    "author_handle": author,
                    "title": None,
                    "raw_text": body[:6000],
                    "created_at": created_ts,
                    "likes": int(h.get("points") or 0),
                    "replies_count": 0,
                    "extra": {"story_id": story_id, "story_url": h.get("story_url") or ""},
                }
            if upsert_record(conn, rec, extra_bots=extra_bots, internal_handles=internal_handles):
                inserted += 1
        conn.commit()
        nb_pages = int(data.get("nbPages") or 1)
        if page + 1 >= nb_pages or len(hits) < 100:
            break
        time.sleep(0.25)
    return fetched, inserted, calls


def sync_hackernews(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    *,
    days: int = 14,
) -> dict[str, Any]:
    hn = (cfg.get("sources") or {}).get("hackernews") or {}
    queries = [q.strip() for q in (hn.get("queries") or []) if isinstance(q, str) and q.strip()]
    if not hn.get("enabled", True) or not queries:
        return {"source": "hackernews", "status": "skipped", "reason": "no hackernews queries configured"}

    filters = cfg.get("filters") or {}
    extra_bots = filters.get("bot_handles") or []
    internals = filters.get("internal_handles") or []
    after_ts = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    include_comments = bool(hn.get("include_comments", True))
    max_pages = max(1, min(10, int(hn.get("max_pages", 4))))

    run_id = start_run(conn, "hackernews", f"queries={len(queries)} days={days}")
    tot_f = tot_i = tot_c = 0
    try:
        for q in queries:
            sf, si, sc = _ingest_query_kind(conn, q, "story", after_ts, max_pages, extra_bots, internals)
            tot_f += sf; tot_i += si; tot_c += sc
            if include_comments:
                cf, ci, cc = _ingest_query_kind(conn, q, "comment", after_ts, max_pages, extra_bots, internals)
                tot_f += cf; tot_i += ci; tot_c += cc

        note = f"queries={len(queries)} days={days} fetched={tot_f} inserted={tot_i} calls={tot_c}"
        finish_run(conn, run_id, "ok", tot_f, tot_i, tot_c, 0.0, note)
        return {"source": "hackernews", "status": "ok", "fetched": tot_f, "inserted": tot_i, "api_calls": tot_c, "est_cost_usd": 0.0}
    except Exception as exc:
        finish_run(conn, run_id, "error", tot_f, tot_i, tot_c, 0.0, str(exc))
        return {"source": "hackernews", "status": "error", "error": str(exc), "fetched": tot_f, "inserted": tot_i}

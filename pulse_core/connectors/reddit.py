"""Reddit ingestion connector for hermes-pulse via Arctic Shift ($0, zero API key).

Ingests posts + comments from home subreddits and keyword-filtered posts from
watched subreddits with polite rate limiting and 422/429 backoff.
"""
from __future__ import annotations

import json
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from ..storage import finish_run, start_run, upsert_record

POSTS_API = "https://arctic-shift.photon-reddit.com/api/posts/search"
COMMENTS_API = "https://arctic-shift.photon-reddit.com/api/comments/search"
UA = "hermes-pulse-plugin/0.1"


def _api_get(base: str, params: dict[str, Any]) -> list[dict]:
    url = base + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
                rows = data.get("data")
                return rows if isinstance(rows, list) else []
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            code = getattr(exc, "code", 0)
            if attempt < 3:
                backoff = (3 if code in (422, 429) else 1.5) * (attempt + 1)
                time.sleep(backoff)
                continue
            return []
    return []


def _is_removed(text: str | None, author: str | None) -> bool:
    if (author or "") in ("[deleted]", "[removed]"):
        return True
    if (text or "").strip() in ("[deleted]", "[removed]"):
        return True
    return False


def _matches_keywords(text: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    low = text.lower()
    return any(k in low for k in keywords)


def _ingest_sub_posts(
    conn: sqlite3.Connection,
    sub: str,
    after_ts: int,
    *,
    is_home: bool,
    keywords: list[str],
    primary_query: str,
    max_pages: int,
    sleep_s: float,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    fetched = inserted = calls = 0
    before = None
    for _ in range(max_pages):
        params: dict[str, Any] = {"subreddit": sub, "after": after_ts, "limit": 100, "sort": "desc"}
        if not is_home and primary_query:
            params["query"] = primary_query
        if before is not None:
            params["before"] = before
        rows = _api_get(POSTS_API, params)
        calls += 1
        if not rows:
            break
        for p in rows:
            pid = p.get("id")
            if not pid:
                continue
            title = p.get("title") or ""
            body = p.get("selftext") or ""
            author = p.get("author") or ""
            if _is_removed(body, author) or p.get("removed_by_category"):
                continue
            if not is_home and not _matches_keywords(title + " " + body, keywords):
                continue
            fetched += 1
            permalink = p.get("permalink") or f"/r/{sub}/comments/{pid}/"
            if upsert_record(
                conn,
                {
                    "id": f"reddit:t3_{pid}",
                    "source": "reddit",
                    "record_type": "post",
                    "origin_id": f"t3_{pid}",
                    "url": "https://www.reddit.com" + permalink,
                    "container_id": f"r/{p.get('subreddit') or sub}",
                    "container_title": title,
                    "author_handle": author,
                    "title": title,
                    "raw_text": (body or title)[:8000],
                    "created_at": p.get("created_utc") or int(time.time()),
                    "likes": int(p.get("score") or 0),
                    "replies_count": int(p.get("num_comments") or 0),
                    "extra": {"subreddit": p.get("subreddit") or sub, "post_id": pid},
                },
                extra_bots=extra_bots,
                internal_handles=internal_handles,
            ):
                inserted += 1
        conn.commit()
        last_ts = rows[-1].get("created_utc")
        if len(rows) < 100 or not last_ts or (before is not None and last_ts >= before):
            break
        before = int(last_ts)
        time.sleep(sleep_s)
    return fetched, inserted, calls


def _ingest_sub_comments(
    conn: sqlite3.Connection,
    sub: str,
    after_ts: int,
    *,
    max_pages: int,
    sleep_s: float,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    fetched = inserted = calls = 0
    before = None
    for _ in range(max_pages):
        params: dict[str, Any] = {"subreddit": sub, "after": after_ts, "limit": 100, "sort": "desc"}
        if before is not None:
            params["before"] = before
        rows = _api_get(COMMENTS_API, params)
        calls += 1
        if not rows:
            break
        for c in rows:
            cid = c.get("id")
            if not cid:
                continue
            body = c.get("body") or ""
            author = c.get("author") or ""
            if _is_removed(body, author):
                continue
            fetched += 1
            link_id = (c.get("link_id") or "").replace("t3_", "")
            permalink = c.get("permalink") or (f"/r/{sub}/comments/{link_id}/_/{cid}/" if link_id else f"/r/{sub}/")
            if upsert_record(
                conn,
                {
                    "id": f"reddit:t1_{cid}",
                    "source": "reddit",
                    "record_type": "comment",
                    "origin_id": f"t1_{cid}",
                    "url": "https://www.reddit.com" + permalink,
                    "container_id": f"r/{c.get('subreddit') or sub}",
                    "container_title": None,
                    "parent_id": f"reddit:t3_{link_id}" if link_id else None,
                    "author_handle": author,
                    "title": None,
                    "raw_text": body[:6000],
                    "created_at": c.get("created_utc") or int(time.time()),
                    "likes": int(c.get("score") or 0),
                    "replies_count": 0,
                    "extra": {"subreddit": c.get("subreddit") or sub, "post_id": link_id},
                },
                extra_bots=extra_bots,
                internal_handles=internal_handles,
            ):
                inserted += 1
        conn.commit()
        last_ts = rows[-1].get("created_utc")
        if len(rows) < 100 or not last_ts or (before is not None and last_ts >= before):
            break
        before = int(last_ts)
        time.sleep(sleep_s)
    return fetched, inserted, calls


def sync_reddit(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    *,
    days: int = 14,
    sleep_s: float = 0.6,
) -> dict[str, Any]:
    rd = (cfg.get("sources") or {}).get("reddit") or {}
    home_subs = [s.strip().removeprefix("r/") for s in (rd.get("home_subreddits") or []) if isinstance(s, str) and s.strip()]
    watched_subs = [s.strip().removeprefix("r/") for s in (rd.get("watched_subreddits") or []) if isinstance(s, str) and s.strip()]
    keywords = [k.strip().lower() for k in (rd.get("keywords") or []) if isinstance(k, str) and k.strip()]

    if not rd.get("enabled", True) or (not home_subs and not (watched_subs and keywords)):
        return {"source": "reddit", "status": "skipped", "reason": "no subreddits/keywords configured"}

    filters = cfg.get("filters") or {}
    extra_bots = filters.get("bot_handles") or []
    internals = filters.get("internal_handles") or []
    after_ts = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    include_comments = bool(rd.get("include_comments", True))
    max_hp = int(rd.get("max_home_post_pages", 6))
    max_hc = int(rd.get("max_home_comment_pages", 10))
    max_op = int(rd.get("max_other_pages", 4))

    run_id = start_run(conn, "reddit", f"home={len(home_subs)} watched={len(watched_subs)} days={days}")
    tot_f = tot_i = tot_c = 0
    try:
        for sub in home_subs:
            f, i, c = _ingest_sub_posts(
                conn, sub, after_ts, is_home=True, keywords=keywords, primary_query="",
                max_pages=max_hp, sleep_s=sleep_s, extra_bots=extra_bots, internal_handles=internals,
            )
            tot_f += f; tot_i += i; tot_c += c
            if include_comments:
                cf, ci, cc = _ingest_sub_comments(
                    conn, sub, after_ts, max_pages=max_hc, sleep_s=sleep_s,
                    extra_bots=extra_bots, internal_handles=internals,
                )
                tot_f += cf; tot_i += ci; tot_c += cc

        primary_q = keywords[0] if keywords else ""
        for sub in watched_subs:
            f, i, c = _ingest_sub_posts(
                conn, sub, after_ts, is_home=False, keywords=keywords, primary_query=primary_q,
                max_pages=max_op, sleep_s=max(0.8, sleep_s), extra_bots=extra_bots, internal_handles=internals,
            )
            tot_f += f; tot_i += i; tot_c += c

        conn.execute(
            """UPDATE records
               SET container_title = (
                   SELECT p.title FROM records p WHERE p.id = records.parent_id
               )
               WHERE source = 'reddit' AND record_type = 'comment'
                 AND (container_title IS NULL OR container_title = '')
                 AND parent_id IS NOT NULL"""
        )
        conn.commit()
        note = f"days={days} fetched={tot_f} inserted={tot_i} calls={tot_c}"
        finish_run(conn, run_id, "ok", tot_f, tot_i, tot_c, 0.0, note)
        return {"source": "reddit", "status": "ok", "fetched": tot_f, "inserted": tot_i, "api_calls": tot_c, "est_cost_usd": 0.0}
    except Exception as exc:
        finish_run(conn, run_id, "error", tot_f, tot_i, tot_c, 0.0, str(exc))
        return {"source": "reddit", "status": "error", "error": str(exc), "fetched": tot_f, "inserted": tot_i}

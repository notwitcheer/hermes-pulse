"""YouTube Data API v3 connector for hermes-pulse ($0, 10,000 free units/day).

Requires YOUTUBE_API_KEY via Hermes secret scope (skips cleanly if unset).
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
from .http_util import open_same_origin

API_BASE = "https://www.googleapis.com/youtube/v3"
UA = "hermes-pulse-plugin/0.1"


def is_relevant_video(
    title: str,
    description: str,
    *,
    required_terms: list[str],
    exclude_terms: list[str],
    context_terms: list[str],
) -> bool:
    text = f"{title} {description}".lower()
    if required_terms and not any(t in text for t in required_terms):
        return False
    if exclude_terms and any(t in text for t in exclude_terms):
        if not context_terms or not any(c in text for c in context_terms):
            return False
    return True


def _yt_get(endpoint: str, api_key: str, params: dict[str, Any]) -> dict[str, Any]:
    q = dict(params)
    q["key"] = api_key
    url = f"{API_BASE}/{endpoint}?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"Accept-Encoding": "identity", "User-Agent": UA})
    with open_same_origin(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def _fetch_video_comments(
    conn: sqlite3.Connection,
    api_key: str,
    video_id: str,
    video_title: str,
    channel_title: str,
    channel_id: str,
    max_pages: int,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    fetched = inserted = units = 0
    page_token = None
    for _ in range(max_pages):
        params: dict[str, Any] = {
            "part": "snippet,replies",
            "videoId": video_id,
            "order": "time",
            "maxResults": 100,
            "textFormat": "plainText",
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            data = _yt_get("commentThreads", api_key, params)
            units += 1
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                break
            raise
        items = data.get("items") or []
        if not items:
            break
        for th in items:
            top = (th.get("snippet") or {}).get("topLevelComment") or {}
            sn = top.get("snippet") or {}
            cid = top.get("id")
            if cid and sn.get("textDisplay"):
                fetched += 1
                author_chan = (sn.get("authorChannelId") or {}).get("value") or ""
                if upsert_record(
                    conn,
                    {
                        "id": f"yt:{cid}",
                        "source": "youtube",
                        "record_type": "comment",
                        "origin_id": cid,
                        "url": f"https://www.youtube.com/watch?v={video_id}&lc={cid}",
                        "container_id": video_id,
                        "container_title": video_title,
                        "author_id": author_chan,
                        "author_handle": sn.get("authorDisplayName"),
                        "title": None,
                        "raw_text": (sn.get("textDisplay") or "")[:6000],
                        "created_at": sn.get("publishedAt"),
                        "likes": int(sn.get("likeCount") or 0),
                        "replies_count": int((th.get("snippet") or {}).get("totalReplyCount") or 0),
                        "extra": {"video_id": video_id, "channel_id": channel_id, "channel_title": channel_title},
                    },
                    extra_bots=extra_bots,
                    internal_handles=internal_handles,
                ):
                    inserted += 1
            for rep in ((th.get("replies") or {}).get("comments") or []):
                rsn = rep.get("snippet") or {}
                rcid = rep.get("id")
                if not rcid or not rsn.get("textDisplay"):
                    continue
                fetched += 1
                r_chan = (rsn.get("authorChannelId") or {}).get("value") or ""
                if upsert_record(
                    conn,
                    {
                        "id": f"yt:{rcid}",
                        "source": "youtube",
                        "record_type": "comment",
                        "origin_id": rcid,
                        "url": f"https://www.youtube.com/watch?v={video_id}&lc={rcid}",
                        "container_id": video_id,
                        "container_title": video_title,
                        "parent_id": f"yt:{cid}" if cid else None,
                        "author_id": r_chan,
                        "author_handle": rsn.get("authorDisplayName"),
                        "title": None,
                        "raw_text": (rsn.get("textDisplay") or "")[:6000],
                        "created_at": rsn.get("publishedAt"),
                        "likes": int(rsn.get("likeCount") or 0),
                        "replies_count": 0,
                        "extra": {"video_id": video_id, "channel_id": channel_id, "channel_title": channel_title},
                    },
                    extra_bots=extra_bots,
                    internal_handles=internal_handles,
                ):
                    inserted += 1
        conn.commit()
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return fetched, inserted, units


def sync_youtube(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    *,
    api_key: str = "",
    days: int = 30,
) -> dict[str, Any]:
    yt = (cfg.get("sources") or {}).get("youtube") or {}
    queries = [q.strip() for q in (yt.get("queries") or []) if isinstance(q, str) and q.strip()]
    if not yt.get("enabled", True) or not queries:
        return {"source": "youtube", "status": "skipped", "reason": "no youtube queries configured"}
    if not api_key:
        return {"source": "youtube", "status": "skipped", "reason": "YOUTUBE_API_KEY not configured"}

    filters = cfg.get("filters") or {}
    extra_bots = filters.get("bot_handles") or []
    internals = filters.get("internal_handles") or []
    req_terms = [t.strip().lower() for t in (yt.get("required_terms") or []) if isinstance(t, str) and t.strip()]
    exc_terms = [t.strip().lower() for t in (yt.get("exclude_terms") or []) if isinstance(t, str) and t.strip()]
    ctx_terms = [t.strip().lower() for t in (yt.get("context_terms") or []) if isinstance(t, str) and t.strip()]
    max_vids = max(1, min(50, int(yt.get("max_videos_per_query", 15))))
    max_pages = max(1, min(10, int(yt.get("max_comment_pages", 2))))

    run_id = start_run(conn, "youtube", f"queries={len(queries)} days={days}")
    tot_f = tot_i = tot_units = search_calls = skipped_vids = 0
    seen_videos: dict[str, tuple[str, str, str]] = {}
    try:
        pub_after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        checked: set[str] = set()
        for q in queries:
            data = _yt_get("search", api_key, {
                "part": "snippet",
                "type": "video",
                "order": "date",
                "q": q,
                "publishedAfter": pub_after,
                "maxResults": max_vids,
            })
            search_calls += 1
            for it in data.get("items") or []:
                vid = (it.get("id") or {}).get("videoId")
                if not vid or vid in checked:
                    continue
                checked.add(vid)
                sn = it.get("snippet") or {}
                vtitle = sn.get("title") or ""
                vdesc = sn.get("description") or ""
                if not is_relevant_video(
                    vtitle, vdesc, required_terms=req_terms, exclude_terms=exc_terms, context_terms=ctx_terms
                ):
                    skipped_vids += 1
                    continue
                seen_videos[vid] = (vtitle, sn.get("channelTitle") or "", sn.get("channelId") or "")
            time.sleep(0.2)

        for vid, (vtitle, ctitle, cid) in seen_videos.items():
            f, i, u = _fetch_video_comments(
                conn, api_key, vid, vtitle, ctitle, cid, max_pages, extra_bots, internals
            )
            tot_f += f
            tot_i += i
            tot_units += u

        note = f"videos={len(seen_videos)} skipped={skipped_vids} search_calls={search_calls} comment_units={tot_units} fetched={tot_f} inserted={tot_i}"
        finish_run(conn, run_id, "ok", tot_f, tot_i, tot_units + search_calls, 0.0, note)
        return {"source": "youtube", "status": "ok", "videos": len(seen_videos), "fetched": tot_f, "inserted": tot_i, "api_units": tot_units + search_calls, "est_cost_usd": 0.0}
    except Exception as exc:
        finish_run(conn, run_id, "error", tot_f, tot_i, tot_units + search_calls, 0.0, str(exc))
        return {"source": "youtube", "status": "error", "error": str(exc), "fetched": tot_f, "inserted": tot_i}

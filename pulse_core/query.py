"""Read-only analytics & query library for hermes-pulse.

Core guarantees:
- Every count reports distinct users and user-weeks alongside raw records.
- Bots and internal accounts are excluded by default.
- Quotes always return verbatim `raw_text` and never substitute translations.
- Handleless X tweets resolve @handle lazily for $0 via api.fxtwitter.com on quote reads.
"""
from __future__ import annotations

import json
import re
import sqlite3
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from .config import load_pulse_config, source_readiness
from .connectors.x_api import monthly_spend_usd
from .storage import connect, get_db_path

_FX_HANDLE_CACHE: dict[str, Optional[str]] = {}
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _filter_clause(
    source: Optional[str],
    since: Optional[str],
    until: Optional[str],
    include_bots: bool,
    include_internal: bool,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if source:
        clauses.append("r.source = ?")
        params.append(source)
    if since:
        clauses.append("r.created_at >= ?")
        params.append(since)
    if until:
        clauses.append("r.created_at < ?")
        params.append(until)
    if not include_bots:
        clauses.append("r.is_bot = 0")
    if not include_internal:
        clauses.append("r.is_internal = 0")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def _safe_fts_query(query: str) -> str:
    q = (query or "").strip()
    if not q:
        return '""'
    # If user already wrote FTS boolean/phrase syntax, keep it; otherwise escape risky punctuation.
    if any(op in q for op in ('"', " OR ", " AND ", " NOT ", "*")):
        return q
    tokens = [t for t in re.split(r"\s+", q) if t]
    safe = []
    for t in tokens:
        if re.search(r"[^a-zA-Z0-9_]", t):
            safe.append('"' + t.replace('"', '""') + '"')
        else:
            safe.append(t)
    return " ".join(safe)


def db_overview(
    since: Optional[str] = None,
    until: Optional[str] = None,
    *,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    cfg = load_pulse_config(data_dir)
    conn = connect(path, readonly=True)
    try:
        where, params = _filter_clause(None, since, until, include_bots=False, include_internal=False)
        rows = conn.execute(
            f"""SELECT source,
                       COUNT(*) AS records,
                       COUNT(DISTINCT COALESCE(NULLIF(author_handle,''), author_id, id)) AS distinct_users,
                       COUNT(DISTINCT iso_week || ':' || COALESCE(NULLIF(author_handle,''), author_id, id)) AS user_weeks,
                       MIN(created_at) AS earliest,
                       MAX(created_at) AS latest
                FROM records r{where}
                GROUP BY source
                ORDER BY records DESC""",
            params,
        ).fetchall()

        totals = conn.execute(
            f"""SELECT COUNT(*) AS clean_records,
                       COUNT(DISTINCT COALESCE(NULLIF(author_handle,''), author_id, id)) AS distinct_users,
                       COUNT(DISTINCT iso_week || ':' || COALESCE(NULLIF(author_handle,''), author_id, id)) AS user_weeks
                FROM records r{where}""",
            params,
        ).fetchone()

        filtered = conn.execute(
            """SELECT SUM(CASE WHEN is_bot=1 THEN 1 ELSE 0 END) AS bot_records,
                      SUM(CASE WHEN is_internal=1 THEN 1 ELSE 0 END) AS internal_records,
                      COUNT(*) AS total_raw
               FROM records"""
        ).fetchone()

        labeled = conn.execute(
            """SELECT COUNT(*) AS labeled_records,
                      SUM(CASE WHEN l.is_about_product=1 THEN 1 ELSE 0 END) AS on_topic_records,
                      SUM(CASE WHEN l.is_about_product=0 THEN 1 ELSE 0 END) AS off_topic_excluded
               FROM labels l JOIN records r ON r.id = l.record_id
               WHERE r.is_bot=0 AND r.is_internal=0"""
        ).fetchone()

        releases = conn.execute(
            "SELECT COUNT(*) AS n, MIN(published_at) AS earliest, MAX(published_at) AS latest FROM work_items"
        ).fetchone()

        runs = conn.execute(
            """SELECT source, status, started_at, finished_at, fetched_count, inserted_count, api_units, est_cost_usd, note
               FROM ingest_runs ORDER BY run_id DESC LIMIT 12"""
        ).fetchall()

        x_spent = monthly_spend_usd(conn)
        x_cap = float(((cfg.get("sources") or {}).get("x") or {}).get("monthly_budget_usd", 10.0))

        size_bytes = sum(
            p.stat().st_size
            for p in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm"))
            if p.exists()
        )
        return {
            "project": cfg.get("project") or {},
            "db_size_mb": round(size_bytes / (1024 * 1024), 2),
            "window": {"since": since, "until": until},
            "totals": dict(totals) if totals else {"clean_records": 0, "distinct_users": 0, "user_weeks": 0},
            "labeled": dict(labeled) if labeled else {"labeled_records": 0, "on_topic_records": 0, "off_topic_excluded": 0},
            "sources_clean": [dict(r) for r in rows],
            "sources_readiness": source_readiness(cfg),
            "x_budget": {"spent_30d_usd": round(x_spent, 4), "monthly_budget_usd": x_cap},
            "filtered_out": {
                "bot_records": int((filtered["bot_records"] if filtered else 0) or 0),
                "internal_records": int((filtered["internal_records"] if filtered else 0) or 0),
                "total_raw": int((filtered["total_raw"] if filtered else 0) or 0),
            },
            "work_items": dict(releases) if releases else {"n": 0, "earliest": None, "latest": None},
            "recent_runs": [dict(r) for r in runs],
        }
    finally:
        conn.close()


def search_records(
    query: str,
    *,
    source: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    include_bots: bool = False,
    limit: int = 25,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    conn = connect(path, readonly=True)
    limit = max(1, min(100, int(limit)))
    fts_q = _safe_fts_query(query)
    try:
        where, params = _filter_clause(source, since, until, include_bots=include_bots, include_internal=False)
        extra_and = (" AND " + where[7:]) if where else ""
        try:
            agg = conn.execute(
                f"""SELECT COUNT(*) AS matched_records,
                           COUNT(DISTINCT COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS distinct_users,
                           COUNT(DISTINCT r.iso_week || ':' || COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS user_weeks
                    FROM records_fts f
                    JOIN records r ON r.rowid = f.rowid
                    WHERE records_fts MATCH ?{extra_and}""",
                [fts_q] + params,
            ).fetchone()

            rows = conn.execute(
                f"""SELECT r.id, r.source, r.record_type, r.created_at, r.iso_week,
                           r.author_handle, r.container_id, r.container_title,
                           r.title, r.raw_text, r.detected_lang, r.en_translation,
                           r.url, r.likes, r.replies_count
                    FROM records_fts f
                    JOIN records r ON r.rowid = f.rowid
                    WHERE records_fts MATCH ?{extra_and}
                    ORDER BY r.created_at DESC
                    LIMIT ?""",
                [fts_q] + params + [limit],
            ).fetchall()
        except sqlite3.OperationalError:
            # Fallback to literal quoted search if FTS syntax is unusual.
            quoted = '"' + query.replace('"', '""') + '"'
            agg = conn.execute(
                f"""SELECT COUNT(*) AS matched_records,
                           COUNT(DISTINCT COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS distinct_users,
                           COUNT(DISTINCT r.iso_week || ':' || COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS user_weeks
                    FROM records_fts f
                    JOIN records r ON r.rowid = f.rowid
                    WHERE records_fts MATCH ?{extra_and}""",
                [quoted] + params,
            ).fetchone()
            rows = conn.execute(
                f"""SELECT r.id, r.source, r.record_type, r.created_at, r.iso_week,
                           r.author_handle, r.container_id, r.container_title,
                           r.title, r.raw_text, r.detected_lang, r.en_translation,
                           r.url, r.likes, r.replies_count
                    FROM records_fts f
                    JOIN records r ON r.rowid = f.rowid
                    WHERE records_fts MATCH ?{extra_and}
                    ORDER BY r.created_at DESC
                    LIMIT ?""",
                [quoted] + params + [limit],
            ).fetchall()

        results = []
        for r in rows:
            d = dict(r)
            d["raw_text"] = (d["raw_text"] or "")[:650]
            d["is_translated"] = bool(d.get("en_translation"))
            results.append(d)

        return {
            "query": query,
            "counts": dict(agg) if agg else {"matched_records": 0, "distinct_users": 0, "user_weeks": 0},
            "returned": len(results),
            "records": results,
        }
    finally:
        conn.close()


def _resolve_x_handle_fxtwitter(tweet_id: str) -> Optional[str]:
    if not tweet_id or not tweet_id.isdigit():
        return None
    if tweet_id in _FX_HANDLE_CACHE:
        return _FX_HANDLE_CACHE[tweet_id]
    try:
        req = urllib.request.Request(
            f"https://api.fxtwitter.com/i/status/{tweet_id}",
            headers={"User-Agent": "hermes-pulse-plugin/0.1"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        handle = ((data.get("tweet") or {}).get("author") or {}).get("screen_name")
        handle = str(handle).strip().lstrip("@") if handle else None
        _FX_HANDLE_CACHE[tweet_id] = handle
        return handle
    except Exception:
        _FX_HANDLE_CACHE[tweet_id] = None
        return None


def verbatim_quotes(
    query: Optional[str] = None,
    *,
    canonical_theme: Optional[str] = None,
    source: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    limit: int = 10,
    resolve_x_handles: bool = True,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> list[dict[str, Any]]:
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    limit = max(1, min(50, int(limit)))

    if canonical_theme and not query:
        conn = connect(path, readonly=True)
        try:
            clauses = ["r.is_bot = 0", "r.is_internal = 0", "l.canonical_theme = ?"]
            params: list[Any] = [canonical_theme]
            if source:
                clauses.append("r.source = ?")
                params.append(source)
            if since:
                clauses.append("r.created_at >= ?")
                params.append(since)
            if until:
                clauses.append("r.created_at < ?")
                params.append(until)
            rows = conn.execute(
                f"""SELECT r.id, r.source, r.created_at, r.author_handle, r.url,
                           r.detected_lang, r.raw_text, r.en_translation, r.container_title,
                           l.summary_en, l.sentiment, l.kind, l.theme_slug
                    FROM labels l JOIN records r ON r.id = l.record_id
                    WHERE {' AND '.join(clauses)}
                    ORDER BY r.likes DESC, r.created_at DESC
                    LIMIT ?""",
                params + [limit],
            ).fetchall()
            records = [dict(r) for r in rows]
        finally:
            conn.close()
    else:
        res = search_records(
            query or "",
            source=source,
            since=since,
            until=until,
            include_bots=False,
            limit=limit,
            db_path=path,
        )
        records = res["records"]

    out = []
    for r in records:
        handle = r.get("author_handle")
        url = r["url"]
        if r["source"] == "x":
            tid = r["id"].split(":", 1)[1] if ":" in r["id"] else ""
            if not handle and resolve_x_handles and tid:
                handle = _resolve_x_handle_fxtwitter(tid)
            if handle:
                clean = handle.lstrip("@")
                author_display = f"@{clean}"
                if "/i/status/" in url and tid:
                    url = f"https://x.com/{clean}/status/{tid}"
            else:
                author_display = "(unknown)"
        else:
            author_display = handle or "(unknown)"
        out.append({
            "id": r["id"],
            "source": r["source"],
            "created_at": r["created_at"],
            "author": author_display,
            "url": url,
            "container_title": r.get("container_title") or "",
            "detected_lang": r.get("detected_lang"),
            "verbatim_text": (r.get("raw_text") or "")[:700],
            "en_translation": r.get("en_translation"),
            "summary_en": r.get("summary_en"),
            "sentiment": r.get("sentiment"),
            "kind": r.get("kind"),
        })
    return out


def top_themes(
    *,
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
    include_logistics: bool = False,
    limit: int = 25,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    if group_by not in ("theme_slug", "canonical_theme", "subtheme", "area", "kind"):
        return {"error": "group_by must be one of canonical_theme, subtheme, theme_slug, area, kind"}
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    conn = connect(path, readonly=True)
    limit = max(1, min(100, int(limit)))
    try:
        clauses = [
            "r.is_bot = 0",
            "r.is_internal = 0",
            "l.is_about_product = 1",
            "COALESCE(l.canonical_theme, '') != 'off-topic'",
        ]
        params: list[Any] = []
        if first_hand_only:
            clauses.append("l.is_first_hand = 1")
        if not include_logistics and not canonical_theme:
            clauses.append("COALESCE(l.canonical_theme, '') != 'contributor-pr-ci-logistics'")
        if source:
            clauses.append("r.source = ?")
            params.append(source)
        if area:
            clauses.append("l.area = ?")
            params.append(area)
        if kind:
            clauses.append("l.kind = ?")
            params.append(kind)
        if sentiment:
            clauses.append("l.sentiment = ?")
            params.append(sentiment)
        if canonical_theme:
            clauses.append("l.canonical_theme = ?")
            params.append(canonical_theme)
        if theme_tier:
            clauses.append("l.theme_tier = ?")
            params.append(theme_tier)
        if since:
            clauses.append("r.created_at >= ?")
            params.append(since)
        if until:
            clauses.append("r.created_at < ?")
            params.append(until)
        where = " WHERE " + " AND ".join(clauses)

        totals = conn.execute(
            """SELECT COUNT(*) AS labeled_records,
                      COUNT(DISTINCT COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS distinct_users,
                      SUM(CASE WHEN l.is_about_product=0 THEN 1 ELSE 0 END) AS off_topic_excluded,
                      COUNT(DISTINCT CASE WHEN l.is_about_product=1 THEN l.canonical_theme END) AS distinct_canonical_themes
               FROM labels l JOIN records r ON r.id = l.record_id
               WHERE r.is_bot=0 AND r.is_internal=0"""
        ).fetchone()

        if group_by in ("theme_slug", "canonical_theme"):
            bucket_expr = "COALESCE(NULLIF(l.canonical_theme,''), l.theme_slug)"
        elif group_by == "subtheme":
            bucket_expr = "COALESCE(NULLIF(l.canonical_subtheme,''), l.theme_slug)"
        else:
            bucket_expr = f"l.{group_by}"

        rows = conn.execute(
            f"""SELECT {bucket_expr} AS bucket,
                       MAX(l.area) AS area,
                       MAX(COALESCE(l.theme_tier, '')) AS tier,
                       COUNT(*) AS records,
                       COUNT(DISTINCT COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS distinct_users,
                       COUNT(DISTINCT r.iso_week || ':' || COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id)) AS user_weeks,
                       SUM(CASE WHEN l.sentiment='negative' THEN 1 ELSE 0 END) AS neg,
                       SUM(CASE WHEN l.sentiment='positive' THEN 1 ELSE 0 END) AS pos,
                       SUM(CASE WHEN l.sentiment='mixed' THEN 1 ELSE 0 END) AS mixed,
                       SUM(CASE WHEN l.sentiment='neutral' THEN 1 ELSE 0 END) AS neutral,
                       GROUP_CONCAT(DISTINCT r.source) AS sources,
                       MAX(l.summary_en) AS sample_summary,
                       MIN(r.url) AS sample_url
                FROM labels l
                JOIN records r ON r.id = l.record_id
                {where}
                GROUP BY {bucket_expr}
                ORDER BY distinct_users DESC, user_weeks DESC, records DESC
                LIMIT ?""",
            params + [limit],
        ).fetchall()

        return {
            "group_by": group_by,
            "first_hand_only": first_hand_only,
            "corpus_labeled": dict(totals) if totals else {},
            "themes": [dict(r) for r in rows],
        }
    finally:
        conn.close()


def release_impact(
    query: str,
    release_tag_or_date: str,
    *,
    days_before: int = 14,
    days_after: int = 14,
    source: Optional[str] = None,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Compare distinct users & user-weeks before vs after a GitHub release tag or ISO date (YYYY-MM-DD)."""
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    conn = connect(path, readonly=True)
    try:
        rel = conn.execute(
            "SELECT * FROM work_items WHERE tag_or_number = ? OR id LIKE ? ORDER BY published_at DESC LIMIT 1",
            (release_tag_or_date, f"%@{release_tag_or_date}"),
        ).fetchone()

        if rel:
            pub_iso = rel["published_at"]
            milestone = {
                "tag": rel["tag_or_number"],
                "title": rel["title"],
                "published_at": pub_iso,
                "url": rel["url"],
            }
        elif _ISO_DATE_RE.match(release_tag_or_date.strip()):
            raw = release_tag_or_date.strip()
            pub_iso = raw if "T" in raw else f"{raw}T00:00:00Z"
            milestone = {
                "tag": raw,
                "title": f"Milestone {raw}",
                "published_at": pub_iso,
                "url": "",
            }
        else:
            return {"error": f"release {release_tag_or_date!r} not found in work_items (pass a tracked release tag or YYYY-MM-DD date)"}

        pub_dt = datetime.fromisoformat(pub_iso.replace("Z", "+00:00"))
        before_start = (pub_dt - timedelta(days=days_before)).strftime("%Y-%m-%dT%H:%M:%SZ")
        after_end = (pub_dt + timedelta(days=days_after)).strftime("%Y-%m-%dT%H:%M:%SZ")

        before = search_records(query, source=source, since=before_start, until=pub_iso, limit=15, db_path=path)
        after = search_records(query, source=source, since=pub_iso, until=after_end, limit=15, db_path=path)
        return {
            "release": milestone,
            "query": query,
            "before": {"window": [before_start, pub_iso], "counts": before["counts"], "sample": before["records"][:10]},
            "after": {"window": [pub_iso, after_end], "counts": after["counts"], "sample": after["records"][:10]},
        }
    finally:
        conn.close()


def top_threads(
    *,
    source: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    limit: int = 20,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> list[dict[str, Any]]:
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    conn = connect(path, readonly=True)
    limit = max(1, min(100, int(limit)))
    try:
        where, params = _filter_clause(source, since, until, include_bots=False, include_internal=False)
        rows = conn.execute(
            f"""SELECT source,
                       container_id,
                       MAX(COALESCE(NULLIF(container_title,''), title, '')) AS title,
                       COUNT(*) AS records,
                       COUNT(DISTINCT COALESCE(NULLIF(author_handle,''), author_id, id)) AS distinct_users,
                       MIN(created_at) AS first_seen,
                       MAX(created_at) AS last_seen,
                       MAX(likes) AS max_likes,
                       MIN(url) AS sample_url
                FROM records r{where}
                GROUP BY source, container_id
                ORDER BY distinct_users DESC, records DESC
                LIMIT ?""",
            params + [limit],
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_releases(
    limit: int = 30,
    *,
    db_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> list[dict[str, Any]]:
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    conn = connect(path, readonly=True)
    try:
        rows = conn.execute(
            "SELECT id, source, repo, tag_or_number, title, url, published_at, iso_week FROM work_items ORDER BY published_at DESC LIMIT ?",
            (max(1, min(100, int(limit))),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

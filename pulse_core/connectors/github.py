"""GitHub ingestion connector for hermes-pulse (issues, issue comments, releases).

- Uses GitHub GraphQL API when GITHUB_TOKEN is configured (100 pure issues/call, $0).
- Falls back to public REST API when no token is configured (rate-limited by GitHub).
- Skips PR comments (/pull/) unless include_prs=True.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from ..storage import finish_run, start_run, upsert_record, upsert_work_item
from .http_util import open_same_origin

API_BASE = "https://api.github.com"
UA = "hermes-pulse-plugin/0.1"
GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9._-]{1,100}$")


def is_valid_github_repo(repo: Any) -> bool:
    """Validate a GitHub repository identifier strictly as ``owner/name``."""
    if not isinstance(repo, str):
        return False
    s = repo.strip()
    if not GITHUB_REPO_RE.fullmatch(s):
        return False
    _, name = s.split("/", 1)
    return name not in (".", "..")


def _require_valid_repo(repo: str) -> str:
    s = (repo or "").strip()
    if not is_valid_github_repo(s):
        raise ValueError(f"Invalid GitHub repository format (expected 'owner/name'): {repo!r}")
    return s

ISSUES_GQL = """
query($owner: String!, $name: String!, $cursor: String, $field: IssueOrderField!) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $cursor, orderBy: {field: $field, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        databaseId
        number
        title
        body
        url
        state
        createdAt
        updatedAt
        author {
          __typename
          login
        }
        comments { totalCount }
        reactions(content: THUMBS_UP) { totalCount }
        labels(first: 15) { nodes { name } }
      }
    }
  }
}
"""


def _gh_get(path: str, token: str, params: dict[str, Any] | None = None) -> tuple[Any, dict]:
    url = API_BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": UA,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(4):
        try:
            with open_same_origin(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8")), dict(resp.headers)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            code = getattr(exc, "code", 0)
            if (code in (403, 429, 500, 502, 503, 504) or not code) and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise RuntimeError(f"GitHub GET failed: {url}")


def _gh_graphql(token: str, query: str, variables: dict[str, Any] | None = None) -> dict:
    payload: dict[str, Any] = {"query": query}
    if variables:
        payload["variables"] = variables
    req = urllib.request.Request(
        API_BASE + "/graphql",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": UA,
        },
    )
    for attempt in range(4):
        try:
            with open_same_origin(req, timeout=35) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("errors") and not data.get("data"):
                    raise RuntimeError(f"GraphQL error: {data['errors'][:2]}")
                return data
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            code = getattr(exc, "code", 0)
            if (code in (403, 429, 500, 502, 503, 504) or not code) and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise RuntimeError("GitHub GraphQL failed after retries")


def _ingest_releases(conn: sqlite3.Connection, repo: str, token: str, max_pages: int = 2) -> tuple[int, int, int]:
    repo = _require_valid_repo(repo)
    fetched = inserted = calls = 0
    for page in range(1, max_pages + 1):
        items, _ = _gh_get(f"/repos/{repo}/releases", token, {"per_page": 100, "page": page})
        calls += 1
        if not items or not isinstance(items, list):
            break
        for rel in items:
            if rel.get("draft"):
                continue
            fetched += 1
            tag = rel.get("tag_name") or str(rel["id"])
            if upsert_work_item(conn, {
                "id": f"gh_rel:{repo}@{tag}",
                "source": "github_release",
                "repo": repo,
                "tag_or_number": tag,
                "title": rel.get("name") or tag,
                "body": rel.get("body") or "",
                "url": rel.get("html_url") or "",
                "published_at": rel.get("published_at") or rel.get("created_at"),
            }):
                inserted += 1
        conn.commit()
        if len(items) < 100:
            break
    return fetched, inserted, calls


def _ingest_issues_graphql(
    conn: sqlite3.Connection,
    repo: str,
    token: str,
    since_iso: str,
    max_pages: int,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    repo = _require_valid_repo(repo)
    owner, name = repo.split("/", 1)
    fetched = inserted = calls = 0
    cursor = None
    for _ in range(max_pages):
        resp = _gh_graphql(
            token,
            ISSUES_GQL,
            {"owner": owner, "name": name, "cursor": cursor, "field": "UPDATED_AT"},
        )
        calls += 1
        conn_obj = ((resp.get("data") or {}).get("repository") or {}).get("issues") or {}
        nodes = conn_obj.get("nodes") or []
        if not nodes:
            break
        hit_cutoff = False
        for it in nodes:
            if not it:
                continue
            node_ts = it.get("updatedAt") or it.get("createdAt") or ""
            if node_ts and node_ts < since_iso:
                hit_cutoff = True
                break
            fetched += 1
            num = it["number"]
            author = it.get("author") or {}
            login = author.get("login")
            is_bot = 1 if author.get("__typename") == "Bot" else None
            labels = [lb["name"] for lb in ((it.get("labels") or {}).get("nodes") or []) if lb and lb.get("name")]
            if upsert_record(
                conn,
                {
                    "id": f"gh:{repo}#{num}",
                    "source": "github",
                    "record_type": "issue",
                    "origin_id": str(it.get("databaseId") or num),
                    "url": it.get("url") or f"https://github.com/{repo}/issues/{num}",
                    "container_id": f"{repo}#{num}",
                    "container_title": it.get("title") or "",
                    "author_id": login or "",
                    "author_handle": login,
                    "is_bot": is_bot,
                    "title": it.get("title") or "",
                    "raw_text": (it.get("body") or "")[:8000],
                    "created_at": it["createdAt"],
                    "likes": ((it.get("reactions") or {}).get("totalCount") or 0),
                    "replies_count": ((it.get("comments") or {}).get("totalCount") or 0),
                    "extra": {"number": num, "state": (it.get("state") or "").lower(), "labels": labels, "repo": repo},
                },
                extra_bots=extra_bots,
                internal_handles=internal_handles,
            ):
                inserted += 1
        conn.commit()
        pinfo = conn_obj.get("pageInfo") or {}
        if hit_cutoff or not pinfo.get("hasNextPage") or not pinfo.get("endCursor"):
            break
        cursor = pinfo["endCursor"]
    return fetched, inserted, calls


def _ingest_issues_rest(
    conn: sqlite3.Connection,
    repo: str,
    token: str,
    since_iso: str,
    max_pages: int,
    include_prs: bool,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    repo = _require_valid_repo(repo)
    fetched = inserted = calls = 0
    for page in range(1, max_pages + 1):
        items, _ = _gh_get(
            f"/repos/{repo}/issues",
            token,
            {"state": "all", "since": since_iso, "sort": "updated", "direction": "desc", "per_page": 100, "page": page},
        )
        calls += 1
        if not items or not isinstance(items, list):
            break
        for it in items:
            is_pr = "pull_request" in it
            if is_pr and not include_prs:
                continue
            fetched += 1
            num = it["number"]
            user = it.get("user") or {}
            labels = [lb.get("name") for lb in (it.get("labels") or []) if isinstance(lb, dict) and lb.get("name")]
            if upsert_record(
                conn,
                {
                    "id": f"gh:{repo}#{num}",
                    "source": "github",
                    "record_type": "pr" if is_pr else "issue",
                    "origin_id": str(it["id"]),
                    "url": it.get("html_url") or f"https://github.com/{repo}/issues/{num}",
                    "container_id": f"{repo}#{num}",
                    "container_title": it.get("title") or "",
                    "author_id": str(user.get("id") or ""),
                    "author_handle": user.get("login"),
                    "is_bot": 1 if user.get("type") == "Bot" else None,
                    "title": it.get("title") or "",
                    "raw_text": (it.get("body") or "")[:8000],
                    "created_at": it["created_at"],
                    "likes": (it.get("reactions") or {}).get("+1", 0),
                    "replies_count": it.get("comments", 0),
                    "extra": {"number": num, "state": it.get("state"), "labels": labels, "repo": repo},
                },
                extra_bots=extra_bots,
                internal_handles=internal_handles,
            ):
                inserted += 1
        conn.commit()
        if len(items) < 100:
            break
    return fetched, inserted, calls


def _ingest_comments(
    conn: sqlite3.Connection,
    repo: str,
    token: str,
    since_iso: str,
    max_pages: int,
    include_prs: bool,
    extra_bots: Iterable[str],
    internal_handles: Iterable[str],
) -> tuple[int, int, int]:
    repo = _require_valid_repo(repo)
    fetched = inserted = calls = 0
    for page in range(1, max_pages + 1):
        items, _ = _gh_get(
            f"/repos/{repo}/issues/comments",
            token,
            {"since": since_iso, "sort": "updated", "direction": "desc", "per_page": 100, "page": page},
        )
        calls += 1
        if not items or not isinstance(items, list):
            break
        for c in items:
            html_url = c.get("html_url") or ""
            if not include_prs and "/pull/" in html_url:
                continue
            fetched += 1
            issue_url = c.get("issue_url") or ""
            num = issue_url.rstrip("/").split("/")[-1] if "/" in issue_url else ""
            user = c.get("user") or {}
            if upsert_record(
                conn,
                {
                    "id": f"gh_c:{c['id']}",
                    "source": "github",
                    "record_type": "comment",
                    "origin_id": str(c["id"]),
                    "url": html_url,
                    "container_id": f"{repo}#{num}" if num else repo,
                    "container_title": None,
                    "parent_id": f"gh:{repo}#{num}" if num else None,
                    "author_id": str(user.get("id") or ""),
                    "author_handle": user.get("login"),
                    "is_bot": 1 if user.get("type") == "Bot" else None,
                    "title": None,
                    "raw_text": (c.get("body") or "")[:6000],
                    "created_at": c["created_at"],
                    "likes": (c.get("reactions") or {}).get("+1", 0),
                    "replies_count": 0,
                    "extra": {"issue_number": int(num) if num.isdigit() else num, "repo": repo},
                },
                extra_bots=extra_bots,
                internal_handles=internal_handles,
            ):
                inserted += 1
        conn.commit()
        if len(items) < 100:
            break
    return fetched, inserted, calls


def _backfill_comment_titles(conn: sqlite3.Connection) -> None:
    conn.execute(
        """UPDATE records
           SET container_title = (
               SELECT p.title FROM records p WHERE p.id = records.parent_id
           )
           WHERE source = 'github' AND record_type = 'comment'
             AND (container_title IS NULL OR container_title = '')
             AND parent_id IS NOT NULL"""
    )
    conn.commit()


def sync_github(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    *,
    token: str = "",
    days: int = 14,
) -> dict[str, Any]:
    gh_cfg = (cfg.get("sources") or {}).get("github") or {}
    repos = [r.strip() for r in (gh_cfg.get("repos") or []) if is_valid_github_repo(r)]
    if not gh_cfg.get("enabled", True) or not repos:
        return {"source": "github", "status": "skipped", "reason": "no valid github repos configured"}

    filters = cfg.get("filters") or {}
    extra_bots = filters.get("bot_handles") or []
    internals = filters.get("internal_handles") or []
    include_prs = bool(gh_cfg.get("include_prs", False))
    max_issue_pages = int(gh_cfg.get("max_issue_pages", 10))
    max_comment_pages = int(gh_cfg.get("max_comment_pages", 12))
    if not token:
        max_issue_pages = min(max_issue_pages, 3)
        max_comment_pages = min(max_comment_pages, 3)

    since_iso = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_id = start_run(conn, "github", f"repos={','.join(repos)} days={days} mode={'graphql' if token else 'rest'}")
    tot_f = tot_i = tot_c = rel_i = 0
    try:
        for repo in repos:
            rf, ri, rc = _ingest_releases(conn, repo, token, max_pages=2)
            rel_i += ri
            tot_c += rc
            if token and not include_prs:
                f, i, c = _ingest_issues_graphql(conn, repo, token, since_iso, max_issue_pages, extra_bots, internals)
            else:
                f, i, c = _ingest_issues_rest(conn, repo, token, since_iso, max_issue_pages, include_prs, extra_bots, internals)
            tot_f += f
            tot_i += i
            tot_c += c

            cf, ci, cc = _ingest_comments(conn, repo, token, since_iso, max_comment_pages, include_prs, extra_bots, internals)
            tot_f += cf
            tot_i += ci
            tot_c += cc

        _backfill_comment_titles(conn)
        note = f"repos={len(repos)} releases=+{rel_i} fetched={tot_f} inserted={tot_i} calls={tot_c}"
        finish_run(conn, run_id, "ok", tot_f, tot_i, tot_c, 0.0, note)
        return {"source": "github", "status": "ok", "fetched": tot_f, "inserted": tot_i, "releases_inserted": rel_i, "api_calls": tot_c, "est_cost_usd": 0.0}
    except Exception as exc:
        finish_run(conn, run_id, "error", tot_f, tot_i, tot_c, 0.0, str(exc))
        return {"source": "github", "status": "error", "error": str(exc), "fetched": tot_f, "inserted": tot_i}

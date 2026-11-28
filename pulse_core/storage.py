"""SQLite WAL + FTS5 storage layer for hermes-pulse.

Guarantees:
- Low RAM footprint (~8 MB SQLite page cache via PRAGMA cache_size = -8000).
- Durable profile-scoped storage via Hermes `plugin_data_dir("hermes-pulse")`
  when running inside Hermes (survives `hermes plugins update`), with an
  explicit path override for standalone CLI runs and unit tests.
- Guaranteed verbatim `raw_text` (never overwritten by translations).
- Canonical record IDs prevent duplicate counting across overlapping runs.
- Automatic bot & internal-handle flagging (user-configurable).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

PLUGIN_ID = "hermes-pulse"
DB_FILENAME = "pulse.db"

DEFAULT_BOT_HANDLES = frozenset({
    "automoderator",
    "dependabot[bot]",
    "github-actions[bot]",
    "codecov[bot]",
    "vercel[bot]",
    "renovate[bot]",
    "mergify[bot]",
    "linear[bot]",
    "coderabbitai[bot]",
    "greptile-apps[bot]",
    "gemini-code-assist[bot]",
    "claude[bot]",
    "copilot",
    "grok",
    "sweep-ai[bot]",
})

_INVIS = dict.fromkeys([
    0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x200E, 0x200F, 0x202A,
    0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069, 0x00AD,
], None)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,              -- canonical: gh:owner/repo#123, gh_c:12345, reddit:t3_abc, hn:12345, yt:comment_id, x:status_id
    source TEXT NOT NULL,             -- github | reddit | hackernews | youtube | x
    record_type TEXT NOT NULL,        -- issue | pr | comment | post | story | tweet
    origin_id TEXT NOT NULL,
    url TEXT NOT NULL,
    container_id TEXT,                -- repo#num, r/sub, hn_story_id, video_id, conversation_id
    container_title TEXT,
    parent_id TEXT,
    author_id TEXT,
    author_handle TEXT,
    is_bot INTEGER NOT NULL DEFAULT 0,
    is_internal INTEGER NOT NULL DEFAULT 0,
    title TEXT,
    raw_text TEXT NOT NULL,           -- guaranteed verbatim original text
    detected_lang TEXT,
    en_translation TEXT,              -- NULL unless explicitly translated
    created_at TEXT NOT NULL,         -- ISO-8601 UTC YYYY-MM-DDTHH:MM:SSZ
    iso_week TEXT NOT NULL,           -- YYYY-Www (Mon-Sun)
    ingested_at TEXT NOT NULL,
    likes INTEGER DEFAULT 0,
    replies_count INTEGER DEFAULT 0,
    extra_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_records_source_created ON records(source, created_at);
CREATE INDEX IF NOT EXISTS idx_records_week_source ON records(iso_week, source);
CREATE INDEX IF NOT EXISTS idx_records_author ON records(source, author_handle);
CREATE INDEX IF NOT EXISTS idx_records_container ON records(source, container_id);
CREATE INDEX IF NOT EXISTS idx_records_flags ON records(is_bot, is_internal);

CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(
    title,
    raw_text,
    en_translation,
    container_title,
    content='records',
    content_rowid='rowid',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS records_ai AFTER INSERT ON records BEGIN
    INSERT INTO records_fts(rowid, title, raw_text, en_translation, container_title)
    VALUES (new.rowid, COALESCE(new.title,''), COALESCE(new.raw_text,''), COALESCE(new.en_translation,''), COALESCE(new.container_title,''));
END;

CREATE TRIGGER IF NOT EXISTS records_ad AFTER DELETE ON records BEGIN
    INSERT INTO records_fts(records_fts, rowid, title, raw_text, en_translation, container_title)
    VALUES ('delete', old.rowid, COALESCE(old.title,''), COALESCE(old.raw_text,''), COALESCE(old.en_translation,''), COALESCE(old.container_title,''));
END;

CREATE TRIGGER IF NOT EXISTS records_au AFTER UPDATE ON records BEGIN
    INSERT INTO records_fts(records_fts, rowid, title, raw_text, en_translation, container_title)
    VALUES ('delete', old.rowid, COALESCE(old.title,''), COALESCE(old.raw_text,''), COALESCE(old.en_translation,''), COALESCE(old.container_title,''));
    INSERT INTO records_fts(rowid, title, raw_text, en_translation, container_title)
    VALUES (new.rowid, COALESCE(new.title,''), COALESCE(new.raw_text,''), COALESCE(new.en_translation,''), COALESCE(new.container_title,''));
END;

CREATE TABLE IF NOT EXISTS work_items (
    id TEXT PRIMARY KEY,              -- gh_rel:owner/repo@v1.0.0 or milestone:<slug>
    source TEXT NOT NULL,             -- github_release | milestone
    repo TEXT NOT NULL,
    tag_or_number TEXT NOT NULL,
    title TEXT,
    body TEXT,
    url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    iso_week TEXT NOT NULL,
    ingested_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_work_items_pub ON work_items(published_at);

CREATE TABLE IF NOT EXISTS labels (
    record_id TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    codebook_version TEXT NOT NULL,
    model TEXT NOT NULL,
    is_about_product INTEGER NOT NULL,
    is_first_hand INTEGER,
    kind TEXT,                        -- bug | feature_request | complaint | praise | question | comparison | other
    area TEXT,
    sentiment TEXT,                   -- positive | negative | mixed | neutral
    theme_slug TEXT,
    canonical_theme TEXT,
    theme_tier TEXT,                  -- curated | emerging | other | off-topic
    canonical_subtheme TEXT,
    summary_en TEXT,
    competitors_json TEXT,
    labeled_at TEXT NOT NULL,
    PRIMARY KEY (record_id, codebook_version)
);

CREATE INDEX IF NOT EXISTS idx_labels_area_kind ON labels(area, kind, sentiment);
CREATE INDEX IF NOT EXISTS idx_labels_theme ON labels(theme_slug);
CREATE INDEX IF NOT EXISTS idx_labels_canonical ON labels(canonical_theme);
CREATE INDEX IF NOT EXISTS idx_labels_tier ON labels(theme_tier);
CREATE INDEX IF NOT EXISTS idx_labels_subtheme ON labels(canonical_subtheme);

CREATE TABLE IF NOT EXISTS authors_cache (
    source TEXT NOT NULL,
    author_id TEXT NOT NULL,
    author_handle TEXT,
    display_name TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source, author_id)
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,             -- running | ok | error | skipped
    fetched_count INTEGER DEFAULT 0,
    inserted_count INTEGER DEFAULT 0,
    api_units INTEGER DEFAULT 0,
    est_cost_usd REAL DEFAULT 0.0,
    note TEXT
);

CREATE TABLE IF NOT EXISTS emerging_clusters (
    cluster_slug TEXT PRIMARY KEY,
    area TEXT NOT NULL,
    description TEXT,
    distinct_users INTEGER NOT NULL DEFAULT 0,
    records_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


def get_data_dir(override: Optional[Path] = None) -> Path:
    """Resolve the active profile's durable data directory for hermes-pulse."""
    if override is not None:
        p = Path(override)
        p.mkdir(parents=True, exist_ok=True)
        return p
    try:
        from plugins.plugin_storage import plugin_data_dir

        return plugin_data_dir(PLUGIN_ID)
    except Exception:
        fallback = Path.home() / ".hermes" / "plugin-data" / PLUGIN_ID
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def get_db_path(data_dir: Optional[Path] = None) -> Path:
    return get_data_dir(data_dir) / DB_FILENAME


def clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    return text.translate(_INVIS).strip()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_week(iso_ts: str) -> str:
    dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    y, w, _ = dt.isocalendar()
    return f"{y}-W{w:02d}"


def normalize_ts(ts) -> str:
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    s = str(ts).strip()
    if s.isdigit():
        return datetime.fromtimestamp(int(s), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def classify_author(
    handle: Optional[str],
    extra_bots: Iterable[str] = (),
    internal_handles: Iterable[str] = (),
) -> tuple[int, int]:
    h = (handle or "").strip().lower().lstrip("@")
    bots = DEFAULT_BOT_HANDLES | {b.strip().lower().lstrip("@") for b in extra_bots if b}
    internals = {i.strip().lower().lstrip("@") for i in internal_handles if i}
    is_bot = 1 if (h in bots or h.endswith("[bot]") or h.endswith("-bot")) else 0
    is_internal = 1 if h in internals else 0
    return is_bot, is_internal


def connect(
    db_path: Optional[Path] = None,
    *,
    data_dir: Optional[Path] = None,
    readonly: bool = False,
) -> sqlite3.Connection:
    path = Path(db_path) if db_path is not None else get_db_path(data_dir)
    if readonly:
        if not path.exists():
            # Initialize an empty schema once so read-only queries never crash on fresh install.
            init_conn = connect(path, readonly=False)
            init_conn.close()
        uri = f"file:{path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA cache_size = -8000")
        return conn

    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        pass
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -8000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    return conn


def upsert_record(
    conn: sqlite3.Connection,
    rec: dict,
    *,
    extra_bots: Iterable[str] = (),
    internal_handles: Iterable[str] = (),
) -> bool:
    """Insert or update a record. Returns True if newly inserted."""
    created_at = normalize_ts(rec["created_at"])
    iso_week = parse_iso_week(created_at)
    handle = (rec.get("author_handle") or "").strip() or None
    is_bot, is_internal = classify_author(handle, extra_bots=extra_bots, internal_handles=internal_handles)
    if rec.get("is_bot") is not None:
        is_bot = int(bool(rec["is_bot"]))
    if rec.get("is_internal") is not None:
        is_internal = int(bool(rec["is_internal"]))
    extra = json.dumps(rec["extra"], ensure_ascii=False, separators=(",", ":")) if rec.get("extra") else None

    cur = conn.execute("SELECT 1 FROM records WHERE id = ?", (rec["id"],))
    if cur.fetchone() is not None:
        conn.execute(
            """UPDATE records
               SET likes = MAX(COALESCE(likes, 0), ?),
                   replies_count = MAX(COALESCE(replies_count, 0), ?),
                   extra_json = COALESCE(?, extra_json)
               WHERE id = ?""",
            (int(rec.get("likes") or 0), int(rec.get("replies_count") or 0), extra, rec["id"]),
        )
        return False

    conn.execute(
        """INSERT INTO records (
            id, source, record_type, origin_id, url, container_id, container_title,
            parent_id, author_id, author_handle, is_bot, is_internal,
            title, raw_text, detected_lang, en_translation,
            created_at, iso_week, ingested_at, likes, replies_count, extra_json
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            rec["id"],
            rec["source"],
            rec["record_type"],
            str(rec["origin_id"]),
            rec["url"],
            rec.get("container_id"),
            clean_text(rec.get("container_title")),
            rec.get("parent_id"),
            rec.get("author_id"),
            handle,
            is_bot,
            is_internal,
            clean_text(rec.get("title")),
            clean_text(rec.get("raw_text")),
            rec.get("detected_lang"),
            rec.get("en_translation"),
            created_at,
            iso_week,
            utc_now_iso(),
            int(rec.get("likes") or 0),
            int(rec.get("replies_count") or 0),
            extra,
        ),
    )
    return True


def upsert_work_item(conn: sqlite3.Connection, item: dict) -> bool:
    pub = normalize_ts(item["published_at"])
    iso_week = parse_iso_week(pub)
    cur = conn.execute("SELECT 1 FROM work_items WHERE id = ?", (item["id"],))
    if cur.fetchone() is not None:
        return False
    conn.execute(
        """INSERT INTO work_items (id, source, repo, tag_or_number, title, body, url, published_at, iso_week, ingested_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            item["id"],
            item["source"],
            item["repo"],
            str(item["tag_or_number"]),
            clean_text(item.get("title")),
            clean_text(item.get("body"))[:4000],
            item["url"],
            pub,
            iso_week,
            utc_now_iso(),
        ),
    )
    return True


def start_run(conn: sqlite3.Connection, source: str, note: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO ingest_runs (source, started_at, status, note) VALUES (?,?,?,?)",
        (source, utc_now_iso(), "running", note),
    )
    conn.commit()
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    fetched: int = 0,
    inserted: int = 0,
    api_units: int = 0,
    est_cost_usd: float = 0.0,
    note: Optional[str] = None,
) -> None:
    conn.execute(
        """UPDATE ingest_runs
           SET finished_at=?, status=?, fetched_count=?, inserted_count=?,
               api_units=?, est_cost_usd=?, note=COALESCE(?, note)
           WHERE run_id=?""",
        (utc_now_iso(), status, fetched, inserted, api_units, est_cost_usd, note, run_id),
    )
    conn.commit()

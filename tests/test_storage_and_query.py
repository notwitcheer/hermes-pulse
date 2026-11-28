"""Unit tests for SQLite WAL + FTS5 storage, dedupe, bot/internal exclusion, and queries."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pulse_core.query import db_overview, release_impact, search_records, top_threads, verbatim_quotes
from pulse_core.storage import connect, upsert_record, upsert_work_item


def _seed_db(db_path: Path) -> None:
    conn = connect(db_path)
    records = [
        {
            "id": "gh:acme/widget#1",
            "source": "github",
            "record_type": "issue",
            "origin_id": "101",
            "url": "https://github.com/acme/widget/issues/1",
            "container_id": "acme/widget#1",
            "container_title": "Crash on Windows startup",
            "author_handle": "alice",
            "title": "Crash on Windows startup",
            "raw_text": "Widget crashes immediately on Windows 11 after install.",
            "created_at": "2026-10-05T10:00:00Z",
            "likes": 5,
        },
        {
            "id": "reddit:t3_abc",
            "source": "reddit",
            "record_type": "post",
            "origin_id": "t3_abc",
            "url": "https://www.reddit.com/r/selfhosted/comments/abc/",
            "container_id": "r/selfhosted",
            "container_title": "Windows crash with Widget",
            "author_handle": "bob",
            "title": "Windows crash with Widget",
            "raw_text": "Exact same Windows startup crash here on v1.0.",
            "created_at": "2026-10-10T12:00:00Z",
            "likes": 9,
        },
        {
            "id": "hn:999",
            "source": "hackernews",
            "record_type": "comment",
            "origin_id": "999",
            "url": "https://news.ycombinator.com/item?id=999",
            "container_id": "hn:900",
            "container_title": "Show HN: Widget 1.1",
            "author_handle": "carol",
            "raw_text": "Tested v1.1 on Windows 11 and startup crash is still happening for me.",
            "created_at": "2026-10-20T15:00:00Z",
            "likes": 3,
        },
        {
            "id": "gh_c:bot1",
            "source": "github",
            "record_type": "comment",
            "origin_id": "bot1",
            "url": "https://github.com/acme/widget/issues/1#bot1",
            "container_id": "acme/widget#1",
            "author_handle": "github-actions[bot]",
            "raw_text": "Automated Windows triage check.",
            "created_at": "2026-10-05T10:01:00Z",
        },
        {
            "id": "gh_c:internal1",
            "source": "github",
            "record_type": "comment",
            "origin_id": "internal1",
            "url": "https://github.com/acme/widget/issues/1#internal1",
            "container_id": "acme/widget#1",
            "author_handle": "founder_acct",
            "raw_text": "Looking into this Windows crash now.",
            "created_at": "2026-10-05T11:00:00Z",
        },
    ]
    for r in records:
        upsert_record(conn, r, internal_handles=["founder_acct"])

    # Duplicate insert should not create a second row.
    inserted_again = upsert_record(conn, records[0], internal_handles=["founder_acct"])
    assert inserted_again is False

    upsert_work_item(conn, {
        "id": "gh_rel:acme/widget@v1.1.0",
        "source": "github_release",
        "repo": "acme/widget",
        "tag_or_number": "v1.1.0",
        "title": "v1.1.0",
        "body": "Windows fixes",
        "url": "https://github.com/acme/widget/releases/tag/v1.1.0",
        "published_at": "2026-10-15T00:00:00Z",
    })
    conn.commit()
    conn.close()


def test_overview_and_filtering(tmp_path: Path) -> None:
    db_path = tmp_path / "pulse.db"
    _seed_db(db_path)

    ov = db_overview(db_path=db_path, data_dir=tmp_path)
    assert ov["totals"]["clean_records"] == 3
    assert ov["totals"]["distinct_users"] == 3
    assert ov["filtered_out"]["bot_records"] == 1
    assert ov["filtered_out"]["internal_records"] == 1
    assert ov["work_items"]["n"] == 1


def test_search_and_verbatim_quotes(tmp_path: Path) -> None:
    db_path = tmp_path / "pulse.db"
    _seed_db(db_path)

    res = search_records("Windows", db_path=db_path)
    assert res["counts"]["matched_records"] == 3
    assert res["counts"]["distinct_users"] == 3

    quotes = verbatim_quotes("Windows", db_path=db_path, resolve_x_handles=False)
    assert len(quotes) == 3
    assert all(q["en_translation"] is None for q in quotes)
    assert any("Exact same Windows startup crash" in q["verbatim_text"] for q in quotes)


def test_release_impact_by_tag_and_by_date(tmp_path: Path) -> None:
    db_path = tmp_path / "pulse.db"
    _seed_db(db_path)

    imp = release_impact("Windows", "v1.1.0", days_before=14, days_after=14, db_path=db_path)
    assert imp["before"]["counts"]["distinct_users"] == 2
    assert imp["after"]["counts"]["distinct_users"] == 1

    imp_date = release_impact("Windows", "2026-10-15", days_before=14, days_after=14, db_path=db_path)
    assert imp_date["before"]["counts"]["distinct_users"] == 2
    assert imp_date["after"]["counts"]["distinct_users"] == 1

    threads = top_threads(db_path=db_path)
    assert len(threads) == 3

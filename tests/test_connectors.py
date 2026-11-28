"""Unit tests for connectors (Hacker News HTML stripping, YouTube filter, X budget guard)."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pulse_core.config import DEFAULT_CONFIG
from pulse_core.connectors.hackernews import strip_hn_html
from pulse_core.connectors.x_api import sync_x
from pulse_core.connectors.youtube import is_relevant_video
from pulse_core.storage import connect, finish_run, start_run


def test_hn_html_strip() -> None:
    raw = "Hello &amp; welcome!<p>Check <a href=\"https://example.com\">link</a>."
    assert strip_hn_html(raw) == "Hello & welcome!\n\nCheck link."


def test_youtube_relevance_filter() -> None:
    assert is_relevant_video(
        "AcmeDB benchmark on Linux",
        "Testing AcmeDB vs SQLite",
        required_terms=["acmedb"],
        exclude_terms=["cartoon", "anvil"],
        context_terms=["database", "sql", "benchmark"],
    )
    assert not is_relevant_video(
        "Classic Acme cartoon anvil unboxing",
        "Vintage anvil review",
        required_terms=["acme"],
        exclude_terms=["cartoon", "anvil"],
        context_terms=["database", "sql", "benchmark"],
    )


def test_x_budget_guard_and_dry_run(tmp_path: Path) -> None:
    conn = connect(tmp_path / "pulse.db")
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["sources"]["x"]["enabled"] = True
    cfg["sources"]["x"]["query"] = '("AcmeDB") -is:retweet'
    cfg["sources"]["x"]["max_posts_per_run"] = 100  # $0.50 max
    cfg["sources"]["x"]["monthly_budget_usd"] = 1.00

    # Dry run succeeds under budget
    dry = sync_x(conn, cfg, bearer_token="fake-token", dry_run=True)
    assert dry["status"] == "dry_run"
    assert dry["est_run_max_usd"] == 0.5

    # Record $0.80 prior spend -> next $0.50 run must be budget_blocked
    rid = start_run(conn, "x", "prior")
    finish_run(conn, rid, "ok", 160, 160, 160, 0.80, "prior spend")

    blocked = sync_x(conn, cfg, bearer_token="fake-token", dry_run=False)
    assert blocked["status"] == "budget_blocked"
    conn.close()

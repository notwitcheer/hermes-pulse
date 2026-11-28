"""Unit tests for ctx.llm batch labeller, split-batch fallback, and emerging-spike clustering."""
from __future__ import annotations

import copy
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pulse_core.config import DEFAULT_CONFIG
from pulse_core.labeler import detect_emerging_spikes, label_unlabeled
from pulse_core.query import top_themes
from pulse_core.storage import connect, upsert_record


@dataclass
class _FakeResult:
    parsed: Any
    text: str = ""
    model: str = "fake-flash"
    usage: dict = None  # type: ignore[assignment]


class _FakeLLM:
    def __init__(self) -> None:
        self.calls = 0

    def complete_structured(self, *, instructions: str, input: list, **kwargs):
        self.calls += 1
        raw_text = input[0]["text"]
        import json

        data = json.loads(raw_text)
        if kwargs.get("purpose") == "hermes-pulse.emerging":
            rids = [d["id"] for d in data]
            return _FakeResult(
                parsed={
                    "clusters": [
                        {
                            "slug": "arm64-docker-crash",
                            "area": "install",
                            "description": "ARM64 container image fails on startup",
                            "record_ids": rids,
                        }
                    ]
                },
                usage={"total_tokens": 120},
            )

        # Simulate a malformed response on first 4-item batch to verify split-batch fallback!
        if len(data) == 4 and self.calls == 1:
            raise ValueError("simulated malformed json")

        items = []
        for row in data:
            if "unrelated" in row["text"].lower():
                items.append({
                    "id": row["id"],
                    "is_about_product": 0,
                    "is_first_hand": 0,
                    "kind": "other",
                    "area": "general",
                    "sentiment": "neutral",
                    "canonical_theme": "off-topic",
                    "theme_slug": "off-topic",
                    "summary_en": "Unrelated post.",
                    "competitors": [],
                })
            else:
                items.append({
                    "id": row["id"],
                    "is_about_product": 1,
                    "is_first_hand": 1,
                    "kind": "bug",
                    "area": "install",
                    "sentiment": "negative",
                    "canonical_theme": "other",
                    "theme_slug": "arm64-docker-crash",
                    "summary_en": "ARM64 container crashes on startup.",
                    "competitors": [],
                })
        return _FakeResult(parsed={"items": items}, usage={"total_tokens": 200})


def test_labeler_split_fallback_and_emerging_spike(tmp_path: Path) -> None:
    db_path = tmp_path / "pulse.db"
    conn = connect(db_path)
    for idx, user in enumerate(["u1", "u2", "u3"], start=1):
        upsert_record(conn, {
            "id": f"hn:{idx}",
            "source": "hackernews",
            "record_type": "comment",
            "origin_id": str(idx),
            "url": f"https://news.ycombinator.com/item?id={idx}",
            "author_handle": user,
            "raw_text": f"AcmeDB ARM64 Docker image crashes immediately (#{idx}).",
            "created_at": f"2026-11-0{idx}T10:00:00Z",
        })
    upsert_record(conn, {
        "id": "hn:4",
        "source": "hackernews",
        "record_type": "comment",
        "origin_id": "4",
        "url": "https://news.ycombinator.com/item?id=4",
        "author_handle": "u4",
        "raw_text": "Completely unrelated cooking recipe.",
        "created_at": "2026-11-04T10:00:00Z",
    })
    conn.commit()

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["project"]["name"] = "AcmeDB"
    cfg["labelling"]["batch_size"] = 4
    cfg["labelling"]["min_emerging_users"] = 3

    llm = _FakeLLM()
    res = label_unlabeled(conn, cfg, llm, data_dir=tmp_path)
    assert res["status"] == "ok"
    assert res["labeled"] == 4

    em = detect_emerging_spikes(conn, cfg, llm)
    assert em["status"] == "ok"
    assert em["clusters"] == 1
    conn.close()

    themes = top_themes(db_path=db_path)
    assert len(themes["themes"]) == 1
    assert themes["themes"][0]["bucket"] == "emerging:arm64-docker-crash"
    assert themes["themes"][0]["tier"] == "emerging"
    assert themes["themes"][0]["distinct_users"] == 3

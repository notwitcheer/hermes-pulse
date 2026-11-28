"""FastAPI TestClient tests for dashboard/plugin_api.py routes."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pulse_core import storage


def _load_api_module():
    spec = importlib.util.spec_from_file_location("pulse_plugin_api", ROOT / "dashboard" / "plugin_api.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_dashboard_routes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(storage, "get_data_dir", lambda override=None: tmp_path if override is None else Path(override))
    mod = _load_api_module()
    app = FastAPI()
    app.include_router(mod.router, prefix="/api/plugins/hermes-pulse")
    client = TestClient(app)

    # Fresh overview works on empty DB
    r = client.get("/api/plugins/hermes-pulse/overview")
    assert r.status_code == 200
    assert r.json()["totals"]["clean_records"] == 0

    # Save config via POST /config
    r = client.post("/api/plugins/hermes-pulse/config", json={
        "project": {"name": "AcmeDB", "description": "Fast embedded DB", "preset": "oss_project"},
        "sources": {
            "github": {"enabled": True, "repos": ["acme/acmedb"]},
            "hackernews": {"enabled": True, "queries": ["AcmeDB"]},
        },
        "filters": {"internal_handles": ["acme_team"]},
    })
    assert r.status_code == 200
    assert r.json()["config"]["project"]["name"] == "AcmeDB"

    # Seed one record and verify search + threads + quotes
    conn = storage.connect(tmp_path / "pulse.db")
    storage.upsert_record(conn, {
        "id": "hn:100",
        "source": "hackernews",
        "record_type": "story",
        "origin_id": "100",
        "url": "https://news.ycombinator.com/item?id=100",
        "container_id": "hn:100",
        "container_title": "AcmeDB 1.0 launch",
        "author_handle": "dev1",
        "title": "AcmeDB 1.0 launch",
        "raw_text": "Really impressed by AcmeDB latency on NVMe.",
        "created_at": "2026-11-10T10:00:00Z",
    })
    conn.commit()
    conn.close()

    r = client.get("/api/plugins/hermes-pulse/search?q=NVMe")
    assert r.status_code == 200
    assert r.json()["counts"]["distinct_users"] == 1

    r = client.get("/api/plugins/hermes-pulse/quotes?q=NVMe")
    assert r.status_code == 200
    assert r.json()["count"] == 1

    r = client.get("/api/plugins/hermes-pulse/threads")
    assert r.status_code == 200
    assert r.json()["count"] == 1

    r = client.get("/api/plugins/hermes-pulse/sync-status")
    assert r.status_code == 200
    assert r.json()["running"] is False

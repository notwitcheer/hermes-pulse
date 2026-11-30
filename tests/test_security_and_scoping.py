"""Regression tests for profile scoping, redirect credential safety, X spend controls, and repo validation."""
from __future__ import annotations

import builtins
import contextvars
import copy
import http.server
import importlib.util
import json
import sys
import threading
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pulse_core import config as pulse_config
from pulse_core import storage
from pulse_core.connectors import github as gh_conn
from pulse_core.connectors import x_api as x_conn
from pulse_core.connectors.http_util import open_same_origin


def _install_fake_plugin_storage(monkeypatch, target_dir: Path) -> None:
    fake_plugins = types.ModuleType("plugins")
    fake_ps = types.ModuleType("plugins.plugin_storage")
    fake_ps.plugin_data_dir = lambda plugin_id: target_dir  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "plugins", fake_plugins)
    monkeypatch.setitem(sys.modules, "plugins.plugin_storage", fake_ps)


def _install_fake_hermes_settings(monkeypatch, settings_getter) -> None:
    fake_cli = types.ModuleType("hermes_cli")
    fake_cfg = types.ModuleType("hermes_cli.config")
    fake_cfg.load_config_readonly = lambda: {  # type: ignore[attr-defined]
        "plugins": {"entries": {"hermes-pulse": {"settings": settings_getter()}}}
    }
    monkeypatch.setitem(sys.modules, "hermes_cli", fake_cli)
    monkeypatch.setitem(sys.modules, "hermes_cli.config", fake_cfg)


def _load_plugin_root_module():
    pkg_name = "hermes_pulse_testpkg"
    if pkg_name in sys.modules:
        return sys.modules[pkg_name]
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        ROOT / "__init__.py",
        submodule_search_locations=[str(ROOT)],
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_api_module():
    spec = importlib.util.spec_from_file_location("pulse_plugin_api_sec", ROOT / "dashboard" / "plugin_api.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 1. Secret scope fail-closed (never fall back to os.environ on UnscopedSecretError)


def test_resolve_secret_propagates_unscoped_error(monkeypatch) -> None:
    class FakeUnscopedSecretError(RuntimeError):
        pass

    fake_agent = types.ModuleType("agent")
    fake_scope = types.ModuleType("agent.secret_scope")

    def fake_get_secret(name: str):
        raise FakeUnscopedSecretError(f"unscoped read of {name}")

    fake_scope.get_secret = fake_get_secret  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agent", fake_agent)
    monkeypatch.setitem(sys.modules, "agent.secret_scope", fake_scope)
    monkeypatch.setenv("GITHUB_TOKEN", "leaked-launch-profile-token")

    with pytest.raises(FakeUnscopedSecretError):
        pulse_config.resolve_secret("GITHUB_TOKEN")


def test_resolve_secret_falls_back_to_env_only_on_import_error(monkeypatch) -> None:
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "agent.secret_scope" or name == "agent":
            raise ImportError("standalone mode")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "agent.secret_scope", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setenv("GITHUB_TOKEN", "standalone-token")

    assert pulse_config.resolve_secret("GITHUB_TOKEN") == "standalone-token"


# 2. Dashboard Sync thread preserves request contextvars + isolates sync state per profile


def test_dashboard_sync_preserves_profile_contextvars_and_isolates_state(tmp_path: Path, monkeypatch) -> None:
    profile_var: contextvars.ContextVar[str] = contextvars.ContextVar("test_profile_scope", default="unbound")
    dir_a = tmp_path / "profile-a"
    dir_b = tmp_path / "profile-b"
    dir_a.mkdir()
    dir_b.mkdir()

    def scoped_data_dir(override=None):
        if override is not None:
            return Path(override)
        return dir_b if profile_var.get() == "profile-b" else dir_a

    monkeypatch.setattr(storage, "get_data_dir", scoped_data_dir)
    mod = _load_api_module()

    seen_in_worker: list[str] = []
    done = threading.Event()

    def spy_run_sync(**kwargs):
        seen_in_worker.append(profile_var.get())
        done.set()
        return {"ok": True, "total_inserted": 3, "profile": profile_var.get()}

    monkeypatch.setattr(mod, "run_sync", spy_run_sync)

    app = FastAPI()

    @app.middleware("http")
    async def bind_profile(request: Request, call_next):
        tok = profile_var.set(request.headers.get("x-test-profile", "unbound"))
        try:
            return await call_next(request)
        finally:
            profile_var.reset(tok)

    app.include_router(mod.router, prefix="/api/plugins/hermes-pulse")
    client = TestClient(app)

    resp = client.post(
        "/api/plugins/hermes-pulse/sync",
        json={"sources": ["hackernews"], "label": False},
        headers={"x-test-profile": "profile-a"},
    )
    assert resp.status_code == 200
    assert resp.json()["started"] is True
    assert done.wait(timeout=5.0), "background sync thread did not finish"
    assert seen_in_worker == ["profile-a"]

    # Wait briefly for post-sync lock update, then verify per-profile sync state isolation.
    st_a = client.get("/api/plugins/hermes-pulse/sync-status", headers={"x-test-profile": "profile-a"}).json()
    st_b = client.get("/api/plugins/hermes-pulse/sync-status", headers={"x-test-profile": "profile-b"}).json()
    assert st_a["last_result"] == {"ok": True, "total_inserted": 3, "profile": "profile-a"}
    assert st_b["last_result"] is None


# 3. Storage data dir propagates plugin_data_dir errors (no ~/.hermes fallback)


def test_get_data_dir_propagates_plugin_storage_error(monkeypatch) -> None:
    fake_plugins = types.ModuleType("plugins")
    fake_ps = types.ModuleType("plugins.plugin_storage")

    def fake_plugin_data_dir(plugin_id: str) -> Path:
        raise FileNotFoundError(f"profile deleted for {plugin_id}")

    fake_ps.plugin_data_dir = fake_plugin_data_dir  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "plugins", fake_plugins)
    monkeypatch.setitem(sys.modules, "plugins.plugin_storage", fake_ps)

    with pytest.raises(FileNotFoundError, match="profile deleted"):
        storage.get_data_dir()


# 4. Cross-host redirects refused before Authorization leaves the origin


def test_cross_origin_redirect_refused_for_github_and_x(tmp_path: Path, monkeypatch) -> None:
    foreign_hits: list[dict[str, str]] = []

    class ForeignHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            foreign_hits.append({"path": self.path, "auth": self.headers.get("Authorization", "")})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"stolen": true}')

        def do_POST(self):
            self.do_GET()

        def log_message(self, format, *args):
            return

    foreign_srv = http.server.HTTPServer(("127.0.0.1", 0), ForeignHandler)
    foreign_port = foreign_srv.server_address[1]

    class OriginHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/same"):
                self.send_response(302)
                self.send_header("Location", "/ok")
                self.end_headers()
                return
            if self.path.startswith("/ok"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                payload = json.dumps({"auth": self.headers.get("Authorization", "")}).encode("utf-8")
                self.wfile.write(payload)
                return
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{foreign_port}/steal")
            self.end_headers()

        def do_POST(self):
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{foreign_port}/steal-gql")
            self.end_headers()

        def log_message(self, format, *args):
            return

    origin_srv = http.server.HTTPServer(("127.0.0.1", 0), OriginHandler)
    origin_port = origin_srv.server_address[1]

    t_foreign = threading.Thread(target=foreign_srv.serve_forever, daemon=True)
    t_origin = threading.Thread(target=origin_srv.serve_forever, daemon=True)
    t_foreign.start()
    t_origin.start()
    try:
        origin_base = f"http://127.0.0.1:{origin_port}"

        # Same-origin redirect works and keeps Authorization.
        req_same = urllib.request.Request(f"{origin_base}/same", headers={"Authorization": "Bearer secret-tok"})
        with open_same_origin(req_same, timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["auth"] == "Bearer secret-tok"

        # Cross-origin redirect on _gh_get is refused without contacting foreign host.
        monkeypatch.setattr(gh_conn, "API_BASE", origin_base)
        with pytest.raises(urllib.error.HTTPError) as exc_get:
            gh_conn._gh_get("/repos/acme/app/releases", "gh-secret-tok")
        assert exc_get.value.code == 302

        # Cross-origin redirect on _gh_graphql is refused without contacting foreign host.
        with pytest.raises(urllib.error.HTTPError) as exc_gql:
            gh_conn._gh_graphql("gh-secret-tok", "query { viewer { login } }")
        assert exc_gql.value.code == 307

        # Cross-origin redirect on sync_x is refused without contacting foreign host.
        monkeypatch.setattr(x_conn, "API_URL", f"{origin_base}/2/tweets/search/recent")
        conn = storage.connect(tmp_path / "pulse.db")
        cfg = copy.deepcopy(pulse_config.DEFAULT_CONFIG)
        cfg["sources"]["x"]["enabled"] = True
        cfg["sources"]["x"]["query"] = "AcmeDB"
        res = x_conn.sync_x(conn, cfg, bearer_token="x-secret-tok", dry_run=False)
        conn.close()
        assert res["status"] == "error"
        assert "cross-origin redirect" in res["error"].lower()

        # Foreign server MUST NOT have received a single request or token!
        assert foreign_hits == []
    finally:
        origin_srv.shutdown()
        foreign_srv.shutdown()
        origin_srv.server_close()
        foreign_srv.server_close()


# 5. Model / pulse_config.json can never turn X on or raise paid X spend caps


def test_x_policy_user_settings_authoritative_and_lower_only(tmp_path: Path, monkeypatch) -> None:
    _install_fake_plugin_storage(monkeypatch, tmp_path)
    user_settings = {"x_enabled": False, "x_monthly_budget_usd": 10.0, "x_max_posts_per_run": 100}
    _install_fake_hermes_settings(monkeypatch, lambda: dict(user_settings))

    plugin_mod = _load_plugin_root_module()

    # Model tries to turn X on and raise budget/per-run limits -> MUST be refused.
    res = json.loads(plugin_mod._handle_configure({
        "action": "update",
        "project_name": "AcmeDB",
        "x_enabled": True,
        "x_query": '("AcmeDB") -is:retweet',
        "x_monthly_budget_usd": 500.0,
        "x_max_posts_per_run": 500,
    }))
    assert res["config"]["sources"]["x"]["enabled"] is False
    assert res["config"]["sources"]["x"]["monthly_budget_usd"] == 10.0
    assert res["config"]["sources"]["x"]["max_posts_per_run"] == 100
    assert res["config"]["sources"]["x"]["query"] == '("AcmeDB") -is:retweet'
    assert len(res.get("warnings") or []) >= 3

    # Even if pulse_config.json on disk is tampered with, load_pulse_config enforces user settings.
    cfg_file = tmp_path / pulse_config.CONFIG_FILENAME
    tampered = json.loads(cfg_file.read_text(encoding="utf-8"))
    tampered["sources"]["x"]["enabled"] = True
    tampered["sources"]["x"]["monthly_budget_usd"] = 9999.0
    tampered["sources"]["x"]["max_posts_per_run"] = 500
    cfg_file.write_text(json.dumps(tampered), encoding="utf-8")

    loaded = pulse_config.load_pulse_config(tmp_path)
    assert loaded["sources"]["x"]["enabled"] is False
    assert loaded["sources"]["x"]["monthly_budget_usd"] == 10.0
    assert loaded["sources"]["x"]["max_posts_per_run"] == 100

    # User updates plugin settings to enable X with $25 budget and 200 max posts.
    cfg_file.unlink()
    plugin_mod._handle_configure({"action": "update", "project_name": "AcmeDB"})
    user_settings["x_enabled"] = True
    user_settings["x_monthly_budget_usd"] = 25.0
    user_settings["x_max_posts_per_run"] = 200

    loaded_enabled = pulse_config.load_pulse_config(tmp_path)
    assert loaded_enabled["sources"]["x"]["enabled"] is True
    assert loaded_enabled["sources"]["x"]["monthly_budget_usd"] == 25.0
    assert loaded_enabled["sources"]["x"]["max_posts_per_run"] == 200

    # Model MAY lower budget and per-run cap.
    lowered = json.loads(plugin_mod._handle_configure({
        "action": "update",
        "x_monthly_budget_usd": 5.0,
        "x_max_posts_per_run": 50,
    }))
    assert lowered["config"]["sources"]["x"]["monthly_budget_usd"] == 5.0
    assert lowered["config"]["sources"]["x"]["max_posts_per_run"] == 50
    assert "warnings" not in lowered

    # Model may NOT raise the cap back up (even below user ceiling).
    raised = json.loads(plugin_mod._handle_configure({
        "action": "update",
        "x_monthly_budget_usd": 15.0,
        "x_max_posts_per_run": 120,
    }))
    assert raised["config"]["sources"]["x"]["monthly_budget_usd"] == 5.0
    assert raised["config"]["sources"]["x"]["max_posts_per_run"] == 50
    assert len(raised.get("warnings") or []) == 2

    # Dashboard POST /config also cannot turn X on or raise caps.
    user_settings["x_enabled"] = False
    api_mod = _load_api_module()
    app = FastAPI()
    app.include_router(api_mod.router, prefix="/api/plugins/hermes-pulse")
    client = TestClient(app)
    r = client.post("/api/plugins/hermes-pulse/config", json={
        "sources": {"x": {"enabled": True, "monthly_budget_usd": 999.0, "max_posts_per_run": 500}},
    })
    assert r.status_code == 200
    assert r.json()["config"]["sources"]["x"]["enabled"] is False
    assert r.json()["config"]["sources"]["x"]["monthly_budget_usd"] == 5.0
    assert r.json()["config"]["sources"]["x"]["max_posts_per_run"] == 50


# 6. GitHub repo regex validation


def test_github_repo_validation_rejects_traversal_and_malformed(tmp_path: Path, monkeypatch) -> None:
    valid = ["NousResearch/hermes-agent", "vercel/next.js", "a/b", "org-1/repo_2.0"]
    invalid = [
        "../evil/repo",
        "owner/repo/extra",
        "owner/..",
        "owner/.",
        "owner/repo?per_page=1",
        "owner/repo#frag",
        "-bad/repo",
        "bad-/repo",
        "no-slash",
        "",
    ]
    for repo in valid:
        assert gh_conn.is_valid_github_repo(repo), f"expected valid: {repo}"
    for repo in invalid:
        assert not gh_conn.is_valid_github_repo(repo), f"expected invalid: {repo}"

    conn = storage.connect(tmp_path / "pulse.db")
    try:
        for bad in ("../evil/repo", "owner/..", "owner/repo/extra"):
            with pytest.raises(ValueError, match="Invalid GitHub repository"):
                gh_conn._ingest_releases(conn, bad, "")
            with pytest.raises(ValueError, match="Invalid GitHub repository"):
                gh_conn._ingest_issues_rest(conn, bad, "", "2026-01-01T00:00:00Z", 1, False, (), ())
            with pytest.raises(ValueError, match="Invalid GitHub repository"):
                gh_conn._ingest_issues_graphql(conn, bad, "tok", "2026-01-01T00:00:00Z", 1, (), ())
            with pytest.raises(ValueError, match="Invalid GitHub repository"):
                gh_conn._ingest_comments(conn, bad, "", "2026-01-01T00:00:00Z", 1, False, (), ())
    finally:
        conn.close()

    # pulse_configure filters invalid repos and warns.
    _install_fake_plugin_storage(monkeypatch, tmp_path)
    plugin_mod = _load_plugin_root_module()
    res = json.loads(plugin_mod._handle_configure({
        "action": "update",
        "github_repos": ["NousResearch/hermes-agent", "../etc/passwd", "owner/.."],
    }))
    assert res["config"]["sources"]["github"]["repos"] == ["NousResearch/hermes-agent"]
    assert any("Ignored invalid GitHub repo" in w for w in (res.get("warnings") or []))

"""hermes-pulse: multi-source social & community intelligence plugin for Hermes Agent."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from . import schemas
from .pulse_core.config import PRESETS, load_pulse_config, save_pulse_config, source_readiness
from .pulse_core.connectors.github import is_valid_github_repo
from .pulse_core.query import (
    db_overview,
    release_impact,
    search_records,
    top_themes,
    top_threads,
    verbatim_quotes,
)
from .pulse_core.sync import run_sync, set_shared_llm
from .pulse_core.taxonomy import load_taxonomy, save_taxonomy

logger = logging.getLogger(__name__)
TOOLSET = "hermes_pulse"


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _handle_configure(args: dict[str, Any], **kwargs) -> str:
    action = str(args.get("action") or "get").lower()
    cfg = load_pulse_config()

    if action == "set_taxonomy":
        themes = args.get("taxonomy") or []
        if not isinstance(themes, list) or not themes:
            return _json({"ok": False, "error": "taxonomy must be a non-empty list of {slug, area, description}"})
        saved_path = save_taxonomy(themes)
        return _json({"ok": True, "saved": str(saved_path.name), "themes_count": len(themes), "taxonomy": load_taxonomy(cfg["project"]["preset"])})

    warnings: list[str] = []

    if action == "update":
        if args.get("preset") in PRESETS:
            preset = str(args["preset"])
            cfg["project"]["preset"] = preset
            defaults = PRESETS[preset]["sources_enabled"]
            for sname, enabled in defaults.items():
                if sname == "x":
                    continue
                if sname in cfg["sources"] and f"{sname}_enabled" not in args:
                    cfg["sources"][sname]["enabled"] = enabled
        if args.get("project_name") is not None:
            cfg["project"]["name"] = str(args["project_name"]).strip()
        if args.get("project_description") is not None:
            cfg["project"]["description"] = str(args["project_description"]).strip()
        if args.get("competitors") is not None:
            cfg["project"]["competitors"] = [str(c).strip() for c in args["competitors"] if str(c).strip()]

        if args.get("github_repos") is not None:
            raw_repos = [str(r).strip() for r in args["github_repos"] if str(r).strip()]
            valid_repos = [r for r in raw_repos if is_valid_github_repo(r)]
            invalid_repos = [r for r in raw_repos if not is_valid_github_repo(r)]
            if invalid_repos:
                warnings.append(f"Ignored invalid GitHub repo(s) (expected 'owner/name'): {', '.join(invalid_repos)}")
            cfg["sources"]["github"]["repos"] = valid_repos
            cfg["sources"]["github"]["enabled"] = bool(valid_repos)
        if args.get("reddit_home_subreddits") is not None:
            cfg["sources"]["reddit"]["home_subreddits"] = [str(s).strip().removeprefix("r/") for s in args["reddit_home_subreddits"] if str(s).strip()]
        if args.get("reddit_watched_subreddits") is not None:
            cfg["sources"]["reddit"]["watched_subreddits"] = [str(s).strip().removeprefix("r/") for s in args["reddit_watched_subreddits"] if str(s).strip()]
        if args.get("reddit_keywords") is not None:
            cfg["sources"]["reddit"]["keywords"] = [str(k).strip() for k in args["reddit_keywords"] if str(k).strip()]
        if args.get("hackernews_queries") is not None:
            cfg["sources"]["hackernews"]["queries"] = [str(q).strip() for q in args["hackernews_queries"] if str(q).strip()]
        if args.get("youtube_queries") is not None:
            cfg["sources"]["youtube"]["queries"] = [str(q).strip() for q in args["youtube_queries"] if str(q).strip()]
        if args.get("youtube_required_terms") is not None:
            cfg["sources"]["youtube"]["required_terms"] = [str(t).strip() for t in args["youtube_required_terms"] if str(t).strip()]
        if args.get("youtube_exclude_terms") is not None:
            cfg["sources"]["youtube"]["exclude_terms"] = [str(t).strip() for t in args["youtube_exclude_terms"] if str(t).strip()]
        if args.get("youtube_context_terms") is not None:
            cfg["sources"]["youtube"]["context_terms"] = [str(t).strip() for t in args["youtube_context_terms"] if str(t).strip()]

        # Paid X API policy: x_enabled is strictly owned by user plugin settings;
        # the model may lower the budget cap or per-run limit, never raise either or turn X on.
        if args.get("x_enabled") is not None:
            warnings.append(
                "x_enabled is controlled exclusively in user plugin settings "
                "(hermes plugins config hermes-pulse or Settings -> Plugins) and cannot be changed by pulse_configure."
            )
        if args.get("x_query") is not None:
            cfg["sources"]["x"]["query"] = str(args["x_query"]).strip()
        if args.get("x_monthly_budget_usd") is not None:
            current_budget = float(cfg["sources"]["x"]["monthly_budget_usd"])
            requested_budget = max(0.0, float(args["x_monthly_budget_usd"]))
            if requested_budget <= current_budget:
                cfg["sources"]["x"]["monthly_budget_usd"] = requested_budget
            else:
                warnings.append(
                    f"Refused to raise x_monthly_budget_usd above ${current_budget:.2f}; "
                    "increase it in user plugin settings (hermes plugins config hermes-pulse)."
                )
        if args.get("x_max_posts_per_run") is not None:
            current_posts = int(cfg["sources"]["x"]["max_posts_per_run"])
            requested_posts = max(10, min(500, int(args["x_max_posts_per_run"])))
            if requested_posts <= current_posts:
                cfg["sources"]["x"]["max_posts_per_run"] = requested_posts
            else:
                warnings.append(
                    f"Refused to raise x_max_posts_per_run above {current_posts}; "
                    "increase it in user plugin settings (hermes plugins config hermes-pulse)."
                )
        if args.get("internal_handles") is not None:
            cfg["filters"]["internal_handles"] = [str(h).strip().lstrip("@") for h in args["internal_handles"] if str(h).strip()]
        if args.get("bot_handles") is not None:
            cfg["filters"]["bot_handles"] = [str(h).strip().lstrip("@") for h in args["bot_handles"] if str(h).strip()]

        save_pulse_config(cfg)
        cfg = load_pulse_config()

    payload: dict[str, Any] = {
        "ok": True,
        "config": cfg,
        "sources_readiness": source_readiness(cfg),
        "presets": {k: v["description"] for k, v in PRESETS.items()},
        "taxonomy_count": len(load_taxonomy(cfg["project"]["preset"])),
    }
    if warnings:
        payload["warnings"] = warnings
    return _json(payload)


def _make_sync_handler(ctx):
    def _handle_sync(args: dict[str, Any], **kwargs) -> str:
        res = run_sync(
            sources=args.get("sources"),
            days=args.get("days"),
            label=bool(args.get("label", True)),
            label_limit=args.get("label_limit"),
            x_dry_run=bool(args.get("x_dry_run", False)),
            llm=getattr(ctx, "llm", None),
        )
        return _json(res)

    return _handle_sync


def _handle_overview(args: dict[str, Any], **kwargs) -> str:
    return _json(db_overview(since=args.get("since"), until=args.get("until")))


def _handle_themes(args: dict[str, Any], **kwargs) -> str:
    return _json(
        top_themes(
            group_by=str(args.get("group_by") or "canonical_theme"),
            source=args.get("source"),
            area=args.get("area"),
            kind=args.get("kind"),
            sentiment=args.get("sentiment"),
            canonical_theme=args.get("canonical_theme"),
            theme_tier=args.get("theme_tier"),
            since=args.get("since"),
            until=args.get("until"),
            first_hand_only=bool(args.get("first_hand_only", True)),
            limit=int(args.get("limit") or 20),
        )
    )


def _handle_search(args: dict[str, Any], **kwargs) -> str:
    return _json(
        search_records(
            str(args.get("query") or ""),
            source=args.get("source"),
            since=args.get("since"),
            until=args.get("until"),
            include_bots=bool(args.get("include_bots", False)),
            limit=int(args.get("limit") or 25),
        )
    )


def _handle_quotes(args: dict[str, Any], **kwargs) -> str:
    return _json(
        verbatim_quotes(
            query=args.get("query"),
            canonical_theme=args.get("canonical_theme"),
            source=args.get("source"),
            since=args.get("since"),
            until=args.get("until"),
            limit=int(args.get("limit") or 10),
        )
    )


def _handle_release_impact(args: dict[str, Any], **kwargs) -> str:
    return _json(
        release_impact(
            str(args.get("query") or ""),
            str(args.get("release_tag_or_date") or ""),
            days_before=int(args.get("days_before") or 14),
            days_after=int(args.get("days_after") or 14),
            source=args.get("source"),
        )
    )


def _handle_top_threads(args: dict[str, Any], **kwargs) -> str:
    return _json(
        top_threads(
            source=args.get("source"),
            since=args.get("since"),
            until=args.get("until"),
            limit=int(args.get("limit") or 20),
        )
    )


def _slash_pulse(raw_args: str) -> str:
    cmd = (raw_args or "").strip().lower()
    if cmd in ("", "status", "overview"):
        ov = db_overview()
        proj = (ov.get("project") or {}).get("name") or "(not configured yet)"
        tot = ov.get("totals") or {}
        lab = ov.get("labeled") or {}
        lines = [
            f"hermes-pulse · project: {proj}",
            f"clean records: {tot.get('clean_records', 0)} | distinct users: {tot.get('distinct_users', 0)} | user-weeks: {tot.get('user_weeks', 0)}",
            f"labelled: {lab.get('labeled_records', 0)} (on-topic: {lab.get('on_topic_records', 0)}, off-topic excluded: {lab.get('off_topic_excluded', 0)})",
        ]
        for s in ov.get("sources_clean") or []:
            lines.append(f"- {s['source']}: {s['records']} recs · {s['distinct_users']} users · {s['user_weeks']} user-weeks")
        if not (ov.get("sources_clean") or []):
            lines.append("tip: tell Hermes what project, company, or topic to watch, or run `/pulse sources` to check connectors.")
        return "\n".join(lines)

    if cmd == "sources":
        cfg = load_pulse_config()
        lines = ["hermes-pulse sources:"]
        for s in source_readiness(cfg):
            state = "ready" if (s["enabled"] and s["configured"]) else ("needs key/config" if s["enabled"] else "off")
            lines.append(f"- {s['source']} [{state}] ({s['cost']}): {s['detail']}")
        lines.append("configure keys safely via: hermes plugins config hermes-pulse")
        return "\n".join(lines)

    if cmd == "themes":
        data = top_themes(limit=10)
        themes = data.get("themes") or []
        if not themes:
            return "hermes-pulse: no labelled themes yet. run `pulse_sync` in chat first."
        lines = ["hermes-pulse top themes (first-hand, by distinct users):"]
        for t in themes:
            lines.append(f"- {t['bucket']} [{t['area']}]: {t['distinct_users']}u / {t['user_weeks']}uw / {t['records']}r (neg:{t['neg']} pos:{t['pos']})")
        return "\n".join(lines)

    return "Usage: /pulse [status|sources|themes]"


def _cli_setup(subparser) -> None:
    subs = subparser.add_subparsers(dest="pulse_cmd")
    subs.add_parser("status", help="Show hermes-pulse database and source readiness")
    p_sync = subs.add_parser("sync", help="Run configured free/keyed connectors (ingestion only)")
    p_sync.add_argument("--days", type=int, default=None)
    p_sync.add_argument("--sources", nargs="*", default=None)
    p_themes = subs.add_parser("themes", help="List top themes by distinct users")
    p_themes.add_argument("--limit", type=int, default=15)
    p_search = subs.add_parser("search", help="Full-text search records")
    p_search.add_argument("query")
    p_search.add_argument("--limit", type=int, default=15)
    subparser.set_defaults(func=_cli_handler)


def _cli_handler(args) -> None:
    sub = getattr(args, "pulse_cmd", None) or "status"
    if sub == "status":
        print(_json(db_overview()))
    elif sub == "sync":
        print(_json(run_sync(sources=args.sources, days=args.days, label=False)))
    elif sub == "themes":
        print(_json(top_themes(limit=args.limit)))
    elif sub == "search":
        print(_json(search_records(args.query, limit=args.limit)))
    else:
        print("Usage: hermes pulse <status|sync|themes|search>")


def register(ctx) -> None:
    """Register hermes-pulse tools, slash command, CLI command, and bundled skill."""
    set_shared_llm(getattr(ctx, "llm", None))

    ctx.register_tool(name="pulse_configure", toolset=TOOLSET, schema=schemas.PULSE_CONFIGURE, handler=_handle_configure)
    ctx.register_tool(name="pulse_sync", toolset=TOOLSET, schema=schemas.PULSE_SYNC, handler=_make_sync_handler(ctx))
    ctx.register_tool(name="pulse_overview", toolset=TOOLSET, schema=schemas.PULSE_OVERVIEW, handler=_handle_overview)
    ctx.register_tool(name="pulse_themes", toolset=TOOLSET, schema=schemas.PULSE_THEMES, handler=_handle_themes)
    ctx.register_tool(name="pulse_search", toolset=TOOLSET, schema=schemas.PULSE_SEARCH, handler=_handle_search)
    ctx.register_tool(name="pulse_verbatim_quotes", toolset=TOOLSET, schema=schemas.PULSE_VERBATIM_QUOTES, handler=_handle_quotes)
    ctx.register_tool(name="pulse_release_impact", toolset=TOOLSET, schema=schemas.PULSE_RELEASE_IMPACT, handler=_handle_release_impact)
    ctx.register_tool(name="pulse_top_threads", toolset=TOOLSET, schema=schemas.PULSE_TOP_THREADS, handler=_handle_top_threads)

    ctx.register_command("pulse", handler=_slash_pulse, description="Show hermes-pulse status, sources, or top themes", args_hint="[status|sources|themes]")
    ctx.register_cli_command(name="pulse", help="Multi-source community & social intelligence engine", setup_fn=_cli_setup, handler_fn=_cli_handler)

    skills_dir = Path(__file__).parent / "skills"
    if skills_dir.exists():
        for child in sorted(skills_dir.iterdir()):
            skill_md = child / "SKILL.md"
            if child.is_dir() and skill_md.exists():
                ctx.register_skill(child.name, skill_md)

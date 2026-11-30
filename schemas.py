"""JSON tool schemas for the hermes-pulse Hermes Agent plugin."""
from __future__ import annotations

PULSE_CONFIGURE = {
    "name": "pulse_configure",
    "description": (
        "View or update the hermes-pulse tracking configuration for any project, product, company, "
        "or topic. Supports setting starter presets (oss_project, product_brand, topic_radar), "
        "GitHub repos, Reddit home/watched subreddits & keywords, Hacker News queries, YouTube "
        "queries & relevance filters, optional X API v2 query & monthly USD budget cap, bot/internal "
        "handle filters, and custom Tier-1 taxonomy themes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["get", "update", "set_taxonomy"],
                "description": "'get' returns current config + source readiness + active taxonomy; 'update' merges provided fields; 'set_taxonomy' replaces custom Tier-1 themes.",
                "default": "get",
            },
            "project_name": {"type": "string", "description": "Name of the project, brand, or topic being tracked."},
            "project_description": {"type": "string", "description": "Short 1-2 sentence description used to guide the LLM labeller."},
            "preset": {
                "type": "string",
                "enum": ["oss_project", "product_brand", "topic_radar"],
                "description": "Starter preset for default taxonomy and source defaults.",
            },
            "competitors": {"type": "array", "items": {"type": "string"}, "description": "Competitors/alternatives to highlight during labelling."},
            "github_repos": {"type": "array", "items": {"type": "string"}, "description": "GitHub repos in 'owner/repo' format (e.g. ['org/project'])."},
            "reddit_home_subreddits": {"type": "array", "items": {"type": "string"}, "description": "Home subreddits ingested in full (posts + comments)."},
            "reddit_watched_subreddits": {"type": "array", "items": {"type": "string"}, "description": "Broader subreddits filtered by reddit_keywords."},
            "reddit_keywords": {"type": "array", "items": {"type": "string"}, "description": "Keywords matched on watched subreddits."},
            "hackernews_queries": {"type": "array", "items": {"type": "string"}, "description": "Algolia HN search queries ($0, zero API key)."},
            "youtube_queries": {"type": "array", "items": {"type": "string"}, "description": "YouTube search queries (requires YOUTUBE_API_KEY)."},
            "youtube_required_terms": {"type": "array", "items": {"type": "string"}, "description": "Terms that must appear in YouTube video title/description."},
            "youtube_exclude_terms": {"type": "array", "items": {"type": "string"}, "description": "Noise terms to exclude unless youtube_context_terms match."},
            "youtube_context_terms": {"type": "array", "items": {"type": "string"}, "description": "Disambiguating context terms for YouTube filtering."},
            "x_query": {"type": "string", "description": "Official X API v2 search query (exclude retweets with -is:retweet). X must be enabled by the user in plugin settings."},
            "x_monthly_budget_usd": {"type": "number", "description": "Optional lower-only override for the 30-day USD X budget cap (may lower, never raise above user plugin settings)."},
            "x_max_posts_per_run": {"type": "integer", "description": "Optional lower-only override for X max posts per sync (may lower, never raise above user plugin settings)."},
            "internal_handles": {"type": "array", "items": {"type": "string"}, "description": "Team/official handles excluded from external distinct-user counts."},
            "bot_handles": {"type": "array", "items": {"type": "string"}, "description": "Extra bot handles to exclude from counts."},
            "taxonomy": {
                "type": "array",
                "description": "Custom Tier-1 themes list (used with action='set_taxonomy').",
                "items": {
                    "type": "object",
                    "properties": {
                        "slug": {"type": "string"},
                        "area": {"type": "string"},
                        "description": {"type": "string"},
                    },
                    "required": ["slug", "area", "description"],
                },
            },
        },
    },
}

PULSE_SYNC = {
    "name": "pulse_sync",
    "description": (
        "Ingest new public posts/comments from configured sources (Reddit, Hacker News, GitHub, "
        "YouTube, optional X API v2) into the local SQLite database and classify unlabeled records "
        "using Hermes's built-in ctx.llm (zero extra LLM key required)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "sources": {
                "type": "array",
                "items": {"type": "string", "enum": ["reddit", "hackernews", "github", "youtube", "x"]},
                "description": "Subset of sources to sync. Omit to sync all configured/enabled sources.",
            },
            "days": {"type": "integer", "description": "Lookback window in days (default from config, usually 14)."},
            "label": {"type": "boolean", "default": True, "description": "Run ctx.llm labelling + emerging-spike clustering after ingestion."},
            "label_limit": {"type": "integer", "description": "Max unlabeled records to classify in this run."},
            "x_dry_run": {"type": "boolean", "default": False, "description": "Preview X API v2 estimated cost and checkpoint without billing."},
        },
    },
}

PULSE_OVERVIEW = {
    "name": "pulse_overview",
    "description": (
        "Show hermes-pulse database health: clean record counts, distinct users, and user-weeks "
        "per source, source key readiness, X 30-day spend vs cap, tracked releases, and recent runs."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "since": {"type": "string", "description": "Optional ISO start timestamp or YYYY-MM-DD."},
            "until": {"type": "string", "description": "Optional ISO end timestamp or YYYY-MM-DD."},
        },
    },
}

PULSE_THEMES = {
    "name": "pulse_themes",
    "description": (
        "Rank LLM-labelled community themes, emerging spikes, sub-themes, areas, or kinds by "
        "distinct users and user-weeks (bots, internal accounts, and off-topic items excluded)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "group_by": {
                "type": "string",
                "enum": ["canonical_theme", "subtheme", "theme_slug", "area", "kind"],
                "default": "canonical_theme",
            },
            "source": {"type": "string", "enum": ["reddit", "hackernews", "github", "youtube", "x"]},
            "area": {"type": "string"},
            "kind": {"type": "string", "enum": ["bug", "feature_request", "complaint", "praise", "question", "comparison", "other"]},
            "sentiment": {"type": "string", "enum": ["positive", "negative", "mixed", "neutral"]},
            "canonical_theme": {"type": "string", "description": "Filter to one Tier-1 theme slug (great for drilling down with group_by='subtheme')."},
            "theme_tier": {"type": "string", "enum": ["curated", "emerging", "other"]},
            "since": {"type": "string"},
            "until": {"type": "string"},
            "first_hand_only": {"type": "boolean", "default": True},
            "limit": {"type": "integer", "default": 20},
        },
    },
}

PULSE_SEARCH = {
    "name": "pulse_search",
    "description": (
        "Full-text FTS5 search across all ingested sources with distinct-user and user-week counts. "
        "Excludes bots and internal handles by default."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Keyword or FTS5 boolean query (e.g. 'crash OR hang')."},
            "source": {"type": "string", "enum": ["reddit", "hackernews", "github", "youtube", "x"]},
            "since": {"type": "string"},
            "until": {"type": "string"},
            "include_bots": {"type": "boolean", "default": False},
            "limit": {"type": "integer", "default": 25},
        },
        "required": ["query"],
    },
}

PULSE_VERBATIM_QUOTES = {
    "name": "pulse_verbatim_quotes",
    "description": (
        "Return guaranteed verbatim user quotes (raw_text untouched, never substituting translations) "
        "matching a search query or canonical_theme, with source URL, author, and timestamp."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "FTS5 search query (optional if canonical_theme is set)."},
            "canonical_theme": {"type": "string", "description": "Filter by Tier-1 canonical theme slug."},
            "source": {"type": "string", "enum": ["reddit", "hackernews", "github", "youtube", "x"]},
            "since": {"type": "string"},
            "until": {"type": "string"},
            "limit": {"type": "integer", "default": 10},
        },
    },
}

PULSE_RELEASE_IMPACT = {
    "name": "pulse_release_impact",
    "description": (
        "Measure before-vs-after distinct users and user-weeks for a topic around a tracked "
        "GitHub release tag (e.g. 'v1.2.0') or any milestone date (YYYY-MM-DD)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "FTS5 query describing the issue or topic to measure."},
            "release_tag_or_date": {"type": "string", "description": "Tracked GitHub release tag (e.g. 'v1.2.0') or YYYY-MM-DD date."},
            "days_before": {"type": "integer", "default": 14},
            "days_after": {"type": "integer", "default": 14},
            "source": {"type": "string", "enum": ["reddit", "hackernews", "github", "youtube", "x"]},
        },
        "required": ["query", "release_tag_or_date"],
    },
}

PULSE_TOP_THREADS = {
    "name": "pulse_top_threads",
    "description": (
        "Return the highest-traction GitHub issues, Reddit threads, HN discussions, or YouTube videos "
        "ranked by distinct external participants."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "source": {"type": "string", "enum": ["reddit", "hackernews", "github", "youtube", "x"]},
            "since": {"type": "string"},
            "until": {"type": "string"},
            "limit": {"type": "integer", "default": 20},
        },
    },
}

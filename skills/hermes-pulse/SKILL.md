---
name: hermes-pulse
description: "Use when setting up, syncing, or querying hermes-pulse community intelligence."
version: 0.1.0
---

# hermes-pulse: community & social intelligence workflow

Use the `hermes_pulse` toolset to track public discussions about any open-source project, product, company, or topic across Reddit, Hacker News, GitHub, YouTube, and optional X API v2.

## 1. first-time onboarding

When a user asks to track a new project, company, or topic:
1. Call `pulse_configure(action="get")` to inspect current config and source readiness.
2. Pick the best starter preset:
   - `oss_project` for open-source repos / developer tools (GitHub + Reddit + HN + YouTube + optional X)
   - `product_brand` for SaaS / companies / consumer brands (Reddit + HN + YouTube + optional X)
   - `topic_radar` for industry trends / research spaces (Reddit + HN + YouTube + optional X)
3. Call `pulse_configure(action="update", ...)` with the project name, concise description, repos (if OSS), home/watched subreddits, keywords, HN queries, YouTube queries/filters, and any internal/team handles to exclude.
4. Optionally tailor the Tier-1 taxonomy via `pulse_configure(action="set_taxonomy", taxonomy=[...])` (8-20 crisp themes work best for fast, consistent classification).
5. Run an initial sweep with `pulse_sync(days=14, label=True)`. Free zero-key sources (Reddit via Arctic Shift, Hacker News via Algolia, public GitHub) work immediately at $0.
6. If the user wants YouTube or X, explain that keys and paid X controls (`YOUTUBE_API_KEY`, `X_BEARER_TOKEN`, `x_enabled`, `x_monthly_budget_usd`, `x_max_posts_per_run`) are managed by the user in `hermes plugins config hermes-pulse` or Desktop Settings -> Plugins. `pulse_configure` can set the X search query and lower the budget/per-run cap, but can never turn X on or raise the user's cap. Always preview X with `pulse_sync(sources=["x"], x_dry_run=True)` before a live X pull.

## 2. reporting rules (signal discipline)

- Always report **distinct users** and **user-weeks** alongside raw record counts so one loud thread does not distort priority.
- Exclude bots and internal handles by default (`pulse_themes` and `pulse_search` do this automatically).
- Never present `summary_en` as a verbatim quote. When quoting a user, call `pulse_verbatim_quotes` and use `verbatim_text` + exact source URL.
- For release or launch checks, call `pulse_release_impact(query=..., release_tag_or_date=...)` with symmetric before/after windows (14d or 30d) and inspect sample receipts on both sides.
- Surface `theme_tier="emerging"` spikes explicitly when 3+ distinct external users cluster around a novel topic outside the curated taxonomy.

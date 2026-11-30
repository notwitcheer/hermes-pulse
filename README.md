# hermes-pulse

A local, low-RAM (~25-40 MB), zero-dependency multi-source social & community intelligence plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent).

Track any **open-source project, SaaS product, company, or industry topic** across Reddit, Hacker News, GitHub, YouTube, and optional official X API v2 - with distinct-user metrics, guaranteed verbatim quotes, LLM theme labelling via Hermes's built-in `ctx.llm`, and a native Web Dashboard tab.

![Hermes Pulse Observatory Web Dashboard](assets/hermes-pulse-observatory.png)

## Why hermes-pulse?

Most social-listening and voice-of-customer SaaS tools are very expensive and still inflate counts with bots, internal team replies, and raw mention spam. `hermes-pulse` runs locally inside Hermes on SQLite WAL + FTS5 with five core guarantees:

- **Distinct users & user-weeks** alongside every raw record count.
- **Canonical deduplication** so overlapping syncs never double-count.
- **Automatic bot & internal-handle exclusion** (user-configurable).
- **Verbatim quotes preserved untouched** (`raw_text` is never overwritten by translations).
- **Zero-key $0 start** (Reddit + Hacker News + public GitHub work immediately; optional BYO keys unlock GitHub GraphQL, YouTube, and budget-capped official X API v2).

## Source cost & key tiers

| Source | Cost | API Key | Notes |
| --- | --- | --- | --- |
| Reddit (Arctic Shift) | `$0` | None | Full posts + comments for home subs; keyword-filtered watched subs |
| Hacker News (Algolia) | `$0` | None | Stories + comments matching your queries |
| GitHub | `$0` | Optional `GITHUB_TOKEN` | Public REST works without a key; free token unlocks GraphQL issues + releases (5,000 req/hr) |
| YouTube Data API v3 | `$0` | `YOUTUBE_API_KEY` | Free 10,000 units/day quota + relevance filtering |
| X API v2 (optional) | `$0.005/tweet` | `X_BEARER_TOKEN` | Disabled by default; enabled and budget-capped only in user plugin settings (`x_enabled`, `x_monthly_budget_usd`), `--expand-users` off, automatic `since_id` checkpoints |
| LLM Labelling | Included | None (uses `ctx.llm`) | Uses whatever model/provider you already run in Hermes |

## Install

```bash
hermes plugins install notwitcheer/hermes-pulse
hermes plugins enable hermes-pulse
```

Add optional source keys safely through Hermes's profile-scoped secret store (never stored in `config.yaml`):

```bash
hermes plugins config hermes-pulse
```

Or open **Settings -> Plugins -> hermes-pulse** in Hermes Desktop.

## Quick start (in Hermes chat)

Tell Hermes what you want to watch:

> "Set up hermes-pulse to track `my-project` (`org/my-project` on GitHub, `r/selfhosted`, and Hacker News) and run a 14-day sync."

Hermes uses the bundled `hermes-pulse:hermes-pulse` skill and native tools to configure your preset (`oss_project`, `product_brand`, or `topic_radar`), ingest sources, label themes via `ctx.llm`, and surface emerging spikes.

Open the **Pulse** tab in `hermes dashboard` to browse themes, search verbatim quotes, inspect top threads, check release before/after impact, and trigger syncs.

## Registered surfaces

- **Tools (`hermes_pulse` toolset):** `pulse_configure`, `pulse_sync`, `pulse_overview`, `pulse_themes`, `pulse_search`, `pulse_verbatim_quotes`, `pulse_release_impact`, `pulse_top_threads`
- **Slash command:** `/pulse [status|sources|themes]`
- **CLI command:** `hermes pulse <status|sync|themes|search>`
- **Bundled skill:** `hermes-pulse:hermes-pulse`
- **Web Dashboard tab:** `/pulse` (`dashboard/manifest.json` + `dashboard/plugin_api.py`)

## Data & privacy

All data lives in Hermes's profile-scoped durable plugin directory (`~/.hermes/plugin-data/hermes-pulse/`), surviving `hermes plugins update`. No third-party scrapers are bundled, and credentials are read exclusively through Hermes's `agent.secret_scope`.

## License

MIT

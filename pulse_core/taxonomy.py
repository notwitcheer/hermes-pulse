"""Two-tier taxonomy management for hermes-pulse.

Ships three clean starter taxonomies (oss_project, product_brand, topic_radar)
and lets users or agents save a custom per-project taxonomy JSON in plugin data dir.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .storage import get_data_dir

TAXONOMY_FILENAME = "taxonomy.json"

STARTER_TAXONOMIES: dict[str, list[dict[str, str]]] = {
    "oss_project": [
        {"slug": "install-and-setup", "area": "install", "description": "Installation failures, packaging, OS compatibility, onboarding friction"},
        {"slug": "upgrade-and-migration", "area": "install", "description": "Breaking changes, version upgrades, dependency conflicts"},
        {"slug": "docs-and-examples", "area": "docs", "description": "Missing documentation, unclear guides, broken examples"},
        {"slug": "crashes-and-stability", "area": "reliability", "description": "Crashes, hangs, regressions, runtime errors"},
        {"slug": "performance-and-memory", "area": "performance", "description": "Latency, throughput, CPU/RAM/VRAM usage"},
        {"slug": "ui-and-dx-ergonomics", "area": "ux", "description": "CLI/UI ergonomics, error messages, workflow friction"},
        {"slug": "integrations-and-plugins", "area": "integrations", "description": "Third-party integrations, plugins, APIs, SDKs"},
        {"slug": "security-and-auth", "area": "security", "description": "Permissions, credentials, signing, vulnerabilities, privacy"},
        {"slug": "feature-requests", "area": "general", "description": "Net-new feature proposals and roadmap asks"},
        {"slug": "comparisons-and-alternatives", "area": "community", "description": "Side-by-side comparisons against competing tools"},
        {"slug": "praise-and-showcases", "area": "community", "description": "Positive sentiment, user showcases, success stories"},
        {"slug": "contributor-pr-ci-logistics", "area": "community", "description": "Contributor PR rebases, CI flakes, repo maintenance logistics"},
    ],
    "product_brand": [
        {"slug": "onboarding-and-signup", "area": "onboarding", "description": "First-run setup, account creation, activation friction"},
        {"slug": "core-feature-gaps", "area": "features", "description": "Missing product capabilities and feature requests"},
        {"slug": "bugs-and-outages", "area": "reliability", "description": "Bugs, downtime, degraded reliability"},
        {"slug": "pricing-and-billing", "area": "pricing", "description": "Subscription tiers, value perception, billing issues"},
        {"slug": "customer-support", "area": "support", "description": "Support response speed, resolution quality"},
        {"slug": "competitor-comparisons", "area": "competitors", "description": "Comparisons and switching stories vs rivals"},
        {"slug": "trust-and-privacy", "area": "trust", "description": "Data handling, security posture, brand trust"},
        {"slug": "integrations-and-api", "area": "integrations", "description": "Ecosystem integrations, webhooks, API ergonomics"},
        {"slug": "praise-and-advocacy", "area": "praise", "description": "Strong recommendations, organic praise, wins"},
    ],
    "topic_radar": [
        {"slug": "major-releases", "area": "releases", "description": "New launches, versions, announcements in this space"},
        {"slug": "benchmarks-and-evals", "area": "benchmarks", "description": "Measured speed, quality, cost, or head-to-head evals"},
        {"slug": "tools-and-frameworks", "area": "tooling", "description": "Ecosystem tools, libraries, workflows people adopt"},
        {"slug": "hardware-and-infra", "area": "hardware", "description": "Hardware requirements, deployment, hosting setups"},
        {"slug": "real-world-adoption", "area": "adoption", "description": "Production case studies, lessons learned, ROI"},
        {"slug": "risks-and-limitations", "area": "risks", "description": "Failure modes, safety concerns, sceptic critiques"},
        {"slug": "cost-and-economics", "area": "pricing", "description": "Pricing shifts, unit economics, open vs paid trade-offs"},
        {"slug": "guides-and-learning", "area": "tutorials", "description": "Tutorials, explainers, starter resources"},
        {"slug": "ecosystem-debate", "area": "debate", "description": "Recurring controversies and design philosophy debates"},
    ],
}


def clean_slug(text: Optional[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "uncategorized").lower()).strip("-")
    return slug[:64] or "uncategorized"


def taxonomy_path(data_dir: Optional[Path] = None) -> Path:
    return get_data_dir(data_dir) / TAXONOMY_FILENAME


def load_taxonomy(preset: str = "oss_project", data_dir: Optional[Path] = None) -> list[dict[str, str]]:
    """Load custom taxonomy from plugin data dir if present, else starter preset."""
    p = taxonomy_path(data_dir)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                cleaned = []
                for item in data:
                    if isinstance(item, dict) and item.get("slug"):
                        cleaned.append({
                            "slug": clean_slug(item["slug"]),
                            "area": clean_slug(item.get("area") or "general"),
                            "description": str(item.get("description") or "").strip()[:240],
                        })
                if cleaned:
                    return cleaned
        except Exception:
            pass
    return list(STARTER_TAXONOMIES.get(preset, STARTER_TAXONOMIES["oss_project"]))


def save_taxonomy(themes: list[dict[str, str]], data_dir: Optional[Path] = None) -> Path:
    cleaned = []
    seen = set()
    for item in themes:
        slug = clean_slug(item.get("slug"))
        if slug in ("other", "off-topic") or slug in seen:
            continue
        seen.add(slug)
        cleaned.append({
            "slug": slug,
            "area": clean_slug(item.get("area") or "general"),
            "description": str(item.get("description") or "").strip()[:240],
        })
    p = taxonomy_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def taxonomy_lookup(themes: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {t["slug"]: t for t in themes}


def format_taxonomy_for_prompt(themes: list[dict[str, str]]) -> str:
    lines = [f"- {t['slug']} [{t['area']}]: {t['description']}" for t in themes]
    lines.append("- other [general]: Genuinely relevant item that does not fit any curated theme above")
    lines.append("- off-topic [general]: Not about the tracked project, brand, or topic")
    return "\n".join(lines)

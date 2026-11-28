"""LLM batch codebook labeller & emerging-spike clusterer via Hermes `ctx.llm`.

Zero separate LLM API key required: uses the active Hermes session's `ctx.llm`
(host-owned credentials, fail-closed trust gate).
- Keeps `records.raw_text` 100% verbatim.
- Automatic split-batch fallback if any batch returns malformed JSON.
- Clusters uncurated `other` rows into `emerging:<slug>` spikes when >= min_emerging_users
  distinct clean users discuss the same novel topic.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Optional

from .config import PRESETS
from .storage import finish_run, start_run, utc_now_iso
from .taxonomy import clean_slug, format_taxonomy_for_prompt, load_taxonomy, taxonomy_lookup

VALID_KINDS = frozenset({"bug", "feature_request", "complaint", "praise", "question", "comparison", "other"})
VALID_SENTIMENTS = frozenset({"positive", "negative", "mixed", "neutral"})


def _build_system_prompt(cfg: dict[str, Any], themes: list[dict[str, str]]) -> str:
    proj = cfg.get("project") or {}
    name = (proj.get("name") or "the tracked project").strip()
    desc = (proj.get("description") or "").strip()
    preset = proj.get("preset") or "oss_project"
    areas = (PRESETS.get(preset) or PRESETS["oss_project"])["areas"]
    competitors = proj.get("competitors") or []

    comp_hint = ", ".join(str(c) for c in competitors[:12]) if competitors else "any named competitors or alternatives"
    desc_line = f"Description: {desc}\n" if desc else ""

    return (
        f"You are a precise community & social feedback labeller for: {name}.\n"
        f"{desc_line}"
        "You receive a JSON array of public posts/comments from Reddit, Hacker News, GitHub, YouTube, or X.\n"
        'Return ONLY a valid JSON object of the form {"items": [ ... ]} with one object per input item, preserving the exact "id".\n\n'
        "Schema for each object inside items:\n"
        "{\n"
        '  "id": "<exact input id>",\n'
        f'  "is_about_product": 0 or 1,       // 1 if specifically about {name}; 0 if unrelated or false-positive keyword hit\n'
        '  "is_first_hand": 0 or 1,          // 1 if real usage, bug, question, setup issue, or hands-on take; 0 if pure news link, promo, repost, or CI boilerplate\n'
        '  "kind": "bug" | "feature_request" | "complaint" | "praise" | "question" | "comparison" | "other",\n'
        f'  "area": {" | ".join(json.dumps(a) for a in areas)},\n'
        '  "sentiment": "positive" | "negative" | "mixed" | "neutral",\n'
        '  "canonical_theme": "<EXACT slug from Tier-1 Taxonomy below, or \'other\' if novel, or \'off-topic\' if is_about_product=0>",\n'
        '  "theme_slug": "<specific 2-5 word kebab-case sub-theme preserving exact topic>",\n'
        '  "summary_en": "<one concise factual English sentence <=22 words; translate if non-English>",\n'
        f'  "competitors": ["<explicitly mentioned alternatives e.g. {comp_hint}, or empty list>"]\n'
        "}\n\n"
        "Tier-1 Taxonomy (pick EXACTLY one slug for canonical_theme):\n"
        f"{format_taxonomy_for_prompt(themes)}\n\n"
        "Rules:\n"
        "- Copy canonical_theme verbatim from the Tier-1 Taxonomy (or 'other' / 'off-topic'). Do not invent new canonical_theme slugs.\n"
        "- Never invent bugs or complaints. Pure how-to questions use kind='question'.\n"
        "- If is_about_product=0, set canonical_theme='off-topic', theme_slug='off-topic', area='general'."
    )


def _parse_items_json(text: str) -> list[dict[str, Any]]:
    cleaned = re.sub(r"^```(?:json)?\s*", "", (text or "").strip())
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    obj = json.loads(cleaned)
    if isinstance(obj, dict) and isinstance(obj.get("items"), list):
        return obj["items"]
    if isinstance(obj, list):
        return obj
    raise ValueError("LLM JSON response missing 'items' list")


def _call_llm_batch(llm: Any, system_prompt: str, items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str, int]:
    payload = [
        {
            "id": it["id"],
            "source": it["source"],
            "type": it["record_type"],
            "context": (it.get("container_title") or it.get("title") or "")[:140],
            "text": (it.get("raw_text") or "")[:650],
        }
        for it in items
    ]
    user_json = json.dumps(payload, ensure_ascii=False)

    last_err: Optional[Exception] = None
    for _attempt in range(2):
        try:
            res = llm.complete_structured(
                instructions=system_prompt,
                input=[{"type": "text", "text": user_json}],
                json_mode=True,
                purpose="hermes-pulse.label",
                temperature=0.0,
                max_tokens=3200,
            )
            model_name = str(getattr(res, "model", None) or "ctx.llm")
            usage = getattr(res, "usage", None) or {}
            tokens = int(usage.get("total_tokens", 0) if isinstance(usage, dict) else getattr(usage, "total_tokens", 0) or 0)
            parsed = getattr(res, "parsed", None)
            if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                return parsed["items"], model_name, tokens
            if isinstance(parsed, list):
                return parsed, model_name, tokens
            return _parse_items_json(getattr(res, "text", "") or ""), model_name, tokens
        except Exception as exc:
            last_err = exc

    if len(items) > 1:
        mid = len(items) // 2
        left, m1, t1 = _call_llm_batch(llm, system_prompt, items[:mid])
        right, _m2, t2 = _call_llm_batch(llm, system_prompt, items[mid:])
        return left + right, m1, t1 + t2
    raise RuntimeError(f"ctx.llm failed on item {items[0]['id']}: {last_err}")


def _save_labels(
    conn: sqlite3.Connection,
    valid_ids: set[str],
    rows: list[dict[str, Any]],
    *,
    model: str,
    codebook: str,
    theme_map: dict[str, dict[str, str]],
    valid_areas: set[str],
) -> int:
    now = utc_now_iso()
    saved = 0
    for obj in rows:
        if not isinstance(obj, dict):
            continue
        rid = str(obj.get("id") or "")
        if rid not in valid_ids:
            continue
        about = 1 if obj.get("is_about_product") else 0
        first_hand = 1 if obj.get("is_first_hand") else 0
        kind = str(obj.get("kind") or "other").lower()
        if kind not in VALID_KINDS:
            kind = "other"
        area = clean_slug(str(obj.get("area") or "general"))
        if valid_areas and area not in valid_areas:
            area = "general"
        sent = str(obj.get("sentiment") or "neutral").lower()
        if sent not in VALID_SENTIMENTS:
            sent = "neutral"

        theme = "off-topic" if not about else clean_slug(obj.get("theme_slug"))
        raw_canon = clean_slug(obj.get("canonical_theme")) if obj.get("canonical_theme") else ""
        if not about or raw_canon == "off-topic" or theme == "off-topic":
            about = 0
            canon = "off-topic"
            theme = "off-topic"
            area = "general"
            tier = "off-topic"
        elif raw_canon in theme_map:
            canon = raw_canon
            area = theme_map[canon]["area"]
            tier = "curated"
        elif theme in theme_map:
            canon = theme
            area = theme_map[canon]["area"]
            tier = "curated"
        else:
            canon = "other"
            tier = "other"

        summary = str(obj.get("summary_en") or "").strip()[:300]
        comps = obj.get("competitors") or []
        if not isinstance(comps, list):
            comps = []
        comps = [str(c).strip() for c in comps if str(c).strip()][:10]

        conn.execute(
            """INSERT OR REPLACE INTO labels (
                record_id, codebook_version, model, is_about_product, is_first_hand,
                kind, area, sentiment, theme_slug, canonical_theme, theme_tier,
                canonical_subtheme, summary_en, competitors_json, labeled_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rid, codebook, model, about, first_hand,
                kind, area, sent, theme, canon, tier,
                None if about else "off-topic", summary, json.dumps(comps, ensure_ascii=False), now,
            ),
        )
        saved += 1
    conn.commit()
    return saved


def label_unlabeled(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    llm: Any,
    *,
    source: Optional[str] = None,
    since: Optional[str] = None,
    limit: Optional[int] = None,
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Label unlabeled clean records using Hermes's ctx.llm."""
    if llm is None:
        return {"status": "skipped", "reason": "ctx.llm unavailable in this context"}
    lcfg = cfg.get("labelling") or {}
    if not lcfg.get("enabled", True):
        return {"status": "skipped", "reason": "labelling disabled in config"}

    codebook = str(lcfg.get("codebook_version") or "v1")
    batch_size = max(1, min(25, int(lcfg.get("batch_size", 10))))
    max_records = int(limit if limit is not None else lcfg.get("max_records_per_sync", 200))

    clauses = ["r.is_bot = 0", "r.is_internal = 0", "l.record_id IS NULL"]
    params: list[Any] = [codebook]
    if source:
        clauses.append("r.source = ?")
        params.append(source)
    if since:
        clauses.append("r.created_at >= ?")
        params.append(since)

    rows = conn.execute(
        f"""SELECT r.id, r.source, r.record_type, r.title, r.container_title, r.raw_text
            FROM records r
            LEFT JOIN labels l ON l.record_id = r.id AND l.codebook_version = ?
            WHERE {' AND '.join(clauses)}
            ORDER BY r.created_at DESC
            LIMIT ?""",
        params + [max_records],
    ).fetchall()
    todo = [dict(r) for r in rows]
    if not todo:
        return {"status": "ok", "labeled": 0, "remaining": 0, "tokens": 0}

    preset = (cfg.get("project") or {}).get("preset") or "oss_project"
    themes = load_taxonomy(preset, data_dir=data_dir)
    theme_map = taxonomy_lookup(themes)
    valid_areas = set((PRESETS.get(preset) or PRESETS["oss_project"])["areas"]) | {t["area"] for t in themes}
    sys_prompt = _build_system_prompt(cfg, themes)

    run_id = start_run(conn, f"label:{source or 'all'}", f"n={len(todo)} batch={batch_size}")
    labeled = tot_tokens = 0
    last_model = "ctx.llm"
    errors = 0
    try:
        for i in range(0, len(todo), batch_size):
            batch = todo[i : i + batch_size]
            valid_ids = {b["id"] for b in batch}
            try:
                parsed, last_model, toks = _call_llm_batch(llm, sys_prompt, batch)
                labeled += _save_labels(
                    conn,
                    valid_ids,
                    parsed,
                    model=last_model,
                    codebook=codebook,
                    theme_map=theme_map,
                    valid_areas=valid_areas,
                )
                tot_tokens += toks
            except Exception:
                errors += 1
        note = f"model={last_model} labeled={labeled}/{len(todo)} tokens={tot_tokens} batch_errors={errors}"
        finish_run(conn, run_id, "ok", len(todo), labeled, tot_tokens, 0.0, note)
        return {"status": "ok", "model": last_model, "labeled": labeled, "attempted": len(todo), "tokens": tot_tokens, "batch_errors": errors}
    except Exception as exc:
        finish_run(conn, run_id, "error", len(todo), labeled, tot_tokens, 0.0, str(exc))
        return {"status": "error", "error": str(exc), "labeled": labeled}


def detect_emerging_spikes(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    llm: Any,
    *,
    codebook: str = "v1",
) -> dict[str, Any]:
    """Group uncurated `other` rows into `emerging:<slug>` spikes via ctx.llm when >= min_emerging_users agree."""
    if llm is None:
        return {"status": "skipped", "clusters": 0}
    min_users = max(2, int((cfg.get("labelling") or {}).get("min_emerging_users", 3)))

    rows = conn.execute(
        """SELECT l.record_id, l.theme_slug, l.area, l.summary_en,
                  COALESCE(NULLIF(r.author_handle,''), r.author_id, r.id) AS user_key
           FROM labels l JOIN records r ON r.id = l.record_id
           WHERE l.codebook_version = ?
             AND l.is_about_product = 1
             AND l.canonical_theme = 'other'
             AND r.is_bot = 0 AND r.is_internal = 0
           ORDER BY r.created_at DESC
           LIMIT 120""",
        (codebook,),
    ).fetchall()
    if len(rows) < min_users:
        return {"status": "ok", "clusters": 0, "candidates": len(rows)}

    items = [
        {"id": r["record_id"], "slug": r["theme_slug"], "area": r["area"], "summary": (r["summary_en"] or "")[:140]}
        for r in rows
    ]
    user_by_id = {r["record_id"]: r["user_key"] for r in rows}

    prompt = (
        "Group these uncurated feedback items ONLY when 2+ items describe the exact same specific emerging topic.\n"
        'Return ONLY JSON: {"clusters": [{"slug": "kebab-case-slug", "area": "area", "description": "short summary", "record_ids": ["..."]}]}.\n'
        "Do not force unrelated items together. Omit singletons."
    )
    try:
        res = llm.complete_structured(
            instructions=prompt,
            input=[{"type": "text", "text": json.dumps(items, ensure_ascii=False)}],
            json_mode=True,
            purpose="hermes-pulse.emerging",
            temperature=0.0,
            max_tokens=2000,
        )
        parsed = getattr(res, "parsed", None)
        if not isinstance(parsed, dict):
            cleaned = re.sub(r"^```(?:json)?\s*", "", (getattr(res, "text", "") or "").strip())
            cleaned = re.sub(r"\s*```$", "", cleaned).strip()
            parsed = json.loads(cleaned)
        clusters = parsed.get("clusters") or []
    except Exception as exc:
        return {"status": "error", "error": str(exc), "clusters": 0}

    promoted = 0
    now = utc_now_iso()
    for cl in clusters:
        if not isinstance(cl, dict):
            continue
        rids = [rid for rid in (cl.get("record_ids") or []) if rid in user_by_id]
        distinct_u = len({user_by_id[rid] for rid in rids})
        if distinct_u < min_users:
            continue
        slug = "emerging:" + clean_slug(cl.get("slug"))
        area = clean_slug(cl.get("area") or "general")
        desc = str(cl.get("description") or "").strip()[:240]
        conn.execute(
            """INSERT OR REPLACE INTO emerging_clusters (cluster_slug, area, description, distinct_users, records_count, updated_at)
               VALUES (?,?,?,?,?,?)""",
            (slug, area, desc, distinct_u, len(rids), now),
        )
        for rid in rids:
            conn.execute(
                """UPDATE labels SET canonical_theme = ?, theme_tier = 'emerging', area = ?
                   WHERE record_id = ? AND codebook_version = ?""",
                (slug, area, rid, codebook),
            )
        promoted += 1
    conn.commit()
    return {"status": "ok", "clusters": promoted, "candidates": len(rows)}

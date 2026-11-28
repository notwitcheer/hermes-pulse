/* hermes-pulse — "The Messenger's Observatory"
 * Zero-build IIFE Web Dashboard plugin using window.__HERMES_PLUGIN_SDK__.
 */
(function () {
  "use strict";

  const SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;

  const { React } = SDK;
  const h = React.createElement;
  const { useState, useEffect, useCallback } = SDK.hooks;
  const fetchJSON = SDK.fetchJSON;
  const API = "/api/plugins/hermes-pulse";

  const ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX"];
  const TAB_META = [
    ["themes", "I · Themes", "Themata"],
    ["search", "II · Oracle Search", "Logoi"],
    ["threads", "III · Crossroads", "Agora"],
    ["impact", "IV · Release Impact", "Metron"],
    ["setup", "V · Sanctuary", "Config"],
  ];

  const toCSV = (arr) => (Array.isArray(arr) ? arr.join(", ") : "");
  const fromCSV = (s) => String(s || "").split(",").map((x) => x.trim()).filter(Boolean);

  function CaduceusSeal() {
    return h(
      "svg",
      { width: 38, height: 38, viewBox: "0 0 28 28", fill: "none", stroke: "currentColor", strokeWidth: 1.5, strokeLinecap: "round", strokeLinejoin: "round" },
      h("line", { x1: 14, y1: 3.5, x2: 14, y2: 24.5 }),
      h("circle", { cx: 14, cy: 5.5, r: 1.7 }),
      h("path", { d: "M14 7.8 C10.4 6.5, 6 5.6, 3.6 8 C6.6 8.9, 9.8 10.1, 13 9.7" }),
      h("path", { d: "M14 7.8 C17.6 6.5, 22 5.6, 24.4 8 C21.4 8.9, 18.2 10.1, 15 9.7" }),
      h("path", { d: "M10.5 12.2 C8.2 14, 19.8 15.8, 17.5 18.2 C15.7 20, 11 20.6, 14 23" }),
      h("path", { d: "M17.5 12.2 C19.8 14, 8.2 15.8, 10.5 18.2 C12.3 20, 17 20.6, 14 23" })
    );
  }

  function WingGlyph() {
    return h(
      "svg",
      { width: 17, height: 14, viewBox: "0 0 20 16", fill: "none", stroke: "currentColor", strokeWidth: 1.3, strokeLinecap: "round" },
      h("path", { d: "M2 12 C6 5, 12 2, 18 2 C15 6, 12 8, 7 9" }),
      h("path", { d: "M4 13 C8 9, 12 7, 16 7" }),
      h("path", { d: "M7 14 C10 12, 13 11, 15 11" })
    );
  }

  function MercuryIcon() {
    return h(
      "svg",
      { width: 13, height: 13, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", strokeWidth: 1.35, strokeLinecap: "round" },
      h("path", { d: "M5 2.5 C6 4.2, 10 4.2, 11 2.5" }),
      h("circle", { cx: 8, cy: 7.5, r: 3.1 }),
      h("line", { x1: 8, y1: 10.6, x2: 8, y2: 14.5 }),
      h("line", { x1: 5.5, y1: 12.6, x2: 10.5, y2: 12.6 })
    );
  }

  function OrbitalBackdrop() {
    const ticks = [];
    for (let deg = 0; deg < 360; deg += 10) {
      const rad = (deg * Math.PI) / 180;
      const r1 = deg % 30 === 0 ? 148 : 154;
      const r2 = 162;
      ticks.push(
        h("line", {
          key: deg,
          x1: (600 + r1 * Math.cos(rad)).toFixed(1),
          y1: (115 + r1 * Math.sin(rad)).toFixed(1),
          x2: (600 + r2 * Math.cos(rad)).toFixed(1),
          y2: (115 + r2 * Math.sin(rad)).toFixed(1),
          strokeWidth: deg % 30 === 0 ? 0.95 : 0.5,
        })
      );
    }
    return h(
      "svg",
      { className: "hp-orbital-bg", viewBox: "0 0 1200 230", preserveAspectRatio: "xMidYMid slice", fill: "none", stroke: "currentColor" },
      h("circle", { cx: 600, cy: 115, r: 98, strokeWidth: 0.75 }),
      h("circle", { cx: 600, cy: 115, r: 162, strokeWidth: 0.65 }),
      h("circle", { cx: 600, cy: 115, r: 245, strokeWidth: 0.5, strokeDasharray: "3 6" }),
      h("ellipse", { cx: 600, cy: 115, rx: 470, ry: 82, strokeWidth: 0.55, strokeDasharray: "2 6" }),
      h("line", { x1: 90, y1: 115, x2: 1110, y2: 115, strokeWidth: 0.45 }),
      h("line", { x1: 600, y1: 0, x2: 600, y2: 230, strokeWidth: 0.45 }),
      ticks
    );
  }

  function MeanderDivider() {
    const segs = [];
    for (let i = 0; i < 18; i++) {
      const x = i * 24;
      segs.push("M" + x + ",9 h6 V2 h12 v4 h-6 V4 h2 v1 h-4 v3 h10 V2 h4");
    }
    const d = segs.join(" ");
    return h(
      "div",
      { className: "hp-meander-wrap", "aria-hidden": "true" },
      h("svg", { className: "hp-meander-svg", viewBox: "0 0 432 11", preserveAspectRatio: "none", fill: "none", stroke: "currentColor", strokeWidth: 1.1 }, h("path", { d })),
      h("span", { className: "hp-meander-center" }, "◆  ☿  ◆"),
      h("svg", { className: "hp-meander-svg", viewBox: "0 0 432 11", preserveAspectRatio: "none", fill: "none", stroke: "currentColor", strokeWidth: 1.1 }, h("path", { d }))
    );
  }

  function KpiCard(numeral, greek, label, value, sub, pct) {
    return h(
      "div",
      { className: "hp-kpi-card" },
      h("div", { className: "hp-kpi-index" }, h("span", null, numeral + " · " + label), h("span", { className: "hp-kpi-greek" }, greek)),
      h("div", { className: "hp-kpi-value" }, String(value)),
      h("div", { className: "hp-kpi-sub" }, sub),
      typeof pct === "number"
        ? h("div", { className: "hp-hairbar", title: pct + "%" }, h("div", { className: "hp-hairbar-fill", style: { width: Math.min(100, Math.max(0, pct)) + "%" } }))
        : h("div", { className: "hp-rule-static" })
    );
  }

  function ReceiptCard(item) {
    const tone = String(item.sentiment || "").toLowerCase();
    const kind = String(item.kind || "").replace("_", " ").toUpperCase();
    const badgeCls = tone === "negative" ? "hp-tag hp-tag-neg" : tone === "positive" ? "hp-tag hp-tag-pos" : "hp-tag";
    const badgeText = kind && tone ? kind + " · " + tone.toUpperCase() : kind || tone.toUpperCase();
    return h(
      "div",
      { key: item.id, className: "hp-receipt" },
      h(
        "div",
        { className: "hp-item-head" },
        h("span", { className: "hp-slug" }, item.source + " · " + (item.author || item.author_handle || "(unknown)")),
        h("span", { className: "hp-kpi-sub" }, String(item.created_at || "").slice(0, 10))
      ),
      item.title ? h("div", { style: { fontWeight: 600, marginTop: "0.3rem", fontSize: "0.88rem" } }, item.title) : null,
      h("div", { className: "hp-quote-text" }, "“" + (item.verbatim_text || item.raw_text || "") + "”"),
      h(
        "div",
        { className: "hp-meta" },
        badgeText ? h("span", { className: badgeCls }, badgeText) : h("span", null),
        item.url ? h("a", { className: "hp-link", href: item.url, target: "_blank", rel: "noreferrer" }, "open primary source ↗") : null
      )
    );
  }

  function PulsePage() {
    const [tab, setTab] = useState("themes");
    const [overview, setOverview] = useState(null);
    const [themes, setThemes] = useState([]);
    const [threads, setThreads] = useState([]);
    const [releases, setReleases] = useState([]);
    const [sourceFilter, setSourceFilter] = useState("");
    const [tierFilter, setTierFilter] = useState("");
    const [selectedTheme, setSelectedTheme] = useState(null);
    const [themeQuotes, setThemeQuotes] = useState([]);

    const [searchQuery, setSearchQuery] = useState("");
    const [searchResult, setSearchResult] = useState(null);
    const [impactQuery, setImpactQuery] = useState("");
    const [impactTarget, setImpactTarget] = useState("");
    const [impactResult, setImpactResult] = useState(null);
    const [syncing, setSyncing] = useState(false);
    const [notice, setNotice] = useState("");

    const [form, setForm] = useState({
      name: "", desc: "", preset: "oss_project", ghRepos: "", rdHome: "",
      rdWatched: "", rdKeywords: "", hnQueries: "", ytQueries: "",
      xEnabled: false, xQuery: "", xBudget: "10", internals: "",
    });
    const setF = (k, v) => setForm((prev) => Object.assign({}, prev, { [k]: v }));

    const inspectTheme = useCallback(async (bucket, src) => {
      setSelectedTheme(bucket);
      try {
        const res = await fetchJSON(
          API + "/quotes?canonical_theme=" + encodeURIComponent(bucket) + "&limit=10" + (src ? "&source=" + encodeURIComponent(src) : "")
        );
        const sorted = (res.quotes || []).slice().sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
        setThemeQuotes(sorted);
      } catch (err) {
        setNotice("Quote lookup failed: " + String(err));
      }
    }, []);

    const loadAll = useCallback(async () => {
      try {
        const qs = sourceFilter ? "&source=" + encodeURIComponent(sourceFilter) : "";
        const qt = tierFilter ? "&theme_tier=" + encodeURIComponent(tierFilter) : "";
        const [ov, th, tr, rel, cfg] = await Promise.all([
          fetchJSON(API + "/overview"),
          fetchJSON(API + "/themes?limit=30" + qs + qt),
          fetchJSON(API + "/threads?limit=25" + qs),
          fetchJSON(API + "/releases?limit=20"),
          fetchJSON(API + "/config"),
        ]);
        const tList = th.themes || [];
        setOverview(ov);
        setThemes(tList);
        setThreads(tr.threads || []);
        setReleases(rel.releases || []);
        setSyncing(Boolean(ov && ov.sync_state && ov.sync_state.running));
        if (tList.length > 0 && !selectedTheme) {
          inspectTheme(tList[0].bucket, sourceFilter);
        }
        if (cfg && cfg.config) {
          const c = cfg.config;
          setForm({
            name: (c.project && c.project.name) || "",
            desc: (c.project && c.project.description) || "",
            preset: (c.project && c.project.preset) || "oss_project",
            ghRepos: toCSV(c.sources && c.sources.github && c.sources.github.repos),
            rdHome: toCSV(c.sources && c.sources.reddit && c.sources.reddit.home_subreddits),
            rdWatched: toCSV(c.sources && c.sources.reddit && c.sources.reddit.watched_subreddits),
            rdKeywords: toCSV(c.sources && c.sources.reddit && c.sources.reddit.keywords),
            hnQueries: toCSV(c.sources && c.sources.hackernews && c.sources.hackernews.queries),
            ytQueries: toCSV(c.sources && c.sources.youtube && c.sources.youtube.queries),
            xEnabled: Boolean(c.sources && c.sources.x && c.sources.x.enabled),
            xQuery: (c.sources && c.sources.x && c.sources.x.query) || "",
            xBudget: String((c.sources && c.sources.x && c.sources.x.monthly_budget_usd) ?? 10),
            internals: toCSV(c.filters && c.filters.internal_handles),
          });
        }
      } catch (err) {
        setNotice("Failed to load observatory data: " + String(err));
      }
    }, [sourceFilter, tierFilter, selectedTheme, inspectTheme]);

    useEffect(() => { loadAll(); }, [loadAll]);

    useEffect(() => {
      if (!syncing) return;
      const timer = setInterval(async () => {
        try {
          const st = await fetchJSON(API + "/sync-status");
          if (!st.running) {
            setSyncing(false);
            setNotice(st.last_error ? "Sync error: " + st.last_error : "Dispatch complete: +" + ((st.last_result && st.last_result.total_inserted) || 0) + " new records.");
            loadAll();
          }
        } catch (_e) { setSyncing(false); }
      }, 2500);
      return () => clearInterval(timer);
    }, [syncing, loadAll]);

    const triggerSync = async () => {
      setNotice("Dispatching messengers across configured sources...");
      try {
        await fetchJSON(API + "/sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ label: true }) });
        setSyncing(true);
      } catch (err) { setNotice("Could not start sync: " + String(err)); }
    };

    const runSearch = async (e) => {
      if (e) e.preventDefault();
      if (!searchQuery.trim()) return;
      try {
        const res = await fetchJSON(API + "/search?q=" + encodeURIComponent(searchQuery.trim()) + "&limit=25" + (sourceFilter ? "&source=" + encodeURIComponent(sourceFilter) : ""));
        setSearchResult(res);
      } catch (err) { setNotice("Search failed: " + String(err)); }
    };

    const runImpact = async (e) => {
      if (e) e.preventDefault();
      if (!impactQuery.trim() || !impactTarget.trim()) return;
      try {
        const res = await fetchJSON(API + "/release-impact?q=" + encodeURIComponent(impactQuery.trim()) + "&target=" + encodeURIComponent(impactTarget.trim()));
        setImpactResult(res);
      } catch (err) { setNotice("Impact check failed: " + String(err)); }
    };

    const saveConfig = async (e) => {
      if (e) e.preventDefault();
      try {
        await fetchJSON(API + "/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            project: { name: form.name, description: form.desc, preset: form.preset },
            sources: {
              github: { enabled: fromCSV(form.ghRepos).length > 0, repos: fromCSV(form.ghRepos) },
              reddit: { enabled: true, home_subreddits: fromCSV(form.rdHome), watched_subreddits: fromCSV(form.rdWatched), keywords: fromCSV(form.rdKeywords) },
              hackernews: { enabled: fromCSV(form.hnQueries).length > 0, queries: fromCSV(form.hnQueries) },
              youtube: { enabled: fromCSV(form.ytQueries).length > 0, queries: fromCSV(form.ytQueries) },
              x: { enabled: form.xEnabled, query: form.xQuery, monthly_budget_usd: parseFloat(form.xBudget) || 10.0 },
            },
            filters: { internal_handles: fromCSV(form.internals) },
          }),
        });
        setNotice("Sanctuary configuration inscribed.");
        loadAll();
      } catch (err) { setNotice("Save failed: " + String(err)); }
    };

    const totals = (overview && overview.totals) || { clean_records: 0, distinct_users: 0, user_weeks: 0 };
    const labeled = (overview && overview.labeled) || { labeled_records: 0, on_topic_records: 0, off_topic_excluded: 0 };
    const xBud = (overview && overview.x_budget) || { spent_30d_usd: 0, monthly_budget_usd: 10 };
    const readiness = (overview && overview.sources_readiness) || [];
    const sourceCounts = {};
    ((overview && overview.sources_clean) || []).forEach((s) => { sourceCounts[s.source] = s; });
    const projName = (overview && overview.project && overview.project.name) || "UNCONFIGURED";
    const labelPct = totals.clean_records ? Math.round((labeled.labeled_records / totals.clean_records) * 100) : 0;
    const xPct = xBud.monthly_budget_usd > 0 ? Math.round((xBud.spent_30d_usd / xBud.monthly_budget_usd) * 100) : 0;
    const activeMeta = TAB_META.find((m) => m[0] === tab) || TAB_META[0];

    return h(
      "div",
      { className: "hp-shell" },

      // Engraved Masthead
      h(
        "section",
        { className: "hp-masthead" },
        h(OrbitalBackdrop),
        h(
          "div",
          { className: "hp-masthead-inner" },
          h(
            "div",
            { className: "hp-sigil-row" },
            h("span", { className: "hp-rule-line" }),
            h("span", { className: "hp-sigil-seal", title: "Kerykeion · Hermes Pulse" }, h(CaduceusSeal)),
            h("span", { className: "hp-rule-line" })
          ),
          h(
            "div",
            { className: "hp-eyebrow" },
            h("span", { className: "hp-eyebrow-greek" }, "ΚΗΡΥΚΕΙΟΝ"),
            h("span", null, "·"),
            h("span", null, "OPEN SOURCE · LOCAL SQLITE LEDGER")
          ),
          h("h1", { className: "hp-hero-title" }, "HERMES PULSE"),
          h("p", { className: "hp-hero-project" }, "OBSERVATORY · " + projName + (sourceFilter ? " · " + sourceFilter.toUpperCase() : " · ALL CHANNELS"))
        )
      ),

      // Command & Breadcrumb Strip
      h(
        "div",
        { className: "hp-cmd-strip" },
        h(
          "div",
          { className: "hp-breadcrumb" },
          h(WingGlyph),
          h("span", null, "Hermes : Pulse :"),
          h("strong", null, activeMeta[2]),
          sourceFilter ? h("span", { className: "hp-tag" }, sourceFilter) : null
        ),
        h(
          "div",
          { className: "hp-cmd-actions" },
          h(
            "select",
            { className: "hp-select", value: sourceFilter, onChange: (e) => { setSelectedTheme(null); setSourceFilter(e.target.value); } },
            h("option", { value: "" }, "ALL SOURCES"),
            h("option", { value: "reddit" }, "REDDIT"),
            h("option", { value: "hackernews" }, "HACKER NEWS"),
            h("option", { value: "github" }, "GITHUB"),
            h("option", { value: "youtube" }, "YOUTUBE"),
            h("option", { value: "x" }, "X (API V2)")
          ),
          h("button", { type: "button", className: "hp-btn hp-btn-primary", onClick: triggerSync, disabled: syncing }, h(MercuryIcon), syncing ? "SYNCING..." : "SYNC NOW"),
          h("button", { type: "button", className: "hp-btn", onClick: loadAll }, "REFRESH")
        )
      ),

      notice ? h("div", { className: "hp-notice" }, notice) : null,

      // 4 Classical KPI Folios (honest progress bars only on % metrics III and IV)
      h(
        "div",
        { className: "hp-kpi-grid" },
        KpiCard("I", "ΨΥΧΑΙ", "Distinct Users", totals.distinct_users || 0, (totals.user_weeks || 0) + " user-weeks across clean corpus", null),
        KpiCard("II", "ΛΟΓΟΙ", "Clean Records", totals.clean_records || 0, ((overview && overview.filtered_out && overview.filtered_out.bot_records) || 0) + " bots · " + ((overview && overview.filtered_out && overview.filtered_out.internal_records) || 0) + " internal excluded", null),
        KpiCard("III", "ΓΝΩΣΙΣ", "Labelled Coverage", labelPct + "%", (labeled.labeled_records || 0) + " classified · " + (labeled.off_topic_excluded || 0) + " off-topic pruned", labelPct),
        KpiCard("IV", "ΟΒΟΛΟΙ", "X API · 30d Spend", "$" + Number(xBud.spent_30d_usd || 0).toFixed(2), "Cap $" + Number(xBud.monthly_budget_usd || 0).toFixed(2) + " / 30d (" + xPct + "%) · others $0", xPct)
      ),

      // Source Constellation Strip + Legend
      h(
        "div",
        { className: "hp-constellation-bar" },
        h(
          "div",
          { className: "hp-constellation" },
          readiness.map((s) => {
            const dot = !s.enabled ? "hp-dot hp-dot-off" : s.configured ? "hp-dot hp-dot-ok" : "hp-dot hp-dot-warn";
            const sc = sourceCounts[s.source];
            const active = sourceFilter === s.source;
            return h(
              "button",
              {
                key: s.source,
                type: "button",
                className: "hp-source-pill" + (active ? " hp-source-pill-active" : ""),
                title: s.cost + " · " + s.detail,
                onClick: () => { setSelectedTheme(null); setSourceFilter(active ? "" : s.source); },
              },
              h("span", { className: dot }),
              h("strong", null, s.source.toUpperCase()),
              h("span", { style: { color: "var(--hp-ink-dim)" } }, sc ? sc.distinct_users + "u / " + sc.records + "r" : s.detail)
            );
          })
        ),
        h(
          "div",
          { className: "hp-legend" },
          h("span", { className: "hp-legend-item" }, h("span", { className: "hp-dot hp-dot-ok" }), "live"),
          h("span", { className: "hp-legend-item" }, h("span", { className: "hp-dot hp-dot-warn" }), "needs key/query"),
          h("span", { className: "hp-legend-item" }, h("span", { className: "hp-dot hp-dot-off" }), "off")
        )
      ),

      h(MeanderDivider),

      // Ledger Navigation
      h(
        "div",
        { className: "hp-nav-tabs" },
        TAB_META.map(([id, label]) =>
          h("button", { key: id, type: "button", className: "hp-btn" + (tab === id ? " hp-btn-active" : ""), onClick: () => setTab(id) }, label)
        )
      ),

      // I. THEMES (Master-Detail Split)
      tab === "themes"
        ? h(
            "section",
            { className: "hp-folio" },
            h(
              "div",
              { className: "hp-folio-head" },
              h(
                "div",
                null,
                h("h2", { className: "hp-folio-title" }, "I · Ranked Themes"),
                h("div", { className: "hp-metric-legend" }, "u = distinct users · uw = user-weeks · r = records · bots & internal excluded")
              ),
              h(
                "div",
                { className: "hp-cmd-actions" },
                ["", "curated", "emerging", "other"].map((t) =>
                  h("button", { key: t || "all", type: "button", className: "hp-btn" + (tierFilter === t ? " hp-btn-active" : ""), onClick: () => { setSelectedTheme(null); setTierFilter(t); } }, t || "ALL TIERS")
                )
              )
            ),
            themes.length === 0
              ? h("p", { className: "hp-kpi-sub" }, "No labelled themes yet. Open V · Sanctuary or ask Hermes in chat to configure a project and run pulse_sync.")
              : h(
                  "div",
                  { className: "hp-split" },
                  h(
                    "div",
                    { className: "hp-row-list" },
                    themes.map((t, idx) => {
                      const rec = Math.max(1, Number(t.records || 1));
                      const neg = Number(t.neg || 0);
                      const pos = Number(t.pos || 0);
                      const hasSent = neg + pos > 0;
                      const negW = Math.round((neg / rec) * 100);
                      const posW = Math.round((pos / rec) * 100);
                      const rank = ROMAN[idx] || String(idx + 1);
                      const displaySlug = String(t.bucket || "").replace(/^emerging:/, "");
                      return h(
                        "div",
                        {
                          key: t.bucket,
                          className: "hp-theme-row" + (selectedTheme === t.bucket ? " hp-theme-row-selected" : ""),
                          title: t.bucket,
                          onClick: () => inspectTheme(t.bucket, sourceFilter),
                        },
                        h(
                          "div",
                          { className: "hp-item-head" },
                          h(
                            "div",
                            { className: "hp-cmd-actions" },
                            h("span", { className: "hp-rank-num" }, rank),
                            h("span", { className: "hp-slug" }, displaySlug),
                            h("span", { className: "hp-tag" }, t.area || "general"),
                            t.tier === "emerging" ? h("span", { className: "hp-tag hp-tag-emerging" }, "EMERGING") : null
                          ),
                          h("span", { className: "hp-metrics" }, t.distinct_users + "u · " + t.user_weeks + "uw · " + t.records + "r")
                        ),
                        t.sample_summary ? h("div", { className: "hp-summary" }, t.sample_summary) : null,
                        h(
                          "div",
                          { className: "hp-sent-wrap" },
                          h(
                            "div",
                            { className: "hp-sent-labels" },
                            h("span", null, hasSent ? "sentiment · neg " + neg + " / pos " + pos : "sentiment · neutral / mixed"),
                            h("span", null, "via " + (t.sources || "-"))
                          ),
                          hasSent
                            ? h(
                                "div",
                                { className: "hp-sent-bar" },
                                h("div", { className: "hp-sent-neg-bar", style: { width: negW + "%" } }),
                                h("div", { className: "hp-sent-pos-bar", style: { width: posW + "%" } })
                              )
                            : h("div", { className: "hp-sent-bar-empty" })
                        )
                      );
                    })
                  ),
                  h(
                    "div",
                    null,
                    h(
                      "div",
                      { className: "hp-folio-head", style: { marginBottom: "0.85rem" } },
                      h(
                        "div",
                        null,
                        h("h3", { className: "hp-folio-title" }, "Verbatim Receipts · " + (selectedTheme || "select theme")),
                        h("div", { className: "hp-metric-legend" }, "raw_text untouched · newest first")
                      )
                    ),
                    themeQuotes.length === 0
                      ? h("p", { className: "hp-kpi-sub" }, "Click any theme on the left to inspect exact verbatim primary quotes.")
                      : h("div", { className: "hp-row-list" }, themeQuotes.map(ReceiptCard))
                  )
                )
          )
        : null,

      // II. ORACLE SEARCH
      tab === "search"
        ? h(
            "section",
            { className: "hp-folio" },
            h("div", { className: "hp-folio-head" }, h("h2", { className: "hp-folio-title" }, "II · Oracle Full-Text Search (FTS5 · Verbatim)")),
            h(
              "form",
              { onSubmit: runSearch, className: "hp-cmd-actions", style: { marginBottom: "1rem" } },
              h("input", { className: "hp-input", style: { flex: 1, minWidth: "240px" }, value: searchQuery, onChange: (e) => setSearchQuery(e.target.value), placeholder: "Query corpus (e.g. crash OR install OR memory)" }),
              h("button", { type: "submit", className: "hp-btn hp-btn-primary" }, "SEARCH")
            ),
            searchResult
              ? h(
                  "div",
                  null,
                  h("div", { className: "hp-kpi-sub", style: { marginBottom: "0.85rem" } }, (searchResult.counts.distinct_users || 0) + " distinct users · " + (searchResult.counts.user_weeks || 0) + " user-weeks · " + (searchResult.counts.matched_records || 0) + " records"),
                  h("div", { className: "hp-row-list" }, (searchResult.records || []).map(ReceiptCard))
                )
              : h("p", { className: "hp-kpi-sub" }, "Enter a keyword or FTS5 boolean query. Bots and internal accounts are excluded automatically.")
          )
        : null,

      // III. TOP THREADS
      tab === "threads"
        ? h(
            "section",
            { className: "hp-folio" },
            h("div", { className: "hp-folio-head" }, h("h2", { className: "hp-folio-title" }, "III · Crossroads (Top Threads by Distinct Participants)")),
            threads.length === 0
              ? h("p", { className: "hp-kpi-sub" }, "No threads ingested yet.")
              : h(
                  "div",
                  { className: "hp-row-list" },
                  threads.map((th) =>
                    h(
                      "div",
                      { key: th.source + ":" + th.container_id, className: "hp-receipt" },
                      h("div", { className: "hp-item-head" }, h("strong", null, th.title || th.container_id), h("span", { className: "hp-metrics" }, th.distinct_users + "u · " + th.records + "r")),
                      h("div", { className: "hp-meta" }, h("span", null, th.source + " · last seen " + String(th.last_seen || "").slice(0, 10)), th.sample_url ? h("a", { className: "hp-link", href: th.sample_url, target: "_blank", rel: "noreferrer" }, "open thread ↗") : null)
                    )
                  )
                )
          )
        : null,

      // IV. RELEASE IMPACT
      tab === "impact"
        ? h(
            "section",
            { className: "hp-folio" },
            h("div", { className: "hp-folio-head" }, h("h2", { className: "hp-folio-title" }, "IV · Metron (Before vs After Release / Milestone)")),
            h(
              "form",
              { onSubmit: runImpact, className: "hp-cmd-actions" },
              h("input", { className: "hp-input", style: { flex: 1, minWidth: "200px" }, value: impactQuery, onChange: (e) => setImpactQuery(e.target.value), placeholder: "Topic query (e.g. windows OR latency)" }),
              h("input", { className: "hp-input", style: { width: "220px" }, value: impactTarget, onChange: (e) => setImpactTarget(e.target.value), placeholder: "Tag (v1.2.0) or YYYY-MM-DD" }),
              h("button", { type: "submit", className: "hp-btn hp-btn-primary" }, "MEASURE")
            ),
            releases.length > 0
              ? h(
                  "div",
                  { className: "hp-constellation", style: { marginTop: "0.85rem" } },
                  h("span", { className: "hp-kpi-sub" }, "Tracked releases:"),
                  releases.slice(0, 8).map((r) => h("button", { key: r.id, type: "button", className: "hp-btn", onClick: () => setImpactTarget(r.tag_or_number) }, r.tag_or_number))
                )
              : null,
            impactResult && impactResult.error
              ? h("p", { className: "hp-delta-up", style: { marginTop: "0.85rem" } }, impactResult.error)
              : impactResult && impactResult.before
              ? (function () {
                  const b = Number(impactResult.before.counts.distinct_users || 0);
                  const a = Number(impactResult.after.counts.distinct_users || 0);
                  const delta = b > 0 ? Math.round(((a - b) / b) * 100) : 0;
                  return h(
                    "div",
                    { className: "hp-impact-grid" },
                    KpiCard("ANTE", "ΠΡΙΝ", "Before " + impactResult.release.tag, b + " users", (impactResult.before.counts.user_weeks || 0) + " user-weeks · " + (impactResult.before.counts.matched_records || 0) + " recs", null),
                    KpiCard("POST", "ΜΕΤΑ", "After " + impactResult.release.tag, a + " users (" + (delta > 0 ? "+" : "") + delta + "%)", (impactResult.after.counts.user_weeks || 0) + " user-weeks · " + (impactResult.after.counts.matched_records || 0) + " recs", b > 0 ? Math.min(100, Math.round((a / b) * 100)) : 50)
                  );
                })()
              : null
          )
        : null,

      // V. SANCTUARY / SETUP
      tab === "setup"
        ? h(
            "section",
            { className: "hp-folio" },
            h("div", { className: "hp-folio-head" }, h("h2", { className: "hp-folio-title" }, "V · Sanctuary (Project, Sources & BYO Keys)")),
            h("p", { className: "hp-kpi-sub", style: { marginBottom: "1rem" } }, "Reddit (Arctic Shift) and Hacker News (Algolia) run at $0 with zero keys. Configure optional secrets safely via `hermes plugins config hermes-pulse` or Desktop Settings -> Plugins."),
            h(
              "form",
              { onSubmit: saveConfig },
              h(
                "div",
                { className: "hp-form-grid" },
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Project / Brand / Topic"), h("input", { className: "hp-input", value: form.name, onChange: (e) => setF("name", e.target.value), placeholder: "e.g. KeryxDB" })),
                h(
                  "div",
                  { className: "hp-field" },
                  h("label", { className: "hp-field-label" }, "Starter Preset"),
                  h(
                    "select",
                    { className: "hp-select", value: form.preset, onChange: (e) => setF("preset", e.target.value) },
                    h("option", { value: "oss_project" }, "oss_project (OSS / Dev Tool)"),
                    h("option", { value: "product_brand" }, "product_brand (SaaS / Company)"),
                    h("option", { value: "topic_radar" }, "topic_radar (Industry / Trend)")
                  )
                ),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Short Description (for ctx.llm)"), h("input", { className: "hp-input", value: form.desc, onChange: (e) => setF("desc", e.target.value) })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "GitHub Repos (owner/repo)"), h("input", { className: "hp-input", value: form.ghRepos, onChange: (e) => setF("ghRepos", e.target.value), placeholder: "org/repo" })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Reddit Home Subreddits"), h("input", { className: "hp-input", value: form.rdHome, onChange: (e) => setF("rdHome", e.target.value), placeholder: "myproject" })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Reddit Watched Subreddits"), h("input", { className: "hp-input", value: form.rdWatched, onChange: (e) => setF("rdWatched", e.target.value), placeholder: "selfhosted, programming" })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Reddit Keywords"), h("input", { className: "hp-input", value: form.rdKeywords, onChange: (e) => setF("rdKeywords", e.target.value), placeholder: "keryxdb" })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Hacker News Queries ($0, zero key)"), h("input", { className: "hp-input", value: form.hnQueries, onChange: (e) => setF("hnQueries", e.target.value), placeholder: "KeryxDB" })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "YouTube Queries (free YOUTUBE_API_KEY)"), h("input", { className: "hp-input", value: form.ytQueries, onChange: (e) => setF("ytQueries", e.target.value), placeholder: '"KeryxDB" tutorial' })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Internal Handles (excluded)"), h("input", { className: "hp-input", value: form.internals, onChange: (e) => setF("internals", e.target.value), placeholder: "founder1, official" })),
                h("div", { className: "hp-field" }, h("label", { className: "hp-field-label" }, "Optional X API v2 Query"), h("input", { className: "hp-input", value: form.xQuery, onChange: (e) => setF("xQuery", e.target.value), placeholder: '("KeryxDB") -is:retweet' })),
                h(
                  "div",
                  { className: "hp-field" },
                  h("label", { className: "hp-field-label" }, "X 30d Cap (USD) & Toggle"),
                  h(
                    "div",
                    { className: "hp-cmd-actions" },
                    h("input", { className: "hp-input", type: "number", step: "0.5", style: { width: "110px" }, value: form.xBudget, onChange: (e) => setF("xBudget", e.target.value) }),
                    h("label", { className: "hp-kpi-sub", style: { display: "inline-flex", alignItems: "center", gap: "0.4rem" } }, h("input", { type: "checkbox", checked: form.xEnabled, onChange: (e) => setF("xEnabled", e.target.checked) }), "Enable X")
                  )
                )
              ),
              h("div", { style: { marginTop: "1.1rem" } }, h("button", { type: "submit", className: "hp-btn hp-btn-primary" }, h(MercuryIcon), "SAVE CONFIGURATION"))
            )
          )
        : null
    );
  }

  window.__HERMES_PLUGINS__.register("hermes-pulse", PulsePage);
})();

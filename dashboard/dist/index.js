/* hermes-pulse Web Dashboard tab (zero-build IIFE using window.__HERMES_PLUGIN_SDK__) */
(function () {
  "use strict";

  const SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;

  const { React } = SDK;
  const h = React.createElement;
  const { useState, useEffect, useCallback } = SDK.hooks;
  const { Card, CardHeader, CardTitle, CardContent, Badge, Button, Input, Label } = SDK.components;
  const fetchJSON = SDK.fetchJSON;

  const API = "/api/plugins/hermes-pulse";

  function formatCSVList(arr) {
    return Array.isArray(arr) ? arr.join(", ") : "";
  }

  function parseCSVList(str) {
    return String(str || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }

  function PulsePage() {
    const [tab, setTab] = useState("themes");
    const [overview, setOverview] = useState(null);
    const [themes, setThemes] = useState([]);
    const [threads, setThreads] = useState([]);
    const [releases, setReleases] = useState([]);
    const [configData, setConfigData] = useState(null);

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

    // Setup form fields
    const [projName, setProjName] = useState("");
    const [projDesc, setProjDesc] = useState("");
    const [preset, setPreset] = useState("oss_project");
    const [ghRepos, setGhRepos] = useState("");
    const [rdHome, setRdHome] = useState("");
    const [rdWatched, setRdWatched] = useState("");
    const [rdKeywords, setRdKeywords] = useState("");
    const [hnQueries, setHnQueries] = useState("");
    const [ytQueries, setYtQueries] = useState("");
    const [xEnabled, setXEnabled] = useState(false);
    const [xQuery, setXQuery] = useState("");
    const [xBudget, setXBudget] = useState("10");
    const [internalHandles, setInternalHandles] = useState("");

    const loadAll = useCallback(async () => {
      try {
        const [ov, th, tr, rel, cfg] = await Promise.all([
          fetchJSON(API + "/overview"),
          fetchJSON(
            API +
              "/themes?limit=30" +
              (sourceFilter ? "&source=" + encodeURIComponent(sourceFilter) : "") +
              (tierFilter ? "&theme_tier=" + encodeURIComponent(tierFilter) : "")
          ),
          fetchJSON(API + "/threads?limit=25" + (sourceFilter ? "&source=" + encodeURIComponent(sourceFilter) : "")),
          fetchJSON(API + "/releases?limit=20"),
          fetchJSON(API + "/config"),
        ]);
        setOverview(ov);
        setThemes(th.themes || []);
        setThreads(tr.threads || []);
        setReleases(rel.releases || []);
        setConfigData(cfg);
        setSyncing(Boolean(ov && ov.sync_state && ov.sync_state.running));

        if (cfg && cfg.config) {
          const c = cfg.config;
          setProjName((c.project && c.project.name) || "");
          setProjDesc((c.project && c.project.description) || "");
          setPreset((c.project && c.project.preset) || "oss_project");
          setGhRepos(formatCSVList(c.sources && c.sources.github && c.sources.github.repos));
          setRdHome(formatCSVList(c.sources && c.sources.reddit && c.sources.reddit.home_subreddits));
          setRdWatched(formatCSVList(c.sources && c.sources.reddit && c.sources.reddit.watched_subreddits));
          setRdKeywords(formatCSVList(c.sources && c.sources.reddit && c.sources.reddit.keywords));
          setHnQueries(formatCSVList(c.sources && c.sources.hackernews && c.sources.hackernews.queries));
          setYtQueries(formatCSVList(c.sources && c.sources.youtube && c.sources.youtube.queries));
          setXEnabled(Boolean(c.sources && c.sources.x && c.sources.x.enabled));
          setXQuery((c.sources && c.sources.x && c.sources.x.query) || "");
          setXBudget(String((c.sources && c.sources.x && c.sources.x.monthly_budget_usd) ?? 10));
          setInternalHandles(formatCSVList(c.filters && c.filters.internal_handles));
        }
      } catch (err) {
        setNotice("Failed to load pulse data: " + String(err));
      }
    }, [sourceFilter, tierFilter]);

    useEffect(() => {
      loadAll();
    }, [loadAll]);

    useEffect(() => {
      if (!syncing) return;
      const timer = setInterval(async () => {
        try {
          const st = await fetchJSON(API + "/sync-status");
          if (!st.running) {
            setSyncing(false);
            if (st.last_error) {
              setNotice("Sync error: " + st.last_error);
            } else if (st.last_result) {
              setNotice("Sync complete: +" + (st.last_result.total_inserted || 0) + " new records.");
            }
            loadAll();
          }
        } catch (_e) {
          setSyncing(false);
        }
      }, 2500);
      return () => clearInterval(timer);
    }, [syncing, loadAll]);

    const triggerSync = async () => {
      setNotice("");
      try {
        await fetchJSON(API + "/sync", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ label: true }),
        });
        setSyncing(true);
        setNotice("Background sync started...");
      } catch (err) {
        setNotice("Could not start sync: " + String(err));
      }
    };

    const inspectTheme = async (bucket) => {
      setSelectedTheme(bucket);
      try {
        const res = await fetchJSON(
          API +
            "/quotes?canonical_theme=" +
            encodeURIComponent(bucket) +
            "&limit=12" +
            (sourceFilter ? "&source=" + encodeURIComponent(sourceFilter) : "")
        );
        setThemeQuotes(res.quotes || []);
      } catch (err) {
        setNotice("Quote lookup failed: " + String(err));
      }
    };

    const runSearch = async (e) => {
      if (e) e.preventDefault();
      if (!searchQuery.trim()) return;
      try {
        const res = await fetchJSON(
          API +
            "/search?q=" +
            encodeURIComponent(searchQuery.trim()) +
            "&limit=25" +
            (sourceFilter ? "&source=" + encodeURIComponent(sourceFilter) : "")
        );
        setSearchResult(res);
      } catch (err) {
        setNotice("Search failed: " + String(err));
      }
    };

    const runImpact = async (e) => {
      if (e) e.preventDefault();
      if (!impactQuery.trim() || !impactTarget.trim()) return;
      try {
        const res = await fetchJSON(
          API +
            "/release-impact?q=" +
            encodeURIComponent(impactQuery.trim()) +
            "&target=" +
            encodeURIComponent(impactTarget.trim())
        );
        setImpactResult(res);
      } catch (err) {
        setNotice("Release impact check failed: " + String(err));
      }
    };

    const saveConfig = async (e) => {
      if (e) e.preventDefault();
      try {
        await fetchJSON(API + "/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            project: { name: projName, description: projDesc, preset },
            sources: {
              github: { enabled: parseCSVList(ghRepos).length > 0, repos: parseCSVList(ghRepos) },
              reddit: {
                enabled: true,
                home_subreddits: parseCSVList(rdHome),
                watched_subreddits: parseCSVList(rdWatched),
                keywords: parseCSVList(rdKeywords),
              },
              hackernews: { enabled: parseCSVList(hnQueries).length > 0, queries: parseCSVList(hnQueries) },
              youtube: { enabled: parseCSVList(ytQueries).length > 0, queries: parseCSVList(ytQueries) },
              x: {
                enabled: xEnabled,
                query: xQuery,
                monthly_budget_usd: parseFloat(xBudget) || 10.0,
              },
            },
            filters: { internal_handles: parseCSVList(internalHandles) },
          }),
        });
        setNotice("Configuration saved.");
        loadAll();
      } catch (err) {
        setNotice("Failed to save config: " + String(err));
      }
    };

    const totals = (overview && overview.totals) || { clean_records: 0, distinct_users: 0, user_weeks: 0 };
    const labeled = (overview && overview.labeled) || { labeled_records: 0, on_topic_records: 0, off_topic_excluded: 0 };
    const xBudgetInfo = (overview && overview.x_budget) || { spent_30d_usd: 0, monthly_budget_usd: 10 };
    const readiness = (overview && overview.sources_readiness) || [];
    const activeProjectName = (overview && overview.project && overview.project.name) || "Unconfigured Project";

    return h(
      "div",
      { className: "hp-shell" },
      // Header
      h(
        "div",
        { className: "hp-header" },
        h(
          "div",
          null,
          h("h1", { className: "hp-title" }, "Hermes Pulse · " + activeProjectName),
          h(
            "p",
            { className: "hp-subtitle" },
            "Multi-source community & social intelligence · distinct users, user-weeks & verbatim quotes"
          )
        ),
        h(
          "div",
          { className: "hp-pill-row" },
          h(
            "select",
            {
              value: sourceFilter,
              onChange: (e) => setSourceFilter(e.target.value),
              style: {
                background: "var(--color-card)",
                color: "var(--color-foreground)",
                border: "1px solid var(--color-border)",
                borderRadius: "6px",
                padding: "0.35rem 0.6rem",
                fontSize: "0.82rem",
              },
            },
            h("option", { value: "" }, "All sources"),
            h("option", { value: "reddit" }, "Reddit"),
            h("option", { value: "hackernews" }, "Hacker News"),
            h("option", { value: "github" }, "GitHub"),
            h("option", { value: "youtube" }, "YouTube"),
            h("option", { value: "x" }, "X")
          ),
          h(Button, { onClick: triggerSync, disabled: syncing }, syncing ? "Syncing..." : "Sync Now"),
          h(Button, { variant: "outline", onClick: loadAll }, "Refresh")
        )
      ),

      notice
        ? h(
            "div",
            {
              style: {
                padding: "0.6rem 0.9rem",
                borderRadius: "6px",
                border: "1px solid var(--color-border)",
                background: "var(--color-card)",
                fontSize: "0.84rem",
              },
            },
            notice
          )
        : null,

      // KPI Strip
      h(
        "div",
        { className: "hp-kpi-grid" },
        h(
          "div",
          { className: "hp-kpi-card" },
          h("div", { className: "hp-kpi-label" }, "Distinct Users"),
          h("div", { className: "hp-kpi-value" }, String(totals.distinct_users || 0)),
          h("div", { className: "hp-kpi-sub" }, (totals.user_weeks || 0) + " user-weeks")
        ),
        h(
          "div",
          { className: "hp-kpi-card" },
          h("div", { className: "hp-kpi-label" }, "Clean Records"),
          h("div", { className: "hp-kpi-value" }, String(totals.clean_records || 0)),
          h(
            "div",
            { className: "hp-kpi-sub" },
            ((overview && overview.filtered_out && overview.filtered_out.bot_records) || 0) + " bots filtered"
          )
        ),
        h(
          "div",
          { className: "hp-kpi-card" },
          h("div", { className: "hp-kpi-label" }, "Labelled"),
          h("div", { className: "hp-kpi-value" }, String(labeled.labeled_records || 0)),
          h("div", { className: "hp-kpi-sub" }, (labeled.off_topic_excluded || 0) + " off-topic excluded")
        ),
        h(
          "div",
          { className: "hp-kpi-card" },
          h("div", { className: "hp-kpi-label" }, "X 30d Spend"),
          h("div", { className: "hp-kpi-value" }, "$" + Number(xBudgetInfo.spent_30d_usd || 0).toFixed(2)),
          h("div", { className: "hp-kpi-sub" }, "Cap $" + Number(xBudgetInfo.monthly_budget_usd || 0).toFixed(2) + "/30d")
        )
      ),

      // Source readiness strip
      h(
        "div",
        { className: "hp-pill-row" },
        readiness.map((s) => {
          const dotCls =
            !s.enabled ? "hp-dot hp-dot-off" : s.configured ? "hp-dot hp-dot-ok" : "hp-dot hp-dot-warn";
          return h(
            "span",
            { key: s.source, className: "hp-pill", title: s.cost + " · " + s.detail },
            h("span", { className: dotCls }),
            h("strong", null, s.source),
            h("span", { style: { color: "var(--color-muted-foreground)" } }, s.detail)
          );
        })
      ),

      // Navigation buttons
      h(
        "div",
        { className: "hp-pill-row" },
        [
          ["themes", "Themes"],
          ["search", "Search & Quotes"],
          ["threads", "Top Threads"],
          ["impact", "Release Impact"],
          ["setup", "Sources & Setup"],
        ].map(([id, label]) =>
          h(
            Button,
            {
              key: id,
              variant: tab === id ? "default" : "outline",
              size: "sm",
              onClick: () => setTab(id),
            },
            label
          )
        )
      ),

      // TAB: THEMES
      tab === "themes"
        ? h(
            Card,
            null,
            h(
              CardHeader,
              null,
              h(
                "div",
                { className: "hp-item-head" },
                h(CardTitle, null, "Top Themes (by Distinct Users)"),
                h(
                  "div",
                  { className: "hp-pill-row" },
                  ["", "curated", "emerging", "other"].map((t) =>
                    h(
                      Button,
                      {
                        key: t || "all",
                        size: "sm",
                        variant: tierFilter === t ? "default" : "outline",
                        onClick: () => setTierFilter(t),
                      },
                      t || "All tiers"
                    )
                  )
                )
              )
            ),
            h(
              CardContent,
              null,
              themes.length === 0
                ? h(
                    "p",
                    { className: "hp-subtitle" },
                    "No labelled themes yet. Configure a project under 'Sources & Setup' (or tell Hermes in chat what to track) and run Sync."
                  )
                : h(
                    "div",
                    { className: "hp-row-list" },
                    themes.map((t) =>
                      h(
                        "div",
                        {
                          key: t.bucket,
                          className: "hp-item hp-item-clickable",
                          onClick: () => inspectTheme(t.bucket),
                        },
                        h(
                          "div",
                          { className: "hp-item-head" },
                          h(
                            "div",
                            { className: "hp-pill-row" },
                            h("strong", { className: "hp-mono" }, t.bucket),
                            h(Badge, { variant: "secondary" }, t.area || "general"),
                            t.tier === "emerging"
                              ? h("span", { className: "hp-tier-emerging" }, "emerging")
                              : null
                          ),
                          h(
                            "div",
                            { className: "hp-mono", style: { fontSize: "0.84rem" } },
                            t.distinct_users + "u · " + t.user_weeks + "uw · " + t.records + "r"
                          )
                        ),
                        t.sample_summary
                          ? h("div", { className: "hp-quote-text" }, t.sample_summary)
                          : null,
                        h(
                          "div",
                          { className: "hp-meta" },
                          h("span", { className: "hp-sent-neg" }, "neg: " + (t.neg || 0)),
                          h("span", { className: "hp-sent-pos" }, "pos: " + (t.pos || 0)),
                          h("span", null, "sources: " + (t.sources || "-"))
                        )
                      )
                    )
                  ),
              selectedTheme
                ? h(
                    "div",
                    { style: { marginTop: "1.25rem" } },
                    h("h3", { style: { fontSize: "1rem", marginBottom: "0.6rem" } }, "Verbatim Quotes · " + selectedTheme),
                    h(
                      "div",
                      { className: "hp-row-list" },
                      themeQuotes.map((q) =>
                        h(
                          "div",
                          { key: q.id, className: "hp-item" },
                          h(
                            "div",
                            { className: "hp-item-head" },
                            h("span", { className: "hp-mono" }, q.source + " · " + q.author),
                            h("span", { className: "hp-subtitle" }, String(q.created_at || "").slice(0, 10))
                          ),
                          h("div", { className: "hp-quote-text" }, q.verbatim_text),
                          h(
                            "div",
                            { className: "hp-meta" },
                            h("a", { className: "hp-link", href: q.url, target: "_blank", rel: "noreferrer" }, "Open source")
                          )
                        )
                      )
                    )
                  )
                : null
            )
          )
        : null,

      // TAB: SEARCH & QUOTES
      tab === "search"
        ? h(
            Card,
            null,
            h(CardHeader, null, h(CardTitle, null, "Full-Text Search (FTS5, Verbatim)")),
            h(
              CardContent,
              null,
              h(
                "form",
                { onSubmit: runSearch, className: "hp-pill-row", style: { marginBottom: "1rem" } },
                h(Input, {
                  value: searchQuery,
                  onChange: (e) => setSearchQuery(e.target.value),
                  placeholder: "Search keywords (e.g. crash OR install)",
                  style: { flex: 1, minWidth: "240px" },
                }),
                h(Button, { type: "submit" }, "Search")
              ),
              searchResult
                ? h(
                    "div",
                    null,
                    h(
                      "p",
                      { className: "hp-subtitle", style: { marginBottom: "0.75rem" } },
                      (searchResult.counts.distinct_users || 0) +
                        " distinct users · " +
                        (searchResult.counts.user_weeks || 0) +
                        " user-weeks · " +
                        (searchResult.counts.matched_records || 0) +
                        " records"
                    ),
                    h(
                      "div",
                      { className: "hp-row-list" },
                      (searchResult.records || []).map((r) =>
                        h(
                          "div",
                          { key: r.id, className: "hp-item" },
                          h(
                            "div",
                            { className: "hp-item-head" },
                            h("span", { className: "hp-mono" }, r.source + " · " + (r.author_handle || "(unknown)")),
                            h("span", { className: "hp-subtitle" }, String(r.created_at || "").slice(0, 10))
                          ),
                          r.title ? h("strong", { style: { display: "block", marginTop: "0.3rem" } }, r.title) : null,
                          h("div", { className: "hp-quote-text" }, r.raw_text),
                          h(
                            "div",
                            { className: "hp-meta" },
                            h("a", { className: "hp-link", href: r.url, target: "_blank", rel: "noreferrer" }, "Open source")
                          )
                        )
                      )
                    )
                  )
                : null
            )
          )
        : null,

      // TAB: TOP THREADS
      tab === "threads"
        ? h(
            Card,
            null,
            h(CardHeader, null, h(CardTitle, null, "Top Threads by Distinct Participants")),
            h(
              CardContent,
              null,
              threads.length === 0
                ? h("p", { className: "hp-subtitle" }, "No threads ingested yet.")
                : h(
                    "div",
                    { className: "hp-row-list" },
                    threads.map((th) =>
                      h(
                        "div",
                        { key: th.source + ":" + th.container_id, className: "hp-item" },
                        h(
                          "div",
                          { className: "hp-item-head" },
                          h("strong", null, th.title || th.container_id),
                          h("span", { className: "hp-mono" }, th.distinct_users + "u · " + th.records + "r")
                        ),
                        h(
                          "div",
                          { className: "hp-meta" },
                          h("span", null, th.source),
                          h("span", null, "last seen: " + String(th.last_seen || "").slice(0, 10)),
                          th.sample_url
                            ? h("a", { className: "hp-link", href: th.sample_url, target: "_blank", rel: "noreferrer" }, "Open thread")
                            : null
                        )
                      )
                    )
                  )
            )
          )
        : null,

      // TAB: RELEASE IMPACT
      tab === "impact"
        ? h(
            Card,
            null,
            h(CardHeader, null, h(CardTitle, null, "Release / Milestone Before-vs-After Impact")),
            h(
              CardContent,
              null,
              h(
                "form",
                { onSubmit: runImpact, className: "hp-pill-row", style: { marginBottom: "1rem" } },
                h(Input, {
                  value: impactQuery,
                  onChange: (e) => setImpactQuery(e.target.value),
                  placeholder: "Topic query (e.g. windows OR memory)",
                  style: { flex: 1, minWidth: "200px" },
                }),
                h(Input, {
                  value: impactTarget,
                  onChange: (e) => setImpactTarget(e.target.value),
                  placeholder: "Release tag (v1.0.0) or YYYY-MM-DD",
                  style: { width: "220px" },
                }),
                h(Button, { type: "submit" }, "Compare")
              ),
              releases.length > 0
                ? h(
                    "div",
                    { className: "hp-pill-row", style: { marginBottom: "1rem" } },
                    h("span", { className: "hp-subtitle" }, "Tracked releases:"),
                    releases.slice(0, 8).map((r) =>
                      h(
                        Button,
                        {
                          key: r.id,
                          size: "sm",
                          variant: "outline",
                          onClick: () => setImpactTarget(r.tag_or_number),
                        },
                        r.tag_or_number
                      )
                    )
                  )
                : null,
              impactResult && impactResult.error
                ? h("p", { className: "hp-sent-neg" }, impactResult.error)
                : impactResult && impactResult.before
                ? h(
                    "div",
                    { className: "hp-kpi-grid" },
                    h(
                      "div",
                      { className: "hp-kpi-card" },
                      h("div", { className: "hp-kpi-label" }, "Before " + impactResult.release.tag),
                      h("div", { className: "hp-kpi-value" }, (impactResult.before.counts.distinct_users || 0) + " users"),
                      h(
                        "div",
                        { className: "hp-kpi-sub" },
                        (impactResult.before.counts.user_weeks || 0) +
                          " user-weeks · " +
                          (impactResult.before.counts.matched_records || 0) +
                          " recs"
                      )
                    ),
                    h(
                      "div",
                      { className: "hp-kpi-card" },
                      h("div", { className: "hp-kpi-label" }, "After " + impactResult.release.tag),
                      h("div", { className: "hp-kpi-value" }, (impactResult.after.counts.distinct_users || 0) + " users"),
                      h(
                        "div",
                        { className: "hp-kpi-sub" },
                        (impactResult.after.counts.user_weeks || 0) +
                          " user-weeks · " +
                          (impactResult.after.counts.matched_records || 0) +
                          " recs"
                      )
                    )
                  )
                : null
            )
          )
        : null,

      // TAB: SOURCES & SETUP
      tab === "setup"
        ? h(
            Card,
            null,
            h(CardHeader, null, h(CardTitle, null, "Project, Sources & API Key Status")),
            h(
              CardContent,
              null,
              h(
                "p",
                { className: "hp-subtitle", style: { marginBottom: "1rem" } },
                "Reddit (Arctic Shift) and Hacker News (Algolia) work at $0 with zero keys. Add optional keys (GITHUB_TOKEN, YOUTUBE_API_KEY, X_BEARER_TOKEN) safely via `hermes plugins config hermes-pulse` or Desktop Settings -> Plugins."
              ),
              h(
                "form",
                { onSubmit: saveConfig },
                h(
                  "div",
                  { className: "hp-form-grid" },
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Project / Brand / Topic Name"),
                    h(Input, { value: projName, onChange: (e) => setProjName(e.target.value), placeholder: "e.g. AcmeDB" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Starter Preset"),
                    h(
                      "select",
                      {
                        value: preset,
                        onChange: (e) => setPreset(e.target.value),
                        style: {
                          background: "var(--color-card)",
                          color: "var(--color-foreground)",
                          border: "1px solid var(--color-border)",
                          borderRadius: "6px",
                          padding: "0.45rem 0.6rem",
                        },
                      },
                      h("option", { value: "oss_project" }, "oss_project (OSS / Dev Tool)"),
                      h("option", { value: "product_brand" }, "product_brand (SaaS / Company)"),
                      h("option", { value: "topic_radar" }, "topic_radar (Industry / Trend)")
                    )
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Short Description (for LLM labeller)"),
                    h(Input, { value: projDesc, onChange: (e) => setProjDesc(e.target.value), placeholder: "1-2 sentences describing what to match" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "GitHub Repos (comma-separated owner/repo)"),
                    h(Input, { value: ghRepos, onChange: (e) => setGhRepos(e.target.value), placeholder: "org/repo1, org/repo2" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Reddit Home Subreddits (full posts + comments)"),
                    h(Input, { value: rdHome, onChange: (e) => setRdHome(e.target.value), placeholder: "myproject" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Reddit Watched Subreddits (keyword-filtered)"),
                    h(Input, { value: rdWatched, onChange: (e) => setRdWatched(e.target.value), placeholder: "selfhosted, programming" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Reddit Keywords"),
                    h(Input, { value: rdKeywords, onChange: (e) => setRdKeywords(e.target.value), placeholder: "acmedb, acme db" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Hacker News Queries ($0, zero key)"),
                    h(Input, { value: hnQueries, onChange: (e) => setHnQueries(e.target.value), placeholder: "AcmeDB" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "YouTube Queries (free YOUTUBE_API_KEY)"),
                    h(Input, { value: ytQueries, onChange: (e) => setYtQueries(e.target.value), placeholder: '"AcmeDB" tutorial' })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Internal Team Handles (excluded from counts)"),
                    h(Input, { value: internalHandles, onChange: (e) => setInternalHandles(e.target.value), placeholder: "founder1, official_acct" })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "Optional X API v2 Query (requires X_BEARER_TOKEN)"),
                    h(Input, { value: xQuery, onChange: (e) => setXQuery(e.target.value), placeholder: '("AcmeDB") -is:retweet' })
                  ),
                  h(
                    "div",
                    { className: "hp-field" },
                    h(Label, null, "X 30-day Budget Cap (USD)"),
                    h(
                      "div",
                      { className: "hp-pill-row" },
                      h(Input, {
                        type: "number",
                        step: "0.5",
                        value: xBudget,
                        onChange: (e) => setXBudget(e.target.value),
                        style: { width: "120px" },
                      }),
                      h(
                        "label",
                        { style: { display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.84rem" } },
                        h("input", {
                          type: "checkbox",
                          checked: xEnabled,
                          onChange: (e) => setXEnabled(e.target.checked),
                        }),
                        "Enable X"
                      )
                    )
                  )
                ),
                h("div", { style: { marginTop: "1rem" } }, h(Button, { type: "submit" }, "Save Configuration"))
              )
            )
          )
        : null
    );
  }

  window.__HERMES_PLUGINS__.register("hermes-pulse", PulsePage);
})();

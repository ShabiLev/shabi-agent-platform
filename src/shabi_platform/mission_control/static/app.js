(function () {
  "use strict";
  // All server-provided strings reach the DOM ONLY through textContent / text nodes (no HTML parsing sinks).
  var I18N = {
    en: {
      title: "Mission Control", lang: "Language", auto: "Auto-refresh", refresh: "Refresh", skip: "Skip to content",
      projects: "Projects", summary: "Summary", tasks: "Tasks", detail: "Task detail", session: "Session", status: "Status",
      search: "Search", all: "All", loading: "Loading...", noProjects: "No projects found. Register a project or ingest events (shabi mission-control status).",
      noEvents: "No events recorded for this project yet.", noTasks: "No tasks match the current filters.",
      error: "Could not load data", offline: "Offline: the Mission Control server is unreachable. Showing the last data received; it may be stale.",
      demoBanner: "DEMO MODE: fixture data, not read from any real project. Nothing here reflects real work.",
      live: "LIVE", stale: "STALE", unavailable: "UNAVAILABLE", demo: "DEMO", connected: "Connected", disconnected: "Offline",
      progress: "Progress (verified / planned tasks)", noPlan: "Progress unavailable: no readable plan. It is not estimated.",
      planChanged: "Plan changed since first observed", planSame: "Plan unchanged since first observed", rev: "plan revision",
      freshness: "Freshness", tokens: "Tokens and cost", tokKnown: "known", tokEst: "estimated", tokUnavail: "unavailable",
      integrity: "Event log integrity", quarantined: "quarantined lines", chainGaps: "chain gaps", events: "events",
      planStatus: "Plan source", backlog: "Backlog", hooks: "Runtime hook events", checkpoints: "Checkpoints",
      id: "ID", title_: "Title", state: "State", owner: "Owner", review: "Review", elapsed: "Elapsed", toolCalls: "Tool calls", errors: "Errors",
      retries: "Retries", prev: "Previous", next: "Next", page: "Showing", of: "of", exportJson: "Download redacted report (JSON)",
      exportMd: "Download redacted report (Markdown)", deps: "Dependencies", agents: "Agents / owners", profile: "Execution profile",
      action: "Current action", started: "First activity", last: "Last activity", approvals: "Approvals", blockers: "Blockers",
      evidence: "Evidence", artifacts: "Artifacts", vcs: "Commit / PR / CI", recent: "Recent events", none: "none", unknownV: "not available",
      graph: "Dependency graph", close: "Close detail", reviewer: "Reviewer", attempts: "Attempts", elapsedBasisNow: "(running, live)",
      elapsedBasisLast: "(as of last event)", usageNote: "Known and estimated figures are never added together.",
      sources: "Sources", dependsOn: "depends on", noDeps: "no dependencies", stateSource: "State source", sessions: "Sessions",
      updated: "Data updated", selectProject: "Select a project to begin.", verifiedLbl: "verified", missingLbl: "missing", corruptLbl: "corrupt",
      uncheckedLbl: "unchecked", reportedLbl: "reported (not verified)", openTask: "Open task",
      catalog: "Catalog", catalogTitle: "Capability catalog", cSkills: "Skills", cAgents: "Agents", cWorkflows: "Workflows", cPacks: "Packs",
      cHub: "Skill hub entries", cName: "Name", cVersion: "Version", cStatus: "Status", cLicense: "License", cState: "Quarantine / approval",
      cDesc: "Description", cNone: "No entries.", cQuarantined: "QUARANTINED", cApproved: "APPROVED", cPending: "not approved",
      cHubEmpty: "No skill-hub entries (nothing imported)."
    },
    he: {
      title: "מרכז בקרה", lang: "שפה", auto: "רענון אוטומטי", refresh: "רענן", skip: "דלג לתוכן",
      projects: "פרויקטים", summary: "סיכום", tasks: "משימות", detail: "פרטי משימה", session: "סשן", status: "סטטוס",
      search: "חיפוש", all: "הכול", loading: "טוען...", noProjects: "לא נמצאו פרויקטים. יש לרשום פרויקט או לקלוט אירועים (shabi mission-control status).",
      noEvents: "עדיין לא נרשמו אירועים עבור הפרויקט.", noTasks: "אין משימות התואמות את המסננים.",
      error: "לא ניתן לטעון נתונים", offline: "לא מחובר: שרת מרכז הבקרה אינו זמין. מוצגים הנתונים האחרונים שהתקבלו והם עשויים להיות מיושנים.",
      demoBanner: "מצב הדגמה: נתוני דוגמה, לא נקראו מפרויקט אמיתי. דבר מכאן אינו משקף עבודה אמיתית.",
      live: "חי", stale: "מיושן", unavailable: "לא זמין", demo: "הדגמה", connected: "מחובר", disconnected: "לא מחובר",
      progress: "התקדמות (משימות מאומתות / מתוכננות)", noPlan: "ההתקדמות אינה זמינה: אין תוכנית קריאה. היא אינה מוערכת.",
      planChanged: "התוכנית השתנתה מאז התצפית הראשונה", planSame: "התוכנית לא השתנתה מאז התצפית הראשונה", rev: "גרסת תוכנית",
      freshness: "עדכניות", tokens: "טוקנים ועלות", tokKnown: "ידוע", tokEst: "מוערך", tokUnavail: "לא זמין",
      integrity: "שלמות יומן האירועים", quarantined: "שורות בהסגר", chainGaps: "פערים בשרשרת", events: "אירועים",
      planStatus: "מקור התוכנית", backlog: "בקלוג", hooks: "אירועי הוק של זמן ריצה", checkpoints: "נקודות ביקורת",
      id: "מזהה", title_: "כותרת", state: "מצב", owner: "אחראי", review: "סקירה", elapsed: "זמן שחלף", toolCalls: "קריאות כלי", errors: "שגיאות",
      retries: "ניסיונות חוזרים", prev: "הקודם", next: "הבא", page: "מוצגים", of: "מתוך", exportJson: "הורדת דוח מצונזר (JSON)",
      exportMd: "הורדת דוח מצונזר (Markdown)", deps: "תלויות", agents: "סוכנים / אחראים", profile: "פרופיל הרצה",
      action: "פעולה נוכחית", started: "פעילות ראשונה", last: "פעילות אחרונה", approvals: "אישורים", blockers: "חסמים",
      evidence: "ראיות", artifacts: "תוצרים", vcs: "קומיט / PR / CI", recent: "אירועים אחרונים", none: "אין", unknownV: "לא זמין",
      graph: "גרף תלויות", close: "סגור פרטים", reviewer: "סוקר", attempts: "ניסיונות", elapsedBasisNow: "(רץ, חי)",
      elapsedBasisLast: "(נכון לאירוע האחרון)", usageNote: "נתונים ידועים ומוערכים לעולם אינם מסוכמים יחד.",
      sources: "מקורות", dependsOn: "תלוי ב", noDeps: "אין תלויות", stateSource: "מקור המצב", sessions: "סשנים",
      updated: "הנתונים עודכנו", selectProject: "יש לבחור פרויקט.", verifiedLbl: "מאומת", missingLbl: "חסר", corruptLbl: "פגום",
      uncheckedLbl: "לא נבדק", reportedLbl: "דווח (לא מאומת)", openTask: "פתח משימה",
      catalog: "קטלוג", catalogTitle: "קטלוג יכולות", cSkills: "כישורים", cAgents: "סוכנים", cWorkflows: "תהליכי עבודה", cPacks: "חבילות",
      cHub: "רשומות מרכז הכישורים", cName: "שם", cVersion: "גרסה", cStatus: "סטטוס", cLicense: "רישיון", cState: "הסגר / אישור",
      cDesc: "תיאור", cNone: "אין רשומות.", cQuarantined: "בהסגר", cApproved: "מאושר", cPending: "לא מאושר",
      cHubEmpty: "אין רשומות במרכז הכישורים (לא יובא דבר)."
    }
  };
  var STATES = ["planned", "running", "blocked", "failed", "review-needed", "verified", "completed", "cancelled", "unknown"];
  var GLYPH = { LIVE: "●", STALE: "▲", UNAVAILABLE: "✕", DEMO: "◆" };
  var S = { lang: "en", project: null, task: null, offset: 0, limit: 25, filters: { session: "", status: "", q: "" },
            projects: [], timer: null, lastOk: null, offline: false, summary: null, busy: 0, reqId: 0 };
  var $ = function (id) { return document.getElementById(id); };
  var t = function (k) { return (I18N[S.lang] && I18N[S.lang][k]) || I18N.en[k] || k; };

  function h(tag, attrs) {
    var el = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "text") el.textContent = v; else if (k === "class") el.className = v; else el.setAttribute(k, v === true ? "" : String(v));
    });
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c === null || c === undefined) continue;
      el.appendChild(typeof c === "object" ? c : document.createTextNode(String(c)));
    }
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }
  function val(v) { return v === null || v === undefined || v === "" ? t("unknownV") : String(v); }
  function dur(s) {
    if (s === null || s === undefined) return t("unknownV");
    s = Math.round(s); var m = Math.floor(s / 60), hh = Math.floor(m / 60);
    return hh ? hh + "h " + (m % 60) + "m" : m ? m + "m " + (s % 60) + "s" : s + "s";
  }
  function fresh(status) {
    var cls = { LIVE: "ok", STALE: "warn", UNAVAILABLE: "err", DEMO: "demo" }[status] || "info";
    return h("span", { class: "badge " + cls }, GLYPH[status] || "?", " ", t((status || "unavailable").toLowerCase()));
  }
  function stateBadge(st) {
    var cls = { verified: "ok", completed: "ok", running: "info", blocked: "err", failed: "err", "review-needed": "warn" }[st] || "info";
    return h("span", { class: "badge " + cls }, st || "unknown");
  }
  function announce(msg) { var l = $("live"); l.textContent = ""; setTimeout(function () { l.textContent = msg; }, 30); }

  // ------------------------------------------------------------ network
  function api(path) {
    var ctl = new AbortController(); var to = setTimeout(function () { ctl.abort(); }, 15000);
    return fetch(path, { headers: { Accept: "application/json" }, signal: ctl.signal, credentials: "same-origin" }).then(function (r) {
      clearTimeout(to);
      return r.text().then(function (body) {
        var j = null; try { j = JSON.parse(body); } catch (e) { /* not json */ }
        if (!r.ok) { var err = new Error((j && j.message) || ("HTTP " + r.status)); err.http = r.status; throw err; }
        if (j === null) throw new Error("invalid JSON from server");
        return j;
      });
    }, function (e) { clearTimeout(to); e.net = true; throw e; });
  }
  function setOffline(off, msg) {
    S.offline = off;
    var b = $("offline-banner"); b.hidden = !off; b.textContent = off ? t("offline") : "";
    var c = $("conn"); c.textContent = (off ? GLYPH.UNAVAILABLE : GLYPH.LIVE) + " " + (off ? t("disconnected") : t("connected"));
    c.className = "badge " + (off ? "err" : "ok");
    if (off && msg) announce(t("offline"));
  }
  function showState(kind, text) {
    var s = $("state"); s.hidden = !kind; s.className = "state" + (kind === "error" ? " error" : "");
    s.setAttribute("role", kind === "error" ? "alert" : "status"); s.textContent = text || "";
    $("main").setAttribute("aria-busy", kind === "loading" ? "true" : "false");
  }

  // ------------------------------------------------------------ static text / i18n
  function applyLang() {
    document.documentElement.lang = S.lang; document.documentElement.dir = S.lang === "he" ? "rtl" : "ltr";
    document.title = t("title");
    var map = { "app-title": "title", "lang-label": "lang", "auto-label": "auto", "skip-link": "skip", "projects-h": "projects",
                "summary-h": "summary", "tasks-h": "tasks", "detail-h": "detail", "l-session": "session", "l-status": "status", "l-q": "search",
                "catalog-btn": "catalog", "catalog-h": "catalogTitle", "l-cq": "search" };
    Object.keys(map).forEach(function (id) { $(id).textContent = t(map[id]); });
    $("refresh").textContent = t("refresh");
    $("demo-banner").textContent = t("demoBanner");
    $("tasks-caption").textContent = t("tasks");
    $("table-region").setAttribute("aria-label", t("tasks"));
    var head = $("tasks-head"); clear(head);
    ["id", "title_", "state", "owner", "review", "elapsed", "toolCalls", "errors", "retries"].forEach(function (k) {
      head.appendChild(h("th", { scope: "col", text: t(k) }));
    });
    var st = $("f-status"), cur = S.filters.status; clear(st);
    st.appendChild(h("option", { value: "", text: t("all") }));
    STATES.forEach(function (s) { st.appendChild(h("option", { value: s, text: s })); });
    st.value = cur;
    setOffline(S.offline);
    if (S.catalog) renderCatalog();
  }

  // ------------------------------------------------------------ rendering
  function renderProjects() {
    var ul = $("projects"); clear(ul);
    S.projects.forEach(function (p) {
      var b = h("button", { type: "button", class: "project-btn", "data-pid": p.id, "aria-current": S.project === p.id ? "true" : null },
        h("strong", { text: p.name || p.id }), h("span", null, fresh(p.mode === "DEMO" ? "DEMO" : p.freshness)),
        h("span", { class: "muted", text: p.tasks + " " + t("tasks").toLowerCase() }));
      b.addEventListener("click", function () { selectProject(p.id); });
      ul.appendChild(h("li", null, b));
    });
  }
  function card(title) { var c = h("div", { class: "card" }, h("h3", { text: title })); for (var i = 1; i < arguments.length; i++) if (arguments[i]) c.appendChild(arguments[i]); return c; }
  function p_(text, cls) { return h("p", { text: text, class: cls }); }

  function renderSummary(s) {
    var body = $("summary-body"); clear(body);
    var f = s.freshness, pr = s.progress;
    body.appendChild(card(t("freshness"), h("p", null, fresh(f.status)), p_(f.reason || ""), p_(f.newest ? t("last") + ": " + f.newest : "", "muted")));
    if (pr.basis === "plan") {
      var prog = h("progress", { max: pr.planned || 1, value: pr.verified, "aria-label": t("progress") });
      prog.textContent = pr.percent + "%";
      body.appendChild(card(t("progress"), prog, p_(pr.verified + " / " + pr.planned + " (" + pr.percent + "%) - " + t("rev") + " " + pr.plan_revision),
        h("p", null, h("span", { class: "badge " + (pr.plan_changed ? "warn" : "info") }, (pr.plan_changed ? "▲ " : "● ") + (pr.plan_changed ? t("planChanged") : t("planSame"))))));
    } else {
      body.appendChild(card(t("progress"), p_(t("noPlan"))));
    }
    var u = s.usage, tok = [];
    ["known", "estimated"].forEach(function (k) {
      var x = u[k];
      tok.push(p_(t(k === "known" ? "tokKnown" : "tokEst") + ": " + (x.events ? ("in " + x.tokens_input + " / out " + x.tokens_output + " / USD " + x.cost_usd + " (" + x.events + ")") : t("none"))));
    });
    tok.push(p_(t("tokUnavail") + ": " + u.unavailable_events));
    body.appendChild(card.apply(null, [t("tokens")].concat(tok, [p_(t("usageNote"), "muted")])));
    var i = s.integrity;
    body.appendChild(card(t("integrity"), p_(t("events") + ": " + val(i.events)),
      h("p", null, h("span", { class: "badge " + ((i.quarantined || 0) > 0 ? "err" : "ok") }, ((i.quarantined || 0) > 0 ? "✕ " : "● ") + t("quarantined") + ": " + (i.quarantined || 0))),
      p_(t("chainGaps") + ": " + (i.chain_gaps || 0))));
    body.appendChild(card(t("planStatus"), p_(s.plan.status + (s.plan.error ? " - " + s.plan.error : "")), p_("signature: " + s.plan.signature, "muted"),
      s.run ? p_("run " + val(s.run.run_id) + " / base " + val(s.run.base_sha), "muted") : null));
    var hk = Object.keys(s.hook_events || {});
    if (hk.length) body.appendChild(card.apply(null, [t("hooks")].concat(hk.map(function (k) { return p_(k + ": " + s.hook_events[k]); }))));
    if (s.checkpoints && s.checkpoints.length) {
      body.appendChild(card.apply(null, [t("checkpoints")].concat(s.checkpoints.slice(-3).map(function (c) {
        return p_(c.id + " [" + c.integrity + "] " + val(c.created));
      }))));
    }
    if (s.backlog && s.backlog.summary) body.appendChild(card(t("backlog"), p_(JSON.stringify(s.backlog.summary.by_status))));
    var dl = h("div", { class: "downloads" },
      h("a", { href: "/api/v1/projects/" + encodeURIComponent(s.project_id) + "/report?format=json", download: "", text: t("exportJson") }),
      h("a", { href: "/api/v1/projects/" + encodeURIComponent(s.project_id) + "/report?format=md", download: "", text: t("exportMd") }));
    body.appendChild(dl);
  }

  function renderSessions(items) {
    var sel = $("f-session"), cur = S.filters.session; clear(sel);
    sel.appendChild(h("option", { value: "", text: t("all") }));
    items.forEach(function (x) { sel.appendChild(h("option", { value: x.id, text: x.id + " (" + x.status + ")" })); });
    sel.value = cur;
  }

  function renderTasks(r) {
    var body = $("tasks-body"); clear(body);
    if (!r.items.length) {
      body.appendChild(h("tr", null, h("td", { colspan: 9, text: t("noTasks") })));
    }
    r.items.forEach(function (x) {
      var open = h("button", { type: "button", class: "link-btn", "aria-label": t("openTask") + " " + x.id, text: x.id });
      open.addEventListener("click", function () { selectTask(x.id, true); });
      var tr = h("tr", { "aria-current": S.task === x.id ? "true" : null, "data-task": x.id },
        h("th", { scope: "row" }, open),
        h("td", null, h("span", { class: "title", dir: "auto", text: x.title })),
        h("td", null, stateBadge(x.state)), h("td", { dir: "auto", text: val(x.owner) }), h("td", { text: val(x.review_status) }),
        h("td", { text: dur(x.elapsed_seconds) }), h("td", { text: x.tool_calls }), h("td", { text: x.errors }), h("td", { text: x.retries }));
      body.appendChild(tr);
    });
    var from = r.total ? r.offset + 1 : 0, to = r.offset + r.items.length;
    var pg = $("pager"); clear(pg);
    var prev = h("button", { type: "button", id: "prev", text: t("prev"), disabled: r.offset <= 0 });
    var next = h("button", { type: "button", id: "next", text: t("next"), disabled: to >= r.total });
    prev.addEventListener("click", function () { S.offset = Math.max(0, S.offset - S.limit); loadTasks(); });
    next.addEventListener("click", function () { S.offset += S.limit; loadTasks(); });
    pg.appendChild(prev); pg.appendChild(next);
    pg.appendChild(h("span", { id: "page-info", text: t("page") + " " + from + "-" + to + " " + t("of") + " " + r.total }));
  }

  function graphSvg(g) {
    var NS = "http://www.w3.org/2000/svg";
    var el = function (n, a) { var e = document.createElementNS(NS, n); Object.keys(a || {}).forEach(function (k) { e.setAttribute(k, String(a[k])); }); return e; };
    var level = {}, byId = {}; g.nodes.forEach(function (n) { byId[n.id] = n; });
    var deps = {}; g.edges.forEach(function (e) { (deps[e.to] = deps[e.to] || []).push(e.from); });
    function lv(id, seen) { if (level[id] !== undefined) return level[id]; if (seen[id]) return 0; seen[id] = 1;
      var m = 0; (deps[id] || []).forEach(function (d) { m = Math.max(m, lv(d, seen) + 1); }); level[id] = m; return m; }
    g.nodes.forEach(function (n) { lv(n.id, {}); });
    var cols = {}; g.nodes.forEach(function (n) { (cols[level[n.id]] = cols[level[n.id]] || []).push(n); });
    var W = 170, H = 46, GX = 50, GY = 16, pos = {}, maxRows = 0, maxCol = 0;
    Object.keys(cols).forEach(function (c) { cols[c].forEach(function (n, i) { pos[n.id] = { x: 10 + c * (W + GX), y: 10 + i * (H + GY) }; });
      maxRows = Math.max(maxRows, cols[c].length); maxCol = Math.max(maxCol, +c); });
    var rtl = S.lang === "he", width = 20 + (maxCol + 1) * (W + GX) - GX, height = 20 + maxRows * (H + GY) - GY;
    if (rtl) Object.keys(pos).forEach(function (k) { pos[k].x = width - pos[k].x - W; });
    var svg = el("svg", { width: width, height: height, viewBox: "0 0 " + width + " " + height, role: "group", "aria-label": t("graph") });
    var defs = el("defs"); var mk = el("marker", { id: "arrow", markerWidth: 8, markerHeight: 8, refX: 7, refY: 4, orient: "auto" });
    mk.appendChild(el("path", { d: "M0,0 L8,4 L0,8 z", class: "g-arrow" })); defs.appendChild(mk); svg.appendChild(defs);
    g.edges.forEach(function (e) {
      var a = pos[e.from], b = pos[e.to]; if (!a || !b) return;
      var x1 = rtl ? a.x : a.x + W, x2 = rtl ? b.x + W : b.x;
      svg.appendChild(el("line", { x1: x1, y1: a.y + H / 2, x2: x2, y2: b.y + H / 2, class: "g-edge", "marker-end": "url(#arrow)" }));
    });
    g.nodes.forEach(function (n) {
      var p = pos[n.id];
      var gr = el("g", { class: "g-node" + (n.id === g.focus ? " focus" : ""), tabindex: 0, role: "link", transform: "translate(" + p.x + "," + p.y + ")",
                         "aria-label": n.id + " " + n.state + " " + (n.title || "") });  /* contains the visible text (id + " " + state title) so the name satisfies label-in-name (WCAG 2.5.3) */
      gr.appendChild(el("rect", { width: W, height: H, rx: 6 }));
      var t1 = el("text", { x: 8, y: 18 }); t1.textContent = n.id.slice(0, 24) + " "; gr.appendChild(t1);
      var t2 = el("text", { x: 8, y: 36 }); t2.textContent = (n.state + " " + (n.title || "")).slice(0, 26); gr.appendChild(t2);
      gr.addEventListener("click", function () { selectTask(n.id, true); });
      gr.addEventListener("keydown", function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectTask(n.id, true); } });
      svg.appendChild(gr);
    });
    return svg;
  }

  function dlist(pairs) {
    var d = h("dl", { class: "facts" });
    pairs.forEach(function (p) { d.appendChild(h("dt", { text: p[0] })); var dd = h("dd"); if (p[1] && typeof p[1] === "object") dd.appendChild(p[1]); else { dd.textContent = val(p[1]); dd.setAttribute("dir", "auto"); } d.appendChild(dd); });
    return d;
  }
  function listOf(items, fmt) {
    if (!items || !items.length) return h("span", { class: "muted", text: t("none") });
    var ul = h("ul", { class: "events" }); items.forEach(function (x) { ul.appendChild(h("li", { dir: "auto", text: fmt(x) })); }); return ul;
  }
  function renderDetail(d) {
    var body = $("detail-body"); clear(body);
    body.appendChild(h("h3", { dir: "auto", text: d.id + " - " + d.title }));
    var u = d.usage, uk = u.known, ue = u.estimated;
    var evs = d.evidence.map(function (e) {
      return (e.name || "") + " | " + (e.ref || "") + " | " + t((e.status || "unchecked") + "Lbl") + (e.sha256 ? " | sha256 " + e.sha256.slice(0, 16) : "") + (e.executed_sha ? " | sha " + e.executed_sha : "");
    });
    var vcs = d.vcs ? Object.keys(d.vcs).map(function (k) { return k + ": " + d.vcs[k]; }).join("; ") : t("unknownV");
    body.appendChild(dlist([
      [t("state"), stateBadge(d.state)], [t("stateSource"), d.state_source ? d.state_source : t("unknownV")], [t("owner"), d.owner],
      [t("reviewer"), d.reviewer], [t("review"), d.review ? d.review.status + (d.review.reported_verdict ? " / " + d.review.reported_verdict : "") : null],
      [t("agents"), (d.agents || []).join(", ") || t("unknownV")], [t("profile"), d.profile], [t("action"), d.current_action],
      [t("started"), d.started_ts || d.first_ts], [t("last"), d.last_ts],
      [t("elapsed"), dur(d.elapsed_seconds) + (d.elapsed_basis ? " " + (d.elapsed_basis === "now" ? t("elapsedBasisNow") : t("elapsedBasisLast")) : "")],
      [t("toolCalls"), d.tool_calls.total + (Object.keys(d.tool_calls.by_name).length ? " (" + Object.keys(d.tool_calls.by_name).map(function (k) { return k + ":" + d.tool_calls.by_name[k]; }).join(", ") + ")" : "")],
      [t("errors"), d.errors], [t("retries"), d.retries], [t("attempts"), d.attempts === null ? null : d.attempts + (d.max_retries !== null ? " / " + (d.max_retries + 1) : "")],
      [t("vcs"), vcs], [t("sources"), (d.sources || []).join(", ")], [t("sessions"), (d.sessions || []).join(", ") || t("none")],
      [t("tokens"), (uk.events ? t("tokKnown") + ": in " + uk.tokens_input + " out " + uk.tokens_output + " USD " + uk.cost_usd + "; " : "") +
        (ue.events ? t("tokEst") + ": in " + ue.tokens_input + " out " + ue.tokens_output + " USD " + ue.cost_usd + "; " : "") +
        (!uk.events && !ue.events ? t("tokUnavail") : "")]
    ]));
    body.appendChild(h("h3", { text: t("deps") }));
    body.appendChild(listOf(d.deps, function (x) { return t("dependsOn") + " " + x; }));
    var gw = h("div", { class: "graph", role: "region", tabindex: 0, "aria-label": t("graph") }); gw.appendChild(graphSvg(d.dependency_graph));
    body.appendChild(gw);
    body.appendChild(h("h3", { text: t("approvals") }));
    body.appendChild(listOf(d.approvals, function (a) { return val(a.reviewer) + " (" + a.source + (a.token_present ? ", token present" : ", unverified report") + ")"; }));
    body.appendChild(h("h3", { text: t("blockers") }));
    body.appendChild(listOf(d.blockers, function (b) { return val(b.message) + " (" + b.source + ")"; }));
    body.appendChild(h("h3", { text: t("checkpoints") }));
    body.appendChild(listOf(d.checkpoints, function (c) { return c.id + " (" + c.source + (c.integrity ? ", " + c.integrity : "") + ")"; }));
    body.appendChild(h("h3", { text: t("evidence") }));
    body.appendChild(listOf(evs, function (x) { return x; }));
    body.appendChild(h("h3", { text: t("artifacts") }));
    body.appendChild(listOf(d.artifacts, function (x) { return x; }));
    body.appendChild(h("h3", { text: t("recent") }));
    body.appendChild(listOf(d.recent_events.slice().reverse(), function (e) { return e.ts + " " + e.type + " " + (e.summary || ""); }));
    body.appendChild(h("button", { type: "button", id: "close-detail", text: t("close") }));
    $("close-detail").addEventListener("click", function () { selectTask(null, false); var r = document.querySelector("tr[data-task] button"); if (r) r.focus(); });
  }

  // ------------------------------------------------------------ catalog (read-only; textContent only)
  function catRows(title, items, hub) {
    var q = ($("c-q").value || "").toLowerCase();
    var rows = (items || []).filter(function (x) { return !q || ((x.id || "") + " " + (x.description || "")).toLowerCase().indexOf(q) >= 0; });
    var sec = h("div", { class: "cat-group", "data-kind": hub ? "hub" : "registry" }, h("h3", { text: title + " (" + rows.length + ")" }));
    if (!rows.length) { sec.appendChild(h("p", { class: "muted", text: hub && !(items || []).length ? t("cHubEmpty") : t("cNone") })); return sec; }
    var head = h("tr", null, h("th", { scope: "col", text: t("cName") }), h("th", { scope: "col", text: t("cVersion") }), h("th", { scope: "col", text: t("cStatus") }),
      h("th", { scope: "col", text: t("cLicense") }), hub ? h("th", { scope: "col", text: t("cState") }) : null, h("th", { scope: "col", text: t("cDesc") }));
    var body = h("tbody");
    rows.forEach(function (x) {
      var state = null;
      if (hub) {
        var cls = x.quarantined ? "err" : (x.approved ? "ok" : "warn");
        state = h("td", null, h("span", { class: "badge " + cls }, (x.quarantined ? "✕ " + t("cQuarantined") : x.approved ? "● " + t("cApproved") : "▲ " + t("cPending"))));
      }
      body.appendChild(h("tr", { "data-id": x.id },
        h("th", { scope: "row", dir: "auto", text: x.id }), h("td", { text: val(x.version) }), h("td", { text: val(x.status) }),
        h("td", { dir: "auto", text: val(x.license) }), state, h("td", { dir: "auto", text: val(x.description) })));
    });
    sec.appendChild(h("div", { class: "table-wrap", role: "region", tabindex: 0, "aria-label": title }, h("table", null, h("thead", null, head), body)));
    return sec;
  }
  function renderCatalog() {
    var c = S.catalog, body = $("catalog-body"); clear(body);
    if (!c) return;
    $("catalog-note").textContent = c.note || "";
    body.appendChild(catRows(t("cSkills"), c.skills, false)); body.appendChild(catRows(t("cAgents"), c.agents, false));
    body.appendChild(catRows(t("cWorkflows"), c.workflows, false)); body.appendChild(catRows(t("cPacks"), c.packs, false));
    body.appendChild(catRows(t("cHub"), c.hub.entries, true));
  }
  function loadCatalog() {
    return api("/api/v1/catalog").then(function (c) { S.catalog = c; renderCatalog(); setOffline(false); }, function (e) { fail(e); });
  }
  function toggleCatalog() {
    var sec = $("catalog-section"), open = sec.hidden;
    sec.hidden = !open; $("catalog-btn").setAttribute("aria-expanded", open ? "true" : "false");
    if (open) { loadCatalog().then(function () { sec.focus(); }); }
  }

  // ------------------------------------------------------------ loading
  function pq() {
    var q = "limit=" + S.limit + "&offset=" + S.offset;
    if (S.filters.session) q += "&session=" + encodeURIComponent(S.filters.session);
    if (S.filters.status) q += "&status=" + encodeURIComponent(S.filters.status);
    if (S.filters.q) q += "&q=" + encodeURIComponent(S.filters.q);
    return q;
  }
  function fail(e, what) {
    if (e.net) { setOffline(true, true); if (!S.summary) showState("error", t("offline")); }
    else { showState("error", t("error") + ": " + e.message); announce(t("error")); }
  }
  function loadTasks() {
    if (!S.project) return Promise.resolve();
    var id = ++S.reqId, pid = S.project;
    return api("/api/v1/projects/" + encodeURIComponent(pid) + "/tasks?" + pq()).then(function (r) {
      if (id !== S.reqId || pid !== S.project) return; renderTasks(r); setOffline(false);
      $("tasks-caption").textContent = t("tasks") + ": " + r.total;
    }, function (e) { fail(e); });
  }
  function loadProject(initial) {
    if (!S.project) return Promise.resolve();
    var pid = S.project;
    if (initial) showState("loading", t("loading"));
    return Promise.all([api("/api/v1/projects/" + encodeURIComponent(pid) + "/summary"),
                        api("/api/v1/projects/" + encodeURIComponent(pid) + "/sessions?limit=200")]).then(function (res) {
      if (pid !== S.project) return;
      var s = res[0]; var changed = !S.summary || JSON.stringify(S.summary.tasks) !== JSON.stringify(s.tasks) || S.summary.freshness.status !== s.freshness.status;
      S.summary = s; setOffline(false);
      $("summary").hidden = false; $("tasks-section").hidden = false; renderSummary(s); renderSessions(res[1].items);
      $("demo-banner").hidden = s.mode !== "DEMO";
      if (s.tasks.total === 0 && s.progress.basis === "none") showState("empty", t("noEvents")); else showState(null);
      if (changed && !initial) announce(t("updated") + ": " + s.freshness.status + ", " + s.tasks.total);
      return loadTasks().then(function () { if (S.task) return loadDetail(); });
    }, function (e) { fail(e); });
  }
  function loadDetail() {
    var pid = S.project, tid = S.task; if (!pid || !tid) return Promise.resolve();
    return api("/api/v1/projects/" + encodeURIComponent(pid) + "/tasks/" + encodeURIComponent(tid)).then(function (d) {
      if (pid !== S.project || tid !== S.task) return;
      $("detail").hidden = false; renderDetail(d);
    }, function (e) { if (e.http === 404) { S.task = null; $("detail").hidden = true; } else fail(e); });
  }
  function loadProjects() {
    return api("/api/v1/projects").then(function (r) {
      S.projects = r.projects; setOffline(false); renderProjects();
      $("demo-banner").hidden = !(S.project && S.projects.some(function (p) { return p.id === S.project && p.mode === "DEMO"; }));
      if (!S.projects.length) { showState("empty", t("noProjects")); $("summary").hidden = true; $("tasks-section").hidden = true; return false; }
      if (!S.project || !S.projects.some(function (p) { return p.id === S.project; })) { S.project = S.projects[0].id; renderProjects(); return true; }
      return true;
    }, function (e) { fail(e); return false; });
  }
  function refresh(initial) {
    return loadProjects().then(function (ok) { if (ok) return loadProject(initial || !S.summary); });
  }
  function selectProject(pid) {
    S.project = pid; S.task = null; S.offset = 0; S.summary = null; S.filters = { session: "", status: "", q: "" };
    $("f-q").value = ""; $("f-status").value = ""; $("detail").hidden = true; renderProjects(); writeHash(); loadProject(true);
  }
  function selectTask(tid, focus) {
    S.task = tid; writeHash();
    var rows = document.querySelectorAll("#tasks-body tr[data-task]");
    Array.prototype.forEach.call(rows, function (r) { if (r.getAttribute("data-task") === tid) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current"); });
    if (!tid) { $("detail").hidden = true; return; }
    loadDetail().then(function () { if (focus) $("detail").focus(); });
  }
  function writeHash() {
    var hsh = S.project ? "#/p/" + encodeURIComponent(S.project) + (S.task ? "/t/" + encodeURIComponent(S.task) : "") : "";
    if (location.hash !== hsh) history.replaceState(null, "", hsh || location.pathname);
  }
  function readHash() {
    var m = /^#\/p\/([^/]+)(?:\/t\/([^/]+))?$/.exec(location.hash || "");
    if (m) { try { S.project = decodeURIComponent(m[1]); S.task = m[2] ? decodeURIComponent(m[2]) : null; } catch (e) { /* ignore bad escape */ } }
  }
  function schedule() {
    if (S.timer) clearInterval(S.timer); S.timer = null;
    if ($("auto").checked) S.timer = setInterval(function () { refresh(false); }, 5000);
  }

  // ------------------------------------------------------------ init
  function init() {
    try { var l = localStorage.getItem("mc-lang"); if (l === "he" || l === "en") S.lang = l; } catch (e) { /* storage unavailable */ }
    readHash(); $("lang").value = S.lang; applyLang();
    $("lang").addEventListener("change", function () {
      S.lang = $("lang").value; try { localStorage.setItem("mc-lang", S.lang); } catch (e) { /* ignore */ }
      applyLang(); renderProjects(); if (S.summary) { renderSummary(S.summary); loadTasks(); if (S.task) loadDetail(); }
    });
    $("refresh").addEventListener("click", function () { refresh(false); announce(t("refresh")); });
    $("auto").addEventListener("change", schedule);
    $("catalog-btn").addEventListener("click", toggleCatalog);
    $("catalog-filters").addEventListener("submit", function (e) { e.preventDefault(); });
    $("c-q").addEventListener("input", function () { renderCatalog(); });
    $("filters").addEventListener("submit", function (e) { e.preventDefault(); });
    $("f-session").addEventListener("change", function () { S.filters.session = $("f-session").value; S.offset = 0; loadTasks(); });
    $("f-status").addEventListener("change", function () { S.filters.status = $("f-status").value; S.offset = 0; loadTasks(); });
    var qt = null;
    $("f-q").addEventListener("input", function () { clearTimeout(qt); qt = setTimeout(function () { S.filters.q = $("f-q").value; S.offset = 0; loadTasks(); }, 200); });
    window.addEventListener("hashchange", function () { var p = S.project, tk = S.task; readHash(); if (p !== S.project) selectProject(S.project); else if (tk !== S.task) selectTask(S.task, false); });
    showState("loading", t("loading"));
    refresh(true).then(function () { if (S.task) loadDetail(); });
    schedule();
  }
  document.addEventListener("DOMContentLoaded", init);
})();

/* Shabi Agent Platform portal. No external requests, no cookies. Stores only the theme and sidebar choice (localStorage, optional). */
(function () {
  "use strict";
  var root = document.documentElement, body = document.body;
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* storage may be blocked */ } }
  function $(s, c) { return (c || document).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); }

  /* legacy deep links from the single-page site (index.html#wizard and so on) */
  var legacy = { value: "index.html", how: "how-it-works.html", architecture: "how-it-works.html", wizard: "first-project.html", workflows: "workflows.html",
    matrix: "docs-compatibility.html", "mission-control": "mission-control.html", install: "installation.html", demos: "videos.html", videos: "videos.html",
    security: "docs-security.html", limits: "docs-limitations.html", faq: "docs-faq.html", roadmap: "roadmap.html", community: "community.html", download: "installation.html" };
  if (/(^|\/)(index\.html)?$/.test(location.pathname) && location.hash.length > 1) {
    var tgt = legacy[location.hash.slice(1)];
    if (tgt && tgt !== "index.html") { location.replace(tgt); return; }
  }

  /* theme */
  var tbtn = $("#themebtn");
  function applyTheme(t) { if (t === "light" || t === "dark") root.setAttribute("data-theme", t); else root.removeAttribute("data-theme"); }
  function themeLabel() {
    var t = root.getAttribute("data-theme");
    if (tbtn) { var name = t ? t.charAt(0).toUpperCase() + t.slice(1) : "Auto"; var l = $(".lbl", tbtn); if (l) l.textContent = name; tbtn.setAttribute("aria-label", name + " theme. Activate to change the colour theme."); }
  }
  if (tbtn) {
    tbtn.addEventListener("click", function () {
      var cur = root.getAttribute("data-theme");
      var next = cur === "light" ? "dark" : cur === "dark" ? null : "light";
      applyTheme(next); set("shabi-theme", next || "auto"); themeLabel();
    });
    themeLabel();
  }

  /* sidebar collapse (desktop) and drawer (mobile) */
  var sb = $("#sidebar"), sbt = $("#sbtoggle"), open = $("#navopen"), scrim = $("#scrim");
  if (get("shabi-sidebar") === "collapsed") body.classList.add("sb-collapsed");
  function syncToggle() { if (sbt) { var c = body.classList.contains("sb-collapsed"); sbt.setAttribute("aria-expanded", c ? "false" : "true"); sbt.setAttribute("aria-label", c ? "Expand sidebar" : "Collapse sidebar"); } }
  syncToggle();
  if (sbt) sbt.addEventListener("click", function () { body.classList.toggle("sb-collapsed"); set("shabi-sidebar", body.classList.contains("sb-collapsed") ? "collapsed" : "expanded"); syncToggle(); });
  var lastFocus = null;
  function drawer(openIt) {
    if (!sb || !open) return;
    body.classList.toggle("nav-open", openIt);
    open.setAttribute("aria-expanded", openIt ? "true" : "false");
    if (openIt) { lastFocus = document.activeElement; var f = $("a,button", sb); if (f) f.focus(); }
    else if (lastFocus) { lastFocus.focus(); lastFocus = null; }
  }
  if (open) open.addEventListener("click", function () { drawer(!body.classList.contains("nav-open")); });
  if (scrim) scrim.addEventListener("click", function () { drawer(false); });
  document.addEventListener("keydown", function (e) {
    if (!body.classList.contains("nav-open")) return;
    if (e.key === "Escape") { drawer(false); return; }
    if (e.key === "Tab" && sb) {
      var f = $$("a,button", sb).filter(function (x) { return x.offsetParent !== null; });
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  $$("#sidebar a").forEach(function (a) { a.addEventListener("click", function () { if (body.classList.contains("nav-open")) body.classList.remove("nav-open"); }); });
  var mq = window.matchMedia("(min-width:861px)");
  (mq.addEventListener ? mq.addEventListener.bind(mq, "change") : mq.addListener.bind(mq))(function () { if (mq.matches) { body.classList.remove("nav-open"); if (open) open.setAttribute("aria-expanded", "false"); } });

  /* copy buttons */
  function copyText(text, btn) {
    function done(ok) { var o = btn.getAttribute("data-label") || "Copy"; btn.textContent = ok ? "Copied" : "Press Ctrl+C"; var st = document.getElementById("cstatus"); if (st) st.textContent = ok ? "Command copied to the clipboard." : "Copy was blocked; select the command and press Ctrl+C."; setTimeout(function () { btn.textContent = o; }, 1500); }
    if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(text).then(function () { done(true); }, function () { fallback(); }); } else fallback();
    function fallback() { var ta = document.createElement("textarea"); ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0"; document.body.appendChild(ta); ta.select(); var ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; } document.body.removeChild(ta); done(ok); }
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".copy");
    if (!b) return;
    var pre = b.parentNode.querySelector("pre"); if (pre) copyText(pre.textContent.replace(/\n$/, ""), b);
  });
  function addCopy(scope) {
    $$("pre.cmd", scope).forEach(function (pre) {
      pre.tabIndex = 0;
      if (pre.parentNode.classList.contains("codeblock")) return;
      var w = document.createElement("div"); w.className = "codeblock"; pre.parentNode.insertBefore(w, pre); w.appendChild(pre);
      var b = document.createElement("button"); b.type = "button"; b.className = "copy"; b.textContent = "Copy"; b.setAttribute("aria-label", "Copy command"); w.appendChild(b);
    });
  }
  window.shabiAddCopy = addCopy; addCopy(document);

  /* the 21-second recording is created only on request, so no video bytes load with the page */
  var mcb = $("#mc-load");
  if (mcb) mcb.addEventListener("click", function () {
    var v = document.createElement("video"); v.controls = true; v.preload = "metadata"; v.width = 1280; v.height = 720; v.style.cssText = "width:100%;height:auto;border-radius:6px;background:#000";
    v.setAttribute("aria-label", "Mission Control dashboard recording on synthetic fixture data, 21 seconds");
    var s = document.createElement("source"); s.src = "assets/mission-control-fixture.webm"; s.type = "video/webm"; v.appendChild(s);
    var tr = document.createElement("track"); tr.kind = "captions"; tr.src = "assets/mission-control-fixture.vtt"; tr.srclang = "en"; tr.label = "English"; tr.default = true; v.appendChild(tr);
    mcb.parentNode.replaceChild(v, mcb); v.focus(); if (v.play) { v.play().catch(function () {}); }
  });

  /* gallery posters: the video element is created only when a poster is pressed, so no media loads with the page in any browser */
  $$(".vposter").forEach(function (b) {
    b.addEventListener("click", function () {
      var v = document.createElement("video"); v.controls = true; v.preload = "metadata"; v.width = 1280; v.height = 720;
      v.setAttribute("aria-label", b.getAttribute("data-label"));
      var so = document.createElement("source"); so.src = b.getAttribute("data-src"); so.type = "video/webm"; v.appendChild(so);
      var tr = document.createElement("track"); tr.kind = "captions"; tr.src = b.getAttribute("data-captions"); tr.srclang = "en"; tr.label = "English"; tr.default = true; v.appendChild(tr);
      b.parentNode.replaceChild(v, b); v.focus(); if (v.play) { v.play().catch(function () {}); }
    });
  });

  /* tabs */
  $$("[data-tabs]").forEach(function (g) {
    var btns = $$("[role=tab]", g), panels = $$("[role=tabpanel]", g);
    function sel(i, focus) { btns.forEach(function (b, j) { b.setAttribute("aria-selected", j === i ? "true" : "false"); b.tabIndex = j === i ? 0 : -1; }); panels.forEach(function (p, j) { p.hidden = j !== i; }); if (focus) btns[i].focus(); }
    btns.forEach(function (b, i) {
      b.addEventListener("click", function () { sel(i); });
      b.addEventListener("keydown", function (e) { var n = i; if (e.key === "ArrowRight") n = (i + 1) % btns.length; else if (e.key === "ArrowLeft") n = (i + btns.length - 1) % btns.length; else if (e.key === "Home") n = 0; else if (e.key === "End") n = btns.length - 1; else return; e.preventDefault(); sel(n, true); });
    });
    sel(0);
  });

  /* catalog filtering (progressive enhancement over the server-rendered list) */
  var cat = $("[data-catalog]");
  if (cat) {
    var q = $("#cq"), dom = $("#cd"), kind = $("#ck"), out = $("#ccount"), items = $$(".item", cat);
    function run() {
      var t = (q.value || "").toLowerCase().trim(), d = dom ? dom.value : "", k = kind ? kind.value : "", n = 0;
      items.forEach(function (it) {
        var ok = (!t || it.getAttribute("data-text").indexOf(t) >= 0) && (!d || (" " + it.getAttribute("data-domains") + " ").indexOf(" " + d + " ") >= 0) && (!k || it.getAttribute("data-kind") === k);
        it.hidden = !ok; if (ok) n++;
      });
      out.textContent = n + " of " + items.length + " shown";
    }
    [q, dom, kind].forEach(function (c) { if (c) c.addEventListener("input", run); });
    run();
  }

  /* architecture explainer */
  var flow = $("#flow");
  if (flow) {
    var info = {
      request: ["Request", "You describe the work in plain words, for example shabi plan \"fix the failing login test\"."],
      conductor: ["Conductor", "Classifies the request and its risk using the registries (not hard-coded rules) and picks a workflow."],
      registries: ["Registries", "Agents, skills, tools, workflows and policies are YAML and Markdown files checked by shabi audit."],
      plan: ["Plan", "Lists the team, skills, governed tools, gates and the evidence each task must produce. A plan is not proof that anything ran."],
      runtime: ["Governed runtime", "Runs a task only through a connected provider under a command policy. With no provider the result is PLAN_ONLY."],
      evidence: ["Evidence", "A task counts as verified only when its declared check passes and the evidence can be resolved."],
      gate: ["Independent gate", "The release gate lists blockers and never reports GO without an independent verdict record."]
    };
    var outp = $("#flow-out");
    $$("button", flow).forEach(function (b) {
      b.addEventListener("click", function () {
        $$("button", flow).forEach(function (x) { x.setAttribute("aria-pressed", "false"); });
        b.setAttribute("aria-pressed", "true");
        var d = info[b.getAttribute("data-k")]; outp.innerHTML = ""; var h = document.createElement("h3"); h.textContent = d[0]; var p = document.createElement("p"); p.textContent = d[1]; outp.appendChild(h); outp.appendChild(p);
      });
    });
  }

  /* first-project wizard: command templates are generated from launch/site-src/wizard.json and verified by tests */
  var wiz = $("#wizform");
  if (wiz && window.SHABI_WIZ) {
    var W = window.SHABI_WIZ, wout = $("#wiz-out");
    function val(n) { var r = wiz.querySelector("input[name=" + n + "]:checked"); return r ? r.value : ""; }
    /* Quote the typed folder for the chosen shell. The default ($HOME/my-project) is double-quoted on purpose so the shell expands $HOME;
       anything the user types is quoted so that $, backticks, quotes and backslashes are taken literally. */
    function q2(s, shell, typed) {
      s = String(s);
      if (!typed) return '"' + s + '"';
      if (shell === "ps") { s = s.replace(/[\\\/]+$/, ""); return "'" + s.replace(/'/g, "''") + "'"; }
      var home = "";
      if (s === "~" || s.indexOf("~/") === 0) { home = "$HOME"; s = s.slice(1); }
      return '"' + home + s.replace(/[\\"$`]/g, "\\$&") + '"';
    }
    function mk(title, cmds, note, expect) {
      var li = document.createElement("li"); var h = document.createElement("h3"); h.textContent = title; li.appendChild(h);
      if (note) { var p = document.createElement("p"); p.textContent = note; li.appendChild(p); }
      var pre = document.createElement("pre"); pre.className = "cmd"; var c = document.createElement("code"); c.textContent = cmds.join("\n"); pre.appendChild(c); li.appendChild(pre);
      if (expect) { var e = document.createElement("p"); var s = document.createElement("strong"); s.textContent = "Expected: "; e.appendChild(s); e.appendChild(document.createTextNode(expect)); li.appendChild(e); }
      return li;
    }
    function render() {
      var ptype = val("ptype"), shell = val("shell"), path = val("path"), prof = val("profile"), loc = ($("#ploc").value || "").trim() || W.defaultPath[shell];
      var typed = !!($("#ploc").value || "").trim(), pack = W.packs[ptype], P = q2(loc, shell, typed), ol = document.createElement("ol"); ol.className = "steps";
      ol.appendChild(mk("Install the platform (once)", W.install[shell], "Installs the released tag from source. See Installation for details and updating.", "shabi --help prints usage."));
      ol.appendChild(mk("Create the project folder if it does not exist yet", [shell === "ps" ? "New-Item -ItemType Directory -Force " + P + " | Out-Null" : "mkdir -p " + P], "Skip this if your project already exists. It never touches existing files.", "No output."));
      ol.appendChild(mk("Preview the project file (dry run, writes nothing)", ["shabi init " + P + " --profile " + prof + " --packs " + pack], "A dry run only shows what would be created.", "A line starting with \"Dry run:\" and the action create .shabi/project.yaml."));
      ol.appendChild(mk("Apply it (writes one small file)", ["shabi init " + P + " --profile " + prof + " --packs " + pack + " --apply", "cd " + P, "shabi validate"], "This is the only change to your project so far: .shabi/project.yaml. It never overwrites an existing file. Undo it by deleting that file.", "result: created, then PASS: followed by the path of .shabi/project.yaml."));
      ol.appendChild(mk("Try a plan (still executes nothing)", ["shabi quickstart " + P, 'shabi plan "describe your task in plain words"'], "A plan names the team, skills and gates for a task. Without a connected execution provider the result is PLAN_ONLY: nothing was run or verified.", "quickstart ends with PLAN_ONLY."));
      if (path === "standalone") {
        ol.appendChild(mk("Optional: see the sample plan run as a dry run", ["shabi quickstart " + P + " --write-plan plan.json", "shabi run plan.json"], "A dry run. Real execution needs the explicit --execute flag and a connected provider; read the Installation and Limitations pages first and use a throwaway copy of a repository.", "status PLAN_ONLY, connection NOT_CONNECTED."));
      } else if (path === "generic") {
        ol.appendChild(mk("Export instructions for any other assistant", ["shabi sync generic " + P, "shabi sync generic " + P + " --apply"], "The first command previews, the second writes .shabi/adapters/generic/commands.json, a plain list of the platform's commands that you can paste or reference from your assistant's instruction file. Nothing enforces them.", "Preview shows mode DRY_RUN with one file; apply writes it."));
        ol.appendChild(mk("Roll back", ["shabi sync generic " + P + " --rollback"], "Restores the files as they were before the apply.", ""));
      } else {
        var a = path, dir = a === "claude" ? ".claude/skills" : ".codex/skills", name = a === "claude" ? "Claude Code" : "Codex";
        ol.appendChild(mk("Preview the " + name + " files", ["shabi sync " + a + " " + P], "Dry run: lists every file that would be created under " + dir + ", with checksums. Read the list first.", "mode DRY_RUN and a list of CREATE entries."));
        ol.appendChild(mk("Inspect and apply", ["shabi sync " + a + " " + P + " --apply", "git status", "git diff"], "Writes the files and a manifest (.shabi-adapter-manifest.json) and keeps a backup. In a git repository, git status shows exactly what appeared. Commit them only if you want them in your project.", "manifest and backup paths are printed."));
        ol.appendChild(mk("Use it in " + name, ["cd " + P, name === "Codex" ? "codex" : "claude"], "Start " + name + " in the project folder; it can read the skill files under " + dir + ". Configuration support only: the platform has not verified a live " + name + " session, and syncing does not make " + name + " run work under platform gates.", ""));
        ol.appendChild(mk("Roll back", ["shabi sync " + a + " " + P + " --rollback"], "Removes the files this sync created and restores anything it replaced. Empty folders may remain; delete them if you like.", ""));
      }
      wout.innerHTML = ""; wout.appendChild(ol); addCopy(wout);
      var n = document.createElement("div"); n.className = "note"; n.innerHTML = "<strong>Preview, apply, execute.</strong> A <em>preview</em> (dry run) changes nothing. <em>Apply</em> writes configuration files you can inspect and undo. <em>Executing work</em> is a separate step that needs a connected provider and the explicit <code>--execute</code> flag; none of the steps above do it."; wout.appendChild(n);
    }
    var timer = null, status = $("#wiz-status");
    function announce() { if (status) { status.textContent = ""; setTimeout(function () { status.textContent = "Commands updated for your choices."; }, 50); } }
    wiz.addEventListener("change", function () { render(); announce(); });
    $("#ploc").addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(function () { render(); announce(); }, 400); });
    render();
  }
})();

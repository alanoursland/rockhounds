/* Rockhounds offline-first field UI controller */
(function () {
  "use strict";

  const { CompiledCircuit, Session } = window.RockhoundsEngine;

  const TRAIT_LABELS = {
    appearance: "Appearance",
    main_colour: "Main colour",
    shine: "Lustre / shine",
    heft: "Heft (weight)",
    broken_edge: "Broken edge",
    holes: "Holes / bubbles",
    feel: "Feel",
    found_where: "Found where",
    hardness: "Scratch hardness",
    magnetic: "Compass / magnetic",
    transparency: "Transparency",
    crystal_shape: "Crystal shape",
    tenacity: "Tenacity",
    streak: "Streak (tile)",
  };

  const PACKS = {
    expanded: {
      circuitUrl: "./dist_expanded/rocks.circuit.json",
      uiUrl: "./dist_expanded/rocks.ui.json",
      desc: "Expanded field catalog combining rock traits with English Wikipedia mineral descriptions (CC BY-SA 4.0) and Macrostrat geologic frequencies (CC-BY 4.0).",
    },
    starter: {
      circuitUrl: "./dist/rocks.circuit.json",
      uiUrl: "./dist/rocks.ui.json",
      desc: "Starter 38-entry demonstration matrix built from outdoor-observable traits (eyes, hands, fingernail, coin, steel key, glass, phone compass). Entries flagged Needs review await geologist verification.",
    },
  };

  const CONF_HINTS = {
    certain: "Clamps strictly (like a physical scratch test). Eliminates non-matching rocks.",
    sure: "95% weight on your choice, 5% spread over other options so a misread can still recover.",
    probably: "80% weight on your choice, 20% spread over other options.",
    guessing: "55% weight on your choice, 45% spread over other options.",
  };

  const DEMO_STEPS = [
    ["appearance", "Speckled -- you can see separate grains of different colours", "sure"],
    ["main_colour", "Pink", "sure"],
    ["shine", "Like polished metal", "guessing"],
    ["hardness", "Nothing marks it, and it scratches glass", "certain"],
  ];

  let session = null;
  let uiData = null;
  let currentPack = "expanded";
  const packCache = Object.create(null);
  let activeTrait = null;      // null => guided best next question
  let selectedConf = "sure";
  let inspectedRock = null;    // null => top candidate
  let showAllCandidates = false;

  const el = (id) => document.getElementById(id);

  function prettyRock(name) {
    return name.replace(/_/g, " ");
  }

  function prettyTrait(name) {
    return TRAIT_LABELS[name] || name.replace(/_/g, " ");
  }

  function effortBadge(cost) {
    if (cost <= 1) return { text: "Quick look", cls: "badge" };
    if (cost <= 2) return { text: "Pocket scratch / feel test", cls: "badge badge-warn" };
    if (cost <= 3) return { text: "Unglazed tile streak test", cls: "badge badge-warn" };
    return { text: "Magnet / compass test", cls: "badge badge-warn" };
  }

  function allowedLabelsFor(rockName, traitName) {
    const profile = uiData.profiles && uiData.profiles[rockName];
    if (!profile || !profile.traits || !profile.traits[traitName]) {
      return null; // unconstrained
    }
    const raw = profile.traits[traitName];
    const q = uiData.questions[traitName];
    if (q.kind === "quantized") {
      const bands = uiData.hardness_bands || ["very_soft", "soft", "medium", "hard"];
      return raw.map((b) => {
        const idx = bands.indexOf(b);
        return idx >= 0 && q.options[idx] ? q.options[idx].label : b;
      });
    }
    const map = Object.create(null);
    for (const opt of q.options) map[opt.value] = opt.label;
    return raw.map((v) => map[v] || v);
  }

  function rockAllowsAnswer(rockName, ans) {
    if (!ans || ans.value === null || ans.value === undefined) return true;
    const profile = uiData.profiles && uiData.profiles[rockName];
    if (!profile || !profile.traits || !profile.traits[ans.question]) return true;
    const allowed = profile.traits[ans.question];
    const q = uiData.questions[ans.question];
    if (q.kind === "quantized") {
      const bands = uiData.hardness_bands || ["very_soft", "soft", "medium", "hard"];
      const idx = q.options.findIndex((o) => o.value === ans.value);
      return idx >= 0 && allowed.includes(bands[idx]);
    }
    return allowed.includes(ans.value);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function initTheme() {
    const saved = localStorage.getItem("rockhounds-theme");
    if (saved === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    }
    updateThemeIcon();
    el("btn-theme").addEventListener("click", () => {
      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      if (isDark) {
        document.documentElement.removeAttribute("data-theme");
        localStorage.setItem("rockhounds-theme", "light");
      } else {
        document.documentElement.setAttribute("data-theme", "dark");
        localStorage.setItem("rockhounds-theme", "dark");
      }
      updateThemeIcon();
    });
  }

  function updateThemeIcon() {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    el("theme-icon").innerHTML = isDark ? "&#9728;" : "&#9790;";
  }

  function initTabs() {
    const tabId = el("tab-identify");
    const tabCat = el("tab-catalog");
    const viewId = el("view-identify");
    const viewCat = el("view-catalog");

    function activate(which) {
      const isId = which === "identify";
      tabId.classList.toggle("active", isId);
      tabId.setAttribute("aria-selected", String(isId));
      tabCat.classList.toggle("active", !isId);
      tabCat.setAttribute("aria-selected", String(!isId));
      viewId.classList.toggle("hidden", !isId);
      viewCat.classList.toggle("hidden", isId);
    }

    tabId.addEventListener("click", () => activate("identify"));
    tabCat.addEventListener("click", () => activate("catalog"));
  }

  function renderAll() {
    const t0 = performance.now();
    const ranked = session.posterior();
    const voiList = session.valueOfInformation();
    const contradicted = session.answers.some((a) => a.value !== null) && session.contradicted();
    const dt = performance.now() - t0;

    el("latency-badge").textContent = dt < 1 ? "<1 ms" : dt.toFixed(1) + " ms";

    renderContradiction(contradicted);
    renderQuestionCard(voiList);
    renderTraitPills(voiList);
    renderObservations();
    renderCandidates(ranked);
    renderVerifyCard(ranked);
  }

  function renderContradiction(contradicted) {
    const banner = el("contradiction-banner");
    if (!contradicted) {
      banner.classList.add("hidden");
      return;
    }
    el("contradiction-title").textContent =
      "No single entry in the " + uiData.taxa.length + "-taxon guide matches every observation strictly";
    const hedged = session.answers
      .filter((a) => a.value !== null && a.confidence !== "certain")
      .map((a) => prettyTrait(a.question) + " (" + a.confidence + ")");
    const hint = hedged.length
      ? "Double-check your hedged answers (" + hedged.join(", ") + "), or your specimen may be outside this " + uiData.taxa.length + "-entry catalog."
      : "Double-check your observations, or your specimen may be outside this " + uiData.taxa.length + "-entry catalog.";
    el("contradiction-detail").textContent =
      "The ranking below still shows the closest matches under soft confidence weights. " + hint;
    banner.classList.remove("hidden");
  }

  function renderQuestionCard(voiList) {
    const existingByTrait = Object.create(null);
    for (const a of session.answers) existingByTrait[a.question] = a;

    let qName = activeTrait;
    let isGuided = false;
    if (!qName) {
      isGuided = true;
      const best = voiList.find((v) => v.voi >= 1e-4);
      qName = best ? best.question : null;
    }

    const backBtn = el("btn-back-guided");
    const clearBtn = el("btn-clear-trait");
    const skipBtn = el("btn-skip");
    const optionsEl = el("question-options");

    if (!qName) {
      el("question-mode-label").textContent = "Session Complete";
      el("question-effort-badge").textContent = "Done";
      el("question-effort-badge").className = "badge";
      el("question-voi-badge").textContent = "";
      el("question-prompt").textContent =
        "All informative questions have been answered. Inspect the top match or tap any trait below to edit an answer.";
      optionsEl.innerHTML = "";
      backBtn.classList.add("hidden");
      clearBtn.classList.add("hidden");
      skipBtn.classList.add("hidden");
      return;
    }

    const q = uiData.questions[qName];
    const existing = existingByTrait[qName];
    const voiItem = voiList.find((v) => v.question === qName);

    el("question-mode-label").textContent = isGuided
      ? "Best Next Question"
      : existing
      ? "Editing: " + prettyTrait(qName)
      : "Direct Trait: " + prettyTrait(qName);

    const eff = effortBadge(q.cost);
    el("question-effort-badge").textContent = eff.text;
    el("question-effort-badge").className = eff.cls;
    el("question-voi-badge").textContent = voiItem
      ? "Gain " + voiItem.voi.toFixed(2) + " nats"
      : "";

    el("question-prompt").textContent = q.prompt;
    backBtn.classList.toggle("hidden", isGuided);
    clearBtn.classList.toggle("hidden", !existing);
    skipBtn.classList.remove("hidden");

    // Confidence pills
    const activeConf = existing && existing.value !== null ? existing.confidence : selectedConf;
    selectedConf = activeConf;
    const pills = el("confidence-pills").querySelectorAll(".pill");
    pills.forEach((p) => {
      p.classList.toggle("active", p.dataset.conf === selectedConf);
    });
    el("confidence-hint").textContent =
      q.kind === "quantized"
        ? "Scratch tests are treated as physical measurements (clamped to the chosen Mohs band)."
        : CONF_HINTS[selectedConf];

    // Options
    optionsEl.innerHTML = "";
    for (const opt of q.options) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "option-btn" + (existing && existing.value === opt.value ? " selected" : "");
      btn.textContent = opt.label;
      btn.addEventListener("click", () => {
        const confToUse = q.kind === "quantized" ? "certain" : selectedConf;
        session.answer(qName, opt.label, confToUse);
        activeTrait = null;
        inspectedRock = null;
        renderAll();
      });
      optionsEl.appendChild(btn);
    }

    skipBtn.onclick = () => {
      session.skip(qName);
      activeTrait = null;
      renderAll();
    };

    clearBtn.onclick = () => {
      session.removeAnswer(qName);
      activeTrait = null;
      inspectedRock = null;
      renderAll();
    };
  }

  function renderTraitPills(voiList) {
    const container = el("trait-pills");
    container.innerHTML = "";
    const existingByTrait = Object.create(null);
    for (const a of session.answers) existingByTrait[a.question] = a;

    const answeredCount = session.answers.filter((a) => a.value !== null).length;
    el("traits-progress").textContent =
      answeredCount + " of " + session.questionOrder.length + " answered";

    const currentGuided = !activeTrait && voiList.length && voiList[0].voi >= 1e-4
      ? voiList[0].question
      : activeTrait;

    for (const name of session.questionOrder) {
      const btn = document.createElement("button");
      btn.type = "button";
      const ans = existingByTrait[name];
      let cls = "trait-pill";
      if (ans && ans.value !== null) cls += " answered";
      else if (ans && ans.value === null) cls += " skipped";
      if (name === currentGuided) cls += " active-trait";
      btn.className = cls;
      btn.textContent = prettyTrait(name) + (ans && ans.value !== null ? " \u2713" : "");
      btn.addEventListener("click", () => {
        activeTrait = name;
        renderAll();
        el("question-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
      container.appendChild(btn);
    }
  }

  function renderObservations() {
    const card = el("observations-card");
    const list = el("observations-list");
    if (session.answers.length === 0) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    list.innerHTML = "";
    for (const a of session.answers) {
      const li = document.createElement("li");
      li.className = "obs-item";

      const main = document.createElement("div");
      main.className = "obs-main";
      main.innerHTML =
        '<span class="obs-trait">' + escapeHtml(prettyTrait(a.question)) + ":</span>" +
        escapeHtml(a.label) +
        (a.value !== null
          ? '<span class="obs-conf">(' + escapeHtml(a.confidence) + ")</span>"
          : "");
      main.addEventListener("click", () => {
        activeTrait = a.question;
        renderAll();
      });

      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn btn-ghost btn-sm";
      del.textContent = "Remove";
      del.addEventListener("click", () => {
        session.removeAnswer(a.question);
        if (activeTrait === a.question) activeTrait = null;
        inspectedRock = null;
        renderAll();
      });

      li.appendChild(main);
      li.appendChild(del);
      list.appendChild(li);
    }
  }

  function renderCandidates(ranked) {
    const list = el("candidates-list");
    const moreWrap = el("show-more-wrap");
    const moreBtn = el("btn-toggle-more");
    list.innerHTML = "";

    const answeredCount = session.answers.filter((a) => a.value !== null).length;
    el("results-subtitle").textContent =
      answeredCount === 0
        ? "Starting from field encounter priors (0 observations)"
        : "Updated from " + answeredCount + " observation" + (answeredCount === 1 ? "" : "s");

    if (ranked.length === 0) {
      list.innerHTML =
        '<p class="muted-text">No candidates survived hard constraints. Try lowering confidence from <strong>Certain</strong> to <strong>Pretty sure</strong> or removing a trait.</p>';
      moreWrap.classList.add("hidden");
      return;
    }

    if (!inspectedRock || !ranked.some((c) => c.name === inspectedRock)) {
      inspectedRock = ranked[0].name;
    }

    const limit = showAllCandidates ? Math.min(ranked.length, 20) : 6;
    const slice = ranked.slice(0, limit);

    slice.forEach((cand, idx) => {
      const row = document.createElement("div");
      row.className =
        "cand-row" +
        (idx === 0 ? " rank-1" : "") +
        (cand.name === inspectedRock ? " selected" : "");
      const pct = (cand.posterior * 100).toFixed(cand.posterior >= 0.095 ? 1 : 2);
      const width = Math.max(1.5, Math.min(100, cand.posterior * 100));
      row.innerHTML =
        '<div class="cand-top">' +
        '<span class="cand-name">' + (idx + 1) + ". " + escapeHtml(prettyRock(cand.name)) + "</span>" +
        '<span class="cand-pct">' + pct + "%</span>" +
        "</div>" +
        '<div class="cand-bar-track"><div class="cand-bar-fill" style="width:' + width + '%"></div></div>';
      row.addEventListener("click", () => {
        inspectedRock = cand.name;
        renderCandidates(ranked);
        renderVerifyCard(ranked);
      });
      list.appendChild(row);
    });

    if (ranked.length > 6) {
      moreWrap.classList.remove("hidden");
      moreBtn.textContent = showAllCandidates
        ? "Show top 6"
        : "Show more candidates (" + ranked.length + " active)";
    } else {
      moreWrap.classList.add("hidden");
    }
  }

  function renderVerifyCard(ranked) {
    const content = el("verify-content");
    if (ranked.length === 0) {
      el("verify-title").textContent = "Why & How to Verify";
      content.innerHTML = '<p class="muted-text">No active candidates to inspect.</p>';
      return;
    }

    const target = inspectedRock || ranked[0].name;
    const top = ranked[0].name;
    el("verify-title").textContent = "Why & How to Verify: " + prettyRock(target).replace(/\b\w/g, (c) => c.toUpperCase());

    let html = "";

    // 1. Discriminators between #1 and #2
    if (ranked.length >= 2) {
      const other = target === top ? ranked[1].name : top;
      const disc = session.discriminators(target, other).slice(0, 3);
      if (disc.length > 0) {
        html += '<div class="verify-section">';
        html += "<h4>To separate " + escapeHtml(prettyRock(target)) + " from " + escapeHtml(prettyRock(other)) + "</h4>";
        html += '<div class="disc-list">';
        for (const d of disc) {
          html +=
            '<button type="button" class="btn btn-sm" data-jump="' +
            escapeHtml(d.question) +
            '">Check ' +
            escapeHtml(prettyTrait(d.question)) +
            "</button>";
        }
        html += "</div></div>";
      }
    }

    // 2. Counterfactuals (for the current top match)
    if (session.answers.some((a) => a.value !== null)) {
      const flips = session.counterfactuals();
      html += '<div class="verify-section">';
      html += "<h4>Sensitivity (what single change flips #1)</h4>";
      if (flips.length > 0) {
        html += '<ul class="cf-list">';
        for (const cf of flips.slice(0, 4)) {
          html +=
            "<li>If <strong>" +
            escapeHtml(prettyTrait(cf.question)) +
            '</strong> were "' +
            escapeHtml(cf.alternative) +
            '" &rarr; <strong>' +
            escapeHtml(prettyRock(cf.becomes)) +
            "</strong></li>";
        }
        html += "</ul>";
      } else {
        html += '<p class="muted-text">No single answer change flips the top match.</p>';
      }
      html += "</div>";
    }

    // 3. Rock profile compared against observations
    const profile = uiData.profiles && uiData.profiles[target];
    if (profile) {
      html += '<div class="verify-section">';
      html += "<h4>Expected Field Traits for " + escapeHtml(prettyRock(target)) + "</h4>";
      if (profile.review_notes && profile.review_notes.length > 0) {
        html +=
          '<div class="review-note"><strong>Needs geologist review:</strong> ' +
          escapeHtml(profile.review_notes.join("; ")) +
          "</div>";
      }
      const ansByTrait = Object.create(null);
      for (const a of session.answers) {
        if (a.value !== null) ansByTrait[a.question] = a;
      }
      html += '<table class="profile-table"><tbody>';
      for (const trait of session.questionOrder) {
        const labels = allowedLabelsFor(target, trait);
        const ans = ansByTrait[trait];
        let status = "";
        if (ans) {
          const ok = rockAllowsAnswer(target, ans);
          status = ok
            ? ' <span class="match-ok">(matches yours)</span>'
            : ' <span class="match-no">(differs from yours)</span>';
        }
        html +=
          "<tr><th>" +
          escapeHtml(prettyTrait(trait)) +
          "</th><td>" +
          (labels ? escapeHtml(labels.join(" · ")) : '<span class="muted-text">Any</span>') +
          status +
          "</td></tr>";
      }
      html += "</tbody></table></div>";
    }

    content.innerHTML = html;

    // Bind discriminator jump buttons
    content.querySelectorAll("[data-jump]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeTrait = btn.getAttribute("data-jump");
        renderAll();
        el("question-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
  }

  function renderCatalog(filterText) {
    const grid = el("catalog-grid");
    const q = (filterText || "").trim().toLowerCase();
    grid.innerHTML = "";

    for (const name of uiData.taxa) {
      const profile = uiData.profiles[name];
      const traitLines = session.questionOrder
        .map((t) => {
          const labs = allowedLabelsFor(name, t);
          return labs ? prettyTrait(t) + ": " + labs.join(", ") : null;
        })
        .filter(Boolean);

      const searchable = (prettyRock(name) + " " + traitLines.join(" ")).toLowerCase();
      if (q && !searchable.includes(q)) continue;

      const card = document.createElement("article");
      card.className = "card catalog-card";

      const priorPct = ((uiData.declared_priors[name] || 0) * 100).toFixed(1);
      let inner =
        '<div class="card-head">' +
        "<h3>" + escapeHtml(prettyRock(name)) + "</h3>" +
        '<span class="badge badge-muted">Prior ' + priorPct + "%</span>" +
        "</div>";

      if (profile && profile.review_notes && profile.review_notes.length) {
        inner +=
          '<div class="review-note"><strong>Needs review:</strong> ' +
          escapeHtml(profile.review_notes.join("; ")) +
          "</div>";
      }

      inner += '<table class="profile-table"><tbody>';
      for (const t of session.questionOrder) {
        if (t === "found_where") continue;
        const labs = allowedLabelsFor(name, t);
        if (!labs) continue;
        inner += "<tr><th>" + escapeHtml(prettyTrait(t)) + "</th><td>" + escapeHtml(labs.join(" · ")) + "</td></tr>";
      }
      inner += "</tbody></table>";
      card.innerHTML = inner;
      grid.appendChild(card);
    }
  }

  function bindControls() {
    el("confidence-pills").addEventListener("click", (ev) => {
      const btn = ev.target.closest(".pill");
      if (!btn) return;
      selectedConf = btn.dataset.conf;
      renderAll();
    });

    el("btn-back-guided").addEventListener("click", () => {
      activeTrait = null;
      renderAll();
    });

    el("btn-reset").addEventListener("click", () => {
      session.reset();
      activeTrait = null;
      inspectedRock = null;
      showAllCandidates = false;
      el("demo-banner").classList.add("hidden");
      renderAll();
    });

    el("btn-demo").addEventListener("click", () => {
      session.reset();
      for (const [q, label, conf] of DEMO_STEPS) {
        session.answer(q, label, conf);
      }
      activeTrait = null;
      inspectedRock = null;
      el("demo-banner").classList.remove("hidden");
      el("tab-identify").click();
      renderAll();
    });

    el("btn-dismiss-demo").addEventListener("click", () => {
      el("demo-banner").classList.add("hidden");
    });

    el("btn-toggle-more").addEventListener("click", () => {
      showAllCandidates = !showAllCandidates;
      renderAll();
    });

    el("catalog-search").addEventListener("input", (ev) => {
      renderCatalog(ev.target.value);
    });

    el("pack-expanded").addEventListener("click", () => loadPack("expanded"));
    el("pack-starter").addEventListener("click", () => loadPack("starter"));
  }

  async function loadPack(packName) {
    if (!PACKS[packName]) packName = "expanded";
    currentPack = packName;
    localStorage.setItem("rockhounds-pack", packName);

    el("pack-expanded").classList.toggle("active", packName === "expanded");
    el("pack-starter").classList.toggle("active", packName === "starter");

    try {
      let cached = packCache[packName];
      if (!cached) {
        const cfg = PACKS[packName];
        const [circuitResp, uiResp] = await Promise.all([
          fetch(cfg.circuitUrl),
          fetch(cfg.uiUrl),
        ]);
        if (!circuitResp.ok || !uiResp.ok) {
          throw new Error("Could not load compiled circuit assets for " + packName);
        }
        const [circuitJson, uiJson] = await Promise.all([circuitResp.json(), uiResp.json()]);
        cached = { circuit: new CompiledCircuit(circuitJson), ui: uiJson };
        packCache[packName] = cached;
      }

      uiData = cached.ui;
      session = new Session(cached.circuit, cached.ui);
      activeTrait = null;
      inspectedRock = null;
      showAllCandidates = false;
      el("demo-banner").classList.add("hidden");
      el("load-error").classList.add("hidden");

      const n = uiData.taxa.length;
      el("tab-catalog").textContent = "Browse " + n + " Rocks & Minerals";
      el("catalog-heading").textContent = n + " Rocks & Minerals Reference";
      el("catalog-desc").textContent = PACKS[packName].desc;

      renderAll();
      renderCatalog(el("catalog-search").value);
    } catch (err) {
      const box = el("load-error");
      box.textContent = "Failed to load offline circuit: " + err.message;
      box.classList.remove("hidden");
    }
  }

  async function boot() {
    initTheme();
    initTabs();
    bindControls();

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    }

    const savedPack = localStorage.getItem("rockhounds-pack");
    await loadPack(savedPack === "starter" ? "starter" : "expanded");
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();

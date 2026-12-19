/**
 * CopyRepo UI v1 — Step 3/5: Audit Workbench, SSE live execution & cancellation,
 * and deterministic 35/30/20/15 Assay Bar ledger.
 */

import { STRINGS, describeFlag } from "/strings.es.js";

const state = {
  activeView: "workbench",
  meta: null,
  targets: [{ name: "", queries: "" }],
  selectedProfile: "library",
  activeJobId: null,
  eventSource: null,
  timerHandle: null,
  startedAtMs: 0,
  currentAuditData: null,
  expandedSlugs: new Set(),
  compareMap: new Map(), // lowerSlug -> ScoredRepo
  shortlistSet: new Set(), // lowerSlug
  historyCount: 0,
};

const els = {
  viewHeading: document.getElementById("view-heading"),
  viewWorkbench: document.getElementById("view-workbench"),
  viewSecondary: document.getElementById("view-secondary"),
  workbenchLead: document.getElementById("workbench-lead"),
  examplesTitle: document.getElementById("examples-title"),
  examplesButtons: document.getElementById("examples-buttons"),
  targetsContainer: document.getElementById("targets-container"),
  stackSelect: document.getElementById("stack-select"),
  stackNotice: document.getElementById("stack-notice"),
  profileButtons: document.getElementById("profile-buttons"),
  minStarsInput: document.getElementById("min-stars-input"),
  maxAgeInput: document.getElementById("max-age-input"),
  topKInput: document.getElementById("topk-input"),
  allowAgplInput: document.getElementById("allow-agpl-input"),
  preferDockerInput: document.getElementById("prefer-docker-input"),
  noCacheInput: document.getElementById("no-cache-input"),
  addTargetBtn: document.getElementById("add-target-btn"),
  clearFormBtn: document.getElementById("clear-form-btn"),
  auditForm: document.getElementById("audit-form"),
  runAuditBtn: document.getElementById("run-audit-btn"),
  cancelAuditBtn: document.getElementById("cancel-audit-btn"),
  stripCancelBtn: document.getElementById("strip-cancel-btn"),
  feedbackBanner: document.getElementById("feedback-banner"),
  progressStrip: document.getElementById("progress-strip"),
  progressTitle: document.getElementById("progress-title"),
  progressDetail: document.getElementById("progress-detail"),
  elapsedClock: document.getElementById("elapsed-clock"),
  emptyState: document.getElementById("empty-state"),
  resultsContainer: document.getElementById("results-container"),
  compareCount: document.getElementById("compare-count"),
  historyCount: document.getElementById("history-count"),
  shortlistCount: document.getElementById("shortlist-count"),
  topExportBtn: document.getElementById("top-export-btn"),
  topSettingsBtn: document.getElementById("top-settings-btn"),
};

function fmtCompactNumber(val) {
  if (val === null || val === undefined) return STRINGS.breakdown.na;
  const n = Number(val);
  if (!Number.isFinite(n)) return STRINGS.breakdown.na;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1).replace(/\.0$/, "")}k`;
  return String(n);
}

function cleanGithubShortcodes(text) {
  if (!text) return "";
  return String(text)
    .replace(/:[a-z0-9_+-]+:/gi, " ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function fmtRelativeAge(isoStr) {
  if (!isoStr) return STRINGS.breakdown.na;
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return STRINGS.breakdown.na;
  const days = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 86_400_000));
  if (days === 0) return "hoy";
  if (days < 30) return `hace ${days} d`;
  if (days < 365) return `hace ${Math.floor(days / 30)} m`;
  return `hace ${Math.floor(days / 365)} a`;
}

function setBanner(message, kind = "error") {
  if (!message) {
    els.feedbackBanner.hidden = true;
    els.feedbackBanner.textContent = "";
    return;
  }
  els.feedbackBanner.hidden = false;
  els.feedbackBanner.className = kind === "neutral" ? "alert-banner neutral" : "alert-banner";
  els.feedbackBanner.textContent = message;
}

async function apiFetch(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = { ...(options.headers || {}) };
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    headers["Origin"] = window.location.origin;
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
  }
  const resp = await fetch(path, { ...options, method, headers });
  let payload = null;
  try {
    payload = await resp.json();
  } catch {
    payload = null;
  }
  if (!resp.ok) {
    const detail = (payload && payload.detail) || `Error HTTP ${resp.status}`;
    const err = new Error(detail);
    err.status = resp.status;
    throw err;
  }
  return payload;
}

function updateCountsUI() {
  els.compareCount.textContent = String(state.compareMap.size);
  els.shortlistCount.textContent = String(state.shortlistSet.size);
  els.historyCount.textContent = String(state.historyCount);
  els.topExportBtn.disabled = !state.currentAuditData;
}

function renderStaticCopy() {
  els.workbenchLead.textContent = STRINGS.workbench.lead;
  els.examplesTitle.textContent = STRINGS.workbench.examplesTitle;
  document.getElementById("empty-title").textContent = STRINGS.emptyState.title;
  document.getElementById("empty-body").textContent = STRINGS.emptyState.body;
  document.getElementById("leg-maint").textContent = STRINGS.emptyState.legendMaint;
  document.getElementById("leg-adopt").textContent = STRINGS.emptyState.legendAdopt;
  document.getElementById("leg-fit").textContent = STRINGS.emptyState.legendFit;
  document.getElementById("leg-legal").textContent = STRINGS.emptyState.legendLegal;
  document.getElementById("leg-penalty").textContent = STRINGS.emptyState.legendPenalty;

  els.examplesButtons.innerHTML = "";
  for (const ex of STRINGS.examples) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "example-chip";
    btn.dataset.exampleId = ex.id;
    btn.title = ex.description;
    btn.textContent = ex.label;
    btn.addEventListener("click", () => applyExampleToForm(ex));
    els.examplesButtons.appendChild(btn);
  }
}

function applyExampleToForm(example) {
  // Strictly fills the form fields; NEVER displays fake or pre-baked results.
  state.targets = example.targets.map((t) => ({ name: t.name, queries: t.queries }));
  if (els.stackSelect.querySelector(`option[value="${example.stack}"]`)) {
    els.stackSelect.value = example.stack;
  }
  updateStackNotice();
  renderTargetRows();
  setBanner("");
  els.runAuditBtn.focus();
}

function syncTargetsFromDOM() {
  const rows = els.targetsContainer.querySelectorAll(".target-row");
  if (!rows.length) return;
  state.targets = Array.from(rows).map((row) => ({
    name: row.querySelector(".target-name-input").value,
    queries: row.querySelector(".target-queries-input").value,
  }));
}

function renderTargetRows() {
  els.targetsContainer.innerHTML = "";
  state.targets.forEach((target, idx) => {
    const row = document.createElement("div");
    row.className = "target-row";

    const nameGroup = document.createElement("div");
    nameGroup.className = "field-group";
    const nameId = `target-name-${idx}`;
    const nameLabel = document.createElement("label");
    nameLabel.className = "field-label";
    nameLabel.htmlFor = nameId;
    nameLabel.textContent = `${STRINGS.workbench.targetNameLabel} ${idx + 1}`;
    const nameInput = document.createElement("input");
    nameInput.type = "text";
    nameInput.id = nameId;
    nameInput.className = "text-input mono-input target-name-input";
    nameInput.placeholder = STRINGS.workbench.targetNamePlaceholder;
    nameInput.value = target.name;
    nameInput.maxLength = 64;
    nameInput.addEventListener("input", (e) => {
      state.targets[idx].name = e.target.value;
    });
    nameGroup.append(nameLabel, nameInput);

    const queriesGroup = document.createElement("div");
    queriesGroup.className = "field-group";
    const queriesId = `target-queries-${idx}`;
    const queriesLabel = document.createElement("label");
    queriesLabel.className = "field-label";
    queriesLabel.htmlFor = queriesId;
    queriesLabel.textContent = STRINGS.workbench.targetQueriesLabel;
    const queriesInput = document.createElement("input");
    queriesInput.type = "text";
    queriesInput.id = queriesId;
    queriesInput.className = "text-input target-queries-input";
    queriesInput.placeholder = STRINGS.workbench.targetQueriesPlaceholder;
    queriesInput.value = target.queries;
    queriesInput.addEventListener("input", (e) => {
      state.targets[idx].queries = e.target.value;
    });
    queriesGroup.append(queriesLabel, queriesInput);

    const actionWrap = document.createElement("div");
    if (state.targets.length > 1) {
      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "btn btn-compact";
      rmBtn.textContent = STRINGS.workbench.removeTargetBtn;
      rmBtn.setAttribute("aria-label", `${STRINGS.workbench.removeTargetBtn} ${idx + 1}`);
      rmBtn.addEventListener("click", () => {
        syncTargetsFromDOM();
        state.targets.splice(idx, 1);
        renderTargetRows();
      });
      actionWrap.appendChild(rmBtn);
    }

    row.append(nameGroup, queriesGroup, actionWrap);
    els.targetsContainer.appendChild(row);
  });

  els.addTargetBtn.disabled = state.targets.length >= 5;
}

function populateMetaControls(metaPayload) {
  state.meta = metaPayload;
  const caps = metaPayload.capabilities;
  const defaults = metaPayload.defaults || {};

  els.stackSelect.innerHTML = "";
  for (const st of caps.stacks) {
    const opt = document.createElement("option");
    opt.value = st.id;
    opt.textContent = st.label;
    els.stackSelect.appendChild(opt);
  }
  els.stackSelect.value = defaults.stack ?? "python";
  updateStackNotice();

  els.profileButtons.innerHTML = "";
  for (const prof of caps.profiles) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "profile-option";
    btn.disabled = !prof.enabled;
    const isSelected = prof.id === state.selectedProfile;
    btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
    btn.textContent = prof.badge
      ? `${prof.label} ${STRINGS.workbench.profileSoonSuffix}`
      : prof.label;
    if (prof.enabled) {
      btn.addEventListener("click", () => {
        state.selectedProfile = prof.id;
        populateMetaControls(state.meta);
      });
    }
    els.profileButtons.appendChild(btn);
  }

  els.minStarsInput.value = String(defaults.min_stars ?? 20);
  els.maxAgeInput.value = String(defaults.max_age_days ?? 540);
  els.topKInput.value = String(defaults.top_k ?? 3);
  els.allowAgplInput.checked = Boolean(defaults.allow_agpl);
  els.preferDockerInput.checked = Boolean(defaults.prefer_docker);
}

function updateStackNotice() {
  if (!state.meta) return;
  const partial = new Set(state.meta.capabilities.partial_stack_aliases || []);
  const val = (els.stackSelect.value || "").toLowerCase();
  if (partial.has(val)) {
    els.stackNotice.hidden = false;
    els.stackNotice.textContent = state.meta.capabilities.stack_alias_notice;
  } else {
    els.stackNotice.hidden = true;
    els.stackNotice.textContent = "";
  }
}

function setRunningUI(running) {
  els.runAuditBtn.hidden = running;
  els.cancelAuditBtn.hidden = !running;
  els.progressStrip.hidden = !running;

  const inputs = els.auditForm.querySelectorAll("input, select, .example-chip, #add-target-btn, #clear-form-btn");
  inputs.forEach((el) => {
    el.disabled = running;
  });
  if (!running) {
    els.addTargetBtn.disabled = state.targets.length >= 5;
    if (state.timerHandle) {
      clearInterval(state.timerHandle);
      state.timerHandle = null;
    }
  } else {
    els.progressTitle.textContent = STRINGS.progress.runningTitle;
    els.progressDetail.textContent = STRINGS.progress.runningDetail;
    state.startedAtMs = performance.now();
    els.elapsedClock.textContent = `0.0 ${STRINGS.progress.elapsedUnit}`;
    if (state.timerHandle) clearInterval(state.timerHandle);
    state.timerHandle = setInterval(() => {
      const secs = ((performance.now() - state.startedAtMs) / 1000).toFixed(1);
      els.elapsedClock.textContent = `${secs} ${STRINGS.progress.elapsedUnit}`;
    }, 150);
  }
}

function buildRequestFromForm() {
  syncTargetsFromDOM();
  const parsedTargets = [];
  for (const raw of state.targets) {
    const cleanName = (raw.name || "").trim();
    const queries = (raw.queries || "")
      .split(",")
      .map((q) => q.trim())
      .filter(Boolean);
    if (!cleanName && queries.length === 0) continue;
    const effectiveName = cleanName || queries[0].split(/\s+/)[0].slice(0, 24);
    if (!effectiveName || queries.length === 0) {
      throw new Error(STRINGS.errors.missingTargets);
    }
    if (queries.length > 3) {
      throw new Error(STRINGS.errors.tooManyQueries);
    }
    parsedTargets.push({ name: effectiveName, queries });
  }
  if (parsedTargets.length === 0) {
    throw new Error(STRINGS.errors.missingTargets);
  }

  return {
    targets: parsedTargets,
    stack: els.stackSelect.value || null,
    min_stars: Math.max(0, Number(els.minStarsInput.value) || 0),
    max_age_days: Math.max(1, Number(els.maxAgeInput.value) || 540),
    top_k: Math.min(5, Math.max(1, Number(els.topKInput.value) || 3)),
    allow_agpl: Boolean(els.allowAgplInput.checked),
    prefer_docker: Boolean(els.preferDockerInput.checked),
    use_cache: !els.noCacheInput.checked,
  };
}

function closeEventSource() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
}

async function handleRunAudit(event) {
  event.preventDefault();
  setBanner("");

  let requestPayload;
  try {
    requestPayload = buildRequestFromForm();
  } catch (err) {
    setBanner(err.message, "error");
    return;
  }

  setRunningUI(true);
  els.cancelAuditBtn.focus();

  try {
    const started = await apiFetch("/api/audits", {
      method: "POST",
      body: JSON.stringify(requestPayload),
    });
    state.activeJobId = started.job_id;
    subscribeToAuditEvents(started.job_id);
  } catch (err) {
    setRunningUI(false);
    setBanner(err.message || STRINGS.errors.networkFailure, "error");
  }
}

function subscribeToAuditEvents(jobId) {
  closeEventSource();
  const es = new EventSource(`/api/audits/${encodeURIComponent(jobId)}/events`);
  state.eventSource = es;

  es.addEventListener("progress", (ev) => {
    try {
      const data = JSON.parse(ev.data);
      if (typeof data.elapsed_ms === "number") {
        els.elapsedClock.textContent = `${(data.elapsed_ms / 1000).toFixed(1)} ${STRINGS.progress.elapsedUnit}`;
      }
    } catch {
      // ignore malformed heartbeat
    }
  });

  es.addEventListener("completed", (ev) => {
    closeEventSource();
    state.activeJobId = null;
    setRunningUI(false);
    try {
      const snapshot = JSON.parse(ev.data);
      if (snapshot && snapshot.data) {
        state.currentAuditData = snapshot.data;
        state.historyCount = Math.min(50, state.historyCount + 1);
        updateCountsUI();
        renderAuditResults(snapshot.data);
      }
    } catch (err) {
      setBanner(err.message, "error");
    }
  });

  es.addEventListener("cancelled", () => {
    closeEventSource();
    state.activeJobId = null;
    setRunningUI(false);
    setBanner(STRINGS.progress.cancelledBanner, "neutral");
    els.runAuditBtn.focus();
  });

  es.addEventListener("failed", (ev) => {
    closeEventSource();
    state.activeJobId = null;
    setRunningUI(false);
    let detail = STRINGS.errors.networkFailure;
    try {
      const parsed = JSON.parse(ev.data);
      if (parsed && parsed.error) detail = parsed.error;
    } catch {
      // keep fallback
    }
    setBanner(detail, "error");
  });

  es.onerror = async () => {
    if (!state.activeJobId) return;
    closeEventSource();
    try {
      const snap = await apiFetch(`/api/audits/${encodeURIComponent(jobId)}`);
      if (snap.status === "completed" && snap.data) {
        state.activeJobId = null;
        setRunningUI(false);
        state.currentAuditData = snap.data;
        updateCountsUI();
        renderAuditResults(snap.data);
      } else if (snap.status === "cancelled") {
        state.activeJobId = null;
        setRunningUI(false);
        setBanner(STRINGS.progress.cancelledBanner, "neutral");
      } else if (snap.status === "failed") {
        state.activeJobId = null;
        setRunningUI(false);
        setBanner(snap.error || STRINGS.errors.networkFailure, "error");
      }
    } catch {
      state.activeJobId = null;
      setRunningUI(false);
      setBanner(STRINGS.errors.networkFailure, "error");
    }
  };
}

async function handleCancelAudit() {
  if (!state.activeJobId) return;
  els.progressTitle.textContent = STRINGS.progress.cancellingTitle;
  const jobId = state.activeJobId;
  try {
    await apiFetch(`/api/audits/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
      body: JSON.stringify({}),
    });
  } catch (err) {
    setBanner(err.message, "error");
  }
}

function createAssayBarDOM(scoreObj) {
  const wrap = document.createElement("div");
  wrap.className = "assay-cell";

  const rawSum =
    scoreObj.maintenance + scoreObj.adoption + scoreObj.integration_fit + scoreObj.legal_security;
  const penalty = Math.max(0, Number((rawSum - scoreObj.total).toFixed(1)));

  const head = document.createElement("div");
  head.className = "assay-headline";

  const totalEl = document.createElement("span");
  totalEl.className = "score-total";
  totalEl.textContent = `${Number(scoreObj.total).toFixed(1)} / 100`;

  const tupleEl = document.createElement("span");
  tupleEl.className = "score-subtuple";
  tupleEl.textContent = `${scoreObj.maintenance.toFixed(1)}/${scoreObj.adoption.toFixed(1)}/${scoreObj.integration_fit.toFixed(1)}/${scoreObj.legal_security.toFixed(1)}`;
  head.append(totalEl, tupleEl);

  const bar = document.createElement("div");
  bar.className = "assay-bar-frame";
  bar.setAttribute(
    "aria-label",
    `Puntaje ${Number(scoreObj.total).toFixed(1)} de 100: mantenimiento ${scoreObj.maintenance.toFixed(1)}, adopción ${scoreObj.adoption.toFixed(1)}, encaje ${scoreObj.integration_fit.toFixed(1)}, legal y seguridad ${scoreObj.legal_security.toFixed(1)}`
  );

  // Scale segments proportionally so final bar length reflects total (plus hatched deduction)
  const scale = rawSum > 100 ? 100 / rawSum : 1;
  const effectiveRatio = rawSum > 0 ? scoreObj.total / rawSum : 0;

  const segments = [
    ["assay-seg-maint", scoreObj.maintenance * scale * effectiveRatio, `Mantenimiento: ${scoreObj.maintenance.toFixed(1)} / 35`],
    ["assay-seg-adopt", scoreObj.adoption * scale * effectiveRatio, `Adopción: ${scoreObj.adoption.toFixed(1)} / 30`],
    ["assay-seg-fit", scoreObj.integration_fit * scale * effectiveRatio, `Encaje: ${scoreObj.integration_fit.toFixed(1)} / 20`],
    ["assay-seg-legal", scoreObj.legal_security * scale * effectiveRatio, `Legal y seguridad: ${scoreObj.legal_security.toFixed(1)} / 15`],
  ];
  for (const [cls, widthPct, tip] of segments) {
    if (widthPct > 0.1) {
      const seg = document.createElement("span");
      seg.className = `assay-seg ${cls}`;
      seg.style.width = `${Math.min(100, widthPct).toFixed(2)}%`;
      seg.tabIndex = 0;
      seg.setAttribute("role", "img");
      seg.setAttribute("aria-label", tip);
      seg.dataset.tip = tip;
      bar.appendChild(seg);
    }
  }

  if (penalty > 0.2) {
    const penSeg = document.createElement("span");
    penSeg.className = "assay-seg-penalty";
    penSeg.style.width = `${Math.min(100 - scoreObj.total, penalty).toFixed(2)}%`;
    const penTip = `Deducción por riesgo: -${penalty.toFixed(1)} pts`;
    penSeg.tabIndex = 0;
    penSeg.setAttribute("role", "img");
    penSeg.setAttribute("aria-label", penTip);
    penSeg.dataset.tip = penTip;
    bar.appendChild(penSeg);
  }

  const mobileStrip = document.createElement("div");
  mobileStrip.className = "assay-mobile-breakdown";
  for (const [lbl, val] of [
    [STRINGS.assayShort.maint, scoreObj.maintenance.toFixed(1)],
    [STRINGS.assayShort.adopt, scoreObj.adoption.toFixed(1)],
    [STRINGS.assayShort.fit, scoreObj.integration_fit.toFixed(1)],
    [STRINGS.assayShort.legal, scoreObj.legal_security.toFixed(1)],
  ]) {
    const item = document.createElement("span");
    item.className = "assay-mobile-item";
    const lblEl = document.createElement("span");
    lblEl.textContent = lbl;
    const valEl = document.createElement("strong");
    valEl.textContent = val;
    item.append(lblEl, valEl);
    mobileStrip.appendChild(item);
  }

  wrap.append(head, bar, mobileStrip);
  return wrap;
}

function buildBreakdownDOM(scored, serverFlagDetails) {
  const panel = document.createElement("div");
  panel.className = "repo-breakdown";

  const s = scored.score;
  const rawSum = s.maintenance + s.adoption + s.integration_fit + s.legal_security;
  const penalty = Math.max(0, Number((rawSum - s.total).toFixed(1)));

  // Column 1: Deterministic Score Equation + Flags
  const colEq = document.createElement("div");
  colEq.className = "breakdown-block";
  const eqTitle = document.createElement("h4");
  eqTitle.textContent = STRINGS.breakdown.equationTitle;
  const eqTable = document.createElement("table");
  eqTable.className = "kv-table";
  const eqRows = [
    [STRINGS.breakdown.maintLabel, `${s.maintenance.toFixed(1)} / 35`],
    [STRINGS.breakdown.adoptLabel, `${s.adoption.toFixed(1)} / 30`],
    [STRINGS.breakdown.fitLabel, `${s.integration_fit.toFixed(1)} / 20`],
    [STRINGS.breakdown.legalLabel, `${s.legal_security.toFixed(1)} / 15`],
  ];
  if (penalty > 0) {
    eqRows.push([STRINGS.breakdown.penaltyLabel, `-${penalty.toFixed(1)}`]);
  }
  for (const [k, v] of eqRows) {
    const tr = document.createElement("tr");
    const tdK = document.createElement("td");
    tdK.textContent = k;
    const tdV = document.createElement("td");
    tdV.textContent = v;
    tr.append(tdK, tdV);
    eqTable.appendChild(tr);
  }
  const trTot = document.createElement("tr");
  trTot.className = "kv-total";
  const tdTotK = document.createElement("td");
  tdTotK.textContent = STRINGS.breakdown.totalLabel;
  const tdTotV = document.createElement("td");
  tdTotV.textContent = `${s.total.toFixed(1)} / 100`;
  trTot.append(tdTotK, tdTotV);
  eqTable.appendChild(trTot);
  colEq.append(eqTitle, eqTable);

  if (scored.flags && scored.flags.length) {
    const fBox = document.createElement("div");
    fBox.className = "flag-explanations-box";
    for (const fl of scored.flags) {
      const info = describeFlag(fl, serverFlagDetails);
      const item = document.createElement("div");
      item.className = `flag-explain-item ${info.severity === "critical" ? "critical" : ""}`;
      const strong = document.createElement("strong");
      strong.textContent = `${info.code}: ${info.label}. `;
      const span = document.createElement("span");
      span.textContent = info.detail;
      item.append(strong, span);
      fBox.appendChild(item);
    }
    colEq.appendChild(fBox);
  }

  // Column 2: Telemetry Signals
  const colSig = document.createElement("div");
  colSig.className = "breakdown-block";
  const sigTitle = document.createElement("h4");
  sigTitle.textContent = STRINGS.breakdown.signalsTitle;
  const sigTable = document.createElement("table");
  sigTable.className = "kv-table";
  const r = scored.repo;
  const p = scored.package || {};
  const sec = scored.security || {};
  const sigRows = [
    [STRINGS.breakdown.starsLabel, fmtCompactNumber(r.stars)],
    [STRINGS.breakdown.forksLabel, fmtCompactNumber(r.forks)],
    [STRINGS.breakdown.issuesLabel, fmtCompactNumber(r.open_issues)],
    [STRINGS.breakdown.downloadsLabel, fmtCompactNumber(p.downloads_monthly)],
    [STRINGS.breakdown.dependentsLabel, fmtCompactNumber(p.dependent_repos_count)],
    [STRINGS.breakdown.lastPushLabel, fmtRelativeAge(r.pushed_at)],
    [STRINGS.breakdown.lastReleaseLabel, fmtRelativeAge(p.latest_release_at)],
    [
      STRINGS.breakdown.scorecardLabel,
      sec.scorecard_score !== null && sec.scorecard_score !== undefined
        ? `${Number(sec.scorecard_score).toFixed(1)} / 10`
        : STRINGS.breakdown.na,
    ],
    [
      STRINGS.breakdown.osvLabel,
      sec.osv_total_count !== null && sec.osv_total_count !== undefined
        ? String(sec.osv_total_count)
        : STRINGS.breakdown.na,
    ],
  ];
  for (const [k, v] of sigRows) {
    const tr = document.createElement("tr");
    const tdK = document.createElement("td");
    tdK.textContent = k;
    const tdV = document.createElement("td");
    tdV.textContent = v;
    tr.append(tdK, tdV);
    sigTable.appendChild(tr);
  }
  colSig.append(sigTitle, sigTable);

  // Column 3: Root Hygiene + v0.4 Community Slot
  const colHyg = document.createElement("div");
  colHyg.className = "breakdown-block";
  const hygTitle = document.createElement("h4");
  hygTitle.textContent = STRINGS.breakdown.hygieneTitle;
  const hygTable = document.createElement("table");
  hygTable.className = "kv-table";
  const h = r.hygiene || {};
  const yn = (b) => (b ? STRINGS.breakdown.yes : STRINGS.breakdown.no);
  for (const [k, v] of [
    [STRINGS.breakdown.hygieneManifest, yn(h.has_package_manifest)],
    [STRINGS.breakdown.hygieneCi, yn(h.has_ci)],
    [STRINGS.breakdown.hygieneDocker, yn(h.has_dockerfile)],
    [STRINGS.breakdown.hygieneCompose, yn(h.has_compose)],
    [STRINGS.breakdown.hygieneLicense, yn(h.has_license_file)],
    [STRINGS.breakdown.hygieneCli, yn(h.has_cli_markers)],
  ]) {
    const tr = document.createElement("tr");
    const tdK = document.createElement("td");
    tdK.textContent = k;
    const tdV = document.createElement("td");
    tdV.textContent = v;
    tr.append(tdK, tdV);
    hygTable.appendChild(tr);
  }

  const v04Heading = document.createElement("h4");
  v04Heading.style.marginTop = "14px";
  v04Heading.textContent = STRINGS.breakdown.communityV04Title;
  const v04Note = document.createElement("p");
  v04Note.className = "v04-note";
  v04Note.textContent = STRINGS.breakdown.communityV04Note;

  colHyg.append(hygTitle, hygTable, v04Heading, v04Note);

  panel.append(colEq, colSig, colHyg);
  return panel;
}

async function toggleShortlistRepo(scored, buttonEl) {
  const key = scored.repo.full_name.toLowerCase();
  try {
    if (state.shortlistSet.has(key)) {
      await apiFetch(`/api/shortlist?repo=${encodeURIComponent(scored.repo.full_name)}`, {
        method: "DELETE",
      });
      state.shortlistSet.delete(key);
      buttonEl.textContent = STRINGS.results.shortlistAdd;
    } else {
      await apiFetch("/api/shortlist", {
        method: "POST",
        body: JSON.stringify({ scored_repo: scored, note: "" }),
      });
      state.shortlistSet.add(key);
      buttonEl.textContent = STRINGS.results.shortlistSaved;
    }
    updateCountsUI();
  } catch (err) {
    setBanner(err.message, "error");
  }
}

function renderAuditResults(enrichedData) {
  const audit = enrichedData.audit;
  const flagDetails = enrichedData.flag_details || {};

  els.emptyState.hidden = true;
  els.resultsContainer.hidden = false;
  els.resultsContainer.innerHTML = "";

  if (audit.warnings && audit.warnings.length > 0) {
    const warnBox = document.createElement("div");
    warnBox.className = "alert-banner neutral";
    warnBox.textContent = `${STRINGS.results.warningsTitle} ${audit.warnings.join(", ")}`;
    els.resultsContainer.appendChild(warnBox);
  }

  for (const targetRes of audit.results) {
    const section = document.createElement("section");
    section.className = "target-ledger";
    section.setAttribute("aria-label", `Resultados para ${targetRes.target_name}`);

    const header = document.createElement("div");
    header.className = "target-ledger-header";
    const h3 = document.createElement("h3");
    h3.className = "target-ledger-title";
    h3.textContent = targetRes.target_name;
    const metaSpan = document.createElement("span");
    metaSpan.className = "target-ledger-meta";
    metaSpan.textContent = `Consultas: ${targetRes.queries_used.join(", ")} (${targetRes.candidates_evaluated} ${STRINGS.results.evaluatedCount})`;
    header.append(h3, metaSpan);
    section.appendChild(header);

    if (!targetRes.top_repos || targetRes.top_repos.length === 0) {
      const emptyP = document.createElement("p");
      emptyP.style.padding = "16px 18px";
      emptyP.style.margin = "0";
      emptyP.style.color = "var(--ink-muted)";
      emptyP.textContent = STRINGS.results.noCandidates;
      section.appendChild(emptyP);
      els.resultsContainer.appendChild(section);
      continue;
    }

    const colHdr = document.createElement("div");
    colHdr.className = "ledger-col-headers";
    colHdr.setAttribute("aria-hidden", "true");
    colHdr.innerHTML = `
      <span>${STRINGS.results.colRepo}</span>
      <span>${STRINGS.results.colAssay}</span>
      <span>${STRINGS.results.colMode}</span>
      <span>${STRINGS.results.colLicense}</span>
      <span class="num-col">${STRINGS.results.colAdoption}</span>
      <span class="num-col">${STRINGS.results.colActivity}</span>
      <span class="num-col">${STRINGS.results.colActions}</span>
    `;
    section.appendChild(colHdr);

    for (const scored of targetRes.top_repos) {
      const slug = scored.repo.full_name;
      const slugKey = slug.toLowerCase();

      const entry = document.createElement("article");
      entry.className = "repo-entry";

      const row = document.createElement("div");
      row.className = "repo-row";

      // Cell 1: Intact Repo Slug + Description + Human Flag Badges
      const repoCell = document.createElement("div");
      const link = document.createElement("a");
      link.className = "repo-slug-link";
      link.href = scored.repo.html_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = slug; // NEVER truncated
      repoCell.appendChild(link);

      const cleanedDesc = cleanGithubShortcodes(scored.repo.description);
      if (cleanedDesc) {
        const desc = document.createElement("p");
        desc.className = "repo-desc";
        desc.textContent = cleanedDesc;
        repoCell.appendChild(desc);
      }

      if (scored.flags && scored.flags.length > 0) {
        const fWrap = document.createElement("div");
        fWrap.className = "flags-list";
        for (const fl of scored.flags) {
          const info = describeFlag(fl, flagDetails);
          const badge = document.createElement("span");
          badge.className = `flag-badge ${info.severity === "critical" ? "critical" : ""}`;
          badge.title = info.detail;
          const codeEl = document.createElement("span");
          codeEl.className = "flag-code";
          codeEl.textContent = `${info.code}:`;
          const txtEl = document.createElement("span");
          txtEl.textContent = info.label;
          badge.append(codeEl, txtEl);
          fWrap.appendChild(badge);
        }
        repoCell.appendChild(fWrap);
      } else {
        const cleanDiv = document.createElement("div");
        cleanDiv.className = "flag-clean";
        cleanDiv.textContent = STRINGS.results.noFlags;
        repoCell.appendChild(cleanDiv);
      }

      // Cell 2: Signature 35/30/20/15 Assay Bar
      const assayCell = createAssayBarDOM(scored.score);

      // Meta group (uses display: contents on desktop, 2-col labeled grid on mobile)
      const metaGroup = document.createElement("div");
      metaGroup.className = "repo-meta-group";

      // Cell 3: Integration Mode
      const modeCell = document.createElement("div");
      const modeLbl = document.createElement("span");
      modeLbl.className = "mobile-cell-label";
      modeLbl.textContent = STRINGS.results.colMode;
      const modePill = document.createElement("span");
      modePill.className = "mode-pill";
      modePill.textContent = STRINGS.modes[scored.integration_mode] || scored.integration_mode;
      modeCell.append(modeLbl, modePill);

      // Cell 4: Effective License (Ochre Amber focusable badge for non-standard / N/A)
      const licCell = document.createElement("div");
      const licLbl = document.createElement("span");
      licLbl.className = "mobile-cell-label";
      licLbl.textContent = STRINGS.results.colLicense;
      licCell.appendChild(licLbl);
      const rawLic = String(scored.effective_license || "N/A").trim();
      const licLow = rawLic.toLowerCase();
      if (licLow === "non-standard" || licLow === "noassertion" || licLow === "other") {
        const badge = document.createElement("span");
        badge.className = "license-warn-badge";
        badge.tabIndex = 0;
        badge.textContent = STRINGS.licenseSpecial.nonStandardLabel;
        badge.dataset.tip = STRINGS.licenseSpecial.nonStandardDetail;
        badge.setAttribute("aria-label", `${STRINGS.licenseSpecial.nonStandardLabel}. ${STRINGS.licenseSpecial.nonStandardDetail}`);
        licCell.appendChild(badge);
      } else if (!rawLic || licLow === "n/a") {
        const badge = document.createElement("span");
        badge.className = "license-warn-badge";
        badge.tabIndex = 0;
        badge.textContent = STRINGS.licenseSpecial.missingLabel;
        badge.dataset.tip = STRINGS.licenseSpecial.missingDetail;
        badge.setAttribute("aria-label", `${STRINGS.licenseSpecial.missingLabel}. ${STRINGS.licenseSpecial.missingDetail}`);
        licCell.appendChild(badge);
      } else {
        const licVal = document.createElement("span");
        licVal.className = "cell-mono";
        licVal.textContent = rawLic;
        licCell.appendChild(licVal);
      }

      // Cell 5: Daily Adoption (Stars + Downloads/Dependents)
      const adoptCell = document.createElement("div");
      adoptCell.className = "cell-mono num-col";
      const adoptLbl = document.createElement("span");
      adoptLbl.className = "mobile-cell-label";
      adoptLbl.textContent = STRINGS.results.colAdoption;
      const starsSpan = document.createElement("span");
      starsSpan.textContent = `${fmtCompactNumber(scored.repo.stars)} ★`;
      const dlSub = document.createElement("span");
      dlSub.className = "cell-sub";
      const pkg = scored.package || {};
      if (pkg.downloads_monthly !== null && pkg.downloads_monthly !== undefined) {
        dlSub.textContent = `${fmtCompactNumber(pkg.downloads_monthly)} desc./mes`;
      } else {
        dlSub.textContent = `${fmtCompactNumber(scored.repo.forks)} forks`;
      }
      adoptCell.append(adoptLbl, starsSpan, dlSub);

      // Cell 6: Freshness / Last Push
      const actCell = document.createElement("div");
      actCell.className = "cell-mono num-col";
      const actLbl = document.createElement("span");
      actLbl.className = "mobile-cell-label";
      actLbl.textContent = STRINGS.results.colActivity;
      const actVal = document.createElement("span");
      actVal.textContent = fmtRelativeAge(scored.repo.pushed_at);
      actCell.append(actLbl, actVal);

      metaGroup.append(modeCell, licCell, adoptCell, actCell);

      // Cell 7: Actions (Compare checkbox, Shortlist, Breakdown toggle)
      const actionsCell = document.createElement("div");
      actionsCell.className = "row-actions";

      const cmpLabel = document.createElement("label");
      cmpLabel.className = "compare-toggle";
      const cmpCheck = document.createElement("input");
      cmpCheck.type = "checkbox";
      cmpCheck.checked = state.compareMap.has(slugKey);
      cmpCheck.addEventListener("change", () => {
        if (cmpCheck.checked) {
          if (state.compareMap.size >= 3) {
            cmpCheck.checked = false;
            setBanner(STRINGS.results.compareLimitMsg, "neutral");
            return;
          }
          state.compareMap.set(slugKey, scored);
        } else {
          state.compareMap.delete(slugKey);
        }
        updateCountsUI();
      });
      const cmpSpan = document.createElement("span");
      cmpSpan.textContent = STRINGS.results.compareCheck;
      cmpLabel.append(cmpCheck, cmpSpan);

      const slBtn = document.createElement("button");
      slBtn.type = "button";
      slBtn.className = "btn btn-compact";
      slBtn.textContent = state.shortlistSet.has(slugKey)
        ? STRINGS.results.shortlistSaved
        : STRINGS.results.shortlistAdd;
      slBtn.addEventListener("click", () => toggleShortlistRepo(scored, slBtn));

      const expBtn = document.createElement("button");
      expBtn.type = "button";
      expBtn.className = "btn btn-compact";
      const initiallyOpen = state.expandedSlugs.has(`${targetRes.target_name}::${slugKey}`);
      expBtn.setAttribute("aria-expanded", initiallyOpen ? "true" : "false");
      expBtn.textContent = initiallyOpen ? STRINGS.results.collapseBtn : STRINGS.results.expandBtn;

      let breakdownEl = null;
      if (initiallyOpen) {
        breakdownEl = buildBreakdownDOM(scored, flagDetails);
      }

      expBtn.addEventListener("click", () => {
        const compositeKey = `${targetRes.target_name}::${slugKey}`;
        const isOpen = expBtn.getAttribute("aria-expanded") === "true";
        if (isOpen) {
          state.expandedSlugs.delete(compositeKey);
          expBtn.setAttribute("aria-expanded", "false");
          expBtn.textContent = STRINGS.results.expandBtn;
          if (breakdownEl) {
            breakdownEl.remove();
            breakdownEl = null;
          }
        } else {
          state.expandedSlugs.add(compositeKey);
          expBtn.setAttribute("aria-expanded", "true");
          expBtn.textContent = STRINGS.results.collapseBtn;
          breakdownEl = buildBreakdownDOM(scored, flagDetails);
          entry.appendChild(breakdownEl);
        }
      });

      actionsCell.append(cmpLabel, slBtn, expBtn);
      row.append(repoCell, assayCell, metaGroup, actionsCell);
      entry.appendChild(row);
      if (breakdownEl) entry.appendChild(breakdownEl);
      section.appendChild(entry);
    }

    els.resultsContainer.appendChild(section);
  }
}

function switchView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".rail-link").forEach((btn) => {
    if (btn.dataset.view === viewName) {
      btn.setAttribute("aria-current", "page");
    } else {
      btn.removeAttribute("aria-current");
    }
  });

  if (viewName === "workbench") {
    els.viewHeading.textContent = STRINGS.workbench.heading;
    els.viewWorkbench.hidden = false;
    els.viewSecondary.hidden = true;
    return;
  }

  els.viewWorkbench.hidden = true;
  els.viewSecondary.hidden = false;

  const titles = {
    compare: STRINGS.nav.compare,
    history: STRINGS.nav.history,
    shortlist: STRINGS.nav.shortlist,
    export: STRINGS.nav.exportBtn,
    settings: STRINGS.nav.settingsBtn,
  };
  const descriptions = {
    compare: STRINGS.placeholders.comparePending,
    history: STRINGS.placeholders.historyPending,
    shortlist: STRINGS.placeholders.shortlistPending,
    export: STRINGS.placeholders.exportPending,
    settings: STRINGS.placeholders.settingsPending,
  };

  els.viewHeading.textContent = titles[viewName] || STRINGS.placeholders.level2PendingTitle;
  els.viewSecondary.innerHTML = "";
  const sheet = document.createElement("div");
  sheet.className = "placeholder-sheet";
  const h2 = document.createElement("h2");
  h2.textContent = titles[viewName] || STRINGS.placeholders.level2PendingTitle;
  const p = document.createElement("p");
  p.textContent = descriptions[viewName] || "";
  const backBtn = document.createElement("button");
  backBtn.type = "button";
  backBtn.className = "btn btn-primary";
  backBtn.textContent = STRINGS.placeholders.backToWorkbench;
  backBtn.addEventListener("click", () => switchView("workbench"));
  sheet.append(h2, p, backBtn);
  els.viewSecondary.appendChild(sheet);
}

async function initApp() {
  renderStaticCopy();
  renderTargetRows();

  els.stackSelect.addEventListener("change", updateStackNotice);
  els.addTargetBtn.addEventListener("click", () => {
    syncTargetsFromDOM();
    if (state.targets.length < 5) {
      state.targets.push({ name: "", queries: "" });
      renderTargetRows();
    }
  });
  els.clearFormBtn.addEventListener("click", () => {
    state.targets = [{ name: "", queries: "" }];
    renderTargetRows();
    setBanner("");
  });

  els.auditForm.addEventListener("submit", handleRunAudit);
  els.cancelAuditBtn.addEventListener("click", handleCancelAudit);
  els.stripCancelBtn.addEventListener("click", handleCancelAudit);

  document.querySelectorAll(".rail-link").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  els.topExportBtn.addEventListener("click", () => switchView("export"));
  els.topSettingsBtn.addEventListener("click", () => switchView("settings"));

  try {
    const [meta, hist, sl] = await Promise.all([
      apiFetch("/api/meta"),
      apiFetch("/api/history"),
      apiFetch("/api/shortlist"),
    ]);
    populateMetaControls(meta);
    state.historyCount = (hist.items || []).length;
    state.shortlistSet = new Set(
      (sl.items || []).map((item) => String(item.full_name || "").toLowerCase())
    );
    updateCountsUI();

    if (meta.active_job && meta.active_job.job_id) {
      state.activeJobId = meta.active_job.job_id;
      setRunningUI(true);
      subscribeToAuditEvents(meta.active_job.job_id);
    }
  } catch (err) {
    setBanner(err.message || STRINGS.errors.networkFailure, "error");
  }
}

initApp();

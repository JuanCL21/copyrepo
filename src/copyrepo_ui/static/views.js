/**
 * CopyRepo UI v1 — Step 4/5: Level 2 Views & Overlays
 * - Compare Matrix (2-3 repositories side by side)
 * - History Explorer (up to 50 persisted audits)
 * - Shortlist with persistent engineering decision notes
 * - Export Sheet (prompt, compact, human, json with /1800 budget meter)
 * - Command Palette (Ctrl+K / Cmd+K with keyboard navigation & focus restore)
 */

import { STRINGS, describeFlag } from "/strings.es.js";
import {
  cleanGithubShortcodes,
  createAssayBarDOM,
  createLicenseValueDOM,
  fmtCompactNumber,
  fmtRelativeAge,
} from "/assay.js";

function fmtDateTime(isoStr) {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return isoStr;
  return dt.toLocaleString("es-ES", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function renderFlagsBlock(flags, serverDetails = {}) {
  if (!flags || flags.length === 0) {
    const clean = document.createElement("span");
    clean.className = "flag-clean";
    clean.textContent = STRINGS.results.noFlags;
    return clean;
  }
  const wrap = document.createElement("div");
  wrap.className = "flags-list";
  wrap.style.marginTop = "0";
  for (const fl of flags) {
    const info = describeFlag(fl, serverDetails);
    const badge = document.createElement("span");
    badge.className = `flag-badge ${info.severity === "critical" ? "critical" : ""}`;
    badge.title = info.detail;
    const codeEl = document.createElement("span");
    codeEl.className = "flag-code";
    codeEl.textContent = `${info.code}:`;
    const txtEl = document.createElement("span");
    txtEl.textContent = info.label;
    badge.append(codeEl, txtEl);
    wrap.appendChild(badge);
  }
  return wrap;
}

/* ── 1. Compare Matrix (2-3 repositories side by side) ───────────────────── */

export function renderCompareView(container, ctx) {
  container.innerHTML = "";
  const repos = Array.from(ctx.state.compareMap.values());

  const introBar = document.createElement("div");
  introBar.className = "subview-toolbar";

  const lead = document.createElement("p");
  lead.className = "subview-lead";
  lead.textContent = `${STRINGS.compare.lead} (${repos.length} ${STRINGS.compare.selectedCount}).`;
  introBar.appendChild(lead);

  const actions = document.createElement("div");
  actions.className = "subview-toolbar-actions";
  if (repos.length > 0) {
    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "btn btn-compact";
    clearBtn.textContent = STRINGS.compare.clearBtn;
    clearBtn.addEventListener("click", () => {
      ctx.state.compareMap.clear();
      ctx.updateCountsUI();
      renderCompareView(container, ctx);
    });
    actions.appendChild(clearBtn);
  }
  const backBtn = document.createElement("button");
  backBtn.type = "button";
  backBtn.className = "btn btn-compact";
  backBtn.textContent = STRINGS.placeholders.backToWorkbench;
  backBtn.addEventListener("click", () => ctx.switchView("workbench"));
  actions.appendChild(backBtn);
  introBar.appendChild(actions);
  container.appendChild(introBar);

  if (repos.length === 0) {
    const empty = document.createElement("div");
    empty.className = "placeholder-sheet";
    const h3 = document.createElement("h2");
    h3.textContent = STRINGS.compare.emptyTitle;
    const p = document.createElement("p");
    p.textContent = STRINGS.compare.emptyBody;
    const goBtn = document.createElement("button");
    goBtn.type = "button";
    goBtn.className = "btn btn-primary";
    goBtn.textContent = STRINGS.placeholders.backToWorkbench;
    goBtn.addEventListener("click", () => ctx.switchView("workbench"));
    empty.append(h3, p, goBtn);
    container.appendChild(empty);
    return;
  }

  if (repos.length === 1) {
    const notice = document.createElement("div");
    notice.className = "alert-banner neutral";
    notice.style.marginTop = "0";
    notice.style.marginBottom = "14px";
    notice.textContent = STRINGS.compare.needMoreNotice;
    container.appendChild(notice);
  }

  const maxTotal = Math.max(...repos.map((r) => Number(r.score.total) || 0));
  const maxMaint = Math.max(...repos.map((r) => Number(r.score.maintenance) || 0));
  const maxAdopt = Math.max(...repos.map((r) => Number(r.score.adoption) || 0));
  const maxFit = Math.max(...repos.map((r) => Number(r.score.integration_fit) || 0));
  const maxLegal = Math.max(...repos.map((r) => Number(r.score.legal_security) || 0));

  const scrollWrap = document.createElement("div");
  scrollWrap.className = "compare-scroll-wrap";

  const table = document.createElement("table");
  table.className = "compare-table";

  const thead = document.createElement("thead");
  const headTr = document.createElement("tr");
  const dimTh = document.createElement("th");
  dimTh.scope = "col";
  dimTh.className = "compare-dim-col";
  dimTh.textContent = STRINGS.compare.colDimension;
  headTr.appendChild(dimTh);

  for (const scored of repos) {
    const slug = scored.repo.full_name;
    const slugKey = slug.toLowerCase();
    const th = document.createElement("th");
    th.scope = "col";
    th.className = "compare-repo-col";

    const topLine = document.createElement("div");
    topLine.className = "compare-repo-head";

    const link = document.createElement("a");
    link.className = "repo-slug-link";
    link.href = scored.repo.html_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = slug; // NEVER truncated
    topLine.appendChild(link);

    if (repos.length >= 2 && Number(scored.score.total) === maxTotal) {
      const winBadge = document.createElement("span");
      winBadge.className = "winner-pill";
      winBadge.textContent = STRINGS.compare.bestBadge;
      topLine.appendChild(winBadge);
    }

    const originDiv = document.createElement("div");
    originDiv.className = "compare-origin";
    originDiv.textContent = `${STRINGS.compare.originTarget} ${scored.target_name}`;

    const btnRow = document.createElement("div");
    btnRow.className = "compare-head-actions";

    const slBtn = document.createElement("button");
    slBtn.type = "button";
    slBtn.className = "btn btn-compact";
    slBtn.textContent = ctx.state.shortlistSet.has(slugKey)
      ? STRINGS.results.shortlistSaved
      : STRINGS.results.shortlistAdd;
    slBtn.addEventListener("click", async () => {
      await ctx.toggleShortlistRepo(scored, slBtn);
    });

    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "btn btn-compact";
    rmBtn.textContent = STRINGS.compare.removeColBtn;
    rmBtn.setAttribute("aria-label", `${STRINGS.compare.removeColBtn} ${slug}`);
    rmBtn.addEventListener("click", () => {
      ctx.state.compareMap.delete(slugKey);
      ctx.updateCountsUI();
      renderCompareView(container, ctx);
    });

    btnRow.append(slBtn, rmBtn);
    th.append(topLine, originDiv, btnRow);
    headTr.appendChild(th);
  }
  thead.appendChild(headTr);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");

  function addRow(label, renderCellFn) {
    const tr = document.createElement("tr");
    const th = document.createElement("th");
    th.scope = "row";
    th.className = "compare-dim-col";
    th.textContent = label;
    tr.appendChild(th);
    for (const scored of repos) {
      const td = document.createElement("td");
      const content = renderCellFn(scored);
      if (typeof content === "string") {
        td.textContent = content;
      } else if (content instanceof Node) {
        td.appendChild(content);
      }
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }

  addRow(STRINGS.compare.rowAssay, (scored) => createAssayBarDOM(scored.score));

  function numericScoreCell(val, maxCap, bestVal) {
    const span = document.createElement("span");
    span.className = "cell-mono";
    if (repos.length >= 2 && val === bestVal && val > 0) {
      span.classList.add("compare-best-num");
    }
    span.textContent = `${val.toFixed(1)} / ${maxCap}`;
    return span;
  }

  addRow(STRINGS.compare.rowMaint, (s) =>
    numericScoreCell(s.score.maintenance, 35, maxMaint)
  );
  addRow(STRINGS.compare.rowAdopt, (s) =>
    numericScoreCell(s.score.adoption, 30, maxAdopt)
  );
  addRow(STRINGS.compare.rowFit, (s) =>
    numericScoreCell(s.score.integration_fit, 20, maxFit)
  );
  addRow(STRINGS.compare.rowLegal, (s) =>
    numericScoreCell(s.score.legal_security, 15, maxLegal)
  );

  const flagDetails = ctx.state.currentAuditData?.flag_details || {};
  addRow(STRINGS.compare.rowFlags, (s) => renderFlagsBlock(s.flags, flagDetails));

  addRow(STRINGS.compare.rowMode, (s) => {
    const pill = document.createElement("span");
    pill.className = "mode-pill";
    pill.textContent = STRINGS.modes[s.integration_mode] || s.integration_mode;
    return pill;
  });

  addRow(STRINGS.compare.rowLicense, (s) =>
    createLicenseValueDOM(s.effective_license)
  );

  addRow(STRINGS.compare.rowGithub, (s) => {
    const span = document.createElement("span");
    span.className = "cell-mono";
    span.textContent = `${fmtCompactNumber(s.repo.stars)} ★ / ${fmtCompactNumber(s.repo.forks)} forks / ${fmtCompactNumber(s.repo.open_issues)} issues`;
    return span;
  });

  addRow(STRINGS.compare.rowRegistry, (s) => {
    const p = s.package || {};
    if (p.downloads_monthly === null || p.downloads_monthly === undefined) {
      const muted = document.createElement("span");
      muted.className = "flag-clean";
      muted.textContent = STRINGS.compare.noRegistry;
      return muted;
    }
    const span = document.createElement("span");
    span.className = "cell-mono";
    const depText =
      p.dependent_repos_count !== null && p.dependent_repos_count !== undefined
        ? `, ${fmtCompactNumber(p.dependent_repos_count)} dep.`
        : "";
    span.textContent = `${fmtCompactNumber(p.downloads_monthly)} desc./mes${depText}`;
    return span;
  });

  addRow(STRINGS.compare.rowFreshness, (s) => {
    const p = s.package || {};
    const span = document.createElement("span");
    span.className = "cell-mono";
    span.textContent = `Push: ${fmtRelativeAge(s.repo.pushed_at)} / Release: ${fmtRelativeAge(p.latest_release_at)}`;
    return span;
  });

  addRow(STRINGS.compare.rowSecurity, (s) => {
    const sec = s.security || {};
    const sc =
      sec.scorecard_score !== null && sec.scorecard_score !== undefined
        ? `${Number(sec.scorecard_score).toFixed(1)}/10`
        : STRINGS.breakdown.na;
    const osv =
      sec.osv_total_count !== null && sec.osv_total_count !== undefined
        ? String(sec.osv_total_count)
        : STRINGS.breakdown.na;
    const span = document.createElement("span");
    span.className = "cell-mono";
    span.textContent = `Scorecard: ${sc} / OSV: ${osv}`;
    return span;
  });

  addRow(STRINGS.compare.rowHygiene, (s) => {
    const h = s.repo.hygiene || {};
    const items = [];
    if (h.has_package_manifest) items.push("Manifiesto");
    if (h.has_ci) items.push("CI");
    if (h.has_dockerfile) items.push("Dockerfile");
    if (h.has_compose) items.push("Compose");
    if (h.has_license_file) items.push("LICENSE");
    if (h.has_cli_markers) items.push("CLI");
    return items.length ? items.join(", ") : STRINGS.compare.noHygiene;
  });

  addRow(STRINGS.compare.rowCommunity, (s) => {
    if (s.repo.contributors_count !== undefined && s.repo.contributors_count !== null) {
      return `${s.repo.contributors_count} contribuidores`;
    }
    const muted = document.createElement("span");
    muted.className = "flag-clean";
    muted.textContent = STRINGS.compare.communityPending;
    return muted;
  });

  table.appendChild(tbody);
  scrollWrap.appendChild(table);
  container.appendChild(scrollWrap);
}

/* ── 2. History View (max 50 entries in ui_workspace.json) ───────────────── */

export async function renderHistoryView(container, ctx) {
  container.innerHTML = "";

  const introBar = document.createElement("div");
  introBar.className = "subview-toolbar";
  const lead = document.createElement("p");
  lead.className = "subview-lead";
  lead.textContent = STRINGS.history.lead;
  const backBtn = document.createElement("button");
  backBtn.type = "button";
  backBtn.className = "btn btn-compact";
  backBtn.textContent = STRINGS.placeholders.backToWorkbench;
  backBtn.addEventListener("click", () => ctx.switchView("workbench"));
  introBar.append(lead, backBtn);
  container.appendChild(introBar);

  let items = [];
  try {
    const res = await ctx.apiFetch("/api/history");
    items = res.items || [];
    ctx.state.historyCount = items.length;
    ctx.updateCountsUI();
  } catch (err) {
    ctx.setBanner(err.message, "error");
    return;
  }

  if (items.length === 0) {
    const empty = document.createElement("div");
    empty.className = "placeholder-sheet";
    const h3 = document.createElement("h2");
    h3.textContent = STRINGS.history.emptyTitle;
    const p = document.createElement("p");
    p.textContent = STRINGS.history.emptyBody;
    const goBtn = document.createElement("button");
    goBtn.type = "button";
    goBtn.className = "btn btn-primary";
    goBtn.textContent = STRINGS.placeholders.backToWorkbench;
    goBtn.addEventListener("click", () => ctx.switchView("workbench"));
    empty.append(h3, p, goBtn);
    container.appendChild(empty);
    return;
  }

  const list = document.createElement("div");
  list.className = "ledger-card-list";

  for (const entry of items) {
    const card = document.createElement("article");
    card.className = "history-card";

    const mainCol = document.createElement("div");
    mainCol.className = "history-main";

    const metaTop = document.createElement("div");
    metaTop.className = "history-meta-top";

    const dateEl = document.createElement("span");
    dateEl.className = "cell-mono";
    dateEl.textContent = fmtDateTime(entry.created_at);

    const stackPill = document.createElement("span");
    stackPill.className = "mode-pill";
    stackPill.textContent = entry.stack || STRINGS.history.anyStack;

    const countSpan = document.createElement("span");
    countSpan.className = "target-ledger-meta";
    countSpan.textContent = `${entry.total_repos} ${STRINGS.history.reposReturned}`;

    metaTop.append(dateEl, stackPill, countSpan);

    const targetsList = document.createElement("div");
    targetsList.className = "history-targets";
    for (const t of entry.targets_summary || []) {
      const line = document.createElement("div");
      line.className = "history-target-line";
      const tName = document.createElement("strong");
      tName.className = "cell-mono";
      tName.textContent = `${t.name}: `;
      const tQueries = document.createElement("span");
      tQueries.textContent = (t.queries || []).join(", ");
      line.append(tName, tQueries);
      targetsList.appendChild(line);
    }

    mainCol.append(metaTop, targetsList);

    const actionsCol = document.createElement("div");
    actionsCol.className = "history-actions";

    const openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "btn btn-primary btn-compact";
    openBtn.textContent = STRINGS.history.openBtn;
    openBtn.addEventListener("click", async () => {
      try {
        const detail = await ctx.apiFetch(`/api/history/${encodeURIComponent(entry.id)}`);
        ctx.loadSavedAuditIntoWorkbench(detail.data);
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });

    const fillBtn = document.createElement("button");
    fillBtn.type = "button";
    fillBtn.className = "btn btn-compact";
    fillBtn.textContent = STRINGS.history.fillFormBtn;
    fillBtn.addEventListener("click", () => {
      ctx.populateFormFromSummary(entry.targets_summary || [], entry.stack);
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "btn btn-compact";
    delBtn.textContent = STRINGS.history.deleteBtn;
    delBtn.addEventListener("click", async () => {
      try {
        await ctx.apiFetch(`/api/history/${encodeURIComponent(entry.id)}`, {
          method: "DELETE",
        });
        await renderHistoryView(container, ctx);
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });

    actionsCol.append(openBtn, fillBtn, delBtn);
    card.append(mainCol, actionsCol);
    list.appendChild(card);
  }

  container.appendChild(list);
}

/* ── 3. Shortlist View (with persistent technical decision notes) ────────── */

export async function renderShortlistView(container, ctx) {
  container.innerHTML = "";

  const introBar = document.createElement("div");
  introBar.className = "subview-toolbar";
  const lead = document.createElement("p");
  lead.className = "subview-lead";
  lead.textContent = STRINGS.shortlist.lead;
  const backBtn = document.createElement("button");
  backBtn.type = "button";
  backBtn.className = "btn btn-compact";
  backBtn.textContent = STRINGS.placeholders.backToWorkbench;
  backBtn.addEventListener("click", () => ctx.switchView("workbench"));
  introBar.append(lead, backBtn);
  container.appendChild(introBar);

  let items = [];
  try {
    const res = await ctx.apiFetch("/api/shortlist");
    items = res.items || [];
    ctx.state.shortlistSet = new Set(
      items.map((it) => String(it.full_name || "").toLowerCase())
    );
    ctx.updateCountsUI();
  } catch (err) {
    ctx.setBanner(err.message, "error");
    return;
  }

  if (items.length === 0) {
    const empty = document.createElement("div");
    empty.className = "placeholder-sheet";
    const h3 = document.createElement("h2");
    h3.textContent = STRINGS.shortlist.emptyTitle;
    const p = document.createElement("p");
    p.textContent = STRINGS.shortlist.emptyBody;
    const goBtn = document.createElement("button");
    goBtn.type = "button";
    goBtn.className = "btn btn-primary";
    goBtn.textContent = STRINGS.placeholders.backToWorkbench;
    goBtn.addEventListener("click", () => ctx.switchView("workbench"));
    empty.append(h3, p, goBtn);
    container.appendChild(empty);
    return;
  }

  const list = document.createElement("div");
  list.className = "ledger-card-list";

  for (const record of items) {
    const scored = record.scored_repo;
    const slug = scored.repo.full_name;
    const slugKey = slug.toLowerCase();

    const card = document.createElement("article");
    card.className = "shortlist-card";

    const topGrid = document.createElement("div");
    topGrid.className = "shortlist-top-grid";

    // Left: Repo slug + target + description + flags
    const infoCol = document.createElement("div");
    const link = document.createElement("a");
    link.className = "repo-slug-link";
    link.href = scored.repo.html_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = slug; // NEVER truncated
    infoCol.appendChild(link);

    const metaRow = document.createElement("div");
    metaRow.className = "shortlist-meta-row";
    const targetSpan = document.createElement("span");
    targetSpan.className = "mode-pill";
    targetSpan.textContent = `${STRINGS.shortlist.originTarget} ${record.target_name}`;
    const modePill = document.createElement("span");
    modePill.className = "mode-pill";
    modePill.textContent = STRINGS.modes[scored.integration_mode] || scored.integration_mode;
    const licNode = createLicenseValueDOM(scored.effective_license);
    metaRow.append(targetSpan, modePill, licNode);
    infoCol.appendChild(metaRow);

    const cleanedDesc = cleanGithubShortcodes(scored.repo.description);
    if (cleanedDesc) {
      const descP = document.createElement("p");
      descP.className = "repo-desc";
      descP.textContent = cleanedDesc;
      infoCol.appendChild(descP);
    }
    const flagsNode = renderFlagsBlock(scored.flags);
    flagsNode.style.marginTop = "6px";
    infoCol.appendChild(flagsNode);

    // Middle: Assay Bar
    const assayCol = createAssayBarDOM(scored.score);

    // Right: Compare toggle & Remove
    const actionsCol = document.createElement("div");
    actionsCol.className = "row-actions";

    const cmpLabel = document.createElement("label");
    cmpLabel.className = "compare-toggle";
    const cmpCheck = document.createElement("input");
    cmpCheck.type = "checkbox";
    cmpCheck.checked = ctx.state.compareMap.has(slugKey);
    cmpCheck.addEventListener("change", () => {
      if (cmpCheck.checked) {
        if (ctx.state.compareMap.size >= 3) {
          cmpCheck.checked = false;
          ctx.setBanner(STRINGS.results.compareLimitMsg, "neutral");
          return;
        }
        ctx.state.compareMap.set(slugKey, scored);
      } else {
        ctx.state.compareMap.delete(slugKey);
      }
      ctx.updateCountsUI();
    });
    const cmpTxt = document.createElement("span");
    cmpTxt.textContent = STRINGS.results.compareCheck;
    cmpLabel.append(cmpCheck, cmpTxt);

    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "btn btn-compact";
    rmBtn.textContent = STRINGS.shortlist.removeBtn;
    rmBtn.addEventListener("click", async () => {
      try {
        await ctx.apiFetch(`/api/shortlist?repo=${encodeURIComponent(slug)}`, {
          method: "DELETE",
        });
        await renderShortlistView(container, ctx);
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });

    actionsCol.append(cmpLabel, rmBtn);
    topGrid.append(infoCol, assayCol, actionsCol);

    // Engineering Note Editor
    const noteBox = document.createElement("div");
    noteBox.className = "shortlist-note-box";
    const noteId = `shortlist-note-${slugKey.replace(/[^a-z0-9_-]/g, "-")}`;
    const noteLbl = document.createElement("label");
    noteLbl.className = "field-label";
    noteLbl.htmlFor = noteId;
    noteLbl.textContent = STRINGS.shortlist.noteLabel;

    const noteInput = document.createElement("textarea");
    noteInput.id = noteId;
    noteInput.className = "text-input shortlist-textarea";
    noteInput.rows = 2;
    noteInput.maxLength = 500;
    noteInput.placeholder = STRINGS.shortlist.notePlaceholder;
    noteInput.value = record.note || "";

    const noteFooter = document.createElement("div");
    noteFooter.className = "shortlist-note-footer";

    const saveStatus = document.createElement("span");
    saveStatus.className = "inline-status";
    saveStatus.setAttribute("aria-live", "polite");

    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "btn btn-primary btn-compact";
    saveBtn.textContent = STRINGS.shortlist.saveNoteBtn;
    saveBtn.addEventListener("click", async () => {
      try {
        await ctx.apiFetch("/api/shortlist", {
          method: "POST",
          body: JSON.stringify({
            scored_repo: scored,
            note: noteInput.value,
          }),
        });
        saveStatus.textContent = STRINGS.shortlist.noteSavedMsg;
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });

    noteFooter.append(saveStatus, saveBtn);
    noteBox.append(noteLbl, noteInput, noteFooter);

    card.append(topGrid, noteBox);
    list.appendChild(card);
  }

  container.appendChild(list);
}

/* ── 4. Export Sheet Controller (4 official formats + /1800 budget meter) ─ */

export function createExportSheetController(ctx) {
  const backdrop = document.getElementById("export-sheet-backdrop");
  const closeBtn = document.getElementById("export-close-btn");
  const tabsWrap = document.getElementById("export-tabs");
  const meterText = document.getElementById("export-char-meter");
  const meterFill = document.getElementById("export-meter-fill");
  const meterBarWrap = document.getElementById("export-meter-bar");
  const previewEl = document.getElementById("export-code-preview");
  const copyBtn = document.getElementById("export-copy-btn");
  const copyStatus = document.getElementById("export-copy-status");
  const downloadBtn = document.getElementById("export-download-btn");

  let activeFormat = "prompt";
  let lastTriggerEl = null;

  const FORMATS = [
    { id: "prompt", label: STRINGS.exportSheet.tabPrompt, ext: "md", capped: true },
    { id: "compact", label: STRINGS.exportSheet.tabCompact, ext: "md", capped: true },
    { id: "human", label: STRINGS.exportSheet.tabHuman, ext: "md", capped: false },
    { id: "json", label: STRINGS.exportSheet.tabJson, ext: "json", capped: false },
  ];

  function renderTabs() {
    tabsWrap.innerHTML = "";
    for (const fmt of FORMATS) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.role = "tab";
      btn.className = "export-tab";
      const selected = fmt.id === activeFormat;
      btn.setAttribute("aria-selected", selected ? "true" : "false");
      btn.textContent = fmt.label;
      btn.addEventListener("click", () => {
        activeFormat = fmt.id;
        copyStatus.textContent = "";
        renderTabs();
        renderContent();
      });
      tabsWrap.appendChild(btn);
    }
  }

  function currentTextAndBudget() {
    const exp = ctx.state.currentAuditData?.exports;
    if (!exp) {
      return { text: STRINGS.exportSheet.noResultMsg, chars: 0, cap: 1800, hasData: false };
    }
    const cap = exp.compact_max_chars || 1800;
    const text = String(exp[activeFormat] || "");
    return { text, chars: text.length, cap, hasData: true };
  }

  function renderContent() {
    const { text, chars, cap, hasData } = currentTextAndBudget();
    const fmtMeta = FORMATS.find((f) => f.id === activeFormat) || FORMATS[0];
    previewEl.value = text;
    copyBtn.disabled = !hasData;
    downloadBtn.disabled = !hasData;

    if (!hasData) {
      meterText.textContent = `0 / ${cap} ${STRINGS.exportSheet.charsUnit}`;
      meterBarWrap.hidden = true;
      return;
    }

    if (fmtMeta.capped) {
      meterText.textContent = `${STRINGS.exportSheet.budgetLabel} ${chars} / ${cap} ${STRINGS.exportSheet.charsUnit}`;
      meterBarWrap.hidden = false;
      const pct = Math.min(100, (chars / cap) * 100);
      meterFill.style.width = `${pct.toFixed(1)}%`;
    } else {
      meterText.textContent = `${chars} ${STRINGS.exportSheet.charsUnit}`;
      meterBarWrap.hidden = true;
    }
  }

  function open(initialFormat = "prompt", triggerEl = null) {
    lastTriggerEl = triggerEl || document.activeElement;
    activeFormat = initialFormat;
    copyStatus.textContent = "";
    renderTabs();
    renderContent();
    backdrop.hidden = false;
    const selectedTab = tabsWrap.querySelector('[aria-selected="true"]');
    if (selectedTab) selectedTab.focus();
  }

  function close() {
    if (backdrop.hidden) return;
    backdrop.hidden = true;
    if (lastTriggerEl && typeof lastTriggerEl.focus === "function") {
      lastTriggerEl.focus();
    }
  }

  closeBtn.addEventListener("click", close);
  backdrop.addEventListener("click", (ev) => {
    if (ev.target === backdrop) close();
  });

  copyBtn.addEventListener("click", async () => {
    const { text, hasData } = currentTextAndBudget();
    if (!hasData) return;
    try {
      await navigator.clipboard.writeText(text);
      copyStatus.textContent = STRINGS.exportSheet.copiedMsg;
    } catch {
      previewEl.select();
      document.execCommand("copy");
      copyStatus.textContent = STRINGS.exportSheet.copiedMsg;
    }
  });

  downloadBtn.addEventListener("click", () => {
    const { text, hasData } = currentTextAndBudget();
    if (!hasData) return;
    const fmtMeta = FORMATS.find((f) => f.id === activeFormat) || FORMATS[0];
    const mime = fmtMeta.ext === "json" ? "application/json" : "text/markdown";
    const blob = new Blob([text + "\n"], { type: `${mime};charset=utf-8` });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `copyrepo-${activeFormat}.${fmtMeta.ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  });

  return { open, close, isOpen: () => !backdrop.hidden };
}

/* ── 5. Command Palette Controller (Ctrl+K / Cmd+K) ─────────────────────── */

export function createCommandPaletteController(ctx, exportController) {
  const backdrop = document.getElementById("cmd-palette-backdrop");
  const inputEl = document.getElementById("cmd-palette-input");
  const listEl = document.getElementById("cmd-palette-list");

  let activeIndex = 0;
  let filteredCommands = [];
  let lastTriggerEl = null;

  function buildCommands() {
    const hasAudit = Boolean(ctx.state.currentAuditData);
    const cmds = [
      {
        id: "go-workbench",
        label: STRINGS.palette.cmdWorkbench,
        category: STRINGS.palette.catView,
        enabled: true,
        run: () => ctx.switchView("workbench"),
      },
      {
        id: "go-compare",
        label: `${STRINGS.palette.cmdCompare} (${ctx.state.compareMap.size})`,
        category: STRINGS.palette.catView,
        enabled: true,
        run: () => ctx.switchView("compare"),
      },
      {
        id: "go-history",
        label: `${STRINGS.palette.cmdHistory} (${ctx.state.historyCount})`,
        category: STRINGS.palette.catView,
        enabled: true,
        run: () => ctx.switchView("history"),
      },
      {
        id: "go-shortlist",
        label: `${STRINGS.palette.cmdShortlist} (${ctx.state.shortlistSet.size})`,
        category: STRINGS.palette.catView,
        enabled: true,
        run: () => ctx.switchView("shortlist"),
      },
      {
        id: "exp-prompt",
        label: STRINGS.palette.cmdExportPrompt,
        category: STRINGS.palette.catExport,
        enabled: hasAudit,
        run: () => exportController.open("prompt"),
      },
      {
        id: "exp-compact",
        label: STRINGS.palette.cmdExportCompact,
        category: STRINGS.palette.catExport,
        enabled: hasAudit,
        run: () => exportController.open("compact"),
      },
      {
        id: "exp-human",
        label: STRINGS.palette.cmdExportHuman,
        category: STRINGS.palette.catExport,
        enabled: hasAudit,
        run: () => exportController.open("human"),
      },
      {
        id: "exp-json",
        label: STRINGS.palette.cmdExportJson,
        category: STRINGS.palette.catExport,
        enabled: hasAudit,
        run: () => exportController.open("json"),
      },
      {
        id: "go-settings",
        label: STRINGS.palette.cmdSettings,
        category: STRINGS.palette.catSystem,
        enabled: true,
        run: () => ctx.switchView("settings"),
      },
    ];

    for (const ex of STRINGS.examples) {
      cmds.push({
        id: `ex-${ex.id}`,
        label: `${STRINGS.palette.cmdExamplePrefix} ${ex.label}`,
        category: STRINGS.palette.catExample,
        enabled: true,
        run: () => {
          ctx.switchView("workbench");
          ctx.applyExampleToForm(ex);
        },
      });
    }
    return cmds.filter((c) => c.enabled);
  }

  function renderList() {
    const query = (inputEl.value || "").trim().toLowerCase();
    const all = buildCommands();
    filteredCommands = query
      ? all.filter(
          (c) =>
            c.label.toLowerCase().includes(query) ||
            c.category.toLowerCase().includes(query)
        )
      : all;

    if (activeIndex >= filteredCommands.length) {
      activeIndex = 0;
    }

    listEl.innerHTML = "";
    if (filteredCommands.length === 0) {
      inputEl.removeAttribute("aria-activedescendant");
      const emptyLi = document.createElement("li");
      emptyLi.className = "cmd-empty";
      emptyLi.textContent = STRINGS.palette.empty;
      listEl.appendChild(emptyLi);
      return;
    }

    filteredCommands.forEach((cmd, idx) => {
      const li = document.createElement("li");
      li.id = `cmd-opt-${idx}`;
      li.role = "option";
      li.className = "cmd-option";
      li.setAttribute("aria-selected", idx === activeIndex ? "true" : "false");

      const lbl = document.createElement("span");
      lbl.textContent = cmd.label;
      const cat = document.createElement("span");
      cat.className = "cmd-category";
      cat.textContent = cmd.category;
      li.append(lbl, cat);

      li.addEventListener("mouseenter", () => {
        activeIndex = idx;
        updateHighlightOnly();
      });
      li.addEventListener("click", () => {
        executeCommand(cmd);
      });
      listEl.appendChild(li);
    });
    inputEl.setAttribute("aria-activedescendant", `cmd-opt-${activeIndex}`);
  }

  function updateHighlightOnly() {
    const children = listEl.querySelectorAll(".cmd-option");
    children.forEach((node, idx) => {
      node.setAttribute("aria-selected", idx === activeIndex ? "true" : "false");
    });
    if (children[activeIndex]) {
      inputEl.setAttribute("aria-activedescendant", children[activeIndex].id);
      children[activeIndex].scrollIntoView({ block: "nearest" });
    }
  }

  function executeCommand(cmd) {
    close(false);
    cmd.run();
  }

  function open(triggerEl = null) {
    lastTriggerEl = triggerEl || document.activeElement;
    inputEl.value = "";
    activeIndex = 0;
    renderList();
    backdrop.hidden = false;
    inputEl.focus();
  }

  function close(restoreFocus = true) {
    if (backdrop.hidden) return;
    backdrop.hidden = true;
    if (restoreFocus && lastTriggerEl && typeof lastTriggerEl.focus === "function") {
      lastTriggerEl.focus();
    }
  }

  inputEl.addEventListener("input", () => {
    activeIndex = 0;
    renderList();
  });

  inputEl.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (filteredCommands.length > 0) {
        activeIndex = (activeIndex + 1) % filteredCommands.length;
        updateHighlightOnly();
      }
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (filteredCommands.length > 0) {
        activeIndex =
          (activeIndex - 1 + filteredCommands.length) % filteredCommands.length;
        updateHighlightOnly();
      }
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      const chosen = filteredCommands[activeIndex];
      if (chosen) executeCommand(chosen);
    }
  });

  backdrop.addEventListener("click", (ev) => {
    if (ev.target === backdrop) close(true);
  });

  return { open, close, isOpen: () => !backdrop.hidden };
}

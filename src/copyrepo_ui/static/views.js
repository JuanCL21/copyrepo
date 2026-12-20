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
    const isScan = entry.kind === "scan";
    stackPill.textContent = isScan
      ? STRINGS.security.historyKindScan
      : entry.stack || STRINGS.history.anyStack;

    const kindPill = document.createElement("span");
    kindPill.className = isScan ? "mode-pill history-kind-scan" : "mode-pill";
    kindPill.textContent = isScan
      ? `${STRINGS.security.historyKindScan}: ${entry.verdict || ""} (${entry.risk_score ?? 0}/100)`
      : STRINGS.security.historyKindAudit;

    const countSpan = document.createElement("span");
    countSpan.className = "target-ledger-meta";
    countSpan.textContent = isScan
      ? `${entry.malware_count ?? 0} malware / ${entry.hygiene_count ?? 0} higiene`
      : `${entry.total_repos} ${STRINGS.history.reposReturned}`;

    metaTop.append(dateEl, kindPill, isScan ? countSpan : stackPill);
    if (!isScan) metaTop.appendChild(countSpan);

    const targetsList = document.createElement("div");
    targetsList.className = "history-targets";
    if (isScan) {
      const line = document.createElement("div");
      line.className = "history-target-line";
      const tName = document.createElement("strong");
      tName.className = "cell-mono";
      tName.textContent = entry.target_full_name || entry.original_url || "";
      const tUrl = document.createElement("span");
      tUrl.textContent = entry.original_url ? ` — ${entry.original_url}` : "";
      line.append(tName, tUrl);
      targetsList.appendChild(line);
    } else {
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
        if (detail.kind === "scan" || isScan) {
          ctx.loadSavedScanIntoSecurity(detail.data, detail.id);
        } else {
          ctx.loadSavedAuditIntoWorkbench(detail.data);
        }
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });

    actionsCol.appendChild(openBtn);
    if (!isScan) {
      const fillBtn = document.createElement("button");
      fillBtn.type = "button";
      fillBtn.className = "btn btn-compact";
      fillBtn.textContent = STRINGS.history.fillFormBtn;
      fillBtn.addEventListener("click", () => {
        ctx.populateFormFromSummary(entry.targets_summary || [], entry.stack);
      });
      actionsCol.appendChild(fillBtn);
    }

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

    actionsCol.appendChild(delBtn);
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
        id: "go-security",
        label: STRINGS.palette.cmdSecurity,
        category: STRINGS.palette.catView,
        enabled: true,
        run: () => ctx.switchView("security"),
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

/* ── 6. Level 3: Settings & Doctor Slide-Over Drawer Controller ─────────── */

function fmtBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n <= 0) return "0 B";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function createSettingsDrawerController(ctx) {
  const backdrop = document.getElementById("settings-drawer-backdrop");
  const closeBtn = document.getElementById("settings-close-btn");
  const bodyEl = document.getElementById("settings-drawer-body");

  let lastTriggerEl = null;
  let doctorReport = null;
  let doctorLoading = false;
  let credQuota = null; // { rate_remaining, rate_limit }
  let credFeedback = null; // { text, tone: "ok" | "warn" | "error" }
  let credBusy = false;

  function currentEnv() {
    return ctx.state.meta?.env || doctorReport?.env || {
      dotenv_present: false,
      has_github_token: false,
      github_token_source: "none",
      github_token_source_label: "No configurado",
      keyring_available: true,
      keyring_has_token: false,
      has_ecosystems_mailto: false,
      ecosystems_mailto_source: "none",
    };
  }

  function currentCache() {
    return doctorReport?.cache || ctx.state.meta?.cache || {
      path: "~/.cache/copyrepo/cache.db",
      exists: false,
      journal_mode: null,
      ttl_seconds: 86400,
      size_bytes: 0,
    };
  }

  function syncEnvState(newEnv) {
    if (!newEnv) return;
    if (ctx.state.meta) {
      ctx.state.meta.env = newEnv;
    }
    if (doctorReport) {
      doctorReport.env = newEnv;
    }
  }

  async function runDoctor() {
    if (doctorLoading) return;
    doctorLoading = true;
    renderBody();
    try {
      doctorReport = await ctx.apiFetch("/api/doctor");
      syncEnvState(doctorReport.env);
      const ghApi = (doctorReport?.apis || []).find((a) => a.name === "github");
      if (ghApi && ghApi.rate_remaining !== null && ghApi.rate_limit !== null) {
        credQuota = {
          rate_remaining: ghApi.rate_remaining,
          rate_limit: ghApi.rate_limit,
        };
      }
    } catch (err) {
      ctx.setBanner(err.message, "error");
    } finally {
      doctorLoading = false;
      if (!backdrop.hidden) renderBody();
    }
  }

  function renderBody() {
    bodyEl.innerHTML = "";
    const S = STRINGS.settingsDrawer;
    const env = currentEnv();
    const cache = currentCache();
    const defaults = ctx.state.meta?.defaults || {};
    const stacks = ctx.state.meta?.capabilities?.stacks || [];
    const gaps = ctx.state.meta?.capabilities?.core_gaps || [];

    const ghApi = (doctorReport?.apis || []).find((a) => a.name === "github");
    const quotaObj =
      credQuota ||
      (ghApi && ghApi.rate_remaining !== null && ghApi.rate_limit !== null
        ? { rate_remaining: ghApi.rate_remaining, rate_limit: ghApi.rate_limit }
        : null);
    const quotaText = quotaObj
      ? `${quotaObj.rate_remaining} / ${quotaObj.rate_limit} req/h`
      : S.githubQuotaUnknown;

    /* Section 1: Write-only Credentials (GITHUB_TOKEN via keyring + ECOSYSTEMS_MAILTO) */
    const secCred = document.createElement("section");
    secCred.className = "drawer-section";
    secCred.id = "credentials-section";

    const credTitle = document.createElement("h3");
    credTitle.className = "drawer-sec-title";
    credTitle.textContent = S.credentialsSectionTitle;
    secCred.appendChild(credTitle);

    const credTable = document.createElement("table");
    credTable.className = "kv-table";
    for (const [k, v, okTone] of [
      [S.credStatusLabel, env.has_github_token ? S.credConfigured : S.credUnconfigured, env.has_github_token],
      [S.credSourceLabel, env.github_token_source_label || S.credUnconfigured, env.has_github_token],
      [S.githubQuotaLabel, quotaText, true],
      [S.envDotenvLabel, env.dotenv_present ? S.envPresent : S.envMissing, env.dotenv_present],
    ]) {
      const tr = document.createElement("tr");
      const tdK = document.createElement("td");
      tdK.textContent = k;
      const tdV = document.createElement("td");
      tdV.textContent = v;
      if (!okTone) tdV.style.color = "var(--warn-ochre)";
      tr.append(tdK, tdV);
      credTable.appendChild(tr);
    }
    secCred.appendChild(credTable);

    if (!env.keyring_available) {
      const krNotice = document.createElement("div");
      krNotice.className = "stack-notice";
      krNotice.id = "keyring-unavailable-notice";
      krNotice.textContent = S.credKeyringUnavailable;
      secCred.appendChild(krNotice);
    }

    // Strictly render the 5,000/h hint ONLY when GITHUB_TOKEN is NOT configured
    if (!env.has_github_token) {
      const hintBox = document.createElement("div");
      hintBox.className = "stack-notice";
      hintBox.id = "github-token-hint";
      hintBox.textContent = S.githubTokenHint;
      secCred.appendChild(hintBox);
    }

    // Write-only token form (value never returns from server and clears on submit)
    const tokenForm = document.createElement("form");
    tokenForm.className = "cred-form";
    tokenForm.setAttribute("autocomplete", "off");

    const tokGroup = document.createElement("div");
    tokGroup.className = "field-group";
    const tokLbl = document.createElement("label");
    tokLbl.className = "field-label";
    tokLbl.htmlFor = "github-token-input";
    tokLbl.textContent = S.credInputLabel;

    const tokInput = document.createElement("input");
    tokInput.type = "password";
    tokInput.id = "github-token-input";
    tokInput.className = "text-input mono-input";
    tokInput.autocomplete = "off";
    tokInput.spellcheck = false;
    tokInput.placeholder = S.credInputPlaceholder;
    tokInput.disabled = !env.keyring_available || credBusy;
    tokGroup.append(tokLbl, tokInput);
    tokenForm.appendChild(tokGroup);

    const credBtns = document.createElement("div");
    credBtns.className = "drawer-actions-row";

    const saveTokBtn = document.createElement("button");
    saveTokBtn.type = "submit";
    saveTokBtn.id = "cred-save-btn";
    saveTokBtn.className = "btn btn-primary btn-compact";
    saveTokBtn.textContent = S.credSaveBtn;
    saveTokBtn.disabled = !env.keyring_available || credBusy;

    const testTokBtn = document.createElement("button");
    testTokBtn.type = "button";
    testTokBtn.id = "cred-test-btn";
    testTokBtn.className = "btn btn-compact";
    testTokBtn.textContent = S.credTestBtn;
    testTokBtn.disabled = !env.has_github_token || credBusy;

    const delTokBtn = document.createElement("button");
    delTokBtn.type = "button";
    delTokBtn.id = "cred-delete-btn";
    delTokBtn.className = "btn btn-compact";
    delTokBtn.textContent = S.credDeleteBtn;
    delTokBtn.disabled = !env.keyring_has_token || credBusy;

    credBtns.append(saveTokBtn, testTokBtn, delTokBtn);
    tokenForm.appendChild(credBtns);

    tokenForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const rawValue = tokInput.value;
      tokInput.value = ""; // Immediately clear write-only password field
      credBusy = true;
      credFeedback = { text: S.credSavingMsg, tone: "ok" };
      renderBody();
      try {
        const res = await ctx.apiFetch("/api/credentials/github", {
          method: "POST",
          body: JSON.stringify({ token: rawValue }),
        });
        syncEnvState(res.env);
        credQuota = {
          rate_remaining: res.rate_remaining,
          rate_limit: res.rate_limit,
        };
        credFeedback = {
          text: res.message,
          tone: res.shadowed ? "warn" : "ok",
        };
      } catch (err) {
        credFeedback = { text: err.message, tone: "error" };
      } finally {
        credBusy = false;
        if (!backdrop.hidden) renderBody();
      }
    });

    testTokBtn.addEventListener("click", async () => {
      credBusy = true;
      credFeedback = { text: S.credTestingMsg, tone: "ok" };
      renderBody();
      try {
        const res = await ctx.apiFetch("/api/credentials/github/test", {
          method: "POST",
          body: JSON.stringify({}),
        });
        syncEnvState(res.env);
        credQuota = {
          rate_remaining: res.rate_remaining,
          rate_limit: res.rate_limit,
        };
        credFeedback = {
          text: `${res.message} (${res.rate_remaining} / ${res.rate_limit} req/h)`,
          tone: "ok",
        };
      } catch (err) {
        credFeedback = { text: err.message, tone: "error" };
      } finally {
        credBusy = false;
        if (!backdrop.hidden) renderBody();
      }
    });

    delTokBtn.addEventListener("click", async () => {
      credBusy = true;
      renderBody();
      try {
        const res = await ctx.apiFetch("/api/credentials/github", {
          method: "DELETE",
        });
        syncEnvState(res.env);
        if (!res.env.has_github_token) {
          credQuota = null;
        }
        credFeedback = {
          text: res.message,
          tone: res.env.has_github_token ? "warn" : "ok",
        };
      } catch (err) {
        credFeedback = { text: err.message, tone: "error" };
      } finally {
        credBusy = false;
        if (!backdrop.hidden) renderBody();
      }
    });

    secCred.appendChild(tokenForm);

    if (credFeedback && credFeedback.text) {
      const fb = document.createElement("div");
      fb.id = "cred-feedback";
      fb.setAttribute("role", "status");
      fb.setAttribute("aria-live", "polite");
      fb.className =
        credFeedback.tone === "error"
          ? "alert-banner cred-feedback-box"
          : credFeedback.tone === "warn"
            ? "stack-notice cred-feedback-box"
            : "cred-feedback-ok";
      fb.textContent = credFeedback.text;
      secCred.appendChild(fb);
    }

    // Non-secret ECOSYSTEMS_MAILTO stored in ui_workspace.json defaults
    const mailWrap = document.createElement("div");
    mailWrap.className = "cred-mailto-row";
    const mailGroup = document.createElement("div");
    mailGroup.className = "field-group";
    const mailLbl = document.createElement("label");
    mailLbl.className = "field-label";
    mailLbl.htmlFor = "cred-mailto-input";
    mailLbl.textContent = S.credMailtoLabel;
    const mailIn = document.createElement("input");
    mailIn.type = "email";
    mailIn.id = "cred-mailto-input";
    mailIn.className = "text-input";
    mailIn.placeholder = S.credMailtoPlaceholder;
    mailIn.value = String(defaults.ecosystems_mailto || "");
    mailGroup.append(mailLbl, mailIn);

    const mailActions = document.createElement("div");
    mailActions.className = "drawer-actions-row";
    const mailStatus = document.createElement("span");
    mailStatus.className = "inline-status";
    mailStatus.setAttribute("aria-live", "polite");
    const mailSaveBtn = document.createElement("button");
    mailSaveBtn.type = "button";
    mailSaveBtn.id = "cred-mailto-save-btn";
    mailSaveBtn.className = "btn btn-compact";
    mailSaveBtn.textContent = S.credMailtoSaveBtn;
    mailSaveBtn.addEventListener("click", async () => {
      try {
        const res = await ctx.apiFetch("/api/defaults", {
          method: "PUT",
          body: JSON.stringify({ ecosystems_mailto: mailIn.value.trim() }),
        });
        if (ctx.state.meta) {
          ctx.state.meta.defaults = res.defaults;
        }
        mailStatus.textContent = S.credMailtoSavedMsg;
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });
    mailActions.append(mailSaveBtn, mailStatus);
    mailWrap.append(mailGroup, mailActions);
    secCred.appendChild(mailWrap);

    bodyEl.appendChild(secCred);

    /* Section 2: Upstream API Doctor */
    const secDoc = document.createElement("section");
    secDoc.className = "drawer-section";

    const docHeader = document.createElement("div");
    docHeader.className = "drawer-sec-header";
    const docTitle = document.createElement("h3");
    docTitle.className = "drawer-sec-title";
    docTitle.textContent = S.doctorSectionTitle;

    const runBtn = document.createElement("button");
    runBtn.type = "button";
    runBtn.className = "btn btn-compact";
    runBtn.id = "run-doctor-btn";
    runBtn.disabled = doctorLoading;
    runBtn.textContent = S.runDoctorBtn;
    runBtn.addEventListener("click", runDoctor);
    docHeader.append(docTitle, runBtn);
    secDoc.appendChild(docHeader);

    if (doctorLoading) {
      const loadingP = document.createElement("p");
      loadingP.className = "v04-note";
      loadingP.textContent = S.runningDoctorMsg;
      secDoc.appendChild(loadingP);
    }

    if (doctorReport && Array.isArray(doctorReport.apis)) {
      const apiTable = document.createElement("table");
      apiTable.className = "kv-table";
      const apiLabels = {
        github: S.apiGithub,
        depsdev: S.apiDepsdev,
        ecosystems: S.apiEcosystems,
      };
      for (const api of doctorReport.apis) {
        const tr = document.createElement("tr");
        const tdK = document.createElement("td");
        tdK.textContent = apiLabels[api.name] || api.name;
        const tdV = document.createElement("td");
        const stLabel = api.ok ? S.apiOk : S.apiFail;
        const codePart = api.status_code ? `HTTP ${api.status_code}` : api.error || "ERR";
        tdV.textContent = `${stLabel} (${codePart}, ${api.latency_ms} ms)`;
        if (!api.ok) tdV.style.color = "var(--risk-crimson)";
        tr.append(tdK, tdV);
        apiTable.appendChild(tr);
      }
      secDoc.appendChild(apiTable);
    }
    bodyEl.appendChild(secDoc);

    /* Section 2: SQLite Cache (CG-02 compliant) */
    const secCache = document.createElement("section");
    secCache.className = "drawer-section";
    const cacheTitle = document.createElement("h3");
    cacheTitle.className = "drawer-sec-title";
    cacheTitle.textContent = S.cacheSectionTitle;
    secCache.appendChild(cacheTitle);

    const cacheTable = document.createElement("table");
    cacheTable.className = "kv-table";
    const ttlHours = Math.round((Number(cache.ttl_seconds) || 86400) / 3600);
    const modeStr = cache.exists
      ? `${(cache.journal_mode || "wal").toUpperCase()} / TTL ${ttlHours} h`
      : S.cacheNotCreated;

    for (const [k, v, wrapPath] of [
      [S.cachePathLabel, String(cache.path || ""), true],
      [S.cacheSizeLabel, fmtBytes(cache.size_bytes), false],
      [S.cacheModeLabel, modeStr, false],
    ]) {
      const tr = document.createElement("tr");
      const tdK = document.createElement("td");
      tdK.textContent = k;
      const tdV = document.createElement("td");
      tdV.textContent = v;
      if (wrapPath) tdV.className = "breakable-path";
      tr.append(tdK, tdV);
      cacheTable.appendChild(tr);
    }
    secCache.appendChild(cacheTable);

    const cacheBtns = document.createElement("div");
    cacheBtns.className = "drawer-actions-row";

    const purgeStatus = document.createElement("span");
    purgeStatus.className = "inline-status";
    purgeStatus.setAttribute("aria-live", "polite");

    const purgeBtn = document.createElement("button");
    purgeBtn.type = "button";
    purgeBtn.className = "btn btn-compact";
    purgeBtn.id = "purge-cache-btn";
    purgeBtn.textContent = S.purgeBtn;
    purgeBtn.addEventListener("click", async () => {
      try {
        const res = await ctx.apiFetch("/api/cache/purge", {
          method: "POST",
          body: JSON.stringify({}),
        });
        if (doctorReport && doctorReport.cache) {
          doctorReport.cache.size_bytes = res.size_bytes;
        }
        if (ctx.state.meta && ctx.state.meta.cache) {
          ctx.state.meta.cache.size_bytes = res.size_bytes;
        }
        purgeStatus.textContent = `${S.purgedMsgPrefix} ${res.purged_entries}`;
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });

    const clearDisabledBtn = document.createElement("button");
    clearDisabledBtn.type = "button";
    clearDisabledBtn.className = "btn btn-compact";
    clearDisabledBtn.disabled = true;
    clearDisabledBtn.title = S.clearAllNote;
    clearDisabledBtn.textContent = S.clearAllDisabledBtn;

    cacheBtns.append(purgeBtn, clearDisabledBtn, purgeStatus);
    const cg02Note = document.createElement("p");
    cg02Note.className = "v04-note";
    cg02Note.style.marginTop = "6px";
    cg02Note.textContent = S.clearAllNote;
    secCache.append(cacheBtns, cg02Note);
    bodyEl.appendChild(secCache);

    /* Section 3: Default Filters */
    const secDef = document.createElement("section");
    secDef.className = "drawer-section";
    const defTitle = document.createElement("h3");
    defTitle.className = "drawer-sec-title";
    defTitle.textContent = S.defaultsSectionTitle;
    secDef.appendChild(defTitle);

    const defGrid = document.createElement("div");
    defGrid.className = "drawer-defaults-grid";

    // Stack
    const stGroup = document.createElement("div");
    stGroup.className = "field-group";
    const stLbl = document.createElement("label");
    stLbl.className = "field-label";
    stLbl.htmlFor = "def-stack-select";
    stLbl.textContent = STRINGS.workbench.stackLabel;
    const stSel = document.createElement("select");
    stSel.id = "def-stack-select";
    stSel.className = "select-input";
    for (const st of stacks) {
      const opt = document.createElement("option");
      opt.value = st.id;
      opt.textContent = st.label;
      stSel.appendChild(opt);
    }
    stSel.value = defaults.stack ?? "python";
    stGroup.append(stLbl, stSel);

    // Min stars
    const starsGroup = document.createElement("div");
    starsGroup.className = "field-group";
    const starsLbl = document.createElement("label");
    starsLbl.className = "field-label";
    starsLbl.htmlFor = "def-min-stars";
    starsLbl.textContent = STRINGS.workbench.minStarsLabel;
    const starsIn = document.createElement("input");
    starsIn.type = "number";
    starsIn.id = "def-min-stars";
    starsIn.className = "text-input mono-input";
    starsIn.min = "0";
    starsIn.value = String(defaults.min_stars ?? 20);
    starsGroup.append(starsLbl, starsIn);

    // Max age
    const ageGroup = document.createElement("div");
    ageGroup.className = "field-group";
    const ageLbl = document.createElement("label");
    ageLbl.className = "field-label";
    ageLbl.htmlFor = "def-max-age";
    ageLbl.textContent = STRINGS.workbench.maxAgeLabel;
    const ageIn = document.createElement("input");
    ageIn.type = "number";
    ageIn.id = "def-max-age";
    ageIn.className = "text-input mono-input";
    ageIn.min = "1";
    ageIn.value = String(defaults.max_age_days ?? 540);
    ageGroup.append(ageLbl, ageIn);

    // Top K
    const topGroup = document.createElement("div");
    topGroup.className = "field-group";
    const topLbl = document.createElement("label");
    topLbl.className = "field-label";
    topLbl.htmlFor = "def-top-k";
    topLbl.textContent = STRINGS.workbench.topKLabel;
    const topIn = document.createElement("input");
    topIn.type = "number";
    topIn.id = "def-top-k";
    topIn.className = "text-input mono-input";
    topIn.min = "1";
    topIn.max = "5";
    topIn.value = String(defaults.top_k ?? 3);
    topGroup.append(topLbl, topIn);

    defGrid.append(stGroup, starsGroup, ageGroup, topGroup);
    secDef.appendChild(defGrid);

    const defChecks = document.createElement("div");
    defChecks.className = "checkbox-row";
    const agplLbl = document.createElement("label");
    agplLbl.className = "checkbox-label";
    const agplIn = document.createElement("input");
    agplIn.type = "checkbox";
    agplIn.checked = Boolean(defaults.allow_agpl);
    const agplTxt = document.createElement("span");
    agplTxt.textContent = STRINGS.workbench.allowAgplLabel;
    agplLbl.append(agplIn, agplTxt);

    const docLbl = document.createElement("label");
    docLbl.className = "checkbox-label";
    const docIn = document.createElement("input");
    docIn.type = "checkbox";
    docIn.checked = Boolean(defaults.prefer_docker);
    const docTxt = document.createElement("span");
    docTxt.textContent = STRINGS.workbench.preferDockerLabel;
    docLbl.append(docIn, docTxt);

    defChecks.append(agplLbl, docLbl);
    secDef.appendChild(defChecks);

    const defActions = document.createElement("div");
    defActions.className = "drawer-actions-row";
    const defStatus = document.createElement("span");
    defStatus.className = "inline-status";
    defStatus.setAttribute("aria-live", "polite");

    const saveDefBtn = document.createElement("button");
    saveDefBtn.type = "button";
    saveDefBtn.className = "btn btn-primary btn-compact";
    saveDefBtn.textContent = S.saveDefaultsBtn;
    saveDefBtn.addEventListener("click", async () => {
      try {
        const res = await ctx.apiFetch("/api/defaults", {
          method: "PUT",
          body: JSON.stringify({
            stack: stSel.value,
            min_stars: Math.max(0, Number(starsIn.value) || 0),
            max_age_days: Math.max(1, Number(ageIn.value) || 540),
            top_k: Math.min(5, Math.max(1, Number(topIn.value) || 3)),
            allow_agpl: Boolean(agplIn.checked),
            prefer_docker: Boolean(docIn.checked),
          }),
        });
        if (ctx.state.meta) {
          ctx.state.meta.defaults = res.defaults;
        }
        ctx.applyDefaultsToWorkbench(res.defaults);
        defStatus.textContent = S.defaultsSavedMsg;
      } catch (err) {
        ctx.setBanner(err.message, "error");
      }
    });
    defActions.append(saveDefBtn, defStatus);
    secDef.appendChild(defActions);
    bodyEl.appendChild(secDef);

    /* Section 4: Core Gaps Registry (CG-01..CG-05) */
    const secGaps = document.createElement("section");
    secGaps.className = "drawer-section";
    const gapsTitle = document.createElement("h3");
    gapsTitle.className = "drawer-sec-title";
    gapsTitle.textContent = S.gapsSectionTitle;
    const gapsLead = document.createElement("p");
    gapsLead.className = "v04-note";
    gapsLead.style.marginBottom = "10px";
    gapsLead.textContent = S.gapsLead;
    secGaps.append(gapsTitle, gapsLead);

    const gapsList = document.createElement("div");
    gapsList.className = "gaps-list";
    for (const gap of gaps) {
      const item = document.createElement("div");
      item.className = "gap-item";
      const top = document.createElement("div");
      top.className = "gap-item-top";
      const code = document.createElement("span");
      code.className = "cell-mono";
      code.style.fontWeight = "600";
      code.textContent = gap.id;
      const title = document.createElement("strong");
      title.textContent = gap.title;
      const badge = document.createElement("span");
      badge.className = "mode-pill";
      badge.textContent = gap.status;
      top.append(code, title, badge);

      const summary = document.createElement("p");
      summary.className = "v04-note";
      summary.style.marginTop = "4px";
      summary.textContent = gap.summary;

      item.append(top, summary);
      gapsList.appendChild(item);
    }
    secGaps.appendChild(gapsList);
    bodyEl.appendChild(secGaps);
  }

  function open(triggerEl = null) {
    lastTriggerEl = triggerEl || document.activeElement;
    backdrop.hidden = false;
    renderBody();
    closeBtn.focus();
    if (!doctorReport && !doctorLoading) {
      runDoctor();
    }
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

  return { open, close, isOpen: () => !backdrop.hidden };
}

/* ── 7. Security Review View (static repo & skill malware scanner) ──────── */

function severityClass(sev) {
  if (sev === "critical" || sev === "high") return "critical";
  if (sev === "medium" || sev === "low") return "warning";
  return "info";
}

function renderFindingRow(finding, S) {
  const row = document.createElement("div");
  row.className = "scan-finding-row";

  const head = document.createElement("div");
  head.className = "scan-finding-head";

  const sevBadge = document.createElement("span");
  sevBadge.className = `flag-badge ${severityClass(finding.severity)}`;
  sevBadge.textContent = S.severityLabels[finding.severity] || finding.severity;

  const idEl = document.createElement("span");
  idEl.className = "cell-mono scan-finding-id";
  idEl.textContent = finding.id;

  const locEl = document.createElement("span");
  locEl.className = "cell-mono scan-finding-loc";
  locEl.textContent = `${finding.file}:${finding.line}`;

  head.append(sevBadge, idEl, locEl);

  const msgEl = document.createElement("p");
  msgEl.className = "scan-finding-msg";
  msgEl.textContent = finding.message; // Strictly textContent

  row.append(head, msgEl);

  if (finding.excerpt) {
    const pre = document.createElement("pre");
    pre.className = "scan-excerpt";
    pre.textContent = finding.excerpt; // Strictly textContent — never innerHTML
    row.appendChild(pre);
  }
  return row;
}

function renderGroupedFindings(findings, S) {
  const wrap = document.createElement("div");
  wrap.className = "scan-groups";
  const groups = new Map();
  for (const f of findings) {
    const cat = f.category || "other";
    if (!groups.has(cat)) groups.set(cat, []);
    groups.get(cat).push(f);
  }
  for (const [cat, items] of groups.entries()) {
    const groupEl = document.createElement("div");
    groupEl.className = "scan-group";
    const h4 = document.createElement("h4");
    h4.className = "scan-group-title";
    h4.textContent = `${S.categoryLabels[cat] || cat} (${items.length})`;
    groupEl.appendChild(h4);
    for (const f of items) {
      groupEl.appendChild(renderFindingRow(f, S));
    }
    wrap.appendChild(groupEl);
  }
  return wrap;
}

export function renderSecurityView(container, ctx) {
  container.innerHTML = "";
  const S = STRINGS.security;
  const isWindows = Boolean(ctx.state.meta?.capabilities?.is_windows);
  const runningScan = Boolean(ctx.state.activeJobId && ctx.state.activeJobKind === "scan");

  // Form Sheet
  const form = document.createElement("form");
  form.className = "spec-sheet";
  form.id = "scan-form";
  form.noValidate = true;

  const lead = document.createElement("p");
  lead.className = "spec-intro";
  lead.textContent = S.lead;
  form.appendChild(lead);

  const urlGroup = document.createElement("div");
  urlGroup.className = "field-group";
  const urlLbl = document.createElement("label");
  urlLbl.className = "field-label";
  urlLbl.htmlFor = "scan-url-input";
  urlLbl.textContent = S.urlLabel;
  const urlIn = document.createElement("input");
  urlIn.type = "url";
  urlIn.id = "scan-url-input";
  urlIn.className = "text-input mono-input";
  urlIn.placeholder = S.urlPlaceholder;
  urlIn.value = ctx.state.scanUrl || "";
  urlIn.disabled = runningScan;
  urlIn.addEventListener("input", (e) => {
    ctx.state.scanUrl = e.target.value;
  });
  urlGroup.append(urlLbl, urlIn);
  form.appendChild(urlGroup);

  const optRow = document.createElement("div");
  optRow.className = "checkbox-row";

  let defCheck = null;
  if (isWindows) {
    const defLbl = document.createElement("label");
    defLbl.className = "checkbox-label";
    defCheck = document.createElement("input");
    defCheck.type = "checkbox";
    defCheck.id = "scan-defender-check";
    defCheck.checked = Boolean(ctx.state.scanUseDefender);
    defCheck.disabled = runningScan;
    defCheck.addEventListener("change", (e) => {
      ctx.state.scanUseDefender = e.target.checked;
    });
    const defTxt = document.createElement("span");
    defTxt.textContent = S.defenderLabel;
    defLbl.append(defCheck, defTxt);
    optRow.appendChild(defLbl);
  }

  const gdLbl = document.createElement("label");
  gdLbl.className = "checkbox-label";
  const gdCheck = document.createElement("input");
  gdCheck.type = "checkbox";
  gdCheck.id = "scan-guarddog-check";
  gdCheck.checked = Boolean(ctx.state.scanUseGuarddog);
  gdCheck.disabled = runningScan;
  gdCheck.addEventListener("change", (e) => {
    ctx.state.scanUseGuarddog = e.target.checked;
  });
  const gdTxt = document.createElement("span");
  gdTxt.textContent = S.guarddogLabel;
  gdLbl.append(gdCheck, gdTxt);
  optRow.appendChild(gdLbl);
  form.appendChild(optRow);

  const actions = document.createElement("div");
  actions.className = "form-actions";
  const rightWrap = document.createElement("div");
  rightWrap.className = "form-actions-right";

  const runBtn = document.createElement("button");
  runBtn.type = "submit";
  runBtn.id = "scan-run-btn";
  runBtn.className = "btn btn-primary";
  runBtn.textContent = S.runBtn;
  runBtn.hidden = runningScan;

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.id = "scan-cancel-btn";
  cancelBtn.className = "btn btn-danger";
  cancelBtn.textContent = S.cancelBtn;
  cancelBtn.hidden = !runningScan;
  cancelBtn.addEventListener("click", () => ctx.cancelActiveJob());

  rightWrap.append(runBtn, cancelBtn);
  actions.appendChild(rightWrap);
  form.appendChild(actions);

  const errBox = document.createElement("div");
  errBox.id = "scan-feedback";
  errBox.className = "alert-banner";
  errBox.setAttribute("role", "alert");
  errBox.hidden = !ctx.state.scanError;
  if (ctx.state.scanError) {
    errBox.textContent = ctx.state.scanError;
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const rawUrl = (urlIn.value || "").trim();
    if (!rawUrl) {
      ctx.state.scanError = S.urlRequired;
      renderSecurityView(container, ctx);
      return;
    }
    ctx.state.scanError = null;
    ctx.state.scanUrl = rawUrl;
    await ctx.startSecurityScan({
      url: rawUrl,
      use_defender: Boolean(defCheck && defCheck.checked),
      use_guarddog: Boolean(gdCheck.checked),
    });
  });

  container.append(form, errBox);

  // Progress bar while running
  if (runningScan) {
    const prog = document.createElement("div");
    prog.className = "progress-strip";
    prog.setAttribute("role", "status");
    const info = document.createElement("div");
    info.className = "progress-info";
    const pt = document.createElement("p");
    pt.className = "progress-title";
    pt.textContent = S.runningTitle;
    const trk = document.createElement("div");
    trk.className = "progress-track";
    const ind = document.createElement("div");
    ind.className = "progress-indeterminate";
    trk.appendChild(ind);
    info.append(pt, trk);
    const pr = document.createElement("div");
    pr.className = "progress-right";
    const clk = document.createElement("span");
    clk.className = "elapsed-clock";
    clk.id = "scan-elapsed-clock";
    clk.textContent = ctx.state.scanElapsedText || "0.0 s";
    pr.appendChild(clk);
    prog.append(info, pr);
    container.appendChild(prog);
  }

  const report = ctx.state.currentScanData?.report;
  if (!report) {
    if (!runningScan) {
      const empty = document.createElement("div");
      empty.className = "empty-calibration";
      const h3 = document.createElement("h3");
      h3.textContent = S.emptyTitle;
      const p = document.createElement("p");
      p.textContent = S.emptyBody;
      empty.append(h3, p);
      container.appendChild(empty);
    }
    return;
  }

  // Verdict Summary Card
  const verdictTone =
    report.verdict === "Peligroso"
      ? "danger"
      : report.verdict === "Revisar"
        ? "warn"
        : "clean";

  const summary = document.createElement("section");
  summary.className = `scan-summary scan-tone-${verdictTone}`;
  summary.id = "scan-result-summary";

  const sumTop = document.createElement("div");
  sumTop.className = "scan-summary-top";

  const leftVerdict = document.createElement("div");
  const slugTitle = document.createElement("h3");
  slugTitle.className = "scan-repo-title";
  slugTitle.textContent = `${report.target.owner}/${report.target.repo}`;
  const verdictBig = document.createElement("div");
  verdictBig.className = "scan-verdict-line";
  const vWord = document.createElement("strong");
  vWord.className = "scan-verdict-word";
  vWord.textContent = report.verdict;
  const vScore = document.createElement("span");
  vScore.className = "scan-score-chip cell-mono";
  vScore.textContent = `${S.malwareScoreLabel}: ${report.risk_score} / 100`;
  verdictBig.append(vWord, vScore);
  const disc = document.createElement("p");
  disc.className = "scan-disclaimer";
  disc.textContent = report.disclaimer;
  leftVerdict.append(slugTitle, verdictBig, disc);

  const exportWrap = document.createElement("div");
  exportWrap.className = "scan-export-actions";
  const expStatus = document.createElement("span");
  expStatus.className = "inline-status";
  expStatus.setAttribute("aria-live", "polite");

  async function downloadScanExport(fmt) {
    try {
      const payload = { format: fmt };
      if (ctx.state.currentScanJobId) payload.job_id = ctx.state.currentScanJobId;
      if (ctx.state.currentScanHistoryId) payload.history_id = ctx.state.currentScanHistoryId;
      const res = await ctx.apiFetch("/api/scans/export", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const mime = fmt === "json" ? "application/json" : "text/markdown";
      const blob = new Blob([res.content + "\n"], { type: `${mime};charset=utf-8` });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename || `copyrepo-scan.${fmt === "json" ? "json" : "md"}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      expStatus.textContent = S.exportDoneMsg;
    } catch (err) {
      ctx.setBanner(err.message, "error");
    }
  }

  const btnHuman = document.createElement("button");
  btnHuman.type = "button";
  btnHuman.className = "btn btn-compact";
  btnHuman.id = "scan-export-human";
  btnHuman.textContent = S.exportHumanBtn;
  btnHuman.addEventListener("click", () => downloadScanExport("human"));

  const btnJson = document.createElement("button");
  btnJson.type = "button";
  btnJson.className = "btn btn-compact";
  btnJson.id = "scan-export-json";
  btnJson.textContent = S.exportJsonBtn;
  btnJson.addEventListener("click", () => downloadScanExport("json"));

  exportWrap.append(btnHuman, btnJson, expStatus);
  sumTop.append(leftVerdict, exportWrap);

  const ranEngines = (report.engines || []).filter((e) => e.status === "ran").map((e) => e.name);
  const skipEngines = (report.engines || []).filter((e) => e.status !== "ran").map((e) => e.name);

  const metaTbl = document.createElement("table");
  metaTbl.className = "kv-table scan-meta-table";
  for (const [k, v] of [
    [S.commitLabel, report.target.commit_sha || "N/A"],
    [S.filesLabel, String(report.files_scanned)],
    [S.enginesRanLabel, ranEngines.join(", ") || "ninguno"],
    [S.enginesSkipLabel, skipEngines.join(", ") || "ninguno"],
  ]) {
    const tr = document.createElement("tr");
    const tdK = document.createElement("td");
    tdK.textContent = k;
    const tdV = document.createElement("td");
    tdV.className = "breakable-path";
    tdV.textContent = v;
    tr.append(tdK, tdV);
    metaTbl.appendChild(tr);
  }
  summary.append(sumTop, metaTbl);
  container.appendChild(summary);

  // Malware Signals Section
  const malSec = document.createElement("section");
  malSec.className = "target-ledger scan-section";
  const malHdr = document.createElement("div");
  malHdr.className = "target-ledger-header";
  const malH3 = document.createElement("h3");
  malH3.className = "target-ledger-title";
  malH3.textContent = `${S.malwareSectionTitle} (${(report.findings || []).length})`;
  malHdr.appendChild(malH3);
  malSec.appendChild(malHdr);

  if (!report.findings || report.findings.length === 0) {
    const p = document.createElement("p");
    p.className = "scan-empty-inline";
    p.textContent = S.noMalwareFindings;
    malSec.appendChild(p);
  } else {
    malSec.appendChild(renderGroupedFindings(report.findings, S));
  }
  container.appendChild(malSec);

  // Security Hygiene Section (separate axis, NO score/verdict impact)
  const hygSec = document.createElement("section");
  hygSec.className = "target-ledger scan-section";
  hygSec.id = "scan-hygiene-section";
  const hygHdr = document.createElement("div");
  hygHdr.className = "target-ledger-header";
  const hygH3 = document.createElement("h3");
  hygH3.className = "target-ledger-title";
  hygH3.textContent = `${S.hygieneSectionTitle} (${(report.hygiene_findings || []).length})`;
  hygHdr.appendChild(hygH3);
  hygSec.appendChild(hygHdr);

  if (!report.hygiene_findings || report.hygiene_findings.length === 0) {
    const p = document.createElement("p");
    p.className = "scan-empty-inline";
    p.textContent = S.noHygieneFindings;
    hygSec.appendChild(p);
  } else {
    hygSec.appendChild(renderGroupedFindings(report.hygiene_findings, S));
  }
  container.appendChild(hygSec);

  // Binaries Table (read-only SHA-256 + VirusTotal link)
  if (report.binaries && report.binaries.length > 0) {
    const binSec = document.createElement("section");
    binSec.className = "target-ledger scan-section";
    const binHdr = document.createElement("div");
    binHdr.className = "target-ledger-header";
    const binH3 = document.createElement("h3");
    binH3.className = "target-ledger-title";
    binH3.textContent = `${S.binariesSectionTitle} (${report.binaries.length})`;
    const binNote = document.createElement("span");
    binNote.className = "target-ledger-meta";
    binNote.textContent = S.binariesNote;
    binHdr.append(binH3, binNote);
    binSec.appendChild(binHdr);

    const tblWrap = document.createElement("div");
    tblWrap.className = "scan-bin-scroll";
    const tbl = document.createElement("table");
    tbl.className = "compare-table scan-bin-table";
    const thead = document.createElement("thead");
    const htr = document.createElement("tr");
    for (const lbl of [S.colBinaryFile, S.colBinarySize, S.colBinaryHash, S.colBinaryVt]) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = lbl;
      htr.appendChild(th);
    }
    thead.appendChild(htr);
    tbl.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (const b of report.binaries) {
      const tr = document.createElement("tr");
      const tdF = document.createElement("td");
      tdF.className = "cell-mono breakable-path";
      tdF.textContent = b.file;
      const tdS = document.createElement("td");
      tdS.className = "cell-mono";
      tdS.textContent = fmtBytes(b.size_bytes);
      const tdH = document.createElement("td");
      tdH.className = "cell-mono breakable-path";
      tdH.textContent = b.sha256;
      const tdV = document.createElement("td");
      const a = document.createElement("a");
      a.className = "repo-slug-link";
      a.href = b.virustotal_url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = S.vtLinkLabel;
      tdV.appendChild(a);
      tr.append(tdF, tdS, tdH, tdV);
      tbody.appendChild(tr);
    }
    tbl.appendChild(tbody);
    tblWrap.appendChild(tbl);
    binSec.appendChild(tblWrap);
    container.appendChild(binSec);
  }
}

/**
 * Deterministic 0-100 Assay Bar geometry & DOM builder (35 / 30 / 20 / 15).
 *
 * Each positive segment renders at true 1:1 scale on 0..100 without compression.
 * Deductions overlay the tail of the positive segments from max(0, total) to positivesSum,
 * so the right edge of the solid fill coincides strictly with the final score.
 */

import { STRINGS } from "/strings.es.js";

export function computeAssayGeometry(scoreObj) {
  const maint = Math.max(0, Number(scoreObj?.maintenance) || 0);
  const adopt = Math.max(0, Number(scoreObj?.adoption) || 0);
  const fit = Math.max(0, Number(scoreObj?.integration_fit) || 0);
  const legal = Math.max(0, Number(scoreObj?.legal_security) || 0);
  const finalTotal = Math.max(0, Math.min(100, Number(scoreObj?.total) || 0));

  const positivesSum = Math.min(100, Number((maint + adopt + fit + legal).toFixed(2)));
  let solidWidth;
  let penaltyWidth;

  if (positivesSum - finalTotal <= 0.15) {
    solidWidth = positivesSum;
    penaltyWidth = 0;
  } else {
    solidWidth = Number(Math.max(0, Math.min(finalTotal, positivesSum)).toFixed(2));
    penaltyWidth = Number(Math.max(0, positivesSum - solidWidth).toFixed(2));
  }

  const penaltyLeft = solidWidth;
  const rawSegments = {
    maint: Number(maint.toFixed(2)),
    adopt: Number(adopt.toFixed(2)),
    fit: Number(fit.toFixed(2)),
    legal: Number(legal.toFixed(2)),
  };

  const solidSegments = {};
  let cursor = 0;
  for (const [key, val] of [
    ["maint", maint],
    ["adopt", adopt],
    ["fit", fit],
    ["legal", legal],
  ]) {
    const segStart = cursor;
    const segEnd = Math.min(100, cursor + val);
    const visible = Math.max(0, Math.min(segEnd, solidWidth) - segStart);
    solidSegments[key] = Number(visible.toFixed(2));
    cursor = segEnd;
  }

  return {
    rawSegments,
    solidSegments,
    positivesSum,
    solidWidth,
    penaltyLeft,
    penaltyWidth,
  };
}

export function createAssayBarDOM(scoreObj) {
  const wrap = document.createElement("div");
  wrap.className = "assay-cell";

  const geom = computeAssayGeometry(scoreObj);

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
  bar.dataset.solidWidth = String(geom.solidWidth);
  bar.dataset.positivesSum = String(geom.positivesSum);
  bar.setAttribute(
    "aria-label",
    `Puntaje ${Number(scoreObj.total).toFixed(1)} de 100: mantenimiento ${scoreObj.maintenance.toFixed(1)}, adopción ${scoreObj.adoption.toFixed(1)}, encaje ${scoreObj.integration_fit.toFixed(1)}, legal y seguridad ${scoreObj.legal_security.toFixed(1)}`
  );

  const segDefs = [
    ["maint", "assay-seg-maint", `Mantenimiento: ${scoreObj.maintenance.toFixed(1)} / 35`],
    ["adopt", "assay-seg-adopt", `Adopción: ${scoreObj.adoption.toFixed(1)} / 30`],
    ["fit", "assay-seg-fit", `Encaje: ${scoreObj.integration_fit.toFixed(1)} / 20`],
    ["legal", "assay-seg-legal", `Legal y seguridad: ${scoreObj.legal_security.toFixed(1)} / 15`],
  ];

  for (const [key, cls, tip] of segDefs) {
    const widthPct = geom.solidSegments[key];
    if (widthPct > 0.05) {
      const seg = document.createElement("span");
      seg.className = `assay-seg ${cls}`;
      seg.style.width = `${widthPct.toFixed(2)}%`;
      seg.tabIndex = 0;
      seg.setAttribute("role", "img");
      seg.setAttribute("aria-label", tip);
      seg.dataset.tip = tip;
      bar.appendChild(seg);
    }
  }

  if (geom.penaltyWidth > 0.05) {
    const penSeg = document.createElement("span");
    penSeg.className = "assay-seg-penalty";
    penSeg.style.left = `${geom.penaltyLeft.toFixed(2)}%`;
    penSeg.style.width = `${geom.penaltyWidth.toFixed(2)}%`;
    const penTip = `Deducción por riesgo: -${geom.penaltyWidth.toFixed(1)} pts (${geom.positivesSum.toFixed(1)} → ${Number(scoreObj.total).toFixed(1)})`;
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

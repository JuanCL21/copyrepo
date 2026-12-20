"""Risk scoring (0-100), verdict classification, and compact/human/json formatters."""

from __future__ import annotations

import json

from copyrepo.security.models import (
    SEVERITY_RANK,
    BinaryArtifact,
    EngineStatus,
    ResolvedTarget,
    ScanFinding,
    ScanReport,
    Verdict,
)

_SEVERITY_POINTS: dict[str, int] = {
    "info": 0,
    "low": 2,
    "medium": 8,
    "high": 22,
    "critical": 60,
}

_DISCLAIMER = "El análisis estático no garantiza que el código sea seguro."


HYGIENE_CATEGORIES = frozenset({"github_actions", "binary"})


def is_hygiene_finding(finding: ScanFinding) -> bool:
    """Return True if a finding belongs to the 'Higiene de seguridad' axis (no score/verdict)."""
    return finding.category in HYGIENE_CATEGORIES or finding.id.startswith("GHA-") or finding.id == "BINARY-ARTIFACT"


def compute_risk_score(findings: list[ScanFinding]) -> tuple[int, Verdict]:
    """Deterministically compute 0-100 risk score and verdict from malware-signal findings only.

    Each distinct rule ID contributes its weight once (taking its highest observed severity);
    repeated occurrences only add detail. Hygiene findings (GHA-*, binaries) never affect score.
    """
    malware = [f for f in findings if not is_hygiene_finding(f)]
    has_critical = any(f.severity == "critical" for f in malware)
    best_by_rule: dict[str, str] = {}
    for f in malware:
        prev = best_by_rule.get(f.id)
        if prev is None or SEVERITY_RANK.get(f.severity, 0) > SEVERITY_RANK.get(prev, 0):
            best_by_rule[f.id] = f.severity

    score = min(100, sum(_SEVERITY_POINTS.get(sev, 0) for sev in best_by_rule.values()))
    if has_critical:
        score = max(score, 65)
        return score, "Peligroso"
    if score >= 60:
        return score, "Peligroso"
    if score >= 20:
        return score, "Revisar"
    return score, "Sin señales"


def build_scan_report(
    *,
    target: ResolvedTarget,
    files_scanned: int,
    findings: list[ScanFinding],
    binaries: list[BinaryArtifact],
    skill_domains: list[str],
    engines: list[EngineStatus],
    warnings: list[str] | None = None,
) -> ScanReport:
    """Assemble and deterministically sort a two-axis ScanReport (malware vs hygiene)."""
    sort_key = lambda f: (-SEVERITY_RANK.get(f.severity, 0), f.id, f.file, f.line)
    malware_findings = sorted(
        (f for f in findings if not is_hygiene_finding(f)), key=sort_key
    )
    hygiene_findings = sorted(
        (f for f in findings if is_hygiene_finding(f)), key=sort_key
    )
    risk_score, verdict = compute_risk_score(malware_findings)
    return ScanReport(
        target=target,
        risk_score=risk_score,
        verdict=verdict,
        files_scanned=files_scanned,
        findings=malware_findings,
        hygiene_findings=hygiene_findings,
        binaries=binaries,
        skill_domains=skill_domains,
        engines=engines,
        disclaimer=_DISCLAIMER,
        warnings=list(warnings or []),
    )


def format_scan_json(report: ScanReport) -> str:
    return json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2)


def format_scan_human(report: ScanReport) -> str:
    sha_short = report.target.commit_sha[:12] if report.target.commit_sha else "N/A"
    lines: list[str] = [
        f"# CopyRepo Security Scan — {report.target.full_name}",
        f"- Commit: `{sha_short}` | Archivos escaneados: `{report.files_scanned}`",
        f"- Señales de malware: **{report.risk_score}/100** | Veredicto: **{report.verdict}**",
        f"- Higiene de seguridad: `{len(report.hygiene_findings)}` ítem(s) (sin puntaje)",
    ]
    ran = [e.name for e in report.engines if e.status == "ran"]
    skipped = [f"{e.name} ({e.detail})" for e in report.engines if e.status != "ran"]
    lines.append(f"- Motores ejecutados: `{', '.join(ran) or 'ninguno'}`")
    if skipped:
        lines.append(f"- Motores omitidos/error: `{'; '.join(skipped)}`")
    lines.append(f"- Nota: {report.disclaimer}")
    lines.append("")

    if report.findings:
        lines.append(f"## Señales de malware ({len(report.findings)})")
        for f in report.findings[:40]:
            lines.append(
                f"- [{f.severity.upper()}] `{f.id}` — `{f.file}:{f.line}` — {f.message}"
            )
        if len(report.findings) > 40:
            lines.append(f"- … (+{len(report.findings) - 40} hallazgos más)")
    else:
        lines.append("## Señales de malware\n- Sin señales detectadas por las reglas estáticas.")

    if report.hygiene_findings:
        lines.append("")
        lines.append(f"## Higiene de seguridad ({len(report.hygiene_findings)})")
        for f in report.hygiene_findings[:30]:
            lines.append(
                f"- [{f.severity.upper()}] `{f.id}` — `{f.file}:{f.line}` — {f.message}"
            )
        if len(report.hygiene_findings) > 30:
            lines.append(f"- … (+{len(report.hygiene_findings) - 30} ítems más)")

    if report.binaries:
        lines.append("")
        lines.append(f"## Binarios ({len(report.binaries)})")
        for b in report.binaries[:20]:
            lines.append(
                f"- `{b.file}` ({b.size_bytes} B) SHA-256 `{b.sha256[:16]}…` — {b.virustotal_url}"
            )

    if report.skill_domains:
        lines.append("")
        lines.append(f"## Dominios referenciados en SKILL.md\n- {', '.join(report.skill_domains)}")

    return "\n".join(lines)


def format_scan_compact(report: ScanReport, max_chars: int = 1800) -> str:
    """Render a compact agent-friendly summary strictly capped at <= max_chars."""
    sha_short = report.target.commit_sha[:7] if report.target.commit_sha else "N/A"
    ran = ",".join(e.name for e in report.engines if e.status == "ran") or "none"
    skip = ",".join(e.name for e in report.engines if e.status != "ran") or "none"

    header = (
        f"Scan {report.target.full_name}@{sha_short} | "
        f"Malware {report.risk_score}/100 ({report.verdict}) | "
        f"Higiene: {len(report.hygiene_findings)} | "
        f"Files: {report.files_scanned} | Engines: {ran} (skip: {skip})"
    )
    footer = f"Nota: {report.disclaimer}"

    lines = [header]
    if not report.findings:
        lines.append("Señales de malware: ninguna")
    else:
        lines.append("|Sev|ID|File|")
        lines.append("|---|---|---|")
        budget = max_chars - len(footer) - 2
        current = sum(len(x) + 1 for x in lines)
        for f in report.findings:
            row = f"|{f.severity}|{f.id}|{f.file}:{f.line}|"
            if current + len(row) + 1 > budget:
                break
            lines.append(row)
            current += len(row) + 1

    if report.binaries:
        bline = f"Binarios: {len(report.binaries)} ({report.binaries[0].virustotal_url})"
        if sum(len(x) + 1 for x in lines) + len(bline) + len(footer) + 2 <= max_chars:
            lines.append(bline)

    lines.append(footer)
    out = "\n".join(lines)
    if len(out) > max_chars:
        out = out[: max(0, max_chars - len(footer) - 2)] + "\n" + footer
    return out

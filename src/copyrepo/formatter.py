"""Multi-format output renderers (compact, prompt, human, json) with intact repo slugs."""

from __future__ import annotations

from datetime import datetime, timezone

from copyrepo.models import AuditResult, ScoredRepo

_PROMPT_HEADER = (
    "Use these verified open-source candidates (0-100 deterministic score; "
    "prefer 1. Package/Docker/CLI > 2. Fork > 3. Reference) to propose an "
    "implementation plan and stop for approval:\n"
)

_COMPACT_FLAG_PRIORITY: tuple[str, ...] = (
    "TOS-RISK",
    "OFF-DOMAIN",
    "STALE",
    "STAR-ANOMALY",
    "NO-LIC",
    "AGPL",
    "UNOFFICIAL",
)


def _format_compact_flags(flags: list[str]) -> str:
    if not flags:
        return "-"
    unique = list(dict.fromkeys(flags))
    rank = {flag: idx for idx, flag in enumerate(_COMPACT_FLAG_PRIORITY)}
    ordered = sorted(unique, key=lambda f: (rank.get(f, len(_COMPACT_FLAG_PRIORITY)), f))
    return ",".join(ordered[:2])


def _fmt_num(value: int | None) -> str:
    if value is None:
        return "N/A"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M".replace(".0M", "M")
    if value >= 1_000:
        return f"{value / 1_000:.1f}k".replace(".0k", "k")
    return str(value)


def _fmt_age(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return "N/A"
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    days = max(0, int((now - aware).total_seconds() // 86400))
    if days < 30:
        return f"{days}d"
    if days < 365:
        return f"{days // 30}mo"
    return f"{days // 365}y"


def _fmt_sec(item: ScoredRepo) -> str:
    sc = item.security.scorecard_score
    osv = item.security.osv_total_count
    if sc is None and osv is None:
        return "N/A"
    sc_str = f"{sc:.1f}" if sc is not None else "-"
    osv_str = str(osv) if osv is not None else "-"
    return f"{sc_str}/{osv_str}"


def _fmt_license(lic: str) -> str:
    clean = lic.replace("|", "/").strip()
    replacements = {
        "BSD-3-Clause": "BSD-3",
        "BSD-2-Clause": "BSD-2",
        "Apache-2.0": "Apache2",
        "AGPL-3.0-only": "AGPL3",
        "AGPL-3.0-or-later": "AGPL3+",
        "AGPL-3.0": "AGPL3",
        "GPL-3.0-only": "GPL3",
        "GPL-3.0-or-later": "GPL3+",
        "GPL-3.0": "GPL3",
        "LGPL-3.0-only": "LGPL3",
        "MPL-2.0": "MPL2",
        "non-standard": "Custom",
    }
    short = replacements.get(clean, clean)
    return short[:10]


def _fmt_mode(mode: str) -> str:
    return {
        "Package": "Pkg",
        "Docker": "Docker",
        "CLI": "CLI",
        "Firmware": "FW",
        "Source-Only": "Src",
    }.get(mode, mode[:6])


def _sanitize_cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ").strip()


def _truncate(text: str, limit: int) -> str:
    clean = _sanitize_cell(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)] + "…"


def _build_footer(warnings: list[str], max_footer_chars: int = 160) -> str:
    if not warnings:
        return ""
    unique = list(dict.fromkeys(w.strip() for w in warnings if w and w.strip()))
    if not unique:
        return ""
    raw = "Warn: " + ", ".join(unique)
    if len(raw) > max_footer_chars:
        raw = raw[: max(10, max_footer_chars - 1)] + "…"
    return "\n" + raw


def _render_variant(
    result: AuditResult,
    ref_now: datetime,
    *,
    target_limit: int,
    include_flags: bool,
    include_push: bool,
    max_footer_chars: int,
    max_chars: int,
) -> tuple[str, int]:
    """Render a table variant without EVER truncating owner/repo slugs.

    Returns (rendered_text, distinct_targets_included).
    """
    cols = ["Target", "Repo", "Sc", "★/DL", "Mode"]
    align = ["---", "---", "---:", "---", "---"]
    if include_push:
        cols.append("Push")
        align.append("---")
    cols.extend(["Sec", "Lic"])
    align.extend(["---", "---"])
    if include_flags:
        cols.append("Flags")
        align.append("---")

    header = "|" + "|".join(cols) + "|\n|" + "|".join(align) + "|"
    footer = _build_footer(result.warnings, max_footer_chars=max_footer_chars)

    def _row_for(target_name: str, item: ScoredRepo | None) -> str:
        t_cell = _truncate(target_name, target_limit)
        if item is None:
            cells = [t_cell, "(none)", "-", "-", "-"]
            if include_push:
                cells.append("-")
            cells.extend(["-", "-"])
            if include_flags:
                cells.append("-")
            return "|" + "|".join(cells) + "|"

        # Repo slug is NEVER truncated.
        repo_cell = _sanitize_cell(item.repo.full_name)
        stars_dl = f"{_fmt_num(item.repo.stars)}/{_fmt_num(item.package.downloads_monthly)}"
        cells = [
            t_cell,
            repo_cell,
            str(round(item.score.total)),
            stars_dl,
            _fmt_mode(item.integration_mode),
        ]
        if include_push:
            cells.append(_fmt_age(item.repo.pushed_at, ref_now))
        cells.extend([_fmt_sec(item), _fmt_license(item.effective_license)])
        if include_flags:
            cells.append(_format_compact_flags(item.flags))
        return "|" + "|".join(cells) + "|"

    # Round-robin prioritize rank 0 across all targets, then rank 1, etc.
    target_rows: list[tuple[int, int, str]] = []
    for t_idx, target_res in enumerate(result.results):
        if not target_res.top_repos:
            target_rows.append((0, t_idx, _row_for(target_res.target_name, None)))
        else:
            for r_idx, scored in enumerate(target_res.top_repos):
                target_rows.append(
                    (r_idx, t_idx, _row_for(target_res.target_name, scored))
                )

    prioritized = sorted(target_rows, key=lambda x: (x[0], x[1]))
    selected: list[tuple[int, int, str]] = []
    current_len = len(header) + len(footer)

    for entry in prioritized:
        row_cost = 1 + len(entry[2])
        if current_len + row_cost <= max_chars:
            selected.append(entry)
            current_len += row_cost

    selected.sort(key=lambda x: (x[1], x[0]))
    distinct_targets = len({entry[1] for entry in selected})
    lines = [header, *(entry[2] for entry in selected)]
    body = "\n".join(lines) + footer
    return body, distinct_targets


def format_audit_markdown(
    result: AuditResult,
    max_chars: int = 1800,
    now: datetime | None = None,
) -> str:
    """Render compact Markdown table strictly <= max_chars without ever truncating Repo slugs."""
    ref_now = now or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    total_targets = len(result.results)
    # Progressive column/target compression before ever dropping a target's #1 repo.
    variants = [
        (12, True, True, 160),
        (8, True, True, 120),
        (8, False, True, 100),
        (8, False, False, 80),
        (6, False, False, 0),
    ]

    best_body = ""
    best_coverage = -1
    for target_limit, include_flags, include_push, footer_limit in variants:
        body, coverage = _render_variant(
            result,
            ref_now,
            target_limit=target_limit,
            include_flags=include_flags,
            include_push=include_push,
            max_footer_chars=footer_limit,
            max_chars=max_chars,
        )
        if coverage > best_coverage:
            best_body = body
            best_coverage = coverage
        if coverage >= total_targets and len(body) <= max_chars:
            return body

    return best_body


def format_prompt_output(
    result: AuditResult,
    max_chars: int = 1800,
    now: datetime | None = None,
) -> str:
    """Render compact table wrapped with a 2-line universal prompt header."""
    table_budget = max(400, max_chars - len(_PROMPT_HEADER))
    table = format_audit_markdown(result, max_chars=table_budget, now=now)
    return _PROMPT_HEADER + table


def format_human_markdown(
    result: AuditResult,
    now: datetime | None = None,
) -> str:
    """Render a readable Markdown report with full GitHub URLs and descriptions."""
    ref_now = now or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    lines: list[str] = ["# CopyRepo Audit Report"]
    stack_label = result.request.stack or "any"
    lines.append(
        f"- Stack: `{stack_label}` | Top-K: `{result.request.top_k}` "
        f"| Allow AGPL: `{result.request.allow_agpl}` | Prefer Docker: `{result.request.prefer_docker}`"
    )
    lines.append("")

    for target_res in result.results:
        lines.append(
            f"## {target_res.target_name} (evaluated: {target_res.candidates_evaluated})"
        )
        if not target_res.top_repos:
            lines.append("- No repositories passed filters.")
            lines.append("")
            continue

        for rank, item in enumerate(target_res.top_repos, start=1):
            desc = _sanitize_cell(item.repo.description or "No description provided.")
            if len(desc) > 140:
                desc = desc[:139] + "…"
            flags_str = f" | Flags: `{', '.join(item.flags)}`" if item.flags else ""
            lines.append(
                f"{rank}. **[{item.repo.full_name}]({item.repo.html_url})** — "
                f"Score **{round(item.score.total)}/100** "
                f"(★ {_fmt_num(item.repo.stars)}, DL/mo {_fmt_num(item.package.downloads_monthly)}, "
                f"Mode `{item.integration_mode}`, Push `{_fmt_age(item.repo.pushed_at, ref_now)}`, "
                f"Sec `{_fmt_sec(item)}`, Lic `{item.effective_license}`{flags_str})"
            )
            lines.append(f"   - {desc}")
        lines.append("")

    if result.warnings:
        unique = list(dict.fromkeys(result.warnings))
        lines.append(f"**Warnings:** {', '.join(unique)}")

    return "\n".join(lines).rstrip()


def format_json_output(result: AuditResult) -> str:
    """Serialize full structured AuditResult to formatted JSON."""
    return result.model_dump_json(indent=2)

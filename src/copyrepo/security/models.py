"""Pydantic v2 contracts for the deterministic CopyRepo static security scanner."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "low", "medium", "high", "critical"]
Verdict = Literal["Sin señales", "Revisar", "Peligroso"]

SEVERITY_ORDER: tuple[Severity, ...] = ("info", "low", "medium", "high", "critical")
SEVERITY_RANK: dict[str, int] = {name: idx for idx, name in enumerate(SEVERITY_ORDER)}


def lower_severity(severity: Severity) -> Severity:
    """Drop severity by one level (used for tests/ and fixtures/ contexts)."""
    idx = SEVERITY_RANK.get(severity, 0)
    return SEVERITY_ORDER[max(0, idx - 1)]


class ResolvedTarget(BaseModel):
    """Normalized GitHub repository / skill location extracted from a URL."""

    original_url: str
    source_kind: Literal["github_repo", "github_path", "skills_sh"]
    owner: str
    repo: str
    ref: str | None = None
    subpath: str | None = None
    skill_slug: str | None = None
    commit_sha: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


class ScanFinding(BaseModel):
    """Single deterministic static analysis finding."""

    id: str
    severity: Severity
    category: str
    file: str
    line: int = Field(default=1, ge=1)
    message: str
    excerpt: str = ""
    engine: str = "copyrepo-static"


class BinaryArtifact(BaseModel):
    """Read-only inventory entry for a binary file discovered inside quarantine."""

    file: str
    size_bytes: int = Field(ge=0)
    sha256: str
    virustotal_url: str


class EngineStatus(BaseModel):
    """Execution status of a built-in or optional scanning engine."""

    name: str
    status: Literal["ran", "skipped", "error"]
    detail: str = ""


class ScanReport(BaseModel):
    """Consolidated static security scan report for a repository or skill."""

    target: ResolvedTarget
    risk_score: int = Field(ge=0, le=100)
    verdict: Verdict
    files_scanned: int = Field(default=0, ge=0)
    findings: list[ScanFinding] = Field(default_factory=list)
    hygiene_findings: list[ScanFinding] = Field(default_factory=list)
    binaries: list[BinaryArtifact] = Field(default_factory=list)
    skill_domains: list[str] = Field(default_factory=list)
    engines: list[EngineStatus] = Field(default_factory=list)
    disclaimer: str = (
        "El análisis estático no garantiza que el código sea seguro."
    )
    warnings: list[str] = Field(default_factory=list)

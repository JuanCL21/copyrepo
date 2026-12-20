"""Pydantic v2 input/output contracts and normalized repository metric schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

IntegrationMode = Literal["Package", "Docker", "CLI", "Firmware", "Source-Only"]
AuditProfile = Literal["library", "app", "hardware"]


class CapabilityTarget(BaseModel):
    """Single capability to audit with 1-3 short English search synonym queries."""

    name: str = Field(..., min_length=1, max_length=64)
    queries: list[str] = Field(..., min_length=1, max_length=3)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Capability target name must not be empty.")
        return cleaned

    @field_validator("queries")
    @classmethod
    def _clean_queries(cls, values: list[str]) -> list[str]:
        cleaned = [q.strip() for q in values if q and q.strip()]
        if not cleaned:
            raise ValueError("At least one non-empty query string is required.")
        if len(cleaned) > 3:
            raise ValueError("At most 3 synonym queries are allowed per target.")
        return cleaned


class AuditRequest(BaseModel):
    """Batch request for auditing 1-5 capabilities in a single call."""

    targets: list[CapabilityTarget] = Field(..., min_length=1, max_length=5)
    stack: str | None = Field(
        default=None,
        max_length=40,
        description="Target language or runtime stack (e.g., python, typescript, go, rust, cpp).",
    )
    profile: AuditProfile = Field(default="library")
    allow_agpl: bool = Field(default=False)
    prefer_docker: bool = Field(default=False)
    top_k: int = Field(default=3, ge=1, le=5)
    min_stars: int = Field(default=20, ge=0)
    max_age_days: int = Field(default=540, ge=1)
    include_archived: bool = Field(default=False)
    use_cache: bool = Field(default=True)

    @field_validator("stack")
    @classmethod
    def _clean_stack(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None


class RepoHygiene(BaseModel):
    """Root-level repository signals detected via lightweight file probing."""

    has_dockerfile: bool = False
    has_compose: bool = False
    has_ci: bool = False
    has_license_file: bool = False
    has_package_manifest: bool = False
    has_cli_markers: bool = False
    has_firmware_markers: bool = False
    root_files: list[str] = Field(default_factory=list)


class RepoCandidate(BaseModel):
    """Normalized GitHub repository metadata."""

    full_name: str
    html_url: str
    description: str | None = None
    language: str | None = None
    stars: int = Field(default=0, ge=0)
    forks: int = Field(default=0, ge=0)
    open_issues: int = Field(default=0, ge=0)
    subscribers_count: int | None = Field(default=None, ge=0)
    contributors_count: int | None = Field(default=None, ge=0)
    has_release_assets: bool = False
    archived: bool = False
    disabled: bool = False
    default_branch: str = "main"
    license_spdx: str | None = None
    pushed_at: datetime | None = None
    created_at: datetime | None = None
    topics: list[str] = Field(default_factory=list)
    hygiene: RepoHygiene = Field(default_factory=RepoHygiene)

    @model_validator(mode="before")
    @classmethod
    def _normalize_count_aliases(cls, data: object) -> object:
        if isinstance(data, dict):
            updated = dict(data)
            if "forks" not in updated and "forks_count" in updated:
                updated["forks"] = updated["forks_count"]
            if "open_issues" not in updated and "open_issues_count" in updated:
                updated["open_issues"] = updated["open_issues_count"]
            return updated
        return data

    @property
    def forks_count(self) -> int:
        return self.forks

    @property
    def open_issues_count(self) -> int:
        return self.open_issues


class SecurityMetrics(BaseModel):
    """Security and license signals fetched from deps.dev."""

    scorecard_score: float | None = Field(default=None, ge=0.0, le=10.0)
    osv_critical_count: int | None = Field(default=None, ge=0)
    osv_high_count: int | None = Field(default=None, ge=0)
    osv_total_count: int | None = Field(default=None, ge=0)
    depsdev_license: str | None = None


class PackageMetrics(BaseModel):
    """Package registry mapping and adoption metrics from ecosyste.ms."""

    ecosystem: str | None = None
    package_name: str | None = None
    downloads_monthly: int | None = Field(default=None, ge=0)
    dependent_repos_count: int | None = Field(default=None, ge=0)
    latest_release_at: datetime | None = None
    registry_url: str | None = None


class ScoreBreakdown(BaseModel):
    """Deterministic 0-100 weighted rubric breakdown (35/30/20/15)."""

    maintenance: float = Field(ge=0.0, le=35.0)
    adoption: float = Field(ge=0.0, le=30.0)
    integration_fit: float = Field(ge=0.0, le=20.0)
    legal_security: float = Field(ge=0.0, le=15.0)
    total: float = Field(ge=0.0, le=100.0)


class ScoredRepo(BaseModel):
    """Fully enriched and scored candidate repository."""

    target_name: str
    repo: RepoCandidate
    security: SecurityMetrics = Field(default_factory=SecurityMetrics)
    package: PackageMetrics = Field(default_factory=PackageMetrics)
    integration_mode: IntegrationMode = "Source-Only"
    effective_license: str = "N/A"
    agpl_flagged: bool = False
    score: ScoreBreakdown
    flags: list[str] = Field(default_factory=list)


class TargetAuditResult(BaseModel):
    """Audit outcome for a single capability target."""

    target_name: str
    queries_used: list[str]
    candidates_evaluated: int = 0
    top_repos: list[ScoredRepo] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AuditResult(BaseModel):
    """Consolidated batch audit output across all requested targets."""

    request: AuditRequest
    results: list[TargetAuditResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    markdown: str = ""

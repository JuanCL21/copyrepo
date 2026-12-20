"""Optional external static security engines (YARA, Defender, GuardDog).

None of these engines are mandatory; missing tools degrade cleanly to status='skipped'.
Subprocesses are ONLY ever invoked on the quarantine directory path as a passive argument,
never executing any file from the analyzed repository.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from copyrepo.security.models import EngineStatus, ScanFinding, Severity

_RULES_DIR = Path(__file__).resolve().parent / "rules"


def _find_mpcmdrun() -> str | None:
    if sys.platform != "win32":
        return None
    direct = shutil.which("MpCmdRun.exe")
    if direct:
        return direct
    default_path = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    if default_path.is_file():
        return str(default_path)
    platform_root = Path(r"C:\ProgramData\Microsoft\Windows Defender\Platform")
    if platform_root.is_dir():
        candidates = sorted(
            (p / "MpCmdRun.exe" for p in platform_root.iterdir() if (p / "MpCmdRun.exe").is_file()),
            reverse=True,
        )
        if candidates:
            return str(candidates[0])
    return None


def run_yara_engine(scan_root: Path) -> tuple[list[ScanFinding], EngineStatus]:
    """Run in-house YARA rules over *scan_root* when optional yara-python is installed."""
    try:
        import yara  # type: ignore[import-not-found]
    except ImportError:
        return [], EngineStatus(
            name="yara",
            status="skipped",
            detail="yara-python no está instalado (opcional).",
        )

    yar_files = sorted(_RULES_DIR.glob("*.yar")) if _RULES_DIR.is_dir() else []
    if not yar_files:
        return [], EngineStatus(
            name="yara",
            status="skipped",
            detail="No se encontraron reglas *.yar.",
        )

    try:
        filepaths = {f.stem: str(f) for f in yar_files}
        compiled = yara.compile(filepaths=filepaths)
    except Exception as exc:
        return [], EngineStatus(name="yara", status="error", detail=str(exc))

    findings: list[ScanFinding] = []
    for root, dirs, files in os.walk(scan_root):
        dirs.sort()
        for fname in sorted(files):
            fpath = Path(root) / fname
            try:
                if fpath.stat().st_size > 2 * 1024 * 1024:
                    continue
                matches = compiled.match(filepath=str(fpath))
            except Exception:
                continue
            rel = fpath.relative_to(scan_root).as_posix()
            for match in matches:
                raw_sev = str(match.meta.get("severity") or "high").lower()
                sev: Severity = (
                    raw_sev if raw_sev in ("info", "low", "medium", "high") else "high"  # type: ignore[assignment]
                )
                desc = str(match.meta.get("description") or match.rule)
                findings.append(
                    ScanFinding(
                        id=f"YARA-{match.rule.upper()}",
                        severity=sev,
                        category=str(match.meta.get("category") or "yara"),
                        file=rel,
                        line=1,
                        message=desc,
                        excerpt=match.rule,
                        engine="yara",
                    )
                )

    return findings, EngineStatus(
        name="yara",
        status="ran",
        detail=f"{len(yar_files)} archivo(s) de reglas evaluados.",
    )


def run_defender_engine(
    scan_root: Path,
    *,
    enabled: bool = False,
) -> tuple[list[ScanFinding], EngineStatus]:
    """Run Microsoft Defender on the quarantine folder (opt-in --defender, Windows only)."""
    if not enabled:
        return [], EngineStatus(
            name="defender",
            status="skipped",
            detail="Desactivado (usa --defender para ejecutarlo).",
        )
    exe = _find_mpcmdrun()
    if exe is None:
        return [], EngineStatus(
            name="defender",
            status="skipped",
            detail="MpCmdRun.exe no disponible en este sistema.",
        )

    cmd = [
        exe,
        "-Scan",
        "-ScanType",
        "3",
        "-File",
        str(scan_root),
        "-DisableRemediation",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], EngineStatus(name="defender", status="error", detail=str(exc))

    if proc.returncode == 0:
        return [], EngineStatus(name="defender", status="ran", detail="Limpio (rc=0).")
    if proc.returncode == 2:
        snippet = ((proc.stdout or "") + " " + (proc.stderr or "")).strip()[:120]
        return [
            ScanFinding(
                id="DEFENDER-THREAT",
                severity="high",
                category="malware_signature",
                file=".",
                line=1,
                message="Microsoft Defender detectó una posible amenaza en la cuarentena.",
                excerpt=snippet,
                engine="defender",
            )
        ], EngineStatus(name="defender", status="ran", detail="Amenaza detectada (rc=2).")

    return [], EngineStatus(
        name="defender",
        status="error",
        detail=f"MpCmdRun terminó con código {proc.returncode}.",
    )


def run_guarddog_engine(
    scan_root: Path,
    *,
    enabled: bool = False,
) -> tuple[list[ScanFinding], EngineStatus]:
    """Run GuardDog inside Docker with read-only quarantine mount (opt-in --guarddog)."""
    if not enabled:
        return [], EngineStatus(
            name="guarddog",
            status="skipped",
            detail="Desactivado (usa --guarddog para ejecutarlo).",
        )
    docker_bin = shutil.which("docker")
    if docker_bin is None:
        return [], EngineStatus(
            name="guarddog",
            status="skipped",
            detail="Docker no está disponible en PATH.",
        )

    cmd = [
        docker_bin,
        "run",
        "--rm",
        "--network",
        "none",
        "-v",
        f"{scan_root}:/scan:ro",
        "ghcr.io/datadog/guarddog:latest",
        "pypi",
        "scan",
        "/scan",
        "--output-format",
        "json",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], EngineStatus(name="guarddog", status="error", detail=str(exc))

    if proc.returncode not in (0, 1):
        return [], EngineStatus(
            name="guarddog",
            status="error",
            detail=f"GuardDog Docker salió con código {proc.returncode}.",
        )

    findings: list[ScanFinding] = []
    try:
        payload: dict[str, Any] = json.loads(proc.stdout or "{}")
        results = payload.get("results") or {}
        if isinstance(results, dict):
            for rule_name, entries in results.items():
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    findings.append(
                        ScanFinding(
                            id=f"GUARDDOG-{str(rule_name).upper()}",
                            severity="high",
                            category="guarddog",
                            file=str(entry.get("location") or "."),
                            line=1,
                            message=str(entry.get("message") or rule_name)[:160],
                            excerpt=str(entry.get("code") or "")[:120],
                            engine="guarddog",
                        )
                    )
    except ValueError:
        pass

    return findings, EngineStatus(
        name="guarddog",
        status="ran",
        detail=f"Escaneo completado ({len(findings)} hallazgo(s)).",
    )

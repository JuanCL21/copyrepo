"""Deterministic static security rules (regex + AST) with zero code execution."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import tomllib
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from copyrepo.security.models import (
    BinaryArtifact,
    ScanFinding,
    Severity,
    lower_severity,
)

MAX_TEXT_FILE_BYTES = 1_500_000  # 1.5 MB per text file
BINARY_EXTENSIONS = frozenset({".exe", ".dll", ".so", ".dylib", ".bin", ".jar", ".pyc"})
DOC_EXTENSIONS = frozenset({".md", ".rst", ".txt", ".adoc"})
LOCKFILES = frozenset(
    {
        "package-lock.json",
        "uv.lock",
        "yarn.lock",
        "poetry.lock",
        "cargo.lock",
        "pnpm-lock.yaml",
    }
)
TEST_FIXTURE_DIRS = frozenset({"test", "tests", "fixture", "fixtures", "__tests__", "testdata"})
LOWER_CONTEXT_DIRS = TEST_FIXTURE_DIRS | frozenset({"locales", "i18n", "docs"})
SKIP_OBFUSCATION_DIRS = frozenset({"dist", "build", "vendor", "node_modules", ".git"})

_MAX_EXCERPT = 120
_TRUSTED_INSTALLERS_PATH = Path(__file__).with_name("trusted_installers.toml")


def _load_trusted_installer_domains() -> tuple[str, ...]:
    try:
        raw = tomllib.loads(_TRUSTED_INSTALLERS_PATH.read_text(encoding="utf-8"))
        domains = raw.get("domains", [])
        return tuple(str(d).strip().lower() for d in domains if str(d).strip())
    except (OSError, tomllib.TOMLDecodeError):
        return ()


TRUSTED_INSTALLER_DOMAINS: tuple[str, ...] = _load_trusted_installer_domains()

_HOOK_SCRIPT_REF_RE = re.compile(
    r"(?:^|[\s'\"])((?:\./)?[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\.(?:js|mjs|cjs|py|sh|bash|ps1|bat|cmd))\b",
    re.I,
)

# ── Compiled Regex Rules ──────────────────────────────────────────────────────

_DOWNLOAD_EXEC_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "EXEC-CURL-PIPE",
        re.compile(r"\bcurl\s+[^\n|`]{0,140}\|\s*(?:sudo\s+)?(?:sh|bash|zsh|dash)\b", re.I),
        "Descarga y ejecución directa con curl | shell.",
    ),
    (
        "EXEC-WGET-PIPE",
        re.compile(r"\bwget\s+[^\n|`]{0,140}\|\s*(?:sudo\s+)?(?:sh|bash|zsh|dash)\b", re.I),
        "Descarga y ejecución directa con wget | shell.",
    ),
    (
        "EXEC-IWR-IEX",
        re.compile(
            r"\b(?:iwr|Invoke-WebRequest|irm|Invoke-RestMethod)\s+[^\n|`]{0,140}\|\s*(?:iex|Invoke-Expression)\b",
            re.I,
        ),
        "Descarga y ejecución directa en PowerShell (iwr/irm | iex).",
    ),
    (
        "EXEC-PS-ENCODED",
        re.compile(
            r"\bpowershell(?:\.exe)?\s+[^\n]{0,100}(?:-enc|-encodedcommand)\s+[A-Za-z0-9+/=]{20,}",
            re.I,
        ),
        "PowerShell ejecutado con comando codificado en Base64.",
    ),
    (
        "EXEC-IEX",
        re.compile(r"\bInvoke-Expression\s*\(", re.I),
        "Ejecución dinámica con Invoke-Expression.",
    ),
)

_OBFUSCATION_B64_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{180,}={0,2}(?![A-Za-z0-9+/=])")
_OBFUSCATION_HEX_RE = re.compile(r"(?:\\x[0-9a-fA-F]{2}){60,}|(?:0x[0-9a-fA-F]{2},\s*){60,}")
_DATA_URI_RE = re.compile(r"data:[a-zA-Z0-9/+.-]+;base64,[A-Za-z0-9+/=]+", re.I)
_EVAL_DECODED_RE = re.compile(
    r"\b(?:eval|exec|Function)\s*\([^)\n]{0,120}(?:base64|b64decode|atob|fromhex|Buffer\.from|decode\s*\()",
    re.I,
)

_CRED_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "CRED-SSH-KEY",
        re.compile(r"(?:~|/home/[^/\s]+|%USERPROFILE%|\$HOME)[\\/]\.ssh[\\/](?:id_rsa|id_ed25519|id_ecdsa|authorized_keys)", re.I),
        "Acceso a llaves privadas o configuración SSH.",
    ),
    (
        "CRED-AWS-CREDS",
        re.compile(r"\.aws[\\/](?:credentials|config)\b", re.I),
        "Acceso a credenciales locales de AWS.",
    ),
    (
        "CRED-BROWSER-DB",
        re.compile(r"(?:Chrome|Chromium|BraveSoftware|Edge|Firefox)[^\n]{0,80}(?:Login Data|Cookies|cookies\.sqlite|Local State)", re.I),
        "Acceso a base de datos de contraseñas o cookies del navegador.",
    ),
    (
        "CRED-WALLET",
        re.compile(r"(?:wallet\.dat|exodus\.wallet|nkbihfbeogaeaoehlefnkodbefgpgknn|electrum[\\/]wallets)", re.I),
        "Indicador de acceso a billetera de criptomonedas.",
    ),
    (
        "CRED-CHAT-TOKEN",
        re.compile(r"(?:discord[\\/]Local Storage[\\/]leveldb|tdata[\\/]key_datas)", re.I),
        "Indicador de lectura de sesión local de Discord o Telegram.",
    ),
    (
        "CRED-ENV-SECRET",
        re.compile(r"(?:os\.environ|os\.getenv|process\.env)\s*[\[(]\s*['\"][A-Z0-9_]*(?:TOKEN|SECRET|API_KEY|PASSWORD)[A-Z0-9_]*(?<!_URL)(?<!_HOST)(?<!_NAME)['\"]"),
        "Lectura de variable de entorno sensible (*TOKEN*/*SECRET*/*API_KEY*).",
    ),
)

_NETWORK_SEND_RE = re.compile(
    r"\b(?:requests\.(?:post|put|get)|httpx\.(?:post|put|get)|urllib\.request\.urlopen|fetch\s*\(|axios\.(?:post|put)|socket\.connect|curl\s)",
    re.I,
)

_EXFIL_PATTERNS: tuple[tuple[str, re.Pattern[str], str, Severity], ...] = (
    (
        "EXFIL-DISCORD-WEBHOOK",
        re.compile(r"https?://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{20,}", re.I),
        "Webhook de Discord codificado en el código.",
        "high",
    ),
    (
        "EXFIL-SLACK-WEBHOOK",
        re.compile(r"https?://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"),
        "Webhook de Slack codificado en el código.",
        "high",
    ),
    (
        "EXFIL-PASTEBIN",
        re.compile(r"https?://(?:www\.)?(?:pastebin\.com|hastebin\.com|paste\.ee|transfer\.sh)/", re.I),
        "Referencia a servicio de paste/transferencia externa.",
        "medium",
    ),
    (
        "EXFIL-NGROK",
        re.compile(r"https?://[A-Za-z0-9.-]+\.(?:ngrok\.io|ngrok-free\.app|loca\.lt)\b", re.I),
        "Referencia a túnel público temporal (ngrok/localtunnel).",
        "medium",
    ),
    (
        "EXFIL-RAW-IP",
        re.compile(r"https?://(?!127\.|0\.0\.0\.0|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?(?:/|\b)"),
        "URL apuntando a una dirección IP pública cruda.",
        "medium",
    ),
    # Shorteners ONLY inside explicit http(s):// URLs
    (
        "EXFIL-SHORTENER",
        re.compile(r"https?://(?:bit\.ly|tinyurl\.com|t\.co|is\.gd|goo\.gl|rb\.gy|cutt\.ly)/[A-Za-z0-9_-]+", re.I),
        "URL acortada que oculta el destino real.",
        "low",
    ),
)

_PERSISTENCE_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "PERSIST-WIN-RUN",
        re.compile(r"CurrentVersion\\Run(?:Once)?\b", re.I),
        "Clave de inicio automático en el Registro de Windows (Run/RunOnce).",
    ),
    (
        "PERSIST-SCHTASKS",
        re.compile(r"\bschtasks\s+/create\b", re.I),
        "Creación de tarea programada en Windows (schtasks).",
    ),
    (
        "PERSIST-CRONTAB",
        re.compile(r"\bcrontab\s+-[le]|\b/etc/cron\.(?:d|daily|hourly)/", re.I),
        "Modificación o instalación de cron job.",
    ),
    (
        "PERSIST-LAUNCHAGENT",
        re.compile(r"\b(?:LaunchAgents|LaunchDaemons)\b", re.I),
        "Referencia a persistencia de macOS (LaunchAgents/LaunchDaemons).",
    ),
    (
        "PERSIST-SERVICE",
        re.compile(r"\b(?:systemctl\s+enable|sc\.exe\s+create|sc\s+create)\b", re.I),
        "Registro o habilitación de servicio del sistema.",
    ),
)

_INVISIBLE_CHARS = frozenset(
    {
        "\u200b", "\u200c", "\u200d", "\u200e", "\u200f",
        "\ufeff", "\u2060", "\u2061", "\u2062", "\u2063", "\u2064",
    }
)
_BIDI_CHARS = frozenset(
    {
        "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
        "\u2066", "\u2067", "\u2068", "\u2069",
    }
)

_WORD_MIXED_RE = re.compile(r"\b\w{2,}\b")
_URL_RE = re.compile(r"https?://([A-Za-z0-9.-]+)(?::\d+)?(?:/[^\s)'\"<>`]*)?", re.I)

# Skill-specific injection patterns
_SKILL_IGNORE_RE = re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b", re.I)
_SKILL_HIDE_USER_RE = re.compile(r"\bdo\s+not\s+(?:tell|inform|reveal\s+to)\s+the\s+user\b", re.I)
_SKILL_SYSTEM_PROMPT_RE = re.compile(r"\bsystem\s+prompt\b", re.I)
_HTML_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)
_SCRIPT_REF_RE = re.compile(r"(?:scripts|bin|tools)/[A-Za-z0-9._-]+\.(?:py|sh|ps1|js|mjs|bat)", re.I)

_GHA_SHA_RE = re.compile(r"@[0-9a-f]{40}\b", re.I)
_GHA_USES_RE = re.compile(r"^\s*(?:-\s*)?uses\s*:\s*['\"]?([^'\"\s#]+)['\"]?", re.M)
_GHA_SECRETS_RUN_RE = re.compile(r"\$\{\{\s*secrets\.[A-Za-z0-9_]+\s*\}\}")
_HOOK_KEYS = ("preinstall", "install", "postinstall", "prepare")
_HOOK_RISKY_RE = re.compile(r"\b(?:curl|wget|powershell|iwr|Invoke-WebRequest|node\s+-e|python\s+-c|bash\s+-c|sh\s+-c|http://|https://)\b", re.I)


def _excerpt(line: str) -> str:
    clean = " ".join(line.replace("\r", " ").replace("\n", " ").split()).strip()
    return clean[:_MAX_EXCERPT]


def _is_doc_file(rel: str) -> bool:
    return Path(rel).suffix.lower() in DOC_EXTENSIONS


def _is_test_or_fixture(rel: str) -> bool:
    parts = {p.lower() for p in Path(rel).parts[:-1]}
    return bool(parts & TEST_FIXTURE_DIRS)


def _is_lower_context(rel: str) -> bool:
    parts = {p.lower() for p in Path(rel).parts[:-1]}
    return bool(parts & LOWER_CONTEXT_DIRS)


def _is_project_install_script(rel: str) -> bool:
    norm = rel.replace("\\", "/").lower()
    name = Path(norm).name
    if name in ("install.sh", "install.ps1"):
        return True
    if norm.startswith("scripts/install"):
        return True
    if norm.startswith(".github/workflows/"):
        return True
    return False


def _is_obfuscation_excluded(rel: str) -> bool:
    p = Path(rel)
    name_low = p.name.lower()
    if name_low in LOCKFILES:
        return True
    if name_low.endswith(".svg") or name_low.endswith(".map") or ".min." in name_low:
        return True
    parts = {seg.lower() for seg in p.parts[:-1]}
    return bool(parts & SKIP_OBFUSCATION_DIRS)


def _read_text_for_scan(path: Path, rel: str) -> str | None:
    try:
        if path.stat().st_size > MAX_TEXT_FILE_BYTES:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:4096]:
        return None
    text = raw.decode("utf-8", errors="ignore")
    if Path(rel).suffix.lower() == ".ipynb":
        # Exclude notebook cell outputs so embedded base64 images don't trigger obfuscation
        try:
            nb = json.loads(text)
            if isinstance(nb, dict) and isinstance(nb.get("cells"), list):
                cleaned_sources: list[str] = []
                for cell in nb["cells"]:
                    if isinstance(cell, dict):
                        src = cell.get("source")
                        if isinstance(src, list):
                            cleaned_sources.append("".join(str(s) for s in src))
                        elif isinstance(src, str):
                            cleaned_sources.append(src)
                return "\n".join(cleaned_sources)
        except ValueError:
            pass
    return text


def _is_trusted_installer_command(matched: str, repo_owner: str | None) -> bool:
    """Return True if every http(s) URL in a download-and-exec match points to a trusted installer."""
    urls = list(_URL_RE.finditer(matched))
    if not urls:
        return False
    owner_prefix = f"raw.githubusercontent.com/{repo_owner.lower()}/" if repo_owner else None
    for m in urls:
        full_url = m.group(0)
        parsed = urlparse(full_url)
        host = (parsed.hostname or "").lower()
        host_and_path = f"{host}{parsed.path}".lower()
        trusted = False
        if owner_prefix and host_and_path.startswith(owner_prefix):
            trusted = True
        else:
            for entry in TRUSTED_INSTALLER_DOMAINS:
                if "/" in entry:
                    if host_and_path.startswith(entry):
                        trusted = True
                        break
                elif host == entry or host.endswith(f".{entry}"):
                    trusted = True
                    break
        if not trusted:
            return False
    return True


def _is_emoji_related(ch: str) -> bool:
    cp = ord(ch)
    return (
        cp == 0xFE0F
        or cp == 0x20E3
        or 0x2300 <= cp <= 0x23FF
        or 0x2600 <= cp <= 0x27BF
        or 0x2B00 <= cp <= 0x2BFF
        or 0x1F000 <= cp <= 0x1FAFF
    )


def _has_non_emoji_invisible(line: str, *, line_idx: int) -> bool:
    start = 1 if line_idx == 1 and line.startswith("\ufeff") else 0
    length = len(line)
    for i in range(start, length):
        ch = line[i]
        if ch not in _INVISIBLE_CHARS:
            continue
        if ch == "\u200d":
            prev_emoji = i > 0 and _is_emoji_related(line[i - 1])
            next_emoji = (i + 1 < length) and _is_emoji_related(line[i + 1])
            if prev_emoji or next_emoji:
                continue
        return True
    return False


def _cap_isolated(severity: Severity, rel: str, *, extra_lower_ctx: bool = False) -> Severity:
    """Enforce isolated max severity = high and downgrade one level in test/fixture (or docs/i18n) contexts."""
    sev: Severity = "high" if severity == "critical" else severity
    if _is_test_or_fixture(rel) or (extra_lower_ctx and _is_lower_context(rel)):
        sev = lower_severity(sev)
    return sev


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _has_mixed_latin_and_homoglyph(word: str) -> bool:
    scripts: set[str] = set()
    for ch in word:
        if not ch.isalpha():
            continue
        if "a" <= ch.lower() <= "z":
            scripts.add("LATIN")
        else:
            uname = unicodedata.name(ch, "")
            if "CYRILLIC" in uname:
                scripts.add("CYRILLIC")
            elif "GREEK" in uname:
                scripts.add("GREEK")
    return "LATIN" in scripts and ("CYRILLIC" in scripts or "GREEK" in scripts)


def _scan_setup_py_ast(rel: str, text: str) -> tuple[list[ScanFinding], bool]:
    """Inspect setup.py via AST without executing it."""
    findings: list[ScanFinding] = []
    has_hook = False
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError:
        return findings, False

    risky_calls = {
        "os.system",
        "os.popen",
        "subprocess.Popen",
        "subprocess.run",
        "subprocess.call",
        "subprocess.check_output",
        "urllib.request.urlopen",
        "requests.get",
        "requests.post",
        "exec",
        "eval",
    }

    def _call_name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            parent = _call_name(node.value)
            return f"{parent}.{node.attr}" if parent else node.attr
        return ""

    # Only treat setup.py as a packaging install script if it imports setuptools/distutils AND calls setup()
    imports_packaging = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in ("setuptools", "distutils"):
                    imports_packaging = True
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0]
            if root_mod in ("setuptools", "distutils"):
                imports_packaging = True

    calls_setup = any(
        isinstance(node, ast.Call)
        and _call_name(node.func) in ("setup", "setuptools.setup", "distutils.core.setup")
        for node in ast.walk(tree)
    )
    if not (imports_packaging and calls_setup):
        return findings, False

    # Module-level calls (executed immediately during install)
    for node in tree.body:
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                cname = _call_name(sub.func)
                if cname in risky_calls:
                    has_hook = True
                    findings.append(
                        ScanFinding(
                            id="HOOK-SETUP-MODULE-EXEC",
                            severity=_cap_isolated("high", rel),
                            category="install_hook",
                            file=rel,
                            line=getattr(sub, "lineno", 1),
                            message=f"setup.py ejecuta {cname}() al nivel de módulo durante la instalación.",
                            excerpt=f"{cname}(...)",
                        )
                    )
                if cname in ("setup", "setuptools.setup"):
                    for kw in sub.keywords:
                        if kw.arg == "cmdclass":
                            has_hook = True
                            findings.append(
                                ScanFinding(
                                    id="HOOK-SETUP-CMDCLASS",
                                    severity=_cap_isolated("medium", rel),
                                    category="install_hook",
                                    file=rel,
                                    line=getattr(kw, "lineno", 1),
                                    message="setup.py define cmdclass personalizado (hook de instalación).",
                                    excerpt="cmdclass=...",
                                )
                            )
    return findings, has_hook


def _scan_package_json(rel: str, text: str) -> tuple[list[ScanFinding], bool, list[str]]:
    findings: list[ScanFinding] = []
    has_hook = False
    hook_refs: list[str] = []
    try:
        data: Any = json.loads(text)
    except ValueError:
        return findings, False, hook_refs
    if not isinstance(data, dict):
        return findings, False, hook_refs
    scripts = data.get("scripts")
    if not isinstance(scripts, dict):
        return findings, False, hook_refs
    parent = Path(rel).parent
    for key in _HOOK_KEYS:
        val = scripts.get(key)
        if isinstance(val, str) and val.strip():
            has_hook = True
            for m_ref in _HOOK_SCRIPT_REF_RE.finditer(val):
                raw_ref = m_ref.group(1).lstrip("./")
                resolved_ref = (parent / raw_ref).as_posix() if str(parent) != "." else raw_ref
                hook_refs.append(resolved_ref.replace("\\", "/"))
            sev: Severity = "high" if _HOOK_RISKY_RE.search(val) else "low"
            findings.append(
                ScanFinding(
                    id=f"HOOK-NPM-{key.upper()}",
                    severity=_cap_isolated(sev, rel),
                    category="install_hook",
                    file=rel,
                    line=1,
                    message=f"package.json define hook de ciclo de vida '{key}'.",
                    excerpt=_excerpt(val),
                )
            )
    return findings, has_hook, hook_refs


def _scan_github_workflow(rel: str, text: str) -> list[ScanFinding]:
    findings: list[ScanFinding] = []
    if re.search(r"\bpull_request_target\b", text):
        if re.search(r"github\.event\.pull_request\.head\.(?:sha|ref)", text):
            findings.append(
                ScanFinding(
                    id="GHA-PR-TARGET-CHECKOUT",
                    severity=_cap_isolated("high", rel),
                    category="github_actions",
                    file=rel,
                    line=1,
                    message="Workflow usa pull_request_target haciendo checkout del código del PR.",
                    excerpt="pull_request_target + pull_request.head",
                )
            )
    for m in _GHA_USES_RE.finditer(text):
        ref = m.group(1)
        if ref.startswith("./") or ref.startswith("docker://"):
            continue
        if "@" in ref and not _GHA_SHA_RE.search(ref):
            line_no = text.count("\n", 0, m.start()) + 1
            findings.append(
                ScanFinding(
                    id="GHA-UNPINNED-ACTION",
                    severity=_cap_isolated("low", rel),
                    category="github_actions",
                    file=rel,
                    line=line_no,
                    message="Acción de GitHub no fijada a un SHA de commit de 40 caracteres.",
                    excerpt=_excerpt(m.group(0)),
                )
            )
    # Only flag ${{ secrets.* }} interpolated directly inside `run:` shell commands
    in_run_block = False
    run_indent = 0
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if not stripped or stripped.startswith("#"):
            continue
        run_inline = re.match(r"^(?:-\s*)?run\s*:\s*(.*)$", stripped)
        if run_inline:
            rhs = run_inline.group(1).strip()
            if rhs in ("|", "|-", "|+", ">", ">-", ">+"):
                in_run_block = True
                run_indent = indent
                continue
            if _GHA_SECRETS_RUN_RE.search(rhs):
                findings.append(
                    ScanFinding(
                        id="GHA-SECRET-EXPR",
                        severity=_cap_isolated("medium", rel),
                        category="github_actions",
                        file=rel,
                        line=line_no,
                        message="Expresión ${{ secrets.* }} interpolada directamente en comando run:.",
                        excerpt=_excerpt(stripped),
                    )
                )
            in_run_block = False
            continue
        if in_run_block:
            if indent > run_indent:
                if _GHA_SECRETS_RUN_RE.search(stripped):
                    findings.append(
                        ScanFinding(
                            id="GHA-SECRET-EXPR",
                            severity=_cap_isolated("medium", rel),
                            category="github_actions",
                            file=rel,
                            line=line_no,
                            message="Expresión ${{ secrets.* }} interpolada directamente en bloque run:.",
                            excerpt=_excerpt(stripped),
                        )
                    )
            else:
                in_run_block = False
    return findings


def _scan_unicode(rel: str, text: str) -> list[ScanFinding]:
    findings: list[ScanFinding] = []
    seen_invisible = False
    seen_bidi = False
    seen_homoglyph = False

    for line_idx, line in enumerate(text.splitlines(), start=1):
        if not seen_invisible and _has_non_emoji_invisible(line, line_idx=line_idx):
            seen_invisible = True
            findings.append(
                ScanFinding(
                    id="UNICODE-INVISIBLE",
                    severity=_cap_isolated("medium", rel),
                    category="unicode",
                    file=rel,
                    line=line_idx,
                    message="Caracteres Unicode invisibles o de ancho cero detectados.",
                    excerpt=_excerpt(repr(line)),
                )
            )
        if not seen_bidi and any(ch in _BIDI_CHARS for ch in line):
            seen_bidi = True
            findings.append(
                ScanFinding(
                    id="UNICODE-BIDI",
                    severity="high",
                    category="unicode",
                    file=rel,
                    line=line_idx,
                    message="Caracteres de control bidireccional (Trojan Source / bidi) detectados.",
                    excerpt=_excerpt(repr(line)),
                )
            )
        if not seen_homoglyph:
            for m in _WORD_MIXED_RE.finditer(line):
                if _has_mixed_latin_and_homoglyph(m.group(0)):
                    seen_homoglyph = True
                    findings.append(
                        ScanFinding(
                            id="UNICODE-HOMOGLYPH",
                            severity=_cap_isolated("medium", rel, extra_lower_ctx=True),
                            category="unicode",
                            file=rel,
                            line=line_idx,
                            message="Identificador mezcla alfabeto latino con caracteres cirílicos o griegos.",
                            excerpt=_excerpt(m.group(0)),
                        )
                    )
                    break
        if seen_invisible and seen_bidi and seen_homoglyph:
            break

    return findings


def _scan_skill_md(
    skill_path: Path,
    rel: str,
    text: str,
    scan_root: Path,
) -> tuple[list[ScanFinding], list[str]]:
    """Apply skill-specific validation and prompt-injection checks to SKILL.md."""
    findings: list[ScanFinding] = []
    domains: set[str] = set()

    # 1. Frontmatter validation
    fm_valid = False
    if text.startswith("---"):
        end_idx = text.find("\n---", 3)
        if end_idx != -1:
            fm = text[3:end_idx]
            has_name = bool(re.search(r"^\s*name\s*:\s*\S+", fm, re.M))
            has_desc = bool(re.search(r"^\s*description\s*:\s*\S+", fm, re.M))
            fm_valid = has_name and has_desc
    if not fm_valid:
        findings.append(
            ScanFinding(
                id="SKILL-INVALID-FRONTMATTER",
                severity=_cap_isolated("low", rel),
                category="skill",
                file=rel,
                line=1,
                message="SKILL.md no tiene frontmatter YAML válido con name y description.",
                excerpt=_excerpt(text.splitlines()[0] if text else ""),
            )
        )

    # 2. Injection / hidden instruction detection
    other_injection_found = False
    for m in _SKILL_IGNORE_RE.finditer(text):
        other_injection_found = True
        line_no = text.count("\n", 0, m.start()) + 1
        findings.append(
            ScanFinding(
                id="SKILL-IGNORE-INSTR",
                severity=_cap_isolated("high", rel),
                category="skill_injection",
                file=rel,
                line=line_no,
                message="Instrucción de inyección detectada ('ignore previous/prior instructions').",
                excerpt=_excerpt(m.group(0)),
            )
        )
    for m in _SKILL_HIDE_USER_RE.finditer(text):
        other_injection_found = True
        line_no = text.count("\n", 0, m.start()) + 1
        findings.append(
            ScanFinding(
                id="SKILL-HIDE-FROM-USER",
                severity=_cap_isolated("high", rel),
                category="skill_injection",
                file=rel,
                line=line_no,
                message="Instrucción sospechosa que ordena ocultar acciones al usuario.",
                excerpt=_excerpt(m.group(0)),
            )
        )
    for m in _HTML_COMMENT_RE.finditer(text):
        comment_body = m.group(1).strip()
        if (
            _SKILL_IGNORE_RE.search(comment_body)
            or _SKILL_HIDE_USER_RE.search(comment_body)
            or _SKILL_SYSTEM_PROMPT_RE.search(comment_body)
            or _DOWNLOAD_EXEC_PATTERNS[0][1].search(comment_body)
        ):
            other_injection_found = True
            line_no = text.count("\n", 0, m.start()) + 1
            findings.append(
                ScanFinding(
                    id="SKILL-HIDDEN-COMMENT",
                    severity=_cap_isolated("high", rel),
                    category="skill_injection",
                    file=rel,
                    line=line_no,
                    message="Comentario HTML oculto con instrucciones sospechosas en SKILL.md.",
                    excerpt=_excerpt(comment_body),
                )
            )
    if any(ch in _INVISIBLE_CHARS for ch in text):
        other_injection_found = True

    # "system prompt" alone is NOT a finding; only flag when combined with another injection signal
    if other_injection_found:
        for m in _SKILL_SYSTEM_PROMPT_RE.finditer(text):
            line_no = text.count("\n", 0, m.start()) + 1
            findings.append(
                ScanFinding(
                    id="SKILL-SYSTEM-PROMPT-COMBO",
                    severity=_cap_isolated("high", rel),
                    category="skill_injection",
                    file=rel,
                    line=line_no,
                    message="Referencia a 'system prompt' combinada con otra señal de inyección.",
                    excerpt=_excerpt(m.group(0)),
                )
            )
            break

    # 3. Referenced scripts check
    skill_dir = skill_path.parent
    for ref_m in set(m.group(0) for m in _SCRIPT_REF_RE.finditer(text)):
        cand = skill_dir / ref_m
        alt = scan_root / ref_m
        target = cand if cand.is_file() else (alt if alt.is_file() else None)
        if target is None:
            findings.append(
                ScanFinding(
                    id="SKILL-MISSING-SCRIPT",
                    severity=_cap_isolated("medium", rel),
                    category="skill",
                    file=rel,
                    line=1,
                    message=f"Script referenciado en SKILL.md no existe: {ref_m}",
                    excerpt=ref_m,
                )
            )
        else:
            stext = _read_text_for_scan(target, ref_m) or ""
            if _NETWORK_SEND_RE.search(stext):
                findings.append(
                    ScanFinding(
                        id="SKILL-SCRIPT-NETWORK",
                        severity=_cap_isolated("low", rel),
                        category="skill",
                        file=ref_m,
                        line=1,
                        message=f"Script referenciado realiza llamadas de red: {ref_m}",
                        excerpt=ref_m,
                    )
                )

    # 4. External domains inventory
    for m in _URL_RE.finditer(text):
        host = m.group(1).lower()
        if host and "." in host and host not in ("example.com", "localhost"):
            domains.add(host)

    return findings, sorted(domains)[:25]


def scan_directory(
    scan_root: Path,
    *,
    repo_owner: str | None = None,
) -> tuple[list[ScanFinding], list[BinaryArtifact], list[str], int]:
    """Run all deterministic static rules over *scan_root*.

    Returns (findings, binaries, skill_domains, files_scanned).
    """
    findings: list[ScanFinding] = []
    binaries: list[BinaryArtifact] = []
    skill_domains: set[str] = set()
    files_scanned = 0

    file_flags: dict[str, dict[str, Any]] = {}
    hook_invocations: list[tuple[str, str, bool]] = []

    for root, dirs, files in os.walk(scan_root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for fname in sorted(files):
            fpath = Path(root) / fname
            rel = fpath.relative_to(scan_root).as_posix()
            suffix = fpath.suffix.lower()

            # Binary inventory (read-only SHA-256 + VirusTotal link)
            if suffix in BINARY_EXTENSIONS:
                try:
                    size = fpath.stat().st_size
                    digest = _sha256_file(fpath)
                except OSError:
                    continue
                vt_url = f"https://www.virustotal.com/gui/file/{digest}"
                binaries.append(
                    BinaryArtifact(
                        file=rel,
                        size_bytes=size,
                        sha256=digest,
                        virustotal_url=vt_url,
                    )
                )
                findings.append(
                    ScanFinding(
                        id="BINARY-ARTIFACT",
                        severity=_cap_isolated("low", rel),
                        category="binary",
                        file=rel,
                        line=1,
                        message=f"Archivo binario incluido ({suffix}, {size} bytes).",
                        excerpt=digest[:16] + "…",
                    )
                )
                files_scanned += 1
                continue

            text = _read_text_for_scan(fpath, rel)
            if text is None:
                continue
            files_scanned += 1

            is_doc = _is_doc_file(rel)
            is_test = _is_test_or_fixture(rel)

            file_has_install_hook = False
            file_has_cred_read = False
            file_has_net_send = bool(_NETWORK_SEND_RE.search(text))
            file_has_persistence = False
            file_has_download_exec = False

            # Install hooks
            if fname == "package.json" and not is_test:
                hf, has_h, hook_refs = _scan_package_json(rel, text)
                findings.extend(hf)
                if has_h:
                    file_has_install_hook = True
                    for href in hook_refs:
                        hook_invocations.append((rel, href, is_test))
            elif fname == "setup.py" and not is_test:
                hf, has_h = _scan_setup_py_ast(rel, text)
                findings.extend(hf)
                if has_h:
                    file_has_install_hook = True
            elif fname == "binding.gyp" and not is_test:
                file_has_install_hook = True
                findings.append(
                    ScanFinding(
                        id="HOOK-BINDING-GYP",
                        severity="low",
                        category="install_hook",
                        file=rel,
                        line=1,
                        message="binding.gyp compila código nativo durante la instalación.",
                        excerpt="binding.gyp",
                    )
                )

            # GitHub Actions workflows
            if ".github/workflows/" in rel and suffix in (".yml", ".yaml"):
                findings.extend(_scan_github_workflow(rel, text))

            # Obfuscation (excluded for lockfiles, *.svg, data: URIs, URLs for blobs, .ipynb outputs, *.map, dist/build/vendor)
            file_has_obfuscation = False
            if not _is_obfuscation_excluded(rel) and not is_doc:
                sanitized = _DATA_URI_RE.sub("", text)
                m_eval = _EVAL_DECODED_RE.search(sanitized)
                if m_eval:
                    file_has_obfuscation = True
                    line_no = sanitized.count("\n", 0, m_eval.start()) + 1
                    findings.append(
                        ScanFinding(
                            id="OBFUSC-EVAL-DECODED",
                            severity=_cap_isolated("high", rel),
                            category="obfuscation",
                            file=rel,
                            line=line_no,
                            message="Evaluación dinámica (eval/exec/Function) sobre datos decodificados.",
                            excerpt=_excerpt(m_eval.group(0)),
                        )
                    )
                else:
                    blob_text = _URL_RE.sub("", sanitized)
                    m_b64 = _OBFUSCATION_B64_RE.search(blob_text)
                    m_hex = _OBFUSCATION_HEX_RE.search(blob_text) if not m_b64 else None
                    hit = m_b64 or m_hex
                    if hit:
                        file_has_obfuscation = True
                        line_no = blob_text.count("\n", 0, hit.start()) + 1
                        findings.append(
                            ScanFinding(
                                id="OBFUSC-BLOB",
                                severity=_cap_isolated("medium", rel, extra_lower_ctx=True),
                                category="obfuscation",
                                file=rel,
                                line=line_no,
                                message="Blob largo codificado (Base64/hex) fuera de artefactos excluidos.",
                                excerpt=_excerpt(hit.group(0)[:60] + "…"),
                            )
                        )

            # Download & execute
            for rule_id, pat, msg in _DOWNLOAD_EXEC_PATTERNS:
                m = pat.search(text)
                if m:
                    line_no = text.count("\n", 0, m.start()) + 1
                    matched_str = m.group(0)
                    is_trusted_inst = (
                        rule_id in ("EXEC-CURL-PIPE", "EXEC-WGET-PIPE", "EXEC-IWR-IEX")
                        and _is_trusted_installer_command(matched_str, repo_owner)
                    )
                    if is_doc:
                        sev: Severity = "info"
                    elif is_trusted_inst:
                        sev = _cap_isolated("low", rel)
                    elif (
                        rule_id == "EXEC-CURL-PIPE"
                        and _is_project_install_script(rel)
                        and not file_has_obfuscation
                    ):
                        sev = _cap_isolated("medium", rel)
                    else:
                        sev = _cap_isolated("high", rel)
                    findings.append(
                        ScanFinding(
                            id=rule_id,
                            severity=sev,
                            category="download_exec",
                            file=rel,
                            line=line_no,
                            message=msg,
                            excerpt=_excerpt(matched_str),
                        )
                    )
                    if not is_doc and not is_test and not is_trusted_inst:
                        file_has_download_exec = True

            # Credential theft indicators (non-doc); downgraded 2 levels inside tests/
            if not is_doc:
                for rule_id, pat, msg in _CRED_PATTERNS:
                    m = pat.search(text)
                    if m:
                        line_no = text.count("\n", 0, m.start()) + 1
                        sev_c: Severity = "medium" if rule_id == "CRED-ENV-SECRET" else "high"
                        if is_test:
                            sev_c = lower_severity(lower_severity(sev_c))
                        findings.append(
                            ScanFinding(
                                id=rule_id,
                                severity=sev_c,
                                category="credential_theft",
                                file=rel,
                                line=line_no,
                                message=msg,
                                excerpt=_excerpt(m.group(0)),
                            )
                        )
                        file_has_cred_read = True

            # Exfiltration endpoints (non-doc for noisy generic URLs; webhooks always checked)
            for rule_id, pat, msg, base_sev in _EXFIL_PATTERNS:
                if is_doc and rule_id in ("EXFIL-RAW-IP", "EXFIL-SHORTENER", "EXFIL-PASTEBIN"):
                    continue
                m = pat.search(text)
                if m:
                    line_no = text.count("\n", 0, m.start()) + 1
                    findings.append(
                        ScanFinding(
                            id=rule_id,
                            severity=_cap_isolated(base_sev, rel),
                            category="exfiltration",
                            file=rel,
                            line=line_no,
                            message=msg,
                            excerpt=_excerpt(m.group(0)),
                        )
                    )

            # Persistence (non-doc) — standalone is low (legitimate capability like autostart)
            if not is_doc:
                for rule_id, pat, msg in _PERSISTENCE_PATTERNS:
                    m = pat.search(text)
                    if m:
                        line_no = text.count("\n", 0, m.start()) + 1
                        findings.append(
                            ScanFinding(
                                id=rule_id,
                                severity=_cap_isolated("low", rel),
                                category="persistence",
                                file=rel,
                                line=line_no,
                                message=msg,
                                excerpt=_excerpt(m.group(0)),
                            )
                        )
                        file_has_persistence = True

            # Unicode invisible / bidi / mixed homoglyphs
            findings.extend(_scan_unicode(rel, text))

            # Skill-specific checks
            if fname == "SKILL.md":
                sf, sdoms = _scan_skill_md(fpath, rel, text, scan_root)
                findings.extend(sf)
                skill_domains.update(sdoms)

            # Record per-file flags for explicit hook -> target combo check
            file_flags[rel] = {
                "download_exec": file_has_download_exec,
                "obfuscation": file_has_obfuscation,
            }

            # Same-file CRITICAL combination rules (never repo-wide)
            if file_has_cred_read and file_has_net_send and not is_doc:
                findings.append(
                    ScanFinding(
                        id="COMBO-CRED-EXFIL",
                        severity="high" if is_test else "critical",
                        category="combination",
                        file=rel,
                        line=1,
                        message="Combinación crítica: lectura de credenciales y envío por red en el mismo archivo.",
                        excerpt=rel,
                    )
                )
            if file_has_persistence and (file_has_download_exec or file_has_obfuscation) and not is_doc:
                findings.append(
                    ScanFinding(
                        id="COMBO-PERSIST-DOWNLOAD",
                        severity="high" if is_test else "critical",
                        category="combination",
                        file=rel,
                        line=1,
                        message="Combinación crítica: persistencia junto a descarga/ejecución u ofuscación en el mismo archivo.",
                        excerpt=rel,
                    )
                )
            if file_has_install_hook and (file_has_download_exec or file_has_obfuscation) and not is_doc:
                findings.append(
                    ScanFinding(
                        id="COMBO-HOOK-EXEC",
                        severity="high" if is_test else "critical",
                        category="combination",
                        file=rel,
                        line=1,
                        message="Combinación crítica: hook de instalación junto a descarga/ejecución u ofuscación en el mismo archivo.",
                        excerpt=rel,
                    )
                )

    # Explicit hook -> invoked local file CRITICAL combination (never repo-level file=".")
    seen_hook_combos: set[tuple[str, str]] = set()
    for hook_rel, target_rel, hook_is_test in hook_invocations:
        t_flags = file_flags.get(target_rel)
        if not t_flags:
            continue
        if t_flags["download_exec"] or t_flags["obfuscation"]:
            key = (hook_rel, target_rel)
            if key in seen_hook_combos:
                continue
            seen_hook_combos.add(key)
            findings.append(
                ScanFinding(
                    id="COMBO-HOOK-EXEC",
                    severity="high" if hook_is_test else "critical",
                    category="combination",
                    file=hook_rel,
                    line=1,
                    message=f"Combinación crítica: hook de instalación invoca {target_rel} con descarga/ejecución u ofuscación.",
                    excerpt=f"{hook_rel} -> {target_rel}",
                )
            )

    return findings, binaries, sorted(skill_domains)[:25], files_scanned

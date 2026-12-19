"""URL resolution, commit SHA pinning, bounded tarball fetch, and safe quarantine extraction."""

from __future__ import annotations

import io
import os
import re
import tarfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import httpx

from copyrepo.config import Settings
from copyrepo.security.models import ResolvedTarget

MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024       # 50 MB compressed tarball
MAX_FILES = 5_000                            # 5,000 entries
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024   # 200 MB extracted total

_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$", re.IGNORECASE)
_FM_NAME_RE = re.compile(r"^\s*name\s*:\s*['\"]?([^'\"\r\n#]+?)['\"]?\s*$", re.MULTILINE)


class FetchSecurityError(RuntimeError):
    """Raised when URL resolution, download limits, or archive safety checks fail."""


def resolve_target_url(raw_url: str) -> ResolvedTarget:
    """Resolve a GitHub repo/path URL or skills.sh URL without HTML scraping."""
    text = (raw_url or "").strip()
    if not text:
        raise FetchSecurityError("La URL no puede estar vacía.")

    # Allow shorthand owner/repo
    if "://" not in text and "/" in text and not text.startswith(("github.com", "skills.sh")):
        parts = [p for p in text.strip("/").split("/") if p]
        if len(parts) == 2 and all(_SEGMENT_RE.match(p) for p in parts):
            return ResolvedTarget(
                original_url=f"https://github.com/{parts[0]}/{parts[1]}",
                source_kind="github_repo",
                owner=parts[0],
                repo=parts[1].removesuffix(".git"),
            )

    if not text.startswith(("http://", "https://")):
        text = "https://" + text

    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise FetchSecurityError(f"Esquema de URL no permitido: {parsed.scheme!r}")

    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    segments = [s for s in parsed.path.split("/") if s]

    if host == "skills.sh":
        # Format: skills.sh/<owner>/<repo>/<skill> (NO HTML scraping)
        if len(segments) < 2:
            raise FetchSecurityError(
                "URL de skills.sh inválida. Formato esperado: https://skills.sh/<owner>/<repo>/<skill>"
            )
        owner = segments[0]
        repo = segments[1].removesuffix(".git")
        skill_slug = segments[2] if len(segments) >= 3 else None
        if not _SEGMENT_RE.match(owner) or not _SEGMENT_RE.match(repo):
            raise FetchSecurityError("Identificador owner/repo inválido en skills.sh.")
        if skill_slug and not _SEGMENT_RE.match(skill_slug):
            raise FetchSecurityError("Nombre de skill inválido en skills.sh.")
        return ResolvedTarget(
            original_url=text,
            source_kind="skills_sh",
            owner=owner,
            repo=repo,
            skill_slug=skill_slug,
        )

    if host == "github.com":
        if len(segments) < 2:
            raise FetchSecurityError(
                "URL de GitHub inválida. Formato esperado: https://github.com/<owner>/<repo>"
            )
        owner = segments[0]
        repo = segments[1].removesuffix(".git")
        if not _SEGMENT_RE.match(owner) or not _SEGMENT_RE.match(repo):
            raise FetchSecurityError("Identificador owner/repo inválido en GitHub.")

        if len(segments) >= 4 and segments[2] in ("tree", "blob"):
            ref = segments[3]
            subpath = "/".join(segments[4:]) if len(segments) > 4 else None
            if subpath:
                _validate_safe_relpath(subpath)
            return ResolvedTarget(
                original_url=text,
                source_kind="github_path",
                owner=owner,
                repo=repo,
                ref=ref,
                subpath=subpath,
            )

        return ResolvedTarget(
            original_url=text,
            source_kind="github_repo",
            owner=owner,
            repo=repo,
        )

    raise FetchSecurityError(
        f"Host no soportado: {host!r}. Usa github.com o skills.sh."
    )


def _github_headers(settings: Settings) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": settings.user_agent,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    return headers


def _validate_safe_relpath(name: str) -> PurePosixPath:
    """Validate an archive member path is strictly relative and free of traversal."""
    normalized = name.replace("\\", "/")
    if "\x00" in normalized:
        raise FetchSecurityError(f"Ruta de archivo con byte nulo rechazada: {name!r}")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise FetchSecurityError(f"Ruta absoluta rechazada en archivo (zip-slip): {name!r}")
    pure = PurePosixPath(normalized)
    for part in pure.parts:
        if part == "..":
            raise FetchSecurityError(f"Traversal '..' rechazado en archivo (zip-slip): {name!r}")
    return pure


async def pin_commit_sha(
    target: ResolvedTarget,
    settings: Settings,
    client: httpx.AsyncClient,
) -> str:
    """Resolve branch/tag/HEAD to an exact 40-char commit SHA via GitHub API."""
    if target.ref and _SHA_RE.match(target.ref):
        return target.ref.lower()

    api_base = settings.github_api_base.rstrip("/")
    headers = _github_headers(settings)

    ref_to_query = target.ref
    if not ref_to_query:
        repo_url = f"{api_base}/repos/{target.owner}/{target.repo}"
        try:
            repo_resp = await client.get(repo_url, headers=headers)
        except httpx.HTTPError as exc:
            raise FetchSecurityError(f"Error de red al consultar repositorio: {type(exc).__name__}") from exc
        if repo_resp.status_code == 404:
            raise FetchSecurityError(f"Repositorio no encontrado: {target.full_name}")
        if repo_resp.status_code in (403, 429):
            raise FetchSecurityError(
                f"Límite de API de GitHub alcanzado (HTTP {repo_resp.status_code}). Configura GITHUB_TOKEN."
            )
        if repo_resp.status_code >= 400:
            raise FetchSecurityError(f"GitHub devolvió HTTP {repo_resp.status_code} para {target.full_name}")
        ref_to_query = str(repo_resp.json().get("default_branch") or "HEAD")

    commit_url = f"{api_base}/repos/{target.owner}/{target.repo}/commits/{ref_to_query}"
    try:
        resp = await client.get(commit_url, headers=headers)
    except httpx.HTTPError as exc:
        raise FetchSecurityError(f"Error de red al fijar commit SHA: {type(exc).__name__}") from exc
    if resp.status_code == 404:
        raise FetchSecurityError(f"Referencia o commit no encontrado: {target.full_name}@{ref_to_query}")
    if resp.status_code in (403, 429):
        raise FetchSecurityError(
            f"Límite de API de GitHub alcanzado (HTTP {resp.status_code}). Configura GITHUB_TOKEN."
        )
    if resp.status_code >= 400:
        raise FetchSecurityError(f"GitHub devolvió HTTP {resp.status_code} al resolver commit.")

    sha = str(resp.json().get("sha") or "").strip().lower()
    if not _SHA_RE.match(sha):
        raise FetchSecurityError("GitHub no devolvió un commit SHA válido de 40 caracteres.")
    return sha


async def download_tarball_bytes(
    target: ResolvedTarget,
    sha: str,
    settings: Settings,
    client: httpx.AsyncClient,
    *,
    max_download_bytes: int = MAX_DOWNLOAD_BYTES,
) -> bytes:
    """Download the GitHub tarball for an exact SHA with a hard compressed-size cap."""
    url = f"{settings.github_api_base.rstrip('/')}/repos/{target.owner}/{target.repo}/tarball/{sha}"
    headers = _github_headers(settings)
    chunks: list[bytes] = []
    total = 0

    try:
        async with client.stream("GET", url, headers=headers, follow_redirects=True) as resp:
            if resp.status_code == 404:
                raise FetchSecurityError(f"Tarball no encontrado para {target.full_name}@{sha[:7]}")
            if resp.status_code in (403, 429):
                raise FetchSecurityError(
                    f"Límite de API de GitHub alcanzado al descargar tarball (HTTP {resp.status_code})."
                )
            if resp.status_code >= 400:
                raise FetchSecurityError(f"Error HTTP {resp.status_code} al descargar tarball.")

            cl_header = resp.headers.get("content-length")
            if cl_header and cl_header.isdigit() and int(cl_header) > max_download_bytes:
                raise FetchSecurityError(
                    f"Tarball excede el límite de {max_download_bytes // (1024 * 1024)} MB."
                )

            async for chunk in resp.aiter_bytes(chunk_size=65536):
                total += len(chunk)
                if total > max_download_bytes:
                    raise FetchSecurityError(
                        f"Descarga abortada: excede el límite de {max_download_bytes // (1024 * 1024)} MB."
                    )
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise FetchSecurityError(f"Error de red al descargar tarball: {type(exc).__name__}") from exc

    return b"".join(chunks)


def safe_extract_tarball(
    tar_bytes: bytes,
    dest_dir: Path,
    *,
    strip_root: bool = True,
    max_files: int = MAX_FILES,
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
    skip_links: bool = False,
) -> int:
    """Safely extract a tarball into *dest_dir*, rejecting zip-slip, links, and devices.

    When *skip_links* is True, symlinks and hardlinks are skipped (NEVER extracted to disk)
    so legitimate repos containing test symlinks can still be scanned safely.
    Returns the number of regular files extracted.
    """
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    file_count = 0
    total_bytes = 0

    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
            for member in tf.getmembers():
                # Reject (or safely skip without extracting) symlinks and hardlinks
                if member.issym() or member.islnk():
                    if skip_links:
                        continue
                    raise FetchSecurityError(
                        f"Enlace simbólico o duro rechazado en archivo: {member.name!r}"
                    )
                if member.isdev() or member.isfifo() or member.ischr() or member.isblk():
                    raise FetchSecurityError(
                        f"Dispositivo o FIFO rechazado en archivo: {member.name!r}"
                    )

                rel = _validate_safe_relpath(member.name)
                parts = rel.parts
                if strip_root and len(parts) >= 1:
                    # Drop GitHub's single top-level "<owner>-<repo>-<sha>" folder
                    if len(parts) == 1:
                        continue
                    rel = PurePosixPath(*parts[1:])

                if not rel.parts or str(rel) == ".":
                    continue

                target_path = (dest_root / Path(*rel.parts)).resolve()
                try:
                    target_path.relative_to(dest_root)
                except ValueError as exc:
                    raise FetchSecurityError(
                        f"Ruta fuera de cuarentena rechazada (zip-slip): {member.name!r}"
                    ) from exc

                if member.isdir():
                    target_path.mkdir(parents=True, exist_ok=True)
                    continue

                if not member.isfile():
                    raise FetchSecurityError(
                        f"Tipo de entrada no soportado en archivo: {member.name!r}"
                    )

                file_count += 1
                if file_count > max_files:
                    raise FetchSecurityError(
                        f"Archivo excede el límite de {max_files} archivos."
                    )

                if member.size < 0:
                    raise FetchSecurityError(f"Tamaño inválido para {member.name!r}")
                total_bytes += member.size
                if total_bytes > max_uncompressed_bytes:
                    raise FetchSecurityError(
                        f"Archivo excede el límite de {max_uncompressed_bytes // (1024 * 1024)} MB descomprimidos."
                    )

                target_path.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    continue
                written = 0
                with src, open(target_path, "wb") as out:
                    while True:
                        buf = src.read(65536)
                        if not buf:
                            break
                        written += len(buf)
                        if written > member.size + 1024:
                            raise FetchSecurityError(
                                f"Discrepancia de tamaño al extraer {member.name!r}"
                            )
                        out.write(buf)
    except tarfile.TarError as exc:
        raise FetchSecurityError(f"Archivo tarball corrupto o inválido: {exc}") from exc

    return file_count


def locate_skill_root(quarantine_root: Path, skill_slug: str | None) -> Path | None:
    """Locate a skill directory inside an extracted repo without HTML scraping.

    Matches either a SKILL.md whose YAML frontmatter `name` equals *skill_slug*,
    or a folder whose basename equals *skill_slug* containing SKILL.md.
    """
    if not skill_slug:
        return None
    slug_low = skill_slug.strip().lower()
    folder_match: Path | None = None

    for root, dirs, files in os.walk(quarantine_root):
        dirs.sort()
        if "SKILL.md" not in files:
            continue
        skill_md = Path(root) / "SKILL.md"
        try:
            head = skill_md.read_text(encoding="utf-8", errors="ignore")[:4096]
        except OSError:
            continue

        if head.startswith("---"):
            end_idx = head.find("\n---", 3)
            if end_idx != -1:
                fm = head[3:end_idx]
                m = _FM_NAME_RE.search(fm)
                if m and m.group(1).strip().lower() == slug_low:
                    return Path(root)

        if Path(root).name.lower() == slug_low and folder_match is None:
            folder_match = Path(root)

    return folder_match


def resolve_scan_root(quarantine_root: Path, target: ResolvedTarget) -> Path:
    """Return the subdirectory to scan based on github subpath or skills.sh slug."""
    if target.subpath:
        rel = _validate_safe_relpath(target.subpath)
        candidate = (quarantine_root / Path(*rel.parts)).resolve()
        try:
            candidate.relative_to(quarantine_root.resolve())
        except ValueError as exc:
            raise FetchSecurityError("Subruta solicitada fuera de cuarentena.") from exc
        if candidate.is_file():
            return candidate.parent
        if candidate.is_dir():
            return candidate
        raise FetchSecurityError(f"Ruta no encontrada en el repositorio: {target.subpath}")

    if target.source_kind == "skills_sh" and target.skill_slug:
        found = locate_skill_root(quarantine_root, target.skill_slug)
        if found is not None:
            return found

    return quarantine_root

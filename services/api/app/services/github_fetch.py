"""GitHub repository fetching and file selection (Phase 2, Task 013).

The third real ingestion *source*: a public **GitHub repository**. A repository
reference is untrusted input, so this module **fails closed** and reuses the Task
012 SSRF guard rather than inventing a second one:

* **Strict reference parsing** - only ``https://github.com/<owner>/<repo>`` URLs
  (optionally ``/tree/<ref>`` and a subpath) or the ``owner/repo`` shorthand are
  accepted; the host must be exactly ``github.com`` and no credentials may be
  embedded.
* **Approved hosts only** - the only hosts ever contacted are the configured
  REST API host and raw-content host (``api.github.com`` /
  ``raw.githubusercontent.com`` by default); the user never chooses a host.
* **Per-address validation + pinning** - every hop is validated with
  :func:`app.services.url_fetch.validate_url` (scheme, no credentials, DNS
  resolve-all, every address public) and the connection is pinned to the
  validated address with :func:`app.services.url_fetch.pinned_target`, so DNS
  cannot be rebound between validation and connect. Redirects are followed
  manually and each hop is re-validated against the allowed-host set.
* **Bounded reading** - the file tree and each file body are read with a
  streaming size cap (:func:`app.services.url_fetch.read_limited`); the file
  count, per-file size and total size are bounded by ``github_*`` settings.
* **File selection** - a text/code extension allowlist, an excluded-directory
  list and a lockfile denylist keep the read bounded and useful; symlinks and
  submodules are never followed (only regular blobs with mode ``100644``/
  ``100755`` are considered).

Nothing here ingests anything: the caller (the ``POST /documents/github`` route)
feeds the selected files through the existing
:class:`app.services.ingestion.IngestionService`.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit

import httpx

from app.config import Settings
from app.services.url_fetch import (
    REDIRECT_STATUS,
    FetchError,
    Resolver,
    decode_body,
    pinned_target,
    read_limited,
    resolve_host,
    validate_url,
)

logger = logging.getLogger(__name__)

# The only web host a repository *reference* may point at.
GITHUB_WEB_HOST = "github.com"

# Git tree entry modes that denote a regular file. A symlink is ``120000`` and a
# submodule ``160000``; both are skipped so nothing outside the repository is
# ever followed.
_REGULAR_FILE_MODES = frozenset({"100644", "100755"})

# Owner/repository names and refs use a fixed, path-traversal-free charset.
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_EXT_RE = re.compile(r"\.([A-Za-z0-9]+)$")

_UNSAFE_PATH_PARTS = frozenset({"", ".", ".."})

# Lockfiles add little retrieval value and are skipped even when their extension
# is otherwise allowed (e.g. ``package-lock.json``).
LOCKFILE_NAMES = frozenset(
    {
        "package-lock.json",
        "packages.lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lockb",
        "poetry.lock",
        "pipfile.lock",
        "cargo.lock",
        "go.sum",
        "composer.lock",
        "gemfile.lock",
        "gradle.lockfile",
    }
)

_API_ACCEPT = "application/vnd.github+json"
_USER_AGENT = "AgentForgeBot/0.1 (+local; GitHub repo ingestion)"


class GitHubError(Exception):
    """Raised when a repository reference or a GitHub response is unusable.

    Carries the HTTP status the API should return (400 invalid reference or
    resolution failure, 404 repository/ref not found, 502 upstream failure,
    503 rate limit) so this module stays HTTP-agnostic while the route returns a
    precise 4xx/5xx.
    """

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class RepoRef:
    """A parsed repository reference: ``owner/repo`` plus optional ref/subpath."""

    owner: str
    repo: str
    ref: str | None
    subpath: str | None

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"


@dataclass(frozen=True)
class CandidateFile:
    """A repository file selected for ingestion (size is ``None`` if unknown)."""

    path: str
    size: int | None


@dataclass(frozen=True)
class TreeListing:
    """The result of listing a repository: selected files plus a summary."""

    ref: str
    commit_sha: str
    candidates: list[CandidateFile]
    ignored_files: int
    limit_reached: bool


# --- Reference parsing --------------------------------------------------------


def _is_safe_path(path: str) -> bool:
    """Return True if ``path`` is a safe, relative, traversal-free path."""
    if not path or path.startswith("/") or "\\" in path:
        return False
    return all(part not in _UNSAFE_PATH_PARTS for part in path.split("/"))


def _build_ref(owner: str, repo: str, *, ref: str | None, subpath: str | None) -> RepoRef:
    """Validate the parsed parts and build a :class:`RepoRef` (fail closed)."""
    for name in (owner, repo):
        if not _SEGMENT_RE.match(name) or name in _UNSAFE_PATH_PARTS:
            raise GitHubError("invalid owner or repository name", status_code=400)
    if ref is not None and (not _REF_RE.match(ref) or not _is_safe_path(ref)):
        raise GitHubError(f"invalid ref '{ref}'", status_code=400)
    if subpath is not None and not _is_safe_path(subpath):
        raise GitHubError(f"invalid subpath '{subpath}'", status_code=400)
    return RepoRef(owner=owner, repo=repo, ref=ref, subpath=subpath)


def parse_repository(value: str) -> RepoRef:
    """Parse a GitHub repository reference (full URL or ``owner/repo``).

    Accepts ``https://github.com/<owner>/<repo>`` with an optional
    ``/tree/<ref>`` and subpath, plus the ``owner/repo`` shorthand. Anything else
    (non-https, a non-``github.com`` host, embedded credentials, a single-file
    ``blob`` link, an unsafe ref/subpath) is rejected with a 400.

    Raises:
        GitHubError: with status 400 for any invalid reference.
    """
    raw = (value or "").strip()
    if not raw:
        raise GitHubError("repository_url must not be empty", status_code=400)

    if "://" not in raw:
        segments = raw.strip("/").split("/")
        if len(segments) == 2:
            return _build_ref(segments[0], segments[1], ref=None, subpath=None)
        raise GitHubError(
            "repository_url must be a github.com URL or 'owner/repo'", status_code=400
        )

    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "https":
        raise GitHubError("repository_url must use https", status_code=400)
    if parsed.username or parsed.password:
        raise GitHubError("repository_url must not contain credentials", status_code=400)
    host = (parsed.hostname or "").lower()
    if host != GITHUB_WEB_HOST:
        raise GitHubError(
            f"only github.com URLs are accepted (got '{host or '(missing)'}')",
            status_code=400,
        )

    segments = [s for s in parsed.path.split("/") if s]
    if len(segments) < 2:
        raise GitHubError(
            "repository_url must point to a repository (owner/repo)", status_code=400
        )
    owner, repo = segments[0], segments[1]
    repo = repo.removesuffix(".git")

    ref: str | None = None
    subpath: str | None = None
    if len(segments) > 2:
        if segments[2] != "tree" or len(segments) < 4:
            raise GitHubError(
                "only repository or /tree/<ref> URLs are accepted", status_code=400
            )
        ref = segments[3]
        if len(segments) > 4:
            subpath = "/".join(segments[4:])
    return _build_ref(owner, repo, ref=ref, subpath=subpath)


def resolve_ref(repo: RepoRef, ref: str | None) -> RepoRef:
    """Return ``repo`` with an explicit ``ref`` applied, or ``repo`` unchanged.

    Used when the caller supplies the branch/ref as a separate field rather than
    in the URL. The value is validated by the same rules as a URL ref, so it
    cannot smuggle an unsafe path.

    Raises:
        GitHubError: with status 400 for an invalid ref.
    """
    if ref is None or not ref.strip():
        return repo
    return _build_ref(repo.owner, repo.repo, ref=ref.strip(), subpath=repo.subpath)


# --- File selection -----------------------------------------------------------


def should_ingest(path: str, *, settings: Settings) -> tuple[bool, str]:
    """Decide whether a repository-relative ``path`` should be ingested.

    Returns ``(True, "")`` for an allowed text/code file, otherwise
    ``(False, reason)``. Rejects unsafe paths, files inside an excluded
    directory, lockfiles and files whose extension is not on the allowlist.
    """
    if not _is_safe_path(path):
        return False, "unsafe path"
    parts = path.split("/")
    excluded = settings.github_excluded_dir_set
    for part in parts[:-1]:
        if part in excluded:
            return False, f"excluded directory '{part}'"
    if parts[-1].lower() in LOCKFILE_NAMES:
        return False, "lockfile"
    match = _EXT_RE.search(parts[-1])
    if not match or match.group(1).lower() not in settings.github_allowed_extension_set:
        return False, "unsupported file type"
    return True, ""


def _select_files(
    entries: list[object], *, subpath: str | None, settings: Settings
) -> tuple[list[CandidateFile], int]:
    """Filter a git tree's entries to ingestable files (deterministic order).

    Only regular-file blobs are considered; subtrees, symlinks and submodules are
    skipped. When ``subpath`` is given, only files beneath it are selected.
    Returns ``(candidates, ignored_count)``.
    """
    prefix = f"{subpath}/" if subpath else ""
    candidates: list[CandidateFile] = []
    ignored = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        path = entry.get("path")
        if not isinstance(path, str) or not path or entry.get("type") != "blob":
            continue
        if entry.get("mode") not in _REGULAR_FILE_MODES:
            ignored += 1  # symlink or submodule: never followed
            continue
        if prefix:
            if not path.startswith(prefix):
                continue
            relative = path[len(prefix) :]
        else:
            relative = path
        if not relative:
            continue
        allowed, _reason = should_ingest(relative, settings=settings)
        if not allowed:
            ignored += 1
            continue
        size = entry.get("size")
        candidates.append(
            CandidateFile(path=path, size=size if isinstance(size, int) else None)
        )
    candidates.sort(key=lambda candidate: candidate.path)
    return candidates, ignored


# --- Guarded GitHub HTTP ------------------------------------------------------


def _allowed_hosts(settings: Settings) -> frozenset[str]:
    """The configured GitHub hosts this module is permitted to contact."""
    hosts: set[str] = set()
    for base in (settings.github_api_base, settings.github_raw_base):
        host = urlsplit(base).hostname
        if host:
            hosts.add(host.lower())
    return frozenset(hosts)


def _auth_header(settings: Settings) -> str | None:
    """The optional ``Authorization`` header (never logged)."""
    token = settings.github_token
    return f"Bearer {token.get_secret_value()}" if token is not None else None


def _map_status(status: int, headers: httpx.Headers) -> GitHubError:
    """Map a non-2xx GitHub status to a typed :class:`GitHubError`."""
    if status in (403, 429):
        if headers.get("x-ratelimit-remaining") == "0":
            return GitHubError(
                "GitHub API rate limit exceeded; retry later "
                "(set GITHUB_TOKEN to raise the limit)",
                status_code=503,
            )
        return GitHubError(f"GitHub refused the request (HTTP {status})", status_code=502)
    if status == 404:
        return GitHubError(
            "GitHub resource not found (the repository/ref may be private or wrong)",
            status_code=404,
        )
    return GitHubError(f"GitHub returned HTTP {status}", status_code=502)


async def _guarded_get(
    url: str,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    allowed_hosts: frozenset[str],
    resolver: Resolver | None,
    max_bytes: int,
    accept: str,
    auth_header: str | None,
) -> tuple[httpx.Headers, bytes, str]:
    """GET ``url`` behind the SSRF guard, returning ``(headers, body, final_url)``.

    Each hop must have a host in ``allowed_hosts`` and pass
    :func:`validate_url` (every resolved address public); the connection is
    pinned to the validated address. Redirects are followed manually and
    re-validated. A non-2xx/3xx status raises :class:`GitHubError`; a body larger
    than ``max_bytes`` raises :class:`FetchError` (413).
    """
    active_resolver = resolver or resolve_host
    timeout = httpx.Timeout(settings.github_timeout_seconds)

    current = url
    for _ in range(settings.fetch_max_redirects + 1):
        host = (urlsplit(current).hostname or "").lower()
        if host not in allowed_hosts:
            raise GitHubError(
                f"refusing to contact disallowed host '{host or '(missing)'}'",
                status_code=502,
            )
        try:
            resolved = await validate_url(current, settings=settings, resolver=active_resolver)
        except FetchError as exc:
            raise GitHubError(str(exc), status_code=502) from exc
        connect_url, host_header, sni_hostname = pinned_target(resolved)
        headers = {"Accept": accept, "User-Agent": _USER_AGENT, "Host": host_header}
        if auth_header is not None:
            headers["Authorization"] = auth_header
        extensions = {"sni_hostname": sni_hostname} if sni_hostname else None
        try:
            async with client.stream(
                "GET",
                connect_url,
                follow_redirects=False,
                timeout=timeout,
                headers=headers,
                extensions=extensions,
            ) as response:
                if response.status_code in REDIRECT_STATUS:
                    location = response.headers.get("location")
                    if not location:
                        raise GitHubError(
                            "GitHub redirected without a Location header", status_code=502
                        )
                    current = urljoin(current, location)
                    continue
                if not 200 <= response.status_code < 300:
                    raise _map_status(response.status_code, response.headers)
                body = await read_limited(response, max_bytes=max_bytes)
                return response.headers, body, current
        except httpx.HTTPError as exc:
            raise GitHubError(f"failed to contact GitHub: {exc}", status_code=502) from exc

    raise GitHubError(
        f"too many redirects (max {settings.fetch_max_redirects})", status_code=502
    )


async def _api_json(
    url: str,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    allowed_hosts: frozenset[str],
    resolver: Resolver | None,
    auth_header: str | None,
) -> dict[str, object]:
    """GET a GitHub REST JSON resource (bounded read, validated + pinned)."""
    _headers, body, _final = await _guarded_get(
        url,
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        max_bytes=settings.github_api_max_bytes,
        accept=_API_ACCEPT,
        auth_header=auth_header,
    )
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise GitHubError(f"GitHub returned invalid JSON: {exc}", status_code=502) from exc
    if not isinstance(payload, dict):
        raise GitHubError("GitHub returned an unexpected response shape", status_code=502)
    return payload


def _api_url(settings: Settings, path: str) -> str:
    return f"{settings.github_api_base.rstrip('/')}{path}"


# --- Public API ---------------------------------------------------------------


async def _default_branch(
    repo: RepoRef,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    allowed_hosts: frozenset[str],
    resolver: Resolver | None,
    auth_header: str | None,
) -> str:
    payload = await _api_json(
        _api_url(settings, f"/repos/{repo.owner}/{repo.repo}"),
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        auth_header=auth_header,
    )
    branch = payload.get("default_branch")
    if not isinstance(branch, str) or not branch:
        raise GitHubError("could not determine the default branch", status_code=502)
    return branch


async def _resolve_commit(
    repo: RepoRef,
    ref: str,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    allowed_hosts: frozenset[str],
    resolver: Resolver | None,
    auth_header: str | None,
) -> str:
    """Resolve a ref to an immutable commit SHA (also used in raw URLs)."""
    payload = await _api_json(
        _api_url(settings, f"/repos/{repo.owner}/{repo.repo}/commits/{quote(ref, safe='')}"),
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        auth_header=auth_header,
    )
    sha = payload.get("sha")
    if not isinstance(sha, str) or not sha:
        raise GitHubError(f"could not resolve ref '{ref}' to a commit", status_code=404)
    return sha


async def list_repository_files(
    repo: RepoRef,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    resolver: Resolver | None = None,
) -> TreeListing:
    """Resolve the ref, fetch the recursive file tree and select ingestable files.

    Bounded by ``github_max_files`` (extra candidates are dropped and
    ``limit_reached`` is set). If GitHub reports the recursive tree as truncated
    the listing is incomplete and unknown numbers of files are missing, so the
    request is refused (502) rather than silently ingesting partial repository
    knowledge.

    Raises:
        GitHubError: 400 (invalid reference), 404 (repo/ref not found), 502
            (upstream failure or a truncated/too-large tree) or 503 (rate limit).
    """
    allowed_hosts = _allowed_hosts(settings)
    auth_header = _auth_header(settings)

    ref = repo.ref or await _default_branch(
        repo,
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        auth_header=auth_header,
    )
    commit_sha = await _resolve_commit(
        repo,
        ref,
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        auth_header=auth_header,
    )
    payload = await _api_json(
        _api_url(settings, f"/repos/{repo.owner}/{repo.repo}/git/trees/{commit_sha}?recursive=1"),
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        auth_header=auth_header,
    )
    entries = payload.get("tree")
    if not isinstance(entries, list):
        raise GitHubError("GitHub returned no file tree", status_code=502)
    if payload.get("truncated"):
        raise GitHubError(
            "GitHub returned a truncated file tree (repository too large to list "
            "completely); refusing to ingest an incomplete repository",
            status_code=502,
        )

    candidates, ignored = _select_files(entries, subpath=repo.subpath, settings=settings)
    limit_reached = False
    if len(candidates) > settings.github_max_files:
        dropped = len(candidates) - settings.github_max_files
        candidates = candidates[: settings.github_max_files]
        ignored += dropped
        limit_reached = True

    return TreeListing(
        ref=ref,
        commit_sha=commit_sha,
        candidates=candidates,
        ignored_files=ignored,
        limit_reached=limit_reached,
    )


async def fetch_file_text(
    repo: RepoRef,
    commit_sha: str,
    path: str,
    *,
    settings: Settings,
    client: httpx.AsyncClient,
    resolver: Resolver | None = None,
) -> str:
    """Fetch one repository file's raw text (bounded, validated, pinned).

    Raises:
        FetchError: 413 if the file exceeds ``github_max_file_bytes``, or 422 if
            the body is empty or appears to be binary - the caller skips it.
        GitHubError: 404 (missing file), 502 (upstream) or 503 (rate limit).
    """
    allowed_hosts = _allowed_hosts(settings)
    base = settings.github_raw_base.rstrip("/")
    url = f"{base}/{repo.owner}/{repo.repo}/{commit_sha}/{quote(path, safe='/')}"
    _headers, body, _final = await _guarded_get(
        url,
        settings=settings,
        client=client,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
        max_bytes=settings.github_max_file_bytes,
        accept="text/plain",
        auth_header=None,
    )
    if b"\x00" in body:
        raise FetchError("file appears to be binary", status_code=422)
    text = decode_body(body, "text/plain").strip()
    if not text:
        raise FetchError("file is empty", status_code=422)
    return text

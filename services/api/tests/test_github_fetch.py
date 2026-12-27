"""Unit tests for the GitHub repository fetcher (Phase 2, Task 013).

No live network or DNS is touched: HTTP is driven through
``httpx.MockTransport`` and DNS through an injected fake resolver. The tests pin
the fail-closed behaviour of reference parsing (:func:`parse_repository`), file
selection (:func:`should_ingest`, :func:`list_repository_files`) and the guarded
GitHub HTTP layer (approved hosts only, per-address validation, redirect
re-validation, rate-limit/timeout handling, bounded reads).

Requests are addressed to the *pinned* IP (see ``url_fetch.pinned_target``), so
each mock handler dispatches on the preserved ``Host`` header rather than the URL
host, exactly as the real GitHub hosts would.
"""

from __future__ import annotations

import httpx
import pytest

from app.config import Settings
from app.services.github_fetch import (
    GitHubError,
    RepoRef,
    fetch_file_text,
    list_repository_files,
    parse_repository,
    resolve_ref,
    should_ingest,
)
from app.services.url_fetch import FetchError

PUBLIC_IP = "93.184.216.34"
SHA = "a" * 40


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg]


def _resolver(*addresses: str):
    async def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _github_handler(
    *,
    default_branch: str = "main",
    sha: str = SHA,
    tree: list[dict] | None = None,
    files: dict[str, bytes] | None = None,
    truncated: bool = False,
    repo_status: int = 200,
    commit_status: int = 200,
    tree_status: int = 200,
    file_status: dict[str, int] | None = None,
    raw_status: int = 200,
    rate_limited: bool = False,
    redirect_to: str | None = None,
    bad_json: bool = False,
):
    """Build a MockTransport handler emulating the GitHub API + raw hosts."""
    blobs = files if files is not None else {}
    entries = (
        tree
        if tree is not None
        else [
            {"path": path, "type": "blob", "mode": "100644", "size": len(data)}
            for path, data in blobs.items()
        ]
    )
    file_overrides = file_status or {}

    def handler(request: httpx.Request) -> httpx.Response:
        if redirect_to is not None:
            return httpx.Response(302, headers={"location": redirect_to})
        host = request.headers.get("host", "").split(":")[0]
        path = request.url.path
        if rate_limited:
            return httpx.Response(
                403,
                headers={
                    "x-ratelimit-remaining": "0",
                    "content-type": "application/json",
                },
                json={"message": "API rate limit exceeded"},
            )
        if host == "api.github.com":
            if bad_json:
                return httpx.Response(200, content=b"not json")
            parts = [p for p in path.split("/") if p]
            # /repos/{owner}/{repo}
            if len(parts) == 3:
                if repo_status != 200:
                    return httpx.Response(repo_status, json={"message": "error"})
                return httpx.Response(200, json={"default_branch": default_branch})
            # /repos/{owner}/{repo}/commits/{ref}
            if len(parts) >= 5 and parts[3] == "commits":
                if commit_status != 200:
                    return httpx.Response(commit_status, json={"message": "error"})
                return httpx.Response(200, json={"sha": sha})
            # /repos/{owner}/{repo}/git/trees/{sha}
            if len(parts) >= 6 and parts[3] == "git" and parts[4] == "trees":
                if tree_status != 200:
                    return httpx.Response(tree_status, json={"message": "error"})
                return httpx.Response(200, json={"tree": entries, "truncated": truncated})
            return httpx.Response(404, json={"message": "not found"})
        if host == "raw.githubusercontent.com":
            # /{owner}/{repo}/{sha}/{filepath}
            parts = path.lstrip("/").split("/", 3)
            filepath = parts[3] if len(parts) > 3 else ""
            status = file_overrides.get(filepath, raw_status)
            if status != 200:
                return httpx.Response(status, json={"message": "error"})
            if filepath not in blobs:
                return httpx.Response(404, json={"message": "not found"})
            return httpx.Response(
                200, headers={"content-type": "text/plain"}, content=blobs[filepath]
            )
        return httpx.Response(404, json={"message": "unknown host"})

    return handler


# --- parse_repository ---------------------------------------------------------


def test_parse_repository_full_url() -> None:
    assert parse_repository("https://github.com/octocat/Hello-World") == RepoRef(
        "octocat", "Hello-World", None, None
    )


def test_parse_repository_tree_ref_and_subpath() -> None:
    assert parse_repository(
        "https://github.com/octocat/Hello-World/tree/main/src/pkg"
    ) == RepoRef("octocat", "Hello-World", "main", "src/pkg")


def test_parse_repository_strips_dot_git_suffix() -> None:
    assert parse_repository("https://github.com/octocat/Hello-World.git") == RepoRef(
        "octocat", "Hello-World", None, None
    )


def test_parse_repository_shorthand() -> None:
    assert parse_repository("octocat/Hello-World") == RepoRef(
        "octocat", "Hello-World", None, None
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "ftp://github.com/o/r",
        "https://gitlab.com/o/r",
        "https://githubusercontent.com/o/r",
        "https://user:pass@github.com/o/r",
        "https://github.com/o",
        "https://github.com/o/r/blob/main/file.py",
        "https://github.com/o/r/tree/..",
        "https://github.com/o/r/tree/main/../../etc",
        "https://github.com/../../etc",
        "https://github.com/../x",
        "o/r/extra",
        "owner/repo/name",
        "../..",
        "https://github.com/o/r\\x",
    ],
)
def test_parse_repository_rejects_invalid(value: str) -> None:
    with pytest.raises(GitHubError) as excinfo:
        parse_repository(value)
    assert excinfo.value.status_code == 400


def test_resolve_ref_applies_and_validates() -> None:
    base = RepoRef("o", "r", None, None)
    assert resolve_ref(base, "release/1.0") == RepoRef("o", "r", "release/1.0", None)
    assert resolve_ref(base, None) == base
    assert resolve_ref(base, "  ") == base
    with pytest.raises(GitHubError) as excinfo:
        resolve_ref(base, "../unsafe")
    assert excinfo.value.status_code == 400


# --- should_ingest ------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "a.py",
        "src/pkg/module.ts",
        "README.md",
        "docs/guide.mdx",
        "config.yaml",
        "web/index.html",
        "styles/app.css",
        "db/schema.sql",
    ],
)
def test_should_ingest_allows_text_files(path: str) -> None:
    allowed, reason = should_ingest(path, settings=_settings())
    assert allowed is True
    assert reason == ""


@pytest.mark.parametrize(
    "path, expected_reason",
    [
        ("image.png", "unsupported file type"),
        ("archive.zip", "unsupported file type"),
        ("Makefile", "unsupported file type"),
        ("node_modules/a.py", "excluded directory 'node_modules'"),
        ("vendor/lib/b.go", "excluded directory 'vendor'"),
        ("dist/app.js", "excluded directory 'dist'"),
        ("package-lock.json", "lockfile"),
        ("go.sum", "lockfile"),
        ("Cargo.lock", "lockfile"),
        ("../escape.py", "unsafe path"),
        ("/etc/passwd.py", "unsafe path"),
        ("a\\b.py", "unsafe path"),
    ],
)
def test_should_ingest_rejects(path: str, expected_reason: str) -> None:
    allowed, reason = should_ingest(path, settings=_settings())
    assert allowed is False
    assert reason == expected_reason


# --- list_repository_files ----------------------------------------------------


_TREE = [
    {"path": "src", "type": "tree", "mode": "040000"},
    {"path": "src/app.py", "type": "blob", "mode": "100644", "size": 10},
    {"path": "src/util.ts", "type": "blob", "mode": "100755", "size": 20},
    {"path": "README.md", "type": "blob", "mode": "100644", "size": 30},
    {"path": "logo.png", "type": "blob", "mode": "100644", "size": 40},
    {"path": "link.py", "type": "blob", "mode": "120000", "size": 5},
    {"path": "sub", "type": "commit", "mode": "160000", "size": 0},
    {"path": "node_modules/dep/index.js", "type": "blob", "mode": "100644", "size": 5},
]


async def test_list_repository_files_selects_and_ignores() -> None:
    client = _client(_github_handler(tree=_TREE))
    listing = await list_repository_files(
        parse_repository("octocat/Hello-World"),
        settings=_settings(),
        client=client,
        resolver=_resolver(PUBLIC_IP),
    )
    paths = [candidate.path for candidate in listing.candidates]
    assert paths == ["README.md", "src/app.py", "src/util.ts"]
    # logo.png (unsupported), link.py (symlink), node_modules (excluded dir)
    assert listing.ignored_files == 3
    assert listing.ref == "main"
    assert listing.commit_sha == SHA
    assert listing.limit_reached is False


async def test_list_repository_files_honours_subpath() -> None:
    client = _client(_github_handler(tree=_TREE))
    listing = await list_repository_files(
        parse_repository("https://github.com/octocat/Hello-World/tree/main/src"),
        settings=_settings(),
        client=client,
        resolver=_resolver(PUBLIC_IP),
    )
    assert [candidate.path for candidate in listing.candidates] == [
        "src/app.py",
        "src/util.ts",
    ]


async def test_list_repository_files_caps_file_count() -> None:
    client = _client(_github_handler(tree=_TREE))
    listing = await list_repository_files(
        parse_repository("octocat/Hello-World"),
        settings=_settings(github_max_files=1),
        client=client,
        resolver=_resolver(PUBLIC_IP),
    )
    assert len(listing.candidates) == 1
    assert listing.limit_reached is True
    # the two dropped candidates are counted as excluded
    assert listing.ignored_files == 5


async def test_list_repository_files_empty_repository() -> None:
    client = _client(_github_handler(tree=[]))
    listing = await list_repository_files(
        parse_repository("octocat/Empty"),
        settings=_settings(),
        client=client,
        resolver=_resolver(PUBLIC_IP),
    )
    assert listing.candidates == []
    assert listing.ignored_files == 0


async def test_list_repository_files_rejects_non_public_host() -> None:
    client = _client(_github_handler(tree=_TREE))
    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/Hello-World"),
            settings=_settings(),
            client=client,
            resolver=_resolver("127.0.0.1"),
        )
    assert excinfo.value.status_code == 502


async def test_list_repository_files_rate_limit_is_503() -> None:
    client = _client(_github_handler(rate_limited=True))
    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/Hello-World"),
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 503


async def test_list_repository_files_missing_repo_is_404() -> None:
    client = _client(_github_handler(repo_status=404))
    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/DoesNotExist"),
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 404


async def test_list_repository_files_redirect_to_prohibited_host() -> None:
    client = _client(_github_handler(redirect_to="https://evil.example.com/steal"))
    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/Hello-World"),
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 502


async def test_list_repository_files_upstream_failure_is_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/Hello-World"),
            settings=_settings(),
            client=_client(handler),
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 502


async def test_list_repository_files_invalid_json_is_502() -> None:
    client = _client(_github_handler(bad_json=True))
    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/Hello-World"),
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 502


async def test_list_repository_files_truncated_tree_is_refused() -> None:
    # A truncated recursive tree means an unknown number of files are missing, so
    # the listing must fail rather than silently ingesting partial knowledge.
    client = _client(_github_handler(tree=_TREE, truncated=True))
    with pytest.raises(GitHubError) as excinfo:
        await list_repository_files(
            parse_repository("octocat/Hello-World"),
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 502
    assert "truncated" in str(excinfo.value)


# --- fetch_file_text ----------------------------------------------------------


async def test_fetch_file_text_returns_content() -> None:
    client = _client(_github_handler(files={"src/app.py": b"print('hello')\n"}))
    text = await fetch_file_text(
        parse_repository("octocat/Hello-World"),
        SHA,
        "src/app.py",
        settings=_settings(),
        client=client,
        resolver=_resolver(PUBLIC_IP),
    )
    assert text == "print('hello')"


async def test_fetch_file_text_rejects_binary() -> None:
    client = _client(_github_handler(files={"logo.bin": b"\x00\x01\x02binary"}))
    with pytest.raises(FetchError) as excinfo:
        await fetch_file_text(
            parse_repository("octocat/Hello-World"),
            SHA,
            "logo.bin",
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 422


async def test_fetch_file_text_rejects_empty() -> None:
    client = _client(_github_handler(files={"empty.py": b""}))
    with pytest.raises(FetchError) as excinfo:
        await fetch_file_text(
            parse_repository("octocat/Hello-World"),
            SHA,
            "empty.py",
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 422


async def test_fetch_file_text_rejects_oversize() -> None:
    client = _client(_github_handler(files={"big.py": b"x" * 1000}))
    with pytest.raises(FetchError) as excinfo:
        await fetch_file_text(
            parse_repository("octocat/Hello-World"),
            SHA,
            "big.py",
            settings=_settings(github_max_file_bytes=100),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 413


async def test_fetch_file_text_missing_file_is_404() -> None:
    client = _client(_github_handler(files={}))
    with pytest.raises(GitHubError) as excinfo:
        await fetch_file_text(
            parse_repository("octocat/Hello-World"),
            SHA,
            "missing.py",
            settings=_settings(),
            client=client,
            resolver=_resolver(PUBLIC_IP),
        )
    assert excinfo.value.status_code == 404

"""API tests for ``POST /documents/github`` (Phase 2, Task 013).

The ingestion-service dependency is replaced with an in-memory stub and the HTTP
client dependency with a ``MockTransport`` client, while DNS is faked by swapping
``app.services.github_fetch.resolve_host``. This exercises routing, reference
validation, the SSRF guard, file selection, per-file skip/fail accounting and the
"no ingestion after rejection" guarantee without any live network, DNS, Qdrant or
Ollama.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
import pytest
from httpx import ASGITransport

from app.clients import get_fetch_client
from app.config import Settings
from app.main import app
from app.routers.documents import get_ingestion_service
from app.services import github_fetch
from app.services.ingestion import IngestionResult
from app.services.ollama import OllamaError
from tests.test_github_fetch import PUBLIC_IP, SHA, _github_handler, _resolver


class _StubService:
    """Minimal stand-in for :class:`IngestionService`."""

    def __init__(self, *, settings: Settings | None = None, fail: bool = False) -> None:
        self._settings = settings or Settings(_env_file=None)  # type: ignore[call-arg]
        self._fail = fail
        self.replaced: list[dict] = []
        self.pruned: list[dict] = []

    @property
    def settings(self) -> Settings:
        return self._settings

    async def replace_document(
        self,
        *,
        text,
        document_id=None,
        metadata=None,
        source_type=None,
        source_uri=None,
    ) -> IngestionResult:
        if self._fail:
            raise OllamaError("embedding service unavailable")
        self.replaced.append(
            {
                "text": text,
                "document_id": document_id,
                "metadata": metadata,
                "source_type": source_type,
                "source_uri": source_uri,
            }
        )
        return IngestionResult(
            document_id=document_id or "generated-id", chunks=1, point_ids=["p0"]
        )

    async def prune_stale_documents(
        self, *, match_key, match_value, path_key, keep_paths, scope_prefix=""
    ) -> int:
        self.pruned.append(
            {
                "match_key": match_key,
                "match_value": match_value,
                "path_key": path_key,
                "keep_paths": keep_paths,
                "scope_prefix": scope_prefix,
            }
        )
        return 0


@asynccontextmanager
async def _api_client(service, fetch_client, *, resolver=None):
    app.dependency_overrides[get_ingestion_service] = lambda: service
    app.dependency_overrides[get_fetch_client] = lambda: fetch_client
    original = github_fetch.resolve_host
    if resolver is not None:
        github_fetch.resolve_host = resolver
    try:
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.clear()
        github_fetch.resolve_host = original


_README = {"path": "README.md", "type": "blob", "mode": "100644", "size": 20}
_APP = {"path": "src/app.py", "type": "blob", "mode": "100644", "size": 15}


def _client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --- happy path ---------------------------------------------------------------


async def test_github_ingests_repository_files() -> None:
    service = _StubService()
    handler = _github_handler(
        tree=[_README, _APP, {"path": "logo.png", "type": "blob", "mode": "100644"}],
        files={"README.md": b"# Hello", "src/app.py": b"print('hi')"},
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github",
            json={"repository_url": "https://github.com/octocat/Hello-World"},
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["owner"] == "octocat"
    assert body["repository"] == "Hello-World"
    assert body["ref"] == "main"
    assert body["commit_sha"] == SHA
    assert body["files_selected"] == 2
    assert body["files_processed"] == 2
    assert body["files_skipped"] == 0
    assert body["files_failed"] == 0
    assert body["files_excluded"] == 1  # logo.png
    assert body["total_chunks"] == 2
    assert body["limit_reached"] is False
    assert {d["path"] for d in body["documents"]} == {"README.md", "src/app.py"}

    ids = {item["document_id"] for item in service.replaced}
    assert ids == {
        "github:octocat/Hello-World:README.md",
        "github:octocat/Hello-World:src/app.py",
    }


async def test_github_sets_authoritative_source_metadata() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github",
            json={
                "repository_url": "octocat/Hello-World",
                "metadata": {"repository_url": "spoofed", "tag": "custom"},
            },
        )

    assert resp.status_code == 201
    metadata = service.replaced[0]["metadata"]
    assert metadata["source_type"] == "github"
    assert metadata["repository_url"] == "https://github.com/octocat/Hello-World"
    assert metadata["repository_owner"] == "octocat"
    assert metadata["repository_name"] == "Hello-World"
    assert metadata["repository_ref"] == "main"
    assert metadata["repository_commit"] == SHA
    assert metadata["file_path"] == "README.md"
    assert metadata["tag"] == "custom"


async def test_github_scopes_file_document_ids_to_repository() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github",
            json={"repository_url": "octocat/Hello-World", "document_id": "repo-1"},
        )

    assert resp.status_code == 201
    # The caller prefix is combined with the repository identity and the path, and
    # deliberately excludes the commit, so a newer commit targets the same id.
    assert (
        service.replaced[0]["document_id"] == "repo-1:octocat/Hello-World:README.md"
    )


async def test_github_document_id_is_stable_across_commits() -> None:
    service = _StubService()
    sha_a, sha_b = "a" * 40, "b" * 40
    handler_a = _github_handler(files={"README.md": b"# A"}, sha=sha_a)
    handler_b = _github_handler(files={"README.md": b"# B"}, sha=sha_b)
    async with _api_client(service, _client_for(handler_a), resolver=_resolver(PUBLIC_IP)) as client:
        first = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )
    async with _api_client(service, _client_for(handler_b), resolver=_resolver(PUBLIC_IP)) as client:
        second = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert first.json()["commit_sha"] == sha_a
    assert second.json()["commit_sha"] == sha_b
    # Same document id across two different commits, so the new commit replaces
    # the file's content rather than adding a second, stale copy.
    first_id = first.json()["documents"][0]["document_id"]
    second_id = second.json()["documents"][0]["document_id"]
    assert first_id == second_id
    assert sha_a not in first_id and sha_b not in first_id


async def test_github_honours_explicit_ref() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github",
            json={"repository_url": "octocat/Hello-World", "ref": "v2.0"},
        )

    assert resp.status_code == 201
    assert resp.json()["ref"] == "v2.0"


async def test_github_empty_repository_is_201_with_no_files() -> None:
    service = _StubService()
    handler = _github_handler(tree=[])
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Empty"}
        )

    assert resp.status_code == 201
    assert resp.json()["files_processed"] == 0
    assert resp.json()["files_selected"] == 0
    assert service.replaced == []


# --- rejections: no ingestion, no requests -----------------------------------


async def test_github_rejects_non_github_host_without_requesting() -> None:
    service = _StubService()
    called = False

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    async with _api_client(service, _client_for(handler)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "https://gitlab.com/o/r"}
        )

    assert resp.status_code == 400
    assert service.replaced == []
    assert called is False


@pytest.mark.parametrize(
    "value",
    [
        "https://github.com/o/r/blob/main/file.py",
        "ftp://github.com/o/r",
        "https://github.com/o",
        "not a url",
    ],
)
async def test_github_rejects_invalid_references(value: str) -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post("/documents/github", json={"repository_url": value})

    assert resp.status_code == 400
    assert service.replaced == []


async def test_github_rejects_redirect_to_prohibited_destination() -> None:
    service = _StubService()
    handler = _github_handler(redirect_to="https://169.254.169.254/meta")
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 502
    assert service.replaced == []


async def test_github_missing_repository_is_404() -> None:
    service = _StubService()
    handler = _github_handler(repo_status=404)
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Missing"}
        )

    assert resp.status_code == 404
    assert service.replaced == []


# --- resource limits and file selection --------------------------------------


async def test_github_excludes_unsupported_and_directories() -> None:
    service = _StubService()
    handler = _github_handler(
        tree=[
            {"path": "logo.png", "type": "blob", "mode": "100644", "size": 10},
            {"path": "node_modules/dep/index.js", "type": "blob", "mode": "100644"},
            {"path": "package-lock.json", "type": "blob", "mode": "100644"},
        ],
        files={},
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    assert resp.json()["files_excluded"] == 3
    assert resp.json()["files_processed"] == 0
    assert service.replaced == []


async def test_github_skips_binary_files() -> None:
    service = _StubService()
    handler = _github_handler(files={"bin.py": b"\x00\x01binary"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["files_skipped"] == 1
    assert body["files_processed"] == 0
    assert "binary" in body["skipped"][0]["reason"]
    assert service.replaced == []


async def test_github_skips_oversize_individual_file() -> None:
    service = _StubService(settings=Settings(_env_file=None, github_max_file_bytes=50))  # type: ignore[call-arg]
    handler = _github_handler(files={"big.py": b"x" * 500})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    assert resp.json()["files_skipped"] == 1
    assert service.replaced == []


async def test_github_stops_at_total_size_limit() -> None:
    service = _StubService(
        settings=Settings(_env_file=None, github_max_total_bytes=10)  # type: ignore[call-arg]
    )
    handler = _github_handler(
        files={"a.py": b"aaaa", "b.py": b"bbbb", "c.py": b"cccc"}
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["files_processed"] == 2
    assert body["files_skipped"] == 1
    assert "total size" in body["skipped"][0]["reason"]
    assert len(service.replaced) == 2


async def test_github_caps_file_count() -> None:
    service = _StubService(settings=Settings(_env_file=None, github_max_files=1))  # type: ignore[call-arg]
    handler = _github_handler(
        tree=[_README, _APP], files={"README.md": b"# Hi", "src/app.py": b"x=1"}
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["files_selected"] == 1
    assert body["limit_reached"] is True
    assert body["files_excluded"] == 1
    assert len(service.replaced) == 1


# --- upstream failures --------------------------------------------------------


async def test_github_rate_limit_is_503() -> None:
    service = _StubService()
    handler = _github_handler(rate_limited=True)
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 503
    assert "rate limit" in resp.json()["detail"].lower()
    assert service.replaced == []


async def test_github_upstream_failure_is_502() -> None:
    service = _StubService()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 502
    assert service.replaced == []


async def test_github_rejects_private_address() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver("10.0.0.5")) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 502
    assert service.replaced == []


async def test_github_partial_failure_reports_failed_file() -> None:
    service = _StubService()
    handler = _github_handler(
        tree=[_README, _APP],
        files={"README.md": b"# Hello", "src/app.py": b"x=1"},
        file_status={"src/app.py": 404},
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["files_processed"] == 1
    assert body["files_failed"] == 1
    assert body["failed"][0]["path"] == "src/app.py"
    assert len(service.replaced) == 1


async def test_github_rejects_missing_repository_url() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler)) as client:
        resp = await client.post("/documents/github", json={"document_id": "d"})

    assert resp.status_code == 422
    assert service.replaced == []


# --- replacement integrity ----------------------------------------------------


async def test_github_failed_replacement_is_reported_not_hidden() -> None:
    service = _StubService(fail=True)
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    # A per-file ingestion failure is surfaced as a failed file, never claimed as
    # success, and no file is silently dropped.
    assert resp.status_code == 201
    body = resp.json()
    assert body["files_processed"] == 0
    assert body["files_failed"] == 1
    assert body["failed"][0]["path"] == "README.md"
    assert "embedding" in body["failed"][0]["reason"]
    assert service.replaced == []


async def test_github_different_repositories_do_not_collide() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        first = await client.post(
            "/documents/github",
            json={"repository_url": "octocat/Hello-World", "document_id": "shared"},
        )
        second = await client.post(
            "/documents/github",
            json={"repository_url": "octocat/Other-Repo", "document_id": "shared"},
        )

    assert first.status_code == 201
    assert second.status_code == 201
    first_id = first.json()["documents"][0]["document_id"]
    second_id = second.json()["documents"][0]["document_id"]
    assert first_id != second_id


async def test_github_truncated_tree_is_502_without_ingesting() -> None:
    service = _StubService()
    handler = _github_handler(files={"README.md": b"# Hello"}, truncated=True)
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 502
    assert "truncated" in resp.json()["detail"].lower()
    assert service.replaced == []


# --- latest-state pruning -----------------------------------------------------


async def test_github_prunes_removed_files_after_complete_ingestion() -> None:
    service = _StubService()
    handler = _github_handler(
        tree=[_README, _APP], files={"README.md": b"# Hello", "src/app.py": b"x=1"}
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    # After a complete listing the repository is pruned down to the files that are
    # still present, so files removed or renamed away do not linger as stale
    # results. The keep set is exactly the selected paths.
    assert len(service.pruned) == 1
    prune = service.pruned[0]
    assert prune["match_key"] == "repository_url"
    assert prune["match_value"] == "https://github.com/octocat/Hello-World"
    assert prune["path_key"] == "file_path"
    assert prune["keep_paths"] == {"README.md", "src/app.py"}
    assert prune["scope_prefix"] == ""


async def test_github_scopes_pruning_to_the_ingested_subpath() -> None:
    service = _StubService()
    handler = _github_handler(tree=[_APP], files={"src/app.py": b"x=1"})
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github",
            json={"repository_url": "https://github.com/octocat/Hello-World/tree/main/src"},
        )

    assert resp.status_code == 201
    assert service.pruned[0]["scope_prefix"] == "src/"
    assert service.pruned[0]["keep_paths"] == {"src/app.py"}


async def test_github_does_not_prune_when_file_count_is_capped() -> None:
    service = _StubService(settings=Settings(_env_file=None, github_max_files=1))  # type: ignore[call-arg]
    handler = _github_handler(
        tree=[_README, _APP], files={"README.md": b"# Hi", "src/app.py": b"x=1"}
    )
    async with _api_client(service, _client_for(handler), resolver=_resolver(PUBLIC_IP)) as client:
        resp = await client.post(
            "/documents/github", json={"repository_url": "octocat/Hello-World"}
        )

    assert resp.status_code == 201
    assert resp.json()["limit_reached"] is True
    # A capped listing is not authoritative about which files still exist, so it
    # must never be used to delete documents.
    assert service.pruned == []

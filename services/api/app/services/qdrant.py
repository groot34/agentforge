"""Thin asynchronous client for the Qdrant REST API.

No third-party Qdrant SDK is used (see the "Qdrant access over REST" decision in
``docs/DECISIONS.md``): the client speaks Qdrant's HTTP/JSON API directly over
the shared ``httpx.AsyncClient`` created during application startup, exactly as
the Ollama service does. This keeps the dependency surface unchanged and the
lifecycle in one place.

The client is deliberately small and typed: it manages one collection and
exposes the operations the vector store needs — ensure collection, upsert,
search, retrieve and delete — with explicit validation and a single error type.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# Cosine distance is the right choice for normalised text embeddings
# (nomic-embed-text vectors have an L2 norm of ~1.0).
COSINE_DISTANCE = "Cosine"


class QdrantError(Exception):
    """Raised when Qdrant is unreachable or returns an error/invalid response."""


@dataclass(frozen=True)
class Point:
    """A single vector point to store in the collection."""

    id: str | int
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoredPoint:
    """A search hit: a stored point with its similarity score."""

    id: str | int
    score: float
    payload: dict[str, Any] = field(default_factory=dict)


def match_filter(key: str, value: Any) -> dict[str, Any]:
    """Build a Qdrant filter matching points whose payload ``key`` equals ``value``.

    Shared by count, filter-delete and filtered search so the filter shape lives
    in exactly one place.
    """
    return {"must": [{"key": key, "match": {"value": value}}]}


class QdrantClient:
    """Minimal async wrapper around the Qdrant REST API for one collection."""

    def __init__(
        self,
        *,
        base_url: str,
        collection: str,
        vector_size: int,
        http_client: httpx.AsyncClient,
        timeout: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._collection = collection
        self._vector_size = vector_size
        self._http = http_client
        self._timeout = timeout

    @property
    def collection(self) -> str:
        return self._collection

    @property
    def vector_size(self) -> int:
        return self._vector_size

    # -- internals ---------------------------------------------------------

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        """Send a request to Qdrant, converting transport failures to QdrantError.

        ``timeout`` overrides the client's configured request budget for this one
        call (e.g. a short readiness probe); when omitted the client's default is
        used.
        """
        url = f"{self._base_url}{path}"
        try:
            return await self._http.request(
                method,
                url,
                json=json,
                params=params,
                timeout=self._timeout if timeout is None else timeout,
            )
        except httpx.HTTPError as exc:
            logger.error("Qdrant %s %s failed: %s", method, path, exc)
            raise QdrantError(f"Qdrant request failed: {exc}") from exc

    @staticmethod
    def _ensure_ok(resp: httpx.Response, action: str) -> None:
        if resp.status_code >= 400:
            logger.error("Qdrant %s failed: HTTP %s", action, resp.status_code)
            raise QdrantError(
                f"Qdrant {action} failed: HTTP {resp.status_code}: {resp.text}"
            )

    @staticmethod
    def _parse_json(resp: httpx.Response, action: str) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError as exc:
            raise QdrantError(f"Qdrant {action} returned invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise QdrantError(f"Qdrant {action} returned an unexpected body")
        return data

    def _validate_vector(self, vector: list[float]) -> None:
        if not isinstance(vector, list) or not vector:
            raise ValueError("vector must be a non-empty list of floats")
        if len(vector) != self._vector_size:
            raise ValueError(
                "vector dimension mismatch: "
                f"expected {self._vector_size}, got {len(vector)}"
            )
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vector):
            raise ValueError("vector must contain only numbers")

    # -- collection management --------------------------------------------

    async def collection_exists(self) -> bool:
        """Return True if the collection exists, False otherwise."""
        resp = await self._send("GET", f"/collections/{self._collection}")
        if resp.status_code == 404:
            return False
        self._ensure_ok(resp, "collection lookup")
        return True

    async def ensure_collection(self) -> bool:
        """Create the collection if missing. Return True when it was created.

        Idempotent: an existing collection is left untouched, so calling this on
        every startup is safe.
        """
        if await self.collection_exists():
            return False
        body = {"vectors": {"size": self._vector_size, "distance": COSINE_DISTANCE}}
        resp = await self._send(
            "PUT", f"/collections/{self._collection}", json=body
        )
        self._ensure_ok(resp, "collection create")
        logger.info(
            "Created Qdrant collection %s (%d dims, %s)",
            self._collection,
            self._vector_size,
            COSINE_DISTANCE,
        )
        return True

    async def delete_collection(self) -> None:
        """Delete the whole collection (used by tests and maintenance)."""
        resp = await self._send("DELETE", f"/collections/{self._collection}")
        if resp.status_code not in (200, 404):
            self._ensure_ok(resp, "collection delete")

    # -- point operations --------------------------------------------------

    async def upsert(self, points: list[Point]) -> int:
        """Insert or overwrite points. Return the number of points written."""
        if not points:
            return 0
        for point in points:
            self._validate_vector(point.vector)
        body = {
            "points": [
                {"id": p.id, "vector": p.vector, "payload": p.payload} for p in points
            ]
        }
        resp = await self._send(
            "PUT",
            f"/collections/{self._collection}/points",
            json=body,
            params={"wait": "true"},
        )
        self._ensure_ok(resp, "upsert")
        return len(points)

    async def search(
        self,
        vector: list[float],
        *,
        limit: int = 5,
        with_payload: bool = True,
        query_filter: dict[str, Any] | None = None,
    ) -> list[ScoredPoint]:
        """Return the ``limit`` closest points to ``vector`` by cosine similarity.

        ``query_filter`` is an optional Qdrant filter (see :func:`match_filter`)
        that restricts the search to a subset of points.
        """
        if limit < 1:
            raise ValueError("limit must be >= 1")
        self._validate_vector(vector)
        body: dict[str, Any] = {
            "vector": vector,
            "limit": limit,
            "with_payload": with_payload,
        }
        if query_filter is not None:
            body["filter"] = query_filter
        resp = await self._send(
            "POST", f"/collections/{self._collection}/points/search", json=body
        )
        self._ensure_ok(resp, "search")
        data = self._parse_json(resp, "search")
        return [
            ScoredPoint(
                id=item["id"],
                score=float(item.get("score", 0.0)),
                payload=item.get("payload") or {},
            )
            for item in data.get("result", []) or []
        ]

    async def retrieve(
        self, ids: list[str | int], *, with_payload: bool = True
    ) -> list[dict[str, Any]]:
        """Fetch stored points by id. Return the raw point dicts (id + payload)."""
        if not ids:
            return []
        body = {"ids": ids, "with_payload": with_payload}
        resp = await self._send(
            "POST", f"/collections/{self._collection}/points", json=body
        )
        self._ensure_ok(resp, "retrieve")
        data = self._parse_json(resp, "retrieve")
        return list(data.get("result", []) or [])

    async def delete(self, ids: list[str | int]) -> int:
        """Delete points by id. Return the number of ids requested for deletion."""
        if not ids:
            return 0
        body = {"points": list(ids)}
        resp = await self._send(
            "POST",
            f"/collections/{self._collection}/points/delete",
            json=body,
            params={"wait": "true"},
        )
        self._ensure_ok(resp, "delete")
        return len(ids)

    async def count(self, *, key: str, value: Any) -> int:
        """Return the number of points whose payload ``key`` equals ``value``."""
        body = {"filter": match_filter(key, value), "exact": True}
        resp = await self._send(
            "POST", f"/collections/{self._collection}/points/count", json=body
        )
        self._ensure_ok(resp, "count")
        data = self._parse_json(resp, "count")
        result = data.get("result") or {}
        return int(result.get("count", 0))

    async def delete_where(self, *, key: str, value: Any) -> None:
        """Delete every point whose payload ``key`` equals ``value``."""
        body = {"filter": match_filter(key, value)}
        resp = await self._send(
            "POST",
            f"/collections/{self._collection}/points/delete",
            json=body,
            params={"wait": "true"},
        )
        self._ensure_ok(resp, "delete_by_filter")

    async def scroll(
        self, *, key: str, value: Any, page_size: int = 256
    ) -> list[dict[str, Any]]:
        """Return raw points (``{id, payload}``) whose payload ``key`` equals ``value``.

        Uses Qdrant's scroll API and follows ``next_page_offset`` so all matching
        points are returned regardless of how many exist. Payloads are included
        (vectors are not), so callers can inspect a field such as ``file_path`` to
        find stored documents that are no longer part of their source.
        """
        if page_size < 1:
            raise ValueError("page_size must be >= 1")
        points_out: list[dict[str, Any]] = []
        offset: Any = None
        while True:
            body: dict[str, Any] = {
                "filter": match_filter(key, value),
                "limit": page_size,
                "with_payload": True,
                "with_vector": False,
            }
            if offset is not None:
                body["offset"] = offset
            resp = await self._send(
                "POST", f"/collections/{self._collection}/points/scroll", json=body
            )
            self._ensure_ok(resp, "scroll")
            data = self._parse_json(resp, "scroll")
            result = data.get("result") or {}
            points = result.get("points") or []
            points_out.extend(points)
            offset = result.get("next_page_offset")
            if offset is None or not points:
                break
        return points_out

    async def scroll_ids(
        self, *, key: str, value: Any, page_size: int = 256
    ) -> list[str | int]:
        """Return the ids of every point whose payload ``key`` equals ``value``.

        Thin wrapper over :meth:`scroll`, used to snapshot a document's superseded
        points before a replacement.
        """
        points = await self.scroll(key=key, value=value, page_size=page_size)
        return [point["id"] for point in points]

    async def is_ready(self, *, timeout: float | None = None) -> bool:
        """Return True when Qdrant answers its readiness probe (``GET /readyz``).

        Readiness is determined by the HTTP status: Qdrant returns ``200`` only
        when it is ready and a non-success status otherwise. A transport failure
        (unreachable, timeout) is reported as ``False`` rather than raised, so an
        unexpected Qdrant response can never break a caller's health check.
        ``timeout`` optionally bounds the probe for this one call.
        """
        try:
            resp = await self._send("GET", "/readyz", timeout=timeout)
        except QdrantError:
            return False
        return resp.status_code < 400

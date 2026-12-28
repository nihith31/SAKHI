"""Text embeddings through Gemini's native REST API (no local ML model needed).

Query and document vectors use different task types, which improves retrieval,
and vectors are L2-normalised because Gemini does not normalise truncated
(768-dim) outputs.
"""
import logging
import math
import time
from typing import List, Optional

import httpx

from app.config import settings

log = logging.getLogger("sakhi.embeddings")


class EmbeddingError(Exception):
    pass


def _normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


class EmbeddingService:
    def __init__(self):
        self._client: Optional[httpx.Client] = None

    @property
    def configured(self) -> bool:
        return bool(settings.GEMINI_API_KEY)

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                base_url=settings.GEMINI_NATIVE_URL,
                headers={"x-goog-api-key": settings.GEMINI_API_KEY},
                timeout=30,
            )
        return self._client

    def _embed(self, text: str, task_type: str) -> List[float]:
        payload = {
            "content": {"parts": [{"text": text}]},
            "taskType": task_type,
            "outputDimensionality": settings.EMBEDDING_DIMS,
        }
        last_error = None
        for attempt in range(4):
            try:
                resp = self._http().post(
                    f"/models/{settings.EMBEDDING_MODEL}:embedContent", json=payload
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_error = f"HTTP {resp.status_code}"
                    time.sleep(2 ** attempt)
                    continue
                resp.raise_for_status()
                values = resp.json()["embedding"]["values"]
                if len(values) != settings.EMBEDDING_DIMS:
                    raise EmbeddingError(
                        f"Expected {settings.EMBEDDING_DIMS} dims, got {len(values)}"
                    )
                return _normalize(values)
            except httpx.HTTPStatusError as e:
                raise EmbeddingError(f"Embedding request rejected: HTTP {e.response.status_code}") from e
            except httpx.HTTPError as e:
                last_error = type(e).__name__
                time.sleep(2 ** attempt)
        raise EmbeddingError(f"Embedding service unavailable ({last_error})")

    def embed_query(self, text: str) -> List[float]:
        return self._embed(text, "RETRIEVAL_QUERY")

    def embed_document(self, text: str) -> List[float]:
        return self._embed(text, "RETRIEVAL_DOCUMENT")


embedding_service = EmbeddingService()

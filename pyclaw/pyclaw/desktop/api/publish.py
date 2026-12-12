"""桌面端自媒体 API 封装（侧栏 / 作品库 / 素材库共用）。"""

from __future__ import annotations

import urllib.parse
from typing import Any

from ..client import GatewayClient, GatewayError

__all__ = ["PublishApi", "GatewayError"]


class PublishApi:
    def __init__(self, client: GatewayClient):
        self._client = client

    def list_works(self, *, limit: int = 40, status: str | None = None) -> list[dict]:
        query = f"limit={limit}"
        if status:
            query += f"&status={urllib.parse.quote(status)}"
        data = self._client.json(f"/api/publish/works?{query}")
        return list(data.get("works") or [])

    def prepare_work(
        self,
        work_id: str,
        *,
        platforms: list[str],
        adapt_from_personas: bool = False,
        **extra: Any,
    ) -> dict:
        wid = urllib.parse.quote(work_id, safe="")
        body: dict[str, Any] = {
            "platforms": platforms,
            "adapt_from_personas": adapt_from_personas,
            **extra,
        }
        return self._client.json(f"/api/publish/works/{wid}/prepare", method="POST", data=body)

    def infer_audience(self, *, days: int = 90, hit_percentile: float = 70, apply: bool = True) -> dict:
        return self._client.json(
            "/api/publish/personas/infer",
            method="POST",
            data={"days": days, "hit_percentile": hit_percentile, "apply": apply},
        )

    def list_creative(
        self,
        *,
        kind: str | None = None,
        limit: int = 80,
        status: str = "active",
    ) -> list[dict]:
        parts = [f"limit={limit}", f"status={urllib.parse.quote(status)}"]
        if kind:
            parts.append(f"kind={urllib.parse.quote(kind)}")
        data = self._client.json(f"/api/publish/creative?{'&'.join(parts)}")
        return list(data.get("items") or [])

    def compose_creative(self, item_ids: list[str]) -> dict:
        return self._client.json(
            "/api/publish/creative/compose",
            method="POST",
            data={"item_ids": item_ids},
        )

    def prepare_creative(
        self,
        item_ids: list[str],
        *,
        platforms: list[str],
        adapt_from_personas: bool = False,
    ) -> dict:
        return self._client.json(
            "/api/publish/creative/prepare",
            method="POST",
            data={
                "item_ids": item_ids,
                "platforms": platforms,
                "adapt_from_personas": adapt_from_personas,
            },
        )
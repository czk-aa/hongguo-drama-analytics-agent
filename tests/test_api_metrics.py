"""监控指标测试：请求/问答/阶段/模型四组指标要能读、能累加。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.llm import FakeLLM
from api.metrics import MeteredLLM, MetricsRegistry
from api.server import create_app

TODAY = "2026-01-07"


@pytest.fixture(scope="module")
def client(e2e_lake: Path):
    app = create_app(lake=e2e_lake, today=TODAY, use_llm=False, api_keys={})
    with TestClient(app) as test_client:
        yield test_client


def test_metrics_snapshot_counts_requests_and_ask(client: TestClient) -> None:
    client.get("/api/health")
    client.post("/api/ask", json={"question": "最近7天的完播率"})
    data = client.get("/api/metrics").json()

    assert data["uptime_seconds"] >= 0
    assert data["requests"]["total"] >= 2
    assert data["requests"]["by_endpoint"]["/api/ask"] >= 1
    assert data["ask"]["total"] >= 1
    assert data["ask"]["by_route"]["metric"] >= 1
    assert data["ask"]["latency"]["p50_ms"] >= 0
    assert "route" in data["stages"]
    assert data["stages"]["route"]["count"] >= 1
    assert data["llm"]["calls"] == 0


def test_metrics_counts_failed_requests(client: TestClient) -> None:
    client.get("/api/dashboard/overview?days=0")
    data = client.get("/api/metrics").json()
    assert data["requests"]["errors"] >= 1


def test_metered_llm_records_calls_and_tokens() -> None:
    registry = MetricsRegistry()
    llm = FakeLLM(replies=["SELECT 1 AS value"])
    llm.last_usage = {"total_tokens": 42}
    metered = MeteredLLM(llm, registry)
    assert metered.complete("hi") == "SELECT 1 AS value"
    snapshot = registry.snapshot()
    assert snapshot["llm"]["calls"] == 1
    assert snapshot["llm"]["tokens"] == 42
    assert snapshot["llm"]["latency"]["count"] == 1


def test_metered_llm_counts_errors() -> None:
    class Broken:
        def complete(self, prompt: str, system: str | None = None) -> str:
            raise RuntimeError("boom")

    registry = MetricsRegistry()
    with pytest.raises(RuntimeError):
        MeteredLLM(Broken(), registry).complete("hi")
    assert registry.snapshot()["llm"]["errors"] == 1

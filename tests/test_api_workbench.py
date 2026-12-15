"""工作台 API 测试：SSE 事件序列、结果契约、拒答与参数校验。

全部跑在 7 天小型数据湖 + 无模型模式上，不依赖网络。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.server import create_app


@pytest.fixture(scope="module")
def client(e2e_lake: Path):
    app = create_app(lake=e2e_lake, today="2026-01-07", use_llm=False)
    with TestClient(app) as test_client:
        yield test_client


def _events(text: str) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        event, data = "message", None
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if data is not None:
            out.append((event, data))
    return out


def test_index_page(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "数据分析工作台" in resp.text
    assert 'id="root"' in resp.text


def test_legacy_pages_removed(client: TestClient) -> None:
    assert client.get("/legacy").status_code == 404
    assert client.get("/legacy/dashboards").status_code == 404


def test_root_redirect_preserves_query(client: TestClient) -> None:
    resp = client.get("/?q=abc", follow_redirects=False)
    assert resp.status_code == 307
    assert resp.headers["location"] == "/app/?q=abc"


def test_health(client: TestClient) -> None:
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert data["today"] == "2026-01-07"
    assert data["llm"] is False
    assert data["metric_count"] == 42


def test_ask_streams_pipeline_and_result(client: TestClient) -> None:
    resp = client.post("/api/ask", json={"question": "最近7天的完播率是多少"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = _events(resp.text)
    stages = [data.get("node") for event, data in events if event == "stage"]
    assert stages[:2] == ["route", "semantic"]
    assert "chart" in stages and "critic" in stages and "answer" in stages

    done = [data for event, data in events if event == "done"][-1]
    assert done["route"] == "metric"
    assert done["metric_id"] == "content_finish_rate"
    assert done["chart"]["chart_type"] == "line"
    assert done["chart"]["valid"] is True
    assert done["critic"]["passed"] is True
    assert "口径" in done["answer"]
    assert done["sql"].lstrip().upper().startswith("SELECT")
    assert len(done["trace_id"]) == 12
    assert done["row_count"] >= 1
    assert done["unit"] == "ratio"


def test_ask_refusal_is_streamed_not_fabricated(client: TestClient) -> None:
    resp = client.post("/api/ask", json={"question": "预测下个月的投放ROI"})
    events = _events(resp.text)
    done = [data for event, data in events if event == "done"][-1]
    assert done["route"] == "unsupported"
    assert "不回答" in done["answer"]
    assert not done["rows"]


def test_ask_forecast_route_exposes_contract_fields(client: TestClient) -> None:
    # 7 天小湖不满足 28 天门槛：必须明确"不预测"，而不是硬给一个数
    resp = client.post("/api/ask", json={"question": "预测下周的日活"})
    events = _events(resp.text)
    stages = [data.get("node") for event, data in events if event == "stage"]
    assert "forecast" in stages
    done = [data for event, data in events if event == "done"][-1]
    assert done["route"] == "forecast"
    assert done["forecast"]["reason"]
    assert done["rows"] == []
    assert "不预测" in done["answer"]


def test_ask_anomaly_route_returns_signals_field(client: TestClient) -> None:
    # 7 天小湖不够 14 天历史，检测必然为空，但要保证契约字段存在且回答不拒答
    resp = client.post("/api/ask", json={"question": "为什么最近7天付费率下降了"})
    events = _events(resp.text)
    stages = [data.get("node") for event, data in events if event == "stage"]
    assert "anomaly" in stages
    done = [data for event, data in events if event == "done"][-1]
    assert done["route"] == "anomaly"
    assert done["anomalies"] == []
    assert "异常" in done["answer"] and "口径" in done["answer"]
    assert not done["rows"]


@pytest.mark.parametrize("payload", [{"question": "   "}, {"question": "问" * 501}])
def test_ask_rejects_bad_input(client: TestClient, payload: dict[str, str]) -> None:
    assert client.post("/api/ask", json=payload).status_code == 400

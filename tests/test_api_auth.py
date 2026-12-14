"""API 鉴权与行级隔离测试：角色、令牌、渠道切片。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.auth import load_principals
from api.server import create_app

TODAY = "2026-01-07"
KEYS = {
    "tok-viewer": {"role": "viewer", "name": "运营"},
    "tok-analyst": {"role": "analyst", "name": "分析师"},
    "tok-scoped": {"role": "analyst", "name": "渠道分析", "channels": ["1"]},
    "tok-admin": {"role": "admin", "name": "管理员"},
}


@pytest.fixture(scope="module")
def client(e2e_lake: Path):
    principals = load_principals(json.dumps(KEYS))
    app = create_app(lake=e2e_lake, today=TODAY, use_llm=False, api_keys=principals)
    with TestClient(app) as test_client:
        yield test_client


def _auth(token: str) -> dict[str, str]:
    return {"X-API-Key": token}


def _done(body: str) -> dict:
    for block in body.split("\n\n"):
        event = data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if event == "done" and data is not None:
            return data
    raise AssertionError("SSE 里没有 done 事件")


def test_auth_disabled_by_default(e2e_lake: Path) -> None:
    with TestClient(create_app(lake=e2e_lake, today=TODAY, use_llm=False, api_keys={})) as open_app:
        assert open_app.get("/api/dashboards").status_code == 200
        assert open_app.get("/api/health").json()["auth"] is False


def test_health_is_public_but_reports_auth(client: TestClient) -> None:
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert data["auth"] is True


def test_missing_or_bad_token_is_rejected(client: TestClient) -> None:
    assert client.get("/api/dashboards").status_code == 401
    assert client.get("/api/dashboards", headers=_auth("nope")).status_code == 401


def test_viewer_can_read_but_not_ask(client: TestClient) -> None:
    assert client.get("/api/dashboards", headers=_auth("tok-viewer")).status_code == 200
    assert client.get("/api/dashboard/content", headers=_auth("tok-viewer")).status_code == 200
    resp = client.post(
        "/api/ask", json={"question": "最近7天的完播率"}, headers=_auth("tok-viewer")
    )
    assert resp.status_code == 403


def test_analyst_can_ask_and_admin_sees_metrics(client: TestClient) -> None:
    resp = client.post(
        "/api/ask", json={"question": "最近7天的完播率"}, headers=_auth("tok-analyst")
    )
    assert resp.status_code == 200
    assert client.get("/api/metrics", headers=_auth("tok-analyst")).status_code == 403
    assert client.get("/api/metrics", headers=_auth("tok-admin")).status_code == 200


def test_scoped_token_only_sees_its_channels(client: TestClient) -> None:
    body = client.post(
        "/api/ask", json={"question": "最近7天各渠道的日活"}, headers=_auth("tok-scoped")
    ).text
    done = _done(body)
    assert done["route"] == "metric"
    assert done["rows"], "受限令牌仍然应该能看到自己渠道的数据"
    assert all(str(row.get("channel_id")) == "1" for row in done["rows"])


def test_scoped_token_cannot_run_global_analysis(client: TestClient) -> None:
    body = client.post(
        "/api/ask", json={"question": "预测下周的日活"}, headers=_auth("tok-scoped")
    ).text
    done = _done(body)
    assert done["route"] == "unsupported"
    assert "渠道" in done["answer"]
    assert not done["rows"]


def test_scoped_token_dashboard_is_filtered_and_hides_prediction(client: TestClient) -> None:
    data = client.get("/api/dashboard/overview?days=7", headers=_auth("tok-scoped")).json()
    assert data["prediction"] is None
    channel_table = next(table for table in data["tables"] if table["dim"] == "channel_id")
    assert [str(row["channel_id"]) for row in channel_table["rows"]] == ["1"]


def test_scoped_token_cannot_export_whole_report(client: TestClient) -> None:
    assert client.get("/api/report", headers=_auth("tok-scoped")).status_code == 403
    assert client.get("/api/report", headers=_auth("tok-admin")).status_code == 200


def test_query_token_sets_cookie(client: TestClient) -> None:
    resp = client.get("/api/dashboards?token=tok-viewer")
    assert resp.status_code == 200
    assert resp.cookies.get("api_token") == "tok-viewer"


def test_invalid_api_keys_configuration() -> None:
    with pytest.raises(RuntimeError):
        load_principals("not-json")
    with pytest.raises(RuntimeError):
        load_principals(json.dumps({"tok": {"role": "root"}}))
    with pytest.raises(RuntimeError):
        load_principals(json.dumps(["tok"]))
    assert load_principals("") == {}

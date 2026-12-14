"""主题看板测试：配置合法、5 个看板可出数、SQL 可审计、口径不越界。

看板的数字必须能被追问：每个模块都带 SQL，这里逐条丢给 SQLGuard 校验，
防止配置里混进全表扫描或越权表。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.sqlguard import check
from api.server import create_app
from dashboards.service import build_dashboard, load_config, resolve_mode
from semantic.cli import _connect
from semantic.renderer import load_metrics

CONFIG = load_config()
METRICS = load_metrics()
START, END = "2026-01-01", "2026-01-07"
VALID_MODES = {"latest", "total", "avg_daily", "weighted"}


@pytest.fixture(scope="module")
def con(e2e_lake: Path):
    connection = _connect(e2e_lake)
    yield connection
    connection.close()


def test_config_has_five_dashboards() -> None:
    assert [d["key"] for d in CONFIG] == [
        "overview",
        "content",
        "growth",
        "monetization",
        "traffic",
    ]


def test_config_references_valid_metrics_and_modes() -> None:
    for dash in CONFIG:
        for item in dash.get("kpis", []) + dash.get("trends", []):
            assert item["metric"] in METRICS, f"{dash['key']} 指标不存在：{item['metric']}"
            assert item.get("mode", "total") in VALID_MODES
        for table in dash.get("tables", []):
            for metric_id in table["metrics"]:
                metric = METRICS[metric_id]
                assert table["dim"] in metric.dimensions or table["dim"] in metric.grain, (
                    f"{metric_id} 不支持维度 {table['dim']}"
                )


def test_mode_resolution_rules() -> None:
    assert resolve_mode(METRICS["content_finish_rate"], "total") == "weighted"
    assert resolve_mode(METRICS["growth_dau"], "total") == "avg_daily"
    assert resolve_mode(METRICS["mon_revenue"], "total") == "total"


@pytest.mark.parametrize("dash", CONFIG, ids=[d["key"] for d in CONFIG])
def test_dashboard_builds_with_auditable_sql(dash: dict, con) -> None:
    data = build_dashboard(dash["key"], START, END, con, METRICS, CONFIG)

    assert data["days"] == 7
    assert data["kpis"] and data["trends"] and data["tables"]

    for kpi in data["kpis"]:
        assert kpi["display"]
        assert kpi["sql"].lstrip().upper().startswith("SELECT")
        assert check(kpi["sql"], today=END).ok, f"{kpi['metric_id']} SQL 未过校验"

    for trend in data["trends"]:
        assert trend["rows"], f"{trend['metric_id']} 趋势无数据"
        assert trend["chart"]["valid"] is True
        assert check(trend["sql"], today=END).ok

    for table in data["tables"]:
        assert table["rows"], f"{table['title']} 无数据"
        assert table["columns"]
        for sql in table["sqls"]:
            assert check(sql, today=END).ok


def test_ratio_kpis_stay_in_range(con) -> None:
    """占比类比率必须在 [0,1]；ROI 这类倍数型比率不设上限（字典 value_range 已声明）。"""
    for dash in CONFIG:
        data = build_dashboard(dash["key"], START, END, con, METRICS, CONFIG)
        for kpi in data["kpis"]:
            metric = METRICS[kpi["metric_id"]]
            low, high = metric.value_range
            if metric.unit != "ratio" or high > 1:
                continue
            assert kpi["value"] is not None, kpi["metric_id"]
            assert low <= kpi["value"] <= high, (dash["key"], kpi["name"], kpi["value"])


@pytest.fixture(scope="module")
def client(e2e_lake: Path):
    with TestClient(create_app(lake=e2e_lake, today="2026-01-07", use_llm=False)) as test_client:
        yield test_client


def test_dashboards_page(client: TestClient) -> None:
    resp = client.get("/dashboards")
    assert resp.status_code == 200
    assert "主题看板" in resp.text
    assert "vega-lite" in resp.text


def test_dashboards_index(client: TestClient) -> None:
    data = client.get("/api/dashboards").json()
    assert [d["key"] for d in data] == ["overview", "content", "growth", "monetization", "traffic"]
    assert all(d["kpi_count"] > 0 for d in data)


def test_dashboard_payload(client: TestClient) -> None:
    data = client.get("/api/dashboard/content?days=7").json()
    assert data["key"] == "content"
    assert (data["start"], data["end"]) == (START, END)
    assert data["kpis"][0]["metric_id"] == "content_play_cnt"
    assert data["kpis"][0]["value"] > 0
    assert data["trends"][0]["rows"]
    assert data["tables"][0]["rows"]


def test_dashboard_unknown_key(client: TestClient) -> None:
    assert client.get("/api/dashboard/not_exist").status_code == 404


@pytest.mark.parametrize("days", [0, 91])
def test_dashboard_days_is_clamped(client: TestClient, days: int) -> None:
    assert client.get(f"/api/dashboard/overview?days={days}").status_code == 422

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


def test_config_dashboard_keys() -> None:
    assert [d["key"] for d in CONFIG] == [
        "overview",
        "content",
        "growth",
        "monetization",
        "traffic",
        "prediction",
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
        for metric_id in (dash.get("alerts") or {}).get("metrics", []):
            assert metric_id in METRICS, f"{dash['key']} 告警指标不存在：{metric_id}"


def test_mode_resolution_rules() -> None:
    assert resolve_mode(METRICS["content_finish_rate"], "total") == "weighted"
    assert resolve_mode(METRICS["growth_dau"], "total") == "avg_daily"
    assert resolve_mode(METRICS["mon_revenue"], "total") == "total"


@pytest.mark.parametrize(
    "dash",
    [d for d in CONFIG if d["key"] != "prediction"],
    ids=[d["key"] for d in CONFIG if d["key"] != "prediction"],
)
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
        # 前端图表库不可用时用服务端 SVG 兜底，保证离线也有图
        assert trend["svg"].startswith("<svg")
        assert "<polyline" in trend["svg"]
        assert "<script" not in trend["svg"]
        assert check(trend["sql"], today=END).ok

    for table in data["tables"]:
        assert table["rows"], f"{table['title']} 无数据"
        assert table["columns"]
        for sql in table["sqls"]:
            assert check(sql, today=END).ok

    alerts = data["alerts"]
    assert alerts and alerts["available"] is True
    assert alerts["scanned_metrics"] == dash["alerts"]["metrics"]
    assert "3.5×MAD" in alerts["note"]
    assert alerts["count"] == len(alerts["events"])
    for event in alerts["events"]:
        assert START <= event["dt"] <= END
        assert event["metric_id"] in dash["alerts"]["metrics"]
        assert event["change_display"].endswith("%")
        assert event["metric_name"] in event["brief"]
        assert event["methods"]
        assert check(event["sql"], today=END).ok, "告警序列 SQL 必须可审计"


def test_ratio_kpis_stay_in_range(con) -> None:
    """占比类比率必须在 [0,1]；ROI 这类倍数型比率不设上限（字典 value_range 已声明）。"""
    for dash in CONFIG:
        if dash["key"] == "prediction":
            continue
        data = build_dashboard(dash["key"], START, END, con, METRICS, CONFIG)
        for kpi in data["kpis"]:
            metric = METRICS[kpi["metric_id"]]
            low, high = metric.value_range
            if metric.unit != "ratio" or high > 1:
                continue
            assert kpi["value"] is not None, kpi["metric_id"]
            assert low <= kpi["value"] <= high, (dash["key"], kpi["name"], kpi["value"])


def test_prediction_dashboard_builds(e2e_lake: Path, con) -> None:
    """预测看板：小数据湖把窗口压到 2+2 天，验证榜单、概率与已验证对照。"""
    config = []
    for dash in CONFIG:
        item = dict(dash)
        if item["key"] == "prediction":
            item["prediction"] = {
                **item["prediction"],
                "feature_days": 2,
                "label_days": 2,
                # 小型数据湖里所有剧都在窗口起点，无法剔除存量剧
                "exclude_censored": False,
            }
        config.append(item)

    data = build_dashboard("prediction", START, END, con, METRICS, config, lake=e2e_lake)
    pred = data["prediction"]
    assert pred["available"] is True
    assert pred["rows"], "预测榜不应为空"
    assert pred["window"]["days"] >= 10, "预测窗口必须覆盖完整标签期"
    assert all(0.0 <= row["probability"] <= 1.0 for row in pred["rows"])
    assert all(row["probability_display"].endswith("%") for row in pred["rows"])
    assert pred["verified"]["n"] > 0
    assert pred["model"]["auc"] is not None
    # 榜单按概率降序
    probs = [row["probability"] for row in pred["rows"]]
    assert probs == sorted(probs, reverse=True)


@pytest.fixture(scope="module")
def client(e2e_lake: Path):
    with TestClient(create_app(lake=e2e_lake, today="2026-01-07", use_llm=False)) as test_client:
        yield test_client


def test_dashboards_page(client: TestClient) -> None:
    resp = client.get("/legacy/dashboards")
    assert resp.status_code == 200
    assert "主题看板" in resp.text
    assert "vega-lite" in resp.text
    assert "no-cache" in resp.headers.get("cache-control", "")
    new_page = client.get("/app/dashboards")
    assert new_page.status_code == 200
    assert 'id="root"' in new_page.text
    assert "no-cache" in new_page.headers.get("cache-control", "")


def test_prediction_shortcut_redirects(client: TestClient) -> None:
    resp = client.get("/prediction", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert resp.headers["location"].endswith("/app/dashboards#prediction")


def test_dashboards_page_supports_deep_link(client: TestClient) -> None:
    body = client.get("/legacy/dashboards").text
    assert "location.hash" in body
    assert "history.replaceState" in body


def test_dashboards_index(client: TestClient) -> None:
    data = client.get("/api/dashboards").json()
    assert [d["key"] for d in data] == [
        "overview",
        "content",
        "growth",
        "monetization",
        "traffic",
        "prediction",
    ]
    assert all(d["kpi_count"] >= 0 for d in data)
    assert next(d for d in data if d["key"] == "prediction")["kpi_count"] == 0


def test_dashboard_payload(client: TestClient) -> None:
    data = client.get("/api/dashboard/content?days=7").json()
    assert data["key"] == "content"
    assert (data["start"], data["end"]) == (START, END)
    assert data["kpis"][0]["metric_id"] == "content_play_cnt"
    assert data["kpis"][0]["value"] > 0
    assert data["trends"][0]["rows"]
    assert data["tables"][0]["rows"]
    assert data["alerts"] is not None
    assert data["alerts"]["count"] == len(data["alerts"]["events"])
    assert data["prediction"] is None


def test_prediction_dashboard_degrades_without_history(client: TestClient) -> None:
    """7 天数据不够训练，接口必须 200 + 说明原因，而不是 500 或硬给概率。"""
    data = client.get("/api/dashboard/prediction?days=7").json()
    pred = data["prediction"]
    assert pred["available"] is False
    assert pred["reason"]
    assert pred["title"]


def test_dashboard_unknown_key(client: TestClient) -> None:
    assert client.get("/api/dashboard/not_exist").status_code == 404


@pytest.mark.parametrize("days", [0, 91])
def test_dashboard_days_is_clamped(client: TestClient, days: int) -> None:
    assert client.get(f"/api/dashboard/overview?days={days}").status_code == 422

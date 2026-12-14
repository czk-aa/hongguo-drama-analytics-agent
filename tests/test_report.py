"""运营报告测试：结论必须带数字、降级要诚实、导出格式可用。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.server import create_app
from report.builder import build_report
from report.render import render_html, render_markdown
from semantic.cli import _connect

START, END = "2026-01-01", "2026-01-07"
NUMBER_RE = re.compile(r"\d")


@pytest.fixture(scope="module")
def con(e2e_lake: Path):
    connection = _connect(e2e_lake)
    yield connection
    connection.close()


@pytest.fixture(scope="module")
def report(con, e2e_lake: Path) -> dict:
    return build_report(con, e2e_lake, START, END)


def test_report_meta_and_previous_period(report: dict) -> None:
    meta = report["meta"]
    assert (meta["start"], meta["end"], meta["days"]) == (START, END, 7)
    assert meta["previous"] == {"start": "2025-12-25", "end": "2025-12-31"}
    assert meta["data_as_of"] == END


def test_every_conclusion_carries_numbers(report: dict) -> None:
    """抽查"无空话结论"：结论句必须至少含一个数字。"""
    assert len(report["conclusions"]) >= 5
    for item in report["conclusions"]:
        assert NUMBER_RE.search(item["text"]), f"结论没有数字：{item}"
        assert item["kind"]


def test_kpis_have_previous_period_columns(report: dict) -> None:
    assert len(report["kpis"]) == 4
    for kpi in report["kpis"]:
        assert kpi["name"] and kpi["display"]
        # 7 天小湖没有上一周期数据：必须标注"无可比期"，不能编环比
        assert kpi["delta_pct"] is None
        assert kpi["delta_display"] == "无可比期"


def test_charts_have_points(report: dict) -> None:
    assert len(report["charts"]) == 3
    for chart in report["charts"]:
        assert chart["points"], chart["title"]
        assert all(point["value"] is not None for point in chart["points"])


def test_forecast_degrades_honestly(report: dict) -> None:
    forecast = report["forecast"]
    assert forecast["available"] is False
    assert "28" in forecast["reason"]


def test_alerts_contract(report: dict) -> None:
    alerts = report["alerts"]
    assert alerts["count"] == len(alerts["events"])
    for event in alerts["events"]:
        assert START <= event["dt"] <= END
        assert event["methods"]


def test_tables_and_quality(report: dict) -> None:
    assert len(report["tables"]) == 2
    for table in report["tables"]:
        assert table["rows"] and table["columns"]
    # 小湖没跑质量门禁：报告必须说明，而不是假装全绿
    assert report["quality"]["available"] is False
    assert report["quality"]["reason"]


def test_html_render_is_self_contained(report: dict) -> None:
    html = render_html(report)
    assert html.startswith("<!doctype html>")
    assert "结论摘要" in html and "异常告警" in html and "数据质量" in html
    assert "<svg" in html, "图表应内联为 SVG，导出即所见"
    assert "<script" not in html, "报告不依赖脚本"
    assert "http://" not in html and "https://" not in html, "报告不依赖外部资源"


def test_markdown_render(report: dict) -> None:
    text = render_markdown(report)
    assert text.startswith("# ")
    assert "## 结论摘要" in text
    assert "| 指标 | 本期 | 上期 | 环比 | 口径 |" in text
    assert "本期未预测" in text


@pytest.fixture(scope="module")
def client(e2e_lake: Path):
    app = create_app(lake=e2e_lake, today=END, use_llm=False)
    with TestClient(app) as test_client:
        yield test_client


def test_api_report_html_download(client: TestClient) -> None:
    resp = client.get("/api/report?days=7&format=html")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "attachment" in resp.headers["content-disposition"]
    assert "<svg" in resp.text and "结论摘要" in resp.text


def test_api_report_markdown(client: TestClient) -> None:
    resp = client.get("/api/report?days=7&format=md")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/markdown")
    assert "## 结论摘要" in resp.text


def test_api_report_json(client: TestClient) -> None:
    data = client.get("/api/report?days=7&format=json").json()
    assert data["meta"]["days"] == 7
    assert data["kpis"] and data["conclusions"]
    assert data["forecast"]["available"] is False


@pytest.mark.parametrize("query", ["days=0", "days=91", "format=pdf"])
def test_api_report_rejects_bad_params(client: TestClient, query: str) -> None:
    assert client.get(f"/api/report?{query}").status_code == 422

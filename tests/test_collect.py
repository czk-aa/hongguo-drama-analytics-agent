"""公开元数据采集测试：路由器解析、字段映射、ID 精度、契约对齐、落湖。

所有网络相关测试都用假的 session，不访问真实站点，
所以 CI 里可以离线、稳定地跑。
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from collect.cli import main
from collect.crawler import build_rows, merge_series, write_csv
from collect.fetcher import CrawlError, RouterClient, parse_router_data
from collect.mapping import (
    DRAMA_COLUMNS,
    EPISODE_COLUMNS,
    RawSeries,
    drama_row,
    episode_rows,
    stable_episode_id,
)
from ingest.contract import load_contract

# 19 位真实形态的 ID：float64 存不下，专门用来盯精度回归
BIG_ID = "7716027118269778969"


def _html(payload: dict) -> str:
    return f"<html><body><script>_ROUTER_DATA = {json.dumps(payload, ensure_ascii=False)};</script></body></html>"


class FakeResponse:
    def __init__(self, text: str, status: int = 200, url: str = "https://x/"):
        self.text = text
        self.status_code = status
        self.url = url


class FakeSession:
    """按 URL 返回预置页面，顺带记录请求次数。"""

    def __init__(self, pages: dict[str, str], status: dict[str, int] | None = None):
        self.headers: dict[str, str] = {}
        self.pages = pages
        self.status = status or {}
        self.calls: list[str] = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(url)
        key = url
        if key not in self.pages:
            return FakeResponse("", status=404, url=url)
        return FakeResponse(self.pages[key], status=self.status.get(key, 200), url=url)


# ---------------------------------------------------------------- 解析层


def test_parse_router_data_handles_braces_inside_strings() -> None:
    payload = {"a": "含有 } 和 { 的简介", "b": [1, 2], "c": '引号 " 转义'}
    assert parse_router_data(_html(payload)) == payload


def test_parse_router_data_missing_key_raises() -> None:
    with pytest.raises(CrawlError):
        parse_router_data("<html>无数据</html>")


def test_parse_router_data_unbalanced_raises() -> None:
    with pytest.raises(CrawlError):
        parse_router_data('_ROUTER_DATA = {"a": 1')


def test_client_retries_5xx_then_gives_up() -> None:
    url = "https://hongguoduanju.com/flaky"
    session = FakeSession({url: ""}, status={url: 503})
    client = RouterClient(session=session, delay=0, jitter=0, retries=2)
    with pytest.raises(CrawlError):
        client.get_html("/flaky")
    assert len(session.calls) == 3  # 初次 + 2 次重试


def test_client_does_not_retry_404() -> None:
    session = FakeSession({})
    client = RouterClient(session=session, delay=0, jitter=0, retries=3)
    with pytest.raises(CrawlError):
        client.get_html("/missing")
    assert len(session.calls) == 1


# ---------------------------------------------------------------- 映射层


def test_to_int_keeps_19_digit_id_precision() -> None:
    raw = RawSeries(series_id=BIG_ID, series_name="x", episode_cnt=3)
    rows = episode_rows(raw)
    assert all(row["drama_id"] == BIG_ID for row in rows)


def test_episode_id_is_stable_across_runs() -> None:
    assert stable_episode_id(7716027118269778969, 1) == stable_episode_id(7716027118269778969, 1)
    assert stable_episode_id(7716027118269778969, 1) != stable_episode_id(7716027118269778969, 2)


def test_drama_row_maps_contract_fields() -> None:
    raw = RawSeries(
        series_id=BIG_ID,
        series_name="  闪婚老公 动了心 ",
        tags=("爱情", "都市爱情", "闪婚"),
        episode_cnt=84,
        first_visible_time=1796832243,
        celebrities=(
            {"nickname": "张旋", "is_label": False},
            {"nickname": "黄云云", "is_label": False},
            {"nickname": "某某工作室", "is_label": True},
            {"nickname": "第三人", "is_label": False},
        ),
    )
    row = drama_row(raw)
    assert set(row) == set(DRAMA_COLUMNS)
    assert row["drama_name"] == "闪婚老公 动了心"
    assert row["genre"] == "爱情"
    assert row["episode_cnt"] == "84"
    assert row["online_date"] == "2026-12-10"  # UTC+8 自然日
    assert row["lead_actor"] == "张旋,黄云云"  # 只取两位真正演员
    assert row["producer"] == ""  # 官网无出品方，留空而非编造


def test_drama_row_drops_bogus_timestamp() -> None:
    for ts in (0, None, -5, 946684800):  # 2000 年之前的都视为无效
        assert (
            drama_row(RawSeries(series_id="1", series_name="x", first_visible_time=ts))[
                "online_date"
            ]
            == ""
        )


def test_episode_rows_leave_unknown_duration_empty() -> None:
    raw = RawSeries(series_id="7716027118269778969", series_name="x", episode_cnt=3, vid_count=1)
    rows = episode_rows(raw)
    assert [r["episode_no"] for r in rows] == ["1", "2", "3"]
    # 时长官网不公开：留空，不能编造
    assert all(r["duration_sec"] == "" for r in rows)
    # 只有第一条 vid 覆盖到的第 1 集能确定免费，其余未知
    assert [r["is_pay_node"] for r in rows] == ["0", "", ""]


def test_episode_rows_skip_when_no_count() -> None:
    assert episode_rows(RawSeries(series_id="1", series_name="x", episode_cnt=None)) == []


def test_merge_series_prefers_detail_fields() -> None:
    listed = {"series_id": BIG_ID, "series_name": "列表名", "episode_cnt": 10, "tags": ["爱情"]}
    detail = {
        "series_id": BIG_ID,
        "series_name": "详情名",
        "episode_cnt": 12,
        "first_visible_time": 1796832243,
        "record_number": "备案号",
        "vid_list": ["v1", "v2"],
        "series_episode_info": {"series_status": 1},
    }
    merged = merge_series(listed, detail)
    assert merged.series_name == "详情名"
    assert merged.episode_cnt == 12
    assert merged.vid_count == 2
    assert merged.series_status == 1


# ---------------------------------------------------------------- 契约对齐


def test_output_columns_match_contract_exactly() -> None:
    contract = load_contract()
    assert tuple(contract["ods_drama"].columns) == DRAMA_COLUMNS
    assert tuple(contract["ods_episode"].columns) == EPISODE_COLUMNS


def test_generated_csv_passes_ingest_validation(tmp_path: Path) -> None:
    series = [
        RawSeries(series_id=BIG_ID, series_name="闪婚老公动了心", tags=("爱情",), episode_cnt=3),
        RawSeries(
            series_id="7719778944286723134", series_name="不过尔尔", tags=("爱情",), episode_cnt=2
        ),
    ]
    dramas, episodes = build_rows(series)
    write_csv(tmp_path / "ods_drama.csv", DRAMA_COLUMNS, dramas)
    write_csv(tmp_path / "ods_episode.csv", EPISODE_COLUMNS, episodes)

    lake = tmp_path / "lake"
    assert main.__module__  # 保持导入，确保 CLI 可加载
    from ingest.cli import main as ingest_main

    assert (
        ingest_main(
            [
                "load",
                "--table",
                "ods_drama",
                "--source",
                str(tmp_path / "ods_drama.csv"),
                "--lake",
                str(lake),
            ]
        )
        == 0
    )
    assert (
        ingest_main(
            [
                "load",
                "--table",
                "ods_episode",
                "--source",
                str(tmp_path / "ods_episode.csv"),
                "--lake",
                str(lake),
            ]
        )
        == 0
    )

    rows = (
        duckdb.connect()
        .execute(
            f"SELECT count(*) FROM read_parquet('{(lake / 'ods/ods_drama/snapshot/*.parquet').as_posix()}')"
        )
        .fetchone()[0]
    )
    assert rows == 2


# ---------------------------------------------------------------- 命令行


def _router_pages(page_items: list[dict], total_pages: int = 1) -> dict[str, str]:
    return {
        "https://hongguoduanju.com/category": _html(
            {
                "loaderData": {
                    "category_page": {
                        "recommendList": page_items,
                        "pagination": {"totalPages": total_pages, "pageNum": 1},
                    }
                }
            }
        )
    }


def test_cli_writes_files_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    items = [
        {"series_id": BIG_ID, "series_name": "闪婚老公动了心", "tags": ["爱情"], "episode_cnt": 2}
    ]
    pages = _router_pages(items)
    pages["https://hongguoduanju.com/detail"] = _html(
        {
            "loaderData": {
                "detail_page": {
                    "seriesDetail": {
                        "series_id": BIG_ID,
                        "series_name": "闪婚老公动了心",
                        "episode_cnt": 2,
                        "tags": ["爱情"],
                        "first_visible_time": 1796832243,
                        "vid_list": ["v1"],
                    }
                }
            }
        }
    )
    # RouterClient 内部创建 session，这里把它替换成离线假实现
    monkeypatch.setattr("collect.fetcher.requests.Session", lambda: FakeSession(pages))

    out = tmp_path / "inbox"
    assert main(["--out", str(out), "--pages", "1", "--delay", "0", "--jitter", "0"]) == 0
    assert (out / "ods_drama.csv").exists()
    assert (out / "ods_episode.csv").exists()

    header = (out / "ods_drama.csv").read_text(encoding="utf-8-sig").strip().splitlines()[0]
    assert header == ",".join(DRAMA_COLUMNS)
    body = (out / "ods_episode.csv").read_text(encoding="utf-8-sig")
    assert BIG_ID in body  # 精度没有在写盘时丢


def test_cli_dry_run_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages = _router_pages([{"series_id": BIG_ID, "series_name": "x", "episode_cnt": 1}])
    pages["https://hongguoduanju.com/detail"] = _html(
        {"loaderData": {"detail_page": {"seriesDetail": {"series_id": BIG_ID, "series_name": "x"}}}}
    )
    monkeypatch.setattr("collect.fetcher.requests.Session", lambda: FakeSession(pages))
    out = tmp_path / "inbox"
    assert (
        main(["--out", str(out), "--pages", "1", "--dry-run", "--delay", "0", "--jitter", "0"]) == 0
    )
    assert not (out / "ods_drama.csv").exists()


def test_cli_returns_error_when_site_structure_breaks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "collect.fetcher.requests.Session",
        lambda: FakeSession({"https://hongguoduanju.com/category": "<html></html>"}),
    )
    assert main(["--out", str(tmp_path), "--pages", "1", "--delay", "0", "--jitter", "0"]) == 2

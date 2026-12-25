"""采集编排：分类页分页 → 详情页补齐 → 输出契约 CSV。"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from collect.fetcher import CrawlError, RouterClient
from collect.mapping import (
    DRAMA_COLUMNS,
    EPISODE_COLUMNS,
    RawSeries,
    drama_row,
    episode_rows,
    pick_lead_actor,
)

DEFAULT_CATEGORY_PATH = "/category"


@dataclass
class CollectReport:
    pages: int = 0
    listed: int = 0
    detailed: int = 0
    failed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [
            f"列表页 {self.pages} 页，拿到 {self.listed} 部剧；"
            f"详情成功 {self.detailed}，失败 {len(self.failed)}，跳过 {len(self.skipped)}"
        ]
        out.extend(f"  [fail]  {sid}" for sid in self.failed[:10])
        if len(self.failed) > 10:
            out.append(f"  [fail]  ... 另有 {len(self.failed) - 10} 条")
        return out


def _page_items(router: dict) -> tuple[list[dict], dict]:
    """从 ``/category`` 的 ``_ROUTER_DATA`` 里取本页条目与分页信息。"""
    page = (router.get("loaderData") or {}).get("category_page") or {}
    items = page.get("recommendList") or []
    pagination = page.get("pagination") or {}
    if not isinstance(items, list):
        raise CrawlError("category_page.recommendList 不是列表，站点结构可能已变化")
    return [it for it in items if isinstance(it, dict) and it.get("series_id")], pagination


def _detail_series(router: dict) -> dict:
    detail = (router.get("loaderData") or {}).get("detail_page") or {}
    series = detail.get("seriesDetail")
    if not isinstance(series, dict):
        raise CrawlError("detail_page.seriesDetail 缺失，详情页结构可能已变化")
    return series


def merge_series(listed: dict, detail: dict) -> RawSeries:
    """列表页有热度/评级，详情页有上线时间/备案号，两边合并取并集。"""
    tags = detail.get("tags") or listed.get("tags") or []
    episode_info = detail.get("series_episode_info") or {}
    celebrities = detail.get("celebrities") or listed.get("celebrities") or []
    return RawSeries(
        series_id=str(listed.get("series_id") or detail.get("series_id") or ""),
        series_name=str(detail.get("series_name") or listed.get("series_name") or ""),
        tags=tuple(str(t) for t in tags if t),
        episode_cnt=detail.get("episode_cnt")
        or listed.get("episode_cnt")
        or episode_info.get("episode_total_cnt"),
        intro=str(detail.get("series_intro") or listed.get("series_intro") or ""),
        cover=str(detail.get("series_cover") or listed.get("series_cover") or ""),
        celebrities=tuple(c for c in celebrities if isinstance(c, dict)),
        lead_actor=pick_lead_actor(celebrities),
        first_visible_time=detail.get("first_visible_time"),
        record_number=str(detail.get("record_number") or listed.get("record_number") or ""),
        rating=listed.get("rating"),
        vid_count=len(detail.get("vid_list") or listed.get("vid_list") or []),
        pay_type=detail.get("pay_type", listed.get("pay_type")),
        series_status=episode_info.get("series_status") or listed.get("series_status"),
    )


def collect_series(
    client: RouterClient,
    *,
    max_pages: int = 1,
    with_detail: bool = True,
    report: CollectReport | None = None,
) -> list[RawSeries]:
    """按分类页翻页采集，逐条补详情。

    ``max_pages=0`` 表示抓到最后一页。详情失败不中断整体，
    记进 report 继续跑——单条坏页不该让整批作废。
    """
    report = report if report is not None else CollectReport()
    collected: dict[str, RawSeries] = {}
    page_num = 1
    while True:
        router = client.get_router_data(DEFAULT_CATEGORY_PATH, {"page": page_num})
        items, pagination = _page_items(router)
        report.pages += 1
        if not items:
            break

        for listed in items:
            sid = str(listed.get("series_id"))
            if sid in collected:
                continue
            report.listed += 1
            if with_detail:
                try:
                    detail = _detail_series(client.get_router_data("/detail", {"series_id": sid}))
                except CrawlError:
                    report.failed.append(sid)
                    continue
                report.detailed += 1
                collected[sid] = merge_series(listed, detail)
            else:
                collected[sid] = merge_series(listed, {})

        total_pages = int(pagination.get("totalPages") or 0)
        if max_pages and page_num >= max_pages:
            break
        if total_pages and page_num >= total_pages:
            break
        page_num += 1

    return list(collected.values())


def write_csv(path: Path, columns: Iterable[str], rows: Iterable[dict[str, str]]) -> int:
    """写 UTF-8（带 BOM 便于 Excel 直接打开中文）的 CSV，返回行数。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(columns)
    count = 0
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})
            count += 1
    return count


def build_rows(
    series: list[RawSeries], *, with_episodes: bool = True, max_episodes: int | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把采集结果拆成 ``ods_drama`` 与 ``ods_episode`` 两批行。"""
    dramas = [drama_row(raw) for raw in series]
    episodes: list[dict[str, Any]] = []
    if with_episodes:
        for raw in series:
            episodes.extend(episode_rows(raw, max_episodes=max_episodes))
    return dramas, episodes


__all__ = [
    "DRAMA_COLUMNS",
    "EPISODE_COLUMNS",
    "CollectReport",
    "RouterClient",
    "build_rows",
    "collect_series",
    "write_csv",
]

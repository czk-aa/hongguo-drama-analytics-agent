"""公开元数据采集命令行。

    # 抓分类页第一页（24 部），预览映射结果，不写文件
    python -m collect.cli --out data/inbox --pages 1 --dry-run

    # 抓 5 页并生成契约 CSV
    python -m collect.cli --out data/inbox --pages 5

    # 抓全部页（约 34 页 / 800 部，含详情约 800 次请求，建议配合 --delay）
    python -m collect.cli --out data/inbox --pages 0 --delay 1.2

    # 写完直接落湖（等价于再跑 ingest.cli load）
    python -m collect.cli --out data/inbox --pages 5 --load --lake data/lake

产出 ``ods_drama.csv`` / ``ods_episode.csv``，字段严格对齐
``ingest/ods_contract.yaml``，可直接交给 ``python -m ingest.cli load``。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from collect.crawler import (
    DRAMA_COLUMNS,
    EPISODE_COLUMNS,
    CollectReport,
    RouterClient,
    build_rows,
    collect_series,
    write_csv,
)
from collect.fetcher import CrawlError

DEFAULT_OUT = "data/inbox"
DEFAULT_LAKE = "data/lake"


def _preview(rows: list[dict], title: str, limit: int = 3) -> None:
    if not rows:
        print(f"{title}: 0 行")
        return
    print(f"{title}: {len(rows)} 行，前 {min(limit, len(rows))} 行：")
    for row in rows[:limit]:
        preview = {
            k: (v[:28] + "…" if isinstance(v, str) and len(v) > 28 else v) for k, v in row.items()
        }
        print("  ", preview)


def _load_into_lake(out: Path, lake: str) -> int:
    """复用 ingest 的校验+落湖，保证与手工导入走同一条路径。"""
    from ingest.cli import main as ingest_main

    code = 0
    for table, filename in (("ods_drama", "ods_drama.csv"), ("ods_episode", "ods_episode.csv")):
        source = out / filename
        if not source.exists():
            continue
        print(f"\n→ 导入 {table}")
        code |= ingest_main(["load", "--table", table, "--source", str(source), "--lake", lake])
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="collect", description="红果短剧官网公开元数据采集（无登录态、不下视频）"
    )
    parser.add_argument("--out", default=DEFAULT_OUT, help="CSV 输出目录")
    parser.add_argument("--pages", type=int, default=1, help="抓多少页分类列表；0 表示抓到最后一页")
    parser.add_argument("--no-detail", action="store_true", help="不抓详情页（会缺上线时间等字段）")
    parser.add_argument("--no-episodes", action="store_true", help="不生成 ods_episode")
    parser.add_argument("--max-episodes", type=int, default=None, help="每部剧最多生成多少集骨架")
    parser.add_argument("--delay", type=float, default=0.8, help="每次请求间隔基数（秒）")
    parser.add_argument("--jitter", type=float, default=0.4, help="间隔随机抖动上限（秒）")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    parser.add_argument("--load", action="store_true", help="写完直接落湖")
    parser.add_argument("--lake", default=DEFAULT_LAKE)
    args = parser.parse_args(argv)

    if args.pages < 0:
        parser.error("--pages 不能为负")

    client = RouterClient(
        delay=args.delay, jitter=args.jitter, timeout=args.timeout, retries=args.retries
    )
    report = CollectReport()
    try:
        series = collect_series(
            client, max_pages=args.pages, with_detail=not args.no_detail, report=report
        )
    except CrawlError as exc:
        print(f"抓取失败：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130

    print("\n".join(report.lines()))
    if not series:
        print("没有得到任何剧集；检查网络或站点结构。", file=sys.stderr)
        return 1

    dramas, episodes = build_rows(
        series, with_episodes=not args.no_episodes, max_episodes=args.max_episodes
    )

    print()
    _preview(dramas, "ods_drama")
    if not args.no_episodes:
        _preview(episodes, "ods_episode")

    if args.dry_run:
        print(
            f"\ndry-run：未写文件（本次请求 {client.stats.requests} 次，重试 {client.stats.retries} 次）"
        )
        return 0

    out = Path(args.out)
    n_drama = write_csv(out / "ods_drama.csv", DRAMA_COLUMNS, dramas)
    print(f"\n已写入 {out / 'ods_drama.csv'}：{n_drama} 行")
    if not args.no_episodes:
        n_ep = write_csv(out / "ods_episode.csv", EPISODE_COLUMNS, episodes)
        print(f"已写入 {out / 'ods_episode.csv'}：{n_ep} 行")

    if args.load:
        return _load_into_lake(out, args.lake)

    print("\n下一步：")
    print(f"  python -m ingest.cli load --table ods_drama   --source {out / 'ods_drama.csv'}")
    print(f"  python -m ingest.cli load --table ods_episode --source {out / 'ods_episode.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

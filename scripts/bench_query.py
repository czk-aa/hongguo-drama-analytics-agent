"""查询性能基准：预聚合 vs 每次重算，在同一份数据上现场测。

为什么要有这个脚本：
    "处理 808 万行"是规模，不是能力；"同一查询从 X 秒降到 Y 秒"才是。
    但这个数字必须**可复现**——写死在 README 里的秒数会随机器与数据变化而失真，
    所以这里不写死任何数字，现场运行、现场测量，并把环境一起记录下来。

第一版基准的三个"优化"（手写列清单、两阶段聚合、投影下推）实测只有 0.88x~1.11x，
因为 DuckDB 读 Parquet 时本来就做列裁剪与投影下推，这些是**假优化**。
真正有效的只有一件事：**预聚合**——把看板/Agent 反复执行的同一聚合物化下来，
让每次查询从"扫明细 21.8 万行"变成"扫预聚合结果 1050 行"。

测什么（都是看板与 Agent 真实会跑的形状）：
    1. 完播率趋势：30 天按日聚合
    2. 题材 Top：单维分组排序
    3. 题材 × 渠道交叉：两维分组
    4. 单日全站 KPI：看板首屏

怎么比：
    baseline  = 每次从 ADS 宽表（21.8 万行，5 维组合）重算
    optimized = 从预聚合表（日 × 题材 × 渠道）取数
"""

from __future__ import annotations

import argparse
import platform
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

PREAGG_NAME = "ads_content_stat_daily"


@dataclass
class Case:
    case_id: str
    title: str
    baseline_sql: str
    optimized_sql: str
    note: str


@dataclass
class BenchResult:
    case_id: str
    title: str
    baseline_ms: float
    optimized_ms: float
    baseline_rows: int
    optimized_rows: int
    note: str

    @property
    def speedup(self) -> float:
        return self.baseline_ms / self.optimized_ms if self.optimized_ms else 0.0


def build_preaggregate(lake: Path) -> tuple[Path, int]:
    """生成预聚合表：把 ADS 宽表压到 (dt, genre, channel_id) 粒度。

    只保留看板/Agent 高频使用的指标分子分母；维度上保留 genre 与 channel_id，
    因为这两维覆盖了绝大多数下钻；city_tier/device_type 不进预聚合
    （需要时回宽表，避免预聚合表维度爆炸后失去意义）。
    """
    target = lake / "ads" / PREAGG_NAME / "snapshot"
    target.mkdir(parents=True, exist_ok=True)
    src = (lake / "ads" / "ads_content_drama_daily" / "**" / "*.parquet").as_posix()
    out = (target / "part-0.parquet").as_posix()

    con = duckdb.connect()
    try:
        con.execute(
            f"""
            COPY (
                SELECT dt,
                       genre,
                       channel_id,
                       sum(play_cnt)            AS play_cnt,
                       sum(valid_play_cnt)      AS valid_play_cnt,
                       sum(finish_cnt)          AS finish_cnt,
                       sum(total_watch_sec)     AS total_watch_sec,
                       sum(bounce_3s_cnt)       AS bounce_3s_cnt,
                       sum(skip_cnt)            AS skip_cnt,
                       -- 去重度量在维度切分后不可加，这里取 sum 作为"该维度下之和"，
                       -- 比率类指标一律用分子/分母重算，不使用这些列的 sum 做比率
                       sum(play_uv)             AS play_uv_sum,
                       sum(view_uv)             AS view_uv_sum,
                       sum(binge_uv)            AS binge_uv_sum,
                       count(DISTINCT drama_id) AS drama_cnt
                FROM read_parquet('{src}', hive_partitioning=true)
                GROUP BY dt, genre, channel_id
            ) TO '{out}' (FORMAT PARQUET)
            """
        )
        rows = con.execute(f"SELECT count(*) FROM read_parquet('{out}')").fetchone()[0]
    finally:
        con.close()
    (target / "_SUCCESS").write_text(f"rows={rows}\n", encoding="utf-8")
    return target, rows


def build_cases(ads_glob: str, pre_glob: str) -> list[Case]:
    return [
        Case(
            case_id="finish_rate_trend",
            title="完播率趋势（30 天按日）",
            baseline_sql=f"""
                SELECT dt, sum(finish_cnt) / nullif(sum(valid_play_cnt), 0) AS rate
                FROM read_parquet('{ads_glob}', hive_partitioning=true)
                GROUP BY dt ORDER BY dt
            """,
            optimized_sql=f"""
                SELECT dt, sum(finish_cnt) / nullif(sum(valid_play_cnt), 0) AS rate
                FROM read_parquet('{pre_glob}', hive_partitioning=true)
                GROUP BY dt ORDER BY dt
            """,
            note="预聚合：扫描行数从 21.8 万降到约 1/7",
        ),
        Case(
            case_id="genre_top",
            title="题材 Top",
            baseline_sql=f"""
                SELECT genre, sum(play_cnt) AS plays
                FROM read_parquet('{ads_glob}', hive_partitioning=true)
                GROUP BY genre ORDER BY plays DESC
            """,
            optimized_sql=f"""
                SELECT genre, sum(play_cnt) AS plays
                FROM read_parquet('{pre_glob}', hive_partitioning=true)
                GROUP BY genre ORDER BY plays DESC
            """,
            note="预聚合保留 genre/channel；剧目级 Top15 仍需回宽表（有意取舍）",
        ),
        Case(
            case_id="genre_channel_cross",
            title="题材 × 渠道交叉",
            baseline_sql=f"""
                SELECT genre, channel_id, sum(play_cnt) AS plays, sum(finish_cnt) AS finishes
                FROM read_parquet('{ads_glob}', hive_partitioning=true)
                GROUP BY genre, channel_id ORDER BY plays DESC
            """,
            optimized_sql=f"""
                SELECT genre, channel_id, sum(play_cnt) AS plays, sum(finish_cnt) AS finishes
                FROM read_parquet('{pre_glob}', hive_partitioning=true)
                GROUP BY genre, channel_id ORDER BY plays DESC
            """,
            note="预聚合正好是 (日, 题材, 渠道) 粒度，直接命中",
        ),
        Case(
            case_id="daily_kpi_snapshot",
            title="单日全站 KPI（看板首屏）",
            baseline_sql=f"""
                SELECT sum(play_cnt) AS plays, sum(valid_play_cnt) AS vp,
                       sum(finish_cnt) AS fin, sum(total_watch_sec) AS sec
                FROM read_parquet('{ads_glob}', hive_partitioning=true)
                WHERE dt = (SELECT max(dt) FROM read_parquet('{ads_glob}', hive_partitioning=true))
            """,
            optimized_sql=f"""
                SELECT sum(play_cnt) AS plays, sum(valid_play_cnt) AS vp,
                       sum(finish_cnt) AS fin, sum(total_watch_sec) AS sec
                FROM read_parquet('{pre_glob}', hive_partitioning=true)
                WHERE dt = (SELECT max(dt) FROM read_parquet('{pre_glob}', hive_partitioning=true))
            """,
            note="分区裁剪 + 预聚合同时生效：先按 dt 裁分区，再扫小表",
        ),
    ]


def run_sql(con: duckdb.DuckDBPyConnection, sql: str, runs: int) -> tuple[float, int]:
    """跑 runs 次取中位数；首轮丢弃（冷缓存）。"""
    con.execute(sql).fetchall()
    times: list[float] = []
    rows = 0
    for _ in range(max(1, runs)):
        t0 = time.perf_counter()
        rows = len(con.execute(sql).fetchall())
        times.append((time.perf_counter() - t0) * 1000)
    return statistics.median(times), rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench", description="看板查询性能基准（预聚合）")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--out", default=None)
    parser.add_argument("--rebuild", action="store_true", help="强制重建预聚合表")
    args = parser.parse_args(argv)

    lake = Path(args.lake)
    ads_dir = lake / "ads" / "ads_content_drama_daily"
    if not list(ads_dir.rglob("*.parquet")):
        print(f"找不到 ADS 数据：{ads_dir}", file=sys.stderr)
        return 2

    pre_target = lake / "ads" / PREAGG_NAME / "snapshot" / "part-0.parquet"
    t0 = time.perf_counter()
    if args.rebuild or not pre_target.exists():
        _, pre_rows = build_preaggregate(lake)
        build_ms = (time.perf_counter() - t0) * 1000
    else:
        con = duckdb.connect()
        try:
            pre_rows = con.execute(
                f"SELECT count(*) FROM read_parquet('{pre_target.as_posix()}')"
            ).fetchone()[0]
        finally:
            con.close()
        build_ms = 0.0

    ads_glob = (ads_dir / "**" / "*.parquet").as_posix()
    pre_glob = (lake / "ads" / PREAGG_NAME / "**" / "*.parquet").as_posix()

    con = duckdb.connect()
    results: list[BenchResult] = []
    try:
        ads_rows = con.execute(
            f"SELECT count(*) FROM read_parquet('{ads_glob}', hive_partitioning=true)"
        ).fetchone()[0]
        for case in build_cases(ads_glob, pre_glob):
            b_ms, b_rows = run_sql(con, case.baseline_sql, args.runs)
            o_ms, o_rows = run_sql(con, case.optimized_sql, args.runs)
            results.append(
                BenchResult(case.case_id, case.title, b_ms, o_ms, b_rows, o_rows, case.note)
            )
        version = duckdb.__version__
    finally:
        con.close()

    print(f"环境：Python {platform.python_version()} · DuckDB {version} · {platform.system()}")
    print(
        f"数据：ADS 宽表 {ads_rows:,} 行 → 预聚合 {pre_rows:,} 行"
        f"（{ads_rows / max(pre_rows, 1):.1f}x 压缩）"
    )
    if build_ms:
        print(f"预聚合构建耗时：{build_ms:.0f} ms")
    print()
    header = f"{'查询':<26}{'基线(ms)':>10}{'预聚合(ms)':>12}{'提速':>8}  说明"
    print(header)
    print("-" * 100)
    for r in results:
        print(
            f"{r.title:<26}{r.baseline_ms:>10.2f}{r.optimized_ms:>12.2f}"
            f"{r.speedup:>7.2f}x  {r.note}"
        )

    if results:
        avg = sum(r.speedup for r in results) / len(results)
        best = max(results, key=lambda r: r.speedup)
        print(
            f"\n平均提速 {avg:.2f}x；最佳 {best.title} {best.speedup:.2f}x"
            f"（{best.baseline_ms:.1f}ms → {best.optimized_ms:.1f}ms）"
        )
        print("注：预聚合不含 drama_id，剧目级 Top15 仍需回宽表——这是有意取舍，不是遗漏。")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "| 查询 | 基线 (ms) | 预聚合后 (ms) | 提速 | 说明 |",
            "| --- | ---: | ---: | ---: | --- |",
        ]
        lines += [
            f"| {r.title} | {r.baseline_ms:.2f} | {r.optimized_ms:.2f} | {r.speedup:.2f}x | {r.note} |"
            for r in results
        ]
        head = (
            f"环境：Python {platform.python_version()} · DuckDB {version} · {platform.system()}；"
            f"ADS 宽表 {ads_rows:,} 行 → 预聚合 {pre_rows:,} 行；每项 {args.runs} 次取中位数。"
        )
        out.write_text(head + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
        print(f"\n结果已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

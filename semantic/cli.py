"""42 个指标的全量可执行验证。

这是 M2 的验收动作：字典写得再漂亮，跑不出来就是废纸。检查三件事：
    1. 无维度查询必须能执行且返回数据
    2. 每个声明维度都能下钻（否则 Agent 会被"维度不存在"绊住）
    3. 结果量级必须在 sanity.value_range 内（中位数校验，避免个别长尾把断言打穿）

    python -m semantic.cli check --lake data/lake --date 2026-01-30
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
from pathlib import Path

import duckdb

from semantic.renderer import Metric, load_metrics, render


def _connect(lake: Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for layer in ("dwd", "dws", "ads"):
        base = lake / layer
        if not base.exists():
            continue
        for table_dir in sorted(base.iterdir()):
            if not table_dir.is_dir() or not any(table_dir.rglob("*.parquet")):
                continue
            pattern = f"{table_dir}/**/*.parquet"
            cols = {
                r[0]
                for r in con.execute(
                    f"DESCRIBE SELECT * FROM read_parquet('{pattern}', hive_partitioning=true)"
                ).fetchall()
            }
            # 把 hive 分区列 dt 统一转成 DATE；维表快照没有 dt，保持原样
            body = "SELECT * REPLACE (CAST(dt AS DATE) AS dt)" if "dt" in cols else "SELECT *"
            con.execute(
                f"CREATE OR REPLACE VIEW {table_dir.name} AS {body} "
                f"FROM read_parquet('{pattern}', hive_partitioning=true)"
            )
    return con


def _check_one(con: duckdb.DuckDBPyConnection, m: Metric, start: str, end: str) -> list[str]:
    errors: list[str] = []
    params = {"window_days": 30}

    try:
        q = render(m, start, end, params=params)
        df = con.execute(q.sql).df()
    except Exception as exc:
        return [f"{m.metric_id}: 执行失败 {type(exc).__name__}: {exc}"]

    if "value" not in df.columns:
        return [f"{m.metric_id}: 结果缺少 value 列（实际列 {list(df.columns)}）"]

    numeric = [float(v) for v in df["value"].tolist() if v is not None and not math.isnan(float(v))]
    if not numeric:
        return [f"{m.metric_id}: 无数据返回"]

    low, high = m.value_range
    med = statistics.median(numeric)
    if not (low <= med <= high):
        errors.append(f"{m.metric_id}: 中位数 {med:.4f} 越界 [{low}, {high}]")

    # 只有"占比类"比率才有 [0,1] 硬边界；ROI 这类比率型指标可以是任意倍数
    if m.unit == "ratio" and high <= 1:
        if min(numeric) < 0 or max(numeric) > 1:
            errors.append(f"{m.metric_id}: 比率越界 值域 [{min(numeric):.4f}, {max(numeric):.4f}]")
    elif min(numeric) < 0:
        errors.append(f"{m.metric_id}: 出现负值 {min(numeric):.4f}")

    # 维度下钻：每个声明维度都要能跑通
    for dim in m.dimensions:
        try:
            dq = render(m, start, end, dimensions=(dim,), params=params)
            rows = con.execute(dq.sql).fetchall()
            if not rows:
                errors.append(f"{m.metric_id}: 按 {dim} 下钻无数据")
        except Exception as exc:
            errors.append(f"{m.metric_id}: 按 {dim} 下钻失败 {type(exc).__name__}: {exc}")

    return errors


def check(lake: Path, day: str, start: str | None = None) -> tuple[int, list[str]]:
    metrics = load_metrics()
    con = _connect(lake)
    try:
        start_date = start or day
        errors: list[str] = []
        for m in metrics.values():
            errors.extend(_check_one(con, m, start_date, day))
        return len(metrics), errors
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="指标可执行性校验")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--date", required=True, help="统计截止日 YYYY-MM-DD")
    parser.add_argument("--start", default=None, help="区间起点，默认与 --date 相同")
    args = parser.parse_args(argv)

    lake = Path(args.lake)
    if not (lake / "ads").exists():
        print(f"{lake} 下没有 ads 层，请先执行 transform --layer ads")
        return 1

    count, errors = check(lake, args.date, args.start)
    if errors:
        print(f"指标校验失败（{len(errors)} 条 / 共 {count} 个指标）：")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"指标校验通过：{count} 个指标全部可执行，维度下钻与量级均在预期区间。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

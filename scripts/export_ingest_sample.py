"""从本地数据湖导出 ODS 样例 inbox：结构真实，用于演练真实数据接入。

说明：数据来源仍是 datagen 的仿真数据，但列名、类型、分区与契约完全一致，
所以这份 inbox 可以当作"外部系统导出文件"来喂给 `ingest load-dir`。

用法：
    python scripts/export_ingest_sample.py --lake data/lake --out data/inbox/sample --days 3
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb

DEFAULT_LAKE = "data/lake"
DEFAULT_OUT = "data/inbox/sample"


def _tables(ods_dir: Path) -> list[Path]:
    return sorted(
        path for path in ods_dir.iterdir() if path.is_dir() and any(path.rglob("*.parquet"))
    )


def _partitions(table_dir: Path) -> list[str]:
    return sorted(path.name.removeprefix("dt=") for path in table_dir.glob("dt=*"))


def export(lake: Path, out: Path, days: int = 3, force: bool = False) -> dict[str, int]:
    ods_dir = lake / "ods"
    if not ods_dir.is_dir():
        raise SystemExit(f"没有 ODS 分层：{ods_dir}")
    out.mkdir(parents=True, exist_ok=True)
    existing = list(out.glob("*.csv"))
    if existing and not force:
        raise SystemExit(f"{out} 已有 {len(existing)} 个 CSV，确认覆盖请加 --force")

    con = duckdb.connect()
    summary: dict[str, int] = {}
    try:
        for table_dir in _tables(ods_dir):
            name = table_dir.name
            pattern = (table_dir / "**" / "*.parquet").as_posix()
            partitions = _partitions(table_dir)
            if partitions:
                selected = partitions[-max(1, days) :]
                start = selected[0]
                query = (
                    f"SELECT * FROM read_parquet('{pattern}', hive_partitioning=true) "
                    f"WHERE dt >= DATE '{start}'"
                )
                note = f"{selected[0]} ~ {selected[-1]}"
            else:
                query = f"SELECT * FROM read_parquet('{pattern}', hive_partitioning=true)"
                note = "全量快照"
            rows = con.execute(f"SELECT count(*) FROM ({query})").fetchone()[0]
            target = out / f"{name}.csv"
            con.execute(f"COPY ({query}) TO '{target.as_posix()}' (HEADER, DELIMITER ',')")
            summary[name] = int(rows)
            print(f"  {name:<24}{rows:>9} 行  {note}")
    finally:
        con.close()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出 ODS 样例 inbox")
    parser.add_argument("--lake", default=DEFAULT_LAKE)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--days", type=int, default=3, help="分区表导出最近 N 天")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    out = Path(args.out)
    summary = export(Path(args.lake), out, days=args.days, force=args.force)
    total = sum(summary.values())
    size = sum(path.stat().st_size for path in out.glob("*.csv"))
    print(f"\n已导出 {len(summary)} 张表 / {total} 行 → {out}（{size / 1024 / 1024:.1f} MB）")
    print("下一步：python -m ingest.cli load-dir --inbox " + str(out) + " --require-all")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""转换层执行器：把 SQL 文件当作可版本化的数据契约来跑。

引擎边界（重要）：本项目所有分层加工都以**纯 SQL** 表达，执行器只是一个壳。
本地用 DuckDB 跑 Parquet，M2 接上 ClickHouse 后同一份 SQL 换方言即可复用——
这也是当初选 DuckDB 而不是把逻辑写死在 pandas 里的原因。

SQL 文件头约定：
    -- layer: dwd           输出层
    -- name: dwd_dim_channel 输出表名
    -- mode: snapshot|daily|full
        snapshot 维表，无日期分区
        daily    按 dt 逐日重算，可幂等重跑单天
        full     全量重建（如留存矩阵需要跨天同期群）

占位符：{dt} 当日、{dt_start_7} 前 7 天起点、{dt_start_30} 前 30 天起点
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import duckdb

from datagen.writer import ParquetLake

SQL_ROOT = Path(__file__).resolve().parent / "sql"
HEADER = re.compile(r"^--\s*(layer|name|mode):\s*(\S+)", re.MULTILINE)


def _parse_header(text: str) -> dict[str, str]:
    meta = dict(HEADER.findall(text))
    missing = {"layer", "name", "mode"} - meta.keys()
    if missing:
        raise ValueError(f"SQL 文件缺少头部声明: {sorted(missing)}")
    if meta["mode"] not in {"snapshot", "daily", "full"}:
        raise ValueError(f"未知 mode: {meta['mode']}")
    return meta


def _register_views(con: duckdb.DuckDBPyConnection, lake: ParquetLake, layer: str) -> list[str]:
    """把某层的所有表注册为视图，SQL 里可直接用表名。"""
    base = lake.root / layer
    if not base.exists():
        return []
    names = []
    for table_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        if not any(table_dir.rglob("*.parquet")):
            continue
        pattern = (table_dir / "**" / "*.parquet").as_posix()
        con.execute(
            f"CREATE OR REPLACE VIEW {table_dir.name} AS "
            f"SELECT * FROM read_parquet('{pattern}', hive_partitioning=true)"
        )
        names.append(table_dir.name)
    return names


class TransformRunner:
    def __init__(self, lake_root: str | Path, sql_root: str | Path | None = None) -> None:
        self.lake = ParquetLake(lake_root)
        self.sql_root = Path(sql_root) if sql_root else SQL_ROOT

    def _dates(self) -> list[date]:
        row = duckdb.execute(
            f"SELECT min(CAST(dt AS DATE)), max(CAST(dt AS DATE)) FROM read_parquet("
            f"'{self.lake.glob('ods', 'ods_play_event')}', hive_partitioning=true)"
        ).fetchone()
        if not row or row[0] is None:
            raise RuntimeError("ODS 无数据，请先执行 datagen gen")
        start, end = row[0], row[1]
        return [date.fromordinal(start.toordinal() + i) for i in range((end - start).days + 1)]

    def run_layer(self, layer: str, verbose: bool = True) -> dict[str, int]:
        """执行某一层的全部 SQL，返回 {表名: 行数}。"""
        con = duckdb.connect()
        rows_total: dict[str, int] = {}
        try:
            files = sorted((self.sql_root / layer).glob("*.sql"))
            if not files:
                raise RuntimeError(f"{layer} 层没有 SQL 文件：{self.sql_root / layer}")

            dates = (
                self._dates()
                if any(
                    _parse_header(f.read_text(encoding="utf-8"))["mode"] in {"daily", "full"}
                    for f in files
                )
                else []
            )

            for path in files:
                # 每个文件执行前刷新视图：同层内后面的任务要能读到前面刚写出的表（如维表）
                _register_views(con, self.lake, "ods")
                _register_views(con, self.lake, "dwd")
                _register_views(con, self.lake, "dws")
                text = path.read_text(encoding="utf-8")
                meta = _parse_header(text)
                body = HEADER.sub("", text).strip().rstrip(";")
                name, mode = meta["name"], meta["mode"]

                if mode == "daily":
                    total = 0
                    for d in dates:
                        sql = self._render(body, d)
                        df = con.execute(sql).df()
                        # 分区已编码日期，去掉重复的 dt 列，避免 hive 分区与文件列冲突
                        if "dt" in df.columns:
                            df = df.drop(columns=["dt"])
                        total += self.lake.write(layer, name, df, d.isoformat())
                    rows_total[name] = total
                elif mode == "full":
                    sql = self._render(body, dates[-1])
                    df = con.execute(sql).df()
                    rows_total[name] = self.lake.write(layer, name, df)
                else:
                    df = con.execute(body).df()
                    rows_total[name] = self.lake.write(layer, name, df)

                if verbose:
                    print(f"  [{layer}] {name:<28} {rows_total[name]:>9,} 行  ({mode})")
        finally:
            con.close()
        return rows_total

    @staticmethod
    def _render(sql: str, d: date) -> str:
        return (
            sql.replace("{dt_start_30}", (d - timedelta(days=30)).isoformat())
            .replace("{dt_start_7}", (d - timedelta(days=7)).isoformat())
            .replace("{dt}", d.isoformat())
        )

    def run_all(self) -> dict[str, dict[str, int]]:
        print("DWD 层：")
        dwd = self.run_layer("dwd")
        print("DWS 层：")
        dws = self.run_layer("dws")
        print("ADS 层：")
        ads = self.run_layer("ads")
        return {"dwd": dwd, "dws": dws, "ads": ads}

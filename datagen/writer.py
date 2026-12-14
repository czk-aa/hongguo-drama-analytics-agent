"""数据湖写入：ODS/DWD/DWS 的 Parquet 分区与幂等标记。

落盘约定（与规划 §4.1 一致）：
    {lake}/{layer}/{table}/dt=YYYY-MM-DD/part-0.parquet
    {lake}/{layer}/{table}/dt=YYYY-MM-DD/_SUCCESS      <- 分区就绪标记
    维表（无日期概念）落 {table}/snapshot/part-0.parquet

幂等性靠"先删当日分区再写"实现：重跑同一天不会产生重复数据，也不会残留
上一次的脏文件。`_SUCCESS` 只在写成功后创建，下游以它判断分区可用性。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

LAYERS = ("ods", "dwd", "dws", "ads")


class ParquetLake:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # ---------------- 路径 ----------------
    def table_dir(self, layer: str, table: str) -> Path:
        if layer not in LAYERS:
            raise ValueError(f"未知数据层 {layer!r}，允许值 {LAYERS}")
        return self.root / layer / table

    def partition_dir(self, layer: str, table: str, dt: str | None) -> Path:
        base = self.table_dir(layer, table)
        return base / (f"dt={dt}" if dt else "snapshot")

    def glob(self, layer: str, table: str) -> str:
        """给 DuckDB 的 read_parquet 用的通配路径（正斜杠，Windows 也安全）。"""
        return (self.table_dir(layer, table) / "**" / "*.parquet").as_posix()

    def dt_glob(self, layer: str, table: str, dt: str) -> str:
        return (self.partition_dir(layer, table, dt) / "*.parquet").as_posix()

    # ---------------- 写入 ----------------
    def write(
        self,
        layer: str,
        table: str,
        df: pd.DataFrame,
        dt: str | None = None,
        parts: int = 1,
    ) -> int:
        """覆盖写一个分区，返回写入行数。空 DataFrame 也会写空文件以保留表结构。"""
        target = self.partition_dir(layer, table, dt)
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)

        if df.empty:
            df.to_parquet(target / "part-0.parquet", index=False, engine="pyarrow")
            (target / "_SUCCESS").write_text("rows=0\n", encoding="utf-8")
            return 0

        n = len(df)
        chunk = max(1, (n + parts - 1) // parts)
        for i in range(parts):
            sub = df.iloc[i * chunk : (i + 1) * chunk]
            if sub.empty:
                continue
            sub.to_parquet(target / f"part-{i}.parquet", index=False, engine="pyarrow")
        (target / "_SUCCESS").write_text(f"rows={n}\n", encoding="utf-8")
        return n

    def is_ready(self, layer: str, table: str, dt: str | None) -> bool:
        return (self.partition_dir(layer, table, dt) / "_SUCCESS").exists()

    def clear_layer(self, layer: str) -> None:
        path = self.root / layer
        if path.exists():
            shutil.rmtree(path)

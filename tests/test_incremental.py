"""日增量与短剧看板的回归测试。

盯住两件容易悄悄坏掉的事：
  1. `--facts-only` 必须不动维表 —— 维表是 snapshot 覆盖写且随日期窗口随机，
     一旦被改写，历史事实就会挂到不存在的剧上；
  2. 短剧看板的剧目榜要能显示剧名，而不是裸露的 drama_id。
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from dashboards.service import _label_resolver, load_config
from datagen.config import BusinessRules, ScaleConfig
from datagen.pipeline import run_generation
from datagen.writer import ParquetLake

DIM_TABLES = ("ods_channel", "ods_drama", "ods_episode", "ods_user", "ods_drama_status_log")


def _config(tmp_path: Path, days: int = 2, seed: int = 7) -> ScaleConfig:
    end = date(2026, 12, 25)
    return ScaleConfig(
        seed=seed,
        start_date=end - timedelta(days=days - 1),
        days=days,
        drama_cnt=30,
        user_cnt=500,
    )


def _snapshot_hash(lake: ParquetLake, table: str) -> str:
    import hashlib

    path = lake.partition_dir("ods", table, None) / "part-0.parquet"
    if not path.exists():
        return "missing"
    frame = pd.read_parquet(path).sort_values(by=list(pd.read_parquet(path).columns))
    return hashlib.sha1(frame.to_csv(index=False).encode()).hexdigest()


def test_facts_only_keeps_dimensions_untouched(tmp_path: Path) -> None:
    lake = ParquetLake(tmp_path / "lake")
    run_generation(_config(tmp_path), BusinessRules(), lake, clean=True)
    before = {t: _snapshot_hash(lake, t) for t in DIM_TABLES}
    assert all(v != "missing" for v in before.values())

    # 换一个日期窗口 + 不同随机种子，模拟"第二天跑批"（--facts-only）
    cfg2 = _config(tmp_path, days=1, seed=999)
    run_generation(cfg2, BusinessRules(), lake, clean=False, write_dims=False)

    after = {t: _snapshot_hash(lake, t) for t in DIM_TABLES}
    assert after == before, "只写事实表时维表不应变化"


def test_dims_only_skips_fact_partitions(tmp_path: Path) -> None:
    lake = ParquetLake(tmp_path / "lake")
    run_generation(_config(tmp_path), BusinessRules(), lake, clean=True, write_facts=False)

    play_dir = lake.table_dir("ods", "ods_play_event")
    assert not any(play_dir.rglob("*.parquet")), "dims-only 不应生成事实分区"
    assert (lake.partition_dir("ods", "ods_drama", None) / "part-0.parquet").exists()


def test_facts_only_still_writes_new_fact_days(tmp_path: Path) -> None:
    lake = ParquetLake(tmp_path / "lake")
    run_generation(_config(tmp_path, days=1), BusinessRules(), lake, clean=True)
    run_generation(_config(tmp_path, days=2, seed=7), BusinessRules(), lake, clean=False)

    con = duckdb.connect()
    try:
        days = con.execute(
            f"SELECT count(DISTINCT dt) FROM read_parquet("
            f"'{lake.glob('ods', 'ods_play_event')}', hive_partitioning=true)"
        ).fetchone()[0]
    finally:
        con.close()
    assert days == 2, "补数应写满两天分区"


def test_drama_dashboard_is_configured() -> None:
    config = load_config()
    keys = [d["key"] for d in config]
    assert "drama" in keys

    drama = next(d for d in config if d["key"] == "drama")
    assert drama["kpis"] and drama["trends"] and drama["tables"]
    # 必须同时提供题材维度与剧目维度，否则"短剧可视化"只剩一半
    dims = {t["dim"] for t in drama["tables"]}
    assert {"genre", "drama_id"} <= dims


def test_label_resolver_returns_none_without_lake(tmp_path: Path) -> None:
    assert _label_resolver(None, "drama_id") is None
    assert _label_resolver(tmp_path, "drama_id") is None  # 维表不存在时降级
    assert _label_resolver(tmp_path, "channel_id") is None  # 无映射的维度直接跳过


def test_label_resolver_maps_ids_to_names(tmp_path: Path) -> None:
    table_dir = tmp_path / "dwd" / "dwd_dim_drama" / "snapshot"
    table_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "drama_id": [1, 2],
            "drama_name": ["她的求放过·001", "画中上位记·002"],
            "is_current": [1, 1],
        }
    ).to_parquet(table_dir / "part-0.parquet", index=False)

    resolve = _label_resolver(tmp_path, "drama_id")
    assert resolve is not None
    assert resolve(1) == "她的求放过·001"
    assert resolve("2") == "画中上位记·002"  # 字符串 ID 也要能命中
    assert resolve(999) is None  # 未知 ID 不编造名字


@pytest.mark.parametrize("mode", ["facts_only", "dims_only"])
def test_dims_and_facts_flags_are_exclusive_cli(tmp_path: Path, mode: str) -> None:
    from datagen.cli import main

    argv = ["gen", "--lake", str(tmp_path / "lake"), "--days", "1"]
    argv += ["--facts-only"] if mode == "facts_only" else ["--dims-only"]
    assert main(argv) == 0

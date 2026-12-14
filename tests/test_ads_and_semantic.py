"""M2 验收测试：ADS 契约、指标可执行性、质量门禁、血缘。

这一层测试守的是"契约"而不是"实现"：
    - ADS 表的列必须与 semantic/catalog.yaml 逐列一致（防止契约漂移）
    - 42 个指标必须都能跑通并下钻（防止 Agent 上线时才发现取不到数）
    - 质量门禁必须全部通过，且能识别出被故意注入的脏数据
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
import yaml

from datagen.writer import ParquetLake
from semantic.cli import _connect
from semantic.renderer import load_metrics, render
from transform.quality import RULES, build_lineage, run

CATALOG = Path(__file__).resolve().parent.parent / "semantic" / "catalog.yaml"


@pytest.fixture(scope="module")
def catalog() -> dict[str, list[str]]:
    doc = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    return {t["table"]: [c["name"] for c in t["columns"]] for t in doc["tables"]}


def test_ads_tables_match_contract(e2e_lake: Path, catalog: dict[str, list[str]]) -> None:
    """ADS 实际列必须与 catalog.yaml 完全一致，缺列和多列都算违约。"""
    con = _connect(e2e_lake)
    try:
        for table, expected in catalog.items():
            actual = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {table}").fetchall()]
            assert set(actual) == set(expected), (
                f"{table} 与契约不一致：缺少 {sorted(set(expected) - set(actual))}，"
                f"多出 {sorted(set(actual) - set(expected))}"
            )
    finally:
        con.close()


def test_all_metrics_executable(e2e_lake: Path) -> None:
    """42 个指标在无维度与带首维度两种情况下都必须能执行并返回数据。"""
    metrics = load_metrics()
    assert len(metrics) == 42
    con = _connect(e2e_lake)
    try:
        for m in metrics.values():
            q = render(m, "2026-01-01", "2026-01-07", params={"window_days": 7})
            df = con.execute(q.sql).df()
            assert "value" in df.columns, f"{m.metric_id} 未产出 value 列"
            assert len(df) > 0, f"{m.metric_id} 无数据"

            if m.dimensions:
                dim = m.dimensions[0]
                dq = render(
                    m, "2026-01-01", "2026-01-07", dimensions=(dim,), params={"window_days": 7}
                )
                assert len(con.execute(dq.sql).fetchall()) > 0, f"{m.metric_id} 按 {dim} 下钻无数据"
    finally:
        con.close()


def test_renderer_rejects_illegal_dimension() -> None:
    metrics = load_metrics()
    m = metrics["content_finish_rate"]
    with pytest.raises(ValueError, match="不支持下钻"):
        render(m, "2026-01-01", "2026-01-07", dimensions=("not_a_column",))


def test_renderer_uses_date_literals() -> None:
    """日期必须以 DATE 字面量嵌入，不能拼裸字符串（类型安全 + 防注入）。"""
    m = load_metrics()["content_finish_rate"]
    sql = render(m, "2026-01-01", "2026-01-07").sql
    assert "DATE '2026-01-01'" in sql and "DATE '2026-01-07'" in sql


def test_renderer_dialect_mapping() -> None:
    """ClickHouse 方言必须被翻译，且比率型指标不能被外层二次聚合。"""
    m = load_metrics()["content_hit_rate"]
    sql = render(m, "2026-01-01", "2026-01-07").sql
    assert "uniqExactIf" not in sql
    assert "FILTER (WHERE is_hit = 1)" in sql


def test_quality_gate_passes(e2e_lake: Path) -> None:
    df = run(ParquetLake(e2e_lake), write_result=False)
    assert len(df) == len(RULES)
    failed = df[~df["passed"]]
    assert failed.empty, "质量门禁未通过:\n" + failed.to_string()


def test_quality_gate_detects_injected_dirty_data(e2e_lake: Path, tmp_path: Path) -> None:
    """给唯一性规则注入一条重复事件，门禁必须失败——证明门禁不是摆设。"""
    import shutil

    lake_dir = tmp_path / "lake"
    shutil.copytree(e2e_lake / "dwd", lake_dir / "dwd")
    shutil.copytree(e2e_lake / "ads", lake_dir / "ads")
    shutil.copytree(e2e_lake / "dws", lake_dir / "dws")

    part = sorted((lake_dir / "dwd" / "dwd_fact_play_event").glob("dt=*"))[0]
    target = part / "part-0.parquet"
    con = duckdb.connect()
    try:
        con.execute(
            f"COPY (SELECT * FROM read_parquet('{target.as_posix()}') "
            f"UNION ALL SELECT * FROM read_parquet('{target.as_posix()}')) "
            f"TO '{target.as_posix()}' (FORMAT PARQUET)"
        )
    finally:
        con.close()

    # 复制一份空 ODS 目录即可，及时性规则不参与本次断言
    (lake_dir / "ods" / "ods_play_event" / "dt=2026-01-01").mkdir(parents=True)
    df = run(ParquetLake(lake_dir), write_result=False)
    row = df[df["rule_id"] == "dq_play_event_unique"].iloc[0]
    assert not row["passed"], "注入重复事件后唯一性规则应当失败"
    assert row["observed"] >= 1


def test_lineage_has_no_cte_noise() -> None:
    sql_root = Path(__file__).resolve().parent.parent / "transform" / "sql"
    df = build_lineage(sql_root)
    assert not df.empty
    assert not (df["source"].isin(["ev", "agg", "binge", "hit", "win7", "ord", "plays"])).any()
    # ADS 表必须能从 DWD 追到血缘
    ads_sources = set(df[df["target"].str.startswith("ads_")]["source"])
    assert any(s.startswith("dwd_") for s in ads_sources)


def test_ads_layer_fully_covered() -> None:
    """catalog 声明的 8 张 ADS 表都必须有血缘记录，不能有"孤立表"。"""
    catalog_tables = {
        t["table"] for t in yaml.safe_load(CATALOG.read_text(encoding="utf-8"))["tables"]
    }
    sql_root = Path(__file__).resolve().parent.parent / "transform" / "sql"
    df = build_lineage(sql_root)
    built = set(df[df["target"].str.startswith("ads_")]["target"])
    assert catalog_tables == built

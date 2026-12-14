"""生成器测试。

重点不是"能跑出数据"，而是三件事：
    1. 同种子必须完全可复现（否则结论无法复现，等于没有实验）
    2. 业务规律真的被注入（而不是随机数套了个壳）
    3. 生成参数不外泄到 ODS（否则下游分析会"作弊"）
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pytest

from datagen.config import BusinessRules, ScaleConfig
from datagen.entities import build_dramas, build_users, drama_popularity_weights
from datagen.events import build_availability
from datagen.pipeline import run_generation
from datagen.rules import check_rules
from datagen.writer import ParquetLake

TINY = ScaleConfig(seed=7, start_date=date(2026, 3, 1), days=2, drama_cnt=30, user_cnt=800)


def test_retention_curve_matches_industry_shape() -> None:
    """留存曲线必须单调递减，且 hit 到行业量级。"""
    br = BusinessRules()
    d1, d7, d30 = br.retention(1), br.retention(7), br.retention(30)
    assert d1 > d7 > d30, "留存曲线必须单调递减"
    assert 0.45 <= d1 <= 0.55
    assert 0.15 <= d7 <= 0.25
    assert 0.05 <= d30 <= 0.12


def test_popularity_is_concentrated() -> None:
    """幂律指数越大，头部集中度必须越高（验证参数真的生效）。"""
    n = 500
    _, w_flat = drama_popularity_weights(np.random.default_rng(1), n, s=0.2, noise=0.0)
    _, w_steep = drama_popularity_weights(np.random.default_rng(1), n, s=1.2, noise=0.0)
    top10 = int(n * 0.1)
    flat_share = np.sort(w_flat)[::-1][:top10].sum()
    steep_share = np.sort(w_steep)[::-1][:top10].sum()
    assert steep_share > flat_share


def test_generation_is_reproducible(tmp_path: Path) -> None:
    """同种子两次生成，播放事件必须逐行一致。"""
    lake_a = ParquetLake(tmp_path / "a")
    lake_b = ParquetLake(tmp_path / "b")
    run_generation(TINY, BusinessRules(), lake_a)
    run_generation(TINY, BusinessRules(), lake_b)

    def read(lake: ParquetLake) -> list[tuple]:
        con = duckdb.connect()
        try:
            return con.execute(
                f"SELECT event_id, user_id, drama_id, episode_no, play_duration, "
                f"is_finish, is_skip FROM read_parquet('{lake.glob('ods', 'ods_play_event')}', "
                f"hive_partitioning=true) ORDER BY event_id"
            ).fetchall()
        finally:
            con.close()

    assert read(lake_a) == read(lake_b)


def test_internal_params_not_leaked_to_ods(ods_lake: Path) -> None:
    """quality / pay_propensity / active_level 属于生成器内部参数，绝不能出现在 ODS。"""
    con = duckdb.connect()
    try:
        for table in ("ods_drama", "ods_user"):
            cols = {
                r[0]
                for r in con.execute(
                    f"DESCRIBE SELECT * FROM read_parquet("
                    f"'{ods_lake / 'ods' / table / '**' / '*.parquet'}', hive_partitioning=true)"
                ).fetchall()
            }
            assert "quality" not in cols
            assert "pay_propensity" not in cols
            assert "active_level" not in cols
    finally:
        con.close()


def test_availability_follows_status_log() -> None:
    """下架的剧在断更期间不应出现在可播集合里。"""
    import pandas as pd

    log = pd.DataFrame(
        {
            "drama_id": [1, 1, 2],
            "status": ["在架", "下架", "在架"],
            "effective_from": [date(2026, 1, 1), date(2026, 1, 3), date(2026, 1, 1)],
            "change_reason": ["上架", "复审", "上架"],
        }
    )
    days = [date(2026, 1, 2), date(2026, 1, 4)]
    mat = build_availability(log, days, drama_cnt=2)
    assert mat.shape == (2, 2)
    assert mat[0].tolist() == [True, True]  # 1/2 两部都在架
    assert mat[1].tolist() == [False, True]  # 剧 1 已下架


def test_business_rules_pass_on_generated_data(ods_lake: Path) -> None:
    """五条业务规律必须全部落在区间内——这是"仿真数据可信"的唯一硬证据。"""
    results = check_rules(ParquetLake(ods_lake))
    failed = [r.line() for r in results if not r.passed]
    assert not failed, "业务规律越界:\n" + "\n".join(failed)


def test_dramas_and_users_have_expected_cardinality() -> None:
    rng = np.random.default_rng(3)
    cfg = ScaleConfig(days=1, drama_cnt=50, user_cnt=100)
    dramas, episodes, weight, _quality, pay_node = build_dramas(rng, cfg, BusinessRules())
    users, _, level_mult, _ = build_users(rng, cfg, BusinessRules())

    assert len(dramas) == 50
    assert len(weight) == 50
    assert pytest.approx(weight.sum(), rel=1e-6) == 1.0
    assert len(users) == 100
    # 卡点必须落在行业区间
    assert pay_node.min() >= 8 and pay_node.max() <= 15
    # 每部剧的分集数与维表一致
    assert (
        episodes.groupby("drama_id").size() == dramas.set_index("drama_id")["episode_cnt"]
    ).all()
    # 活跃层级已归一化，均值应接近 1
    assert 0.9 < float(level_mult.mean()) < 1.15

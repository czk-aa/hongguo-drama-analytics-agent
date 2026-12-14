"""测试共用夹具：一次性生成小规模数据并加工，避免每个用例重复跑全链路。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from datagen.config import BusinessRules, ScaleConfig
from datagen.pipeline import run_generation
from datagen.writer import ParquetLake
from transform.runner import TransformRunner

# 规模刻意压小：7 天 / 2 万用户足够让每条业务规律有统计意义（每日同期群 ≥100 人），
# 同时保证整套测试在数秒内跑完。
TEST_CFG = ScaleConfig(
    seed=20261214,
    start_date=date(2026, 1, 1),
    days=7,
    drama_cnt=120,
    user_cnt=20_000,
)


@pytest.fixture(scope="session")
def ods_lake(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """只生成 ODS，用于生成器与业务规律相关用例。"""
    root = tmp_path_factory.mktemp("lake_ods")
    run_generation(TEST_CFG, BusinessRules(), ParquetLake(root), clean=True)
    return root


@pytest.fixture(scope="session")
def e2e_lake(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """生成 + 全部分层加工，返回数据湖根目录。"""
    root = tmp_path_factory.mktemp("lake_e2e")
    run_generation(TEST_CFG, BusinessRules(), ParquetLake(root), clean=True)
    TransformRunner(root).run_all()
    return root

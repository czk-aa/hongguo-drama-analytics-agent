"""指标字典校验测试。

目的不是"覆盖代码行"，而是保证三件事：
  1. 字典本身合法（42 个指标、口径字段齐全、SQL 只读）
  2. 校验器不是摆设——故意写坏的字典必须被拦住
  3. 目录（catalog）与指标（metrics）双向一致，避免 M1 建表时字段对不上
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from validate_metrics import (  # noqa: E402
    METRICS_DIR,
    PREFIX_BY_DOMAIN,
    load_catalog,
    validate,
)

EXPECTED_TOTAL = 42
EXPECTED_BY_DOMAIN = {
    "content": 12,
    "growth": 10,
    "monetization": 10,
    "traffic": 7,
    "ops": 3,
}


def load_all_metrics() -> list[dict]:
    metrics: list[dict] = []
    for path in sorted(METRICS_DIR.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        metrics.extend(doc["metrics"])
    return metrics


@pytest.fixture(scope="module")
def metrics() -> list[dict]:
    return load_all_metrics()


@pytest.fixture(scope="module")
def catalog() -> dict[str, set[str]]:
    tables, errors = load_catalog(ROOT / "semantic" / "catalog.yaml")
    assert errors == [], f"catalog.yaml 自身有问题: {errors}"
    return tables


def test_dictionary_passes_validation() -> None:
    errors = validate(ROOT)
    assert errors == [], "指标字典存在结构性问题:\n" + "\n".join(errors)


def test_metric_count_matches_plan(metrics: list[dict]) -> None:
    assert len(metrics) == EXPECTED_TOTAL


def test_metric_count_per_domain() -> None:
    counts: dict[str, int] = {}
    for path in sorted(METRICS_DIR.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        counts[doc["domain"]] = len(doc["metrics"])
    assert counts == EXPECTED_BY_DOMAIN


def test_metric_ids_unique_and_prefixed(metrics: list[dict]) -> None:
    ids = [m["metric_id"] for m in metrics]
    assert len(ids) == len(set(ids)), "metric_id 存在重复"

    for m in metrics:
        domain = next(d for d, p in PREFIX_BY_DOMAIN.items() if m["metric_id"].startswith(p))
        assert domain in PREFIX_BY_DOMAIN


def test_synonyms_are_globally_unique(metrics: list[dict]) -> None:
    owner: dict[str, str] = {}
    for m in metrics:
        for syn in m["synonyms"]:
            key = syn.strip().lower()
            assert key not in owner, f"同义词 {syn!r} 同时属于 {owner.get(key)} 与 {m['metric_id']}"
            owner[key] = m["metric_id"]


def test_definition_states_numerator_and_denominator(metrics: list[dict]) -> None:
    """M0 验收口径：每个指标必须能用一句话说清怎么算。"""
    for m in metrics:
        definition = m["definition"].strip()
        assert len(definition) >= 10, f"{m['metric_id']} 的定义过于笼统"
        if m["unit"] == "ratio":
            assert ("占" in definition) or ("比例" in definition) or ("除以" in definition), (
                f"{m['metric_id']} 是比率型指标，定义需说明分子分母"
            )


def test_source_tables_and_dimensions_exist(
    catalog: dict[str, set[str]], metrics: list[dict]
) -> None:
    for m in metrics:
        table = m["source_table"]
        assert table in catalog, f"{m['metric_id']} 引用了未登记的源表 {table}"
        for dim in m["dimensions"]:
            assert dim in catalog[table], f"{m['metric_id']} 的维度 {dim} 不在 {table} 的列中"


def test_sql_is_readonly_and_parameterized(metrics: list[dict]) -> None:
    for m in metrics:
        sql = m["sql"]
        assert "{start_date}" in sql and "{end_date}" in sql, f"{m['metric_id']} 缺少日期占位符"
        upper = sql.upper()
        for keyword in ("INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER"):
            assert keyword not in upper, f"{m['metric_id']} 的 SQL 含写操作 {keyword}"


# ------------------------- 反向测试：校验器必须真的能拦住错误 -------------------------


@pytest.fixture()
def sandbox(tmp_path: Path) -> Path:
    """复制一份 semantic 到临时目录，供破坏性用例使用。"""
    shutil.copytree(ROOT / "semantic", tmp_path / "semantic")
    return tmp_path


def _mutate_first_metric(root: Path, **changes) -> None:
    path = root / "semantic" / "metrics" / "content.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["metrics"][0].update(changes)
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")


def test_detects_duplicate_synonym(sandbox: Path) -> None:
    _mutate_first_metric(sandbox, synonyms=["完播率"])
    errors = validate(sandbox)
    assert any("占用" in e for e in errors), errors


def test_detects_write_sql(sandbox: Path) -> None:
    _mutate_first_metric(
        sandbox,
        sql="DELETE FROM ads_content_drama_daily WHERE dt BETWEEN {start_date} AND {end_date}",
    )
    errors = validate(sandbox)
    assert any("写操作" in e for e in errors), errors


def test_detects_unknown_dimension(sandbox: Path) -> None:
    _mutate_first_metric(sandbox, dimensions=["not_a_real_column"])
    errors = validate(sandbox)
    assert any("不是" in e for e in errors), errors


def test_detects_unknown_source_table(sandbox: Path) -> None:
    _mutate_first_metric(sandbox, source_table="ads_not_exists")
    errors = validate(sandbox)
    assert any("未在 catalog.yaml 登记" in e for e in errors), errors


def test_detects_missing_metric(sandbox: Path) -> None:
    path = sandbox / "semantic" / "metrics" / "ops.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    doc["metrics"].pop()
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    errors = validate(sandbox)
    assert any("42" in e for e in errors), errors


def test_detects_missing_placeholder(sandbox: Path) -> None:
    _mutate_first_metric(
        sandbox,
        sql="SELECT dt, sum(play_cnt) AS value FROM ads_content_drama_daily GROUP BY dt",
    )
    errors = validate(sandbox)
    assert any("占位符" in e for e in errors), errors

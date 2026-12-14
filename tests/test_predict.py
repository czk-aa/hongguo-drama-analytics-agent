"""爆款预测测试：特征/标签窗口不重叠、标签口径、报告结构与指标范围。

数据用 7 天小型数据湖，窗口压到 2 天特征 + 2 天标签，保证可在秒级回归。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from predict.dataset import assign_label, build_dataset, feature_columns
from predict.model import cross_validate, train_report


@pytest.fixture(scope="module")
def df(e2e_lake: Path) -> pd.DataFrame:
    return build_dataset(e2e_lake, feature_days=2, label_days=2)


def test_dataset_builds_with_attrs(df: pd.DataFrame) -> None:
    assert not df.empty
    assert df.attrs["feature_days"] == 2
    assert df.attrs["label_days"] == 2
    assert df.attrs["end_date"]
    assert {"drama_id", "first_dt", "label_play", "label"} <= set(df.columns)


def test_label_is_top_decile(df: pd.DataFrame) -> None:
    positives = int(df["label"].sum())
    assert positives >= 1
    threshold = df.attrs["threshold"]
    assert (df.loc[df["label"] == 1, "label_play"] >= threshold).all()
    assert (df.loc[df["label"] == 0, "label_play"] < threshold).all()


def test_features_never_include_label(df: pd.DataFrame) -> None:
    cols = set(feature_columns(df))
    assert not cols & {"label", "label_play", "drama_id", "first_dt", "drama_name", "genre"}
    assert "f_play_3d" in cols
    assert any(col.startswith("genre_") for col in cols)


def test_assign_label_threshold_logic() -> None:
    toy = pd.DataFrame({"label_play": list(range(1, 11))})
    out = assign_label(toy, top_ratio=0.2)
    assert out["label"].sum() == 2
    assert out.attrs["threshold"] == pytest.approx(8.2)


def test_cross_validate_outputs_are_sane(df: pd.DataFrame) -> None:
    cv = cross_validate(df, n_splits=5)
    assert cv["folds"] >= 2
    assert cv["auc"] is not None and 0.0 <= cv["auc"] <= 1.0
    assert 0.0 <= cv["ap"] <= 1.0
    assert 0.0 <= cv["precision_at_k"] <= 1.0
    assert cv["k"] == int(df["label"].sum())


def test_cross_validate_is_deterministic(df: pd.DataFrame) -> None:
    first = cross_validate(df, n_splits=5)
    second = cross_validate(df, n_splits=5)
    assert first["auc"] == pytest.approx(second["auc"])


def test_report_structure_and_no_leakage(df: pd.DataFrame) -> None:
    report = train_report(df, n_splits=5)
    for key in (
        "task",
        "dataset",
        "cv",
        "cold_start",
        "baseline",
        "ablation",
        "feature_importance",
    ):
        assert key in report

    assert report["dataset"]["rows"] == len(df)
    assert 0.0 <= report["dataset"]["positive_rate"] <= 1.0
    assert report["checks"]["label_in_features"] == []
    assert report["checks"]["feature_names"]

    assert len(report["ablation"]) == 3
    for row in report["ablation"]:
        assert row["features"] > 0
        assert row["auc"] is None or 0.0 <= row["auc"] <= 1.0

    assert report["feature_importance"]
    assert report["baseline"]["k"] == int(df["label"].sum())

    # 小型数据湖里所有剧都是同一天起播，时间外推不可用，必须说明原因而不是硬报指标
    assert report["cold_start"]["available"] is False
    assert report["cold_start"]["reason"]


def test_invalid_window_rejected(e2e_lake: Path) -> None:
    with pytest.raises(ValueError):
        build_dataset(e2e_lake, feature_days=1, label_days=2)

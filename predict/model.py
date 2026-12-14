"""模型训练与评估：交叉验证、冷启动外推、规则基线、特征重要性。

评估口径刻意避开"准确率"：
    - 正样本仅占 10%，全判不爆就有 90% 准确率，没有信息量
    - 主指标 AUC / AP，业务指标 Top10% 命中率（抓前 k 个，k=正样本数）
    - 与"按首日播放量排序"的规则基线对比，说明模型到底有没有增量
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline

from predict.dataset import feature_columns

RANDOM_STATE = 42
MODEL_DESC = (
    "RandomForest(n_estimators=300, min_samples_leaf=3, class_weight=balanced, random_state=42)"
)


def make_model() -> Pipeline:
    return Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            (
                "clf",
                RandomForestClassifier(
                    n_estimators=300,
                    min_samples_leaf=3,
                    class_weight="balanced",
                    random_state=RANDOM_STATE,
                    n_jobs=-1,
                ),
            ),
        ]
    )


def _topk(y_true: np.ndarray, scores: np.ndarray, k: int) -> tuple[float, float]:
    order = np.argsort(-scores)
    hits = int(y_true[order[:k]].sum())
    precision = hits / k if k else 0.0
    positives = int(y_true.sum())
    recall = hits / positives if positives else 0.0
    return precision, recall


def _safe_auc(y_true: np.ndarray, scores: np.ndarray) -> float | None:
    if len(np.unique(y_true)) < 2:
        return None
    return float(roc_auc_score(y_true, scores))


def cross_validate(
    df: pd.DataFrame, n_splits: int = 5, columns: list[str] | None = None
) -> dict[str, Any]:
    cols = columns or feature_columns(df)
    X = df[cols]
    y = df["label"].to_numpy()
    positives, negatives = int(y.sum()), int((1 - y).sum())
    n_splits = max(2, min(n_splits, positives, negatives))

    skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=RANDOM_STATE)
    oof = np.zeros(len(df))
    fold_aucs: list[float] = []
    for train_idx, test_idx in skf.split(X, y):
        model = make_model()
        model.fit(X.iloc[train_idx], y[train_idx])
        prob = model.predict_proba(X.iloc[test_idx])[:, 1]
        oof[test_idx] = prob
        auc = _safe_auc(y[test_idx], prob)
        if auc is not None:
            fold_aucs.append(auc)

    k = max(1, positives)
    precision, recall = _topk(y, oof, k)
    prevalence = float(y.mean())
    return {
        "folds": n_splits,
        "auc": _safe_auc(y, oof),
        "ap": float(average_precision_score(y, oof)),
        "auc_fold_mean": float(np.mean(fold_aucs)) if fold_aucs else None,
        "auc_fold_std": float(np.std(fold_aucs)) if fold_aucs else None,
        "precision_at_k": precision,
        "recall_at_k": recall,
        "k": k,
        "prevalence": prevalence,
        "lift": precision / prevalence if prevalence else None,
    }


def cold_start_holdout(
    df: pd.DataFrame, min_test_rows: int = 40, min_test_positives: int = 3
) -> dict[str, Any]:
    """存量剧训练、窗口内新上线剧测试——最接近真实上线的场景。"""
    cohorts = sorted(pd.unique(df["first_dt"]))
    if len(cohorts) < 2:
        return {
            "available": False,
            "reason": "数据窗口内只有一个上线批次，无法做时间外推（需更长历史）",
        }

    first = cohorts[0]
    train = df[df["first_dt"] == first]
    test = df[df["first_dt"] > first]
    if len(test) < min_test_rows or int(test["label"].sum()) < min_test_positives:
        return {
            "available": False,
            "reason": (
                f"新上线剧仅 {len(test)} 部、正样本 {int(test['label'].sum())} 个，"
                "样本不足，结论只作参考"
            ),
            "test_rows": len(test),
            "test_positives": int(test["label"].sum()),
        }

    model = make_model()
    X_train, y_train = train[feature_columns(df)], train["label"].to_numpy()
    X_test, y_test = test[feature_columns(df)], test["label"].to_numpy()
    model.fit(X_train, y_train)
    prob = model.predict_proba(X_test)[:, 1]
    k = max(1, int(y_test.sum()))
    precision, recall = _topk(y_test, prob, k)
    prevalence = float(y_test.mean())
    return {
        "available": True,
        "train_rows": len(train),
        "test_rows": len(test),
        "test_positives": int(y_test.sum()),
        "cutoff": str(first),
        "auc": _safe_auc(y_test, prob),
        "ap": float(average_precision_score(y_test, prob)),
        "precision_at_k": precision,
        "recall_at_k": recall,
        "prevalence": prevalence,
        "lift": precision / prevalence if prevalence else None,
        "note": "测试集规模小，AUC 波动大，仅作参考",
    }


def rule_baseline(df: pd.DataFrame) -> dict[str, Any]:
    """规则基线：直接按首日播放量排序。模型至少要好过它才有存在价值。"""
    y = df["label"].to_numpy()
    scores = df["f_play_d1"].fillna(0).to_numpy()
    k = max(1, int(y.sum()))
    precision, recall = _topk(y, scores, k)
    prevalence = float(y.mean())
    return {
        "rule": "按首日播放量降序",
        "precision_at_k": precision,
        "recall_at_k": recall,
        "k": k,
        "lift": precision / prevalence if prevalence else None,
    }


def feature_importance(df: pd.DataFrame, top_n: int = 12) -> list[dict[str, Any]]:
    X = df[feature_columns(df)]
    y = df["label"].to_numpy()
    model = make_model()
    model.fit(X, y)
    names = feature_columns(df)
    values = model.named_steps["clf"].feature_importances_
    order = np.argsort(-values)[:top_n]
    return [{"feature": names[i], "importance": float(values[i])} for i in order]


SCALE_FEATURES = {"f_play_d1", "f_play_d2", "f_play_d3", "f_play_3d", "f_play_uv_3d"}


def ablation_study(df: pd.DataFrame, n_splits: int = 5) -> list[dict[str, Any]]:
    """消融：分开"播放量水平"与"内容质量信号"，说明模型增益从哪来。

    仿真数据里剧集热度由固定质量因子驱动，只给播放量水平就能拿到很高的 AUC。
    真正有业务价值的问题是：不看播放量，完播/互动这些质量信号还剩多少判断力。
    """
    all_cols = feature_columns(df)
    quality_cols = [c for c in all_cols if c not in SCALE_FEATURES]
    variants = [
        ("全部特征", all_cols),
        ("仅播放量水平", [c for c in all_cols if c in SCALE_FEATURES]),
        ("去掉播放量水平", quality_cols),
    ]
    rows: list[dict[str, Any]] = []
    for name, cols in variants:
        if not cols:
            continue
        result = cross_validate(df, n_splits=n_splits, columns=cols)
        rows.append(
            {
                "variant": name,
                "features": len(cols),
                "auc": result["auc"],
                "ap": result["ap"],
                "precision_at_k": result["precision_at_k"],
            }
        )
    return rows


def train_report(df: pd.DataFrame, n_splits: int = 5) -> dict[str, Any]:
    cols = feature_columns(df)
    feature_days = df.attrs.get("feature_days", 0)
    label_days = df.attrs.get("label_days", 0)
    return {
        "task": {
            "feature_days": feature_days,
            "label_days": label_days,
            "feature_window": f"第 1 ~ {feature_days} 天",
            "label_window": f"第 {feature_days + 1} ~ {feature_days + label_days} 天",
            "top_ratio": df.attrs.get("top_ratio"),
            "label_threshold": df.attrs.get("threshold"),
            "end_date": df.attrs.get("end_date"),
            "model": MODEL_DESC,
        },
        "dataset": {
            "rows": len(df),
            "positives": int(df["label"].sum()),
            "positive_rate": float(df["label"].mean()),
            "features": len(cols),
            "cohorts": int(df["first_dt"].nunique()),
        },
        "cv": cross_validate(df, n_splits=n_splits),
        "cold_start": cold_start_holdout(df),
        "baseline": rule_baseline(df),
        "ablation": ablation_study(df, n_splits=n_splits),
        "feature_importance": feature_importance(df),
        "checks": {
            "label_in_features": sorted(set(cols) & {"label", "label_play"}),
            "feature_names": list(cols),
        },
        "caveat": (
            "仿真数据中剧集热度由固定质量因子驱动，前 3 天与后续强相关，"
            "因此 AUC 偏高；换成线上真实数据后指标会明显下降，需按同一套流程重估"
        ),
    }

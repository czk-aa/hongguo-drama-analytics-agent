"""Agent 侧的爆款预测工具：训练一次缓存，之后给指定区间的新剧打分。

和 NL2SQL 的分工：预测不是查数，而是"用已训练的模型给候选剧排序"。
所以这条路径完全不经过 LLM 生成 SQL，只复用 predict 包的训练集与模型。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from sklearn.calibration import CalibratedClassifierCV

from predict.dataset import build_dataset, build_inference_set, feature_columns
from predict.model import make_model, train_report


class PredictorNotReady(RuntimeError):
    """样本不足等可解释原因：Agent 据此说明原因，而不是硬给一个概率。"""


class HitPredictor:
    def __init__(
        self,
        lake: str | Path,
        feature_days: int = 3,
        label_days: int = 7,
        top_ratio: float = 0.1,
        con: Any | None = None,
    ) -> None:
        self.lake = Path(lake)
        self.feature_days = feature_days
        self.label_days = label_days
        self.top_ratio = top_ratio
        self.con = con
        self._model: Any = None
        self._columns: list[str] = []
        self._report: dict[str, Any] = {}
        self._inference: pd.DataFrame | None = None
        self._inference_end: str | None = None

    def _ensure(self) -> None:
        if self._model is not None:
            return
        try:
            df = build_dataset(
                self.lake,
                feature_days=self.feature_days,
                label_days=self.label_days,
                top_ratio=self.top_ratio,
                con=self.con,
            )
        except RuntimeError as exc:
            raise PredictorNotReady(str(exc)) from exc

        rows, positives = len(df), int(df["label"].sum())
        if rows < 50 or positives < 5:
            raise PredictorNotReady(
                f"训练样本不足（{rows} 部剧 / 正样本 {positives} 个），"
                f"至少需要 {self.feature_days + self.label_days + 7} 天数据才能稳定训练"
            )

        self._columns = feature_columns(df)
        # 随机森林原始概率容易饱和（成片 100%/0%），做 sigmoid 校准后再展示，
        # 排序不变（AUC 不受单调变换影响），但概率值更接近真实频率
        calibrated = CalibratedClassifierCV(make_model(), method="sigmoid", cv=3)
        calibrated.fit(df[self._columns], df["label"])
        self._model = calibrated
        self._report = train_report(df)
        self._report["train_rows"] = rows
        self._report["train_positives"] = positives

    def _load_inference(self, end: str) -> pd.DataFrame:
        if self._inference is None or self._inference_end != end:
            self._inference = build_inference_set(
                self.lake, feature_days=self.feature_days, end_date=end, con=self.con
            )
            self._inference_end = end
        return self._inference

    def predict(
        self, start: str, end: str, top_n: int = 5
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        self._ensure()
        inference = self._load_inference(end)
        if inference.empty:
            return [], {"candidates": 0}

        first = pd.to_datetime(inference["first_dt"])
        lower = pd.Timestamp(start)
        upper = pd.Timestamp(end) - pd.Timedelta(days=self.feature_days - 1)
        pool = inference[(first >= lower) & (first <= upper)].copy()
        if pool.empty:
            return [], {"candidates": 0}

        X = pool.reindex(columns=self._columns, fill_value=0)
        pool["probability"] = self._model.predict_proba(X)[:, 1]
        ranked = pool.sort_values("probability", ascending=False).head(top_n)

        rows = [
            {
                "drama_id": int(row["drama_id"]),
                "drama_name": str(row["drama_name"]),
                "genre": str(row["genre"]),
                "first_dt": pd.Timestamp(row["first_dt"]).strftime("%Y-%m-%d"),
                "probability": float(row["probability"]),
            }
            for _, row in ranked.iterrows()
        ]
        return rows, {"candidates": len(pool), "feature_days": self.feature_days}

    def summary(self) -> dict[str, Any]:
        """给答案拼装用的模型摘要：指标、基线、冷启动、阈值、口径说明。"""
        self._ensure()
        report = self._report
        task = report.get("task", {})
        cv = report.get("cv", {})
        return {
            "auc": cv.get("auc"),
            "ap": cv.get("ap"),
            "precision_at_k": cv.get("precision_at_k"),
            "baseline_precision": report.get("baseline", {}).get("precision_at_k"),
            "cold_start": report.get("cold_start", {}),
            "label_window": task.get("label_window"),
            "feature_window": task.get("feature_window"),
            "threshold": task.get("label_threshold"),
            "train_rows": report.get("train_rows"),
            "train_positives": report.get("train_positives"),
            "caveat": report.get("caveat"),
        }

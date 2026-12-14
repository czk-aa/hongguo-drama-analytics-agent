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
from predict.model import cold_start_holdout, cross_validate, make_model, rule_baseline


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
        self._summary: dict[str, Any] | None = None
        self._train_df: pd.DataFrame | None = None
        self._train_rows = 0
        self._train_positives = 0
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
        self._train_df = df
        self._train_rows = rows
        self._train_positives = positives

    def _load_inference(self, end: str) -> pd.DataFrame:
        if self._inference is None or self._inference_end != end:
            self._inference = build_inference_set(
                self.lake, feature_days=self.feature_days, end_date=end, con=self.con
            )
            self._inference_end = end
        return self._inference

    def predict(
        self, start: str, end: str, top_n: int | None = 5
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
        ranked = pool.sort_values("probability", ascending=False)
        if top_n is not None:
            ranked = ranked.head(top_n)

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

    def training_frame(self) -> pd.DataFrame:
        """训练集（含 label 与 label_play），看板用它给候选剧标注实际结果。"""
        self._ensure()
        return self._train_df

    def summary(self) -> dict[str, Any]:
        """给答案/看板拼装用的模型摘要。

        只算交叉验证 + 冷启动 + 规则基线（约 6 次拟合），不跑完整消融——
        看板首次加载要快，完整评测报告由 predict CLI 离线出。
        """
        self._ensure()
        if self._summary is not None:
            return self._summary
        df = self._train_df
        cv = cross_validate(df, n_splits=5)
        self._summary = {
            "auc": cv.get("auc"),
            "ap": cv.get("ap"),
            "precision_at_k": cv.get("precision_at_k"),
            "baseline_precision": rule_baseline(df).get("precision_at_k"),
            "cold_start": cold_start_holdout(df),
            "label_window": f"第 {self.feature_days + 1} ~ {self.feature_days + self.label_days} 天",
            "feature_window": f"第 1 ~ {self.feature_days} 天",
            "threshold": df.attrs.get("threshold"),
            "train_rows": self._train_rows,
            "train_positives": self._train_positives,
            "caveat": (
                "仿真数据中剧集热度由固定质量因子驱动，前 3 天与后续强相关，因此指标偏高；"
                "换线上数据需按同一流程重估"
            ),
        }
        return self._summary

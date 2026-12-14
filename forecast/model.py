"""大盘指标趋势预测：线性趋势 + 星期因子 + 残差分位数区间。

为什么不用 Prophet / StatsForecast：
    Windows 上没有 stan/cmake，装不上就是"跑不起来的毕设"；而大盘 DAU、播放量的形态
    是"缓慢趋势 + 周内节律"，分解法这两点都抓得住，训练是毫秒级，回测可复现。
    区间不假定正态：直接取历史相对残差的 2.5/10/90/97.5 分位，尖峰数据也不会被低估。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import numpy as np

from anomaly.detect import Point
from semantic.renderer import Metric

MIN_DAYS = 28
MIN_TRAIN = 14
NONZERO_RATIO = 0.8
MAX_HORIZON = 30

# 只对已在大盘层面回测过的指标放开预测；ROI、渠道级等强事件驱动指标容易"预测得很像真的"
FORECAST_METRICS = (
    "growth_dau",
    "content_play_cnt",
    "growth_new_user_cnt",
    "mon_revenue",
    "mon_pay_rate",
    "content_finish_rate",
)


@dataclass(frozen=True)
class ForecastPoint:
    dt: str
    value: float
    lo80: float
    hi80: float
    lo95: float
    hi95: float


@dataclass(frozen=True)
class ForecastResult:
    metric_id: str
    metric_name: str
    unit: str
    history_start: str
    history_end: str
    horizon: int
    points: tuple[ForecastPoint, ...]
    mape: float | None
    folds: int
    backtest_horizon: int
    model: str = "线性趋势 + 星期因子（残差分位数区间）"
    reason: str = ""

    @property
    def available(self) -> bool:
        return not self.reason


def _components(points: list[Point]) -> tuple[float, float, np.ndarray]:
    """拟合趋势直线与星期因子（按周内中位数归一，避免整体水平被抬走）。"""
    values = np.array([point.value for point in points], dtype=float)
    slope, intercept = np.polyfit(np.arange(len(values), dtype=float), values, 1)
    trend = np.maximum(intercept + slope * np.arange(len(values), dtype=float), 1e-9)
    ratio = values / trend
    factors = np.ones(7)
    weekdays = [point.dt.weekday() for point in points]
    for dow in range(7):
        mask = np.array([dow == value for value in weekdays])
        if mask.any():
            factors[dow] = float(np.median(ratio[mask]))
    return float(slope), float(intercept), factors / float(factors.mean())


def _predict(points: list[Point], horizon: int) -> list[float]:
    slope, intercept, factors = _components(points)
    future_x = np.arange(len(points), len(points) + horizon, dtype=float)
    future_dates = [points[-1].dt + timedelta(days=offset) for offset in range(1, horizon + 1)]
    trend_future = np.maximum(intercept + slope * future_x, 0.0)
    return [
        float(max(trend_future[index] * factors[future_date.weekday()], 0.0))
        for index, future_date in enumerate(future_dates)
    ]


def _fit(points: list[Point], horizon: int) -> list[ForecastPoint]:
    """点预测 + 残差分位数区间。"""
    slope, intercept, factors = _components(points)
    values = np.array([point.value for point in points], dtype=float)
    fitted = (intercept + slope * np.arange(len(values), dtype=float)) * np.array(
        [factors[point.dt.weekday()] for point in points]
    )
    residual = (values - fitted) / np.maximum(np.abs(fitted), 1e-9)
    q025, q10, q90, q975 = (
        float(value) for value in np.quantile(residual, [0.025, 0.1, 0.9, 0.975])
    )

    points_out: list[ForecastPoint] = []
    for index, value in enumerate(_predict(points, horizon)):
        dt = (points[-1].dt + timedelta(days=index + 1)).isoformat()
        points_out.append(
            ForecastPoint(
                dt=dt,
                value=value,
                lo80=max(value * (1 + q10), 0.0),
                hi80=value * (1 + q90),
                lo95=max(value * (1 + q025), 0.0),
                hi95=value * (1 + q975),
            )
        )
    return points_out


def backtest(points: list[Point], horizon: int = 7, folds: int = 2) -> tuple[float | None, int]:
    """滚动回测：每次只用截断前的数据训练，预测接下来 horizon 天，算 MAPE 取均值。"""
    maeps: list[float] = []
    for fold in range(folds):
        train_end = len(points) - horizon * (fold + 1)
        if train_end < MIN_TRAIN:
            break
        train = points[:train_end]
        actual = points[train_end : train_end + horizon]
        try:
            predicted = _predict(train, horizon)
        except (np.linalg.LinAlgError, ValueError):
            break
        errors = [
            abs(predicted[index] - point.value) / point.value
            for index, point in enumerate(actual)
            if point.value > 0
        ]
        if errors:
            maeps.append(float(np.mean(errors)))
    return (float(np.mean(maeps)) if maeps else None, len(maeps))


def forecast_series(metric: Metric, points: list[Point], horizon: int = 7) -> ForecastResult:
    """对外入口：先过防滥用门槛，再拟合、回测。"""
    base = {
        "metric_id": metric.metric_id,
        "metric_name": metric.name,
        "unit": metric.unit,
        "history_start": points[0].dt.isoformat() if points else "",
        "history_end": points[-1].dt.isoformat() if points else "",
        "horizon": int(horizon),
        "backtest_horizon": min(horizon, 7),
    }
    if horizon < 1 or horizon > MAX_HORIZON:
        return ForecastResult(
            **base,
            points=(),
            mape=None,
            folds=0,
            reason=f"一次最多预测 {MAX_HORIZON} 天，最少 1 天",
        )
    if len(points) < MIN_DAYS:
        return ForecastResult(
            **base,
            points=(),
            mape=None,
            folds=0,
            reason=f"历史仅 {len(points)} 天，少于 {MIN_DAYS} 天不做预测",
        )
    if metric.metric_id not in FORECAST_METRICS:
        return ForecastResult(
            **base,
            points=(),
            mape=None,
            folds=0,
            reason=f"{metric.name} 未纳入预测白名单（当前只预测大盘核心 6 个指标）",
        )
    nonzero = sum(1 for point in points if point.value != 0) / len(points)
    if nonzero < NONZERO_RATIO:
        return ForecastResult(
            **base,
            points=(),
            mape=None,
            folds=0,
            reason=f"非零样本占比 {nonzero:.0%}，序列不适合预测",
        )

    mape, folds = backtest(points, horizon=base["backtest_horizon"])
    return ForecastResult(**base, points=tuple(_fit(points, horizon)), mape=mape, folds=folds)

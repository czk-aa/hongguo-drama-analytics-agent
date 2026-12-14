"""结果自检（Critic）：在回答之前挑自己的毛病。

三类检查，缺一不可：
    1. 数值合理性：比率越界、负值、量级偏离字典里的 value_range
    2. 样本量：分组太少时结论不稳，必须提示
    3. 口径一致性：非可加指标跨期聚合、空结果、空值占比过高

自检不通过不静默改数，而是把问题写进答案——分析工具最忌讳"悄悄给个错数"。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any

from semantic.renderer import Metric

LEVELS = ("error", "warn")


@dataclass(frozen=True)
class Issue:
    level: str
    code: str
    message: str


@dataclass(frozen=True)
class CriticReport:
    issues: tuple[Issue, ...] = ()

    @property
    def passed(self) -> bool:
        return not any(i.level == "error" for i in self.issues)

    @property
    def errors(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.level == "error")

    @property
    def warnings(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.level == "warn")

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "issues": [
                {"level": i.level, "code": i.code, "message": i.message} for i in self.issues
            ],
        }


def review(
    metric: Metric | None,
    rows: list[dict[str, Any]],
    period_days: int = 1,
    per_day_mean: bool = False,
    expect_rows: bool = True,
) -> CriticReport:
    if metric is None:
        return CriticReport()

    issues: list[Issue] = []

    if not rows:
        if expect_rows:
            issues.append(
                Issue(
                    "error",
                    "empty_result",
                    "查询没有返回数据：可能时间区间内无分区，或筛选条件过严，建议放宽时间或去掉维度",
                )
            )
        return CriticReport(tuple(issues))

    if "value" not in rows[0]:
        return CriticReport((Issue("error", "missing_value", "结果缺少 value 列，无法给出结论"),))

    raw = [r.get("value") for r in rows]
    nums = [float(v) for v in raw if isinstance(v, int | float) and not isinstance(v, bool)]
    null_ratio = 1 - len(nums) / len(raw) if raw else 1.0

    if not nums:
        return CriticReport(
            (Issue("error", "all_null", "结果全为空值，通常是分母为 0 或分区缺失"),)
        )
    if null_ratio > 0.3:
        issues.append(
            Issue(
                "warn",
                "null_ratio",
                f"{null_ratio:.0%} 的分组为空值（多为分母为 0），结论只看非空分组",
            )
        )

    low, high = metric.value_range
    med = statistics.median(nums)
    if metric.unit == "ratio" and high <= 1:
        out = [v for v in nums if v < 0 or v > 1]
        if out:
            issues.append(
                Issue(
                    "error",
                    "ratio_out_of_range",
                    f"比率超出 [0,1]：{out[:3]}，疑似分子分母口径不一致",
                )
            )
    elif not (low <= med <= high):
        issues.append(
            Issue(
                "warn",
                "range_drift",
                f"中位数 {med:,.4f} 偏离字典预期区间 [{low}, {high}]，建议核对数据源或口径",
            )
        )

    # 结果行数不是样本量（分母在模板里），所以不拿分组数去比 min_sample；
    # 真正能判断的是"区间是否短到让比率失真"
    if metric.unit == "ratio" and period_days < 7:
        issues.append(
            Issue(
                "warn",
                "short_window",
                f"统计区间仅 {period_days} 天，比率型指标波动较大，建议看 7 天以上",
            )
        )

    if (
        metric.additivity == "non_additive"
        and period_days > 1
        and not per_day_mean
        and metric.unit in {"cnt", "sec"}
    ):
        issues.append(
            Issue(
                "warn",
                "non_additive_span",
                "该指标跨天不可直接相加（去重口径），回答里已注明区间口径",
            )
        )

    if any(v < 0 for v in nums) and low >= 0:
        issues.append(Issue("warn", "negative_value", "出现负值，检查是否有退款/冲正类数据"))

    return CriticReport(tuple(issues))

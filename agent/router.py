"""意图路由 + 指标召回。

路由只有 4 个出口，刻意不做成"让 LLM 自由决定"：
    metric       指标查询 —— 首跳强制走语义层，LLM 只填参数不写 SQL
    nl2sql       临时取数 —— 字典覆盖不到的明细/自定义组合，才允许生成 SQL
    rag          口径问答 —— 问"怎么算/什么意思"，答案来自指标字典而非模型记忆
    unsupported  能力未上线或问题无法识别 —— 明确拒答，绝不编数

优先级：口径问答 > 异常归因 > 预测 > 指标查询 > 临时取数 > 拒答。
口径问答排最前，是因为"完播率的统计口径是什么"同时命中指标名，但用户要的是
定义而不是数值，若走取数就答非所问。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from semantic.renderer import Metric

ROUTES = ("metric", "nl2sql", "rag", "unsupported")

_KNOWLEDGE_RE = re.compile(
    r"口径|定义|怎么算|如何计算|怎么统计|什么意思|含义|公式|计算方式|统计规则|怎么定义"
)
_ANOMALY_RE = re.compile(r"为什么|为何|原因|异常|波动|下跌|下降|掉了|暴涨|暴跌|归因|排查")
_FORECAST_RE = re.compile(r"预测|预计|未来|明天|下周|下个月|走势预判|会涨|会跌|趋势会|预估")
_NL2SQL_RE = re.compile(
    r"找出|列出|查询|查一下|哪些|排名|排行|明细|原始数据|导出|分布|统计每个|各自|明细表"
)


@dataclass(frozen=True)
class MetricHit:
    metric: Metric
    term: str
    score: int


@dataclass(frozen=True)
class RouteDecision:
    route: str
    reason: str
    hits: tuple[MetricHit, ...] = field(default_factory=tuple)

    @property
    def ambiguity(self) -> bool:
        """两个指标得分接近时判为歧义：仍然回答，但要在答案里给出提示。"""
        if len(self.hits) < 2:
            return False
        top, second = self.hits[0].score, self.hits[1].score
        return second >= top * 0.8


def match_metrics(question: str, metrics: dict[str, Metric]) -> list[MetricHit]:
    """在问题里做同义词最长匹配，按命中词长度排序。

    用最长匹配而不是"先到先得"：否则"播放用户数"会先被"播放量"的短词抢走。
    """
    lower = question.lower()
    hits: list[MetricHit] = []
    for metric in metrics.values():
        terms = [metric.name, metric.metric_id, *metric.synonyms]
        best: tuple[str, int] | None = None
        for term in terms:
            t = term.lower()
            if len(t) >= 2 and t in lower:
                if best is None or len(t) > best[1]:
                    best = (term, len(t))
        if best:
            hits.append(MetricHit(metric=metric, term=best[0], score=best[1]))
    hits.sort(key=lambda h: (-h.score, h.metric.metric_id))
    return hits


def route(question: str, metrics: dict[str, Metric]) -> RouteDecision:
    q = question.strip()
    hits = match_metrics(q, metrics)
    top = hits[0].metric if hits else None
    top_name = f"{top.name}（{top.metric_id}）" if top else "未命中指标"

    if _KNOWLEDGE_RE.search(q):
        return RouteDecision("rag", f"口径/定义类问题，命中 {top_name}", tuple(hits))

    if _ANOMALY_RE.search(q):
        return RouteDecision(
            "unsupported",
            "异常归因能力规划在 M4，当前明确拒答而不是硬给结论",
            tuple(hits),
        )

    if _FORECAST_RE.search(q):
        return RouteDecision(
            "unsupported",
            "预测能力规划在 M4（需 28 天以上样本做回测），当前明确拒答",
            tuple(hits),
        )

    if hits:
        reason = f"命中指标 {top_name}（匹配词：{hits[0].term}）"
        return RouteDecision("metric", reason, tuple(hits))

    if _NL2SQL_RE.search(q):
        return RouteDecision("nl2sql", "未命中指标字典，转为临时取数", tuple(hits))

    return RouteDecision("unsupported", "未识别到可回答的指标或取数需求", tuple(hits))

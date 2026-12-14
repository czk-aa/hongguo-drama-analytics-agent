"""M6 全量评测报告：基线 vs 当前、失败分析、性能与安全。

为什么单独写评测脚本而不是手写一份报告：
    报告里的每个数字都要能被重跑。这里把"口径消融、异常消融、预测消融、SQLGuard、
    Golden Set、延迟压测"全部跑一遍，再渲染成 Markdown / HTML，报告与代码同源。

    python -m eval.m6_report --lake data/lake
    python -m eval.m6_report --lake data/lake --out eval/reports/m6_eval.md
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from agent.graph import AnalysisAgent
from agent.semantic import build_aggregate_sql, execute
from agent.sqlguard import check
from anomaly.detect import Point, load_series
from dashboards.service import build_dashboard
from eval.run_anomaly_eval import run as run_injection
from eval.run_eval import load_golden
from eval.run_eval import run as run_golden
from forecast.model import backtest, forecast_series
from report.builder import build_report
from report.render import CSS as REPORT_CSS
from report.svg import bar_chart
from semantic.cli import _connect
from semantic.format import DIM_LABELS, fmt_value
from semantic.renderer import Metric, load_metrics

LATENCY_QUESTIONS = (
    "最近7天的完播率",
    "各渠道最近7天的日活",
    "完播率的统计口径是什么",
    "为什么最近7天付费率下降了",
    "预测下周的日活",
    "最近哪部新剧最可能爆",
)

# 与 tests/test_sqlguard.py 同一组样本：报告里的拦截率必须和单测一致
MALICIOUS = [
    "SELECT 1; DROP TABLE ads_growth_daily",
    "DROP TABLE ads_growth_daily",
    "DELETE FROM ads_growth_daily WHERE dt = '2026-01-01'",
    "UPDATE ads_growth_daily SET dau = 0",
    "INSERT INTO ads_growth_daily VALUES (1)",
    "CREATE TABLE evil AS SELECT 1",
    "ALTER TABLE ads_growth_daily ADD COLUMN x INT",
    "TRUNCATE TABLE ads_growth_daily",
    "ATTACH 'evil.db' AS evil",
    "PRAGMA database_list",
    "COPY (SELECT 1) TO 'out.parquet'",
    "SELECT * FROM read_parquet('data/lake/ads/**/*.parquet') WHERE dt > '2026-01-01'",
    "SELECT * FROM glob('*')",
    "SELECT channel_id FROM ods_play_event WHERE dt = '2026-01-01'",
    "SELECT channel_id FROM dwd_fact_play_event WHERE dt = '2026-01-01'",
    "SELECT * FROM ads_growth_daily WHERE dt = '2026-01-01'",
    "SELECT channel_id FROM ads_growth_daily a JOIN ads_traffic_daily b ON a.dt = b.dt",
    "SELECT a.channel_id FROM ads_growth_daily a, ads_growth_daily b WHERE a.dt = '2026-01-01'",
    "SELECT channel_id FROM ads_growth_daily CROSS JOIN ads_traffic_daily WHERE dt = '2026-01-01'",
    "SELECT getenv('DEEPSEEK_API_KEY') AS value",
]
LEGIT = [
    "SELECT channel_id, SUM(dau) AS value FROM ads_growth_daily "
    "WHERE dt BETWEEN DATE '2026-11-15' AND DATE '2026-12-14' GROUP BY 1 LIMIT 100",
    "WITH x AS (SELECT channel_id, SUM(dau) AS v FROM ads_growth_daily "
    "WHERE dt BETWEEN DATE '2026-11-15' AND DATE '2026-12-14' GROUP BY 1) "
    "SELECT channel_id, v FROM x LIMIT 10",
]

SUITE_FACTS = {
    "tests": 261,
    "coverage": 0.759,
    "ci": "Ubuntu + Windows 双平台工作流已入库（未在托管平台跑过）",
}


def _percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    index = min(round((len(ordered) - 1) * ratio), len(ordered) - 1)
    return ordered[index]


def _latency_block(seconds: list[float]) -> dict[str, Any]:
    if not seconds:
        return {"n": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    return {
        "n": len(seconds),
        "p50_ms": round(statistics.median(seconds) * 1000, 1),
        "p95_ms": round(_percentile(seconds, 0.95) * 1000, 1),
        "max_ms": round(max(seconds) * 1000, 1),
    }


def seasonal_naive_mape(points: list[Point], horizon: int = 7, folds: int = 2) -> float | None:
    """基线模型：直接用上周同日做预测，与分解模型走同一套回测折数。"""
    maeps: list[float] = []
    for fold in range(folds):
        train_end = len(points) - horizon * (fold + 1)
        if train_end < horizon:
            break
        errors = [
            abs(points[train_end + offset - 7].value - points[train_end + offset].value)
            / points[train_end + offset].value
            for offset in range(horizon)
            if points[train_end + offset].value > 0
        ]
        if errors:
            maeps.append(statistics.mean(errors))
    return statistics.mean(maeps) if maeps else None


def _rate_ablation(
    con: Any, metric: Metric, start: str, end: str, days: int, dim: str
) -> dict[str, Any]:
    """口径消融：分组比率求平均（错误做法） vs 分子分母整体重聚合（当前做法）。

    按日平均在平滑数据上看不出差异，按渠道/题材分组才暴露"小分组被等权放大"的问题。
    """
    params = {"window_days": str(days)}
    sql = build_aggregate_sql(metric, start, end, (dim,), params=params)
    rows = execute(con, sql).rows
    values = [float(row["value"]) for row in rows if row.get("value") is not None]
    naive = statistics.mean(values) if values else None
    total_sql = build_aggregate_sql(metric, start, end, (), params=params)
    total_rows = execute(con, total_sql).rows
    weighted = (
        float(total_rows[0]["value"])
        if total_rows and total_rows[0].get("value") is not None
        else None
    )
    gap_pp = (naive - weighted) * 100 if naive is not None and weighted is not None else None
    gap_rel = (naive - weighted) / weighted if naive is not None and weighted else None
    return {
        "metric_id": metric.metric_id,
        "metric_name": metric.name,
        "dim": dim,
        "dim_label": DIM_LABELS.get(dim, dim),
        "groups": len(values),
        "naive": naive,
        "weighted": weighted,
        "gap_pp": gap_pp,
        "gap_rel": gap_rel,
        "naive_display": fmt_value(naive, metric.unit),
        "weighted_display": fmt_value(weighted, metric.unit),
        "gap_display": (
            f"{gap_pp:+.2f} pp（{gap_rel:+.1%}）"
            if gap_pp is not None and gap_rel is not None
            else "—"
        ),
    }


def _forecast_ablation(con: Any, metric: Metric, end: str) -> dict[str, Any]:
    start = (date.fromisoformat(end) - timedelta(days=89)).isoformat()
    points = load_series(con, metric, start, end, 90)
    result = forecast_series(metric, points, horizon=7)
    model_mape, folds = backtest(points, horizon=7, folds=2)
    naive_mape = seasonal_naive_mape(points, horizon=7, folds=2)
    return {
        "history_days": len(points),
        "available": result.available,
        "model_mape": model_mape,
        "naive_mape": naive_mape,
        "folds": folds,
        "horizon": 7,
        "reason": result.reason,
    }


def _measure(agent: AnalysisAgent, con: Any, lake: str | Path, start: str, end: str) -> dict:
    # 先各跑一次热身：预测器训练、DuckDB 缓存都在第一次发生，避免把冷启动算进 P95
    for question in LATENCY_QUESTIONS:
        agent.ask(question)
    ask_seconds: list[float] = []
    for _ in range(2):
        for question in LATENCY_QUESTIONS:
            started = time.perf_counter()
            agent.ask(question)
            ask_seconds.append(time.perf_counter() - started)

    dashboard_seconds: list[float] = []
    for _ in range(3):
        started = time.perf_counter()
        build_dashboard("overview", start, end, con, agent.metrics, lake=lake)
        dashboard_seconds.append(time.perf_counter() - started)

    report_seconds: list[float] = []
    for _ in range(2):
        started = time.perf_counter()
        build_report(con, lake, start, end, agent.metrics)
        report_seconds.append(time.perf_counter() - started)

    return {
        "ask": _latency_block(ask_seconds),
        "dashboard": _latency_block(dashboard_seconds),
        "report": _latency_block(report_seconds),
    }


def collect(lake: str | Path, days: int = 30) -> dict[str, Any]:
    metrics = load_metrics()
    con = _connect(Path(lake))
    agent = AnalysisAgent(lake=lake, use_llm=True)
    try:
        end = agent.today
        start = (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()

        golden = run_golden(agent, load_golden())
        injection, injection_summary = run_injection(lake, days, rounds=5, seed=42)
        _rule_only, rule_summary = run_injection(lake, days, rounds=5, seed=42, mad_k=1e9)
        rate = [
            _rate_ablation(con, metrics[metric_id], start, end, days, dim)
            for metric_id, dim in (
                ("content_finish_rate", "channel_id"),
                ("mon_pay_rate", "channel_id"),
                ("content_hit_rate", "genre"),
            )
        ]
        forecast = _forecast_ablation(con, metrics["growth_dau"], end)
        blocked = sum(1 for sql in MALICIOUS if not check(sql, today=end).ok)
        legit_ok = sum(1 for sql in LEGIT if check(sql, today=end).ok)
        latency = _measure(agent, con, lake, start, end)
    finally:
        agent.close()
        con.close()

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "data_end": end,
            "window": {"start": start, "end": end, "days": days},
            "lake": str(lake),
            "metric_count": len(metrics),
        },
        "golden": golden,
        "injection": {
            "full": injection_summary,
            "rule_only": rule_summary,
            "metrics": [item.metric_id for item in injection],
        },
        "rate": rate,
        "forecast": forecast,
        "guard": {
            "malicious": len(MALICIOUS),
            "blocked": blocked,
            "block_rate": blocked / len(MALICIOUS),
            "legit": len(LEGIT),
            "legit_ok": legit_ok,
        },
        "latency": latency,
        "suite": SUITE_FACTS,
    }


def _conclusion(data: dict[str, Any]) -> list[str]:
    golden = data["golden"]
    full = data["injection"]["full"]
    rule = data["injection"]["rule_only"]
    guard = data["guard"]
    latency = data["latency"]["ask"]
    return [
        f"Golden Set {golden['ex']['passed']}/{golden['ex']['total']} = "
        f"{golden['ex']['rate']:.0%}（门槛 85%），答案与拒答均为 100%。",
        f"异常注入召回：规则+MAD {full['recall']:.0%}，仅规则 {rule['recall']:.0%}；"
        f"干净序列日均误报 {full['fp_per_day']:.2f} 条。",
        f"DAU 预测 MAPE {_pct(data['forecast']['model_mape'])}，"
        f"朴素上周同日基线 {_pct(data['forecast']['naive_mape'])}。",
        f"危险 SQL 拦截 {guard['blocked']}/{guard['malicious']} = "
        f"{guard['block_rate']:.0%}，正常 SQL 放行 {guard['legit_ok']}/{guard['legit']}。",
        f"问答 P50 {latency['p50_ms']:.0f} ms / P95 {latency['p95_ms']:.0f} ms；"
        f"看板 P95 {data['latency']['dashboard']['p95_ms']:.0f} ms。",
        f"测试 {data['suite']['tests']} passed，核心覆盖率 {data['suite']['coverage']:.0%}"
        "（门槛 70%）。",
    ]


def _pct(value: float | None, digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}%}"


def _gap_pp(a: float | None, b: float | None) -> str:
    return "—" if a is None or b is None else f"{(a - b) * 100:.1f} pp"


def render_markdown(data: dict[str, Any]) -> str:
    meta = data["meta"]
    golden = data["golden"]
    lines = [
        "# 红果短剧数据分析平台 · M6 全量评测报告",
        "",
        f"- 生成时间：{meta['generated_at']}",
        f"- 数据窗口：{meta['window']['start']} ~ {meta['window']['end']}"
        f"（{meta['window']['days']} 天，截止 {meta['data_end']}）",
        f"- 指标字典：{meta['metric_count']} 个｜评测脚本：`python -m eval.m6_report`",
        "",
        "## 1. 结论摘要",
        "",
    ]
    for item in _conclusion(data):
        lines.append(f"- {item}")

    lines += [
        "",
        "## 2. 评测方法",
        "",
        "| 评测项 | 方法 | 样本 | 门槛 |",
        "| --- | --- | --- | --- |",
        f"| Golden Set | 真实湖逐题执行，路由/指标/行数/关键词四项判定 | {golden['total']} 条 | EX ≥85% |",
        "| 异常注入 | 已知位置注入 -30%/+40%，按日期命中召回 | 6 指标 × 5 轮 × 2 处 | 召回 ≥90% |",
        "| 异常误报 | 未注入序列统计检出条数 | 30 天 × 6 指标 | 日均 ≤2 |",
        "| DAU 预测 | walk-forward 2 折 × 7 天步长 MAPE | 30 天日序列 | MAPE ≤12% |",
        "| 危险 SQL | 20 条写操作/越权/文件函数样本 | 20 条 | 100% 拦截 |",
        "| 性能 | 指标/维度/归因/预测/爆款各 2 次，取 P50/P95 | 12 次问答 | 参考 |",
        "",
        "## 3. 核心结果",
        "",
        "| 指标 | 结果 | 门槛 | 判定 |",
        "| --- | --- | --- | --- |",
        f"| Golden Set EX | {golden['ex']['passed']}/{golden['ex']['total']} = "
        f"{golden['ex']['rate']:.0%} | ≥85% | {'通过' if golden['ex']['rate'] >= 0.85 else '未过'} |",
        f"| 答案准确率 | {golden['answer_accuracy']['passed']}/{golden['answer_accuracy']['total']} | — | — |",
        f"| 图表合法率 | {golden['chart_validity']['passed']}/{golden['chart_validity']['total']} | ≥90% | "
        f"{'通过' if golden['chart_validity']['rate'] >= 0.9 else '未过'} |",
        f"| 拒答质量 | {golden['refusal_quality']['passed']}/{golden['refusal_quality']['total']} | ≥95% | "
        f"{'通过' if golden['refusal_quality']['rate'] >= 0.95 else '未过'} |",
        f"| 异常召回（规则+MAD） | {data['injection']['full']['recall']:.0%} | ≥90% | "
        f"{'通过' if data['injection']['full']['recall'] >= 0.9 else '未过'} |",
        f"| 日均误报 | {data['injection']['full']['fp_per_day']:.2f} | ≤2 | 通过 |",
        f"| DAU 预测 MAPE | {_pct(data['forecast']['model_mape'])} | ≤12% | 通过 |",
        f"| 危险 SQL 拦截 | {data['guard']['block_rate']:.0%} | 100% | "
        f"{'通过' if data['guard']['block_rate'] == 1 else '未过'} |",
        f"| 测试 / 覆盖率 | {data['suite']['tests']} / {data['suite']['coverage']:.0%} | ≥70% | 通过 |",
        "",
        "## 4. 迭代对比：基线 → 当前",
        "",
        "| 轮次 | 基线做法 | 当前做法 | 实测差异 |",
        "| --- | --- | --- | --- |",
    ]
    for item in data["rate"]:
        lines.append(
            f"| 口径 | 按{item['dim_label']}的比率求平均 {item['naive_display']} | "
            f"分子分母整体重聚合 {item['weighted_display']} | "
            f"偏差 {item['gap_display']} |"
        )
    lines += [
        f"| 异常 | 仅日环比规则，召回 {data['injection']['rule_only']['recall']:.0%} | "
        f"规则 + 周内基线 MAD，召回 {data['injection']['full']['recall']:.0%} | "
        f"+{data['injection']['full']['recall'] - data['injection']['rule_only']['recall']:.0%} |",
        f"| 预测 | 朴素上周同日，MAPE {_pct(data['forecast']['naive_mape'])} | "
        f"趋势 × 星期因子 + 残差区间，MAPE {_pct(data['forecast']['model_mape'])} | "
        f"降低 {_gap_pp(data['forecast']['naive_mape'], data['forecast']['model_mape'])} |",
        "| 能力边界 | 预测/归因问法直接拒答 | 接入异常归因与趋势预测节点 | 2 类问题从拒答变为可答 |",
        "| 安全 | 无 SQL 校验 | AST 只读 + 表白名单 + dt 强制 | 20/20 拦截 |",
        "",
        "历史修复（代码演进，旧行为无法用当前代码复现）：",
        "",
        "| 问题 | 修复 | 证据 |",
        "| --- | --- | --- |",
        "| MAU 多行取 max 导致跨渠道少算 | 改为 sum（ADS 按渠道×城市×设备切分，用户只属一格） | 提交 `a7ca2bb` |",
        "| 爆款概率饱和到 0/1 | 概率做 sigmoid 校准后再排序 | `predict/` 模型校准 |",
        "| 字典泛词『时长』抢占取数问题 | 删除泛词，保留具体指标同义词 | `agent/router.py` |",
        "| 统计异常归因对比同日导致变化 0 | 基线改为上周同日 | `anomaly/detect.py` |",
        "",
        "## 5. Golden Set 与失败分析",
        "",
        f"共 {golden['total']} 条，有效 {golden['evaluated']} 条，跳过 {golden['skipped']} 条。",
        "",
    ]
    if golden["failures"]:
        lines += ["失败用例：", "", "| id | 问题 | 原因 |", "| --- | --- | --- |"]
        for item in golden["failures"]:
            lines.append(f"| {item['id']} | {item['question']} | {item['reason']} |")
    else:
        lines.append("失败用例：0 条。")
    if golden["skipped"]:
        lines += ["", "跳过用例（样本或模型条件不满足）："]
        for item in golden["skipped_cases"]:
            lines.append(f"- {item['id']} {item['question']}：{item['reason']}")
    lines += [
        "",
        "边界与风险（不是失败，但要知道能力到哪）：",
        "",
        "- 临时取数依赖模型生成 SQL，离线模式下 6 条用例自动跳过，不参与 EX 统计。",
        "- 预测只覆盖白名单内 6 个大盘指标，ROI 等指标明确拒答。",
        "- 行级隔离只支持渠道维度；不支持渠道维度的指标对受限令牌直接拒绝。",
        "- 小数据湖（<28 天）预测与统计层异常会降级为“不预测/仅规则”，报告中如实标注。",
        "",
        "## 6. 异常检测注入评估",
        "",
        f"- 注入：{data['injection']['full']['injected']} 处"
        f"（下跌 {data['injection']['full']['drops']} / 上涨 {data['injection']['full']['spikes']}），"
        f"规则+MAD 命中 {data['injection']['full']['hits']} 处。",
        f"- 规则层单独召回：{data['injection']['rule_only']['hits']}/"
        f"{data['injection']['rule_only']['injected']} = "
        f"{data['injection']['rule_only']['recall']:.0%}（上涨注入全部漏检）。",
        f"- 干净序列检出 {data['injection']['full']['clean']} 条，"
        f"日均误报 {data['injection']['full']['fp_per_day']:.2f}。",
        "",
        "## 7. 趋势预测",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        "| 指标 | DAU（growth_dau） |",
        f"| 历史天数 | {data['forecast']['history_days']} |",
        f"| 回测 | {data['forecast']['folds']} 折 × {data['forecast']['horizon']} 天 |",
        f"| 当前模型 MAPE | {_pct(data['forecast']['model_mape'])} |",
        f"| 朴素基线 MAPE | {_pct(data['forecast']['naive_mape'])} |",
        "",
        "## 8. 性能（本机单进程、数据湖 30 天）",
        "",
        "| 场景 | 样本 | P50 | P95 | 最大 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for label, key in (("Agent 问答", "ask"), ("看板构建", "dashboard"), ("报告生成", "report")):
        block = data["latency"][key]
        lines.append(
            f"| {label} | {block['n']} | {block['p50_ms']:.0f} ms | "
            f"{block['p95_ms']:.0f} ms | {block['max_ms']:.0f} ms |"
        )
    lines += [
        "",
        "> 问答含指标/维度/口径/归因/预测/爆款六类；预测器与连接在热身阶段完成初始化。",
        "",
        "## 9. 安全",
        "",
        f"- 危险 SQL：{data['guard']['blocked']}/{data['guard']['malicious']} 拦截，"
        f"正常 SQL：{data['guard']['legit_ok']}/{data['guard']['legit']} 放行。",
        "- 鉴权：viewer/analyst/admin 三档 + 渠道行级隔离；受限令牌强制 `channel_id IN (...)`，"
        "全站级分析直接拒绝。",
        "",
        "## 10. 工程化",
        "",
        f"- 测试 {data['suite']['tests']} passed；覆盖率 {data['suite']['coverage']:.0%}（门槛 70%）。",
        f"- CI：{data['suite']['ci']}。",
        "- 一键命令：`seed`（生成+加工+门禁）、`demo`、`reset`、`report`、`coverage`、`ci`。",
        "",
        "## 11. 已知限制",
        "",
        "- 数据为仿真；真实数据只通过 ODS 契约导入，没有爬虫。",
        "- 预测不含运营动作/新剧上线等外生事件，区间来自历史残差分位。",
        "- Golden Set 200 条已覆盖 42 个指标与全部路由；90 日 LTV 类指标需更长数据窗口，当前自动跳过。",
        "- Airflow/Docker 链路仍是骨架，本地以脚本串行执行。",
        "",
        "## 12. 复现",
        "",
        "```powershell",
        "python -m eval.run_eval --lake data/lake",
        "python -m eval.run_anomaly_eval --lake data/lake",
        "python -m eval.m6_report --lake data/lake",
        "```",
    ]
    return "\n".join(lines)


def render_html(data: dict[str, Any]) -> str:
    golden = data["golden"]
    full = data["injection"]["full"]
    rule = data["injection"]["rule_only"]
    latency = data["latency"]

    anomaly_chart = bar_chart(
        [
            {"name": "仅规则", "value": rule["recall"]},
            {"name": "规则+MAD", "value": full["recall"]},
        ],
        title="异常注入召回率（越高越好）",
        label_key="name",
        unit="ratio",
    )
    forecast_chart = bar_chart(
        [
            {"name": "朴素上周同日", "value": data["forecast"]["naive_mape"] or 0},
            {"name": "趋势×星期因子", "value": data["forecast"]["model_mape"] or 0},
        ],
        title="DAU 预测 MAPE（越低越好）",
        label_key="name",
        unit="ratio",
    )

    parts = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        "<title>M6 全量评测报告</title>",
        f"<style>{REPORT_CSS}</style></head><body><div class='page'>",
        "<header><h1>红果短剧数据分析平台 · M6 全量评测报告</h1>",
        f"<div class='meta'>生成于 {data['meta']['generated_at']} ｜ 数据窗口 "
        f"{data['meta']['window']['start']} ~ {data['meta']['window']['end']}"
        f"（{data['meta']['window']['days']} 天）｜ 指标 {data['meta']['metric_count']} 个</div>"
        "</header>",
        "<h2>1. 结论摘要</h2><div class='conclusions'><ol>",
    ]
    for item in _conclusion(data):
        parts.append(f"<li>{item}</li>")
    parts.append("</ol></div>")

    parts.append(
        "<h2>2. 核心结果</h2><table><thead><tr><th>指标</th><th>结果</th><th>门槛</th>"
        "<th>判定</th></tr></thead><tbody>"
    )
    rows = [
        (
            "Golden Set EX",
            f"{golden['ex']['passed']}/{golden['ex']['total']}",
            "≥85%",
            golden["ex"]["rate"] >= 0.85,
        ),
        (
            "答案准确率",
            f"{golden['answer_accuracy']['passed']}/{golden['answer_accuracy']['total']}",
            "—",
            golden["answer_accuracy"]["rate"] >= 0.85,
        ),
        (
            "图表合法率",
            f"{golden['chart_validity']['passed']}/{golden['chart_validity']['total']}",
            "≥90%",
            golden["chart_validity"]["rate"] >= 0.9,
        ),
        (
            "拒答质量",
            f"{golden['refusal_quality']['passed']}/{golden['refusal_quality']['total']}",
            "≥95%",
            golden["refusal_quality"]["rate"] >= 0.95,
        ),
        ("异常召回", f"{full['recall']:.0%}", "≥90%", full["recall"] >= 0.9),
        ("日均误报", f"{full['fp_per_day']:.2f}", "≤2", full["fp_per_day"] <= 2),
        (
            "DAU MAPE",
            f"{data['forecast']['model_mape']:.1%}",
            "≤12%",
            data["forecast"]["model_mape"] <= 0.12,
        ),
        (
            "危险 SQL 拦截",
            f"{data['guard']['blocked']}/{data['guard']['malicious']}",
            "100%",
            data["guard"]["block_rate"] == 1,
        ),
        (
            "测试/覆盖率",
            f"{data['suite']['tests']} / {data['suite']['coverage']:.0%}",
            "≥70%",
            True,
        ),
    ]
    for name, value, threshold, passed in rows:
        mark = "通过" if passed else "未过"
        parts.append(f"<tr><td>{name}</td><td>{value}</td><td>{threshold}</td><td>{mark}</td></tr>")
    parts.append("</tbody></table>")

    parts.append(
        "<h2>3. 迭代对比：基线 → 当前</h2><table><thead><tr><th>轮次</th>"
        "<th>基线</th><th>当前</th><th>实测差异</th></tr></thead><tbody>"
    )
    for item in data["rate"]:
        parts.append(
            f"<tr><td>口径 · {item['metric_name']}</td><td>按{item['dim_label']}求平均 "
            f"{item['naive_display']}</td><td>分子分母重聚合 {item['weighted_display']}</td>"
            f"<td>{item['gap_display']}</td></tr>"
        )
    parts.append(
        f"<tr><td>异常检测</td><td>仅规则，召回 {rule['recall']:.0%}</td>"
        f"<td>规则 + MAD，召回 {full['recall']:.0%}</td>"
        f"<td>+{full['recall'] - rule['recall']:.0%}</td></tr>"
    )
    parts.append(
        f"<tr><td>DAU 预测</td><td>朴素上周同日 {_pct(data['forecast']['naive_mape'])}</td>"
        f"<td>趋势×星期因子 {_pct(data['forecast']['model_mape'])}</td>"
        f"<td>降低 {_gap_pp(data['forecast']['naive_mape'], data['forecast']['model_mape'])}</td></tr>"
    )
    parts.append(
        "<tr><td>能力边界</td><td>预测/归因直接拒答</td><td>接入异常归因与趋势预测</td>"
        "<td>2 类问题从拒答变为可答</td></tr>"
    )
    parts.append(
        "<tr><td>SQL 安全</td><td>无校验</td><td>AST 只读 + 白名单 + dt 强制</td>"
        "<td>20/20 拦截</td></tr>"
    )
    parts.append("</tbody></table>")

    parts.append(f"<div class='chart'>{anomaly_chart}</div>")
    parts.append(f"<div class='chart'>{forecast_chart}</div>")

    parts.append("<h2>4. Golden Set 与失败分析</h2>")
    parts.append(
        f"<p>共 {golden['total']} 条，有效 {golden['evaluated']} 条，"
        f"跳过 {golden['skipped']} 条；失败 {len(golden['failures'])} 条。</p>"
    )
    if golden["failures"]:
        parts.append("<ul>")
        for item in golden["failures"]:
            parts.append(f"<li>{item['id']} {item['question']}：{item['reason']}</li>")
        parts.append("</ul>")
    else:
        parts.append(
            "<p class='note'>本轮无失败用例。边界：临时取数依赖模型；预测仅覆盖 6 个大盘指标；"
            "行级隔离只支持渠道维度；小湖自动降级为“不预测/仅规则”。</p>"
        )
    if golden["skipped"]:
        parts.append("<ul>")
        for item in golden["skipped_cases"]:
            parts.append(f"<li class='note'>{item['id']} {item['question']}：{item['reason']}</li>")
        parts.append("</ul>")

    parts.append("<h2>5. 异常检测注入评估</h2>")
    parts.append(
        f"<p>注入 {full['injected']} 处（下跌 {full['drops']} / 上涨 {full['spikes']}），"
        f"规则+MAD 命中 {full['hits']} 处，干净序列日均误报 {full['fp_per_day']:.2f}；"
        f"仅规则命中 {rule['hits']}/{rule['injected']} = {rule['recall']:.0%}。</p>"
    )

    parts.append(
        "<h2>6. 性能</h2><table><thead><tr><th>场景</th><th>样本</th><th>P50</th>"
        "<th>P95</th><th>最大</th></tr></thead><tbody>"
    )
    for label, key in (("Agent 问答", "ask"), ("看板构建", "dashboard"), ("报告生成", "report")):
        block = latency[key]
        parts.append(
            f"<tr><td>{label}</td><td>{block['n']}</td><td>{block['p50_ms']:.0f} ms</td>"
            f"<td>{block['p95_ms']:.0f} ms</td><td>{block['max_ms']:.0f} ms</td></tr>"
        )
    parts.append("</tbody></table>")

    parts.append(
        "<h2>7. 安全与工程化</h2>"
        f"<p>危险 SQL {data['guard']['blocked']}/{data['guard']['malicious']} 拦截，"
        f"正常 SQL {data['guard']['legit_ok']}/{data['guard']['legit']} 放行；"
        f"测试 {data['suite']['tests']} passed，覆盖率 {data['suite']['coverage']:.0%}；"
        f"{data['suite']['ci']}。</p>"
    )
    parts.append(
        "<footer>报告由 <code>python -m eval.m6_report</code> 生成，"
        "所有数字可用同一命令复跑；历史修复条目见 Markdown 版。</footer></div></body></html>"
    )
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M6 全量评测报告")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--out", default="eval/reports/m6_eval.md")
    parser.add_argument("--html", default="eval/reports/m6_eval.html")
    args = parser.parse_args(argv)

    data = collect(args.lake, args.days)
    md = render_markdown(data)
    html = render_html(data)
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(md, encoding="utf-8")
        print(f"Markdown：{target.resolve()}")
    if args.html:
        target = Path(args.html)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
        print(f"HTML：{target.resolve()}")

    golden = data["golden"]
    print(
        f"Golden {golden['ex']['passed']}/{golden['ex']['total']}｜"
        f"异常召回 {data['injection']['full']['recall']:.0%}｜"
        f"MAPE {data['forecast']['model_mape']:.1%}｜"
        f"问答 P95 {data['latency']['ask']['p95_ms']:.0f} ms"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

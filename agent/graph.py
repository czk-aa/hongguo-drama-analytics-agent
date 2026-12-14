"""LangGraph 状态机：Router → Semantic / NL2SQL / RAG / 拒答 → Chart → Critic → Answer。

为什么用状态机而不是自由 Agent：分析问答的路径高度可枚举，状态机能保证
每一步可断言、失败可回退到指定节点、可离线回放。LLM 只在 NL2SQL 节点出现，
其余全是确定性代码——"同一问题两次两个数"的问题在架构层面被消掉。
"""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from agent import nl2sql, semantic
from agent.chart import ChartPlan, build_chart, validate_spec
from agent.critic import review
from agent.llm import LLM, get_llm
from agent.router import route as route_question
from agent.slots import Period, extract_slots
from agent.sqlguard import check as guard_sql
from agent.state import AgentState
from semantic.cli import _connect
from semantic.renderer import Metric, load_metrics

DIM_LABELS = {
    "dt": "日期",
    "drama_id": "剧集",
    "genre": "题材",
    "channel_id": "渠道",
    "city_tier": "城市层级",
    "device_type": "设备",
    "pay_type": "付费类型",
    "action_type": "动作类型",
    "campaign_id": "投放计划",
    "is_pay_node": "卡点集",
    "episode_no": "集序号",
}

REFUSAL_TEXT = (
    "这个问题当前版本不回答。已上线能力：42 个核心指标查询、口径问答、临时取数。"
    "预测与异常归因规划在 M4，我不会为了凑答案编一个数。"
)


def latest_date(con: Any, fallback: date | None = None) -> str:
    """取数据湖里最新分区日期；取不到就退化成系统日期。"""
    for table in ("ads_growth_daily", "ads_content_drama_daily"):
        try:
            row = con.execute(f"SELECT max(dt) FROM {table}").fetchone()
        except Exception:
            continue
        if row and row[0] is not None:
            value = row[0]
            return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]
    return (fallback or date.today()).isoformat()


def fmt_value(value: Any, unit: str) -> str:
    if value is None:
        return "—"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if unit == "ratio":
        return f"{v * 100:.2f}%"
    if unit == "cnt":
        return f"{v:,.0f}"
    if unit == "cny":
        return f"¥{v:,.2f}"
    if unit == "sec":
        return f"{v:.1f} 秒"
    if unit == "times":
        return f"{v:.2f} 次"
    if unit == "days":
        return f"{v:.1f} 天"
    return f"{v:,.4f}"


class AnalysisAgent:
    """问答入口：一次 ask = 一次状态机执行。"""

    def __init__(
        self,
        lake: str | Path = "data/lake",
        today: str | None = None,
        llm: LLM | None = None,
        max_rows: int = 5000,
        use_llm: bool = True,
    ) -> None:
        self.lake = Path(lake)
        self.metrics = load_metrics()
        self.con = _connect(self.lake)
        self.max_rows = max_rows
        self.today = today or latest_date(self.con)
        self.llm = llm if llm is not None else (get_llm() if use_llm else None)
        self.graph = self._build()

    # ---------------- 图构建 ----------------
    def _build(self) -> Any:
        builder = StateGraph(AgentState)
        builder.add_node("route", self._node_route)
        builder.add_node("semantic", self._node_semantic)
        builder.add_node("nl2sql", self._node_nl2sql)
        builder.add_node("rag", self._node_rag)
        builder.add_node("unsupported", self._node_unsupported)
        builder.add_node("chart", self._node_chart)
        builder.add_node("critic", self._node_critic)
        builder.add_node("answer", self._node_answer)

        builder.add_edge(START, "route")
        builder.add_conditional_edges(
            "route",
            lambda state: state.get("route", "unsupported"),
            {
                "metric": "semantic",
                "nl2sql": "nl2sql",
                "rag": "rag",
                "unsupported": "unsupported",
            },
        )
        for node in ("semantic", "nl2sql", "rag", "unsupported"):
            builder.add_edge(node, "chart")
        builder.add_edge("chart", "critic")
        builder.add_edge("critic", "answer")
        builder.add_edge("answer", END)
        return builder.compile()

    # ---------------- 节点 ----------------
    def _node_route(self, state: AgentState) -> dict[str, Any]:
        question = state["question"]
        decision = route_question(question, self.metrics)
        metric = decision.hits[0].metric if decision.hits else None
        slots = extract_slots(question, metric, date.fromisoformat(self.today))

        update: dict[str, Any] = {
            "route": decision.route,
            "route_reason": decision.reason,
            "slots": slots,
            "attempts": 0,
            "errors": [],
            "guard": {},
            "confidence": 0.2,
        }
        if metric is not None and decision.route in {"metric", "rag"}:
            update["metric_id"] = metric.metric_id
            update["metric_name"] = metric.name
            update["confidence"] = 0.9 if decision.ambiguity else 0.97
            if decision.ambiguity:
                others = "、".join(h.metric.name for h in decision.hits[1:4])
                update["errors"] = [
                    f"问题同时命中多个指标（{metric.name} / {others}），已按 {metric.name} 回答"
                ]
        return update

    def _node_semantic(self, state: AgentState) -> dict[str, Any]:
        metric = self.metrics[state["metric_id"]]
        slots = state["slots"]
        period = Period(str(slots["start"]), str(slots["end"]), str(slots["period_label"]))
        dims = list(slots["dimensions"])
        top_n = slots.get("top_n")
        if top_n and "drama_id" in metric.grain and "drama_id" not in dims:
            dims.append("drama_id")
        filters: dict[str, str] = dict(slots.get("filters") or {})
        per_day_mean = (
            metric.additivity == "non_additive" and metric.unit == "cnt" and period.days > 1
        )
        params = {"window_days": str(period.days)}

        ladder: list[tuple[list[str], dict[str, str], str]] = [(dims, filters, "")]
        if filters:
            ladder.append((dims, {}, "筛选条件导致查询失败，已去掉筛选重试"))
        if dims:
            ladder.append(([], {}, "维度下钻导致查询失败，已退回整体口径重试"))

        errors: list[str] = []
        for attempt, (try_dims, try_filters, note) in enumerate(ladder):
            sql = semantic.build_aggregate_sql(
                metric,
                period.start,
                period.end,
                tuple(try_dims),
                filters=try_filters or None,
                params=params,
                per_day_mean=per_day_mean,
                order_by_value=bool(top_n and try_dims),
                limit=top_n if top_n else None,
            )
            guard = guard_sql(
                sql,
                today=self.today,
                max_limit=self.max_rows,
                require_dt=True,
                forbid_select_star=True,
                inject_default_dt=False,
            )
            if not guard.ok:
                errors.extend(guard.errors)
                continue
            try:
                result = semantic.execute(self.con, guard.sql, self.max_rows)
            except Exception as exc:
                errors.append(f"执行失败 {type(exc).__name__}: {exc}")
                continue

            update: dict[str, Any] = {
                "sql": guard.sql,
                "columns": list(result.columns),
                "rows": list(result.rows),
                "row_count": result.row_count,
                "attempts": attempt + 1,
                "per_day_mean": per_day_mean,
                "guard": {"ok": guard.ok, "summary": guard.summary, "checks": list(guard.checks)},
            }
            if note:
                errors.append(note)
            if errors:
                update["errors"] = errors

            series = self._daily_series(metric, period, try_filters, params)
            if series is not None and not try_dims:
                update["series"] = series
            return update

        return {
            "rows": [],
            "columns": [],
            "row_count": 0,
            "attempts": len(ladder),
            "errors": ["指标取数失败，已尝试去掉筛选与维度重试。" + "；".join(errors[-2:])],
        }

    def _daily_series(
        self,
        metric: Metric,
        period: Period,
        filters: dict[str, str],
        params: dict[str, str],
    ) -> list[dict[str, Any]] | None:
        """按日序列，用于趋势图。失败不影响主结果。"""
        if period.days < 2:
            return None
        sql = semantic.build_aggregate_sql(
            metric, period.start, period.end, ("dt",), filters=filters or None, params=params
        )
        guard = guard_sql(sql, today=self.today, max_limit=self.max_rows, inject_default_dt=False)
        if not guard.ok:
            return None
        try:
            rows = list(semantic.execute(self.con, guard.sql, self.max_rows).rows)
        except Exception:
            return None
        rows.sort(key=lambda r: str(r.get("dt")))
        return rows

    def _node_nl2sql(self, state: AgentState) -> dict[str, Any]:
        slots = state["slots"]
        question = state["question"]
        if self.llm is None:
            return {
                "route": "unsupported",
                "confidence": 0.3,
                "errors": ["临时取数被跳过：当前环境未配置 LLM（DEEPSEEK_API_KEY）"],
                "answer": (
                    "这个问题需要临时取数，但当前环境没配置模型。为了不给出口径不明的数字，"
                    "我选择不回答。可以改成指标名提问，比如「最近7天各渠道的日活」。"
                ),
            }

        hits = nl2sql.retrieve_schema(question)
        sql = nl2sql.generate_sql(
            self.llm, question, hits, self.today, str(slots["start"]), str(slots["end"])
        )
        errors: list[str] = []
        for attempt in range(3):
            guard = guard_sql(
                sql,
                today=self.today,
                max_limit=self.max_rows,
                require_dt=True,
                forbid_select_star=True,
                inject_default_dt=True,
            )
            if guard.ok:
                try:
                    result = semantic.execute(self.con, guard.sql, self.max_rows)
                except Exception as exc:
                    error = f"执行失败 {type(exc).__name__}: {exc}"
                else:
                    update: dict[str, Any] = {
                        "sql": guard.sql,
                        "columns": list(result.columns),
                        "rows": list(result.rows),
                        "row_count": result.row_count,
                        "attempts": attempt + 1,
                        "guard": {
                            "ok": True,
                            "summary": guard.summary,
                            "checks": list(guard.checks),
                        },
                    }
                    if errors:
                        update["errors"] = errors
                    return update
            else:
                error = "；".join(guard.errors)
            errors.append(error)
            if attempt < 2:
                sql = nl2sql.repair_sql(self.llm, question, sql, error)

        return {
            "route": "unsupported",
            "confidence": 0.15,
            "sql": sql,
            "rows": [],
            "columns": [],
            "errors": errors,
            "answer": (
                "临时取数连续 3 次没通过校验或执行失败，我不给未经验证的数字。"
                f"最后一次错误：{errors[-1] if errors else '未知'}"
            ),
        }

    def _node_rag(self, state: AgentState) -> dict[str, Any]:
        metric = self.metrics.get(state.get("metric_id", ""))
        if metric is None:
            return {
                "confidence": 0.4,
                "answer": "指标字典里没有匹配到对应指标。可以换成指标名提问，例如「完播率的统计口径是什么」。",
            }
        params = metric.value_range
        text = "\n".join(
            [
                f"{metric.name}（`{metric.metric_id}`）",
                f"- 口径：{metric.definition}",
                f"- 公式：{metric.formula}",
                f"- 单位：{metric.unit}；可加性：{metric.additivity}",
                f"- 取数表：{metric.source_table}",
                f"- 可下钻维度：{'、'.join(metric.dimensions) or '无'}",
                f"- 同义词：{'、'.join(metric.synonyms)}",
                f"- 合理区间：{params[0]} ~ {params[1]}",
            ]
        )
        return {"confidence": 0.92, "answer": text}

    def _node_unsupported(self, state: AgentState) -> dict[str, Any]:
        if state.get("answer"):
            return {}
        return {"confidence": 0.2, "answer": REFUSAL_TEXT}

    def _node_chart(self, state: AgentState) -> dict[str, Any]:
        rows = state.get("series") or state.get("rows") or []
        if state.get("route") in {"rag"} or not rows:
            return {"chart": {"chart_type": "none", "spec": {}, "reason": "无需图表"}}

        metric = self.metrics.get(state.get("metric_id", ""))
        columns = list(rows[0].keys()) if rows else []
        plan = build_chart(
            list(rows),
            columns,
            metric_name=metric.name if metric else "",
            unit=metric.unit if metric else "",
            question=state["question"],
        )
        problems = validate_spec(plan)
        if problems:
            plan = ChartPlan("table", {}, "spec 校验失败，降级为表格：" + "；".join(problems))
        return {
            "chart": {
                "chart_type": plan.chart_type,
                "spec": plan.spec,
                "reason": plan.reason,
                "valid": not problems,
            }
        }

    def _node_critic(self, state: AgentState) -> dict[str, Any]:
        metric = self.metrics.get(state.get("metric_id", ""))
        slots = state.get("slots") or {}
        report = review(
            metric,
            list(state.get("rows") or []),
            period_days=int(slots.get("days", 1)),
            per_day_mean=bool(state.get("per_day_mean")),
            expect_rows=metric is not None,
        )
        return {"critic": report.to_dict()}

    def _node_answer(self, state: AgentState) -> dict[str, Any]:
        if state.get("answer") and state.get("route") in {"rag", "unsupported"}:
            return {"answer": state["answer"]}

        metric = self.metrics.get(state.get("metric_id", ""))
        if metric is None:
            return {"answer": self._compose_nl2sql(state)}

        return {"answer": self._compose_metric(state, metric)}

    # ---------------- 答案拼装 ----------------
    def _compose_metric(self, state: AgentState, metric: Metric) -> str:
        slots = state.get("slots") or {}
        rows = list(state.get("rows") or [])
        series = list(state.get("series") or [])
        dims = [c for c in (state.get("columns") or []) if c != "value"]
        per_day_mean = bool(state.get("per_day_mean"))

        lines = [
            f"【结论】{metric.name}｜"
            f"{slots.get('start')} ~ {slots.get('end')}（{slots.get('period_label')}，"
            f"{slots.get('days')} 天）"
        ]

        if not rows:
            lines.append("没有取到数据，建议放宽时间区间或去掉筛选条件。")
        elif dims:
            labels = "、".join(DIM_LABELS.get(d, d) for d in dims)
            ordered = sorted(rows, key=lambda r: (r.get("value") is None, -(r.get("value") or 0)))
            top = ordered[:3]
            body = "；".join(
                "，".join(f"{DIM_LABELS.get(d, d)}={r.get(d)}" for d in dims)
                + f" → {fmt_value(r.get('value'), metric.unit)}"
                for r in top
            )
            prefix = "（区间日均）" if per_day_mean else ""
            lines.append(f"按{labels}拆分（共 {len(rows)} 组），前 {len(top)} 名：{body}{prefix}")
        else:
            value = rows[0].get("value") if rows else None
            prefix = "区间日均" if per_day_mean else "区间值"
            lines.append(f"{prefix}：{fmt_value(value, metric.unit)}")

        trend = self._trend(series, metric.unit)
        if trend:
            lines.append(f"【趋势】{trend}")

        lines.append(f"【口径】{metric.definition}（{metric.formula}）")

        critic = state.get("critic") or {}
        issues = critic.get("issues") or []
        if issues:
            text = "；".join(f"[{i['level']}] {i['message']}" for i in issues)
            lines.append(f"【自检】{text}")
        else:
            lines.append("【自检】通过：数值在合理区间，样本量满足要求")

        for note in state.get("errors") or []:
            lines.append(f"【备注】{note}")
        return "\n".join(lines)

    def _trend(self, series: list[dict[str, Any]], unit: str) -> str:
        points = [r for r in series if isinstance(r.get("value"), int | float)]
        if len(points) < 2:
            return ""
        first, last = points[0], points[-1]
        head = (
            f"{first.get('dt')} 的 {fmt_value(first['value'], unit)} 到 "
            f"{last.get('dt')} 的 {fmt_value(last['value'], unit)}"
        )
        if first["value"]:
            change = (last["value"] - first["value"]) / abs(first["value"])
            return f"{head}，变化 {change:+.1%}"
        return head

    def _compose_nl2sql(self, state: AgentState) -> str:
        rows = list(state.get("rows") or [])
        columns = list(state.get("columns") or [])
        lines = [f"【结论】临时取数返回 {len(rows)} 行（字段：{'、'.join(columns) or '无'}）"]
        for row in rows[:3]:
            lines.append("  " + "，".join(f"{k}={v}" for k, v in row.items()))
        lines.append("【口径】临时取数结果未经过指标字典校验，数值请与指标口径交叉核对")
        if state.get("errors"):
            lines.append(f"【自检】{'；'.join(state['errors'])}")
        return "\n".join(lines)

    # ---------------- 对外 ----------------
    def init_state(self, question: str) -> AgentState:
        """构造起始状态。SSE 工作台需要它来调用 graph.stream。"""
        return {
            "question": question,
            "today": self.today,
            "trace_id": uuid.uuid4().hex[:12],
            "errors": [],
            "attempts": 0,
        }

    def ask(self, question: str) -> AgentState:
        return self.graph.invoke(self.init_state(question))

    def close(self) -> None:
        self.con.close()

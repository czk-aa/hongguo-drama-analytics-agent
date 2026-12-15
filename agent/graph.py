"""LangGraph 状态机：Router → Semantic / NL2SQL / RAG / 拒答 → Chart → Critic → Answer。

为什么用状态机而不是自由 Agent：分析问答的路径高度可枚举，状态机能保证
每一步可断言、失败可回退到指定节点、可离线回放。LLM 只在 NL2SQL 节点出现，
其余全是确定性代码——"同一问题两次两个数"的问题在架构层面被消掉。
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from agent import nl2sql, semantic
from agent.chart import SCHEMA, UNIT_FORMAT, ChartPlan, build_chart, validate_spec
from agent.critic import review
from agent.llm import LLM, get_llm
from agent.predict_tool import HitPredictor, PredictorNotReady
from agent.router import route as route_question
from agent.slots import Period, extract_slots, parse_horizon
from agent.sqlguard import check as guard_sql
from agent.state import AgentState
from anomaly.attribute import attribute as attribute_dimension
from anomaly.attribute import pick_dimension
from anomaly.detect import load_series
from anomaly.detect import scan as scan_anomalies
from forecast.model import forecast_series as run_forecast
from semantic.cli import _connect
from semantic.format import DIM_LABELS, fmt_value
from semantic.renderer import Metric, load_metrics

REFUSAL_TEXT = (
    "这个问题当前版本不回答。已上线能力：42 个核心指标查询、口径问答、临时取数、"
    "爆款预测、异常归因、7/14/30 天指标预测。超出这些范围的问题，我不会为了凑答案编一个数。"
)

FORECAST_HISTORY_DAYS = 90
FORECAST_HISTORY_TAIL = 14

DEFAULT_ANOMALY_METRICS = (
    "content_play_cnt",
    "content_finish_rate",
    "growth_dau",
    "growth_new_user_cnt",
    "mon_revenue",
    "mon_pay_rate",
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


class AnalysisAgent:
    """问答入口：一次 ask = 一次状态机执行。"""

    def __init__(
        self,
        lake: str | Path = "data/lake",
        today: str | None = None,
        llm: LLM | None = None,
        max_rows: int = 5000,
        use_llm: bool = True,
        predict_feature_days: int = 3,
        predict_label_days: int = 7,
    ) -> None:
        self.lake = Path(lake)
        self.metrics = load_metrics()
        self.con = _connect(self.lake)
        self.max_rows = max_rows
        self.today = today or latest_date(self.con)
        self.llm = llm if llm is not None else (get_llm() if use_llm else None)
        self.predict_feature_days = predict_feature_days
        self.predict_label_days = predict_label_days
        self._predictor: HitPredictor | None = None
        self.graph = self._build()

    # ---------------- 图构建 ----------------
    def _build(self) -> Any:
        builder = StateGraph(AgentState)
        builder.add_node("route", self._node_route)
        builder.add_node("semantic", self._node_semantic)
        builder.add_node("nl2sql", self._node_nl2sql)
        builder.add_node("rag", self._node_rag)
        builder.add_node("predict", self._node_predict)
        builder.add_node("anomaly", self._node_anomaly)
        builder.add_node("forecast", self._node_forecast)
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
                "predict": "predict",
                "anomaly": "anomaly",
                "forecast": "forecast",
                "unsupported": "unsupported",
            },
        )
        for node in ("semantic", "nl2sql", "rag", "predict", "anomaly", "forecast", "unsupported"):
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
        # 受限令牌只有渠道切片，全站级分析（预测/归因/临时取数）一律拒绝，避免越权推断
        if state.get("scope_filters") and decision.route in {
            "predict",
            "forecast",
            "anomaly",
            "nl2sql",
        }:
            update.update(
                {
                    "route": "unsupported",
                    "route_reason": "受限令牌不支持全站级分析",
                    "answer": (
                        "当前令牌限定了渠道范围：爆款预测、趋势预测、异常归因、临时取数都需要"
                        "全站数据，已拒绝。可以改用指标查询或口径问答。"
                    ),
                }
            )
            return update
        if metric is not None and decision.route in {"metric", "rag", "anomaly", "forecast"}:
            update["metric_id"] = metric.metric_id
            update["metric_name"] = metric.name
            update["confidence"] = 0.9 if decision.ambiguity else 0.97
            if decision.ambiguity:
                others = "、".join(h.metric.name for h in decision.hits[1:4])
                update["errors"] = [
                    f"问题同时命中多个指标（{metric.name} / {others}），已按 {metric.name} 回答"
                ]
        elif decision.route == "predict":
            update["confidence"] = 0.85
        return update

    def _node_semantic(self, state: AgentState) -> dict[str, Any]:
        metric = self.metrics[state["metric_id"]]
        slots = state["slots"]
        period = Period(str(slots["start"]), str(slots["end"]), str(slots["period_label"]))
        dims = list(slots["dimensions"])
        top_n = slots.get("top_n")
        if top_n and "drama_id" in metric.grain and "drama_id" not in dims:
            dims.append("drama_id")
        filters: dict[str, Any] = dict(slots.get("filters") or {})
        scope: dict[str, Any] = dict(state.get("scope_filters") or {})
        missing = [dim for dim in scope if dim not in metric.dimensions and dim not in metric.grain]
        if missing:
            return {
                "route": "unsupported",
                "confidence": 0.2,
                "answer": (
                    f"{metric.name} 的粒度为全站（不支持按{'、'.join(missing)}隔离），"
                    "受限令牌不返回该指标。"
                ),
                "errors": [f"row-level scope 不支持：{missing}"],
                "rows": [],
                "columns": [],
            }
        per_day_mean = (
            metric.additivity == "non_additive" and metric.unit == "cnt" and period.days > 1
        )
        params = {"window_days": str(period.days)}

        ladder: list[tuple[list[str], dict[str, Any], str]] = [(dims, filters, "")]
        if filters:
            ladder.append((dims, {}, "筛选条件导致查询失败，已去掉筛选重试"))
        if dims:
            ladder.append(([], {}, "维度下钻导致查询失败，已退回整体口径重试"))

        errors: list[str] = []
        for attempt, (try_dims, try_filters, note) in enumerate(ladder):
            # 行级隔离条件不参与降级：无论重试到哪一级，scope 都必须带上
            merged_filters = {**try_filters, **scope} if (try_filters or scope) else None
            sql = semantic.build_aggregate_sql(
                metric,
                period.start,
                period.end,
                tuple(try_dims),
                filters=merged_filters,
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
                "unit": metric.unit,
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

    def _node_predict(self, state: AgentState) -> dict[str, Any]:
        """爆款预测：训练一次模型，给区间内的新剧打分并排序。"""
        slots = state["slots"]
        start, end = str(slots["start"]), str(slots["end"])
        top_n = int(slots.get("top_n") or 5)

        if self._predictor is None:
            self._predictor = HitPredictor(
                self.lake,
                feature_days=self.predict_feature_days,
                label_days=self.predict_label_days,
                con=self.con,
            )
        try:
            rows, meta = self._predictor.predict(start, end, top_n=top_n)
            summary = self._predictor.summary()
        except PredictorNotReady as exc:
            return {
                "route": "predict",
                "confidence": 0.3,
                "rows": [],
                "columns": [],
                "prediction": {"available": False, "reason": str(exc)},
                "errors": [str(exc)],
                "answer": (
                    f"暂时给不出爆款预测：{exc}。\n"
                    "预测必须有可回测的样本支撑，我不会硬给一个没有依据的概率。"
                ),
            }
        except Exception as exc:  # 模型/数据异常也要让用户看到原因
            return {
                "route": "predict",
                "confidence": 0.2,
                "rows": [],
                "columns": [],
                "prediction": {"available": False, "reason": f"{type(exc).__name__}: {exc}"},
                "errors": [f"预测执行失败 {type(exc).__name__}: {exc}"],
                "answer": "预测执行失败，本次不输出概率。请稍后重试或检查数据分区是否完整。",
            }

        prediction = {
            "available": True,
            "candidates": meta.get("candidates", 0),
            "feature_days": self.predict_feature_days,
            "label_days": self.predict_label_days,
            "summary": summary,
        }
        if not rows:
            return {
                "route": "predict",
                "confidence": 0.5,
                "rows": [],
                "columns": [],
                "prediction": prediction,
                "answer": (
                    f"{start} ~ {end} 之间没有已完成 {self.predict_feature_days} 天观察的新剧，"
                    "无法打分。可以把区间往前放，或等新剧积累够 3 天数据。"
                ),
            }

        return {
            "route": "predict",
            "confidence": 0.9,
            "rows": rows,
            "columns": list(rows[0].keys()),
            "row_count": len(rows),
            "prediction": prediction,
        }

    def _node_anomaly(self, state: AgentState) -> dict[str, Any]:
        """异常检测 + 维度归因：只用确定性方法，不给因果结论。"""
        slots = state["slots"]
        end = str(slots["end"])
        window_start = str(slots["start"])
        # 检测需要历史，向前多取 30 天；只报告用户问的区间内的异常
        scan_start = (date.fromisoformat(end) - timedelta(days=29)).isoformat()
        metric_ids = (
            [state["metric_id"]] if state.get("metric_id") else list(DEFAULT_ANOMALY_METRICS)
        )

        try:
            found = scan_anomalies(self.con, self.metrics, metric_ids, scan_start, end, days=30)
        except Exception as exc:
            return {
                "route": "anomaly",
                "confidence": 0.2,
                "anomalies": [],
                "rows": [],
                "columns": [],
                "answer": f"异常检测执行失败（{type(exc).__name__}），本次不给结论。",
                "errors": [f"{type(exc).__name__}: {exc}"],
            }

        in_window = [item for item in found if window_start <= item.dt <= end]
        details: list[dict[str, Any]] = []
        for anomaly in in_window[:3]:
            metric = self.metrics[anomaly.metric_id]
            dim = pick_dimension(metric)
            attribution = None
            if dim:
                attribution = attribute_dimension(
                    self.con,
                    metric,
                    dim,
                    anomaly.dt,
                    anomaly.baseline_dt,
                    days=30,
                    top_n=3,
                )
            details.append(
                {
                    "anomaly": asdict(anomaly),
                    "unit": metric.unit,
                    "attribution": asdict(attribution) if attribution else None,
                }
            )

        return {
            "route": "anomaly",
            "confidence": 0.8 if details else 0.6,
            "anomalies": details,
            "rows": [],
            "columns": [],
        }

    def _node_forecast(self, state: AgentState) -> dict[str, Any]:
        """指标趋势预测：只用历史序列外推，不经过 LLM；门槛不满足就明确不预测。"""
        metric = self.metrics[state["metric_id"]]
        horizon = parse_horizon(state["question"])
        end = str(state["slots"]["end"])
        start = (date.fromisoformat(end) - timedelta(days=FORECAST_HISTORY_DAYS - 1)).isoformat()

        try:
            points = load_series(self.con, metric, start, end, FORECAST_HISTORY_DAYS)
            result = run_forecast(metric, points, horizon)
        except Exception as exc:
            return {
                "route": "forecast",
                "confidence": 0.2,
                "rows": [],
                "columns": [],
                "forecast": {"reason": f"{type(exc).__name__}: {exc}"},
                "answer": f"预测执行失败（{type(exc).__name__}），本次不给结论。",
                "errors": [f"{type(exc).__name__}: {exc}"],
            }

        payload = asdict(result)
        if not result.available:
            return {
                "route": "forecast",
                "confidence": 0.3,
                "rows": [],
                "columns": [],
                "forecast": payload,
                "answer": (
                    f"不预测：{result.reason}。预测只在样本充足（≥28 天、非零占比 >80%）时启用，"
                    "样本不够时给出数字就是编。"
                ),
                "errors": [result.reason],
            }

        rows = [asdict(point) for point in result.points]
        history = [
            {"dt": point.dt.isoformat(), "value": point.value, "kind": "实际"}
            for point in points[-FORECAST_HISTORY_TAIL:]
        ]
        projected = [
            {
                "dt": row["dt"],
                "value": row["value"],
                "lo80": row["lo80"],
                "hi80": row["hi80"],
                "kind": "预测",
            }
            for row in rows
        ]
        return {
            "route": "forecast",
            "confidence": 0.85,
            "rows": rows,
            "columns": list(rows[0].keys()),
            "series": history + projected,
            "forecast": payload,
        }

    def _node_unsupported(self, state: AgentState) -> dict[str, Any]:
        if state.get("answer"):
            return {}
        return {"confidence": 0.2, "answer": REFUSAL_TEXT}

    def _node_chart(self, state: AgentState) -> dict[str, Any]:
        rows = state.get("series") or state.get("rows") or []
        if state.get("route") in {"rag", "anomaly"} or not rows:
            return {"chart": {"chart_type": "none", "spec": {}, "reason": "无需图表"}}

        if state.get("route") == "forecast":
            forecast_plan = self._forecast_chart(state)
            if forecast_plan is None:
                return {"chart": {"chart_type": "none", "spec": {}, "reason": "无预测数据"}}
            plan = forecast_plan
        elif state.get("route") == "predict":
            # 预测结果只画概率条：剧名作类别轴，概率按百分比展示
            chart_rows = [
                {
                    "drama_name": row.get("drama_name") or str(row.get("drama_id")),
                    "value": row.get("probability"),
                }
                for row in rows
            ]
            plan = build_chart(
                chart_rows, ["drama_name", "value"], "爆款概率", "ratio", state["question"]
            )
        else:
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

    def _forecast_chart(self, state: AgentState) -> ChartPlan | None:
        """折线 + 80% 区间带：预测区间画成面积带，历史 14 天做上下文。"""
        rows = list(state.get("series") or [])
        metric = self.metrics.get(state.get("metric_id", ""))
        if not rows or metric is None:
            return None
        horizon = int((state.get("forecast") or {}).get("horizon", len(state.get("rows") or [])))
        fmt = UNIT_FORMAT.get(metric.unit, ",.2f")
        spec = {
            "$schema": SCHEMA,
            "title": f"{metric.name} · 未来 {horizon} 天预测（80% 区间）",
            "data": {"values": rows},
            "layer": [
                {
                    "transform": [{"filter": "datum.kind == '预测'"}],
                    "mark": {"type": "area", "opacity": 0.18, "color": "#5B8FF9"},
                    "encoding": {
                        "x": {"field": "dt", "type": "temporal"},
                        "y": {"field": "lo80", "type": "quantitative"},
                        "y2": {"field": "hi80"},
                    },
                },
                {
                    "mark": {"type": "line", "point": True, "tooltip": True},
                    "encoding": {
                        "x": {"field": "dt", "type": "temporal", "title": "日期"},
                        "y": {
                            "field": "value",
                            "type": "quantitative",
                            "title": metric.name,
                            "axis": {"format": fmt},
                        },
                    },
                },
            ],
        }
        return ChartPlan("line_band", spec, "预测：折线 + 80% 区间带（前 14 天实际值做上下文）")

    def _node_critic(self, state: AgentState) -> dict[str, Any]:
        if state.get("route") == "anomaly":
            # 归因结论由检测/拆解保证，不套指标数值自检
            return {"critic": review(None, []).to_dict()}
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
        if state.get("answer") and state.get("route") in {
            "rag",
            "unsupported",
            "predict",
            "anomaly",
            "forecast",
        }:
            return {"answer": state["answer"]}

        if state.get("route") == "predict":
            return {"answer": self._compose_prediction(state)}
        if state.get("route") == "anomaly":
            return {"answer": self._compose_anomaly(state)}
        if state.get("route") == "forecast":
            return {"answer": self._compose_forecast(state)}

        metric = self.metrics.get(state.get("metric_id", ""))
        if metric is None:
            return {"answer": self._compose_nl2sql(state)}

        return {"answer": self._compose_metric(state, metric)}

    # ---------------- 答案拼装 ----------------
    def _compose_anomaly(self, state: AgentState) -> str:
        slots = state.get("slots") or {}
        items = list(state.get("anomalies") or [])
        lines = [f"【结论】{slots.get('start')} ~ {slots.get('end')} 异常扫描：{len(items)} 条信号"]
        if not items:
            lines[0] = (
                f"【结论】{slots.get('start')} ~ {slots.get('end')} 未发现超过阈值的异常"
                "（日环比跌幅 >20% 或周内基线偏离 >3.5×MAD）"
            )
        for item in items[:2]:
            anomaly = item["anomaly"]
            unit = item["unit"]
            lines.append(
                f"- {anomaly['dt']} {anomaly['metric_name']} "
                f"{fmt_value(anomaly['value'], unit)}，{anomaly['change_pct']:+.1%}"
                f"（{anomaly['method']}）"
            )
            attribution = item.get("attribution")
            if not attribution or not attribution.get("rows"):
                continue
            share_rows = []
            for row in attribution["rows"][:3]:
                share = (
                    f"，贡献 {row['contribution']:.0%}" if row["contribution"] is not None else ""
                )
                share_rows.append(
                    f"{DIM_LABELS.get(attribution['dim'], attribution['dim'])}="
                    f"{row['dim_value']}（{fmt_value(row['delta'], unit)}{share}）"
                )
            lines.append(
                "  归因：" + "；".join(share_rows) + f"（对比 {attribution['baseline_dt']}）"
            )
        lines.append(
            "【口径】规则=日环比跌幅>20%；统计=同星期中位数基线偏离>3.5×MAD；归因基线取上周同日"
        )
        lines.append("【提示】贡献度是拆解不是因果，判断原因还需结合投放/运营动作核对")
        return "\n".join(lines)

    def _compose_forecast(self, state: AgentState) -> str:
        metric = self.metrics[state["metric_id"]]
        result = state.get("forecast") or {}
        rows = list(state.get("rows") or [])
        unit = metric.unit
        horizon = int(result.get("horizon", len(rows)))

        lines = [
            f"【结论】{metric.name}未来 {horizon} 天点预测"
            f"（历史窗口 {result.get('history_start')} ~ {result.get('history_end')}）："
        ]
        for row in rows[:7]:
            lines.append(
                f"  {row['dt']} {fmt_value(row['value'], unit)}"
                f"（80% 区间 {fmt_value(row['lo80'], unit)} ~ {fmt_value(row['hi80'], unit)}）"
            )
        if len(rows) > 7:
            lines.append(f"  其余 {len(rows) - 7} 天见结果表，含 95% 区间")

        if result.get("mape") is not None:
            lines.append(
                f"【模型】{result.get('model')}；滚动回测 {result.get('folds')} 折、"
                f"{result.get('backtest_horizon')} 天步长，MAPE {result['mape']:.1%}"
            )
        history_days = 0
        if result.get("history_start") and result.get("history_end"):
            history_days = (
                date.fromisoformat(result["history_end"])
                - date.fromisoformat(result["history_start"])
            ).days + 1
        lines.append(
            f"【口径】用 {history_days} 天日粒度序列拟合线性趋势与星期因子；"
            "区间取历史相对残差的 10/90（80%）与 2.5/97.5（95%）分位"
        )
        lines.append(
            "【提示】点预测只含趋势与周内节律，不含运营动作、新剧上线等外生事件，不要当承诺"
        )
        return "\n".join(lines)

    def _compose_prediction(self, state: AgentState) -> str:
        rows = list(state.get("rows") or [])
        pred = state.get("prediction") or {}
        summary = pred.get("summary") or {}
        slots = state.get("slots") or {}

        lines = [
            f"【结论】{slots.get('start')} ~ {slots.get('end')} 上线且已完成 "
            f"{pred.get('feature_days', self.predict_feature_days)} 天观察的新剧中，"
            "最可能成为爆款的是："
        ]
        for idx, row in enumerate(rows, 1):
            prob = float(row.get("probability") or 0.0)
            lines.append(
                f"  {idx}. {row.get('drama_name')}（{row.get('genre')}，上线 {row.get('first_dt')}）"
                f" 爆款概率 {prob:.1%}"
            )
        lines.append(
            f"【候选】区间内共 {pred.get('candidates', 0)} 部新剧可打分，按概率排序取前 {len(rows)} 部"
        )

        auc, ap = summary.get("auc"), summary.get("ap")
        precision, baseline = summary.get("precision_at_k"), summary.get("baseline_precision")
        if auc is not None and precision is not None and baseline is not None:
            lines.append(
                f"【模型】随机森林二分类：5 折 AUC {auc:.4f}、AP {ap:.4f}、"
                f"Top10% 命中率 {precision:.1%}（规则基线 {baseline:.1%}）"
            )

        cold = summary.get("cold_start") or {}
        if cold.get("available"):
            lines.append(
                f"【冷启动】存量剧训练、新上线剧测试：AUC {cold.get('auc', 0):.4f}、"
                f"命中率 {cold.get('precision_at_k', 0):.1%}"
                f"（测试 {cold.get('test_rows')} 部，样本小仅参考）"
            )
        elif cold.get("reason"):
            lines.append(f"【冷启动】不可用 —— {cold.get('reason')}")

        threshold = summary.get("threshold")
        if threshold is not None:
            lines.append(
                f"【口径】爆款定义为{summary.get('label_window', '后 7 天')}累计播放进入全站 Top10%"
                f"（播放量阈值 {threshold:,.0f}）；特征只用{summary.get('feature_window', '前 3 天')}数据，"
                "不含未来信息"
            )
        if summary.get("caveat"):
            lines.append(f"【提示】{summary['caveat']}")
        lines.append(
            f"【自检】训练样本 {summary.get('train_rows')} 部 / 正样本 "
            f"{summary.get('train_positives')} 个；预测是排序参考，不等于因果结论"
        )
        return "\n".join(lines)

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
    def init_state(self, question: str, row_filters: dict[str, Any] | None = None) -> AgentState:
        """构造起始状态。SSE 工作台需要它来调用 graph.stream。

        row_filters 是行级隔离条件（如渠道白名单），由接入层按令牌注入，
        不来自用户输入，后续所有查询都会强制带上。
        """
        return {
            "question": question,
            "today": self.today,
            "trace_id": uuid.uuid4().hex[:12],
            "errors": [],
            "attempts": 0,
            "scope_filters": dict(row_filters or {}),
        }

    def ask(self, question: str, row_filters: dict[str, Any] | None = None) -> AgentState:
        return self.graph.invoke(self.init_state(question, row_filters=row_filters))

    def close(self) -> None:
        self.con.close()

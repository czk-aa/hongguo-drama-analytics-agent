"""自动可视化：按结果形态选图表，产出 Vega-Lite spec。

不生成图片、只生成 spec 的理由：spec 可缓存、可测试、可被用户改，前端渲染失败
还能降级成表格。选型用规则引擎（覆盖 95% 的形态），LLM 只在规则兜不住时补位。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SCHEMA = "https://vega.github.io/schema/vega-lite/v5.json"
TIME_COLUMNS = {"dt", "cohort_date", "date", "day", "日期"}
KNOWN_TYPES = {
    "kpi",
    "line",
    "bar",
    "horizontal_bar",
    "grouped_bar",
    "heatmap",
    "donut",
    "funnel",
    "dual_axis",
    "table",
    "line_band",
}

UNIT_FORMAT = {
    "ratio": ".2%",
    "cnt": ",.0f",
    "cny": ",.2f",
    "sec": ".1f",
    "times": ".2f",
    "days": ".1f",
}

REQUIRED_ENCODING = {
    "line": ("x", "y"),
    "bar": ("x", "y"),
    "horizontal_bar": ("x", "y"),
    "grouped_bar": ("x", "xOffset", "y"),
    "heatmap": ("x", "y", "color"),
    "donut": ("theta", "color"),
    "funnel": ("x", "y"),
    "dual_axis": ("x",),
    "kpi": ("text",),
}


@dataclass(frozen=True)
class ChartPlan:
    chart_type: str
    spec: dict[str, Any]
    reason: str


def _fmt(unit: str) -> str:
    return UNIT_FORMAT.get(unit, ",.2f")


def _distinct(rows: list[dict[str, Any]], col: str) -> int:
    return len({row.get(col) for row in rows})


def _title_for(metric_name: str, dim: str | None, unit: str) -> str:
    suffix = {"ratio": "（%）"}.get(unit, "")
    base = metric_name or "指标值"
    return f"{base} · 按{dim}" + suffix if dim else f"{base}{suffix}"


def build_chart(
    rows: list[dict[str, Any]],
    columns: list[str] | tuple[str, ...],
    metric_name: str = "",
    unit: str = "",
    question: str = "",
) -> ChartPlan:
    """规则引擎：结果形态 -> 图表类型 -> spec。"""
    if not rows:
        return ChartPlan("table", {}, "查询无结果，前端降级为表格并提示放宽条件")
    cols = list(columns)
    if "value" not in cols:
        return ChartPlan("table", {}, "结果没有 value 列，按明细表展示")

    fmt = _fmt(unit)
    values = list(rows)
    time_col = next((c for c in cols if c in TIME_COLUMNS), None)
    dims = [c for c in cols if c != "value" and c != time_col]

    if time_col and _distinct(values, time_col) > 1:
        title = _title_for(metric_name, "日期", unit)
        spec = {
            "$schema": SCHEMA,
            "title": title,
            "data": {"values": values},
            "mark": {"type": "line", "point": True, "tooltip": True},
            "encoding": {
                "x": {"field": time_col, "type": "temporal", "title": "日期"},
                "y": {
                    "field": "value",
                    "type": "quantitative",
                    "title": metric_name or "指标值",
                    "axis": {"format": fmt},
                },
                "tooltip": [
                    {"field": time_col, "type": "temporal", "title": "日期"},
                    {"field": "value", "type": "quantitative", "format": fmt},
                ],
            },
        }
        return ChartPlan("line", spec, "单指标 + 时间维 -> 折线")

    if len(values) == 1 and not dims:
        spec = {
            "$schema": SCHEMA,
            "title": metric_name or "指标值",
            "data": {"values": values},
            "mark": {"type": "text", "fontSize": 48, "align": "center", "baseline": "middle"},
            "encoding": {
                "text": {"field": "value", "type": "quantitative", "format": fmt},
            },
        }
        return ChartPlan("kpi", spec, "单值结果 -> 指标卡")

    if len(dims) >= 2:
        first, second = dims[0], dims[1]
        if _distinct(values, second) <= 6:
            spec = {
                "$schema": SCHEMA,
                "title": _title_for(metric_name, first, unit),
                "data": {"values": values},
                "mark": {"type": "bar", "tooltip": True},
                "encoding": {
                    "x": {"field": first, "type": "nominal", "title": first},
                    "xOffset": {"field": second, "title": second},
                    "y": {
                        "field": "value",
                        "type": "quantitative",
                        "title": metric_name or "指标值",
                        "axis": {"format": fmt},
                    },
                    "color": {"field": second, "type": "nominal", "title": second},
                },
            }
            return ChartPlan(
                "grouped_bar", spec, f"两个维度 -> 分组柱状（按 {first} 分组、{second} 分色）"
            )
        spec = {
            "$schema": SCHEMA,
            "title": _title_for(metric_name, first, unit),
            "data": {"values": values},
            "mark": {"type": "rect", "tooltip": True},
            "encoding": {
                "x": {"field": first, "type": "nominal", "title": first},
                "y": {"field": second, "type": "nominal", "title": second},
                "color": {
                    "field": "value",
                    "type": "quantitative",
                    "title": metric_name or "指标值",
                },
            },
        }
        return ChartPlan("heatmap", spec, "两个高基数维度 -> 热力图")

    dim = dims[0] if dims else None
    if dim is None:  # 多行但没有维度列，按明细表输出更诚实
        return ChartPlan("table", {}, "结果含多行但无可用维度，按明细表展示")

    if ("占比" in question or "构成" in question or "结构" in question) and len(values) <= 6:
        spec = {
            "$schema": SCHEMA,
            "title": _title_for(metric_name, dim, unit),
            "data": {"values": values},
            "mark": {"type": "arc", "innerRadius": 60, "tooltip": True},
            "encoding": {
                "theta": {"field": "value", "type": "quantitative"},
                "color": {"field": dim, "type": "nominal", "title": dim},
                "tooltip": [
                    {"field": dim, "type": "nominal"},
                    {"field": "value", "type": "quantitative", "format": fmt},
                ],
            },
        }
        return ChartPlan("donut", spec, "占比结构且类别≤6 -> 环形图")

    horizontal = len(values) > 12 or any(len(str(r.get(dim, ""))) > 8 for r in values)
    sorted_rows = sorted(values, key=lambda r: (r.get("value") is None, -(r.get("value") or 0)))
    if horizontal:
        spec = {
            "$schema": SCHEMA,
            "title": _title_for(metric_name, dim, unit),
            "data": {"values": sorted_rows},
            "mark": {"type": "bar", "tooltip": True},
            "encoding": {
                "y": {"field": dim, "type": "nominal", "sort": "-x", "title": dim},
                "x": {
                    "field": "value",
                    "type": "quantitative",
                    "title": metric_name or "指标值",
                    "axis": {"format": fmt},
                },
            },
        }
        return ChartPlan(
            "horizontal_bar", spec, "单类别维且类别多/类名长 -> 横向条形（排序后更易读）"
        )

    spec = {
        "$schema": SCHEMA,
        "title": _title_for(metric_name, dim, unit),
        "data": {"values": sorted_rows},
        "mark": {"type": "bar", "tooltip": True},
        "encoding": {
            "x": {"field": dim, "type": "nominal", "title": dim, "sort": "-y"},
            "y": {
                "field": "value",
                "type": "quantitative",
                "title": metric_name or "指标值",
                "axis": {"format": fmt},
            },
            "tooltip": [
                {"field": dim, "type": "nominal"},
                {"field": "value", "type": "quantitative", "format": fmt},
            ],
        },
    }
    return ChartPlan("bar", spec, "单类别维 -> 柱状（按值降序）")


def validate_spec(plan: ChartPlan) -> list[str]:
    """最小但足够的结构校验：前端拿到非法 spec 才会白屏，这里提前挡住。"""
    if plan.chart_type not in KNOWN_TYPES:
        return [f"未知图表类型 {plan.chart_type}"]
    if plan.chart_type == "table":
        return []
    if plan.chart_type == "line_band":
        return _validate_layered(plan.spec)

    spec = plan.spec
    errors: list[str] = []
    if spec.get("$schema") != SCHEMA:
        errors.append("缺少 vega-lite v5 $schema")
    data = spec.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("values"), list):
        errors.append("data.values 必须是数组")
    if not spec.get("mark"):
        errors.append("缺少 mark")
    encoding = spec.get("encoding")
    if not isinstance(encoding, dict) or not encoding:
        errors.append("encoding 不能为空")
    else:
        for key in REQUIRED_ENCODING.get(plan.chart_type, ()):
            if key not in encoding:
                errors.append(f"{plan.chart_type} 缺少 {key} 编码")
            elif "field" not in encoding[key]:
                errors.append(f"encoding.{key} 缺 field")
    values = (data or {}).get("values") or []
    if values and isinstance(values[0], dict):
        fields = set(values[0])
        for key, enc in (encoding or {}).items():
            field = enc.get("field") if isinstance(enc, dict) else None
            if field and field not in fields and key != "xOffset":
                errors.append(f"encoding.{key}.field={field} 不在结果列中")
    return errors


def _validate_layered(spec: dict[str, Any]) -> list[str]:
    """分层（线 + 区间带）只校验必要结构：schema/data/layer 的 mark 与 x、y 编码。"""
    errors: list[str] = []
    if spec.get("$schema") != SCHEMA:
        errors.append("缺少 vega-lite v5 $schema")
    data = spec.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("values"), list):
        errors.append("data.values 必须是数组")
    layers = spec.get("layer")
    if not isinstance(layers, list) or not layers:
        errors.append("分层图缺少 layer")
        return errors
    for index, layer in enumerate(layers):
        if not isinstance(layer, dict):
            errors.append(f"layer[{index}] 必须是对象")
            continue
        if not layer.get("mark"):
            errors.append(f"layer[{index}] 缺少 mark")
        encoding = layer.get("encoding")
        if not isinstance(encoding, dict) or not {"x", "y"} <= set(encoding):
            errors.append(f"layer[{index}] 缺少 x/y 编码")
    return errors

"""报告渲染：一份数据两种产物（自包含 HTML / Markdown）。"""

from __future__ import annotations

from html import escape
from typing import Any

from report.svg import line_chart
from semantic.format import fmt_value

CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0; background: #f5f6f8; color: #1f2329;
  font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
  font-size: 14px; line-height: 1.7;
}
.page { max-width: 980px; margin: 0 auto; padding: 32px 20px 56px; }
header { border-bottom: 3px solid #d92b2b; padding-bottom: 14px; margin-bottom: 22px; }
h1 { font-size: 24px; margin: 0 0 8px; }
h2 { font-size: 17px; margin: 30px 0 12px; }
.meta { color: #86909c; font-size: 12px; }
.conclusions { background: #fff; border: 1px solid #e5e6eb; border-radius: 12px; padding: 8px 20px; }
.conclusions ol { margin: 8px 0; padding-left: 20px; }
.conclusions li { margin: 6px 0; }
.kind {
  display: inline-block; min-width: 44px; margin-right: 8px; padding: 0 8px;
  border-radius: 999px; background: #fdeaea; color: #d92b2b; font-size: 12px; text-align: center;
}
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.kpi { background: #fff; border: 1px solid #e5e6eb; border-radius: 12px; padding: 14px 16px; }
.kpi .label { color: #86909c; font-size: 12px; }
.kpi .value { font-size: 22px; font-weight: 600; margin: 4px 0; }
.kpi .sub { color: #86909c; font-size: 11px; }
.up { color: #1d9e6f; }
.down { color: #d92b2b; }
.chart { background: #fff; border: 1px solid #e5e6eb; border-radius: 12px; padding: 14px 16px; }
.chart + .chart { margin-top: 12px; }
.chart svg { width: 100%; height: auto; display: block; }
.alerts { background: #fff; border: 1px solid #e5e6eb; border-radius: 12px; padding: 6px 18px; }
.alerts ul { padding-left: 18px; }
.alerts li { margin: 6px 0; }
.note { color: #86909c; font-size: 12px; }
table { width: 100%; border-collapse: collapse; background: #fff; font-size: 12px; }
th, td { border-bottom: 1px solid #e5e6eb; padding: 8px 10px; text-align: right; }
th:first-child, td:first-child { text-align: left; }
th { color: #86909c; font-weight: 500; background: #fafbfc; }
.muted { color: #86909c; }
footer { margin-top: 34px; color: #86909c; font-size: 11px; border-top: 1px solid #e5e6eb; padding-top: 12px; }
"""


def _delta_class(value: float | None) -> str:
    if value is None:
        return ""
    return "up" if value > 0 else "down" if value < 0 else ""


def render_html(report: dict[str, Any]) -> str:
    meta = report["meta"]
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(meta['title'])}</title>",
        f"<style>{CSS}</style></head><body><div class='page'>",
        "<header>",
        f"<h1>{escape(meta['title'])}</h1>",
        f"<div class='meta'>区间 {escape(meta['start'])} ~ {escape(meta['end'])}（{meta['days']} 天）"
        f" ｜ 数据截止 {escape(meta['data_as_of'])} ｜ 生成于 {escape(meta['generated_at'])}"
        f" ｜ 指标字典 {meta['metric_count']} 个</div>",
        "</header>",
    ]

    parts.append("<h2>结论摘要</h2><div class='conclusions'><ol>")
    for item in report["conclusions"]:
        parts.append(
            f"<li><span class='kind'>{escape(item['kind'])}</span>{escape(item['text'])}</li>"
        )
    parts.append("</ol></div>")

    parts.append("<h2>核心指标</h2><div class='kpis'>")
    for kpi in report["kpis"]:
        direction = _delta_class(kpi.get("delta_pct"))
        parts.append(
            "<div class='kpi'>"
            f"<div class='label'>{escape(kpi['name'])}</div>"
            f"<div class='value'>{escape(kpi['display'])}</div>"
            f"<div class='sub'>上期 {escape(kpi['previous_display'])} · "
            f"<span class='{direction}'>{escape(kpi['delta_display'])}</span> · "
            f"{escape(kpi['mode_label'])}</div>"
            "</div>"
        )
    parts.append("</div>")

    parts.append("<h2>趋势</h2>")
    for chart in report["charts"]:
        parts.append("<div class='chart'>")
        parts.append(line_chart(chart["points"], title=chart["title"], unit=chart["unit"]))
        parts.append("</div>")

    alerts = report["alerts"]
    parts.append(f"<h2>异常告警（{alerts.get('count', 0)} 条）</h2><div class='alerts'>")
    if alerts.get("count"):
        parts.append("<ul>")
        for event in alerts["events"]:
            parts.append(
                f"<li>{escape(event['brief'])}"
                f"<div class='note'>判定：{escape('；'.join(event['methods']))}</div></li>"
            )
        parts.append("</ul>")
    else:
        parts.append(f"<p class='note'>{escape(alerts.get('note', '区间内未发现超阈值异常'))}</p>")
    parts.append("</div>")

    forecast = report["forecast"]
    parts.append("<h2>趋势预测</h2>")
    if forecast.get("available"):
        parts.append(
            "<p class='note'>模型："
            f"{escape(forecast.get('model', ''))}；历史窗口 {escape(forecast['history_start'])}"
            f" ~ {escape(forecast['history_end'])}；滚动回测 {forecast['folds']} 折，"
            f"MAPE {forecast['mape']:.1%}</p>"
            if forecast.get("mape") is not None
            else f"<p class='note'>模型：{escape(forecast.get('model', ''))}</p>"
        )
        parts.append(
            "<table><thead><tr><th>日期</th><th>点预测</th><th>80% 区间</th><th>95% 区间</th>"
            "</tr></thead><tbody>"
        )
        unit = forecast.get("unit", "cnt")
        for point in forecast["points"]:
            parts.append(
                f"<tr><td>{escape(point['dt'])}</td>"
                f"<td>{escape(fmt_value(point['value'], unit))}</td>"
                f"<td>{escape(fmt_value(point['lo80'], unit))} ~ "
                f"{escape(fmt_value(point['hi80'], unit))}</td>"
                f"<td>{escape(fmt_value(point['lo95'], unit))} ~ "
                f"{escape(fmt_value(point['hi95'], unit))}</td></tr>"
            )
        parts.append("</tbody></table>")
    else:
        parts.append(
            f"<p class='note'>本期未预测：{escape(forecast.get('reason', '样本不足'))}</p>"
        )

    for table in report["tables"]:
        parts.append(f"<h2>{escape(table['title'])}</h2>")
        unit_map = {column["key"]: column["unit"] for column in table["columns"]}
        parts.append("<table><thead><tr>")
        parts.append(f"<th>{escape(table['dim_label'])}</th>")
        for column in table["columns"]:
            parts.append(f"<th>{escape(column['label'])}</th>")
        parts.append("</tr></thead><tbody>")
        for row in table["rows"]:
            parts.append(f"<tr><td>{escape(str(row.get(table['dim'], '—')))}</td>")
            for column in table["columns"]:
                parts.append(
                    f"<td>{escape(fmt_value(row.get(column['key']), unit_map[column['key']]))}</td>"
                )
            parts.append("</tr>")
        parts.append("</tbody></table>")

    quality = report["quality"]
    parts.append("<h2>数据质量</h2>")
    if quality.get("available"):
        parts.append(
            f"<p>{quality['passed']}/{quality['total']} 条质量规则通过，"
            f"{len(quality['failed'])} 条失败。</p>"
        )
        if quality["failed"]:
            parts.append("<ul>")
            for row in quality["failed"]:
                parts.append(
                    f"<li class='note'>{escape(str(row['rule_id']))} · {escape(str(row['table']))}"
                    f" · {escape(str(row['desc']))}：观测值 {escape(str(row['observed']))}"
                    f"（应 {escape(str(row['bound']))}）</li>"
                )
            parts.append("</ul>")
    else:
        parts.append(f"<p class='note'>{escape(quality.get('reason', '未校验'))}</p>")

    parts.append(
        "<footer>数字与工作台 / 看板同源（同一语义层与取数函数）；报告由规则生成，"
        "结论句均带本期数值，不含人工改数。图表为内联 SVG，可整份打印或转 PDF。</footer>"
        "</div></body></html>"
    )
    return "\n".join(parts)


def render_markdown(report: dict[str, Any]) -> str:
    meta = report["meta"]
    lines = [
        f"# {meta['title']}",
        "",
        f"- 区间：{meta['start']} ~ {meta['end']}（{meta['days']} 天）",
        f"- 数据截止：{meta['data_as_of']}｜生成于 {meta['generated_at']}",
        f"- 指标字典：{meta['metric_count']} 个｜图表见 HTML 版",
        "",
        "## 结论摘要",
        "",
    ]
    for index, item in enumerate(report["conclusions"], 1):
        lines.append(f"{index}. **{item['kind']}**：{item['text']}")

    lines += [
        "",
        "## 核心指标",
        "",
        "| 指标 | 本期 | 上期 | 环比 | 口径 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for kpi in report["kpis"]:
        lines.append(
            f"| {kpi['name']} | {kpi['display']} | {kpi['previous_display']} | "
            f"{kpi['delta_display']} | {kpi['mode_label']} |"
        )

    alerts = report["alerts"]
    lines += ["", f"## 异常告警（{alerts.get('count', 0)} 条）", ""]
    if alerts.get("count"):
        for event in alerts["events"]:
            lines.append(f"- {event['brief']}（判定：{'；'.join(event['methods'])}）")
    else:
        lines.append(f"- {alerts.get('note', '区间内未发现超阈值异常')}")

    forecast = report["forecast"]
    lines += ["", "## 趋势预测", ""]
    if forecast.get("available"):
        if forecast.get("mape") is not None:
            lines.append(
                f"模型：{forecast.get('model', '')}；回测 {forecast['folds']} 折，"
                f"MAPE {forecast['mape']:.1%}"
            )
            lines.append("")
        lines += ["| 日期 | 点预测 | 80% 区间 | 95% 区间 |", "| --- | --- | --- | --- |"]
        unit = forecast.get("unit", "cnt")
        for point in forecast["points"]:
            lines.append(
                f"| {point['dt']} | {fmt_value(point['value'], unit)} | "
                f"{fmt_value(point['lo80'], unit)} ~ {fmt_value(point['hi80'], unit)} | "
                f"{fmt_value(point['lo95'], unit)} ~ {fmt_value(point['hi95'], unit)} |"
            )
    else:
        lines.append(f"- 本期未预测：{forecast.get('reason', '样本不足')}")

    for table in report["tables"]:
        lines += ["", f"## {table['title']}", ""]
        header = "| " + table["dim_label"] + " |"
        divider = "| --- |"
        for column in table["columns"]:
            header += f" {column['label']} |"
            divider += " --- |"
        lines += [header, divider]
        for row in table["rows"]:
            cells = [str(row.get(table["dim"], "—"))]
            for column in table["columns"]:
                cells.append(fmt_value(row.get(column["key"]), column["unit"]))
            lines.append("| " + " | ".join(cells) + " |")

    quality = report["quality"]
    lines += ["", "## 数据质量", ""]
    if quality.get("available"):
        lines.append(
            f"- {quality['passed']}/{quality['total']} 条规则通过，{len(quality['failed'])} 条失败"
        )
        for row in quality["failed"]:
            lines.append(
                f"- {row['rule_id']} · {row['table']} · {row['desc']}："
                f"观测值 {row['observed']}（应 {row['bound']}）"
            )
    else:
        lines.append(f"- {quality.get('reason', '未校验')}")
    lines += ["", "---", "数字与工作台 / 看板同源；结论句均带本期数值，不含人工改数。"]
    return "\n".join(lines)

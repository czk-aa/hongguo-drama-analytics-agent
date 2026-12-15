"""报告用 SVG 图表：手写折线/条形，不依赖浏览器或 Node。

为什么不复用 vega：vega 出图要浏览器运行时，报告是离线产物，服务端渲染成
SVG 才能"导出即所见"。图只有折线和条形两种形态，100 行代码可控且零依赖。
"""

from __future__ import annotations

from html import escape

from semantic.format import fmt_value

WIDTH = 680
HEIGHT = 240
LEFT = 64
RIGHT = 18
TOP = 32
BOTTOM = 34
ACCENT = "#d92b2b"


def _nice(value: float, unit: str) -> str:
    return fmt_value(value, unit)


def _title_text(title: str) -> str:
    return (
        f'<text x="{LEFT}" y="18" font-size="13" font-weight="600" fill="currentColor">'
        f"{escape(title)}</text>"
    )


def line_chart(points: list[dict], *, title: str, unit: str, show_title: bool = True) -> str:
    values = [float(row["value"]) for row in points if row.get("value") is not None]
    if len(values) < 2:
        return '<p class="muted">数据点不足，未生成图表</p>'

    low, high = min(values), max(values)
    span = (high - low) or max(abs(high), 1.0) * 0.1
    pad = span * 0.12
    low, high = low - pad, high + pad
    top = TOP if show_title else 16
    plot_w = WIDTH - LEFT - RIGHT
    plot_h = HEIGHT - top - BOTTOM
    count = len(values)

    coords = []
    for index, value in enumerate(values):
        x = LEFT + plot_w * index / (count - 1)
        y = top + plot_h * (1 - (value - low) / (high - low))
        coords.append((x, y))
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
    dots = "".join(
        f'<circle class="accent-fill" cx="{x:.1f}" cy="{y:.1f}" r="2.4" fill="{ACCENT}"/>'
        for x, y in coords
    )

    first_dt = str(points[0].get("dt", ""))[:10]
    last_dt = str(points[-1].get("dt", ""))[:10]
    last_value = values[-1]
    last_x, last_y = coords[-1]

    return (
        f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{escape(title)}">'
        f"{_title_text(title) if show_title else ''}"
        f'<line x1="{LEFT}" y1="{top + plot_h}" x2="{WIDTH - RIGHT}" y2="{top + plot_h}" '
        f'stroke="currentColor" opacity="0.12"/>'
        f'<text x="{LEFT - 8}" y="{top + 4}" font-size="11" fill="currentColor" '
        f'opacity="0.55" text-anchor="end">{escape(_nice(high, unit))}</text>'
        f'<text x="{LEFT - 8}" y="{top + plot_h}" font-size="11" fill="currentColor" '
        f'opacity="0.55" text-anchor="end">{escape(_nice(low, unit))}</text>'
        f'<polyline class="accent-stroke" points="{polyline}" fill="none" '
        f'stroke="{ACCENT}" stroke-width="2"/>'
        f"{dots}"
        f'<text class="accent-text" x="{last_x:.1f}" y="{last_y - 8:.1f}" font-size="11" '
        f'fill="{ACCENT}" text-anchor="end">{escape(_nice(last_value, unit))}</text>'
        f'<text x="{LEFT}" y="{HEIGHT - 10}" font-size="11" fill="currentColor" opacity="0.55">'
        f"{escape(first_dt)}</text>"
        f'<text x="{WIDTH - RIGHT}" y="{HEIGHT - 10}" font-size="11" fill="currentColor" '
        f'opacity="0.55" text-anchor="end">{escape(last_dt)}</text>'
        "</svg>"
    )


def bar_chart(rows: list[dict], *, title: str, label_key: str, unit: str) -> str:
    items = [
        (str(row.get(label_key, "")), float(row["value"]))
        for row in rows
        if row.get("value") is not None
    ][:8]
    if not items:
        return '<p class="muted">数据点不足，未生成图表</p>'

    high = max(value for _, value in items) or 1.0
    label_w = 120
    value_w = 86
    plot_w = WIDTH - label_w - value_w - 24
    bar_h = 20
    gap = 12
    height = TOP + len(items) * (bar_h + gap) + 8
    bars = []
    for index, (label, value) in enumerate(items):
        y = TOP + index * (bar_h + gap)
        width = max(plot_w * value / high, 2)
        bars.append(
            f'<rect class="accent-fill" x="{label_w}" y="{y}" width="{width:.1f}" height="{bar_h}" '
            f'rx="4" fill="{ACCENT}" opacity="0.85"/>'
            f'<text x="{label_w - 8}" y="{y + 14}" font-size="11" fill="currentColor" '
            f'text-anchor="end">{escape(label[:14])}</text>'
            f'<text x="{label_w + width + 6:.1f}" y="{y + 14}" font-size="11" '
            f'fill="currentColor" opacity="0.55">{escape(_nice(value, unit))}</text>'
        )
    return (
        f'<svg viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(title)}">'
        f'<text x="12" y="18" font-size="13" font-weight="600" fill="currentColor">'
        f"{escape(title)}</text>" + "".join(bars) + "</svg>"
    )

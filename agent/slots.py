"""中文槽位抽取：时间范围、维度、筛选条件、TopN。

为什么用规则而不是让 LLM 抽槽：分析问答里的时间和维度是封闭集合，规则方案
准确率接近 100%、零延迟、可回归测试；把 LLM 留不给确定性的 NL2SQL 才划算。

支持的时间表达：
    2026-01-01 到 2026-01-07 / 1月1日至7日 / 今天 / 昨天 / 前天
    近7天 / 最近两周 / 过去3天 / 本周 / 上周 / 本月 / 上个月
    未提及则默认最近 7 天（含 today）
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from semantic.renderer import Metric

CN_DIGITS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

# 维度口语表达 -> 维度列。只列 ADS 里真实存在的维度列，避免"猜出来的列"。
DIM_WORDS: dict[str, tuple[str, ...]] = {
    "channel_id": ("渠道", "来源", "channel"),
    "city_tier": ("城市层级", "城市", "线城市", "city"),
    "device_type": ("设备类型", "设备", "机型", "ios", "安卓", "android"),
    "genre": ("题材", "品类", "genre"),
    "pay_type": ("付费类型", "支付方式", "pay_type"),
    "action_type": ("动作类型", "运营动作", "action"),
    "campaign_id": ("投放计划", "计划", "campaign"),
    "is_pay_node": ("卡点集", "付费卡点集"),
    "drama_id": ("剧集", "剧目", "每部剧"),
}

# 筛选值里要排除的疑问词，否则"渠道是什么"会被抽成 channel_id = 什么
_FILTER_STOPWORDS = {"什么", "哪个", "哪些", "多少", "怎么", "如何", "几", "谁"}
_FILTER_RE = re.compile(
    r"(渠道|题材|城市层级|城市|设备类型|设备|付费类型|动作类型|投放计划)"
    r"\s*(?:=|:|：|为|是)\s*([A-Za-z0-9_\u4e00-\u9fa5-]{1,32})"
)
_LABEL_TO_DIM = {
    "渠道": "channel_id",
    "题材": "genre",
    "城市层级": "city_tier",
    "城市": "city_tier",
    "设备类型": "device_type",
    "设备": "device_type",
    "付费类型": "pay_type",
    "动作类型": "action_type",
    "投放计划": "campaign_id",
}
_SAFE_VALUE_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fa5-]{1,32}$")


@dataclass(frozen=True)
class Period:
    start: str
    end: str
    label: str

    @property
    def days(self) -> int:
        return (date.fromisoformat(self.end) - date.fromisoformat(self.start)).days + 1

    @property
    def is_single_day(self) -> bool:
        return self.days == 1


def cn_to_int(text: str) -> int:
    """把"七"/"十"/"二十一"这类中文数字转成 int；纯数字直接返回。"""
    if text.isdigit():
        return int(text)
    if "十" in text:
        head, _, tail = text.partition("十")
        tens = CN_DIGITS.get(head, 1) if head else 1
        ones = CN_DIGITS.get(tail, 0) if tail else 0
        return tens * 10 + ones
    if len(text) == 1 and text in CN_DIGITS:
        return CN_DIGITS[text]
    raise ValueError(f"无法识别的中文数字：{text}")


def _iso(d: date) -> str:
    return d.isoformat()


def _fmt(d: date) -> str:
    return f"{d.year}-{d.month:02d}-{d.day:02d}"


def _month_range(d: date) -> tuple[date, date]:
    first = d.replace(day=1)
    prev_end = first - timedelta(days=1)
    return prev_end.replace(day=1), prev_end


def parse_period(text: str, today: date) -> Period:
    """从问题里解析统计区间。解析不出就用最近 7 天，绝不返回空区间。"""
    t = text.strip()

    # 1) 完整日期区间：2026-01-01 到 2026-01-07
    m = re.search(r"(\d{4}-\d{1,2}-\d{1,2})\s*(?:到|至|~|—|--)\s*(\d{4}-\d{1,2}-\d{1,2})", t)
    if m:
        start, end = (date.fromisoformat(_pad_date(x)) for x in m.groups())
        return Period(_iso(start), _iso(end), "指定区间")

    # 2) 月日区间：1月1日到1月7日（年份取 today 的年份）
    m = re.search(r"(\d{1,2})月(\d{1,2})[日号]?\s*(?:到|至|~|—)\s*(\d{1,2})月(\d{1,2})[日号]?", t)
    if m:
        start = date(today.year, int(m.group(1)), int(m.group(2)))
        end = date(today.year, int(m.group(3)), int(m.group(4)))
        return Period(_iso(start), _iso(end), "指定区间")

    # 3) 单个完整日期 / 单个月日
    m = re.search(r"(\d{4}-\d{1,2}-\d{1,2})", t)
    if m:
        d = date.fromisoformat(_pad_date(m.group(1)))
        return Period(_iso(d), _iso(d), "指定日")
    m = re.search(r"(\d{1,2})月(\d{1,2})[日号]", t)
    if m:
        d = date(today.year, int(m.group(1)), int(m.group(2)))
        return Period(_iso(d), _iso(d), "指定日")

    # 4) 相对单日
    if "前天" in t:
        d = today - timedelta(days=2)
        return Period(_iso(d), _iso(d), "前天")
    if "昨天" in t or "昨日" in t:
        d = today - timedelta(days=1)
        return Period(_iso(d), _iso(d), "昨天")
    if "今天" in t or "今日" in t or "当天" in t:
        return Period(_iso(today), _iso(today), "今天")

    # 5) 近 N 天 / 最近 N 周
    m = re.search(
        r"(?:近|最近|过去)\s*([0-9]+|[一二两三四五六七八九十]+)\s*(天|日|周|星期|个月)", t
    )
    if m:
        n = cn_to_int(m.group(1))
        unit = m.group(2)
        days = n * {"天": 1, "日": 1, "周": 7, "星期": 7, "个月": 30}[unit]
        start = today - timedelta(days=days - 1)
        return Period(_iso(start), _iso(today), f"最近{days}天")
    if re.search(r"近一周|最近一周|近7天|最近7天|过去一周", t):
        start = today - timedelta(days=6)
        return Period(_iso(start), _iso(today), "最近7天")
    if re.search(r"近两周|最近两周|近14天|最近14天", t):
        start = today - timedelta(days=13)
        return Period(_iso(start), _iso(today), "最近14天")
    if re.search(r"近一个月|最近一个月|近30天|最近30天|过去30天", t):
        start = today - timedelta(days=29)
        return Period(_iso(start), _iso(today), "最近30天")

    # 6) 自然周 / 自然月（本周截至 today，上周取完整上周一至周日）
    if "上周" in t:
        last_monday = today - timedelta(days=today.weekday() + 7)
        return Period(_iso(last_monday), _iso(last_monday + timedelta(days=6)), "上周")
    if "本周" in t or "这周" in t:
        monday = today - timedelta(days=today.weekday())
        return Period(_iso(monday), _iso(today), "本周")
    if "上个月" in t or "上月" in t:
        start, end = _month_range(today)
        return Period(_iso(start), _iso(end), "上个月")
    if "本月" in t or "这个月" in t:
        return Period(_iso(today.replace(day=1)), _iso(today), "本月")

    # 7) 默认最近 7 天
    start = today - timedelta(days=6)
    return Period(_iso(start), _iso(today), "最近7天")


def _pad_date(text: str) -> str:
    """ "2026-1-7" -> "2026-01-07"，兼容不补零的写法。"""
    y, m, d = (int(x) for x in text.split("-"))
    return f"{y:04d}-{m:02d}-{d:02d}"


_HORIZON_RE = re.compile(
    r"(?:未来|接下来|后面|之后|今后|往后)\s*([0-9]+|[一二两三四五六七八九十]+)\s*(天|日|周|星期|个月)"
)


def parse_horizon(text: str, default: int = 7) -> int:
    """从"明天 / 下周 / 未来14天 / 下个月"解析预测步长；上限由预测模块把住。"""
    t = text.strip()
    if re.search(r"明天|明日", t):
        return 1
    m = _HORIZON_RE.search(t)
    if m:
        try:
            n = cn_to_int(m.group(1))
        except ValueError:
            return default
        return n * {"天": 1, "日": 1, "周": 7, "星期": 7, "个月": 30}[m.group(2)]
    if re.search(r"下周|下星期|下个星期", t):
        return 7
    if re.search(r"下个月|下月", t):
        return 30
    return default


def extract_dimensions(question: str, metric: Metric) -> tuple[str, ...]:
    """抽取用户明确提到的下钻维度，且只保留该指标声明过的维度。"""
    lower = question.lower()
    hits: list[str] = []
    for dim in metric.dimensions:
        for word in DIM_WORDS.get(dim, (dim,)):
            if word.lower() in lower:
                hits.append(dim)
                break
    return tuple(hits)


def extract_top_n(question: str) -> int | None:
    """抽取榜单类问题的 N：前10 / Top 10 / 最高的10部。"""
    m = re.search(r"(?:top|前)\s*([0-9]+)", question, re.IGNORECASE)
    if m:
        return int(m.group(1))
    m = re.search(r"最高的?\s*([0-9]+|[一二两三四五六七八九十]+)\s*(?:部|个|名|条|位)", question)
    if m:
        try:
            return cn_to_int(m.group(1))
        except ValueError:
            return None
    return None


def extract_filters(question: str, metric: Metric) -> dict[str, str]:
    """抽取"维度=值"形式的口径限定，比如"渠道=6 的播放量"。

    值必须通过字符白名单，避免把用户输入原样拼进 SQL。
    """
    filters: dict[str, str] = {}
    for label, value in _FILTER_RE.findall(question):
        if value in _FILTER_STOPWORDS or not _SAFE_VALUE_RE.match(value):
            continue
        dim = _LABEL_TO_DIM.get(label, label)
        if dim not in metric.dimensions:
            continue
        filters[dim] = value
    return filters


def extract_slots(question: str, metric: Metric | None, today: date) -> dict[str, object]:
    """一次性抽全槽位，存成普通 dict 以便塞进 LangGraph 状态。"""
    period = parse_period(question, today)
    dims = extract_dimensions(question, metric) if metric else ()
    filters = extract_filters(question, metric) if metric else {}
    # 已作为筛选条件的维度不再同时下钻，否则"渠道=3的播放量"会变成按渠道分组
    dims = tuple(d for d in dims if d not in filters)
    return {
        "start": period.start,
        "end": period.end,
        "period_label": period.label,
        "days": period.days,
        "dimensions": list(dims),
        "filters": filters,
        "top_n": extract_top_n(question),
    }

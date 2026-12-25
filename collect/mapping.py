"""把官网抓回来的原始 dict 映射成 ingest 契约字段。

两条产出线：
- ``ods_drama``   剧集维表：drama_id / drama_name / genre / episode_cnt /
                  online_date / producer / lead_actor
- ``ods_episode`` 分集维表：episode_id / drama_id / episode_no / duration_sec /
                  is_pay_node

**重要局限（不要试图绕过）**：官网 SSR 只公开前几集的 ``vid_list``（通常是 5 条），
既没有逐集时长，也没有付费节点标记。因此：

- ``ods_episode`` 只能按 ``episode_cnt`` 生成"集号"骨架，
  且只在拿到真实 ``vid_list`` 的那几集上填 ``is_pay_node``；
- ``duration_sec`` 一律留空，而不是编一个数出来。
  契约里这是可空字段，留空下游能识别"缺失"，填假值会污染完播率类指标。

宁可少字段，也不要让假数据流进指标。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

# 契约字段（顺序与 ingest/ods_contract.yaml 一致，CSV 表头必须匹配）
DRAMA_COLUMNS = (
    "drama_id",
    "drama_name",
    "genre",
    "episode_cnt",
    "online_date",
    "producer",
    "lead_actor",
)
EPISODE_COLUMNS = (
    "episode_id",
    "drama_id",
    "episode_no",
    "duration_sec",
    "is_pay_node",
)


@dataclass(frozen=True)
class RawSeries:
    """一部剧在列表页与详情页合并后的原始数据。"""

    series_id: str
    series_name: str
    tags: tuple[str, ...] = ()
    episode_cnt: int | None = None
    intro: str = ""
    cover: str = ""
    celebrities: tuple[dict[str, Any], ...] = ()
    lead_actor: str = ""
    first_visible_time: int | None = None
    record_number: str = ""
    rating: float | None = None
    vid_count: int = 0
    pay_type: int | None = None
    series_status: int | None = None


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def _to_int(value: Any) -> int | None:
    """转整数，**不经过 float**。

    剧集 ID 是 19 位数字（如 7716027118269778969），超过 float64 的
    2**53 精确范围；先 ``int(float(x))`` 会把末几位静默改掉，
    导致主键漂移、和真实 ID 对不上。字符串优先，纯数字串直接转。
    """
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        # 浮点入参说明上游已经丢了精度，只接受安全范围内的值
        return int(value) if abs(value) <= 2**53 else None
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        numeric = float(text)
    except ValueError:
        return None
    return int(numeric) if abs(numeric) <= 2**53 else None


CST = timezone(timedelta(hours=8))


def _series_timestamp_to_date(ts: Any) -> str:
    """Unix 秒 → ``YYYY-MM-DD``，按 UTC+8 取自然日（与站点展示口径一致）。

    时间戳缺失或明显越界（≤0 或早于 2010 年）时返回空串，
    避免把 0 或占位值写成 1970-01-01 污染上线时间分布。
    """
    seconds = _to_int(ts)
    if seconds is None or seconds <= 0:
        return ""
    try:
        moment = datetime.fromtimestamp(seconds, tz=CST)
    except (OverflowError, OSError, ValueError):
        return ""
    if moment.year < 2010:
        return ""
    return moment.date().isoformat()


def pick_genre(tags: Any) -> str:
    """题材取标签里的第一项（官网标签是从粗到细排列，首项即大类）。"""
    if not isinstance(tags, (list, tuple)):
        return ""
    for tag in tags:
        text = _clean_text(tag)
        if text:
            return text
    return ""


def pick_lead_actor(celebrities: Any) -> str:
    """主演取前两位，逗号分隔；官方标记 is_label 的条目不是演员，跳过。"""
    if not isinstance(celebrities, (list, tuple)):
        return ""
    names: list[str] = []
    for item in celebrities:
        if not isinstance(item, dict) or item.get("is_label"):
            continue
        name = _clean_text(item.get("nickname"))
        if name and name not in names:
            names.append(name)
        if len(names) == 2:
            break
    return ",".join(names)


def stable_episode_id(drama_id: int, episode_no: int) -> int:
    """由 (剧, 集) 派生的稳定整数 ID。

    官网不给集级主键，这里用哈希派生一个**确定性** ID：
    同样的剧集重跑得到同一个 ID，``ods_episode`` 的主键才不会每次导入都撞车。
    取 15 位，保证落在 int 安全范围内且与平台真实 ID 不冲突。
    """
    digest = hashlib.sha1(f"{drama_id}:{episode_no}".encode()).hexdigest()
    return int(digest[:15], 16)


def drama_row(raw: RawSeries) -> dict[str, str]:
    """生成 ``ods_drama`` 的一行（值统一为字符串，交给 contract 校验类型）。

    ``producer`` 官网不公开出品方，留空；**不要**用演员或平台名冒充，
    否则 DWD 层的出品方维度会直接错。
    """
    return {
        "drama_id": _clean_text(raw.series_id),
        "drama_name": _clean_text(raw.series_name),
        "genre": pick_genre(raw.tags),
        "episode_cnt": "" if raw.episode_cnt is None else str(raw.episode_cnt),
        "online_date": _series_timestamp_to_date(raw.first_visible_time),
        # 官网无出品方字段：留空比乱填安全
        "producer": "",
        "lead_actor": _clean_text(raw.lead_actor) or pick_lead_actor(list(raw.celebrities)),
    }


def episode_rows(raw: RawSeries, *, max_episodes: int | None = None) -> list[dict[str, str]]:
    """按总集数生成 ``ods_episode`` 骨架。

    - ``duration_sec`` 恒为空：官网不公开逐集时长；
    - ``is_pay_node`` 只在真实 ``vid_list`` 覆盖到的区间内给出 0，
      超出部分的付费节点未知，留空。
    """
    total = _to_int(raw.episode_cnt) or 0
    if total <= 0:
        return []
    if max_episodes is not None:
        total = min(total, max_episodes)

    drama_id = _to_int(raw.series_id)
    if drama_id is None:
        return []

    known = max(0, min(_to_int(raw.vid_count) or 0, total))
    rows: list[dict[str, str]] = []
    for episode_no in range(1, total + 1):
        rows.append(
            {
                "episode_id": str(stable_episode_id(drama_id, episode_no)),
                "drama_id": str(drama_id),
                "episode_no": str(episode_no),
                "duration_sec": "",
                # 前 known 集是公开可见的免费片段，计为 0；之后未知留空
                "is_pay_node": "0" if episode_no <= known else "",
            }
        )
    return rows

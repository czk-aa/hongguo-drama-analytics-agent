"""API 令牌与行级隔离。

设计取舍：
    1. 默认关闭（本机演示零配置）；设置 `API_KEYS` 环境变量后强制校验
    2. 角色只有三档：viewer 看看板/报告、analyst 加问答、admin 加运行指标
    3. 渠道范围是行级隔离：查询强制带 `channel_id IN (...)`，全站级分析直接拒绝，
       宁可少给能力，也不给"看似过滤、实则全站"的假隔离

    API_KEYS='{"tok-viewer":{"role":"viewer"},"tok-a":{"role":"analyst","channels":["1","3"]}}'
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

ROLES = ("viewer", "analyst", "admin")
ROLE_ORDER = {"viewer": 1, "analyst": 2, "admin": 3}


@dataclass(frozen=True)
class Principal:
    name: str
    role: str = "admin"
    channels: tuple[str, ...] = ()

    @property
    def scoped(self) -> bool:
        return bool(self.channels)

    def allows(self, need: str) -> bool:
        return ROLE_ORDER[self.role] >= ROLE_ORDER[need]

    def row_filters(self) -> dict[str, list[str]] | None:
        return {"channel_id": list(self.channels)} if self.channels else None


def load_principals(raw: str | None = None) -> dict[str, Principal]:
    """解析 API_KEYS；为空表示关闭鉴权。格式错误直接报错，避免"配错了却全开"。"""
    value = (raw if raw is not None else os.environ.get("API_KEYS", "")).strip()
    if not value:
        return {}
    try:
        doc = json.loads(value)
    except json.JSONDecodeError as exc:
        raise RuntimeError("API_KEYS 必须是合法 JSON") from exc
    if not isinstance(doc, dict) or not doc:
        raise RuntimeError("API_KEYS 必须是非空 JSON 对象：{token: {role, channels}}")

    principals: dict[str, Principal] = {}
    for token, spec in doc.items():
        if not isinstance(spec, dict):
            raise RuntimeError(f"令牌 {token[:4]}… 的配置必须是对象")
        role = str(spec.get("role", "viewer"))
        if role not in ROLES:
            raise RuntimeError(f"未知角色 {role}，可选：{'/'.join(ROLES)}")
        channels = tuple(str(item) for item in spec.get("channels") or ())
        principals[str(token)] = Principal(
            name=str(spec.get("name") or str(token)[:4]),
            role=role,
            channels=channels,
        )
    return principals

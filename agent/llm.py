"""LLM 接入层。

三条约束：
    1. 业务代码只依赖 `LLM` 协议（一个 complete 方法），换模型不改调用方
    2. DeepSeek 走 OpenAI 兼容接口，密钥只从环境变量读，不落代码
    3. 测试与离线评测一律注入 FakeLLM —— LLM 参与的路径不得依赖网络

为什么把 LLM 收得这么窄：M3 只有 NL2SQL 一个节点需要模型，其余节点全是确定性
代码。模型调用面越小，"同一问题两次两个数"的风险面就越小。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Protocol


class LLM(Protocol):
    def complete(self, prompt: str, system: str | None = None) -> str:
        """返回模型文本。实现方负责超时与重试策略。"""


@dataclass
class FakeLLM:
    """测试桩：按顺序吐出预置回复，并记录每次调用的 prompt。"""

    replies: list[str] = field(default_factory=list)
    default: str = "SELECT 1 AS value"
    calls: list[dict[str, str | None]] = field(default_factory=list)

    def complete(self, prompt: str, system: str | None = None) -> str:
        self.calls.append({"prompt": prompt, "system": system})
        if self.replies:
            return self.replies.pop(0)
        return self.default


@dataclass
class DeepSeekLLM:
    """DeepSeek Chat 实现（OpenAI 兼容接口）。"""

    model: str = "deepseek-chat"
    api_key: str | None = None
    base_url: str | None = None
    timeout: float = 30.0
    temperature: float = 0.0
    max_tokens: int = 1024

    def __post_init__(self) -> None:
        self.api_key = self.api_key or os.environ.get("DEEPSEEK_API_KEY")
        self.base_url = self.base_url or os.environ.get(
            "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
        )
        if not self.api_key:
            raise RuntimeError("缺少 DEEPSEEK_API_KEY，无法初始化 DeepSeekLLM")

    def complete(self, prompt: str, system: str | None = None) -> str:
        from openai import OpenAI

        client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        resp = client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
        return (resp.choices[0].message.content or "").strip()


def get_llm() -> LLM | None:
    """有密钥就返回 DeepSeek，没有则返回 None（调用方据此走确定性降级路径）。"""
    if not os.environ.get("DEEPSEEK_API_KEY"):
        return None
    try:
        return DeepSeekLLM()
    except RuntimeError:
        return None

"""LLM 接入层。

三条约束：
    1. 业务代码只依赖 `LLM` 协议（一个 complete 方法），换模型不改调用方
    2. 密钥只从环境变量或项目根目录 .env 读，不落代码、不进 git
    3. 测试与离线评测一律注入 FakeLLM —— LLM 参与的路径不得依赖网络

为什么把 LLM 收得这么窄：M3 只有 NL2SQL 一个节点需要模型，其余节点全是确定性
代码。模型调用面越小，"同一问题两次两个数"的风险面就越小。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env_file(path: Path | None = None) -> dict[str, str]:
    """把 .env 读进 os.environ，已存在的环境变量优先，绝不覆盖。

    不引第三方 dotenv：这里只需要 KEY=VALUE 与 # 注释两种语法，十几行就够，
    而且行为完全可测。`.env` 已在 .gitignore 中，密钥不会进仓库。
    """
    target = path or ENV_FILE
    loaded: dict[str, str] = {}
    if not target.exists():
        return loaded
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key or key in os.environ:
            continue
        os.environ[key] = value
        loaded[key] = value
    return loaded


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
    # 最近一次调用的 token 用量，供监控层读取；不参与构造
    last_usage: dict[str, Any] | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        load_env_file()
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
        usage = getattr(resp, "usage", None)
        self.last_usage = usage.model_dump() if usage is not None else None
        return (resp.choices[0].message.content or "").strip()


def get_llm() -> LLM | None:
    """有密钥就返回 DeepSeek，没有则返回 None（调用方据此走确定性降级路径）。"""
    load_env_file()
    if not os.environ.get("DEEPSEEK_API_KEY"):
        return None
    try:
        return DeepSeekLLM()
    except RuntimeError:
        return None

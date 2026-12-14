"""进程内监控指标：接口耗时、Agent 阶段耗时、LLM 调用与 token。

不引 Prometheus：单人演示环境没有抓取端，内存指标 + `/api/metrics` 足够；
指标按"请求 / 问答 / 阶段 / 模型"四组暴露，字段名稳定，方便以后换成 exporter。
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Any, Protocol


class LLMLike(Protocol):
    def complete(self, prompt: str, system: str | None = None) -> str: ...


def _percentile(values: list[float], ratio: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(round((len(ordered) - 1) * ratio), len(ordered) - 1)
    return ordered[index]


class MetricsRegistry:
    def __init__(self, max_samples: int = 500) -> None:
        self.started = time.perf_counter()
        self._lock = threading.Lock()
        self._counters: dict[str, float] = defaultdict(float)
        self._timings: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=max_samples))

    def inc(self, name: str, value: float = 1) -> None:
        with self._lock:
            self._counters[name] += value

    def observe(self, name: str, seconds: float) -> None:
        with self._lock:
            self._timings[name].append(float(seconds))

    def _timing_block(self, name: str) -> dict[str, Any]:
        values = list(self._timings.get(name, ()))
        if not values:
            return {"count": 0, "p50_ms": None, "p95_ms": None, "max_ms": None}
        return {
            "count": len(values),
            "p50_ms": round((_percentile(values, 0.50) or 0) * 1000, 1),
            "p95_ms": round((_percentile(values, 0.95) or 0) * 1000, 1),
            "max_ms": round(max(values) * 1000, 1),
        }

    @staticmethod
    def _prefix(counters: dict[str, float], prefix: str) -> dict[str, float]:
        return {
            key[len(prefix) :]: round(value, 2)
            for key, value in counters.items()
            if key.startswith(prefix) and len(key) > len(prefix)
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = dict(self._counters)
            stage_names = [
                key[len("stage.") :] for key in self._timings if key.startswith("stage.")
            ]
            timings = {name: self._timing_block(f"stage.{name}") for name in sorted(stage_names)}
            ask_latency = self._timing_block("ask.latency")
            llm_latency = self._timing_block("llm.latency")
        return {
            "uptime_seconds": round(time.perf_counter() - self.started, 1),
            "requests": {
                "total": int(counters.get("requests", 0)),
                "errors": int(counters.get("requests.errors", 0)),
                "by_endpoint": self._prefix(counters, "requests.endpoint."),
                "latency": self._timing_block("requests.latency"),
            },
            "ask": {
                "total": int(counters.get("ask.total", 0)),
                "errors": int(counters.get("ask.errors", 0)),
                "by_route": self._prefix(counters, "ask.route."),
                "latency": ask_latency,
            },
            "stages": timings,
            "llm": {
                "calls": int(counters.get("llm.calls", 0)),
                "errors": int(counters.get("llm.errors", 0)),
                "tokens": int(counters.get("llm.tokens", 0)),
                "latency": llm_latency,
            },
        }


class MeteredLLM:
    """给任意 LLM 包一层计量：耗时、错误、token（实现方若暴露 usage）。"""

    def __init__(self, inner: LLMLike, registry: MetricsRegistry) -> None:
        self.inner = inner
        self.registry = registry

    def complete(self, prompt: str, system: str | None = None) -> str:
        started = time.perf_counter()
        try:
            text = self.inner.complete(prompt, system=system)
        except Exception:
            self.registry.inc("llm.errors")
            raise
        finally:
            self.registry.observe("llm.latency", time.perf_counter() - started)
        self.registry.inc("llm.calls")
        usage = getattr(self.inner, "last_usage", None) or {}
        tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
        if tokens:
            self.registry.inc("llm.tokens", float(tokens))
        return text

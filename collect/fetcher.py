"""官网抓取层：请求、节流、``_ROUTER_DATA`` 解析。

官网是 Next.js SSR，页面数据内联在 ``<script>_ROUTER_DATA = {...}</script>`` 里。
这里用括号配平的方式切 JSON（正则会在字符串里的花括号上翻车），
所以解析器对字段变化是"失败可读"的，而不是静默截断。
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field

import requests

DEFAULT_BASE_URL = "https://hongguoduanju.com"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
ROUTER_KEY = "_ROUTER_DATA = "


class CrawlError(RuntimeError):
    """抓取失败：网络错误、非 200、或页面缺少预期数据结构。"""


def parse_router_data(html: str, key: str = ROUTER_KEY) -> dict:
    """从 HTML 里切出 ``_ROUTER_DATA`` 的 JSON。

    用括号配平而非正则：JSON 字符串里会出现成对的引号和花括号，
    正则在第一个 ``}`` 或引号处断掉，得到的往往是残缺数据。
    """
    start = html.find(key)
    if start < 0:
        raise CrawlError(f"页面里找不到 {key.strip()}，站点结构可能已变化")
    start += len(key)

    depth = 0
    in_string = False
    escaped = False
    for pos in range(start, len(html)):
        char = html[pos]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html[start : pos + 1])
                except json.JSONDecodeError as exc:  # pragma: no cover - 防御性
                    raise CrawlError(f"_ROUTER_DATA 不是合法 JSON：{exc}") from exc
    raise CrawlError("_ROUTER_DATA 没有闭合，页面可能被截断")


@dataclass
class FetchStats:
    requests: int = 0
    retries: int = 0
    pages: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"requests": self.requests, "retries": self.retries, "pages": len(self.pages)}


class RouterClient:
    """对官网发 GET 并解析 ``_ROUTER_DATA``，带重试与礼貌间隔。"""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        delay: float = 0.8,
        jitter: float = 0.4,
        timeout: float = 15.0,
        retries: int = 2,
        user_agent: str = DEFAULT_UA,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.delay = max(0.0, delay)
        self.jitter = max(0.0, jitter)
        self.timeout = timeout
        self.retries = retries
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
        )
        self.stats = FetchStats()

    def _sleep(self) -> None:
        if self.delay or self.jitter:
            time.sleep(self.delay + random.uniform(0, self.jitter))

    def get_html(self, path: str, params: dict | None = None) -> str:
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            if attempt:
                self.stats.retries += 1
                time.sleep(min(8.0, 1.5 * (2 ** (attempt - 1))) + random.uniform(0, 0.5))
            self._sleep()
            self.stats.requests += 1
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = exc
                continue
            if resp.status_code == 200:
                self.stats.pages.append(resp.url)
                return resp.text
            # 404/403 重试没有意义，直接失败，避免把站点错误当成数据
            if resp.status_code in {403, 404, 410}:
                raise CrawlError(f"{resp.url} 返回 {resp.status_code}")
            last_error = CrawlError(f"{resp.url} 返回 {resp.status_code}")
        raise CrawlError(f"{url} 连续 {self.retries + 1} 次抓取失败：{last_error}")

    def get_router_data(self, path: str, params: dict | None = None) -> dict:
        return parse_router_data(self.get_html(path, params))

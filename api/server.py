"""M3 对话工作台：FastAPI 后端 + 单页前端。

接口刻意只有三个：
    GET  /            单页工作台
    GET  /api/health  数据截止日与模型可用性（前端据此提示降级）
    POST /api/ask     SSE 流式问答：route -> semantic/nl2sql -> chart -> critic -> answer

流式不是"把最终答案分片打字"，而是按 LangGraph 节点真流：路由先出来，取数出来了
再出图，自检结论最后附上。这样用户等待时看到的是分析过程，而不是一个转圈。
"""

from __future__ import annotations

import asyncio
import gzip
import json
import re
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent.graph import AnalysisAgent
from agent.llm import LLM
from api.auth import Principal, load_principals
from api.metrics import MeteredLLM, MetricsRegistry
from dashboards.service import build_dashboard, list_dashboards
from report.builder import build_report
from report.render import render_html, render_markdown

STATIC_DIR = Path(__file__).resolve().parent / "static"
# 页面是纯静态但迭代频繁：必须让浏览器每次回源校验，
# 否则会出现"后端已更新、前端还是旧 JS"的空白页
NO_CACHE = {"Cache-Control": "no-cache, must-revalidate"}

# done 事件只暴露前端真正要用的字段，避免把内部状态（连接、列元信息）漏出去
PUBLIC_KEYS = (
    "question",
    "trace_id",
    "today",
    "route",
    "route_reason",
    "confidence",
    "metric_id",
    "metric_name",
    "answer",
    "sql",
    "columns",
    "row_count",
    "unit",
    "rows",
    "series",
    "prediction",
    "anomalies",
    "forecast",
    "chart",
    "critic",
    "errors",
    "slots",
    "per_day_mean",
)

# 每个节点推给前端的字段：语义节点不推 rows（done 里再给），图表节点只推类型不推 spec
STAGE_FIELDS: dict[str, tuple[str, ...]] = {
    "route": ("route", "route_reason", "confidence", "metric_id", "metric_name"),
    "semantic": ("metric_id", "metric_name", "sql", "row_count", "attempts", "guard"),
    "nl2sql": ("sql", "row_count", "attempts", "guard"),
    "rag": ("confidence",),
    "unsupported": ("confidence",),
    "predict": ("confidence",),
    "anomaly": ("confidence",),
    "forecast": ("confidence",),
    "chart": ("chart_type", "reason", "valid"),
    "critic": ("critic",),
    "answer": ("answer",),
}


class AskRequest(BaseModel):
    question: str


class LoginRequest(BaseModel):
    token: str


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _slim(node: str, update: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {"node": node}
    if node == "chart":
        chart = update.get("chart") or {}
        payload.update(
            {
                "chart_type": chart.get("chart_type"),
                "reason": chart.get("reason"),
                "valid": chart.get("valid"),
            }
        )
        return payload
    for key in STAGE_FIELDS.get(node, tuple(update.keys())):
        if key in update:
            payload[key] = update[key]
    return payload


def _public(state: dict[str, Any]) -> dict[str, Any]:
    return {key: state.get(key) for key in PUBLIC_KEYS}


def create_app(
    lake: str | Path = "data/lake",
    today: str | None = None,
    llm: LLM | None = None,
    use_llm: bool = True,
    api_keys: dict[str, Principal] | None = None,
    metrics: MetricsRegistry | None = None,
) -> FastAPI:
    """工厂函数：测试注入小型数据湖与 FakeLLM，生产直接起在 data/lake 上。

    api_keys 为 None 时读 `API_KEYS` 环境变量；都不配置则关闭鉴权（本机演示）。
    """
    agent = AnalysisAgent(lake=lake, today=today, llm=llm, use_llm=use_llm)
    principals = load_principals() if api_keys is None else api_keys
    meter = metrics or MetricsRegistry()
    if agent.llm is not None and not isinstance(agent.llm, MeteredLLM):
        agent.llm = MeteredLLM(agent.llm, meter)
    # DuckDB 连接不是线程安全的，这里用一把锁把并发请求串起来；
    # 单人演示足够，真要并发再换连接池
    lock = threading.Lock()

    app = FastAPI(title="红果短剧数据分析工作台", version="0.1.0")

    def _principal(request: Request, need: str = "viewer") -> Principal:
        if not principals:
            return Principal(name="local", role="admin")
        token = (
            request.headers.get("X-API-Key")
            or request.cookies.get("api_token")
            or request.query_params.get("token")
        )
        principal = principals.get(token or "")
        if principal is None:
            raise HTTPException(status_code=401, detail="缺少或无效的 API 令牌（X-API-Key）")
        if not principal.allows(need):
            raise HTTPException(
                status_code=403, detail=f"角色 {principal.role} 无权执行该操作（需要 {need}）"
            )
        return principal

    @app.middleware("http")
    async def observe(request: Request, call_next: Any) -> Any:
        started = time.perf_counter()
        response = await call_next(request)
        meter.inc("requests")
        meter.observe("requests.latency", time.perf_counter() - started)
        route = request.scope.get("route")
        path = getattr(route, "path", None) or request.url.path
        meter.inc(f"requests.endpoint.{path}")
        if response.status_code >= 400:
            meter.inc("requests.errors")
        token = request.query_params.get("token")
        if token and token in principals:
            response.set_cookie("api_token", token, httponly=True, samesite="lax")
        return response

    @app.get("/")
    def index(request: Request) -> RedirectResponse:
        """根路径进入新版 React 工作台，保留 ?q= 深链。"""
        query = request.url.query
        target = "/app/" + (f"?{query}" if query else "")
        return RedirectResponse(url=target, status_code=307)

    @app.get("/dashboards")
    def dashboards_page() -> RedirectResponse:
        return RedirectResponse(url="/app/dashboards", status_code=307)

    @app.get("/prediction")
    def prediction_shortcut() -> RedirectResponse:
        """直达新剧预测榜的短链，方便从工作台/分享链接一键进入。"""
        return RedirectResponse(url="/app/dashboards#prediction", status_code=307)

    web_dir = STATIC_DIR / "web"
    if (web_dir / "assets").is_dir():
        app.mount("/app/assets", StaticFiles(directory=web_dir / "assets"), name="web-assets")

    @app.get("/app")
    def web_root() -> RedirectResponse:
        return RedirectResponse(url="/app/", status_code=307)

    @app.get("/app/{path:path}")
    def web_app(path: str) -> FileResponse:
        """新版单页应用：静态资源直出，其余路径回退到 index.html。"""
        root = web_dir.resolve()
        target = (root / path).resolve()
        if path and target.is_file() and (target == root or root in target.parents):
            return FileResponse(target, headers=NO_CACHE)
        index_file = root / "index.html"
        if not index_file.is_file():
            raise HTTPException(
                status_code=404,
                detail="新版前端未构建：请在 web/ 目录执行 npm install && npm run build",
            )
        return FileResponse(index_file, headers=NO_CACHE)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "today": agent.today,
            "llm": agent.llm is not None,
            "metric_count": len(agent.metrics),
            "auth": bool(principals),
        }

    def _session_of(principal: Principal) -> dict[str, Any]:
        return {
            "auth": True,
            "authenticated": True,
            "name": principal.name,
            "role": principal.role,
            "channels": list(principal.channels),
            "scoped": principal.scoped,
        }

    def _session_payload(request: Request) -> dict[str, Any]:
        if not principals:
            return {
                "auth": False,
                "authenticated": True,
                "name": "local",
                "role": "admin",
                "channels": [],
                "scoped": False,
            }
        token = request.headers.get("X-API-Key") or request.cookies.get("api_token")
        principal = principals.get(token or "")
        if principal is None:
            return {
                "auth": True,
                "authenticated": False,
                "name": None,
                "role": None,
                "channels": [],
                "scoped": False,
            }
        return _session_of(principal)

    @app.get("/api/auth/session")
    def auth_session(request: Request) -> Response:
        """登录页与路由守卫用：永远 200，用 authenticated 区分是否已登录。"""
        return JSONResponse(_session_payload(request), headers={"Cache-Control": "no-store"})

    @app.post("/api/auth/login")
    def auth_login(payload: LoginRequest) -> Response:
        if not principals:
            return JSONResponse(
                {
                    "auth": False,
                    "authenticated": True,
                    "name": "local",
                    "role": "admin",
                    "channels": [],
                    "scoped": False,
                },
                headers={"Cache-Control": "no-store"},
            )
        token = payload.token.strip()
        principal = principals.get(token)
        if principal is None:
            raise HTTPException(status_code=401, detail="令牌无效，请检查后重试")
        response = JSONResponse(_session_of(principal), headers={"Cache-Control": "no-store"})
        # 与 ?token= 同一枚 Cookie：后续请求由浏览器自动带上，前端不存令牌
        response.set_cookie(
            "api_token", token, httponly=True, samesite="lax", max_age=7 * 24 * 3600
        )
        return response

    @app.post("/api/auth/logout")
    def auth_logout() -> Response:
        response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        response.delete_cookie("api_token")
        return response

    @app.get("/api/metrics")
    def metrics_snapshot(request: Request) -> dict[str, Any]:
        _principal(request, "admin")
        return meter.snapshot()

    @app.get("/api/dashboards")
    def dashboards_index(request: Request) -> list[dict[str, Any]]:
        _principal(request)
        return list_dashboards()

    @app.get("/api/dashboard/{key}")
    def dashboard(key: str, request: Request, days: int = Query(7, ge=1, le=90)) -> dict[str, Any]:
        principal = _principal(request)
        end = date.fromisoformat(agent.today)
        start = end - timedelta(days=days - 1)
        try:
            with lock:
                return build_dashboard(
                    key,
                    start.isoformat(),
                    end.isoformat(),
                    agent.con,
                    agent.metrics,
                    lake=agent.lake,
                    filters=principal.row_filters(),
                )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/report")
    def report(
        request: Request,
        days: int = Query(7, ge=1, le=90),
        fmt: str = Query("html", alias="format", pattern="^(html|md|json)$"),
    ) -> Any:
        """一键生成运营复盘报告：html/md 直接下载，json 供二次加工。"""
        principal = _principal(request)
        if principal.scoped:
            raise HTTPException(
                status_code=403, detail="报告覆盖全站指标，受限渠道令牌不能导出（需 admin 令牌）"
            )
        end = date.fromisoformat(agent.today)
        start = end - timedelta(days=days - 1)
        try:
            with lock:
                payload = build_report(
                    agent.con,
                    agent.lake,
                    start.isoformat(),
                    end.isoformat(),
                    agent.metrics,
                )
        except Exception as exc:  # 报告失败要说明原因，不能 500 白屏
            raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc

        if fmt == "json":
            return payload
        content = render_html(payload) if fmt == "html" else render_markdown(payload)
        return Response(
            content=content,
            media_type="text/html; charset=utf-8"
            if fmt == "html"
            else "text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="hongguo-report-{end.isoformat()}-{days}d.{fmt}"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/ask")
    async def ask(payload: AskRequest, request: Request) -> StreamingResponse:
        principal = _principal(request, "analyst")
        question = payload.question.strip()
        if not question:
            raise HTTPException(status_code=400, detail="问题不能为空")
        if len(question) > 500:
            raise HTTPException(status_code=400, detail="问题过长，上限 500 字")

        async def stream():
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()

            def work() -> None:
                init = agent.init_state(question, row_filters=principal.row_filters())
                merged: dict[str, Any] = dict(init)
                try:
                    with lock:
                        for chunk in agent.graph.stream(init, stream_mode="updates"):
                            for node, update in chunk.items():
                                if not update:
                                    continue
                                merged.update(update)
                                loop.call_soon_threadsafe(
                                    queue.put_nowait, ("stage", _slim(node, update))
                                )
                except Exception as exc:  # 节点异常也要让前端看到原因，而不是断流
                    loop.call_soon_threadsafe(
                        queue.put_nowait,
                        ("error", {"message": f"{type(exc).__name__}: {exc}"}),
                    )
                    return
                loop.call_soon_threadsafe(queue.put_nowait, ("done", _public(merged)))

            threading.Thread(target=work, daemon=True).start()
            started = time.perf_counter()
            last = started
            while True:
                event, data = await queue.get()
                now = time.perf_counter()
                if event == "stage":
                    meter.observe(f"stage.{data.get('node', 'unknown')}", now - last)
                    last = now
                elif event == "done":
                    meter.inc("ask.total")
                    meter.inc(f"ask.route.{data.get('route') or 'unknown'}")
                    meter.observe("ask.latency", now - started)
                elif event == "error":
                    meter.inc("ask.errors")
                yield _sse(event, data)
                if event in {"done", "error"}:
                    break

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # 启动自检与后续运维脚本需要读到已就绪的 agent（数据截止、指标数）
    app.state.agent = agent
    return app


def _frontend_budget() -> tuple[int, int, int, int, int]:
    """前端体积：入口资源（index.html 直出）与全部 chunk 的原始/gzip 字节与个数。"""
    web_dir = STATIC_DIR / "web"
    index_file = web_dir / "index.html"
    if not index_file.is_file():
        return 0, 0, 0, 0, 0
    entry = sorted(set(re.findall(r"/app/assets/[\w.\-]+", index_file.read_text(encoding="utf-8"))))
    entry_paths = {web_dir / asset.removeprefix("/app/") for asset in entry}
    files = set(entry_paths)
    assets_dir = web_dir / "assets"
    if assets_dir.is_dir():
        files.update(path for path in assets_dir.iterdir() if path.is_file())

    def measure(paths: set[Path]) -> tuple[int, int]:
        raw = packed = 0
        for path in paths:
            if not path.is_file():
                continue
            data = path.read_bytes()
            raw += len(data)
            packed += len(gzip.compress(data, 6))
        return raw, packed

    entry_raw, entry_packed = measure(entry_paths)
    raw, packed = measure(files)
    return entry_raw, entry_packed, len(entry), raw, packed


def startup_banner(app: FastAPI, host: str, port: int, serving: bool = True) -> None:
    """启动自检：数据截止、指标/看板数量、首屏体积，一次打印方便截图留证。"""
    agent: AnalysisAgent | None = getattr(app.state, "agent", None)
    if agent is not None:
        print(
            f"数据截止 {agent.today} · 指标 {len(agent.metrics)} 个 · 看板 {len(list_dashboards())} 个"
        )
    entry_raw, entry_packed, count, raw, packed = _frontend_budget()
    if count:
        print(
            f"入口资源 {count} 个：{entry_raw / 1024:.0f}KB / gzip {entry_packed / 1024:.0f}KB"
            f" · 全部 chunk：{raw / 1024:.0f}KB / gzip {packed / 1024:.0f}KB"
        )
    print(f"工作台已启动：http://{host}:{port}" if serving else "自检通过，未启动服务")


def main(argv: list[str] | None = None) -> int:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="红果短剧数据分析工作台")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--today", default=None)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--selfcheck", action="store_true", help="只做启动自检并退出")
    args = parser.parse_args(argv)

    app = create_app(lake=args.lake, today=args.today, use_llm=not args.no_llm)
    startup_banner(app, args.host, args.port, serving=not args.selfcheck)
    if args.selfcheck:
        return 0
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

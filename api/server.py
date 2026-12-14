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
import json
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel

from agent.graph import AnalysisAgent
from agent.llm import LLM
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
) -> FastAPI:
    """工厂函数：测试注入小型数据湖与 FakeLLM，生产直接起在 data/lake 上。"""
    agent = AnalysisAgent(lake=lake, today=today, llm=llm, use_llm=use_llm)
    # DuckDB 连接不是线程安全的，这里用一把锁把并发请求串起来；
    # 单人演示足够，真要并发再换连接池
    lock = threading.Lock()

    app = FastAPI(title="红果短剧数据分析工作台", version="0.1.0")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers=NO_CACHE)

    @app.get("/dashboards")
    def dashboards_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "dashboards.html", headers=NO_CACHE)

    @app.get("/prediction")
    def prediction_shortcut() -> RedirectResponse:
        """直达新剧预测榜的短链，方便从工作台/分享链接一键进入。"""
        return RedirectResponse(url="/dashboards#prediction", status_code=307)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "today": agent.today,
            "llm": agent.llm is not None,
            "metric_count": len(agent.metrics),
        }

    @app.get("/api/dashboards")
    def dashboards_index() -> list[dict[str, Any]]:
        return list_dashboards()

    @app.get("/api/dashboard/{key}")
    def dashboard(key: str, days: int = Query(7, ge=1, le=90)) -> dict[str, Any]:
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
                )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/report")
    def report(
        days: int = Query(7, ge=1, le=90),
        fmt: str = Query("html", alias="format", pattern="^(html|md|json)$"),
    ) -> Any:
        """一键生成运营复盘报告：html/md 直接下载，json 供二次加工。"""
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
    async def ask(payload: AskRequest) -> StreamingResponse:
        question = payload.question.strip()
        if not question:
            raise HTTPException(status_code=400, detail="问题不能为空")
        if len(question) > 500:
            raise HTTPException(status_code=400, detail="问题过长，上限 500 字")

        async def stream():
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()

            def work() -> None:
                init = agent.init_state(question)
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
            while True:
                event, data = await queue.get()
                yield _sse(event, data)
                if event in {"done", "error"}:
                    break

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def main(argv: list[str] | None = None) -> int:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="红果短剧数据分析工作台")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--today", default=None)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-llm", action="store_true")
    args = parser.parse_args(argv)

    app = create_app(lake=args.lake, today=args.today, use_llm=not args.no_llm)
    print(f"工作台已启动：http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

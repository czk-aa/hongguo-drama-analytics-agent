"""每日数据管道：ODS → DWD/DWS/ADS → 质量门禁 → 指标对账 → 看板可用性自检。

为什么要有这个 DAG：
    看板读的是 ADS 的 Parquet 快照，不是业务库实时查询。
    没有每日跑批，页面上的"数据截止"就会一直停在最后一次手动 transform 那天。

设计取舍
    1. 每天只补增量：datagen 用 --end ds --keep --facts-only 生成，
       避免每天全量重造 30 天，也避免改写历史维表（见 gen_incremental 注释）。
    2. 门禁与对账是两道独立的关：
         门禁查"明细层有没有脏数据"（空值、重复、越界）；
         对账查"同一个指标在 DWD→DWS→ADS 逐日重算后是否还对得上"。
       只做前者会漏掉"数据干净但加工写错了"的情况，所以两道都必须过。
    3. 最后一步必须自检：只有 ADS 日期不滞后且看板接口能返回全部看板，才算这条链真的通了。
       否则 transform 成功、看板却因为文件没刷新而报错，属于"静默失败"。

注意：本 DAG 用的是仿真数据源（datagen）。要接真实数据，
把 `gen_incremental` 换成 ingest.cli load-dir 指向真实导出目录即可，其余任务不用改。
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator

PROJECT_DIR = os.environ.get("HONGGUO_PROJECT_DIR", "/opt/hongguo")
LAKE = os.environ.get("HONGGUO_LAKE", "data/lake")
PYTHON = os.environ.get("HONGGUO_PYTHON", "python")

# 入口自检地址：容器内访问宿主机上的 api.server
SELFCHECK_URL = os.environ.get("HONGGUO_SELFCHECK_URL", "http://127.0.0.1:8000")

default_args = {
    "owner": "data-platform",
    "depends_on_past": False,
    "email_on_failure": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "execution_timeout": timedelta(hours=2),
}


def check_platform_ready() -> None:
    """链路终点自检：ADS 最新日期不能滞后，且看板接口能返回全部看板。

    只校验"跑通了"，不校验业务数值 —— 数值对不对是 quality gate 与 reconcile 的职责。
    """
    import json
    import urllib.request
    from datetime import date
    from pathlib import Path

    import duckdb

    lake = Path(PROJECT_DIR) / LAKE
    ads = lake / "ads" / "ads_content_drama_daily"
    files = sorted(ads.rglob("*.parquet"))
    if not files:
        raise RuntimeError(f"ADS 表不存在或为空：{ads}")

    con = duckdb.connect()
    try:
        newest = con.execute(
            f"SELECT max(dt) FROM read_parquet('{(ads / '**' / '*.parquet').as_posix()}', "
            "hive_partitioning=true)"
        ).fetchone()[0]
    finally:
        con.close()

    if newest is None:
        raise RuntimeError("ADS 无数据")
    newest_date = newest if isinstance(newest, date) else date.fromisoformat(str(newest)[:10])
    # 允许一天滞后：跨零点跑批时"今天"的数据可能还没生成完
    lag = (date.today() - newest_date).days
    if lag > 1:
        raise RuntimeError(f"ADS 数据滞后 {lag} 天（最新 {newest_date}），看板会展示过期数据")

    try:
        with urllib.request.urlopen(f"{SELFCHECK_URL}/api/dashboards", timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"看板接口不可用：{exc}") from exc

    keys = {item.get("key") for item in payload}
    required = {"overview", "content", "drama", "growth", "monetization", "traffic"}
    missing = required - keys
    if missing:
        raise RuntimeError(f"看板接口缺少：{sorted(missing)}，实际返回 {sorted(keys)}")

    print(f"自检通过：ADS 最新 {newest_date}，看板 {len(keys)} 个")


with DAG(
    dag_id="hongguo_daily_pipeline",
    description="每日补数 → 分层加工 → 质量门禁 → 指标对账 → 看板自检",
    default_args=default_args,
    start_date=datetime(2026, 12, 1),
    schedule="0 2 * * *",  # 每天 02:00 跑，避开白天看数高峰
    catchup=False,  # 不补历史：补历史会覆盖当天已产出的分区
    max_active_runs=1,  # 批处理不可并发，否则会同时写同一分区
    tags=["hongguo", "daily", "etl"],
) as dag:
    gen_incremental = BashOperator(
        task_id="gen_incremental",
        bash_command=(
            f"cd {PROJECT_DIR} && "
            # --facts-only：只写按日分区的事实表，**不碰维表**。
            #   维表是整体 snapshot 覆盖写，且内容随日期窗口重新随机；
            #   若这里不限定，每天跑一次就会把历史维表换成新的一批，
            #   已落盘的事实数据会挂到"不存在的剧"上（实测 online_date 会漂移）。
            # --keep：保留已有 ODS 分区；--days 3 兜底补最近三天，防止某天漏跑。
            f"{PYTHON} -m datagen.cli gen --days 3 --end {{{{ ds }}}} --keep --facts-only "
            f"--lake {LAKE}"
        ),
    )

    transform_all = BashOperator(
        task_id="transform_all",
        bash_command=f"cd {PROJECT_DIR} && {PYTHON} -m transform.cli run --lake {LAKE}",
    )

    quality_gate = BashOperator(
        task_id="quality_gate",
        bash_command=f"cd {PROJECT_DIR} && {PYTHON} -m transform.quality_cli gate --lake {LAKE}",
    )

    # 对账紧跟门禁：门禁查"明细层有没有脏数据"，对账查"指标跨层重算后还对不对"。
    # 两者是不同维度的失败，只做其中一个都会漏。
    reconcile = BashOperator(
        task_id="reconcile",
        bash_command=(
            f"cd {PROJECT_DIR} && {PYTHON} -m transform.quality_cli reconcile --lake {LAKE}"
        ),
    )

    platform_selfcheck = PythonOperator(
        task_id="platform_selfcheck",
        python_callable=check_platform_ready,
    )

    gen_incremental >> transform_all >> quality_gate >> reconcile >> platform_selfcheck

"""数据质量门禁：五类规则 + 结果落表 + 失败阻断。

为什么门禁要"阻断"而不只是"告警"：脏数据一旦流进 ADS，Agent 会把脏数字当成结论
讲给业务方，而且没人能看出来。宁可让任务失败，也不让错误结论流出。

五类规则对应规划 §4.8：
    完整性 / 唯一性 / 合法性 / 一致性 / 及时性

写质量规则的第一个陷阱是"看起来天经地义、其实会误报"：
本文件里两条规则专门处理过这种坑（dq_pay_user_exists 与 dq_event_future），
理由写在各自注释里。测试 tests/test_reconcile.py 里也有一条用例禁止在规则里用 now()。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from datagen.writer import ParquetLake

CATEGORY_DESC = {
    "completeness": "完整性",
    "uniqueness": "唯一性",
    "validity": "合法性",
    "consistency": "一致性",
    "timeliness": "及时性",
}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    category: str
    table: str
    desc: str
    sql: str
    expect: str  # "zero" 表示查询结果必须为 0；"max" 表示必须 <= threshold
    threshold: float = 0.0


RULES: tuple[Rule, ...] = (
    Rule(
        rule_id="dq_play_null_user",
        category="completeness",
        table="dwd_fact_play_event",
        desc="播放事件的 user_id 空值率必须为 0",
        sql="SELECT count(*) FILTER (WHERE user_id IS NULL) FROM dwd_fact_play_event",
        expect="zero",
    ),
    Rule(
        rule_id="dq_drama_empty_name",
        category="completeness",
        table="dwd_dim_drama",
        desc="剧集名称不能为空",
        sql="SELECT count(*) FILTER (WHERE drama_name IS NULL OR drama_name = '') FROM dwd_dim_drama",
        expect="zero",
    ),
    Rule(
        rule_id="dq_play_event_unique",
        category="uniqueness",
        table="dwd_fact_play_event",
        desc="播放事件 event_id 必须唯一（重复会把所有计数指标放大）",
        sql="SELECT count(*) - count(DISTINCT event_id) FROM dwd_fact_play_event",
        expect="zero",
    ),
    Rule(
        rule_id="dq_order_unique",
        category="uniqueness",
        table="dwd_fact_pay_order",
        desc="订单 order_id 必须唯一",
        sql="SELECT count(*) - count(DISTINCT order_id) FROM dwd_fact_pay_order",
        expect="zero",
    ),
    Rule(
        rule_id="dq_episode_range",
        category="validity",
        table="dwd_fact_play_event",
        desc="播放的分集号必须落在该剧总集数内",
        sql="""
            SELECT count(*) FROM dwd_fact_play_event AS p
            INNER JOIN dwd_dim_drama AS d ON d.drama_id = p.drama_id
            WHERE p.episode_no < 1 OR p.episode_no > d.episode_cnt
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_enum_channel",
        category="validity",
        table="dwd_fact_play_event",
        desc="渠道 ID 必须存在于渠道维表",
        sql="""
            SELECT count(*) FROM dwd_fact_play_event AS p
            ANTI JOIN dwd_dim_channel AS c ON c.channel_id = p.channel_id
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_pay_user_exists",
        category="validity",
        table="ads_monetization_daily",
        # 注意：不能断言"付费用户数 ≤ 有效播放用户数"。真实场景里用户在卡点页停留不足
        # 3 秒就付费，因此付费用户确实可能略多于有效播放用户。这类"看起来天经地义
        # 其实不成立"的规则，是数据质量里最容易误报的一类，所以这里换成恒等约束。
        desc="付费用户必须是用户维表中存在的用户",
        sql="""
            SELECT count(*) FROM dwd_fact_pay_order AS o
            ANTI JOIN dwd_dim_user AS u ON u.user_id = o.user_id
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_refund_le_revenue",
        category="consistency",
        table="ads_monetization_daily",
        desc="退款金额不得超过当日收入",
        sql="""
            WITH r AS (
                SELECT dt, sum(refund_cny) AS refund
                FROM ads_monetization_daily GROUP BY dt
            ),
            v AS (
                SELECT dt, sum(revenue_cny) AS revenue
                FROM ads_monetization_daily GROUP BY dt
            )
            SELECT count(*) FROM r INNER JOIN v USING (dt) WHERE r.refund > v.revenue
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_ads_vs_dwd",
        category="consistency",
        table="dws_content_drama_1d",
        desc="DWS 有效播放汇总与 DWD 明细差异必须 < 1%",
        sql="""
            WITH a AS (SELECT sum(valid_play_cnt) AS v FROM dws_content_drama_1d),
                 b AS (SELECT sum(is_valid_play) AS v FROM dwd_fact_play_event)
            SELECT abs(a.v - b.v)::DOUBLE / nullif(b.v, 0) * 100 FROM a, b
        """,
        expect="max",
        threshold=1.0,
    ),
    Rule(
        rule_id="dq_ads_vs_dws",
        category="consistency",
        table="ads_content_drama_daily",
        desc="ADS 剧集日汇总与 DWS 剧集汇总量级差异必须 < 5%（ADS 含维度切分）",
        sql="""
            WITH a AS (SELECT sum(valid_play_cnt) AS v FROM ads_content_drama_daily),
                 b AS (SELECT sum(valid_play_cnt) AS v FROM dws_content_drama_1d)
            SELECT abs(a.v - b.v)::DOUBLE / nullif(b.v, 0) * 100 FROM a, b
        """,
        expect="max",
        threshold=5.0,
    ),
    Rule(
        rule_id="dq_partition_ready",
        category="timeliness",
        table="ods",
        desc="ODS 每日分区必须都有 _SUCCESS 标记",
        sql="__FILE_CHECK__",
        expect="zero",
    ),
    # ---- 以下为"坏数据告警"扩展：每一条都对应一类会在真实接入时出现的脏数据 ----
    Rule(
        rule_id="dq_event_future",
        category="validity",
        table="dwd_fact_play_event",
        # 注意：**不能**写成 event_time > now()。仿真/数仓都是按整天生成或回填的，
        # 当天分区里存在晚于当前时刻的行完全正常（实测当天 90,678 行如此）。
        # 这类"看起来天经地义"的规则是误报大户，所以按业务日判定：事件日期不能超过分区日期。
        desc="事件时间不得晚于所属分区日期（判定按业务日，不按当前时刻）",
        sql="""
            SELECT count(*) FROM dwd_fact_play_event
            WHERE CAST(event_time AS DATE) > CAST(dt AS DATE)
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_play_duration_positive",
        category="validity",
        table="dwd_fact_play_event",
        desc="播放时长必须为正数（0 或负数会让完播率分母失效）",
        sql="""
            SELECT count(*) FILTER (WHERE play_duration IS NULL OR play_duration <= 0)
            FROM dwd_fact_play_event
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_order_amount_positive",
        category="validity",
        table="dwd_fact_pay_order",
        desc="订单金额必须为正数（退款应走 refund 字段，不能记成负金额）",
        sql="""
            SELECT count(*) FILTER (WHERE amount_cny IS NULL OR amount_cny <= 0)
            FROM dwd_fact_pay_order
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_play_vs_session",
        category="consistency",
        table="dwd_fact_session",
        desc="播放次数不得少于会话数（每次会话至少一次起播）",
        sql="""
            WITH p AS (SELECT dt, count(*) AS play FROM dwd_fact_play_event GROUP BY dt),
                 s AS (SELECT dt, count(*) AS sess FROM dwd_fact_session GROUP BY dt)
            SELECT count(*) FROM p INNER JOIN s USING (dt) WHERE p.play < s.sess
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_ads_negative_metric",
        category="validity",
        table="ads_content_drama_daily",
        desc="ADS 指标不得为负（负值会直接污染看板与 Agent 回答）",
        sql="""
            SELECT count(*) FROM ads_content_drama_daily
            WHERE play_cnt < 0 OR valid_play_cnt < 0 OR finish_cnt < 0
               OR total_watch_sec < 0 OR play_uv < 0 OR binge_uv < 0 OR view_uv < 0
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_valid_le_play",
        category="consistency",
        table="dws_content_drama_1d",
        desc="有效播放次数不得超过起播次数（有效播放是起播的子集）",
        sql="""
            SELECT count(*) FROM dws_content_drama_1d
            WHERE valid_play_cnt > play_cnt OR finish_cnt > valid_play_cnt
        """,
        expect="zero",
    ),
    Rule(
        rule_id="dq_drama_online_date",
        category="validity",
        table="dwd_dim_drama",
        # 与数据窗口的最晚分区比，而不是与 now() 比：回放历史数据时两者会不同。
        desc="剧集上线日期不得晚于数据窗口最晚日期（未来剧会污染新剧指标）",
        sql="""
            WITH last_dt AS (
                SELECT max(CAST(dt AS DATE)) AS d FROM dwd_fact_play_event
            )
            SELECT count(*) FROM dwd_dim_drama, last_dt
            WHERE online_date IS NULL OR CAST(online_date AS DATE) > last_dt.d
        """,
        expect="zero",
    ),
)


def _register(con: duckdb.DuckDBPyConnection, lake: ParquetLake) -> list[str]:
    names = []
    for layer in ("dwd", "dws", "ads"):
        base = lake.root / layer
        if not base.exists():
            continue
        for table_dir in sorted(base.iterdir()):
            if not table_dir.is_dir() or not any(table_dir.rglob("*.parquet")):
                continue
            con.execute(
                f"CREATE OR REPLACE VIEW {table_dir.name} AS SELECT * FROM read_parquet("
                f"'{table_dir / '**' / '*.parquet'}', hive_partitioning=true)"
            )
            names.append(table_dir.name)
    return names


def _missing_partitions(lake: ParquetLake) -> int:
    missing = 0
    for table_dir in (lake.root / "ods").iterdir():
        if not table_dir.is_dir():
            continue
        for part in table_dir.glob("dt=*"):
            if not (part / "_SUCCESS").exists():
                missing += 1
    return missing


def run(lake: ParquetLake, write_result: bool = True) -> pd.DataFrame:
    """执行全部规则，返回结果表；规则失败会在 CLI 层体现为退出码。"""
    con = duckdb.connect()
    rows: list[dict] = []
    try:
        _register(con, lake)
        for rule in RULES:
            if rule.sql == "__FILE_CHECK__":
                value = float(_missing_partitions(lake))
            else:
                raw = con.execute(rule.sql).fetchone()[0]
                value = 0.0 if raw is None else float(raw)

            if rule.expect == "zero":
                passed = value == 0
                bound = "= 0"
            else:
                passed = value <= rule.threshold
                bound = f"<= {rule.threshold}"

            rows.append(
                {
                    "rule_id": rule.rule_id,
                    "category": rule.category,
                    "category_desc": CATEGORY_DESC[rule.category],
                    "table": rule.table,
                    "desc": rule.desc,
                    "observed": round(value, 6),
                    "bound": bound,
                    "passed": passed,
                }
            )
    finally:
        con.close()

    df = pd.DataFrame(rows)
    if write_result:
        target = lake.root / "quality" / "dq_result"
        target.mkdir(parents=True, exist_ok=True)
        df.to_parquet(target / "part-0.parquet", index=False)
        (target / "_SUCCESS").write_text(f"rows={len(df)}\n", encoding="utf-8")
    return df


LINEAGE_SQL = re.compile(r"\b(?:from|join)\s+([a-z][a-z0-9_]*)\b", re.IGNORECASE)
CTE_DEF = re.compile(r"(?:\bwith\b|,)\s*([a-z][a-z0-9_]*)\s+as\s*\(", re.IGNORECASE)


def build_lineage(sql_root: Path) -> pd.DataFrame:
    """从 SQL 文件头 + FROM/JOIN 解析表级血缘。

    解析而不是人工登记，是因为人工维护的血缘一定会过期；SQL 才是事实。
    """
    rows: list[dict] = []
    header = re.compile(r"^--\s*(layer|name):\s*(\S+)", re.MULTILINE)
    for path in sorted(sql_root.glob("*/*.sql")):
        text = path.read_text(encoding="utf-8")
        meta = dict(header.findall(text))
        target = meta.get("name")
        if not target:
            continue
        sources = {s for s in LINEAGE_SQL.findall(text) if s != target}
        ctes = {c.lower() for c in CTE_DEF.findall(text)}
        sources -= ctes | {"select", "with"}
        for src in sorted(sources):
            rows.append(
                {
                    "target": target,
                    "target_layer": meta.get("layer", ""),
                    "source": src,
                    "source_layer": src.split("_")[0] if "_" in src else "",
                    "file": path.name,
                }
            )
    return pd.DataFrame(rows)

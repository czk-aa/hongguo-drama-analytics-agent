"""业务规律断言：证明"模拟数据不是随机数"。

这五条是整套仿真数据的验收标准，也是面试必被追问的点——"你怎么知道你的假数据是
对的"。断言区间来自短剧行业公开量级，生成参数一旦调整，这些区间必须重新核对。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb

from datagen.writer import ParquetLake


@dataclass
class RuleResult:
    name: str
    value: float
    low: float
    high: float
    unit: str = "ratio"
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.low <= self.value <= self.high

    def line(self) -> str:
        flag = "PASS" if self.passed else "FAIL"
        if self.unit == "ratio":
            shown = f"{self.value:.2%}"
            bound = f"[{self.low:.2%}, {self.high:.2%}]"
        else:
            shown = f"{self.value:.3f}"
            bound = f"[{self.low}, {self.high}]"
        tail = f"  {self.detail}" if self.detail else ""
        return f"  [{flag}] {self.name:<18} {shown:>9}  期望 {bound}{tail}"


RULE_BOUNDS = {
    "retention_d1": (0.45, 0.55),
    "finish_rate": (0.22, 0.35),
    "pay_rate": (0.025, 0.04),
    "top10_share": (0.55, 0.72),
    # 卡点必须"真断崖"：跌不到 50% 说明卡点没生效，跌过 92% 说明把用户砍得太干净（不真实）
    "paynode_drop": (0.50, 0.92),
}


def _views(con: duckdb.DuckDBPyConnection, lake: ParquetLake) -> None:
    for table in (
        "ods_play_event",
        "ods_pay_order",
        "ods_episode",
        "ods_user",
        "ods_interaction",
    ):
        con.execute(
            f"CREATE OR REPLACE VIEW {table} AS "
            f"SELECT * FROM read_parquet('{lake.glob('ods', table)}', hive_partitioning=true)"
        )


def check_rules(lake: ParquetLake, db: str | Path | None = None) -> list[RuleResult]:
    """在 ODS 上直接复核五条业务规律。"""
    con = duckdb.connect(str(db) if db else ":memory:")
    try:
        _views(con, lake)
        results: list[RuleResult] = []

        # 1. 次日留存：以"注册当日即活跃"的用户为同期群
        row = con.execute(
            """
            WITH cohort AS (
                SELECT u.user_id, CAST(u.register_date AS DATE) AS rd
                FROM ods_user AS u
            ),
            act AS (
                SELECT DISTINCT user_id, CAST(dt AS DATE) AS d
                FROM ods_play_event
                WHERE play_duration >= 3
            ),
            first_seen AS (
                SELECT c.rd, c.user_id, min(a.d) AS first_d
                FROM cohort AS c
                INNER JOIN act AS a ON a.user_id = c.user_id AND a.d >= c.rd
                GROUP BY 1, 2
            ),
            paired AS (
                SELECT f.rd, f.user_id,
                       EXISTS (
                           SELECT 1 FROM act AS a2
                           WHERE a2.user_id = f.user_id AND a2.d = f.rd + 1
                       ) AS d1
                FROM first_seen AS f
                WHERE f.first_d = f.rd
            ),
            -- 窗口最后一天没有"次日"，必须剔除，否则整体留存被系统性低估
            complete AS (
                SELECT * FROM paired
                WHERE rd < (SELECT max(CAST(dt AS DATE)) FROM ods_play_event)
            ),
            by_day AS (
                SELECT rd, count(*) AS cohort_n, count(*) FILTER (WHERE d1) AS retained
                FROM complete
                GROUP BY 1
            )
            SELECT sum(retained)::DOUBLE / nullif(sum(cohort_n), 0)
            FROM by_day WHERE cohort_n >= 100
            """
        ).fetchone()
        d1 = float(row[0] or 0.0)
        results.append(RuleResult("次日留存率", d1, *RULE_BOUNDS["retention_d1"]))

        # 2. 完播率：完播次数 / 有效播放次数（≥3s）
        row = con.execute(
            """
            SELECT sum(is_finish)::DOUBLE / nullif(count(*), 0)
            FROM ods_play_event WHERE play_duration >= 3
            """
        ).fetchone()
        results.append(RuleResult("完播率", float(row[0] or 0.0), *RULE_BOUNDS["finish_rate"]))

        # 3. 付费率：付费用户数 / DAU（按日汇总后相除，避免日活权重失真）
        row = con.execute(
            """
            WITH dau AS (
                SELECT CAST(dt AS DATE) AS d, count(DISTINCT user_id) AS n
                FROM ods_play_event WHERE play_duration >= 3 GROUP BY 1
            ),
            pay AS (
                SELECT CAST(dt AS DATE) AS d, count(DISTINCT user_id) AS n
                FROM ods_pay_order GROUP BY 1
            )
            SELECT sum(pay.n)::DOUBLE / nullif(sum(dau.n), 0)
            FROM dau INNER JOIN pay USING (d)
            """
        ).fetchone()
        results.append(RuleResult("付费率", float(row[0] or 0.0), *RULE_BOUNDS["pay_rate"]))

        # 4. 播放集中度：Top10% 剧集贡献的播放占比
        row = con.execute(
            """
            WITH per AS (
                SELECT drama_id, count(*) AS c FROM ods_play_event GROUP BY 1
            ),
            ranked AS (
                SELECT c, row_number() OVER (ORDER BY c DESC) AS rn,
                       count(*) OVER () AS total
                FROM per
            )
            SELECT sum(c) FILTER (WHERE rn <= greatest(1, total * 0.1))::DOUBLE / sum(c)
            FROM ranked
            """
        ).fetchone()
        results.append(
            RuleResult("Top10%剧集播放占比", float(row[0] or 0.0), *RULE_BOUNDS["top10_share"])
        )

        # 5. 付费卡点断崖：卡点后 3 集的播放量与卡点前 3 集之比
        row = con.execute(
            """
            WITH node AS (
                SELECT drama_id, min(episode_no) AS node_ep
                FROM ods_episode WHERE is_pay_node = 1 GROUP BY 1
            ),
            pl AS (
                SELECT p.drama_id, p.episode_no, count(*) AS c
                FROM ods_play_event AS p GROUP BY 1, 2
            ),
            band AS (
                SELECT pl.c, pl.episode_no - node.node_ep AS rel
                FROM pl INNER JOIN node ON node.drama_id = pl.drama_id
            )
            SELECT
                sum(c) FILTER (WHERE rel BETWEEN -3 AND -1)::DOUBLE
                  / nullif(sum(c) FILTER (WHERE rel BETWEEN 1 AND 3), 0)
            FROM band
            """
        ).fetchone()
        # 这里取 (卡点前 / 卡点后)，比值越大说明断崖越明显，再换算成"跌幅"
        pre_post = float(row[0] or 0.0)
        drop = 1.0 - (1.0 / pre_post) if pre_post > 0 else 1.0
        results.append(
            RuleResult(
                "卡点后播放跌幅",
                drop,
                *RULE_BOUNDS["paynode_drop"],
                detail=f"卡点前/后={pre_post:.2f}",
            )
        )
        return results
    finally:
        con.close()


def all_passed(results: list[RuleResult]) -> bool:
    return all(r.passed for r in results)

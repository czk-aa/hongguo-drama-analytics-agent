"""指标快照：在没有 ClickHouse / 前端看板的阶段，先用命令行把核心指标打出来。

作用有两个：
  1. 让数据"看得见"，能立刻判断某一版生成参数是否离谱
  2. 用 DWS 复算指标，等于对手工写的 SQL 做一次回归校验

    python scripts/metric_snapshot.py --lake data/lake
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

CORE_QUERIES: list[tuple[str, str, str]] = [
    (
        "大盘",
        "DAU(均值)",
        "SELECT round(avg(dau)) FROM dws_growth_1d",
    ),
    (
        "大盘",
        "次日留存",
        """
        SELECT round(sum(retained_uv)::DOUBLE / nullif(sum(cohort_uv), 0), 4)
        FROM dws_growth_retention_1d WHERE day_n = 1
        """,
    ),
    (
        "大盘",
        "7日留存",
        """
        SELECT round(sum(retained_uv)::DOUBLE / nullif(sum(cohort_uv), 0), 4)
        FROM dws_growth_retention_1d WHERE day_n = 7
        """,
    ),
    (
        "内容",
        "完播率",
        "SELECT round(sum(finish_cnt)::DOUBLE / nullif(sum(valid_play_cnt), 0), 4) FROM dws_content_drama_1d",
    ),
    (
        "内容",
        "3秒跳出率",
        "SELECT round(sum(bounce_3s_cnt)::DOUBLE / nullif(sum(play_cnt), 0), 4) FROM dws_content_drama_1d",
    ),
    (
        "内容",
        "集均观看时长(秒)",
        "SELECT round(sum(total_watch_sec)::DOUBLE / nullif(sum(valid_play_cnt), 0), 1) FROM dws_content_drama_1d",
    ),
    (
        "内容",
        "追剧率",
        "SELECT round(sum(binge_uv)::DOUBLE / nullif(sum(view_uv), 0), 4) FROM dws_content_drama_1d",
    ),
    (
        "内容",
        "爆款剧集数",
        """
        WITH per AS (SELECT drama_id, sum(valid_play_cnt) AS c FROM dws_content_drama_1d GROUP BY 1),
        r AS (SELECT c, row_number() OVER (ORDER BY c DESC) rn, count(*) OVER () total FROM per)
        SELECT count(*) FILTER (WHERE rn <= greatest(1, total * 0.1)) FROM r
        """,
    ),
    (
        "变现",
        "付费率",
        "SELECT round(sum(pay_user_cnt)::DOUBLE / nullif(sum(active_uv), 0), 4) FROM dws_monetization_1d",
    ),
    (
        "变现",
        "ARPPU(元)",
        "SELECT round(sum(revenue_cny)::DOUBLE / nullif(sum(pay_user_cnt), 0), 2) FROM dws_monetization_1d",
    ),
    (
        "变现",
        "ARPU(元)",
        "SELECT round(sum(revenue_cny)::DOUBLE / nullif(sum(active_uv), 0), 4) FROM dws_monetization_1d",
    ),
    (
        "变现",
        "RPM(元/千播)",
        "SELECT round(sum(ad_revenue_cny)::DOUBLE / nullif(sum(valid_play_cnt), 0) * 1000, 2) FROM dws_monetization_1d",
    ),
    (
        "变现",
        "卡点客单价(元)",
        """
        SELECT round(sum(pay_node_amount_cny)::DOUBLE / nullif(sum(pay_node_order_cnt), 0), 2)
        FROM dws_monetization_1d
        """,
    ),
    (
        "变现",
        "退款率",
        "SELECT round(sum(refund_cny)::DOUBLE / nullif(sum(revenue_cny), 0), 4) FROM dws_monetization_1d",
    ),
    (
        "投放",
        "ROI",
        "SELECT round(sum(revenue_cny)::DOUBLE / nullif(sum(spend_cny), 0), 2) FROM dws_traffic_1d",
    ),
    (
        "投放",
        "CTR",
        "SELECT round(sum(click_cnt)::DOUBLE / nullif(sum(exposure_cnt), 0), 4) FROM dws_traffic_1d",
    ),
    (
        "投放",
        "eCPM(元)",
        "SELECT round(sum(ad_revenue_cny)::DOUBLE / nullif(sum(exposure_cnt), 0) * 1000, 2) FROM dws_traffic_1d",
    ),
    (
        "供给",
        "上新剧集数",
        "SELECT sum(new_drama_cnt) FROM dws_ops_1d",
    ),
    (
        "供给",
        "推送到达率",
        """
        SELECT round(sum(push_arrive_cnt)::DOUBLE / nullif(sum(push_sent_cnt), 0), 4) FROM dws_ops_1d
        """,
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="打印核心指标快照")
    parser.add_argument("--lake", default="data/lake")
    args = parser.parse_args()

    root = Path(args.lake)
    if not (root / "dws").exists():
        print(f"{root} 下没有 dws 层，请先执行 transform")
        return 1

    con = duckdb.connect()
    for table_dir in sorted((root / "dws").iterdir()):
        if table_dir.is_dir() and any(table_dir.rglob("*.parquet")):
            con.execute(
                f"CREATE OR REPLACE VIEW {table_dir.name} AS SELECT * FROM read_parquet("
                f"'{table_dir / '**' / '*.parquet'}', hive_partitioning=True)"
            )

    print(f"{'域':<6}{'指标':<20}{'值':>10}")
    print("-" * 40)
    for domain, name, sql in CORE_QUERIES:
        try:
            value = con.execute(sql).fetchone()[0]
        except Exception as exc:
            value = f"ERR:{type(exc).__name__}"
        shown = f"{value}" if value is not None else "NULL"
        print(f"{domain:<6}{name:<20}{shown:>10}")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

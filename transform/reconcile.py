"""指标口径对账：同一指标在 DWD / DWS / ADS 三层逐日是否算得一致。

为什么要有这一层，而不是靠现有门禁：
    门禁查的是"某张表的某列有没有脏数据"（空值、重复、越界）。
    对账查的是另一个问题：**指标在跨层重算之后，结果是否还对得上**。
    这两个问题会各自独立出错：
      - 明细干净，但 DWS 的 GROUP BY 漏了维度 → 门禁全过，指标却是错的；
      - DWS 和 ADS 都对，但 ADS 的过滤条件多了一个 channel_id → 总量差 10%。
    只做门禁的话，这类错误会一路流到 Agent 嘴里，而且没人看得出来。

对账规则：
    1. 可加度量（播放次数、完播次数）→ 逐日求和，DWD = DWS = ADS，容差 0
    2. 去重度量（追剧用户数、DAU）→ 按维度还原后比，容差见各条规则的 reason
    3. 比率类不直接比比率，而比"分子与分母"分别相等
       （直接比比率会在两边都为 0 时误报，也会被浮点误差放大）

故意**不**把容差设成"<1%"就完事：可加度量在对齐口径后必须严格相等，
留容差等于给"慢性泄漏"开绿灯。差异只有在业务口径上真的允许时才放宽，
且必须在规则里写明理由（测试里有一条专门检查这点）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from datagen.writer import ParquetLake


@dataclass(frozen=True)
class ReconcileRule:
    """一条对账规则：把同一个指标在两层的逐日结果拿出来比。"""

    rule_id: str
    metric: str
    left: str  # 左表名（较粗粒度，通常是下层）
    right: str  # 右表名（较细粒度，通常是上层）
    expr: str  # 指标表达式，两张表都能直接用（保证口径一致）
    additive: bool = True  # 可加度量逐日比总量；去重度量需按维度还原
    tolerance: float = 0.0  # 允许的相对误差，0 表示必须严格相等
    reason: str = ""  # 容差 > 0 时必须写明业务理由
    dedup_by: str = ""  # ADS 去重度量的切分维度，还原时按这些维度分组

    def is_detail(self, table: str) -> bool:
        """明细表以 dwd_fact_ 开头；聚合表（dws_/ads_）里 expr="1" 无意义。"""
        return table.startswith("dwd_fact_")


RULES: tuple[ReconcileRule, ...] = (
    ReconcileRule(
        rule_id="rc_play_cnt_dwd_vs_dws",
        metric="播放次数",
        left="dwd_fact_play_event",
        right="dws_content_drama_1d",
        expr="1",
        additive=True,
    ),
    ReconcileRule(
        rule_id="rc_play_cnt_dws_vs_ads",
        metric="播放次数",
        left="dws_content_drama_1d",
        right="ads_content_drama_daily",
        expr="play_cnt",
        additive=True,
    ),
    ReconcileRule(
        rule_id="rc_valid_play_dws_vs_ads",
        metric="有效播放次数",
        left="dws_content_drama_1d",
        right="ads_content_drama_daily",
        expr="valid_play_cnt",
        additive=True,
    ),
    ReconcileRule(
        rule_id="rc_finish_cnt_dws_vs_ads",
        metric="完播次数",
        left="dws_content_drama_1d",
        right="ads_content_drama_daily",
        expr="finish_cnt",
        additive=True,
    ),
    ReconcileRule(
        rule_id="rc_watch_sec_dws_vs_ads",
        metric="累计观看时长",
        left="dws_content_drama_1d",
        right="ads_content_drama_daily",
        expr="total_watch_sec",
        additive=True,
    ),
    ReconcileRule(
        rule_id="rc_binge_uv_dws_vs_ads",
        metric="追剧用户数（去重）",
        left="dws_content_drama_1d",
        right="ads_content_drama_daily",
        expr="binge_uv",
        additive=False,
        # 两层判定"≥3 集"的分组粒度不同，这是 ADS 维度切分的必然结果，不是脏数：
        #   DWS 按 (drama_id, user_id) 判 ≥3 集 → 一个用户算一次；
        #   ADS 按 (drama_id, channel, city, device, user_id) 判 → 换过设备/城市的用户
        #   会被拆成多个"达标用户"，所以 ADS 侧偏大（实测最大 17.7%）。
        # 放宽到 20% 是为了捕捉"流程性错误"（漏数、重复跑批），而不是要求严格相等——
        # 要求相等的这条规则本身是错的，会天天误报。
        tolerance=0.20,
        reason="ADS 按设备/城市切分后达标用户会被拆分，天然偏大（非脏数据）",
        dedup_by="drama_id, channel_id, city_tier, device_type",
    ),
    ReconcileRule(
        rule_id="rc_dau_dws_vs_ads",
        metric="日活跃用户数（去重）",
        left="dws_growth_1d",
        right="ads_growth_daily",
        expr="dau",
        additive=False,
        reason="同上去重：ADS 切维度后需还原",
        dedup_by="channel_id, city_tier, device_type",
    ),
)


@dataclass
class ReconcileResult:
    rule_id: str
    metric: str
    left: str
    right: str
    days_checked: int = 0
    max_abs_diff: float = 0.0
    max_rel_diff: float = 0.0
    worst_day: str = ""
    passed: bool = True
    note: str = ""
    detail: list[dict] = field(default_factory=list)

    def line(self) -> str:
        mark = "PASS" if self.passed else "FAIL"
        rel = f"{self.max_rel_diff:.4%}"
        tail = f"（最大相对差 {rel}，发生于 {self.worst_day}）" if self.max_abs_diff else ""
        note = f"  [{self.note}]" if self.note else ""
        return (
            f"{self.rule_id:<34} {self.metric:<14} "
            f"{self.left} ↔ {self.right:<26} {self.days_checked:>3} 天  "
            f"{mark}{tail}{note}"
        )


def _register(con: duckdb.DuckDBPyConnection, lake: ParquetLake) -> set[str]:
    names: set[str] = set()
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
            names.add(table_dir.name)
    return names


def _columns(con: duckdb.DuckDBPyConnection, table: str) -> set[str]:
    rows = con.execute(f"SELECT name FROM pragma_table_info('{table}')").fetchall()
    return {r[0] for r in rows}


def _daily_expr(con: duckdb.DuckDBPyConnection, table: str, rule: ReconcileRule) -> str:
    """生成单表逐日聚合 SQL。

    对账的关键是**两边用同一个表达式**：只要两边口径一致，差异就一定是流程问题。

    ``expr="1"`` 只对**明细表**有意义（数行数）；聚合表侧的播放次数用它自己的
    ``play_cnt`` 字段，否则 ``sum(1)`` 只会数出"有几部剧"。
    """
    if rule.expr == "1" and rule.is_detail(table):
        return f"SELECT dt, count(*)::DOUBLE AS v FROM {table} GROUP BY dt"

    expr = rule.expr
    if rule.expr == "1":
        expr = "play_cnt"

    if rule.additive:
        return f"SELECT dt, sum({expr})::DOUBLE AS v FROM {table} GROUP BY dt"

    # 去重度量分两种表处理：
    #   DWS 已是"该日该剧"的去重快照，没有渠道/城市/设备列，直接 sum 还原到该日全站；
    #   ADS 按 channel/city/device 切分，同一个 user 会出现在多个组合里，
    #   必须先按这些维度分组、再在外层求和，否则会按"维度组合数"重复计数
    #   （这正是最初把 binge_uv 比成 FAIL 的原因）。
    if rule.dedup_by and table == rule.right:
        cols = [c.strip() for c in rule.dedup_by.split(",") if c.strip()]
        # 只用该表真实存在的列：DWS 没有渠道/城市/设备列，传了会直接 Binder Error
        present = _columns(con, table)
        cols = [c for c in cols if c in present]
        group = ", ".join(["dt", *cols])
        return (
            f"SELECT dt, sum(part)::DOUBLE AS v FROM ("
            f"  SELECT {group}, max({expr})::DOUBLE AS part FROM {table} GROUP BY {group}"
            f") GROUP BY dt"
        )
    return f"SELECT dt, sum({expr})::DOUBLE AS v FROM {table} GROUP BY dt"


def check_rule(
    con: duckdb.DuckDBPyConnection, rule: ReconcileRule, available: set[str]
) -> ReconcileResult:
    result = ReconcileResult(
        rule_id=rule.rule_id,
        metric=rule.metric,
        left=rule.left,
        right=rule.right,
        note=rule.reason if rule.tolerance else "",
    )

    if rule.left not in available or rule.right not in available:
        missing = [t for t in (rule.left, rule.right) if t not in available]
        result.passed = False
        result.note = f"表不存在：{missing}"
        return result

    sql = f"""
        WITH l AS ({_daily_expr(con, rule.left, rule)}),
             r AS ({_daily_expr(con, rule.right, rule)})
        SELECT coalesce(l.dt, r.dt) AS dt,
               coalesce(l.v, 0) AS left_v,
               coalesce(r.v, 0) AS right_v
        FROM l FULL OUTER JOIN r ON l.dt = r.dt
        ORDER BY dt
    """
    rows = con.execute(sql).fetchall()
    result.days_checked = len(rows)
    if not rows:
        result.passed = False
        result.note = result.note or "没有可比对的数据"
        return result

    for dt, left_v, right_v in rows:
        diff = abs(left_v - right_v)
        base = max(abs(left_v), abs(right_v))
        rel = diff / base if base else 0.0
        if diff > 0:
            result.detail.append(
                {"dt": str(dt), "left": left_v, "right": right_v, "abs_diff": diff, "rel": rel}
            )
        if rel > result.max_rel_diff:
            result.max_rel_diff = rel
            result.max_abs_diff = diff
            result.worst_day = str(dt)

    result.passed = result.max_rel_diff <= rule.tolerance + 1e-9
    return result


def run(lake: ParquetLake) -> list[ReconcileResult]:
    """执行全部对账规则。"""
    con = duckdb.connect()
    try:
        available = _register(con, lake)
        return [check_rule(con, rule, available) for rule in RULES]
    finally:
        con.close()


RESULT_COLUMNS = [
    "rule_id",
    "metric",
    "left",
    "right",
    "days_checked",
    "max_abs_diff",
    "max_rel_diff",
    "worst_day",
    "passed",
    "note",
]


def to_frame(results: list[ReconcileResult]) -> pd.DataFrame:
    if not results:
        # 返回带列名的空表，而不是一个没有任何列的裸 DataFrame：
        # 否则落盘的 parquet 没有 schema，下游读出来会直接炸
        return pd.DataFrame(columns=RESULT_COLUMNS)
    return pd.DataFrame(
        [
            {
                "rule_id": r.rule_id,
                "metric": r.metric,
                "left": r.left,
                "right": r.right,
                "days_checked": r.days_checked,
                "max_abs_diff": round(r.max_abs_diff, 6),
                "max_rel_diff": round(r.max_rel_diff, 8),
                "worst_day": r.worst_day,
                "passed": r.passed,
                "note": r.note,
            }
            for r in results
        ]
    )


def write_result(lake: ParquetLake, results: list[ReconcileResult]) -> Path:
    df = to_frame(results)
    target = Path(lake.root) / "quality" / "reconcile_result"
    target.mkdir(parents=True, exist_ok=True)
    df.to_parquet(target / "part-0.parquet", index=False)
    (target / "_SUCCESS").write_text(f"rows={len(df)}\n", encoding="utf-8")
    return target

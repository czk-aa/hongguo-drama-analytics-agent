"""质量门禁、指标对账与血缘的命令行入口。

python -m transform.quality_cli gate --lake data/lake
python -m transform.quality_cli reconcile --lake data/lake
python -m transform.quality_cli lineage --lake data/lake
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from datagen.writer import ParquetLake
from transform.quality import build_lineage, run
from transform.reconcile import run as run_reconcile
from transform.reconcile import write_result as write_reconcile

SQL_ROOT = Path(__file__).resolve().parent / "sql"


def cmd_gate(args: argparse.Namespace) -> int:
    df = run(ParquetLake(args.lake))
    print(f"{'规则':<26}{'类别':<8}{'观测值':>12}  {'约束':<12}结果")
    print("-" * 74)
    for row in df.itertuples(index=False):
        flag = "PASS" if row.passed else "FAIL"
        print(
            f"{row.rule_id:<26}{row.category_desc:<8}{row.observed:>12.6f}  {row.bound:<12}{flag}"
        )
    failed = int((~df["passed"]).sum())
    print(f"\n{len(df) - failed}/{len(df)} 条规则通过")
    if failed:
        print("门禁未通过，下游产出标记为 untrusted，Agent 回答需附数据质量告警。")
        return 1
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    """跨层指标对账：门禁过了不代表指标对，这里补另一道关。"""
    lake = ParquetLake(args.lake)
    results = run_reconcile(lake)
    target = write_reconcile(lake, results)
    for item in results:
        print(item.line())
    failed = [r for r in results if not r.passed]
    print(f"\n{len(results) - len(failed)}/{len(results)} 条对账通过（结果写入 {target}）")
    if failed:
        print("对账未通过：指标在跨层重算后不一致，下游数字不可信。")
        for item in failed[:3]:
            print(f"  {item.rule_id}: 最大相对差 {item.max_rel_diff:.2%} @ {item.worst_day}")
            for row in item.detail[:3]:
                print(f"     {row['dt']} 左 {row['left']:.0f} / 右 {row['right']:.0f}")
        return 1
    return 0


def cmd_lineage(args: argparse.Namespace) -> int:
    df = build_lineage(SQL_ROOT)
    target = Path(args.lake) / "meta" / "lineage"
    target.mkdir(parents=True, exist_ok=True)
    df.to_parquet(target / "part-0.parquet", index=False)
    (target / "_SUCCESS").write_text(f"rows={len(df)}\n", encoding="utf-8")

    print(f"血缘关系 {len(df)} 条，已写入 {target}")
    print(f"涉及下游表 {df['target'].nunique()} 张、上游表 {df['source'].nunique()} 张")
    print("\n示例（ADS 表的上游）：")
    sample = df[df["target"].str.startswith("ads_")].head(6)
    for row in sample.itertuples(index=False):
        print(f"  {row.source:<28} -> {row.target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="transform.quality_cli")
    sub = parser.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gate", help="执行数据质量门禁")
    g.add_argument("--lake", default="data/lake")
    g.set_defaults(func=cmd_gate)

    rc = sub.add_parser("reconcile", help="指标口径对账（DWD/DWS/ADS 逐日比对）")
    rc.add_argument("--lake", default="data/lake")
    rc.set_defaults(func=cmd_reconcile)

    lc = sub.add_parser("lineage", help="生成表级血缘")
    lc.add_argument("--lake", default="data/lake")
    lc.set_defaults(func=cmd_lineage)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

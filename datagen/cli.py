"""命令行入口。

python -m datagen.cli gen   --days 5 --users 20000 --dramas 200 --lake data/lake
python -m datagen.cli rules --lake data/lake
python -m datagen.cli all   --days 5 --users 20000 --dramas 200 --lake data/lake
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from datagen.config import BusinessRules, ScaleConfig
from datagen.pipeline import run_generation
from datagen.rules import all_passed, check_rules
from datagen.writer import ParquetLake

DEFAULT_LAKE = "data/lake"


def _build_cfg(args: argparse.Namespace) -> ScaleConfig:
    if args.start:
        start = date.fromisoformat(args.start)
    else:
        # 默认生成"截止今天"的近 N 天，避免数据湖停在历史某个月
        end = date.fromisoformat(args.end) if args.end else date.today()
        start = end - timedelta(days=args.days - 1)
    return ScaleConfig(
        seed=args.seed,
        start_date=start,
        days=args.days,
        drama_cnt=args.dramas,
        user_cnt=args.users,
        volume_factor=args.volume_factor,
    )


def cmd_gen(args: argparse.Namespace) -> int:
    cfg = _build_cfg(args)
    lake = ParquetLake(args.lake)
    stats = run_generation(
        cfg,
        BusinessRules(),
        lake,
        clean=not args.keep,
        write_dims=not args.facts_only,
        write_facts=not args.dims_only,
    )
    print(f"生成完成：{cfg.start_date} ~ {cfg.end_date}，共 {stats.days} 天")
    for table, rows in sorted(stats.rows.items(), key=lambda kv: -kv[1]):
        print(f"  {table:<24} {rows:>10,} 行")
    print(f"  播放事件合计             {stats.total_events:>10,} 行")
    print(f"  耗时 {stats.elapsed_sec:.1f}s")
    return 0


def cmd_rules(args: argparse.Namespace) -> int:
    results = check_rules(ParquetLake(args.lake))
    print("业务规律校验：")
    for r in results:
        print(r.line())
    ok = all_passed(results)
    print("\n结论：" + ("全部通过，数据可用于下游建模" if ok else "存在越界项，需调参后重新生成"))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="datagen", description="短剧业务仿真数据生成器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--lake", default=DEFAULT_LAKE, help="数据湖根目录")
        p.add_argument("--days", type=int, default=30)
        p.add_argument("--users", type=int, default=300_000)
        p.add_argument("--dramas", type=int, default=800)
        p.add_argument("--seed", type=int, default=20261214)
        p.add_argument("--start", default=None, help="起始日；不给则按截止日倒推")
        p.add_argument("--end", default=None, help="截止日，默认今天")
        p.add_argument("--volume-factor", type=float, default=1.0)

    p_gen = sub.add_parser("gen", help="生成 ODS 数据")
    add_common(p_gen)
    p_gen.add_argument("--keep", action="store_true", help="保留已有 ODS（默认清空重建）")
    scope = p_gen.add_mutually_exclusive_group()
    scope.add_argument(
        "--facts-only",
        action="store_true",
        help="只写按日分区的事实表，不覆盖维表（日增量补数用）",
    )
    scope.add_argument(
        "--dims-only",
        action="store_true",
        help="只写维表 snapshot，不生成事实表（首次初始化用）",
    )
    p_gen.set_defaults(func=cmd_gen)

    p_rules = sub.add_parser("rules", help="校验业务规律")
    p_rules.add_argument("--lake", default=DEFAULT_LAKE)
    p_rules.set_defaults(func=cmd_rules)

    p_all = sub.add_parser("all", help="生成 + 校验")
    add_common(p_all)
    p_all.add_argument("--keep", action="store_true")
    p_all.set_defaults(func=lambda a: cmd_gen(a) or cmd_rules(a))

    args = parser.parse_args(argv)
    Path(args.lake).mkdir(parents=True, exist_ok=True)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

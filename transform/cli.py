"""分层加工入口。

python -m transform.cli run --lake data/lake
python -m transform.cli run --lake data/lake --layer dwd
"""

from __future__ import annotations

import argparse
import sys
import time

from transform.runner import TransformRunner


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="transform", description="DWD/DWS 分层加工")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="执行分层 SQL")
    p_run.add_argument("--lake", default="data/lake")
    p_run.add_argument("--layer", choices=["dwd", "dws", "ads", "all"], default="all")
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    return int(args.func(args))


def cmd_run(args: argparse.Namespace) -> int:
    runner = TransformRunner(args.lake)
    t0 = time.perf_counter()
    result = runner.run_all() if args.layer == "all" else {args.layer: runner.run_layer(args.layer)}
    total = sum(sum(tables.values()) for tables in result.values())
    print(
        f"\n加工完成：{len(result)} 层，共写入 {total:,} 行，耗时 {time.perf_counter() - t0:.1f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

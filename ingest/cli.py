"""真实数据导入命令行。

    python -m ingest.cli tables
    python -m ingest.cli template --out ingest/templates
    python -m ingest.cli validate --table ods_play_event --source data/inbox/play.csv
    python -m ingest.cli load     --table ods_play_event --source data/inbox/play.csv --lake data/lake

只做"导出文件 → ODS"，不包含爬虫与登录态；落湖后走原有 transform 链路。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from datagen.writer import ParquetLake
from ingest.contract import load_contract, template_rows, validate_source

DEFAULT_LAKE = "data/lake"


def cmd_tables(args: argparse.Namespace) -> int:
    contract = load_contract(args.contract)
    print(f"{'表名':<24}{'分区':<8}{'主键':<28}字段数  说明")
    for name, spec in contract.items():
        pk = ",".join(spec.primary_key)
        print(
            f"{name:<24}{spec.partition or '-':<8}{pk:<28}{len(spec.columns):>4}  {spec.description}"
        )
    return 0


def cmd_template(args: argparse.Namespace) -> int:
    contract = load_contract(args.contract)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, header in template_rows(contract).items():
        pd.DataFrame(columns=header).to_csv(out / f"{name}.csv", index=False)
    print(f"已生成 {len(contract)} 张表的导入模板：{out}")
    print("按模板列顺序导出 CSV/JSON，再执行 load 子命令即可入湖。")
    return 0


def _print_report(report) -> None:
    print("\n".join(report.lines()))


def _run(args: argparse.Namespace, write: bool) -> int:
    contract = load_contract(args.contract)
    if args.table not in contract:
        print(f"未知表 {args.table}，可用表：{', '.join(contract)}")
        return 2
    spec = contract[args.table]
    try:
        df, report = validate_source(args.source, spec)
    except (FileNotFoundError, ValueError) as exc:
        print(f"读取失败：{exc}")
        return 2

    _print_report(report)
    if not report.ok:
        print("校验未通过，未写入数据湖。请按上面的错误修正导出文件。")
        return 1
    if not write:
        print("校验通过（dry-run，未写入）。")
        return 0

    lake = ParquetLake(args.lake)
    if spec.partition:
        total = 0
        for value, part in df.groupby(spec.partition, dropna=False):
            payload = part.drop(columns=[spec.partition])
            rows = lake.write("ods", spec.name, payload, str(value))
            total += rows
            print(f"  写入 {spec.name} dt={value}：{rows} 行")
    else:
        total = lake.write("ods", spec.name, df)
        print(f"  写入 {spec.name} snapshot：{total} 行")
    print(f"导入完成：{spec.name} 共 {total} 行 → {lake.root}")
    print("下一步：python -m transform.cli run --layer all")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    return _run(args, write=False)


def cmd_load(args: argparse.Namespace) -> int:
    return _run(args, write=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ingest", description="真实数据 → ODS 导入器")
    parser.add_argument("--contract", default=None, help="契约文件，默认 ingest/ods_contract.yaml")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tables = sub.add_parser("tables", help="列出契约内所有 ODS 表")
    p_tables.set_defaults(func=cmd_tables)

    p_template = sub.add_parser("template", help="生成 CSV 导入模板")
    p_template.add_argument("--out", default="ingest/templates")
    p_template.set_defaults(func=cmd_template)

    def add_io(p: argparse.ArgumentParser) -> None:
        p.add_argument("--table", required=True)
        p.add_argument("--source", required=True, help="CSV / JSON / JSONL 文件路径")
        p.add_argument("--lake", default=DEFAULT_LAKE)
        p.add_argument("--contract", default=None)

    p_validate = sub.add_parser("validate", help="只校验不落湖（dry-run）")
    add_io(p_validate)
    p_validate.set_defaults(func=cmd_validate)

    p_load = sub.add_parser("load", help="校验通过后写入 ODS")
    add_io(p_load)
    p_load.set_defaults(func=cmd_load)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

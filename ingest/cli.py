"""真实数据导入命令行。

    python -m ingest.cli tables
    python -m ingest.cli template --out ingest/templates
    python -m ingest.cli validate --table ods_play_event --source data/inbox/play.csv
    python -m ingest.cli load     --table ods_play_event --source data/inbox/play.csv --lake data/lake
    python -m ingest.cli load-dir --inbox data/inbox/sample --lake data/lake --require-all

只做"导出文件 → ODS"，不包含爬虫与登录态；落湖后走原有 transform 链路。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from datagen.writer import ParquetLake
from ingest.contract import TableSpec, load_contract, template_rows, validate_source

DEFAULT_LAKE = "data/lake"
SOURCE_SUFFIXES = {".csv", ".json", ".jsonl"}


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


def _write_table(df: pd.DataFrame, spec: TableSpec, lake: ParquetLake) -> int:
    if spec.partition:
        total = 0
        for value, part in df.groupby(spec.partition, dropna=False):
            payload = part.drop(columns=[spec.partition])
            rows = lake.write("ods", spec.name, payload, str(value))
            total += rows
            print(f"  写入 {spec.name} dt={value}：{rows} 行")
        return total
    total = lake.write("ods", spec.name, df)
    print(f"  写入 {spec.name} snapshot：{total} 行")
    return total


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
    total = _write_table(df, spec, lake)
    print(f"导入完成：{spec.name} 共 {total} 行 → {lake.root}")
    print("下一步：python -m transform.cli run --layer all")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    return _run(args, write=False)


def cmd_load(args: argparse.Namespace) -> int:
    return _run(args, write=True)


def cmd_load_dir(args: argparse.Namespace) -> int:
    """整批导入：先校验全部文件，任何一张表有问题都不落湖，避免半批数据污染。"""
    contract = load_contract(args.contract)
    inbox = Path(args.inbox)
    if not inbox.is_dir():
        print(f"inbox 目录不存在：{inbox}")
        return 2

    sources: dict[str, Path] = {}
    for path in sorted(inbox.iterdir()):
        if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if path.stem in contract:
            sources[path.stem] = path
        else:
            print(f"忽略未在契约中的文件：{path.name}")
    if not sources:
        print(f"{inbox} 里没有符合契约的表文件（文件名需为表名，如 ods_play_event.csv）")
        return 2

    missing = [name for name in contract if name not in sources]
    if args.require_all and missing:
        print(f"缺少 {len(missing)} 张表：{', '.join(missing)}")
        return 1

    validated: list[tuple[TableSpec, pd.DataFrame]] = []
    failed = False
    for name, path in sources.items():
        spec = contract[name]
        try:
            df, report = validate_source(path, spec)
        except (FileNotFoundError, ValueError) as exc:
            print(f"{name}: 读取失败：{exc}")
            failed = True
            continue
        print("\n".join(report.lines()))
        if not report.ok:
            failed = True
            continue
        validated.append((spec, df))

    if failed or len(validated) != len(sources):
        print(
            f"\n校验未通过：{len(sources) - len(validated)}/{len(sources)} 张表有问题，整批未写入。"
        )
        return 1

    if args.dry_run:
        rows = sum(len(df) for _, df in validated)
        print(f"\n校验通过（dry-run）：{len(validated)} 张表 / {rows} 行，未写入。")
        return 0

    lake = ParquetLake(args.lake)
    written = 0
    for spec, df in validated:
        written += _write_table(df, spec, lake)
    print(f"\n批量导入完成：{len(validated)} 张表 / {written} 行 → {lake.root}")
    if missing:
        print(f"本批次未提供：{', '.join(missing)}（需要全量请加 --require-all）")
    return 0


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

    p_dir = sub.add_parser("load-dir", help="按目录批量导入，全部校验通过才落湖")
    p_dir.add_argument(
        "--inbox", default="data/inbox/sample", help="存放 <表名>.csv/json/jsonl 的目录"
    )
    p_dir.add_argument("--lake", default=DEFAULT_LAKE)
    p_dir.add_argument("--contract", default=None)
    p_dir.add_argument("--dry-run", action="store_true", help="只校验不落湖")
    p_dir.add_argument("--require-all", action="store_true", help="要求契约内 13 张表齐全")
    p_dir.set_defaults(func=cmd_load_dir)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

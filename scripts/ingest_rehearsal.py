"""真实数据接入演练：样例 inbox → 批量导入 → 分层加工 → 质量门禁 → 与主湖对账。

跑完能证明三件事：
1. 13 张 ODS 表按契约校验后能整批落湖；
2. 落湖数据能独立跑通 DWD/DWS/ADS 与质量门禁；
3. 同一份数据走「ingest 导入」与「datagen 直出」两条路径，指标逐日完全一致。

用法（在项目根目录执行，需以模块方式运行以便导入各包）：
    python -m scripts.ingest_rehearsal --fresh
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import duckdb

from datagen.writer import ParquetLake
from ingest.cli import main as ingest_main
from scripts.export_ingest_sample import export
from transform.quality import run as run_gate
from transform.runner import TransformRunner

DEFAULT_SOURCE = "data/lake"
DEFAULT_WORK = "data/lake_ingest"
DEFAULT_INBOX = "data/inbox/sample"


def _guard_work_dir(work: Path) -> None:
    """只允许清空 data/ 下以 _ingest 结尾的演练目录。"""
    resolved = work.resolve()
    if not resolved.name.endswith("_ingest") or resolved.parent.name != "data":
        raise SystemExit(f"拒绝清空 {resolved}：只支持 data/*_ingest 演练目录")
    if resolved.exists():
        shutil.rmtree(resolved)


def _series(lake: Path, table: str, expr: str) -> dict[str, float]:
    base = lake / ("ads" if table.startswith("ads_") else "dwd") / table
    if not base.is_dir() or not any(base.rglob("*.parquet")):
        return {}
    pattern = (base / "**" / "*.parquet").as_posix()
    con = duckdb.connect()
    try:
        rows = con.execute(
            f"SELECT dt, {expr} FROM read_parquet('{pattern}', hive_partitioning=true) "
            "GROUP BY dt ORDER BY dt"
        ).fetchall()
    finally:
        con.close()
    return {str(dt): float(value or 0) for dt, value in rows}


def _compare(source: Path, work: Path, table: str, expr: str, label: str) -> tuple[bool, list[str]]:
    """只对比导入湖覆盖的日期；主湖多出来的历史日期不在本批范围内。"""
    left = _series(source, table, expr)
    right = _series(work, table, expr)
    lines: list[str] = []
    if not right:
        return False, [f"  {label}: 导入湖没有数据"]
    ok = True
    for dt in sorted(right):
        a = left.get(dt)
        b = right[dt]
        if a is None:
            ok = False
            lines.append(f"  {dt}  {label}: 主湖缺少同日数据（源数据不完整？）")
            continue
        diff = abs(a - b)
        tolerance = max(1e-6, abs(a) * 1e-9)
        if diff > tolerance:
            ok = False
            lines.append(f"  {dt}  {label}: 主湖={a:.6f} 导入湖={b:.6f} 差异={diff:.6f}")
    return ok, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="真实数据接入演练")
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--work", default=DEFAULT_WORK)
    parser.add_argument("--inbox", default=DEFAULT_INBOX)
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--fresh", action="store_true", help="清空 data/lake_ingest 重跑")
    parser.add_argument("--skip-export", action="store_true", help="复用已有 inbox")
    args = parser.parse_args(argv)

    source = Path(args.source)
    work = Path(args.work)
    inbox = Path(args.inbox)

    print("== 1/4 准备样例 inbox ==")
    if args.skip_export and any(inbox.glob("*.csv")):
        print(f"复用已有 inbox：{inbox}")
    else:
        if work.exists() and not args.fresh:
            raise SystemExit(f"{work} 已存在，重跑请加 --fresh")
        export(source, inbox, days=args.days, force=True)

    print("\n== 2/4 批量导入 ODS ==")
    if work.exists():
        if not args.fresh:
            raise SystemExit(f"{work} 已存在，重跑请加 --fresh")
        _guard_work_dir(work)
    code = ingest_main(["load-dir", "--inbox", str(inbox), "--lake", str(work), "--require-all"])
    if code != 0:
        print("导入失败，演练中止。")
        return code

    print("\n== 3/4 分层加工 + 质量门禁 ==")
    TransformRunner(work).run_all()
    result = run_gate(ParquetLake(work))
    failed = int((~result["passed"]).sum())
    print(f"质量门禁：{len(result) - failed}/{len(result)} 条通过")
    if failed:
        print(result[~result["passed"]][["rule_id", "observed", "bound"]].to_string(index=False))

    print("\n== 4/4 与主湖对账 ==")
    checks = [
        ("dwd_fact_play_event", "count(*)", "播放事件数"),
        ("ads_content_drama_daily", "sum(valid_play_cnt)", "有效播放"),
        ("ads_growth_daily", "sum(dau)", "DAU"),
    ]
    mismatches: list[str] = []
    for table, expr, label in checks:
        ok, lines = _compare(source, work, table, expr, label)
        print(f"  {label}: {'一致' if ok else '存在差异'}")
        mismatches.extend(lines)

    for line in mismatches:
        print(line)
    if failed or mismatches:
        print("\n演练未通过：门禁失败或对账有差异。")
        return 1
    print(f"\n演练通过：13 张表批量导入 → 分层 → 门禁 → 对账全一致（work={work}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

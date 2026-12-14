"""运营报告命令行：一键生成可导出的 HTML / Markdown / JSON。

python -m report.cli --lake data/lake --days 7 --out reports/weekly.html
python -m report.cli --lake data/lake --days 30 --format md
python -m report.cli --lake data/lake --days 7 --format json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from report.builder import build_report, latest_dt
from report.render import render_html, render_markdown
from semantic.cli import _connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运营复盘报告生成")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--today", default=None, help="数据截止日，默认取数据湖最新分区")
    parser.add_argument("--format", choices=["html", "md", "json"], default="html")
    parser.add_argument("--out", default=None, help="输出文件；不填则打印到标准输出")
    args = parser.parse_args(argv)

    if args.days < 1 or args.days > 90:
        print("--days 必须在 1~90 之间")
        return 2

    con = _connect(Path(args.lake))
    try:
        end = args.today or latest_dt(con, date.today().isoformat())
        start = (date.fromisoformat(end) - timedelta(days=args.days - 1)).isoformat()
        report = build_report(con, args.lake, start, end)
    finally:
        con.close()

    if args.format == "json":
        content = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    elif args.format == "md":
        content = render_markdown(report)
    else:
        content = render_html(report)

    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(f"报告已生成：{target.resolve()}")
        print(
            f"区间 {report['meta']['start']} ~ {report['meta']['end']}，"
            f"结论 {len(report['conclusions'])} 条，异常 {report['alerts']['count']} 条"
        )
        return 0

    sys.stdout.write(content)
    if not content.endswith("\n"):
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

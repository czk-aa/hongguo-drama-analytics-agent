"""爆款预测命令行入口。

python -m predict.cli --lake data/lake
python -m predict.cli --lake data/lake --out artifacts/hit_report.json --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from predict.dataset import build_dataset
from predict.model import train_report


def _fmt(value: float | None, digits: int = 4) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="剧集爆款预测")
    parser.add_argument("--lake", default="data/lake")
    parser.add_argument("--feature-days", type=int, default=3, help="用上线后前 N 天做特征")
    parser.add_argument("--label-days", type=int, default=7, help="预测之后 N 天是否进 Top10%")
    parser.add_argument("--top-ratio", type=float, default=0.1, help="爆款定义：播放量前百分之几")
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--out", default=None, help="把完整报告写入 JSON")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    df = build_dataset(
        args.lake,
        feature_days=args.feature_days,
        label_days=args.label_days,
        top_ratio=args.top_ratio,
        end_date=args.end_date,
    )
    report = train_report(df, n_splits=args.folds)

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        ds, cv, base = report["dataset"], report["cv"], report["baseline"]
        task = report["task"]
        print(
            f"爆款预测：{task['feature_window']}表现 -> {task['label_window']}是否进入 "
            f"Top{task['top_ratio']:.0%}（播放量阈值 {task['label_threshold']:,.0f}）"
        )
        print(
            f"样本 {ds['rows']} 部（正样本 {ds['positives']}，占比 {ds['positive_rate']:.1%}），"
            f"特征 {ds['features']} 个，上线批次 {ds['cohorts']} 个"
        )
        print(
            f"{cv['folds']} 折交叉验证：AUC {_fmt(cv['auc'])}"
            f"（折间 ±{_fmt(cv['auc_fold_std'])}），AP {_fmt(cv['ap'])}，"
            f"Top{task['top_ratio']:.0%} 命中率 {cv['precision_at_k']:.1%}、"
            f"召回 {cv['recall_at_k']:.1%}，较随机提升 {_fmt(cv['lift'], 2)} 倍"
        )
        print(
            f"规则基线（{base['rule']}）：命中率 {base['precision_at_k']:.1%}，"
            f"提升 {_fmt(base['lift'], 2)} 倍"
        )
        print("消融实验：")
        for row in report["ablation"]:
            print(
                f"  {row['variant']:<8} 特征 {row['features']:>2} 个  "
                f"AUC {_fmt(row['auc'])}  AP {_fmt(row['ap'])}  "
                f"命中率 {row['precision_at_k']:.1%}"
            )
        cold = report["cold_start"]
        if cold.get("available"):
            print(
                f"冷启动外推（存量剧训练 / 新上线 {cold['test_rows']} 部测试）："
                f"AUC {_fmt(cold['auc'])}，AP {_fmt(cold['ap'])}，"
                f"命中率 {cold['precision_at_k']:.1%}（注意样本小）"
            )
        else:
            print(f"冷启动外推：不可用 —— {cold.get('reason')}")
        print(
            "Top 特征："
            + "、".join(
                f"{item['feature']}({item['importance']:.3f})"
                for item in report["feature_importance"][:8]
            )
        )
        print(f"说明：{report['caveat']}")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
        if not args.as_json:
            print(f"报告已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

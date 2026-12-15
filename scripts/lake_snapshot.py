"""演示数据快照：把查询所需的分层打包成可分享的 zip，免去全量生成。

快照只含 ADS / DWS / 质量结果与 DWD 维度表（事实表动辄上百 MB，查询用不到）。
打包放到 artifacts/（已被 .gitignore 忽略），需要分享时单独发给对方即可。

用法：
    python scripts/lake_snapshot.py pack --lake data/lake --out artifacts/demo_lake.zip
    python scripts/lake_snapshot.py restore --lake data/lake --snapshot artifacts/demo_lake.zip
    python scripts/lake_snapshot.py verify --lake data/lake
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

INCLUDE_LAYERS = ("ads", "dws", "quality")
INCLUDE_DWD_PREFIXES = ("dwd_dim_",)
MANIFEST_NAME = "snapshot_manifest.json"
# 有这些表就足以支撑问答、看板、异常、预测与报告
REQUIRED_TABLES = (
    "ads_growth_daily",
    "ads_content_drama_daily",
    "dws_content_drama_1d",
    "dwd_dim_drama",
)


def collect_files(lake: Path) -> list[Path]:
    """按白名单收集快照文件，顺序稳定便于复现。"""
    files: list[Path] = []
    for layer in INCLUDE_LAYERS:
        base = lake / layer
        if base.is_dir():
            files.extend(sorted(path for path in base.rglob("*") if path.is_file()))
    dwd = lake / "dwd"
    if dwd.is_dir():
        for table in sorted(dwd.iterdir()):
            if table.is_dir() and table.name.startswith(INCLUDE_DWD_PREFIXES):
                files.extend(sorted(path for path in table.rglob("*") if path.is_file()))
    return files


def _table_dirs(files: list[Path], lake: Path) -> dict[str, list[str]]:
    summary: dict[str, set[str]] = {}
    for path in files:
        parts = path.relative_to(lake).parts
        if len(parts) >= 2:
            summary.setdefault(parts[0], set()).add(parts[1])
    return {layer: sorted(tables) for layer, tables in sorted(summary.items())}


def pack(lake: Path, out: Path) -> dict[str, object]:
    files = collect_files(lake)
    if not files:
        raise SystemExit(f"没有可打包的分层：{lake}（先执行 seed）")
    out.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "created_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        "source": str(lake),
        "layers": _table_dirs(files, lake),
        "file_count": len(files),
        "bytes": sum(path.stat().st_size for path in files),
    }
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
        for path in files:
            archive.write(path, path.relative_to(lake).as_posix())
    return {**manifest, "out": str(out), "out_bytes": out.stat().st_size}


def restore(lake: Path, snapshot: Path, force: bool = False) -> int:
    if not snapshot.is_file():
        raise SystemExit(f"快照不存在：{snapshot}")
    if (lake / "ads").exists() and not force:
        raise SystemExit(f"数据湖已存在：{lake}（确认覆盖请加 --force）")
    written = 0
    with zipfile.ZipFile(snapshot) as archive:
        for name in archive.namelist():
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise SystemExit(f"快照包含非法路径：{name}")
            if name == MANIFEST_NAME or name.endswith("/"):
                continue
            target = lake.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as src, target.open("wb") as dst:
                dst.write(src.read())
            written += 1
    return written


def verify(lake: Path) -> dict[str, object]:
    missing: list[str] = []
    present: dict[str, list[str]] = {}
    for table in REQUIRED_TABLES:
        found = None
        for layer in ("ads", "dws", "dwd"):
            candidate = lake / layer / table
            if candidate.is_dir() and any(candidate.rglob("*.parquet")):
                found = layer
                break
        if found is None:
            missing.append(table)
        else:
            present[table] = [found]
    return {"ok": not missing, "lake": str(lake), "missing": missing, "tables": present}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="演示数据湖快照：打包 / 恢复 / 校验")
    sub = parser.add_subparsers(dest="command", required=True)

    pack_parser = sub.add_parser("pack", help="打包快照")
    pack_parser.add_argument("--lake", default="data/lake")
    pack_parser.add_argument("--out", default="artifacts/demo_lake.zip")

    restore_parser = sub.add_parser("restore", help="从快照恢复数据湖")
    restore_parser.add_argument("--lake", default="data/lake")
    restore_parser.add_argument("--snapshot", default="artifacts/demo_lake.zip")
    restore_parser.add_argument("--force", action="store_true")

    verify_parser = sub.add_parser("verify", help="校验数据湖是否可支撑演示")
    verify_parser.add_argument("--lake", default="data/lake")

    args = parser.parse_args(argv)
    if args.command == "pack":
        result = pack(Path(args.lake), Path(args.out))
        print(
            f"已打包 {result['file_count']} 个文件 → {result['out']}"
            f"（{result['out_bytes'] / 1024 / 1024:.1f} MB，压缩后）"
        )
        for layer, tables in (result["layers"] or {}).items():  # type: ignore[union-attr]
            print(f"  {layer}: {len(tables)} 张表")
        return 0
    if args.command == "restore":
        count = restore(Path(args.lake), Path(args.snapshot), force=args.force)
        print(f"已恢复 {count} 个文件到 {args.lake}")
        return 0
    result = verify(Path(args.lake))
    if not result["ok"]:
        print(f"数据湖不完整，缺少：{', '.join(result['missing'])}")  # type: ignore[arg-type]
        return 1
    print(f"数据湖就绪：{args.lake}（{len(result['tables'])} 张关键表）")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())

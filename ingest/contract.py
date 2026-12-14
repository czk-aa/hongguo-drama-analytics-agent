"""ODS 接入契约：字段、类型、主键、分区校验。

契约不是拍脑袋写的，是从现有 ODS 物理 schema 反推冻结的（ingest/ods_contract.yaml），
所以"导入成功"意味着下游 DWD/DWS/ADS 的 SQL 一定能读到字段，不会到加工阶段才炸。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

CONTRACT_PATH = Path(__file__).resolve().parent / "ods_contract.yaml"
VALID_TYPES = {"string", "int", "float", "date", "datetime"}


@dataclass(frozen=True)
class TableSpec:
    name: str
    description: str
    partition: str | None
    primary_key: tuple[str, ...]
    required: tuple[str, ...]
    columns: dict[str, str]


@dataclass
class ValidationReport:
    table: str
    rows: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def lines(self) -> list[str]:
        out = [f"{self.table}: {self.rows} 行，错误 {len(self.errors)}，警告 {len(self.warnings)}"]
        out.extend(f"  [error] {msg}" for msg in self.errors)
        out.extend(f"  [warn]  {msg}" for msg in self.warnings)
        return out


def load_contract(path: str | Path | None = None) -> dict[str, TableSpec]:
    doc = yaml.safe_load(Path(path or CONTRACT_PATH).read_text(encoding="utf-8")) or {}
    tables: dict[str, TableSpec] = {}
    for name, item in doc.get("tables", {}).items():
        columns = item.get("columns") or {}
        unknown = sorted(set(columns.values()) - VALID_TYPES)
        if unknown:
            raise ValueError(f"{name} 存在未知类型 {unknown}")
        tables[name] = TableSpec(
            name=name,
            description=item.get("description", ""),
            partition=item.get("partition"),
            primary_key=tuple(item.get("primary_key") or ()),
            required=tuple(item.get("required") or ()),
            columns=columns,
        )
    if not tables:
        raise ValueError(f"{path or CONTRACT_PATH} 未定义任何表")
    return tables


def read_source(source: str | Path) -> pd.DataFrame:
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"找不到导入文件：{path}")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    if suffix in {".json", ".jsonl"}:
        return pd.read_json(path, orient="records", dtype=str)
    raise ValueError(f"不支持的文件类型 {suffix}，只支持 .csv / .json / .jsonl")


def _cast_column(df: pd.DataFrame, name: str, logical: str, report: ValidationReport) -> pd.Series:
    series = df[name]
    if logical == "string":
        return series.astype("string").str.strip()
    if logical == "int":
        converted = pd.to_numeric(series, errors="coerce")
        bad = series.notna() & converted.isna()
        if bad.any():
            report.errors.append(
                f"{name} 有 {int(bad.sum())} 行无法解析为整数（示例：{series[bad].head(3).tolist()}）"
            )
        return converted.round().astype("Int64")
    if logical == "float":
        converted = pd.to_numeric(series, errors="coerce")
        bad = series.notna() & converted.isna()
        if bad.any():
            report.errors.append(
                f"{name} 有 {int(bad.sum())} 行无法解析为数值（示例：{series[bad].head(3).tolist()}）"
            )
        return converted.astype("Float64")
    if logical == "date":
        converted = pd.to_datetime(series, errors="coerce")
        bad = series.notna() & converted.isna()
        if bad.any():
            report.errors.append(
                f"{name} 有 {int(bad.sum())} 行不是合法日期（示例：{series[bad].head(3).tolist()}）"
            )
        return converted.dt.date
    if logical == "datetime":
        converted = pd.to_datetime(series, errors="coerce")
        bad = series.notna() & converted.isna()
        if bad.any():
            report.errors.append(
                f"{name} 有 {int(bad.sum())} 行不是合法时间（示例：{series[bad].head(3).tolist()}）"
            )
        return converted
    return series


def validate_frame(df: pd.DataFrame, spec: TableSpec) -> tuple[pd.DataFrame, ValidationReport]:
    """校验并规范化一帧数据。返回标准化后的 DataFrame 与报告，报告 ok 才能落湖。"""
    report = ValidationReport(table=spec.name, rows=len(df))
    if df.empty:
        report.errors.append("文件为空，没有可导入的行")
        return df, report

    df = df.copy()
    df.columns = [str(col).strip() for col in df.columns]

    missing = [col for col in spec.columns if col not in df.columns]
    if missing:
        report.errors.append(f"缺少字段 {missing}；契约要求 {list(spec.columns)}")
        return df, report

    extra = [col for col in df.columns if col not in spec.columns]
    if extra:
        report.warnings.append(f"忽略契约外字段 {extra}")
        df = df.drop(columns=extra)

    normalized = pd.DataFrame(index=df.index)
    for name, logical in spec.columns.items():
        normalized[name] = _cast_column(df, name, logical, report)

    null_required = [col for col in spec.required if normalized[col].isna().any()]
    if null_required:
        report.errors.append(f"必填字段存在空值 {null_required}")

    pk = [col for col in spec.primary_key if col in normalized.columns]
    if pk:
        duplicated = int(normalized.duplicated(subset=pk).sum())
        if duplicated:
            samples = (
                normalized.loc[normalized.duplicated(subset=pk), pk].head(3).to_dict("records")
            )
            report.errors.append(f"主键 {pk} 重复 {duplicated} 行（示例：{samples}）")

    time_col = next(
        (col for col in ("event_time", "order_time", "start_time") if col in normalized.columns),
        None,
    )
    if spec.partition and time_col:
        both = normalized[[spec.partition, time_col]].dropna()
        if not both.empty:
            mismatch = int((both[spec.partition] != pd.to_datetime(both[time_col]).dt.date).sum())
            if mismatch:
                report.warnings.append(f"{spec.partition} 与 {time_col} 的日期不一致 {mismatch} 行")

    return normalized, report


def validate_source(source: str | Path, spec: TableSpec) -> tuple[pd.DataFrame, ValidationReport]:
    return validate_frame(read_source(source), spec)


def template_rows(contract: dict[str, TableSpec]) -> dict[str, list[str]]:
    """生成导入模板的表头，方便对方按列导出。"""
    return {name: list(spec.columns) for name, spec in contract.items()}

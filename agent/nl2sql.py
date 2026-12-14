"""NL2SQL 管线：schema 检索 -> 生成 -> SQLGuard -> 执行 -> 报错回灌自修复。

只在"指标字典覆盖不到"的临时取数场景启用。三条硬约束写进 prompt 并由
SQLGuard 二次强制：只读、必须限定 dt、必须带 LIMIT。

schema 检索的意义不只是省 token：把 8 张表的 60+ 字段全塞进 prompt，模型
很容易幻觉出不存在的列；召回 Top-3 表后再生成，合法率高一个量级。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from agent.llm import LLM

CATALOG_PATH = Path(__file__).resolve().parent.parent / "semantic" / "catalog.yaml"

SYSTEM_PROMPT = """你是红果短剧数据分析平台的数据工程师，把业务问题翻译成一条 DuckDB SQL。

硬性约束（违反会被自动拦截）：
1. 只能查询 ads_ 或 dws_ 开头的表，只能写一条 SELECT，禁止 SELECT *
2. 必须限定分区：WHERE dt BETWEEN DATE 'start' AND DATE 'end'；数据截止日 {today}
3. 必须带 LIMIT，且不超过 5000
4. 比率一律用 分子/分母 现算，禁止对已算好的比率列求平均
5. 列名只能用给定 schema 里出现过的字段，不要臆造
6. 只输出 SQL 本身，不要解释、不要 markdown 代码块
"""


@dataclass(frozen=True)
class SchemaHit:
    table: str
    comment: str
    columns: tuple[tuple[str, str], ...]
    score: int

    @property
    def ddl(self) -> str:
        cols = "\n".join(f"  {name} -- {desc}" for name, desc in self.columns)
        return f"-- {self.comment}\n{self.table}(\n{cols}\n)"


@lru_cache(maxsize=1)
def _catalog() -> tuple[dict[str, Any], ...]:
    doc = yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8")) or {}
    return tuple(doc.get("tables", []))


def _ngrams(text: str, sizes: tuple[int, ...] = (2, 3)) -> set[str]:
    grams: set[str] = set()
    for size in sizes:
        for i in range(len(text) - size + 1):
            piece = text[i : i + size]
            if all("\u4e00" <= ch <= "\u9fa5" or ch.isalnum() for ch in piece):
                grams.add(piece)
    return grams


def retrieve_schema(question: str, top_k: int = 3) -> tuple[SchemaHit, ...]:
    """按字面重合度召回最相关的表：字段名命中权重最高，其次描述文本。"""
    q = question.lower()
    grams = _ngrams(q)
    scored: list[SchemaHit] = []
    for table in _catalog():
        name = table["table"]
        comment = table.get("comment", "")
        cols = tuple((c["name"], c.get("desc", "")) for c in table["columns"])
        score = 0
        for col_name, desc in cols:
            if col_name.lower() in q:
                score += 3
            score += len(grams & _ngrams(f"{col_name} {desc}"))
        score += len(grams & _ngrams(name.replace("_", " ") + " " + comment))
        scored.append(SchemaHit(name, comment, cols, score))
    scored.sort(key=lambda h: (-h.score, h.table))
    return tuple(scored[:top_k])


def build_prompt(
    question: str, hits: tuple[SchemaHit, ...], today: str, start: str, end: str
) -> str:
    schema = "\n\n".join(hit.ddl for hit in hits)
    return (
        f"可用表结构：\n{schema}\n\n"
        f"建议统计区间：{start} ~ {end}\n"
        f"业务问题：{question}\n\n"
        "请输出一条 SQL。"
    )


def build_repair_prompt(question: str, sql: str, error: str) -> str:
    return (
        f"上一个 SQL 没通过校验/执行失败。\n问题：{question}\n原 SQL：\n{sql}\n"
        f"错误信息：{error}\n请只输出修正后的 SQL。"
    )


def strip_fences(text: str) -> str:
    """模型常带 ```sql 包裹或前置解释，这里统一剥掉，只留 SQL。"""
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"```$", "", text).strip()
    match = re.search(r"(?is)\b(with|select)\b", text)
    if match:
        text = text[match.start() :]
    return text.strip().rstrip(";").strip()


def generate_sql(
    llm: LLM,
    question: str,
    hits: tuple[SchemaHit, ...],
    today: str,
    start: str,
    end: str,
) -> str:
    prompt = build_prompt(question, hits, today, start, end)
    return strip_fences(llm.complete(prompt, system=SYSTEM_PROMPT.format(today=today)))


def repair_sql(llm: LLM, question: str, sql: str, error: str) -> str:
    return strip_fences(llm.complete(build_repair_prompt(question, sql, error)))

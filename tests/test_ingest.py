"""真实数据导入器测试：契约完整性、校验规则、落湖分区与命令退出码。"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from ingest.cli import main
from ingest.contract import load_contract, validate_source

CHANNEL_HEADER = "channel_id,channel_name,channel_type,volume_weight\n"
PLAY_HEADER = (
    "event_id,user_id,drama_id,episode_no,event_time,play_duration,position_end,"
    "is_finish,is_skip,channel_id,device_type,province,dt\n"
)


def _write(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def test_contract_covers_all_ods_tables() -> None:
    contract = load_contract()
    assert len(contract) == 13
    assert contract["ods_play_event"].primary_key == ("event_id",)
    assert contract["ods_play_event"].partition == "dt"
    assert contract["ods_drama"].partition is None
    assert "event_id" in contract["ods_play_event"].required


def test_template_has_all_headers(tmp_path: Path) -> None:
    out = tmp_path / "templates"
    assert main(["template", "--out", str(out)]) == 0
    files = sorted(p.name for p in out.glob("*.csv"))
    assert len(files) == 13
    header = (out / "ods_play_event.csv").read_text(encoding="utf-8").strip().split(",")
    assert header == list(load_contract()["ods_play_event"].columns)


def test_load_dimension_table(tmp_path: Path) -> None:
    lake = tmp_path / "lake"
    source = _write(
        tmp_path, "channel.csv", CHANNEL_HEADER + "1,信息流,feed,0.46\n2,搜索,search,0.09\n"
    )

    assert (
        main(["load", "--table", "ods_channel", "--source", str(source), "--lake", str(lake)]) == 0
    )

    target = lake / "ods" / "ods_channel" / "snapshot" / "part-0.parquet"
    assert target.exists()
    rows = (
        duckdb.connect()
        .execute(f"SELECT count(*) FROM read_parquet('{target.as_posix()}')")
        .fetchone()
    )
    assert rows[0] == 2


def test_load_fact_table_partitions_by_dt(tmp_path: Path) -> None:
    lake = tmp_path / "lake"
    body = (
        PLAY_HEADER
        + "e1,1,10,1,2026-12-01 10:00:00,30,12,1,0,3,Android,广东,2026-12-01\n"
        + "e2,2,10,2,2026-12-01 11:00:00,20,8,0,0,3,iOS,江苏,2026-12-01\n"
        + "e3,3,11,1,2026-12-02 09:00:00,5,2,0,1,1,Android,浙江,2026-12-02\n"
    )
    source = _write(tmp_path, "play.csv", body)

    assert (
        main(["load", "--table", "ods_play_event", "--source", str(source), "--lake", str(lake)])
        == 0
    )

    partitions = sorted(p.name for p in (lake / "ods" / "ods_play_event").glob("dt=*"))
    assert partitions == ["dt=2026-12-01", "dt=2026-12-02"]
    pattern = (lake / "ods" / "ods_play_event" / "**" / "*.parquet").as_posix()
    total = (
        duckdb.connect()
        .execute(f"SELECT count(*) FROM read_parquet('{pattern}', hive_partitioning=true)")
        .fetchone()[0]
    )
    assert total == 3


def test_load_accepts_json_records(tmp_path: Path) -> None:
    lake = tmp_path / "lake"
    records = [
        {"channel_id": 1, "channel_name": "信息流", "channel_type": "feed", "volume_weight": 0.46}
    ]
    source = tmp_path / "channel.json"
    source.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")

    assert (
        main(["load", "--table", "ods_channel", "--source", str(source), "--lake", str(lake)]) == 0
    )
    assert (lake / "ods" / "ods_channel" / "snapshot").exists()


def test_missing_column_is_rejected(tmp_path: Path) -> None:
    source = _write(
        tmp_path,
        "play.csv",
        PLAY_HEADER.replace(",dt\n", "\n")
        + "e1,1,10,1,2026-12-01 10:00:00,30,12,1,0,3,Android,广东\n",
    )
    _, report = validate_source(source, load_contract()["ods_play_event"])
    assert not report.ok
    assert any("缺少字段" in msg for msg in report.errors)

    lake = tmp_path / "lake"
    assert (
        main(["load", "--table", "ods_play_event", "--source", str(source), "--lake", str(lake)])
        == 1
    )
    assert not (lake / "ods" / "ods_play_event").exists()


def test_duplicate_primary_key_is_rejected(tmp_path: Path) -> None:
    source = _write(
        tmp_path,
        "play.csv",
        PLAY_HEADER
        + "e1,1,10,1,2026-12-01 10:00:00,30,12,1,0,3,Android,广东,2026-12-01\n"
        + "e1,2,10,2,2026-12-01 11:00:00,20,8,0,0,3,iOS,江苏,2026-12-01\n",
    )
    _, report = validate_source(source, load_contract()["ods_play_event"])
    assert not report.ok
    assert any("主键" in msg for msg in report.errors)


def test_invalid_date_is_rejected(tmp_path: Path) -> None:
    source = _write(tmp_path, "channel.csv", CHANNEL_HEADER)
    play = _write(
        tmp_path,
        "play.csv",
        PLAY_HEADER + "e1,1,10,1,2026-12-01 10:00:00,30,12,1,0,3,Android,广东,2026-13-01\n",
    )
    assert source.exists()
    _, report = validate_source(play, load_contract()["ods_play_event"])
    assert not report.ok
    assert any("不是合法日期" in msg for msg in report.errors)


def test_unknown_table_returns_usage_error(tmp_path: Path) -> None:
    source = _write(tmp_path, "x.csv", CHANNEL_HEADER)
    assert (
        main(["load", "--table", "ods_not_exist", "--source", str(source), "--lake", str(tmp_path)])
        == 2
    )


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    source = _write(tmp_path, "channel.csv", CHANNEL_HEADER)
    _, report = validate_source(source, load_contract()["ods_channel"])
    assert not report.ok
    assert any("文件为空" in msg for msg in report.errors)


@pytest.mark.parametrize("table", ["ods_user", "ods_drama", "ods_episode"])
def test_dimension_tables_have_no_partition(table: str) -> None:
    contract = load_contract()
    assert contract[table].partition is None
    assert contract[table].primary_key

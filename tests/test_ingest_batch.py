"""批量导入与样例导出：整批校验、半批不落湖、分区导出。"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ingest.cli import main
from scripts.export_ingest_sample import export

CHANNEL_HEADER = "channel_id,channel_name,channel_type,volume_weight\n"
PLAY_HEADER = (
    "event_id,user_id,drama_id,episode_no,event_time,play_duration,position_end,"
    "is_finish,is_skip,channel_id,device_type,province,dt\n"
)


def _write(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def _inbox(tmp_path: Path, play_rows: str) -> Path:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    _write(inbox / "ods_channel.csv", CHANNEL_HEADER + "1,信息流,feed,0.46\n2,搜索,search,0.09\n")
    _write(inbox / "ods_play_event.csv", PLAY_HEADER + play_rows)
    _write(inbox / "readme.txt", "忽略我")
    return inbox


PLAY_ROWS = (
    "e1,1,10,1,2026-01-01 10:00:00,120,120,1,0,1,android,北京,2026-01-01\n"
    "e2,2,10,1,2026-01-01 11:00:00,30,30,0,1,1,ios,上海,2026-01-01\n"
    "e3,3,11,1,2026-01-02 09:00:00,90,90,0,0,2,android,广州,2026-01-02\n"
)


def test_load_dir_writes_all_tables(tmp_path) -> None:
    inbox = _inbox(tmp_path, PLAY_ROWS)
    lake = tmp_path / "lake"

    assert main(["load-dir", "--inbox", str(inbox), "--lake", str(lake)]) == 0

    assert (lake / "ods" / "ods_channel" / "snapshot" / "part-0.parquet").exists()
    parts = sorted(p.name for p in (lake / "ods" / "ods_play_event").glob("dt=*"))
    assert parts == ["dt=2026-01-01", "dt=2026-01-02"]
    rows = (
        duckdb.connect()
        .execute(
            f"SELECT count(*) FROM read_parquet('{(lake / 'ods' / 'ods_play_event' / '**' / '*.parquet').as_posix()}', hive_partitioning=true)"
        )
        .fetchone()[0]
    )
    assert rows == 3


def test_load_dir_dry_run_writes_nothing(tmp_path) -> None:
    inbox = _inbox(tmp_path, PLAY_ROWS)
    lake = tmp_path / "lake"

    assert main(["load-dir", "--inbox", str(inbox), "--lake", str(lake), "--dry-run"]) == 0
    assert not (lake / "ods").exists()


def test_load_dir_rejects_whole_batch_on_bad_table(tmp_path) -> None:
    # 少 required 列 event_id，校验应整批拒绝
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    _write(inbox / "ods_channel.csv", CHANNEL_HEADER + "1,信息流,feed,0.46\n")
    _write(
        inbox / "ods_play_event.csv",
        "user_id,drama_id,dt\n1,10,2026-01-01\n",
    )
    lake = tmp_path / "lake"

    assert main(["load-dir", "--inbox", str(inbox), "--lake", str(lake)]) == 1
    assert not (lake / "ods").exists()


def test_load_dir_require_all(tmp_path) -> None:
    inbox = _inbox(tmp_path, PLAY_ROWS)
    lake = tmp_path / "lake"
    assert main(["load-dir", "--inbox", str(inbox), "--lake", str(lake), "--require-all"]) == 1
    assert not (lake / "ods").exists()


def test_load_dir_missing_inbox(tmp_path) -> None:
    assert main(["load-dir", "--inbox", str(tmp_path / "nope"), "--lake", str(tmp_path)]) == 2


def _parquet(path, columns: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(columns), path)


@pytest.fixture()
def mini_lake(tmp_path: Path) -> Path:
    lake = tmp_path / "lake"
    _parquet(
        lake / "ods" / "ods_channel" / "snapshot" / "part-0.parquet",
        {"channel_id": [1, 2], "channel_name": ["信息流", "搜索"]},
    )
    for dt in ("2026-01-01", "2026-01-02", "2026-01-03"):
        _parquet(
            lake / "ods" / "ods_play_event" / f"dt={dt}" / "part-0.parquet",
            {"event_id": [f"{dt}-1"], "user_id": [1]},
        )
    return lake


def test_export_sample_keeps_recent_partitions(mini_lake: Path, tmp_path: Path) -> None:
    out = tmp_path / "inbox"
    summary = export(mini_lake, out, days=2, force=True)

    assert summary["ods_channel"] == 2
    assert summary["ods_play_event"] == 2
    play = pd.read_csv(out / "ods_play_event.csv")
    assert sorted(play["dt"].unique()) == ["2026-01-02", "2026-01-03"]
    assert (out / "ods_channel.csv").exists()


def test_export_sample_refuses_overwrite(mini_lake: Path, tmp_path: Path) -> None:
    out = tmp_path / "inbox"
    export(mini_lake, out, days=1, force=True)
    with pytest.raises(SystemExit):
        export(mini_lake, out, days=1)

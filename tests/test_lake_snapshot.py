"""演示快照工具的打包 / 恢复 / 校验。"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from scripts import lake_snapshot as snapshot


def _write_parquet(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"dt": ["2026-01-01"], "value": [1.0]}), path)


@pytest.fixture()
def lake(tmp_path: Path) -> Path:
    root = tmp_path / "lake"
    _write_parquet(root / "ads" / "ads_growth_daily" / "dt=2026-01-01" / "part-0.parquet")
    _write_parquet(root / "ads" / "ads_content_drama_daily" / "part-0.parquet")
    _write_parquet(root / "dws" / "dws_content_drama_1d" / "part-0.parquet")
    _write_parquet(root / "dwd" / "dwd_dim_drama" / "part-0.parquet")
    # 事实表体积大且查询用不到，必须被排除
    _write_parquet(root / "dwd" / "dwd_fact_play_event" / "part-0.parquet")
    _write_parquet(root / "quality" / "dq_results.parquet")
    (root / "ads" / "ads_growth_daily" / "_SUCCESS").write_text("", encoding="utf-8")
    return root


def test_pack_excludes_fact_tables(lake: Path, tmp_path: Path) -> None:
    out = tmp_path / "demo_lake.zip"
    result = snapshot.pack(lake, out)

    names = zipfile.ZipFile(out).namelist()
    assert snapshot.MANIFEST_NAME in names
    assert "ads/ads_growth_daily/dt=2026-01-01/part-0.parquet" in names
    assert "dwd/dwd_dim_drama/part-0.parquet" in names
    assert "quality/dq_results.parquet" in names
    assert not any("dwd_fact_play_event" in name for name in names)
    assert result["file_count"] == len(names) - 1
    assert result["layers"]["ads"] == ["ads_content_drama_daily", "ads_growth_daily"]


def test_pack_rejects_empty_lake(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        snapshot.pack(tmp_path / "empty", tmp_path / "out.zip")


def test_restore_and_verify(lake: Path, tmp_path: Path) -> None:
    out = tmp_path / "demo_lake.zip"
    snapshot.pack(lake, out)
    target = tmp_path / "restored"

    count = snapshot.restore(target, out)

    assert count > 0
    assert (target / "ads" / "ads_content_drama_daily" / "part-0.parquet").is_file()
    assert not (target / "dwd" / "dwd_fact_play_event").exists()
    assert snapshot.verify(target)["ok"] is True


def test_restore_refuses_existing_lake(lake: Path, tmp_path: Path) -> None:
    out = tmp_path / "demo_lake.zip"
    snapshot.pack(lake, out)
    snapshot.restore(tmp_path / "restored", out, force=True)
    with pytest.raises(SystemExit):
        snapshot.restore(tmp_path / "restored", out)


def test_verify_reports_missing_tables(tmp_path: Path) -> None:
    result = snapshot.verify(tmp_path / "empty")
    assert result["ok"] is False
    assert "ads_growth_daily" in result["missing"]


def test_cli_exit_codes(lake: Path, tmp_path: Path) -> None:
    assert snapshot.main(["pack", "--lake", str(lake), "--out", str(tmp_path / "a.zip")]) == 0
    assert snapshot.main(["verify", "--lake", str(lake)]) == 0
    assert snapshot.main(["verify", "--lake", str(tmp_path / "empty")]) == 1

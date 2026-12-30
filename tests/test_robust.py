"""A match survives what the reader cannot follow: item trees that fail, a zip inside the bundle's zip."""

from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace

import zstandard

from heat3d_ext_r6 import cli, heat3d_check, items, output, rec, round as rnd
from test_rec import _body, _header


def _rec_bytes() -> bytes:
    return _header() + zstandard.ZstdCompressor().compress(_body())


def test_a_failing_item_tree_costs_only_the_use_rows(tmp_path, monkeypatch, capsys):
    f = tmp_path / "Match-R01.rec"
    f.write_bytes(_rec_bytes())

    def broken(*_a, **_k):
        raise KeyError("no slot")

    monkeypatch.setattr(items, "read", broken)
    rd = rnd.read_round(rec.read(f))
    assert rd.uses == [] and rd.map == "Clubhouse"
    assert "item uses not read" in capsys.readouterr().err


def test_a_zip_inside_the_bundle(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("2. A VS B/Match-2026-01-01_00-00-00-1/Match-2026-01-01_00-00-00-1-R01.rec", _rec_bytes())
    bundle = tmp_path / "bundle.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("2. A VS B.zip", inner.getvalue())
    out = tmp_path / "out"
    assert cli.main([str(bundle), "-o", str(out), "--loose"]) == 0
    table = next(out.glob("Clubhouse/Clubhouse_*.parquet"))  # <Map>/<Map>_<Mode>_<Type>_..._<id>
    assert table.with_name(table.name.split(".")[0] + ".match.json").is_file()


def test_a_round_that_cannot_be_read_makes_the_match_incomplete(tmp_path, capsys):
    (tmp_path / "Match-2026-01-01_00-00-00-1-R01.rec").write_bytes(_rec_bytes())
    (tmp_path / "Match-2026-01-01_00-00-00-1-R02.rec").write_bytes(b"not a round")
    table = cli.convert(sorted(tmp_path.glob("*.rec")), tmp_path / "out", loose=True)
    doc = json.loads(table.with_name(table.name.split(".")[0] + ".match.json").read_text(encoding="utf-8"))
    assert doc["skipped_files"] == ["Match-2026-01-01_00-00-00-1-R02.rec"]
    verdict = heat3d_check.read(table)
    assert verdict["verdict"] == "incomplete" and verdict == doc["selfCheck"]["check"]


def test_the_player_who_recorded_it_is_named():
    def of(**head):
        players = [{"playerid": "11", "playername": "alpha"}, {"playerid": "12", "playername": "bravo"}]
        return output.recorder(SimpleNamespace(rec=SimpleNamespace(header=head, header_players=players)))

    assert of(recordingplayerid="12", isspectator="0") == {"recorder": "bravo"}
    assert of(recordingplayerid="12", isspectator="1") == {} and of(recordingplayerid="99") == {}

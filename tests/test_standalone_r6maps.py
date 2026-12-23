"""The maps side of the standalone spec on a synthetic installation (tiny fake files, no game data)."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from heat3d_ext_r6 import standalone_spec
from heat3d_ext_r6.app import entry, update
from heat3d_ext_r6.app import spec as app_spec
from heat3d_ext_r6.maps import mapexport


def glb(payload: bytes = b"") -> bytes:
    """A whole glTF 2.0 binary carrying `payload` (the app refuses an empty or broken .glb)."""
    js = b'{"asset":{"version":"2.0"}}' + b" " * 1
    b = payload + b"\0" * (-len(payload) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(b), 0x004E4942) + b
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "appdata"))
    monkeypatch.setenv("HEAT3D_LEVELS", str(tmp_path / "levels"))
    monkeypatch.setenv("HEAT3D_NO_UPDATE", "1")
    monkeypatch.delenv("HEAT3D_OODLE", raising=False)
    monkeypatch.delenv("HEAT3D_R6_GAME", raising=False)
    update.AUTO_THIS_RUN = False


def install(tmp_path: Path) -> Path:
    game = tmp_path / "game"
    game.mkdir()
    for name in ("datapc64_pvp04_clubhouse.forge", "datapc64_pvp08_bank.forge",
                 "datapc64_pvp08_bank_bnk_0.forge", "datapc64_merged_bnk_mesh.forge"):
        (game / name).write_bytes(name.encode())
    (game / "oo2core_9_win64.dll").write_bytes(b"MZ")
    return game


def run(*argv, capsys):
    code = entry.main(standalone_spec.SPEC, list(argv))
    return code, capsys.readouterr().out


def test_find_and_maps(tmp_path):
    game = install(tmp_path)
    g = standalone_spec.SPEC.games[0]
    assert g.find(None) is None  # nothing is searched for
    assert g.find(str(tmp_path / "empty")) is None
    assert g.find(str(game)) == game
    maps = g.maps(game)
    assert [(m.id, m.title) for m in maps] == [("r6_Clubhouse", "Clubhouse"), ("r6_Bank", "Bank")]
    bank = next(m for m in maps if m.title == "Bank")
    assert [p.name for p in bank.sources] == ["datapc64_pvp08_bank.forge"]  # mesh banks are not a map


def test_install_that_gains_a_map(tmp_path, monkeypatch, capsys):
    game = install(tmp_path)
    calls = []

    def fake_map(argv):
        key, out = argv[0], Path(argv[argv.index("--out") + 1])
        assert argv[argv.index("--oodle") + 1] == str(game / "oo2core_9_win64.dll")
        name = mapexport.ARCHIVE_MAPS[key]
        out.mkdir(parents=True, exist_ok=True)
        (out / (mapexport.file_stem(name) + ".glb")).write_bytes(glb(b"x"))
        (out / (mapexport.file_stem(name) + ".json")).write_bytes(b"x")
        calls.append(key)
        return 0

    monkeypatch.setattr(mapexport, "main", fake_map)
    app_spec.save_settings("heat3d-r6", {"games": {"r6siege": str(game)}})
    _, out = run("--check", "--json", capsys=capsys)
    checks = {c["id"]: c["ok"] for c in json.loads(out)["checks"]}
    assert checks["game:r6siege"] and checks["oodle"]

    code, out = run("extract", "--new", "--progress-json", capsys=capsys)
    assert code == 0 and json.loads(out.splitlines()[-1]) == {"event": "done", "ok": 2, "failed": 0}
    assert sorted(calls) == ["pvp04_clubhouse", "pvp08_bank"]

    (game / "datapc64_pvp10_chalet.forge").write_bytes(b"chalet")
    _, out = run("status", "--json", capsys=capsys)
    states = {m["id"]: m["state"] for m in json.loads(out)["games"][0]["maps"]}
    assert states == {"r6_Bank": "current", "r6_Clubhouse": "current", "r6_Chalet": "new"}
    man = json.loads((tmp_path / "levels" / "r6siege" / ".heat3d-extract.json").read_text())
    assert man["entries"]["r6_Bank"]["outputs"] == ["r6siege/r6_Bank.glb", "r6siege/r6_Bank.json"]


def test_no_oodle_is_a_failed_check(tmp_path, capsys):
    game = install(tmp_path)
    (game / "oo2core_9_win64.dll").unlink()
    app_spec.save_settings("heat3d-r6", {"games": {"r6siege": str(game)}})
    _, out = run("--check", "--json", capsys=capsys)
    checks = {c["id"]: c for c in json.loads(out)["checks"]}
    assert checks["game:r6siege"]["ok"] and not checks["oodle"]["ok"]


def test_the_old_maps_programs_folder_and_levels_carry_over(tmp_path, capsys):
    """A game folder chosen in heat3d-r6-maps (before 0.8.0) is read, and the levels it built are known: current
    from the version that writes them as they are now, to be extracted again from an older one."""
    game = install(tmp_path)
    app_spec.save_settings("heat3d-r6-maps", {"games": {"r6siege": str(game)}})
    assert standalone_spec.SPEC.games[0].find(None) == game
    out = tmp_path / "levels" / "r6siege"
    out.mkdir(parents=True)
    from heat3d_ext_r6.app import manifest

    m = manifest.Manifest(out, "heat3d-r6-maps")
    bank = next(x for x in standalone_spec.SPEC.games[0].maps(game) if x.title == "Bank")
    (out / (bank.id + ".glb")).write_bytes(glb(b"x"))
    (out / (bank.id + ".json")).write_bytes(b"x")
    for version, state in (("0.3.0", "outdated"), ("0.16.1", "current")):
        m.record(game, bank, [out / (bank.id + ".glb"), out / (bank.id + ".json")], version, None, tmp_path / "levels")
        m.save()
        _, text = run("status", "--json", capsys=capsys)
        states = {x["id"]: x["state"] for x in json.loads(text)["games"][0]["maps"]}
        assert states == {"r6_Bank": state, "r6_Clubhouse": "new"}
    app_spec.save_settings("heat3d-r6", {"games": {"r6siege": str(tmp_path / "elsewhere")}})
    assert standalone_spec.SPEC.games[0].find(None) is None  # this program's own choice comes first


def test_a_replay_folder_needs_no_oodle(tmp_path, capsys):
    """A folder with the replays only: found, and the maps' checks are not asked of it."""
    game = tmp_path / "replays-only"
    (game / "MatchReplay").mkdir(parents=True)
    app_spec.save_settings("heat3d-r6", {"games": {"r6siege": str(game)}})
    _, out = run("--check", "--json", capsys=capsys)
    checks = {c["id"]: c["ok"] for c in json.loads(out)["checks"]}
    assert checks["game:r6siege"] and "oodle" not in checks


def test_both_old_commands_are_tools_of_the_program():
    spec = standalone_spec.SPEC
    assert spec.id == "heat3d-r6" and set(spec.tools) == {"heat3d-r6-replay", "heat3d-r6-maps"}
    tomllib = pytest.importorskip("tomllib")

    scripts = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts == spec.tools

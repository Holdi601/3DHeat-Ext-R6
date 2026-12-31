"""What an object is by the type of its create packet, and who used an item that hangs in another's inventory."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from heat3d_ext_r6 import catalog, game, items, output, things
from heat3d_ext_r6.maps import gadgets
from heat3d_ext_r6.round import Player, right_users


def _create(head: int, type_id: int, parts: int) -> bytes:
    """A create packet's data, its components before its type; 2024's packets have 4 bytes more before them."""
    body = things.CREATE + b"\x11" * ((53 if head == 12 else 57) - 4)
    return body + struct.pack("<I", parts) + b"\x22" * (4 * parts) + struct.pack("<Q", type_id) + b"\x00" * 9


def test_the_type_is_read_behind_the_components_in_both_packet_heads():
    for head in (12, 10):
        for parts in (0, 3, 17):
            data = _create(head, 0x5E00001234, parts)
            assert things.type_of(b"xx" + data, 2, len(data), head) == 0x5E00001234


def test_a_packet_cut_short_or_of_another_layout_has_no_type():
    data = _create(12, 0x5E00001234, 3)
    assert things.type_of(data, 0, 60, 12) is None
    assert things.type_of(_create(12, 0x5E00001234, 0)[:53] + struct.pack("<I", 9999) + bytes(40), 0, 97, 12) is None


@pytest.fixture
def table(tmp_path, monkeypatch):
    """This PC's table, made up: written as `gadgets --names` writes it, read as the replay reader reads it."""
    path = tmp_path / "r6-things.json"

    def write(defs, bodies):
        path.write_text(json.dumps(gadgets.things_table(defs, bodies)), encoding="utf-8")
        _forget()

    monkeypatch.setenv("HEAT3D_R6_THINGS", str(path))
    _forget()
    yield write
    monkeypatch.undo()
    _forget()


def _forget():
    for f in (things._table, things._named, things._bodies, things.thing, things.operators_of):
        f.cache_clear()


def test_this_pcs_table_names_items_and_bodies(table):
    assert things.thing(5) is None and things.body_operator(9) is None  # no table: gadgets go by how they moved
    table({5: ("Claymore", "Ash", 1), 6: ("Claymore", "", 1)}, {9: "Ash"})
    assert things.thing(5) == things.Thing(5, "Claymore", "Ash", "") and things.thing(6).operator == ""
    assert things.operators_of("Claymore") == {"Ash"} and things.body_operator(9) == "Ash"
    assert things.thing(1) is None and things.thing(None) is None


def test_what_gadgets_make_is_named_after_items_and_operators_of_the_catalogue():
    names = {d.get("name") for d in catalog.data()["items"].values()}
    for item, op, role in things.SPAWNS.values():
        assert item in names and op in set(game.OPERATORS.values()) and role


def test_no_table_of_the_games_records_is_shipped():
    root = Path(things.__file__).parent
    assert not list(root.rglob("*things*.json"))


def _of(name: str) -> int:
    return next(int(k) for k, d in catalog.data()["items"].items() if d.get("name") == name)


def test_a_use_goes_to_the_player_whose_copy_of_the_item_appeared(table):
    table({1: ("Black Eye", "Valkyrie", 1)}, {})
    eye, nitro = _of("Black Eye"), _of("Nitro Cell")
    a = Player("a", 1, operator="Valkyrie")
    b = Player("b", 1, operator="Warden", item_objects=[(5, nitro)])
    known = {70: things.Thing(1, "Black Eye", "Valkyrie", ""), 71: things.Thing(2, "Impact Grenade", "Valkyrie", "")}
    tracks = {70: [(1000, 0.0, 0.0, 0.0, 0.0, 0, 0)], 71: [(5000, 0.0, 0.0, 0.0, 0.0, 0, 0)]}
    uses = [items.Use("ability_use", 990, "b", eye), items.Use("ability_use", 9000, "b", eye),
            items.Use("gadget_deploy", 2000, "b", nitro), items.Use("gadget_deploy", 5010, "b", _of("Impact Grenade")),
            items.Use("shot", 990, "b", 1)]
    right_users(uses, [a, b], known, tracks)
    assert [u.player for u in uses] == ["a", "a", "b", "a", "b"]


def test_the_shared_ability_columns_are_in_the_table():
    for c in (*output.ABILITY, *output.ABILITY_NUM):
        assert c in (*output.STRINGS, *output.FLOAT32, *output.FLOAT64)
    assert "value" in output.FLOAT64  # an entity number: a float32 would round it


def test_a_gadgets_rows():
    """A use at the player, its canister and its gas, from their appearing to their end."""
    from heat3d_ext_r6 import units
    from heat3d_ext_r6.round import Round

    gas = _of("Remote Gas Grenade")
    p = Player("a", 0, operator="Smoke", item_objects=[(5, gas)], objects={1: "operator", 2: "gadget"})
    at = lambda *rows: [(t, x, y, z, 0.0, 0, 0) for t, x, y, z in rows]
    rec = SimpleNamespace(header={}, sections=[], body=b"", blocks=[SimpleNamespace(tick=4000, seconds=0.0)], end_tick=4000)
    tracks = {1: at((0, 0, 0, 0), (3000, 0, 0, 0)), 2: at((600, 0, 0, 1), (660, 4, 0, 0), (700, 4, 0, 0)), 3: at((760, 4, 0, 0))}
    r = Round(rec=rec, number=1, map="M", mode="Bomb", version="", players=[p], tracks=tracks, anchors=[(0, 0, 45.0)],
              events=[], site="", roles={0: "defense", 1: "attack"}, winner=0, win_condition="", action_tick=0)
    r.tick_seconds = [(0, 0.0), (4000, 66.0)]
    r.uses = [items.Use("gadget_deploy", 600, "a", gas, placed=True)]
    r.things = {2: things.Thing(1, "Remote Gas Grenade", "Smoke", ""), 3: things.Thing(2, "Remote Gas Grenade", "Smoke", "cloud")}
    r.life = {2: units.Life(created=600, removed=770)}
    r.made_life = {3: units.Life(created=760, removed=1500)}
    cols = output._rows(r, 1, 0.0, "m")[0]
    rows = [{c: cols[c][k] for c in ("event", "text", "x", "value", "toX", "toFrom", "detail", "player")}
            for k in range(len(cols["event"]))]
    use = [x for x in rows if x["event"] == "ability"]
    assert [(x["text"], x["x"], x["toX"], x["toFrom"], x["player"]) for x in use] == [("remote-gas-grenade", 0, 4, "paired", "a")]
    assert [(x["value"], x["x"], x["detail"]) for x in rows if x["event"] == "ability_object"] == [
        (2, 0, ""), (2, 4, ""), (3, 4, '{"role": "cloud"}')]
    assert [x["value"] for x in rows if x["event"] == "ability_object_end"] == [2, 3]
    # Without this PC's table only the use names the canister.
    del r.things[2]
    cols = output._rows(r, 1, 0.0, "m")[0]
    got = [(cols["text"][k], cols["value"][k], round(cols["inferred"][k], 1)) for k, e in enumerate(cols["event"]) if e == "ability_object"]
    assert got == [("remote-gas-grenade", 2, 0.9)] * 2 + [("remote-gas-grenade", 3, 1.0)]

"""The written table's `mapSide` / `mapSideFrom`: the round's declared side (synthetic rows only)."""

from __future__ import annotations

from heat3d_ext_r6 import output


def _cols(rows):
    """Columns for `output.table` from (time, round, team, side) rows, every other column empty."""
    cols = {c: [] for c in ("time", "entity", *output.FLOAT64, *output.FLOAT32, *output.INT16, *output.STRINGS)}
    for t, rnd, team, side in rows:
        for c in cols:
            cols[c].append(0.0 if c in (*output.FLOAT64, *output.FLOAT32) else 0 if c == "entity" else "")
        cols["time"][-1], cols["round"][-1], cols["team"][-1], cols["side"][-1] = t, rnd, team, side
        cols["player"][-1] = f"p{team}"
    return cols


def test_defence_is_side_one_every_round_as_the_team_indices_swap():
    rows = [(0.0, 1, 0, "defense"), (0.5, 1, 1, "attack"), (1.0, 1, -1, ""),
            (60.0, 2, 0, "attack"), (60.5, 2, 1, "defense")]
    t = output.table(_cols(rows))
    assert "mapSide" in output.HINTS["columns"]["extra"] and "mapSideFrom" in output.HINTS["columns"]["extra"]
    assert str(t.schema.field("mapSide").type) == "int8"
    got = list(zip(t.column("round").to_pylist(), t.column("team").to_pylist(), t.column("mapSide").to_pylist(),
                   t.column("mapSideFrom").to_pylist()))
    assert got == [(1, 0, 1, "declared"), (1, 1, 2, "declared"), (1, -1, 0, "unknown"),
                   (2, 0, 2, "declared"), (2, 1, 1, "declared")]
    check = output.side_check(t)
    assert check["oneTeamEachSidePerRound"] is True
    assert check["teamOfSide"] == {"1": {"1": 0, "2": 1}, "2": {"1": 1, "2": 0}}
    assert check["rows"] == {"1": 2, "2": 2, "unknown": 1}

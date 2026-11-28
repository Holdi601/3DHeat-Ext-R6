"""A player dies once a round, whatever the kill feed says twice."""
from heat3d_ext_r6.round import Event, one_death


def test_a_death_said_twice_is_one():
    ev = [Event("death", 100, 10.0, player="A", item=7), Event("death", 124, 10.8, player="A", item=7),
          Event("kill", 200, 20.0, player="B", other="C")]
    out = one_death(ev)
    assert [(e.kind, e.player) for e in out] == [("death", "A"), ("kill", "B")]


def test_the_kill_names_the_killer_and_stays():
    ev = [Event("death", 100, 10.0, player="A"), Event("kill", 110, 10.3, player="B", other="A")]
    out = one_death(ev)
    assert [(e.kind, e.player, e.other) for e in out] == [("kill", "B", "A")]


def test_other_players_deaths_stay():
    ev = [Event("death", 100, 10.0, player="A"), Event("death", 101, 10.1, player="D")]
    assert len(one_death(ev)) == 2

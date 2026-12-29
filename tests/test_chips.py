import json

import pytest

from droidtracker import catalog as c
from test_tracker import NONE, t  # noqa: F401


def play(t, chips, step=5):
    for n in chips:
        t.now[0] += step
        t.observe({**NONE, "hud": {"chip_count": float(n)}})


@pytest.fixture
def run(t):
    """At rebirth 33 on path 5, as in the live game: 35 asks for three droids in Stellar."""
    t.rebirths, t.path_no, t.run_hours, t.credits = 33, "5", 25.0, 277e12
    for name, v in (("HAUL-R", "Kyber"), ("IG", "Stellar"), ("LNG-SHOT", "Kyber")):  # all that 34 needs
        t.add(name, v, status="working")
    t.add("MECHA-DROID", "Galactic", status="working")
    t.chip_count, t.chip_pay = 16000.0, [[3600.0, 6000.0]]
    return t


def test_chips_that_came_in_are_counted_and_spending_is_not(t):
    play(t, range(1000, 1200))
    assert t.chip_pace()["rate"] == pytest.approx(0.2, rel=0.02)
    play(t, [200] * 3 + list(range(200, 260)))
    assert sum(n for _, n in t.chip_pay) == pytest.approx(198 + 58, abs=4)


def test_before_enough_play_the_station_is_the_pace(t):
    assert t.chip_pace() is None
    t.edit(t.add("STRIKE-ORB", "Kyber")["id"], status="chips")
    assert t.chip_pace() == {"rate": 48 / 60, "seconds": None}


def test_a_rank_takes_as_long_as_its_chips(run):
    plan = run.super_plan(97e9)
    json.dumps(plan)
    rows = {r["rank"]: r for r in plan["rows"]}
    need = {x["rank"]: x["chips"] for x in run.shopping()["chips"]}[35] - 16000
    assert rows[34]["chips"] == 0 and rows[34]["seconds"] == rows[34]["earned"]
    assert rows[35]["seconds"] == pytest.approx(need / 6000 * 3600) and rows[35]["quick"] < 5 * 3600
    assert plan["best"] == 34 and plan["best_quick"] == 35  # 35 pays only with droids bought ready


def test_ways_to_need_fewer_chips(run):
    ways = {w["name"]: w for w in run.super_plan(97e9)["ways"]}
    assert set(ways) == {"MECHA-DROID", "MO-TRAK", "RIC-1200"}
    ric = ways["RIC-1200"]
    assert ric["buy"] == {"variant": "Kyber", "price": 228e6 * 168000}  # a Mythic Stellar was never seen for sale
    assert ric["fuse"] == {"variant": "Galactic", "count": 3, "price": 3 * 228e6 * 4700}
    assert ric["start"]["variant"] == "Galactic" and ric["start"]["chips"] == c.UPGRADE_CHIPS["Mythic"]["Stellar"]
    assert ways["MECHA-DROID"]["own"]["variant"] == "Galactic" and ways["MECHA-DROID"]["buy"]["variant"] == "Stellar"
    run.add("RIC-1200", "Stellar", status="spare")
    assert "RIC-1200" not in {w["name"] for w in run.super_plan(97e9)["ways"]}


def test_enough_chips_means_no_wait(run):
    run.chip_count = 1e6
    row = next(r for r in run.super_plan(97e9)["rows"] if r["rank"] == 35)
    assert row["chips"] == 0 and row["seconds"] == row["earned"]


def test_the_alert_rings_for_a_better_version_than_yours(run):
    rang = []
    run.on_alert = lambda: rang.append((run.alert["name"], run.alert["need"], run.alert["rank"]))
    for v in (None, "Gold", "Galactic"):
        run._watch_belt([{"name": "MECHA-DROID", "variant": v}])
        run.now[0] += 2
    assert not rang
    run._watch_belt([{"name": "MECHA-DROID", "variant": "Stellar"}])
    assert rang == [("MECHA-DROID", "Stellar", 35)]


def test_station_pays_by_rarity_and_version():
    for name, v, rate in (("EGL", "Default", 6), ("MPH", "Diamond", 18), ("R6", "Beskar", 30), ("STRIKE-ORB", "Kyber", 48),  # signs read live
                          ("LOADLIFTER", "Default", 10), ("R9", "Stellar", 28), ("BAL-CORE", "Scourge", 28)):
        assert c.chip_rate(name, v) == rate
    assert c.chip_rates_of("KX", "Kyber") == {80, 90}


def test_best_droids_for_the_station_even_if_the_one_in_it_is_unknown(t):
    t.add("ORB-WALKER", "Beskar", status="working")
    t.add("R9", "Stellar", status="spare")
    t.add("LOADLIFTER", "Default", status="working")
    t.add("BB-8", "Default", status="working")  # Iconics can't go in
    t.slot_override = {"worker": 1, "astromech": 0, "battle": 0, "protocol": 0}
    for _ in range(2):
        t.now[0] += 3
        t.observe({**NONE, "chips": 6})
    s = t.snapshot()["chip_station"]
    json.dumps(s)
    assert (s["rate"], s["known"]) == (6, False)
    assert [(r["name"], r["rate"], bool(r["cost"])) for r in s["rows"]] == [("ORB-WALKER", 30, True), ("R9", 28, False), ("LOADLIFTER", 10, True)]


def test_a_droid_the_sign_rules_out_is_not_in_the_station(t):
    d = t.add("STRIKE-ORB", "Kyber", status="chips")
    t.chips = 48
    for _ in range(2):
        t.now[0] += 3
        t.observe({**NONE, "chips": 6})
    assert d["status"] == "spare" and t.snapshot()["chips"] is None and t.station_rate() == 6


@pytest.mark.parametrize("weak,where", [(True, "chips"), (False, "move")])
def test_the_station_gets_a_droid_that_would_add_little_at_work(t, weak, where):
    t.add("LOADLIFTER", "Stellar", status="working") if weak else None
    t.add("ID10", "Default", status="working")
    t.add("NAV-EX", "Stellar", status="spare")
    t.slot_override, t.chips = {"worker": 1 if weak else 0, "astromech": 0, "battle": 1, "protocol": 0}, 6
    assert [s["action"] for s in t.suggestions() if s.get("name") == "NAV-EX"] == [where]

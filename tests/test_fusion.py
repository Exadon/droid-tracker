import pytest

from droidtracker import catalog as c
from droidtracker.reader import read_crafted, read_frame
from droidtracker.tracker import Tracker
from test_tracker import NONE, t  # noqa: F401


def test_every_recipe_is_three_known_droids_and_no_fusion_droid_goes_in():
    assert len(c.FUSIONS) == 28
    for name, parts in c.FUSIONS.items():
        assert name in c.DROIDS and len(parts) == 3
        assert all(p in c.DROIDS and p not in c.FUSIONS for p in parts)
        rank = lambda n: c.RARITIES.index(c.DROIDS[n]["rarity"])
        assert max(map(rank, parts)) == rank(name)


def test_the_page_gets_the_recipes():
    assert {"name": "WHL-EX", "parts": ["ARG", "MOUSE", "MOUSE"]} in c.chart()["fusions"]


FEED = [(0.087, 0.878, 0.028, "EXADON")]


@pytest.mark.parametrize("line,name", [
    ([(0.015, 0.531, 0.022, "Exadoncraftedaflawless"), (0.141, 0.529, 0.021, "R4")], "R4"),  # live: in two pieces
    ([(0.013, 0.55, 0.028, "Exadoncrafted a flawlessf2BB")], "2BB"),  # live: a stray letter
    ([(0.015, 0.531, 0.022, "Exadon crafteda flawlessDRK-1Probe")], "DRK-1 PROBE")])
def test_your_own_flawless_is_noticed(t, line, name):
    boxes = line + FEED
    assert read_crafted(boxes) == [{"who": "EXADON", "name": name}]
    t.observe(read_frame(boxes))
    assert list(t.flawless) == [name]


def test_someone_elses_flawless_or_an_ordinary_craft_is_not_yours(t):
    t.observe(read_frame([(0.015, 0.531, 0.022, "Someone Else crafteda flawlessDRK-1Probe"), (0.014, 0.508, 0.024, "Exadon crafted a Kyber Droid")] + FEED))
    assert not t.flawless


def test_flawless_can_be_marked_by_hand(t):
    t.set_flawless("R4", True)
    assert Tracker(t.path).flawless.keys() == {"R4"}
    t.set_flawless("R4", False)
    assert not t.flawless
    with pytest.raises(ValueError):
        t.set_flawless("BB-8", True)  # an Iconic


def test_the_board_counts_super_rebirths_only_in_your_base(t):
    board = lambda who, n: read_frame([(0.823, 0.206, 0.021, f"WORKSHOP ID: {who}"), (0.812, 0.232, 0.022, f"JSUPER REBIRTH RANK: {n}")] + FEED)
    t.observe(board("SOMEONE", 9)), t.observe(board("SOMEONE", 9))
    assert t.supers is None
    t.observe(board("EXADON", 8))  # one look can be a misread
    t.observe(board("EXADON", 3))
    assert t.supers is None
    t.observe(board("EXADON", 3))
    assert t.supers == 3
    t.rebirths = 19
    t._new_run(0, 25.2)
    assert t.supers == 4 and [r["rank"] for r in t.runs] == [19] and t.ranks == [[0, None, None]]


def test_rebirths_are_timed(t):
    t.settings(rebirths=5, run_hours=2.0)
    start = len(t.ranks)
    look = lambda r: t.observe({**NONE, "hud": {"unlocked": r}})
    look(6)
    t.run_hours = 2.5
    look(7)
    assert [r[0] for r in t.ranks[start:]] == [6, 7] and t.ranks[-1][2] - t.ranks[-2][2] == pytest.approx(0.5)
    t.settings(rebirths=6)  # typed in lower: the one before was wrong
    assert t.ranks[-1][0] == 6


def needing(name):
    """A path and rank that ask for this droid, and the version."""
    return next((p, int(r), v) for p, rows in c.REBIRTHS.items() for r, row in rows.items() for n, v in row["need"] if n == name and int(r) > 1)


def test_a_fusion_droid_counts_for_its_ingredients(t):
    t.path_no, rank, variant = needing("KX")
    t.rebirths = rank - 1
    has = lambda: next(n for n in t.rebirth_places()[0]["need"] if n["name"] == "KX")
    assert not has()["have"]
    t.add("X-ONK", "Kyber", status="spare")
    d = t.droids[0]
    assert has()["have"] and has()["own"]["name"] == "X-ONK"
    assert t.saves()[d["id"]]["rank"] == rank
    row = next(r for r in t.shopping()["rows"] if r["name"] == "KX")
    assert row["own"]["name"] == "X-ONK"
    t.add("KX", "Kyber", status="spare")  # the real one goes first
    assert has()["own"]["name"] == "KX"


def test_a_fusion_droid_below_the_version_does_not_count(t):
    path, rank = next((p, int(r)) for p, rows in c.REBIRTHS.items() for r, row in rows.items() for n, v in row["need"] if n == "KX" and v != "Default" and int(r) > 1)
    t.path_no, t.rebirths = path, rank - 1
    t.add("X-ONK", "Default", status="spare")
    assert not next(n for n in t.rebirth_plan()[0]["need"] if n["name"] == "KX")["have"]

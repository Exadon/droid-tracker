from types import SimpleNamespace

import pytest

from droidtracker import catalog as c
from droidtracker.decide import decide
from droidtracker.tracker import Tracker

NONE = {"panel": None, "rebirth": None, "offers": [], "labels": [], "hud": {}}


@pytest.fixture
def t(tmp_path):
    tr = Tracker(tmp_path / "s.json", clock=lambda: 1000.0)
    tr.settings(slots={"worker": 1, "astromech": 1, "battle": 1})
    tr.credits, tr.base, tr.lounge = 1e12, [3, 3], [2, 10]
    for name in ("R5", "GONK", "B1 HEAVY"):
        tr.add(name, "Beskar", status="working")
    return tr


def panel(d, working):
    return {**NONE, "panel": {"name": d["name"], "variant": d["variant"], "income": d["income"], "percent": None, "type": d["type"], "working": working}}


def offer(name, variant, price=1.0):
    return {"name": name, "variant": variant, "income": c.income_of(name, variant), "price": price}


def one(t, frame):
    cards = decide(t, frame)["cards"]
    assert len(cards) == 1
    return cards[0]


def test_open_droids_of_yours(t):
    weak = next(d for d in t.droids if d["name"] == "R5")
    assert one(t, panel(weak, True))["title"] == "Leave it at work"
    good = t.add("R5", "Scourge", status="spare")
    assert one(t, panel(good, False))["do"] == "work"
    out = one(t, panel(weak, True))
    assert out["title"] == "Swap it out" and "R5 Scourge" in out["why"] and out["gain"] > 0


def test_a_droid_not_on_the_list_and_another_base(t):
    d = {"name": "R2-D2", "variant": "Gold", "income": 1, "type": "astromech"}
    assert one(t, panel(d, False))["title"] == "Not on your list yet"
    t.set_place("other")
    assert decide(t, panel(d, False))["cards"]  # only your own droids have a panel
    mine = t.droids[0]
    got = decide(t, {**NONE, "labels": [{"income": mine["income"], "bonus": None}]})
    assert not got["cards"] and "someone else" in got["note"]


def test_conveyor(t):
    t.shopping = lambda: {"rows": []}
    better, worse = offer("R5", "Scourge"), offer("R5", "Default")
    before = dict(t.offers)
    cards = decide(t, {**NONE, "offers": [worse, better]})["cards"]
    assert [(x["variant"], x["do"]) for x in cards] == [("Scourge", "buy"), ("Default", "sell")]
    assert t.offers == before  # only weighed, not kept
    slow = one(t, {**NONE, "offers": [{**better, "price": 1e11}]})
    assert slow["title"] == "Only with credits to spare"
    t.credits = 0
    assert "afford" in one(t, {**NONE, "offers": [better]})["title"]
    assert one(t, {**NONE, "carry": {"name": "R5", "variant": "Scourge"}})["title"] == "Build it"


def test_conveyor_droid_a_rebirth_needs(t):
    rows = lambda own, steps: {"rows": [{"name": "GONK", "done": False, "own": own, "steps": steps}]}
    soon = [{"rank": t.rebirths + 1, "variant": "Gold"}]
    t.shopping = lambda: rows(None, soon)
    hit = one(t, {**NONE, "offers": [offer("GONK", "Gold")]})
    assert hit["do"] == "buy" and "and this counts" in hit["why"]
    assert "upgraded first" in one(t, {**NONE, "offers": [offer("GONK", "Default")]})["why"]
    assert one(t, {**NONE, "passing": [{"name": "GONK", "variant": None}]})["do"] == "buy"
    t.shopping = lambda: rows({"name": "GONK", "variant": "Default"}, soon)  # no better than yours
    assert one(t, {**NONE, "offers": [offer("GONK", "Default")]})["do"] == "sell"
    assert one(t, {**NONE, "passing": [{"name": "GONK", "variant": None}]})["title"] == "Get closer"


def test_passing_droids_are_weighed_like_offers(t):
    t.shopping = lambda: {"rows": []}
    assert one(t, {**NONE, "passing": [{"name": "R5", "variant": "Scourge"}]})["do"] == "buy"
    assert one(t, {**NONE, "passing": [{"name": "R5", "variant": "Kyber"}]})["do"] == "buy"
    assert one(t, {**NONE, "passing": [{"name": "R5", "variant": "Gold"}]})["do"] == "sell"


def test_number_over_a_head_other_screens_and_nothing(t):
    d = next(d for d in t.droids if d["name"] == "GONK")
    got = decide(t, {**NONE, "labels": [{"income": d["income"], "bonus": None}]})
    assert [x["name"] for x in got["cards"]] == ["GONK"]
    assert decide(t, {**NONE, "nova": {"x": 1}})["tab"] == "nova nova"
    assert "No droid" in decide(t, NONE)["note"]


def test_the_button(t, monkeypatch):
    from PIL import Image
    from droidtracker import screen as s
    area, clock, sounds = [None], [5000.0], []
    monkeypatch.setattr(s, "fortnite_area", lambda: area[0])
    monkeypatch.setattr(s, "picture", lambda shot: Image.new("RGB", (64, 36), "white"))
    monkeypatch.setattr(s, "time", SimpleNamespace(time=lambda: clock[0], sleep=lambda x: None))
    t.on_page = lambda: sounds.append(1)
    w = s.Watcher(t)
    d = t.droids[0]
    frame = panel(d, True)
    w.look = lambda reader, image: frame
    grab = SimpleNamespace(grab=lambda a: None)
    w.last_panel, w.paused = (4990.0, frame), True
    w.ask()  # the page covers the game: the last droid you opened is judged, and the scan waits
    assert w.asked and w.answer["opened"] == 10 and w.answer["cards"][0]["name"] == d["name"]
    w.step(None, None, grab)
    assert w.asked
    clock[0] += 30
    area[0] = {"left": 0, "top": 0, "width": 640, "height": 360}
    w.step(None, None, grab)  # works while reading is paused, too
    assert not w.asked and "opened" not in w.answer and w.answer["cards"] and sounds == [1]
    w.ask(), w.ask(False)
    assert not w.asked and w.answer is None
    area[0] = None
    w.ask()
    clock[0] += s.ASK_WAIT + 1
    w.step(None, None, grab)
    assert not w.asked and "did not show" in w.answer["note"]


def test_a_gain_from_the_hive_mind_alone_is_no_reason_to_buy(t):
    t.shopping = lambda: {"rows": []}
    t.hive_share = 0.94
    weak = next(d for d in t.droids if d["name"] == "R5")
    weak.update(income=36000.0, bonus=0)  # works without the bonus
    t.settings(slots={"worker": 1, "astromech": 2, "battle": 1})
    t.add("MPH", "Scourge", income=2e6, status="working", bonus=1.9e6)
    t.add("MPH", "Kyber", income=9e5, status="working", bonus=8e5)
    t.settings(slots={"worker": 1, "astromech": 3, "battle": 1})
    got = one(t, {**NONE, "offers": [offer("2BB", "Gold")]})
    assert got["do"] == "check" and "can't be sure" in got["why"]
    assert one(t, {**NONE, "offers": [{**offer("R7", "Scourge")}]})["do"] == "buy"

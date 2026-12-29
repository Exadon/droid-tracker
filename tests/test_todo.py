import json
import time

from droidtracker import catalog as c
from droidtracker.todo import todo
from droidtracker.tracker import Tracker


def base(**kw):
    s = {"scanning": False, "check": {"state": "ok"}, "rebirths": 5, "credits": 0, "pay": {"rate": 1}, "total": 100.0,
         "rebirth_plan": [{"rank": 6, "credits": 10_000, "need": [{"name": "R7", "variant": "Gold", "have": True, "own": None, "maybe": None}]}],
         "super": {"ready": False, "best": None}, "suggestions": [], "nova": None, "lounge": [2, 9],
         "sections": [{"type": k, "working": 1, "slots": 1} for k in c.TYPES], "resting": {"droids": [], "companions": []}}
    return {**s, **kw}


def swap(gain, old=True):
    return {"action": "move", "section": "worker", "name": "PLNK", "variant": "Kyber", "gain": gain, "note": "", "find": None,
            "replaces": {"name": "GONK", "variant": "Default"} if old else None}


def rebirth(own=None, maybe=None):
    return [{"rank": 6, "credits": 10_000, "need": [{"name": "R7", "variant": "Gold", "have": False, "own": own, "maybe": maybe}]}]


def test_nothing_to_do():
    assert todo(base()) == []


def test_only_swaps_worth_the_walk():
    assert todo(base(suggestions=[swap(0.5)])) == []
    r = todo(base(suggestions=[swap(5)]))
    assert r[0]["level"] == "soon" and "5%" in r[0]["why"] and [d["name"] for d in r[0]["droids"]] == ["PLNK", "GONK"]
    assert todo(base(suggestions=[swap(20)]))[0]["level"] == "now"


def test_empty_slot_comes_first():
    r = todo(base(suggestions=[swap(5), swap(0.1, old=False)]))
    assert [x["level"] for x in r] == ["now", "soon"] and "empty worker slot" in r[0]["title"]


def test_rebirth_ready_and_what_holds_it_up():
    assert "ready" in todo(base(credits=10_000))[0]["title"]
    mine = {"name": "R7", "variant": "Default", "at": {}}
    assert todo(base(rebirth_plan=rebirth(own=mine))) == []  # hours away
    assert todo(base(rebirth_plan=rebirth(own=mine), credits=9_000))[0]["level"] == "soon"
    up = todo(base(rebirth_plan=rebirth(own=mine), credits=10_000))[0]
    assert up["level"] == "now" and up["title"] == "Upgrade {0} to Gold"
    assert "Check" in todo(base(rebirth_plan=rebirth(own=mine, maybe=mine), credits=10_000))[0]["title"]
    assert todo(base(rebirth_plan=rebirth(), credits=None)) == []


def test_super_rebirth_replaces_the_ordinary_one():
    r = todo(base(credits=10_000, super={"ready": True, "best": 5}))
    assert [x["title"] for x in r] == ["Super rebirth now"]


def test_full_lounge_and_crystals():
    rest = {"droids": [{"name": "GONK", "variant": "Default", "type": "worker", "do": "sell"}], "companions": []}
    assert todo(base(resting=rest)) == []
    r = todo(base(resting=rest, lounge=[9, 9], nova={"buy": [{"name": "Credits"}]}))
    assert [x["key"] for x in r] == ["lounge", "nova Credits"]


def test_works_on_a_real_snapshot(tmp_path):
    t = Tracker(tmp_path / "s.json", clock=time.time)
    json.dumps(todo(t.snapshot()))
    t.add("GONK", "Default", status="spare")
    t.rebirths, t.credits = 5, 1e15
    assert json.dumps(todo(t.snapshot())) != "[]"
    t.scanning = True
    assert todo(t.snapshot()) == []

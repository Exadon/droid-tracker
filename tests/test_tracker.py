import json
import threading
import urllib.error
import urllib.request

import pytest

from droidtracker import catalog as c
from droidtracker.server import make_server
from droidtracker.tracker import Tracker

NONE = {"panel": None, "rebirth": None, "offers": [], "hud": {}}


def panel(name, variant, income, kind, work=None, sure=True, bonus=None, working=True):
    return {**NONE, "panel": {"name": name, "variant": variant, "income": income, "percent": None,
                              "type": kind, "sure": sure, "bonus": bonus, "hive": None, "working": working, "work": work, "lounge": None}}


@pytest.fixture
def t(tmp_path):
    now = [1000.0]
    tr = Tracker(tmp_path / "s.json", clock=lambda: now[0])
    tr.now = now
    return tr


def test_scan_starts_over_and_counts_a_reopened_panel_once(t):
    t.add("GONK", "Default")
    t.start_scan()
    look = panel("R5", "Beskar", 36, "astromech", [2, 4])
    for f in (look, NONE, look, NONE):
        t.observe(f)
    t.finish_scan()
    assert [d["name"] for d in t.droids] == ["R5"]
    assert t.base == [2, 4]


def test_cancelled_scan_keeps_old_list(t):
    t.add("GONK", "Default")
    t.start_scan()
    t.observe(panel("R5", "Gold", 6, "astromech"))
    t.finish_scan(keep=False)
    assert [d["name"] for d in t.droids] == ["GONK"]


def test_reopened_panel_is_not_a_second_droid(t):
    f = panel("R5", "Gold", 6, "astromech")
    for x in (f, NONE, f):
        t.observe(x)
    assert len(t.droids) == 1


def test_section_income_uses_bonus_and_multiplier(t):
    t.add("R5", "Beskar")
    t.settings(multiplier=1.5)
    s = {x["type"]: x["income"] for x in t.snapshot()["sections"]}
    assert s["astromech"] == pytest.approx(36 * 1.1 * 1.5) and s["worker"] == 0


def test_iconic_earns_share_of_the_others(t):
    t.add("R5", "Beskar", income=1000)
    i = t.add("BB-8", "Default")
    assert t.value(i) == 150


def test_credit_misread_ignored_but_real_jump_accepted(t):
    def hud(v):
        t.observe({**NONE, "hud": {"credits": v}})
    hud(1000), hud(1100)
    assert t.session["earned"] == 100
    hud(9e9), hud(1100)
    assert t.credits == 1100 and t.session["earned"] == 100
    hud(50000), hud(50000)
    assert t.credits == 50000


def test_spare_better_than_weakest_worker(t):
    t.settings(slots={"astromech": 1})
    t.add("R5", "Default")
    t.add("R5", "Beskar")
    s = t.suggestions()[0]
    assert (s["action"], s["variant"], s["replaces"]["variant"]) == ("move", "Beskar", "Default")
    assert s["gain"] == pytest.approx(33 * 1.1)


def test_spare_fills_empty_slot(t):
    d = t.add("GONK", "Gold")
    t.edit(d["id"], status="spare")
    t.settings(slots={"worker": 2})
    s = t.suggestions()[0]
    assert s["action"] == "move" and s["replaces"] is None


def test_empty_slots_are_pointed_out(t):
    t.settings(slots={"battle": 3})
    t.add("HOV-R", "Gold")
    s = t.suggestions()
    assert [(x["action"], x["count"]) for x in s if x["section"] == "battle"] == [("fill", 2)]
    t.base = [25, 26]  # the game says only one slot is free in the whole base
    assert [x["count"] for x in t.suggestions() if x["section"] == "battle"] == [1]


def test_offer_suggested_then_expires(t):
    t.settings(slots={"worker": 1})
    t.add("MOUSE", "Default")
    t.observe({**NONE, "offers": [{"name": "GONK", "variant": "Default", "income": 4, "price": 3000}], "hud": {"credits": 5000}})
    buy = [s for s in t.suggestions() if s["action"] == "buy"][0]
    assert buy["affordable"] and buy["payback"] == pytest.approx(3000 / 2.2)
    assert "rebirth" in buy["note"] or t.path_no != "2"
    t.now[0] += 500
    assert not [s for s in t.suggestions() if s["action"] == "buy"]


def test_rebirth_screen_sets_level_and_path(t):
    t.observe({**NONE, "rebirth": {"rank": 1, "names": ["GONK", "MOUSE", "PIT"]}})
    assert t.rebirths == 0 and t.path_no == "3"
    t.add("GONK", "Rainbow")
    assert [n["have"] for n in t.rebirth_plan()[0]["need"]] == [True, False, False]


def test_state_survives_restart(t):
    t.add("KX", "Gold")
    assert Tracker(t.path).droids[0]["name"] == "KX"


def test_server_works_and_refuses_other_sites(t):
    s = make_server(t, None, 0)
    s.server_close()
    import socket
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        port = k.getsockname()[1]
    s = make_server(t, None, port)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"

    def post(path, body, **headers):
        r = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
        return urllib.request.urlopen(r).status
    assert post("/api/add", {"name": "KX", "variant": "Gold"}) == 200
    assert json.load(urllib.request.urlopen(url + "/api/state"))["droids"][0]["name"] == "KX"
    assert json.load(urllib.request.urlopen(url + "/api/state"))["page"]
    for bad in ({"Origin": "https://evil.example"}, {"Host": "evil.example"}):
        with pytest.raises(urllib.error.HTTPError):
            post("/api/remove", {"id": t.droids[0]["id"]}, **bad)
    with pytest.raises(urllib.error.HTTPError):
        post("/api/add", {"name": "<b>", "variant": "Gold"})
    s.shutdown()
    s.server_close()


def test_hud_rebirth_level_needs_two_looks(t):
    f = {**NONE, "hud": {"rebirths": 16}}
    t.observe(f)
    assert t.rebirths == 0
    t.observe(f)
    assert t.rebirths == 16 and t.rebirth_plan()[0]["rank"] == 17


def test_panel_tells_working_from_spare_and_learns_hive(t):
    t.start_scan()
    t.observe(panel("LO", "Beskar", 8160, "worker", [26, 26], working=False))
    p = panel("OPTI-POD", "Scourge", 28080, "worker", [26, 26], bonus=105630)
    p["panel"]["hive"] = [19, 30]
    t.observe(p)
    assert [d["status"] for d in t.droids] == ["spare", "working"]
    assert t.hive_share == pytest.approx(1.881, abs=0.001)
    assert t.value(t.droids[1]) == pytest.approx(28080 + 105630)
    move = [s for s in t.suggestions() if s["action"] == "move"]
    assert move == []  # the spare LO is worse than the Scourge droid


def test_labels_offer_droids_missing_from_the_list(t):
    t.hive_share = 1.881
    two = {**NONE, "labels": [{"income": 662, "bonus": 2490}, {"income": 662, "bonus": 2490}, {"income": 28080, "bonus": 9000}]}
    t.observe(two)
    [u] = t.unlisted()
    assert u["missing"] == 2 and [(o["name"], o["variant"]) for o in u["options"]] == [("BAL-CORE", "Scourge")]
    t.add_unlisted(u["key"], "BAL-CORE", "Scourge")
    assert t.unlisted()[0]["missing"] == 1
    t.add_unlisted(u["key"], "BAL-CORE", "Scourge")
    assert t.unlisted() == [] and t.value(t.droids[0]) == 662.4 + 2490


def test_label_that_fits_two_droids_lets_you_pick_or_dismiss(t):
    t.hive_share = 1.881
    for _ in range(2):
        t.observe({**NONE, "labels": [{"income": 4080, "bonus": 7670}]})
    [u] = t.unlisted()
    assert {(o["name"], o["variant"]) for o in u["options"]} == {("GROUNDMECH", "Beskar"), ("SEN-TRI", "Rainbow")}
    t.add_unlisted(u["key"], "KX", "Gold")
    assert t.droids == []
    t.dismiss(u["key"])
    assert t.unlisted() == []


def test_scourge_with_single_bonus_does_not_halve_the_hive(t):
    p = panel("HAUL-R", "Scourge", 19440, "battle", bonus=36560)
    p["panel"]["hive"] = [19, 30]
    t.observe(p)
    assert t.hive_share == pytest.approx(1.881, abs=0.001)


def test_scourge_counts_for_any_rebirth_variant(t):
    t.settings(rebirths=16, path_no="1")
    t.add("B2-RP", "Scourge")
    assert t.rebirth_plan()[0]["need"][0]["have"]


def test_label_with_coin_icon_read_as_digit(t):
    t.hive_share = 1.881
    for _ in range(2):
        t.observe({**NONE, "labels": [{"income": 7662, "bonus": 2490}]})
    assert [o["name"] for u in t.unlisted() for o in u["options"]] == ["BAL-CORE"]


def test_full_section_is_not_called_empty_when_list_is_short(t):
    t.observe(panel("LO", "Beskar", 8160, "worker", [26, 26]))
    assert not [s for s in t.suggestions() if s["action"] == "fill"]


def test_follows_hive_level_up_without_a_panel(t):
    """Live session: OPTI-POD went from +105.63K to +111.51K when the level rose."""
    t.hive_share = 1.881
    up = {**NONE, "labels": [{"income": 28080, "bonus": 111510}]}
    t.observe(up)
    assert t.hive_share == 1.881
    t.observe(up)
    assert t.hive_share == pytest.approx(1.9856, abs=0.001)
    assert [o["name"] for u in t.unlisted() for o in u["options"]] == ["OPTI-POD"]


def test_very_different_hive_is_someone_elses_base(t):
    t.hive_share = 1.881
    for _ in range(3):
        t.observe({**NONE, "labels": [{"income": 28080, "bonus": 28080}]})
    assert t.hive_share == 1.881 and t.unlisted() == []


def test_slots_grow_with_rebirths(t):
    assert [t.slots(k) for k in ("worker", "astromech", "battle", "protocol")] == [4, 3, 2, 0]
    t.settings(rebirths=16)
    assert [t.slots(k) for k in ("worker", "astromech", "battle", "protocol")] == [11, 9, 5, 2]
    t.settings(rebirths=22)
    assert [t.slots(k) for k in ("worker", "astromech", "battle", "protocol")] == [11, 9, 11, 3]
    t.settings(slots={"worker": 12})
    assert t.slots("worker") == 12
    t.settings(slots={"worker": None})
    assert t.slots("worker") == 11


def test_iconic_labels_reveal_the_total(t):
    t.observe({**NONE, "labels": [{"income": 76300, "bonus": None}, {"income": 76300, "bonus": None}]})
    assert t.rest_income is None and t.unlisted() == []
    for _ in range(2):
        t.observe({**NONE, "labels": [{"income": 127160, "bonus": None}, {"income": 76300, "bonus": None}]})
    assert t.rest_income == pytest.approx(508667, abs=1)
    assert {o["name"] for u in t.unlisted() for o in u["options"]} >= {"R2-D2", "BB-8", "MISTER BONES"}


def test_spare_seen_with_a_bonus_becomes_working(t):
    t.hive_share = 1.985
    d = t.add("BB", "Scourge", status="spare")
    t.observe({**NONE, "labels": [{"income": 10800, "bonus": 21440}]})
    assert d["status"] == "working" and t.unlisted() == []


def test_sightings_survive_restart_until_a_new_walk(t):
    t.hive_share = 1.985
    t.observe({**NONE, "labels": [{"income": 10800, "bonus": 21440}]})
    again = Tracker(t.path)
    assert [o["name"] for u in again.unlisted() for o in u["options"]] == ["BB"]
    again.new_walk()
    assert again.unlisted() == []


def test_protocol_panel_does_not_change_base_size(t):
    t.observe(panel("LO", "Beskar", 8160, "worker", [26, 26]))
    t.observe(panel("SCOURGE PRIME", "Default", None, "protocol", [29, 29]))
    assert t.base == [26, 26]


def test_iconic_ticks_never_duplicate(t):
    t.set_iconic("BB-8", True)
    t.set_iconic("BB-8", True)
    t.set_iconic("KX", True)  # not an Iconic
    assert [(d["name"], d["status"]) for d in t.droids] == [("BB-8", "working")]
    t.set_iconic("BB-8", False)
    assert t.droids[0]["status"] == "spare"
    assert len(t.snapshot()["iconics"]) == 11


def label(income, bonus=None):
    return {"income": income, "bonus": bonus}


def walk(t, *labels, missions=()):
    t.new_walk()
    t.observe({**NONE, "labels": list(labels), "missions": list(missions)})
    t.finish_walk()


FULL = [label(662, 2630), label(1440, 5720), label(8160, 16200), label(10800, 21440), label(28080, 111510)]


def test_walk_fills_the_list_by_itself(t):
    t.hive_share, t.rest_income = 1.985, 508666.7
    away = [{"name": "R2", "variant": "Default"}, {"name": "R2-D2", "variant": "Default"}]
    walk(t, *FULL, label(4080, 8100), label(76300), label(76300), missions=away)
    names = [d["name"] for d in t.droids]
    assert {"BAL-CORE", "R4", "LO", "BB", "OPTI-POD", "R2-D2"} <= set(names) and "R2" not in names
    guesses = [d for d in t.droids if d.get("guess")]
    assert len(guesses) == 3 and len({d["name"] for d in guesses}) == 3  # two Iconics, one 4.08K/s droid
    assert t.unlisted() == []
    before = len(t.droids)
    walk(t, *FULL, label(4080, 8100), label(76300), label(76300), missions=away)
    assert len(t.droids) == before


def test_panel_settles_a_guess(t):
    t.hive_share = 1.985
    walk(t, label(4080, 8100))
    assert t.droids[0]["guess"]
    t.observe(panel("SEN-TRI", "Rainbow", 4080, "worker", bonus=8100))
    assert [(d["name"], "guess" in d) for d in t.droids] == [("SEN-TRI", False)]


def test_walk_leaves_only_what_it_saw_on_the_list(t):
    t.hive_share = 1.985
    t.add("HAUL-R", "Default", bonus=1340, status="working")
    t.add("D-O", "Default", status="working")
    t.clock = lambda: 2000.0
    walk(t, label(662, 2630))  # hardly a walk: proves nothing
    assert any(d["name"] == "HAUL-R" for d in t.droids)
    t.rest_income = 1e6  # the walk explains little of this, so it only covered part of the base
    walk(t, *FULL)
    assert any(d["name"] == "HAUL-R" for d in t.droids)
    t.rest_income = 207000
    walk(t, *FULL)
    assert sorted(d["name"] for d in t.droids) == ["BAL-CORE", "BB", "D-O", "LO", "OPTI-POD", "R4"]


def test_droid_can_work_without_a_hive_bonus(t):
    """From a real walk: with B1 HEAVY Beskar counted at its bare income the base total fits exactly."""
    t.hive_share = 1.985
    t.observe(panel("B1 HEAVY", "Beskar", 20400, "battle"))
    d = t.droids[0]
    assert d["status"] == "working" and t.value(d) == 20400
    t.clock = lambda: 2000.0
    t.rest_income = 227000
    walk(t, *FULL, label(20400))
    assert any(o["name"] == "B1 HEAVY" and o["status"] == "working" for o in t.droids)


def test_panel_corrects_a_name_assumed_from_the_income(t):
    t.hive_share = 1.985
    t.add("STRIKE-ORB", "Stellar", status="working")
    walk(t, *FULL, label(43200, 85770))
    t.observe(panel("B1 HEAVY", "Scourge", 43200, "battle", bonus=85770))
    assert [d["name"] for d in t.droids if d["income"] == 43200] == ["B1 HEAVY"]


def test_two_names_for_one_label_leave_the_confirmed_one(t):
    t.hive_share = 1.985
    t.add("STRIKE-ORB", "Stellar", status="working")
    t.add("B1 HEAVY", "Scourge", status="working")["confirmed"] = True
    walk(t, *FULL, label(43200, 85770))
    assert [d["name"] for d in t.droids if d["income"] == 43200] == ["B1 HEAVY"]


def test_empty_slot_counts_the_hive_level_it_adds(t):
    t.hive_share, t.base = 1.985, [26, 27]
    t.observe({**panel("D-O", "Default", None, "worker", [25, 26]), })
    t.slot_override = {**t.slot_override, "worker": 3, "astromech": 0, "battle": 0}
    t.droids = []
    t.base = [26, 27]
    t.add("LO", "Beskar", status="working", bonus=16200)
    t.add("EGL", "Beskar", status="companion")
    move = next(s for s in t.suggestions() if s["action"] == "move")
    assert move["name"] == "EGL" and move["replaces"] is None and move["find"]["companion"]
    assert move["gain"] == pytest.approx((10200 * 2.985 + 16200 / 19) * 1.1 * t.multiplier, rel=0.001)


def test_walk_spots_a_droid_counted_twice(t):
    t.hive_share = 1.985
    t.add("HAUL-R", "Scourge", bonus=38600, status="working")
    t.add("HAUL-R", "Scourge", bonus=38600, status="working")
    t.rest_income = 139590 + 32240 + 24360 + 7160 + 3292 + 58040
    walk(t, *FULL, label(19440, 38600))
    hauls = [d for d in t.droids if d["name"] == "HAUL-R"]
    assert sorted(d["status"] for d in hauls) == ["spare", "working"]
    assert not any(s.get("name") == "HAUL-R" and s["action"] == "move" for s in t.suggestions())


def test_suggestions_say_where_to_look(t):
    t.hive_share, t.base = 1.985, [26, 26]
    t.slot_override = {**t.slot_override, "worker": 2}
    kt = t.add("KT", "Beskar", status="spare")
    walk(t, *FULL[:0], label(972, 1930), label(28080, 111510))
    move = next(s for s in t.suggestions() if s["action"] == "move")
    assert move["name"] == "KT" and move["replaces"]["name"] == "PROTO-ROLLER"
    assert move["find"] == {"doing": "spare", "type": "worker", "working": False, "income": kt["income"], "bonus": None, "seen": False, "same": 1, "near": [], "ago": 0, "companion": False}
    old = move["find_old"]
    assert old["income"] == 972 and old["bonus"] == 1930 and [x["name"] for x in old["near"]] == ["OPTI-POD"]


def test_neighbours_settle_a_guess(t):
    t.hive_share = 1.985
    walk(t, label(1900, 3770), label(19440, 38600))
    assert {d["name"] for d in t.droids} == {"B1 SECURITY", "HAUL-R"}


def test_gain_counts_the_iconics_share(t):
    """From a real swap: KT Beskar in for PROTO-ROLLER raised D-O from 76.30K/s to 82.71K/s."""
    t.hive_share, t.base, t.rest_income, t.multiplier = 1.985, [26, 26], 508666.7, 32.2
    t.slot_override = {**t.slot_override, "worker": 2}
    t.add("PROTO-ROLLER", "Default", status="working")
    t.add("D-O", "Default", status="working")
    t.add("KT", "Beskar", status="spare")
    t.add("SCOURGE PRIME", "Default", status="working")["station"] = "worker"  # gives all workers the bonus
    regular = (15300 - 972) * 2.985
    assert 0.15 * (508666.7 + regular) == pytest.approx(82710, abs=10)
    move = next(s for s in t.suggestions() if s["action"] == "move")
    assert move["gain"] == pytest.approx(regular * 1.15 * 1.1 * 32.2, rel=0.001)


def test_rounded_bonus_does_not_move_the_hive_share(t):
    t.hive_share = 1.98503
    t.observe(panel("PROTO-ROLLER", "Default", 972, "worker", bonus=1920))
    assert t.hive_share == 1.98503
    t.observe(NONE)
    t.observe(panel("LO", "Beskar", 8160, "worker", bonus=15349))  # one level lower
    assert t.hive_share == pytest.approx(1.881, abs=0.001)


def test_twin_in_another_place_is_added_when_the_income_says_so(t):
    """From a real walk: a second OPTI-POD Scourge stood among other droids than the first."""
    t.hive_share = 1.985
    opti = label(28080, 111510)
    pics = [[label(662, 2630), label(8160, 16200), label(1440, 5720)], [opti, label(662, 2630)],
            [opti, label(15300, 30380)], [label(10800, 21440)]]

    def go(tr, rest):
        tr.rest_income = rest
        tr.new_walk()
        for p in pics:
            tr.observe({**NONE, "labels": p})
        tr.finish_walk()
        return sum(d["name"] == "OPTI-POD" for d in tr.droids)
    assert go(t, 252000) == 1  # the list already explains the income
    assert go(t, 252000 + 139590) == 2
    assert go(t, 252000 + 139590) == 2


def test_opening_one_panel_again_while_scanning_is_still_one_droid(t):
    t.start_scan()
    for _ in range(4):
        t.observe(panel("KT", "Beskar", 15300, "worker", working=False))
        t.observe(NONE)
    assert len(t.droids) == 1


def test_spares_that_no_longer_fit_the_lounge_are_not_suggested(tmp_path):
    now = [1000.0]
    t = Tracker(tmp_path / "g.json", clock=lambda: now[0])
    t.base, t.lounge = [26, 26], [1, 12]  # one in the lounge and two companions
    t.slot_override = {**t.slot_override, "worker": 1}
    t.add("PROTO-ROLLER", "Default", status="working")
    for name in ("KT", "LO", "EGL", "GROUNDMECH"):
        now[0] += 60
        t.add(name, "Beskar", status="spare")
    gone = lambda: [d["name"] for d in t.snapshot()["droids"] if d["gone"]]
    assert gone() == ["KT"] and not any(s.get("name") == "KT" for s in t.suggestions())
    now[0] += 60
    t.observe(panel("KT", "Beskar", 15300, "worker", working=False))
    assert gone() == ["LO"] and any(s.get("name") == "KT" for s in t.suggestions())


def test_fresh_start_uses_only_the_new_walk(t):
    t.hive_share = 1.985
    t.add("KT", "Beskar", status="spare")
    t.add("D-O", "Default", status="working")
    t.start_scan()
    walk(t, *FULL)
    assert not t.scanning
    assert sorted(d["name"] for d in t.droids) == ["BAL-CORE", "BB", "D-O", "LO", "OPTI-POD", "R4"]


def test_companion_is_not_offered_as_a_spare(t):
    f = panel("EGL", "Beskar", 10200, "worker", working=False)
    f["panel"]["companion"] = True
    t.add("PROTO-ROLLER", "Default", status="working")
    t.observe(f)
    assert t.droids[1]["status"] == "companion"
    move = next((s for s in t.suggestions() if s.get("name") == "EGL"), None)
    assert move is None or move["find"]["companion"]


def test_companions_follow_the_names_on_screen(t):
    egl = t.add("EGL", "Beskar", status="spare")
    kt = t.add("KT", "Beskar", status="companion")
    see = lambda *names: t.observe({**NONE, "hud": {"companions": list(names)}})
    see("MECHA-DROID", "EGL")
    assert egl["status"] == "spare"  # one look could be a misread
    see("MECHA-DROID", "EGL")
    assert (egl["status"], kt["status"]) == ("companion", "spare")
    see("MECHA-DROID"), see("MECHA-DROID")  # EGL's name not read this time: proves nothing
    assert egl["status"] == "companion"


def test_fresh_start_remembers_confirmed_names(t):
    t.hive_share = 1.985
    t.add("STRIKE-ORB", "Stellar", status="working")["confirmed"] = True
    t.start_scan()
    walk(t, *FULL, label(43200, 85770))
    d = next(d for d in t.droids if d["income"] == 43200)
    assert d["name"] == "STRIKE-ORB" and not d.get("guess")


def test_half_read_label_before_the_first_clear_one_still_counts_as_a_place(t):
    t.hive_share, t.rest_income = 1.985, 252000 + 139590
    t.new_walk()
    for p in ([label(28080), label(662, 2630)], [label(662, 2630), label(8160, 16200), label(1440, 5720)],
              [label(28080, 111510), label(15300, 30380)], [label(10800, 21440)]):
        t.observe({**NONE, "labels": p})
    t.finish_walk()
    assert sum(d["name"] == "OPTI-POD" for d in t.droids) == 2


def test_guess_goes_to_the_section_with_room(t):
    t.hive_share = 1.985
    t.slot_override = {**t.slot_override, "worker": 0, "astromech": 5}
    walk(t, label(1560, 3090))
    assert [(d["name"], d["type"]) for d in t.droids] == [("R9", "astromech")]


def base_in_step(t):
    """A list that explains the base exactly, with D-O (15%) showing it."""
    now = [5000.0]
    t.clock = lambda: now[0]
    t.hive_share = 1.985
    for name, variant, bonus in (("OPTI-POD", "Scourge", 111510), ("LO", "Beskar", 16200), ("A-LT", "Scourge", 2060)):
        t.add(name, variant, bonus=bonus, status="working")
    t.add("D-O", "Default", status="working")
    t.rest_income = t._last_total = t._plain_total()

    def look(rest, *more):
        now[0] += 5
        t.observe({**NONE, "labels": [label(round(rest * 0.15, -1)), label(8160, 16200), *more]})
    return look


def test_list_that_matches_needs_no_walk(t):
    look = base_in_step(t)
    for _ in range(5):
        look(t.rest_income)
    assert t.check()["state"] == "ok"


def test_swap_during_play_updates_the_list_by_itself(t):
    look = base_in_step(t)
    kt = t.add("KT", "Beskar", status="spare")
    after = t.rest_income - 3097 + 45680
    for _ in range(8):
        look(after, label(15300, 30380))
    assert kt["status"] == "working"
    assert next(d for d in t.droids if d["name"] == "A-LT")["status"] == "spare"
    assert t.check()["state"] == "ok"


def test_new_droid_seen_in_passing_is_added(t):
    look = base_in_step(t)
    after = t.rest_income + 38690
    for _ in range(8):
        look(after, label(12960, 25730))
    assert any(d["name"] == "ORB-WALKER" and d["status"] == "working" for d in t.droids)
    assert t.check()["state"] == "ok"


def test_unexplained_change_asks_for_a_walk(t):
    look = base_in_step(t)
    after = t.rest_income + 20000
    for _ in range(8):
        look(after)
    assert t.check()["state"] == "changed" and t.check()["gap"] == pytest.approx(20000, abs=50)


def test_someone_elses_base_changes_nothing(t):
    base_in_step(t)
    before = [dict(d) for d in t.droids]
    for _ in range(8):  # other Iconics, other Hive Mind level, no droid of ours in sight
        t.observe({**NONE, "labels": [label(90000), label(150000), label(12960, 20000), label(43200, 66700)]})
    assert t.check()["state"] == "ok" and [d["status"] for d in t.droids] == [d["status"] for d in before]
    assert len(t.droids) == len(before) and t.hive_share == 1.985


def test_filled_slot_is_not_called_a_match_until_checked(t):
    """Live session: 26/27 became 27/27, and the old Iconic number still 'matched'."""
    look = base_in_step(t)
    t.base = [26, 27]
    lo = panel("LO", "Beskar", 8160, "worker")
    lo["panel"].update(work=[27, 27], working=True, bonus=16200)
    t.observe(lo)
    assert t.check()["state"] == "waiting"
    for _ in range(4):
        look(t.rest_income)
    assert t.check()["state"] == "ok"


def test_protocol_slots_come_from_the_panel(t):
    look = base_in_step(t)
    t.base = [27, 27]
    before, gain = t.snapshot()["total"], t.with_iconics(100, "worker")
    t.observe(panel("SA-5", "Galactic", 336, "protocol", work=[31, 31]))
    prime = panel("SCOURGE PRIME", "Default", None, "protocol", work=[30, 30])
    prime["panel"]["percent"] = 15.0
    t.observe(prime)
    row = t.snapshot()["sections"][3]
    assert (row["working"], row["slots"]) == (2, 4) and t.base == [27, 27]
    assert t.snapshot()["total"] == before and t.with_iconics(100, "worker") == gain and t.check()["state"] == "ok"


def test_spare_that_works_without_a_bonus_is_found(t):
    """Live session: B2 SUPER Rainbow went to work and the base earned only its bare 3.36K more."""
    look = base_in_step(t)
    b2 = t.add("B2 SUPER", "Rainbow", status="spare")
    after = t.rest_income + 3360
    for _ in range(8):
        look(after)
    assert b2["status"] == "working" and t.value(b2) == 3360 and t.check()["state"] == "ok"


def test_partial_walk_does_not_remove_from_a_list_that_fits(t):
    """Live session: a walk that missed LO Beskar took it off a list that matched the game."""
    base_in_step(t)
    for name, variant, bonus in (("B1 HEAVY", "Scourge", 85770), ("ORB-WALKER", "Scourge", 25730),
                                 ("HAUL-R", "Scourge", 38600), ("BB", "Scourge", 21440)):
        t.add(name, variant, bonus=bonus, status="working")
    t.rest_income = t._last_total = t._plain_total()
    t.new_walk()
    t.observe({**NONE, "labels": [label(28080, 111510), label(43200, 85770), label(12960, 25730),
                                  label(19440, 38600), label(10800, 21440)]})
    t.finish_walk()
    assert any(d["name"] == "LO" and d["status"] == "working" for d in t.droids)


def test_mission_sign_and_number_are_one_droid(t):
    """Live session: A-LT's sign and its number in one picture were counted as two."""
    base_in_step(t)
    t.observe({**NONE, "labels": [label(1040, 2060)], "missions": [{"name": "A-LT", "variant": "Scourge"}]})
    assert t._sightings["A-LT~Scourge"]["count"] == 1


def test_section_boost_counts_in_totals_and_swaps(t):
    """Live session: worker piles filled at 33 x 1.1 x 3 credits a second for each credit of income."""
    base_in_step(t)
    t.multiplier = 33
    bal = t.add("BAL-CORE", "Scourge", bonus=2630, status="working")
    alone = t.with_iconics(100, "worker")
    prime = panel("SCOURGE PRIME", "Default", None, "protocol")
    prime["panel"].update(percent=15.0, boost=3.0, craft=None)
    t.observe(prime)
    d = next(d for d in t.droids if d["name"] == "SCOURGE PRIME")
    before = {s["type"]: s["income"] for s in t.snapshot()["sections"]}
    t.set_station(d["id"], "worker")
    after = {s["type"]: s["income"] for s in t.snapshot()["sections"]}
    assert after["worker"] == pytest.approx(3 * before["worker"]) and after["battle"] == before["battle"]
    assert t.real(t.value(bal) * t.boost("worker")) == pytest.approx(3.23e6 / 9, rel=0.01)  # its pile, as filmed
    assert t.with_iconics(100, "worker") == pytest.approx(alone + 200 + 30)  # D-O is a worker too: its 15% share also triples
    t.start_scan()
    assert t.boost("worker") == 3


def test_last_section_and_crafting_are_worked_out(t):
    for name, variant, boost, craft in (("SCOURGE PRIME", "Default", 3.0, None), ("SA-5", "Stellar", 1.56, None),
                                        ("SA-5", "Galactic", 1.48, None), ("SA-5", "Scourge", None, 8.4)):
        p = panel(name, variant, 14, "protocol")
        p["panel"].update(boost=boost, craft=craft)
        t.observe(p)
        d = next(d for d in t.droids if (d["name"], d["variant"]) == (name, variant))
        if name == "SCOURGE PRIME" or variant == "Stellar":
            t.set_station(d["id"], "worker" if name == "SCOURGE PRIME" else "astromech")
    where = {(d["name"], d["variant"]): d["station"] for d in t.droids}
    assert where[("SA-5", "Galactic")] == "battle" and where[("SA-5", "Scourge")] == "crafting"


def test_companion_and_worker_trade_places(t):
    """Live session: EGL went to work and the BAL-CORE it replaced became the companion."""
    look = base_in_step(t)
    egl = t.add("EGL", "Beskar", status="companion")
    r6 = t.add("R6", "Beskar", status="spare")  # earns the same, but its section is full
    t.settings(slots={"astromech": 1})
    old = t.add("BAL-CORE", "Scourge", bonus=2630, status="working")
    t.add("MECHA-DROID", "Gold", status="companion")
    t.rest_income = t._last_total = t._plain_total()
    after = t.rest_income + 27155
    for _ in range(2):
        t.observe({**NONE, "hud": {"companions": ["BAL-CORE", "MECHA-DROID"]}})
    assert old["status"] == "companion" and t.check()["state"] == "waiting"
    for _ in range(8):
        look(after)
    assert egl["status"] == "working" and r6["status"] == "spare" and t.check()["state"] == "ok"


def test_replacing_a_scourge_costs_a_hive_level(t):
    """Live session: R7 Rainbow for A-LT Scourge took the base from 716,533 down to 699,000 a second."""
    base_in_step(t)
    t.add("SCOURGE PRIME", "Default", status="working")["station"] = "worker"
    for name, bonus in (("B1 HEAVY", 85770), ("HAUL-R", 38590)):
        t.add(name, "Scourge", bonus=bonus, status="working")
    r7 = t.add("R7", "Rainbow", status="spare")
    t.slot_override = {**t.slot_override, "astromech": 1, "worker": 2}
    assert t.value(r7) == 12000 and not any(s["name"] == "R7" for s in t.suggestions())
    alt = next(d for d in t.droids if d["name"] == "A-LT")
    alt["status"], r7["status"] = "companion", "working"  # done anyway: advise to undo it
    move = next(s for s in t.suggestions() if s["name"] == "A-LT")
    level = sum(d["bonus"] for d in t.droids if d["status"] == "working" and d["bonus"]) / 19  # level 20 is 19 steps
    assert move["replaces"]["name"] == "R7"
    assert move["gain"] == pytest.approx(t.real(1.15 * (3090 + level - 12000)), rel=0.02)


def test_chip_station_droid_is_recognised_and_improved(t):
    """Live session: R6 Beskar stood at the 30/m sign and was wrongly offered as a spare."""
    now = [5000.0]
    t.clock = lambda: now[0]
    r6 = t.add("R6", "Beskar", status="spare")
    t.add("SA-5", "Scourge", status="spare")
    t.add("BAL-CORE", "Scourge", status="spare")  # only a Rare, so it makes less than R6
    t.add("STRIKE-ORB", "Kyber", status="spare")
    t.observe(panel("R6", "Beskar", 10200, "astromech", working=False))
    now[0] += 5
    t.observe({**NONE, "chips": 30})
    assert r6["status"] == "spare"  # could be chance
    now[0] += 60
    t.observe(panel("R6", "Beskar", 10200, "astromech", working=False))
    t.observe({**NONE, "chips": 30})
    assert r6["status"] == "chips" and t.snapshot()["chips"]["rate"] == 30
    t.observe(panel("R6", "Beskar", 10200, "astromech", working=False))
    assert r6["status"] == "chips"
    t.slot_override = {**t.slot_override, "worker": 0, "battle": 0}
    tip = next(s for s in t.suggestions() if s["action"] == "chips")
    assert (tip["name"], tip["chips"], tip["makes"]) == ("STRIKE-ORB", 18, 48)
    now[0] += 60  # swapped
    t.observe(panel("STRIKE-ORB", "Kyber", 662, "battle", working=False))
    for _ in range(2):
        now[0] += 3
        t.observe({**NONE, "chips": 48})
    assert t.snapshot()["chips"]["name"] == "STRIKE-ORB" and r6["status"] == "spare"


def test_super_rebirth_payouts_and_timing(t):
    from droidtracker.tracker import super_nova
    assert [super_nova(r) for r in (12, 17, 18, 20, 27, 35)] == [11, 46, 56, 79, 191, 379]
    assert t.super_plan(1e8)["ready"] is False
    t.rebirths, t.path_no, t.credits = 18, "4", 450e9
    plan = t.super_plan(1e8)
    assert plan["best"] is None and [r["crystals"] for r in plan["rows"][:3]] == [56, 67, 79]
    assert plan["rows"][1]["seconds"] == 3600 and round(plan["rows"][1]["worth_after"], 1) == 5.1
    for hours, best in ((3, 18), (8, 19), (200, 23)):  # just past or short of the break-even
        t.settings(run_hours=hours)
        assert t.super_plan(1e8)["best"] == best
    for _ in range(2):  # the rank falls back to the start: a new run
        t.observe({**NONE, "hud": {"rebirths": 1, "credits": 5000.0}})
    assert t.rebirths == 1 and t.run_hours == 0


def test_one_droid_too_many_means_one_left(t):
    """Live session: MPH went in for R7, one Iconic label showed the new total, and the list kept both."""
    t.add("BB-8", "Default", status="working")
    t.add("B1 HEAVY", "Beskar", status="working", bonus=0)
    r7 = t.add("R7", "Rainbow", status="working", bonus=0)
    mph = t.add("MPH", "Stellar", status="working", bonus=0)
    assert mph["type"] == "astromech"
    t.rest_income, t.base = 20400 + 12000.0, [3, 28]
    t._totals = [(t.clock(), (20400 + 55200) * 0.15)]
    t.observe(NONE)
    assert r7["status"] == "spare" and mph["status"] == "working" and t.check()["state"] == "ok"


def test_rebirth_droids_say_where_they_are(t):
    t.rebirths, t.path_no = 18, "4"  # next: B2-RP Rainbow, MECHA-DROID Diamond, R7 Rainbow
    t.add("B2-RP", "Rainbow", status="working")
    r7 = t.add("R7", "Rainbow", status="spare")
    t.edit(r7["id"], status="chips")
    t.add("MECHA-DROID", "Gold", status="companion")
    need = {n["name"]: n for n in t.snapshot()["rebirth_plan"][0]["need"]}
    assert [(need[k]["have"], need[k]["own"]["at"]["doing"]) for k in ("B2-RP", "R7", "MECHA-DROID")] == [
        (True, "working"), (True, "chips"), (False, "companion")]
    assert need["MECHA-DROID"]["own"]["variant"] == "Gold"


def test_upgraded_companion_replaces_the_old_one(t):
    now = [100.0]
    t.clock = lambda: now[0]
    t.add("MECHA-DROID", "Gold", status="companion")
    now[0] += 60
    t.add("MECHA-DROID", "Rainbow", status="companion")
    for _ in range(2):
        t.observe({**NONE, "hud": {"companions": ["MECHA-DROID"]}})
    assert [d["variant"] for d in t.droids] == ["Rainbow"]


def test_droid_that_left_work_loses_its_old_neighbours(t):
    t.add("BB", "Scourge", status="working")
    r7 = t.add("R7", "Rainbow", status="working")
    t._near = {"R7~Rainbow": {"BB~Scourge": 3}, "BB~Scourge": {"R7~Rainbow": 3}}
    t.observe(NONE)
    assert t.whereabouts(r7)["near"]
    r7["status"] = "spare"
    t.observe(NONE)
    assert not t.whereabouts(r7)["near"] and not t.whereabouts(r7)["seen"]


def test_rebirth_offers_lower_tiers_to_upgrade(t):
    now = [100.0]
    t.clock = lambda: now[0]
    t.rebirths, t.path_no = 19, "4"  # next: CYCLO-GRAV, MONO-WLKR and OPTI-STRK, all Rainbow
    t.add("CYCLO-GRAV", "Gold", status="spare")
    now[0] += 60
    t.add("CYCLO-GRAV", "Default", status="spare")
    t.add("OPTI-STRK", "Diamond", status="working")
    t.add("BB", "Scourge", status="companion")
    t.add("KT", "Beskar", status="companion")
    t.lounge = [1, 14]  # so the Gold one, seen longest ago, looks sold
    need = {n["name"]: n for n in t.snapshot()["rebirth_plan"][0]["need"]}
    assert not any(n["have"] for n in need.values())
    assert need["CYCLO-GRAV"]["own"]["variant"] == "Default" and need["CYCLO-GRAV"]["maybe"]["variant"] == "Gold"
    assert need["CYCLO-GRAV"]["maybe"]["upgrade"] == {"chips": 3700, "exact": True}
    assert need["CYCLO-GRAV"]["own"]["upgrade"] == {"chips": 4100, "exact": True}
    assert need["OPTI-STRK"]["own"]["upgrade"] == {"chips": 2500, "exact": True}
    assert need["MONO-WLKR"]["own"] is None and need["MONO-WLKR"]["maybe"] is None


def test_super_rebirth_starts_over_by_itself(t):
    t.rebirths, t.path_no, t.multiplier, t.credits, t.rest_income, t.base = 19, "4", 35.6, 9e11, 7e5, [28, 28]
    t.add("R7", "Rainbow", status="working")
    for hud in ({"rebirths": 1, "credits": 9e11}, {"rebirths": 19, "credits": 1.9e6, "multiplier": 35.6},  # a misread; an ordinary rebirth
                {"credits": 25.0, "multiplier": 25.2}):  # one look is not enough
        t.observe({**NONE, "hud": hud})
        assert t.droids and t.multiplier == 35.6
    t.observe({**NONE, "hud": {"credits": 25.0, "multiplier": 25.2}})  # rank not read this time
    snap = t.snapshot()
    assert not snap["droids"] and (snap["rebirths"], snap["path_no"], snap["multiplier"]) == (0, "5", 25.2)
    assert snap["base"] is None and t.rest_income is None and t.run_hours == 0
    assert "R7" in t.path.with_name(t.path.stem + "_before_super_rebirth.json").read_text("utf8")
    t.observe({**NONE, "hud": {"credits": 5000.0, "multiplier": 25.2}})
    assert t.credits == 5000.0


def test_nova_plan_buys_what_the_crystals_allow(t):
    items = {"Credits": ("Level 7", 30), "Scrap Value": ("Level 2", 85), "Pickaxe Mastery": ("9/13", 90), "Upgrade Chip Scrap": ("5/10", 25),
             "Flawless Charm": ("2/5", 5)}
    t.observe({**NONE, "nova": {"crystals": 195.0, "items": {k: {"level": a, "price": b} for k, (a, b) in items.items()}}})
    plan = t.snapshot()["nova"]
    assert [b["name"] for b in plan["buy"]] == ["Scrap Value", "Upgrade Chip Scrap", "Credits"] and plan["left"] == 55
    assert [b["name"] for b in plan["later"]] == ["Pickaxe Mastery"]
    t.observe({**NONE, "nova": {"crystals": 165.0, "items": {"Credits": {"level": "Level 7", "price": None}}}})
    assert t.nova["Credits"]["price"] == 30 and t.crystals == 165
    for n in (20, 21, 21):  # the counter on the normal screen needs two looks that agree
        t.observe({**NONE, "hud": {"crystals": n}})
    assert t.crystals == 21


@pytest.mark.parametrize("before, after, reset", [
    (25.2, 50.3, False), (71.2, 35.6, False), (71.2, 36.4, False), (35.6, 72.8, False), (35.6, 36.4, False),
    (35.6, 25.2, True), (71.2, 25.2, True), (71.2, 50.3, True), (35.6, 50.3, True)])
def test_a_boost_is_not_a_super_rebirth(t, before, after, reset):
    t.rebirths, t.multiplier = 19, before
    t.add("R7", "Rainbow", status="working")
    for _ in range(3):
        t.observe({**NONE, "hud": {"credits": 5000.0, "multiplier": after}})
    assert (not t.droids) == reset and t.multiplier == after


def checked(t):
    r = t.snapshot()["rescan"]
    json.dumps(r)
    return r["state"], {(i["name"], i["seen"]) for i in r["items"]}


def test_rescan_removes_only_what_you_confirm(t):
    r5, r4 = t.add("R5", "Gold", status="working"), t.add("R4", "Gold", status="working")
    lounge = t.add("R9", "Gold", status="spare")
    assert t.start_rescan("astromech")
    t.observe(panel("R5", "Gold", r5["income"], "astromech"))
    assert checked(t) == ("looking", {("R5", True), ("R4", False)})
    t.finish_rescan()
    assert checked(t)[0] == "review" and len(t.droids) == 3  # nothing left the list yet
    assert t.settle_rescan([r4["id"], r5["id"], lounge["id"]])  # seen ones and other areas are safe
    assert [d["name"] for d in t.droids] == ["R5", "R9"] and checked(t)[0] == "done"
    t.close_rescan()
    assert t.snapshot()["rescan"] is None


def test_rescan_still_counts_panels_opened_during_the_review(t):
    r5 = t.add("R5", "Gold", status="working")
    t.start_rescan("astromech"), t.finish_rescan()
    t.observe(panel("R5", "Gold", r5["income"], "astromech"))
    assert t.settle_rescan([r5["id"]]) and len(t.droids) == 1


def test_rescan_ticks_one_twin_and_says_so(t):
    a, b = (t.add("R5", "Gold", status="spare") for _ in range(2))
    t.start_rescan("lounge")
    for _ in range(2):  # the same panel opened twice
        t.observe(panel("R5", "Gold", a["income"], "astromech", working=False)), t.observe(NONE)
    assert sorted((i["seen"], i["twin"]) for i in t.snapshot()["rescan"]["items"]) == [(False, True), (True, False)]


def test_rescan_lounge_is_not_fooled_by_a_working_twin(t):
    a = t.add("R5", "Gold", status="working")
    t.add("R5", "Gold", status="spare")
    t.start_rescan("lounge")
    t.observe(panel("R5", "Gold", a["income"], "astromech", working=True))
    assert checked(t)[1] == {("R5", False)}


def test_rescan_shows_new_droids_and_can_move_to_spares(t):
    r4 = t.add("R4", "Gold", status="working")
    t.start_rescan("astromech")
    t.observe(panel("R5", "Gold", 6, "astromech"))
    assert [i["name"] for i in t.snapshot()["rescan"]["found"]] == ["R5"]
    t.finish_rescan(), t.settle_rescan([r4["id"]], "spare")
    assert r4["status"] == "spare" and len(t.droids) == 2


def test_rescan_ticks_companions_named_on_screen(t):
    t.add("R5", "Gold", status="companion"), t.add("R4", "Gold", status="companion")
    t.start_rescan("lounge")
    t.now[0] += 5
    for _ in range(2):
        t.observe({**NONE, "hud": {"companions": ["R5"]}})
    assert checked(t)[1] == {("R5", True), ("R4", False)}


def test_rescan_rebirth_and_nova(t):
    t.start_rescan("rebirth")
    rows = c.REBIRTHS["3"]["4"]["need"]
    t.observe({**NONE, "rebirth": {"rank": 4, "names": [rows[0][0]]}})
    assert checked(t)[0] == "looking"  # not all names read yet
    t.observe({**NONE, "rebirth": {"rank": 4, "names": [n for n, _ in rows]}})
    assert checked(t)[0] == "done" and t.rebirths == 3
    shop = {"crystals": 21, "items": {"Credits": {"level": "Level 9", "price": 38.0}}}
    t.observe({**NONE, "nova": {**shop, "items": {**shop["items"], "Crafting Speed": {"level": "Level 6", "price": 93.0}}}})
    t.now[0] += 60
    t.start_rescan("nova"), t.observe({**NONE, "nova": shop})
    assert checked(t)[1] == {("Credits", True), ("Crafting Speed", False)}
    t.finish_rescan()
    assert "1 others" not in t.snapshot()["rescan"]["text"] and len(t.nova) == 2


def test_rescan_stops_for_a_walk_and_waits_during_one(t):
    t.start_rescan("battle"), t.new_walk()
    assert t.rescan is None and not t.start_rescan("battle") and not t.start_rescan("nowhere")


def test_rescan_suggests_removals_only_after_a_real_look(t):
    mine = [t.add(n, "Gold", status="spare") for n in ("R5", "R4", "R9")]
    t.lounge = [2, 7]
    t.start_rescan("lounge")
    for d, enough in zip(mine, (False, True)):
        t.observe(panel(d["name"], "Gold", d["income"], "astromech", working=False))
        assert t.snapshot()["rescan"]["enough"] is enough


def test_unsure_rank_never_wipes_the_list(t):
    """Live: the counter beside the rank read 19, then the real rank 1, and the list was cleared."""
    t.rebirths, t.multiplier = 1, 51.2
    t.add("R7", "Rainbow", status="working")
    for h in ({"rebirths_maybe": 19}, {"rebirths_maybe": 19}, {"rebirths": 1}, {"rebirths": 1}, {"rebirths_maybe": 2}, {"rebirths_maybe": 2}):
        t.observe({**NONE, "hud": {"credits": 5000.0, "multiplier": 51.2, **h}})
    assert t.rebirths == 1 and len(t.droids) == 1
    for _ in range(2):  # a rebirth raises the multiplier too
        t.observe({**NONE, "hud": {"credits": 5000.0, "multiplier": 52.1, "rebirths_maybe": 2}})
    assert t.rebirths == 2 and len(t.droids) == 1


def test_a_second_reset_keeps_the_first_saved_list(t):
    for n in ("R7", "R5"):
        t.droids = []
        t.add(n, "Default")
        t._new_run(0, 25.0)
    files = sorted(t.path.parent.glob("*before_super_rebirth*.json"))
    assert [json.loads(f.read_text("utf8"))["droids"][0]["name"] for f in files] == ["R7", "R5"]


def advice(t):
    r = t.snapshot()["resting"]
    json.dumps(r)
    return {f"{d['name']} {d['variant']}": d["do"] for d in r["companions"] + r["droids"]}


@pytest.fixture
def full(t):
    """Rank 20: every slot is taken by a strong droid and the list knows them all."""
    t.rebirths, t.path_no = 20, "1"
    for kind, name in (("worker", "BAL-CORE"), ("astromech", "R9"), ("battle", "NAV-EX")):
        for _ in range(t.slots(kind)):
            t.add(name, "Stellar", income=1e6, status="working")
    n = len(t.droids)
    t.base = [n, n]
    t.lounge = [6, 12]
    return t


def unneeded(t, kind):
    used = {n for r in t.rebirth_plan(3) for n in (x["name"] for x in r["need"])}
    return next(n for n, d in sorted(c.DROIDS.items()) if d["type"] == kind and n not in used and d["rarity"] == "Common")


def test_lounge_sells_only_what_is_known_to_be_useless(full):
    t, name = full, unneeded(full, "worker")
    d = t.add(name, "Default", status="spare")
    assert advice(t) == {f"{name} Default": "sell"}
    t.now[0] += 3600  # not seen for an hour
    assert advice(t) == {f"{name} Default": "check"}
    d["seen"] = t.now[0]
    t.droids.remove(next(x for x in t.droids if x["type"] == "worker" and x["status"] == "working"))
    assert advice(t) == {f"{name} Default": "check"}  # someone at work there is unknown, maybe weaker


def test_lounge_puts_a_better_droid_to_work(full):
    full.add("BAL-CORE", "Kyber", income=9e6, status="companion")
    assert advice(full)["BAL-CORE Kyber"] == "work"


def test_lounge_keeps_what_rebirths_need_and_iconics(full):
    need = full.rebirth_plan(3)[2]["need"][0]
    full.add(need["name"], need["variant"], income=1, status="spare")
    lower = full.rebirth_plan(3)[1]["need"][0]
    full.add(lower["name"], "Default", income=1, status="spare")
    a = advice(full)
    assert a[f"{need['name']} {need['variant']}"] == "keep" and a[f"{lower['name']} Default"] == "keep"
    full.add("BB-8", "Default", status="spare")
    assert advice(full)["BB-8 Default"] in ("keep", "work")


def test_lounge_keeps_a_droid_for_a_slot_that_opens_soon(full):
    t = full
    t.rebirths = 13
    for kind in ("worker", "astromech", "battle"):
        mine = [d for d in t.droids if d["type"] == kind]
        for d in mine[t.slots(kind):]:
            t.droids.remove(d)
    t.base = [len(t.droids)] * 2
    name = unneeded(t, "worker")
    t.add(name, "Default", status="spare")
    assert c.slots_at("worker", 16) > c.slots_at("worker", 13) and advice(t)[f"{name} Default"] == "keep"


def test_lounge_folds_away_what_cannot_fit(t):
    t.lounge = [1, 12]
    for n in ("GONK", "MOUSE", "ROLL-R", "BAL-CORE"):
        t.now[0] += 1
        t.add(n, "Default", status="spare")
    r = t.snapshot()["resting"]
    assert [d["name"] for d in r["away"]] == ["GONK"] and len(r["droids"]) == 3


def test_one_free_slot_is_not_promised_to_every_section(t):
    t.rebirths = 8
    t.lounge, t.base = [3, 12], [17, 18]  # the list knows none of the 17
    for n, k in (("BAL-CORE", "worker"), ("R9", "astromech"), ("NAV-EX", "battle")):
        t.add(n, "Kyber", status="spare")
    s = t.snapshot()
    moves = [m for m in s["suggestions"] if m["action"] == "move"]
    assert len(moves) == 3 and all("Only 1 slot is free" in m["note"] for m in moves)
    assert all("if it has a free slot" in d["why"] for d in s["resting"]["droids"])
    t.droids, t.base = [], [0, 9]  # an empty base: every section really has room
    t.rebirths = 0
    t.add("R9", "Kyber", status="spare")
    assert t.snapshot()["resting"]["droids"][0]["why"].startswith("Put it in the astromech section, in an empty slot.")


def test_iconic_is_not_swapped_out_while_droids_are_missing_from_the_list(t):
    t.rebirths = 8
    t.add("BB-8", "Default", status="working"), t.add("R4", "Kyber", income=8440, status="working")
    t.add("R9", "Kyber", income=9120, status="companion")
    t.base = [18, 18]
    old = lambda: [m["replaces"]["name"] for m in t.snapshot()["suggestions"] if m["action"] == "move"]
    assert old() == ["R4"]
    t.base = [2, 2]  # the list knows them all
    assert old() == ["BB-8"]


def protocol(name="SA-5", variant="Default", work=(20, 20), **kw):
    f = panel(name, variant, 14.0, "protocol", list(work))
    f["panel"].update({"boost": 1.08, "craft": None, **kw})
    return f


GAME = {**NONE, "hud": {"multiplier": 73.5, "companions": []}}


@pytest.fixture
def p2(t):
    """Both protocol slots are taken: 18 regular droids at work, and 20 of 20 in all."""
    t.rebirths, t.multiplier, t.base = 8, 73.5, [18, 18]
    return t


def sa5(t):
    return [d for d in t.droids if d["name"] == "SA-5" and d["status"] == "working"]


def test_identical_protocol_droid_is_found_by_the_games_count(p2):
    t = p2
    t.start_rescan("protocol")
    for f in (protocol(), protocol()):  # one panel, kept open
        t.observe(f)
    assert len(sa5(t)) == 1
    for f in (GAME, protocol(), GAME, protocol(), GAME, protocol()):  # never more than there are slots
        t.observe(f)
    assert len(sa5(t)) == 2 and all(d["boost"] == 1.08 for d in sa5(t))
    r = t.snapshot()["rescan"]
    assert len(r["found"]) == 2 and r["need"] == 2


def test_reopened_protocol_panel_is_no_twin_when_a_slot_is_free(p2):
    for f in (protocol(work=(19, 20)), GAME, protocol(work=(19, 20))):
        p2.observe(f)
    assert len(sa5(p2)) == 1


def test_assumed_twin_goes_when_another_protocol_droid_turns_up(p2):
    for f in (protocol(), GAME, protocol(), GAME, protocol(variant="Stellar", boost=1.56)):
        p2.observe(f)
    assert sorted(d["variant"] for d in sa5(p2)) == ["Default", "Stellar"]


def test_add_its_twin_by_hand_during_a_rescan(t):
    r5 = t.add("R5", "Gold", status="working")
    t.start_rescan("astromech")
    assert not t.add_twin(r5["id"])  # not seen yet
    t.observe(panel("R5", "Gold", r5["income"], "astromech"))
    assert t.add_twin(r5["id"]) and [d["status"] for d in t.droids] == ["working"] * 2
    t.finish_rescan()
    assert t.snapshot()["rescan"]["state"] == "done"


def event(t, name="Red Kyber", ends=80000.0, boost=2.5, goal=(3, 10), short=None):
    left = ends - t.now[0]
    return {**NONE, "events": {"main": {"name": name, "left": left}, "short": short, "boost": boost, "goal": list(goal)}}


def test_event_needs_two_looks_and_survives_a_restart(t):
    t.multiplier = 73.5
    t.observe(event(t))
    assert not t.snapshot()["events"]["now"]
    t.now[0] += 4
    t.observe(event(t, name=None)), t.observe(event(t))
    e = t.snapshot()["events"]["now"][0]
    json.dumps(e)
    assert (e["name"], e["boost"], e["goal"]) == ("Red Kyber", 2.5, [3, 10]) and e["after"] == pytest.approx(29.4) and "5 Nova" in e["note"]
    again = Tracker(t.path, clock=lambda: t.now[0])
    assert again.snapshot()["events"]["now"][0]["name"] == "Red Kyber"
    t.now[0] = 80001.0
    s = t.snapshot()["events"]
    assert not s["now"] and s["past"][0]["name"] == "Red Kyber"


def test_short_event_is_shown_beside_the_long_one(t):
    for left in (75, 71):
        t.observe(event(t, short={"name": "Stellar Surge", "left": left}))
        t.now[0] += 4
    assert [e["name"] for e in t.snapshot()["events"]["now"]] == ["Red Kyber", "Stellar Surge"]
    t.now[0] += 100
    assert [e["name"] for e in t.snapshot()["events"]["now"]] == ["Red Kyber"]


@pytest.mark.parametrize("before, after", [(55.2, 69.1), (73.5, 29.4), (89.0, 35.6), (89.0, 36.4), (71.2, 89.0), (35.6, 89.0)])
def test_an_event_boost_changing_is_not_a_super_rebirth(t, before, after):
    t.rebirths, t.multiplier = 19, before
    t.add("R7", "Rainbow", status="working")
    for _ in range(3):
        t.observe({**NONE, "hud": {"credits": 5000.0, "multiplier": after}})
    assert len(t.droids) == 1 and t.multiplier == after


def test_super_rebirth_during_an_event_is_still_seen(t):
    t.rebirths, t.multiplier = 19, 89.0  # 35.6 x 2.5
    t.add("R7", "Rainbow", status="working")
    for _ in range(3):
        t.observe({**NONE, "hud": {"credits": 5000.0, "multiplier": 63.0}})
    assert not t.droids


def test_rebirth_done_while_the_app_was_closed_is_noticed(t):
    for _ in range(2):
        t.observe({**NONE, "hud": {"rebirths": 8, "multiplier": 73.5, "credits": 100.0}})
    t.save()
    again = Tracker(t.path, clock=lambda: t.now[0])
    for _ in range(2):
        again.observe({**NONE, "hud": {"rebirths_maybe": 9, "multiplier": 75.1, "credits": 100.0}})
    assert again.rebirths == 9


def earn(t, readings, step=5):
    for v in readings:
        t.now[0] += step
        t.observe({**NONE, "hud": {"credits": float(v)}})


def test_real_earnings_are_counted_and_used_for_the_super_rebirth(t):
    t.rebirths, t.path_no, t.run_hours = 15, "5", 4.0
    earn(t, [k * 1e9 for k in range(1, 170)])
    assert t.snapshot()["pay"] is None  # not enough play watched yet
    earn(t, [k * 1e9 for k in range(170, 260)])
    snap = t.snapshot()
    json.dumps(snap)
    assert snap["pay"]["rate"] == pytest.approx(2e8, rel=0.01)
    assert snap["super"]["rows"][2]["seconds"] == pytest.approx(130e9 / 2e8, rel=0.01)
    assert Tracker(t.path, clock=lambda: t.now[0]).pay_rate()["rate"] == pytest.approx(2e8, rel=0.02)
    t._new_run(0, 25.2)
    assert t.pay_rate() is None


def test_misreads_spending_and_breaks_do_not_count_as_earning(t):
    earn(t, [100e9, 100e9, 10e9, 100e9, 100e9, 900e9, 100e9, 101e9, 5e5, 48e9, 48e9, 48e9])
    assert sum(v for _, v in t.pay) == pytest.approx(49e9, rel=0.001)
    before = [list(p) for p in t.pay]
    t.now[0] += 3600
    earn(t, [70e9, 70e9])
    assert sum(s for s, _ in t.pay) < sum(s for s, _ in before) + 20


def test_only_the_last_hour_of_play_counts(t):
    earn(t, [1e9 + k * 1e6 for k in range(1500)])
    assert sum(s for s, _ in t.pay) <= 3700


def test_shopping_list_to_rank_20(t):
    t.rebirths, t.path_no = 15, "5"
    t.add("PROTO-ROLLER", "Gold", status="companion"), t.add("BB9", "Default", status="spare")
    for _ in range(2):
        t.observe({**NONE, "chip_cut": 0.08, "hud": {"chip_count": 17650.0}})
    s = t.snapshot()["shopping"]
    json.dumps(s)
    rows = {r["name"]: r for r in s["rows"]}
    assert (s["to"], s["have"], s["cut"]) == (20, 17650.0, 0.08) and len(rows) == 7
    assert [n for n, r in rows.items() if r["done"]] == ["PROTO-ROLLER"]
    assert rows["BB9"]["variant"] == "Rainbow" and rows["BB9"]["own"]["variant"] == "Default" and rows["BB9"]["chips"] == 368 + 1104 + 2300
    assert rows["B2-RP"]["had"] == 15 and rows["R7"]["had"] is None and rows["R7"]["cost"] == 37e6
    chips = {x["rank"]: x["chips"] for x in s["chips"]}
    assert chips[16] == 368 and chips[19] == 2 * 368 + 3 * 1472 + 3772 and chips[20] == 4 * 3772 + 2 * 1472
    t.rebirths = 48
    assert t.snapshot()["shopping"]["to"] == 50
    t.rebirths = 50
    assert t.snapshot()["shopping"]["rows"] == []


def test_kept_droids_that_may_be_sold_are_named_as_such(t):
    t.rebirths, t.path_no, t.lounge = 15, "5", [0, 12]
    for v in ("Gold", "Gold", "Diamond"):
        t.add("R7", v, status="spare")
    row = next(r for r in t.snapshot()["shopping"]["rows"] if r["name"] == "R7")
    assert row["maybe"] and row["had"] is None


def test_alert_when_a_needed_droid_arrives(t):
    rang = []
    t.on_alert = lambda: rang.append(t.alert["name"])
    t.rebirths, t.path_no = 15, "5"
    t.add("BB9", "Default", status="spare")
    see = lambda *names: t.observe({**NONE, "passing": [{"name": n, "variant": "Default"} for n in names]})
    see("BB9", "MOUSE")  # one you have, one no rebirth asks for
    assert not rang and t.snapshot()["alert"] is None
    see("R7")
    a = t.snapshot()["alert"]
    json.dumps(a)
    assert rang == ["R7"] and (a["rank"], a["need"]) == (16, "Gold")
    for _ in range(5):  # still in view
        t.now[0] += 20
        see("R7")
    assert rang == ["R7"]
    t.now[0] += 100
    assert t.snapshot()["alert"] is None
    see("R7")
    t.settings(alerts_on=False)
    see("OPTI-STRK")
    assert rang == ["R7", "R7"] and t.snapshot()["alert"]["name"] == "OPTI-STRK"
    assert Tracker(t.path, clock=lambda: t.now[0]).alerts_on is False


def test_no_alert_for_rebirths_far_ahead(t):
    rang = []
    t.on_alert = lambda: rang.append(1)
    t.rebirths, t.path_no = 2, "5"
    t.observe({**NONE, "passing": [{"name": "R7", "variant": "Default"}]})
    assert not rang


def test_quick_looks_only_search_for_what_is_needed(t):
    rang = []
    t.on_alert = lambda: rang.append(1)
    t.rebirths, t.path_no = 15, "5"
    t.add("BB9", "Default", status="spare")
    assert "R7" in t.wanted()
    assert "BB9" in t.wanted()  # yours is too low, and a better one passing would save the upgrade
    t.see_quick([{"name": "R7", "variant": "Default"}], [])
    t.observe({**NONE, "passing": [{"name": "R7", "variant": "Default"}]})  # the slower look sees it too
    assert rang == [1]
    t.settings(alerts_on=False)
    assert t.wanted() == set()


def test_alert_works_without_a_version(t):
    t.rebirths, t.path_no = 15, "5"
    t.see_quick([{"name": "R7", "variant": None}], [])
    a = t.snapshot()["alert"]
    json.dumps(a)
    assert a["name"] == "R7" and a["variant"] is None


def money(t, *readings):
    for credits, mult in readings:
        for _ in range(2):  # a big change needs two looks
            t.now[0] += 5
            t.observe({**NONE, "hud": {"credits": float(credits), "multiplier": mult}})


def test_session_totals_survive_a_restart_but_not_a_long_break(t):
    money(t, (100e9, 87.5), (150e9, 87.5), (120e9, 87.5))
    assert (t.session["earned"], t.session["spent"]) == (50e9, 30e9)
    again = Tracker(t.path, clock=lambda: t.now[0])
    assert (again.session["earned"], again.session["spent"]) == (50e9, 30e9)
    t.now[0] += 1800
    again.observe({**NONE, "hud": {"credits": 130e9, "multiplier": 87.5}})
    assert again.session["earned"] == 60e9
    t.now[0] += 3700
    again.observe({**NONE, "hud": {"credits": 131e9, "multiplier": 87.5}})
    assert again.session["earned"] == 1e9 and again.session["spent"] == 0


def test_a_rebirth_is_not_spending(t):
    money(t, (2.5e12, 88.0), (1.36e6, 90.0), (18e9, 90.0))  # seen right away
    assert t.session["spent"] == 0
    money(t, (500e9, 90.0), (40e9, 92.0))  # first seen after collecting again
    assert t.session["spent"] == 0
    money(t, (20e9, 92.0))
    assert t.session["spent"] == 20e9


def heads(t, *labels, times=4, step=25):
    for _ in range(times):
        t.now[0] += step
        t.see_quick([], [{"income": float(v), "bonus": None, **({"pile": True} if pile else {})} for v, pile in labels])


def at_work(t):
    return sorted((d["name"], d["variant"], round(d["income"])) for d in t.droids if d["status"] == "working")


def test_droids_without_hive_bonus_are_found_by_their_number(t):
    t.rebirths = 20
    t.add("R2", "Kyber", 126720, status="working")
    heads(t, (126720, True), (772200, True))
    assert ("BB9", "Kyber", 772200) in at_work(t)


def test_a_number_that_passes_by_or_has_no_pile_adds_nothing(t):
    t.rebirths = 20
    t.add("R2", "Kyber", 126720, status="working")
    heads(t, (126720, True), (772200, True), times=1)
    heads(t, (126720, True), (199580, False))
    heads(t, (126720, True), (6000, True))  # fits many droids
    assert len(t.droids) == 1


def test_numbers_in_someone_elses_base_add_nothing(t):
    t.rebirths = 20
    heads(t, (772200, True), (121970, True), times=8)
    assert not t.droids


def test_iconic_numbers_are_not_droids(t):
    t.rebirths = 20
    t.add("R2", "Kyber", 126720, status="working")
    t.add("BB-8", "Default", status="working")
    heads(t, (126720, True), (345760, True), (576270, True), times=6)
    assert len(t.droids) == 2
    assert abs(t.rest_income / 2305000 - 1) < 0.001


def test_a_spare_with_a_credit_pile_went_to_work(t):
    t.rebirths = 20
    d = t.add("BB9", "Kyber", 772200, status="spare")
    heads(t, (772200, False))
    assert d["status"] == "spare"
    heads(t, (772200, True), times=2)
    assert d["status"] == "working"


def test_a_full_section_makes_room(t):
    t.rebirths = 0  # astromech has 3 slots
    for name, income in (("R2", 126720), ("TRAK-R", 94380), ("ORB-WALKER", 51480)):
        t.now[0] += 60
        t.add(name, "Kyber", income, status="working")
    t.add("BB9", "Kyber", 772200, status="spare")
    heads(t, (126720, True), (94380, True), (772200, True))
    assert [n for n, _, _ in at_work(t)] == ["BB9", "R2", "TRAK-R"]


def kyber(name, income, working=True):
    return {**NONE, "panel": {"name": name, "variant": "Kyber", "type": c.DROIDS[name]["type"], "income": float(income), "percent": None,
            "boost": None, "craft": None, "bonus": None, "hive": None, "working": working, "sure": True, "companion": False,
            "work": [20, 30], "lounge": [3, 15]}}


def test_kyber_twins_with_different_strengths_are_two_droids(t):
    for income in (8870, 11820, 8870):
        t.observe(kyber("EG-58", income))
    assert at_work(t) == [("EG-58", "Kyber", 8870), ("EG-58", "Kyber", 11820)]
    heads(t, (11830, True))  # the number over its head is rounded, its panel's is cut off
    assert len(t.droids) == 2


def test_activating_a_kyber_droid_keeps_it_one_droid(t):
    t.observe(kyber("BB9", 214500, False))
    t.observe(kyber("BB9", 772200, False))
    assert [(d["name"], d["income"]) for d in t.droids] == [("BB9", 772200)]


def test_spares_long_gone_leave_the_list_but_legendaries_stay(t):
    t.lounge = [1, 15]
    for name in ("R3", "MOUSE", "CB", "OPTI-STRK", "R5"):
        t.add(name, "Kyber" if name != "OPTI-STRK" else "Diamond", status="spare")
    for _ in range(4 * 8):  # four hours of play
        t.now[0] += 450
        t.observe(NONE)
    t.add("GONK", "Kyber", status="spare")
    t.observe(NONE)
    left = {d["name"] for d in t.droids}
    assert "OPTI-STRK" in left and "GONK" in left and len(left) == 4


def test_income_counts_what_the_iconics_show_beyond_the_list(t):
    t.add("R2", "Kyber", 100000, status="working")
    t.multiplier, t.base = 10.0, [3, 5]
    alone = t.snapshot()
    assert alone["known"] == {"listed": 1, "all": 3, "hidden": 0, "iconics": [], "share": None}
    t.rest_income = 400000.0
    s = t.snapshot()
    assert s["known"]["share"] == 0.25
    assert abs(s["total"] - alone["total"] - 300000 * 10 * 1.1) < 1


def test_iconic_total_needs_a_number_with_enough_digits(t):
    t.rebirths, t.rest_income = 20, 551400.0
    t.add("R2", "Kyber", 126720, status="working")
    t.add("BB-8", "Default", status="working")
    heads(t, (126720, True), (68000, True))
    assert t.rest_income == 551400.0


def test_a_spare_standing_among_working_droids_of_its_type_works(t):
    t.rebirths = 20
    t.add("TRAK-R", "Kyber", 94380, status="working")
    orb = t.add("ORB-WALKER", "Kyber", 51480, status="spare")
    haul = t.add("HAUL-R", "Kyber", 77220, status="spare")  # a battle droid, among astromechs
    heads(t, (94380, False), (51480, False), (77220, False), times=3)
    assert orb["status"] == "working" and haul["status"] == "spare"


def test_iconics_above_a_million_show_fewer_digits(t):
    t.rebirths, t.rest_income = 20, 4421000.0
    t.add("R2", "Kyber", 126720, status="working")
    t.add("BB-8", "Default", status="working")
    heads(t, (126720, True), (703320, False), (1170000, True))
    assert abs(t.rest_income - 703320 / 0.15) < 1
    assert len(t.droids) == 2


def filled(frame):
    frame["panel"].update(work=[32, 32])
    return frame


def test_a_swap_is_followed_from_the_panels(t):
    t.rebirths = 20
    for p in (("EG-58", 11820, True), ("LOADLIFTER", 2000, False), ("EG-58", 11820, True), ("EG-58", 11820, False)):
        t.now[0] += 8
        t.observe(filled(kyber(*p)))
    assert [n for n, _, _ in at_work(t)] == ["LOADLIFTER"]


def test_no_swap_when_the_slot_stays_empty_or_the_type_differs(t):
    t.rebirths = 20
    for p in (("BB9", 772200, False), ("EG-58", 11820, True), ("EG-58", 11820, False)):
        t.now[0] += 8
        t.observe(filled(kyber(*p)))
    assert not at_work(t)
    for p, work in ((("LOADLIFTER", 2000, False), 32), (("EG-58", 8870, True), 32), (("EG-58", 8870, False), 31)):
        t.now[0] += 8
        f = filled(kyber(*p))
        f["panel"]["work"] = [work, 32]
        t.observe(f)
    assert not at_work(t)


def opened(t, *panels):
    for p in panels:
        t.now[0] += 8
        t.observe(filled(kyber(*p)))


def test_activating_a_second_one_makes_a_twin(t):
    t.rebirths = 20
    opened(t, ("LNG-SHOT", 128700, True), ("HAUL-R", 77220, True))
    t.now[0] += 300
    opened(t, ("LNG-SHOT", 39600, False), ("LNG-SHOT", 128700, False), ("HAUL-R", 77220, True), ("HAUL-R", 77220, False))
    assert sorted(n for n, _, _ in at_work(t)) == ["LNG-SHOT", "LNG-SHOT"]


def test_one_taken_out_moves_on_to_a_weaker_ones_slot(t):
    t.rebirths = 20
    opened(t, ("HAUL-R", 99790, True), ("OPTI-STRK", 57200, True), ("LNG-SHOT", 118800, False), ("HAUL-R", 99790, True),
           ("HAUL-R", 99790, False), ("OPTI-STRK", 57200, True), ("OPTI-STRK", 57200, False))
    assert sorted(n for n, _, _ in at_work(t)) == ["HAUL-R", "LNG-SHOT"]


def books(t, *work):
    """A full base whose Iconics show what these droids earn together."""
    t.rebirths, t.base = 22, [32, 32]
    t.rest_income = float(sum(work))
    t._balanced = None


def test_the_books_find_a_twin_and_a_droid_that_left(t):
    r2 = t.add("R2", "Kyber", 126720, status="working")
    t.add("BB9", "Kyber", 772200, status="working")
    old = t.add("R4", "Kyber", 8440, status="working")
    t.now[0] += 3 * 3600
    r2["seen"] = t.now[0]
    books(t, 772200, 126720, 126720)
    assert t._balance()
    assert sorted(n for n, _, _ in at_work(t)) == ["BB9", "R2", "R2"] and old["status"] == "spare"


def test_the_books_change_nothing_when_two_answers_fit_or_none(t):
    t.add("BB9", "Kyber", 772200, status="working")
    t.add("R7", "Rainbow", 12000, status="spare")
    t.add("GUNRUNNER", "Kyber", 12000, status="spare")
    books(t, 772200, 12000)
    assert not t._balance()
    books(t, 772200, 555555)
    assert not t._balance()
    assert [n for n, _, _ in at_work(t)] == ["BB9"]


def test_income_to_the_last_digit():
    assert c.exact_income("AMP WALKER", "Kyber", 240760) == pytest.approx(240768)
    assert c.exact_income("HAUL-R", "Kyber", 99790) == pytest.approx(99792)
    assert c.exact_income("HAUL-R", "Kyber", 50000) == 50000


def coarse(t, total):
    """A full base that earns too much for the Iconics to show more than two decimals."""
    t.base, t.rest_income, t._fresh, t._last_total = [32, 32], total, True, t._plain_total()


def side_by_side(t, times=3):
    for _ in range(times):
        t.now[0] += 4
        t._see_pairs([{"income": 210000.0, "bonus": None}, {"income": 240770.0, "bonus": None}, {"income": 210000.0, "bonus": None}])


def test_twins_side_by_side_are_two_when_the_income_agrees(t):
    t.add("PLNK", "Stellar", 210000, status="working")
    t.add("BB9", "Kyber", 8000000, status="working")
    side_by_side(t)
    coarse(t, 8210000)
    t._reconcile()
    assert len(at_work(t)) == 2  # nothing is missing
    coarse(t, 8420000)
    t._reconcile()
    assert sorted(n for n, _, _ in at_work(t)) == ["BB9", "PLNK", "PLNK"]
    t._reconcile()
    assert len(at_work(t)) == 3


def test_a_droid_taken_out_and_put_back_is_at_work_again(t):
    t.add("PLNK", "Stellar", 210000, status="working")
    t.add("BB9", "Kyber", 8000000, status="working")
    t.observe(panel("AMP WALKER", "Kyber", 240760, "worker", [32, 32]))
    t.now[0] += 60
    t.observe(panel("AMP WALKER", "Kyber", 240760, "worker", [31, 32], working=False))
    side_by_side(t)
    assert len(at_work(t)) == 2
    coarse(t, 8000000 + 420000 + 240768)
    t._reconcile()
    t._reconcile()
    assert sorted(n for n, _, _ in at_work(t)) == ["AMP WALKER", "BB9", "PLNK", "PLNK"]


def test_a_coarse_total_does_not_invent_a_twin(t):
    t.add("JO9-4MN", "Kyber", 643500, status="working")
    t.add("BB9", "Kyber", 8000000, status="working")
    coarse(t, 8643500 + 620000)
    t._reconcile()
    assert len(at_work(t)) == 2


def over(*incomes, pile=True):
    return [{"income": v, "bonus": None, **({"pile": True} if pile else {})} for v in incomes]


MINE = [("PLNK", "Stellar", 210000), ("BB9", "Kyber", 772200), ("JO9-4MN", "Kyber", 643500), ("AMP WALKER", "Kyber", 240760), ("LEP", "Galactic", 286000)]
THEIRS = [77220.0, 28800.0, 70400.0, 35200.0]  # HAUL-R, MO-TRAK, CYCLENS, SNOW MOUSE


@pytest.fixture
def home(t):
    for n, v, i in MINE:
        t.add(n, v, i, status="working")
    t.add("HAUL-R", "Kyber", 77220, status="spare")
    return t


def visit(t, *incomes, times=4):
    for _ in range(times):
        for v in incomes:
            t.now[0] += 3
            t.see_quick([], over(v))


def test_your_own_base_is_recognised(home):
    visit(home, 643500.0, 772200.0, times=1)
    assert home.snapshot()["place"] == {"at": "mine", "said": False}


def test_another_base_is_recognised_and_changes_nothing(home):
    before = [(d["name"], d["status"]) for d in home.droids]
    visit(home, 36000.0, *THEIRS)
    assert home.snapshot()["place"]["at"] == "other"
    assert [(d["name"], d["status"]) for d in home.droids] == before  # their HAUL-R is not your spare one
    visit(home, 240770.0, 772200.0, 643500.0, times=6)
    assert home.snapshot()["place"]["at"] == "mine"


def test_a_few_new_droids_at_home_are_not_another_base(home):
    visit(home, 240770.0, 28800.0, 772200.0, 70400.0, 643500.0)
    assert home.snapshot()["place"]["at"] == "mine"


def test_misread_digits_and_iconics_are_not_strangers(home):
    home.rest_income = 2152460
    visit(home, 10000.0, 43500.0, 40760.0, 322870.0, 538110.0)
    assert home.snapshot()["place"]["at"] != "other"


def test_a_base_just_started_over_is_not_judged(t):
    t.add("PLNK", "Stellar", 210000, status="working")
    visit(t, *THEIRS)
    assert t.snapshot()["place"]["at"] != "other"


def test_you_can_say_whose_base_it_is(home):
    home.set_place("other")
    visit(home, 240770.0, 772200.0, 643500.0, times=6)  # home again
    assert home.snapshot()["place"] == {"at": "mine", "said": False}
    home.set_place("mine")
    visit(home, 36000.0, *THEIRS)
    assert not home._elsewhere()
    home.now[0] += 60
    visit(home, 240770.0, 772200.0, 643500.0)
    assert home.visiting is None


def test_opening_your_droid_ends_a_visit(t):
    """Live: the visiting button was pressed by mistake just after a super rebirth, and nothing ended it."""
    t.add("ARG", "Gold", status="working")
    open_ = lambda working, companion: t.observe({**NONE, "panel": {**panel("ARG", "Galactic", 1000, "worker", working=working)["panel"], "companion": companion}})
    t.set_place("other")
    open_(False, True)  # a companion follows you to other bases, but it is yours
    assert t.visiting and any(d["variant"] == "Galactic" for d in t.droids)
    t.observe(NONE)
    open_(False, False)
    assert not t.visiting and t.snapshot()["place"]["at"] != "other"
    t.set_place("other")
    open_(True, False)
    assert not t.visiting


def test_the_owner_board_settles_it(home):
    home.observe({**NONE, "owner": {"board": None, "me": "PLAYERONE"}})
    home.observe({**NONE, "owner": {"board": "SOMEBODYELSE", "me": None}})
    assert home.snapshot()["place"]["at"] == "other"
    home.observe({**NONE, "owner": {"board": "PLAYER0NE", "me": None}})
    assert home.snapshot()["place"]["at"] == "mine"


def full_but_one(home, iconic):
    home.add(iconic, "Default", status="spare")
    home.slot_override["worker"] = 6
    total = home._plain_total()
    home.base, home.rest_income, home._fresh, home._last_total = [5, 6], total, True, total
    return home.droids[-1]


def test_an_iconic_taken_out_and_put_back_is_at_work_again(home):
    d = full_but_one(home, "DJ-R3X")
    home._reconcile()
    assert d["status"] == "spare"
    home.base = [6, 6]
    home._shown[d["id"]] = (home.now[0], "rest", True)  # its own panel says it rests while the base is full
    home._reconcile()
    assert d["status"] == "spare"
    home._shown.clear()
    home._reconcile()
    assert d["status"] == "working"


def test_an_iconic_that_stops_being_your_companion_goes_back_to_its_slot(home):
    d = full_but_one(home, "DJ-R3X")
    d["status"] = "companion"
    [home._see_companions(["RIC", "DRFT-R"]) for _ in range(2)]
    assert d["status"] == "spare"  # a slot is free, so it may as well be in the lounge
    home.base, d["status"] = [6, 6], "companion"
    [home._see_companions(["RIC", "DRFT-R"]) for _ in range(2)]
    assert d["status"] == "working"


def test_iconics_of_another_base_give_it_away(home):
    home.rest_income = 2152460
    visit(home, 75210.0, 125350.0, times=3)
    assert home.snapshot()["place"]["at"] == "other"
    home.rest_income, home.place, home._marks, home._odd = None, None, {}, {}
    visit(home, 75210.0, 125350.0, times=3)  # your own total isn't known yet, so these may be yours
    assert home.snapshot()["place"]["at"] != "other"


def test_two_droids_above_each_other_are_not_one_with_a_bonus(home):
    home.hive_share = 0.9405
    out = home._apart([{"income": 643500.0, "bonus": 772200.0, "loose": True}])
    assert [l["income"] for l in out] == [643500.0, 772200.0]
    fits = [{"income": 643500.0, "bonus": 605210.0, "loose": True}]
    assert home._apart(fits) == fits


def test_one_of_two_protocol_twins_taken_out(t):
    for _ in range(2):
        t.add("SA-5", "Default", 14, kind="protocol", status="working")
    look = panel("SA-5", "Default", 14, "protocol", working=False)
    t.observe(look)
    t.observe(NONE)
    t.observe(look)
    assert sorted(d["status"] for d in t.droids) == ["spare", "working"]


def test_a_night_without_playing_does_not_empty_the_list(t):
    for n in ("CB", "MOUSE", "R3"):
        t.add(n, "Default", status="spare")
    t.lounge = [1, 16]
    t.observe(NONE)
    t.now[0] += 12 * 3600
    t.observe(NONE)
    t.now[0] += 60
    t.add("GUNRUNNER", "Stellar", status="spare")
    t.observe(NONE)
    assert len(t.droids) == 4
    assert t._played(t.droids[0]) == pytest.approx(60)


def test_the_unlocked_base_level_is_your_new_rank_at_once(t):
    t.rebirths = 26
    t.observe({**NONE, "hud": {"unlocked": 9}})
    assert t.rebirths == 26
    t.observe({**NONE, "hud": {"unlocked": 27}})
    assert t.rebirths == 27


def test_droids_to_save_for_coming_rebirths(t):
    t.rebirths, t.path_no = 15, "5"  # 16: BB9, PROTO-ROLLER Gold, R7 Gold; 18: R7 Diamond, BB9 Gold
    for v in ("Gold", "Default"):
        t.add("R7", v, status="spare")
    t.add("MOUSE", "Default", status="spare")
    s = t.snapshot()
    json.dumps(s)
    by = {d["name"] + " " + d["variant"]: s["saves"].get(d["id"]) for d in s["droids"]}
    assert by["R7 Gold"]["rank"] == 16 and by["R7 Gold"]["ready"] and "Diamond for rebirth 18" in by["R7 Gold"]["why"]
    assert by["R7 Default"] is None and by["MOUSE Default"] is None  # the better one serves them all


def test_warns_when_you_open_a_droid_to_save(t):
    rang = []
    t.on_warn = lambda: rang.append(1)
    t.rebirths, t.path_no = 15, "5"
    t.observe(panel("MOUSE", "Default", 2, "worker", working=False))
    assert not rang and t.snapshot()["warning"] is None
    for _ in range(3):
        t.observe(panel("R7", "Gold", c.income_of("R7", "Gold"), "astromech", working=False))
        t.now[0] += 5
    assert len(rang) == 1 and t.snapshot()["warning"]["name"] == "R7"
    t.now[0] += 700
    assert t.snapshot()["warning"] is None
    t.saves_on = False
    t.observe(panel("R7", "Gold", c.income_of("R7", "Gold"), "astromech", working=False))
    assert len(rang) == 1 and t.snapshot()["warning"]


def test_no_warning_with_a_twin_or_while_rescanning(t):
    rang = []
    t.on_warn = lambda: rang.append(1)
    t.rebirths, t.path_no = 15, "5"
    for _ in range(2):
        t.add("R7", "Gold", status="spare")
    t.observe(panel("R7", "Gold", c.income_of("R7", "Gold"), "astromech", working=False))
    t.droids.pop()
    t.scanning = True
    t.observe(panel("R7", "Gold", c.income_of("R7", "Gold"), "astromech", working=False))
    assert not rang


def whys(t):
    return {f"{d['name']} {d['variant']}": (d["do"], d["why"], d["twin"]) for d in t.snapshot()["resting"]["droids"]}


def test_a_lower_duplicate_can_be_sold(full):
    name = unneeded(full, "worker")
    full.add(name, "Diamond", status="spare")
    full.add(name, "Default", status="spare")
    w = whys(full)
    assert w[f"{name} Default"][0] == "sell" and "a better one" in w[f"{name} Default"][1] and w[f"{name} Default"][2]
    assert not w[f"{name} Diamond"][2]
    full.droids[-2]["seen"] -= 3600  # is the better one still there?
    assert whys(full)[f"{name} Default"][0] == "check"


def test_of_a_needed_droid_only_the_best_is_kept(full):
    name, variant = next((n["name"], n["variant"]) for n in full.rebirth_plan(1)[0]["need"])
    full.add(name, "Kyber", income=2, status="spare")
    full.add(name, "Default", income=1, status="spare")
    a = advice(full)
    assert a[f"{name} Kyber"] == "keep" and a[f"{name} Default"] == "sell"


def test_of_two_equal_droids_one_stays(full):
    name = next(n["name"] for n in full.rebirth_plan(1)[0]["need"])
    for _ in range(2):
        full.add(name, "Kyber", income=2, status="spare")
    assert sorted(d["do"] for d in full.snapshot()["resting"]["droids"]) == ["keep", "sell"]


def test_a_droids_own_number_is_not_the_income_of_the_base(t):
    """Live session: DRFT-R shows 2.39M over its head, which would be a fair 25% share of the base without it."""
    t.add("BB-8", "Default", status="working")
    t.add("R2-D2", "Default", status="working")
    drft = t.add("DRFT-R", "Kyber", 2390000, status="working", bonus=0)
    for name in ("BB9", "OPTI-STRK", "JO9-4MN", "B2-RP"):
        t.add(name, "Kyber", 1800000, status="working", bonus=0)
    total = t._plain_total()
    t.rest_income, t.base = total - 250000, [6, 28]
    for name in ("PLNK", "LEP"):  # now the rest earns four times as much
        t.add(name, "Kyber", (2390000 * 4 - (total - 2390000)) / 2, status="working", bonus=0)
    t.base = [8, 28]
    t._totals = [(t.clock(), 2390000.0)]
    t.observe(NONE)
    assert drft["status"] == "working"


def test_a_protocol_droid_swapped_for_another(t):
    old = t.add("LOM", "Default", status="working")
    t.add("C-3P0", "Default", status="working")
    new = t.add("LOM", "Beskar", status="spare")
    for variant, working in (("Beskar", False), ("Default", True), ("Default", False)):
        t.observe(panel("LOM", variant, c.income_of("LOM", variant), "protocol", [38, 38], working=working))
        t.now[0] += 10
    assert old["status"] == "spare" and new["status"] == "working"


def test_names_the_droids_that_may_have_moved(t):
    out = t.add("AMP WALKER", "Kyber", 240760, status="working", bonus=0)
    t.add("DRFT-R", "Kyber", 2390000, status="working", bonus=0)
    t.add("BB-8", "Default", status="working")
    t.now[0] += 100
    t.rest_income = t._plain_total() - 245000
    assert t.suspects() == []  # nothing is settled yet
    t._fresh, t._bad_since = True, t.now[0] - 20
    assert t.check()["state"] == "changed"
    assert [d["name"] for d in t.suspects()] == ["AMP WALKER"] and json.dumps(t.snapshot()["check"])
    out["seen"] = t.now[0]  # you opened its panel: it is still there
    assert [(d["name"], d["fits"]) for d in t.suspects()] == [("DRFT-R", False)]


def test_a_fresh_scan_survives_a_restart(t):
    t.add("GONK", "Default", status="spare")
    t.start_scan()
    t.settings(saves_on=False)
    again = Tracker(t.path, clock=t.clock)
    assert again.scanning and not again.saves_on and again.droids == []
    again.finish_scan(False)  # cancel: the old list comes back
    assert [d["name"] for d in again.droids] == ["GONK"] and not Tracker(t.path, clock=t.clock).scanning


def pressed(t, name, button, working, used):
    p = panel(name, "Kyber", c.income_of(name, "Kyber"), c.DROIDS[name]["type"], [used, 32], working=working)
    t.observe(p)
    t.now[0] += 5
    r = t.see_press(p["panel"], button)
    t.now[0] += 5
    return r


def test_a_button_counts_once_its_guesses_proved_right(t):
    a = t.add("BB9", "Kyber", status="working")
    for i in range(3):  # out and in again, as the count on the next panel bears out
        assert pressed(t, "BB9", "LOUNGE", True, 32) == "spare" and a["status"] == "working"
        assert pressed(t, "BB9", "WORK", False, 31) == "working"
    assert t.presses["LOUNGE"] == [3, 0] and t.presses["WORK"] == [2, 0]
    t.observe(panel("BB9", "Kyber", c.income_of("BB9", "Kyber"), "astromech", [32, 32]))
    assert pressed(t, "BB9", "LOUNGE", True, 32) == "spare"
    assert a["status"] == "spare" and t.base == [31, 32]  # now the list follows at once
    json.dumps(t.snapshot())


def test_a_wrong_guess_is_taken_back(t):
    a = t.add("BB9", "Kyber", status="working")
    t.presses = {"LOUNGE": [5, 0]}
    pressed(t, "BB9", "LOUNGE", True, 32)
    assert a["status"] == "spare"
    t.observe(panel("R2", "Kyber", c.income_of("R2", "Kyber"), "astromech", [32, 32]))  # still full: closed with Escape
    assert a["status"] == "working" and t.presses["LOUNGE"] == [5, 1]


def test_a_new_companion_trades_places_with_the_old_one(t):
    """Live session: the 643K one of two JO9-4MN Kyber was swapped for MECHA-DROID, with lesser JO9-4MN resting."""
    full = t.add("JO9-4MN", "Kyber", 697120, status="working")
    left = t.add("JO9-4MN", "Kyber", 643500, status="working")
    rest = t.add("JO9-4MN", "Rainbow", status="spare")
    mecha = t.add("MECHA-DROID", "Default", status="companion")
    t.add("IG", "Stellar", status="companion")
    t.observe({**NONE, "hud": {"companions": ["MECHA-DROID", "IG"]}})

    def look(d, working):
        p = panel(d["name"], d["variant"], d["income"], d["type"], [32, 32], working=working)
        p["panel"]["swap"] = True
        t.observe(p)
        t.now[0] += 5
    look(full, True)
    look(left, True)
    for _ in range(2):
        t.observe({**NONE, "hud": {"companions": ["JO9-4MN", "IG"]}})
        t.now[0] += 12
    assert [d["status"] for d in (full, left, rest, mecha)] == ["working", "companion", "spare", "working"]
    look(rest, False)  # from the lounge: the old one goes to the lounge
    t.observe({**NONE, "hud": {"companions": ["JO9-4MN", "IG"]}})
    assert left["status"] == "companion"  # the same name as before, so nothing to go by
    look(mecha, True)
    t.observe({**NONE, "hud": {"companions": ["JO9-4MN", "MECHA-DROID"]}})
    assert [d["status"] for d in t.droids] == ["working", "companion", "spare", "companion", "working"]


def test_a_better_companion_of_the_same_name(t):
    """Live session: the plain MECHA-DROID was sold and the Stellar one took its place, so the names did not change."""
    old = t.add("MECHA-DROID", "Default", status="companion")
    t.add("IG", "Stellar", status="companion")
    new = t.add("MECHA-DROID", "Stellar", status="spare")
    both = {**NONE, "hud": {"companions": ["MECHA-DROID", "IG"]}}
    t.observe(both)
    p = panel("MECHA-DROID", "Stellar", new["income"], "worker", working=False)
    t.observe(p)  # only looked at: both places were taken
    t.observe(both)
    assert (old["status"], new["status"]) == ("companion", "spare")
    p["panel"]["free"] = True
    t.observe(p)
    t.observe(both)
    assert (old["status"], new["status"]) == ("spare", "companion")


def test_two_alike_one_at_work_and_one_resting(t):
    """Live walk: B2 HEAVY Kyber at work, and a minute later another one in the lounge; the app thought it had moved."""
    def look(name, working, mouse, percent=False):
        d = c.DROIDS[name]
        p = panel(name, "Default" if percent else "Kyber", None if percent else c.income_of(name, "Kyber"), d["type"], [31, 31] if percent else [32, 32], working=working)
        p["panel"]["percent"] = d.get("percent")
        t.observe(p)
        t.now[0] += 3
        t.see_press(p["panel"], None, mouse)
    t.add("B2 HEAVY", "Kyber", status="working")
    wg = t.add("WG-22", "Default", status="spare")
    look("B2 HEAVY", True, (0.5, 0.5))
    look("WG-22", False, (0.5, 0.5), True)
    look("B2 HEAVY", False, (0.5, 0.5))
    assert sorted(d["status"] for d in t.droids if d["name"] == "B2 HEAVY") == ["spare", "working"] and wg["status"] == "spare"
    look("B2 HEAVY", True, (0.5, 0.5))
    assert len(t.droids) == 3


def test_one_that_moved_is_not_two(t):
    t.add("B2 HEAVY", "Kyber", status="working")
    for working, mouse in ((True, (0.6, 0.5)), (False, (0.6, 0.21)), (True, (0.3, 0.8)), (False, (0.5, 0.5))):  # on a button each time
        p = panel("B2 HEAVY", "Kyber", c.income_of("B2 HEAVY", "Kyber"), "battle", [31, 32], working=working)
        t.observe(p)
        t.see_press(p["panel"], None, mouse)
        t.now[0] += 5
    assert len(t.droids) == 1


def test_upgraded_companion_is_the_same_droid(t):
    d = t.add("R7", "Diamond", status="companion")
    for n in (15530, 15530, 7710, 7710):
        t.observe({**NONE, "hud": {"chip_count": float(n)}})
        t.now[0] += 12
    t.observe(panel("R7", "Beskar", 36000, "astromech", working=False))
    assert [(x["id"], x["variant"], x["status"]) for x in t.droids] == [(d["id"], "Beskar", "companion")]


def test_a_tiny_number_does_not_keep_a_droid_in_the_lounge(t):
    t.lounge = [1, 16]
    for n in ("CYCLENS", "R7"):
        t.add(n, "Beskar", status="companion")
    mouse, bb9 = t.add("MOUSE", "Default", status="spare"), t.add("BB9", "Beskar", status="spare")
    mouse.update(panel=500.0, seen=900.0)  # 2/s was read somewhere since
    bb9.update(panel=800.0, seen=800.0)
    assert t._gone() == {mouse["id"]}


def test_stop_button_ends_the_server(t):
    import threading
    import urllib.request
    s = make_server(t, None, 0)
    port = s.server_address[1]
    s.server_close()
    s = make_server(t, None, port)
    run = threading.Thread(target=s.serve_forever, daemon=True)
    run.start()
    assert urllib.request.urlopen(f"http://127.0.0.1:{port}/droid.ico").read(4) == bytes((0, 0, 1, 0))
    urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/quit", b"{}", {"Content-Type": "application/json"}))
    run.join(5)
    assert not run.is_alive()
    s.server_close()


def dex(variant="Default", have=None, total=None, sets=None, goal=None):
    return {**NONE, "dex": {"variant": variant, "have": have, "total": total, "sets": sets, "goal": goal}}


def test_droidex_counts_only_go_up(t):
    for n in (67, 67, 7, 69, 169):  # 7 lost a digit
        t.observe(dex(have=n))
    assert t.dex["counts"]["Default"][0] == 69
    t.observe(dex("Kyber", 35))
    assert "Kyber" not in t.dex["counts"]  # one look is not enough for the first
    t.observe(dex("Kyber", 35))
    t.observe(dex("Kyber", 20))  # another colour
    assert t.dex["counts"]["Kyber"][0] == 35


def test_droidex_remembers_what_you_sold(t, tmp_path):
    d = t.add("R7", "Gold", status="spare")
    t.observe(NONE)
    assert not t.dex["had"]  # nothing proved it yet
    d["confirmed"] = True
    t.observe(NONE)
    t.remove(d["id"])
    assert Tracker(tmp_path / "s.json").dex["had"] == {"Gold": ["R7"]}


def test_droidex_scan_ends_by_itself(t, tmp_path):
    size = lambda v, p: max(0, min(20, c.DEX_SIZE[v] - 20 * (p - 1)))
    look = lambda v, p, **k: {**NONE, "dex": {"variant": v, "have": 5, "total": 470, "sets": 12, "goal": None, "page": p, "steady": True,
                                              "places": ("C" * 5 + "S" * 15 if p == 1 else "S" * size(v, p)) + "-" * (20 - size(v, p)), "colour": "Green" if v == "Kyber" else None, **k}}
    assert t.start_rescan("dex")
    t.observe(look("Gold", 1, steady=False))  # turned the page while looking
    t.observe(look("Gold", 6, places="S" * 20))  # page 6 has one place
    assert not t.dex["pages"]
    t.observe(panel("R5", "Default", 3, "astromech"))  # panels opened meanwhile don't count here
    for v in c.VARIANTS:
        for p in range(1, 7):
            t.observe(look(v, p))
            t.observe(look(v, p))
    assert len(t.rescan["seen"]) == 54 and t.rescan["state"] == "looking" and t.dex["colours"]["Green"][0] == 5
    t.observe(NONE)
    assert t.rescan["state"] == "done" and "All versions" in t.rescan_state()["text"]
    assert len(Tracker(tmp_path / "s.json").snapshot()["dex"]["pages"]) == 9
    # A new droid in Gold: its pages must be read again, and a scan asks only for those.
    t.observe(look("Gold", 2, have=12, places="C" * 6 + "S" * 14))
    assert t.start_rescan("dex")
    t.finish_rescan()
    text = t.rescan_state()["text"]
    assert "Gold: pages 1, 3, 4, 5, 6 missing" in text and "Diamond" not in text
    t.observe(look("Gold", 1, have=12))  # was still being read when you pressed Done
    assert "Read 1 page this time" in t.rescan_state()["text"] and "Gold: pages 3, 4, 5, 6" in t.rescan_state()["text"]


def test_upgrades_of_resting_droids_and_blueprints(t):
    t.rebirths, t.chip_count = 0, 5000
    for name, variant in (("PLNK", "Beskar"), ("JO9-4MN", "Beskar"), ("PLNK", "Beskar"), ("JO9-4MN", "Rainbow")):
        t.add(name, variant, status="working")
    t.base, t.lounge = [4, 9], [3, 5]
    t.add("MECHA-DROID", "Gold", status="spare")
    t.add("GONK", "Default", status="spare")
    t.add_blueprint("LEP", "Default")
    u = t.snapshot()["upgrades"]
    rows = {r["name"]: r for r in u["rows"]}
    assert "GONK" not in rows and rows["MECHA-DROID"]["beats"]["name"] == "JO9-4MN"
    # 1200 + 2500 chips for Rainbow is not enough to beat it (9,920 against 10,400 a second); Beskar costs 6,000 more
    assert not rows["MECHA-DROID"]["can"] and "MECHA-DROID|Rainbow" not in u["cells"] and u["cells"]["MECHA-DROID|Beskar"]["chips"] == 9700
    assert rows["LEP"]["blueprint"] and rows["LEP"]["to"] == "Gold" and rows["LEP"]["can"] and rows["LEP"]["chips"] == 4000
    t.chip_count = 10000
    assert {r["name"]: r["to"] for r in t.snapshot()["upgrades"]["rows"]}["MECHA-DROID"] == "Beskar"


def test_blueprint_is_noted_and_dropped_once_built(t):
    t.add("ID10", "Kyber", status="working")
    t.observe({**NONE, "carry": {"name": "ID10", "variant": "Kyber"}})
    t.observe({**NONE, "carry": {"name": "ID10", "variant": "Kyber"}})
    assert len(t.blueprints) == 1
    t.observe(NONE)
    assert len(t.blueprints) == 1  # the one you had already is not it
    t.add("ID10", "Kyber", status="spare")
    t.observe(NONE)
    assert not t.blueprints


def test_scrap_station_level(t):
    sign = lambda *s: t.observe({**NONE, "scrap": list(s)})
    sign(12, 20, 77)
    assert not t.scrap  # not known whose it is
    t.visiting = False  # you said this is your base
    sign(12, 20, 77)
    sign(30, 266, 431)  # someone else's
    sign(12, 25, 7)  # misread
    assert t.scrap["hits"] == 20
    sign(12, 25, 77)
    t.nova["Scrap Value"] = {"level": "Level 6", "price": 205, "seen": 0}
    s = t.scrap_state(1000)
    assert (s["level"], s["hits"], s["share"]) == (12, 25, 3000) and s["rows"][0] == [12, 45, 900]
    sign(13, 1, 90)
    assert t.scrap["level"] == 13
    t.visiting = True
    sign(14, 1, 100)
    assert t.scrap["level"] == 13
    assert 20 * c.scrap_flat(3) == 180 and 20 * c.scrap_flat(4) == 260  # as paid in the game


def test_companions_never_pile_up(t):
    """Live session: seven droids were listed as companions, since nothing took off those that had left."""
    for name in ("R4", "R5", "R9", "PIT"):
        t.add(name, "Gold", status="companion")["seen"] = t.clock() - 50
    p = panel("NAV-EX", "Stellar", 576, "battle", working=False)
    p["panel"].update(companion=True, company=1)
    t.observe(p)
    assert [d["name"] for d in t.droids if d["status"] == "companion"] == ["NAV-EX"]
    p = panel("GONK", "Gold", 8, "worker", working=False)
    p["panel"].update(companion=False, company=0)  # both places are free
    t.observe(p)
    assert not [d for d in t.droids if d["status"] == "companion"]


def test_too_many_at_work_drops_the_one_not_seen_for_longest(t):
    base_in_step(t)
    now = [9000.0]
    t.clock = lambda: now[0]
    old = next(d for d in t.droids if d["status"] == "working" and not d["percent"] and d["type"] != "protocol")
    for d in t.droids:
        d["seen"] = now[0]
    old["seen"] = 100.0
    t.slot_override = {k: 20 for k in t.slot_override}  # no section stands out
    t.rest_income = None  # even without knowing what the base earns
    t.base = [sum(d["status"] == "working" and d["type"] != "protocol" for d in t.droids) - 1] * 2
    t.observe(NONE)
    assert old["status"] == "working"
    now[0] += 200
    t.observe(NONE)
    assert old["status"] == "spare" and sum(d["status"] == "working" and d["type"] != "protocol" for d in t.droids) == t.base[0]


@pytest.mark.parametrize("known", [True, False])
def test_total_is_found_when_all_iconics_earn_the_same_share(t, known):
    """Live session: with only 15% Iconics at work the base's income stayed unknown, so nothing checked the list."""
    now = [1000.0]
    t.clock = lambda: now[0]
    t.add("ORB-WALKER", "Beskar", 6120, status="working")
    t.add("LOADLIFTER", "Default", 7200, status="working")
    t.add("BB-8", "Default", status="working")
    t.add("D-O", "Default", status="working")
    listed = t._plain_total()
    v = round(listed * 0.15 * (1.05 if known else 2))
    for _ in range(6):
        now[0] += 3
        t.observe({**NONE, "labels": [{"income": 6120.0, "bonus": None, "pile": True}, {"income": float(v), "bonus": None}]})
    assert (t.rest_income is not None) == known
    if known:
        assert t.rest_income == pytest.approx(v / 0.15)


def test_a_working_droids_panel_counts_when_its_twin_rests(t):
    """Live session: the panel of JO9-4MN Beskar at work was opened, yet it stayed 'not seen for two hours'."""
    work, rest = t.add("JO9-4MN", "Beskar", status="working"), t.add("JO9-4MN", "Beskar", status="spare")
    work["seen"] = rest["seen"] = 10.0
    t.observe(panel("JO9-4MN", "Beskar", 31200, "worker", bonus=29340))
    assert work["seen"] > 10 and rest["seen"] == 10 and (work["status"], rest["status"]) == ("working", "spare")


@pytest.mark.parametrize("passed", [True, False])
def test_a_droid_you_walked_past_without_seeing_has_left(t, passed):
    now = [50000.0]
    t.clock = lambda: now[0]
    names = ("SEN-TRI", "RIC", "PLNK", "EGL", "LO")
    crew = [t.add(n, "Beskar", status="working") for n in names]
    for d in crew:
        d["seen"] = now[0] - (10 if passed else 7200)
    crew[0]["seen"] = now[0] - 7200
    t.rest_income, t._fresh, t._bad_since, t._last_total = t._plain_total() - t.value(crew[0]), True, now[0] - 100, t._plain_total()
    t._reconcile()
    assert (crew[0]["status"] == "spare") == passed and all(d["status"] == "working" for d in crew[1:])

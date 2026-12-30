"""Boxes below are what the text reader really returned for v1.43.3 screenshots (1280x720)."""
from droidtracker import catalog as c
from droidtracker.reader import read_frame


def boxes(*rows):
    return [(x / 1280, y / 720, h / 720, t) for x, y, h, t in rows]


HUD = [(93, 551, 33, "1.45K"), (246, 553, 14, "12"), (46, 581, 21, "1:5x")]
PANEL = [(40, 177, 17, "DROID"), (728, 182, 23, "WORK"), (312, 193, 55, "R5"), (807, 187, 15, "4/4"),
         (36, 204, 21, "4K"), (313, 256, 18, "BESKAR"), (400, 256, 20, "COMMON"), (727, 251, 25, "SWAP"),
         (807, 255, 19, "1/1"), (358, 306, 14, "DROIDPERK"), (727, 320, 23, "LOUNGE"),
         (729, 391, 23, "CUSTOMIZE"), (360, 412, 24, "36/s"), (467, 415, 19, "Astromech"),
         (684, 462, 21, "SELL"), (901, 476, 20, "22.40K13"), (346, 505, 21, "COMPANIONS"), (326, 659, 14, "BB-8")]
CONVEYOR = [(999, 120, 25, "4/s"), (587, 138, 21, "6/s"), (249, 153, 18, "3/s"), (990, 154, 33, "3K"),
            (586, 168, 31, "5K"), (243, 180, 29, "2K"), (1220, 208, 20, "11.60"), (1239, 229, 20, "912"),
            (1232, 333, 16, "RIC-1200"), (529, 348, 20, "IMPERIALPROBE"), (926, 343, 28, "GONK"),
            (531, 363, 13, "DEFALLTCOMMON"), (929, 367, 10, "DEFAULT"), (326, 658, 14, "BB-8")]
REBIRTH = [(83, 26, 31, "REBIRTH"), (238, 35, 20, "Rank1"), (613, 396, 18, "NEED"), (484, 479, 20, "10.00K"),
           (583, 510, 14, "CB"), (664, 510, 14, "Pit"), (721, 509, 16, "DRK-1Probe"), (90, 553, 37, "12.15K")]


def test_panel():
    f = read_frame(boxes(*HUD, *PANEL))
    p = f["panel"]
    assert (p["name"], p["variant"], p["type"], p["income"], p["work"]) == ("R5", "Beskar", "astromech", 36, [4, 4])
    assert p["sure"]
    assert f["hud"] == {"credits": 1450, "multiplier": 1.5, "companions": ["BB-8"]}


def test_conveyor_ignores_cut_off_cards():
    offers = {o["name"]: (o["variant"], o["income"], o["price"]) for o in read_frame(boxes(*CONVEYOR))["offers"]}
    assert offers == {"IMPERIAL PROBE": ("Default", 6, 5000), "GONK": ("Default", 4, 3000)}


def test_rebirth():
    assert read_frame(boxes(*REBIRTH))["rebirth"] == {"rank": 1, "names": ["CB", "PIT", "DRK-1 PROBE"]}


def test_plain_gameplay_finds_no_droids():
    f = read_frame(boxes(*HUD, (324, 656, 20, "B1BATTLE"), (988, 579, 20, "PICKAXE")))
    assert f["panel"] is None and f["rebirth"] is None and f["offers"] == []


def test_numbers():
    assert c.parse_number("227.63K") == 227630
    assert c.parse_number("1.2Qa") == 1.2e15
    assert c.parse_number("PICKAXE") is None and c.parse_number("..") is None
    assert c.parse_rate("1.26K/s") == 1260 and c.parse_rate("15%/s") == ("percent", 15)


def test_every_name_is_distinct_and_found():
    assert len(c._KEYS) == len(c.DROIDS)
    for n in c.DROIDS:
        assert c.match_name(n.lower().replace(" ", "")) == n


def test_income_identifies_every_variant():
    for n, d in c.DROIDS.items():
        if "percent" not in d:
            for v in c.VARIANTS:
                assert c.variant_from_income(n, c.income_of(n, v)) == v


def test_published_incomes():
    for name, variant, shown in [("KT", "Beskar", 15300), ("MONO-WLKR", "Stellar", 225000),
                                 ("RIV-3T", "Galactic", 554400), ("CB", "Stellar", 96), ("ROLL-R", "Beskar", 372)]:
        assert c.income_of(name, variant) == shown


def test_late_game_hud():
    """From a live 1440p session; positions are already fractions."""
    hud = read_frame([(0.673, 0.294, 0.019, "330.19M"), (0.097, 0.399, 0.028, "BESKAR"), (0.168, 0.399, 0.024, "EPIC"),
                      (0.074, 0.767, 0.04, "816.94B"), (0.227, 0.767, 0.024, "2.06K"), (0.305, 0.767, 0.025, "46"),
                      (0.037, 0.806, 0.029, "32x"), (0.227, 0.811, 0.026, "16"), (0.27, 0.812, 0.025, "25"),
                      (0.255, 0.915, 0.019, "OPTI-STRK")])
    assert hud["hud"] == {"credits": 816.94e9, "multiplier": 32, "rebirths_maybe": 16, "companions": ["OPTI-STRK"], "crystals": 46, "chip_count": 2060}
    assert hud["panel"] is None and hud["offers"] == []


LIVE_SCOURGE = [(0.57, 0.206, 0.032, "WORK"), (0.628, 0.207, 0.028, "26/26"), (0.248, 0.296, 0.047, "OPTI-POD"),
                (0.245, 0.351, 0.035, "SCOURGE"), (0.325, 0.356, 0.029, "EPIC"), (0.279, 0.444, 0.028, "+1.8/secDroidCrafting"),
                (0.568, 0.493, 0.033, "LOUNGE"), (0.641, 0.497, 0.029, "8/12"), (0.282, 0.572, 0.032, "28.08K/s"),
                (0.4, 0.576, 0.024, "Worker"), (0.57, 0.593, 0.031, "CUSTOMIZE"), (0.269, 0.614, 0.024, "[19/30)+105.63K"),
                (0.394, 0.614, 0.025, "+10%"), (0.534, 0.69, 0.029, "SELL"), (0.28, 0.706, 0.022, "COMPANIONS")]


def test_live_scourge_panel():
    p = read_frame(LIVE_SCOURGE)["panel"]
    assert (p["name"], p["variant"], p["income"], p["bonus"], p["hive"]) == ("OPTI-POD", "Scourge", 28080, 105630, [19, 30])
    assert p["sure"] and p["working"] and p["work"] == [26, 26] and p["lounge"] == [8, 12]


def test_live_overhead_labels():
    f = read_frame([(0.32, 0.23, 0.025, "662/s"), (0.33, 0.27, 0.024, "+2.49K/S"), (0.31, 0.24, 0.013, "7"),
                    (0.47, 0.18, 0.024, "43.20K/s"), (0.47, 0.20, 0.022, "+81.26K/s"), (0.65, 0.14, 0.028, "70.68K/s")])
    got = [c.identify(l["income"], l["bonus"], 1.881) for l in f["labels"]]
    assert got == [[("BAL-CORE", "Scourge")], [("B1 HEAVY", "Scourge"), ("STRIKE-ORB", "Stellar")], []]


def test_labels_from_another_base_are_ignored():
    assert c.identify(662, 900, 1.881) == []
    assert len(c.identify(3, 5.64, 1.881)) == 4  # CB, R3, R5 and DRK-1 PROBE all earn 3


def test_rebirth_number_moves_with_the_credits():
    def level(*row):
        return read_frame([(x, 0.81, 0.03, t) for x, t in row])["hud"].get("rebirths")
    assert level((0.195, "$16"), (0.24, "25"), (0.292, "1.94K")) == 16
    assert level((0.209, "16"), (0.259, "25"), (0.307, "1.94K")) is None  # not sure without its icon
    assert level((0.194, "C 16"), (0.309, "1.94K")) == 16
    assert level((0.23, "25"), (0.289, "1.94K")) is None  # the 16 was not read this time
    assert level((0.194, "S1625"), (0.289, "1.94K")) is None


def test_smudged_labels_from_live_walk():
    f = read_frame([(0.93, 0.28, 0.022, "8.1GK/S"), (0.93, 0.30, 0.019, "+16.20K/s"),
                    (0.48, 0.21, 0.026, "1.67K/s"), (0.49, 0.24, 0.024, "+6.63H/s"),
                    (0.31, 0.31, 0.031, "28.08K/s"), (0.29, 0.35, 0.031, "+111.5BK/s"), (0.13, 0.32, 0.028, "76.30K/s"),
                    (0.60, 0.21, 0.02, ".90K/s")])
    pairs = {(l["income"], l["bonus"]) for l in f["labels"]}
    assert pairs == {(8160, 16200), (1670, 6630), (28080, 111580), (76300, None)}


def test_exact_digits_rule_out_near_misses():
    assert c.identify(12960, 25730, 1.985) == [("ORB-WALKER", "Scourge")]  # LEP Gold would show 13.00K


def test_live_mission_card():
    f = read_frame([(0.642, 0.20, 0.033, "A-LT"), (0.64, 0.23, 0.019, "SCOURGE"), (0.641, 0.256, 0.026, "00:08:40"),
                    (0.3, 0.41, 0.03, "GONK"), (0.3, 0.44, 0.02, "DEFAULT")])
    assert f["missions"] == [{"name": "A-LT", "variant": "Scourge"}]


def test_companion_names_on_the_hud():
    f = read_frame([(0.255, 0.912, 0.02, "MECHA-DROID"), (0.381, 0.91, 0.02, "EGL"), (0.256, 0.932, 0.015, "+1/sec Droid Crafting"),
                    (0.48, 0.75, 0.02, "B-U4D"), (0.087, 0.878, 0.02, "PLAYERONE")])
    assert f["hud"]["companions"] == ["MECHA-DROID", "EGL"]


def protocol_panel(bonus):
    """Live SA-5 panel: 31/31 while regular droids showed 27/27."""
    return [(0.3, 0.27, 0.05, "SA-5"), (0.57, 0.2, 0.03, "WORK"), (0.63, 0.21, 0.03, "31/31"), (0.32, 0.36, 0.02, "RARE"),
            (0.57, 0.49, 0.03, "LOUNGE"), (0.64, 0.5, 0.03, "11/13"), (0.28, 0.57, 0.03, "14/s"),
            (0.36, 0.57, 0.02, "Protocol"), (0.57, 0.59, 0.03, "CUSTOMIZE"), (0.27, 0.65, 0.02, bonus)]


def test_protocol_droid_in_its_station():
    from droidtracker.reader import read_panel
    assert read_panel(protocol_panel("ProtocolBonus:x1.48Credits"))["working"]
    assert not read_panel(protocol_panel("Protocol Bonus:Inactive"))["working"]
    assert read_panel(protocol_panel("ProtocolBonus:x1.48Credits"))["boost"] == 1.48
    assert read_panel(protocol_panel("ProtocolBonus:x3Credits"))["boost"] == 3
    assert read_panel(protocol_panel("ProtocolBonus:+8.4/s"))["craft"] == 8.4


def test_chip_station_sign():
    from droidtracker.reader import read_chips
    assert read_chips([(0.49, 0.13, 0.03, "30/m")]) == 30 and read_chips([(0.4, 0.2, 0.03, "18/M")]) == 18
    assert read_chips([(0.4, 0.2, 0.03, "16/M")]) == 16 and read_chips([(0.4, 0.2, 0.03, "6/M")]) == 6
    for other in ("+8.40/m", "7/m", "22/m", "13m", "12/12"):
        assert read_chips([(0.49, 0.13, 0.03, other)]) is None


def test_numbers_beside_an_open_panel():
    from droidtracker.reader import read_beside
    boxes = [(0.07, 0.14, 0.02, "112.90K/s"), (0.28, 0.58, 0.02, "55.20K/s"), (0.07, 0.2, 0.02, "+20.31K/s"), (0.85, 0.3, 0.02, "30/M")]
    assert read_beside(boxes) == [112900.0]


def test_nova_shop_page():
    from droidtracker.reader import read_nova, read_hud
    shop = [(0.13, 0.09, 0.03, "NOVASHOP"), (0.85, 0.1, 0.03, "46"), (0.85, 0.13, 0.02, "NOVACRYSTALS"), (0.3, 0.32, 0.02, "MAX HEALTH"),
            (0.3, 0.34, 0.02, "1/8"), (0.3, 0.43, 0.02, "CREDITS"), (0.3, 0.46, 0.02, "Level6"), (0.44, 0.47, 0.02, "26"),
            (0.52, 0.55, 0.02, "PICKAXEMASTERY"), (0.52, 0.57, 0.02, "9/13"), (0.67, 0.59, 0.02, "90"),
            (0.52, 0.43, 0.02, "FLAWLESS CHARM"), (0.67, 0.47, 0.02, "500"), (0.8, 0.45, 0.02, "CREDITS"), (0.84, 0.69, 0.02, "26")]
    assert read_nova(shop) == {"crystals": 46.0, "items": {
        "Max Health": {"level": "1/8", "price": None}, "Credits": {"level": "Level 6", "price": 26.0},
        "Pickaxe Mastery": {"level": "9/13", "price": 90.0}}}
    assert read_nova(shop[1:]) is None
    assert read_hud([(0.224, 0.764, 0.03, "1.97K"), (0.306, 0.767, 0.025, "128")])["crystals"] == 128
    assert "crystals" not in read_hud([(0.224, 0.764, 0.03, "1.97K128")])


def test_the_counter_beside_the_rank_is_not_the_rank():
    def hud(*row):
        return read_frame([(x, 0.81, 0.03, t) for x, t in row])["hud"]
    assert hud((0.175, "C5"), (0.22, "71"), (0.28, "401"))["rebirths"] == 5
    assert "rebirths" not in hud((0.22, "71"), (0.28, "401"))


EVENT = [(0.058, 0.181, 0.019, "REDKVBER"), (0.066, 0.208, 0.018, "19:48:45"), (0.044, 0.261, 0.019, "2.5x"), (0.073, 0.26, 0.022, "2.5x"),
         (0.112, 0.263, 0.018, "2.5x"), (0.344, 0.078, 0.026, "KYBERDROIDSCRAFTED"), (0.343, 0.129, 0.019, "3/10")]


def test_events_on_the_left():
    e = read_frame(EVENT + [(0.016, 0.292, 0.028, "STELLAR SURGE"), (0.178, 0.292, 0.029, "01:15"),
                            (0.016, 0.318, 0.024, "REWARD:DEFEND TERMINALS")])["events"]
    assert e == {"main": {"name": "Red Kyber", "left": 19 * 3600 + 48 * 60 + 45}, "short": {"name": "Stellar Surge", "left": 75},
                 "boost": 2.5, "goal": [3, 10]}
    assert read_frame([(0.017, 0.29, 0.029, "CONVEYOR LUCK-02:41")])["events"]["short"] == {"name": "Conveyor Luck", "left": 161}


def test_other_clocks_are_not_events():
    for box in ((0.13, 0.154, 0.032, "00:05:51"), (0.07, 0.69, 0.03, "11:40"), (0.15, 0.3, 0.024, "1.6/sCraftSpeed"), (0.194, 0.275, 0.036, "00:17:17")):
        assert read_frame([box])["events"] is None


def test_chip_discount_and_count():
    shop = [(0.28, 0.47, 0.03, "CHEAPERCHIPS"), (0.28, 0.51, 0.03, "-4%droidupgradechipcosts"), (0.28, 0.56, 0.03, "1/5"), (0.61, 0.56, 0.03, "0/3")]
    assert read_frame(shop)["chip_cut"] == 0.04
    up = [(0.31, 0.2, 0.04, "UPGRADEDROID?"), (0.34, 0.57, 0.03, "GOLDLEGENDARY"), (0.55, 0.57, 0.03, "PROTO-ROLLER"), (0.44, 0.66, 0.03, "1104")]
    assert read_frame(up)["chip_cut"] == 0.08
    assert read_frame(up[:1] + [(0.34, 0.57, 0.03, "COMMON"), up[3]])["chip_cut"] is None
    hud = read_frame([(0.21, 0.77, 0.03, "17.65K"), (0.29, 0.77, 0.03, "453")])["hud"]
    assert (hud["chip_count"], hud["crystals"]) == (17650, 453)


def test_passing_droids_but_not_ones_being_built():
    belt = [(0.38, 0.42, 0.025, "BB9"), (0.381, 0.449, 0.02, "DEFAULT")]
    assert read_frame(belt)["passing"] == [{"name": "BB9", "variant": "Default"}]
    assert read_frame(belt[:1])["passing"] == [{"name": "BB9", "variant": None}]  # seen live 10 s before its version was readable
    assert read_frame(belt[:1] + [(0.4, 0.55, 0.02, "NEED")])["passing"] == []  # the rebirth screen
    assert read_frame(belt + [(0.44, 0.34, 0.02, "BUILDING")])["passing"] == []
    built = [(0.42, 0.3, 0.035, "MECHA-DROID"), (0.42, 0.39, 0.02, "DIAMO"), (0.47, 0.385, 0.02, "SPEEDUPDROID!X4")]
    assert read_frame(built)["passing"] == []
    need = [(0.45, 0.71, 0.02, "BB9"), (0.44, 0.68, 0.02, "DEFAULT"), (0.52, 0.71, 0.02, "R7")]
    assert read_frame(need)["passing"] == []


def test_chime_is_a_sound_file():
    import io, wave
    from droidtracker.sound import chime_wav
    with wave.open(io.BytesIO(chime_wav())) as w:
        assert 0.5 < w.getnframes() / w.getframerate() < 1.5


def test_the_blueprint_you_carry_is_not_an_arrival():
    """Live session: BB9 stood in the middle of the screen for a while after it was bought."""
    carried = [(0.38, 0.42, 0.035, "BB9"), (0.38, 0.45, 0.011, "DEFAULT"), (0.42, 0.76, 0.024, "TOSSBLUEPRINTONCRAFTINGSTATION")]
    assert read_frame(carried)["passing"] == []
    assert read_frame(carried + [(0.6, 0.3, 0.025, "R7"), (0.6, 0.33, 0.02, "GOLD")])["passing"] == [{"name": "R7", "variant": "Gold"}]


def test_a_build_timer_means_not_for_sale():
    """Live session: MECHA-DROID being built, with BUILDING misread as '/DING'."""
    built = [(0.39, 0.26, 0.03, "MECHA-DROID"), (0.44, 0.24, 0.02, "93.6s")]
    assert read_frame(built)["passing"] == []
    belt = [(0.52, 0.42, 0.03, "CYCLO-GRAV"), (0.53, 0.36, 0.03, "30M"), (0.53, 0.33, 0.03, "1.26K/s")]
    assert read_frame(belt)["passing"] == [{"name": "CYCLO-GRAV", "variant": None}]


def test_droid_chart():
    chart = c.chart()
    rows = {r["name"]: r for r in chart["rows"]}
    assert len(rows) == len(c.DROIDS) and chart["rows"][0]["rarity"] == "Iconic"
    assert rows["GUNRUNNER"]["income"][c.VARIANTS.index("Kyber")] == 660 * 88
    assert rows["BB-8"]["income"] is None and rows["SA-5"]["income"] is None
    assert all(k in chart["guide"]["start"] and k in chart["guide"]["slots"] for k in c.TYPES)  # the Guide tab reads these
    assert all(len(p) == len(c.VARIANTS) and p[0] == 1 for p in chart["guide"]["price"].values())
    lows = [low for _, low in chart["ratings"]]
    assert lows == sorted(lows, reverse=True) and lows[-1] == 0


def test_credit_pile_marks_a_droid_at_work():
    from droidtracker.reader import read_labels
    boxes = [(0.421, 0.29, 0.019, "772.20K/s"), (0.371, 0.35, 0.024, "7.14B"), (0.7, 0.3, 0.02, "128.70K/s"),
             (0.25, 0.35, 0.02, "1.6/s Craft Speed")]
    assert read_labels(boxes) == [{"income": 772200, "bonus": None, "pile": True}, {"income": 128700, "bonus": None}]


def test_a_price_is_not_a_credit_pile():
    from droidtracker.reader import read_labels
    boxes = [(0.5, 0.3, 0.02, "12K/s"), (0.48, 0.35, 0.02, "360M"), (0.5, 0.45, 0.03, "X-ONK"), (0.5, 0.48, 0.02, "DEFAULT")]
    assert not any(l.get("pile") for l in read_labels(boxes))


def panel_boxes(variant, rarity, rate, kind, *more):
    return [(0.245, 0.357, 0.03, variant), (0.3, 0.357, 0.03, rarity), (0.28, 0.426, 0.02, "DROIDPERK"), (0.281, 0.572, 0.03, rate),
            (0.391, 0.575, 0.02, kind), (0.568, 0.493, 0.02, "LOUNGE"), (0.57, 0.593, 0.02, "CUSTOMIZE"), (0.534, 0.69, 0.02, "SELL"), *more]


def test_a_panel_whose_short_name_was_not_read():
    p = read_frame(panel_boxes("GOLD", "MYTHIC", "11.60K/s", "Battle"))["panel"]
    assert (p["name"], p["variant"]) == ("IG", "Gold")
    p = read_frame(panel_boxes("KYBER", "RARE", "1.90K/s", "Astromech", (0.245, 0.267, 0.05, "R9T冒")))["panel"]
    assert (p["name"], p["variant"]) == ("R9", "Kyber")
    assert read_frame(panel_boxes("GOLD", "MYTHIC", "99.90K/s", "Battle"))["panel"] is None


def test_owner_board_and_your_name():
    f = read_frame([(0.13, 0.165, 0.032, "OWNER//SOMEBODY"), (0.087, 0.876, 0.028, "PLAYERONE")])
    assert f["owner"] == {"board": "SOMEBODY", "me": "PLAYERONE"}
    assert read_frame([])["owner"] is None


def test_smudged_counters():
    hud = lambda *b: read_frame([(x, y, 0.035, t) for x, y, t in b])["hud"]
    assert hud((0.07, 0.77, "28:69T"))["credits"] == 28.69e12
    assert hud((0.07, 0.77, "38.93T4.43K"))["credits"] == 38.93e12
    assert hud((0.07, 0.77, "11.7OT"))["credits"] == 11.7e12
    assert "credits" not in hud((0.07, 0.77, "304.31BsS"))
    assert hud((0.2, 0.77, "4.71K"))["chip_count"] == 4710
    assert "chip_count" not in hud((0.2, 0.77, "126"))
    assert hud((0.395, 0.717, "BASE LEVEL1O UNLOCKED"))["unlocked"] == 10


def test_a_panel_whose_version_was_covered():
    boxes = [b for b in panel_boxes("KYBER", "LEGENDARY", "99.79K/s", "Battle", (0.284, 0.299, 0.05, "HAUL-R")) if b[1] != 0.357]
    p = read_frame(boxes)["panel"]
    assert (p["name"], p["variant"]) == ("HAUL-R", "Kyber")


def test_droidex_screen():
    """Live: these are the words the game had there. Its numbers were taken for a droid's label."""
    top = [(0.03, 0.04, 0.03, "DROIDEX"), (0.38, 0.05, 0.02, "404/923"), (0.38, 0.1, 0.02, "*9/101 (x0.09)"), (0.03, 0.17, 0.02, "VARIANT"),
           (0.28, 0.18, 0.02, "COLOR:"), (0.24, 0.9, 0.02, "Collect25Droidsfora400%CreditMulti"), (0.76, 0.93, 0.02, "+4/s")]
    f = read_frame(top + [(0.18, 0.18, 0.02, "KYBER"), (0.24, 0.18, 0.02, "11/101")])
    assert f["dex"] == {"variant": "Kyber", "have": 11, "total": 404, "sets": 9, "goal": [25, 400], "page": None} and not f["labels"]
    assert read_frame(top + [(0.18, 0.18, 0.02, "KYBER 0/3")])["dex"]["have"] is None
    d = read_frame(top + [(0.18, 0.18, 0.02, "DEFAULTO"), (0.26, 0.18, 0.02, "67/115")])["dex"]
    assert (d["variant"], d["have"]) == ("Default", 67)
    assert not read_frame([(0.64, 0.19, 0.02, "DROIDEX")]).get("dex")  # the sign over the terminal


def test_droidex_version_with_a_misread_letter():
    from droidtracker.reader import read_dex
    top = [(0.03, 0.04, 0.09, "DROIDEX"), (0.315, 0.777, 0.03, "5/6")]
    assert read_dex(top + [(0.177, 0.178, 0.03, "SCOURCE"), (0.24, 0.18, 0.024, "45/101")])["variant"] == "Scourge"
    assert read_dex(top + [(0.24, 0.18, 0.024, "45/101")])["variant"] is None


def test_scrap_sign_and_carried_blueprint():
    from droidtracker.reader import read_carry, read_scrap
    assert read_scrap([(0.37, 0.31, 0.02, "LEVEL 8"), (0.49, 0.31, 0.02, "12/36")]) == [8, 12, 36]
    assert read_scrap([(0.35, 0.27, 0.02, "LEVEL 15"), (0.45, 0.27, 0.02, "95/8")]) is None
    assert read_scrap([(0.49, 0.35, 0.02, "LEVEL14ASS0CIATE"), (0.49, 0.41, 0.02, "54/450")]) is None
    toss = (0.42, 0.76, 0.02, "TOSSBLUEPRINTONCRAFTINCSTATION")
    held = [(0.37, 0.42, 0.02, "R8"), (0.37, 0.445, 0.02, "KYBER")]
    assert read_carry(held + [toss]) == {"name": "R8", "variant": "Kyber"}
    assert read_carry(held) is None and read_carry(held[:1] + [toss]) is None


def test_bonus_below_the_income_is_still_a_bonus():
    """Live session: with a low Hive Mind the bonus is less than the income, and every droid at work lost its bonus."""
    at = lambda y, t, x=0.765: (x, y, 0.028, t)
    from droidtracker.reader import read_labels
    assert read_labels([at(0.147, "24K/s"), at(0.185, "+22.57K/s")]) == [{"income": 24000.0, "bonus": 22570.0}]
    two = read_labels([at(0.147, "24K/s"), at(0.185, "2.80K/s")])  # no plus: another droid behind it
    assert sorted((l["income"], l["bonus"]) for l in two) == [(2800.0, None), (24000.0, None)]

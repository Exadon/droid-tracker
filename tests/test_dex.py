import numpy as np
from PIL import Image, ImageDraw

from droidtracker import dex as dx


def page(places, colour=None):
    """A drawing of a Droidex page as the game shows it, without game pictures."""
    a = Image.new("RGB", (1000, 762))
    d = ImageDraw.Draw(a)
    for k, s in enumerate(places):
        x, y = dx._X[k % 5], dx._Y[k // 5]
        d.rectangle((x, y, x + 118, y + 133), outline=(170, 170, 170), width=4)
        if s == "C":
            d.ellipse((x + 20, y + 30, x + 95, y + 105), fill=(30, 200, 90))
        elif s == "S":
            d.ellipse((x + 20, y + 30, x + 95, y + 105), fill=(68, 68, 68))
        elif s == "F":
            for r, row in enumerate(dx._SYMBOL):
                for q, v in enumerate(row):
                    if v:
                        d.rectangle((x + 15 + q * 10, y + 30 + r * 10, x + 14 + q * 10 + round(10 * v), y + 39 + r * 10), fill=(68, 68, 68))
    if colour:
        x = (656, 708, 761, 813, 865, 917)[dx.COLOURS.index(colour)]
        d.rectangle((x - 6, 10, x + 6, 24), fill=(255, 230, 0))
    full = Image.new("RGB", (2560, 1440))
    full.paste(a.resize((1280 - 51, 1152 - 216)), (51, 216))
    return full


def test_reads_collected_missing_fusion_and_no_place():
    rows = "CSFCC" "FFSSC" "CCCCS" "F----"
    assert dx.read_places(page(rows)) == (rows, None)
    assert dx.read_places(page("C" * 20, "Blue"))[1] == "Blue"


def test_groups_follow_the_game():
    groups = dx._groups()
    assert sum(len(n) for _, n in groups) == 115 and groups[-1][0] == 101
    # live: the fusion symbols on the Legendary page
    at = [i for s, names in groups for i in range(s, s + len(names)) if s in (61, 68, 72)]
    assert at == list(range(61, 77))
    for start, first in ((61, 3), (68, 9), (72, 14)):
        names = next(n for s, n in groups if s == start)
        assert sum(n in dx.FUSION for n in names) == 2


def names(start):
    return next(n for s, n in dx._groups() if s == start)


def test_names_the_ones_it_can_be_sure_of():
    legends = names(72)  # five battle droids: three ordinary, two fusion
    plain = [n for n in legends if n not in dx.FUSION]
    p4 = "S" * 12 + "CSS" + "FF" + "SSS"
    out = dx.verdicts({"Gold": {"4": p4}}, {"Gold": [plain[0]]})["Gold"]
    assert out[plain[0]] is True
    assert all(out[n] is False for n in legends if n != plain[0])  # the only collected place is taken
    out = dx.verdicts({"Gold": {"4": p4}}, {})["Gold"]
    assert not any(n in out for n in plain) and all(out[n] is False for n in legends if n in dx.FUSION)


def test_two_versions_together_tell_more():
    plain = [n for n in names(72) if n not in dx.FUSION]
    pages = {"Gold": {"4": "S" * 12 + "CSS" + "FF" + "SSS"}, "Beskar": {"4": "S" * 12 + "CCS" + "FF" + "SSS"}}
    out = dx.verdicts(pages, {"Gold": [plain[1]]})
    assert out["Beskar"][plain[1]] is True and plain[0] not in out["Beskar"] and out["Gold"][plain[0]] is False


def test_contradiction_says_nothing_and_kyber_needs_all_colours():
    plain = [n for n in names(72) if n not in dx.FUSION]
    p4 = "S" * 12 + "SSS" + "FF" + "SSS"
    assert plain[0] not in dx.verdicts({"Gold": {"4": p4}}, {"Gold": [plain[0]]})["Gold"]
    assert plain[0] not in dx.verdicts({"Kyber/Green": {"4": p4}}, {})["Kyber"]
    assert dx.verdicts({f"Kyber/{x}": {"4": p4} for x in dx.COLOURS}, {})["Kyber"][plain[0]] is False


def test_droid_got_since_the_page_was_read():
    plain = [n for n in names(72) if n not in dx.FUSION]
    p4 = "S" * 12 + "CSS" + "FF" + "SSS"
    out = dx.verdicts({"Gold": {"4": p4}}, {"Gold": plain[:2]})["Gold"]
    assert not any(n in out for n in plain)  # one is new, so what was missing there may not be missing now


def test_the_games_count_settles_a_dark_droid():
    read = {str(p): "S" * dx.places_on("Gold", p) for p in range(1, 7)}
    read["2"] = "CC" + "S" * 18
    soft = {p: [0.0] * 20 for p in read}
    soft["2"][:2], soft["3"][4] = [0.5, 0.6], 0.05
    assert dx.settled("Gold", read, 3, soft)["3"] == "SSSSC" + "S" * 15
    soft["1"][0] = 0.04  # two are about as likely: don't guess
    assert dx.settled("Gold", read, 3, soft) == read and dx.settled("Gold", read, 3, {}) == read
    del read["6"]
    assert dx.settled("Gold", read, 2, soft)["6"] == "S" and "6" not in dx.settled("Gold", read, 3, soft)
    flat = dx.colourful(page("CSFS" * 5))
    assert min(flat[::4]) > 0.08 and max(flat[1::4]) == 0

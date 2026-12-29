"""Droid facts, number formats and name matching."""
import difflib
import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"
VARIANTS = ["Default", "Gold", "Diamond", "Rainbow", "Beskar", "Galactic", "Stellar", "Kyber", "Scourge"]  # Scourge counts as any variant for rebirths
RARITIES = ["Common", "Rare", "Epic", "Legendary", "Mythic", "Iconic"]
TYPES = ["worker", "astromech", "battle", "protocol"]
# Income relative to the Default variant. From Beskar up it depends on rarity.
MULT = {
    "Common": [1, 2, 4, 8, 12, 24, 32, 35.2, 28.8],
    "Rare": [1, 2, 4, 8, 12, 24, 32, 35.2, 28.8],
    "Epic": [1, 2, 4, 8, 34, 52, 80, 88, 72],
    "Legendary": [1, 2, 4, 8, 24, 60, 150, 165, 135],
    "Mythic": [1, 2, 4, 8, 16, 44, 125, 137.5, 112],
}
# Work slots: what a base starts with, and the rebirths that add one (December 2026).
START_SLOTS = {"worker": 4, "astromech": 3, "battle": 2, "protocol": 0}
SLOT_REBIRTHS = {"worker": [1, 4, 7, 10, 12, 14, 16], "astromech": [2, 5, 8, 11, 13, 15],
                 "battle": [3, 6, 9, 17, 18, 19, 20, 21, 22], "protocol": [2, 6, 22]}
# Conveyor price relative to the Default version, as read in the game; None: never seen for sale.
PRICE = {
    "Common": [1, 4, 8, 12, 16, 20, 24, 36, None],
    "Rare": [1, 4, 8, 12, 16, 20, 24, 36, None],
    "Epic": [1, 4, 8, 12, 125, 300, 750, 4500, None],
    "Legendary": [1, 4, 8, None, None, None, 14500, 87100, None],
    "Mythic": [1, None, 8, None, None, 4700, None, 168000, None],
}
KYBER_ACTIVE = [3, 3.25, 3.6, 4.2, 4.8]  # activated Kyber colours, relative to plain Kyber
SUFFIX = {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "QA": 1e15, "QI": 1e18}

DROIDS = {d["name"]: d for d in json.loads((DATA / "droids.json").read_text("utf8"))}
REBIRTHS = json.loads((DATA / "rebirths.json").read_text("utf8"))


def key(text):
    """Comparison form: ignores spaces/dashes and letters the reader confuses with digits."""
    return re.sub(r"[^A-Z0-9]", "", text.upper()).replace("0", "O").replace("1", "I")


_KEYS = {key(n): n for n in DROIDS}


def match_name(text):
    k = key(text)
    if k in _KEYS:
        return _KEYS[k]
    if len(k) >= 6:  # short names are too alike to guess at
        close = difflib.get_close_matches(k, [x for x in _KEYS if len(x) >= 6], 1, 0.86)
        if close:
            return _KEYS[close[0]]
    return None


def _match_word(text, words):
    k = key(text)
    table = {key(w): w for w in words}
    if k in table:
        return table[k]
    close = difflib.get_close_matches(k, table, 1, 0.75) if len(k) >= 4 else []
    return table[close[0]] if close else None


def match_tier(text):
    """Read 'BESKAR', 'COMMON' or a joined 'BESKARCOMMON' -> (variant, rarity)."""
    k = key(text)
    for r in RARITIES:
        if k.endswith(key(r)) and len(k) > len(r):
            return _match_word(k[: -len(r)], VARIANTS), r
    return _match_word(text, VARIANTS), _match_word(text, RARITIES)


def match_type(text):
    return _match_word(text, TYPES)


def parse_number(text):
    m = re.fullmatch(r"([\d.,]+)(QA|QI|[KMBT])?", text.strip().replace(" ", "").upper())
    if not m:
        return None
    digits = m[1].replace(",", "")
    try:
        return round(float(digits) * SUFFIX[m[2] or ""], 4)
    except ValueError:
        return None


def parse_rate(text):
    """'36/s' or '1.26K/s' -> number, '15%/s' -> ('percent', 15.0)."""
    m = re.search(r"([\d.,]+)\s*(QA|QI|[KMBT])?\s*(%)?\s*/\s*S\b", text.upper())
    if not m:
        return None
    if m[3]:
        try:
            return ("percent", float(m[1]))
        except ValueError:
            return None
    return parse_number(m[1] + (m[2] or ""))


def slots_at(kind, rebirths):
    return START_SLOTS[kind] + sum(r <= rebirths for r in SLOT_REBIRTHS[kind])


def parse_label(text):
    """A rate floating in the world, where small print gets smudged: 8.1GK/S, 111.5BK/s, 6.63H/s."""
    m = re.search(r"([\dOQDGBSIl.,]+)\s*([KMHR])?[.\-]?\s*/\s*[S5]", text.upper().replace("L", "I"))
    if not m or not re.search(r"\d", m[1]):
        return parse_rate(text)
    digits = m[1].translate(str.maketrans("OQDGBSI", "0006851")).rstrip(".,")
    if digits.startswith((".", ",")):
        return None  # cut off on the left: the number is not whole
    return parse_number(digits + {"H": "K", "R": "K"}.get(m[2], m[2] or ""))


def shows_as(true, shown, exact=True):
    """Would the game print this true income as the number shown? It prints two decimals of K or M."""
    unit = next((u for u in (1e9, 1e6, 1e3) if shown >= u), 100)
    return abs(true - shown) <= (0.0051 * unit if exact else 0.004 * shown)


def rounding(shown):
    """How far a shown number may be off, as a share: 1.17M can be anything from 1.165M to 1.175M."""
    return 0.0051 * next((u for u in (1e9, 1e6, 1e3) if shown >= u), 100) / shown


def price_of(name, variant):
    """About what that version costs on the conveyor, or None where its price was never seen."""
    d = DROIDS[name]
    times = PRICE.get(d["rarity"], [None] * 9)[VARIANTS.index(variant)]
    return d["cost"] * times if d.get("cost") and times else None


def income_of(name, variant):
    d = DROIDS[name]
    if "percent" in d:
        return None
    return d["income"] * MULT[d["rarity"]][VARIANTS.index(variant)]


def exact_income(name, variant, shown):
    """What a droid earns to the last digit; its panel cuts that digit off (240.76K for 240,768)."""
    base = income_of(name, variant)
    if base and shown:
        for k in [1] + (KYBER_ACTIVE if variant == "Kyber" else []):
            if abs(base * k - shown) <= (10 if shown < 1e6 else 10000):
                return base * k
    return shown or 0.0


def variant_from_income(name, income, tolerance=0.045):
    """The variant whose expected income is closest to what the screen shows."""
    if "percent" in DROIDS[name] or not income:
        return None
    options = [(abs(income_of(name, v) / income - 1), v) for v in VARIANTS]
    options += [(abs(income_of(name, "Kyber") * k / income - 1), "Kyber") for k in KYBER_ACTIVE]
    miss, v = min(options, key=lambda o: o[0])
    return v if miss <= tolerance else None


def by_facts(income, variant, rarity, kind, letters=""):
    """The droid a panel shows when its name could not be read: very short names like IG often can't. Only
    when one droid fits everything else on the panel, or one of those fits the letters that were read."""
    if not income:
        return None
    fits = [n for n, d in DROIDS.items() if "percent" not in d and d["rarity"] == rarity and d["type"] == kind and any(
        abs(income_of(n, v) * k / income - 1) < 0.004 for v in ([variant] if variant else VARIANTS)
        for k in ([1] + KYBER_ACTIVE if v == "Kyber" else [1]))]
    if len(fits) > 1:
        fits = [n for n in fits if len(key(letters)) >= 2 and key(letters).startswith(key(n))]
    return fits[0] if len(fits) == 1 else None


# Bases above 1000 that are known to the last digit; other sources round theirs to 1.1K and so on.
EXACT = {n for n, d in DROIDS.items() if d.get("income", 0) < 1000} | {
    "KX", "LOADLIFTER", "MO-TRAK", "LEP", "TRI-TEK", "RIC-1200", "DRFT-R", "IG", "RIC", "SNOW MOUSE", "CYCLENS",
    "MECHA-DROID", "CYCLO-GRAV", "R7", "MONO-WLKR", "BB9"}


def identify(income, bonus, hive):
    """Every (name, variant) that could be earning this, judging by the numbers over its head.

    hive is the usual Hive Mind bonus divided by income. Some Scourge droids get exactly
    double. Another player's base has a different hive, so its droids match nothing.
    """
    if not income or not bonus or not hive:
        return []
    weight = bonus / income / hive
    double = abs(weight / 2 - 1) < 0.03
    if not double and abs(weight - 1) >= 0.03:
        return []
    return [(n, v) for n, d in DROIDS.items() if "percent" not in d for v in VARIANTS
            if shows_as(income_of(n, v), income, n in EXACT) and (v == "Scourge" or not double)]


def telling(income):
    """Has this number enough digits to say something? 6K fits many droids, 77.22K very few."""
    return income >= 1000 and len(f"{income:.4g}".replace(".", "").split("e")[0].strip("0")) >= 3


def identify_plain(income):
    """Every (name, variant) whose number over its head would read exactly this, without a Hive Mind bonus.
    Scourge droids always have that bonus.
    Only droids whose income is known to the last digit; an activated Kyber earns 3 to 4.8 times as much."""
    return list(dict.fromkeys((n, v) for true, n, v in _PLAIN if shows_as(true, income)))


_PLAIN = [(income_of(n, v) * k, n, v) for n in sorted(EXACT) if DROIDS[n]["type"] != "protocol" and "percent" not in DROIDS[n]
          for v in VARIANTS if v != "Scourge" for k in ([1] + KYBER_ACTIVE if v == "Kyber" else [1])]


# Upgrade chips to reach a variant from the one before it, before any discount. From the guide at dubtrackr.win/droidex;
# the eleven prices read in the game itself (up to Legendary Galactic and Mythic Rainbow) all agree. There is none for Scourge.
UPGRADE_CHIPS = {r: dict(zip(VARIANTS[1:8], p)) for r, p in {
    "Common": (10, 25, 40, 80, 120, 180, 240), "Rare": (30, 60, 100, 250, 400, 750, 1000), "Epic": (120, 180, 240, 2000, 5000, 8000, 12000),
    "Legendary": (400, 1200, 2500, 6000, 16000, 24000, 30000), "Mythic": (4000, 8000, 14000, 30000, 60000, 90000, 110000)}.items()}


def chip_rate(name, variant):
    """Upgrade chips a minute that droid makes in the chip station: rarity (Common 1 to Mythic 5) times version (plain 1 to
    Kyber 8, Scourge 7), times two. From the same guide; the signs read in the game (6, 16, 18, 24, 30, 48) all fit."""
    step = 7 if variant == "Scourge" else VARIANTS.index(variant) + 1
    return 2 * (RARITIES.index(DROIDS[name]["rarity"]) + 1) * step


def chip_rates_of(name, variant):
    """What its sign may say: a Yellow or Red Kyber makes a step more."""
    rate = chip_rate(name, variant)
    return {rate, rate * 9 // 8} if variant == "Kyber" else {rate}


CHIP_SIGNS = {2 * r * v for r in range(1, 6) for v in range(1, 10)}


def scrap_flat(level):
    """What a hit on plain scrap pays at that level of the scrap station, whatever you earn; finishing it pays 20 times that.
    The game pays this or half a second of your income for each level of Scrap Value, whichever is more. From the same guide;
    finishing paid 180 at level 3 and 260 at level 4 in the game."""
    return 1 + 4 * (level - 1)

# Value ratings, by plain income a second: the lowest income for each. One scale for every droid and version.
RATINGS = [["S", 300e3], ["A", 60e3], ["B", 10e3], ["C", 1e3], ["D", 0]]


# The three droids the Fusion Tank turns into each fusion droid. From the guide at dubtrackr.win/droidex (game version 1.43.3);
# beebom.com lists 17 of these recipes and they all agree.
FUSIONS = {
    "ION PROBE": ["MOUSE", "MOUSE", "ID10"],
    "QUAD SENTRY": ["R5", "R5", "ID10"],
    "LFT-3R": ["GONK", "IMPERIAL PROBE", "IMPERIAL PROBE"],
    "WHL-EX": ["ARG", "MOUSE", "MOUSE"],
    "ZRO-TEC": ["2BB", "ID10", "ID10"],
    "BTL-R": ["BDX EXPLORER", "B1 BATTLE", "R9"],
    "N-UL": ["BB", "GUNRUNNER", "B1 HEAVY"],
    "STRD-3": ["MPH", "SENATE HOVERCAM", "SENATE HOVERCAM"],
    "SCRP-R": ["GROUNDMECH", "R6", "GONK"],
    "BI-BIT": ["EGL", "R9", "R9"],
    "ARM-CORE": ["B2 HEAVY", "ARG", "ARG"],
    "OPT-AR": ["B2 SUPER", "R2", "R2"],
    "RO-TOR": ["BB9", "B1 BATTLE", "PIT"],
    "FUS-3": ["R7", "B-U4D", "B-U4D"],
    "QIK-BIT": ["BB9", "GROUNDMECH", "GROUNDMECH"],
    "HV-EE": ["JO9-4MN", "BB9", "BB9"],
    "ORB-XL": ["B2-RP", "GUNRUNNER", "CB"],
    "TOR-Q": ["B2-RP", "KT", "KT"],
    "RIV-3T": ["KX", "RIC", "IG"],
    "LUG-G": ["LOADLIFTER", "R5", "ID10"],
    "LOW-MO": ["LOADLIFTER", "A-LT", "A-LT"],
    "AXI-POD": ["RIC", "R7", "BDX EXPLORER"],
    "MO-TRO": ["ECG", "A-LT", "A-LT"],
    "SKM-MR": ["SNOW MOUSE", "A-LT", "A-LT"],
    "SRV-O": ["RIC-1200", "B1 HEAVY", "B1 HEAVY"],
    "X-ONK": ["KX", "KX", "GONK"],
    "AX-L": ["IG", "IG", "MPH"],
    "KL-NK": ["RIC", "PZ", "PZ"],
}

def serves(name):
    """The names a droid counts for in a rebirth: since game version 1.38 a fusion droid also counts for each droid in its recipe."""
    return {name, *FUSIONS.get(name, ())}


# One Flawless in this many crafts, by version; rarity makes no difference. From the same guide.
FLAWLESS = dict(zip(VARIANTS, (1000, 500, 250, 125, 100, 75, 50, 50, 100)))
FLAWLESS_NAMES = [n for n, d in DROIDS.items() if d["rarity"] != "Iconic"]  # Iconics are not crafted
FLAWLESS_PAINTS = [[15, "Flawless paint"], [50, "Super Flawless paint"]]

# How many droids the game's Droidex has for each version. Iconics come only as Default.
DEX_SIZE = {v: 115 if v == "Default" else 101 for v in VARIANTS}


def chart():
    """Every droid with its rarity, price and plain income per version, best rarity first."""
    rows = [{"name": n, "rarity": d["rarity"], "type": d["type"], "cost": d.get("cost"), "percent": d.get("percent"),
             "income": None if "percent" in d or d["type"] == "protocol" else [income_of(n, v) for v in VARIANTS]} for n, d in DROIDS.items()]
    rows.sort(key=lambda r: (-RARITIES.index(r["rarity"]), -(r["income"] or [0])[0], r["name"]))
    return {"rows": rows, "mult": MULT, "ratings": RATINGS,
            "chips": {r: [2 * (i + 1) * (7 if v == "Scourge" else j + 1) for j, v in enumerate(VARIANTS)] for i, r in enumerate(RARITIES[:5])},
            "flawless": {"odds": FLAWLESS, "names": FLAWLESS_NAMES, "paints": FLAWLESS_PAINTS},
            "fusions": [{"name": n, "parts": p} for n, p in FUSIONS.items()],
            "guide": {"start": START_SLOTS, "slots": SLOT_REBIRTHS, "kyber": KYBER_ACTIVE, "price": PRICE}}

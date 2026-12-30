"""Turns recognised text boxes into game facts. No screen access here, so it is easy to test.

A box is (x, y, height, text); x and y are fractions of screen width and height,
height is a fraction of screen height.
"""
import difflib
import re

from . import catalog as c


def read_frame(boxes):
    dex = read_dex(boxes)
    if dex:  # it covers the whole screen, and its numbers look like droid labels
        return {"panel": None, "rebirth": None, "offers": [], "labels": [], "missions": [], "chips": None, "nova": None, "beside": [],
                "chip_cut": None, "passing": [], "events": None, "owner": None, "hud": {}, "dex": dex, "crafted": [], "supers": None}
    nova = read_nova(boxes)
    panel = None if nova else read_panel(boxes)
    rebirth = None if panel else read_rebirth(boxes)
    return {
        "panel": panel,
        "rebirth": rebirth,
        "offers": [] if panel or rebirth else read_offers(boxes),
        "labels": [] if panel or rebirth else read_labels(boxes),
        "missions": [] if panel or rebirth else read_missions(boxes),
        "chips": None if panel or rebirth else read_chips(boxes),
        "nova": nova,
        "beside": read_beside(boxes) if panel else [],
        "chip_cut": read_chip_cut(boxes),
        "passing": [] if panel or rebirth or nova else read_passing(boxes),
        "events": None if panel or rebirth or nova else read_events(boxes),
        "owner": read_owner(boxes),
        "scrap": None if panel or rebirth or nova else read_scrap(boxes),
        "carry": None if panel or rebirth or nova else read_carry(boxes),
        "crafted": read_crafted(boxes),
        "supers": read_supers(boxes),
        # The rebirth screen dims the HUD but its credits are still valid.
        "hud": read_hud(boxes),
    }


def read_dex(boxes):
    """The game's Droidex: how many droids you collected in the version that is open, and in all."""
    if not any(x < 0.1 and y < 0.08 and re.sub(r"[^A-Z]", "", t.upper()) == "DROIDEX" for x, y, h, t in boxes):
        return None
    out = {"variant": None, "have": None, "total": None, "sets": None, "goal": None, "page": None}
    spot = lambda x0, x1, y0, y1: "".join(t for x, y, h, t in sorted(boxes) if x0 < x < x1 and y0 < y < y1).replace(" ", "")
    row = spot(0.15, 0.34, 0.155, 0.2).upper()
    out["variant"] = next((v for v in c.VARIANTS if row.startswith(v.upper())), None)
    if not out["variant"]:  # one letter misread, as in SCOURCE
        near = difflib.get_close_matches(re.sub(r"[^A-Z]", "", row.split("/")[0]), [v.upper() for v in c.VARIANTS], 1, 0.74)
        out["variant"] = near[0].capitalize() if near else None
    size = c.DEX_SIZE.get(out["variant"])
    m = re.search(r"(\d{1,3})/(\d{3})", row)
    if m and int(m[2]) == size and int(m[1]) <= size:
        out["have"] = int(m[1])
    m = re.search(r"(\d{1,3})/(\d{3})", spot(0.34, 0.48, 0.02, 0.075))
    if m and int(m[2]) == sum(c.DEX_SIZE.values()) and int(m[1]) <= int(m[2]):
        out["total"] = int(m[1])
    m = re.search(r"(\d{1,3})/101\(x(\d\.\d{1,2})\)", spot(0.34, 0.48, 0.08, 0.12))
    if m and abs(int(m[1]) / 100 - float(m[2])) < 0.001:  # each one adds 0.01
        out["sets"] = int(m[1])
    m = re.search(r"Collect(\d+)Droidsfora(\d+)%CreditMulti", spot(0.1, 0.46, 0.88, 0.93))
    if m:
        out["goal"] = [int(m[1]), int(m[2])]
    m = re.fullmatch(r"([1-6])/6", spot(0.28, 0.37, 0.755, 0.805))
    out["page"] = int(m[1]) if m else None
    return out


def read_scrap(boxes):
    """The sign over a scrap station: its level, the hits so far and the hits the level takes."""
    for x, y, h, t in boxes:
        m = re.fullmatch(r"LEVEL\s*(\d{1,3})", t.strip().upper())
        for x2, y2, _, t2 in boxes if m and 0.12 < y < 0.72 else ():
            p = re.fullmatch(r"(\d{1,4})/(\d{1,4})", t2.replace(" ", ""))
            if p and abs(y2 - y) < 0.05 and 0 < x2 - x < 0.2 and int(p[1]) <= int(p[2]) and int(p[2]) >= 2 * int(m[1]) - 1:
                return [int(m[1]), int(p[1]), int(p[2])]
    return None


def read_carry(boxes):
    """The blueprint in your hands: its droid and version."""
    if not any("TOSSBLUEP" in re.sub(r"[^A-Z]", "", t.upper()) for _, _, _, t in boxes):
        return None
    for x, y, h, t in boxes:
        name = c.match_name(t) if 0.34 < x < 0.42 and 0.39 < y < 0.48 else None
        if name and "percent" not in c.DROIDS[name]:
            variant = next((v for v in (c.match_tier(b[3])[0] for b in boxes if 0 < b[1] - y < 0.06 and abs(b[0] - x) < 0.03) if v), None)
            return {"name": name, "variant": variant} if variant else None
    return None


def read_owner(boxes):
    """Whose base: the stats board there says OWNER // and a name. Your own name is above your health."""
    letters = lambda t: re.sub(r"[^A-Z0-9]", "", t.upper())
    board = next((letters(t.split("/")[-1]) for _, _, _, t in boxes if re.match(r"\s*[O0]WNER\s*/", t.upper())), None)
    me = next((letters(t) for x, y, h, t in boxes if 0.06 < x < 0.12 and 0.86 < y < 0.892 and len(letters(t)) >= 4), None)
    return {"board": board, "me": me} if board or me else None


def read_crafted(boxes):
    """The messages on the left that say someone crafted a Flawless droid: who, and which. The line may come in two pieces."""
    side, out = [b for b in boxes if b[0] < 0.35 and 0.4 < b[1] < 0.66], []
    for x, y, h, t in side:
        if "FLAWLESS" not in t.upper():
            continue
        line = " ".join(b[3] for b in sorted(b for b in side if abs(b[1] - y) < 0.009))
        m = re.search(r"^(.*?)\s*crafted\s*a\s*flawless\s*(.+)$", line, re.I)
        name = m and (c.match_name(m[2]) or c.match_name(m[2].strip()[1:]))  # a picture before the name can read as a letter
        if name and "percent" not in c.DROIDS[name]:
            out.append({"who": re.sub(r"[^A-Z0-9]", "", m[1].upper()), "name": name})
    return out


def read_supers(boxes):
    """The number on the board: SUPER REBIRTH RANK: 3, with the workshop's owner above it."""
    letters = lambda t: re.sub(r"[^A-Z0-9]", "", t.upper())
    for x, y, h, t in boxes:
        m = re.search(r"SUPERREBIRTHRANK(\d{1,2})$", letters(t))
        if m:
            owner = next((letters(b[3]).split("WORKSHOPID")[1] for b in boxes if "WORKSHOPID" in letters(b[3])
                          and abs(b[0] - x) < 0.05 and 0 < y - b[1] < 0.06), None)
            return {"rank": int(m[1]), "owner": owner}
    return None


def read_chip_cut(boxes):
    """How much cheaper upgrades are, as a share: from Cheaper Chips in the contract board's Reward Shop
    (4% a level), or from the price on the upgrade screen."""
    flat = [(x, y, re.sub(r"\s", "", t).upper()) for x, y, h, t in boxes]
    shop = next(((x, y) for x, y, t in flat if "CHEAPERCHIPS" in t), None)
    if shop:
        level = next((t for x, y, t in flat if abs(x - shop[0]) < 0.03 and 0.05 < y - shop[1] < 0.12 and re.fullmatch(r"[0-5]/5", t)), None)
        return int(level[0]) * 4 / 100 if level else None
    if any("UPGRADEDROID?" in t for _, _, t in flat) and any("LEGENDARY" in t for _, _, t in flat):
        for x, y, t in flat:
            if 0.4 < x < 0.5 and 0.62 < y < 0.7 and re.fullmatch(r"\d{3,4}", t):
                for full in c.UPGRADE_CHIPS["Legendary"].values():
                    for level in range(6):
                        if int(t) == round(full * (1 - level * 0.04)):
                            return level * 4 / 100
    return None


_COLOURS = ("Red", "Blue", "Green", "Purple", "Yellow", "White", "Orange", "Pink", "Black", "Gold")
EVENTS = [f"{k} Kyber" for k in _COLOURS] + [f"{v} Surge" for v in c.VARIANTS[1:]] + ["Conveyor Luck", "Power Hour"]
_EVENTS = {n.upper().replace(" ", ""): n for n in EVENTS}


def event_name(text):
    """The event's name as we write it. One we don't know yet keeps the letters that were read."""
    letters = re.sub(r"[^A-Z]", "", text.upper())
    if len(letters) < 5:
        return None
    near = difflib.get_close_matches(letters, _EVENTS, 1, 0.85)
    return _EVENTS[near[0]] if near else letters.title()


def read_events(boxes):
    """Top left of the game: the long event with its countdown (23:01:40), its boosts (2.5x), and under
    those a short one (STELLAR SURGE 02:28). Top middle: what everyone is counting towards, as in 5/10."""
    out = {"main": None, "short": None, "boost": None, "goal": None}
    spot = lambda x0, x1, y0, y1: [t.strip() for x, y, h, t in sorted(boxes) if x0 < x < x1 and y0 < y < y1]
    clock = next((m for t in spot(0.055, 0.078, 0.198, 0.215) if (m := re.fullmatch(r"(\d\d):([0-5]\d):([0-5]\d)", t))), None)
    if clock:
        name = next((n for t in spot(0.04, 0.085, 0.165, 0.195) if (n := event_name(t))), None)
        out["main"] = {"name": name, "left": int(clock[1]) * 3600 + int(clock[2]) * 60 + int(clock[3])}
        boosts = [float(b) for t in spot(0.035, 0.13, 0.25, 0.272) for b in re.findall(r"(\d(?:\.\d)?)[xX]", t)]
        if len(boosts) >= 2 and len(set(boosts)) == 1:
            out["boost"] = boosts[0]
        if any("DROIDSCRAFTED" in re.sub(r"[^A-Z]", "", t.upper()) for t in spot(0.33, 0.37, 0.068, 0.092)):
            goal = next((m for t in spot(0.33, 0.352, 0.12, 0.136) if (m := re.fullmatch(r"(\d{1,3})/(\d{1,3})", t))), None)
            if goal and int(goal[1]) <= int(goal[2]):
                out["goal"] = [int(goal[1]), int(goal[2])]
    line = " ".join(spot(0.005, 0.03, 0.283, 0.3) + spot(0.14, 0.2, 0.283, 0.3))
    m = re.fullmatch(r"(\D{5,}?)\W*(\d\d):([0-5]\d)", line)
    if m and event_name(m[1]):
        out["short"] = {"name": event_name(m[1]), "left": int(m[2]) * 60 + int(m[3])}
    return out if out["main"] or out["short"] else None


NOVA_ITEMS = ("Credits", "Scrap Value", "Upgrade Chip Scrap", "Upgrade Chip Station", "Upgrade Chip Capacity", "Pickaxe Mastery",
              "Crafting Speed", "Lounge Slot", "Blueprint Scrap", "Blueprint Storage", "Fusion Tank", "Fusion Speed", "Fusion Classes",
              "Max Health", "Damage", "Flawless Charm", "Movement Speed", "Jawa Bartering", "Super Crates", "Double Daily Quests",
              "Daily Crystals", "Rebirth Droid Alert", "Droidex Notifications", "Echo Strike Rate", "Echo Strike Amount",
              "Echo Strike Cap", "Echo Strike Charge", "Crit Complete")
_NOVA = {n.upper().replace(" ", ""): n for n in NOVA_ITEMS}


def read_nova(boxes):
    """The Nova Shop: crystals to spend, and each upgrade in the two columns with its level and price."""
    squeeze = lambda t: t.upper().replace(" ", "")
    if not any(squeeze(t) == "NOVASHOP" and x < 0.2 and y < 0.15 for x, y, h, t in boxes):
        return None
    out = {"crystals": None, "items": {}}
    for x, y, h, t in boxes:
        if x > 0.8 and y < 0.12 and re.fullmatch(r"\d[\d.,]*K?", t.strip()):
            out["crystals"] = c.parse_number(t)
        name = _NOVA.get(squeeze(t))
        if not name or not 0.25 < x < 0.6 or not 0.3 < y < 0.8:
            continue
        level = price = None
        for x2, y2, _, t2 in boxes:
            if abs(x2 - x) < 0.03 and 0.01 < y2 - y < 0.045:
                m = re.fullmatch(r"LEVEL(\d+)|(\d+/\d+)", squeeze(t2))
                level = level or (m and (f"Level {m[1]}" if m[1] else m[2]))
            if 0.1 < x2 - x < 0.18 and 0.01 < y2 - y < 0.06:
                price = c.parse_number(t2) or price
        if level:
            out["items"][name] = {"level": level, "price": price}
    return out


def read_beside(boxes):
    """Numbers over heads (112.90K/s) that stay visible left and right of an open panel."""
    out = []
    for x, y, h, t in boxes:
        m = re.fullmatch(r"(\d+\.\d\d[KM])/S", t.upper().replace(" ", ""))
        if m and y < 0.7 and (x < 0.18 or x > 0.75):
            out.append(c.parse_number(m[1]))
    return out


def read_chips(boxes):
    """The sign on the upgrade chip station: 30/m. A crafting boost reads +8.40/s, so no plus and no decimals."""
    for x, y, h, t in boxes:
        m = re.fullmatch(r"(\d{1,2})/M", t.upper().replace(" ", ""))
        if m and y < 0.72 and int(m[1]) in c.CHIP_SIGNS:
            return int(m[1])
    return None


def read_hud(boxes):
    out = {}
    for x, y, h, t in boxes:
        if x < 0.16 and 0.74 < y < 0.80 and h > 0.03:
            v = c.parse_number(t)
            if v is None:  # 28:69T, 1.10T. or run together with the chips beside it: 38.93T4.43K
                m = re.match(r"(\d{1,3})[.:,](\d[\dO])([KMBT]|Q[AI])(?=\d|\W*$)", t.replace(" ", "").upper())
                v = m and c.parse_number(f"{m[1]}.{m[2].replace('O', '0')}{m[3]}")
            if v is not None:
                out["credits"] = v
        if x < 0.10 and 0.78 < y < 0.85:
            m = re.fullmatch(r"(\d+)[.:,](\d+)[xX×]\W*", t.replace(" ", ""))
            if m:
                out["multiplier"] = float(f"{m[1]}.{m[2]}")
            elif re.fullmatch(r"\d{1,3}[xX×]", t.strip()):
                out["multiplier"] = float(t.strip()[:-1])
    # Upper row of counters: upgrade chips, then Nova Crystals.
    top = sorted((x, t.strip()) for x, y, h, t in boxes if 0.18 < x < 0.34 and 0.75 < y < 0.79)
    if len(top) == 2 and top[1][0] > 0.24 and re.fullmatch(r"[1-9]\d{0,3}", top[1][1]):
        out["crystals"] = int(top[1][1])
        if re.fullmatch(r"\d{1,3}|\d{1,3}\.\d{2}K", top[0][1]):
            out["chip_count"] = c.parse_number(top[0][1])
    elif len(top) == 1 and top[0][0] < 0.24 and re.fullmatch(r"\d{1,3}\.\d{2}K", top[0][1]):  # you never have thousands of crystals
        out["chip_count"] = c.parse_number(top[0][1])
    # Right after a rebirth, in the middle: BASE LEVEL 17 UNLOCKED. That level is your rank.
    level = next((m for x, y, h, t in boxes if 0.35 < x < 0.45 and 0.65 < y < 0.76 and (
        m := re.fullmatch(r"BASELEVEL([\dO]{1,2})UNLOCKED", re.sub(r"[^A-Z0-9]", "", t.upper())))), None)
    if level:
        out["unlocked"] = int(level[1].replace("O", "0"))
    # The two companions are named along the bottom, left of the middle.
    names = [(x, c.match_name(t)) for x, y, h, t in boxes if 0.2 < x < 0.45 and 0.89 < y < 0.93]
    out["companions"] = [n for _, n in sorted((x, n) for x, n in names if n)]
    # The counters slide right as credits get longer, so go by order: rebirths come first in the
    # lower row. Its icon is often read as a letter; without it, only trust a number that has another
    # counter after it. "S1625" has run into its neighbour and is skipped.
    row = sorted((x, t.strip()) for x, y, h, t in boxes if 0.16 < x < 0.33 and 0.795 < y < 0.835)
    if row:
        icon = re.fullmatch(r"[CSG$@]\s*([0O]|[1-9]\d?)(\s+\d+)?", row[0][1])
        bare = re.fullmatch(r"[1-9]\d?", row[0][1]) and any(re.fullmatch(r"\d{1,3}", t) for _, t in row[1:])
        if icon:
            out["rebirths"] = int(icon[1].replace("O", "0"))
        elif bare:  # may be the next counter, when the rebirths themselves were not readable
            out["rebirths_maybe"] = int(row[0][1])
    return out


BUTTONS = ("WORK", "COMPANION", "SWAP", "FUSION", "LOUNGE", "CUSTOMIZE", "SELL", "RETURN")


def button_at(boxes, x, y):
    """The button of an open droid panel at this spot of the screen, or None. Iconics have theirs a little lower."""
    if not 0.53 < x < 0.72:  # the mouse starts in the middle, at 0.5
        return None
    rows = [(abs(b[1] + 0.012 - y), b[3].upper().strip()) for b in boxes if 0.52 < b[0] < 0.61 and b[3].upper().strip() in BUTTONS]
    near = min(rows, default=(1, None))
    return near[1] if near[0] < 0.04 else None


def read_panel(boxes):
    """The panel shown when you interact with one of your droids."""
    words = {c.key(t) for _, _, _, t in boxes}
    buttons = sum(any(c.key(b) in w for w in words) for b in ("SELL", "CUSTOMIZE", "COMPANIONS", "LOUNGE"))
    if buttons < 2:
        return None
    left = [b for b in boxes if 0.2 < b[0] < 0.47 and 0.1 < b[1] < 0.68]
    rate = kind = variant = rarity = bonus = hive = None
    matched = False
    tier_y = None
    for x, y, h, t in left:
        r = c.parse_rate(t)
        if r is not None:
            rate = r
        kind = kind or c.match_type(t)
        m = re.search(r"(\d+)\s*/\s*(\d+)\D{0,2}\+([\d.]+(?:Q[AI]|[KMBT])?)", t.upper().replace(" ", ""))
        if m:
            hive, bonus = [int(m[1]), int(m[2])], c.parse_number(m[3])
        matched = matched or bool(re.fullmatch(r"\+\d+%", t.strip()) and y > 0.55)
        v, ra = c.match_tier(t)
        if v or ra:
            variant, rarity = variant or v, rarity or ra
            tier_y = y if tier_y is None else min(tier_y, y)
    if tier_y is None:  # something covered that line; the income tells the version, if the name can be read
        tier_y = 0.38
        if not any((n := c.match_name(b[3])) and tier_y - 0.2 < b[1] < tier_y and c.variant_from_income(n, rate if isinstance(rate, float) else None) for b in left):
            return None
    names = [(h, c.match_name(t)) for x, y, h, t in left if tier_y - 0.2 < y < tier_y and c.match_name(t)]
    if names:
        name = max(names)[1]
    else:
        letters = next((t for x, y, h, t in left if 0.05 < tier_y - y < 0.1 and x < 0.26), "")
        name = None if isinstance(rate, tuple) else c.by_facts(rate, variant, rarity, kind, letters)
        if not name:
            return None
    droid = c.DROIDS[name]
    # A protocol droid in its station shows what it does there; otherwise it says Inactive.
    station = next((c.key(t) for _, _, _, t in left if c.key(t).startswith("PROTOCOLBONUS")), "")
    boost = re.search(r"X(\d+(?:\.\d+)?)CREDITS", raw) if (raw := next(
        (t.upper().replace(" ", "") for _, _, _, t in left if c.key(t).startswith("PROTOCOLBONUS")), "")) else None
    craft = re.search(r"\+(\d+(?:\.\d+)?)/S", raw)
    percent = rate[1] if isinstance(rate, tuple) else None
    income = None if isinstance(rate, tuple) else rate
    by_income = c.variant_from_income(name, income)
    return {
        "name": name,
        "variant": variant or by_income or "Default",
        "type": kind or droid["type"],
        "income": income,
        "percent": percent,
        "boost": float(boost[1]) if boost else None,  # what a protocol droid multiplies its section by
        "craft": float(craft[1]) if craft else None,  # or adds to a crafting station
        "bonus": bonus,
        "hive": hive,
        # The Hive Mind and +10% section bonuses only show on a droid that is in a work slot.
        "working": bool(bonus or matched or (station and "INACTIVE" not in station)),
        # Name, variant and income all agreeing means one look is enough.
        "sure": bool(by_income and variant in (None, by_income)),
        # With a companion place still free, a normal droid offers COMPANION and a companion offers SWAP.
        # COMPANION 2/2 is on one of your two companions (61 of 85 panels on record, the rest mid-swap).
        "companion": (_slots(boxes, "SWAP") or [2, 2])[0] == 1 or _slots(boxes, "COMPANION") == [2, 2],
        "company": (_slots(boxes, "SWAP") or _slots(boxes, "COMPANION") or [None])[0],  # how many you have with you
        # With both places taken, SWAP trades this droid for one of the two.
        "free": "COMPANION" in words and "SWAP" not in words and _slots(boxes, "COMPANION") != [2, 2],  # a place is free
        "swap": "SWAP" in words and (_slots(boxes, "SWAP") or [2, 2])[0] != 1,
        "work": _slots(boxes, "WORK"),
        "lounge": _slots(boxes, "LOUNGE"),
    }


def _slots(boxes, label):
    """'WORK 4/4' -> [4, 4], whether read as one box or two."""
    for x, y, h, t in boxes:
        if x < 0.5 or not c.key(t).startswith(label):
            continue
        near = [t] + [b[3] for b in boxes if abs(b[1] - y) < 0.02 and 0 < b[0] - x < 0.15]
        for n in near:
            m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", n)
            if m and int(m[1]) <= int(m[2]):
                return [int(m[1]), int(m[2])]
    return None


def read_rebirth(boxes):
    rank = need_y = None
    for x, y, h, t in boxes:
        m = re.search(r"RANK\s*(\d{1,2})", t.upper())
        if m and y < 0.15:
            rank = int(m[1])
        if c.key(t) == "NEED":
            need_y = y
    if not rank or need_y is None:
        return None
    names = [c.match_name(t) for x, y, h, t in boxes if need_y < y < need_y + 0.25 and 0.3 < x < 0.7]
    return {"rank": rank, "names": [n for n in names if n]}


def read_offers(boxes):
    """Droids for sale: a card with name and variant, with income and price floating above it."""
    offers = []
    for x, y, h, t in boxes:
        name = c.match_name(t)
        if not name or y > 0.72 or "percent" in c.DROIDS[name]:
            continue
        tier = [c.match_tier(b[3]) for b in boxes if 0 < b[1] - y < 3 * h and abs(b[0] - x) < 0.03]
        seen_variant = next((v for v, _ in tier if v), None)
        above = [b for b in boxes if 0 < y - b[1] < 0.45 and -0.03 < b[0] - x < 0.12]
        rates = [(b[1], c.parse_rate(b[3])) for b in above]
        rates = [(ry, r) for ry, r in rates if isinstance(r, float)]
        if not rates:
            continue
        ry, income = max(rates)
        variant = c.variant_from_income(name, income)
        # The income must fit this droid, otherwise it belongs to another card.
        if not variant or (seen_variant and seen_variant != variant):
            continue
        prices = [(b[1], c.parse_number(b[3])) for b in above if ry < b[1] < ry + 0.1]
        price = min(((py, p) for py, p in prices if p), default=(0, None))[1]
        cost = c.DROIDS[name].get("cost")
        if price and cost and price < cost * 0.9:  # nothing sells below its Default price: a K or M was lost
            price = next((price * k for k in (1e3, 1e6, 1e9) if cost * 0.9 <= price * k <= cost * 100), None)
        offers.append({"name": name, "variant": variant, "income": income, "price": price})
    return offers


def read_passing(boxes):
    """Names of droids passing by, for the arrival alert. Looser than an offer: income, price and version are
    often unreadable while a card is far off or moving, so the version may be None. Droids being built look
    alike but are not for sale, and the rebirth screen lists names too."""
    words = [(x, y, re.sub(r"[^A-Z]", "", t.upper())) for x, y, h, t in boxes]
    if any(w in t for _, _, t in words for w in ("UPGRADEDROID", "SELECTDROID", "FUSION", "WILLRESET")) or any(t == "NEED" for _, _, t in words):
        return []
    timers = [(x, y) for x, y, h, t in boxes if re.fullmatch(r"-?\s*\d+(\.\d)?\s*[sS]", t.strip())]  # "93.6s" left to build
    carrying = any("TOSSBLUEPRINT" in t for _, _, t in words)
    out = []
    for x, y, h, t in boxes:
        name = c.match_name(t)
        if not name or not 0.12 < y < 0.72 or "percent" in c.DROIDS[name]:
            continue
        if carrying and 0.34 < x < 0.42 and 0.39 < y < 0.48:  # the blueprint in your hands: already bought
            continue
        variant = next((v for v, _ in (c.match_tier(b[3]) for b in boxes if 0 < b[1] - y < 3 * h and abs(b[0] - x) < 0.03) if v), None)
        making = any(abs(bx - x) < 0.16 and abs(by - y) < 0.25 and re.search("BUILDING|SPE+DUP|DROIDCOMPLETE|DROIDPROD", w) for bx, by, w in words)
        # The rebirth screen has the version above the name; on the conveyor it is below. One such name: it's a list.
        if not variant and any(c.match_tier(b[3])[0] for b in boxes if 0 < y - b[1] < 0.045 and abs(b[0] - x) < 0.015):
            return []
        if not making and not any(abs(bx - x) < 0.12 and abs(by - y) < 0.2 for bx, by in timers):
            out.append({"name": name, "variant": variant})
    return out


def read_labels(boxes):
    """Income floating above working droids' heads, with its Hive Mind bonus underneath.

    Iconic droids have no bonus; those come out with bonus None.
    """
    rates = []
    for x, y, h, t in boxes:
        if y < 0.72 and "CRAFT" not in t.upper():  # "1.6/s Craft Speed" is a sign, not a droid
            plus = "+" in t
            r = c.parse_label(t.split("+")[-1] if plus else t)
            if isinstance(r, float) and r > 0:
                rates.append((x, y, plus, r))
    labels, taken = [], set()
    for i, (x, y, plus, income) in enumerate(rates):
        if plus:
            continue
        under = sorted((not p, by - y, j) for j, (bx, by, p, r) in enumerate(rates)
                       if j != i and j not in taken and 0 < by - y < 0.08 and abs(bx - x) < 0.04 and (p or r > income))  # with a low Hive Mind the bonus is less than the income
        if under:
            taken.update((i, under[0][2]))
            # Without a plus in front, it may be the number of another droid that stands lower in the picture.
            labels.append({"income": income, "bonus": rates[under[0][2]][3], **({} if rates[under[0][2]][2] else {"loose": True})})
    # The credits a droid at work has piled up float just below its number; one in the lounge has none.
    heads = [(i, r) for i, r in enumerate(rates) if not r[2] and i not in taken]
    piled = set()
    for bx, by, h, t in boxes:
        if re.fullmatch(r"[\d.,]+\s*[MBT]", t.strip()):
            near = [(abs(bx - x + 0.05) + abs(by - y - 0.06), i) for i, (x, y, _, _) in heads if -0.12 < bx - x < 0.06 and 0.025 < by - y < 0.095]
            card = any(c.match_name(b[3]) and abs(b[0] - bx) < 0.1 and -0.03 < b[1] - by < 0.3 for b in boxes)  # that is a price
            if near and not card:
                piled.add(min(near)[1])
    labels += [{"income": r, "bonus": None, **({"pile": True} if i in piled else {})} for i, (x, y, p, r) in heads]
    return labels


def read_missions(boxes):
    """Droids away on a mission: name, variant and a countdown stacked under each other."""
    found = []
    for x, y, h, t in boxes:
        name = c.match_name(t)
        if not name or y > 0.72:
            continue
        under = [b for b in boxes if 0 < b[1] - y < 0.08 and abs(b[0] - x) < 0.02]
        variant = next((v for v in (c.match_tier(b[3])[0] for b in under) if v), None)
        if variant and any(re.fullmatch(r"\d\d:\d\d:\d\d", b[3].strip()) for b in under):
            found.append({"name": name, "variant": variant})
    return found

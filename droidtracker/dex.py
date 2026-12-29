"""The game's Droidex as pictures: which places on a page are collected, and which droid stands in which place.

A collected droid is shown in colour, a missing one as a grey shape, and a fusion droid you never made as the
fusion symbol. No names are shown. The order is: rarity, then worker, astromech, battle, protocol (checked on
three rarities, where the fusion symbols fall exactly where our fusion droids are). The order inside such a
group is unknown, so names are worked out from the droids you are known to have had.
"""
import numpy as np

from . import catalog as c

COLOURS = ("White", "Green", "Blue", "Purple", "Yellow", "Red")
PAGES = 6
_X, _Y = (332, 466, 600, 735, 870), (91, 247, 403, 559)  # corners of the places, on the area below made 1000 wide
_SYMBOL = np.array([[0, 0, 0, 4, 10, 2, 0, 0, 0], [0, 1, 5, 1, 4, 1, 5, 0, 0], [0, 4, 0, 2, 6, 2, 1, 4, 0], [0, 4, 0, 9, 10, 8, 0, 4, 0],
                    [0, 2, 1, 8, 10, 7, 1, 2, 0], [4, 10, 4, 1, 3, 0, 5, 10, 3], [3, 7, 2, 1, 0, 2, 3, 7, 2], [0] * 9]) / 10
FUSION = {"ION PROBE", "QUAD SENTRY", "LFT-3R", "WHL-EX", "ZRO-TEC", "BTL-R", "STRD-3", "BI-BIT", "OPT-AR", "ARM-CORE", "N-UL", "SCRP-R",
          "RO-TOR", "FUS-3", "HV-EE", "QIK-BIT", "TOR-Q", "ORB-XL", "LUG-G", "LOW-MO", "RIV-3T", "SKM-MR", "MO-TRO", "AXI-POD",
          "SRV-O", "X-ONK", "AX-L", "KL-NK", "TDA"}  # of the last two, one is


def area(image):
    w, h = image.size
    part = image.convert("RGB").crop((int(.02 * w), int(.15 * h), int(.5 * w), int(.8 * h)))
    return np.array(part.resize((1000, round(1000 * .65 * h / (.48 * w))))).astype(int)


def read_places(image):
    """C collected, F fusion symbol, S grey shape, - no place there; 20 to a page. And the open Kyber colour."""
    a, out = area(image), ""
    if a.shape[0] < 720:
        return None, None
    for k in range(20):
        x, y = _X[k % 5], _Y[k // 5]
        q = a[y + 30:y + 100, x + 12:x + 107]
        light = q.max(2)
        if (light > 95).mean() > .08 or (light - q.min(2) > 25).mean() > .08:
            out += "C"
            continue
        grey = (a[y + 30:y + 110, x + 15:x + 105].mean(2) > 40).reshape(8, 10, 9, 10).mean((1, 3))
        out += "-" if grey.mean() < .02 else "F" if np.abs(grey - _SYMBOL).mean() < .1 else "S"
    marks = []
    for x in (656, 708, 761, 813, 865, 917):  # a yellow arrow points at the open colour
        q = a[8:26, x - 8:x + 8]
        marks.append(int(((q[..., 0] > 200) & (q[..., 1] > 180) & (q[..., 2] < 90)).sum()))
    best = max(range(6), key=marks.__getitem__)
    return out, COLOURS[best] if marks[best] > 60 and sorted(marks)[-2] < 20 else None


def colourful(image):
    """By place, how much of the droid is bright or coloured: above 0.08 counts as collected, a grey shape has next to nothing."""
    a, out = area(image), []
    for k in range(20):
        x, y = _X[k % 5], _Y[k // 5]
        q = a[y + 30:y + 100, x + 12:x + 107]
        light = q.max(2)
        out.append(round(float(max((light > 95).mean(), (light - q.min(2) > 25).mean())), 3))
    return out


def settled(version, read, count, soft):
    """The pages of one version, corrected with the game's own count: if droids are short, the grey places that
    clearly have the most colour were collected after all; if none is short, pages not opened hold none."""
    short = count - sum(s.count("C") for s in read.values()) if count is not None else None
    if short == 0:
        return {**{str(p): "S" * places_on(version, p) for p in range(1, PAGES + 1)}, **read}
    if not short or short < 0 or len(read) < PAGES:
        return read
    grey = sorted(((soft[p][i], p, i) for p, s in read.items() if p in soft for i, x in enumerate(s) if x == "S"), reverse=True)
    if len(grey) <= short or grey[short - 1][0] < 0.015 or grey[short - 1][0] < 2 * grey[short][0]:
        return read
    out = {p: list(s) for p, s in read.items()}
    for _, p, i in grey[:short]:
        out[p][i] = "C"
    return {p: "".join(s) for p, s in out.items()}


def places_on(version, page):
    size = c.DEX_SIZE[version.split("/")[0]]
    return max(0, min(20, size - 20 * (page - 1)))


def _groups():
    out, at = [], 0
    for rarity in ("Common", "Rare", "Epic", "Legendary", "Mythic"):
        for kind in ("worker", "astromech", "battle", "protocol"):
            names = [n for n, d in c.DROIDS.items() if d["rarity"] == rarity and d["type"] == kind]
            if names:
                out.append((at, names))
                at += len(names)
    iconic = [n for n, d in c.DROIDS.items() if d["rarity"] == "Iconic"]
    # the game has some Iconics we never met
    return out + [(at, iconic + [None] * (c.DEX_SIZE["Default"] - at - len(iconic)))]


def _fits(can):
    """Which places each droid can really have, when all of them must get one."""
    n = len(can)

    def match(fixed=None):
        owner = [None] * n
        if fixed:
            owner[fixed[1]] = fixed[0]

        def put(d, seen):
            for p in can[d]:
                if p in seen or fixed and p == fixed[1]:
                    continue
                seen.add(p)
                if owner[p] is None or put(owner[p], seen):
                    owner[p] = d
                    return True
            return False
        return all(put(d, set()) for d in range(n) if not fixed or d != fixed[0])
    return [{p for p in can[d] if match((d, p))} for d in range(n)] if match() else None


def verdicts(pages, had):
    """By version and droid: True collected, False missing. Droids it can't tell are left out."""
    row = {}
    had = {v: set(names) for v, names in had.items()}
    for version, read in pages.items():
        row[version] = "".join(read.get(str(p), "?" * places_on(version, p)) for p in range(1, PAGES + 1))
    kyber = [r for v, r in row.items() if v.startswith("Kyber/")]
    rows = {v: r for v, r in row.items() if "/" not in v}
    if kyber:  # had in any colour; missing only if missing in all of them
        rows["Kyber"] = "".join("C" if "C" in s else "?" if len(kyber) < len(COLOURS) or "?" in s else s[0] for s in zip(*kyber))
    everything, symbols = rows, list(row.values())
    out = {v: {} for v in rows}
    for start, names in _groups():
        iconic, end = start >= 101, start + len(names)
        rows = {}
        for v, r in everything.items():  # you had more of these than the page showed: you got one since it was read
            old = r[start:end].count("C") < len(had.get(v, set()) & set(names))
            rows[v] = r[:start] + "".join("C" if x == "C" else "?" for x in r[start:end]) + r[end:] if old else r
        can = []
        for n in names:
            can.append({i for i in range(len(names)) if not n or not (
                any(n in had.get(v, ()) and r[start + i] in "FS" for v, r in rows.items() if start + i < len(r))
                or not iconic and n not in FUSION and any(start + i < len(r) and r[start + i] == "F" for r in symbols))})
        can = _fits(can)
        if not can:
            continue  # something was misread or remembered wrongly: say nothing about this group
        for n, spots in zip(names, can):
            for v, r in rows.items():
                if n and start < len(r):
                    states = {r[start + i] for i in spots}
                    if states == {"C"}:
                        out[v][n] = True
                    elif states <= {"F", "S"}:
                        out[v][n] = False
    return out

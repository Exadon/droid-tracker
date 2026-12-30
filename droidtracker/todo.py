"""What the bell lists: the few things worth changing in the game soon, picked from everything the app knows."""
from . import catalog as c

BIG = 0.1  # a swap that adds this share of your income should not wait
SMALL = 0.01  # one that adds less than this can
NEAR = 1800  # a rebirth whose credits are this many seconds away is worth getting ready for


def _ref(d):
    return {"name": d["name"], "variant": d["variant"], "type": c.DROIDS[d["name"]]["type"]}


def todo(s):
    """Rows for the bell, the most pressing first. Each has a key that stays the same while the advice does.
    In a title, {0} and {1} stand for the row's droids."""
    if s["scanning"]:
        return []
    out = []

    def add(level, key, title, why, tab, droids=(), at=None):
        out.append({"level": level, "key": key, "title": title, "why": why, "tab": tab.split()[0], "to": tab.split()[-1], "droids": [_ref(d) for d in droids], "at": at})

    if s["check"]["state"] == "changed":
        look = s["check"].get("look") or []
        names = ", ".join(f"{d['name']} {d['variant']}".replace(" Default", "") for d in look)
        add("now", "check", "Let the app see your base again", "Your income no longer matches the droids on your list, so other advice may be off. "
            + (f"Open the panel of {'each of these' if len(look) > 1 else 'this one'}: {names}." if look else "Record a walk."), "now check")

    plan, best = (s["rebirth_plan"] or [None])[0], s["super"]["best"]
    if s["super"]["ready"] and best is not None and best <= s["rebirths"]:
        add("now", f"super {s['rebirths']}", "Super rebirth now", "Playing on earns fewer Nova Crystals an hour than starting over."
            + (f" Going on to rebirth {s['super']['best_quick']} only pays if you buy its droids in a high enough version." if (s["super"].get("best_quick") or 0) > best else ""), "ranks super")
    elif plan:
        rate, short = (s["pay"] or {}).get("rate"), None if s["credits"] is None else plan["credits"] - s["credits"]
        left = None if short is None else 0 if short <= 0 else short / rate if rate else None
        missing = [n for n in plan["need"] if not n["have"]]
        if not missing and left == 0:
            add("now", f"rebirth {plan['rank']}", f"Rebirth {plan['rank']} is ready", "You have the droids and the credits.", "now reb")
        if left is not None and left <= NEAR:
            level = "now" if left == 0 else "soon"
            wait = "You already have the credits." if left == 0 else f"You will have the credits in about {max(1, round(left / 60))} min."
            for n in missing:
                key = f"need {plan['rank']} {n['name']} "
                if n["maybe"]:
                    add(level, key + "check", "Check that you still have {0}", f"Rebirth {plan['rank']} needs it. {wait} Open its panel to confirm.", "now reb", [n["maybe"]], n["maybe"]["at"])
                elif n["own"]:
                    add(level, key + "upgrade", f"Upgrade {{0}} to {n['variant']}", f"Rebirth {plan['rank']} needs it. {wait}", "now reb", [n["own"]], n["own"]["at"])
                else:
                    add(level, key + "get", "Get {0}", f"Rebirth {plan['rank']} needs it. {wait}", "get shop", [n])

    for m in s["suggestions"]:
        big = m["gain"] >= SMALL * s["total"]
        if m["action"] == "move" and not m["replaces"]:
            add("now", f"empty {m['section']} {m['name']} {m['variant']}", f"Put {{0}} in an empty {m['section']} slot", m["note"] or "An empty slot earns nothing.", "map", [m], m["find"])
        elif m["action"] == "move" and big:
            add("now" if m["gain"] >= BIG * s["total"] else "soon", f"swap {m['section']} {m['name']} {m['variant']} {m['replaces']['name']} {m['replaces']['variant']}", "Put {0} to work in place of {1}",
                f"Adds about {m['gain'] / s['total']:.0%} to your income.", "map", [m, m["replaces"]], m["find"])
        elif m["action"] == "fill":
            add("soon", f"fill {m['section']} {m['count']}", f"{m['count']} empty {m['section']} slot{'s' if m['count'] > 1 else ''}", "You have no resting droid for it, so buy one.", "now sugg")

    protocol = next(x for x in s["sections"] if x["type"] == "protocol")
    if protocol["working"] < protocol["slots"]:
        d = next((d for d in s["resting"]["droids"] + s["resting"]["companions"] if d["type"] == "protocol" and d["do"] == "work"), None)
        if d:
            add("now", f"protocol {d['name']} {d['variant']}", "Put {0} in an empty protocol slot", "Protocol droids boost a whole section.", "map", [d])

    sell = [d for d in s["resting"]["droids"] if d["do"] == "sell"]
    if s["lounge"] and s["lounge"][0] >= s["lounge"][1] and sell:
        n = len(sell)
        add("soon", "lounge", "Your lounge is full", f"{n} droid{'s' if n > 1 else ''} in it can be sold. See Droids you can sell.", "now sellcard")
    buy = (s["nova"] or {}).get("buy")
    if buy:
        add("soon", "nova " + ", ".join(b["name"] for b in buy), "Spend your Nova Crystals", "You can afford " + " and ".join(b["name"] for b in buy) + ".", "nova nova")
    return sorted(out, key=lambda r: r["level"] != "now")

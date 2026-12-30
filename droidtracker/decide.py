"""The answer to "Scan and decide": what to do with the droid, blueprint or conveyor card you are looking at."""
from . import catalog as c
from .tracker import SAVE_AHEAD

SOON = 2 * 3600  # seconds in which a droid must earn back its price to be called worth buying
MOST = 4  # cards in one answer


def _call(d):
    return f"{d['name']} {d['variant']}".replace(" Default", "")


def _time(s):
    return f"{max(1, round(s / 60))} min" if s < 5400 else f"{s / 3600:.1f} h" if s < 172800 else f"{s / 86400:.0f} days"


def _card(d, do, title, why, **more):
    kind = c.DROIDS[d["name"]]["type"]
    return {"name": d["name"], "variant": d["variant"], "type": kind, "do": do, "title": title, "why": " ".join(x for x in why if x), **more}


def _needed(t, name, variant):
    """The first coming rebirth this droid would help with that yours don't cover yet, as (rank, version it asks for, yours)."""
    tier = c.VARIANTS.index
    for r in t.shopping()["rows"]:
        if r["name"] not in c.serves(name) or r["done"]:
            continue
        own = r["own"]
        for s in r["steps"]:
            if own and tier(own["variant"]) >= tier(s["variant"]):
                continue  # yours counts already
            if own and variant and tier(variant) <= tier(own["variant"]):
                break  # no better than yours
            return s["rank"], s["variant"], own
    return None


HIVE = "By itself it earns less. The gain is from one more Hive Mind level, which the app expects but can't be sure of."


def _by_hive(t, m, value):
    """Does this swap only pay because of the Hive Mind? value: what the new droid would earn by itself."""
    old = m["replaces"] and next((d for d in t.droids if d["status"] == "working" and (d["name"], d["variant"]) == (m["replaces"]["name"], m["replaces"]["variant"])), None)
    return bool(old) and value <= t.effect(old)


def _yours(t, p, moves):
    """A droid of yours, by its open panel."""
    same = t._same_as(p)
    d = next((d for d in same if (d["status"] == "working") == bool(p["working"])), same[0] if same else None)
    if not d:
        return _card(p, "check", "Not on your list yet", ["Close its panel, open it again, then scan once more."])
    if d["status"] == "mission":
        return _card(d, "keep", "Leave it", ["It is away on a mission."])
    if d["status"] == "chips":
        m = next((m for m in moves if m["action"] == "chips"), None)
        if m:
            return _card(d, "work", "Swap it out", [f"{_call(m)} would make {m['chips']} more chips a minute here."])
        return _card(d, "keep", "Leave it in the chip station", ["You have no resting droid that makes more chips."])
    keep = t.saves().get(d["id"], {}).get("why", "")
    if d["status"] == "working":
        m = next((m for m in moves if m["action"] == "move" and m["replaces"] and (m["replaces"]["name"], m["replaces"]["variant"]) == (d["name"], d["variant"])), None)
        if m:
            new = next((x for x in t.droids if x["status"] != "working" and (x["name"], x["variant"]) == (m["name"], m["variant"])), None)
            return _card(d, "work", "Swap it out", [f"Put your {_call(m)} here instead.", new and _by_hive(t, m, t.effect(new)) and HIVE, keep and f"But don't sell this one: {keep}"], gain=m["gain"])
        if d["type"] == "protocol":
            return _card(d, "keep", "Leave it at work", ["Protocol droids boost a whole section."])
        crew = sorted((x for x in t.droids if x["status"] == "working" and x["type"] == d["type"]), key=t.effect, reverse=True)
        return _card(d, "keep", "Leave it at work", [f"Nothing you have resting would earn more in its place. It is number {crew.index(d) + 1} of your {len(crew)} {d['type']} droids at work.", keep],
                     value=t.real(t.effect(d)))
    rest = t.lounge_advice(moves)
    row = next((r for r in rest["companions"] + rest["droids"] if r["id"] == d["id"]), None)
    if not row or not row["do"]:
        return _card(d, "check", "Check first", ["Your lounge can't hold all the droids on the list. Rescan the lounge on the My droids tab, then scan this one again."])
    title = {"work": "Put it to work", "keep": "Keep it", "check": "Check first", "sell": "You can sell it"}[row["do"]]
    up = next((r for r in t.upgrades(moves)["rows"] if r["id"] == d["id"]), None)
    more = f"{'But keep' if row['do'] == 'sell' else 'You could also keep'} it if you want to upgrade it: as {up['to']} it would beat your weakest {d['type']} droid at work, for {up['chips']:,} chips." if up and row["do"] != "work" else ""
    m = next((m for m in moves if m["action"] == "move" and (m["name"], m["variant"]) == (d["name"], d["variant"])), None)
    return _card(d, row["do"], title, [row["why"], m and row["do"] == "work" and _by_hive(t, m, t.effect(d)) and HIVE, more], gain=m["gain"] if m and row["do"] == "work" else None)


def _new(t, o, moves, plan=False):
    """A droid on the conveyor, or a blueprint in your hands (plan), which is paid for already."""
    get, skip = ("Build it", "No need to build it") if plan else ("Buy it", "Skip it")
    price = o.get("price")
    need = _needed(t, o["name"], o["variant"])
    m = next((m for m in moves if m["action"] == "buy" and (m["name"], m["variant"]) == (o["name"], o["variant"])), None)
    poor = price and t.credits is not None and price > t.credits
    why, do = [], None
    if need:
        rank, asks, own = need
        has = bool(o["variant"]) and c.VARIANTS.index(o["variant"]) >= c.VARIANTS.index(asks)
        why.append(f"Rebirth {rank} needs {o['name']}{'' if asks == 'Default' else ' ' + asks}" + (", and this counts." if has else ", and this one would have to be upgraded first." if o["variant"] else ".")
                   + (f" You only have {_call(own)}." if own else " You have none."))
        sure = has or not own or o["variant"]  # with one at hand and the version unread, this may be no better
        do = "buy" if sure and rank <= t.rebirths + SAVE_AHEAD else None
    hive = m and _by_hive(t, m, t.with_iconics(t.worth(o["pays"], m["section"], o["variant"]), m["section"]))
    if hive:
        why.append(f"In place of {_call(m['replaces'])}, your weakest {m['section']} droid at work, it could raise your income. {HIVE}")
    elif m:
        why.append(f"It would earn more than {_call(m['replaces'])}, your weakest {m['section']} droid at work." if m["replaces"] else f"It would fill an empty {m['section']} slot.")
        if m["payback"]:
            why.append(f"It earns its price back in about {_time(m['payback'])}.")
        if not do and not hive and (not m["payback"] or m["payback"] <= SOON):
            do = "buy"
    if not o["variant"]:
        return _card({**o, "variant": "Default"}, do or "check", get if do else "Get closer", why + ["Its version could not be read. Stand closer and scan again."], unread=True)
    if do and t.lounge and t.lounge[0] >= t.lounge[1] and not (m and not m["replaces"]):
        why.append("Your lounge is full, so sell one first.")
    if do and poor:
        return _card(o, "check", "Worth it, but you can't afford it yet", why, price=price, gain=m and m["gain"])
    if do:
        return _card(o, "buy", get, why, price=price, gain=m and m["gain"])
    if m or need:
        return _card(o, "check", "Your choice" if plan or hive or not m else "Only with credits to spare", why, price=price, gain=m and m["gain"])
    kind = c.DROIDS[o["name"]]["type"]
    if kind == "protocol":
        return _card(o, "check", "Your choice", ["Protocol droids boost a whole section, but the app can't tell what this one would add."], price=price)
    if not any(d["type"] == kind and d["status"] == "working" for d in t.droids):
        return _card(o, "check", "Can't tell yet", [f"None of your {kind} droids at work are on the list, so there is nothing to compare it with."], price=price)
    return _card(o, "sell", skip, [f"It would not earn more than your {kind} droids at work, and no rebirth on your list needs it."], price=price)


def _over_heads(t, labels):
    """Droids at work whose number shows over their head, when only one droid on the list fits."""
    out = []
    for l in labels:
        fits = [d for d in t.droids if d["status"] == "working" and not d["percent"] and d["income"] and c.shows_as(d["income"], l["income"])
                and (l["bonus"] is None or d["bonus"] is None or c.shows_as(d["bonus"], l["bonus"]))]
        if fits and len({(d["name"], d["variant"]) for d in fits}) == 1 and fits[0] not in out:
            out.append(fits[0])
    return out


def decide(t, frame):
    """What the picture shows and what to do about it: cards, and a note when there is more to say or nothing to see."""
    with t.lock:
        answer = lambda cards=(), note="", tab=None: {"cards": list(cards)[:MOST], "note": note, "tab": tab}
        away = t.visiting or t.place == "other"
        if frame.get("dex"):
            return answer(note="That is your Droidex. What you have and miss is on its tab.", tab="dex")
        if frame.get("nova"):
            return answer(note="That is the Nova Shop. What to buy is on the Rebirths and shop tab.", tab="plan nova")
        if frame.get("rebirth"):
            return answer(note="That is the rebirth screen. What you have and still need is under Next rebirth.", tab="now reb")
        moves, now, p = t.suggestions(), t.clock(), frame.get("panel")
        if p:
            return answer([_yours(t, p, moves)])
        carry, offers = frame.get("carry"), list(frame.get("offers") or [])
        new = ([(carry, True)] if carry else []) + [(o, False) for o in offers]
        known = {o["name"] for o, _ in new}
        new += [(o, False) for o in frame.get("passing") or [] if o["name"] not in known]
        weigh = [o for o, _ in new if o["variant"] and "percent" not in c.DROIDS[o["name"]] and c.DROIDS[o["name"]]["type"] != "protocol"]
        if weigh:  # as offers, without keeping them on the list; a Kyber droid counts at the least it earns once activated
            pays = lambda o: c.income_of(o["name"], o["variant"]) * (min(c.KYBER_ACTIVE) if o["variant"] == "Kyber" else 1)
            was, t.offers = t.offers, {(o["name"], o["variant"]): {"price": o.get("price"), **o, "income": pays(o), "seen": now} for o in weigh}
            new = [({**o, "pays": pays(o)} if o in weigh else o, plan) for o, plan in new]
            try:
                moves = t.suggestions()
            finally:
                t.offers = was
        cards = [_new(t, o, moves, plan) for o, plan in new]
        cards.sort(key=lambda x: ["buy", "check", "sell"].index(x["do"]))
        if cards:
            return answer(cards)
        if away:
            return answer(note="The app takes this for someone else's base, so it does not judge the droids at work here. If it is yours, open any droid's panel or press This is my base.")
        seen = _over_heads(t, frame.get("labels") or [])
        if seen:
            panel = lambda d: {**{k: d[k] for k in ("name", "variant", "income", "percent", "type", "bonus")}, "working": True}
            return answer([_yours(t, panel(d), moves) for d in seen], "Known by the number over its head. Open a panel for a surer answer.")
        return answer(note="No droid could be read. Open a droid's panel, or stand close to the one you mean, and scan again.")

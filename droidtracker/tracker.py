"""What you own, what it earns, and what to change."""
import difflib
import json
import itertools
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path

from . import catalog as c
from . import dex as dx
from .reader import EVENTS

MATCH_BONUS = 1.10   # a droid in the section matching its type earns 10% more
OFFER_LIFETIME = 120  # seconds a seen conveyor offer stays listed


# Ordinary rebirths pay Nova Crystals too, from rank 20 on (allthings.how, September 2026).
REBIRTH_NOVA = {20: 5, 21: 10, 22: 15, 23: 20, 24: 25, 25: 40, 26: 50, 27: 60, 28: 70, 29: 80,
                30: 120, 31: 140, 32: 160, 33: 180, 34: 200, 35: 300}
SHOP_RANK = 20  # the list of droids to get looks ahead to this rebirth, and later five ahead
# Nova Shop upgrades that speed up a run, best first. Credits was measured: one level took 32x to 32.2x.
# Scrap Value and Upgrade Chip Scrap are described as the shop does. Scrap Value, the chip station and
# Pickaxe Mastery are allthings.how's picks; it gives no numbers.
NOVA_WISHES = {
    "Scrap Value": "The scrap station pays a number of seconds of your income; each level adds half a second.",
    "Upgrade Chip Station": "Makes upgrade chips while you play, for the higher versions later rebirths need.",
    "Upgrade Chip Scrap": "A chance of 5 more upgrade chips at the scrap station, for the higher versions later rebirths need.",
    "Pickaxe Mastery": "Another of the guide's picks for shorter runs.",
    "Credits": "Each level adds +0.2x to your multiplier for good: certain, but small next to the 25x you start a run with.",
    "Crafting Speed": "Droids are built sooner.",
}
SUPER_MIN, SUPER_KNOWN = 12, 35  # a super rebirth needs rank 12; payouts are known up to rank 35


# Event boosts seen or likely; a change from one to another moves the multiplier by one of these steps.
_BOOSTS = (1, 1.5, 2, 2.5, 3)
EVENT_STEPS = {a / b for a in _BOOSTS for b in _BOOSTS if a != b}


def event_note(e):
    """What was seen to happen during earlier ones; nothing for events not seen yet."""
    if e["name"].endswith(" Surge"):
        return f"More {e['name'][:-6]} droids spawn at the Sandcrawler while it lasts."
    if e["name"] == "Red Kyber" and (e.get("goal") or [0, 0])[1] == 10:
        return "Each time this goal was reached, you got 5 Nova Crystals."
    return ""


SESSION_BREAK = 3600  # seconds without the game in view before the session totals start over
SWAP_TIME = 90  # seconds in which opening one droid and taking out another belong together
FORGET = 3 * 3600  # seconds after which a spare that can't be in the lounge any more leaves the list
ALERT_AGAIN, ALERT_AHEAD = 60, 5  # seconds before the same droid may sound again; rebirths ahead
CHIPS_FIRST = 0.05  # share of your income a work slot must gain to come before the chip station
CHIP_STEPS = 36  # chips come in lumps, so their pace is taken over three hours played
PAY_STEP, PAY_STEPS, PAY_MIN, PAY_GAP = 300, 12, 900, 180  # seconds; how many steps are kept
COMPANY_TIME = 90  # seconds from a droid's panel to its name among your companions
STAY_TIME = 1800  # seconds a droid you left alone counts as still being where it was
UPGRADE_TIME = 900  # seconds from paying chips to opening the upgraded droid
PRESS_WAIT = 120  # seconds in which the game must show what a button did
PRESS_SURE = 3  # guesses about a button that must prove right before the app goes by it
SAVE_AHEAD = 5  # rebirths ahead for which droids are marked to save
WARN_AGAIN = 1800  # seconds before opening the same droid sounds the warning again
AHEAD = 3  # rebirths ahead whose new slots a resting droid may fill
BOOKS = 90  # credits the exact books may be off: Iconic numbers show two decimals of K
PAIR_TIME = 1800  # seconds that a look at twins, or at a panel, still helps to explain the total
PLACE_TIME = 60  # seconds that numbers over heads count towards whose base this is
PAUSE = 600  # seconds without a look at the game that count as a break
FRESH = 30 * 60  # seconds since a spare was last seen before its advice is only "check"


def super_nova(rank):
    """Nova Crystals a super rebirth pays: 11 at rank 12, 46 at 17 (seen in the game), 379 at 35."""
    return (rank - 8) * (rank - 7) // 2 + 1


LEVEL_SHARE = 0.1045  # Hive Mind bonus for each level above the first: 0.9405 of the income at level 10, 1.881 at 19
NEW_TIME = 600  # seconds in which a droid you just got is activated, before it counts as another one
OVERFULL = 180  # seconds the list may hold more droids at work than the base has, before the longest unseen one goes
UNSEEN = 45 * 60  # seconds of play without seeing a droid whose neighbours you did see
STALE = 2 * 3600  # seconds without seeing a droid at work before the books may say it left


class Tracker:
    def __init__(self, path, clock=time.time):
        self.path, self.clock, self.lock = Path(path), clock, threading.RLock()
        self.droids = []
        self.dismissed = []
        self._sightings, self._away = {}, {}  # droids seen by their labels; those on missions
        self._near = {}  # for each droid seen, how often each other droid was in the same picture
        self.slot_override = {t: None for t in c.TYPES}  # typed in by you; otherwise worked out from rebirths
        self.base = self.lounge = None  # [used, total] across the whole base, as panels show it
        self._run_votes = 0  # looks in a row that say a super rebirth was done
        self._was = {}  # what each droid was doing at the last look
        self.crystals = self._crystal_guess = None
        self.nova = {}  # Nova Shop upgrades as last seen there: level, price and when
        self.run_hours = None  # time put into this run since the last super rebirth; you type in the start
        self._last_look = None
        self._totals = []  # what single Iconic labels said in the last two minutes
        self.chips = None  # upgrade chips a minute, as the sign on that station says
        self._chip_look = self._last_panel = None
        self._chip_votes = {}  # when each droid's panel was opened by the chip sign
        self.protocol = None  # protocol slots: their panels count these on top of the base's other slots
        self.protocol_busy = 0  # protocol droids at work, by the game's own count
        self._closed, self._opened = True, None  # was the game itself in view since the last panel; that panel's droid
        self.events = {}  # by kind (main, short): name, when it ends, and for the long one its boost and goal
        self._event_guess = {}
        self.chip_count = self._chip_guess = None  # upgrade chips you have
        self.chip_cut = 0.0  # how much cheaper upgrades are, as a share
        self._cut_guess = None
        self.alerts_on = True
        self.chip_pay = []  # upgrade chips that came in, the same way
        self._chip_looks = []
        self.pay = []  # credits that really came in, in steps of five minutes played: [seconds, credits]
        self._pay_looks = []  # the last readings of your credits, as (time, credits)
        self.credits = None
        self.multiplier = 1.0
        self.rest_income = None  # what all non-Iconic droids earn together, worked out from Iconic labels
        self.hive_share = 0.0  # usual Hive Mind bonus, as a share of a droid's income
        self.rebirths = 0
        self._rank_mult = None  # the multiplier when the rank was last read for sure
        self.path_no = "1"
        self._recheck = False  # slots in use changed and no Iconic has been read since
        self.session = {"start": clock(), "last": clock(), "earned": 0.0, "spent": 0.0}  # goes on after a restart
        self.pauses = []  # breaks from playing, as [end, seconds]: nothing in your base changes meanwhile
        self.saves_on = True
        self.presses = {}  # by panel button: how often a guessed press proved right and wrong
        # The game's Droidex: counts it showed, and by version the droids the app knows you had at some time.
        self.dex = {"counts": {}, "total": None, "sets": None, "goals": {}, "had": {}, "pages": {}, "at": {}, "soft": {}, "colours": {}}
        self.blueprints = []  # bought and carried off, not built yet as far as the app knows
        self.scrap = None  # your scrap station: level, hits, hits the level takes, when read
        self._scrap_guess = None
        self.supers = None  # super rebirths done, as the board in your base says
        self._supers_guess = None
        self.runs = None  # earlier runs: rank reached, hours, when it ended
        self.ranks = []  # this run's rebirths: rank, when, hours into the run; the first is where counting began
        self.flawless = {}  # droids you once crafted as Flawless, and when that was noticed
        self._verdicts = None
        self.on_page = None
        self._press = None  # the last one, until the game shows what came of it
        self.last_press = None
        self.scanning, self._before_scan = False, []  # making a fresh list; the one before it
        self._load()
        if self.runs is None:
            self.runs = self._earlier_runs()
        self._note_rank()
        self.dex = {"counts": {}, "total": None, "sets": None, "goals": {}, "had": {}, "pages": {}, "at": {}, "soft": {}, "colours": {}, **self.dex}
        self._paid_mult = self.multiplier  # the multiplier when your credits were last read
        self.offers = {}
        self.on_alert = None  # called when a droid you need shows up, to play the sound
        self.on_warn = None  # the same for a droid you should not sell
        self.warning, self._warned = None, {}  # the last one opened; when each last made a sound
        self.alert = None  # the last one: name, version, when
        self._passed = {}  # when each droid was last seen passing
        self._plain_seen, self._walking = [], False
        self._last_total = self._plain_total()
        self._fresh = False  # has an Iconic been read since the list last changed?
        self._moved = self._bad_since = None  # when the base's total last moved; since when the list is off
        self._walk_start = 0
        self._companions = []
        self._company = []  # your two companions as last named
        self._stayed = {}  # by droid: when you last closed its panel without going near a button
        self._chips_paid = None  # when your upgrade chips last dropped
        self._dex_guess = {}
        self._last_opened = None  # the last droid whose panel you had open, and if that offered to swap a companion
        self._looks = []  # what each look of the current walk saw
        self._new_share = None
        self.rescan = None  # the area being checked again: which droids were listed there, which were seen
        self.missed = 0
        self._credit_guess = self._rebirth_guess = None
        self._own_at = 0.0  # when a droid of yours at work was last recognised by its number
        self._pairs = {}  # droids at work seen more than once in one picture: how many, looks, last time
        self._piles = {}  # resting droids seen since: first time, looks, looks with a credit pile, looks beside working droids of its type
        self._shown = {}  # by droid, its last panel: when, whether it was at work, resting or just taken out, and if the base was full
        self._balanced = None  # the total and gap the books were last checked for
        self.place = None  # whose base you are in: "mine", "other" or not known
        self.visiting = None  # what you said about that yourself: True for someone else's base, False for yours
        self._marks = {}  # what spoke for either lately: your droids by id, or numbers that are nobody's here
        self._odd = {}  # numbers seen lately that are nobody's here, with or without a credit pile
        self._me = None  # your name in the game, only kept while the app runs
        self._heads = {}  # numbers over heads that fit nobody on the list: first and last time, looks, piles

    # ---- storage
    FIELDS = ("droids", "slot_override", "base", "lounge", "credits", "multiplier", "rebirths", "path_no", "rest_income", "hive_share", "dismissed", "_sightings", "_away", "_near", "_recheck", "protocol", "chips", "run_hours", "crystals", "nova", "protocol_busy", "events", "_rank_mult", "pay", "chip_count", "chip_cut", "alerts_on", "saves_on", "session", "pauses", "scanning", "_before_scan", "presses", "dex", "blueprints", "scrap", "supers", "runs", "ranks", "flawless", "chip_pay")

    _over_since = None

    def _load(self):
        if self.path.exists():
            saved = json.loads(self.path.read_text("utf8"))
            for f in self.FIELDS:
                if f in saved:
                    setattr(self, f, saved[f])

    def _earlier_runs(self):
        """Runs from before the app counted them, from the lists it kept at each super rebirth."""
        out = []
        for f in self.path.parent.glob(self.path.stem + "_before_super_rebirth*.json"):
            try:
                old = json.loads(f.read_text("utf8"))
                out.append({"rank": old["rebirths"], "hours": old.get("run_hours"), "at": f.stat().st_mtime})
            except (OSError, ValueError, KeyError):
                continue
        return sorted(out, key=lambda r: r["at"])

    def _note_rank(self):
        """Keep when each rebirth of this run was done. A lower rank means the one before was a misread or typed in wrong."""
        if not self.ranks:
            self.ranks = [[self.rebirths, None, None]]
        elif self.rebirths > self.ranks[-1][0]:
            self.ranks.append([self.rebirths, self.clock(), self.run_hours])
        elif self.rebirths < self.ranks[-1][0]:
            self.ranks = [r for r in self.ranks if r[0] <= self.rebirths] or [[self.rebirths, None, None]]
        else:
            return False
        return True

    def _see_supers(self, board):
        """The board stands in every base, so it must carry your name; its number only goes up, and two looks must agree."""
        if not board:
            return False
        n, guess = board["rank"], self._supers_guess
        mine = self._me and board["owner"] and difflib.SequenceMatcher(None, board["owner"], self._me).ratio() > 0.75
        self._supers_guess = n if mine else None
        if not mine or n != guess or n <= (self.supers or 0):
            return False
        self.supers = n
        return True

    def _see_flawless(self, crafted):
        changed = False
        for x in crafted or []:
            if self._me and x["name"] not in self.flawless and difflib.SequenceMatcher(None, x["who"], self._me).ratio() > 0.75:
                self.flawless[x["name"]], changed = self.clock(), True
        return changed

    def set_flawless(self, name, on):
        with self.lock:
            if name not in c.FLAWLESS_NAMES:
                raise ValueError(name)
            if on:
                self.flawless.setdefault(name, self.clock())
            else:
                self.flawless.pop(name, None)
            self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({f: getattr(self, f) for f in self.FIELDS}, indent=1), "utf8")
        os.replace(tmp, self.path)

    # ---- facts from the screen
    def observe(self, frame):
        with self.lock:
            now, last = self.clock(), self._last_look
            self._last_look = now
            before = last or self.session["last"]
            if now - before > PAUSE:
                self.pauses = self.pauses[-29:] + [[now, now - before]]
            if self.run_hours is not None and last and 0 < now - last < 60:
                self.run_hours += (now - last) / 3600
            changed = self._hud(frame["hud"])
            self._count_pay(now, frame["hud"].get("credits"))
            self._count_rises(now, frame["hud"].get("chip_count"), self._chip_looks, self.chip_pay, CHIP_STEPS)
            n, cut = frame["hud"].get("chip_count"), frame.get("chip_cut")
            if n is not None:
                if self._chip_guess is not None and abs(n - self._chip_guess) <= 0.02 * n + 5 and n != self.chip_count:
                    if self.chip_count and n < self.chip_count - 100:
                        self._chips_paid = now
                    self.chip_count, changed = n, True  # two looks agree
                self._chip_guess = n
            if cut is not None:
                if cut == self._cut_guess and cut != self.chip_cut:
                    self.chip_cut, changed = cut, True
                self._cut_guess = cut
            if self.visiting:  # you said this is not your base, so nothing you open here is yours
                frame = {**frame, "panel": None}
            self._judge_press(frame["panel"])
            changed |= self._see_panel(frame["panel"])
            if frame["panel"]:
                for d in self._same_as(frame["panel"])[:1]:  # its first panel, so maybe new on the list
                    self._shown.setdefault(d["id"], (now, "in" if frame["panel"]["working"] else "rest", bool(
                        frame["panel"]["work"]) and frame["panel"]["work"][0] == frame["panel"]["work"][1]))
                d = next((d for d in sorted(self._same_as(frame["panel"]), key=lambda d: (d["status"] == "working") != bool(frame["panel"]["working"]))), None)
                self._last_opened = d and {"id": d["id"], "at": now, "working": frame["panel"]["working"], "swap": frame["panel"].get("swap", False),
                                           "free": frame["panel"].get("free", False)}
            changed |= self._cap_company(frame["panel"])
            self._warn_sale(frame["panel"])
            self._see_owner(frame.get("owner"), frame["panel"])
            changed |= self._see_flawless(frame.get("crafted")) | self._see_supers(frame.get("supers"))
            self._tick_off(frame["panel"], now)
            changed |= self._see_station(frame["panel"], bool(frame["hud"].get("multiplier")))
            changed |= self._see_chips(frame.get("chips"), frame["panel"])
            self._totals += [(now, v) for v in frame.get("beside", [])]
            changed |= self._see_nova(frame.get("nova"))
            changed |= self._see_events(frame.get("events"))
            if frame["rebirth"]:
                changed |= self._see_rebirth(frame["rebirth"])
            changed |= self._note_rank()
            self._see_labels(frame.get("labels", []), frame.get("missions", []))
            for o in frame["offers"]:
                self.offers[(o["name"], o["variant"])] = {**o, "seen": self.clock()}
            changed |= self._see_dex(frame.get("dex"))
            changed |= self._see_scrap(frame.get("scrap")) | self._see_blueprint(frame.get("carry"))
            self._reconcile()
            changed |= self._remember_had()
            self._forget_gone()
            self._forget_places()
            self._watch_belt(frame["offers"] + frame.get("passing", []))
            if changed:
                self.save()

    def _see_dex(self, dex):
        """You never lose a droid from the Droidex, so counts only go up; a lower one is a misread, or
        another Kyber colour (each colour has its own count, and the screen does not name the colour)."""
        if not dex:
            if self.wants_dex() and all(i["seen"] for i in self.rescan_state()["items"]):
                self.finish_rescan()  # all read, and you closed the Droidex
            return False
        now, changed = self.clock(), False

        def better(key, old, new):
            if new is None or old and new < old[0]:
                return False
            sure = dex.get("steady") or bool(old) and new - old[0] <= 15 or self._dex_guess.get(key) == new  # a big jump needs two looks
            self._dex_guess[key] = new
            return sure

        v = dex["variant"]
        if better(v, self.dex["counts"].get(v), dex["have"]):
            self.dex["counts"][v], changed = [dex["have"], now], True
        for key in ("total", "sets"):
            if better(key, self.dex[key], dex[key]):
                self.dex[key], changed = [dex[key], now], True
        if v and dex["goal"] and self.dex["goals"].get(v) != dex["goal"]:
            if dex.get("steady") or self._dex_guess.get((v, "goal")) == dex["goal"]:
                self.dex["goals"][v], changed = dex["goal"], True
            self._dex_guess[v, "goal"] = dex["goal"]
        places, page, key = dex.get("places"), dex.get("page"), v
        if v == "Kyber":
            key = f"Kyber/{dex['colour']}" if dex.get("colour") else None
            if key and dex.get("steady") and dex["have"] is not None and self.dex["colours"].get(dex["colour"], [-1])[0] < dex["have"]:
                self.dex["colours"][dex["colour"]], changed = [dex["have"], now], True
        if places and page and key and dex.get("steady"):
            n = dx.places_on(key, page)
            if "-" not in places[:n] and not places[n:].strip("-"):
                read = self.dex["pages"].setdefault(key, {})
                if read.get(str(page)) != places[:n]:
                    read[str(page)], changed, self._verdicts = places[:n], True, None
                count = self._dex_count(key)
                at = self.dex["at"].setdefault(key, {})
                if dex.get("soft"):
                    self.dex["soft"].setdefault(key, {})[str(page)] = dex["soft"]
                if at.get(str(page)) != count:
                    at[str(page)], changed, self._verdicts = count, True, None
                if self.rescan and self.rescan["area"] == "dex":  # also just after you pressed Done: the last pages may still be read
                    self.rescan["seen"].add((key, page))
        if changed:
            self._verdicts = None
        return changed

    def _dex_count(self, key):
        return (self.dex["colours"].get(key[6:]) if key.startswith("Kyber/") else self.dex["counts"].get(key) or [None])[0] if key != "Kyber" else None

    def _dex_pages(self, key):
        """Pages that still hold: read when the version stood at the count it has now."""
        at = self.dex["at"].get(key, {})
        return {int(p) for p in self.dex["pages"].get(key, {}) if at.get(p) == self._dex_count(key)}

    def _dex_read(self):
        """The pages by version, corrected with the game's counts. On pages read before you got another droid,
        only the collected places still hold."""
        out = {}
        for key, read in self.dex["pages"].items():
            fresh = {p: s for p, s in read.items() if int(p) in self._dex_pages(key)}
            old = {p: s.replace("S", "?").replace("F", "?") for p, s in read.items() if p not in fresh}
            out[key] = {**old, **dx.settled(key, fresh, self._dex_count(key), self.dex["soft"].get(key, {}))}
        return out

    def _dex_items(self):
        out, pages = [], self._dex_read()
        good = lambda k: {int(p) for p, s in pages[k].items() if "?" not in s and (int(p) in self._dex_pages(k) or p not in self.dex["pages"][k])}
        for v in c.VARIANTS:
            key = max((k for k in pages if k.split("/")[0] == v), key=lambda k: len(good(k)), default=None)
            left = sorted(set(range(1, dx.PAGES + 1)) - (good(key) if key else set()))
            name = ("Plain" if v == "Default" else v) + (f" ({key[6:]})" if key and "/" in key else "")
            found, count = sum(s.count("C") for s in pages.get(key, {}).values()), self._dex_count(key) if key else None
            what = "no pages yet" if len(left) == dx.PAGES else f"page{'s' if len(left) > 1 else ''} {', '.join(map(str, left))} missing" if left \
                else "all pages read" if count in (None, found) else f"{found} droids found but the game says {count}, so open its pages again"
            out.append({"id": v, "name": f"{name}: {what}", "seen": not left and count in (None, found)})
        return out

    def wants_dex(self):
        r = self.rescan
        return bool(r and r["area"] == "dex" and r["state"] == "looking")

    def dex_state(self):
        if self._verdicts is None:
            self._verdicts = dx.verdicts(self._dex_read(), self.dex["had"])
        return {**{k: v for k, v in self.dex.items() if k not in ("soft", "at")}, "pages": self._dex_read(), "size": c.DEX_SIZE, "all": sum(c.DEX_SIZE.values()), "sure": self._verdicts}

    def _remember_had(self):
        """Droids of yours whose panel was read, also after you sell or upgrade them."""
        changed = False
        for d in self.droids:
            if d.get("confirmed") or d.get("panel"):
                names = self.dex["had"].setdefault(d["variant"], [])
                if d["name"] not in names:
                    names.append(d["name"])
                    changed, self._verdicts = True, None
        return changed

    def _played(self, d):
        """Seconds you played since this droid was last seen. Nights and other breaks don't count."""
        seen = d.get("seen", 0)
        return self.clock() - seen - sum(min(length, end - seen) for end, length in self.pauses if end > seen)

    def _forget_places(self):
        """A droid that left its work slot no longer stands beside the neighbours it had there."""
        was, self._was = self._was, {d["id"]: d["status"] for d in self.droids}
        if self._walking or self.scanning:
            return
        for d in self.droids:
            ident = f"{d['name']}~{d['variant']}"
            if was.get(d["id"]) == "working" != d["status"] and not any(
                    o["status"] == "working" and (o["name"], o["variant"]) == (d["name"], d["variant"]) for o in self.droids):
                self._near.pop(ident, None)
                for near in self._near.values():
                    near.pop(ident, None)

    def _count_pay(self, now, credits):
        self._count_rises(now, credits, self._pay_looks, self.pay, PAY_STEPS)

    def _count_rises(self, now, value, looks, steps, keep):
        """Adds up every rise of your credits or chips, whatever it came from: piles, missions, contracts. A reading
        that jumps away and straight back was a misread. Time without readings (a break) does not count."""
        if value is None:
            return
        looks.append((now, value))
        if len(looks) < 3:
            return
        (t0, a), (t1, b), (_, d) = looks
        like = lambda x, y: abs(x - y) <= 0.05 * max(x, y)
        if like(a, d) and not like(a, b):
            del looks[1]
            return
        del looks[0]
        if 0 < t1 - t0 < PAY_GAP:
            if not steps or steps[-1][0] >= PAY_STEP:
                steps[:] = steps[-keep + 1:] + [[0.0, 0.0]]
            steps[-1][0] += t1 - t0
            steps[-1][1] += max(0, b - a)

    def pay_rate(self):
        """Credits a second over about the last hour played; None until there is enough to go by."""
        seconds = sum(s for s, _ in self.pay)
        got = sum(v for _, v in self.pay)
        return {"rate": got / seconds, "seconds": seconds} if seconds >= PAY_MIN and got else None

    def chip_pace(self):
        """Upgrade chips a second: what really came in, or only the chip station while too little was seen."""
        seconds, got = sum(s for s, _ in self.chip_pay), sum(n for _, n in self.chip_pay)
        if seconds >= PAY_MIN and got:
            return {"rate": got / seconds, "seconds": seconds}
        rate = self.station_rate()
        return {"rate": rate / 60, "seconds": None} if rate else None

    def _see_companions(self, names):
        """The game names your two companions at the bottom of the screen."""
        last, self._companions = self._companions, names
        if self._see_company_swap(names):
            return True
        if not names or names != last:  # two looks in a row must agree
            return False
        changed = False
        for name in names:
            mine = [d for d in self.droids if d["name"] == name and d["status"] in ("spare", "companion")]
            if not mine:  # taken straight from its work slot
                mine = [d for d in self.droids if d["name"] == name and d["status"] == "working"]
                if mine:
                    self._plain_seen, self._recheck = [], True
            if mine:
                d = max(mine, key=lambda d: (d["status"] == "companion", d.get("seen", 0)))
                changed |= d["status"] != "companion"
                was = self._shown.get(d["id"])
                if d["status"] == "working" and was and was[1] == "in" and was[2] and self.clock() - was[0] < SWAP_TIME:
                    d["status"] = "companion"
                    self._swapped_out(d)
                d["status"], d["seen"] = "companion", self.clock()
                d.pop("doubt", None)
        for name in set(names):
            mine = sorted((d for d in self.droids if d["name"] == name and d["status"] == "companion"),
                          key=lambda d: -d.get("seen", 0))
            for old in mine[names.count(name):]:  # the same droid from before an upgrade, or one you swapped out
                changed = True
                if c.VARIANTS.index(old["variant"]) < c.VARIANTS.index(mine[0]["variant"]):
                    self.droids.remove(old)
                else:
                    old["status"] = self._after_company(old)
        if len(names) == 2:  # both places read, so any other one is no longer a companion
            for d in self.droids:
                if d["status"] == "companion" and d["name"] not in names:
                    d["status"], changed = self._after_company(d), True
        return changed

    def _see_company_swap(self, names):
        """One companion changed for the droid whose panel you just had open. The two trade places: the old companion
        takes over the work slot, or the place in the lounge (seen in every swap on record, December 2026)."""
        if len(names) != 2:
            return False
        before, o = self._company, self._last_opened
        self._company = names
        new, back = [n for n in names if n not in before], [n for n in before if n not in names]
        if self.scanning or not o or self.clock() - o["at"] > COMPANY_TIME:
            return False
        d = next((d for d in self.droids if d["id"] == o["id"]), None)
        if d and o["free"] and not o["working"] and d["status"] == "spare" and names.count(d["name"]) == 1:
            # Its panel said a place was free and now both are taken, so an older one of the same name has left.
            was = [x for x in self.droids if x["name"] == d["name"] and x["status"] == "companion"]
            if was:
                was[0]["status"], d["status"], d["seen"] = "spare", "companion", self.clock()
                return True
        if len(new) != 1 or len(back) != 1:
            return False
        old = next((d for d in self.droids if d["name"] == back[0] and d["status"] == "companion"), None)
        if not d or d["name"] != new[0] or not o["swap"] or not old:
            return False
        now = self.clock()
        d["status"], old["status"] = "companion", "working" if o["working"] else "spare"
        d["seen"] = old["seen"] = now
        d.pop("doubt", None)
        self._shown[d["id"]] = (now, "out" if o["working"] else "rest", True)
        if o["working"]:
            self._shown[old["id"]] = (now, "in", True)
            self._plain_seen, self._fresh, self._recheck = [], False, True
        return True

    def _cap_company(self, p):
        """You never have more than two companions, and a panel's button says how many there are now: the rest have left."""
        n = p.get("company") if p else None
        room, now = 2 if n is None else min(2, n), self.clock()
        mine = [d for d in self.droids if d["status"] == "companion"]
        if len(mine) <= room:
            return False
        this = lambda d: bool(p and p.get("companion") and (d["name"], d["variant"]) == (p["name"], p["variant"]))
        mine.sort(key=lambda d: (this(d), d["name"] in self._companions, d.get("seen", 0)), reverse=True)
        for d in mine[room:]:
            d["status"] = self._after_company(d)
        return True

    def _after_company(self, d):
        """Where a droid goes that is no longer your companion. An Iconic goes back to its slot: the base is full,
        and its section has a slot nobody on the list fills."""
        full = self.base and self.base[0] == self.base[1]
        return "working" if d["percent"] and d["type"] != "protocol" and full and self._unlisted_count() and self._room(d["type"]) else "spare"

    def _see_events(self, seen):
        """Two looks must agree on when an event ends, so a clock on something else in the game can't be one."""
        if not seen:
            return False
        now, changed = self.clock(), False
        for kind in ("main", "short"):
            e = seen[kind]
            if not e:
                continue
            ends, old = now + e["left"], self.events.get(kind)
            guess, self._event_guess[kind] = self._event_guess.get(kind), (e["name"], ends)
            near = lambda t: t is not None and abs(t - ends) < 20
            if old and near(old["ends"]):
                if e["name"] in EVENTS and old["name"] != e["name"]:
                    old["name"] = e["name"]  # the first reading had a smudged name
                    changed = True
            elif guess and near(guess[1]) and (e["name"] or guess[0]) and (kind == "main" or e["name"] == guess[0]):
                if old and old["name"]:
                    past = [{"name": old["name"], "at": old["since"]}] + self.events.get("past", [])
                    self.events["past"] = past[:8]
                old = self.events[kind] = {"name": e["name"] or guess[0], "ends": ends, "since": now}
                changed = True
            else:
                continue
            if kind == "main":
                for k in ("boost", "goal"):
                    if seen[k] is not None and old.get(k) != seen[k]:
                        if seen[k] == self._event_guess.get(k):  # two looks agree
                            old[k], changed = seen[k], True
                    self._event_guess[k] = seen[k]
        return changed

    def event_state(self):
        now, out = self.clock(), {"now": [], "past": self.events.get("past", [])}
        for kind in ("main", "short"):
            e = self.events.get(kind)
            if not e or not e["name"]:
                continue
            if e["ends"] > now:
                row = {"name": e["name"], "left": e["ends"] - now, "ends": e["ends"], "boost": e.get("boost"), "goal": e.get("goal"),
                       "after": self.multiplier / e["boost"] if e.get("boost") else None, "note": event_note(e)}
                out["now"].append(row)
            else:
                out["past"] = [{"name": e["name"], "at": e["since"]}] + out["past"]
        out["past"] = sorted(out["past"], key=lambda p: -p["at"])[:5]
        return out

    def _see_scrap(self, sign):
        """Everyone's station has the same sign, so a level far from yours is someone else's."""
        if not sign or self.visiting or self.place == "other":
            return False
        level, hits, of = sign
        old, last, self._scrap_guess = self.scrap, self._scrap_guess, sign
        if old and not (level == old["level"] and hits >= old["hits"] or level == old["level"] + 1):
            return False
        if not old and not ((self.place == "mine" or self.visiting is False) and last and last[0] == level):  # the first time, two looks in your own base
            return False
        if old and level == old["level"] and of != old["of"]:
            return False  # one of them was misread
        self.scrap = {"level": level, "hits": hits, "of": of, "seen": self.clock()}
        return not old or (old["level"], old["hits"]) != (level, hits)

    def scrap_state(self, income):
        """income: what your base earns a second, all in."""
        found = re.search(r"\d+", str(self.nova.get("Scrap Value", {}).get("level") or ""))
        value = int(found[0]) if found else 0
        return {**(self.scrap or {"level": None}), "ago": self.scrap and self.clock() - self.scrap["seen"], "value": value, "share": income * value / 2,
                "price": self.nova.get("Scrap Value", {}).get("price"), "crystals": self.crystals, "income": income,
                "rows": [[k, c.scrap_flat(k), 20 * c.scrap_flat(k)] for k in range(self.scrap["level"], self.scrap["level"] + 5)] if self.scrap else []}

    def _see_blueprint(self, b):
        """The game does not list your blueprints, but it names the one you carry. Once a new droid like it turns up, it was built."""
        now, before = self.clock(), len(self.blueprints)
        same = lambda d, b: (d["name"], d["variant"]) == (b["name"], b["variant"])
        self.blueprints = [o for o in self.blueprints if now - o["seen"] < 2 * 86400
                           and not any(same(d, o) and d["id"] not in o["had"] for d in self.droids)]
        changed = len(self.blueprints) != before
        if b and not self.visiting:
            old = next((o for o in self.blueprints if same(o, b)), None)
            if old:
                old["seen"] = now
            else:
                self.add_blueprint(b["name"], b["variant"])
                changed = True
        return changed

    def add_blueprint(self, name, variant):
        with self.lock:
            self.blueprints = self.blueprints[-11:] + [{"id": uuid.uuid4().hex[:8], "name": name, "variant": variant, "seen": self.clock(),
                                                        "had": [d["id"] for d in self.droids if (d["name"], d["variant"]) == (name, variant)]}]
            self.save()

    def remove_blueprint(self, blueprint_id):
        with self.lock:
            self.blueprints = [b for b in self.blueprints if b["id"] != blueprint_id]
            self.save()

    def upgrades(self, moves):
        """Resting droids and blueprints that would earn more than your weakest droid at work after an upgrade (or, for
        a blueprint, once built). Counted as if the suggested swaps were done, so nothing is advised twice."""
        gone, now, rows, cells = self._gone(), self.clock(), [], {}
        level, chips = self._next_level(), self.chip_count
        keep = self.saves()
        for kind in c.TYPES[:3]:
            hive = lambda v: level * self.in_hive(kind, v)
            cost = lambda d: self.effect(d) + (0 if d["percent"] or d["bonus"] == 0 else hive(d["variant"]))
            # A Kyber droid counts at the least its colour can give it, once Huyang has activated it.
            earn = lambda n, v: self.with_iconics(self.worth(c.income_of(n, v) * (min(c.KYBER_ACTIVE) if v == "Kyber" else 1), kind, v), kind) + hive(v)
            working = sorted((d for d in self.droids if d["type"] == kind and d["status"] == "working"), key=cost)
            rest = [d for d in self.droids if d["type"] == kind and d["status"] in ("spare", "companion") and d["id"] not in gone
                    and not d.get("doubt") and not d["percent"]]
            for m in moves:  # what comes in was a resting one; what goes out may come back upgraded
                if m["action"] == "move" and m["section"] == kind:
                    into = next((d for d in self.droids if d["type"] == kind and d["status"] in ("spare", "companion") and d["id"] not in gone
                                 and (d["name"], d["variant"]) == (m["name"], m["variant"])), None)
                    out = m["replaces"] and next((d for d in working if (d["name"], d["variant"]) == (m["replaces"]["name"], m["replaces"]["variant"])), None)
                    if into:
                        working = sorted([d for d in working if d is not out] + [into], key=cost)
                        rest = [d for d in rest if d is not into]
            if len(working) < self.slots(kind) - self._unlisted_count() or not working:
                continue  # with an empty slot there is nothing to beat
            weakest = working[0]
            best = {}
            for d in rest:  # of two of the same name, the higher one takes fewer chips
                if d["name"] not in best or c.VARIANTS.index(d["variant"]) > c.VARIANTS.index(best[d["name"]]["variant"]):
                    best[d["name"]] = d
            for d, plan in [(d, False) for d in best.values()] + [(b, True) for b in self.blueprints if c.DROIDS[b["name"]]["type"] == kind]:
                steps = []
                for v in c.VARIANTS[c.VARIANTS.index(d["variant"]) + (not plan):8] or ([d["variant"]] if plan else []):
                    gain = earn(d["name"], v) - cost(weakest)
                    if gain > 0:
                        steps.append({"variant": v, "gain": self.real(gain), "chips": self.upgrade_chips(d, v)["chips"]})
                if not steps:
                    continue
                can = [s for s in steps if chips is not None and s["chips"] <= chips]
                pick = max(can, key=lambda s: s["gain"]) if can else max(steps, key=lambda s: s["gain"] / max(1, s["chips"]))
                rows.append({"id": d["id"], "name": d["name"], "variant": d["variant"], "type": kind, "blueprint": plan, "to": pick["variant"],
                             "gain": pick["gain"], "chips": pick["chips"], "can": bool(can), "beats": {"name": weakest["name"], "variant": weakest["variant"]},
                             "at": None if plan else self.whereabouts(d), "old": not plan and self._played(d) > FRESH,
                             "need": keep.get(d["id"], {}).get("why")})
                for s in steps:
                    key = f"{d['name']}|{s['variant']}"
                    if key not in cells or s["chips"] < cells[key]["chips"]:
                        cells[key] = {"from": d["variant"], "blueprint": plan, "chips": s["chips"], "gain": s["gain"]}
        rows.sort(key=lambda r: (not r["can"], -r["gain"] if r["can"] else -r["gain"] / r["chips"]))
        # The same chips may do more for a droid that is at work already.
        best = None
        for d in self.droids:
            if chips and d["status"] == "working" and not d["percent"] and d["type"] != "protocol" and d["variant"] not in ("Kyber", "Scourge"):
                for v in c.VARIANTS[c.VARIANTS.index(d["variant"]) + 1:8]:
                    k = min(c.KYBER_ACTIVE) if v == "Kyber" else 1
                    n, gain = self.upgrade_chips(d, v)["chips"], self.with_iconics(self.worth(c.income_of(d["name"], v) * k, d["type"], v) - self.value(d), d["type"])
                    if n <= chips and gain > 0 and (not best or self.real(gain) > best["gain"]):
                        best = {"name": d["name"], "variant": d["variant"], "type": d["type"], "to": v, "chips": n, "gain": self.real(gain), "at": self.whereabouts(d)}
        return {"rows": rows, "cells": cells, "have": chips, "working": best,
                "rate": self.station_rate(),
                "blueprints": [{**{k: b[k] for k in ("id", "name", "variant")}, "type": c.DROIDS[b["name"]]["type"], "ago": now - b["seen"]} for b in self.blueprints]}

    def _see_nova(self, shop):
        if not shop:
            return False
        if shop["crystals"] is not None:
            self.crystals = int(shop["crystals"])
        for name, item in shop["items"].items():
            old = self.nova.get(name)
            if item["price"] is None and old and old["level"] == item["level"]:
                item = {**item, "price": old["price"]}  # the price was not readable this time
            self.nova[name] = {**item, "seen": self.clock()}
        return True

    def nova_plan(self):
        """What to buy with the crystals at hand: one level of each upgrade worth having, best first."""
        left, buy = self.crystals or 0, []
        for name, why in NOVA_WISHES.items():
            item = self.nova.get(name)
            if item and item["price"] and item["price"] <= left:
                left -= item["price"]
                buy.append({"name": name, **item, "why": why})
        save = [{"name": n, **self.nova[n]} for n in NOVA_WISHES
                if n in self.nova and self.nova[n]["price"] and n not in {b["name"] for b in buy}]
        return {"crystals": self.crystals, "buy": buy, "left": left, "later": save,
                "age": self.clock() - max(i["seen"] for i in self.nova.values()) if self.nova else None}

    def _new_run(self, rank, multiplier):
        """A super rebirth wiped the base, so start over. The old list is kept in a file next to it."""
        self.rescan = None
        self.save()
        name = self.path.stem + "_before_super_rebirth"
        old, k = self.path.with_name(name + ".json"), 2
        while old.exists():  # never write over the list of an earlier run
            old, k = self.path.with_name(f"{name}_{k}.json"), k + 1
        old.write_text(self.path.read_text("utf8"), "utf8")
        self.runs.append({"rank": self.rebirths, "hours": self.run_hours, "at": self.clock()})
        self.supers = self.supers + 1 if self.supers is not None else None
        self.ranks = [[rank, None, None]]
        self.droids, self.dismissed, self._sightings, self._away, self._near = [], [], {}, {}, {}
        self.base = self.lounge = self.protocol = self.chips = self.rest_income = None
        self.blueprints, self.scrap, self._scrap_guess = [], None, None
        self.protocol_busy = 0
        self.slot_override = {t: None for t in c.TYPES}
        self.hive_share, self.run_hours, self.offers = 0.0, 0.0, {}
        self.pay, self._pay_looks, self.chip_count = [], [], None
        self.chip_pay, self._chip_looks = [], []
        self.credits = self._credit_guess = self._rebirth_guess = None
        self._recheck = self._fresh = self.scanning = False
        self._plain_seen, self._totals, self._companions, self._was = [], [], [], {}
        self._last_total, self._moved, self._bad_since, self._new_share = 0, None, None, None
        self._last_panel = self._chip_look = None
        self._chip_votes = {}
        self.rebirths, self.multiplier = rank, multiplier or 1.0
        self.path_no = str(int(self.path_no) % len(c.REBIRTHS) + 1)  # each run takes the next path; its screen corrects this
        self.save()

    def _super_done(self, hud):
        """Next to no credits and a changed multiplier, twice in a row. An ordinary rebirth takes the credits
        too, but raises the multiplier (live: 35.6x fell to 25.2x). The game hides the rank while it is 0.
        Events multiply it too (live: 2x made 25.2x into 50.3x, and 2.5x made 55.2x into 69.1x): no reset."""
        r, m, v = hud.get("rebirths"), hud.get("multiplier"), hud.get("credits")
        if self.rebirths < SUPER_MIN or v is None or (r is None and m is None):
            return False
        if r is not None:
            low = r <= 3
        else:
            x = m / self.multiplier
            low = (x < 0.9 or 1.2 < x < 1.8) and not any(0.98 < x / r < 1.04 for r in EVENT_STEPS)
        self._run_votes = self._run_votes + 1 if low and v < 1e9 else 0
        if self._run_votes >= 2:
            self._run_votes = 0
            self._new_run(r or 0, m)
        return low

    def _hud(self, hud):
        n, guess = hud.get("crystals"), self._crystal_guess
        if n is not None:
            self._crystal_guess = n
            if n == guess:  # two looks agree
                self.crystals = n
        if self._super_done(hud):
            return True
        changed = self._see_companions(hud.get("companions", []))
        m = hud.get("multiplier")
        if m and 1 <= m < 1000 and m != self.multiplier:
            self.multiplier, changed = m, True
        r = hud.get("rebirths")
        if r is None and hud.get("rebirths_maybe") == self.rebirths + 1 and self._rank_mult and (
                1 < self.multiplier / self._rank_mult < 1.1):
            r = self.rebirths + 1  # a rebirth also raises the multiplier a little, so this fits
        if hud.get("unlocked") == self.rebirths + 1:  # the game says so in big letters, so one look will do
            self.rebirths, self._rank_mult, self._rebirth_guess = hud["unlocked"], None, None
            return True
        if r is not None:
            if r == self._rebirth_guess:  # two looks agree
                if r and r != self.rebirths:
                    self.rebirths, changed = r, True
                self._rank_mult = self.multiplier
            self._rebirth_guess = r
        v = hud.get("credits")
        if v is None:
            return changed
        now = self.clock()
        if now - self.session["last"] > SESSION_BREAK:
            self.session = {"start": now, "last": now, "earned": 0.0, "spent": 0.0}
        self.session["last"] = now
        old = self.credits
        plausible = old is None or (old / 3 <= v <= old * 3)
        if not plausible:
            # A big jump could be a misread, so wait for a second look that agrees.
            g, self._credit_guess = self._credit_guess, v
            if g is None or not (g / 1.5 <= v <= g * 1.5):
                return changed
        self._credit_guess = None
        if old is not None and v != old:
            # A rebirth takes your credits and raises the multiplier a little; that is not spending.
            rebirth = v < old * 0.02 or v < old and 1.005 < self.multiplier / self._paid_mult < 1.1
            if not rebirth:
                self.session["earned" if v > old else "spent"] += abs(v - old)
        self.credits, self._paid_mult = v, self.multiplier
        return changed or v != old

    def _see_panel(self, p):
        """Called once each time a droid's panel is opened."""
        if p is None:
            return False
        if p["work"] and p["type"] != "protocol" and not p["percent"]:  # those two kinds count slots differently
            if self.base and p["work"][0] != self.base[0]:
                # Someone started or stopped working, so Iconic numbers from before no longer count.
                self._plain_seen, self._fresh, self._recheck = [], False, True
            self.base = p["work"]
        if p["work"] and p["type"] == "protocol" and self.base:
            extra = p["work"][1] - self.base[1] + (1 if "percent" in c.DROIDS[p["name"]] else 0)  # an Iconic's panel shows one less
            if 0 < extra <= 12:
                self.protocol = extra
        if p["lounge"]:
            self.lounge = p["lounge"]
        if p["bonus"] and p["income"]:
            share = p["bonus"] / p["income"]
            # Some Scourge droids get double. The level tells which this is: about 0.1 a level is usual.
            level = p["hive"][0] if p["hive"] else 0
            weight = 2 if level and share / level > 0.15 else 1
            # Bonuses are shown rounded, so only a clear difference means the level really moved.
            unit = 10 if p["bonus"] >= 1000 else 1
            if abs(p["bonus"] - p["income"] * self.hive_share * weight) > 1.5 * unit + 0.003 * p["bonus"]:
                self._set_hive(share / weight)
        if p["working"] and not p["percent"] and not p["bonus"] and self.hive_share:
            # A few droids work without a Hive Mind bonus: B1 HEAVY Beskar did, on its panel and its label.
            p = {**p, "bonus": 0}
        elif not p["working"] and not p["bonus"]:
            p = {**p, "bonus": None}  # a spare Scourge shows +0, which says nothing about its bonus at work
        facts = {k: p[k] for k in ("name", "variant", "income", "percent", "type", "working", "bonus")}
        facts["companion"] = p.get("companion", False)
        if self._other_one(p):
            return True
        # A panel gives the real name: settle a guess made during a walk.
        self._see_swap(p)
        ident = [p["name"], p["variant"]]
        guesses = [d for d in self.droids if ident in d.get("guess", [])]
        if guesses and p["working"] and not self.scanning:
            d = next((g for g in guesses if [g["name"], g["variant"]] == ident), guesses[0])
            d.update(name=p["name"], variant=p["variant"], type=p["type"], rarity=c.DROIDS[p["name"]]["rarity"])
            d["confirmed"] = True
            del d["guess"]
            return True
        if p["working"]:
            # Droids with equal income look alike on a walk. If one went on the list under another
            # name that no panel ever confirmed, this is its real name.
            key = next((k for k in self._sightings if f"{p['name']}~{p['variant']}" in k.split("|")), "")
            alike = [d for d in self.droids if d["status"] == "working"
                     and f"{d['name']}~{d['variant']}" in key.split("|")]
            wrong = [d for d in alike if not d.get("confirmed") and [d["name"], d["variant"]] != ident]
            if wrong and len(alike) >= self._sightings[key]["count"] and not any(
                    [d["name"], d["variant"]] == ident for d in alike):
                wrong[0].update(name=p["name"], variant=p["variant"], type=p["type"],
                                rarity=c.DROIDS[p["name"]]["rarity"])
        same = self._same_as(p)
        for d in same:
            self._piles.pop(d["id"], None)
        if not same:  # opening the same panel twice must not count as two droids
            self._add_seen(facts)
            if not p["working"]:
                for d in self._same_as(p)[:1]:
                    d["panel"] = self.clock()
        else:
            resting = [d for d in same if d["status"] == "spare"] or same
            busy = [d for d in same if d["status"] == "working"] or same
            if p["working"] and (len(same) == 1 or busy is not same):  # a twin at rest doesn't matter; of twins at work, one look vouches for one
                max(busy, key=lambda d: d.get("seen", 0))["seen"] = self.clock()
            if not p["working"]:  # with identical spares, one look only vouches for one of them
                max(resting, key=lambda d: d.get("seen", 0))["seen"] = self.clock()
            for d in same:
                if not p["working"] and d["status"] != "working":
                    d["panel"] = self.clock()
                d["income"] = p["income"] or d["income"]
                if len(same) == 1 and not p["working"] and (p.get("companion") or d["status"] == "companion"):
                    d["status"] = "companion"
                if p["bonus"] or p["bonus"] == 0 and not d["bonus"]:
                    d["bonus"] = p["bonus"]
                d["confirmed"] = True
            if p["type"] == "protocol" and len(same) > 1 and len({d["status"] == "working" for d in same}) == 1 and (
                    same[0]["status"] == "working") != p["working"]:
                same[-1]["status"] = "working" if p["working"] else "spare"  # so one of the twins changed
            if len(same) == 1 and same[0]["status"] == "chips" and not p["bonus"] and not p.get("companion"):
                pass  # its panel looks like a spare's
            elif len(same) == 1 and same[0]["status"] != "mission" and (p["working"] or same[0]["status"] != "companion") and (p["working"] or p["sure"] or p["percent"]):
                same[0]["status"] = "working" if p["working"] else "spare"  # moved since last time
                same[0].pop("doubt", None)
        return True

    def _trusted(self, button):
        right, wrong = self.presses.get(button, (0, 0))
        return right >= PRESS_SURE and right >= 4 * wrong

    def _other_one(self, p):
        """You left a droid where it was, and now one just like it is doing something else: there are two of them.
        Or a better version of your companion turns up right after you paid upgrade chips: that is the same droid."""
        if p["percent"] or p["type"] == "protocol":
            return False
        now, same = self.clock(), self._same_as(p)
        if len(same) == 1 and same[0]["status"] in ("working", "spare") and not p.get("companion"):
            d = same[0]
            if (d["status"] == "working") != bool(p["working"]) and now - self._stayed.get(d["id"], -STAY_TIME) < STAY_TIME:
                self._add_seen(p)
                return True
        if not same and not p["working"] and self._chips_paid and now - self._chips_paid < UPGRADE_TIME:
            tier = c.VARIANTS.index
            old = next((d for d in self.droids if d["name"] == p["name"] and d["status"] == "companion" and tier(d["variant"]) < tier(p["variant"])), None)
            if old:
                old.update(variant=p["variant"], income=p["income"] or c.income_of(p["name"], p["variant"]), bonus=None, seen=now, confirmed=True)
                self._chips_paid = None
                return True
        return False

    def see_press(self, p, button, mouse=None):
        """A panel closed with the mouse on this button. That may also be a mouse at rest and the Escape key, so the
        game has to bear out a few guesses before the list follows them. Returns what the droid should be doing now."""
        with self.lock:
            self._press = None
            o = self._last_opened
            if mouse and o and not self.visiting:
                x, y = mouse
                near = 0.53 < x < 0.72 and 0.17 < y < 0.74 or 0.22 < x < 0.48 and y > 0.74  # the buttons; the two companion places
                if near:
                    self._stayed.pop(o["id"], None)
                else:
                    self._stayed[o["id"]] = self.clock()
            if self.scanning or self._walking or self.visiting or self.place == "other":
                return None
            to = {"WORK": "working", "LOUNGE": "spare", "RETURN": "spare"}.get(button)
            same = [d for d in self._same_as(p) if (d["status"] == "working") == bool(p["working"]) and d["status"] in ("working", "spare", "companion")]
            d = next(iter(sorted(same, key=lambda d: -d.get("seen", 0))), None)
            if not to or not d or d["status"] == to:
                return None
            self._press = {"id": d["id"], "button": button, "was": d["status"], "to": to, "at": self.clock(), "work": p["work"],
                           "protocol": p["type"] == "protocol", "percent": bool(p["percent"]), "acted": False}
            self.last_press = {"name": d["name"], "variant": d["variant"], "button": button, "at": self.clock(), "right": None}
            if self._trusted(button):
                self._press["acted"] = True
                self._move(d, to)
            return to

    def _move(self, d, to):
        was, d["status"] = d["status"], to
        d["seen"] = self.clock()
        if (was == "working") != (to == "working") and d["type"] != "protocol":
            self._plain_seen, self._fresh, self._recheck = [], False, True
            if self.base:
                self.base = [min(self.base[1], max(0, self.base[0] + (1 if to == "working" else -1))), self.base[1]]
        self.save()

    def _judge_press(self, p):
        """What the game shows next tells whether the last guess was right."""
        x = self._press
        d = x and next((d for d in self.droids if d["id"] == x["id"]), None)
        if not d or self.clock() - x["at"] > PRESS_WAIT:
            self._press = None
            return
        right, change = None, (x["to"] == "working") - (x["was"] == "working")
        if p:
            self._press = None  # whatever comes after this panel may be its doing
            if d in self._same_as(p):
                right = p["working"] == (x["to"] == "working") if change else None
            elif change and p["work"] and x["work"] and (p["type"] == "protocol", bool(p["percent"])) == (x["protocol"], x["percent"]):
                right = p["work"][0] - x["work"][0] == change
        if right is None:
            return
        self._press = None
        n = self.presses.setdefault(x["button"], [0, 0])
        n[0 if right else 1] += 1
        self.last_press["right"] = right
        if x["acted"] and not right and d["status"] == x["to"]:
            self._move(d, x["was"])
        elif right and not x["acted"] and d["status"] == x["was"]:
            self._move(d, x["to"])  # borne out, so it counts even for a button that is still being checked
        self.save()

    def _see_swap(self, p):
        """You take a droid out of its slot and the base is as full as before: the one you had just opened, of the
        same type and not at work, went in. A protocol droid's panel counts the protocol slots too, so this holds there as well."""
        now, full = self.clock(), bool(p["work"]) and p["work"][0] == p["work"][1]
        mine = self._same_as(p)
        if not mine or len(mine) > 1 and (p["variant"] != "Kyber" or p["percent"]):
            return
        recent = lambda d: self._shown.get(d["id"], (0, ""))
        at_work = [d for d in mine if d["status"] == "working"]
        resting = [d for d in mine if d["status"] in ("spare", "companion")]
        out = [d for d in at_work if recent(d)[1] == "in" and now - recent(d)[0] < SWAP_TIME]
        # Of twins, the panel tells which one this is only by whether it is at work.
        d = (at_work or resting or mine)[0] if p["working"] else (out or resting or mine)[0]
        was = self._shown.get(d["id"])
        if p["working"]:
            self._shown[d["id"]] = (now, "in", full)
            return
        if was and was[1] == "in" and was[2] and full and now - was[0] < SWAP_TIME:
            self._swapped_out(d)
            if len(mine) > 1:
                d["status"] = "spare"
        elif was and (was[1] != "out" or now - was[0] > SWAP_TIME):
            self._shown[d["id"]] = (now, "rest", full)

    def _swapped_out(self, d):
        """This one just left its slot in a full base. Which of those you looked at took its place?"""
        now = self.clock()
        new = [o for o in self.droids if o is not d and o["type"] == d["type"] and o["status"] in ("spare", "companion")
               and (x := self._shown.get(o["id"])) and now - x[0] < SWAP_TIME
               and (x[1] == "rest" or x[1] == "out" and self.value(o) > self.value(d))]  # moved on to a weaker one's slot
        if len(new) > 1:  # nobody swaps in a weaker one; then the one you looked at last
            better = [o for o in new if self.value(o) > self.value(d)]
            new = sorted(better, key=lambda o: (o["status"] != "companion", -self._shown[o["id"]][0]))[:1]
        if new:
            new[0].update(status="working", seen=now)
            self._shown[new[0]["id"]] = (now, "in", True)
        self._shown[d["id"]] = (now, "out", True)

    def _same_as(self, p):
        """Listed droids this panel could belong to. Kyber droids can be activated, each to its own strength, so
        two with different incomes are two droids, unless one was a plain Kyber until now."""
        same = [d for d in self.droids if (d["name"], d["variant"]) == (p["name"], p["variant"])]
        if p["variant"] != "Kyber" or not p["income"] or not same or same[0]["percent"]:
            return same
        exact = [d for d in same if d["income"] and abs(d["income"] / p["income"] - 1) < 0.015]
        plain = c.income_of(p["name"], "Kyber")
        if exact and not p["working"] and p["income"] >= plain * 1.5 and all(d["status"] == "working" for d in exact):
            # Yours is at work and this one rests. If you just got a plain one, that one was activated: a twin.
            new = [d for d in same if d["status"] != "working" and d["income"] and d["income"] < plain * 1.5
                   and d.get("panel", 0) > self.clock() - NEW_TIME]
            if new and not any(self._shown.get(d["id"], (0, ""))[1] in ("in", "out") and self.clock() - self._shown[d["id"]][0] < SWAP_TIME for d in exact):
                return new[:1]
        if exact:
            return exact
        if p["income"] < plain * 1.5:
            return []
        fresh = [d for d in same if not d["income"] or d["income"] < plain * 1.5]
        return sorted(fresh, key=lambda d: (d["status"] == "working") != bool(p["working"]))[:1]

    def _see_station(self, p, game_in_view=False):
        """What a protocol droid does at its station. The panel gives the size of the boost, not the section."""
        if not p:
            self._closed = self._closed or game_in_view
            return False
        ident = (p["name"], p["variant"])
        again = self._closed and self._opened == ident  # this droid's panel, closed and opened once more
        self._closed, self._opened = False, ident
        if p["type"] != "protocol":
            return False
        slots = self.slots("protocol")
        if p["work"] and self.base:  # with every slot in the base taken, the protocol ones are too
            self.protocol_busy = slots if p["work"][0] == p["work"][1] else min(slots, max(0, p["work"][0] - self.base[0]))
        same = [d for d in self.droids if (d["name"], d["variant"]) == ident]
        if not same:
            return False
        at_work = [d for d in self.droids if d["type"] == "protocol" and d["status"] == "working"]
        d = next((d for d in same if d["status"] == "working" and bool(d.get("craft")) == bool(p.get("craft"))), same[0])
        if p["working"] and again and p["work"] and p["work"][0] == p["work"][1] and len(at_work) < slots and any(o in at_work for o in same):
            # The game counts more protocol droids at work than listed, so this was its twin, not the same one again.
            d = self.add(p["name"], p["variant"], p["income"], None, "protocol", "working")
            d["assumed"] = True
            self._tick([d])
        elif len(at_work) > slots:  # another one turned up, so a twin that was only assumed is not there
            wrong = next((o for o in at_work if o.get("assumed") and o is not d), None)
            self.droids = [o for o in self.droids if o is not wrong]
        d["boost"], d["craft"] = p.get("boost"), p.get("craft")
        if d["craft"]:
            d["station"] = "crafting"
        elif not d["boost"] or d.get("station") == "crafting":
            d["station"] = None
        if d["boost"] and not d.get("station"):  # only one section left without a boost: it must be there
            free = [k for k in c.TYPES[:3] if self.boost(k) == 1]
            if len(free) == 1:
                d["station"] = free[0]
        return True

    def station_rate(self):
        """Upgrade chips a minute: what the station's sign says, or what the droid in it should make."""
        d = next((d for d in self.droids if d["status"] == "chips"), None)
        return self.chips or (c.chip_rate(d["name"], d["variant"]) if d else None)

    def chip_station(self):
        """Your best droids for the chip station. One at work would cost you its credits, so those that earn least come first."""
        gone, here = self._gone(), next((d for d in self.droids if d["status"] == "chips"), None)
        can = [d for d in self.droids if d["id"] not in gone and not d.get("doubt") and not d["percent"] and d["type"] != "protocol" and d["status"] != "mission"]
        cost = lambda d: self.real(self.effect(d)) if d["status"] == "working" else 0
        rows, had = [], set()
        for d in sorted(can, key=lambda d: (-c.chip_rate(d["name"], d["variant"]), cost(d), self.value(d))):
            if (d["name"], d["variant"]) not in had:  # one of each will do
                had.add((d["name"], d["variant"]))
                rows.append({**{k: d[k] for k in ("id", "name", "variant", "type")}, "rate": c.chip_rate(d["name"], d["variant"]), "cost": cost(d),
                             "here": d is here, "at": self.whereabouts(d)})
        free = [r for r in rows if not r["cost"]]
        return {"rate": self.station_rate(), "known": bool(here), "rows": rows[:6], "free": free[0] if free and free[0] not in rows[:6] else None}

    def _see_chips(self, sign, panel):
        """The droid in the chip station isn't named on its sign: it is the one whose panel is opened
        right by the sign and whose rarity and version make that many chips."""
        now, changed = self.clock(), False
        if panel and not panel["percent"] and not panel["bonus"] and panel["type"] != "protocol":
            self._last_panel = (now, panel["name"], panel["variant"])
        listed = lambda name, variant: next((d for d in self.droids if (d["name"], d["variant"]) == (name, variant) and (
            d["status"] in ("spare", "chips") or d["status"] == "working" and d["bonus"] == 0)), None)
        here = next((d for d in self.droids if d["status"] == "chips"), None)
        beside = self._last_panel if self._last_panel and now - self._last_panel[0] <= 25 else None
        if sign:
            last, self._chip_look = self._chip_look, (now, sign)
            if last and last[1] == sign and now - last[0] < 600 and sign != self.chips:  # two looks agree
                fresh, self.chips, changed = self.chips is None, sign, True
                new = beside and sign in c.chip_rates_of(*beside[1:]) and listed(*beside[1:])
                if here and not fresh and new and new is not here:  # another droid was put in just now
                    self._to_chips(new)
                    here = new
                if here and sign not in c.chip_rates_of(here["name"], here["variant"]):  # it can't be that one any more
                    here["status"], here = "spare", None
        if beside and self._chip_look and now - self._chip_look[0] <= 25 and self._chip_look[1] in c.chip_rates_of(*beside[1:]):
            d = listed(*beside[1:])
            # Someone may open any panel while passing the sign, so it takes two visits, and a droid
            # already there that makes what the sign says stays.
            fits = here and self._chip_look[1] in c.chip_rates_of(here["name"], here["variant"])
            if d and d["status"] != "chips" and not fits:
                first = self._chip_votes.setdefault(d["id"], now)
                if now - first >= 30:
                    self._to_chips(d)
                    self.chips, self._chip_votes, changed = self._chip_look[1], {}, True
        return changed

    def _to_chips(self, d):
        for o in self.droids:
            if o["status"] == "chips":
                o["status"] = "spare"
        d["status"], d["seen"] = "chips", self.clock()

    def set_station(self, droid_id, station):
        """Tell the app which section a protocol droid stands at; one droid per section."""
        with self.lock:
            d = next((d for d in self.droids if d["id"] == droid_id and d["type"] == "protocol"), None)
            if not d or station not in (None, *c.TYPES[:3]):
                return
            for o in self.droids:
                if station and o.get("station") == station:
                    o["station"] = None
            d["station"] = station
            self.save()

    def boost(self, kind):
        """Credits in a section are multiplied by the protocol droid at its station."""
        return next((d["boost"] for d in self.droids if d["type"] == "protocol" and d["status"] == "working"
                     and d.get("station") == kind and d.get("boost")), 1)

    def _add_seen(self, p):
        d = self.add(p["name"], p["variant"], p["income"], p["percent"], p["type"],
                 "companion" if p.get("companion") else "working" if p["working"] else "spare", p["bonus"])
        d["confirmed"] = True

    def new_walk(self):
        """A fresh walk replaces what earlier ones saw, so sold droids stop being offered."""
        with self.lock:
            self.rescan = None
            self._sightings, self._away, self._near = {}, {}, {}
            self._walking, self._looks, self._walk_start = True, [], self.clock()
            if not self.scanning:
                self._before_scan = [dict(d) for d in self.droids]  # for the names already confirmed
            self.save()

    def finish_walk(self):
        """All pictures of a walk are read: put what was seen on the list, without asking."""
        with self.lock:
            if not self._walking:
                return
            self._walking = False
            for u in self.unlisted():
                self._add_from_walk(u)
            # Now that every droid is known, half-read labels from early in the walk make sense too.
            self._near = {}
            for incomes, found in self._looks:
                self._see_neighbours(incomes, found)
            looks, self._looks = [look for look, _ in self._looks], []
            self._drop_lookalikes()
            self._settle_guesses()
            keys = [[o.split("~") for o in k.split("|")] for k in self._sightings]
            if len(keys) >= 5:  # otherwise it was hardly a walk and proves nothing
                missed = [d for d in self.droids if d["status"] == "working" and not d["percent"] and d["type"] != "protocol"
                          and d.get("seen", 0) < self._walk_start  # no panel opened during the walk either
                          and not (d["bonus"] == 0 and any(c.shows_as(d["income"], v) for look in looks for v in look))
                          and not any([d["name"], d["variant"]] in options for options in keys)]
                # The list should be what the walk saw. But if the walk explains little of the base's
                # income, only part of the base was visited, and the rest is still there.
                rest = self._plain_total() - sum(self.value(d) for d in missed)
                # And never let a walk through part of it turn a list that fits into one that doesn't.
                total = self.rest_income or rest
                fits_better = abs(total - rest) <= max(abs(total - self._plain_total()), self._slack() if self.rest_income else 0)
                if rest >= 0.8 * total and (fits_better or self.scanning):
                    self.droids = [d for d in self.droids if not any(d is m for m in missed)]
                self._drop_doubles()
                self._add_twins()
                self._settle_guesses()  # the sections are fuller now
                self.finish_scan()  # a full walk is all a fresh start needs
            self.save()

    def _drop_lookalikes(self):
        """Never list more droids for one number than were seen at once, if a name is only assumed."""
        for k, s in self._sightings.items():
            alike = [d for d in self.droids if d["status"] == "working" and f"{d['name']}~{d['variant']}" in k.split("|")]
            if "|" not in k or len({d["name"] for d in alike}) < 2 or alike[0]["percent"]:
                continue
            extra = len(alike) - s["count"]
            for d in [d for d in alike if not d.get("confirmed")][:max(0, extra)]:
                self.droids = [o for o in self.droids if o is not d]

    def _add_twins(self):
        """Two of the same droid in different places are never in one picture. Add the second when the
        Iconics show the list is short by at least its income and it was seen among two separate groups."""
        if not self.rest_income:
            return
        iconic = {k for k in self._near if "percent" in c.DROIDS[k.split("~")[0]]}
        for d in sorted((d for d in self.droids if d["status"] == "working" and not d["percent"]),
                        key=self.value, reverse=True):
            key = next((k for k in self._near if f"{d['name']}~{d['variant']}" in k.split("|")), None)
            count = sum((o["name"], o["variant"], o["status"]) == (d["name"], d["variant"], "working")
                        for o in self.droids)
            left_over = self.rest_income - self._plain_total() - self.value(d)
            if not key or count > 1 or left_over < -0.01 * self.value(d) or (left_over > self._slack() and not self.scanning):
                continue
            left, groups = set(self._near[key]) - iconic, 0
            while left:
                groups, todo = groups + 1, [left.pop()]
                while todo:
                    nexts = left & set(self._near.get(todo.pop(), {}))
                    left -= nexts
                    todo += nexts
            if groups > 1:
                self.add(d["name"], d["variant"], bonus=d["bonus"], status="working")

    def _drop_doubles(self):
        """If the list earns clearly more than the Iconics say the base does, some droid was counted
        twice or has left. Suspects are those the walk didn't see that many of."""
        if not self.rest_income:
            return
        left = {k: s["count"] for k, s in self._sightings.items()}
        suspects = []
        for d in self.droids:
            if d["status"] == "working" and not d["percent"] and d["bonus"] != 0:
                k = next((k for k in left if f"{d['name']}~{d['variant']}" in k.split("|") and left[k] > 0), None)
                if k:
                    left[k] -= 1
                else:
                    suspects.append(d)
        for d in sorted(suspects, key=self.value, reverse=True):
            over = self._plain_total() - self.rest_income
            if over > 0.01 * self.rest_income and self.value(d) <= over + 0.01 * self.rest_income:
                d["status"], d["doubt"] = "spare", True

    def _add_from_walk(self, u):
        # Every option earns the same, so income is right whichever is picked; the name is a guess.
        have = {d["name"] for d in self.droids}
        iconic = "percent" in c.DROIDS[u["options"][0]["name"]]
        options = [o for o in u["options"] if not (iconic and o["name"] in have)]
        busy = lambda o: sum(d["type"] == o["type"] and d["status"] == "working" for d in self.droids)
        options.sort(key=lambda o: busy(o) - self.slots(o["type"]))  # likeliest where there is most room
        # A name confirmed by a panel before a fresh start still settles which of the options it is.
        known = {(d["name"], d["variant"]) for d in self._before_scan if d.get("confirmed")}
        options.sort(key=lambda o: (o["name"], o["variant"]) not in known)
        sure = not iconic and sum((o["name"], o["variant"]) in known for o in options) == 1
        for i in range(u["missing"]):
            if not options:
                return
            o = options.pop(0) if iconic else options[0]
            d = self.add(o["name"], o["variant"], bonus=self._sightings[u["key"]]["bonus"],
                         status="mission" if u["income"] is None else "working")
            if len(u["options"]) > 1 and not sure:
                d["guess"] = [[x["name"], x["variant"]] for x in u["options"]]

    def _follow_hive(self, labels):
        """The Hive Mind level is the number of regular droids at work, so it moves with each slot. If nothing over anyone's
        head fits the old share but a nearby one fits in two looks, switch to it."""
        if not labels or not self.hive_share:
            return
        if any(c.identify(l["income"], l["bonus"], self.hive_share) for l in labels):
            self._new_share = None
            return
        for l in labels:
            for share in (l["bonus"] / l["income"], l["bonus"] / l["income"] / 2):
                # It must fit a droid on the list (once there is one): in someone else's base nothing should change.
                fits = c.identify(l["income"], l["bonus"], share)
                if abs(share / self.hive_share - 1) < 0.2 and fits and (
                        self._at_work(f"{n}~{v}" for n, v in fits)
                        or not any(d["status"] == "working" and not d["percent"] for d in self.droids)):
                    if self._new_share and abs(share / self._new_share - 1) < 0.01:
                        self._set_hive(share)
                        self._new_share = None
                        self.save()
                    else:
                        self._new_share = share
                    return

    def _see_owner(self, owner, panel):
        """The board with the owner's name settles whose base this is. So does the panel of a droid at work: only
        your own droids have one."""
        if owner and owner["me"]:
            self._me = owner["me"]
        board = owner and owner["board"]
        if board and self._me:
            mine = difflib.SequenceMatcher(None, board, self._me).ratio() > 0.75
        elif panel and panel["working"]:
            mine = True
        else:
            return
        self._marks = {}
        if self.visiting is not (not mine):  # a clear sign beats what you said earlier
            self.visiting = None
        self.place = "mine" if mine else "other"

    def _see_place(self, labels):
        """Whose base is this? In yours most numbers belong to droids on your list. In another one they are the
        numbers of real droids at work that you don't have. During a scan it is yours, whatever the list says."""
        if self._walking or self.scanning:
            self.place, self._marks = "mine", {}
            return
        crew = [d for d in self.droids if d["status"] == "working" and not d["percent"] and d["type"] != "protocol" and (d["income"] or 0) >= 1000]
        if len(crew) < 4:  # a base that was just started over says nothing
            self.place, self._marks = None, {}
            return
        now = self.clock()
        digits = lambda v: f"{v:.0f}".rstrip("0")
        known = {digits(d["income"]) for d in self.droids if d["income"]}
        shares = [total * s for total in (self.rest_income, self._plain_total()) if total for s in (0.15, 0.25)]
        for l in labels:
            v = l["income"]
            if not c.telling(v):
                continue
            mine = [d["id"] for d in crew if c.shows_as(d["income"], v) or abs(d["income"] / v - 1) < 0.0011]
            if mine:
                self._marks[mine[0]] = now
                continue
            if any(0.6 < v / s < 1.6 for s in shares) or any(c.shows_as(d["income"], v) for d in self.droids if d["income"]):
                continue
            own = digits(v)  # one of yours with a digit lost or misread
            if any(min(len(own), len(k)) >= 3 and (own.endswith(k) or k.endswith(own) or len(own) == len(k) > 3 and sum(
                    a != b for a, b in zip(own, k)) == 1) for k in known):
                continue
            self._odd[v] = (now, bool(l.get("pile")) or self._odd.get(v, (0, False))[1])
            level = l["bonus"] and not l.get("loose") and any(c.identify(v, l["bonus"], n * LEVEL_SHARE) for n in range(1, 40))
            if level or l.get("pile") and c.identify_plain(v):
                self._marks[v] = now
        self._marks = {k: at for k, at in self._marks.items() if now - at < PLACE_TIME}
        self._odd = {v: x for v, x in self._odd.items() if now - x[0] < PLACE_TIME}
        mine = sum(isinstance(k, str) for k in self._marks)
        strange = len(self._marks) - mine
        if not mine and self._other_iconics():
            strange += 3
        if strange >= 3 and strange >= 3 * mine:
            self.place = "other"
        elif mine >= 2 and mine > strange:
            self.place = "mine"
        if self.visiting is not None and mine >= 3 and not strange:  # surely home, so the app can judge for itself again
            self.visiting = None

    def _other_iconics(self):
        """Two Iconics earn 15% and 25% of their base. A pair like that which doesn't fit your total is not yours."""
        if not self.rest_income or self.clock() - self._own_at < 2 * PLACE_TIME:
            return False
        return any(abs(low / 0.6 / high - 1) < max(0.0003, c.rounding(high) if high >= 1e6 else 0) and (high < 1e6 or a[1] or b[1])
                   for low, a in self._odd.items() for high, b in self._odd.items() if low < high and low >= 5000 and not 0.6 < high / 0.25 / self.rest_income < 1.6)

    def _elsewhere(self):
        """Is this someone else's base, or does it start to look like one? Then nothing here is yours."""
        if self.visiting is not None:
            return self.visiting
        mine = sum(isinstance(k, str) for k in self._marks)
        return self.place == "other" or len(self._marks) - mine >= 2 and len(self._marks) > 2 * mine

    def set_place(self, at):
        """You say it yourself: other, mine, or let the app work it out."""
        with self.lock:
            self.visiting, self.place, self._marks = {"other": True, "mine": False}.get(at), at if at in ("mine", "other") else None, {}

    def _apart(self, labels):
        """Two droids one above the other look like one with a bonus. Unless the bonus fits, those are two."""
        out = []
        for l in labels:
            two = l.get("loose") and not c.identify(l["income"], l["bonus"], self.hive_share) and (c.identify_plain(l["bonus"]) or any(
                d["income"] and c.shows_as(d["income"], l["bonus"]) for d in self.droids))
            out += [{"income": l["income"], "bonus": None}, {"income": l["bonus"], "bonus": None}] if two else [l]
        return out

    def _see_labels(self, labels, missions):
        """Count droids by the numbers over their heads: seeing two at once proves there are two."""
        labels = self._apart(labels)
        self._see_place(labels)
        if self._elsewhere():
            return
        plain = [l["income"] for l in labels if l["bonus"] is None]
        known = self._see_plain([l for l in labels if l["bonus"] is None])
        labels = [l for l in labels if l["bonus"]]
        self._follow_hive(labels)
        found = {}
        for l in labels:
            # The coin icon is sometimes read as an extra first digit: 7662/s for 662/s.
            for income in (l["income"], float(f"{l['income']:.0f}"[1:] or 0)):
                fits = c.identify(income, l["bonus"], self.hive_share)
                if fits:
                    k = "|".join(sorted(f"{n}~{v}" for n, v in fits))
                    found.setdefault(k, []).append((income, l["bonus"]))
                    break
        own = [d for k in found for d in self._at_work(k.split("|"))]
        for d in own:
            d["seen"] = self.clock()
        for k in found:
            alike = self._at_work(k.split("|"))
            if len(alike) <= len(found[k]):  # otherwise it is not clear which of them this was
                self._tick(alike)
        self._see_iconics(plain, found, bool(own) or known)
        over_heads = set(found)
        for m in missions:
            # A mission sign names a droid whose number may be in view as well: that is still one droid.
            if f"{m['name']}~{m['variant']}" not in over_heads:
                found.setdefault(f"{m['name']}~{m['variant']}", []).append((None, None))
            self._away[f"{m['name']}~{m['variant']}"] = True
        incomes = plain + [l["income"] for l in labels]
        if self._walking:
            self._looks.append((incomes, found))
        self._see_neighbours(incomes, found)
        for k, seen in found.items():
            if k in self._away or seen[0][1]:
                self._wake(k, len(seen))
            s = self._sightings.setdefault(k, {"count": 0, "income": seen[0][0], "bonus": seen[0][1]})
            s["looks"] = s.get("looks", 0) + 1
            if len(seen) > s["count"]:
                s["count"] = len(seen)
                self.save()

    def _see_plain(self, labels):
        """Numbers without a Hive Mind bonus. One that fits a droid on the list shows it is still there, and a
        credit pile under it that it is at work. True if a droid of yours that works was among them."""
        now, own, strange, resting, sections = self.clock(), False, [], [], set()
        self._see_pairs(labels)
        for l in labels:
            v = l["income"]
            if not c.telling(v):
                continue
            # Panels cut the last digit off where labels round it. The coin is sometimes read as an extra first digit.
            for v in (v, float(f"{v:.0f}"[1:] or 0)):
                fits = [d for d in self.droids if d["income"] and not d["percent"] and v
                        and (c.shows_as(d["income"], v) or abs(d["income"] / v - 1) < 0.0011)]
                if fits or not c.telling(v):
                    break
            busy = [d for d in fits if d["status"] == "working"]
            own = own or bool(busy)
            if not fits:
                strange.append(l)
                continue
            if len({(d["name"], d["variant"]) for d in fits}) > 1:
                continue
            here = busy or fits
            if busy:
                sections.add(busy[0]["type"])
            if len(here) == 1:
                here[0]["seen"] = now
                self._tick(here)
            if not busy and fits[0]["status"] == "spare":
                resting.append((max(fits, key=lambda d: d.get("seen", 0)), bool(l.get("pile"))))
        for d, pile in resting:
            # Collecting takes the pile away, but droids at work also stand among others of their type.
            first, looks, piles, beside = self._piles.get(d["id"], (now, 0, 0, 0))
            looks, piles, beside = looks + 1, piles + pile, beside + (d["type"] in sections)
            self._piles[d["id"]] = (first, looks, piles, beside)
            if now - first >= (3 if self._walking else 10) and (piles >= 2 or beside >= 2 or piles and looks >= 4):
                self._start_work(d)
        if own:
            self._own_at = now
        for l in strange:
            self._see_stranger(l, now, now - self._own_at < 20)  # you can't have left your base since
        return own

    def _see_pairs(self, labels):
        """Two of the same number in one picture: maybe twins at work side by side. The books decide later."""
        now = self.clock()
        for v in {l["income"] for l in labels}:
            count = sum(l["income"] == v for l in labels)
            fits = [d for d in self.droids if d["status"] == "working" and d["income"] and not d["percent"]
                    and d["type"] != "protocol" and d["income"] >= 1000 and c.shows_as(d["income"], v)]
            if count < 2 or len({(d["name"], d["variant"]) for d in fits}) != 1:
                continue
            k = (fits[0]["name"], fits[0]["variant"], v)
            most, looks, last = self._pairs.get(k, (0, 0, 0))
            if now - last > PAIR_TIME:
                most = looks = 0
            self._pairs[k] = (max(most, count), looks + 1, now)

    def _missing_twin(self, gap):
        """A droid seen side by side with its double, while the list has one and the base earns more than it says."""
        for (name, variant, v), (most, looks, last) in self._pairs.items():
            same = [d for d in self.droids if (d["name"], d["variant"]) == (name, variant) and d["income"] and c.shows_as(d["income"], v)]
            work = [d for d in same if d["status"] == "working"]
            if looks < 3 or self.clock() - last > PAIR_TIME or not 0 < len(work) < most or not self._room(work[0]["type"]):
                continue
            if self.value(work[0]) > gap + self._slack():
                continue
            rest = [d for d in same if d["status"] == "spare"]
            if rest:
                rest[0].update(status="working", seen=last)
            else:
                self.add(name, variant, work[0]["income"], bonus=work[0]["bonus"], status="working")
            self.save()
            return True
        return False

    def _put_back(self, gap):
        """A droid whose panel you had open while it rested, and that explains the whole difference by itself: you
        took it out and put it back, or put it in without the app seeing it."""
        if gap <= 3 * self._slack() or not self.base or self.base[0] != self.base[1]:
            return False
        fits = [d for d in self.droids if d["status"] in ("spare", "companion") and d["income"] and not d["percent"]
                and d["type"] != "protocol" and self._room(d["type"]) and abs(self.value(d) - gap) <= self._slack()
                and self.clock() - self._shown.get(d["id"], (0, ""))[0] < PAIR_TIME]
        if len(fits) != 1:
            return False
        fits[0]["status"] = "working"
        self.save()
        return True

    def _iconic_back(self):
        """Iconics add nothing to the total, so the books can't miss one. But if the base is full, the books fit
        and exactly as many slots are unaccounted for as you have resting Iconics that could fill them, they do."""
        if not self.base or self.base[0] != self.base[1]:
            return
        out = [d for d in self.droids if d["status"] == "spare" and d["percent"] and d["type"] != "protocol" and self._room(d["type"])
               and self._shown.get(d["id"], (0,))[1:] != ("rest", True)]  # not one you saw resting beside a full base
        if out and len(out) == self._unlisted_count():
            for d in out:
                d["status"] = "working"
            self.save()

    def _room(self, kind):
        return sum(d["type"] == kind and d["status"] == "working" for d in self.droids) < self.slots(kind)

    def _see_stranger(self, l, now, own):
        """A number nobody on the list has. If it stays around in your base and fits just one droid, that one is
        yours. Droids on the conveyor pass by once, and Iconics earn a share of the total instead."""
        v = l["income"]
        if len(self._heads) > 400:
            self._heads = {k: h for k, h in self._heads.items() if now - h["last"] < 1800}
        h = self._heads.setdefault(v, {"first": now, "last": now, "looks": 0, "own": 0, "piles": 0})
        if now - h["last"] > 3600:
            h.update(first=now, looks=0, own=0, piles=0)
        h["last"], h["looks"], h["own"], h["piles"] = now, h["looks"] + 1, h["own"] + own, h["piles"] + bool(l.get("pile"))
        if h["looks"] < (2 if self._walking else 3) or not h["piles"] or not (h["own"] or self._walking) or (
                now - h["first"] < 60 and not self._walking) or self._iconic_share(v):
            return
        options = c.identify_plain(v)
        if len(options) == 1:
            name, variant = options[0]
            d = self.add(name, variant, v, status="spare")
            self._start_work(d)
            self._tick([d])
            del self._heads[v]

    def _iconic_share(self, v):
        if self.rest_income and any(abs(v / (self.rest_income * s) - 1) < max(0.002, c.rounding(v)) for s in (0.15, 0.25)):
            return True
        return any(abs(v * k / w - 1) < max(0.0003, c.rounding(v), c.rounding(w)) for w in self._heads for k in (0.6, 1 / 0.6))

    def _start_work(self, d):
        """It is at work. If its section is now fuller than it can be, the one not seen for longest made room."""
        d["status"], d["seen"] = "working", self.clock()
        d.pop("doubt", None)
        self._piles.pop(d["id"], None)
        mates = [o for o in self.droids if o["type"] == d["type"] and o["status"] == "working"]
        rest = [o for o in mates if o is not d and not o["percent"]]
        if len(mates) > self.slots(d["type"]) and rest:
            min(rest, key=lambda o: o.get("seen", 0))["status"] = "spare"
        self.save()

    def _forget_gone(self):
        """Spares that can't be in your lounge any more were sold or fused; after a few hours they leave the list.
        Legendary and better stay, since later rebirths ask for those."""
        gone = self._gone()
        self.droids = [d for d in self.droids if d["id"] not in gone or self._played(d) < FORGET or d["percent"]
                       or d["type"] == "protocol" or c.RARITIES.index(d["rarity"]) >= c.RARITIES.index("Legendary")]

    def _see_neighbours(self, incomes, found):
        """Remember who stands near whom, to be able to say where a droid is."""
        here = [k for k, seen in found.items() if seen[0][0] is not None]
        for k, s in self._sightings.items():  # known ones whose bonus was smudged this time
            if k not in here and s["income"] in incomes:
                here.append(k)
        for d in self.droids:  # spare droids show their income without a bonus
            k = f"{d['name']}~{d['variant']}"
            if d["status"] == "spare" and d["income"] and k not in here and any(
                    c.shows_as(d["income"], v) for v in incomes) and not any(
                    o["status"] == "working" and o["income"] == d["income"] for o in self.droids):
                here.append(k)
                d["seen"] = self.clock()
        for k in here:
            near = self._near.setdefault(k, {})
            for other in here:
                if other != k:
                    near[other] = near.get(other, 0) + 1

    def _neighbours(self, d):
        """Listed droids seen near this one, most often first."""
        ident, count = f"{d['name']}~{d['variant']}", {}
        for k, near in self._near.items():
            if ident in k.split("|"):
                for other, times in near.items():
                    names = other.split("|")
                    # Several Iconics share one number; only name one when there is no doubt which.
                    fits = {f"{o['name']}~{o['variant']}": o for o in self.droids
                            if o is not d and f"{o['name']}~{o['variant']}" in names and not o.get("doubt")
                            and (o["status"] == "working" or len(names) == 1)}
                    if len(fits) == 1:
                        (n, o), = fits.items()
                        count[n] = (times, o)
        return [o for _, o in sorted(count.values(), key=lambda x: -x[0])]

    def whereabouts(self, d):
        """What to look for in the game to find this droid."""
        ident = f"{d['name']}~{d['variant']}"
        # A working twin would be the one that was seen, so its place says nothing about a spare one.
        twin = d["status"] == "spare" and any((o["name"], o["variant"], o["status"]) == (
            d["name"], d["variant"], "working") for o in self.droids)
        share = (self.rest_income or self._plain_total()) * d["percent"] / 100 if d["percent"] else None
        return {"doing": d["status"], "type": d["type"], "working": d["status"] == "working", "income": share or d["income"],
                "bonus": d["bonus"] if d["status"] == "working" else None,
                "companion": d["status"] == "companion",
                "ago": self.clock() - d.get("seen", 0),
                "seen": not twin and any(ident in k.split("|") for k in self._near),
                "same": sum((o["name"], o["variant"], o["status"]) == (d["name"], d["variant"], d["status"])
                            for o in self.droids),
                "near": [{"name": o["name"], "variant": o["variant"], "type": o["type"]}
                         for o in ([] if twin else self._neighbours(d)[:2])]}

    def _settle_guesses(self):
        """Droids stand with their own kind, so the neighbours tell which of the options it is."""
        for d in self.droids:
            if not d.get("guess") or d["percent"]:
                continue
            kinds, listed = {}, {o["name"] for o in self.droids}
            key = next((k for k in self._near if f"{d['name']}~{d['variant']}" in k.split("|")), None)
            for other, times in self._near.get(key, {}).items():
                names = {o.split("~")[0] for o in other.split("|")}
                types = {c.DROIDS[o]["type"] for o in names & listed or names}
                if len(types) == 1:
                    kind = types.pop()
                    kinds[kind] = kinds.get(kind, 0) + times
            best = max(d["guess"], key=lambda g: (kinds.get(c.DROIDS[g[0]]["type"], 0), g == [d["name"], d["variant"]]))
            if not kinds:  # nobody stood near: pick the section with the most room left
                room = lambda kind: self.slots(kind) - sum(
                    o is not d and o["type"] == kind and o["status"] == "working" for o in self.droids)
                best = max(d["guess"], key=lambda g: (room(c.DROIDS[g[0]]["type"]), g == [d["name"], d["variant"]]))
            if not kinds or kinds.get(c.DROIDS[best[0]]["type"]):
                x = c.DROIDS[best[0]]
                d.update(name=best[0], variant=best[1], type=x["type"], rarity=x["rarity"])

    def _at_work(self, idents):
        """Listed working droids that answer to one of these name~variant pairs."""
        idents = set(idents)
        return [d for d in self.droids if d["status"] == "working" and f"{d['name']}~{d['variant']}" in idents]

    def _set_hive(self, share):
        """Everyone's bonus moves along with the Hive Mind level."""
        steps = share / LEVEL_SHARE
        if round(steps) and abs(steps / round(steps) - 1) < 0.004:
            share = round(steps) * LEVEL_SHARE
        for d in self.droids:
            if d["bonus"] and self.hive_share:
                d["bonus"] *= share / self.hive_share
        self.hive_share = share

    def _see_iconics(self, plain, found, own=False):
        """Iconics earn 15% or 25% of what the rest earn, so their numbers reveal that total.

        own: one of your other droids was recognised in the same look, so this is your base.
        """
        if own:
            now = self.clock()
            self._totals = [(at, v) for at, v in self._totals if now - at < 120] + [(now, v) for v in plain if v >= 1000]
        now = self.clock()
        self._plain_seen = [x for x in self._plain_seen if now - x[3] < 300][-299:] + [
            (set(v for v in plain if c.telling(v)), own or now - self._own_at < 20, own, now)]
        looks, near, mine, last = {}, {}, {}, {}
        for i, (look, is_near, is_own, _) in enumerate(self._plain_seen):
            for v in look:
                looks[v], last[v] = looks.get(v, 0) + 1, i
                near[v], mine[v] = near.get(v, 0) + is_near, mine.get(v, 0) + is_own
        # The last digit can flicker (104.86K, then 104.85K), so near-equal numbers vouch for each other.
        close = {v: [w for w in looks if abs(w / v - 1) < 0.00015] for v in looks}
        looks, near, mine = ({v: sum(count[w] for w in close[v]) for v in close} for count in (looks, near, mine))
        fits = []
        # One of each: both numbers are rounded, and both must repeat so chance can't pair them up.
        for low in looks:
            for high in looks:
                if (looks[low] >= (2 if self.rest_income else 3) and looks[high] >= 2
                        and abs(low / 0.6 / high - 1) < max(0.0003, c.rounding(high) if high >= 1e6 else 0)
                        and (not self.rest_income or near[low] or near[high])):
                    fits.append((max(last[low], last[high]), 1, low / 0.15))
        # Once the total is known, one Iconic is enough to see it move.
        shares = {d["percent"] / 100 for d in self.droids
                  if d["percent"] and d["status"] == "working" and d["type"] != "protocol"}
        if self.rest_income and shares:
            for v in looks:
                exact = v < 1e6 and len(f"{v:.0f}".rstrip("0")) >= 4
                if (mine[v] >= 2 or near[v] >= 2 and exact) and (v < 1e6 or not any(
                        abs(v / s / self.rest_income - 1) < 0.01 for s in shares)) and not self._own_number(v):
                    total = min((v / s for s in shares), key=lambda x: abs(math.log(x / self.rest_income)))
                    if 0.65 < total / self.rest_income < 1.5 and (mine[v] >= 2 or 0.8 < total / self.rest_income < 1.3):
                        fits.append((last[v], 0, total))
        if not fits and not self.rest_income and len(shares) == 1:
            # Your Iconics all earn the same share, so there is no pair to go by. A number seen again and again among your
            # own droids, that is none of theirs and close to that share of the list, is theirs.
            share, listed = min(shares), self._plain_total()
            first = [(looks[v], v / share) for v in looks if v >= 1000 and mine[v] >= 3 and looks[v] >= 4 and listed
                     and 0.75 < v / share / listed < 1.35 and not self._own_number(v)]
            if first:
                fits.append((0, 0, max(first)[1]))
        if fits:
            total = max(fits)[2]
            if not self.rest_income or abs(total - self.rest_income) > self._slack():
                self._moved = self.clock()
            self.rest_income, self._fresh, self._recheck = total, True, False
        elif self._recheck and self.rest_income and any(
                near[v] and abs(v / s / self.rest_income - 1) < c.rounding(v) and not self._own_number(v) for v in looks if v >= 1e6 for s in shares):
            self._fresh, self._recheck = True, False  # the base changed, but it still earns the same
        if not self.rest_income:
            return
        for share in (15.0, 25.0):
            hits = [v for v in plain if abs(v / (self.rest_income * share / 100) - 1) < max(0.002, c.rounding(v) if v >= 1e6 else 0)]
            if hits:
                names = sorted(n for n, d in c.DROIDS.items() if d.get("percent") == share)
                found["|".join(f"{n}~Default" for n in names)] = [(v, None) for v in hits]

    def _own_number(self, v):
        """Is this what one of your ordinary droids shows over its own head? Then it says nothing about the whole base."""
        return bool(c.identify_plain(v)) or any(d["income"] and c.shows_as(d["income"], v) for d in self.droids)

    def _slack(self):
        """How far the list may be off before it means something: labels only show two decimals."""
        step = 10 if self.rest_income * 0.15 < 1e6 else 10000
        return max(0.0004 * self.rest_income, 0.6 * step / 0.15)

    def _reconcile(self):
        """Keep the list in step with the base during normal play, using the total the Iconics show."""
        if self._walking or self.scanning:
            return
        self._overfull()
        if not self.rest_income:
            return
        listed = self._plain_total()
        if abs(listed - self._last_total) > self._slack():
            # The list changed, so older Iconic readings no longer say whether it is right.
            self._last_total, self._plain_seen, self._fresh, self._bad_since = listed, [], False, None
        gap = self.rest_income - listed
        if not self._fresh or abs(gap) <= self._slack():
            self._bad_since = None
            if self._fresh:
                self._iconic_back()
            return
        self._bad_since = self._bad_since or self.clock()
        if self._balance() or gap < 0 and self._passed_over(-gap):
            return
        if gap > 0 and (self._missing_twin(gap) or self._put_back(gap)):
            self._last_total = self._plain_total()  # only the list was wrong, so the Iconic reading still counts
            return
        close = lambda d, amount: abs(self.value(d) - amount) <= max(self._slack(), 0.003 * amount)
        regular = [d for d in self.droids if not d["percent"] and d["type"] != "protocol" and d["status"] != "chips"]
        if gap > 0:
            for u in self.unlisted():
                s = self._sightings[u["key"]]
                if s["bonus"] and s.get("looks", 0) >= 2 and s["income"] + s["bonus"] <= gap + self._slack():
                    self._add_from_walk({**u, "missing": 1})
                    self.save()
                    return
            # A spare that explains the difference went to work, with a Hive Mind bonus or (a few) without.
            if gap > 10 * self._slack():
                fits = [(d, bonus) for d in regular if d["status"] != "working" and d["income"] for bonus in (d["bonus"], 0)
                        if close(d, gap) and bonus is d["bonus"] or bonus == 0 and abs(d["income"] - gap) <= max(self._slack(), 0.003 * gap)]
                if len({(d["name"], d["variant"]) for d, _ in fits}) > 1:  # same income: it must be where there was room
                    room = lambda kind: sum(d["type"] == kind and d["status"] == "working" for d in self.droids) < self.slots(kind)
                    fits = [(d, bonus) for d, bonus in fits if room(d["type"])]
                if len({(d["name"], d["variant"]) for d, _ in fits}) == 1:
                    fits[0][0].update(status="working", bonus=fits[0][1])
                    self.save()
                    return
            # A second one of the same is never seen beside the first, but a big gap gives it away.
            fits = [d for d in regular if close(d, gap) and self.value(d) > 0.05 * self.rest_income]
            if len({(d["name"], d["variant"]) for d in fits}) == 1:
                resting = [d for d in fits if d["status"] != "working"]
                if resting:
                    resting[0]["status"] = "working"
                elif self.rest_income * 0.15 < 1e6:  # above that the total is too coarse to tell twins by
                    self.add(fits[0]["name"], fits[0]["variant"], fits[0]["income"], bonus=fits[0]["bonus"], status="working")
                self.save()
        else:
            # Someone left. Exactly one droid earning the difference, and not seen since, must be it.
            fits = [d for d in regular if d["status"] == "working" and close(d, -gap)]
            twins = len(fits) > 1
            fits = [d for d in fits if twins or d.get("seen", 0) < (self._moved or 0)]
            if len({(d["name"], d["variant"]) for d in fits}) == 1:
                fits[0]["status"] = "spare"
                self.save()

    def _exact(self, d):
        """What a droid at work adds to the base, to the last digit."""
        income = c.exact_income(d["name"], d["variant"], d["income"])
        if d["bonus"] is None:
            return self.worth(income, d["type"], d["variant"])
        weight = round(d["bonus"] / d["income"] / self.hive_share) if d["income"] and self.hive_share else 0
        return income * (1 + self.hive_share * weight)

    def _passed_over(self, over):
        """The list earns more than the base does, so some droid on it left. You weren't shown one for long, while you did see most
        of the others in its section: that one is no longer at work."""
        now = self.clock()
        if now - self._bad_since < 60:
            return False
        crew = [d for d in self.droids if d["status"] == "working" and not d["percent"] and d["type"] != "protocol"]
        for d in sorted(crew, key=lambda d: d.get("seen", 0)):
            mates = [o for o in crew if o["type"] == d["type"] and o is not d]
            fresh = sum(self._played(o) < UNSEEN / 2 for o in mates)
            if self._played(d) > UNSEEN and fresh >= 3 and fresh >= 0.6 * len(mates) and self._exact(d) <= over + self._slack():
                d["status"], self._bad_since = "spare", now
                self._last_total = self._plain_total()  # only the list was wrong, so the Iconic reading still counts
                self.save()
                return True
        return False

    def _balance(self):
        """The books: a full base earns exactly what its droids earn together. If the list does not add up, look
        for the smallest change that makes it do so to the last digits: a droid listed as resting or a twin that is
        at work, or one not seen for long that left. Only one that chance can't explain is taken over."""
        if not self.base or self.base[0] != self.base[1] or not self.rest_income or self.rest_income * 0.15 >= 1e6:
            return False
        regular = [d for d in self.droids if not d["percent"] and d["type"] != "protocol" and (d["income"] or 0) >= 1000]
        work = [d for d in regular if d["status"] == "working"]
        gap = self.rest_income - sum(self._exact(d) for d in self.droids if d["status"] == "working" and not d["percent"] and d["type"] != "protocol")
        if abs(gap) <= BOOKS or (self.rest_income, round(gap)) == self._balanced:
            return False
        self._balanced, now = (self.rest_income, round(gap)), self.clock()  # once for each new total is enough
        free = {k: self.slots(k) - sum(d["type"] == k and d["status"] == "working" for d in self.droids) for k in c.TYPES[:3]}
        moves, had = [], set()
        for d in sorted(regular, key=lambda d: d["status"] == "working"):
            twin = d["status"] == "working"
            k = (d["name"], d["variant"], d["income"], twin)
            if k not in had and d["status"] in ("working", "spare", "companion"):
                had.add(k)
                moves.append((self._exact(d), "twin" if twin else "join", d))
        moves += [(-self._exact(d), "left", d) for d in work if self._played(d) > STALE]
        for size in (1, 2, 3):
            tried, hits = 0, []
            for some in itertools.combinations(moves, size):
                need, ids = {}, [m[2]["id"] for m in some]
                if len(set(ids)) < len(ids):
                    continue
                for _, what, d in some:
                    need[d["type"]] = need.get(d["type"], 0) + (-1 if what == "left" else 1)
                if any(n > free[k] for k, n in need.items()):
                    continue
                tried += 1
                if abs(sum(m[0] for m in some) - gap) <= BOOKS:
                    hits.append(some)
            if len(hits) > 1:
                return False
            if hits:
                spread = max(m[0] for m in moves) * size
                if tried * 2 * BOOKS / spread > 0.1:
                    return False  # with so many ways to add up, one of them always fits
                for _, what, d in hits[0]:
                    if what == "twin":
                        self.add(d["name"], d["variant"], d["income"], status="working", bonus=d["bonus"])
                    else:
                        d["status"] = "spare" if what == "left" else "working"
                self.save()
                return True
        return False

    def _overfull(self):
        """One more droid listed as working than the base has at work: somebody made room for the last one.
        One Iconic label that fits the list without exactly one droid says who."""
        at_work = sum(d["status"] in ("working", "chips") and d["type"] != "protocol" for d in self.droids)
        if not self.base or at_work <= self.base[0]:
            self._over_since = None
            return
        now = self.clock()
        self._over_since = self._over_since or now
        if now - self._over_since > OVERFULL:  # nothing told who it was: the one not seen for the longest, in a section with too many first
            crowded = lambda d: sum(o["type"] == d["type"] and o["status"] == "working" for o in self.droids) > self.slots(d["type"])
            left = [d for d in self.droids if d["status"] == "working" and d["type"] != "protocol" and not d["percent"] and now - d.get("seen", 0) > OVERFULL]
            if left:
                max(left, key=lambda d: (crowded(d), -d.get("seen", 0)))["status"], self._over_since = "spare", None
                self._last_total = self._plain_total()
                self.save()
                return
        if at_work != self.base[0] + 1 or not self.rest_income:
            return
        shares = {d["percent"] / 100 for d in self.droids if d["percent"] and d["status"] == "working" and d["type"] != "protocol"}
        listed, now = self._plain_total(), self.clock()
        for at, v in reversed(self._totals):
            for total in (v / s for s in shares):
                if now - at > 120 or self._own_number(v) or abs(total - self.rest_income) <= self._slack():
                    continue
                fits = [d for d in self.droids if d["status"] == "working" and not d["percent"] and d["type"] != "protocol"
                        and self.value(d) > 2 * self._slack() and abs(listed - self.value(d) - total) <= self._slack()]
                if len({(d["name"], d["variant"]) for d in fits}) == 1:
                    fits[0]["status"], self.rest_income, self._totals = "spare", total, []
                    self._recheck = False
                    self.save()
                    return

    def check(self):
        """Does the list still explain what the base earns? Only if not is a walk needed."""
        if not self.rest_income:
            return {"state": "unknown", "gap": 0}
        gap = self.rest_income - self._plain_total()
        if self._recheck:
            return {"state": "waiting", "gap": gap}
        if abs(gap) <= self._slack():
            return {"state": "ok", "gap": gap}
        settled = self._fresh and self._bad_since and self.clock() - self._bad_since >= 15
        return {"state": "changed" if settled else "waiting", "gap": gap}

    def suspects(self):
        """When the list and the base's income disagree: the few droids most likely to have moved, those whose own income
        makes up the difference first. Opening their panels settles it, so no walk is needed."""
        k = self.check()
        if k["state"] != "changed":
            return []
        gone, since = self._gone(), self._bad_since or self.clock()
        pool = [d for d in self.droids if d["type"] != "protocol" and not d["percent"] and d["id"] not in gone and not d.get("doubt")
                and (d["status"] == "working") == (k["gap"] < 0) and d["status"] in ("working", "spare", "companion") and d.get("seen", 0) < since]
        fits = [d for d in pool if abs(self.value(d) - abs(k["gap"])) <= max(self._slack(), 0.05 * abs(k["gap"]))]
        rows = sorted(fits or (pool if k["gap"] < 0 else []), key=lambda d: d.get("seen", 0))
        rows = list({(d["name"], d["variant"]): d for d in reversed(rows)}.values())[::-1]  # one of each
        return [{**{x: d[x] for x in ("name", "variant", "type")}, "at": self.whereabouts(d), "fits": bool(fits)} for d in rows[:4]]

    def _wake(self, k, count):
        """A droid listed as spare but seen with a bonus over its head is really working."""
        options = [o.split("~") for o in k.split("|")]
        mine = [d for d in self.droids if [d["name"], d["variant"]] in options]
        if k in self._away:
            return
        for d in [d for d in mine if d["status"] == "spare"][:max(0, count - sum(d["status"] == "working" for d in mine))]:
            d["status"] = "working"
            self.save()

    def unlisted(self):
        """Droids seen in the base that aren't on the list. One look is enough: income and bonus
        already have to agree with each other and with this base's Hive Mind level."""
        out = []
        for k, s in self._sightings.items():
            count = s["count"]
            options = [o.split("~") for o in k.split("|")]
            have = sum([d["name"], d["variant"]] in options for d in self.droids)
            name = options[0][0]
            if s["income"] is None and any(o != k and o.startswith(name + "-") for o in self._away):
                continue  # "R2" is just "R2-D2" with its end cut off
            if count > have and k not in self.dismissed:
                out.append({"key": k, "missing": count - have, "income": s["income"], "away": k in self._away,
                            "options": [{"name": n, "variant": v, "type": c.DROIDS[n]["type"]} for n, v in options]})
        return sorted(out, key=lambda u: len(u["options"]))

    def add_unlisted(self, key, name, variant):
        with self.lock:
            for u in self.unlisted():
                if u["key"] == key and any((o["name"], o["variant"]) == (name, variant) for o in u["options"]):
                    self.add(name, variant, status="mission" if u["away"] else "working",
                             bonus=self._sightings[key]["bonus"])

    def dismiss(self, key):
        with self.lock:
            if key in self._sightings and key not in self.dismissed:
                self.dismissed.append(key)
                self.save()

    def _see_rebirth(self, r):
        self.rebirths, self._rank_mult = r["rank"] - 1, self.multiplier
        names = set(r["names"])
        if len(names) == 3 and r["rank"] <= 50:
            fits = [p for p, rows in c.REBIRTHS.items() if {n for n, _ in rows[str(r["rank"])]["need"]} == names]
            if fits and self.path_no not in fits:
                self.path_no = fits[0]
            if fits and self.rescan and self.rescan["area"] == "rebirth":
                self.rescan.update(state="done", text=f"Read: the next rebirth is rank {r['rank']}, on path {self.path_no}.")
        return True

    # ---- edits
    def add(self, name, variant, income=None, percent=None, kind=None, status=None, bonus=None):
        with self.lock:
            d = c.DROIDS[name]
            kind = kind or d["type"]
            cap = self.slots(kind)
            working = sum(x["type"] == kind and x["status"] == "working" for x in self.droids)
            droid = {
                "id": uuid.uuid4().hex[:8], "name": name, "variant": variant, "type": kind,
                "rarity": d["rarity"], "income": income or c.income_of(name, variant),
                "percent": percent or d.get("percent"), "bonus": bonus,
                "status": status or ("working" if working < cap else "spare"), "seen": self.clock(),
            }
            self.droids.append(droid)
            self.save()
            return droid

    def remove(self, droid_id):
        with self.lock:
            self.droids = [d for d in self.droids if d["id"] != droid_id]
            self.save()

    def edit(self, droid_id, status=None, variant=None):
        with self.lock:
            for d in self.droids:
                if d["id"] == droid_id:
                    if status == "chips":
                        self._to_chips(d)
                        self.chips = None  # read again from the sign
                    if status in ("working", "spare", "companion", "mission"):
                        d["status"], d["seen"] = status, self.clock()
                        d.pop("doubt", None)
                        d.pop("doubt", None)
                    if variant in c.VARIANTS and variant != d["variant"]:
                        d["variant"] = variant
                        d["income"], d["bonus"] = c.income_of(d["name"], variant), None
            self.save()

    def set_iconic(self, name, working):
        """Tick or untick an Iconic droid. There is only one of each, so no duplicates."""
        with self.lock:
            if "percent" not in c.DROIDS.get(name, {}):
                return
            mine = [d for d in self.droids if d["name"] == name]
            if mine:
                mine[0]["status"] = "working" if working else "spare"
                self.save()
            elif working:
                self.add(name, "Default", status="working")

    def start_scan(self):
        with self.lock:
            self.rescan = None
            self.scanning, self.missed = True, 0
            self._sightings, self._away = {}, {}
            self.dismissed = []
            self._near = {}
            self._before_scan = self.droids
            # Iconics can't be sold, and their labels don't tell them apart, so keep the known ones.
            # Protocol droids at a station have no number over their heads, so a walk can't find those either.
            self.droids = [dict(d) for d in self.droids if (d["percent"] or d["status"] == "chips" or d["type"] == "protocol" and d["status"] == "working")
                           and not d.get("guess")]
            self.save()  # a restart carries on with it

    def finish_scan(self, keep=True):
        with self.lock:
            if not self.scanning:
                return
            self.scanning = False
            if not keep or all(d["percent"] or d["type"] == "protocol" or d["status"] == "chips" for d in self.droids):
                self.droids = self._before_scan
            self.save()

    # ---- checking one area again
    AREAS = (*c.TYPES, "lounge", "rebirth", "nova", "dex")

    def _in_area(self, d, area):
        return d["status"] in ("spare", "companion") if area == "lounge" else d["type"] == area and d["status"] == "working"

    def start_rescan(self, area):
        with self.lock:
            if area not in self.AREAS or self.scanning or self._walking:
                return False
            self.rescan = {"area": area, "state": "looking", "start": self.clock(), "seen": set(), "text": "",
                           "listed": [d["id"] for d in self.droids if self._in_area(d, area)]}
            return True

    def _tick(self, droids):
        if self.rescan and self.rescan["area"] != "dex":
            self.rescan["seen"] |= {d["id"] for d in droids}

    def _tick_off(self, p, now):
        """An open panel proves one droid is there. Opening it twice looks the same as opening its twin's,
        so with twins only one is ticked off."""
        if not self.rescan:
            return
        self._tick([d for d in self.droids if d["status"] == "companion" and d.get("seen") == now])  # named on the screen
        if not p:
            return
        same = self._same_as(p)
        if len(same) > 1:
            same = [d for d in same if (d["status"] == "working") == bool(p["working"])
                    and (not p.get("companion") or d["status"] == "companion")]
        if same and not any(d["id"] in self.rescan["seen"] for d in same):
            self._tick(same[:1])

    def rescan_state(self):
        r = self.rescan
        if not r:
            return None
        out = {"area": r["area"], "state": r["state"], "text": r["text"], "items": [], "found": []}
        if r["area"] == "nova":
            out["items"] = [{"id": n, "name": n, "seen": i["seen"] >= r["start"]} for n, i in self.nova.items()]
        elif r["area"] == "dex":
            out["items"] = self._dex_items()
            if r["state"] == "done":
                left, n = [i["name"] for i in out["items"] if not i["seen"]], len(r["seen"])
                out["text"] = f"Read {n} page{'' if n == 1 else 's'} this time. " + (
                    f"Next time, only these are left. {'; '.join(left)}." if left else "All versions are complete.")
        elif r["area"] != "rebirth":
            seen = {(d["name"], d["variant"]) for d in self.droids if d["id"] in r["seen"] and d["id"] in r["listed"]}
            for d in self.droids:
                item = {k: d[k] for k in ("id", "name", "variant", "type")}
                if d["id"] in r["listed"]:
                    out["items"].append({**item, "seen": d["id"] in r["seen"], "iconic": bool(d["percent"]),
                                         "twin": d["id"] not in r["seen"] and (d["name"], d["variant"]) in seen})
                elif d["id"] in r["seen"] and self._in_area(d, r["area"]):
                    out["found"].append(item)
            # Only suggest removing the rest once most of the area was really looked at.
            seen = sum(i["seen"] for i in out["items"])
            full = self.lounge[0] if r["area"] == "lounge" and self.lounge else len(out["items"]) / 2
            out["need"] = self.lounge[0] if r["area"] == "lounge" and self.lounge else self.protocol_busy or None if r["area"] == "protocol" else None
            out["enough"] = seen > 0 and seen + len(out["found"]) >= full
        return out

    def finish_rescan(self):
        """Show what was not seen. Nothing leaves the list until you say so."""
        with self.lock:
            now = self.rescan_state()
            if not now or now["state"] != "looking":
                return
            left = [i for i in now["items"] if not i["seen"]]
            seen = len(now["items"]) - len(left)
            if now["area"] == "rebirth":
                self.rescan.update(state="done", text="The rebirth screen was not read, so nothing changed.")
            elif now["area"] == "dex":
                self.rescan.update(state="done", text="")  # rescan_state tells what is left
            elif now["area"] == "nova":
                self.rescan.update(state="done", text=f"Read {seen} upgrades." + (
                    f" Not seen, so old prices are kept: {len(left)}." if left else ""))
            elif left:
                self.rescan["state"] = "review"
            else:
                self.rescan.update(state="done", text=(f"All {seen} droids listed there were seen." if seen else "")
                                   + (f" New on your list: {len(now['found'])}." if now["found"] else "" if seen else "No droids were seen."))
            if now["area"] == "protocol" and self.rescan["state"] == "done":
                short = self.protocol_busy - sum(d["type"] == "protocol" and d["status"] == "working" for d in self.droids)
                if short > 0:
                    self.rescan["text"] += f" The game shows {short} more at work than your list has. If it is the same as another one, rescan and press Add its twin."
            self.rescan["text"] = self.rescan["text"].strip()

    def settle_rescan(self, ids, to=None):
        """Remove the chosen droids, or put them down as spares. Only ones the rescan did not see."""
        with self.lock:
            now = self.rescan_state()
            if not now or now["state"] != "review" or to not in (None, "spare"):
                return False
            left = {i["id"] for i in now["items"] if not i["seen"]} & set(ids)
            if to:
                for d in self.droids:
                    if d["id"] in left:
                        d["status"] = to
            else:
                self.droids = [d for d in self.droids if d["id"] not in left]
            self.rescan.update(state="done", text=f"{'Moved' if to else 'Removed'} {len(left)} droid{'' if len(left) == 1 else 's'}{' to your spares' if to else ' from your list'}.")
            self.save()
            return True

    def add_twin(self, droid_id):
        """You say there is another one just like this; panels of identical droids can't show that."""
        with self.lock:
            d = next((d for d in self.droids if d["id"] == droid_id), None)
            if not d or not self.rescan or self.rescan["state"] != "looking" or droid_id not in self.rescan["seen"] or d["percent"]:
                return False
            twin = self.add(d["name"], d["variant"], d["income"], None, d["type"], "spare" if d["status"] == "companion" else d["status"], d["bonus"])
            twin.update({k: d[k] for k in ("boost", "craft", "confirmed") if k in d})
            twin["station"] = d.get("station") if d.get("craft") else None
            self._tick([twin])
            self.save()
            return True

    def close_rescan(self):
        with self.lock:
            self.rescan = None

    def settings(self, **kw):
        with self.lock:
            if str(kw.get("path_no")) in c.REBIRTHS:
                self.path_no = str(kw["path_no"])
            if isinstance(kw.get("rebirths"), int) and 0 <= kw["rebirths"] <= 99:
                self.rebirths = kw["rebirths"]
            if isinstance(kw.get("multiplier"), (int, float)) and 1 <= kw["multiplier"] < 1000:
                self.multiplier = float(kw["multiplier"])
            if isinstance(kw.get("alerts_on"), bool):
                self.alerts_on = kw["alerts_on"]
            if isinstance(kw.get("saves_on"), bool):
                self.saves_on = kw["saves_on"]
            if isinstance(kw.get("run_hours"), (int, float)) and 0 <= kw["run_hours"] < 10000:
                self.run_hours = float(kw["run_hours"])
            if isinstance(kw.get("supers"), int) and 0 <= kw["supers"] <= 999:
                self.supers = kw["supers"]
            self._note_rank()
            for t, n in (kw.get("slots") or {}).items():
                if t in self.slot_override and (n is None or (isinstance(n, int) and 0 <= n <= 60)):
                    self.slot_override[t] = n
            self.save()

    # ---- sums and advice
    def slots(self, kind):
        n = self.slot_override[kind]
        if n is None and kind == "protocol" and self.protocol:
            return self.protocol
        return c.slots_at(kind, self.rebirths) if n is None else n

    def empty_slots(self, kind, working):
        """Free slots in a section, never more than the game's own count of free slots in the base."""
        free = max(0, self.slots(kind) - working)
        return min(free, self.base[1] - self.base[0]) if self.base else free

    def _unlisted_count(self):
        """How many more droids the game shows at work than the list has."""
        listed = sum(d["status"] == "working" and d["type"] != "protocol" for d in self.droids) + any(d["status"] == "chips" for d in self.droids)
        return max(0, self.base[0] - listed) if self.base else 0

    def _unplaced_slots(self):
        """How many slots are free in the whole base, if the list can't tell in which sections. Else 0."""
        if not self.base:
            return 0
        free = sum(self.empty_slots(k, sum(d["type"] == k and d["status"] == "working" for d in self.droids)) for k in c.TYPES[:3])
        return self.base[1] - self.base[0] if free > self.base[1] - self.base[0] else 0

    def _plain_total(self):
        return sum(self.value(d) for d in self.droids if d["status"] == "working" and not d["percent"])

    def value(self, d):
        """Credits per second on the droid's own panel; Iconics take a share of everyone else's."""
        if d["type"] == "protocol":
            return 0.0  # these boost the base; the total the Iconics show has nothing from them
        if d.get("percent"):
            return max(50.0, (self.rest_income or self._plain_total()) * d["percent"] / 100)
        return d["income"] + d["bonus"] if d.get("bonus") is not None else self.worth(d["income"] or 0, d["type"], d["variant"])

    def _next_level(self):
        """One more droid at work lifts the Hive Mind level by one, which raises everyone's bonus."""
        level = round(self.hive_share / LEVEL_SHARE)  # steps so far
        return sum(self.with_iconics(self.value(d) - (d["income"] or 0), d["type"]) for d in self.droids
                   if d["status"] == "working" and not d["percent"] and d["type"] != "protocol") / level if level else 0

    def in_hive(self, kind, variant):
        """Scourge droids get the Hive Mind bonus and count towards its level. Others only do in the section where
        SCOURGE PRIME stands: R7 Rainbow in the astromech section earned its bare income and cost a level."""
        if variant == "Scourge":
            return True
        prime = next((d for d in self.droids if d["name"] == "SCOURGE PRIME" and d["status"] == "working"), None)
        if prime and prime.get("station"):
            return prime["station"] == kind
        return any(d["type"] == kind and d["status"] == "working" and d["bonus"] and d["variant"] != "Scourge"
                   for d in self.droids)

    def worth(self, income, kind, variant):
        """Income plus the Hive Mind bonus it would get in this base."""
        return income * (1 + self.hive_share * self.in_hive(kind, variant))

    def with_iconics(self, value, kind):
        """What a regular droid's income is worth: its section's boost applies, and every working Iconic
        earns a share of the plain income, boosted by the section the Iconic is in."""
        return value * (self.boost(kind) + sum(d["percent"] / 100 * self.boost(d["type"]) for d in self.droids
                                               if d["status"] == "working" and d["percent"] and d["type"] != "protocol"))

    def effect(self, d):
        return self.value(d) * self.boost(d["type"]) if d["percent"] else self.with_iconics(self.value(d), d["type"])

    def real(self, value):
        return value * MATCH_BONUS * self.multiplier

    def rebirth_places(self):
        """The next rebirth, with where each droid it needs is now, or the one you could upgrade for it."""
        rows, gone = self.rebirth_plan(1), self._gone()
        used = {n["id"] for row in rows for n in row["need"]}
        for n in (n for row in rows for n in row["need"]):
            tier = lambda d: c.VARIANTS.index(d["variant"])
            show = lambda d: d and {"name": d["name"], "variant": d["variant"], "at": self.whereabouts(d),
                                    "upgrade": self.upgrade_chips(d, n["variant"]) if tier(d) < c.VARIANTS.index(n["variant"]) else None}
            mine = [d for d in self.droids if d["id"] == n["id"]]
            maybe = None
            if not mine:
                lower = [d for d in self.droids if d["name"] == n["name"] and d["id"] not in used and not d.get("doubt")]
                mine = [d for d in lower if d["id"] not in gone and tier(d) < c.VARIANTS.index(n["variant"])]
                # A better one that no longer fits in the lounge by our count may still be there.
                maybe = max((d for d in lower if d["id"] in gone), key=tier, default=None)
            own = max(mine, key=tier, default=None)
            n["own"] = show(own)
            n["maybe"] = show(maybe) if maybe and (not own or tier(maybe) > tier(own)) else None
        return rows

    def upgrade_chips(self, d, variant):
        """Chips to upgrade this droid to that variant; exact is False if a step's price isn't known."""
        known = c.UPGRADE_CHIPS.get(c.DROIDS[d["name"]].get("rarity"), {})
        steps = c.VARIANTS[c.VARIANTS.index(d["variant"]) + 1:c.VARIANTS.index(variant) + 1]
        return {"chips": sum(round(known.get(s, 0) * (1 - self.chip_cut)) for s in steps), "exact": all(s in known for s in steps)}

    def _alert_rows(self):
        return {r["name"]: r for r in self.shopping()["rows"]
                if not r["done"] and r["steps"][0]["rank"] <= self.rebirths + ALERT_AHEAD}

    def wanted(self):
        """Names worth a quick look at the conveyor; empty while the alert is off."""
        with self.lock:
            return set(self._alert_rows()) if self.alerts_on else set()

    def see_quick(self, passing, labels):
        """What a quick look between the full ones found."""
        with self.lock:
            if labels:
                self._see_labels(labels, [])
                self._reconcile()
            self._watch_belt(passing)

    def _watch_belt(self, seen):
        """One look is enough: a droid is past in seconds. The same droid stays quiet until it was away for a while."""
        if not seen:
            return
        now, rows = self.clock(), None
        for o in seen:
            last, self._passed[o["name"]] = self._passed.get(o["name"]), now
            if last is not None and now - last < ALERT_AGAIN:
                continue
            rows = rows if rows is not None else self._alert_rows()
            r = rows.get(o["name"])
            if not r:
                continue
            step = r["steps"][0]
            if r["own"]:  # in too low a version: only a passing one that saves you the upgrade matters
                tier = c.VARIANTS.index
                step = next((s for s in r["steps"] if o["variant"] and tier(r["own"]["variant"]) < tier(s["variant"]) <= tier(o["variant"])), None)
                if not step:
                    self._passed.pop(o["name"], None)  # its version may only be readable on the next look
                    continue
            self.alert = {"name": o["name"], "variant": o["variant"], "type": r["type"], "at": now, "rank": step["rank"],
                          "need": step["variant"], "maybe": bool(r["maybe"])}
            if self.alerts_on and self.on_alert:
                self.on_alert()

    def shopping(self):
        """Every droid the coming rebirths ask for, once, with the highest version needed and what that takes.
        The game lets you keep them, so one droid serves all its rebirths."""
        path, to = c.REBIRTHS[self.path_no], min(50, max(SHOP_RANK, self.rebirths + 5))
        tier, wants, gone = c.VARIANTS.index, {}, self._gone()
        ranks = range(self.rebirths + 1, to + 1)
        for rank in ranks:
            for name, variant in path[str(rank)]["need"]:
                wants.setdefault(name, []).append({"rank": rank, "variant": variant})
        rows, chips = [], {r: 0 for r in ranks}
        for name, steps in wants.items():
            top = max((s["variant"] for s in steps), key=tier)
            mine = [d for d in self.droids if name in c.serves(d["name"]) and not d.get("guess") and not d.get("doubt")]
            best = lambda d: (tier(d["variant"]), d["name"] == name)
            own = max((d for d in mine if d["id"] not in gone), key=best, default=None)
            maybe = max((d for d in mine if d["id"] in gone), key=best, default=None)
            if own and maybe and tier(maybe["variant"]) <= tier(own["variant"]):
                maybe = None
            start = own or {"name": name, "variant": "Default"}
            whole = self.upgrade_chips(start, top)
            for r in ranks:  # chips needed to have passed rebirth r
                upto = max((s["variant"] for s in steps if s["rank"] <= r), key=tier, default=None)
                chips[r] += self.upgrade_chips(start, upto)["chips"] if upto else 0
            had = [r for r in range(1, self.rebirths + 1) if any(n == name for n, _ in path[str(r)]["need"])]
            show = lambda d: d and {"name": d["name"], "variant": d["variant"], "at": self.whereabouts(d)}
            rows.append({"name": name, "type": c.DROIDS[name]["type"], "rarity": c.DROIDS[name].get("rarity"), "cost": c.DROIDS[name].get("cost"),
                         "steps": steps, "variant": top, "own": show(own), "maybe": show(maybe), "had": had[-1] if had and not mine else None,
                         "done": bool(own) and tier(own["variant"]) >= tier(top), "chips": whole["chips"], "exact": whole["exact"]})
        return {"to": to, "rows": rows, "chips": [{"rank": r, "chips": n} for r, n in chips.items()],
                "have": self.chip_count, "cut": self.chip_cut}

    def rebirth_plan(self, ahead=1):
        rows, gone = [], self._gone()
        for rank in range(self.rebirths + 1, min(self.rebirths + ahead, 50) + 1):
            row = c.REBIRTHS[self.path_no][str(rank)]
            free = [d for d in self.droids if not d.get("guess") and d["id"] not in gone]
            need = []
            for name, variant in row["need"]:
                have = [d for d in free if name in c.serves(d["name"])
                        and c.VARIANTS.index(d["variant"]) >= c.VARIANTS.index(variant)]
                pick = min(have, key=lambda d: (d["name"] != name, c.VARIANTS.index(d["variant"])), default=None)
                if pick and pick["name"] == name:  # a fusion droid counts for all of its names at once
                    free.remove(pick)
                need.append({"name": name, "variant": variant, "have": bool(pick), "id": pick and pick["id"]})
            rows.append({"rank": rank, "credits": row["credits"], "need": need})
        return rows

    def chip_ways(self, to):
        """The droids short for the rebirths up to this one that would take chips, and what could save those: one you may
        still have, buying it in a high enough version, buying a better one to start from, or fusing three alike."""
        tier, out = c.VARIANTS.index, []
        for r in self.shopping()["rows"]:
            steps = [s for s in r["steps"] if s["rank"] <= to and (not r["own"] or tier(s["variant"]) > tier(r["own"]["variant"]))]
            if not steps:
                continue
            need, have = max((s["variant"] for s in steps), key=tier), r["own"] or {"name": r["name"], "variant": "Default"}
            chips = self.upgrade_chips(have, need)["chips"]
            if not chips:
                continue
            price = lambda v: c.price_of(r["name"], v)
            buy = next((v for v in c.VARIANTS[tier(need):] if price(v)), None)
            start = next((v for v in reversed(c.VARIANTS[tier(have["variant"]) + 1:tier(need)]) if price(v)), None)
            under = c.VARIANTS[tier(need) - 1]
            count = 2 if have["name"] == r["name"] and have["variant"] == under else 3  # yours can be one of the three
            maybe = r["maybe"]
            out.append({"name": r["name"], "type": r["type"], "variant": need, "rank": steps[0]["rank"], "chips": chips, "own": r["own"] and {k: r["own"][k] for k in ("name", "variant")},
                        "maybe": maybe and {"name": maybe["name"], "variant": maybe["variant"], "ago": maybe["at"]["ago"], "chips": self.upgrade_chips(maybe, need)["chips"]},
                        "buy": buy and {"variant": buy, "price": price(buy)},
                        "start": start and {"variant": start, "price": price(start), "chips": self.upgrade_chips({"name": r["name"], "variant": start}, need)["chips"]},
                        "fuse": {"variant": under, "count": count, "price": count * price(under)} if price(under) else None})
        return sorted(out, key=lambda w: (w["rank"], -w["chips"]))

    def super_plan(self, income):
        """Super rebirth now, or push on? What counts is crystals per hour over the whole run, so a further
        rank is worth it only while it pays more per hour than the run did so far. The permanent credit
        and XP boosts grow in step with the crystals (2% and 10% for each).
        A rank takes the longer of earning its credits and earning the chips to upgrade its droids. "quick" is the time
        if you buy those droids in a high enough version instead, which needs luck on the conveyor."""
        rank = self.rebirths
        out = {"rank": rank, "hours": self.run_hours, "ready": rank >= SUPER_MIN, "min": SUPER_MIN, "rows": [], "best": None, "best_quick": None, "pace": None, "ways": [],
               "keeper": next((f"{d['name']} {d['variant']}" for d in self.droids if c.DROIDS[d["name"]].get("rarity") == "Legendary"
                               and c.VARIANTS.index(d["variant"]) >= c.VARIANTS.index("Rainbow")), None)}
        if not out["ready"] or rank > SUPER_KNOWN or not income:
            return out
        last, pace = min(rank + 5, SUPER_KNOWN), self.chip_pace()
        chips = {r["rank"]: r["chips"] for r in self.shopping()["chips"]}
        ways = self.chip_ways(last)
        out["pace"] = pace and {**pace, "rate": pace["rate"] * 60}
        earned = quick = seconds = 0
        paid = sum(n for r, n in REBIRTH_NOVA.items() if r <= rank)
        for r in range(rank, last + 1):
            row = {"rank": r, "crystals": super_nova(r), "credits": 2 * super_nova(r), "worth_after": None,
                   "chips": max(0, chips.get(r, 0) - (self.chip_count or 0)) if r > rank else 0}
            if r > rank:
                before = out["rows"][-1]
                have, price = (self.credits or 0) if r == rank + 1 else 0, c.REBIRTHS[self.path_no][str(r)]["credits"]
                buys = sum(w["buy"]["price"] for w in ways if w["rank"] == r and w["buy"])
                earned += max(0, price - have) / income
                quick += max(0, price + buys - have) / income
                wait = row["chips"] / pace["rate"] if pace else 0
                step, seconds = max(earned, wait) - seconds, max(earned, wait)
                row["chip_seconds"] = wait if pace else None
                paid += REBIRTH_NOVA.get(r, 0)
                # The run must have lasted this long already for one more rank to raise its crystals per hour.
                more = super_nova(r) + paid - before["all"]
                row["worth_after"] = max(0, (before["all"] * step / more - before["seconds"]) / 3600)
            out["rows"].append({**row, "seconds": seconds, "quick": min(quick, seconds), "earned": earned, "all": super_nova(r) + paid})
        if self.run_hours:
            for key, by in (("best", "seconds"), ("best_quick", "quick")):
                out[key] = max(out["rows"], key=lambda w: w["all"] / (self.run_hours * 3600 + w[by]))["rank"]
        # Ways for the ranks worth playing for, or for the first that takes chips.
        goal = max(out["best_quick"] or 0, min((w["rank"] for w in ways), default=0))
        out["ways"] = [w for w in ways if w["rank"] <= goal]
        return out

    def _gone(self):
        """Spares that can't all still be there: the lounge and two companions only hold so many,
        so those not seen for the longest were most likely sold or fused."""
        if not self.lounge:
            return set()
        # A number like 2/s over a head fits several small droids, so for those only their panel counts.
        sure = lambda d: d.get("seen", 0) if c.telling(d["income"] or 0) or "panel" not in d else d["panel"]
        spare = sorted((d for d in self.droids if d["status"] == "spare"), key=lambda d: (not d["percent"], -sure(d)))  # an Iconic is the last you'd sell
        unnamed = 2 - sum(d["status"] == "companion" for d in self.droids)
        return {d["id"] for d in spare[self.lounge[0] + max(0, unnamed):]}

    def saves(self):
        """The droids to keep for the coming rebirths, by id: when each is needed and what it takes. A rebirth lets you
        keep your droids, so the best one of each name serves all of them."""
        tier, gone, wants, out = c.VARIANTS.index, self._gone(), {}, {}
        mine = [d for d in self.droids if d["id"] not in gone and not d.get("guess") and not d.get("doubt")]
        for rank in range(self.rebirths + 1, min(50, self.rebirths + SAVE_AHEAD) + 1):
            for name, variant in c.REBIRTHS[self.path_no][str(rank)]["need"]:
                wants.setdefault(name, []).append((rank, variant))
        for name, steps in wants.items():
            d = max((d for d in mine if name in c.serves(d["name"])), key=lambda d: (tier(d["variant"]), d["name"] == name, d["status"] == "working"), default=None)
            if not d:
                continue
            counts = [r for r, v in steps if tier(d["variant"]) >= tier(v)]
            short = next(((r, v) for r, v in steps if tier(d["variant"]) < tier(v)), None)
            why = [f"Rebirth{'s' if len(counts) > 1 else ''} {' and '.join(map(str, counts))} need{'' if len(counts) > 1 else 's'} {name}, and this counts."] if counts else []
            why += [f"Upgrade it to {short[1]} for rebirth {short[0]}."] if short else []
            row = {"rank": steps[0][0], "ready": not short or short[0] > steps[0][0], "why": " ".join(why)}
            if d["id"] in out:  # a fusion droid can serve several names
                was = out[d["id"]]
                row = {"rank": min(was["rank"], row["rank"]), "ready": was["ready"] and row["ready"], "why": was["why"] + " " + row["why"]}
            out[d["id"]] = row
        big = [d for d in self.droids if c.DROIDS[d["name"]].get("rarity") == "Legendary" and d["id"] not in gone
               and tier(d["variant"]) >= tier("Rainbow")]
        if len(big) == 1:
            out.setdefault(big[0]["id"], {"rank": None, "ready": True, "why": "A super rebirth needs a Rainbow Legendary, and this is your only one."})
        return out

    def _warn_sale(self, p):
        """You opened a resting droid that a rebirth needs: say so while its Sell button is in front of you."""
        if not p or self.scanning or self._walking or self.rescan:
            return
        same = [d for d in self._same_as(p) if d["status"] != "working"]
        saves = self.saves() if same else {}
        d = next((d for d in same if d["id"] in saves), None)
        if not d or len(same) > 1:  # with a twin at hand, either one may go
            return
        now = self.clock()
        self.warning = {"id": d["id"], "at": now}
        if now - self._warned.get(d["id"], -WARN_AGAIN) >= WARN_AGAIN:
            self._warned[d["id"]] = now
            if self.saves_on and self.on_warn:
                self.on_warn()

    def _better(self, d, others):
        """Another droid of the same name that does all this one can, or None. The surest one: at work, then seen last."""
        tier = c.VARIANTS.index
        same = [o for o in others if o["name"] == d["name"] and o["id"] != d["id"] and not o.get("guess") and (
            tier(o["variant"]), self.effect(o)) >= (tier(d["variant"]), self.effect(d))]
        return max(same, key=lambda o: (o["status"] in ("working", "chips"), tier(o["variant"]), o.get("seen", 0)), default=None)

    def _next_need(self, name):
        """The next rebirth on your path that asks for this droid, in any version."""
        return next((r for r in range(self.rebirths + 1, 51) if any(n in c.serves(name) for n, _ in c.REBIRTHS[self.path_no][str(r)]["need"])), None)

    def lounge_advice(self, moves):
        """What to do with each resting droid: put it to work, keep it, or sell it. Selling is only
        advised when everything that could speak against it is known."""
        gone, now = self._gone(), self.clock()
        resting = [d for d in self.droids if d["status"] in ("spare", "companion")]
        here = [d for d in resting if d["id"] not in gone and not d.get("doubt")]
        advice, loose = {}, self._unplaced_slots()

        def say(d, do, why, twin=False):
            advice.setdefault(d["id"], {"do": do, "why": why, "twin": twin})

        stay = [d for d in self.droids if d["id"] not in gone and not d.get("doubt")]  # those told to be sold leave this list
        spot = {"working": "at work", "chips": "in the upgrade chip station", "companion": "with you as a companion", "mission": "on a mission"}

        needs = {i: x["why"] for i, x in self.saves().items()}

        for m in (m for m in moves if m["action"] in ("move", "chips")):
            d = next((d for d in here if (d["name"], d["variant"]) == (m["name"], m["variant"]) and d["id"] not in advice), None)
            if d:
                old = m["replaces"] and f"{m['replaces']['name']} {m['replaces']['variant']}".replace(" Default", "")
                place = "the upgrade chip station" if m["action"] == "chips" else f"the {m['section']} section"
                say(d, "work", f"Put it in {place}, {'in place of ' + old if old else 'if it has a free slot' if loose else 'in an empty slot'}."
                    + (f" Don't sell it: {needs[d['id']]}" if d["id"] in needs else ""))
        for d in here:
            if d["id"] in needs:
                say(d, "keep", needs[d["id"]])
            elif d["percent"]:
                say(d, "keep", "Iconic droids can't be sold, and they earn a share of everything.")
            elif d["type"] == "protocol":
                busy = max(self.protocol_busy, sum(x["type"] == "protocol" and x["status"] == "working" for x in self.droids))
                say(d, *(("work", "Put it in an empty protocol slot.") if busy < self.slots("protocol")
                         else ("keep", "Protocol droids boost a whole section, so compare before you sell one.")))
        for kind in c.TYPES[:3]:
            working = [d for d in self.droids if d["type"] == kind and d["status"] == "working"]
            unknown = max(0, self.slots(kind) - len(working) - (0 if loose else self.empty_slots(kind, len(working))))
            soon = c.slots_at(kind, self.rebirths + AHEAD) - c.slots_at(kind, self.rebirths)
            rest = sorted((d for d in here if d["type"] == kind and d["id"] not in advice), key=self.effect, reverse=True)
            for i, d in enumerate(rest):
                weakest = min(working, key=self.effect, default=None)
                if i < soon:
                    say(d, "keep", f"Your next {AHEAD} rebirths open {soon} more {kind} slot{'s' if soon > 1 else ''}, and this would fill one.")
                elif self._played(d) > FRESH:
                    say(d, "check", "Not seen for a while. Open its panel to confirm you still have it.")
                elif not d.get("guess") and weakest and self.effect(d) <= self.effect(weakest) and (o := self._better(d, stay)):
                    what = f"{o['name']} {o['variant']}".replace(" Default", "") + f" {spot.get(o['status'], 'in your lounge')}"
                    if o["status"] == "spare" and self._played(o) > FRESH:
                        say(d, "check", f"You may also have {what}. Open that one's panel first; if you do, this one can go.", True)
                    else:
                        like = "another one just like it" if o["variant"] == d["variant"] else "a better one"
                        say(d, "sell", f"You have {like}: {what}.", True)
                        stay.remove(d)
                elif unknown or not weakest or d.get("guess") or not self.base:
                    say(d, "check", f"Rescan the {kind} section first. Some droids at work there are not on your list yet.")
                else:
                    later = self._next_need(d["name"])
                    say(d, "sell", (f"No rebirth up to 50 asks for it again. " if not later else f"No rebirth before {later} asks for it. ")
                        + f"Your weakest {kind} droid at work, {weakest['name']} {weakest['variant']}, earns as much or more.".replace(" Default", ""))

        def show(d):
            return {**{k: d[k] for k in ("id", "name", "variant", "type", "status")}, "value": self.real(self.effect(d)) if d["type"] != "protocol" else None,
                    "ago": now - d.get("seen", 0), **advice.get(d["id"], {"do": None, "why": "", "twin": False})}
        order = ["work", "keep", "check", "sell"]
        rows = sorted((show(d) for d in here), key=lambda r: (order.index(r["do"]), -(r["value"] or 0)))
        return {"companions": [r for r in rows if r["status"] == "companion"], "droids": [r for r in rows if r["status"] == "spare"],
                "away": sorted((show(d) for d in resting if d not in here), key=lambda r: r["ago"]),
                "unlisted": self._unlisted_count()}

    def _suggest_chips(self, out, gone):
        """The chip station pays by rarity and version, not by income, so it suits a droid that earns little."""
        now, rate = next((d for d in self.droids if d["status"] == "chips"), None), self.station_rate()
        if not rate:
            return
        makes = lambda d: c.chip_rate(d["name"], d["variant"])
        # A droid that would add only a little at work does more good here; then its other move is dropped.
        little = CHIPS_FIRST * self.real(self._plain_total())
        taken = {(s["name"], s["variant"]) for s in out if s["action"] == "move" and s["gain"] > little}
        free = [d for d in self.droids if d["status"] in ("spare", "companion") and d["id"] not in gone and not d["percent"]
                and d["type"] != "protocol" and not d.get("doubt") and (d["name"], d["variant"]) not in taken]
        best = max(free, key=lambda d: (makes(d), d["status"] == "spare", -self.value(d)), default=None)
        if best and makes(best) > rate:
            out[:] = [s for s in out if s["action"] != "move" or (s["name"], s["variant"]) != (best["name"], best["variant"])]
            out.append({"action": "chips", "section": best["type"], "name": best["name"], "variant": best["variant"],
                        "replaces": now and {"name": now["name"], "variant": now["variant"]}, "find": self.whereabouts(best),
                        "find_old": None, "gain": 0, "chips": makes(best) - rate, "makes": makes(best),
                        "price": None, "payback": None, "affordable": None, "note": ""})

    def suggestions(self):
        out, gone, loose = [], self._gone(), self._unplaced_slots()
        keep = {i: x["why"] for i, x in self.saves().items()}

        def swap_note(old):
            notes = []
            if old["id"] in keep:
                notes.append(f"Don't sell {old['name']}: {keep[old['id']]}")
            return " ".join(notes)

        for kind in c.TYPES[:3]:
            mine = [d for d in self.droids if d["type"] == kind]
            level = self._next_level()
            hive = lambda variant: level * self.in_hive(kind, variant)
            # Taking out a droid with the Hive Mind bonus also costs everyone else a level.
            cost = lambda d: self.effect(d) + (0 if d["percent"] or d["bonus"] == 0 else hive(d["variant"]))
            working = sorted((d for d in mine if d["status"] == "working"), key=cost)
            spare = sorted((d for d in mine if d["status"] in ("spare", "companion") and not d.get("doubt") and d["id"] not in gone),
                           key=lambda d: self.effect(d) + hive(d["variant"]), reverse=True)
            empty = self.empty_slots(kind, len(working))
            count = len(working)
            if self._unlisted_count() and not self.rest_income:
                # An Iconic earns a share of droids the list doesn't have, so its real worth is not known.
                working = [d for d in working if not d["percent"]]
            weakest = working[0] if working else None

            def advise(action, new, value, price=None, droid=None, **extra):
                if empty:
                    gain, note, old = value + hive(new[1]), "", None
                    if loose:
                        note = f"Only {loose} slot{' is' if loose == 1 else 's are'} free in your whole base, so check that this section has one."
                elif weakest:
                    gain, note, old = value + hive(new[1]) - cost(weakest), swap_note(weakest), weakest
                else:
                    return
                if gain <= 0:
                    return
                real = self.real(gain)
                out.append({
                    "action": action, "section": kind, "name": new[0], "variant": new[1],
                    "replaces": old and {"name": old["name"], "variant": old["variant"]},
                    "find": self.whereabouts(droid) if droid else None,
                    "find_old": self.whereabouts(old) if old else None,
                    "gain": real, "price": price, "payback": price / real if price else None,
                    "affordable": None if price is None or self.credits is None else price <= self.credits,
                    "note": note, **extra})

            if empty and empty > len(spare):
                out.append({"action": "fill", "section": kind, "count": empty - len(spare), "gain": 0,
                            "affordable": None})
            targets = working[:]
            for s in spare:  # pair the best spare with an empty slot, then with the weakest worker
                advise("move", (s["name"], s["variant"]), self.effect(s), droid=s)
                if empty:
                    empty -= 1
                elif targets:
                    targets.pop(0)
                weakest = targets[0] if targets else None
                if not weakest and not empty:
                    break
            empty = self.empty_slots(kind, count)
            weakest = working[0] if working else None
            now = self.clock()
            for o in self.offers.values():
                if c.DROIDS[o["name"]]["type"] == kind and now - o["seen"] < OFFER_LIFETIME:
                    advise("buy", (o["name"], o["variant"]), self.with_iconics(self.worth(o["income"], kind, o["variant"]), kind), o["price"], age=now - o["seen"])
            if self.credits:
                can = [d for d in c.DROIDS.values()
                       if d["type"] == kind and d.get("cost") and d["cost"] <= self.credits]
                if can:
                    best = max(can, key=lambda d: d["income"])
                    advise("watch", (best["name"], "Default"), self.with_iconics(self.worth(best["income"], kind, "Default"), kind), best["cost"])
        self._suggest_chips(out, gone)
        order = {"move": 0, "chips": 1, "buy": 2, "fill": 3, "watch": 4}
        out.sort(key=lambda s: (order[s["action"]], s["affordable"] is False, -s["gain"]))
        return out

    def snapshot(self):
        with self.lock:
            sections, suggestions = [], self.suggestions()
            for kind in c.TYPES:
                working = [d for d in self.droids if d["type"] == kind and d["status"] == "working"]
                boost = self.boost(kind)
                plain = sum(self.value(d) for d in working) * boost
                by = next((d for d in self.droids if d["type"] == "protocol" and d["status"] == "working" and d.get("station") == kind), None)
                sections.append({"type": kind, "working": len(working), "slots": max(self.slots(kind), len(working)),
                                 "auto": c.slots_at(kind, self.rebirths), "income": self.real(plain), "boost": boost,
                                 "by": by and f"{by['name']} {by['variant']}".replace(" Default", "")})
            now = self.clock()
            gone = self._gone()
            saves = {i: {**x, "at": self.whereabouts(next(d for d in self.droids if d["id"] == i))} for i, x in self.saves().items()}
            droids = [{**d, "value": self.value(d), "gone": d["id"] in gone} for d in self.droids]
            droids.sort(key=lambda d: (c.TYPES.index(d["type"]), d["status"] != "working", -d["value"]))
            pay = self.pay_rate()
            better, resting = self.upgrades(suggestions), self.lounge_advice(suggestions)
            for d in resting["companions"] + resting["droids"]:
                to = next((r["to"] for r in better["rows"] if r["id"] == d["id"]), None)
                if d["do"] == "sell" and to:
                    d["why"] += f" But keep it if you want to upgrade it: as {to} it would beat your weakest {d['type']} droid at work."
            listed, total = self._plain_total(), sum(s["income"] for s in sections)
            # What the Iconics say the base earns beyond the droids on the list; its sections aren't known.
            hidden = max(0, self.rest_income - listed) if self.rest_income else 0
            hidden = self.real(hidden) if hidden > (self._slack() if self.rest_income else 0) else 0
            return {
                "known": {"listed": self.base[0] - self._unlisted_count(), "all": self.base[0], "hidden": hidden,
                          # Iconics add nothing to the total the books check, so only their panels can tell.
                          "iconics": [d["name"] for d in self.droids if d["percent"] and d["type"] != "protocol" and d["status"] != "working"],
                          "share": min(1, listed / self.rest_income) if self.rest_income else None} if self.base else None,
                "droids": droids, "sections": sections, "total": total + hidden,
                "credits": self.credits, "multiplier": self.multiplier, "rebirths": self.rebirths,
                "supers": self.supers, "runs": self.runs, "ranks": self.ranks, "flawless": self.flawless,
                "path_no": self.path_no, "rebirth_plan": self.rebirth_places(), "shopping": self.shopping(), "scanning": self.scanning,
                "hive": self.hive_share, "iconics": [{"name": n, "percent": d["percent"], "working": any(
                    x["name"] == n and x["status"] == "working" for x in self.droids)}
                    for n, d in sorted(c.DROIDS.items()) if "percent" in d],
                "chips": next(({"id": d["id"], "name": d["name"], "variant": d["variant"],
                                "rate": self.station_rate()} for d in self.droids if d["status"] == "chips"), None),
                "chip_station": self.chip_station(),
                "stations": [{"id": d["id"], "name": d["name"], "variant": d["variant"], "boost": d.get("boost"),
                              "craft": d.get("craft"), "station": d.get("station")} for d in self.droids
                             if d["type"] == "protocol" and d["status"] == "working"],
                "rest_income": self.rest_income, "listed_income": self._plain_total(),
                "place": {"at": "other" if self.visiting else self.place, "said": self.visiting is not None},
                "base": self.base, "lounge": self.lounge, "unlisted": self.unlisted(), "missed": self.missed,
                "nova": self.nova_plan(), "upgrades": better, "scrap": self.scrap_state(total + hidden),
                "pay": pay, "alerts_on": self.alerts_on,
                "dex": self.dex_state(),
                "presses": {"seen": [{"button": b, "right": r, "wrong": w, "used": self._trusted(b)} for b, (r, w) in self.presses.items() if b != "COMPANION"],
                            "last": self.last_press and {**self.last_press, "ago": now - self.last_press["at"]}},
                "saves": saves, "saves_on": self.saves_on,
                "warning": next(({k: d[k] for k in ("id", "name", "variant", "type")} for d in self.droids if self.warning and d["id"] == self.warning["id"]
                                 and d["id"] in saves and now - self.warning["at"] < 45), None),
                "alert": {**self.alert, "age": now - self.alert["at"]} if self.alert and now - self.alert["at"] < 90 else None,
                "super": self.super_plan(pay["rate"] if pay else sum(s["income"] for s in sections)),
                "rescan": self.rescan_state(), "events": self.event_state(),
                "suggestions": suggestions, "resting": resting, "check": {**self.check(), "look": self.suspects()},
                "offers": [{**o, "age": now - o["seen"]} for o in self.offers.values()
                           if now - o["seen"] < OFFER_LIFETIME],
                "session": {**self.session, "seconds": now - self.session["start"]},
            }

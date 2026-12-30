"""Takes pictures of the Fortnite window and reads the text in them.

Works like a screenshot key: it looks at pixels on the monitor and at window titles.
It never opens the game's process, reads its memory, or sends it input.
"""
import collections
import ctypes
import json
import queue
import threading
import time
from ctypes import wintypes
from types import SimpleNamespace

import mss
import numpy as np
import onnxruntime
from PIL import Image, ImageOps
from rapidocr_onnxruntime import RapidOCR
from rapidocr_onnxruntime.utils.infer_engine import ONNXRuntimeError, OrtInferSession

from . import catalog as c
from .decide import decide
from .dex import colourful, read_places
from .reader import button_at, read_frame, read_labels, read_passing

user32 = ctypes.windll.user32
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.IsWindow.argtypes = user32.IsWindowVisible.argtypes = user32.IsIconic.argtypes = [wintypes.HWND]
_EACH = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_EACH, wintypes.LPARAM]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
WIDTH = 1280  # the reader is tuned for this width


_found = {"hwnd": None, "tried": 0.0}


def is_fortnite(hwnd):
    title, cls = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, title, 256)
    user32.GetClassNameW(hwnd, cls, 256)
    return title.value.strip() == "Fortnite" and cls.value == "UnrealWindow"


def fortnite_window():
    """The game's window: the one in front, or else one found among all windows (looked up every 2 s)."""
    front = user32.GetForegroundWindow()
    if front and is_fortnite(front):
        _found["hwnd"] = front
        return front
    if _found["hwnd"] and user32.IsWindow(_found["hwnd"]) and is_fortnite(_found["hwnd"]):
        return _found["hwnd"]
    if time.time() - _found["tried"] > 2:
        _found.update(tried=time.time(), hwnd=None)

        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd) and is_fortnite(hwnd):
                _found["hwnd"] = hwnd
            return True
        user32.EnumWindows(_EACH(each), 0)
    return _found["hwnd"]


def uncovered(hwnd, left, top, width, height):
    """True if no other window lies over the game, so a picture shows nothing but the game."""
    spots = [(i + 0.5) / 9 for i in range(9)]
    return all(user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(left + x * width), int(top + y * height))), 2) == hwnd
               for x in spots for y in spots)


def fortnite_area():
    """Screen rectangle of Fortnite if it is in front or fully visible (say, beside a second monitor), else None."""
    hwnd = fortnite_window()
    if not hwnd or user32.IsIconic(hwnd):
        return None
    r, p = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(r))
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    if r.right < 640 or r.bottom < 360:
        return None
    if hwnd != user32.GetForegroundWindow() and not uncovered(hwnd, p.x, p.y, r.right, r.bottom):
        return None
    return {"left": p.x, "top": p.y, "width": r.right, "height": r.bottom}


_options = OrtInferSession._init_sess_opts


def _calm_options(config):
    """By default the reader's threads keep a core busy while they wait for each other. The game can use that core."""
    options = _options(config)
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return options


OrtInferSession._init_sess_opts = staticmethod(_calm_options)


# Read on the graphics card where that works: four times as fast as one processor core, and in a test during play it cost
# the game 1.5 ms a frame instead of 5 (December 2026). The texts are the same.
card = {"on": "DmlExecutionProvider" in onnxruntime.get_available_providers()}


def make_engine(threads, **options):
    options.update(intra_op_num_threads=threads, rec_img_shape=[3, 48, 160])  # as accurate here as the usual 320, and faster
    if card["on"]:
        try:
            return RapidOCR(det_use_dml=True, rec_use_dml=True, **options)
        except Exception:  # no fitting card or driver
            card["on"] = False
    return RapidOCR(**options)


def useful(x, y, shape):
    """Not Fortnite's line of frame times at the top, nor the sentences of missions and rewards (shape: width to height)."""
    sentence = shape > 11 and (x > 0.55 and 0.68 < y < 0.85 or x < 0.2 and 0.45 < y < 0.72)
    return not sentence and not (y < 0.055 and 0.2 < x < 0.6)


class TextReader:
    def __init__(self, threads=1):
        self.engine = make_engine(threads)

    def boxes(self, image, keep_size=False, everything=True):
        """everything=False skips what the app has no use for. Reading takes nearly all of the time, by the letter."""
        image = image.convert("RGB")
        if image.width != WIDTH and not keep_size:
            image = image.resize((WIDTH, round(image.height * WIDTH / image.width)), Image.LANCZOS)
        w, h = image.size
        pixels = np.array(image)[:, :, ::-1]
        spots, _ = self.engine.auto_text_det(pixels)
        pieces = [] if spots is None else list(zip(spots, self.engine.get_crop_img_list(pixels, spots)))
        if not everything:
            pieces = [(s, p) for s, p in pieces if useful(s[0][0] / w, s[0][1] / h, p.shape[1] / p.shape[0])]
        texts = self.engine.text_rec([p for _, p in pieces])[0] if pieces else []
        boxes = [(float(s[0][0]) / w, float(s[0][1]) / h, float(s[2][1] - s[0][1]) / h, t[0])
                 for (s, _), t in zip(pieces, texts) if float(t[1]) >= 0.6]
        if not keep_size and any(x > 0.5 and c.key(t).startswith("WORK") for x, _, _, t in boxes):
            slots = self.work_slots(image)
            if slots:
                boxes.insert(0, slots)
        return boxes

    def work_slots(self, image):
        """The greyed-out 'WORK 4/4' counter is too faint for the normal pass, so read it alone."""
        k = image.width / 1280
        grey = np.array(image.convert("L")).astype(int)
        # Follow the dark pill to its right edge, along a line above its text.
        row = grey[int(184 * k), int(806 * k):int(930 * k)]
        button = grey[int(184 * k), int(960 * k)]
        bright = np.nonzero(row > button * 0.7)[0]
        if not len(bright) or bright[0] < 20 * k:
            return None
        right = int(806 * k) + int(bright[0]) - int(2 * k)
        crop = image.crop((int(803 * k), int(182 * k), right, int(206 * k)))
        crop = ImageOps.autocontrast(crop.convert("L"), cutoff=2)
        crop = crop.resize((round(crop.width * 110 / crop.height), 110), Image.LANCZOS).convert("RGB")
        found, _ = self.engine(np.array(crop), use_det=False, use_cls=False)
        if found and float(found[0][1]) >= 0.7:
            return (804 / 1280, 187 / 720, 15 / 720, found[0][0])
        return None


DEX_TEXTS = ((0, 0, .32, .15), (.15, .15, .34, .205), (.36, .02, .56, .125), (.28, .75, .37, .81), (.1, .87, .46, .935))  # the Droidex's title and counts
DEX_SPOTS = ((0, 0, .5), (0, 60, 1), (250, 60, .88), (250, 0, 1), (0, 140, 1))  # where each goes on a small sheet, and how large


def dex_sheet(image, parts):
    """Those places put together on a small sheet, which is much quicker to read than the whole screen."""
    sheet, back = Image.new("RGB", (480, 480)), []
    for (x0, y0, x1, y1), (left, top, k) in list(zip(DEX_TEXTS, DEX_SPOTS))[:parts]:
        size = round((x1 - x0) * 1280 * k), round((y1 - y0) * 720 * k)
        part = image.crop(tuple(int(v * s) for v, s in zip((x0, y0, x1, y1), image.size * 2)))
        sheet.paste(part.resize(size, Image.LANCZOS), (left, top))
        back.append((left, top, left + size[0], top + size[1], x0, y0, k))
    return sheet, back


def read_sheet(reader, sheet, back):
    """The texts, with their places on the screen."""
    out = []
    for x, y, h, t in reader.boxes(sheet, keep_size=True):
        x, y, h = x * 480, y * 480, h * 480
        for x0, y0, x1, y1, at_x, at_y, k in back:
            if x0 - 3 <= x < x1 and y0 - 3 <= y < y1:
                out.append((at_x + (x - x0) / 1280 / k, at_y + (y - y0) / 720 / k, h / 720 / k, t))
                break
    return out


def alike(a, b):
    """How much two small grey pictures show the same thing, 1 at most; brightness does not matter."""
    a, b = a - a.mean(), b - b.mean()
    size = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / size) if size else 0.0


def dex_part(image, i):
    x0, y0, x1, y1 = DEX_TEXTS[i]
    part = image.crop(tuple(int(v * s) for v, s in zip((x0, y0, x1, y1), image.size * 2)))
    return np.array(part.resize((round((x1 - x0) * 640), round((y1 - y0) * 360)), Image.BOX).convert("L")).astype(float)


class DexPages(threading.Thread):
    """Reads the Droidex pages that were caught, in the background, so you can turn them as fast as you like."""

    def __init__(self, watcher):
        super().__init__(daemon=True)
        self.watcher, self.queue = watcher, queue.Queue(80)
        self.last = self.caught = self.version = self.reader = None

    def look(self, image):
        """Catch the open page once it holds still for two looks. True if it is a new one."""
        now = (read_places(image), dex_part(image, 1), dex_part(image, 3))
        same = lambda a, b: a is not None and a[0] == b[0] and alike(a[1], b[1]) > 0.93 and alike(a[2], b[2]) > 0.93
        still, self.last = same(self.last, now), now
        if not still or same(self.caught, now) or self.queue.full():
            return False
        self.caught = now
        goal = self.version is not None and self.version not in self.watcher.tracker.dex["goals"]
        self.queue.put((time.time(), image.size, (*now[0], colourful(image)), *dex_sheet(image, 5 if goal else 4)))
        return True

    def run(self):
        while True:
            item = self.queue.get()
            for _ in range(2):  # once more on the processor if the graphics card gave up
                try:
                    self.read(*item)
                except ONNXRuntimeError as e:
                    self.reader, card["on"] = None, False
                    self.watcher.status = f"Problem reading the Droidex: {e}"
                    continue
                except Exception as e:
                    self.watcher.status = f"Problem reading the Droidex: {e}"
                break

    def read(self, start, size, places, sheet, back):
        self.reader = self.reader or TextReader(2)
        boxes = read_sheet(self.reader, sheet, back)
        facts = read_frame(boxes)
        dex = facts.get("dex")
        if not dex:
            return
        self.version = dex["variant"]
        if not dex["variant"] or not dex["page"]:  # to find out why, the texts as they were read
            self.watcher.dex_odd = [*self.watcher.dex_odd[-9:], [b[3] for b in boxes]]
        dex.update(steady=True, places=places[0], colour=places[1], soft=places[2])
        self.watcher.note(start, SimpleNamespace(size=size), facts, boxes)
        self.watcher.tracker.observe(facts)


SHARP, MOST = 1820, 24  # picture width for quick looks, and how many texts one may read
WORLD = (0.03, 0.17, 0.97, 0.7)  # where names and numbers over droids show, as shares of the screen
BELT_CHECKS = ((0.3, 0.1, 0.75, 0.27), (0.38, 0.73, 0.64, 0.8))  # titles of menus; the line about a blueprint in your hands


class BeltReader:
    """Reads only what floats over droids: their numbers, and names you still need. Finding text is quick and
    reading it is slow, so this reads just the short pieces, and the rest only once a name matches."""

    def __init__(self, threads=1):
        self.engine = make_engine(threads, det_limit_side_len=256)

    def find(self, picture, area, width=WIDTH):
        """Text pieces in part of a picture of the whole screen, as (x, y, height, pixels). width: how sharp to look."""
        w, h = picture.size
        crop = picture.crop((int(area[0] * w), int(area[1] * h), int(area[2] * w), int(area[3] * h)))
        width = min(w, width)
        size = (round(crop.width * width / w), round(crop.height * width / w))
        pixels = np.array(crop.resize(size, Image.BILINEAR))[:, :, ::-1]
        spots, _ = self.engine.auto_text_det(pixels)
        if spots is None:
            return []
        k = w / width
        return [(area[0] + s[0][0] * k / w, area[1] + s[0][1] * k / h, (s[2][1] - s[0][1]) * k / h, p)
                for s, p in zip(spots, self.engine.get_crop_img_list(pixels, spots))]

    def read(self, pieces):
        if not pieces:
            return []
        texts, _ = self.engine.text_rec([p[3] for p in pieces])
        return [(x, y, h, t[0]) for (x, y, h, _), t in zip(pieces, texts) if float(t[1]) >= 0.6]

    def look(self, picture, wanted):
        """Droids you need that pass by, and the numbers over heads."""
        pieces = self.find(picture, WORLD, SHARP)  # twice as many numbers can be read as at the usual width
        longest = max(6.5, 0.75 * max(map(len, wanted), default=0) + 2)  # width to height, with room to spare
        pieces = [p for p in pieces if not (p[0] < 0.2 and p[1] < 0.31)]  # the event's timers
        fits = lambda p: 1.2 < p[3].shape[1] / p[3].shape[0] < longest and p[2] > 0.009
        # In a crowd the biggest come first: those are nearest, and the rest gets its turn as you walk on.
        first = sorted((i for i, p in enumerate(pieces) if fits(p)), key=lambda i: -pieces[i][2])[:MOST]
        short = self.read([pieces[i] for i in first])
        labels = read_labels(short)
        if not any(c.match_name(t) in wanted for _, _, _, t in short):
            return [], labels
        rest = [p for i, p in enumerate(pieces) if i not in first]
        for area in BELT_CHECKS:
            rest += self.find(picture, area)
        return [o for o in read_passing(short + self.read(rest)) if o["name"] in wanted], labels


PANEL_AREA = (0.2, 0.08, 0.83, 0.88)


def panel_open(strip):
    """True if the bright cyan COMPANIONS bar of a droid panel is there (RGB row, x 0.20 to 0.50)."""
    w = strip.shape[1]
    spots = [strip[0, int((x - 0.2) / 0.3 * w)] for x in (0.23, 0.25, 0.43, 0.45)]
    return sum(p[0] < 90 and p[1] > 200 and p[2] > 200 for p in spots) >= 3


def picture(shot):
    return Image.frombytes("RGB", shot.size, shot.rgb)


class PanelSpotter(threading.Thread):
    """Checks one thin line of the screen several times a second and grabs a droid panel
    the moment it opens, so you never wait for the text reading."""

    def __init__(self, watcher, pause=0.12):
        super().__init__(daemon=True)
        self.watcher, self.pause, self.seen = watcher, pause, 0
        self.last_picture, self.last_thumb, self.walk_start = 0, None, 0
        self.best = None  # (sharpness, picture) of the current second
        self.mouse, self.shut = None, 0  # where the mouse was in the open panel; checks since that panel closed

    def run(self):
        with mss.MSS() as grab:
            while True:
                try:
                    self.step(grab)
                except Exception as e:
                    self.watcher.status = f"Problem watching for panels: {e}"
                    time.sleep(1)
                time.sleep(self.pause)

    def step(self, grab):
        area = None if self.watcher.paused else fortnite_area()
        self.record(grab, area)
        if not area:
            self.seen, self.mouse = 0, None
            return
        w, h = area["width"], area["height"]
        line = {"left": area["left"] + int(w * 0.2), "top": area["top"] + int(h * 0.728),
                "width": int(w * 0.3), "height": 1}
        if not panel_open(np.array(picture(grab.grab(line)))):
            self.seen, self.shut = 0, self.shut + 1
            if self.mouse and self.shut == 2:  # gone twice in a row: really closed
                self.watcher.queue.put({"mouse": self.mouse})
                self.mouse = None
            return
        self.seen, self.shut = self.seen + 1, 0
        spot = wintypes.POINT()
        if self.seen >= 2 and user32.GetCursorPos(ctypes.byref(spot)):  # only where it is; clicks and keys are never read
            self.mouse = ((spot.x - area["left"]) / w, (spot.y - area["top"]) / h)
        # Second sighting: the panel has finished opening. A later picture is a spare.
        if self.seen in (2, 5):
            x0, y0, x1, y1 = PANEL_AREA
            box = {"left": area["left"] + int(w * x0), "top": area["top"] + int(h * y0),
                   "width": int(w * (x1 - x0)), "height": int(h * (y1 - y0))}
            image = Image.new("RGB", (w, h))
            image.paste(picture(grab.grab(box)), (int(w * x0), int(h * y0)))
            if self.seen == 2:
                self.shots = [image]
                self.watcher.queue.put(self.shots)
            else:
                self.shots.append(image)


    @staticmethod
    def shrink(image):
        if image.width <= WALK_WIDTH:
            return image
        return image.resize((WALK_WIDTH, round(image.height * WALK_WIDTH / image.width)), Image.LANCZOS)

    def record(self, grab, area):
        """While a walk is being recorded, keep a picture a second and leave the reading for later."""
        w, now = self.watcher, time.time()
        if w.walk == "ready" and area:
            w.walk, self.walk_start, self.last_thumb = "recording", now, None
            self.last_picture, self.best = now, None
        if w.walk != "recording":
            return
        if not area or now - self.walk_start > WALK_SECONDS:
            if self.best:  # queue it before ending the walk, or the list is filled in without it
                w.pictures.append(self.shrink(self.best[1]))
                self.best = None
            w.walk = None
            return
        # Labels float in the world: leave out the HUD, and spend the saved time on finer detail.
        # Turning blurs the small print, so keep only the sharpest picture of each second.
        image = picture(grab.grab({**area, "height": int(area["height"] * WALK_PART)}))
        grey = np.array(image.convert("L").resize((960, 270))).astype(int)
        sharp = np.abs(np.diff(grey, axis=1)).mean()
        if not self.best or sharp > self.best[0]:
            self.best = (sharp, image)
        if now - self.last_picture < 1:
            return
        self.last_picture, image, self.best = now, self.shrink(self.best[1]), None
        thumb = np.array(image.convert("L").resize((64, 36))).astype(int)
        if self.last_thumb is not None and np.abs(thumb - self.last_thumb).mean() < 3:
            return  # standing still: nothing new to read
        self.last_thumb = thumb
        w.pictures.append(image)


WALK_SECONDS = 120
WALK_PART = 0.72   # share of the screen height kept in walk pictures
WALK_WIDTH = 1820  # the reader would enlarge a smaller picture to this anyway


ASK_WAIT = 120  # seconds "Scan and decide" waits for the game to show
ASK_LOOKS = 3  # pictures it may take; the first may be blurred
ASK_LAST = 180  # seconds a panel you opened still counts as the droid you mean while the game is out of sight

STILL = 4  # how little the small picture may change (of 255) while you stand still or have a menu open
FULL_EVERY = {True: 6, False: 12}  # seconds between full looks while you move around, with the graphics card and without; stopping or opening a menu brings one right away


class Watcher(threading.Thread):
    """All reading happens in this one thread, one thing at a time, on the graphics card or one core. Reading on several cores
    nearly doubled the game's frame time (18 to 34 ms, December 2026)."""

    def __init__(self, tracker, pause=0.3, log=None):
        super().__init__(daemon=True)
        self.tracker, self.pause, self.log = tracker, pause, log
        self.queue = queue.Queue(60)
        self.walk = None  # None, "ready" (starts when the game is in front) or "recording"
        self.pictures = collections.deque()  # in memory only, dropped once read
        self.status, self.seconds, self.paused = "Starting", None, False
        self.spotter, self.card = None, card
        self.thumb, self.last_full, self.settled = None, 0, False  # the last look, small; was a full look done since you stopped?
        self.quick_seconds, self.looks = None, 0
        self.pages, self.dex_title, self.dex_odd = DexPages(self), None, []
        self.dex_until = 0  # look at the Droidex only, as long as it stays open
        self.open = None  # the last panel read: its facts and texts
        self.last_panel = None  # when a panel was last read, and its facts
        self.asked, self.answer = None, None  # "Scan and decide": when you pressed it, and what came out

    def run(self):
        # Stay out of the game's way: one thread, below the game's priority.
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000)  # below normal
        self.spotter = PanelSpotter(self)
        self.spotter.start()
        self.pages.start()
        reader, quick, began = TextReader(), BeltReader(), time.time()
        with mss.MSS() as grab:
            while True:
                try:
                    try:
                        busy = self.pictures or self.walk == "recording"
                        rest = 0.05 if time.time() < self.dex_until else max(self.pause, min(1.2, 0.3 * (time.time() - began)))  # leave the game some air after each look
                        shots = self.queue.get(timeout=0.05 if busy else rest)
                        began = time.time()
                        self.closed(shots["mouse"]) if isinstance(shots, dict) else self.read_panel(reader, shots)
                    except queue.Empty:
                        began = time.time()
                        if self.pictures:
                            self.read_walk_picture(reader)
                        elif self.walk != "recording":
                            if self.walk is None:
                                self.tracker.finish_walk()
                            self.step(reader, quick, grab)
                except Exception as e:  # keep watching; show the problem on the dashboard
                    self.status = f"Problem reading the screen: {e}"
                    if card["on"] and isinstance(e, ONNXRuntimeError):  # say, after the driver was updated or restarted
                        card["on"] = False
                        reader, quick = TextReader(), BeltReader()
                    time.sleep(3)

    def ask(self, on=True):
        """You pressed Scan and decide. With the game out of sight, the droid you opened last is judged at once,
        and the scan itself follows as soon as the game shows."""
        self.asked, self.answer = time.time() if on else None, None
        if on and self.last_panel and time.time() - self.last_panel[0] < ASK_LAST and not fortnite_area():
            self.answer = {**decide(self.tracker, self.last_panel[1]), "at": time.time(), "opened": time.time() - self.last_panel[0]}

    def scan_now(self, reader, grab):
        """Read what is on the screen and say what to do with it."""
        asked, facts = self.asked, None
        hidden = time.time() - asked > 2  # you had to go back to the game first, so a sound tells you it is done
        for i in range(ASK_LOOKS):
            area = fortnite_area()
            if not area:
                return  # gone again: keep waiting
            image = picture(grab.grab(area))
            facts = self.look(reader, image)
            if not self.paused:
                self.tracker.observe({**facts, "panel": None})  # the spotter counts panels
            if any(facts.get(k) for k in ("panel", "offers", "carry", "nova", "rebirth", "dex")):
                break
            time.sleep(0.2)
        answer = {**decide(self.tracker, facts), "at": time.time()}
        if self.asked == asked:  # not cancelled or pressed again meanwhile
            self.asked, self.answer = None, answer
            if hidden and self.tracker.on_page:
                self.tracker.on_page()

    def read_panel(self, reader, shots):
        """Read one opened panel; use the spare picture if the first is unclear."""
        best = self.open = None
        for i in range(2):
            if i < len(shots):
                facts = self.look(reader, shots[i])
                best = facts if facts["panel"] or not best else best
                if facts["panel"] and facts["panel"]["sure"]:
                    break
        if best["panel"]:
            self.tracker.observe({**best, "hud": {}})
            self.last_panel = (time.time(), best)
            self.open = (best["panel"], self.boxes)
        else:
            self.tracker.missed += 1
        self.settled = False  # what you did there may have changed your counters

    def closed(self, mouse):
        """A panel closed: the button under the mouse is probably the one you pressed."""
        if not self.open:
            return
        (panel, boxes), self.open = self.open, None
        button = button_at(boxes, *mouse)
        result = self.tracker.see_press(panel, button, mouse)
        if self.log:
            with open(self.log, "a", encoding="utf8") as f:
                f.write(json.dumps({"time": time.time(), "press": button, "mouse": mouse, "name": panel["name"], "variant": panel["variant"],
                                    "working": panel["working"], "expect": result, "facts": {"labels": []}, "quick": True}) + "\n")

    def read_walk_picture(self, reader):
        facts = self.look(reader, self.pictures.popleft(), WALK_PART)
        self.tracker.observe({**facts, "panel": None, "hud": {}})
        self.status = "Reading your walk"

    def look(self, reader, image, part=1, everything=True):
        """part: how much of the screen height the picture covers, counted from the top."""
        start = time.time()
        boxes = reader.boxes(image, everything=everything) if part == 1 else [
            (x, y * part, h * part, t) for x, y, h, t in reader.boxes(image, keep_size=True, everything=False)]
        facts, self.boxes = read_frame(boxes), boxes
        self.seconds = time.time() - start
        self.note(start, image, facts, boxes)
        return facts

    def note(self, start, image, facts, boxes, **more):
        if self.log:  # text only, for working out misreads
            rows = [[round(v, 3) for v in b[:3]] + [b[3]] for b in boxes]
            with open(self.log, "a", encoding="utf8") as f:
                f.write(json.dumps({"time": start, "size": image.size, "facts": facts, "boxes": rows, **more}) + "\n")

    def look_dex(self, reader, image):
        """Catch the open page of the Droidex. False if it is not open."""
        title = dex_part(image, 0)
        if self.dex_title is None or alike(title, self.dex_title) < 0.9:
            if not read_frame(read_sheet(reader, *dex_sheet(image, 1))).get("dex"):
                self.dex_title, self.dex_until = None, 0
                return False
            self.dex_title = title
        self.dex_until = time.time() + 6
        if self.pages.look(image) and self.tracker.wants_dex() and self.tracker.on_page:
            self.tracker.on_page()
        return True

    def step(self, reader, quick, grab):
        if self.asked:
            if time.time() - self.asked > ASK_WAIT:
                self.asked, self.answer = None, {"cards": [], "note": "The game did not show, so nothing was scanned. Press the button again when you are ready.", "tab": None, "at": time.time()}
            elif fortnite_area():
                return self.scan_now(reader, grab)
        if self.paused:
            self.status = "Paused"
            return
        area = fortnite_area()
        if not area:
            self.status = "Waiting for Fortnite to be fully visible on your screen"
            return
        image = picture(grab.grab(area))
        if max(hi for _, hi in image.getextrema()) < 12:
            self.status = "The picture is black. Set Fortnite to Windowed Fullscreen"
            return
        self.status = "Reading the game"
        if (time.time() < self.dex_until or self.tracker.wants_dex()) and self.look_dex(reader, image):
            return
        thumb = np.array(image.resize((64, 36), Image.NEAREST).convert("L")).astype(int)
        moved = 99 if self.thumb is None else np.abs(thumb - self.thumb).mean()
        self.thumb, now = thumb, time.time()
        still = moved < STILL
        self.settled = self.settled and still
        if now - self.last_full > FULL_EVERY[card["on"]] or still and not self.settled and now - self.last_full > 3:
            self.last_full, self.settled = now, still
            facts = self.look(reader, image, everything=False)
            if facts.get("dex"):
                self.dex_until = time.time() + 6
            # Panels are the spotter's job; counting them here too would count them twice.
            self.tracker.observe({**facts, "panel": None})
        elif moved >= 1 and not self.spotter.seen:
            found, labels = quick.look(image, self.tracker.wanted())
            self.quick_seconds, self.looks = time.time() - now, self.looks + 1
            if (found or labels) and not self.spotter.seen:
                self.note(now, image, {"labels": labels, "passing": found}, [], quick=True)
                self.tracker.see_quick(found, labels)

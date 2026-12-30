"""Quick looks at the conveyor, on drawn pictures."""
import pytest
from PIL import Image, ImageDraw, ImageFont

from droidtracker.screen import BeltReader


@pytest.fixture(scope="module")
def reader():
    return BeltReader()


def screen(*words):
    image = Image.new("RGB", (2560, 1440), (58, 66, 80))
    for x, y, size, text in words:
        ImageDraw.Draw(image).text((x * 2560, y * 1440), text, "white", ImageFont.truetype("arialbd.ttf", size))
    return image


def names(reader, *look):
    return reader.look(*look)[0]


CARD = [(0.6, 0.4, 40, "R7"), (0.6, 0.44, 26, "DEFAULT"), (0.2, 0.5, 40, "MOUSE"), (0.2, 0.54, 26, "GOLD")]


def test_quick_look_finds_a_wanted_droid(reader):
    assert names(reader, screen(*CARD), {"R7", "BB9"}) == [{"name": "R7", "variant": "Default"}]
    assert names(reader, screen(*CARD), {"BB9"}) == []
    assert names(reader, screen(), {"R7"}) == []
    assert names(reader, screen((0.8, 0.44, 40, "BB9")), {"BB9"}) == [{"name": "BB9", "variant": None}]  # version not readable yet
    assert names(reader, screen((0.8, 0.44, 40, "BB9"), (0.4, 0.55, 30, "NEED")), {"BB9"}) == []  # the rebirth screen


def test_quick_look_ignores_menus_and_what_you_carry(reader):
    assert names(reader, screen(*CARD, (0.4, 0.2, 40, "SELECT DROID")), {"R7"}) == []
    held = [(0.38, 0.42, 40, "R7"), (0.38, 0.46, 26, "DEFAULT")]
    assert names(reader, screen(*held), {"R7"})
    assert names(reader, screen(*held, (0.42, 0.75, 24, "TOSS BLUEPRINT ON CRAFTING STATION")), {"R7"}) == []


def test_quick_look_reads_numbers_over_heads(reader):
    _, labels = reader.look(screen((0.5, 0.3, 36, "772.20K/s"), (0.46, 0.36, 32, "7.14B"), (0.2, 0.5, 36, "128.70K/s")), set())
    assert sorted((l["income"], bool(l.get("pile"))) for l in labels) == [(128700, False), (772200, True)]


class Fake:
    """Stands in for the screen readers and the tracker, and notes which kind of look was done."""
    def __init__(self):
        self.done = []

    def boxes(self, image, everything=True):
        self.done.append("full")
        return []

    def look(self, image, wanted):
        self.done.append("quick")
        return [], []

    wanted = lambda self: set()
    observe = lambda self, facts: None
    wants_dex = lambda self: False


def test_quick_looks_while_moving_and_a_full_one_after_stopping(monkeypatch):
    import random
    from types import SimpleNamespace
    from droidtracker import screen as s
    clock, view = [1000.0], [None]
    monkeypatch.setattr(s, "fortnite_area", lambda: {"left": 0, "top": 0, "width": 640, "height": 360})
    monkeypatch.setattr(s, "picture", lambda shot: view[0])
    monkeypatch.setattr(s.time, "time", lambda: clock[0])
    fake = Fake()
    w = s.Watcher(fake)
    w.spotter = SimpleNamespace(seen=0)

    def step(new):
        if new:
            view[0] = Image.frombytes("RGB", (640, 360), random.Random(clock[0]).randbytes(640 * 360 * 3))
        clock[0] += 2
        w.step(fake, fake, SimpleNamespace(grab=lambda area: None))
    for _ in range(4):
        step(True)
    assert fake.done == ["full", "quick", "quick", "quick"]
    step(False)  # stopped, or a menu is open
    step(False)
    assert fake.done[4:] == ["full"]


def test_button_under_the_mouse():
    from droidtracker.reader import button_at
    boxes = [(0.57, y, 0.02, n) for y, n in ((0.20, "WORK"), (0.30, "SWAP"), (0.40, "FUSION"), (0.49, "LOUNGE"), (0.59, "CUSTOMIZE"), (0.69, "SELL"))]
    assert [button_at(boxes, 0.6, y) for y in (0.21, 0.31, 0.5, 0.7, 0.05)] == ["WORK", "SWAP", "LOUNGE", "SELL", None]
    assert button_at(boxes, 0.3, 0.21) is None


def test_mouse_spot_is_told_once_when_a_panel_closes(monkeypatch):
    import queue
    from types import SimpleNamespace
    import numpy as np
    from PIL import Image
    from droidtracker import screen as s
    is_open = [True]
    monkeypatch.setattr(s, "fortnite_area", lambda: {"left": 0, "top": 0, "width": 640, "height": 360})
    monkeypatch.setattr(s, "panel_open", lambda strip: is_open[0])
    monkeypatch.setattr(s, "picture", lambda shot: Image.new("RGB", (8, 8)))

    def where(p):
        p._obj.x, p._obj.y = 384, 75
        return 1
    monkeypatch.setattr(s, "user32", SimpleNamespace(GetCursorPos=where))
    w = SimpleNamespace(paused=False, walk=None, queue=queue.Queue())
    spotter, grab = s.PanelSpotter(w), SimpleNamespace(grab=lambda box: None)
    for state in (True, True, True, False, True, False, False, False):
        is_open[0] = state
        spotter.step(grab)
    items = [w.queue.get_nowait() for _ in range(w.queue.qsize())]
    assert [i for i in items if isinstance(i, dict)] == [{"mouse": (0.6, 75 / 360)}]


def test_droidex_pages_are_caught_first_and_read_later(monkeypatch):
    from types import SimpleNamespace
    from PIL import ImageDraw, ImageFont
    from droidtracker import screen as s
    from test_dex import page
    font, title = ImageFont.truetype("arialbd.ttf", 34), ImageFont.truetype("ariblk.ttf", 130)

    def view(places, version, have, n):
        v = page(places)
        d = ImageDraw.Draw(v)
        d.text((77, 45), "DROIDEX", fill="white", font=title)  # as large as in the game
        for x, y, text in ((.383, .04, "470/923"), (.386, .1, "12/101 (x0.12)"), (.18, .17, version), (.27, .17, f"{have}/101"), (.32, .765, f"{n}/6")):
            d.text((int(x * 2560), int(y * 1440)), text, fill="white", font=font)
        return v
    got, notes, reader = [], [], s.TextReader()
    w = s.Watcher(SimpleNamespace(observe=got.append, wants_dex=lambda: True, on_page=lambda: notes.append(1), dex={"goals": {}}))
    one, two, other = view("CCCFCCCCFCCCCFCCCCSS", "DIAMOND", 62, 1), view("CCCFCCCCFCCCCFCCCCSS", "DIAMOND", 62, 2), view("S" * 20, "GOLD", 31, 5)
    brighter = one.point(lambda v: min(255, v + 12))  # the game behind it moves, or something glows
    for v in (one, brighter, one, two, one, two, two, other, other):  # a page seen in passing only once is left out
        assert w.look_dex(reader, v)
    assert len(notes) == w.pages.queue.qsize() == 3
    while not w.pages.queue.empty():
        w.pages.read(*w.pages.queue.get())
    assert [(g["dex"]["variant"], g["dex"]["have"], g["dex"]["total"], g["dex"]["sets"], g["dex"]["page"], g["dex"]["places"][-2:]) for g in got] == [
        ("Diamond", 62, 470, 12, 1, "SS"), ("Diamond", 62, 470, 12, 2, "SS"), ("Gold", 31, 470, 12, 5, "SS")]
    assert not w.look_dex(reader, Image.new("RGB", (2560, 1440))) and not w.dex_until


def test_reads_with_the_processor_when_the_graphics_card_fails(monkeypatch):
    from droidtracker import screen as s
    made = []

    def ocr(**options):
        made.append(options)
        if options.get("det_use_dml"):
            raise RuntimeError("no card")
        return "engine"
    monkeypatch.setattr(s, "RapidOCR", ocr)
    monkeypatch.setitem(s.card, "on", True)
    assert s.make_engine(1) == "engine" and not s.card["on"]
    s.make_engine(1)
    assert [bool(m.get("det_use_dml")) for m in made] == [True, False, False]


def test_goes_on_with_the_processor_when_the_card_gives_up_while_playing(monkeypatch):
    import time
    from types import SimpleNamespace
    import pytest
    from droidtracker import screen as s
    seen = []

    class Done(BaseException):
        pass

    def step(self, reader, quick, grab):
        seen.append((s.card["on"], reader))
        if len(seen) == 1:
            raise s.ONNXRuntimeError("device removed")
        raise Done
    monkeypatch.setitem(s.card, "on", True)
    monkeypatch.setattr(s, "TextReader", lambda *a: object())
    monkeypatch.setattr(s, "BeltReader", lambda *a: object())
    monkeypatch.setattr(s.PanelSpotter, "start", lambda self: None)
    monkeypatch.setattr(s.DexPages, "start", lambda self: None)
    monkeypatch.setattr(s.Watcher, "step", step)
    monkeypatch.setattr(time, "sleep", lambda t: None)
    with pytest.raises(Done):
        s.Watcher(SimpleNamespace(finish_walk=lambda: None)).run()
    assert [on for on, _ in seen] == [True, False] and seen[0][1] is not seen[1][1]

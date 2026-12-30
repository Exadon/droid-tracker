import argparse
from pathlib import Path

from .server import serve
from .sound import chime, tick, warn
from .tracker import Tracker

ap = argparse.ArgumentParser(prog="droidtracker")
ap.add_argument("--port", type=int, default=8765)
ap.add_argument("--no-browser", action="store_true")
ap.add_argument("--no-capture", action="store_true", help="dashboard only, don't read the screen")
ap.add_argument("--state", default=Path(__file__).parent.parent / "my_droids.json")
ap.add_argument("--processor", action="store_true", help="read with the processor, not the graphics card")
ap.add_argument("--image", help="read one saved screenshot, print what was found, and exit")
ap.add_argument("--log", help="also write the text it reads to this file, for fixing misreads")
a = ap.parse_args()
if a.processor:
    from .screen import card
    card["on"] = False

if a.image:
    import json
    from PIL import Image
    from .reader import read_frame
    from .screen import TextReader
    print(json.dumps(read_frame(TextReader().boxes(Image.open(a.image))), indent=1))
else:
    tracker, watcher = Tracker(a.state), None
    if not a.no_capture:
        from .screen import Watcher
        watcher = Watcher(tracker, log=a.log)
        tracker.on_alert, tracker.on_warn, tracker.on_page = chime, warn, tick
        watcher.start()
    try:
        serve(tracker, watcher, a.port, not a.no_browser)
    except KeyboardInterrupt:
        pass

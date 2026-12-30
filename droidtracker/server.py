"""Dashboard on this computer only (127.0.0.1)."""
import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import catalog as c
from .sound import chime, warn
from .todo import todo

PAGE = Path(__file__).parent / "dashboard.html"


def make_server(tracker, watcher, port):
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}

    def act(path, b):
        if path == "/api/add" and b.get("name") in c.DROIDS and b.get("variant") in c.VARIANTS:
            tracker.add(b["name"], b["variant"])
        elif path == "/api/quit":
            tracker.save()
            threading.Timer(0.3, server.shutdown).start()  # after this answer is on its way
        elif path == "/api/remove":
            tracker.remove(b.get("id"))
        elif path == "/api/edit":
            tracker.edit(b.get("id"), b.get("status"), b.get("variant"))
        elif path == "/api/iconic":
            tracker.set_iconic(b.get("name"), b.get("on") is True)
        elif path == "/api/station":
            tracker.set_station(b.get("id"), b.get("station") or None)
        elif path == "/api/blueprint":
            if b.get("id"):
                tracker.remove_blueprint(b["id"])
            elif b.get("name") in c.DROIDS and b.get("variant") in c.VARIANTS and "percent" not in c.DROIDS[b["name"]]:
                tracker.add_blueprint(b["name"], b["variant"])
        elif path == "/api/unlisted":
            if b.get("dismiss"):
                tracker.dismiss(b.get("key"))
            else:
                tracker.add_unlisted(b.get("key"), b.get("name"), b.get("variant"))
        elif path == "/api/scan":
            if b.get("on"):
                tracker.start_scan()
                tracker.new_walk()
            else:
                tracker.finish_scan(b.get("keep", True))
            if watcher:
                watcher.walk = "ready" if b.get("on") else None
        elif path == "/api/rescan":
            do = b.get("do")
            if do == "start":
                return tracker.start_rescan(b.get("area"))
            if do == "twin":
                return tracker.add_twin(b.get("id"))
            if do in ("remove", "spare") and isinstance(b.get("ids"), list) and all(isinstance(i, str) for i in b["ids"]):
                return tracker.settle_rescan(b["ids"], "spare" if do == "spare" else None)
            if do not in ("done", "close"):
                return False
            tracker.finish_rescan() if do == "done" else tracker.close_rescan()
        elif path == "/api/settings":
            tracker.settings(**{k: b[k] for k in ("path_no", "rebirths", "multiplier", "slots", "run_hours", "supers", "alerts_on", "saves_on") if k in b})
        elif path == "/api/flawless":
            tracker.set_flawless(b.get("name"), bool(b.get("on")))
        elif path == "/api/place":
            tracker.set_place(b.get("at"))
        elif path == "/api/chime":
            warn() if b.get("which") == "save" else chime()
        elif path == "/api/walk" and watcher:
            if b.get("on"):
                tracker.new_walk()
            watcher.walk = "ready" if b.get("on") else None
        elif path == "/api/decide" and watcher:
            watcher.ask(bool(b.get("on", True)))
        elif path == "/api/pause" and watcher:
            watcher.paused = bool(b.get("on"))
        else:
            return False
        return True

    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, kind="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def local(self):  # other websites must not be able to talk to this
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in allowed and (
                origin is None or origin.removeprefix("http://") in allowed)

        def do_GET(self):
            if not self.local():
                return self.send(403, b"{}")
            if self.path == "/":
                return self.send(200, PAGE.read_bytes(), "text/html")
            if self.path == "/droid.ico":
                return self.send(200, PAGE.with_name("droid.ico").read_bytes(), "image/x-icon")
            if self.path == "/api/state":
                s = tracker.snapshot()
                s["todo"] = todo(s)
                s["page"] = PAGE.stat().st_mtime_ns // 10**6  # open pages reload themselves when this changes
                s["watcher"] = {"status": watcher.status, "seconds": watcher.quick_seconds or watcher.seconds,
                                "paused": watcher.paused, "card": watcher.card["on"], "asked": bool(watcher.asked),
                                "answer": watcher.answer and {**watcher.answer, "ago": time.time() - watcher.answer["at"]}, "belt": [watcher.quick_seconds, watcher.looks], "queue": watcher.queue.qsize(),
                                "walk": watcher.walk, "pictures": len(watcher.pictures),
                                "dex": [watcher.pages.queue.qsize(), watcher.dex_odd]} if watcher else None
                return self.send(200, json.dumps(s).encode())
            if self.path == "/api/catalog":
                return self.send(200, json.dumps({"names": sorted(c.DROIDS), "variants": c.VARIANTS, "chart": c.chart()}).encode())
            self.send(404, b"{}")

        def do_POST(self):
            if not self.local() or self.headers.get("Content-Type") != "application/json":
                return self.send(403, b"{}")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                ok = isinstance(body, dict) and act(self.path, body)
            except (ValueError, TypeError):
                ok = False
            self.send(200 if ok else 400, b"{}")

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return server


def serve(tracker, watcher, port, open_page=True):
    server = make_server(tracker, watcher, port)
    print(f"Droid Tracker is running at http://127.0.0.1:{port}  (close this window to stop)")
    if open_page:
        webbrowser.open(f"http://127.0.0.1:{port}")
    server.serve_forever()

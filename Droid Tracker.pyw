"""What the desktop icon starts: the app without a window. If it is already running, this only opens its page."""
import ctypes
import os
import runpy
import sys
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

HERE, PAGE = Path(__file__).resolve().parent, "http://127.0.0.1:8765"


def running():
    try:
        with urllib.request.urlopen(PAGE + "/api/state", timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


def main():
    # Two quick double-clicks must not start two copies: the second waits for the first one's page.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    main.lock = kernel.CreateMutexW(None, False, "DroidTrackerLauncher")
    second = ctypes.get_last_error() == 183  # it exists already
    for _ in range(30 if second else 1):
        if running():
            return webbrowser.open(PAGE)
        if second:
            time.sleep(1)
    if second:
        raise RuntimeError("The app was started before but does not answer. Restart your PC, or end pythonw in Task Manager.")
    os.chdir(HERE)
    sys.path.insert(0, str(HERE))
    sys.argv = ["droidtracker"]
    runpy.run_module("droidtracker", run_name="__main__")


try:
    main()
except Exception as e:
    (HERE / "last_error.txt").write_text(traceback.format_exc(), "utf8")
    ctypes.windll.user32.MessageBoxW(None, f"Droid Tracker could not start.\n\n{e}\n\nDetails are in last_error.txt in its folder.", "Droid Tracker", 0x10)

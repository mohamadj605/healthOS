"""Start the healthOS demo with checks and plain-English errors.

    python run.py            (start.bat / start.sh call this for you)

It checks Python, installs what's missing, creates the fake faxes on first
run, finds a free port, opens the browser and starts the app. Anything that
goes wrong is explained on screen and saved to startup-log.txt.
"""

from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "startup-log.txt"
REQUIRED = {"fastapi": "fastapi", "uvicorn": "uvicorn", "jinja2": "jinja2", "multipart": "python-multipart", "PIL": "pillow"}


def say(msg: str = "") -> None:
    print(msg, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")


def fail(title: str, help_lines: list[str]) -> None:
    say("")
    say("=" * 64)
    say(f"  PROBLEM: {title}")
    say("=" * 64)
    for line in help_lines:
        say("  " + line)
    say("")
    say(f"  Details were saved to: {LOG}")
    say("  If you're stuck, send that file (or this window's text) to the team.")
    sys.exit(1)


def check_folder() -> None:
    if not (HERE / "pharmafax" / "app.py").exists():
        fail("The app files are missing next to this launcher.", [
            "If you opened the ZIP without extracting it: right-click the ZIP,",
            "choose 'Extract All...', open the extracted folder, and run start.bat there.",
            f"This launcher is running from: {HERE}",
        ])


def check_python() -> None:
    v = sys.version_info
    say(f"Python {v.major}.{v.minor}.{v.micro} at {sys.executable}")
    if v < (3, 10):
        fail(f"Python {v.major}.{v.minor} is too old. healthOS needs Python 3.10 or newer.", [
            "Install the latest Python from https://www.python.org/downloads/",
            "During setup, tick 'Add python.exe to PATH'. Then run start.bat again.",
        ])


def install_missing() -> None:
    missing = [pkg for mod, pkg in REQUIRED.items() if importlib.util.find_spec(mod) is None]
    if not missing:
        say("Requirements: OK")
        return
    say(f"Installing: {', '.join(missing)} (first run only, about a minute)...")
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(HERE / "requirements.txt")]
    result = subprocess.run(cmd, capture_output=True, text=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(result.stdout + "\n" + result.stderr + "\n")
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-6:]
        fail("Installing the required libraries failed.", [
            "Last lines from the installer:",
            *["    " + line for line in tail],
            "",
            "Common fixes: check your internet connection, or install the latest",
            "Python from https://www.python.org/downloads/ and try again.",
        ])
    importlib.invalidate_caches()
    say("Requirements: installed")


def ensure_demo_data() -> None:
    os.environ.setdefault("HEALTHOS_DATA_DIR", str(HERE / "data"))
    sys.path.insert(0, str(HERE))
    from pharmafax import config, demo

    if config.db_path().exists():
        say("Data: OK (to start over, use Settings > Demo data, signed in as owner)")
        return
    say("First run: creating the demo pharmacy (about 15 seconds)...")
    demo.build()
    say("Demo data: created")


def free_port(start: int = 8000) -> int:
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    fail("No free port found between 8000 and 8019.", ["Close other programs using those ports and try again."])
    return 0


def main() -> None:
    LOG.write_text(f"healthOS startup log {time.strftime('%Y-%m-%d %H:%M:%S')}\n", encoding="utf-8")
    try:
        check_folder()
        check_python()
        install_missing()
        ensure_demo_data()
        port = free_port()
        url = f"http://127.0.0.1:{port}"
        say("")
        say(f"healthOS is starting at {url}")
        say("Your browser will open in a moment. Keep this window open while you use the app.")
        say("To stop: close this window (or press Ctrl+C).")
        say("")
        say("Demo sign-in: username owner, tech or pharmacist, password demo1234")
        say("")
        threading.Timer(2.5, lambda: webbrowser.open(url)).start()

        import uvicorn

        uvicorn.run("pharmafax.app:create_app", factory=True, host="127.0.0.1", port=port, log_level="warning")
    except SystemExit:
        raise
    except KeyboardInterrupt:
        say("Stopped.")
    except Exception:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        fail("The app crashed while starting.", traceback.format_exc().strip().splitlines()[-4:])


if __name__ == "__main__":
    main()

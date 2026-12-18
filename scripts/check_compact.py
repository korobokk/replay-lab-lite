"""Check a disposable SQLite server on loopback; never use a real user's database."""
import os
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".local"


def run_check(port, origin, commands):
    with tempfile.TemporaryDirectory(prefix="replay-check-") as scratch:
        with socket.socket() as test:
            test.bind(("127.0.0.1", port))
        env = dict(os.environ, REPLAY_SQLITE=str(Path(scratch) / "check.db"),
                   WEB_ROOT=str(ROOT / "frontend/dist"), PUBLIC_ORIGIN=origin, MARKET="demo")
        app = sp.Popen([sys.executable, "-m", "uvicorn", "main:app", "--port", str(port),
                        "--host", "127.0.0.1", "--no-access-log", "--log-level", "warning",
                        "--ws", "websockets-sansio"], cwd=ROOT / "backend", env=env)
        try:
            for _ in range(60):
                if app.poll() is not None:
                    raise RuntimeError("Demo server exited before startup")
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                        if r.status == 200:
                            break
                except OSError:
                    time.sleep(0.2)
            else:
                raise TimeoutError("Demo did not start")
            for cmd in commands:
                sp.run(cmd, cwd=ROOT / "frontend", check=True, timeout=165)
        finally:
            if app.poll() is None:
                app.terminate()
            app.wait(timeout=15)


if __name__ == "__main__":
    if not (ROOT / "frontend/dist/index.html").is_file() or not shutil.which("node"):
        raise SystemExit("Install Node.js and build the frontend first")
    OUT.mkdir(exist_ok=True)
    run_check(19838, "https://localhost:19838", [[sys.executable, "../vps/check.py"]])
    run_check(19839, "http://localhost:19839",
              [["node", "test-terminal.mjs"], ["node", "test.mjs", "--compact"]])

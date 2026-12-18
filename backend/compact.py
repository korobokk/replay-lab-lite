"""Single-process runtime for the small VPS. The lab still uses PostgreSQL/Redis."""

import json
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from engine import Rule

PATH = Path(os.environ["REPLAY_SQLITE"])
UniqueViolation = sqlite3.IntegrityError
Jsonb = json.dumps
sqlite3.register_adapter(Decimal, str)
sqlite3.register_converter("MONEYTEXT", lambda data: Decimal(data.decode()))
sqlite3.register_converter("ARRAYTEXT", json.loads)
sqlite3.register_converter("BOOL", lambda data: bool(int(data)))


class Connection(sqlite3.Connection):
    """Adapt only the constant placeholders used by the shared command handlers."""

    def execute(self, sql, args=()):
        query = re.sub(r"%\((\w+)\)s", r":\1", sql.replace("%s", "?"))
        return super().execute(query, args)


@contextmanager
def db(write=False):
    c = sqlite3.connect(
        PATH, timeout=50, detect_types=sqlite3.PARSE_DECLTYPES, factory=Connection
    )
    c.row_factory = lambda cur, row: dict(zip((d[0] for d in cur.description), row))
    try:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA cache_size=-768")
        with c:
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
    finally:
        c.close()


def setup():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(Path(__file__).with_name("compact.sql").read_text())


class Cache:
    """Compressed half-day blocks; bounded by bytes and expiry, not candle count."""

    def __init__(self, budget=12 * 1024 * 1024):
        self.items = OrderedDict()
        self.lock = threading.Lock()
        self.size = 0
        self.budget = budget

    def _remove(self, key):
        previous = self.items.pop(key, None)
        if previous:
            self.size -= len(previous[0])
        return previous

    def _put(self, key, blob, ex):
        self.items[key] = blob, time.monotonic() + ex
        self.size += len(blob)
        while self.size > self.budget or len(self.items) > 1024:
            self._remove(next(iter(self.items)))

    def getex(self, key, ex):
        with self.lock:
            old = self._remove(key.encode())
            if old and old[1] > time.monotonic():
                self._put(key.encode(), old[0], ex)
                return old[0]

    def set(self, key, blob, ex):
        with self.lock:
            self._remove(key.encode())
            self._put(key.encode(), blob, ex)

    def scan_iter(self, pattern):
        prefix = pattern.removesuffix("*").encode()
        with self.lock:
            return [k for k in self.items if k.startswith(prefix)]

    def unlink(self, *keys):
        with self.lock:
            for k in keys:
                self._remove(k)


# Limit expensive work across all connections; never keep user data in logs.
heavy = threading.BoundedSemaphore(2)
password_hashing = threading.BoundedSemaphore(1)
events = OrderedDict()
guard = threading.Lock()


def allowed(ip):
    now = time.monotonic()
    with guard:
        times = events.pop(ip, deque())
        events[ip] = times
        while len(events) > 1024:
            events.popitem(last=False)
        while times and times[0] <= now - 60:
            times.popleft()
        if len(times) >= 12:
            return False
        times.append(now)
        return True


@contextmanager
def slot(limit):
    if not limit.acquire(timeout=3):
        raise Rule("Сервер занят, попробуйте ещё раз через несколько секунд")
    try:
        yield
    finally:
        limit.release()


def log(event, outcome="ok"):
    print(
        json.dumps(
            {
                "source": "replay-lite",
                "date": int(time.time()),
                "event": event,
                "outcome": outcome,
            }
        ),
        flush=True,
    )

"""Exercise the maximum Bybit window through the local application and verify cache lifetime."""

from verify import Client, props
from lab import run, record, wait
import time


def keys(sid):
    return run(
        "exec",
        "deploy/api1",
        "--",
        "python",
        "-c",
        f"from market import cache;print(len(list(cache.scan_iter('bars:*:{sid}:*'))))",
    )


a = Client()
start = time.monotonic()
rows = a.do("create", **dict(props, days=30, tf=240))["bars"]
sid = a.s["id"]
assert len(rows) == 43200 and all(
    row[0] == a.s["started"] - 43200 + i for i, row in enumerate(rows)
)
record(
    "application",
    "30d",
    len(rows),
    "revealed minutes; create seconds",
    round(time.monotonic() - start, 2),
)
wait(lambda: int(keys(sid)) == 62, 20)
record("application", "60 historical + 2 prefetched half-days")
for _ in range(3):
    assert len(a.do("step", minutes=240)["delta"]) == 240
wait(lambda: int(keys(sid)) == 62, 20)
start = time.monotonic()
rows = a.do("chart")["bars"]
assert len(rows) == 43200 and rows[-1][0] == a.s["started"] + 719
record(
    "application",
    "12h advanced, reloaded in",
    round(time.monotonic() - start, 2),
    "s; blocks",
    keys(sid),
)
a.do("finish")
assert keys(sid) == "0"
record("application", "after finish blocks", keys(sid))

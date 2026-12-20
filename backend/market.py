"""Compressed Redis blocks, half a day each, relative to session start."""

import json
import math
import os
import time
import zlib
from functools import lru_cache

import httpx
from prometheus_client import Counter
from engine import Rule, require

if os.getenv("REPLAY_SQLITE"):
    from compact import Cache

    cache = Cache()
else:
    import redis

    cache = redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=3)
DEMO = os.getenv("MARKET", "bybit") == "demo"
ENDPOINT = os.getenv("MARKET_URL", "https://api.bybit.com")
BASE = {"BTCUSDT": 64000, "ETHUSDT": 3200, "SOLUSDT": 150, "XRPUSDT": 0.6}
BLOCK = 720
hits = Counter("replay_cache", "Half day blocks", ["outcome"])


client = httpx.Client(
    timeout=12, limits=httpx.Limits(max_connections=5, max_keepalive_connections=2)
)


def request(route, **params):
    for delay in (0, 0.35, 1):
        time.sleep(delay)
        try:
            resp = client.get(
                ENDPOINT + "/v5/market/" + route,
                params=dict(category="linear", **params),
                timeout=12,
            )
            body = resp.raise_for_status().json()
            if body["retCode"] == 0:
                return body["result"]
        except (httpx.HTTPError, KeyError, ValueError):
            pass
    raise Rule("Bybit недоступен. Повторите запрос позже")


@lru_cache(maxsize=1)
def symbols(hour):
    if DEMO:
        return list(BASE)
    rows, cursor = [], ""
    while True:
        page = request("instruments-info", limit=1000, cursor=cursor)
        rows.extend(
            s["symbol"]
            for s in page["list"]
            if s["contractType"] == "LinearPerpetual"
            and s["settleCoin"] == "USDT"
            and s["status"] == "Trading"
        )
        cursor = page.get("nextPageCursor")
        if not cursor:
            return sorted(set(rows), key=lambda x: (x not in BASE, x))


def synthetic(symbol, t):
    def px(minute):
        m = minute + list(BASE).index(symbol) * 723
        return BASE[symbol] * (
            1
            + 0.055 * math.sin(m / 602)
            + 0.014 * math.cos(m / 91)
            + 0.005 * math.sin(m / 18)
            + 0.0013 * math.sin(m * 1.04)
        )

    a, b = px(t), px(t + 1)
    return [
        t,
        *[
            format(n, ".9f").rstrip("0").rstrip(".")
            for n in (a, max(a, b) * 1.0006, min(a, b) * 0.9994, b)
        ],
    ]


def fetch(symbol, lo, hi):
    if DEMO:
        return [synthetic(symbol, t) for t in range(lo, hi)]
    data = request(
        "kline",
        symbol=symbol,
        interval="1",
        start=lo * 60000,
        end=hi * 60000 - 1,
        limit=1000,
    )
    rows = [[int(v[0]) // 60000, *v[1:5]] for v in reversed(data["list"])]
    require(
        [r[0] for r in rows] == list(range(lo, hi)),
        "Нет непрерывной истории. Измените дату или окно",
    )
    return rows


def prefix(s):
    return f"bars:{int(DEMO)}:{s['id']}:{s['generation']}:{s['symbol']}:{s['started']}:"


def discard(s):
    keys = list(cache.scan_iter(prefix(s) + "*"))
    if keys:
        cache.unlink(*keys)


def read(s, begin, end):
    require(end <= int(time.time() / 60), "Достигнута последняя закрытая минута")
    first = begin - (begin - s["started"]) % BLOCK
    result = []
    for lo in range(first, end, BLOCK):
        key = prefix(s) + str(lo)
        hi = min(lo + BLOCK, int(time.time() / 60))
        blob = cache.getex(key, ex=3600)
        rows = json.loads(zlib.decompress(blob)) if blob else []
        if not rows or rows[-1][0] < min(end, hi) - 1:
            hits.labels("miss").inc()
            rows = fetch(s["symbol"], lo, hi)
            cache.set(key, zlib.compress(json.dumps(rows).encode(), 1), ex=3600)
        else:
            hits.labels("hit").inc()
        result.extend(rows[max(0, begin - lo) : end - lo])
    require(len(result) == end - begin, "Не хватает закрытых минут")
    return result


def history(s):
    return read(s, s["cursor_min"] - 1440 * s["days"], s["cursor_min"])


def warm(s):
    now = s["cursor_min"]
    left = now - (now - s["started"]) % BLOCK
    first = left - s["days"] * 1440
    obsolete = [
        k for k in cache.scan_iter(prefix(s) + "*") if int(k.split(b":")[-1]) < first
    ]
    if obsolete:
        cache.unlink(*obsolete)
    read(s, left, min(left + 1440, int(time.time() / 60)))

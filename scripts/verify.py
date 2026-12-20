"""Functional and failover checks. Creates synthetic users only; requires lab.py and local TLS."""

import httpx
import json
import secrets
import pki
import sys
import time
from websockets.sync.client import connect

from lab import ROOT, record, wait, stamp

ssl_ctx = pki.context()
base = "https://localhost:8443"
props = dict(
    name="QA " + stamp,
    symbol="BTCUSDT",
    capital="10000",
    tf=15,
    days=1,
    relative=True,
    started=28708320,
)
current = {}


class Client:
    def __init__(self, email=None, password=None):
        data = {
            "email": email or secrets.token_hex(7) + "@example.com",
            "password": password or secrets.token_urlsafe(24),
        }
        action = "login" if email else "register"
        r = httpx.post(
            base + "/api/auth/" + action,
            headers={"Origin": base},
            json=data,
            verify=ssl_ctx,
            timeout=10,
        )
        r.raise_for_status()
        self.ws = connect(
            "wss://localhost:8443/api/ws",
            origin=base,
            ssl=ssl_ctx,
            legacy=True,
            additional_headers={"Cookie": "lite=" + r.cookies["lite"]},
            max_size=12_000_000,
        )
        self.s = {}

    def do(self, cmd, fail=False, **d):
        time.sleep(0.045)
        self.ws.send(
            json.dumps(
                dict(
                    {
                        "cmd": cmd,
                        "sid": self.s.get("id"),
                        "version": self.s.get("version"),
                    },
                    **d,
                )
            )
        )
        body = json.loads(self.ws.recv(120))
        assert bool(body.get("error")) == fail, (cmd, body.get("error"))
        if "session" in body:
            self.s = body["session"]
        return body


def product():
    a, b = Client(), Client()

    def rec(*x):
        record("application", *x)

    a.do("users", True)
    items = a.do("symbols")["symbols"]
    assert "BTCUSDT" in items and "ETHUSDT" in items
    a.do("create", True, **dict(props, capital="99.99"))
    rows = a.do("create", **props)["bars"]
    assert len(rows) == 1440 and rows[-1][0] == a.s["started"] - 1
    sid = a.s["id"]
    b.do("chart", True, sid=sid)
    b.do("journal", True, sid=sid)
    rec(
        "registered two accounts; RBAC and ownership enforced; pairs",
        len(items),
        "history",
        len(rows),
    )
    a.do("create", **dict(props, name="secondary"))
    a.do("create", True, **props)
    a.do("delete")
    assert len(a.do("list")["sessions"]) == 1
    assert a.do("chart", sid=sid)["bars"] == rows
    rec("second active allowed, third rejected, empty deleted, resume same candles")
    for n in range(5):
        a.do("order", side="long", amount="10")
        a.do("order", side="long", amount="20", limit="1")
    for d in [{}, {"limit": "1"}]:
        a.do("order", True, side="long", amount="10", **d)
    assert a.do("journal")["rows"] == []
    for _ in range(3):
        assert len(a.do("step", minutes=240)["delta"]) == 240
    rec("5+5 slots, journal empty before close, 3 x 240 one-minute bars")
    latest = a.s["last_price"]
    a.do("settings", **dict(props, symbol="ETHUSDT", tf=240, name="renamed"))
    assert not a.s["orders"]
    batch = a.do("journal")["rows"]
    assert len(batch) == 5 and all(
        t["reason"] == "switch" and t["exit"] == latest for t in batch
    )
    rec("switch: 5 settled at", latest, "pending excluded")
    job = a.do("export")["jobs"][0]["id"]
    a.do("order", side="short", amount="100")
    a.do("step", minutes=5)
    a.do("finish")
    a.do("chart", True)
    a.do("step", True, minutes=1)
    result = a.do("journal")
    assert len(result["rows"]) == 6 and not a.s["relative"]
    job2 = a.do("export")["jobs"][0]["id"]
    wait(lambda: all(j["status"] == "done" for j in a.do("journal")["jobs"]))
    previous = a.do("download", job=job)["csv"]
    final = a.do("download", job=job2)["csv"]
    assert "T+" in previous and "UTC" not in previous and "UTC" in final
    assert len(previous.splitlines()) == 6 and len(final.splitlines()) == 7
    rec(
        "immutable CSV before finish: 5 relative; after finish: 6 UTC; closed commands rejected"
    )
    admin = Client(
        "owner@example.com",
        json.loads((ROOT / ".local/credentials.json").read_text())["admin"],
    )
    uid = b.do("list")["user"]["id"]
    admin.do("role", target=uid, active=False, role="user")
    assert b.do("list").get("login")
    rec("admin disabled test user and revoked session")
    for session in (a, b, admin):
        session.ws.close()
    return job2


def waf():
    with httpx.Client(base_url=base, verify=ssl_ctx, timeout=10) as c:
        statuses = [c.get("/api/health").status_code for i in range(11)]
        record("network", "HTTPS rate status", statuses)
        assert statuses == [200] * 10 + [429]


def rules():
    with httpx.Client(base_url=base, verify=ssl_ctx, timeout=10) as c:
        status = [
            c.request("PATCH", "/api/health").status_code,
            c.post(
                "/api/health", content="text", headers={"Content-Type": "text/plain"}
            ).status_code,
        ]
        record("network", "WAF method and type", status)
        assert status == [403, 415]


if __name__ == "__main__":
    for name in sys.argv[1:]:
        dict(product=product, waf=waf, rules=rules)[name]()

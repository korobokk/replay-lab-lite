"""Exercise the production runtime on the disposable loopback test container."""
import json
import secrets
import time

import httpx
from websockets.sync.client import connect

origin="https://localhost:19838"
base="http://127.0.0.1:19838"
credentials={"email":secrets.token_hex(7)+"@example.com","password":secrets.token_urlsafe(24)}
client=httpx.Client(base_url=base,headers={"origin":origin},timeout=30)
assert client.get("/").status_code==200


def account(action):
    res=client.post("/api/auth/"+action,json=credentials)
    res.raise_for_status()
    return "__Host-replay="+res.cookies["__Host-replay"]


def open_socket(cookie):
    return connect(base.replace("http:","ws:")+"/api/ws",origin=origin,
                   additional_headers={"Cookie":cookie},max_size=12_000_000)


def request(cmd,**data):
    time.sleep(.04)
    ws.send(json.dumps(dict(cmd=cmd,**data)))
    res=json.loads(ws.recv(45))
    assert "error" not in res, (cmd,res.get("error"))
    return res


with open_socket(account("register")) as ws:
    assert not request("list")["sessions"]
    res=request("create",name="Lite QA",started=28708320,days=30,tf=5,
            symbol="BTCUSDT",capital="10000.25",relative=True)
    s=res["session"]
    assert s["capital"]=="10000.25" and len(res["bars"])==43200
    sid=s["id"]
    request("order",sid=sid,version=0,amount="1000",side="long")
    res=request("step",sid=sid,version=1,minutes=15)
    assert len(res["delta"])==15
with open_socket(account("login")) as ws:
    assert request("chart",sid=sid)["session"]["orders"]
    request("exit",sid=sid,version=2,order=res["session"]["orders"][0]["id"])
    j=request("export",sid=sid)["jobs"][0]
    request("finish",sid=sid,version=3)
    current=request("export",sid=sid)
    assert len(current["rows"])==1 and current["session"]["closed"]
    assert "T+" in request("download",sid=sid,job=j["id"])["csv"]
    assert " UTC" in request("download",sid=sid,job=current["jobs"][0]["id"])["csv"]
    print("ok: 43200 minutes, re-login, resume, order, close and both CSV snapshots")

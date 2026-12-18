import asyncio
import hashlib
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager, nullcontext
from decimal import Decimal
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from prometheus_client import Counter, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel, EmailStr, Field, ValidationError
from starlette.concurrency import run_in_threadpool

import market
import jobs
from engine import Rule, require, submit, settle, flatten, advance, protect, breakeven

COMPACT = bool(os.getenv("REPLAY_SQLITE"))
if COMPACT:
    import compact
    from compact import Jsonb, UniqueViolation, db
else:
    import psycopg
    from psycopg.types.json import Jsonb
    from psycopg.errors import UniqueViolation
    from jobs import db

LOCK = "" if COMPACT else " FOR UPDATE"
NOW = "unixepoch()" if COMPACT else "now()"
COOKIE = "__Host-replay" if COMPACT else "lite"
hashed = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)
origin = os.environ["PUBLIC_ORIGIN"]
minutes = Counter("replay_minutes_processed", "Minutes processed")
trades = Counter("replay_trades_closed", "Positions closed")
created = Counter("replay_sessions_created", "Sessions created")
node = os.getenv("HOSTNAME", "local")
COLUMNS = (
    "id,name,capital,pnl,symbol,started,cursor_min,days,tf,relative,closed,version"
)


@asynccontextmanager
async def startup(app):
    if COMPACT:
        compact.setup()
        compact.log("startup")
        yield
        return
    for attempt in range(25):
        try:
            with jobs.db() as c:
                c.execute("SELECT 1")
            break
        except psycopg.OperationalError:
            time.sleep(1)
    with jobs.db() as c:
        c.execute("SELECT pg_advisory_xact_lock(811)")
        c.execute(Path("schema.sql").read_text())
        if os.getenv("ADMIN_PASSWORD"):
            c.execute(
                """INSERT INTO users(email,password_hash,role) VALUES(%s,%s,'admin')
                         ON CONFLICT(email) DO NOTHING""",
                (
                    os.environ["ADMIN_EMAIL"].lower(),
                    hashed.hash(os.environ["ADMIN_PASSWORD"]),
                ),
            )
    threading.Thread(target=jobs.publish, daemon=True).start()
    yield


app = FastAPI(lifespan=startup, openapi_url=None)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"error": "Проверьте почту и пароль (8–128 символов)"}, 422)


@app.exception_handler(Rule)
async def rejected(request, exc):
    return JSONResponse({"error": str(exc)}, 400)


@app.get("/api/health")
def health():
    return {"node": node, "status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


class Account(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def user(c, token):
    return c.execute(
        """SELECT u.id,u.email,u.role FROM users u JOIN auth_sessions a ON u.id=a.user_id
         WHERE u.active AND a.hash=%s AND a.expires_at>"""
        + NOW,
        (digest(token),),
    ).fetchone()


def signup(c, data):
    try:
        return c.execute(
            "INSERT INTO users(email,password_hash) VALUES(%s,%s) RETURNING id",
            (str(data.email).lower(), hashed.hash(data.password)),
        ).fetchone()["id"]
    except UniqueViolation:
        raise Rule("Почта уже используется")


@app.post("/api/auth/{action}")
def auth(
    action: Literal["login", "register", "logout"],
    req: Request,
    response: Response,
    data: Account | None = None,
):
    require(req.headers.get("origin") == origin, "Неверный источник")
    if COMPACT and not compact.allowed(req.client.host):
        return JSONResponse({"error": "Слишком много попыток"}, 429)
    with (
        compact.slot(compact.password_hashing) if COMPACT else nullcontext(),
        db() as c,
    ):
        current = req.cookies.get(COOKIE, "")
        c.execute(
            "DELETE FROM auth_sessions WHERE hash=%s OR expires_at<" + NOW,
            (digest(current),),
        )
        if action == "logout":
            response.delete_cookie(
                COOKIE,
                secure=COMPACT or origin.startswith("https:"),
                httponly=True,
                samesite="strict",
            )
            return {"ok": True}
        require(data, "Нет данных")
        if action == "register":
            uid = signup(c, data)
        else:
            row = c.execute(
                "SELECT * FROM users WHERE email=%s AND active",
                (str(data.email).lower(),),
            ).fetchone()
            try:
                require(
                    row and hashed.verify(row["password_hash"], data.password),
                    "Проверьте почту и пароль",
                )
            except VerifyMismatchError:
                raise Rule("Проверьте почту и пароль")
            uid = row["id"]
        token = secrets.token_urlsafe(32)
        c.execute(
            "INSERT INTO auth_sessions VALUES(%s,%s,"
            + ("unixepoch()+86400)" if COMPACT else "now()+interval '1 day')"),
            (digest(token), uid),
        )
        response.set_cookie(
            COOKIE,
            token,
            max_age=86400,
            httponly=True,
            secure=COMPACT or origin.startswith("https:"),
            samesite="strict",
        )
        return {"ok": True}


class Options(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"\S")
    symbol: str = Field(min_length=3, max_length=50)
    days: int = Field(ge=1, le=30)
    tf: Literal[1, 5, 15, 60, 240]
    relative: bool


class New(Options):
    started: int = Field(ge=25246080)
    capital: Decimal = Field(ge=100, le=100000, decimal_places=2)


class Point(BaseModel):
    t: float = Field(ge=0, le=1e10)
    p: float = Field(ge=0, le=1e13)


class Drawing(BaseModel):
    tool: Literal["line", "level", "rect", "arrow"]
    a: Point
    b: Point


class Ticket(BaseModel):
    side: Literal["long", "short"]
    amount: str
    limit: str | None = None
    sl: str | None = None
    tp: str | None = None


class Protection(BaseModel):
    # Missing fields are invalid: only an explicit null clears a level.
    sl: str | None
    tp: str | None


def load(c, uid, sid):
    row = c.execute(
        "SELECT * FROM sessions WHERE id=%s AND owner=%s" + LOCK, (sid, uid)
    ).fetchone()
    require(row, "Сессия не найдена")
    return row


def valid_pair(symbol):
    require(
        symbol in market.symbols(int(time.time() / 3600)), "Выберите доступную пару"
    )


def warm_later(s):
    def task():
        try:
            with db() as c:
                row = c.execute(
                    "SELECT * FROM sessions WHERE id=%s AND NOT closed AND generation=%s",
                    (s["id"], s["generation"]),
                ).fetchone()
                if row:
                    market.warm(row)
                    if not c.execute(
                        "SELECT 1 FROM sessions WHERE id=%s AND NOT closed AND generation=%s",
                        (row["id"], row["generation"]),
                    ).fetchone():
                        market.discard(row)
        except Exception as exc:
            print("prefetch failed", type(exc).__name__)

    threading.Thread(target=task, daemon=True).start()


def make(c, uid, d):
    valid_pair(d.symbol)
    c.execute("SELECT id FROM users WHERE id=%s" + LOCK, (uid,))
    count = c.execute(
        "SELECT count(*) AS n FROM sessions WHERE owner=%s AND NOT closed", (uid,)
    ).fetchone()
    require(count["n"] < 2, "Завершите одну из двух активных сессий")
    s = c.execute(
        """INSERT INTO sessions(owner,name,symbol,capital,days,tf,relative,started,cursor_min,last_price)
      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,1) RETURNING *""",
        (
            uid,
            d.name.strip(),
            d.symbol,
            d.capital,
            d.days,
            d.tf,
            d.relative,
            d.started,
            d.started,
        ),
    ).fetchone()
    try:
        bars = market.history(s)
    except Exception:
        market.discard(s)
        raise
    s["last_price"] = Decimal(bars[-1][4])
    c.execute(
        "UPDATE sessions SET last_price=%s WHERE id=%s", (s["last_price"], s["id"])
    )
    created.inc()
    return dict(session=s, bars=bars, warm=True)


def admin(c, u, cmd, data):
    require(u["role"] == "admin", "Требуется роль администратора")
    if cmd == "invite":
        signup(c, Account(**data))
    elif cmd == "role":
        target = int(data["target"])
        require(
            target != u["id"]
            and data["role"] in ("admin", "user")
            and isinstance(data["active"], bool),
            "Недопустимое изменение",
        )
        c.execute(
            "UPDATE users SET role=%s,active=%s WHERE id=%s",
            (data["role"], data["active"], target),
        )
        c.execute("DELETE FROM auth_sessions WHERE user_id=%s", (target,))
    return {
        "users": c.execute(
            "SELECT id,email,role,active FROM users ORDER BY id"
        ).fetchall()
    }


def journal(c, s, cmd, data):
    if cmd == "export":
        c.execute(
            """INSERT INTO export_jobs(session_id,relative,cutoff)
            SELECT %s,%s,coalesce(max(id),0) FROM trades WHERE session_id=%s""",
            (s["id"], s["relative"], s["id"]),
        )
    if cmd == "download":
        if COMPACT:
            job = c.execute(
                "SELECT * FROM export_jobs WHERE id=%s AND session_id=%s",
                (int(data["job"]), s["id"]),
            ).fetchone()
            require(job, "Файл не найден")
            job["started"] = s["started"]
            return {"csv": jobs.create_csv(c, job).decode("utf-8")}
        item = c.execute(
            "SELECT content FROM export_jobs WHERE id=%s AND session_id=%s AND status='done'",
            (int(data["job"]), s["id"]),
        ).fetchone()
        require(item, "Файл ещё не готов")
        return {"csv": bytes(item["content"]).decode("utf-8")}
    rows = c.execute(
        "SELECT * FROM trades WHERE session_id=%s ORDER BY id DESC", (s["id"],)
    ).fetchall()
    queue = c.execute(
        """SELECT id,status,relative FROM export_jobs WHERE session_id=%s
                        ORDER BY id DESC LIMIT 10""",
        (s["id"],),
    ).fetchall()
    return {
        "session": {k: s[k] for k in COLUMNS.split(",")},
        "rows": rows,
        "jobs": queue,
    }


def handle(c, u, cmd, d):
    uid = u["id"]
    if cmd == "list":
        rows = c.execute(
            f"SELECT {COLUMNS} FROM sessions WHERE owner=%s ORDER BY closed,id DESC",
            (uid,),
        ).fetchall()
        return dict(user=u, sessions=rows, demo=market.DEMO)
    if cmd == "symbols":
        return {"symbols": market.symbols(int(time.time() / 3600))}
    if cmd in ("users", "invite", "role"):
        return admin(c, u, cmd, d)
    if cmd == "create":
        return make(c, uid, New(**d))
    s = load(c, uid, int(d["sid"]))
    if cmd in ("journal", "export", "download"):
        return journal(c, s, cmd, d)
    require(not s["closed"], "У завершённой сессии доступен только журнал")
    if cmd == "chart":
        return dict(session=s, bars=market.history(s), warm=True)
    require(
        d.get("version") == s["version"],
        "Сессия изменена в другом окне. Обновите страницу",
    )
    result, closed = {}, []
    if cmd == "delete":
        require(
            not s["orders"]
            and not c.execute(
                "SELECT id FROM trades WHERE session_id=%s LIMIT 1", (s["id"],)
            ).fetchone(),
            "Удалить можно только пустую сессию",
        )
        c.execute("DELETE FROM sessions WHERE id=%s", (s["id"],))
        return {"discard": s}
    if cmd == "order":
        submit(s, **Ticket(**d).model_dump())
    elif cmd in ("exit", "protect", "breakeven"):
        o = next((o for o in s["orders"] if o["id"] == d["order"]), None)
        require(o, "Заявка не найдена")
        if cmd == "protect":
            protect(s, o, **Protection(**d).model_dump())
        elif cmd == "breakeven":
            breakeven(s, o)
        else:
            t = settle(s, o, "manual", s["last_price"])
            if t:
                closed.append(t)
    elif cmd == "step":
        n = d["minutes"]
        require(type(n) is int and n in (1, 5, 15, 60, 240), "Неверный шаг")
        now = s["cursor_min"]
        result["delta"] = market.read(s, now, now + n)
        closed = advance(s, result["delta"])
        minutes.inc(n)
        result["warm"] = (now - s["started"]) % market.BLOCK + n >= market.BLOCK
    elif cmd == "draw":
        require(
            isinstance(d["items"], list) and len(d["items"]) <= 100,
            "Максимум 100 рисунков",
        )
        s["drawings"] = [Drawing(**item).model_dump() for item in d["items"]]
    elif cmd == "settings":
        opt = Options(**d)
        changed = opt.symbol != s["symbol"]
        resize = opt.days != s["days"]
        if changed:
            valid_pair(opt.symbol)
            result["discard"] = s.copy()
            closed = flatten(s, "switch")
            s.update(generation=s["generation"] + 1, drawings=[])
        s.update(opt.model_dump())
        if changed or resize:
            try:
                result["bars"] = market.history(s)
            except Exception:
                if changed:
                    market.discard(s)
                raise
            s["last_price"] = Decimal(result["bars"][-1][4])
            result["warm"] = True
    elif cmd == "finish":
        closed = flatten(s, "finish")
        s.update(closed=True, relative=False, drawings=[])
        result["discard"] = s.copy()
    else:
        raise Rule("Неизвестная команда")
    for t in closed:
        c.execute(
            """INSERT INTO trades(session_id,symbol,side,amount,entry,exit,sl,tp,opened,closed,profit,reason)
          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            t,
        )
    trades.inc(len(closed))
    s["version"] += 1
    c.execute(
        """UPDATE sessions SET name=%(name)s,symbol=%(symbol)s,pnl=%(pnl)s,days=%(days)s,tf=%(tf)s,
        cursor_min=%(cursor_min)s,closed=%(closed)s,relative=%(relative)s,generation=%(generation)s,
        orders=%(orders)s,drawings=%(drawings)s,last_price=%(last_price)s,version=%(version)s WHERE id=%(id)s""",
        dict(s, orders=Jsonb(s["orders"]), drawings=Jsonb(s["drawings"])),
    )
    return dict(result, session=s)


def command(token, data):
    writes = data.get("cmd") not in (
        "list",
        "journal",
        "chart",
        "symbols",
        "download",
        "users",
    )
    with db(write=writes) if COMPACT else db() as c:
        u = user(c, token)
        if not u:
            return {"login": True}
        out = handle(c, u, data["cmd"], data)
    old = out.pop("discard", None)
    if old:
        try:
            market.discard(old)
        except Exception:
            print("cache eviction deferred to TTL")
    if out.pop("warm", False):
        warm_later(out["session"])
    # Do not deep-copy up to 43,200 already JSON-safe bars per response.
    bars = out.pop("bars", None)
    result = jsonable_encoder(out, custom_encoder={Decimal: str})
    if bars is not None:
        result["bars"] = bars
    return result


@app.websocket("/api/ws")
async def ws(conn: WebSocket):
    if conn.headers.get("origin") != origin:
        return await conn.close(code=1008)
    await conn.accept()
    token = conn.cookies.get(COOKIE, "")
    last = 0
    try:
        while True:
            d = await conn.receive_json()
            try:
                require(isinstance(d, dict), "Некорректная команда")
                require(time.monotonic() - last > 0.018, "Слишком частые команды")
                last = time.monotonic()
                if COMPACT:
                    async with heavy_slots:
                        result = await run_in_threadpool(command, token, d)
                        await conn.send_json(result)
                        del result
                    if d.get("cmd") in (
                        "create",
                        "export",
                        "finish",
                        "settings",
                        "delete",
                        "order",
                        "protect",
                        "breakeven",
                        "exit",
                    ):
                        compact.log(d["cmd"])
                    continue
                result = await run_in_threadpool(command, token, d)
            except Rule as exc:
                result = {"error": str(exc)}
            except (TypeError, KeyError, ValueError, ValidationError):
                result = {"error": "Проверьте параметры команды"}
            except Exception as exc:
                print("command failed", type(exc).__name__)
                result = {
                    "error": "Сервис временно недоступен. Проверьте состояние сессии"
                }
            await conn.send_json(result)
    except (WebSocketDisconnect, ValueError):
        return


if COMPACT:
    from fastapi.staticfiles import StaticFiles

    heavy_slots = asyncio.Semaphore(2)

    @app.middleware("http")
    async def audit(request: Request, call_next):
        if request.method == "POST" and (
            request.headers.get("transfer-encoding")
            or not request.headers.get("content-length", "").isdigit()
            or int(request.headers["content-length"]) > 4096
        ):
            return Response(status_code=413)
        response = await call_next(request)
        if request.method == "POST":
            compact.log("auth", str(response.status_code))
        return response

    app.mount("/", StaticFiles(directory=os.environ["WEB_ROOT"], html=True))

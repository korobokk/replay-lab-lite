"""Minute matching. Prices in working orders are decimal strings, never floats."""

from decimal import Decimal as D, InvalidOperation
from uuid import uuid4


class Rule(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Rule(message)


def price(x):
    try:
        n = D(str(x))
        require(
            n.is_finite()
            and D("0.000000000001") <= n <= 10**12
            and n.as_tuple().exponent >= -12,
            "Проверьте цену и точность",
        )
        return n
    except InvalidOperation:
        raise Rule("Некорректное число")


def submit(s, side, amount, limit=None, sl=None, tp=None):
    orders = s["orders"]
    require(side in ("long", "short"), "Выберите направление")
    kind = "limit" if limit is not None else "market"
    require(
        sum(o["kind"] == kind for o in orders) < 5, "Все пять мест этого типа заняты"
    )
    reserved = sum(D(o["amount"]) for o in orders)
    amount = price(amount)
    require(
        D("0.01") <= amount <= s["capital"] + s["pnl"] - reserved,
        "Недостаточно свободных средств или объём меньше 0,01",
    )
    current = s["last_price"]
    entry = price(limit) if limit is not None else current
    long = side == "long"
    if limit is not None:
        require(
            entry < current if long else entry > current,
            "Лимит покупки должен быть ниже рынка, продажи — выше",
        )
    if sl is not None:
        require(
            price(sl) < entry if long else price(sl) > entry,
            "Стоп не с той стороны входа",
        )
    if tp is not None:
        require(
            price(tp) > entry if long else price(tp) < entry,
            "Цель не с той стороны входа",
        )
    orders.append(
        dict(
            id=uuid4().hex,
            side=side,
            kind=kind,
            entry=str(entry),
            sl=sl,
            tp=tp,
            amount=str(amount),
            opened=None if limit is not None else s["cursor_min"],
        )
    )


def protect(s, order, sl, tp):
    """Replace both levels atomically. Only future minutes can trigger them."""
    require(order["opened"] is not None, "Лимитная заявка ещё не исполнена")
    current = s["last_price"]
    long = order["side"] == "long"
    if sl is not None:
        require(
            price(sl) < current if long else price(sl) > current,
            "Стоп должен быть ниже текущей цены"
            if long
            else "Стоп должен быть выше текущей цены",
        )
    if tp is not None:
        require(
            price(tp) > current if long else price(tp) < current,
            "Тейк должен быть выше текущей цены"
            if long
            else "Тейк должен быть ниже текущей цены",
        )
    order.update(sl=sl, tp=tp)


def breakeven(s, order):
    require(order["opened"] is not None, "Лимитная заявка ещё не исполнена")
    entry = D(order["entry"])
    direction = 1 if order["side"] == "long" else -1
    require(
        (s["last_price"] - entry) * direction > 0,
        "Перенос в безубыток доступен, когда позиция в прибыли",
    )
    require(
        order["sl"] is None or (D(order["sl"]) - entry) * direction < 0,
        "Стоп уже на цене входа или лучше",
    )
    protect(s, order, order["entry"], order["tp"])


def settle(s, order, reason, value):
    s["orders"].remove(order)
    if order["opened"] is None:
        return None
    diff = (D(value) - D(order["entry"])) / D(order["entry"])
    profit = (
        D(order["amount"]) * diff * (1 if order["side"] == "long" else -1)
    ).quantize(D(".00000001"))
    s["pnl"] += profit
    return (
        s["id"],
        s["symbol"],
        order["side"],
        order["amount"],
        order["entry"],
        value,
        order["sl"],
        order["tp"],
        order["opened"],
        s["cursor_min"],
        profit,
        reason,
    )


def flatten(s, reason):
    return [t for o in s["orders"][:] if (t := settle(s, o, reason, s["last_price"]))]


def advance(s, bars):
    trades = []
    for minute, _, high, low, close in bars:
        require(minute == s["cursor_min"], "В истории пропуск, шаг отменён")
        s.update(cursor_min=minute + 1, last_price=D(close))
        for o in s["orders"][:]:
            long = o["side"] == "long"
            if o["opened"] is None:
                if D(low) <= D(o["entry"]) if long else D(high) >= D(o["entry"]):
                    o["opened"] = minute + 1
                else:
                    continue
            for field, reason in (("sl", "SL"), ("tp", "TP")):
                if o[field] is None:
                    continue
                value = D(o[field])
                down = (field == "sl") == long
                if D(low) <= value if down else D(high) >= value:
                    trades.append(settle(s, o, reason, value))
                    break
    return trades

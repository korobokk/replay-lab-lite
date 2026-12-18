from decimal import Decimal as D
import pytest
import engine as e
from jobs import stamp


def session():
    return dict(
        id=1,
        symbol="BTCUSDT",
        orders=[],
        capital=D(10000),
        pnl=D(0),
        last_price=D(100),
        cursor_min=10,
    )


def test_ten_slots():
    s = session()
    for _ in range(5):
        e.submit(s, "long", "100")
        e.submit(s, "short", "100", "101")
    for x in (None, "101"):
        with pytest.raises(e.Rule):
            e.submit(s, "short", "100", x)
    assert not e.advance(s, [(10, "100", "101", "99", "100")])
    assert len(s["orders"]) == 10 and all(o["opened"] for o in s["orders"])
    assert len(e.flatten(s, "finish")) == 10


def test_limit_touch_and_sl_first():
    s = session()
    e.submit(s, "long", "90", "90", "85", "105")
    assert not e.advance(s, [(10, "100", "101", "90", "92")])
    assert s["orders"][0]["entry"] == "90"
    (t,) = e.advance(s, [(11, "92", "105", "85", "100")])
    assert t[-1] == "SL" and t[-2] == -5
    assert t[8:10] == (11, 12)


def test_240_minutes():
    s = session()
    e.submit(s, "short", "200", tp="90")
    (t,) = e.advance(
        s, [(i, "100", "100", "90" if i == 26 else "99", "100") for i in range(10, 250)]
    )
    assert s["cursor_min"] == 250 and t[9] == 27 and t[-2] == 20


def test_switch():
    s = session()
    e.submit(s, "long", "100", "90")
    e.submit(s, "long", "100")
    (t,) = e.flatten(s, "switch")
    assert t[-1] == "switch" and not s["orders"]


def test_invalid():
    s = session()
    for v in ("0", "NaN", "-100", "99999", "Infinity"):
        with pytest.raises(e.Rule):
            e.submit(s, "short", v)
    with pytest.raises(e.Rule):
        e.advance(s, [(15, "10", "10", "10", "10")])


def test_time():
    assert stamp(1500, 0, True) == "T+1d 01:00"
    assert stamp(0, 0, False) == "1970-01-01 00:00 UTC"


@pytest.mark.parametrize(
    "side,close,sl,tp",
    [
        ("long", "110", "105", "120"),
        ("short", "90", "95", "80"),
    ],
)
def test_adjust_levels_at_current_price(side, close, sl, tp):
    s = session()
    e.submit(s, side, "100")
    (o,) = s["orders"]
    e.advance(s, [(10, "100", "115", "85", close)])
    e.protect(s, o, sl, tp)
    with pytest.raises(e.Rule):
        e.protect(s, o, None, close)
    with pytest.raises(e.Rule):
        e.protect(s, o, tp, None)
    with pytest.raises(e.Rule):
        e.breakeven(s, o)
    assert (o["sl"], o["tp"]) == (sl, tp)
    e.protect(s, o, None, tp)
    assert o["sl"] is None
    (trade,) = e.advance(s, [(11, close, "120", "80", close)])
    assert trade[6:8] == (None, tp) and trade[-2:] == (D(20), "TP")


@pytest.mark.parametrize(
    "side,close,tp",
    [
        ("long", "110", "120"),
        ("short", "90", "80"),
    ],
)
def test_breakeven_only_when_profitable(side, close, tp):
    s = session()
    e.submit(s, side, "100", tp=tp)
    (o,) = s["orders"]
    with pytest.raises(e.Rule):
        e.breakeven(s, o)
    e.advance(s, [(10, "100", "111", "89", str(200 - int(close)))])
    with pytest.raises(e.Rule):
        e.breakeven(s, o)
    e.advance(s, [(11, "100", "111", "89", close)])
    e.breakeven(s, o)
    assert o["sl"] == o["entry"] and o["tp"] == tp
    (trade,) = e.advance(s, [(12, close, "110", "90", "100")])
    assert trade[6:8] == ("100", tp) and trade[-2:] == (0, "SL")


def test_protection_on_filled_limit_only():
    s = session()
    e.submit(s, "long", "100", limit="90")
    (o,) = s["orders"]
    with pytest.raises(e.Rule):
        e.protect(s, o, "85", None)
    with pytest.raises(e.Rule):
        e.breakeven(s, o)
    e.advance(s, [(10, "100", "105", "90", "95")])
    e.protect(s, o, "85", "101")
    e.breakeven(s, o)
    assert (o["sl"], o["tp"]) == ("90", "101")

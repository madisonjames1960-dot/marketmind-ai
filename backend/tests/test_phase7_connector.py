"""Phase 7: the MT5 connector's trading code, run against a fake MetaTrader5 module (no Windows or MT5 here).
Checks: lot size from risk (rounded down), the stop-loss sent with the order and read back, a missing stop
→ set again → else close, price-moved and too-small refusals, and that it never touches positions it didn't open."""
import importlib.util
import os
from collections import namedtuple

import pytest

spec = importlib.util.spec_from_file_location(
    "mm_connector", os.path.join(os.path.dirname(__file__), "..", "..", "connector", "marketmind_mt5_connector.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

Info = namedtuple("Info", "name trade_mode trade_tick_size trade_tick_value trade_tick_value_loss point volume_min volume_step "
                          "volume_max filling_mode trade_stops_level")
Tick = namedtuple("Tick", "bid ask")
Pos = namedtuple("Pos", "ticket identifier symbol type volume price_open price_current sl tp profit swap magic comment")
Res = namedtuple("Res", "retcode order price comment")


class FakeMT5:
    TRADE_ACTION_DEAL, TRADE_ACTION_SLTP = 1, 6
    ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN = 0, 1, 2
    ORDER_TIME_GTC = 0
    TRADE_RETCODE_DONE, TRADE_RETCODE_PLACED = 10009, 10008

    def __init__(self, keep_sl=True, accept_sltp=True):
        self.keep_sl, self.accept_sltp = keep_sl, accept_sltp
        self.sent, self.positions = [], {}
        self.info = Info("EURUSDm", 4, 0.00001, 1.0, 1.0, 0.00001, 0.01, 0.01, 100, 1, 0)

    def symbol_info(self, name):
        return self.info if name == "EURUSDm" else None

    def symbols_get(self, pattern):
        return [self.info]

    def symbol_select(self, name, on):
        return name == "EURUSDm"

    def symbol_info_tick(self, name):
        return Tick(1.10000, 1.10002)

    def positions_get(self, symbol=None, ticket=None):
        ps = list(self.positions.values())
        if ticket is not None:
            ps = [p for p in ps if p.ticket == ticket]
        return tuple(ps)

    def order_send(self, req):
        self.sent.append(req)
        if req["action"] == self.TRADE_ACTION_SLTP:
            if self.accept_sltp:
                p = self.positions[req["position"]]
                self.positions[p.ticket] = p._replace(sl=req["sl"], tp=req["tp"])
            return Res(10009, 0, 0, "done")
        if "position" in req:  # closing
            self.positions.pop(req["position"], None)
            return Res(10009, 555, req["price"], "done")
        t = 1000 + len(self.sent)
        self.positions[t] = Pos(t, t, req["symbol"], req["type"], req["volume"], req["price"], req["price"],
                                req["sl"] if self.keep_sl else 0.0, req["tp"], 0.0, 0.0, req["magic"], req["comment"])
        return Res(10009, t, req["price"], "done")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(C.time, "sleep", lambda s: None)


def order(**kw):
    return {"id": "o1", "action": "open", "symbol": "EURUSD", "side": "buy", "stop_loss": 1.0950, "take_profit": 1.1100,
            "risk_amount": 125.0, "currency": "USD", "reference_price": 1.1000, "max_price_move_pct": 0.3, "comment": "MM abcd1234", **kw}


def test_lots_from_risk_rounded_down():
    info = {"trade_tick_size": 0.00001, "trade_tick_value": 1.0, "volume_step": 0.01, "volume_max": 100}
    lots, per_lot = C.lots_for_risk(info, 1.10002, 1.0950, 125.0)
    assert per_lot == pytest.approx(502.0) and lots == 0.24  # 125 / 502 = 0.249 → 0.24, never rounded up


def test_open_with_stop_attached_and_confirmed():
    mt5 = FakeMT5()
    r = C.open_trade(mt5, order(), "USD")
    assert r["ok"] and r["stop_confirmed"] and r["symbol"] == "EURUSDm" and r["volume"] == 0.24
    deal = mt5.sent[0]
    assert deal["sl"] == 1.0950 and deal["tp"] == 1.1100 and deal["magic"] == C.MAGIC


def test_missing_stop_is_set_again_or_the_trade_is_closed():
    mt5 = FakeMT5(keep_sl=False)
    r = C.open_trade(mt5, order(), "USD")
    assert r["stop_confirmed"] and mt5.sent[1]["action"] == FakeMT5.TRADE_ACTION_SLTP
    mt5 = FakeMT5(keep_sl=False, accept_sltp=False)
    r = C.open_trade(mt5, order(), "USD")
    assert r["ok"] and r["stop_confirmed"] is False and r["closed_again"] is True and mt5.positions == {}


def test_refusals_price_moved_too_small_wrong_side():
    mt5 = FakeMT5()
    assert "moved too far" in C.open_trade(mt5, order(reference_price=1.0900), "USD")["message"]
    assert "Too small" in C.open_trade(mt5, order(risk_amount=1.0), "USD")["message"]
    assert "past the stop-loss" in C.open_trade(mt5, order(stop_loss=1.1001, reference_price=1.1), "USD")["message"]
    assert "currency" in C.open_trade(mt5, order(currency="EUR"), "USD")["message"]
    assert mt5.sent == []  # nothing was sent for any of these


def test_close_only_touches_marketmind_positions():
    mt5 = FakeMT5()
    r = C.open_trade(mt5, order(), "USD")
    mine = r["ticket"]
    mt5.positions[42] = Pos(42, 42, "EURUSDm", 0, 1.0, 1.1, 1.1, 1.09, 1.2, 0, 0, 0, "my own trade")
    assert "left alone" in C.close_trade(mt5, {"ticket": 42})["message"]
    assert C.close_trade(mt5, {"ticket": mine})["ok"] and 42 in mt5.positions and mine not in mt5.positions
    assert "no longer open" in C.close_trade(mt5, {"ticket": mine})["message"]


def test_config_asks_before_allowing_trading(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "CONFIG", str(tmp_path / "c.json"))
    answers = iter(["mmc_abc", "no"])
    cfg = C.load_config(ask=lambda q: next(answers))
    assert cfg["allow_trading"] is False
    (tmp_path / "c.json").unlink()
    answers = iter(["mmc_abc", "YES"])
    assert C.load_config(ask=lambda q: next(answers))["allow_trading"] is True

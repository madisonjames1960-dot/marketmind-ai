"""Connections + Portfolio API. Every query is limited to the signed-in user's own accounts.
There is no endpoint here that can place, change or cancel an order."""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.brokers import gateway, portfolio, service
from app.brokers.service import ConnectError
from app.core import audit
from app.core.db import get_db
from app.core.logging import log
from app.models import BrokerTrade, ConnectedAccount, EncryptedCredential, User

router = APIRouter(tags=["connections"])


def _acct(db: Session, user: User, account_id: str) -> ConnectedAccount:
    try:
        aid = uuid.UUID(account_id)
    except ValueError:
        raise HTTPException(404, "Not found.") from None
    a = db.scalar(select(ConnectedAccount).where(ConnectedAccount.id == aid, ConnectedAccount.user_id == user.id))
    if not a:
        raise HTTPException(404, "Not found.")
    return a


def _fail(e: ConnectError):
    raise HTTPException(e.status, e.message)


class NewAccount(BaseModel):
    provider: Literal["paper", "binance", "bybit", "okx", "mt5"]
    environment: Literal["demo", "live"] = "demo"
    label: str = Field("", max_length=80)


class Keys(BaseModel):
    api_key: str = Field(min_length=8, max_length=200)
    api_secret: str = Field(min_length=8, max_length=300)
    passphrase: str | None = Field(None, max_length=100)


class Edit(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=80)
    paused: bool | None = None


class PaperReset(BaseModel):
    balance: float = Field(10000, ge=100, le=10_000_000)


@router.get("/connections")
def list_connections(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    accts = db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user.id).order_by(ConnectedAccount.created_at)).all()
    creds = {c.account_id: c for c in db.scalars(select(EncryptedCredential).where(EncryptedCredential.account_id.in_([a.id for a in accts])))}
    out = []
    for a in accts:
        v = portfolio.account_view(db, a)
        c = creds.get(a.id)
        v["key_hint"] = c.api_key_hint if c else None
        out.append(v)
    return {"accounts": out, "gateway_ready": gateway.configured()}


@router.get("/connections/gateway-check")
def gateway_check(user: User = Depends(get_current_user)):
    """Proves the whole path works without touching any real account: the gateway is up in Frankfurt, holds the
    matching key, accepts our signature, opens a sealed (fake) key, and each exchange answers 'key not valid'."""
    from app.brokers import vault
    if not gateway.configured():
        return {"ok": False, "message": "The broker gateway is not set up yet."}
    try:
        h = gateway.health()
    except gateway.GatewayUnavailable as e:
        return {"ok": False, "message": str(e)}
    out = {"region": h.get("region"), "keys_match": h.get("key_id") == vault.key_id(), "exchanges": {}}
    fake = vault.seal("mmcheck0000000000000000000000000000000000000000000000000000000000",
                      "mmcheck0000000000000000000000000000000000000000000000000000000000", "mmcheck")
    for p in service.CRYPTO:
        try:
            r = gateway.read_account(p, "live", fake, include_trades=False)
            reached = r.get("error") == "bad_key"
            out["exchanges"][p] = {"reached": reached, "answer": r.get("error") or "ok", "message": r.get("message")}
        except gateway.GatewayUnavailable as e:
            out["exchanges"][p] = {"reached": False, "answer": "gateway_error", "message": str(e)}
    out["ok"] = out["keys_match"] and all(x["reached"] for x in out["exchanges"].values())
    return out


@router.post("/connections")
def create_connection(body: NewAccount, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.provider in service.CRYPTO and not gateway.configured():
        raise HTTPException(503, "The broker gateway is not set up yet, so exchange keys cannot be checked.")
    try:
        acct, token = service.create_account(db, user.id, body.provider, body.label, body.environment)
    except ConnectError as e:
        _fail(e)
    audit.record(db, "connection_created", "broker", user.id,
                 {"account_id": str(acct.id), "provider": acct.provider, "environment": acct.environment}, client_ip(request))
    db.commit()
    return {"account": portfolio.account_view(db, acct), "connector_token": token}


@router.post("/connections/{account_id}/keys")
def add_keys(account_id: str, body: Keys, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _acct(db, user, account_id)
    try:
        result = service.save_credentials(db, acct, body.api_key, body.api_secret, body.passphrase)
    except ConnectError as e:
        db.rollback()
        _fail(e)
    audit.record(db, "connection_key_checked", "broker", user.id,
                 {"account_id": str(acct.id), "accepted": result["ok"], "reason": result.get("error"),
                  "permissions": acct.permissions}, client_ip(request))
    db.commit()
    return {**result, "account": portfolio.account_view(db, acct)}


@router.post("/connections/{account_id}/sync")
def sync_now(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _acct(db, user, account_id)
    try:
        result = service.sync(db, acct)
    except ConnectError as e:
        _fail(e)
    db.commit()
    return {**result, "account": portfolio.account_view(db, acct)}


@router.post("/connections/{account_id}/connector-token")
def new_token(account_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _acct(db, user, account_id)
    if acct.provider != "mt5":
        raise HTTPException(400, "Only MetaTrader 5 connections use a connector code.")
    token = service.new_connector_token(db, acct)
    audit.record(db, "connector_token_replaced", "broker", user.id, {"account_id": str(acct.id)}, client_ip(request))
    db.commit()
    return {"connector_token": token}


@router.patch("/connections/{account_id}")
def edit(account_id: str, body: Edit, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _acct(db, user, account_id)
    if body.label is not None:
        acct.label = body.label.strip()
    if body.paused is not None:
        if body.paused:
            acct.status = "disabled"
        elif acct.status == "disabled":
            acct.status = "connected" if acct.last_sync_at else ("awaiting_credentials" if acct.provider in service.CRYPTO else "awaiting_connector")
        audit.record(db, "connection_paused" if body.paused else "connection_resumed", "broker", user.id,
                     {"account_id": str(acct.id)}, client_ip(request))
    db.commit()
    return {"account": portfolio.account_view(db, acct)}


@router.post("/connections/{account_id}/paper-reset")
def paper_reset(account_id: str, body: PaperReset, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _acct(db, user, account_id)
    try:
        service.reset_paper(db, acct, body.balance)
    except ConnectError as e:
        _fail(e)
    audit.record(db, "paper_account_reset", "broker", user.id, {"account_id": str(acct.id), "balance": body.balance}, client_ip(request))
    db.commit()
    return {"account": portfolio.account_view(db, acct)}


@router.delete("/connections/{account_id}")
def remove(account_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = _acct(db, user, account_id)
    audit.record(db, "connection_removed", "broker", user.id,
                 {"account_id": str(acct.id), "provider": acct.provider, "label": acct.label}, client_ip(request))
    db.delete(acct)  # sealed key, tokens, snapshots and copied history go with it
    db.commit()
    return {"ok": True}


@router.get("/portfolio")
def get_portfolio(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return portfolio.build(db, user.id)


@router.get("/portfolio/history")
def history(account_id: str | None = None, limit: int = 100, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(BrokerTrade, ConnectedAccount.label).join(ConnectedAccount, ConnectedAccount.id == BrokerTrade.account_id) \
        .where(ConnectedAccount.user_id == user.id)
    if account_id:
        q = q.where(ConnectedAccount.id == _acct(db, user, account_id).id)
    rows = db.execute(q.order_by(BrokerTrade.executed_at.desc()).limit(max(1, min(limit, 500)))).all()
    return {"trades": [{"account": label, "symbol": t.symbol, "side": t.side, "quantity": t.quantity, "price": t.price,
                        "fee": t.fee, "fee_currency": t.fee_currency, "realized_pl": t.realized_pl, "pl_currency": t.pl_currency,
                        "kind": t.kind, "executed_at": t.executed_at.isoformat()} for t, label in rows]}


# ------------------------------------------------------------------ MT5 connector (no browser cookie; uses its own code)

class MT5Account(BaseModel):
    login: int
    server: str = Field("", max_length=120)
    company: str = Field("", max_length=120)
    currency: str = Field(min_length=2, max_length=10)
    balance: float
    equity: float
    margin: float = 0.0
    margin_free: float = 0.0
    profit: float = 0.0
    leverage: int | None = None
    trade_mode: int = Field(ge=0, le=2)
    trade_allowed: bool = False


class MT5Position(BaseModel):
    ticket: int
    symbol: str = Field(max_length=40)
    type: int = Field(ge=0, le=1)
    volume: float
    price_open: float
    price_current: float
    sl: float = 0.0
    tp: float = 0.0
    profit: float = 0.0
    swap: float = 0.0


class MT5Order(BaseModel):
    ticket: int
    symbol: str = Field(max_length=40)
    type: int
    volume: float = Field(alias="volume_current")
    price_open: float = 0.0
    sl: float = 0.0
    time_setup: int | None = None

    model_config = {"populate_by_name": True}


class MT5Deal(BaseModel):
    ticket: int
    symbol: str = Field("", max_length=40)
    type: int
    entry: int = 0
    volume: float = 0.0
    price: float = 0.0
    commission: float = 0.0
    swap: float = 0.0
    fee: float = 0.0
    profit: float = 0.0
    time: int
    position_id: int | None = None


class MT5Push(BaseModel):
    connector_version: str = Field("", max_length=20)
    trading_enabled: bool = False  # the user's own switch in connector_config.json
    account: MT5Account
    positions: list[MT5Position] = Field(default_factory=list, max_length=500)
    orders: list[MT5Order] = Field(default_factory=list, max_length=500)
    deals: list[MT5Deal] = Field(default_factory=list, max_length=1000)


@router.post("/connector/mt5/push")
def mt5_push(body: MT5Push, request: Request, db: Session = Depends(get_db)):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    acct = service.mt5_account_by_token(db, token)
    if not acct or acct.provider != "mt5":
        raise HTTPException(401, "Connector code not recognised. Copy a new code from the Connections page.")
    first = acct.last_sync_at is None
    try:
        result = service.mt5_push(db, acct, body.model_dump())
    except ConnectError as e:
        db.commit()
        _fail(e)
    if first:
        audit.record(db, "mt5_connector_first_contact", "broker", acct.user_id, {"account_id": str(acct.id)}, client_ip(request))
    from app.trading import agent, service as trading
    trading.watchdog_checkin(db, acct.user_id)
    if result.get("ok"):
        trading.monitor(db, acct.user_id)
        try:  # tested strategies that are switched on look for new signals (rate-limited per strategy)
            from app.models import User as _User
            from app.trading import signals
            with db.begin_nested():
                signals.scan(db, db.get(_User, acct.user_id))
        except Exception:
            log.exception("strategy scan during PC check-in failed")
        result["work"] = agent.work_for(db, acct, body.trading_enabled)
    db.commit()
    return result


class MT5Result(BaseModel):
    client_order_id: str = Field(max_length=40)
    ok: bool
    error: str | None = Field(None, max_length=500)
    ticket: int | None = None
    broker_symbol: str | None = Field(None, max_length=40)
    volume: float | None = None
    units: float | None = None
    price: float | None = None
    sl: float | None = None
    sl_confirmed: bool = False
    closed_for_safety: bool = False
    risk_money: float | None = None
    profit: float | None = None


def _connector_account(request: Request, db: Session) -> ConnectedAccount:
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    acct = service.mt5_account_by_token(db, token)
    if not acct or acct.provider != "mt5":
        raise HTTPException(401, "Connector code not recognised. Copy a new code from the Connections page.")
    return acct


@router.post("/connector/mt5/result")
def mt5_result(body: MT5Result, request: Request, db: Session = Depends(get_db)):
    from app.trading import agent
    acct = _connector_account(request, db)
    out = agent.record_result(db, acct, body.model_dump())
    db.commit()
    return out

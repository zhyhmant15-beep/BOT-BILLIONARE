\
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Dict, Any
import json

from sqlalchemy import (
    create_engine, MetaData, Table, Column, Integer, String, Float, DateTime, Text, Boolean, ForeignKey, Index
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

class Database:
    def __init__(self, url: str, echo: bool=False):
        self.engine: Engine = create_engine(url, echo=echo, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
        self.metadata = MetaData()

        self.tokens = Table(
            "tokens", self.metadata,
            Column("id", Integer, primary_key=True),
            Column("chain", String(32), index=True),
            Column("mint", String(80), unique=True, index=True),
            Column("symbol", String(64), nullable=True, index=True),
            Column("name", String(128), nullable=True),
            Column("creator", String(80), nullable=True),
            Column("created_at", DateTime, default=datetime.utcnow),
            Column("source", String(32), default="pumpfun"),
            Column("raw", Text, nullable=True),
        )

        self.pairs = Table(
            "pairs", self.metadata,
            Column("id", Integer, primary_key=True),
            Column("mint", String(80), index=True),
            Column("pair_address", String(120), unique=True, index=True),
            Column("dex_id", String(64)),
            Column("base_symbol", String(64)),
            Column("quote_symbol", String(64)),
            Column("pair_created_at", DateTime, nullable=True),
        )

        self.metrics = Table(
            "metrics", self.metadata,
            Column("id", Integer, primary_key=True),
            Column("mint", String(80), index=True),
            Column("pair_address", String(120), index=True),
            Column("ts", DateTime, index=True),
            Column("price_usd", Float, nullable=True),
            Column("price_native", String(64), nullable=True),
            Column("liquidity_usd", Float, nullable=True),
            Column("volume_5m_usd", Float, nullable=True),
            Column("buys_5m", Integer, nullable=True),
            Column("sells_5m", Integer, nullable=True),
            Column("price_change_5m", Float, nullable=True),
            Column("price_change_1h", Float, nullable=True),
            Column("fdv", Float, nullable=True),
            Column("marketcap", Float, nullable=True),
            Column("raw", Text, nullable=True),
        )
        Index("idx_metrics_mint_ts", self.metrics.c.mint, self.metrics.c.ts)

        self.blacklists = Table(
            "blacklists", self.metadata,
            Column("id", Integer, primary_key=True),
            Column("type", String(32), index=True),   # coin | developer
            Column("value", String(120), unique=False, index=True),
            Column("reason", Text, nullable=True),
            Column("created_at", DateTime, default=datetime.utcnow, index=True),
        )

        self.events = Table(
            "events", self.metadata,
            Column("id", Integer, primary_key=True),
            Column("mint", String(80), index=True),
            Column("event_type", String(32), index=True),  # pump | rug | tier1 | cex_listing
            Column("ts", DateTime, default=datetime.utcnow, index=True),
            Column("severity", String(16), default="info"),
            Column("details", Text, nullable=True),
        )

        self.session_maker = sessionmaker(bind=self.engine)

    def create_all(self):
        self.metadata.create_all(self.engine)

    # --------- helper inserts (простой sync API) ---------
    def upsert_token(self, chain: str, mint: str, symbol: Optional[str], name: Optional[str],
                     creator: Optional[str], raw: Optional[Dict[str, Any]]):
        with self.engine.begin() as conn:
            r = conn.execute(self.tokens.select().where(self.tokens.c.mint == mint)).fetchone()
            if r is None:
                conn.execute(self.tokens.insert().values(
                    chain=chain, mint=mint, symbol=symbol, name=name, creator=creator,
                    raw=json.dumps(raw) if raw else None
                ))

    def insert_pair(self, mint: str, pair_address: str, dex_id: str, base_symbol: str, quote_symbol: str, pair_created_at: Optional[datetime]):
        with self.engine.begin() as conn:
            r = conn.execute(self.pairs.select().where(self.pairs.c.pair_address == pair_address)).fetchone()
            if r is None:
                conn.execute(self.pairs.insert().values(
                    mint=mint, pair_address=pair_address, dex_id=dex_id,
                    base_symbol=base_symbol, quote_symbol=quote_symbol,
                    pair_created_at=pair_created_at
                ))

    def insert_metric(self, mint: str, pair_address: str, ts: datetime, payload: Dict[str, Any]):
        with self.engine.begin() as conn:
            conn.execute(self.metrics.insert().values(
                mint=mint,
                pair_address=pair_address,
                ts=ts,
                price_usd=payload.get("price_usd"),
                price_native=payload.get("price_native"),
                liquidity_usd=payload.get("liquidity_usd"),
                volume_5m_usd=payload.get("volume_5m_usd"),
                buys_5m=payload.get("buys_5m"),
                sells_5m=payload.get("sells_5m"),
                price_change_5m=payload.get("price_change_5m"),
                price_change_1h=payload.get("price_change_1h"),
                fdv=payload.get("fdv"),
                marketcap=payload.get("marketcap"),
                raw=json.dumps(payload.get("raw")) if payload.get("raw") is not None else None
            ))

    def upsert_blacklist(self, btype: str, value: str, reason: str | None = None):
        with self.engine.begin() as conn:
            # allow duplicates across types but avoid exact duplicates
            existing = conn.execute(
                self.blacklists.select().where((self.blacklists.c.type == btype) & (self.blacklists.c.value == value))
            ).fetchone()
            if existing is None:
                conn.execute(self.blacklists.insert().values(type=btype, value=value, reason=reason))

    def load_blacklists(self):
        with self.engine.begin() as conn:
            rows = conn.execute(self.blacklists.select()).fetchall()
        coins = {r.value for r in rows if r.type == 'coin'}
        devs  = {r.value for r in rows if r.type == 'developer'}
        return {"coins": coins, "developers": devs}

    def insert_event(self, mint: str, event_type: str, ts: datetime, severity: str, details: Dict[str, Any]):
        with self.engine.begin() as conn:
            conn.execute(self.events.insert().values(
                mint=mint, event_type=event_type, ts=ts, severity=severity, details=json.dumps(details)
            ))

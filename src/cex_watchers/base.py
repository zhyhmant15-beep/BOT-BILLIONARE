from __future__ import annotations
import asyncio
import logging
import re
import time
from typing import List, Dict, Any, Iterable
import httpx

from config import Settings
from storage import Database

log = logging.getLogger("cex")

# Принимаем только «похожие на тикеры» символы: A-Z/0-9, длина 2..8
VALID_SYM = re.compile(r"^[A-Z0-9]{2,8}$")

# Частые «мусорные» слова, которые совпадают с HTML и не являются тикерами
STOPWORDS = {
    "TEST", "LIVE", "APP", "RISK", "DEV", "DEVELOPMEN", "EXCLUSIVE", "UNIQUE", "PLAY",
    "CAT", "DOG", "COIN", "ART", "ACTS", "INIT", "TRA", "SE", "ER", "GC", "RC", "TM",
    "UP", "WHY", "SCI", "ROM", "ROME", "MAC", "DAD", "OST", "CHAN", "ALAN", "EVERY",
    "WORD", "PROVE", "RIP", "PUP", "BULLISH", "BULL", "ELON", "INU", "$"
}

def normalize_symbols(symbols: Iterable[str]) -> List[str]:
    out = []
    for s in symbols:
        if not s:
            continue
        u = s.strip().upper()
        if not VALID_SYM.match(u):
            continue
        if u in STOPWORDS:
            continue
        out.append(u)
    seen = set(); uniq = []
    for s in out:
        if s not in seen:
            uniq.append(s); seen.add(s)
    return uniq

def build_symbol_regex(sym: str) -> re.Pattern:
    pattern = rf"(?<![A-Z0-9]){re.escape(sym)}(?![A-Z0-9])"
    return re.compile(pattern)

class BaseWatcher:
    name: str = "base"

    async def fetch_raw(self, client: httpx.AsyncClient, url: str) -> str:
        r = await client.get(url, timeout=20, headers={
            "User-Agent": "pattern-bot/1.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        })
        r.raise_for_status()
        return r.text

    async def find_mentions(
        self,
        html: str,
        symbols: Iterable[str],
        keywords: Iterable[str],
        case_sensitive: bool
    ) -> List[Dict[str, Any]]:
        if keywords:
            html_kw = html if case_sensitive else html.lower()
            if not any((k if case_sensitive else k.lower()) in html_kw for k in keywords if k):
                return []
        syms = normalize_symbols(symbols)
        if not syms:
            return []
        html_u = html.upper()
        hits = []
        for s in syms:
            rx = build_symbol_regex(s)
            if rx.search(html_u):
                hits.append({"symbol": s})
        return hits

class BinanceWatcher(BaseWatcher):
    name = "binance"

class OKXWatcher(BaseWatcher):
    name = "okx"

class MEXCWatcher(BaseWatcher):
    name = "mexc"

class CEXWatcher:
    """Дедуп (6 часов) для (биржа, символ), чтобы не спамить одинаковыми упоминаниями."""
    def __init__(self, settings: Settings, db: Database, watchers: List[BaseWatcher]):
        self.settings = settings
        self.db = db
        self.watchers = watchers
        self.client = httpx.AsyncClient(headers={"User-Agent": "pattern-bot/1.0"})
        self._seen: Dict[tuple, float] = {}

    async def run(self):
        while True:
            try:
                await self._tick()
            except Exception as e:
                log.debug("CEX watcher soft error: %s", e)
            await asyncio.sleep(self.settings.app.cex_poll_interval)

    async def _tick(self):
        with self.db.engine.begin() as conn:
            rows = conn.execute(self.db.tokens.select()).fetchall()
        symbols = list({(r.symbol or "").strip() for r in rows if r.symbol})
        symbols_norm = normalize_symbols(symbols)

        for w in self.watchers:
            src = self.settings.cex_sources.get(w.name)
            if not src:
                continue
            if isinstance(src, dict) and (src.get("enabled") is False):
                continue

            url = src["url"]
            keywords = src.get("keywords", [])
            try:
                html = await w.fetch_raw(self.client, url)
            except httpx.HTTPStatusError as he:
                log.debug("CEX %s returned %s, skip: %s", w.name, he.response.status_code, url)
                continue
            except Exception as e:
                log.debug("CEX %s fetch error: %s", w.name, e)
                continue

            hits = await w.find_mentions(html, symbols_norm, keywords, case_sensitive=self.settings.rules.cex.symbols_case_sensitive)
            if not hits:
                continue

            import time
            now = time.time()
            ttl = 6 * 3600
            self._seen = {k: t for k, t in self._seen.items() if now - t < ttl}

            # проставляем события только по найденным символам без повторов
            hits_set = {h["symbol"] for h in hits}
            for r in rows:
                sym = (r.symbol or "").strip().upper()
                if not sym or sym not in hits_set:
                    continue
                key = (w.name, sym)
                if key in self._seen:
                    continue
                self.db.insert_event(
                    mint=r.mint,
                    event_type="cex_listing",
                    ts=None,
                    severity="info",
                    details={"exchange": w.name, "symbol": sym, "url": url}
                )
                log.info("CEX mention: %s %s", w.name, sym)
                self._seen[key] = now

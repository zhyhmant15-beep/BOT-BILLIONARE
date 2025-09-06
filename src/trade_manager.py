from __future__ import annotations
import asyncio
import logging
from typing import Optional, List, Dict, Any
from traders.bonkbot import BonkBotTrader
from notifier import TelegramNotifier

log = logging.getLogger("trade")

class TradeManager:
    def __init__(self, cfg: dict, notifier: TelegramNotifier, bonk: Optional[BonkBotTrader] = None):
        self.cfg = cfg or {}
        self.enabled = bool(self.cfg.get("enabled", False))
        self.buy_events: List[str] = [e.lower() for e in (self.cfg.get("on_events", {}).get("buy") or [])]
        self.sell_events: List[str] = [e.lower() for e in (self.cfg.get("on_events", {}).get("sell") or [])]
        self.amount_sol: float = float(self.cfg.get("buy_amount_sol", 0.05))
        self.sell_percent: int = int(self.cfg.get("sell_percent", 100))
        self.slippage: Optional[int] = self.cfg.get("slippage_percent")
        self.bonk = bonk
        self.notifier = notifier

    async def handle_event(self, mint: str, event_type: str, payload: Dict[str, Any]):
        if not self.enabled:
            return
        et = (event_type or "").lower()
        # BUY
        if et in self.buy_events and self.bonk is not None:
            res = await self.bonk.buy(mint, self.amount_sol, self.slippage)
            if self.notifier and self.notifier.available():
                await self.notifier.send(f"🟢 BUY signal: {mint}\nEvent: {event_type}\nAmount: {self.amount_sol} SOL\nResult: {res}")
        # SELL
        if et in self.sell_events and self.bonk is not None:
            res = await self.bonk.sell(mint, self.sell_percent)
            if self.notifier and self.notifier.available():
                await self.notifier.send(f"🔴 SELL signal: {mint}\nEvent: {event_type}\nPercent: {self.sell_percent}%\nResult: {res}")

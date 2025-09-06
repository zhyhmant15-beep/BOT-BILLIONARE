from __future__ import annotations
import asyncio
import logging
from typing import Optional
from telethon import TelegramClient, events

log = logging.getLogger("bonkbot")

class BonkBotTrader:
    def __init__(self, api_id: int, api_hash: str, session_file: str, bot_username: str = "bonkbot", dry_run: bool=True):
        self.api_id = api_id
        self.api_hash = api_hash
        self.session_file = session_file
        self.bot_username = bot_username
        self.dry_run = dry_run
        self.client: Optional[TelegramClient] = None

    async def start(self):
        if self.client is None:
            self.client = TelegramClient(self.session_file, self.api_id, self.api_hash)
            await self.client.start()  # при первом запуске запросит код/пароль в консоли
            log.info("Telethon client started (BonkBot).")

    async def ensure(self):
        if self.client is None or not self.client.is_connected():
            await self.start()

    async def buy(self, mint: str, amount_sol: float, slippage: Optional[int]=None):
        await self.ensure()
        cmd = f"/buy {mint} {amount_sol} SOL"
        if slippage is not None:
            cmd += f" slippage {slippage}%"
        if self.dry_run:
            log.info("[DRY RUN] BonkBot BUY: %s", cmd)
            return "dry_run"

        try:

            msg = await self.client.send_message(self.bot_username, cmd)

            log.info("Sent to BonkBot: %s", cmd)

            return msg.id

        except Exception as e:

            log.warning("BonkBot buy failed: %s", e)

            return None


    async def sell(self, mint: str, percent: int = 100):
        await self.ensure()
        percent = max(1, min(100, int(percent)))
        cmd = f"/sell {mint} {percent}%"
        if self.dry_run:
            log.info("[DRY RUN] BonkBot SELL: %s", cmd)
            return "dry_run"
        try:
            msg = await self.client.send_message(self.bot_username, cmd)
            log.info("Sent to BonkBot: %s", cmd)
            return msg.id
        except Exception as e:
            log.warning("BonkBot sell failed: %s", e)
            return None

    async def aclose(self):
        if self.client:
            await self.client.disconnect()

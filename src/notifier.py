from __future__ import annotations
import asyncio
import logging
from typing import Optional
import httpx

log = logging.getLogger("notifier")

class TelegramNotifier:
    def __init__(self, token: Optional[str], chat_id: Optional[str]):
        self.token = (token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self._client = httpx.AsyncClient(timeout=10)

    def available(self) -> bool:
        return bool(self.token and self.chat_id)

    async def send(self, text: str, disable_web_page_preview: bool=True):
        if not self.available():
            return
        try:
            url = f"https://api.telegram.org/bot{self.token}/sendMessage"
            payload = {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": disable_web_page_preview}
            r = await self._client.post(url, json=payload)
            r.raise_for_status()
        except Exception as e:
            log.warning("Telegram notify failed: %s", e)

    async def aclose(self):
        await self._client.aclose()

\
from __future__ import annotations
import logging
from typing import Dict, Any, List, Optional
import httpx

log = logging.getLogger("dexscreener")

class DexscreenerClient:
    """
    Мини-клиент Dexscreener API.
    Документация: https://docs.dexscreener.com/api/reference
    """
    BASE = "https://api.dexscreener.com"

    def __init__(self, chain_id: str = "solana"):
        self.chain_id = chain_id
        self._client = httpx.AsyncClient(timeout=15)

    async def get_pools_by_token(self, token_address: str) -> List[Dict[str, Any]]:
        # /token-pairs/v1/{chainId}/{tokenAddress}
        url = f"{self.BASE}/token-pairs/v1/{self.chain_id}/{token_address}"
        r = await self._client.get(url)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json()

    async def get_pairs_by_token(self, token_address: str) -> Dict[str, Any]:
        # /tokens/v1/{chainId}/{tokenAddresses}
        url = f"{self.BASE}/tokens/v1/{self.chain_id}/{token_address}"
        r = await self._client.get(url)
        if r.status_code == 404:
            return {"pairs": []}
        r.raise_for_status()
        return r.json()

    async def get_pair(self, pair_address: str) -> Dict[str, Any]:
        # /latest/dex/pairs/{chainId}/{pairId}
        url = f"{self.BASE}/latest/dex/pairs/{self.chain_id}/{pair_address}"
        r = await self._client.get(url)
        r.raise_for_status()
        return r.json()

    async def aclose(self):
        await self._client.aclose()

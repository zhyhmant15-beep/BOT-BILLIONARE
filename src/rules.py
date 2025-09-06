\
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict, Any, Optional
from datetime import datetime
import math

@dataclass
class MetricPoint:
    ts: datetime
    price_usd: Optional[float]
    liquidity_usd: Optional[float]
    volume_5m_usd: Optional[float]
    buys_5m: Optional[int]
    sells_5m: Optional[int]
    price_change_5m: Optional[float]
    price_change_1h: Optional[float]

def detect_pump(mint: str, last: MetricPoint, rules: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if last.price_change_5m is None or last.volume_5m_usd is None:
        return None
    if last.price_change_5m >= rules["pump"]["min_price_change_5m"] and last.volume_5m_usd >= rules["pump"]["min_volume_5m_usd"]:
        return {"mint": mint, "type": "pump", "score": last.price_change_5m * math.log10(max(10.0, last.volume_5m_usd))}
    return None

def detect_rug(mint: str, history: List[MetricPoint], rules: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not history:
        return None
    last = history[-1]
    # критерии: сильное падение + малая ликвидность ИЛИ падение и отсутствие покупок
    cond_drop = (last.price_change_5m is not None and last.price_change_5m <= rules["rug"]["max_price_change_5m"])
    cond_low_liq = (last.liquidity_usd is not None and last.liquidity_usd <= rules["rug"]["max_liquidity_usd"])
    if cond_drop and cond_low_liq:
        return {"mint": mint, "type": "rug", "reason": "drop+low_liq"}
    # альтернативный критерий: N минут без покупок (опционально, проверим по истории)
    zero_buy_minutes = rules["rug"]["buys_zero_minutes"]
    if zero_buy_minutes > 0:
        # считаем суммарные покупки за последние N минут по окнам 5m (грубая оценка)
        window = min(len(history), max(1, zero_buy_minutes // 5))
        buys = sum([p.buys_5m or 0 for p in history[-window:]])
        if cond_drop and buys == 0:
            return {"mint": mint, "type": "rug", "reason": "drop+no_buys"}
    return None

def detect_tier1(mint: str, snapshot_sorted_by_vol: List[Dict[str, Any]], rules: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Принимаем срез токенов, отсортированный по 5m объёму (DESC).
    Если mint попадает в top-N и превышает минимальный объём — считаем tier1.
    """
    top_n = rules["tier1"]["top_n_by_5m_volume"]
    min_vol = rules["tier1"]["min_volume_5m_usd"]
    top = snapshot_sorted_by_vol[:top_n]
    for rank, item in enumerate(top, start=1):
        if item["mint"] == mint and (item.get("volume_5m_usd") or 0) >= min_vol:
            return {"mint": mint, "type": "tier1", "rank": rank, "volume_5m_usd": item["volume_5m_usd"]}
    return None

def detect_cex_listing(mint: str, mentions: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    mentions — список попаданий из парсеров CEX (строки анонсов, где встречается символ/адрес).
    """
    if mentions:
        return {"mint": mint, "type": "cex_listing", "matches": mentions}
    return None

from __future__ import annotations
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Set, Optional

from config import Settings
from storage import Database
from dexscreener_client import DexscreenerClient
from rules import MetricPoint, detect_pump, detect_rug, detect_tier1

log = logging.getLogger("analyzer")

def _safe_float(v) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None

def _safe_int(v) -> Optional[int]:
    try:
        if v is None:
            return None
        return int(v)
    except Exception:
        return None

def dex_pair_link(pair_addr: str) -> str:
    return f"https://dexscreener.com/solana/{pair_addr}"

def solscan_token_link(mint: str) -> str:
    # у некоторых mint бывает хвост 'pump'/'bonk' — удаляем лишь суффикс
    pure = mint.replace("pump", "").replace("bonk", "")
    return f"https://solscan.io/token/{pure}"

class Analyzer:
    """
    Пуллинг Dexscreener по монетам из watchlist, вычисление метрик,
    правила pump/rug/tier1, отправка компактных уведомлений в Telegram.
    """

    def __init__(self, settings: Settings, db: Database, watchlist: Set[str], notifier=None, trade_mgr=None):
        self.settings = settings
        self.db = db
        self.watchlist = watchlist
        self.dex = DexscreenerClient(chain_id=settings.app.chain)
        self.notifier = notifier
        self.trade_mgr = trade_mgr

        # кэш последних метрик в памяти
        self.memory: Dict[str, List[MetricPoint]] = {}
        # запоминаем последнюю подходящую pair для mint (для ссылок)
        self.last_pair_by_mint: Dict[str, str] = {}

    async def run(self):
        try:
            while True:
                await self._poll_and_analyze()
                await asyncio.sleep(self.settings.app.analyzer_interval)
        finally:
            await self.dex.aclose()

    async def _poll_and_analyze(self):
        if not self.watchlist:
            return

        for mint in list(self.watchlist):
            try:
                pools = await self.dex.get_pools_by_token(mint)
            except Exception as e:
                log.warning("Dex error for %s: %s", mint, e)
                continue
            if not pools:
                continue

            # Чёрный список монет
            if self._is_blacklisted(mint):
                log.info("REJECT blacklist_db_or_config: %s", mint)
                continue

            pool = pools[0]
            pair_addr = pool.get("pairAddress")
            dex_id = pool.get("dexId")
            base_symbol = (pool.get("baseToken") or {}).get("symbol")
            quote_symbol = (pool.get("quoteToken") or {}).get("symbol")
            pair_created_at_ms = pool.get("pairCreatedAt")
            pair_created_at = datetime.utcfromtimestamp(pair_created_at_ms / 1000.0) if pair_created_at_ms else None

            # Подробная пара
            try:
                pair_details = await self.dex.get_pair(pair_addr)
            except Exception as e:
                log.warning("Pair details error for %s: %s", pair_addr, e)
                continue
            pairs = pair_details.get("pairs", [])
            if not pairs:
                continue
            p = pairs[0]

            # ФИЛЬТРЫ → c причинами
            ok, reason = self._passes_filters(mint, pool, p)
            if not ok:
                log.info("REJECT filters: %s (mint=%s pair=%s)", reason, mint, pair_addr)
                # Пишем в БД причину отказа (полезно для анализа)
                self.db.insert_event(mint, "filter_reject", datetime.utcnow(), "info", {"reason": reason, "pair": pair_addr})
                continue

            # Fake volume (эвристика + внешний чек опционально)
            suspicious = self._is_fake_volume_heuristic(p)
            ext_flag = await self._external_fake_volume_check(mint, pair_addr)
            if ext_flag is True:
                suspicious = True
            if ext_flag is False:
                suspicious = False

            if suspicious:
                reason = "fake_volume"
                log.info("REJECT %s: mint=%s pair=%s", reason, mint, pair_addr)
                self.db.insert_event(mint, "fake_volume", datetime.utcnow(), "warning", {"pair": pair_addr})
                if not self.settings.fake_volume.allow_suspicious:
                    continue

            # Фиксируем пару и запоминаем для ссылок
            self.db.insert_pair(
                mint=mint,
                pair_address=pair_addr,
                dex_id=dex_id,
                base_symbol=base_symbol,
                quote_symbol=quote_symbol,
                pair_created_at=pair_created_at,
            )
            if pair_addr:
                self.last_pair_by_mint[mint] = pair_addr

            # Метрики
            now = datetime.utcnow()
            payload = {
                "price_usd": _safe_float(p.get("priceUsd")),
                "price_native": p.get("priceNative"),
                "liquidity_usd": _safe_float((p.get("liquidity") or {}).get("usd")),
                "volume_5m_usd": _safe_float((p.get("volume") or {}).get("m5")),
                "buys_5m": _safe_int(((p.get("txns") or {}).get("m5") or {}).get("buys")),
                "sells_5m": _safe_int(((p.get("txns") or {}).get("m5") or {}).get("sells")),
                "price_change_5m": _safe_float((p.get("priceChange") or {}).get("m5")),
                "price_change_1h": _safe_float((p.get("priceChange") or {}).get("h1")),
                "fdv": _safe_float(p.get("fdv")),
                "marketcap": _safe_float(p.get("marketCap")),
                "raw": p,
            }
            self.db.insert_metric(mint=mint, pair_address=pair_addr, ts=now, payload=payload)

            mp = MetricPoint(
                ts=now,
                price_usd=payload["price_usd"],
                liquidity_usd=payload["liquidity_usd"],
                volume_5m_usd=payload["volume_5m_usd"],
                buys_5m=payload["buys_5m"],
                sells_5m=payload["sells_5m"],
                price_change_5m=payload["price_change_5m"],
                price_change_1h=payload["price_change_1h"],
            )
            hist = self.memory.setdefault(mint, [])
            hist.append(mp)

        # Чистим историю в памяти
        horizon = timedelta(hours=self.settings.app.in_memory_hours)
        cutoff = datetime.utcnow() - horizon
        for m, hist in list(self.memory.items()):
            self.memory[m] = [x for x in hist if x.ts >= cutoff]
            if not self.memory[m]:
                del self.memory[m]

        # Срез по объёмам (для tier1)
        snapshot = []
        for m, hist in self.memory.items():
            if hist:
                last = hist[-1]
                snapshot.append({"mint": m, "volume_5m_usd": last.volume_5m_usd or 0.0})
        snapshot.sort(key=lambda x: (x["volume_5m_usd"] or 0.0), reverse=True)

        # Детекция событий и нотификации
        alerts_cfg = self.settings.notifications.alerts

        for m, hist in self.memory.items():
            last = hist[-1]
            pair_addr = self.last_pair_by_mint.get(m)
            dex_url = dex_pair_link(pair_addr) if pair_addr else f"https://dexscreener.com/solana/{m}"
            scan_url = solscan_token_link(m)

            # PUMP
            if alerts_cfg.pump:
                ev = detect_pump(m, last, rules=self.settings.__dict__)
                if ev:
                    self.db.insert_event(m, "pump", last.ts, "info", ev)
                    if self.notifier and self.notifier.available():
                        msg = (
                            f"📈 PUMP\n"
                            f"mint: {m}\n"
                            f"Δ5m: {last.price_change_5m}%  •  Vol5m: {last.volume_5m_usd}\n"
                            f"{dex_url}\n{scan_url}"
                        )
                        await self.notifier.send(msg)
                    if self.trade_mgr:
                        await self.trade_mgr.handle_event(m, "pump", ev)

            # RUG
            if alerts_cfg.rug:
                ev = detect_rug(m, hist, rules=self.settings.__dict__)
                if ev:
                    self.db.insert_event(m, "rug", last.ts, "warning", ev)
                    if self.notifier and self.notifier.available():
                        msg = (
                            f"⚠️ RUG\n"
                            f"mint: {m}\n"
                            f"reason: {ev.get('reason')}\n"
                            f"{dex_url}\n{scan_url}"
                        )
                        await self.notifier.send(msg)
                    if self.trade_mgr:
                        await self.trade_mgr.handle_event(m, "rug", ev)

            # TIER1
            if alerts_cfg.tier1:
                ev = detect_tier1(m, snapshot, rules=self.settings.__dict__)
                if ev:
                    self.db.insert_event(m, "tier1", last.ts, "info", ev)
                    if self.notifier and self.notifier.available():
                        msg = (
                            f"🏆 TIER1\n"
                            f"mint: {m}\n"
                            f"rank: {ev.get('rank')}  •  vol5m: {ev.get('volume_5m_usd')}\n"
                            f"{dex_url}\n{scan_url}"
                        )
                        await self.notifier.send(msg)
                    if self.trade_mgr:
                        await self.trade_mgr.handle_event(m, "tier1", ev)

    # ------------------ утилиты ------------------

    def _is_blacklisted(self, mint: str) -> bool:
        settings_set = set(self.settings.blacklists.coins or [])
        db_sets = self.db.load_blacklists()
        return (mint in settings_set) or (mint in db_sets.get("coins", set()))

    def _passes_filters(self, mint: str, pool: dict, pair_payload: dict) -> tuple[bool, str]:
        f = self.settings.filters

        # 1) quote symbol
        quote_symbol = ((pool.get("quoteToken") or {}).get("symbol") or "").upper()
        if f.allowed_quote_symbols:
            allowed = [s.upper() for s in f.allowed_quote_symbols]
            if quote_symbol and quote_symbol not in allowed:
                return False, f"quote_symbol_not_allowed:{quote_symbol}"

        # 2) symbol text rules
        base_symbol = ((pool.get("baseToken") or {}).get("symbol") or "")
        sym_l = base_symbol.lower()
        if f.exclude_symbols_exact and sym_l in [s.lower() for s in f.exclude_symbols_exact]:
            return False, f"symbol_excluded:{base_symbol}"
        if f.include_symbol_regex:
            import re as _re
            if not _re.search(f.include_symbol_regex, base_symbol or "", flags=_re.I):
                return False, f"symbol_regex_no_match:{base_symbol}"

        # 3) numeric thresholds
        liq = _safe_float(((pair_payload.get("liquidity") or {}).get("usd")))
        vol5 = _safe_float(((pair_payload.get("volume") or {}).get("m5")))
        fdv = _safe_float(pair_payload.get("fdv"))

        if liq is not None and liq < f.min_liquidity_usd:
            return False, f"liquidity_usd<{f.min_liquidity_usd} (got {liq})"
        if fdv is not None and fdv < f.min_fdv_usd:
            return False, f"fdv<{f.min_fdv_usd} (got {fdv})"
        if vol5 is not None and vol5 < f.min_volume_5m_usd:
            return False, f"volume_5m_usd<{f.min_volume_5m_usd} (got {vol5})"

        # 4) pair age
        pair_created_at_ms = pool.get("pairCreatedAt")
        if f.min_pair_age_minutes and pair_created_at_ms:
            pair_dt = datetime.fromtimestamp(pair_created_at_ms/1000.0, tz=timezone.utc)
            age_min = (datetime.now(tz=timezone.utc) - pair_dt).total_seconds()/60.0
            if age_min < f.min_pair_age_minutes:
                return False, f"pair_age<{f.min_pair_age_minutes}m (got {age_min:.1f}m)"

        return True, "ok"

    async def _external_fake_volume_check(self, mint: str, pair_addr: str) -> bool | None:
        cfg = self.settings.external_checks.pocket_universe
        if not cfg.enabled:
            return None
        import httpx
        params = {"chain": self.settings.app.chain, "mint": mint, "pair": pair_addr}
        headers = {}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        try:
            async with httpx.AsyncClient(timeout=cfg.timeout_seconds) as client:
                r = await client.get(cfg.base_url, params=params, headers=headers)
                r.raise_for_status()
                data = r.json()
                fv = data.get("fakeVolume")
                return bool(fv) if fv is not None else None
        except Exception as e:
            log.debug("External fake-volume check error: %s", e)
            return None

    def _is_fake_volume_heuristic(self, pair_payload: dict) -> bool:
        fcfg = self.settings.fake_volume
        if not fcfg.enabled:
            return False

        vol5 = ((pair_payload.get("volume") or {}).get("m5")) or 0
        txns5 = ((pair_payload.get("txns") or {}).get("m5") or {})
        buys = txns5.get("buys") or 0
        sells = txns5.get("sells") or 0
        total_tx = (buys or 0) + (sells or 0)
        abs_ret_5m = abs((pair_payload.get("priceChange") or {}).get("m5") or 0)

        if total_tx < fcfg.min_txns_5m:
            return False

        denom = abs_ret_5m if abs_ret_5m > 1e-4 else 1e-4
        ratio = float(vol5 or 0) / denom
        return ratio >= fcfg.max_vol_over_abs_return_ratio_5m

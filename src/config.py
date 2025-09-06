from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional
import yaml
import os


# -----------------------------
# БАЗОВЫЕ КОНФИГ-СТРУКТУРЫ
# -----------------------------

@dataclass
class AppCfg:
    chain: str = "solana"
    pump_ws_reconnect_delay: int = 5
    dexscreener_poll_interval: int = 30
    cex_poll_interval: int = 300
    analyzer_interval: int = 30
    in_memory_hours: int = 6
    max_watchlist: int = 3000

    # Новые тонкие настройки ожиданий/повторов
    new_token_initial_delay: float = 3.0
    dex_summary_retries: int = 8
    dex_summary_retry_delay: float = 2.5


@dataclass
class DataCfg:
    db_url: str = "sqlite:///./data.db"
    echo_sql: bool = False


@dataclass
class FiltersCfg:
    allowed_quote_symbols: List[str] = field(default_factory=lambda: ["SOL", "USDC"])
    min_liquidity_usd: float = 2000.0
    min_fdv_usd: float = 0.0
    min_volume_5m_usd: float = 500.0
    min_pair_age_minutes: int = 0
    exclude_symbols_exact: List[str] = field(default_factory=lambda: ["scam", "test", "fake"])
    include_symbol_regex: str = ""


@dataclass
class BlacklistsCfg:
    coins: List[str] = field(default_factory=lambda: ["11111111111111111111111111111111"])
    developers: List[str] = field(default_factory=lambda: ["CreatorWalletExample111111111111111111111111111"])


@dataclass
class FakeVolumeCfg:
    enabled: bool = True
    max_vol_over_abs_return_ratio_5m: float = 1_000_000
    min_txns_5m: int = 50
    allow_suspicious: bool = False


@dataclass
class PocketUniverseCfg:
    enabled: bool = False
    base_url: str = "https://your-proxy.example.com/pocket-universe/fake-volume"
    api_key: str = ""
    timeout_seconds: int = 8


@dataclass
class ExternalChecksCfg:
    pocket_universe: PocketUniverseCfg = field(default_factory=PocketUniverseCfg)


@dataclass
class PumpRuleCfg:
    min_price_change_5m: float = 1.0
    min_volume_5m_usd: float = 5000.0


@dataclass
class RugRuleCfg:
    max_price_change_5m: float = -0.8
    max_liquidity_usd: float = 1000.0
    buys_zero_minutes: int = 10


@dataclass
class Tier1RuleCfg:
    top_n_by_5m_volume: int = 20
    min_volume_5m_usd: float = 10000.0


@dataclass
class CexRuleCfg:
    match_by_symbol: bool = True
    symbols_case_sensitive: bool = False


@dataclass
class RulesCfg:
    pump: PumpRuleCfg = field(default_factory=PumpRuleCfg)
    rug: RugRuleCfg = field(default_factory=RugRuleCfg)
    tier1: Tier1RuleCfg = field(default_factory=Tier1RuleCfg)
    cex: CexRuleCfg = field(default_factory=CexRuleCfg)


@dataclass
class CexSourceCfg:
    enabled: bool = True
    url: str = ""
    keywords: List[str] = field(default_factory=list)


@dataclass
class CexSourcesCfg:
    binance: CexSourceCfg = field(default_factory=lambda: CexSourceCfg(
        enabled=False,
        url="https://www.binance.com/en/support/announcement/list/48",
        keywords=["Will List", "lists", "Listing", "New Listing"],
    ))
    okx: CexSourceCfg = field(default_factory=lambda: CexSourceCfg(
        enabled=True,
        url="https://www.okx.com/en-us/help/section/announcements-new-listings",
        keywords=["list", "listing"],
    ))
    mexc: CexSourceCfg = field(default_factory=lambda: CexSourceCfg(
        enabled=True,
        url="https://www.mexc.com/newlisting",
        keywords=["lists", "Listing"],
    ))


@dataclass
class RugcheckCfg:
    enabled: bool = True
    require_good: bool = True
    blacklist_on_bundled: bool = True
    base_url: str = "https://api.rugcheck.xyz/v1"
    jwt_token: str = ""
    timeout_seconds: int = 10
    # Новое: повторная перепроверка
    recheck_after_seconds: int = 60


@dataclass
class TelegramCfg:
    bot_token: str = ""
    chat_id: str = ""


@dataclass
class BonkBotCfg:
    enabled: bool = False
    api_id: int = 0
    api_hash: str = ""
    session_file: str = "./bonk.session"
    bot_username: str = "bonkbot"
    default_buy_sol: float = 0.05
    slippage_percent: float = 10.0
    dry_run: bool = True


@dataclass
class TradeOnEventsCfg:
    buy: List[str] = field(default_factory=lambda: ["tier1"])
    sell: List[str] = field(default_factory=lambda: ["rug"])


@dataclass
class TradeCfg:
    enabled: bool = False
    on_events: TradeOnEventsCfg = field(default_factory=TradeOnEventsCfg)
    buy_amount_sol: float = 0.05
    sell_percent: float = 100.0
    slippage_percent: float = 10.0


@dataclass
class AlertsCfg:
    pump: bool = True
    rug: bool = True
    tier1: bool = True


@dataclass
class NotificationsCfg:
    rejections: bool = True
    watchlist_accepts: bool = True
    alerts: AlertsCfg = field(default_factory=AlertsCfg)


@dataclass
class Settings:
    app: AppCfg = field(default_factory=AppCfg)
    data: DataCfg = field(default_factory=DataCfg)
    filters: FiltersCfg = field(default_factory=FiltersCfg)
    blacklists: BlacklistsCfg = field(default_factory=BlacklistsCfg)
    fake_volume: FakeVolumeCfg = field(default_factory=FakeVolumeCfg)
    external_checks: ExternalChecksCfg = field(default_factory=ExternalChecksCfg)
    rules: RulesCfg = field(default_factory=RulesCfg)
    cex_sources: CexSourcesCfg = field(default_factory=CexSourcesCfg)
    rugcheck: RugcheckCfg = field(default_factory=RugcheckCfg)
    telegram: TelegramCfg = field(default_factory=TelegramCfg)
    bonkbot: BonkBotCfg = field(default_factory=BonkBotCfg)
    trade: TradeCfg = field(default_factory=TradeCfg)
    notifications: NotificationsCfg = field(default_factory=NotificationsCfg)

    # -----------------------------
    # LOADER
    # -----------------------------
    @staticmethod
    def from_yaml(path: str) -> "Settings":
        """
        Загружает YAML и наполняет dataclass'ы.
        Не падает, если в YAML появились неизвестные ключи — они игнорируются.
        """
        if not os.path.exists(path):
            raise FileNotFoundError(f"Config file not found: {path}")

        with open(path, "r", encoding="utf-8") as f:
            raw: Dict[str, Any] = yaml.safe_load(f) or {}

        def subcfg(cls, node_key: str, defaults: Any) -> Any:
            node = raw.get(node_key) or {}
            if not isinstance(node, dict):
                node = {}
            # отфильтровать только известные поля dataclass'а
            allowed = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore
            data = {k: v for k, v in node.items() if k in allowed}
            return cls(**{**asdict(defaults), **data}) if isinstance(defaults, cls) else cls(**data)

        settings = Settings()

        settings.app = subcfg(AppCfg, "app", settings.app)
        settings.data = subcfg(DataCfg, "data", settings.data)
        settings.filters = subcfg(FiltersCfg, "filters", settings.filters)
        settings.blacklists = subcfg(BlacklistsCfg, "blacklists", settings.blacklists)
        settings.fake_volume = subcfg(FakeVolumeCfg, "fake_volume", settings.fake_volume)

        # external_checks.pocket_universe
        ext = raw.get("external_checks") or {}
        if not isinstance(ext, dict):
            ext = {}
        pocket_node = (ext.get("pocket_universe") or {})
        if not isinstance(pocket_node, dict):
            pocket_node = {}
        settings.external_checks = ExternalChecksCfg(
            pocket_universe=PocketUniverseCfg(
                **{**asdict(settings.external_checks.pocket_universe),
                   **{k: v for k, v in pocket_node.items()
                      if k in PocketUniverseCfg.__dataclass_fields__}}
            )
        )

        # rules.*
        rules_node = raw.get("rules") or {}
        if not isinstance(rules_node, dict):
            rules_node = {}
        settings.rules = RulesCfg(
            pump=PumpRuleCfg(**{**asdict(settings.rules.pump),
                                **{k: v for k, v in (rules_node.get("pump") or {}).items()
                                   if k in PumpRuleCfg.__dataclass_fields__}}),
            rug=RugRuleCfg(**{**asdict(settings.rules.rug),
                               **{k: v for k, v in (rules_node.get("rug") or {}).items()
                                  if k in RugRuleCfg.__dataclass_fields__}}),
            tier1=Tier1RuleCfg(**{**asdict(settings.rules.tier1),
                                  **{k: v for k, v in (rules_node.get("tier1") or {}).items()
                                     if k in Tier1RuleCfg.__dataclass_fields__}}),
            cex=CexRuleCfg(**{**asdict(settings.rules.cex),
                               **{k: v for k, v in (rules_node.get("cex") or {}).items()
                                  if k in CexRuleCfg.__dataclass_fields__}}),
        )

        # cex_sources.*
        csrc = raw.get("cex_sources") or {}
        if not isinstance(csrc, dict):
            csrc = {}
        def build_cex(name: str, default: CexSourceCfg) -> CexSourceCfg:
            node = csrc.get(name) or {}
            if not isinstance(node, dict):
                node = {}
            allowed = CexSourceCfg.__dataclass_fields__.keys()
            data = {k: v for k, v in node.items() if k in allowed}
            return CexSourceCfg(**{**asdict(default), **data})
        settings.cex_sources = CexSourcesCfg(
            binance=build_cex("binance", settings.cex_sources.binance),
            okx=build_cex("okx", settings.cex_sources.okx),
            mexc=build_cex("mexc", settings.cex_sources.mexc),
        )

        settings.rugcheck = subcfg(RugcheckCfg, "rugcheck", settings.rugcheck)
        settings.telegram = subcfg(TelegramCfg, "telegram", settings.telegram)
        settings.bonkbot = subcfg(BonkBotCfg, "bonkbot", settings.bonkbot)
        settings.trade = subcfg(TradeCfg, "trade", settings.trade)

        # notifications.*
        notif_node = raw.get("notifications") or {}
        if not isinstance(notif_node, dict):
            notif_node = {}
        alerts_node = (notif_node.get("alerts") or {})
        if not isinstance(alerts_node, dict):
            alerts_node = {}
        settings.notifications = NotificationsCfg(
            rejections=bool(notif_node.get("rejections", settings.notifications.rejections)),
            watchlist_accepts=bool(notif_node.get("watchlist_accepts", settings.notifications.watchlist_accepts)),
            alerts=AlertsCfg(
                pump=bool(alerts_node.get("pump", settings.notifications.alerts.pump)),
                rug=bool(alerts_node.get("rug", settings.notifications.alerts.rug)),
                tier1=bool(alerts_node.get("tier1", settings.notifications.alerts.tier1)),
            ),
        )

        return settings

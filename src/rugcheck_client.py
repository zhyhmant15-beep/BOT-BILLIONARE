from __future__ import annotations
import logging
from typing import Any, Optional
import httpx

log = logging.getLogger("rugcheck")

class RugcheckClient:
    """
    Обёртка над RugCheck API (v1), терпимо относится к разным вариантам схемы ответа.
    Основные методы:
      - get_report(mint) -> dict
      - is_good(report) -> Optional[bool]    # True/False; None если совсем непонятно
      - verdict_label(report) -> Optional[str]
      - is_bundled(report) -> bool
    """

    def __init__(self, base_url: str, jwt_token: str = "", timeout_seconds: int = 12) -> None:
        self.base_url = base_url.rstrip("/")
        self.jwt = jwt_token or ""
        self.timeout = timeout_seconds

    async def get_report(self, mint: str) -> dict:
        url = f"{self.base_url}/tokens/{mint}/report"
        headers = {}
        if self.jwt:
            headers["Authorization"] = f"Bearer {self.jwt}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout, headers=headers) as client:
                r = await client.get(url)
                r.raise_for_status()
                data = r.json()
                return data if isinstance(data, dict) else {}
        except httpx.HTTPError as e:
            log.warning("RugCheck HTTP error for %s: %s", mint, e)
            return {}
        except Exception as e:
            log.warning("RugCheck error for %s: %s", mint, e)
            return {}

    # ----------------- Разбор статуса -----------------

    @staticmethod
    def verdict_label(report: dict) -> Optional[str]:
        """
        Пытается вытащить «человеческий» вердикт:
          - report['verdict']['label'] -> 'GOOD'/'BAD'/'WARNING'/...
          - report['status'] -> 'good'/'bad'/...
          - report['summary']['risk']['label']
        """
        if not report:
            return None

        v = report.get("verdict")
        if isinstance(v, dict):
            label = v.get("label") or v.get("status") or v.get("verdict")
            if isinstance(label, str) and label.strip():
                return label.strip().upper()

        st = report.get("status")
        if isinstance(st, str) and st.strip():
            return st.strip().upper()

        summary = report.get("summary") or {}
        risk = summary.get("risk")
        if isinstance(risk, dict):
            label = risk.get("label") or risk.get("status")
            if isinstance(label, str) and label.strip():
                return label.strip().upper()

        return None

    @staticmethod
    def is_good(report: dict) -> Optional[bool]:
        """
        Возвращает:
          - True  → явно GOOD/SAFE/OK или эвристически низкие риски;
          - False → BAD/DANGER/SCAM/WARNING/… или 'rugged': true, или крит./высокие риски;
          - None  → непонятно.
        """
        if not report:
            return None

        # 0) Явно "rugged"
        rugged = report.get("rugged")
        if isinstance(rugged, bool):
            return not rugged  # rugged True → NOT GOOD

        # 1) Прямой лейбл/статус
        label = RugcheckClient.verdict_label(report)
        if label:
            if label in {"GOOD", "OK", "SAFE"}:
                return True
            if label in {"BAD", "DANGER", "RISKY", "SCAM", "SUSPICIOUS", "WARNING"}:
                return False

        # 2) Флаги вроде isGood/good/safe
        for key in ("isGood", "good", "safe"):
            v = report.get(key)
            if isinstance(v, bool):
                return v

        # 3) Эвристика по списку рисков
        risks = report.get("risks")
        if isinstance(risks, list):
            NEG = {"critical", "high", "danger", "scam", "suspicious", "warning"}
            POS = {"low", "info", "informational"}
            any_neg = False
            any_pos = False
            for r in risks:
                lvl = (r or {}).get("level")
                if isinstance(lvl, str):
                    lv = lvl.lower().strip()
                    if lv in NEG:
                        any_neg = True
                    elif lv in POS:
                        any_pos = True
            if any_neg:
                return False
            if any_pos and not any_neg:
                # есть только низкие/информационные – считаем OK
                return True

        # 4) Нормализованный скор: чем ниже – тем хуже.
        # (Порог условный. Если поле отсутствует – пропускаем.)
        sn = report.get("score_normalised")
        try:
            if sn is not None:
                sn = float(sn)
                if sn >= 70:
                    return True
                if sn <= 30:
                    return False
        except Exception:
            pass

        return None

    @staticmethod
    def is_bundled(report: dict) -> bool:
        """
        Пытается определить «bundled supply»:
          - report['bundled'] / report['isBundledSupply'] / 'is_bundled'
          - report['supply']['isBundled'|'bundled']
          - report['token']['isBundled'|'bundled']
          - report['ownership']['isBundled']
          - report['flags']['bundled']
        """
        if not report:
            return False

        for k in ("bundled", "isBundledSupply", "is_bundled"):
            v = report.get(k)
            if isinstance(v, bool):
                return v

        supply = report.get("supply")
        if isinstance(supply, dict):
            v = supply.get("isBundled") or supply.get("bundled")
            if isinstance(v, bool):
                return v

        token = report.get("token")
        if isinstance(token, dict):
            v = token.get("isBundled") or token.get("bundled")
            if isinstance(v, bool):
                return v

        own = report.get("ownership")
        if isinstance(own, dict):
            v = own.get("isBundled")
            if isinstance(v, bool):
                return v

        flags = report.get("flags")
        if isinstance(flags, dict):
            v = flags.get("bundled")
            if isinstance(v, bool):
                return v

        return False

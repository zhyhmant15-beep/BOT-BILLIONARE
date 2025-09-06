\
from __future__ import annotations
import re

MINT_RE = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}(?:pump)?")

def find_mints(text: str):
    return MINT_RE.findall(text or "")

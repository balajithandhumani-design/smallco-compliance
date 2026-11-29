"""GSTIN validation and state code lookup."""

from __future__ import annotations

import re

from ..data import load_data

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# 2 digits state code, 10 chars PAN, entity number, 'Z' (default), check character.
_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z][A-Z0-9][0-9A-Z]$")


def checksum_char(first14: str) -> str:
    """The 15th (check) character of a GSTIN, computed from the first 14 (mod-36 Luhn variant)."""
    total = 0
    for i, ch in enumerate(first14):
        product = _CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def gstin_errors(gstin: str) -> list[str]:
    """Problems with a GSTIN, or an empty list if it is well formed."""
    g = (gstin or "").strip().upper()
    if len(g) != 15:
        return [f"GSTIN {gstin!r} must be 15 characters"]
    if not _PATTERN.match(g):
        return [f"GSTIN {g} does not match the GSTIN format (2-digit state, PAN, entity no., Z, check)"]
    errors = []
    if g[:2] not in state_codes():
        errors.append(f"GSTIN {g} has unknown state code {g[:2]}")
    if checksum_char(g[:14]) != g[14]:
        errors.append(f"GSTIN {g} has a wrong check character (typo?)")
    return errors


def is_valid_gstin(gstin: str) -> bool:
    return not gstin_errors(gstin)


def state_codes() -> dict[str, str]:
    return load_data("gst_codes")["state_codes"]


def state_code(value: str) -> str | None:
    """Accept '33', '3', 'Tamil Nadu' or 'tamil nadu' and return the 2-digit code."""
    v = (value or "").strip()
    if not v:
        return None
    codes = state_codes()
    if v.isdigit():
        v = v.zfill(2)
        return v if v in codes else None
    # Accept the "33-Tamil Nadu" form the portal uses in its own templates.
    m = re.match(r"^(\d{1,2})\s*-\s*.+$", v)
    if m:
        return state_code(m.group(1))
    wanted = v.lower()
    for code, name in codes.items():
        if name.lower() == wanted:
            return code
    return None

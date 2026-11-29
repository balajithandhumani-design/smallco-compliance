"""Turn an onboarding-form submission (JSON) into profile.toml and records.toml.

The web form (web/onboarding/) sends a JSON document shaped like::

    {
      "schema": "smallco-onboarding/1",
      "ref": "SC-7K2Q-9F",
      "submitted_at": "2026-11-29T10:15:00Z",
      "profile": { ...CompanyProfile fields... },
      "records": { cin, pan, directors: [...], auditor: {...}, contacts: {...}, ... }
    }

``profile`` becomes profile.toml (what the calendar needs); ``records`` becomes records.toml
(identifiers and people; keep it private). Unknown profile keys are moved to records so that a
newer form never breaks an older engine.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from .profile import CompanyProfile

SCHEMA = "smallco-onboarding/1"
DATE_KEYS = {"incorporation_date", "registration_date", "appointed_on", "dsc_valid_until", "tracking_since"}
DATE_TABLES = {"agm_dates"}

_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z][A-Z0-9][0-9A-Z]$")
_CIN = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}$")
_LLPIN = re.compile(r"^[A-Z]{3}-\d{4}$")
_DIN = re.compile(r"^\d{8}$")
_PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")


class IntakeError(ValueError):
    pass


@dataclasses.dataclass
class Intake:
    ref: str
    profile: dict[str, Any]
    records: dict[str, Any]
    problems: list[str]

    @property
    def company(self) -> CompanyProfile:
        return CompanyProfile.from_dict(self.profile)

    def slug(self) -> str:
        s = re.sub(r"[^a-z0-9]+", "-", self.profile.get("name", "client").lower()).strip("-")
        return (s[:40].strip("-") or "client")

    def profile_toml(self) -> str:
        header = f"Company profile from onboarding form submission {self.ref}.\nCheck it, then run: smallco-compliance upcoming profile.toml"
        return dumps(self.profile, header)

    def records_toml(self) -> str:
        header = (
            f"Company records from onboarding form submission {self.ref}.\n"
            "Keep this file private: it holds PANs, DINs and contact details."
        )
        return dumps(self.records, header)


# ---- parsing --------------------------------------------------------------

def load_submission(source: str | Path | dict) -> Intake:
    """Read a submission from a path, a JSON string or a dict, and validate it."""
    if isinstance(source, dict):
        raw = source
    else:
        text = Path(source).read_text(encoding="utf-8") if _looks_like_path(source) else str(source)
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            raise IntakeError(f"not valid JSON: {e}") from None
    if not isinstance(raw, dict) or "profile" not in raw:
        raise IntakeError("this does not look like an onboarding submission (no 'profile' key)")
    if raw.get("schema", SCHEMA) != SCHEMA:
        raise IntakeError(f"unsupported submission schema {raw.get('schema')!r}; expected {SCHEMA}")

    profile = dict(raw["profile"])
    records = dict(raw.get("records") or {})

    # Keep only keys this version of CompanyProfile understands; park the rest in records.
    known = {f.name for f in dataclasses.fields(CompanyProfile)}
    extra = {k: profile.pop(k) for k in list(profile) if k not in known}
    if extra:
        records.setdefault("intake_extra", {}).update(extra)

    # Reminder contacts go into the profile when the engine supports [reminders] (v0.2+).
    contacts = records.get("contacts") or {}
    if "reminders" in known and "reminders" not in profile:
        rem = {}
        if contacts.get("email"):
            rem["email_to"] = [contacts["email"]]
        if contacts.get("whatsapp"):
            rem["whatsapp_to"] = [contacts["whatsapp"]]
        if rem:
            profile["reminders"] = rem

    profile = _drop_empty(profile)
    records = _drop_empty(records)
    try:
        CompanyProfile.from_dict(_with_dates(profile))
    except (TypeError, ValueError, KeyError) as e:
        raise IntakeError(f"profile is not valid: {e}") from None

    return Intake(str(raw.get("ref", "")), profile, records, _check_ids(profile, records))


def _looks_like_path(s: str | Path) -> bool:
    return isinstance(s, Path) or not str(s).lstrip().startswith("{")


def _drop_empty(d: Any) -> Any:
    if isinstance(d, dict):
        out = {k: _drop_empty(v) for k, v in d.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    if isinstance(d, list):
        return [_drop_empty(v) for v in d]
    return d


def _with_dates(d: Any, parent: str = "") -> Any:
    if isinstance(d, dict):
        return {
            k: (date.fromisoformat(v) if isinstance(v, str) and (k in DATE_KEYS or parent in DATE_TABLES) else _with_dates(v, k))
            for k, v in d.items()
        }
    if isinstance(d, list):
        return [_with_dates(v, parent) for v in d]
    return d


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = _GST_CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _GST_CHARS[(36 - total % 36) % 36]


def _check_ids(profile: dict, records: dict) -> list[str]:
    """Re-check identifiers server-side (the browser checks them too, but can be bypassed)."""
    out: list[str] = []
    gstin = (profile.get("gst") or {}).get("gstin")
    if gstin:
        g = gstin.upper()
        if not _GSTIN.match(g) or gstin_check_char(g[:14]) != g[14]:
            out.append(f"GSTIN {gstin} is not valid")
    cin = records.get("cin")
    if cin and not _CIN.match(cin.upper()):
        out.append(f"CIN {cin} is not valid")
    llpin = records.get("llpin")
    if llpin and not _LLPIN.match(llpin.upper()):
        out.append(f"LLPIN {llpin} is not valid")
    if records.get("pan") and not _PAN.match(records["pan"].upper()):
        out.append(f"PAN {records['pan']} is not valid")
    for group in ("directors", "designated_partners"):
        for person in records.get(group) or []:
            key = "dpin" if group == "designated_partners" else "din"
            if person.get(key) and not _DIN.match(str(person[key])):
                out.append(f"{person.get('name', '?')}: {key.upper()} {person[key]} is not 8 digits")
    return out


# ---- TOML writing (stdlib has a reader only) -------------------------------

def _key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", k) else json.dumps(k)


def _value(v: Any, is_date: bool = False) -> str:
    if is_date and isinstance(v, str):
        date.fromisoformat(v)  # raises on bad input
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, list):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_value(x, k in DATE_KEYS)}" for k, x in v.items()) + " }"
    return json.dumps(str(v), ensure_ascii=False)


def dumps(obj: dict[str, Any], header: str = "") -> str:
    """Write a dict as TOML: scalars, then [tables], then [[arrays of tables]]."""
    lines = [f"# {line}" for line in header.splitlines()]
    is_table = lambda v: isinstance(v, dict)  # noqa: E731
    is_aot = lambda v: isinstance(v, list) and v and all(isinstance(x, dict) for x in v)  # noqa: E731
    for k, v in obj.items():
        if not is_table(v) and not is_aot(v):
            lines.append(f"{_key(k)} = {_value(v, k in DATE_KEYS)}")
    for k, v in obj.items():
        if is_table(v) and v:
            lines += ["", f"[{_key(k)}]"]
            lines += [f"{_key(ik)} = {_value(iv, ik in DATE_KEYS or k in DATE_TABLES)}" for ik, iv in v.items()]
    for k, v in obj.items():
        if is_aot(v):
            for item in v:
                lines += ["", f"[[{_key(k)}]]"]
                lines += [f"{_key(ik)} = {_value(iv, ik in DATE_KEYS)}" for ik, iv in item.items()]
    return "\n".join(lines).lstrip("\n") + "\n"

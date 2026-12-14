"""Gettext-style localisation. The English source text is the key; data/locales/<lang>.json maps it to a translation.

English needs no catalogue. A plural entry is a list [one, few, many] in Polish (CLDR categories) and the key
is the singular source text."""
from __future__ import annotations

import json
import locale
import os
from importlib.resources import files

SUPPORTED = ("en", "pl")
_lang: str | None = None
_cache: dict[str, dict] = {}


def reset() -> None:
    """Forget the resolved language (tests and the demo switch settings at runtime)."""
    global _lang
    _lang = None


def _detect() -> str:
    code = (locale.getlocale()[0] or os.environ.get("LC_ALL") or os.environ.get("LANG") or "en").lower()
    return code[:2]


def lang() -> str:
    global _lang
    if _lang is None:
        code = os.environ.get("AITRACK_LANG")
        if not code:
            try:
                from . import config
                code = config.load().get("language", "en")
            except Exception:  # a broken config must not take the messages down with it
                code = "en"
        code = _detect() if code == "auto" else code
        _lang = code if code in SUPPORTED else "en"
    return _lang


def catalog(code: str | None = None) -> dict:
    code = code or lang()
    if code == "en":
        return {}
    if code not in _cache:
        path = files("aitrack") / "data" / "locales" / f"{code}.json"
        _cache[code] = json.loads(path.read_text(encoding="utf-8"))
    return _cache[code]


def tr(text: str, **kw) -> str:
    out = catalog().get(text, text)
    if isinstance(out, list):  # a plural entry used without a count: take the first form
        out = out[0]
    return out.format(**kw) if kw else out


def plural_index(n: int, code: str | None = None) -> int:
    if (code or lang()) == "pl":
        if n == 1:
            return 0
        return 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2
    return 0 if n == 1 else 1


def trn(singular: str, plural: str, n: int, **kw) -> str:
    entry = catalog().get(singular)
    if isinstance(entry, list):
        text = entry[min(plural_index(n), len(entry) - 1)]
    elif isinstance(entry, str):
        text = entry
    else:
        text = singular if n == 1 else plural
    return text.format(n=n, **kw)


def locale_tag() -> str:
    return {"pl": "pl-PL"}.get(lang(), "en-US")


def number(value: float, decimals: int = 2) -> str:
    """Locale-aware grouped number: '5 813,50' in Polish, '5,813.50' in English."""
    text = f"{value:,.{decimals}f}"
    if lang() == "pl":
        return text.replace(",", " ").replace(".", ",")
    return text

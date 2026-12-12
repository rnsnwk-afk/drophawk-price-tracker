"""Dict-based i18n. Every user-facing string lives here, none inline in handlers.

Adding a language later = one more dict. Retrofitting i18n onto a bot that
inlined its strings is a weekend you do not get back.
"""
from __future__ import annotations

import logging

from .ru import RU
from .en import EN

logger = logging.getLogger(__name__)

LOCALES: dict[str, dict[str, str]] = {"ru": RU, "en": EN}
DEFAULT_LANG = "en"

# Telegram language_code values that should land on the Russian dict.
RU_CODES = {"ru", "uk", "be", "kk", "ky", "uz", "tg", "hy", "az", "mo"}


def normalize_lang(language_code: str | None) -> str:
    if not language_code:
        return DEFAULT_LANG
    base = language_code.split("-")[0].lower()
    if base in RU_CODES:
        return "ru"
    return "en"


def t(lang: str, key: str, **kwargs) -> str:
    table = LOCALES.get(lang) or LOCALES[DEFAULT_LANG]
    template = table.get(key)
    if template is None:
        template = LOCALES[DEFAULT_LANG].get(key)
    if template is None:
        logger.error("Missing i18n key: %s", key)
        return key
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError) as e:
        logger.error("i18n format error for %s: %s", key, e)
        return template


def missing_keys() -> dict[str, list[str]]:
    """Startup sanity check - reports keys present in one locale but not another."""
    all_keys = set()
    for table in LOCALES.values():
        all_keys |= set(table)
    return {
        lang: sorted(all_keys - set(table))
        for lang, table in LOCALES.items()
        if all_keys - set(table)
    }

"""Redakcja sekretów i domen bankowych (stdlib only).

Stosowany do każdego text/title/url przed zapisem zdarzenia.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

# Domeny bankowe — URL skracany do hostname; lista do edycji przez Olafa.
BANK_DOMAINS = {
    "mbank.pl", "ipko.pl", "pkobp.pl", "ing.pl", "santander.pl",
    "pekao24.pl", "bankmillennium.pl", "aliorbank.pl", "revolut.com",
    "paypal.com",
}

IGNORED_APPS = {
    "keepassxc", "1password", "bitwarden", "lastpass", "dashlane",
    "enpass", "keychain access", "dostęp do pęku kluczy",
}

IGNORED_WINDOW_PATTERNS = [
    re.compile(r"keepassxc", re.I),
    re.compile(r"1password", re.I),
    re.compile(r"bitwarden", re.I),
    re.compile(r"incognito", re.I),
    re.compile(r"private browsing", re.I),
    re.compile(r"karta prywatna", re.I),
    re.compile(r"okno prywatne", re.I),
]

_SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[REDACTED]"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "[REDACTED]"),
    (re.compile(r"xox[bpa]-[\w-]+"), "[REDACTED]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED]"),
    (re.compile(r"Bearer\s+[\w.\-]{16,}"), "Bearer [REDACTED]"),
    (re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
        r"(?:-----END [A-Z ]*PRIVATE KEY-----|$)"
    ), "[REDACTED KEY]"),
    # query-param token/key/secret/password/pwd=<wartość>
    (re.compile(r"([?&;](?:token|key|secret|password|pwd)=)[^&\s]+", re.I),
     r"\1[REDACTED]"),
    # JWT pattern
    (re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "[REDACTED JWT]"),
    # Password / secret in plaintext
    (re.compile(r"(password|passwd|pwd|secret|hasło)[\s:=]+(?!\[REDACTED)([^\s,;\"'<>]{4,})", re.I), r"\1: [REDACTED]"),
    # Cognitum API keys (cog_ prefix, hex only)
    (re.compile(r"cog_[0-9a-f]{20,}"), "[REDACTED]"),
    # OmniRoute API keys
    (re.compile(r"omni_[A-Za-z0-9_-]{20,}"), "[REDACTED]"),
]


def redact_text(s: str | None) -> str | None:
    if s is None:
        return None
    for pat, repl in _SECRET_PATTERNS:
        s = pat.sub(repl, s)
    return s


def _is_bank_host(host: str) -> bool:
    host = (host or "").lower().removeprefix("www.")
    return any(host == d or host.endswith("." + d) for d in BANK_DOMAINS)


def redact_url(url: str | None) -> str | None:
    """Sekrety w query → [REDACTED]; domena bankowa → sam hostname."""
    if url is None:
        return None
    url = redact_text(url)
    if url is None:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = parts.netloc.split("@")[-1].split(":")[0]
    if _is_bank_host(host):
        return host.lower().removeprefix("www.")
    return url

def should_ignore_window(title: str | None, app: str | None = None) -> bool:
    """Zwraca True jeśli okno lub aplikacja powinny być pominięte (hasła, incognito)."""
    if app:
        app_clean = app.lower().strip()
        if any(ignored in app_clean for ignored in IGNORED_APPS):
            return True
    if title:
        for pat in IGNORED_WINDOW_PATTERNS:
            if pat.search(title):
                return True
    return False


def is_incognito_url(url: str | None) -> bool:
    """Zwraca True jeśli URL wskazuje na tryb incognito lub rozszerzenie."""
    if not url:
        return False
    u = url.lower()
    if u.startswith(("chrome-extension://", "brave://", "chrome://", "about:blank")):
        return True
    if "incognito" in u or "private-window" in u:
        return True
    return False

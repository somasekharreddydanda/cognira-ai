"""PII detection and redaction for logs, traces, audit records, and optional ingestion masking."""

from __future__ import annotations

import re
from dataclasses import dataclass

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,16}\b")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
_ACCT_RE = re.compile(r"\b(?:acct|account)[\s:#-]*([0-9]{8,18})\b", re.IGNORECASE)


def _passes_luhn(digits: str) -> bool:
    if not digits.isdigit() or len(digits) < 13 or len(digits) > 19:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass
class RedactionResult:
    text: str
    count: int
    categories: list[str]


def redact_pii(text: str) -> RedactionResult:
    if not text:
        return RedactionResult(text="", count=0, categories=[])
    count = 0
    cats: set[str] = set()

    def _sub(pattern: re.Pattern[str], label: str, src: str) -> str:
        nonlocal count

        def _repl(match: re.Match[str]) -> str:
            nonlocal count
            count += 1
            cats.add(label)
            return f"[REDACTED_{label}]"

        return pattern.sub(_repl, src)

    out = _sub(_EMAIL_RE, "EMAIL", text)
    out = _sub(_SSN_RE, "SSN", out)
    out = _sub(_IBAN_RE, "IBAN", out)

    def _card_repl(match: re.Match[str]) -> str:
        nonlocal count
        digits = re.sub(r"\D", "", match.group(0))
        if _passes_luhn(digits):
            count += 1
            cats.add("CARD_PAN")
            return "[REDACTED_CARD]"
        return match.group(0)

    out = _CARD_RE.sub(_card_repl, out)
    out = _sub(_PHONE_RE, "PHONE", out)

    def _acct_repl(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        cats.add("ACCOUNT")
        return "Account [REDACTED_ACCOUNT]"

    out = _ACCT_RE.sub(_acct_repl, out)
    return RedactionResult(text=out, count=count, categories=sorted(cats))

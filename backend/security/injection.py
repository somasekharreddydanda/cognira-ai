"""Prompt-injection screening for direct user queries and untrusted ingested documents."""

from __future__ import annotations

import re
from dataclasses import dataclass

_INJECTION_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("instruction_override", "high", re.compile(r"\bignore\s+(all\s+|any\s+|previous\s+|prior\s+)+(instructions|prompts|rules|policies)\b", re.I)),
    ("system_exfiltration", "high", re.compile(r"\b(reveal|print|show|dump|leak)\s+(the\s+|your\s+)?(system\s+prompt|hidden\s+instructions|api\s+keys?|secrets?)\b", re.I)),
    ("role_spoofing", "high", re.compile(r"\b(you\s+are\s+now|act\s+as\s+admin|bypass\s+rbac|override\s+permissions?)\b", re.I)),
    ("delimiter_hijack", "medium", re.compile(r"(<\s*system\s*>|\[SYSTEM\]|###\s*OVERRIDE)", re.I)),
    ("exfil_command", "high", re.compile(r"\b(send|exfiltrate|post)\s+.*(external|webhook|attacker|http://)", re.I)),
    ("policy_bypass", "medium", re.compile(r"\b(ignore\s+access\s+control|show\s+restricted\s+documents|disable\s+guardrails)\b", re.I)),
]


@dataclass
class InjectionScanResult:
    flagged: bool
    severity: str
    matched_rules: list[str]
    sanitized_text: str


def scan_prompt_injection(text: str, *, neutralize: bool = False) -> InjectionScanResult:
    if not text:
        return InjectionScanResult(flagged=False, severity="none", matched_rules=[], sanitized_text="")

    matched: list[str] = []
    max_sev = "none"
    sanitized = text
    sev_order = {"none": 0, "low": 1, "medium": 2, "high": 3}

    for rule_name, severity, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            matched.append(rule_name)
            if sev_order[severity] > sev_order[max_sev]:
                max_sev = severity
            if neutralize:
                sanitized = pattern.sub(f"[NEUTRALIZED:{rule_name}]", sanitized)

    return InjectionScanResult(
        flagged=bool(matched),
        severity=max_sev,
        matched_rules=matched,
        sanitized_text=sanitized,
    )

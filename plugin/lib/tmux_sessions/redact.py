"""Secret redaction applied to everything displayed. Idempotent."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable

R = "«redacted:{}»"


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def _full(kind):
    return lambda m: R.format(kind)


def _keep1(kind):
    return lambda m: m.group(1) + R.format(kind)


def _url_cred(m):
    return m.group(1) + R.format("url-credential") + m.group(2)


def _env(m):
    return m.group(1) + m.group(2) + R.format("env-secret") + m.group(2)


def _generic(m):
    return m.group(1) + m.group(2) + m.group(3) + R.format("generic") + m.group(3)


_ENT_WORDS = r"(?:key|token|secret|senha|password|credential)"
_ENT = re.compile(r"(?i)(\b" + _ENT_WORDS + r"\b.{0,20}?)([A-Za-z0-9+/=_\-]{32,})")


def _entropy(m):
    tok = m.group(2)
    if tok.startswith("«") or tok.count("/") >= 2 or shannon_entropy(tok) < 4.0:
        return m.group(0)
    return m.group(1) + R.format("high-entropy")


PATTERNS: list[tuple[str, re.Pattern, Callable]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"), _full("private-key")),
    ("anthropic", re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"), _full("anthropic")),
    ("openai", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"), _full("openai")),
    ("github", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"), _full("github")),
    ("aws", re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}"), _full("aws")),
    ("aws", re.compile(r"(?i)(aws_secret_access_key\s*[=:]\s*)(?!«)\S+"), _keep1("aws")),
    ("google", re.compile(r"AIza[0-9A-Za-z_\-]{35}"), _full("google")),
    ("slack", re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"), _full("slack")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), _full("jwt")),
    ("bearer", re.compile(r"(?i)(authorization:\s*bearer\s+)(?!«)\S+"), _keep1("bearer")),
    ("url-credential", re.compile(r"([a-z][a-z0-9+.\-]*://[^/\s:@]+:)[^@\s/«]+(@)"), _url_cred),
    ("conn-string", re.compile(r"(?i)((?:password|pwd)\s*=\s*)[^;'\"\s«]+"), _keep1("conn-string")),
    ("env-secret", re.compile(r"(?i)\b([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PGPASSWORD)[A-Z0-9_]*\\?[\"']?\s*[=:]\s*)(?!\\?[\"']?«)(\\?[\"']?)[^\s\"'«]+\2"), _env),
    ("generic", re.compile(r"(?i)\b(senha|password|passwd|secret|token|api[_-]?key)(\\?[\"']?\s*[:=]\s*)(?!\\?[\"']?«)(\\?[\"']?)[^\s\"',;«]{6,}\3"), _generic),
    ("high-entropy", _ENT, _entropy),
]


def redact(text: str) -> str:
    if not text:
        return text
    for _kind, pat, fn in PATTERNS:
        text = pat.sub(fn, text)
    return text


def count_matches(text: str) -> dict:
    """Count pattern hits per type without modifying text (for verification)."""
    res: dict = {}
    for kind, pat, _fn in PATTERNS:
        n = 0
        for m in pat.finditer(text):
            if kind == "high-entropy" and (m.group(2).startswith("«") or m.group(2).count("/") >= 2 or shannon_entropy(m.group(2)) < 4.0):
                continue
            n += 1
        res[kind] = res.get(kind, 0) + n
    return res

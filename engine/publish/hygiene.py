"""Pure hygiene helpers for release-asset sanitization and pre-publish scanning.

Zero network, zero clock, zero state. Redacts host filesystem paths before
serialization and scans generated release assets (``freshness.json``,
``RELEASE_NOTES.md``) for leaked host paths, personal emails, and secret tokens
before anything is uploaded to a public GitHub Release.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

__all__ = [
    "HygieneFinding",
    "normalize_bundle_path",
    "sanitize_text",
    "sanitize_optional",
    "scan_text",
    "scan_file",
    "scan_files",
]

_REMOTE_PREFIXES = ("http://", "https://", "gitlab:", "codeberg:")

# Trailing characters that terminate a path inside logs, JSON, or prose.
_PATH_CHAR = r"""[^\s'"`)\]>,;]"""

# Ordered from most specific to most general so GitHub runner workspace paths
# receive `<workspace>` instead of `<home>`.
_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # GitHub Actions runner workspace paths (Linux and macOS).
    (
        re.compile(
            rf"(?<![A-Za-z0-9_.\-/])(?:file://)?/(?:home|Users)/runner/work(?:/{_PATH_CHAR}*)?"
        ),
        "<workspace>",
    ),
    # Unix home directories (/home/<user>/..., /Users/<user>/...).
    (
        re.compile(
            rf"(?<![A-Za-z0-9_.\-/])(?:file://)?/(?:home|Users)/[^/\s'\"`)\]>,;]+(?:/{_PATH_CHAR}*)?"
        ),
        "<home>",
    ),
    # Unix / macOS temp directories (/tmp/..., /var/tmp/..., /var/folders/..., /private/var/folders/...).
    (
        re.compile(
            rf"(?<![A-Za-z0-9_.\-/])(?:file://)?(?:/tmp|/var/tmp|/(?:private/)?var/folders)(?:/{_PATH_CHAR}*)+"
        ),
        "<tmp>",
    ),
    # Windows user profile paths (C:\Users\..., C:/Users/..., JSON-escaped C:\\Users\\...).
    (
        re.compile(
            rf"(?<![A-Za-z0-9_.\-])[A-Za-z]:(?:\\+|/)Users(?:\\+|/){_PATH_CHAR}*",
            re.IGNORECASE,
        ),
        "<home>",
    ),
    # Windows temp paths (C:\Temp\..., C:\Windows\Temp\...).
    (
        re.compile(
            rf"(?<![A-Za-z0-9_.\-])[A-Za-z]:(?:\\+|/)(?:Windows(?:\\+|/))?Temp(?:(?:\\+|/){_PATH_CHAR}*)?",
            re.IGNORECASE,
        ),
        "<tmp>",
    ),
)

_SCAN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "host_path_runner",
        re.compile(r"(?<![A-Za-z0-9_.\-/])/(?:home|Users)/runner/work(?:/|(?=\s|$|['\"`)\]>,;]))"),
    ),
    (
        "host_path_unix_home",
        re.compile(r"(?<![A-Za-z0-9_.\-/])/(?:home|Users)/[^/\s'\"`)\]>,;]+"),
    ),
    (
        "host_path_unix_tmp",
        re.compile(r"(?<![A-Za-z0-9_.\-/])(?:/tmp/|/var/tmp/|/(?:private/)?var/folders/)"),
    ),
    (
        "host_path_windows",
        re.compile(
            r"(?<![A-Za-z0-9_.\-])[A-Za-z]:(?:\\+|/)(?:Users|Temp|Windows(?:\\+|/)Temp)(?:\\+|/)",
            re.IGNORECASE,
        ),
    ),
    (
        "personal_email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "secret_github_token",
        re.compile(
            r"\b(?:ghp_[A-Za-z0-9]{10,}|ghs_[A-Za-z0-9]{10,}|gho_[A-Za-z0-9]{10,}"
            r"|ghu_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,})\b"
        ),
    ),
    (
        "secret_google_api_key",
        re.compile(r"\bAIza[0-9A-Za-z_\-]{16,}\b"),
    ),
    (
        "secret_bearer_token",
        re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=\-]{16,}\b", re.IGNORECASE),
    ),
    (
        "secret_private_key",
        re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    ),
)


@dataclass(frozen=True)
class HygieneFinding:
    """One hygiene rule violation detected in a release asset."""

    path: str
    rule: str
    line: int


def normalize_bundle_path(path: str) -> str:
    """Return only the basename for local bundle paths; preserve remote refs."""
    if not path:
        return path
    if path.startswith(_REMOTE_PREFIXES):
        return path
    trimmed = path.rstrip("/\\")
    if not trimmed:
        return path
    return re.split(r"[/\\]", trimmed)[-1]


def sanitize_text(text: str) -> str:
    """Replace absolute host filesystem paths with neutral placeholders."""
    if not text:
        return text
    cleaned = text
    for pattern, placeholder in _REDACT_PATTERNS:
        cleaned = pattern.sub(placeholder, cleaned)
    return cleaned


def sanitize_optional(text: str | None) -> str | None:
    """Sanitize an optional string while preserving ``None``."""
    if text is None:
        return None
    return sanitize_text(text)


def scan_text(text: str, *, path: str = "<string>") -> list[HygieneFinding]:
    """Scan ``text`` line by line and return all hygiene violations."""
    findings: list[HygieneFinding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        runner_matched = False
        for rule_name, pattern in _SCAN_RULES:
            if rule_name == "host_path_unix_home" and runner_matched:
                # Check whether a non-runner Unix home path also exists on this line.
                stripped = _SCAN_RULES[0][1].sub("", line)
                if not pattern.search(stripped):
                    continue
            if pattern.search(line):
                if rule_name == "host_path_runner":
                    runner_matched = True
                findings.append(HygieneFinding(path=path, rule=rule_name, line=lineno))
    return findings


def scan_file(path: str | Path) -> list[HygieneFinding]:
    """Read a UTF-8 text file and scan it for hygiene violations."""
    target = Path(path)
    text = target.read_text(encoding="utf-8-sig")
    return scan_text(text, path=str(path))


def scan_files(paths: Iterable[str | Path]) -> list[HygieneFinding]:
    """Scan multiple files and return all findings in order."""
    findings: list[HygieneFinding] = []
    for path in paths:
        findings.extend(scan_file(path))
    return findings

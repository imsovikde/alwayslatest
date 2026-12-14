"""Version parsing and ordering.

Android version names are strings that look sortable and are not. Three real
examples from this catalogue:

    18.8.3.1022711984      four components, the last one a build number
    351.11.-.Stable        Discord, a literal "-" where a component should be
    4.10.29-googleplay     a channel suffix welded onto the number

Comparing those as strings puts "18.8.3" after "18.58.3" and "21.9.1" after
"21.10.1". Everything in this module exists so that never happens.

Only the leading dotted-numeric run is the version. Whatever follows is build
metadata or a channel: Netflix publishes ``9.95.0 build 3 74836`` and piko-newx
targets ``12.50.0-prod.01``. Reading those trailing digits as version
components made each of them look *newer* than its own base, so a release that
was already published resolved as a regression against itself and the run
refused to start (``REGRESSION: twitter, netflix`` on 2026-12-12).
"""

from __future__ import annotations

import re

__all__ = [
    "VersionError",
    "parse",
    "compare",
    "lt",
    "eq",
    "gt",
    "max_version",
    "min_version",
    "behind_by",
    "strip_arch_suffix",
]

_ARCH_SUFFIXES = (
    "-arm64-v8a",
    "-armeabi-v7a",
    "-armeabi",
    "-x86_64",
    "-x86",
    "-universal",
)

_LEADING = re.compile(r"^[vV](?=\d)")

#: The version is the leading dotted-numeric run: ``9.95.0`` out of
#: ``9.95.0 build 3 74836``, ``12.50.0`` out of ``12.50.0-prod.01``.
_VERSION_PREFIX = re.compile(r"^\d+(?:\.\d+)*")


class VersionError(ValueError):
    """Raised when a string carries no numeric version at all."""


def strip_arch_suffix(version: str) -> str:
    """Remove an ABI suffix so ``21.35.448-arm64-v8a`` becomes ``21.35.448``."""
    out = version.strip()
    lowered = out.lower()
    for suffix in _ARCH_SUFFIXES:
        if lowered.endswith(suffix):
            out = out[: -len(suffix)]
            lowered = out.lower()
    return out


def parse(version: str) -> tuple[int, ...]:
    """Turn a version string into a comparable tuple of integers.

    Only the leading dotted-numeric run counts, plus one exception: when the
    string carries a *purely numeric* dotted tail after an ABI or channel word,
    that tail is build metadata and is dropped too. Concretely:

    ``351.11.-.Stable``       -> (351, 11)
    ``9.95.0 build 3 74836``  -> (9, 95, 0)
    ``12.50.0-prod.01``       -> (12, 50, 0)
    ``18.8.3.1022711984``     -> (18, 8, 3, 1022711984)

    The dotted run is kept whole when it is contiguous, which is why Gboard's
    build number stays a component: it is joined by dots, not by a suffix. When
    the string does not start with a digit the digits are collected as before,
    so odd inputs still compare instead of raising.
    """
    if version is None:
        raise VersionError("version is None")
    text = strip_arch_suffix(str(version)).strip()
    text = _LEADING.sub("", text)

    prefix = _VERSION_PREFIX.match(text)
    if prefix:
        return tuple(int(part) for part in prefix.group(0).split("."))

    parts = re.findall(r"\d+", text)
    if not parts:
        raise VersionError(f"no numeric component in version {version!r}")
    return tuple(int(p) for p in parts)


def _pad(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)), b + (0,) * (width - len(b))


def compare(left: str, right: str) -> int:
    """Return -1, 0 or 1 the way ``cmp()`` would.

    ``compare("1.10.0", "1.9.9") == 1`` — the whole reason this module exists.
    """
    a, b = _pad(parse(left), parse(right))
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


def lt(left: str, right: str) -> bool:
    return compare(left, right) < 0


def eq(left: str, right: str) -> bool:
    return compare(left, right) == 0


def gt(left: str, right: str) -> bool:
    return compare(left, right) > 0


def max_version(versions) -> str | None:
    """Highest version in an iterable, ignoring anything unparseable."""
    best: str | None = None
    for candidate in versions:
        if candidate is None:
            continue
        try:
            parse(candidate)
        except VersionError:
            continue
        if best is None or gt(candidate, best):
            best = candidate
    return best


def min_version(versions) -> str | None:
    """Lowest version in an iterable, ignoring anything unparseable."""
    worst: str | None = None
    for candidate in versions:
        if candidate is None:
            continue
        try:
            parse(candidate)
        except VersionError:
            continue
        if worst is None or lt(candidate, worst):
            worst = candidate
    return worst


def behind_by(built: str, public: str) -> str:
    """Name the highest-order component that differs, e.g. ``minor+14``.

    Subtracting components element-wise is tempting and wrong: 21.35.448 to
    21.49.127 yields 0.14.-321, a number with no meaning. The honest label is
    the first component that actually moved. Callers that need a count of
    releases rather than a label use the mirror's version list directly.
    """
    if eq(built, public):
        return "0"
    if gt(built, public):
        return "ahead"

    built_parts = parse(built)
    public_parts = parse(public)
    width = max(len(built_parts), len(public_parts))
    built_parts = built_parts + (0,) * (width - len(built_parts))
    public_parts = public_parts + (0,) * (width - len(public_parts))

    names = ("major", "minor", "patch", "build", "rev")
    for index, (low, high) in enumerate(zip(built_parts, public_parts)):
        if low != high:
            name = names[index] if index < len(names) else f"part{index}"
            return f"{name}+{high - low}"
    return "0"

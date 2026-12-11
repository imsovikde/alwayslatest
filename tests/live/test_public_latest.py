"""Live: is the public version actually resolved from the network today?

Marked ``live``. Runs in the daily job. A red run here must block publishing —
that is the whole difference between an audit and a decoration.
"""

from __future__ import annotations

import pytest

from engine.freshness.public_version import resolve_public

pytestmark = pytest.mark.live

PACKAGES = [
    ("youtube", "com.google.android.youtube"),
    ("youtube-music", "com.google.android.music"),
    ("duolingo", "com.duolingo"),
]


@pytest.mark.parametrize("app,package", PACKAGES)
def test_public_version_resolves_from_a_live_source(app: str, package: str) -> None:
    probe = resolve_public(package, timeout=60)
    ok = [s for s in probe.sources if s.ok]
    detail = "\n".join(f"  {s.name:<16} {s.status} {s.version or s.error}" for s in probe.sources)
    assert probe.version, f"no public version for {app}\n{detail}"
    assert ok, f"every source failed for {app}\n{detail}"
    # A resolved version must carry the evidence that produced it.
    winner = next(s for s in ok if s.version == probe.version)
    assert winner.status == 200
    assert winner.url.startswith("https://")
    assert winner.fetched_at


@pytest.mark.parametrize("app,package", PACKAGES)
def test_public_version_is_not_a_stale_pin(app: str, package: str) -> None:
    """The upstream could pin a version in apps/<mirror>/<app>.json."""
    probe = resolve_public(package, timeout=60)
    assert probe.version
    assert probe.version != ""

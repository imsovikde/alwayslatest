"""Live: does the patch bundle still accept a version, and which one is newest?"""

from __future__ import annotations

from pathlib import Path

import pytest

from engine.config import ROOT, load_catalog
from engine.freshness.patch_ceiling import find_java, resolve_ceiling

pytestmark = pytest.mark.live

CLI = ROOT / "tools" / "morphe-cli.jar"


def _entry(app: str):
    for entry in load_catalog():
        if entry.app == app:
            return entry
    pytest.skip(f"{app} not in catalogue")


@pytest.mark.parametrize("app", ["youtube", "youtube-music"])
def test_ceiling_is_read_from_the_real_cli(app: str) -> None:
    entry = _entry(app)
    java = find_java()
    if java is None:
        pytest.fail("no Java 21+ runtime; the ceiling cannot be verified")
    if not CLI.exists():
        pytest.fail(f"{CLI} missing; the ceiling cannot be verified")

    ceiling = resolve_ceiling(entry.package, repo=entry.bundle_repo, cli=CLI, java=java)
    assert ceiling.error is None, ceiling.error
    assert ceiling.bundle is not None
    assert ceiling.versions, "CLI returned no versions"
    assert ceiling.max_version
    # Provenance: a ceiling without the bundle that produced it is a rumour.
    assert ceiling.bundle.sha256 and len(ceiling.bundle.sha256) == 64
    assert ceiling.bundle.tag


def test_unreachable_bundle_is_reported_not_hidden() -> None:
    """Duolingo's source returns HTTP 403; the engine must say so."""
    entry = _entry("duolingo")
    ceiling = resolve_ceiling(entry.package, repo=entry.bundle_repo, cli=CLI, java=find_java())
    if ceiling.error:
        assert "403" in ceiling.error or "unreadable" in ceiling.error
    else:
        assert ceiling.max_version

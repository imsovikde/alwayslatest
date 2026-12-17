"""Records the engine passes between its stages.

Plain dataclasses with no imports from the rest of the package, so the
decision function can be unit-tested without a network or a JVM.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..publish.hygiene import normalize_bundle_path, sanitize_optional, sanitize_text

#: The outcomes ``decide()`` can return.
STATUS_BUILD = "BUILD"
STATUS_UP_TO_DATE = "UP_TO_DATE"
STATUS_PATCH_GAP = "PATCH_GAP"
STATUS_REGRESSION = "REGRESSION"
STATUS_FAILED = "FAILED"
#: Nothing to do this run: already current, or the newest release could not be
#: named. Deliberately distinct from UP_TO_DATE, which is a freshness claim.
STATUS_SKIP = "SKIP"

ALL_STATUSES = (
    STATUS_BUILD,
    STATUS_UP_TO_DATE,
    STATUS_PATCH_GAP,
    STATUS_REGRESSION,
    STATUS_FAILED,
    STATUS_SKIP,
)

#: How a build was asked for.
MODE_NATIVE = "native"
MODE_FORCED = "forced"


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class SourceProbe:
    """One attempt to learn something from one place on the network."""

    name: str
    url: str
    status: int | None
    version: str | None = None
    error: str | None = None
    fetched_at: str = field(default_factory=utcnow)

    @property
    def ok(self) -> bool:
        return self.status == 200 and self.version is not None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Bundle:
    """A patch bundle we could feed to the patcher."""

    source: str
    channel: str
    tag: str
    url: str
    sha256: str
    path: str
    cli_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["path"] = normalize_bundle_path(self.path)
        return data


@dataclass(frozen=True)
class Ceiling:
    """The newest app version a patch bundle will accept."""

    bundle: Bundle | None
    versions: tuple[str, ...] = ()
    raw_excerpt: str = ""
    error: str | None = None

    @property
    def max_version(self) -> str | None:
        return self.versions[0] if self.versions else None

    def to_dict(self) -> dict[str, Any]:
        data = {
            "versions": list(self.versions[:10]),
            "version_count": len(self.versions),
            "max_version": self.max_version,
            "raw_excerpt": sanitize_text(self.raw_excerpt)[:2000],
            "error": sanitize_optional(self.error),
        }
        if self.bundle is not None:
            data["bundle"] = self.bundle.to_dict()
        return data


@dataclass(frozen=True)
class PublicProbe:
    """What users can download from the public mirrors right now."""

    version: str | None
    sources: tuple[SourceProbe, ...] = ()
    agreement: int = 0
    conflict: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "agreement": self.agreement,
            "conflict": self.conflict,
            "sources": [s.to_dict() for s in self.sources],
        }


@dataclass(frozen=True)
class Decision:
    """The output of the only function allowed to pick a build target."""

    status: str
    app: str
    package: str | None = None
    target: str | None = None
    public_version: str | None = None
    ceiling_version: str | None = None
    previous_version: str | None = None
    behind: str = "0"
    #: "native" (inside the bundle's supported versions) or "forced"
    #: (``morphe patch --force``, newest release, version check bypassed).
    mode: str = MODE_NATIVE
    #: The newest version the bundle does support, when ``mode`` is forced and
    #: the build job may have to fall back to it.
    fallback_version: str | None = None
    reason: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def should_build(self) -> bool:
        return self.status == STATUS_BUILD

    @property
    def should_publish(self) -> bool:
        return self.status in (STATUS_BUILD, STATUS_PATCH_GAP)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FreshnessRecord:
    """One row of ``freshness.json`` — everything a reader needs to audit us."""

    app: str
    package: str | None
    arch: str
    status: str
    public: dict[str, Any]
    ceiling: dict[str, Any]
    #: What this run intends to build. A plan, not a fact.
    target: str | None = None
    #: What a build job actually produced. Only a build outcome may set this.
    built_version: str | None = None
    built_at: str | None = None
    # What the release page already held before this run. Distinct from
    # built_version: a failed row can have a previous version and no build.
    previous_version: str | None = None
    # None when no patch ceiling was measurable. "0" would read as current.
    behind: str | None = "0"
    # "native" or "forced" - how the build was requested.
    mode: str = MODE_NATIVE
    # The newest version the bundle supports, when a forced build may fall back.
    fallback_version: str | None = None
    asset: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    verified: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    checked_at: str = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

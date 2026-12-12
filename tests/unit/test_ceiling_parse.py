"""Parsing the patcher's two version listings.

These strings are copied from real runs of ``morphe-cli 2.6.3``, not invented.
The parser used to accept only ``x.y.z`` with a major of at most three digits,
and Reddit/Instagram therefore looked unbuildable while their bundles were
fine. Every case below is a release that was silently dropped.
"""

from __future__ import annotations

from engine.freshness.patch_ceiling import ceiling_from_outputs

# `list-versions` for com.reddit.frontpage with morphe-patches 2.5.0
REDDIT_LIST_VERSIONS = """
INFO: Morphe data root: /tmp/morphe-data (JAR-adjacent)
INFO: Package name: com.reddit.frontpage
Most common compatible versions:
\t2026.40.0 (82 patches)
\t2026.37.0 (82 patches)
\t2026.24.0 (82 patches)
\t2026.10.0 (82 patches)
\t2024.02.0 (1 patch)
"""

# `list-versions` for com.instagram.android with the HushGram bundle
INSTAGRAM_LIST_VERSIONS = """
INFO: Morphe data root: /tmp/morphe-data (JAR-adjacent)
INFO: Package name: com.instagram.android
Most common compatible versions:
\t457.0.0.55.73 [versionCodes: ARM64_V8A=386314341, ARMEABI_V7A=386314340] (211 patches)
"""

# `list-patches --with-packages --with-versions`, tail of a real run
LIST_PATCHES_TAIL = """
Index: 155
Name: Permanently disable NSFW content
Description: Adds an option to permanently disable NSFW content and NSFW search results. This patch works with Reddit 2026.40.0 and newer.
Enabled: true
Compatible packages:
\tPackage name: com.reddit.frontpage
\tCompatible versions:
\t\t2026.40.0
\t\t2026.37.0
\t\t2026.24.0
\t\t2026.10.0
"""


def test_a_four_digit_year_major_is_a_version() -> None:
    """Reddit ships 2026.40.0; a {1,3}-digit major rejects every release of it."""
    versions = ceiling_from_outputs(REDDIT_LIST_VERSIONS)
    assert versions[0] == "2026.40.0"
    assert "2024.02.0" in versions


def test_a_five_segment_version_is_a_version() -> None:
    """Instagram ships 457.0.0.55.73 with a versionCodes block after it."""
    versions = ceiling_from_outputs(INSTAGRAM_LIST_VERSIONS)
    assert versions == ("457.0.0.55.73",)


def test_versions_are_listed_newest_first_with_numeric_ordering() -> None:
    versions = ceiling_from_outputs(REDDIT_LIST_VERSIONS)
    assert list(versions) == ["2026.40.0", "2026.37.0", "2026.24.0", "2026.10.0", "2024.02.0"]


def test_the_second_listing_rescues_a_version_the_first_one_missed() -> None:
    versions = ceiling_from_outputs("", LIST_PATCHES_TAIL)
    assert "2026.40.0" in versions


def test_a_version_quoted_inside_a_description_is_not_counted() -> None:
    """'works with Reddit 2026.40.0 and newer' must not add 21.35.448-style noise."""
    assert ceiling_from_outputs("", "Description: works with Reddit 2026.40.0 and newer") == ()


def test_no_output_means_no_versions() -> None:
    assert ceiling_from_outputs("") == ()
    assert ceiling_from_outputs("INFO: Package name: com.example\n") == ()


def test_a_bundle_that_does_not_contain_the_app_says_so() -> None:
    """Netflix's bundle used to look empty; a real 'no patches' is a different fact."""
    from engine.freshness.patch_ceiling import _bundle_has_no_patches

    assert _bundle_has_no_patches(
        "WARN: No compatible versions found in: /tmp/patches-2.5.0.mpp"
    )
    assert not _bundle_has_no_patches(
        "Most common compatible versions:\n\t21.35.448 (262 patches)"
    )


def test_a_hyphenated_variant_suffix_is_a_version() -> None:
    """Captured 2026-12-12 from jasonwu1994/Gboard-patches v5.1.0-dev.1.

    The line is "18.8.3.1022711984-release-arm64-v8a (46 patches)". The version
    ends at the build number and the suffix is the vendor's variant tag, but the
    old lookahead required whitespace or a bracket right after the number, so
    nothing matched and gboard was planned FAILED with "CLI returned no
    versions" while the bundle carried 46 patches for exactly that release.
    """
    output = (
        "INFO: Package name: com.google.android.inputmethod.latin\n"
        "Most common compatible versions:\n"
        "\t18.8.3.1022711984-release-arm64-v8a (46 patches)\n"
    )
    assert ceiling_from_outputs(output) == ("18.8.3.1022711984",)


def test_a_hyphenated_channel_suffix_is_a_version() -> None:
    """Captured 2026-12-12 from crimera/piko-newx v3.75.0.

    piko-newx prints "12.41.0-prod.01". The numeric core is what a mirror
    indexes and what a download must ask for, so the suffix is dropped rather
    than kept: asking APKPure for "12.41.0-prod.01" returns nothing.
    """
    output = (
        "INFO: Package name: com.twitter.android\n"
        "Most common compatible versions:\n"
        "\t12.41.0-prod.01 (46 patches)\n"
        "\t12.40.1-prod.01 (46 patches)\n"
    )
    assert ceiling_from_outputs(output) == ("12.41.0", "12.40.1")


def test_a_suffixed_version_in_the_second_listing_also_counts() -> None:
    output = (
        "Index: 0\n"
        "Compatible packages:\n"
        "\tPackage name: com.twitter.android\n"
        "\tCompatible versions:\n"
        "\t\t12.41.0-prod.01\n"
    )
    assert ceiling_from_outputs("", output) == ("12.41.0",)


def test_netflix_names_its_release_with_a_build_suffix() -> None:
    """Captured 2026-12-12 from k4z3x0r/kazexor-patches v1.115.0.

    The line is "9.95.0 build 3 74836 (69 patches)". Requiring the version to be
    followed by "(", "[" or end of line rejected it, so netflix was reported
    unbuildable while its bundle carried 69 patches for exactly that release.
    """
    output = (
        "INFO: Package name: com.netflix.mediaclient\n"
        "Most common compatible versions:\n"
        "\t9.95.0 build 3 74836 (69 patches)\n"
    )
    assert ceiling_from_outputs(output) == ("9.95.0",)

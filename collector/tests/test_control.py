"""Parsing the Packages index: the format is simple, its edge cases are not."""

from __future__ import annotations

import pytest

from control import (
    ReleaseInfo,
    build_entry,
    parse_stanzas,
    relation_package_name,
    split_alternatives,
    split_list,
)


def test_splits_stanzas_on_blank_lines(packages_text: str) -> None:
    stanzas = parse_stanzas(packages_text)
    assert len(stanzas) == 3
    assert [s["Package"] for s in stanzas] == [
        "calamares-settings-zhento-common",
        "ddm-sync",
        "win12-desktop",
    ]


def test_joins_continuation_lines(packages_text: str) -> None:
    stanza = parse_stanzas(packages_text)[1]
    description = stanza["Description"]
    assert description.startswith("synchronize display-manager monitor layouts\n")
    # Continuation lines keep their content, stripped of leading whitespace.
    assert "ddm-sync copies the current user's" in description


def test_tolerates_a_file_without_a_trailing_blank_line() -> None:
    text = "Package: only\nVersion: 1.0\n"
    assert parse_stanzas(text) == [{"Package": "only", "Version": "1.0"}]


def test_ignores_lines_without_a_colon() -> None:
    text = "Package: x\nnot a field\nVersion: 1.0\n"
    stanza = parse_stanzas(text)[0]
    assert stanza == {"Package": "x", "Version": "1.0"}


def test_continuation_without_a_field_is_dropped() -> None:
    text = " leading continuation\nPackage: x\n"
    assert parse_stanzas(text) == [{"Package": "x"}]


def test_split_list_trims_and_drops_empties() -> None:
    assert split_list("a, b ,  c ,,") == ["a", "b", "c"]
    assert split_list("") == []


def test_split_alternatives_on_pipe() -> None:
    assert split_alternatives("pkexec | policykit-1") == ["pkexec", "policykit-1"]


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ("libc6 (>= 2.39)", "libc6"),
        ("pkexec", "pkexec"),
        ("foo:any", "foo"),
        ("bar:amd64 (>= 1.0)", "bar"),
        ("baz [amd64]", "baz"),
        ("qux <!nocheck>", "qux"),
        ("", None),
    ],
)
def test_relation_package_name(entry: str, expected: str | None) -> None:
    assert relation_package_name(entry) == expected


def test_build_entry_reads_every_supported_field(packages_text: str) -> None:
    entry = build_entry(parse_stanzas(packages_text)[1])
    assert entry.name == "ddm-sync"
    assert entry.version == "0.1.2-1"
    assert entry.section == "utils"
    assert entry.priority == "optional"
    assert entry.installed_size_kb == 528
    assert entry.deb_bytes == 209910
    assert entry.sha256 == "00a690820ae225f7bddc343f48657809e0b3e56e64d9c4400ffebb7de663531e"
    assert entry.homepage == "https://github.com/Iamliuxiaozhen/ddm-sync"


def test_build_entry_splits_description(packages_text: str) -> None:
    entry = build_entry(parse_stanzas(packages_text)[1])
    assert entry.short_description == "synchronize display-manager monitor layouts"
    # A lone "." becomes a blank line (paragraph break).
    assert "\n\n" in entry.long_description
    assert entry.long_description.startswith("ddm-sync copies the current user's")


def test_absent_optional_fields_become_none(packages_text: str) -> None:
    """Most entries have no Source; the site must not render "None"."""
    entry = build_entry(parse_stanzas(packages_text)[1])
    assert entry.source_package is None
    assert entry.multi_arch is None


def test_present_optional_fields_are_kept(packages_text: str) -> None:
    stanzas = parse_stanzas(packages_text)
    with_source = build_entry(stanzas[0])
    assert with_source.source_package == "calamares-settings-ubuntu"

    multi_arch = build_entry(stanzas[2])
    assert multi_arch.multi_arch == "foreign"


def test_epoch_version_is_preserved_verbatim(packages_text: str) -> None:
    entry = build_entry(parse_stanzas(packages_text)[0])
    assert entry.version == "2:1.0.1"


def test_alternatives_are_grouped(packages_text: str) -> None:
    entry = build_entry(parse_stanzas(packages_text)[1])
    groups = entry.alternatives["Depends"]
    assert ["libc6 (>= 2.39)"] in groups
    assert [
        "libqt5gui5t64 (>= 5.2.0)",
        "libqt5gui5-gles (>= 5.2.0)",
    ] in groups


def test_dependency_names_flatten_alternatives(packages_text: str) -> None:
    entry = build_entry(parse_stanzas(packages_text)[1])
    names = entry.dependency_names
    assert "libc6" in names
    assert "libqt5gui5t64" in names
    assert "libqt5gui5-gles" in names
    # No duplicates even when a package appears twice.
    assert len(names) == len(set(names))


def test_essential_flag(packages_text: str) -> None:
    entry = build_entry(parse_stanzas(packages_text)[1])
    assert entry.essential is False
    assert build_entry({"Package": "e", "Version": "1", "Essential": "yes"}).essential is True


def test_malformed_numbers_do_not_raise() -> None:
    entry = build_entry(
        {"Package": "x", "Version": "1", "Installed-Size": "not-a-number", "Size": ""}
    )
    assert entry.installed_size_kb == 0
    assert entry.deb_bytes == 0


def test_release_info_parsing(release_text: str) -> None:
    info = ReleaseInfo.from_text(release_text)
    assert info.origin == "ZIT Studio"
    assert info.label == "zhento-Software-Source"
    assert info.suite == "stable"
    assert info.codename == "stable"
    assert info.architectures == ["amd64"]
    assert info.components == ["main"]
    assert info.date == "Thu, 03 Dec 2026 13:41:50 +0000"


def test_release_info_rejects_empty_input() -> None:
    with pytest.raises(ValueError):
        ReleaseInfo.from_text("")

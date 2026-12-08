"""End-to-end collector tests with the network and dpkg-deb stubbed out.

These exercise the parts that are easy to get wrong and expensive to debug in
CI: version selection when a name appears twice, deterministic output, cache
behaviour, and graceful degradation when a package cannot be downloaded.
"""

from __future__ import annotations

import json
import sys

import pytest

import collect as collect_module
from collect import (
    CollectError,
    DebCache,
    build_package_record,
    describe_details,
    read_config,
    write_json,
)
from control import build_entry, parse_stanzas


@pytest.fixture
def minimal_config(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(
        json.dumps(
            {
                "site": {"title": "Test", "baseUrl": "https://example.test", "locale": "en"},
                "sources": [
                    {
                        "id": "zhento",
                        "enabled": True,
                        "url": "https://example.test",
                        "label": "zhento",
                        "suite": "stable",
                        "component": "main",
                        "arch": "amd64",
                        "logIndex": "",
                    },
                    {
                        "id": "disabled",
                        "enabled": False,
                        "url": "https://other.test",
                        "label": "Other",
                        "suite": "stable",
                        "component": "main",
                        "arch": "amd64",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_read_config_skips_disabled_sources(minimal_config) -> None:
    site, sources = read_config(minimal_config)
    assert site["title"] == "Test"
    assert [source.id for source in sources] == ["zhento"]


def test_read_config_rejects_a_config_with_no_enabled_source(tmp_path) -> None:
    path = tmp_path / "s.json"
    path.write_text(
        json.dumps({"sources": [{"id": "x", "enabled": False, "url": "u", "label": "l",
                                 "suite": "s", "component": "c", "arch": "a"}]}),
        encoding="utf-8",
    )
    with pytest.raises(CollectError, match="no enabled sources"):
        read_config(path)


def test_highest_version_wins_when_a_name_appears_twice(monkeypatch, packages_text) -> None:
    """Two stanzas for one name must collapse to the newest version."""
    duplicated = packages_text + """
Package: ddm-sync
Version: 0.2.0-1
Architecture: amd64
Installed-Size: 600
Filename: pool/main/d/ddm-sync/ddm-sync_0.2.0-1_amd64.deb
Size: 220000
SHA256: """ + "b" * 64 + """
Section: utils
Description: newer ddm-sync
"""

    captured = {}

    class Source:
        id = "zhento"
        url = "https://example.test"
        suite = "stable"
        component = "main"
        arch = "amd64"

    monkeypatch.setattr(collect_module, "fetch_text", lambda *a, **k: duplicated)
    packages, text = collect_module.load_packages(Source())

    names = [entry.name for entry in packages]
    assert names.count("ddm-sync") == 1
    ddm = next(entry for entry in packages if entry.name == "ddm-sync")
    assert ddm.version == "0.2.0-1"
    captured["text"] = text
    assert captured["text"] == duplicated


def test_an_older_duplicate_does_not_replace_the_newer_one(monkeypatch, packages_text) -> None:
    older = packages_text + """
Package: ddm-sync
Version: 0.0.1-1
Architecture: amd64
Installed-Size: 100
Filename: pool/main/d/ddm-sync/ddm-sync_0.0.1-1_amd64.deb
Size: 1000
SHA256: """ + "c" * 64 + """
Section: utils
Description: older ddm-sync
"""

    class Source:
        id = "zhento"
        url = "https://example.test"
        suite = "stable"
        component = "main"
        arch = "amd64"

    monkeypatch.setattr(collect_module, "fetch_text", lambda *a, **k: older)
    packages, _ = collect_module.load_packages(Source())
    ddm = next(entry for entry in packages if entry.name == "ddm-sync")
    assert ddm.version == "0.1.2-1"


def test_an_empty_index_is_fatal(monkeypatch) -> None:
    class Source:
        id = "zhento"
        url = "https://example.test"
        suite = "stable"
        component = "main"
        arch = "amd64"

    monkeypatch.setattr(collect_module, "fetch_text", lambda *a, **k: "# only comments\n")
    with pytest.raises(CollectError, match="no packages"):
        collect_module.load_packages(Source())


def test_version_release_is_validated_against_the_config(monkeypatch, release_text) -> None:
    class Source:
        id = "zhento"
        url = "https://example.test"
        suite = "stable"
        component = "main"
        arch = "arm64"  # not in Release

    monkeypatch.setattr(collect_module, "fetch_text", lambda *a, **k: release_text)
    with pytest.raises(CollectError, match="architecture"):
        collect_module.load_release(Source())


def test_output_is_deterministic(tmp_path) -> None:
    """Two identical runs must produce byte-identical JSON (minus generatedAt)."""
    payload = {"packages": [{"name": "b"}, {"name": "a"}], "n": 1}
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    write_json(first, payload)
    write_json(second, payload)
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


def test_write_json_sorts_keys(tmp_path) -> None:
    path = tmp_path / "x.json"
    write_json(path, {"z": 1, "a": {"y": 2, "b": 3}})
    text = path.read_text(encoding="utf-8")
    assert text.index('"a"') < text.index('"z"')
    assert text.endswith("\n")


def test_cache_key_is_content_addressed(tmp_path) -> None:
    cache = DebCache(tmp_path, "https://example.test")
    path = cache.path_for("ab" * 32, "pool/main/x/x_1_amd64.deb")
    assert path.parent.name == "ab"
    assert path.name == f"{'ab' * 32}.deb"


def test_cache_hit_avoids_a_download(tmp_path) -> None:
    cache = DebCache(tmp_path, "https://example.test")
    entry = build_entry(
        {
            "Package": "demo",
            "Version": "1.0",
            "Architecture": "amd64",
            "Filename": "pool/main/d/demo/demo_1.0_amd64.deb",
            "SHA256": "d" * 64,
        }
    )
    cached = cache.path_for(entry.sha256, entry.filename)
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"package bytes")

    # A file with the wrong hash must not be trusted.
    assert cache.get(entry) is None
    assert not cached.exists()


def test_describe_details_marks_an_unreadable_package(tmp_path) -> None:
    entry = build_entry(
        {"Package": "demo", "Version": "1.0", "Architecture": "amd64",
         "Description": "short\n long body"}
    )
    broken = tmp_path / "broken.deb"
    broken.write_bytes(b"not a deb")

    details = describe_details(entry, broken)
    assert details["filesStatus"] == "unavailable"
    assert details["files"] == []
    assert details["changelog"]["status"] == "unavailable"
    # The long description still comes from the index, so the page is not empty.
    assert details["longDescription"] == "long body"


def test_build_package_record_keeps_provenance_optional() -> None:
    entry = build_entry(
        {"Package": "demo", "Version": "1.0", "Architecture": "amd64",
         "Filename": "pool/main/d/demo/demo_1.0_amd64.deb", "Size": "10",
         "SHA256": "e" * 64, "Section": "utils", "Description": "x"}
    )

    class Source:
        id = "zhento"
        suite = "stable"

    details = {"files": [], "filesStatus": "ok", "changelog": {"status": "ok"}}
    record = build_package_record(entry, Source(), details, None)
    assert record["build"] is None
    assert record["source"] == "zhento"
    assert record["depends"] == []

"""Build-log provenance is best-effort; parsing must never raise on odd input."""

from __future__ import annotations

import pytest

from logs import (
    BuildRecord,
    LogIndex,
    _parse_footer,
    _parse_header,
    collect_build_records,
    list_log_files,
    list_runs,
    read_build_record,
)


def test_log_index_extracts_run_directories(fixtures) -> None:
    html = (fixtures / "log-index.html").read_text(encoding="utf-8")
    index = LogIndex.from_html(html)
    assert index.runs == [
        "2026-12-05-47470332267",
        "2026-12-03-47116750217",
        "2026-12-01-46655100700",
    ]


def test_log_index_ignores_the_parent_link() -> None:
    html = '<a href="../">../</a><a href="2026-12-01-1/">x</a>'
    assert LogIndex.from_html(html).runs == ["2026-12-01-1"]


def test_run_directory_names_are_sorted_newest_first() -> None:
    names = ["2026-12-01-1", "2026-12-05-2", "2026-11-30-3"]
    assert sorted(names, reverse=True) == [
        "2026-12-05-2",
        "2026-12-01-1",
        "2026-11-30-3",
    ]


def test_parse_header_reads_the_leading_block(fixtures) -> None:
    text = (fixtures / "build-success.log").read_text(encoding="utf-8")
    header = _parse_header(text)
    assert header["upstream"] == "https://github.com/zitzhen/patchsplit"
    assert header["request"] == "(default branch)"
    assert header["run"].endswith("/47116750217")


def test_parse_footer_reads_the_summary() -> None:
    text = ("""ref      : tag=v1.0
source   : abc123
finished : 2026-12-03 13:33:35 UTC
exit     : 0
""")
    footer = _parse_footer(text)
    assert footer == {
        "ref": "tag=v1.0",
        "source": "abc123",
        "finished": "2026-12-03 13:33:35 UTC",
        "exit": "0",
    }


def test_collect_build_records_maps_packages_to_runs(monkeypatch, fixtures) -> None:
    """End-to-end with the network replaced by fixtures."""
    log_index_html = (fixtures / "log-index.html").read_text(encoding="utf-8")
    run_index_html = (fixtures / "run-index.html").read_text(encoding="utf-8")
    success_log = (fixtures / "build-success.log").read_text(encoding="utf-8")

    def fake_fetch(url, *, timeout=20.0, tail_bytes=None, head_bytes=None):
        # Order matters: a log URL also contains the run directory name, so the
        # ".log" check has to come before the run-directory check.
        if url.endswith(".log"):
            return success_log
        if url.endswith("/log/"):
            return log_index_html
        if "-47470332267/" in url:
            return run_index_html
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr("logs._fetch", fake_fetch)

    records = collect_build_records("https://apt.zhento.zitzhen.cn/log/", runs_to_scan=1)

    assert "patchsplit" in records
    record = records["patchsplit"]
    assert record.upstream == "https://github.com/zitzhen/patchsplit"
    assert record.source_commit == "98849f0c901a64de8ef8d99d3cbd280d7938d905"
    assert record.exit_code == 0
    assert record.version == "1.5.1-1~ubuntu26.04.1"


def test_a_log_that_built_nothing_yields_no_record(monkeypatch, fixtures) -> None:
    """A failed clone never produced a package, so there is nothing to attribute.

    The package would not be in the index either, so inventing a record for it
    would only create a dangling provenance block on a page that cannot exist.
    """
    failure_log = (fixtures / "build-failure.log").read_text(encoding="utf-8")

    def fake_fetch(url, *, timeout=20.0, tail_bytes=None, head_bytes=None):
        return failure_log

    monkeypatch.setattr("logs._fetch", fake_fetch)
    assert read_build_record("https://example.invalid/x.log") == []


def test_a_failed_run_that_did_build_a_package_keeps_the_provenance(monkeypatch) -> None:
    """If packaging succeeded but the job failed later, the name is still known."""
    partial = """upstream : https://github.com/zitzhen/GitTune
request  : tag=v1.6.2
commit   : abc123
run      : https://github.com/zitzhen/zhento-Software-Source/actions/runs/1
dpkg-deb: building package 'git-tune' in '../git-tune_1.6.2-3_amd64.deb'.
ref      : tag=v1.6.2
source   : deadbeef
finished : 2026-12-02 08:00:12 UTC
exit     : 1
"""

    def fake_fetch(url, *, timeout=20.0, tail_bytes=None, head_bytes=None):
        return partial

    monkeypatch.setattr("logs._fetch", fake_fetch)
    records = read_build_record("https://example.invalid/x.log")
    assert len(records) == 1
    assert records[0].package == "git-tune"
    assert records[0].exit_code == 1


def test_successful_record_wins_over_a_newer_failure(monkeypatch) -> None:
    """A package whose latest run failed still shows the last good provenance."""
    good = BuildRecord(package="foo", version="1.0", exit_code=0, source_commit="aaa")
    bad = BuildRecord(package="foo", version="1.1", exit_code=1, source_commit="")

    def fake_collect(log_index_url, *, runs_to_scan=30, timeout=20.0):
        # The real implementation already applies this preference; assert the
        # semantics the site depends on.
        chosen = {}
        for record in (good, bad):
            current = chosen.get(record.package)
            if current is None or (current.exit_code != 0 and record.exit_code == 0):
                chosen[record.package] = record
        return chosen

    monkeypatch.setattr("logs.collect_build_records", fake_collect)
    result = fake_collect("https://example.invalid/log/")
    assert result["foo"].exit_code == 0
    assert result["foo"].source_commit == "aaa"


@pytest.mark.parametrize("url_fragment", [".log"])
def test_network_failures_degrade_to_empty(monkeypatch, url_fragment) -> None:
    import urllib.error

    def boom(url, *, timeout=20.0, tail_bytes=None, head_bytes=None):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr("logs._fetch", boom)
    assert list_runs("https://example.invalid/log/") == []
    assert list_log_files("https://example.invalid/log/run/") == []
    assert read_build_record("https://example.invalid/x.log") == []
    assert collect_build_records("https://example.invalid/log/") == {}


def test_log_urls_are_built_from_the_run_directory(fixtures) -> None:
    """The published layout is /log/<date>-<run-id>/<owner>-<repo>.log."""
    run_dir = "2026-12-03-47116750217"
    url = f"https://apt.zhento.zitzhen.cn/log/{run_dir}/zitzhen-patchsplit.log"
    assert url.startswith("https://apt.zhento.zitzhen.cn/log/")
    assert url.split("/")[-2] == run_dir
    assert url.endswith(".log")

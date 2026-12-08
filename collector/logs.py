"""Map published packages back to the CI run that built them.

Every publish run archives one log per package at::

    https://apt.zhento.zitzhen.cn/log/<date>-<run-id>/<owner>-<repo>.log

The log starts with the upstream URL, the requested ref, the workflow commit and
a link to the Actions run, and ends with the commit that was actually packaged
plus the exit status. That is enough to show real provenance on a package page
("built from commit 98849f0, see run") instead of just a version string.

This is strictly best-effort: if the log index is unreachable, renamed, or does
not mention a package, the site simply omits the provenance block. Nothing here
is allowed to fail a build.
"""

from __future__ import annotations

import gzip
import io
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field

USER_AGENT = "packages.zhento.zitzhen.cn collector (+https://packages.zhento.zitzhen.cn)"

# Any of these means the resulting .deb has a name we can attribute.
_BUILT_RE = re.compile(
    r"Built\s+(?P<name>[A-Za-z0-9][A-Za-z0-9+.-]*?)_(?P<version>[^\s_]+)_(?P<arch>[A-Za-z0-9]+)\.deb"
)
_BUILDING_RE = re.compile(
    r"dpkg-deb:\s+building package\s+'(?P<name>[^']+)'"
)
_HEADER_FIELD_RE = re.compile(r"^(?P<key>[a-z]+)\s*:\s*(?P<value>.*)$")
_RUN_DIR_RE = re.compile(r'href="(?P<name>\d{4}-\d{2}-\d{2}-\d+)/"')
_LOG_FILE_RE = re.compile(r'href="(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*\.log)"')


@dataclass
class BuildRecord:
    """Provenance for one package, as recovered from its build log."""

    package: str
    version: str
    upstream: str = ""
    requested_ref: str = ""
    workflow_commit: str = ""
    source_commit: str = ""
    run_url: str = ""
    started: str = ""
    finished: str = ""
    exit_code: int | None = None
    log_url: str = ""
    run_dir: str = ""


@dataclass
class LogIndex:
    """The parsed listing of archived runs under ``/log/``."""

    runs: list[str] = field(default_factory=list)

    @classmethod
    def from_html(cls, html: str) -> "LogIndex":
        return cls(runs=_RUN_DIR_RE.findall(html))


def _fetch(url: str, *, timeout: float = 20.0, tail_bytes: int | None = None,
           head_bytes: int | None = None) -> str:
    """Fetch a URL as text, optionally only a slice of it."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    if tail_bytes is not None:
        # The archive endpoint honours Range, so a 100 KB log costs 4 KB to
        # inspect. The footer we need is always at the very end.
        request.add_header("Range", f"bytes=-{tail_bytes}")
    elif head_bytes is not None:
        request.add_header("Range", f"bytes=0-{head_bytes - 1}")

    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()

    # A Range response on a gzipped object would be meaningless; the log files
    # are served as plain text, so this is only a defensive check.
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)
        except OSError:
            pass

    return raw.decode("utf-8", errors="replace")


def list_runs(log_index_url: str, limit: int = 30, *, timeout: float = 20.0) -> list[str]:
    """Return the most recent run directories, newest first."""
    try:
        html = _fetch(log_index_url, timeout=timeout)
    except (urllib.error.URLError, OSError, TimeoutError):
        return []
    runs = LogIndex.from_html(html).runs
    # Directory names are ISO date + numeric run id, so lexicographic order is
    # chronological for the date part; sort explicitly to be safe.
    runs.sort(reverse=True)
    return runs[:limit]


def list_log_files(run_url: str, *, timeout: float = 20.0) -> list[str]:
    """Return the ``.log`` files inside one run directory."""
    try:
        html = _fetch(run_url, timeout=timeout)
    except (urllib.error.URLError, OSError, TimeoutError):
        return []
    seen: list[str] = []
    for name in _LOG_FILE_RE.findall(html):
        if name not in seen:
            seen.append(name)
    return seen


def _parse_header(text: str) -> dict[str, str]:
    """Read the ``key : value`` block at the top of a log."""
    header: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("-" * 10):
            break
        match = _HEADER_FIELD_RE.match(line.strip())
        if match:
            header[match.group("key")] = match.group("value").strip()
    return header


def _parse_footer(text: str) -> dict[str, str]:
    """Read the summary block at the bottom of a log."""
    footer: dict[str, str] = {}
    for line in text.splitlines():
        match = _HEADER_FIELD_RE.match(line.strip())
        if match and match.group("key") in {"ref", "source", "finished", "exit"}:
            footer[match.group("key")] = match.group("value").strip()
    return footer


def read_build_record(log_url: str, run_dir: str = "", *, timeout: float = 20.0) -> list[BuildRecord]:
    """Parse one log into the package(s) it produced.

    A log with ``exit: 0`` and a single ``Built`` line yields one record. A log
    that failed, or that built several binaries, yields what it can: failed
    builds are still reported so a package page can say "last build failed"
    rather than silently showing nothing.
    """
    try:
        head = _fetch(log_url, timeout=timeout, head_bytes=2048)
        tail = _fetch(log_url, timeout=timeout, tail_bytes=8192)
    except (urllib.error.URLError, OSError, TimeoutError):
        return []

    header = _parse_header(head)
    footer = _parse_footer(tail)

    # The tail started mid-file, so its first line may be truncated. Only the
    # fields we regex out of it matter, and they are whole lines in practice.
    exit_code: int | None = None
    if "exit" in footer:
        try:
            exit_code = int(footer["exit"].split()[0])
        except (ValueError, IndexError):
            exit_code = None

    built = list(_BUILT_RE.finditer(tail))
    if not built:
        # Fall back to the "building package" lines, which appear for every
        # binary even when the run failed later.
        built_names = _BUILDING_RE.findall(tail)
        if not built_names:
            return []
        return [
            BuildRecord(
                package=name,
                version="",
                upstream=header.get("upstream", ""),
                requested_ref=header.get("request", ""),
                workflow_commit=header.get("commit", ""),
                source_commit=footer.get("source", ""),
                run_url=header.get("run", ""),
                started=header.get("started", ""),
                finished=footer.get("finished", ""),
                exit_code=exit_code,
                log_url=log_url,
                run_dir=run_dir,
            )
            for name in dict.fromkeys(built_names)
        ]

    records: list[BuildRecord] = []
    for match in built:
        records.append(
            BuildRecord(
                package=match.group("name"),
                version=match.group("version"),
                upstream=header.get("upstream", ""),
                requested_ref=header.get("request", ""),
                workflow_commit=header.get("commit", ""),
                source_commit=footer.get("source", ""),
                run_url=header.get("run", ""),
                started=header.get("started", ""),
                finished=footer.get("finished", ""),
                exit_code=exit_code,
                log_url=log_url,
                run_dir=run_dir,
            )
        )
    return records


def collect_build_records(
    log_index_url: str,
    *,
    runs_to_scan: int = 30,
    timeout: float = 20.0,
) -> dict[str, BuildRecord]:
    """Scan recent runs and return the newest successful record per package.

    Scanning stops early once a package has a successful record, because runs
    are visited newest-first: the first hit is the current state of that package.
    """
    by_package: dict[str, BuildRecord] = {}
    successful: set[str] = set()

    runs = list_runs(log_index_url, limit=runs_to_scan, timeout=timeout)
    for run_name in runs:
        run_url = f"{log_index_url.rstrip('/')}/{run_name}/"
        log_files = list_log_files(run_url, timeout=timeout)
        for log_name in log_files:
            log_url = f"{run_url}{log_name}"
            for record in read_build_record(log_url, run_dir=run_name, timeout=timeout):
                package = record.package
                if package in successful:
                    continue
                current = by_package.get(package)
                # Prefer a successful build; within the same status, keep the
                # newest run (which is the first one seen for this package).
                if current is None:
                    by_package[package] = record
                elif current.exit_code not in (0, None) and record.exit_code == 0:
                    by_package[package] = record
                if record.exit_code == 0:
                    successful.add(package)

        # Stop once every log file we saw has a successful record. There is no
        # cheap upper bound on packages, so this is just an early exit for the
        # common case of one recent run covering everything.
        if len(successful) > 0 and len(successful) >= len(by_package) and len(runs) > 1:
            # A single fully successful run normally supplies every package;
            # keep scanning only while older runs still add new packages.
            if len(successful) >= 8:
                break

    return by_package

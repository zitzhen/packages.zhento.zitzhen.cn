#!/usr/bin/env python3
"""Collect apt repository metadata into the JSON the site is built from.

The site is a pure static build: nothing is fetched from the browser. This
script is the only thing that touches the network, and it runs in CI (or
locally) before ``astro build``.

What it produces under ``--out``::

    packages.json                 summary of every package (list, search, tables)
    details/<source>/<name>.json  file list, changelog, long description
    meta.json                     when and from where the data was collected

Design notes
------------
* ``Packages`` is authoritative for names, versions, checksums and relations.
  The ``.deb`` is consulted only for things the index does not carry: the file
  list and the changelog. Control fields read from the ``.deb`` override the
  index where they overlap, because the archive is what users download.
* Output is deterministic: sorted keys, sorted package order, and no timestamps
  except ``generatedAt``. Re-running on unchanged input must produce a byte
  identical ``packages.json`` or the git diff becomes noise.
* A single unreadable package degrades that package (``filesStatus``), it never
  aborts the run. Only a broken repository layout is fatal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from control import PackageEntry, ReleaseInfo, build_entry, parse_stanzas  # noqa: E402
from debfile import (  # noqa: E402
    DpkgMissingError,
    ensure_tools,
    is_readable,
    list_files,
    read_changelog,
)
from debversion import DebVersion  # noqa: E402
from logs import BuildRecord, collect_build_records  # noqa: E402

USER_AGENT = "packages.zhento.zitzhen.cn collector (+https://packages.zhento.zitzhen.cn)"
RETRY_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0
DOWNLOAD_TIMEOUT = 120.0


class CollectError(RuntimeError):
    """A fatal problem with the source repository."""


# ---------------------------------------------------------------------------
# Networking
# ---------------------------------------------------------------------------


def _urlopen(url: str, timeout: float, range_header: str | None = None) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if range_header:
        request.add_header("Range", range_header)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_text(url: str, timeout: float = 30.0, attempts: int = RETRY_ATTEMPTS) -> str:
    """Fetch a text document, retrying transient failures."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return _urlopen(url, timeout).decode("utf-8", errors="replace")
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            last_error = error
            if attempt < attempts:
                time.sleep(RETRY_DELAY_SECONDS * attempt)
    raise CollectError(f"failed to fetch {url}: {last_error}")


def download_deb(url: str, destination: Path, expected_sha256: str) -> bool:
    """Download a package, verifying its checksum.

    Returns ``True`` on success. A mismatch is retried once (the archive may
    have been replaced mid-run) and then reported so the package can be marked
    as degraded instead of publishing wrong data.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            data = _urlopen(url, DOWNLOAD_TIMEOUT)
        except (urllib.error.URLError, OSError, TimeoutError):
            if attempt == RETRY_ATTEMPTS:
                return False
            time.sleep(RETRY_DELAY_SECONDS * attempt)
            continue

        if expected_sha256:
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected_sha256:
                if attempt == RETRY_ATTEMPTS:
                    return False
                time.sleep(RETRY_DELAY_SECONDS * attempt)
                continue

        # Write atomically: a half-written .deb would poison the cache.
        handle = tempfile.NamedTemporaryFile(
            dir=destination.parent, delete=False, prefix=".partial-"
        )
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            handle.close()
        os.replace(handle.name, destination)
        return True

    return False


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


class DebCache:
    """Content-addressed cache so re-runs do not re-download 27 MB of packages."""

    def __init__(self, root: Path, source_url: str) -> None:
        self.root = root
        self.source_url = source_url.rstrip("/")
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, sha256: str, filename: str) -> Path:
        if sha256:
            return self.root / sha256[:2] / f"{sha256}.deb"
        # Without a checksum, fall back to the filename so the cache still works.
        safe = filename.replace("/", "_")
        return self.root / "_nohash" / safe

    def get(self, entry: PackageEntry) -> Path | None:
        path = self.path_for(entry.sha256, entry.filename)
        if path.is_file() and path.stat().st_size > 0:
            if not entry.sha256 or self._verify(path, entry.sha256):
                return path
            # Corrupt cache entry: drop it and re-download.
            path.unlink(missing_ok=True)
        return None

    @staticmethod
    def _verify(path: Path, expected: str) -> bool:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest() == expected

    def fetch(self, entry: PackageEntry) -> Path | None:
        cached = self.get(entry)
        if cached is not None:
            return cached

        url = f"{self.source_url}/{entry.filename.lstrip('/')}"
        destination = self.path_for(entry.sha256, entry.filename)
        if download_deb(url, destination, entry.sha256):
            return destination
        return None


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------


@dataclass
class SourceConfig:
    id: str
    url: str
    label: str
    suite: str
    component: str
    arch: str
    origin: str = ""
    logIndex: str = ""
    logRunsToScan: int = 30
    enabled: bool = True
    # Where the repository is maintained. The manifest is the list of upstream
    # projects the publish workflow builds; the site links both so a reader can
    # go from a package to the repository that produced it.
    sourceRepository: str = ""
    softwareList: str = ""


def read_config(path: Path) -> tuple[dict, list[SourceConfig]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    site = raw.get("site", {})
    sources = [SourceConfig(**item) for item in raw.get("sources", []) if item.get("enabled")]
    if not sources:
        raise CollectError(f"no enabled sources in {path}")
    return site, sources


def load_release(source: SourceConfig) -> tuple[ReleaseInfo, str]:
    """Fetch and validate ``Release``; the suite layout must match the config."""
    url = f"{source.url.rstrip('/')}/dists/{source.suite}/Release"
    text = fetch_text(url)
    info = ReleaseInfo.from_text(text)

    if info.architectures and source.arch not in info.architectures:
        raise CollectError(
            f"{source.id}: architecture {source.arch!r} not in Release "
            f"Architectures {info.architectures}"
        )
    if info.components and source.component not in info.components:
        raise CollectError(
            f"{source.id}: component {source.component!r} not in Release "
            f"Components {info.components}"
        )
    if info.suite and info.suite != source.suite:
        raise CollectError(
            f"{source.id}: Release Suite is {info.suite!r}, config says {source.suite!r}"
        )
    return info, text


def load_packages(source: SourceConfig) -> tuple[list[PackageEntry], str]:
    """Fetch and parse ``Packages``, keeping the newest version of each name."""
    url = (
        f"{source.url.rstrip('/')}/dists/{source.suite}/{source.component}"
        f"/binary-{source.arch}/Packages"
    )
    text = fetch_text(url, timeout=60.0)
    stanzas = parse_stanzas(text)

    best: dict[str, PackageEntry] = {}
    for stanza in stanzas:
        entry = build_entry(stanza)
        if not entry.name or not entry.version:
            continue
        current = best.get(entry.name)
        if current is None or DebVersion(entry.version) > DebVersion(current.version):
            best[entry.name] = entry

    if not best:
        raise CollectError(f"{source.id}: Packages index listed no packages")

    return [best[name] for name in sorted(best)], text


# ---------------------------------------------------------------------------
# Output assembly
# ---------------------------------------------------------------------------


def describe_details(entry: PackageEntry, deb_path: Path | None) -> dict:
    """Build the per-package detail document (file list + changelog)."""
    if deb_path is None or not is_readable(str(deb_path)):
        return {
            "name": entry.name,
            "version": entry.version,
            "longDescription": entry.long_description,
            "filesStatus": "unavailable",
            "files": [],
            "changelog": {"status": "unavailable", "path": None, "text": "", "truncated": False},
        }

    files = list_files(str(deb_path))
    changelog = read_changelog(str(deb_path), entry.name)

    return {
        "name": entry.name,
        "version": entry.version,
        "longDescription": entry.long_description,
        "filesStatus": "ok" if files else "unavailable",
        "files": [
            {
                "path": item.path,
                "type": "d" if item.is_dir else ("l" if item.is_link else "f"),
                "mode": item.mode,
                "size": item.size,
                "linkTarget": item.link_target,
            }
            for item in files
        ],
        "changelog": {
            "status": changelog.status,
            "path": changelog.path,
            "text": changelog.text,
            "truncated": changelog.truncated,
        },
    }


def build_package_record(
    entry: PackageEntry,
    source: SourceConfig,
    details: dict,
    build: BuildRecord | None,
) -> dict:
    """Combine index metadata, archive metadata and provenance into one record."""
    record = {
        "source": source.id,
        # The URL scheme is /<suite>/<pkg>/, so the suite travels with the record
        # instead of being looked up from the source on every page.
        "suite": source.suite,
        "name": entry.name,
        "version": entry.version,
        "architecture": entry.architecture,
        "section": entry.section,
        "priority": entry.priority,
        "maintainer": entry.maintainer,
        "homepage": entry.homepage,
        "sourcePackage": entry.source_package,
        "multiArch": entry.multi_arch,
        "essential": entry.essential,
        "installedSizeKb": entry.installed_size_kb,
        "debBytes": entry.deb_bytes,
        "filename": entry.filename,
        "sha256": entry.sha256,
        "shortDescription": entry.short_description,
        "depends": entry.relations.get("Depends", []),
        "preDepends": entry.relations.get("Pre-Depends", []),
        "recommends": entry.relations.get("Recommends", []),
        "suggests": entry.relations.get("Suggests", []),
        "breaks": entry.relations.get("Breaks", []),
        "replaces": entry.relations.get("Replaces", []),
        "provides": entry.relations.get("Provides", []),
        "conflicts": entry.relations.get("Conflicts", []),
        "filesCount": len(details["files"]),
        "filesStatus": details["filesStatus"],
        "changelogStatus": details["changelog"]["status"],
        "build": (
            {
                "upstream": build.upstream or None,
                "ref": build.requested_ref or None,
                "commit": build.source_commit or None,
                "runUrl": build.run_url or None,
                "finishedAt": build.finished or None,
                "exitCode": build.exit_code,
                "logUrl": build.log_url or None,
            }
            if build is not None
            else None
        ),
    }
    return record


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


def write_details(out_root: Path, source_id: str, details: dict) -> None:
    write_json(out_root / "details" / source_id / f"{details['name']}.json", details)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def collect(
    config_path: Path,
    out_root: Path,
    cache_root: Path,
    *,
    allow_stale: bool = False,
    skip_logs: bool = False,
    keep_cache: bool = False,
) -> int:
    ensure_tools()
    site, sources = read_config(config_path)

    if out_root.exists():
        shutil.rmtree(out_root)
    out_root.mkdir(parents=True, exist_ok=True)

    all_packages: list[dict] = []
    source_records: list[dict] = []
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for source in sources:
        print(f"[{source.id}] reading {source.url}", file=sys.stderr)

        try:
            release, release_text = load_release(source)
            packages, packages_text = load_packages(source)
        except CollectError as error:
            if allow_stale and (out_root / "packages.json").exists():
                print(f"[{source.id}] WARNING: {error}; reusing previous data", file=sys.stderr)
                continue
            raise

        cache = DebCache(cache_root / source.id, source.url)

        builds: dict[str, BuildRecord] = {}
        if source.logIndex and not skip_logs:
            print(f"[{source.id}] scanning build logs", file=sys.stderr)
            try:
                builds = collect_build_records(
                    source.logIndex, runs_to_scan=source.logRunsToScan
                )
                print(f"[{source.id}] provenance found for {len(builds)} package(s)", file=sys.stderr)
            except Exception as error:  # noqa: BLE001 - provenance is optional
                print(f"[{source.id}] WARNING: build logs unavailable ({error})", file=sys.stderr)

        for entry in packages:
            print(f"[{source.id}] {entry.name} {entry.version}", file=sys.stderr)
            deb_path = cache.fetch(entry)
            if deb_path is None:
                print(f"[{source.id}]   WARNING: could not fetch {entry.filename}", file=sys.stderr)

            details = describe_details(entry, deb_path)
            write_details(out_root, source.id, details)

            record = build_package_record(entry, source, details, builds.get(entry.name))
            all_packages.append(record)

        source_records.append(
            {
                "id": source.id,
                "url": source.url,
                "label": source.label,
                "suite": source.suite,
                "component": source.component,
                "arch": source.arch,
                "sourceRepository": source.sourceRepository,
                "softwareList": source.softwareList,
                "release": {
                    "origin": release.origin,
                    "label": release.label,
                    "codename": release.codename,
                    "date": release.date,
                    "description": release.description,
                    "indexSha256": hashlib.sha256(packages_text.encode()).hexdigest(),
                    "releaseSha256": hashlib.sha256(release_text.encode()).hexdigest(),
                },
            }
        )

    if not all_packages:
        raise CollectError("no packages collected; refusing to write an empty site")

    # Stable ordering: by source, then name. Consumers rely on this.
    all_packages.sort(key=lambda item: (item["source"], item["name"]))

    write_json(
        out_root / "packages.json",
        {
            "generatedAt": generated_at,
            "site": {
                "title": site.get("title", "Packages"),
                "baseUrl": site.get("baseUrl", ""),
                "locale": site.get("locale", "en"),
            },
            "sources": source_records,
            "packages": all_packages,
        },
    )

    print(
        f"collected {len(all_packages)} package(s) from {len(source_records)} source(s) "
        f"into {out_root}",
        file=sys.stderr,
    )
    return len(all_packages)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/sources.json", type=Path)
    parser.add_argument("--out", default="data", type=Path)
    parser.add_argument(
        "--cache",
        default=None,
        type=Path,
        help="download cache (default: <out>/.cache, ignored by git)",
    )
    parser.add_argument(
        "--allow-stale",
        action="store_true",
        help="keep the previous output instead of failing when a source is down",
    )
    parser.add_argument("--skip-logs", action="store_true", help="do not fetch build logs")
    parser.add_argument("--keep-cache", action="store_true", help="retain downloaded .debs")
    args = parser.parse_args(argv)

    cache_root = args.cache or (args.out / ".cache")

    try:
        count = collect(
            args.config,
            args.out,
            cache_root,
            allow_stale=args.allow_stale,
            skip_logs=args.skip_logs,
            keep_cache=args.keep_cache,
        )
    except (CollectError, DpkgMissingError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    return 0 if count > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

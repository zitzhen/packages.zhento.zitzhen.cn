# Data schema

The collector writes three things, and the site reads nothing else. This file is
the contract between them; changing a field here means changing both sides.

```
data/
├── packages.json                 every package, for listings and search
├── details/<source>/<name>.json  one document per package: files + changelog
└── meta.json                     not written; provenance lives in packages.json
```

## `packages.json`

```jsonc
{
  "generatedAt": "2026-12-08T14:14:13Z",
  "site": { "title": "zhento Software Source", "baseUrl": "…", "locale": "en" },
  "sources": [
    {
      "id": "zhento",
      "url": "https://apt.zhento.zitzhen.cn",
      "label": "zhento Software Source",
      "suite": "stable",
      "component": "main",
      "arch": "amd64",
      "sourceRepository": "https://github.com/zitzhen/zhento-Software-Source",
      "softwareList": "https://github.com/zitzhen/zhento-Software-Source/blob/main/Software.list",
      "release": {
        "origin": "ZIT Studio",
        "label": "zhento-Software-Source",
        "codename": "stable",
        "date": "Thu, 03 Dec 2026 13:41:50 +0000",
        "description": "zhento-Software-Source packages",
        "indexSha256": "…",     // digest of the Packages index that was read
        "releaseSha256": "…"    // digest of the Release file
      }
    }
  ],
  "packages": [ /* PackageRecord, below */ ]
}
```

### `PackageRecord`

| Field | Type | Meaning |
|---|---|---|
| `source` | string | Which `sources.json` entry this came from |
| `suite` | string | Suite the package is published in; also the URL segment |
| `name` | string | Debian package name |
| `version` | string | Verbatim version, including any epoch (`2:1.0.1`) |
| `architecture` | string | Usually `amd64` |
| `section` | string | Debian section, used for the browse pages |
| `priority` | string | Debian priority |
| `maintainer` | string | As written in the archive |
| `homepage` | string \| null | Absent for some packages |
| `sourcePackage` | string \| null | The `Source` field; absent for most |
| `multiArch` | string \| null | e.g. `foreign` |
| `essential` | boolean | |
| `installedSizeKb` | number | Debians `Installed-Size`, in kilobytes |
| `debBytes` | number | Exact size of the `.deb` |
| `filename` | string | Path under the repository root (`pool/main/…`) |
| `sha256` | string | Digest from the index, verified against the download |
| `shortDescription` | string | First line of `Description` |
| `depends`, `preDepends`, `recommends`, `suggests`, `breaks`, `replaces`, `provides`, `conflicts` | string[] | Raw relation entries; `a \| b` means either satisfies |
| `filesCount` | number | Number of entries in the detail document |
| `filesStatus` | `ok` \| `unavailable` | `unavailable` means the `.deb` could not be read |
| `changelogStatus` | `ok` \| `missing` \| `truncated` \| `unavailable` | |
| `build` | object \| null | Provenance; `null` when no log mentioned the package |

### `build`

| Field | Type | Meaning |
|---|---|---|
| `upstream` | string \| null | Upstream GitHub repository |
| `ref` | string \| null | The ref that was requested (`(default branch)`, `tag=v1.0`) |
| `commit` | string \| null | The commit that was actually packaged |
| `runUrl` | string \| null | Link to the CI run |
| `finishedAt` | string \| null | Timestamp from the log footer |
| `exitCode` | number \| null | `0` on success |
| `logUrl` | string \| null | The published build log |

## `details/<source>/<name>.json`

```jsonc
{
  "name": "ddm-sync",
  "version": "0.1.2-1",
  "longDescription": "…",          // plain text, blank line = paragraph
  "filesStatus": "ok",
  "files": [
    { "path": "/usr/bin/ddm-sync", "type": "f", "mode": "-rwxr-xr-x", "size": 47, "linkTarget": null }
  ],
  "changelog": {
    "status": "ok",
    "path": "usr/share/doc/ddm-sync/changelog.Debian.gz",
    "text": "…",
    "truncated": false
  }
}
```

`type` is `f` (file), `d` (directory) or `l` (symlink, with `linkTarget`).
`path` is absolute and never has a trailing slash.

## Rules the collector guarantees

1. **Deterministic output.** Keys are sorted, packages are ordered by
   `(source, name)`. The only field that changes between identical runs is
   `generatedAt`.
2. **Newest version wins.** If the index lists a name twice, the highest Debian
   version is published. Comparison follows `dpkg --compare-versions`, not string
   order, so `1.0~rc1` sorts before `1.0` and an epoch dominates.
3. **A package never blocks the rest.** An unreadable or missing `.deb` marks that
   package `unavailable`; every other package is still published.
4. **Plain text only.** No field contains HTML. The site escapes on output and
   never injects archive data as markup.
5. **Changelogs are bounded.** 256 KB and 2000 lines; anything larger is truncated
   and flagged.

# packages.zhento.zitzhen.cn

A browsable front end for the apt repository published by
[zhento-Software-Source](https://github.com/zitzhen/zhento-Software-Source) at
<https://apt.zhento.zitzhen.cn>, in the spirit of packages.ubuntu.com: every
package gets a page with its metadata, dependencies, file list, changelog, and
the build it came from.

The site is fully static. Nothing is queried at request time, and there is no
server to run.

## How it works

```
apt.zhento.zitzhen.cn/dists/stable/main/binary-amd64/Packages
        │
        ├─→ collector/collect.py ──→ data/packages.json
        │            │            └─→ data/details/<source>/<name>.json
        │            └─→ downloads each .deb (checksum verified) to read the
        │                file list and changelog, which the index does not carry
        │
        └─→ /log/ ──→ build provenance (upstream, commit, Actions run)

astro build ──→ dist/ ──→ pagefind ──→ static hosting
```

The software source is maintained separately: `Software.list` in
[zhento-Software-Source](https://github.com/zitzhen/zhento-Software-Source) names
the upstream GitHub projects, and a manually triggered workflow builds an
`amd64` `.deb` from each one and publishes the signed indexes to the bucket
behind `apt.zhento.zitzhen.cn`. This site reads only what that workflow publishes.

Two design decisions follow from the repository's actual contents:

- **Package data is collected before the build, not in the browser.** Every
  package here is `data.tar.zst`, and `DecompressionStream("zstd")` is missing in
  Chrome and Safari. Reading a file list in the browser would mean downloading
  every package. On the build host, `dpkg-deb` does it in milliseconds.
- **Pages are data-driven, not content-driven.** One JSON document produces every
  package page, so a new package needs no new file and no new template.

## Requirements

- Node.js 22 or newer
- Python 3.11 or newer
- `dpkg-deb` (from `dpkg`; present on Debian, Ubuntu, and GitHub Actions runners)

## Local development

```bash
npm install
npm run collect      # fetch data from the repository (~1–3 minutes, cached)
npm run dev          # http://localhost:4321
```

`npm run collect` writes into `data/`, which is generated and git-ignored. Re-runs
reuse the download cache in `data/.cache`, so only new or changed packages are
fetched again.

## Build

```bash
npm run build        # astro build + pagefind
```

Additional checks, run in CI:

```bash
npm test                       # collector unit tests (offline)
python3 collector/validate.py data   # data schema and consistency
node scripts/check-budget.mjs  # page size and zero-JS budget
node scripts/check-links.mjs   # every internal link resolves
```

## Configuration

`config/sources.json` lists the apt repositories to publish. Each entry needs a
`url`, `suite`, `component` and `arch`; `sourceRepository` and `softwareList`
point a reader at the repository that maintains the archive and at its build
manifest. Set `"enabled": false` to skip a source without deleting its
configuration.

Adding a second repository needs no code change: the routes are already
`/<suite>/<package>/`, and every record carries its source.

## Deploying

The build output in `dist/` is plain static files. Any static host works; the
intended target is Cloudflare Pages:

- Build command: `npm run collect && npm run build`
- Output directory: `dist`
- `data/` must be regenerated on every deploy, because package versions change
  upstream.

Set the `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` repository secrets if
deploying from CI.

## Layout

| Path | What lives there |
|---|---|
| `collector/` | The data collector: index parsing, `.deb` reading, log parsing, validation |
| `config/sources.json` | Which apt repositories to publish, and where they are maintained |
| `docs/data-schema.md` | The JSON contract between the collector and the site |
| `src/lib/` | Data access, formatting, and all user-facing strings |
| `src/components/` | Reusable page pieces |
| `src/pages/` | Routes; `[suite]/[pkg]/` generates the package pages |
| `scripts/` | Build-time quality checks |

## Licence

AGPL-3.0-only, matching
[zhento-Software-Source](https://github.com/zitzhen/zhento-Software-Source), the
repository this site describes.

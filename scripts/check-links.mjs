#!/usr/bin/env node
/**
 * Verify every internal link points at a page that exists.
 *
 * A static site has no server to return 404 for a mistyped route, so a broken
 * internal link silently becomes a dead end. This walks the built HTML, resolves
 * each same-origin href against the output tree and reports misses.
 *
 * External links are only format-checked, never fetched: the build must not
 * depend on packages.ubuntu.com being reachable.
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';

const DIST = 'dist';
const ORIGIN = 'https://packages.zhento.zitzhen.cn';

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(path));
    else out.push(path);
  }
  return out;
}

/** Map a site path to the file a static host would serve. */
function resolveTarget(pathname) {
  const clean = pathname.split('#')[0].split('?')[0];
  const decoded = decodeURIComponent(clean);
  const base = join(DIST, decoded);

  const candidates = [
    base,
    join(base, 'index.html'),
    `${base}.html`,
  ];

  // Trailing-slash URLs resolve to `<dir>/index.html`.
  if (decoded.endsWith('/')) candidates.unshift(join(base, 'index.html'));

  for (const candidate of candidates) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  }
  return null;
}

const htmlFiles = walk(DIST).filter((f) => f.endsWith('.html'));
const missing = [];
let internalCount = 0;
let externalCount = 0;

for (const file of htmlFiles) {
  const html = readFileSync(file, 'utf8');
  const rel = relative(DIST, file);

  // Only anchors with an href; ignore the rest of the markup.
  for (const match of html.matchAll(/<a\b[^>]*\bhref="([^"]*)"/g)) {
    const href = match[1].trim();

    if (!href || href.startsWith('#') || href.startsWith('mailto:') || href.startsWith('tel:')) {
      continue;
    }

    if (href.startsWith('http://') || href.startsWith('https://')) {
      externalCount += 1;
      // Same-origin absolute URLs still have to resolve locally.
      if (href.startsWith(ORIGIN)) {
        const target = resolveTarget(new URL(href).pathname);
        if (!target) missing.push({ file: rel, href });
      }
      continue;
    }

    if (href.startsWith('/')) {
      internalCount += 1;
      if (!resolveTarget(href)) missing.push({ file: rel, href });
      continue;
    }

    // Relative link: resolve against the page's own directory.
    const target = resolveTarget(join('/', relative(DIST, resolve(DIST, file, '..')), href));
    internalCount += 1;
    if (!target) missing.push({ file: rel, href });
  }

  // Assets referenced from the head and body.
  for (const match of html.matchAll(/(?:src|href)="(\/_astro\/[^"]+)"/g)) {
    internalCount += 1;
    if (!resolveTarget(match[1])) missing.push({ file: rel, href: match[1] });
  }
}

if (missing.length > 0) {
  console.error(`Broken internal links (${missing.length}):`);
  for (const item of missing.slice(0, 25)) {
    console.error(`  - ${item.file} → ${item.href}`);
  }
  if (missing.length > 25) console.error(`  … and ${missing.length - 25} more`);
  process.exit(1);
}

console.log(
  `Link check passed: ${internalCount} internal links across ${htmlFiles.length} pages ` +
    `(${externalCount} external, not fetched)`,
);

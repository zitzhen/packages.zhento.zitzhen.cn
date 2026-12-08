/**
 * Data access for the package browser.
 *
 * All package data is produced by `collector/collect.py` before the build; this
 * module only reads it, indexes it, and hands it to pages. Nothing here talks to
 * the network, which is what keeps the site a pure static build.
 */

import { readFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';

/** One binary package, as written by the collector. */
export interface PackageRecord {
  source: string;
  /** The suite this package is published in, used to build its URL. */
  suite: string;
  name: string;
  version: string;
  architecture: string;
  section: string;
  priority: string;
  maintainer: string;
  homepage: string | null;
  sourcePackage: string | null;
  multiArch: string | null;
  essential: boolean;
  installedSizeKb: number;
  debBytes: number;
  filename: string;
  sha256: string;
  shortDescription: string;
  depends: string[];
  preDepends: string[];
  recommends: string[];
  suggests: string[];
  breaks: string[];
  replaces: string[];
  provides: string[];
  conflicts: string[];
  filesCount: number;
  filesStatus: 'ok' | 'unavailable';
  changelogStatus: 'ok' | 'missing' | 'truncated' | 'unavailable';
  build: BuildInfo | null;
}

/** Provenance recovered from the published build logs. */
export interface BuildInfo {
  upstream: string | null;
  ref: string | null;
  commit: string | null;
  runUrl: string | null;
  finishedAt: string | null;
  exitCode: number | null;
  logUrl: string | null;
}

/** One apt repository the site publishes. */
export interface SourceRecord {
  id: string;
  url: string;
  label: string;
  suite: string;
  component: string;
  arch: string;
  /** Where the apt repository is maintained (its own git repository). */
  sourceRepository?: string;
  /** The manifest listing the upstream projects that get built. */
  softwareList?: string;
  release: {
    origin: string;
    label: string;
    codename: string;
    date: string;
    description: string;
    indexSha256: string;
    releaseSha256: string;
  };
}

/** The generated summary document. */
export interface Summary {
  generatedAt: string;
  site: { title: string; baseUrl: string; locale: string };
  sources: SourceRecord[];
  packages: PackageRecord[];
}

/** A single entry from a package's file list. */
export interface FileEntry {
  path: string;
  type: 'f' | 'd' | 'l';
  mode: string;
  size: number;
  linkTarget: string | null;
}

/** A package's detail document. */
export interface PackageDetail {
  name: string;
  version: string;
  longDescription: string;
  filesStatus: 'ok' | 'unavailable';
  files: FileEntry[];
  changelog: {
    status: 'ok' | 'missing' | 'truncated' | 'unavailable';
    path: string | null;
    text: string;
    truncated: boolean;
  };
}

const DATA_DIR = join(process.cwd(), 'data');

function readJson<T>(path: string): T {
  return JSON.parse(readFileSync(path, 'utf8')) as T;
}

let cachedSummary: Summary | null = null;

/** Read `data/packages.json`, with a message that explains how to create it. */
export function loadSummary(): Summary {
  if (cachedSummary) return cachedSummary;

  const path = join(DATA_DIR, 'packages.json');
  if (!existsSync(path)) {
    throw new Error(
      `Missing ${path}.\n` +
        `Run \`npm run collect\` first: it reads the apt repository and writes the ` +
        `data the site is built from.`,
    );
  }

  cachedSummary = readJson<Summary>(path);
  return cachedSummary;
}

/** Read one package's detail document. */
export function loadDetail(sourceId: string, name: string): PackageDetail {
  const path = join(DATA_DIR, 'details', sourceId, `${name}.json`);
  if (!existsSync(path)) {
    throw new Error(`Missing detail document for ${name} at ${path}`);
  }
  return readJson<PackageDetail>(path);
}

/** True when a detail document exists, so pages can be skipped rather than fail. */
export function hasDetail(sourceId: string, name: string): boolean {
  return existsSync(join(DATA_DIR, 'details', sourceId, `${name}.json`));
}

/** Every package, in the stable order the collector wrote. */
export function allPackages(): PackageRecord[] {
  return loadSummary().packages;
}

/** Look up a package by name, ignoring which source it came from. */
export function findPackage(name: string): PackageRecord | undefined {
  return allPackages().find((pkg) => pkg.name === name);
}

/**
 * A set of every package name the site publishes.
 *
 * Used to decide whether a dependency becomes an internal link or an external
 * one. Dependencies on other distributions' packages (`libc6`, `libqt5gui5t64`)
 * are the common case here, so the answer is usually "external".
 */
export function knownNames(): Set<string> {
  return new Set(allPackages().map((pkg) => pkg.name));
}

/** Packages grouped by their `Section` field, both levels sorted by name. */
export function bySection(): Map<string, PackageRecord[]> {
  const groups = new Map<string, PackageRecord[]>();
  for (const pkg of allPackages()) {
    const section = pkg.section || 'misc';
    const bucket = groups.get(section);
    if (bucket) bucket.push(pkg);
    else groups.set(section, [pkg]);
  }

  for (const bucket of groups.values()) {
    bucket.sort((a, b) => a.name.localeCompare(b.name));
  }
  return new Map([...groups.entries()].sort(([a], [b]) => a.localeCompare(b)));
}

/** The source the pages are generated under (the site publishes one for now). */
export function primarySource(): SourceRecord {
  const sources = loadSummary().sources;
  if (!sources.length) throw new Error('packages.json lists no sources');
  return sources[0];
}

/** Every source, for the "about" page and the sitemap. */
export function allSources(): SourceRecord[] {
  return loadSummary().sources;
}

/** Totals shown on the home page. */
export function totals(): { packages: number; bytes: number; sections: number } {
  const packages = allPackages();
  return {
    packages: packages.length,
    bytes: packages.reduce((sum, pkg) => sum + pkg.debBytes, 0),
    sections: new Set(packages.map((pkg) => pkg.section || 'misc')).size,
  };
}

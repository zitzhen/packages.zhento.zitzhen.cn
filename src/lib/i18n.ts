/**
 * All user-facing strings.
 *
 * The package metadata itself is English (maintainers and descriptions come from
 * the archive), so the interface is English too; keeping the strings in one file
 * means a translation is one new object rather than a search through templates.
 */

export const strings = {
  siteName: 'zhento Software Source',
  tagline: 'Browse the packages published by the zhento Software Source',

  nav: {
    home: 'Home',
    allPackages: 'All packages',
    browse: 'Browse',
    search: 'Search',
    install: 'Install',
    about: 'About',
  },

  searchPlaceholder: 'Search packages…',
  search: 'Search',
  searchTitle: 'Search packages',
  searchPrompt: 'Enter a package name, a description, or part of a file path.',
  searchNoResults: 'No packages matched.',
  searchResultsFor: 'Results for',

  home: {
    title: 'zhento Software Source',
    lede:
      'Every package published by this apt repository, with its dependencies, ' +
      'file list, changelog and the build it came from.',
    addRepository: 'Add this repository',
    viewAll: 'View all packages',
    browseBySection: 'Browse by section',
    recentlyBuilt: 'Recently built',
  },

  package: {
    details: 'Package details',
    version: 'Version',
    architecture: 'Architecture',
    section: 'Section',
    priority: 'Priority',
    maintainer: 'Maintainer',
    homepage: 'Homepage',
    sourcePackage: 'Source package',
    multiArch: 'Multi-Arch',
    installedSize: 'Installed size',
    downloadSize: 'Download size',
    filename: 'Filename',
    checksum: 'SHA256',
    depends: 'Depends',
    preDepends: 'Pre-Depends',
    recommends: 'Recommends',
    suggests: 'Suggests',
    breaks: 'Breaks',
    replaces: 'Replaces',
    provides: 'Provides',
    conflicts: 'Conflicts',
    noDependencies: 'None',
    download: 'Download',
    fileList: 'File list',
    changelog: 'Changelog',
    buildProvenance: 'Build provenance',
    upstream: 'Upstream',
    builtFrom: 'Built from commit',
    buildRun: 'Build run',
    buildLog: 'Build log',
    finished: 'Finished',
    buildFailed: 'The most recent build of this package did not succeed.',
    filesUnavailable:
      'The file list for this package could not be read. The package itself is ' +
      'still installable.',
    changelogMissing: 'This package does not ship a changelog.',
    changelogTruncated: 'This changelog was truncated for display.',
    notInRepository: 'not in this repository',
  },

  files: {
    title: 'File list',
    empty: 'This package contains no files.',
    count: 'files',
    size: 'Size',
    symlinkTo: '→',
  },

  install: {
    title: 'Install packages',
    lede: 'These packages are served over HTTPS from this repository. No extra ' +
      'tooling is required.',
    step1: 'Import the signing key',
    step2: 'Add the repository',
    step3: 'Update and install',
    keyNote:
      'The key is what lets apt verify that a package really came from this ' +
      'repository. Add it once per machine.',
    copy: 'Copy',
    copied: 'Copied',
  },

  about: {
    title: 'About this repository',
  },

  misc: {
    packages: 'packages',
    package: 'package',
    sections: 'sections',
    totalSize: 'total',
    generated: 'Data collected',
    source: 'Source',
    suite: 'Suite',
    component: 'Component',
    architecture: 'Architecture',
    origin: 'Origin',
    label: 'Label',
    releaseDate: 'Release date',
    repository: 'Repository',
    notFoundTitle: 'Page not found',
    notFoundBody: 'The package or page you were looking for does not exist.',
    backHome: 'Go to the package list',
  },
} as const;

/** Format a count with its noun. */
export function countOf(count: number, noun: string): string {
  return `${count} ${noun}`;
}

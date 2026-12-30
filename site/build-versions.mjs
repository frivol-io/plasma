// Builds the versioned docs: this checkout as "latest" in .vitepress/dist, plus one build
// per release tag (v*) in .vitepress/dist/<tag>. The docs workflow runs this on every push
// to main and every v* tag, so each tag publishes its docs automatically.
//
//   node site/build-versions.mjs
//
// Every build reads the same versions manifest, which this script regenerates from the git
// tags, so the versions dropdown in the nav is identical on every version. Each version
// also gets the Sphinx API reference (docs/_build/html) copied into its output, the same
// files site/add-api.sh copies for a single-version build. Run the docs hooks first
// (`just docs`) so docs/_build/html exists for "latest"; for tags the script runs
// `uv run sphinx-build` in the tag's own worktree.
import { execFileSync } from 'node:child_process'
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const site = dirname(fileURLToPath(import.meta.url))
const root = resolve(site, '..')
const dist = join(site, '.vitepress', 'dist')
const base = '/plasma/'

const run = (cmd, args, options = {}) =>
  execFileSync(cmd, args, { stdio: 'inherit', ...options })
const git = (args) => execFileSync('git', args, { cwd: root, encoding: 'utf8' })

// Newest first, so the dropdown lists the latest release on top after "latest".
const tags = git(['tag', '--list', 'v*', '--sort=-v:refname']).trim().split('\n').filter(Boolean)

const manifest = {
  default: 'latest',
  versions: [
    { label: 'latest', path: '/' },
    ...tags.map((tag) => ({ label: tag, path: `/${tag}/` })),
  ],
}
const manifestJson = JSON.stringify(manifest, null, 2) + '\n'

// The same files site/add-api.sh copies into a built site.
const apiFiles = [
  'api',
  '_static',
  '_sources',
  'objects.inv',
  'genindex.html',
  'py-modindex.html',
  'search.html',
  'searchindex.js',
]

function ensureNodeModules(dir) {
  if (existsSync(join(dir, 'node_modules'))) return
  const sameLock =
    existsSync(join(site, 'node_modules')) &&
    readFileSync(join(dir, 'package-lock.json')).equals(readFileSync(join(site, 'package-lock.json')))
  if (sameLock) {
    cpSync(join(site, 'node_modules'), join(dir, 'node_modules'), { recursive: true })
  } else {
    run('npm', ['ci', '--no-audit', '--no-fund', '--loglevel=error'], { cwd: dir })
  }
}

// The Python API reference is Sphinx output; build it if it is not there yet.
function addApi(repoDir, outDir) {
  const html = join(repoDir, 'docs', '_build', 'html')
  if (!existsSync(join(html, 'api'))) {
    try {
      run('uv', ['run', '--locked', 'sphinx-build', '-q', 'docs', 'docs/_build/html'], { cwd: repoDir })
    } catch {
      console.warn(`warning: no Sphinx build in ${repoDir}; ${outDir} gets no Python API reference`)
      return
    }
  }
  for (const name of apiFiles) {
    cpSync(join(html, name), join(outDir, name), { recursive: true, force: true })
  }
}

function buildSite(siteDir, version, outDir) {
  ensureNodeModules(siteDir)
  run('npm', ['run', 'build'], {
    cwd: siteDir,
    env: {
      ...process.env,
      PLASMA_SITE_VERSION: version,
      PLASMA_SITE_BASE: version === 'latest' ? base : `${base}${version}/`,
      PLASMA_SITE_OUT_DIR: outDir,
    },
  })
  addApi(resolve(siteDir, '..'), outDir)
}

if (!existsSync(join(site, 'node_modules'))) {
  run('npm', ['ci', '--no-audit', '--no-fund', '--loglevel=error'], { cwd: site })
}

// Build with the full manifest, then put the committed one (latest only) back, so the
// working tree stays clean; only the built output carries the tag list.
const committed = readFileSync(join(site, 'versions.json'), 'utf8')
writeFileSync(join(site, 'versions.json'), manifestJson)
try {
  rmSync(dist, { recursive: true, force: true })
  buildSite(site, 'latest', dist)
  for (const tag of tags) {
    const worktree = mkdtempSync(join(tmpdir(), `plasma-site-${tag}-`))
    try {
      git(['worktree', 'add', '--detach', worktree, tag])
      writeFileSync(join(worktree, 'site', 'versions.json'), manifestJson)
      buildSite(join(worktree, 'site'), tag, join(dist, tag))
    } finally {
      git(['worktree', 'remove', '--force', worktree])
    }
  }
} finally {
  writeFileSync(join(site, 'versions.json'), committed)
}

console.log(`built latest and ${tags.length} tag(s): ${tags.join(', ') || 'none'}`)

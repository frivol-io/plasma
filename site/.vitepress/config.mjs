import { readFileSync } from 'node:fs'
import { defineConfig } from 'vitepress'

const page = (text, link) => ({ text, link })
const overview = (folder) => page('Overview', `/${folder}/`)
const api = { ...page('Python API', '/api/'), target: '_self' }
const doc = (path) => readFileSync(new URL(`../../docs/${path}.md`, import.meta.url), 'utf8')

// The versions dropdown. `site/versions.json` lists every published version; the deploy
// job regenerates it from the git tags (see site/build-versions.mjs), so every version's
// build reads the same list. PLASMA_SITE_VERSION says which one this build is.
const manifest = JSON.parse(readFileSync(new URL('../versions.json', import.meta.url), 'utf8'))
const currentVersion = process.env.PLASMA_SITE_VERSION ?? manifest.default
const versions = {
  text: manifest.versions.find((v) => v.label === currentVersion)?.label ?? currentVersion,
  items: manifest.versions.map((v) => page(v.label, v.path)),
}

// Lets a long line continue at its own indentation.
function setIndent(node, line) {
  const text = this.source.split('\n')[line - 1]
  node.properties.style = `--indent: ${text.length - text.trimStart().length}`
}

// On a phone, a table shows its cells below each other, each with the name of its column.
function labelCells({ tokens }) {
  let names = []
  let column = 0
  tokens.forEach((token, i) => {
    if (token.type === 'thead_open') names = []
    if (token.type === 'th_open') names.push(tokens[i + 1].content.replace(/[`*]/g, ''))
    if (token.type === 'tr_open') column = 0
    if (token.type === 'td_open') {
      if (column > 0 && names.length > 2 && names[column]) token.attrSet('data-label', names[column])
      column += 1
    }
  })
}

function section(text, folder, ...first) {
  const [, names] = doc(`${folder}/index`).match(/^```\{toctree\}\n(?::.*\n)*\n([\s\S]*?)^```$/m)
  const pages = names
    .trim()
    .split('\n')
    .map((name) => page(doc(`${folder}/${name}`).match(/^# (.*)$/m)[1], `/${folder}/${name}`))
  return { text, items: [...first, ...pages] }
}

export default defineConfig({
  srcDir: 'pages',
  // site/build-versions.mjs overrides these to build one release tag into its own folder
  // under .vitepress/dist, served at /plasma/<tag>/.
  base: process.env.PLASMA_SITE_BASE ?? '/plasma/',
  outDir: process.env.PLASMA_SITE_OUT_DIR ?? '.vitepress/dist',
  lang: 'en',
  title: 'Plasma',
  description: 'SQL and dataframe engine for Python.',
  cleanUrls: true,
  appearance: false,
  head: [
    ['link', { rel: 'icon', href: '/plasma/icon.svg', type: 'image/svg+xml' }],
    ['meta', { name: 'theme-color', content: '#E3A51E' }],
  ],
  ignoreDeadLinks: [/^\/api\//],
  markdown: {
    theme: 'vesper',
    config: (md) => md.core.ruler.push('table-labels', labelCells),
    codeTransformers: [{ line: setIndent }],
  },
  themeConfig: {
    nav: [
      versions,
      page('Guide', '/user-guide/sql-from-python'),
      page('SQL', '/sql/'),
      api,
      page('GitHub', 'https://github.com/frivol-io/plasma'),
      page('Donate', 'https://stichtingvoorafweerstoornissen.nl/steun-de-sas-hoe-kun-je-ons-helpen/'),
    ],
    search: { provider: 'local' },
    outline: { level: [2, 3] },
    externalLinkIcon: false,
    sidebar: [
      { text: 'Start here', items: [page('Getting started', '/getting-started')] },
      section('User guide', 'user-guide'),
      api,
      { ...section('SQL reference', 'sql', overview('sql')), collapsed: true },
      { ...section('File formats', 'formats', overview('formats')), collapsed: true },
      { ...section('Internals', 'internals', overview('internals')), collapsed: true },
      page('Contributing', '/contributing'),
      page('Benchmarks', '/benchmarks'),
    ],
  },
})

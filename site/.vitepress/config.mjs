import { readFileSync } from 'node:fs'
import { defineConfig } from 'vitepress'

const page = (text, link) => ({ text, link })
const overview = (folder) => page('Overview', `/${folder}/`)
const api = { ...page('Python API', '/api/'), target: '_self' }
const doc = (path) => readFileSync(new URL(`../../docs/${path}.md`, import.meta.url), 'utf8')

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
  base: '/plasma/',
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
  markdown: { theme: 'vesper' },
  themeConfig: {
    nav: [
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

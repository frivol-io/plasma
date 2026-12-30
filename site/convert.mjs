import { cpSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, normalize, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const site = dirname(fileURLToPath(import.meta.url))
const root = resolve(site, '..')
const docs = join(root, 'docs')
const pages = join(site, 'pages')
const repo = 'https://github.com/frivol-io/plasma/blob/main/'

const read = (file) => readFileSync(file, 'utf8')

function option(body, name) {
  return body.match(new RegExp(`^:${name}: *(.*)$`, 'm'))?.[1]
}

function literalInclude(file, target, body) {
  let lines = read(resolve(dirname(file), target))
    .trimEnd()
    .split('\n')
  const range = option(body, 'lines')
  if (range) {
    const [first, last] = range.split('-').map(Number)
    lines = lines.slice(first - 1, last)
  }
  return '```' + (option(body, 'language') ?? 'text') + '\n' + lines.join('\n') + '\n```'
}

function fixLinks(text, file) {
  return text.replace(/\]\((?!https?:|#|mailto:)([^)\s#]+)(#[^)\s]*)?\)/g, (whole, path, hash = '') => {
    const target = resolve(dirname(file), path)
    if (target === join(docs, 'api/index.md')) return `](/api/${hash}){target="_self"}`
    if (!target.startsWith(docs) || !path.endsWith('.md')) {
      return `](${repo}${normalize(relative(root, target))}${hash})`
    }
    return whole
  })
}

function convertDirective(file, name, argument, body) {
  if (name === 'toctree') return ''
  if (name === 'doctest') return '```python\n' + body.replace(/^<BLANKLINE>$/gm, '') + '```'
  if (name === 'literalinclude') return literalInclude(file, argument, body)
  if (name === 'include') {
    const target = resolve(dirname(file), argument)
    return convert(read(target), target)
  }
  throw new Error(`${relative(root, file)}: site/convert.mjs does not know the directive {${name}}`)
}

function convert(text, file) {
  const directives = text
    .replace(/^```\{([\w-]+)\} *(.*)\n([\s\S]*?)^```$/gm, (_, name, argument, body) =>
      convertDirective(file, name, argument, body),
    )
    .replace(/^:::\{note\}/gm, '::: info Note')
    .replace(/^:::\{(\w+)\}/gm, '::: $1')
    .replace(/^\(([\w-]+)\)=$/gm, '<a id="$1"></a>')
  return directives
    .split(/(^```[\s\S]*?^```$)/m)
    .map((part) => (part.startsWith('```') ? part : fixLinks(part, file)))
    .join('')
}

rmSync(pages, { recursive: true, force: true })
for (const name of readdirSync(docs, { recursive: true })) {
  if (!name.endsWith('.md') || name.startsWith('_build') || name === 'index.md' || name === 'api/index.md') continue
  const target = join(pages, name)
  mkdirSync(dirname(target), { recursive: true })
  writeFileSync(target, convert(read(join(docs, name)), join(docs, name)))
}
cpSync(join(site, 'home.md'), join(pages, 'index.md'))
cpSync(join(site, 'public'), join(pages, 'public'), { recursive: true })

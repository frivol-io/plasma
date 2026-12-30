# Website

The homepage and theme of <https://frivol-io.github.io/plasma/>, built with [VitePress](https://vitepress.dev).
Every merge to `main` publishes it.

| To change | Edit |
|---|---|
| A docs page | the Markdown file in `docs/` |
| The menu | the `toctree` in the `index.md` of that folder in `docs/` |
| The Python API reference | the docstrings in `python/plasma/` |
| The homepage | `.vitepress/theme/HomePage.vue` |
| Colours and fonts | `.vitepress/theme/docs.css` |
| The versions dropdown | `versions.json`, regenerated from the git tags by `build-versions.mjs` |

To see your changes while you edit, with Node.js 20 or later:

```sh
cd site
npm ci
npm run dev    # http://localhost:5173/plasma/
```

Keep code lines in `docs/` under 70 characters, so that they fit on the page. In a doctest, you can break a long result
over several lines. On a phone, long lines wrap.

This leaves out the Python API reference. `just docs-serve` builds the whole site, that included.

`convert.mjs` copies `docs/` to `pages/` and rewrites the Sphinx directives, so never edit `pages/`. The build fails
on a dead link and on a directive that `convert.mjs` does not know.

## Versions

`main` is published as `latest` at `/plasma/`, and every `v*` git tag publishes its own docs at `/plasma/<tag>/`.
The nav bar has a versions dropdown to switch between them. Three pieces make that work:

- `versions.json` is the manifest that `.vitepress/config.mjs` reads to build the dropdown. It is committed with
  `latest` only, so a plain `npm run build` works on any checkout.
- `build-versions.mjs` regenerates the manifest from the git tags, then builds this checkout as `latest` into
  `.vitepress/dist` and each tag (in a temporary git worktree) into `.vitepress/dist/<tag>`, with base
  `/plasma/<tag>/` and the full manifest, so every version shows the same dropdown. It also copies the Sphinx
  API reference (`docs/_build/html`) into each version, the files `add-api.sh` copies for a single-version build.
- `.github/workflows/docs.yml` runs `node site/build-versions.mjs` after the docs hooks on every push to `main`
  and every `v*` tag, so each tag publishes its docs automatically.

To build all versions locally, after `just docs` (so `docs/_build/html` exists for the API reference):

```sh
node site/build-versions.mjs
npm run preview    # http://localhost:4173/plasma/
```

## Speed comparison

The homepage compares speed with other engines once `benchmarks.json` holds measured times. Follow the
[rules for benchmarks](../bench/README.md#rules), and link the page that says how they were measured:

```json
{
  "source": "https://...",
  "speed": [
    { "name": "Plasma", "seconds": 0 },
    { "name": "Polars", "seconds": 0 }
  ]
}
```

The build fails when Plasma is not the faster of the two.

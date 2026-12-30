#!/usr/bin/env bash
# Adds the Python API reference, which Sphinx generates from the docstrings, to the built site.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
html="$root/docs/_build/html"
dist="$root/site/.vitepress/dist"

if [ ! -d "$html" ] || [ ! -d "$dist" ]; then
  echo "Build the docs and the site first: prek run docs site --all-files --stage pre-push" >&2
  exit 1
fi

cd "$html"
cp -R api _static _sources objects.inv genindex.html py-modindex.html search.html searchindex.js "$dist"

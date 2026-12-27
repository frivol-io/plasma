#!/usr/bin/env bash
set -euo pipefail

pinned="$(sed -n 's/.*toolchain: "\(.*\)"/\1/p' workspace.blood)"
auth=()
if [ -n "${GITHUB_TOKEN:-}" ]; then
  auth=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
fi

if ! release="$(curl -fsSL --retry 3 ${auth[@]+"${auth[@]}"} https://api.github.com/repos/anomalyco/blood/releases/latest)"; then
  echo "Could not look up the latest Blood release."
  [ -n "${CI:-}" ] && exit 1
  exit 0
fi
latest="$(sed -n 's/.*"tag_name": *"v\{0,1\}\([^"]*\)".*/\1/p' <<<"$release" | head -1)"

if [ "$pinned" != "$latest" ]; then
  echo "Blood ${latest} is out; workspace.blood pins ${pinned}."
  echo "Upgrade in a dedicated PR: blood toolchain install ${latest}, bump the pin, run blood rewrite (see AGENTS.md, Blood toolchain)."
  exit 1
fi

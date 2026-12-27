#!/usr/bin/env bash
# Checks every commit in a range for a DCO sign-off and for AI attribution.
# Usage: scripts/check-commits.sh <base> <head>
set -euo pipefail

base="${1:?usage: check-commits.sh <base> <head>}"
head="${2:?usage: check-commits.sh <base> <head>}"

ai_trailer='^[[:space:]]*co-authored-by:.*(claude|anthropic|copilot|chatgpt|openai|gemini|cursor|codex|devin|aider|codeium|windsurf|tabnine|\[bot\])'
ai_line='(generated|written|created|authored) (with|by|using) .*(claude|anthropic|copilot|chatgpt|openai|gemini|cursor|codex|devin|aider|ai\b)|🤖'

failed=0
commits="$(git rev-list --no-merges "${base}..${head}")"
if [ -z "$commits" ]; then
  echo "No commits to check in ${base}..${head}."
  exit 0
fi

for sha in $commits; do
  short="$(git rev-parse --short "$sha")"
  subject="$(git log -1 --format=%s "$sha")"
  message="$(git log -1 --format=%B "$sha")"
  author="$(git log -1 --format='%an <%ae>' "$sha")"

  if ! grep -qixF "Signed-off-by: ${author}" <<<"$message"; then
    echo "::error::${short} \"${subject}\": missing 'Signed-off-by: ${author}'. Fix with: git rebase --signoff ${base}"
    failed=1
  fi
  if grep -qiE "$ai_trailer" <<<"$message" || grep -qiE "$ai_line" <<<"$message"; then
    echo "::error::${short} \"${subject}\": contains AI attribution, which this project does not allow. Remove it with: git rebase -i ${base}"
    failed=1
  fi
done

if [ "$failed" -ne 0 ]; then
  exit 1
fi
echo "All commits in ${base}..${head} are signed off and free of AI attribution."

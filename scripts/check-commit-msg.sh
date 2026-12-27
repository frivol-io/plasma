#!/usr/bin/env bash
set -euo pipefail

message_file="${1:?usage: check-commit-msg.sh <commit message file>}"
message="$(git stripspace --strip-comments < "$message_file")"
ident="$(git var GIT_AUTHOR_IDENT)"
author="${ident%>*}>"

ai_trailer='^[[:space:]]*co-authored-by:.*(claude|anthropic|copilot|chatgpt|openai|gemini|cursor|codex|devin|aider|codeium|windsurf|tabnine|\[bot\])'
ai_line='(generated|written|created|authored) (with|by|using) .*(claude|anthropic|copilot|chatgpt|openai|gemini|cursor|codex|devin|aider|ai\b)|🤖'

name="${ident%% <*}"
signed_off() {
  grep -qixF "Signed-off-by: ${author}" <<<"$message" && return
  [[ "$author" == *"[bot]@users.noreply.github.com>" ]] && grep -qiF "Signed-off-by: ${name} <" <<<"$message"
}

failed=0
if ! signed_off; then
  echo "Missing 'Signed-off-by: ${author}'. Commit with: git commit -s"
  failed=1
fi
if grep -qiE "$ai_trailer" <<<"$message" || grep -qiE "$ai_line" <<<"$message"; then
  echo "The message contains AI attribution, which this project does not allow. Remove it."
  failed=1
fi
exit "$failed"

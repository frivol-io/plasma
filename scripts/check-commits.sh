#!/usr/bin/env bash
set -euo pipefail

base="${1:?usage: check-commits.sh <base> <head>}"
head="${2:?usage: check-commits.sh <base> <head>}"
onto="${GITHUB_BASE_REF:+origin/$GITHUB_BASE_REF}"
onto="${onto:-$base}"

commits="$(git rev-list --reverse "${base}..${head}")"
if [ -z "$commits" ]; then
  echo "No commits to check in ${base}..${head}."
  exit 0
fi

message_file="$(mktemp)"
trap 'rm -f "$message_file"' EXIT

failed=0
for sha in $commits; do
  short="$(git rev-parse --short "$sha")"
  subject="$(git log -1 --format=%s "$sha")"
  git log -1 --format=%B "$sha" > "$message_file"

  if [ "$(git rev-list --no-walk --count --merges "$sha")" -ne 0 ]; then
    echo "::error::${short} \"${subject}\" is a merge commit. Rebase instead: git rebase ${onto}"
    failed=1
    continue
  fi

  echo "::group::${short} ${subject}"
  status=0
  GIT_AUTHOR_NAME="$(git log -1 --format=%an "$sha")" \
  GIT_AUTHOR_EMAIL="$(git log -1 --format=%ae "$sha")" \
    prek run --stage commit-msg --commit-msg-filename "$message_file" || status=$?
  echo "::endgroup::"

  if [ "$status" -ne 0 ]; then
    echo "::error::${short} \"${subject}\" fails the commit-msg hooks above. Reword it with: git rebase -i ${onto} (sign off all commits with: git rebase --signoff ${onto})"
    failed=1
  fi
done

exit "$failed"

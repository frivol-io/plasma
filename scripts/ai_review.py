"""Review a pull request with an LLM and post the result as PR review comments.

Called by .github/workflows/ai-review.yml, which only runs it for same-repo
pull requests after a maintainer trigger (the `ai:review` label or a review
comment line starting with `/review`). The API key comes from the
AI_REVIEW_API_KEY secret. The script posts review comments only: it never
pushes commits and never adds attribution. Any failure is logged as a warning
and exits 0 so a broken review never blocks a pull request.

Environment:
  GITHUB_REPOSITORY      owner/repo (set by Actions)
  GH_TOKEN               token with pull-requests: write
  AI_REVIEW_API_KEY      LLM provider key (secret)
  AI_REVIEW_MODEL        chat model (default gpt-5)
  AI_REVIEW_API_BASE     OpenAI-compatible base URL (default https://api.openai.com/v1)
  AI_REVIEW_MAX_DIFF_CHARS  diff size cap (default 120000)

Usage: ai_review.py <pr-number>
"""

import json
import os
import re
import subprocess
import sys
import urllib.request

DEFAULT_API_BASE = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-5"
DEFAULT_MAX_DIFF_CHARS = 120_000
MAX_COMMENTS = 30
MAX_TEXT_CHARS = 2_000

SYSTEM_PROMPT = """You are a senior maintainer reviewing a pull request in frivol-io/plasma, a
dataframe/SQL query engine written in the Blood language (pre-alpha, nothing is stable yet).

Review only the changed lines of the diff:
- Correctness first: arithmetic must overflow-trap by default, never @overflow(wrap) to silence
  a real overflow; error messages must say what went wrong and what to do about it.
- Tests: a behaviour change needs Blood unit tests next to the code plus integration tests for
  the layer (sqllogictest for SQL, golden files for EXPLAIN output, pytest for the Python API).
- Docs: user-facing changes need docs and docstrings with runnable examples; design changes must
  update docs/internals/ in the same pull request.
- Commits: Conventional Commits with DCO sign-off, one logical change per commit, no AI
  attribution, linear history (rebase only).
- Code comments: default to none; only non-obvious reasons belong in a comment.
- Performance: hot loops work on slices of whole batches; claims need `blood bench` numbers.

Respond with a single JSON object and nothing else:
{
  "summary": "a 2-4 sentence overall assessment of the pull request",
  "comments": [
    {"path": "file path exactly as in the diff", "line": <line number in the NEW version of the
file, inside a changed hunk>, "body": "the review comment"}
  ]
}
Only flag issues worth a maintainer's attention; an empty comments list is a good outcome.
Never comment on unchanged code, on style the pre-commit hooks already catch, or on vendored
files under tests/."""

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def gh(*args: str, stdin: str | None = None) -> str:
    result = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def changed_line_ranges(diff: str) -> dict[str, list[tuple[int, int]]]:
    """Map each file in a unified diff to the new-side line ranges its hunks touch."""
    files: dict[str, list[tuple[int, int]]] = {}
    current: str | None = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[len("+++ b/"):]
            files.setdefault(current, [])
        elif line.startswith("@@") and current is not None:
            match = HUNK_RE.match(line)
            if match:
                start = int(match.group(1))
                count = int(match.group(2)) if match.group(2) is not None else 1
                files[current].append((start, start + max(count, 1) - 1))
    return files


def sanitize(review: object, ranges: dict[str, list[tuple[int, int]]]) -> tuple[str, list[dict]]:
    summary = "AI review"
    comments: list[dict] = []
    if not isinstance(review, dict):
        return summary, comments
    raw_summary = review.get("summary")
    if isinstance(raw_summary, str) and raw_summary.strip():
        summary = raw_summary.strip()[:MAX_TEXT_CHARS]
    seen: set[tuple[str, int]] = set()
    raw_comments = review.get("comments")
    if not isinstance(raw_comments, list):
        return summary, comments
    for item in raw_comments:
        if not isinstance(item, dict):
            continue
        path, body = item.get("path"), item.get("body")
        line = item.get("line")
        if not isinstance(path, str) or not isinstance(body, str) or not body.strip():
            continue
        if not isinstance(line, int) or isinstance(line, bool):
            continue
        if path not in ranges:
            continue
        if not any(lo <= line <= hi for lo, hi in ranges[path]):
            continue
        if (path, line) in seen:
            continue
        seen.add((path, line))
        comments.append(
            {"path": path, "line": line, "side": "RIGHT", "body": body.strip()[:MAX_TEXT_CHARS]}
        )
        if len(comments) >= MAX_COMMENTS:
            break
    return summary, comments


def call_model(messages: list[dict], model: str, api_base: str, api_key: str) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        f"{api_base.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        data = json.loads(response.read())
    return data["choices"][0]["message"]["content"]


def post_review(repo: str, pr: str, commit_id: str, summary: str, comments: list[dict]) -> None:
    payload: dict = {"commit_id": commit_id, "event": "COMMENT", "body": summary}
    if comments:
        payload["comments"] = comments
    gh(
        "api",
        "-X",
        "POST",
        f"repos/{repo}/pulls/{pr}/reviews",
        "--input",
        "-",
        stdin=json.dumps(payload),
    )


def main() -> int:
    pr = sys.argv[1]
    repo = os.environ["GITHUB_REPOSITORY"]
    api_key = os.environ.get("AI_REVIEW_API_KEY", "")
    if not api_key:
        print("ai-review: AI_REVIEW_API_KEY is not set, nothing to do")
        return 0
    model = os.environ.get("AI_REVIEW_MODEL") or DEFAULT_MODEL
    api_base = os.environ.get("AI_REVIEW_API_BASE") or DEFAULT_API_BASE
    max_diff_chars = int(os.environ.get("AI_REVIEW_MAX_DIFF_CHARS") or DEFAULT_MAX_DIFF_CHARS)

    try:
        diff = gh("pr", "diff", pr, "--repo", repo)
        if not diff.strip():
            print("ai-review: empty diff, nothing to review")
            return 0
        if len(diff) > max_diff_chars:
            diff = diff[:max_diff_chars] + "\n... diff truncated for the review ...\n"
        pr_info = json.loads(gh("pr", "view", pr, "--repo", repo, "--json", "title,body,headRefOid"))
        title = pr_info.get("title", "")
        body = pr_info.get("body", "")
        head_sha = pr_info["headRefOid"]

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Pull request: {title}\n\n{body}\n\nReview this diff "
                    f"(comment line numbers refer to the new file versions):\n\n```diff\n{diff}\n```"
                ),
            },
        ]
        content = call_model(messages, model, api_base, api_key)
        try:
            review = json.loads(content)
        except json.JSONDecodeError:
            review = {"summary": content[:MAX_TEXT_CHARS], "comments": []}
        summary, comments = sanitize(review, changed_line_ranges(diff))
        post_review(repo, pr, head_sha, summary, comments)
        print(f"ai-review: posted a review on {repo}#{pr} with {len(comments)} comment(s)")
    except Exception as error:
        print(f"::warning::ai-review could not complete and posted nothing: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Contributing to Plasma

Thank you for helping. This page covers how work is organised, how to submit a change, and what
a change needs before it can be merged. [`AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/AGENTS.md) has the commands and coding rules.

## Find something to work on

- Work is tracked as **epics** (issues labelled `type:epic`) with **sub-issues** for each piece.
  Every sub-issue lists its scope, acceptance criteria, required tests and required docs.
- Issues labelled `good first issue` are small and well described.
- Comment on an issue before starting so nobody duplicates work. For anything that is not already
  an issue, open one first and describe the problem.

## Make a change

1. Fork the repository (or branch, if you are a maintainer) from `main`.
2. Install the pinned Blood toolchain, [uv](https://docs.astral.sh/uv/) and
   [prek](https://github.com/j178/prek) (`uv tool install prek`), then run `just setup` (see [`AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/AGENTS.md#commands)).
   The hooks check each commit message and run the fast checks on commit. The full tests run in CI
   on your pull request.
3. Make the change with its tests and docs (see the Definition of Done below).
4. Optionally run the full tests locally with `just ci`, or `prek run --all-files --stage pre-push`.
5. Open a pull request using the template and link the issue (`Closes #123`).
6. To update your branch, **rebase** onto `main`. Do not merge `main` into it.

## Definition of Done

A change that touches behaviour must ship with:

1. Unit tests in Blood.
2. Integration tests for the layer you touched (sqllogictest, golden files or pytest).
3. Documentation: guide or reference updated, docstrings with runnable examples, and an internals
   page update for design changes.
4. Commits that follow the rules below.
5. Green CI with no new warnings.
6. The linked issue's acceptance criteria met.

Changed lines should be at least 90% covered by tests. The pinned Blood toolchain has no coverage
instrumentation yet — the evidence and the upstream gap are in
[Code coverage](https://github.com/frivol-io/plasma/blob/main/docs/internals/coverage.md) — so
reviewers check this by hand until Blood ships a `blood test --cover` flag and CI can gate on a
real report.

## Commit messages

Plasma uses [Conventional Commits](https://www.conventionalcommits.org/), checked in CI by
[`committed`](https://github.com/crate-ci/committed). The changelog is generated from commits with
[`git-cliff`](https://git-cliff.org/), so commit messages are user-facing.

```
feat(parquet): read dictionary-encoded pages

Dictionary pages were rejected, which made most real-world files
unreadable. Decode them into DictionaryArray and keep the dictionary
shared across pages of the same column chunk.

Signed-off-by: Ada Lovelace <ada@example.com>
```

- Subject: `type(scope): summary`, imperative mood, at most 72 characters, says **what** changed.
- Body: says **why**, for anything that is not obvious. Wrap at 72 characters.
- One logical change per commit. Pull requests are merged by **rebase**, so each commit lands on
  `main` as written and must build and pass on its own. Tidy your history with
  `git rebase -i` before asking for review.
- Do not add AI attribution of any kind (`Co-authored-by` for AI tools, "Generated with …").
  CI rejects commits that contain it.

## Developer Certificate of Origin (DCO)

Plasma uses the [Developer Certificate of Origin](https://developercertificate.org/) instead of a
CLA. By signing off a commit you certify that you wrote it or otherwise have the right to submit
it under the project's license. Sign off every commit with `git commit -s`, which adds:

```
Signed-off-by: Your Name <your.email@example.com>
```

The name and email must match the commit author. The `commit-msg` hook and CI check every commit. To fix a missing
sign-off on your last commits: `git rebase --signoff main` and force-push your branch.

## Fuzzing

The parsers and readers (SQL lexer/parser, CSV, JSON/NDJSON) have deterministic seed-based fuzz tests
that run with `blood test` in CI. Run just those with
`blood test -k fuzz pkg/frontend/sql pkg/formats/csv pkg/formats/json`. See
[Fuzzing](https://github.com/frivol-io/plasma/blob/main/docs/internals/fuzzing.md) in the
internals docs for how they work and how to add a crashing input to the corpus.

## SQL conformance tests (sqllogictest)

SQL conformance tests live in `tests/sqllogictest/` as `.test` files in the
[sqllogictest](https://sqlite.org/sqllogictest/doc/trunk/about.wiki) format. Run them against
Plasma with:

```sh
just slt                                           # every .test file, with the pass rate per directory
uv run python tests/sqllogictest/runner.py tests/sqllogictest/smoke   # one directory or file
uv run python tests/sqllogictest/runner.py -v                       # every record, pass/fail/skip
```

The runner (`tests/sqllogictest/runner.py`) executes each `statement`/`query` record through the
Python API (`plasma.sql`, with the catalog emulated in Python), honors `skipif`/`onlyif` against
the engine name `plasma`, the sort modes `nosort`/`rowsort`/`valuesort`, and the column type
strings (`T`/`I`/`R`/`B` letters or `text`/`integer`/`real`/`blob` words). A failing record
prints its file, line, SQL, and the expected and actual results, and the runner exits non-zero
when any record fails. `uv run pytest tests/sqllogictest` checks that all files parse, unit-tests
the runner with a fake session, and runs the green smoke suite (`smoke/basic.test`) plus a subset
of the vendored SQLite suite against the real engine. See
[`tests/sqllogictest/AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/tests/sqllogictest/AGENTS.md)
for the format details, the skip list and how to add tests.
## Differential testing

The same queries also run on Plasma and on a reference engine (DuckDB, fetched with `uv --with`,
not a project dependency), and the result sets are compared order-insensitively and type-aware.
Run the whole corpus with `uv run python tests/differential/harness.py` (exit 1 on any new
mismatch; `--minimize --json out.json` prints a minimal reproduction of each). CI runs a small
smoke subset of it with pytest (`tests/differential/test_differential_smoke.py`, skipped when
DuckDB is unavailable). See
[Differential testing](https://github.com/frivol-io/plasma/blob/main/docs/internals/differential-testing.md)
in the internals docs for the corpus, the comparison rules, the skip list and how to add another
reference engine.

## CI

CI runs the hooks from `.pre-commit-config.yaml`. `prek install` sets up the `commit-msg` and
`pre-commit` stages locally; the `pre-push` stage, with the full tests, runs only in CI.
Every pull request runs one `ci` job on Linux x86_64 and Linux arm64, with a step per stage.
macOS is not in CI for now ([#199](https://github.com/frivol-io/plasma/issues/199)):

- **commit-msg** (Linux x86_64 only): each commit is checked for Conventional Commits, DCO
  sign-off, AI attribution and merge commits.
- **pre-commit**: file hygiene, `blood check` and `blood lint`.
- **pre-push**: Blood tests, the C library smoke test, pytest, the docs and the `python` examples in
  `skills/*/SKILL.md` (the `skill-examples` hook runs each of them with `uv run --no-sync python` in a
  temporary directory, so a broken skill example fails CI). pytest also runs in
  spill-stress mode: with `PLASMA_SPILL_STRESS=64KiB` every query runs under that memory limit, so
  sorts, joins, aggregates and windows spill. A test passes only if it gets its right answer; one
  whose query stops because it needs more memory than the limit is skipped. A test that sets its own
  limit through `PLASMA_MEMORY_LIMIT` keeps it, and one that passes a limit in another way is marked
  `@pytest.mark.own_memory_limit`. Run it locally with `just spill-stress` or `just spill-stress 8KiB`.

First-time contributors' runs need a maintainer's approval. **Benchmarks** run when a maintainer
adds `ci:bench`. Regressions above 5% block merging unless a maintainer adds `perf:accepted` with
a reason.

**AI review** runs only on a maintainer's explicit request ([#172](https://github.com/frivol-io/plasma/issues/172)):
add the `ai:review` label to a pull request, or submit a review whose body has a line starting with
`/review`. The `ai-review` workflow (`.github/workflows/ai-review.yml`) then posts an LLM review as
pull request review comments. For everyone else — and always for fork pull requests, which never
receive the secret — the workflow is a no-op. It only posts comments: it never pushes commits and
never adds attribution. The provider key lives in the `AI_REVIEW_API_KEY` repository secret; the
model and an OpenAI-compatible endpoint are configurable through the `AI_REVIEW_MODEL` and
`AI_REVIEW_API_BASE` repository variables (defaults `gpt-5` and `https://api.openai.com/v1`).
Maintainers are listed in [`.github/MAINTAINERS`](https://github.com/frivol-io/plasma/blob/main/.github/MAINTAINERS),
which mirrors `GOVERNANCE.md`.

## Releasing

Releases are automated: pushing a `vX.Y.Z` tag runs the `release` workflow, which builds one wheel per
tier-1 platform (Linux x86_64 and arm64, macOS arm64) plus an sdist, smoke-tests each wheel on its own
runner, publishes to PyPI with trusted publishing and attaches the artifacts to the GitHub release. To
cut a release, make sure `main` is green, then `git tag vX.Y.Z main && git push origin vX.Y.Z` and check
the run. To try it without publishing to PyPI, run the `release` workflow manually with `dry_run` on — it
publishes to TestPyPI instead. The full checklist and the one-time PyPI setup (blocked on
[#10](https://github.com/frivol-io/plasma/issues/10)) are in
[the release process](https://frivol-io.github.io/plasma/internals/release.html).

## Reporting bugs and security issues

Open a bug report using the issue template, with the smallest reproduction you can make.
Report security vulnerabilities privately; see [`SECURITY.md`](https://github.com/frivol-io/plasma/blob/main/SECURITY.md).

## Code of conduct

Everyone taking part is expected to follow the [Code of Conduct](https://github.com/frivol-io/plasma/blob/main/CODE_OF_CONDUCT.md).

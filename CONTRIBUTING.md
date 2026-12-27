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
2. Install the pinned Blood toolchain and run the tests (see [`AGENTS.md`](https://github.com/frivol-io/plasma/blob/main/AGENTS.md#commands)).
3. Make the change with its tests and docs (see the Definition of Done below).
4. Run `blood check && blood lint && blood test`, the Python tests, and the docs build.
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

Changed lines should be at least 90% covered by tests. Blood has no coverage tool yet, so
reviewers check this by hand until one exists.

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

The name and email must match the commit author. CI checks every commit. To fix a missing
sign-off on your last commits: `git rebase --signoff main` and force-push your branch.

## CI

- **Fast checks** (commit messages, DCO, Blood check/lint/test, Python tests, docs build) run
  automatically on pull requests. First-time contributors' runs need a maintainer's approval.
- **Full CI** (all tier-1 platforms, integration tests) runs when a maintainer adds the `ci:full`
  label, and on every push to `main`.
- **Benchmarks** run when a maintainer adds `ci:bench`. Regressions above 5% block merging unless
  a maintainer adds `perf:accepted` with a reason.

## Reporting bugs and security issues

Open a bug report using the issue template, with the smallest reproduction you can make.
Report security vulnerabilities privately; see [`SECURITY.md`](https://github.com/frivol-io/plasma/blob/main/SECURITY.md).

## Code of conduct

Everyone taking part is expected to follow the [Code of Conduct](https://github.com/frivol-io/plasma/blob/main/CODE_OF_CONDUCT.md).

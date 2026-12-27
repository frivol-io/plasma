# AGENTS.md

Instructions for everyone who changes this repository, human or coding agent.
`CLAUDE.md` is a symlink to this file. Subsystems have their own `AGENTS.md` with local rules;
read the one next to the code you touch as well as this one.

## What Plasma is

Plasma is a dataframe and SQL query engine written in [Blood](https://github.com/anomalyco/blood),
with a Python API (`pip install blood-plasma`, `import plasma as pm`). SQL and the DataFrame API
compile to one logical plan, one optimizer and one vectorized, morsel-driven executor that runs
the same code on one core or many, and streams data larger than memory.

Status: **pre-alpha**. Nothing here is stable. Blood itself is pre-alpha too.

## Commands

Install the pinned Blood toolchain once (the pin is `toolchain:` in `workspace.blood`):

```sh
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
sh install.sh --version "$(sed -n 's/.*toolchain: "\(.*\)"/\1/p' workspace.blood)"
export PATH="$HOME/.blood/bin:$PATH"
```

Every task also has a [`just`](https://github.com/casey/just) recipe: run `just` to list them,
`just setup` to install the toolchain and Python dependencies, and `just ci` before pushing.

| Task | Command |
|---|---|
| Everything fast CI runs | `just ci` |
| Inner loop (fast, checks what the tests reach) | `blood test` |
| Test one package | `blood test pkg/core/columnar` |
| Finish gate before every commit | `blood check && blood lint && blood test` |
| Benchmarks | `blood bench` (compare: `blood bench --save base` then `--compare base`) |
| Build the C library | `blood build plasma.capi --emit cdylib --emit-header build/plasma.h -o build/libplasma.dylib` (`.so` on Linux) |
| Python tests | `python -m pytest` |
| Docs | `python -m sphinx -W --keep-going docs docs/_build/html` |
| Blood language help | `blood guide`, `blood guide std`, `blood guide list` |

## Repository map

| Path | What lives there |
|---|---|
| `pkg/core/` | `columnar` (Arrow-compatible arrays, C Data Interface), `types`, `kernels` (vectorized compute), `memory` (budgets, spill files) |
| `pkg/frontend/` | `sql` (lexer, parser, lowering) and `dataframe` (expression API core) |
| `pkg/planner/` | `plan` (logical plan, expressions, binder) and `optimizer` |
| `pkg/exec/` | `operators` (physical planner, pipelines, operators), `scheduler` (morsel-driven workers), `explain` (metrics, EXPLAIN ANALYZE) |
| `pkg/formats/` | `csv`, `json`, `parquet`, `delta`, `iceberg` |
| `pkg/bindings/` | `capi`: the stable C API (`libplasma`, `plasma.h`) |
| `pkg/libs/` | Generic Blood libraries: `thrift`, `avro`, `objstore`. **Must not depend on any `plasma.*` package**; each moves to a `frivol-io/blood-*` repo once its API settles |
| `python/` | The `blood-plasma` Python package, its C extension and tests |
| `tests/sqllogictest`, `tests/golden`, `tests/data` | Integration tests and fixtures |
| `bench/` | Benchmarks against other engines |
| `docs/` | Sphinx documentation; `docs/internals/design.md` explains the design choices |
| `skills/plasma/` | Agent Skill for *users* of Plasma |

Package layout and dependency rules are in `docs/internals/layout.md`; design choices and their
reasons are in `docs/internals/design.md`. Read the relevant section
before changing a design, and update it in the same pull request when you do.

## Definition of Done

A change that touches behaviour is done only when **all** of these hold:

1. **Unit tests** in Blood for the new or changed logic (`test` blocks or `*_tests.blood` next to the code).
2. **Integration tests** for the layer you touched: sqllogictest for SQL, golden files for EXPLAIN
   output and format round-trips, pytest for the Python API.
3. **Docs**: user guide or reference page updated, docstrings with examples that run as doctests,
   and `docs/internals/` updated for design changes. Undocumented features are unfinished features.
4. **Commits** follow the rules below.
5. **CI is green** and there are no new warnings (`blood check`, `blood lint`, `sphinx -W`).
6. The PR links its issue, and the issue's acceptance criteria are met.

Bug fixes start with a failing test that reproduces the bug.

## Commits and pull requests

- **Conventional Commits**: `type(scope): summary`, for example `feat(parquet): read dictionary pages`.
  Types: `feat`, `fix`, `perf`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`, `revert`.
  Scope is the package or area (`columnar`, `sql`, `python`, `docs`, …).
- Subject line: imperative, at most 72 characters, says **what** changed. Body: says **why**, and
  anything a reviewer can't see from the diff. Short is good; vague is not.
- **One logical change per commit.** Pull requests are merged by **rebase only**, so every commit
  lands on `main` as written and must build and pass tests on its own. `main` has linear history.
- **DCO**: every commit carries `Signed-off-by: Name <email>` (`git commit -s`). See `CONTRIBUTING.md`.
- **No AI attribution, ever.** No `Co-authored-by` trailers for AI tools, no "Generated with …"
  lines, in commits, PR descriptions, code, comments or docs. CI rejects such commits.
- Branch from `main`, rebase onto `main` to update (never merge `main` into your branch).

## Coding rules

- Blood syntax and idioms: follow `blood guide` and the Blood skill. Run `blood test` while
  working and `blood check && blood lint` before committing.
- **Performance is a feature.** Hot loops work on slices of whole batches, avoid per-row allocation,
  and use `std.simd` where it measurably helps. Check `heap_allocs()` stays flat in hot paths.
  Back performance claims with `blood bench --compare` numbers in the PR.
- Overflow traps by default. Use `@overflow(wrap)` only where wrapping is the intended semantics
  (hashing, checksums), never to silence a real overflow; SQL arithmetic must raise errors.
- Keep the in-memory layout Arrow-compatible (see the design page). Anything crossing the C API uses the Arrow
  C Data Interface.
- Packages under `pkg/libs/` stay free of `plasma.*` dependencies.
- Object storage uses Blood's unaudited TLS. Keep the "not for production" warnings in place until
  Blood's TLS is audited or replaced (see the design page).
- Do not add dependencies outside Blood's first-party packages without maintainer agreement in an issue first.
- Error messages say what went wrong and what to do about it.

## Comments

Default to **no comments**. Names, types and tests explain the code. A comment is allowed only when
it says something the code cannot: a non-obvious reason, a spec quirk with a link, or a workaround
for an upstream bug with its issue link.

Do not write:

- doc comments that repeat the function name (`/// Returns the sum` on `sum`)
- file or section header comments in code, workflows, configs or scripts
- placeholders or plans ("real functionality lands later", "TODO: implement")
- comments that narrate the next line, or explain what a change did

Reviewers ask for comments like these to be removed.

## Tests

| Layer | Where | Runs in |
|---|---|---|
| Unit (Blood) | next to the code in `pkg/**` | `ci-fast` |
| SQL conformance | `tests/sqllogictest/**/*.test` | `ci-fast` (format), `ci-full` (execution) |
| Golden files | `tests/golden/` | `ci-full` |
| Python | `python/tests/` | `ci-fast` |
| Benchmarks | `bench/`, `bench_*` functions | `ci:bench` label |

Heavy CI (`ci-full`, benchmarks) runs on `main` and when a maintainer adds the `ci:full` or
`ci:bench` label to a PR. A benchmark regression above 5% blocks merging unless a maintainer adds
`perf:accepted` with a reason.

## Blood toolchain

The compiler version is pinned in `workspace.blood` (`toolchain:`). Blood is pre-alpha and breaks
compatibility between releases. Upgrade the pin only in a dedicated PR (`build: upgrade Blood to
X.Y.Z`), using `blood rewrite --to X.Y.Z` and the upgrade guide shipped with the toolchain.
Blood does not accept outside pull requests: report compiler bugs upstream with a minimal
reproduction, and work around them here with a comment linking the upstream issue.

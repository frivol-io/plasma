# `tests/differential/`

Differential testing against reference engines: the same queries run on Plasma and on a
reference engine (DuckDB by default), and the result sets are compared order-insensitively
and type-aware. See [docs/internals/differential-testing.md](../../docs/internals/differential-testing.md)
for the full picture.

- `harness.py` — the corpus runner, comparison, minimizer and CLI:
  `uv run python tests/differential/harness.py [paths ...] [--engine duckdb] [--minimize] [--json out.json]`.
  Default corpus: `corpus/` here, `tests/sqllogictest/smoke/` and the top-level
  `tests/sqllogictest/*.test` files, plus the generated queries.
- `wire.py` — value encoding (`[tag, text]` cells) and the type-aware, order-insensitive
  row comparison. Shared with the worker; pure functions with doctests.
- `reference_worker.py` — the subprocess worker that runs the reference engine under
  `uv run --with <pkg>`, speaking JSON lines on stdin/stdout. Add engines here
  (`ENGINE_PACKAGES` plus an engine class).
- `generated.py` — the seeded (18, like the fuzz harnesses) dataset and generated queries.
- `corpus/` — small sqllogictest files written to agree across engines; the wider
  `tests/sqllogictest` corpus can be passed to the harness for triage.
- `skip.list` — records known to differ, one `path/relative/to/repo:line # reason` or
  `generated:name # reason` per line. The sqllogictest runner's own skip list is merged in.
- `file_issues.py` — turns a `--json` report into GitHub issues: one issue per mismatch the
  skip list does not cover, with the minimized repro in the body; a source with an open issue
  gets a comment instead of a duplicate. The nightly workflow
  `.github/workflows/differential.yml` calls it with `issues: write`. `--dry-run` prints the
  issues without calling `gh`.

Statements (CREATE/INSERT/…) are emulated once by the sqllogictest runner's catalog and the
resulting Arrow tables are registered in the reference engine, so both engines see identical
input data; only query results are compared. `pytest` (root config) runs `test_harness.py`
(engine-free unit tests), `test_file_issues.py` (issue filer, fake `gh`) and
`test_differential_smoke.py` (small live run against duckdb, skips when duckdb is unavailable).

# Vendored SQLite sqllogictest suite

The `.test` files here are vendored, unmodified, from the SQLite **sqllogictest**
suite — the conformance suite in the
[sqllogictest format](https://sqlite.org/sqllogictest/doc/trunk/about.wiki).

- **Upstream:** <https://sqlite.org/sqllogictest> (Fossil repository), mirrored at
  <https://github.com/gregrahn/sqllogictest>
- **Vendored from mirror commit:** `c93ac416f05635ff5cc490009add936d9753d01d`
  ("Merge the 3.54.0 beta sources for testing", 2026-10-07)
- **License:** public domain — see [COPYRIGHT.md](COPYRIGHT.md): the author
  (D. Richard Hipp) disclaims copyright and offers the code under GPL/BSD/MIT/CC0
  at your choice. SQLite itself is in the public domain.

## What is vendored

The hand-written part of the upstream suite, 17 files (~3.3 MB), keeping upstream
paths under `test/`:

| Vendored path                     | Files | Upstream size |
|-----------------------------------|-------|---------------|
| `test/select1.test` … `select5.test` | 5     | 3.25 MB       |
| `test/evidence/`                  | 12    | 52 KB         |

Not vendored (tracked in [`../skip.list`](../skip.list) with reasons): the
auto-generated bulk directories `test/index/` (250 files) and `test/random/`
(395 files) — 605 files, ~1.1 GB, several MB each. Vendor individual generated
files on demand by narrowing the skip-list entry.

Vendored files are byte-exact copies of upstream (including CRLF line endings in
`test/evidence/`), so they are excluded from the whitespace-fixing prek hooks in
`.pre-commit-config.yaml`, like `tests/golden/`.

## Running

```sh
uv run python tests/sqllogictest/runner.py            # everything, incl. this suite
uv run python tests/sqllogictest/runner.py tests/sqllogictest/sqlite
just slt                                              # same, via just
```

The runner executes each file against Plasma (`plasma.sql`) with an emulated
in-memory catalog, honors `skipif`/`onlyif` (engine name `plasma`, so
`onlyif sqlite` records skip), `hash-threshold`, hash labels and `halt`, and
reports pass/fail/skip per record plus a pass rate per directory. Value
formatting for files under `sqlite/` follows the reference harness that generated
them (NULL → `NULL`, `I` → 32-bit int, `R` → `%.3f`, `T` → text with `(empty)`
and `@` substitutions); Plasma's own files use the `plasma` profile.

## Last measured pass rate (2026-12-30, plasma @ main)

```
sqlite/test:           10706 records, 99.8% pass, 23 fail   (select2/4/5 fully green)
sqlite/test/evidence:    603 records, 23.2% pass,  8 fail, 455 skip (onlyif sqlite)
total:                 11309 records, 95.7% pass, 31 fail
```

The failures are genuine Plasma gaps the suite is meant to expose (e.g. empty
`IN ()` lists in `evidence/in2.test`, and row order of `nosort` queries in
`select1`/`select3`, which the hash labels make visible). Re-run the command
above to refresh these numbers.

# Fuzzing parsers and readers

Each parser-facing package has a deterministic fuzz test next to its code, run by `blood test` like
every other Blood test (so it runs in CI on every pull request):

| Target | Test file | Entry points |
|---|---|---|
| SQL lexer, parser, printer | `pkg/frontend/sql/fuzz_tests.blood` | `tokenize`, `parse`, `parse_statement`, `Ast.to_sql`, `Statement.to_sql` |
| CSV reader | `pkg/formats/csv/fuzz_tests.blood` | `Reader.new` with inferred, fixed and sniffed dialects, then every `next_batch` |
| JSON / NDJSON reader | `pkg/formats/json/fuzz_tests.blood` | `Reader.new` for `.Ndjson` and `.Array`, with inferred and fixed schemas, then every `next_batch` |

## How it works

Every harness seeds `std.rand.seeded` with a fixed constant (18), so the generated inputs are the
same on every run and on every machine: a failure reproduces exactly, and a fix can be checked
against the same corpus. Each input is built from an inline corpus of valid seeds (SQL statements,
CSV rows, JSON documents) plus random pieces drawn from a structural alphabet (delimiters, quotes,
brackets, keywords) and arbitrary bytes, then mutated (insert, delete, duplicate). Inputs are capped
at about 1 KiB, which is enough to reach the nesting limits (`MAX_DEPTH` in JSON, `MAX_NESTING` in
SQL) that must fail cleanly.

The assertion is "no panics, only clean errors": Blood traps (out-of-bounds indexing, overflow,
UTF-8 boundary violations, stack overflow) abort the test binary, so any trap in a parser fails
`blood test`; declared `fails` errors are caught and counted. The tests also assert that the corpus
produces both accepted and rejected inputs (so the harness cannot silently degenerate), and the SQL
harness runs every input twice to check the parser is deterministic.

## Running it

```sh
blood test -k fuzz pkg/frontend/sql pkg/formats/csv pkg/formats/json
```

The fuzz tests alone take a few seconds; the `<30s` budget is for the whole `blood test` run they are
part of. To explore a different corpus, change the seed constant at the top of a `fuzz_tests.blood`
file: pick the seed that found a crash, keep it as the new constant, and add the crashing input to the
inline corpus so it is covered forever.

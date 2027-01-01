# Code coverage

Spike result for [#11](https://github.com/frivol-io/plasma/issues/11): the pinned Blood toolchain
(0.0.29, `toolchain:` in `workspace.blood`) has **no coverage instrumentation**, so line coverage
of Blood code cannot be measured — not in CI and not locally through the `blood` CLI. Until Blood
adds it, changed-line coverage is checked by hand in review (see the Definition of Done in
[CONTRIBUTING.md](https://github.com/frivol-io/plasma/blob/main/CONTRIBUTING.md)). This page records
the evidence, the exact gap to file upstream, and what to wire up once the toolchain supports it.
Re-run the probes below on every `build: upgrade Blood` PR, because the pin moves often.

## What was probed (Blood 0.0.29, clean worktree of `main`)

With `export PATH="$HOME/.blood/bin:$PATH"`:

- `blood coverage` prints `unknown command 'coverage'`. `blood guide` lists the 18 verbs
  (`new,pkg,cache,toolchain,update,lsp,load,check,lint,test,bench,show,build,run,profile,map,guide,rewrite`)
  — none is coverage.
- `blood --help-all` contains no `cover`, `lcov`, `profraw`, `llvm-cov` or `instrument` flag;
  `blood guide list` has no coverage topic.
- `blood test -h` has no coverage flag. Its env vars are `BLOOD_TEST_TIMEOUT_MS`, `BLOOD_TEST_VM`,
  `BLOOD_TEST_CC`, `BLOOD_TEST_COHORT`, `BLOOD_TEST_ALL_REACHING`, `BLOOD_TEST_PROFILE`,
  `BLOOD_NO_VERDICT_CACHE`, `BLOOD_JOBS` — none makes a test binary write a profile.
- `blood build -h` offers only `--pgo off|generate[=DIR]|use=PATH`; there is no `--cover`.

## Why line coverage is impossible today

1. **No debug info in the IR.** `blood build bench/tpch --emit ir -o /tmp/ir-tpch` prints
   `emit-ir: 207 shards -> /tmp/ir-tpch`, and `grep -rl '!dbg' /tmp/ir-tpch | wc -l` prints `0`.
   Without `!dbg` metadata, llvm-cov cannot map counters to source lines at all.
2. **PGO writes counters but no coverage mapping.** `blood build bench/tpch --pgo
   generate=/tmp/pgo -o /tmp/tpch-pgo` builds fine. `objdump -h /tmp/tpch-pgo` lists the
   `__llvm_prf_cnts`, `__llvm_prf_data`, `__llvm_prf_vals`, `__llvm_prf_vnds`, `__llvm_prf_names`,
   `__llvm_prf_bits`, `__llvm_prf_vns` and `__llvm_prf_vtab` sections and **no `__llvm_covmap` or
   `__llvm_covfun`** section. Running `LLVM_PROFILE_FILE=/tmp/run1.profraw /tmp/tpch-pgo` writes a
   1.7 MB `.profraw`, `llvm-profdata merge -sparse` succeeds, but
   `llvm-cov show /tmp/tpch-pgo -instr-profile=/tmp/merged.profdata` fails with
   `error: failed to load coverage: '/tmp/tpch-pgo': no coverage data found`. The profraw is for
   PGO optimization only, not coverage.
3. **Test binaries cannot be instrumented.** `blood test` has no flag or env var that makes the
   test binary emit a `.profraw`, so even the PGO counters cannot be collected per test.
4. **The VM trace is function-level only.** `blood test --trace "plasma.types.decimal precision and
   scale"` prints `trace: 20957 events` with spans such as
   `TraceKind.Step plasma.types:plasma.types.typed_arithmetic` — module and function, no
   file:line — and it traces exactly one test per invocation, so it cannot be aggregated into
   per-package line coverage.

## Sample report: what can be measured today

The only per-package signal the toolchain gives is the test execution summary (which tests exist and
pass), not which lines they reach:

```text
$ blood test pkg/core/types
ok listed=0 picked=39 executed=39 passed=39 failed=0 skipped=0 refused=0
$ blood test pkg/formats/csv
ok listed=0 picked=93 executed=93 passed=93 failed=0 skipped=0 refused=0
```

`blood test pkg/core/types --list` prints 40 tests, `blood test pkg/formats/csv --list` prints 94.

## The gap to file upstream (anomalyco/blood)

Recommended toolchain feature, as a draft issue for the Blood maintainers:

> **Source-based code coverage for `blood test`.** Blood 0.0.29 emits no LLVM debug info
> (`blood build --emit ir` shards contain no `!dbg`) and `--pgo generate` instruments with
> `-fprofile-instr-generate` only: binaries carry `__llvm_prf_*` sections but no
> `__llvm_covmap`/`__llvm_covfun`, so `llvm-cov` answers `no coverage data found`. `blood test` has
> no way to instrument the test binary. Request: a `blood test --cover[=DIR]` flag (and/or
> `blood build --cover`) that compiles with `-fprofile-instr-generate -fcoverage-mapping` plus
> line-tables-only debug info, runs the tests writing `.profraw` into DIR, and emits an lcov report
> (`llvm-cov export --format=lcov`) per package, so downstream projects can gate diff coverage in
> CI. Plasma needs this for frivol-io/plasma#11 (90% changed-line coverage in the Definition of Done).

## When Blood adds it

Follow-up work, deliberately not part of this spike: a `scripts/coverage.sh` that runs
`blood test --cover` per package and emits lcov or a text summary, a `ci-fast` job that uploads it
to codecov or prints the per-package summary, and a diff-coverage gate on changed lines per the
Definition of Done in CONTRIBUTING.md. Until then, reviewers check changed-line coverage by hand.

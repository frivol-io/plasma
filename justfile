set shell := ["bash", "-euo", "pipefail", "-c"]

blood_version := `sed -n 's/.*toolchain: "\(.*\)"/\1/p' workspace.blood`
lib_ext := if os() == "macos" { "dylib" } else if os() == "windows" { "dll" } else { "so" }
lib_ext := if os() == "macos" { "dylib" } else { "so" }
adbc_validation_pin := "de327c82202d96c4ffe5689ba9dff15b75c29103"

[private]
default:
    @just --list --unsorted

[group('setup')]
[doc('Install the pinned Blood toolchain, its packages, the Python environment and the prek git hooks')]
setup:
    curl -fsSL -o /tmp/blood-install.sh https://github.com/anomalyco/blood/raw/v{{blood_version}}/tools/install/install.sh
    sh /tmp/blood-install.sh --version {{blood_version}}
    "$HOME/.blood/bin/blood" pkg fetch
    uv sync
    prek install --install-hooks

[group('check')]
[doc('Fast checks: file hygiene, blood check and blood lint (the pre-commit stage)')]
check:
    prek run --all-files

[group('check')]
[doc('Blood unit tests; pass a package path to narrow, e.g. pkg/core/columnar')]
test *args:
    blood test {{args}}

[group('check')]
[doc('Rewrite the golden files that the Blood tests compare with, then list the changes to review')]
golden-update *args:
    UPDATE_GOLDEN=1 blood test {{args}}
    git status --short tests/golden

[group('check')]
[doc('Python tests, sqllogictest files and doctests')]
py-test:
    prek run pytest --all-files --stage pre-push

[group('check')]
[doc('Run the sqllogictest files against Plasma and print the pass rate per directory; pass paths to narrow')]
slt *args:
    uv run --locked python tests/sqllogictest/runner.py {{args}}

[group('check')]
[doc('Python tests with every query under a tiny memory limit, so that breakers spill')]
spill-stress limit="64KiB":
    PLASMA_SPILL_STRESS={{limit}} uv run --locked pytest -q -rs

[group('check')]
[doc('Read the reader tables of Delta Acceptance Testing (a download of 70 kB) and compare their rows, also after Plasma wrote them')]
dat:
    uv run --script tests/delta/dat.py

[group('check')]
[doc('Let several processes write to one Delta table, stop some of them, and check the table')]
delta-race *args:
    uv run --script tests/delta/concurrent.py {{args}}

[group('check')]
[doc('Run the S3 store against a local S3 server that checks signatures')]
s3:
    uv run --script tests/s3/integration.py

[group('check')]
[doc('Everything CI runs, except the commit checks')]
ci:
    prek run --all-files
    prek run --all-files --stage pre-push

[group('build')]
[doc('Build libplasma and plasma.h into build/')]
build-capi:
    mkdir -p build
    blood build plasma.capi --release --lto full --emit cdylib --emit-header build/plasma.h -o build/libplasma.{{lib_ext}}

[group('build')]
[doc('Build the ADBC driver (libplasma_adbc) into build/')]
build-adbc:
    mkdir -p build
    blood build plasma.adbc --emit cdylib -o build/libplasma_adbc.{{lib_ext}}

[group('check')]
[doc('Build the ADBC driver and smoke-test it through AdbcDriverInit (add adbc-driver-manager with uv --with for the driver-manager path)')]
adbc-smoke:
    uv run --locked python scripts/adbc_smoke.py

[group('check')]
[doc('Probe the ADBC driver against the validation suite feature areas and print the gap table')]
adbc-validation:
    uv run --no-sync --with adbc-driver-manager --with pyarrow python scripts/adbc_validation.py

[group('check')]
[doc('Build the ADBC driver and run the official adbc-drivers/validation suite against it, checking every test against tests/adbc/expectations.list; pass --update to regenerate that file (needs Python 3.13, downloaded by uv)')]
adbc-validation-suite *args:
    UV_PYTHON_DOWNLOADS=automatic uv run --no-project --python 3.13 --with adbc-driver-manager --with pyarrow --with pytest --with "adbc-drivers-validation @ git+https://github.com/adbc-drivers/validation@{{adbc_validation_pin}}" python scripts/adbc_validation_suite.py {{args}}

[group('build')]
[doc('Remove build outputs')]
clean:
    rm -rf build docs/_build site/.vitepress/dist site/pages .pytest_cache

[group('perf')]
[doc('Micro-benchmarks; save a baseline with --save base, compare with --compare base')]
bench *args:
    blood bench {{args}}

[group('perf')]
[doc('Time SQL workloads on one worker and on all cores; see bench/README.md')]
bench-scaling *args:
    bench/scaling/run.py {{args}}

[group('perf')]
[doc('Run the 43 ClickBench queries on the hits data, downloaded on first use; see bench/README.md')]
bench-clickbench *args:
    uv run --script bench/clickbench/run.py {{args}}

[group('perf')]
[doc('Make the H2O db-benchmark data if missing, then run its group-by and join questions; see bench/README.md')]
bench-h2o size="0.5GB" *args:
    uv run --script bench/h2o/prepare.py --size {{size}}
    bench/h2o/run.py --size {{size}} {{args}}

[group('perf')]
[doc('Run the TPC-H or ClickBench queries on DuckDB and Polars for comparison tables; see bench/README.md')]
bench-compare *args:
    uv run --script bench/compare/run.py {{args}}

[group('perf')]
[doc('Run the out-of-core sort, join and group-by workloads under a memory limit below the data size; see bench/README.md')]
bench-outofcore *args:
    bench/outofcore/run.py {{args}}

[group('perf')]
[doc('Make the example real-world bundle if missing, then run its queries; see bench/README.md')]
bench-realworld *args:
    bench/realworld/run.py {{args}}

[group('perf')]
[doc('Render the saved records in bench/results into a Markdown results page; see bench/README.md')]
bench-results *args:
    bench/results/render.py {{args}}

[group('docs')]
[doc('Build the docs and the website with warnings as errors, then run the doc examples')]
docs:
    prek run docs doctest site --all-files --stage pre-push

[group('docs')]
[doc('Build and serve the website on http://localhost:8000/plasma/ (needs Node.js)')]
docs-serve: docs
    site/add-api.sh
    npm --prefix site run preview -- --port 8000

[group('git')]
[doc('Check commits on this branch: Conventional Commits, DCO sign-off, no AI attribution')]
commits base="origin/main":
    scripts/check-commits.sh {{base}} HEAD

[group('git')]
[doc('Preview the changelog for unreleased commits')]
changelog:
    git cliff --unreleased

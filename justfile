set shell := ["bash", "-euo", "pipefail", "-c"]

blood_version := `sed -n 's/.*toolchain: "\(.*\)"/\1/p' workspace.blood`
lib_ext := if os() == "macos" { "dylib" } else { "so" }
python := env_var_or_default("PYTHON", "python3")

[private]
default:
    @just --list --unsorted

[group('setup')]
[doc('Install the pinned Blood toolchain and the Python test and docs dependencies')]
setup:
    curl -fsSL -o /tmp/blood-install.sh https://github.com/anomalyco/blood/raw/v{{blood_version}}/tools/install/install.sh
    sh /tmp/blood-install.sh --version {{blood_version}}
    {{python}} -m pip install pytest -r docs/requirements.txt

[group('check')]
[doc('Type, ownership and lint checks for all Blood packages')]
check:
    blood check
    blood lint

[group('check')]
[doc('Blood unit tests; pass a package path to narrow, e.g. pkg/core/columnar')]
test *args:
    blood test {{args}}

[group('check')]
[doc('Python tests and doctests')]
py-test:
    {{python}} -m pytest

[group('check')]
[doc('sqllogictest files only')]
slt:
    {{python}} -m pytest tests/sqllogictest

[group('check')]
[doc('Everything fast CI runs, except the commit checks')]
ci: check test py-test docs

[group('build')]
[doc('Build libplasma and plasma.h into build/')]
build-capi:
    mkdir -p build
    blood build plasma.capi --emit cdylib --emit-header build/plasma.h -o build/libplasma.{{lib_ext}}

[group('build')]
[doc('Remove build outputs')]
clean:
    rm -rf build docs/_build .pytest_cache

[group('perf')]
[doc('Micro-benchmarks; save a baseline with --save base, compare with --compare base')]
bench *args:
    blood bench {{args}}

[group('docs')]
[doc('Build the docs with warnings as errors, then run the doc examples')]
docs:
    {{python}} -m sphinx -W --keep-going docs docs/_build/html
    {{python}} -m sphinx -W -b doctest docs docs/_build/doctest

[group('docs')]
[doc('Build and serve the docs on http://localhost:8000')]
docs-serve: docs
    {{python}} -m http.server -d docs/_build/html 8000

[group('git')]
[doc('Check commits on this branch: Conventional Commits, DCO sign-off, no AI attribution')]
commits base="origin/main":
    committed --no-merge-commit {{base}}..HEAD
    scripts/check-commits.sh {{base}} HEAD

[group('git')]
[doc('Preview the changelog for unreleased commits')]
changelog:
    git cliff --unreleased

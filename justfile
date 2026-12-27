# Common development tasks. Run `just` to list them.
# CI runs the same commands directly, so `just ci` locally predicts the fast CI result.

set shell := ["bash", "-euo", "pipefail", "-c"]

blood_version := `sed -n 's/.*toolchain: "\(.*\)"/\1/p' workspace.blood`
lib_ext := if os() == "macos" { "dylib" } else { "so" }
python := env_var_or_default("PYTHON", "python3")

# List all recipes
default:
    @just --list

# Install the pinned Blood toolchain and the Python test and docs dependencies
setup:
    curl -fsSL -o /tmp/blood-install.sh https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
    sh /tmp/blood-install.sh --version {{blood_version}}
    {{python}} -m pip install pytest -r docs/requirements.txt

# Type, ownership and lint checks for all Blood packages
check:
    blood check
    blood lint

# Blood unit tests (pass a package path to narrow, e.g. `just test pkg/core/columnar`)
test *args:
    blood test {{args}}

# Python tests and doctests
py-test:
    {{python}} -m pytest

# sqllogictest files only
slt:
    {{python}} -m pytest tests/sqllogictest

# Micro-benchmarks (e.g. `just bench --save base`, then `just bench --compare base`)
bench *args:
    blood bench {{args}}

# Build libplasma and plasma.h into build/
build-capi:
    mkdir -p build
    blood build plasma.capi --emit cdylib --emit-header build/plasma.h -o build/libplasma.{{lib_ext}}

# Build the docs with warnings as errors, then run the doc examples
docs:
    {{python}} -m sphinx -W --keep-going docs docs/_build/html
    {{python}} -m sphinx -W -b doctest docs docs/_build/doctest

# Serve the built docs on http://localhost:8000
docs-serve: docs
    {{python}} -m http.server -d docs/_build/html 8000

# Check commit messages on this branch: Conventional Commits, DCO sign-off, no AI attribution
commits base="origin/main":
    committed --no-merge-commit {{base}}..HEAD
    scripts/check-commits.sh {{base}} HEAD

# Everything fast CI runs (commit checks need `committed` on PATH)
ci: check test py-test docs

# Preview the changelog for unreleased commits
changelog:
    git cliff --unreleased

# Remove build outputs
clean:
    rm -rf build docs/_build .pytest_cache

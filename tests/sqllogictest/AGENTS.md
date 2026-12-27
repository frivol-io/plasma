# `tests/sqllogictest/`

SQL conformance tests in the [sqllogictest](https://sqlite.org/sqllogictest/doc/trunk/about.wiki)
format. Every new SQL feature adds `.test` files here. Imported upstream suites (such as SQLite's)
go in their own subdirectories with their license and source noted in a README.
`python -m pytest tests/sqllogictest` checks that all files parse; executing them against Plasma
arrives with the SQL conformance epic.

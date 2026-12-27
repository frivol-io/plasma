# `plasma.sql`

SQL lexer, parser and lowering of the AST to the logical plan. ANSI SQL, with PostgreSQL behaviour where the standard is silent.

- Tracking epic: SQL front end
- Root rules apply: see [`/AGENTS.md`](../../../AGENTS.md), including the Definition of Done.
- Keep this package's public API documented with `///` comments and covered by unit tests next to the code (`*_tests.blood` or `test` blocks).

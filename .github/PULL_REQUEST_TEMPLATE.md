## What and why

<!-- What does this change do, and why? Link the issue it resolves. -->

Closes #

## Definition of Done

- [ ] Unit tests (Blood) for new or changed logic
- [ ] Integration tests for the layer touched (sqllogictest / golden files / pytest)
- [ ] Docs updated (guide or reference, doctested examples; `docs/internals/design.md` for design changes)
- [ ] Changed lines are at least 90% covered by tests
- [ ] Commits follow Conventional Commits, are signed off (DCO), and contain no AI attribution
- [ ] `blood check && blood lint && blood test`, `python -m pytest` and the docs build pass locally
- [ ] Performance-sensitive change: `blood bench --compare` numbers below, or not applicable

## Notes for reviewers

<!-- Anything that is not obvious from the diff: trade-offs, follow-ups, how to test. -->

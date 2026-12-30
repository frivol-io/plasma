# Governance

Plasma is maintained by a small group of maintainers under the `frivol-io` GitHub organisation.

## Roles

- **Contributors**: anyone who opens an issue, reviews, or submits a pull request.
- **Maintainers**: can review and merge pull requests, triage issues, and run gated benchmarks
  (`ci:bench`) and the AI code review (`ai:review`, [#172](https://github.com/frivol-io/plasma/issues/172)).
  The maintainers are `feliblo` and `stanlocht`, listed in `.github/MAINTAINERS`.

## Decisions

- Day-to-day decisions happen in issues and pull requests. Only maintainers can merge. Reviews
  are not required while Plasma is pre-alpha
  ([#187](https://github.com/frivol-io/plasma/issues/187) brings them back).
- Design choices are described in [`docs/internals/design.md`](docs/internals/design.md).
  Changing one is proposed in a pull request that updates that page, and merged when the
  maintainers agree. If they can't agree, the project lead decides.
- New maintainers are proposed by an existing maintainer after sustained, high-quality
  contributions, and added when no maintainer objects within a week.

## Licensing

Plasma is Apache-2.0. Contributions are accepted under the same license through the Developer
Certificate of Origin (see [`CONTRIBUTING.md`](CONTRIBUTING.md)). Any future commercial features
live in separate repositories and do not change the license of this one.

# Governance

Plasma is maintained by a small group of maintainers under the `frivol-io` GitHub organisation.

## Roles

- **Contributors**: anyone who opens an issue, reviews, or submits a pull request.
- **Maintainers**: can review and merge pull requests, triage issues, and run gated benchmarks
  (`ci:bench`) and the AI code review (`ai:review`, [#172](https://github.com/frivol-io/plasma/issues/172)).
  The maintainers are `feliblo` and `stanlocht`, listed in `.github/MAINTAINERS`.

## Decisions

- Day-to-day decisions happen in issues and pull requests. Only maintainers can merge. Pull
  requests to `main` and `release/**` need one approving review and a review from a code owner
  of every touched area (see [Code owners](#code-owners),
  [#187](https://github.com/frivol-io/plasma/issues/187)).
- Design choices are described in [`docs/internals/design.md`](docs/internals/design.md).
  Changing one is proposed in a pull request that updates that page, and merged when the
  maintainers agree. If they can't agree, the project lead decides.
- New maintainers are proposed by an existing maintainer after sustained, high-quality
  contributions, and added when no maintainer objects within a week.

## Code owners

Every path in the repository has code owners in [`.github/CODEOWNERS`](.github/CODEOWNERS),
mapped by area (core engine, formats, bindings, libraries, Python package, docs, tests,
benchmarks, CI). Today all areas are owned by the maintainers listed in
[`.github/MAINTAINERS`](.github/MAINTAINERS), so the `*` catch-all and the area lines name the
same logins; keep the two files in sync. The `main and release branches` branch ruleset
requires one approving review plus a code owner review on `main` and `release/**`
([#187](https://github.com/frivol-io/plasma/issues/187)). When an area gains a dedicated owner,
add them to the matching line in `.github/CODEOWNERS` (and to `.github/MAINTAINERS` and the
Roles section above if they become a maintainer).

## Licensing

Plasma is Apache-2.0. Contributions are accepted under the same license through the Developer
Certificate of Origin (see [`CONTRIBUTING.md`](CONTRIBUTING.md)). Any future commercial features
live in separate repositories and do not change the license of this one.

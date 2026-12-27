# Review factory

Reads a pull request with fresh eyes and posts its findings as a comment. It never approves.

- **Starts by itself** on a draft that the factory's own App opened from a branch under `factory/`.
- **Starts by the label `ready-for-review`** on any other pull request, except Renovate's.

What the reviewer gets, and what it cannot do, is in [docs/controller.md](../../docs/controller.md). How well it finds bugs can be measured with the [trial set](../../trials/review/README.md).

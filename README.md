# agent-microbox-factory

Turns released GitHub issues into reviewed pull requests with a proof. The runs of the coding agents are executed by [AMP](https://github.com/pmkDev/agent-microbox-platform), each in a microVM of [agent-microbox](https://github.com/pmkDev/agent-microbox).

**Status:** in development. So far `factory check` checks a factory directory, and `factory run` carries out simple factories: a pull request gets a review by an agent in a box, and a labelled bug a test that provably fails because of it, its fix and a draft pull request with both, which becomes ready once a review finds nothing that must be fixed ([docs/controller.md](docs/controller.md)). Only a label set with write access starts work, except on the factory's own drafts, and the work stays within limits. Each work item leaves an [evidence record](docs/evidence-record.md) that can be exported, and a [page](docs/page.md) shows factories, work items and runs with their live log. With real Claude its two factories have fixed and reviewed one real bug, in 61 minutes and for $0.66: [the acceptance run](docs/acceptance.md) says what came out, what did not work and how to repeat it. What they do and why is in the [spec](docs/spec/review-and-bugfix-factory.md).

## Check a factory directory

A factory is a directory of reviewed files in the format of the [Open Factory Spec](https://github.com/warpdotdev/open-factory-spec) 0.2.0. The command says whether the factory can use it, and starts nothing. It needs [uv](https://docs.astral.sh/uv/).

```console
$ uv run --locked factory check packages/factory/tests/examples/bugfix
packages/factory/tests/examples/bugfix: accepted
  name: Example bugfix factory
  repositories: acme/shop
  foreman: foreman
  workers: foreman, implementer
  stages: reproduce (proof: reproduced), fix (proof: fixed), review (proof: reviewed), rework (proof: fixed)
  automations: issue-released
```

What a directory may hold is in [docs/factory-format.md](docs/factory-format.md).

## The review factory

[`factories/review/`](factories/review) reads a pull request with fresh eyes and posts its findings: by itself on the factory's own drafts, and on any other pull request when somebody with write access sets `ready-for-review`. Which planted bugs it finds is measured with a [trial set](trials/review/README.md).

## The bugfix factory

[`factories/bugfix/`](factories/bugfix) works on issues of agent-microbox-platform that somebody with write access gave the labels `bug` and `ready-for-factory`: first a test that fails, then the fix, then up to two rounds of rework after the review. It is started together with the review factory:

```sh
factory run factories/bugfix factories/review …
```

## The GitHub App

The factory works on GitHub as a private App of its operator, and rules on GitHub keep it from merging and from everyone else's branches. How to create the App and apply the rules is in [docs/github-app.md](docs/github-app.md).

## Contributing

Contributions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) says how, and which parts need more care. [AGENTS.md](AGENTS.md) has the rules and commands, [GLOSSARY.md](GLOSSARY.md) the terms, [docs/adr/](docs/adr/) the decisions.

## License

[MIT](LICENSE). The schemas in `packages/factory/src/factory/schemas/open-factory-spec/` are Warp's, under the [MIT license](packages/factory/src/factory/schemas/open-factory-spec/LICENSE) next to them.

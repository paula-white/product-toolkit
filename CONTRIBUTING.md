# Contributing

Issues and pull requests are welcome.

## A new skill

Each skill lives in `skills/<name>/` and stands alone:

```
SKILL.md       Instructions for Claude (frontmatter: name, description)
README.md      For people: the problem, what it does, install, limits
references/    Knowledge the skill draws on
scripts/       Anything that runs; standard library where possible
templates/     Files the skill helps create
examples/      Real output, made from fixtures, never from private code
tests/         Tests plus fixtures
```

Before opening a pull request:

- Run the tests: `python3 -m unittest discover -s skills/<name>/tests`
- Examples and fixtures must be fictional or yours to share.
- Keep reports free of absolute paths and personal details.
- Add a line to `CHANGELOG.md`.

## Changing an existing skill

Say what problem the change solves and add a test that fails without it.

# Product toolkit

Skills and tools for people designing and building products with AI.

AI has made building software much easier. Building good software is still hard. Each tool here encodes a way of working that came from shipping real products, so the judgement travels with the tool, not just the prompt.

Built for [Claude Code](https://claude.com/claude-code) skills. Each skill is self-contained: install only the ones you want.

## Skills

| Skill | What it does | Status |
|---|---|---|
| [design-system](skills/design-system) | Creates a design system from a few values before any code or Figma exists, or uncovers the one already in your codebase; documents the decisions you approve and helps AI keep to them as the product grows | Beta · SwiftUI, web (CSS, React), W3C tokens |

## Install a skill

```bash
git clone https://github.com/paula-white/product-toolkit.git
ln -s "$PWD/product-toolkit/skills/<skill>" ~/.claude/skills/<skill>
```

Symlinking means `git pull` keeps the skill up to date. Each skill's README lists its requirements.

## Principles

- **Find, don't decide.** Tools surface evidence; the person makes the call.
- **Evidence over opinion.** Every finding has a file, a line and a count.
- **Know when rules should break.** Not every inconsistency is a mistake.
- **Small and dependable.** Plain scripts, few dependencies, tests for every skill.

## Licence

[MIT](LICENSE)

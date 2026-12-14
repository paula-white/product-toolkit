# Design system

**Your product's design language shouldn't live in your head or your chat history.**

Most design system tools assume you start with a system. This skill is for products that already exist: built fast, often with AI, with colours, type sizes and spacing typed straight into the code. The decisions are already in there. They just aren't written down, so every new feature risks quietly making new ones.

The skill finds the decisions your product has already made, asks you about the ones that conflict, writes down what you approve, and keeps AI building to it.

## Start from nothing

No code yet? Give it a colour or two, and fonts if you have them:

```json
{ "name": "Sample", "platform": "ios", "feel": "balanced",
  "colors": { "primary": "#FF6B5B", "neutral": "#1C1B22" },
  "fonts": { "display": "DM Serif Display", "body": "Inter" } }
```

It builds the rest on established practice (Apple's HIG, Material 3, WCAG 2.2): colour ramps, light and dark themes where every text pair passes contrast, a type scale, spacing, radii, elevation, opacity and motion. You get tokens for CSS, SwiftUI and the W3C token format, plus a page to judge it on: every foundation, live components and a sample screen, in light and dark. Change the seed, re-run, look again. That's the first round of Figma work, done in minutes.

When a brand colour can't do a job (neon yellow as text on white, navy on black), the system uses the nearest step of the same colour that can, and tells you.

![A design system created from two colours: components in light and dark](examples/create.png)

## Start from code

1. **Discover.** Reads the codebase and inventories every colour, type size, spacing value, corner radius, shadow, opacity and animation, with the file and line for each. It finds the tokens you already have and measures how much they're actually used. Read-only.
2. **Review.** Claude turns the inventory into a proposed system: scales taken from what the product already uses most, plus the places that are deliberately outside the system. You decide; nothing is applied until you agree.
3. **Document.** Writes the agreed system down: tokens in the code, `design-system.json` for the rules, and a docs page with every foundation and component.
4. **Publish.** Turns the agreed system into what code and AI agents read: W3C `tokens.json`, and rules for Claude Code, Cursor and other agents, written into your `CLAUDE.md` or `AGENTS.md` if you want. The page to share is the design system page from Discover.
5. **Maintain.** Checks new code against the agreed system and flags hardcoded values, with the nearest token to use instead. Only looks at lines that changed.
6. **Refactor.** Only when you ask, one screen at a time.

Rules that live in your head can live in the system too: name a primary colour, or keep a colour for one job (say, an animated background) and the audit flags it anywhere else.

The docs page wears your product's brand: its colours come from your tokens and its fonts from your font files. The menu has two parts. Design covers the foundations, and each token shows the description from its code comment. Components shows each one as a tile; click it for its examples, inputs, tokens and where it's used. Hover the motion rows to play your animations.

![The generated docs page for a sample app: overview and health check](examples/overview.png)

## What it catches

From the sample app in `tests/fixtures`:

- Tokens defined and never used
- Colours nobody could tell apart (`#FAF6EE` and `#FBF5EC`)
- A hex value typed inline that is almost an existing token
- Stray values sitting next to a common one (one `15` among five `16`s)
- Fixed font sizes that ignore the reader's text-size setting

It also knows what not to flag: computed sizes, icon sizes, effects and illustration usually break the rules on purpose. When it can't tell, it asks.

## Install

```bash
git clone https://github.com/paula-white/product-toolkit.git
ln -s "$PWD/product-toolkit/skills/design-system" ~/.claude/skills/design-system
```

Then ask Claude Code something like *"start a design system: our colour is #FF6B5B"*, *"extract the design system from this app"*, or *"audit my changes against the design system"*.

Requirements: Python 3 and git. No other dependencies.

## Run it directly

```bash
# Create from a seed (no code needed)
python3 scripts/ds_create.py templates/seed.json --out ds-new
cd ds-new && python3 -m http.server 4400

# Inventory + docs page from code (read-only): ds_swift.py for SwiftUI, ds_web.py for web
python3 scripts/ds_swift.py extract path/to/app --out ds-out --brand brand.json
python3 scripts/ds_web.py extract path/to/site --out ds-out
cd ds-out && python3 -m http.server 4400

# Check changes since main against the agreed system
python3 scripts/ds_swift.py audit path/to/app --tokens path/to/app/design-system.json --base main
python3 scripts/ds_web.py audit path/to/site --tokens path/to/site/design-system.json --base main
```

`audit` exits with 1 when it finds something, so it can run in a pre-commit hook or CI.

```bash
# Publish the agreed system: tokens.json and agent rules (optionally into CLAUDE.md)
python3 scripts/ds_publish.py path/to/app --out ds-tokens --agents path/to/app/CLAUDE.md
```

## Supported

| | Create (from a seed) | Extract and audit (from code) |
|---|---|---|
| SwiftUI | `Tokens.swift` | Supported |
| Web: CSS, SCSS, Less, React, HTML, Vue, Svelte, web components | `tokens.css` | Supported |
| Tailwind 3 and 4 | | Supported: config or `@theme`, and every utility class |
| Any tool | `tokens.json` (W3C design tokens) | |

## Folder

```
SKILL.md            Instructions Claude follows
references/         How to judge drift versus deliberate choices
scripts/ds_create.py Builds a system from a seed (no code needed)
scripts/ds_swift.py SwiftUI scanner and audit
scripts/ds_web.py   Web scanner and audit (CSS, React, HTML, web components)
scripts/ds_tailwind.py Tailwind: the theme and utility classes, for ds_web.py
scripts/ds_publish.py The agreed system as W3C tokens and agent rules
scripts/ds_core.py  Shared: colour maths, drift, the docs page
templates/          seed.json, design-system.json, DESIGN-SYSTEM.md, brand.json to start from
examples/           Output generated from the sample app
tests/              Tests and the fictional sample apps (SwiftUI and web)
```

## Limits

- Tailwind configs are read as text, not run: values built in JavaScript (functions, imported presets, plugins) aren't seen. Class names assembled at runtime from pieces (`bg-${color}-500`) can't be read, as in Tailwind itself.
- The scanners use pattern matching, not a compiler or a browser: the web scanner doesn't know which rules win the cascade, or values computed in JavaScript. It can miss values built in unusual ways; Claude spot-checks findings before reporting them.
- Created components are HTML stand-ins built from the tokens, for judging the system; they aren't production components.
- The docs page shows values, not rendered native components. Spring animations are approximated in the browser.

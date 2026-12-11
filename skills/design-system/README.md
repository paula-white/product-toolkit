# Design system

**A design system built from your product, not the other way round.**

Most design system tools assume you start with a system. This skill is for products that already exist: built fast, often with AI, with colours, type sizes and spacing typed straight into the code. It reads the code, shows you the system that's already in there (and where it has drifted), helps you decide what the real system is, and then keeps new code in line with it.

## What it does

1. **Extract.** Reads the codebase and inventories every colour, type size, spacing value, corner radius, shadow, opacity and animation, with the file and line for each. It finds the tokens you already have and measures how much they're actually used. Read-only.
2. **Propose.** Claude turns the inventory into a proposed system: scales taken from what the product already uses most, plus the places that are deliberately outside the system. You decide; nothing is applied until you agree.
3. **Audit.** Checks new code against the agreed system and flags hardcoded values, with the nearest token to use instead. Only looks at lines that changed.
4. **Refactor.** Only when you ask, one screen at a time.

Rules that live in your head can live in the system too: name a primary colour, or keep a colour for one job (say, an animated background) and the audit flags it anywhere else.

The extract step also generates a docs page that wears your product's brand. Each token shows the description from its code comment. It takes its colours from your tokens and its fonts from your font files. Hover the motion rows to play your animations.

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

Then ask Claude Code something like *"extract the design system from this app"*, or *"audit my changes against the design system"*.

Requirements: Python 3 and git. No other dependencies.

## Run it directly

```bash
# Inventory + docs page (read-only)
python3 scripts/ds_swift.py extract path/to/app --out ds-out --brand brand.json
cd ds-out && python3 -m http.server 4400

# Check changes since main against the agreed system
python3 scripts/ds_swift.py audit path/to/app --tokens path/to/app/design-system.json --base main
```

`audit` exits with 1 when it finds something, so it can run in a pre-commit hook or CI.

## Supported

| Framework | Status |
|---|---|
| SwiftUI | Supported |
| React / CSS | Planned |

## Folder

```
SKILL.md            Instructions Claude follows
references/         How to judge drift versus deliberate choices
scripts/ds_swift.py Scanner, docs page generator and audit
templates/          design-system.json, DESIGN-SYSTEM.md, brand.json to start from
examples/           Output generated from the sample app
tests/              Tests and the fictional sample app
```

## Limits

- The scanner uses pattern matching, not a Swift compiler. It can miss values built in unusual ways; Claude spot-checks findings before reporting them.
- The docs page shows values, not rendered native components. Spring animations are approximated in the browser.

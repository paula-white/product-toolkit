---
name: design-system
description: Derive a design system from an existing codebase instead of starting from a blank one, then keep new code in line with it. Use when the user asks to extract, document, audit or tidy a product's colours, type, spacing, radii, shadows, opacity or motion, asks "what's our design system", or wants new code checked for hardcoded values. SwiftUI is supported today; for other frameworks say so and fall back to manual review.
---

# Design system

A design system built from the product, not the other way round. Code is the source of truth. The person decides what becomes the system; this skill finds the evidence and keeps it honest.

## The four phases

Run them in order. Never skip ahead to refactoring. `<skill dir>` is the folder this file is in (usually `~/.claude/skills/design-system`). The script needs only Python 3 and git.

### 1. Extract (read-only)

```bash
python3 <skill dir>/scripts/ds_swift.py extract <repo> --out <scratch dir>
```

Writes `inventory.md` (read this), `inventory.json` (every occurrence, with file:line) and `index.html`: a docs page styled in the product's own colours and fonts, taken from its tokens. Pass `--brand brand.json` (`name`, `wordmark` lines, `mark`, `specimen`) to set the wordmark and copy. Preview with `python3 -m http.server` in the out folder. Tests and build folders are skipped; add `--exclude 'glob'` for anything else.

Token descriptions come from the `///` comments above each token, so the code stays the source of truth. If the project has a `design-system.json`, the page shows the primary colour first and restricted colours in their own group.

Then read `references/judgement.md` and write the user a short summary, not the raw inventory:
- What already exists and how well it's adopted (tokens, shared components).
- The handful of findings that matter most, each with numbers and file:line.
- What looks like drift versus what looks deliberate. Ask about anything you can't tell.

Spot-check at least three findings by opening the code before reporting them. The scanner uses regexes and can miscount.

### 2. Propose (the user decides)

Turn the inventory into a proposed system: colours (primitive and semantic names), type scale, spacing scale, radii, shadows, opacity steps, motion presets, plus **exceptions**: files or patterns that are deliberately outside the system (expressive or brand moments, generated art, animation physics).

Read `references/best-practices.md` first: benchmarks from Apple's HIG, Material 3 and WCAG (naming, about 6–10 type sizes, a 4pt grid with 8pt rhythm, 3–5 radii, 4–6 opacity steps, 2–4 icon sizes, contrast and touch-target minimums). Say where the proposal follows them and where it departs on purpose.

Propose names too, following the Naming section: primitives for raw values, semantic tokens for jobs, one scale pattern per category. Show current name → suggested name, and treat renaming as its own step (it touches every screen).

After any change to the system, re-run extract so the page stays current.

Derive scales from what the product already uses most. Don't impose a textbook 4/8pt grid or a stock type ramp. Present each decision as a choice with the evidence ("17 ×16 and 18 ×15 are both doing body text: keep one?"). Wait for answers.

Once agreed, write two files into the project (only with the user's go-ahead):
- `design-system.json`: machine-readable, used by the audit and the docs page. Start from `templates/design-system.json`. Besides scales and exceptions it can name a `primary` colour and `restricted` tokens: colours kept for one job (like an effect), with `label`, `why` and the `only` paths where they're allowed, and `functional` type names whose colours (black and white at set strengths, say) are shown apart from the palette. `icons` records the icon sizes (name → size, weight, use) shown above the icon library. `hidden` lists paths (or `view:Name` for one view, like a testing badge inside a real screen) for features that ship switched off or testing-only UI: they're left off the page and out of the audit until they're turned on. `components` groups the reusable views into families (`"Buttons": {"members": [...], "note": "..."}`, `"collapsed": true` for a compact list, `"screens"` to mark screens): the page then shows each component's inputs, variants, the tokens it's built from and where it's used. To show what each looks like, put a PNG per component in the output's `components/` folder, named after the component (`components/PrimaryButton.png`): photographed from a gallery screen in a UI test, exported from previews, or cropped by hand. Extra examples (states, variants, other content) go beside it as `Name--what-it-shows.png` (`PrimaryButton--disabled.png`), in the order they were taken. On the page every component gets a tile of the same shape; clicking one opens its own page with its examples, properties, variants, tokens and where it's used. A switch at the top of the menu changes between Design (colour, type, spacing and the other foundations) and Components (every component, listed under its family). `pages` adds the project's own pages to the Design view, opt-in: each has a `title`, `kicker`, `note`, optional `rules` (with `rules_title`) and `groups` of pictures (`label`, `when`, `note`, and `images` as paths or globs from the project root), shown on same-shape tiles with their size and weight. Use it for brand art the code can't explain, like illustration or seasonal artwork; the skill never adds such a page by itself. Without it, components are listed under one heading and any type named `…View`, `…Screen`, `…Sheet` or `…Page` counts as a screen.
- `DESIGN-SYSTEM.md`: the human version: each token, what it's for, when to break the rules. Start from `templates/DESIGN-SYSTEM.md`.

### 3. Audit (ongoing)

```bash
python3 <skill dir>/scripts/ds_swift.py audit <repo> --tokens <repo>/design-system.json [--base main]
```

Checks only lines added since `--base` (default HEAD, uncommitted work and untracked files included). Flags colour literals (naming the matching or nearest token), type sizes, spacing and radii outside the scales, and restricted tokens used outside their allowed paths (checked even inside exceptions). Exit code 1 when anything is flagged.

Report findings in three groups: **fix** (clearly drift), **ask** (could be deliberate), **system gap** (a new value that's justified and the system should grow to include it). A gap is a good outcome, not a failure.

### 4. Refactor (only when asked)

Never as part of 1–3. When the user asks: one screen or component at a time, smallest diff, no visual change unless agreed, and it's not done until it has been checked rendered (simulator or preview screenshot). Say plainly if you couldn't look at it. Avoid big refactors close to a release.

## Rules

- Phases 1–3 never edit product code.
- Every finding has a file:line and a count. No vague "inconsistent spacing".
- Don't claim anything about how something looks without seeing it rendered.
- Not every deviation is a mistake. When unsure, ask; don't "fix".
- Project specifics (brand rules, known exceptions) belong in that project's `DESIGN-SYSTEM.md`, not in this skill.

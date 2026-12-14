---
name: design-system
description: Create a design system from a few values (a hex or two, fonts, platform) before any code or Figma exists, or derive one from an existing codebase, then keep new code in line with it. Use when the user wants to start a design system, brand foundations, colour palette, type scale or tokens from scratch; asks to extract, document, audit or tidy a product's colours, type, spacing, radii, shadows, opacity or motion; asks "what's our design system"; or wants new code checked for hardcoded values. Code extraction and audit support SwiftUI and the web (CSS, SCSS, Less, Tailwind, React, HTML, Vue, Svelte, web components); creation outputs CSS, SwiftUI and W3C design tokens.
---

# Design system

A design system built from the product, not the other way round. Code is the source of truth. The person decides what becomes the system; this skill finds the evidence and keeps it honest.

Two ways in:
- **No code yet** (or a new product, or a rebrand): start at **0. Create**. A few values in, a whole system out, with a page to judge it on. This replaces the first round of Figma work: foundations, components and a sample screen, in light and dark.
- **Code already exists**: start at **1. Extract**.

## 0. Create (from a few values)

Ask only for what you can't sensibly default, in one short message. Required: **one brand colour (hex)**. Worth asking: a second brand colour, a neutral or background they love, fonts, platform (iOS, web, Android), and a feel (calm, balanced, bold, editorial, playful, precise). If the user gives a logo, a screenshot or a reference site, read the colours and type from it and say what you took. Anything they don't answer gets a default; say which.

Write `seed.json` (start from `templates/seed.json`) in a scratch or design folder, not in product code, then:

```bash
python3 <skill dir>/scripts/ds_create.py seed.json --out <dir>
cd <dir> && python3 -m http.server 4400
```

It builds, using `references/best-practices.md`:
- **Colour:** an 11-step ramp per brand colour in OKLCH (the exact seed is one of the steps), a neutral ramp tinted by the brand, error/success/warning ramps, and semantic jobs for light and dark (`background`, `surface`, `textPrimary`, `textSecondary`, `borderStrong`, `primary`/`onPrimary`, `primaryText`, `primaryContainer`, `focusRing`, `inverseSurface`/`onInverseSurface`/`inversePrimary` for toasts and tooltips, status colours). Supporting brand colours (`accents`) get a ramp, stay exact in both modes, get an `on` label colour picked to read on them, and a rule per mode: fine as text, large text only, or fills only. Warm ramps lean yellow as they lighten and red as they darken, so a pale brown reads cream, not blush. Every text and control pair is checked against WCAG AA; where the brand colour can't do a job (neon yellow as text on white), the job uses the nearest step that can, and the overview says so.
- **Type:** eight roles (hero, display, headline, title, subtitle, body, label, caption) on a modular scale from the platform's body size; line heights on the 4pt grid. iOS + system font snaps to Apple's text styles so Dynamic Type works.
- **Spacing** on a 4pt grid, **radii** from the feel, **elevation**, **opacity**, **motion**, **icon sizes** and **touch targets** for the platform.
- **Files:** `tokens.json` (W3C design tokens, for any tool), `tokens.css`, `Tokens.swift` (`AppColor`, `AppFont`, `Metrics`, `Opacity`, `Motion`), `design-system.json` (same format the audit uses), `DESIGN-SYSTEM.md`, and `index.html`: a docs page that wears the system, with live HTML components and a sample screen, switchable between light and dark.

Then review it with the user like a design crit, not a data dump:
- Show the page. Lead with the decisions the script made for them and any open questions (the overview lists both).
- Offer changes as seed edits and re-run: "punchier" → `feel: bold` or `ratio`; "the dark background should be our charcoal" → `semantic.dark.background`; a font that only has one weight → `weights: [400]`. Never hand-edit the outputs: the seed is the source of truth until code exists.
- Push back when a request breaks a benchmark (body under 16pt, more than ten type sizes, text under 4.5:1), and say what it costs. The user can still overrule.

Seed options: `name`, `platform`, `feel`, `ratio`, `base`, `shape` (sharp, soft, round), `colors` (`primary`, `secondary`, `tertiary`, `neutral`; or a list of hexes; these get button and text jobs), `accents` (supporting colours by name, `{"butter": "#F3D27A"}` or `{"hex", "use"}`: decoration, tiles, badges), `hueShift` (false keeps every ramp on its seed's hue), `status` (override error/success/warning), `fonts.display` / `fonts.body` (a family name, or `{family, weight, weights, file}`; `file` is a local font file to copy in), `semantic.light` / `semantic.dark` (pin any job to a hex), `specimen` (sample text).

`tests/cases/create-cases.json` pins what the generator makes of a set of seeds, so a colour or type change can't slip in unnoticed. After a deliberate change to those rules, run `tests/cases/make_cases.py` and commit the new file.

The skill stops at the system. Logos, imagery, icon style and signature motion are the brand designer's call: don't generate them.

Fonts named in the seed load from Google Fonts on the docs page; for a licensed font, pass `file`.

When the user is happy: copy the platform file (`Tokens.swift` or `tokens.css`) and `design-system.json` into the project (with their go-ahead), keep `seed.json` beside them, and build screens with the semantic names only. From then on the code is the source of truth: phases 1–4 apply.

## The five phases for existing code

Run them in order. Never skip ahead to refactoring. `<skill dir>` is the folder this file is in (usually `~/.claude/skills/design-system`). The script needs only Python 3 and git.

### 1. Extract (read-only)

```bash
python3 <skill dir>/scripts/ds_swift.py extract <repo> --out <scratch dir>   # SwiftUI
python3 <skill dir>/scripts/ds_web.py extract <repo> --out <scratch dir>     # web
```

Pick the scanner by what the code is: `.swift` files → `ds_swift.py`; CSS, SCSS, Less, Tailwind, React (`.jsx`/`.tsx`), HTML, Vue, Svelte or web components (Lit, Stencil, plain `customElements.define`) → `ds_web.py`. Both write the same inventory and page.

The web scanner reads stylesheets, `<style>` blocks, `style=""` attributes, React `style={{…}}` objects and styled-components / `css` template literals. For web components it reads Lit's `static styles = css`…``, `<style>` in a shadow root's template, constructable stylesheets (`replaceSync`) and Stencil's `styleUrl`; `:host` reads as the element's own tag (`:host([variant="ghost"]) button` → `x-button[variant="ghost"] button`) and other selectors are scoped inside it, so findings say which component they're in. Each custom element becomes a component on the Components view: attributes and properties (`observedAttributes`, Lit `@property` and `static properties`, Stencil `@Prop`; `@state` is internal and left out), variants (attribute values its styles pick out, a TypeScript union, and values written where it's used), slots, parts, and theming hooks: CSS custom properties it reads with a fallback that nothing defines, which are its styling API rather than missing tokens. JSDoc `@slot`, `@csspart` and `@cssprop` describe them. Used in counts every `<x-button` in pages, templates and JSX. CSS custom properties (and SCSS `$variables`) are the existing tokens, and every `var()` counts as a use; values set again under another selector (a dark theme, a breakpoint) are listed with them. rem is converted to px at the root size, so 0.875rem and 14px count as one size, and each size remembers whether it's in rem (follows the reader's browser text-size setting) or px (doesn't). rgba() and hsl() colours become a hex plus an alpha. It adds a Breakpoints section (`@media` widths; a `max-width: 767px` beside `min-width: 768px` counts as one) and a Contrast check: every text colour against what it sits on, WCAG 2.2 AA (3:1 for large text), with any transparency blended in. "Same rule" pairs set both colours together; "page" pairs set only the text and are checked against the page background, using the background a stylesheet gives its own page (a blog with a light background) before the site's. Open "page" failures to confirm where the text really sits before reporting them. Text over images and gradients isn't checked. A States section reads hover, focus, active and disabled styles: focus outlines removed with nothing in their place (WCAG 2.4.7), focus rings under 3:1 against the page (1.4.11), how many different focus styles there are (one is usual), things with a hover style but no focus style of their own, hover colours and disabled styles. `node_modules`, build output (`dist`, `build`, `.next`…), minified files, tests and stories are skipped. React components (function and arrow components, `memo`, `forwardRef`) are components too: props from the destructuring and the TypeScript props type, variants from props typed as a set of strings plus the values written where they're used, the JSDoc above, tokens, what they're built from and where they're used. A route's main component (a `pages/`, `routes/` or `app/` file's default export, or a name ending in Page, Screen, Route or Layout) is a page; helpers in the same file and anything under a `components/` folder are components. Providers and other components that draw nothing can be hidden with `"view:Name"`.

**Tailwind** (3 and 4) is picked up on its own from `tailwind.config.*`, `@tailwind`, `@import "tailwindcss"` or `package.json`. The theme is read as text, never run: `theme` and `theme.extend` in the config (v3), `@theme` variables (v4), and Tailwind's default theme for the rest, from the project's `node_modules/tailwindcss` when installed or a bundled copy of the v3 defaults (v4's OKLCH palette is approximated by v3's until the project is installed; the inventory says which). Classes are read from `class`, `className`, `:class`, `cn()`/`clsx()`/`twMerge()`, `cva()`/`tv()` (each variant on its own), `tw```, and `@apply`. Each utility counts as its value (`p-4` is 16px, `md:` a 768px breakpoint, `text-sm` 14px in rem) and as a use of the theme key behind it: the project's own keys and the default-palette colours it uses are its tokens; arbitrary values (`p-[13px]`, `bg-[#3d5afe]`) are the literals. A config colour written as `hsl(var(--primary))` counts as a use of `--primary` too. Each element's class list is read together, so `text-*` on `bg-*` is a contrast pair, `focus:outline-none` with no `focus:ring-*` is a removed focus style, and `dark:` styles are left out of the light-page checks.

Writes `inventory.md` (read this), `inventory.json` (every occurrence, with file:line) and `index.html`: a docs page that wears the product's own look. For SwiftUI the colours and fonts come from its tokens; for web, from the site itself (page background and text, heading and body fonts, heading weight and case, the accent its links and buttons use, button corners, and its navigation, active state included). With nothing to go on (no colour tokens) the page is plain: white, black text, the system font. Each foundation opens with the benchmark from `references/best-practices.md`, what the product has, and how many to cut, starting with values used once and near-misses. Pass `--brand brand.json` (`name`, `wordmark` lines, `mark`, `specimen`) to set the wordmark and copy. Preview with `python3 -m http.server` in the out folder. Tests and build folders are skipped; add `--exclude 'glob'` for anything else.

Token descriptions come from the `///` comments above each token, so the code stays the source of truth. If the project has a `design-system.json`, the page shows the primary colour first and restricted colours in their own group.

Then read `references/judgement.md` and write the user a short summary, not the raw inventory:
- What already exists and how well it's adopted (tokens, shared components).
- The handful of findings that matter most, each with numbers and file:line.
- What looks like drift versus what looks deliberate. Ask about anything you can't tell.

The Components view has its own health check (unused, lookalikes with the same inputs, too many on/off switches or inputs, undocumented, not in a family): report it with the design findings, and treat lookalikes as a question, since two versions can be on purpose. Without pictures the components show as a table; with them, as cards. If the Components view has no pictures, say so when you report Discover and offer the gallery (see Component pictures under Publish): the page itself tells the user the same, with what to ask. Spot-check at least three findings by opening the code before reporting them. The scanner uses regexes and can miscount.

Before calling a cluster of values drift, read the comments above it and ask: work that shows other brands or recreates other products (a case study, a co-branded page) is deliberate. When the user confirms, record it in design-system.json `exceptions`: a path glob for whole files (`src/store/*`), or `"selector:.brand-*"` for rules inside a shared stylesheet. Re-run: they're left out of every count, the page's look and the audit, and the inventory says how many values were set aside.

### 2. Propose (the user decides)

Turn the inventory into a proposed system: colours (primitive and semantic names), type scale, spacing scale, radii, shadows, opacity steps, motion presets, plus **exceptions**: files or patterns that are deliberately outside the system (expressive or brand moments, generated art, animation physics).

Read `references/best-practices.md` first: benchmarks from Apple's HIG, Material 3 and WCAG (naming, about 6–10 type sizes, a 4pt grid with 8pt rhythm, 3–5 radii, 4–6 opacity steps, 2–4 icon sizes, contrast and touch-target minimums). Say where the proposal follows them and where it departs on purpose.

Propose names too, following the Naming section: primitives for raw values, semantic tokens for jobs, one scale pattern per category. Show current name → suggested name, and treat renaming as its own step (it touches every screen).

After any change to the system, re-run extract so the page stays current.

Derive scales from what the product already uses most. Don't impose a textbook 4/8pt grid or a stock type ramp. Present each decision as a choice with the evidence ("17 ×16 and 18 ×15 are both doing body text: keep one?"). Wait for answers.

Once agreed, write two files into the project (only with the user's go-ahead):
- `design-system.json`: machine-readable, used by the audit and the docs page. Start from `templates/design-system.json`. Besides scales and exceptions it can name a `primary` colour and `restricted` tokens: colours kept for one job (like an effect), with `label`, `why` and the `only` paths where they're allowed, and `functional` type names whose colours (black and white at set strengths, say) are shown apart from the palette. `icons` records the icon sizes (name → size, weight, use) shown above the icon library. `hidden` lists paths (or `view:Name` for one view, like a testing badge inside a real screen) for features that ship switched off or testing-only UI: they're left off the page and out of the audit until they're turned on. `components` groups the reusable views into families (`"Buttons": {"members": [...], "note": "..."}`, `"collapsed": true` for a compact list, `"screens"` to mark screens): the page then shows each component's inputs, variants, the tokens it's built from and where it's used. To show what each looks like, put a PNG per component in the output's `components/` folder, named after the component (`components/PrimaryButton.png`): photographed from a gallery screen in a UI test, exported from previews, or cropped by hand. Extra examples (states, variants, other content) go beside it as `Name--what-it-shows.png` (`PrimaryButton--disabled.png`), in the order they were taken. On the page every component gets a tile of the same shape; clicking one opens its own page with its examples, properties, variants, tokens and where it's used. A switch at the top of the menu changes between Design (colour, type, spacing and the other foundations) and Components (every component, listed under its family). `decisions` records a count the user has settled on, against the general benchmark: `"type": {"keep": 12, "why": "…", "date": "…"}` (also `spacing`, `shape`, `elevation`, `opacity`, `breakpoints`). That section's box then shows their number and reason instead of the benchmark, says "On target" or how many are left to go, and changes as soon as they change it; remove it to get the benchmark back. Write one when the user says they're keeping a number on purpose ("keep 12 type sizes, the editorial pages need them"), with today's date. `pages` adds the project's own pages to the Design view, opt-in: each has a `title`, `kicker`, `note`, optional `rules` (with `rules_title`) and `groups` of pictures (`label`, `when`, `note`, and `images` as paths or globs from the project root), shown on same-shape tiles with their size and weight. Use it for brand art the code can't explain, like illustration or seasonal artwork; the skill never adds such a page by itself. Without it, components are listed under one heading and any type named `…View`, `…Screen`, `…Sheet` or `…Page` counts as a screen.
- `DESIGN-SYSTEM.md`: the human version: each token, what it's for, when to break the rules. Start from `templates/DESIGN-SYSTEM.md`.

### 3. Publish (tokens and agent rules)

The page to share is the design system page Discover makes: it wears the product's look, and re-running Discover with the agreed `design-system.json` keeps it current. Anyone who wants their own public site can build it from that page and these files. Once `design-system.json` holds agreed values, offer what code and AI agents read:

```bash
python3 <skill dir>/scripts/ds_publish.py <repo> --out <folder> [--agents CLAUDE.md]
```

It builds only from what was approved: the values in `design-system.json` and the words in `DESIGN-SYSTEM.md` beside it. Writes `tokens.json` (W3C tokens for code, Figma plugins and other tools) and `agent-rules.md` (the values, restricted colours, components to reuse and the audit command, in the words coding agents need). `--agents CLAUDE.md` (or `AGENTS.md`, `.cursor/rules/…`) writes the rules into that file between marker comments and replaces only that block next time; ask before touching the file. The same system always gives the same files, so re-publish after every agreed change.

**Component pictures (optional).** The design system page shows a component's picture when there's one in its `components/` folder (`<Name>.png`, and `<Name>--<variant>.png` for more examples). The skill can't draw a product's components itself. If the user wants pictures, offer a gallery that photographs them, and build it only with their go-ahead (it's product code), on a branch:
- **iOS:** a gallery screen opened only by a launch argument (`-componentGallery`), showing each component alone in each variant, plus a UI test that photographs each one, and a script that runs it into the design system page's `components/` folder.
- **Web:** a route that exists only in development (`/__gallery`), showing the same, plus a script that opens it in the browser at a fixed width and saves one picture per component.

Keep it out of the shipped app or site. Re-run the photographs when a component changes.

### 4. Audit (ongoing)

```bash
python3 <skill dir>/scripts/ds_swift.py audit <repo> --tokens <repo>/design-system.json [--base main]   # SwiftUI
python3 <skill dir>/scripts/ds_web.py audit <repo> --tokens <repo>/design-system.json [--base main]     # web
```

For web, `colors` in design-system.json are keyed by CSS variable (`"--brand": "#3D5AFE"`), so the audit suggests `var(--brand)`; for Tailwind, key them by theme name (`"brand"` or v4's `"--color-brand"`) and it suggests the class (`bg-brand`). Tailwind classes are checked too: an arbitrary value names the class to use instead (`p-[16px]` → `p-4`), a default-palette colour (`text-blue-600`) is flagged once the system has its own colours, and sizes, spacing, radii and responsive prefixes are checked against the scales; sizes, spacing and radii are in px; an optional `breakpoints` list flags new `@media` widths. `var()` values resolve before checking, so `padding: var(--space-4)` passes.

Checks only lines added since `--base` (default HEAD, uncommitted work and untracked files included). Flags colour literals (naming the matching or nearest token), type sizes, spacing and radii outside the scales, and restricted tokens used outside their allowed paths (checked even inside exceptions). Exit code 1 when anything is flagged.

Report findings in three groups: **fix** (clearly drift), **ask** (could be deliberate), **system gap** (a new value that's justified and the system should grow to include it). A gap is a good outcome, not a failure.

### 5. Refactor (only when asked)

Never as part of 1–3. When the user asks: one screen or component at a time, smallest diff, no visual change unless agreed, and it's not done until it has been checked rendered (simulator, preview or browser screenshot). Say plainly if you couldn't look at it. Avoid big refactors close to a release.

## Rules

- Phases 0–4 never edit product code. Create and Publish write only to their `--out` folder; Publish's `--agents` touches only its own marked block, and only with the user's go-ahead.
- Every finding has a file:line and a count. No vague "inconsistent spacing".
- Don't claim anything about how something looks without seeing it rendered.
- Not every deviation is a mistake. When unsure, ask; don't "fix".
- Project specifics (brand rules, known exceptions) belong in that project's `DESIGN-SYSTEM.md`, not in this skill.

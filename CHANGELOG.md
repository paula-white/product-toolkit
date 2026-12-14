# Changelog

## Unreleased

### design-system

- Page: one logo at the top of the menu: the brand file's wordmark, else a logo or site-logo image, else the product's own name (the site's `<title>`, or the app's display name), fitted without breaking words. Favicons and app icons aren't used. No footer. Components get a health check: unused, lookalikes that take the same inputs, too many on/off switches or inputs, undocumented, not in a family, with a good-practice line. Drift findings are one row per kind; inline colours are one tile per colour with its opacities as steps.
- Page: the Design menu uses the same small list as Components. A component without a picture shows how to use it, written from its own code (`HitCard(affirmation: affirmation)`, `.modifier(LineReveal(progress: progress))`, `<Badge label={label} tone="neutral" />`), not an empty frame; every component's panel has a Usage block.
- Page menu: Design and Components stacked, each with its own menu that opens and closes, in place of the switch. Components always has a view: until any component is photographed it shows them as a table by family (what each is for, what it takes, how often it's used; each row opens its page), with how to add a component gallery so they become cards; with none found it says what the skill looks for. Long product names wrap in the menu.
- SKILL.md: an optional step that photographs components into the design system page's `components/` folder (iOS launch argument plus UI test; web dev-only route plus browser script), with the user's go-ahead.
- Components in folders the system sets outside it (`exceptions`, `hidden`) no longer fall under Other on the page; listed in a family, they still show.
- Pages wear the site's real heading style: classes like `.display` count as headings, a variable font's exact weight and width (Archivo 880, `'wdth' 125`) are kept and loaded from Google Fonts, and a site built on tokens takes its accent from its most-used colour token. Section headings on the audit page are smaller (40–64px, from 72–140px).
- Web: React components are components: props (destructured and typed), variants from string-literal unions and the values used, JSDoc, tokens, built from, uses; a route's main component is a page. They show on the audit's Components view and, once approved, on the published page.
- Web: selector exceptions (`"selector:.brand-*"` in `exceptions`) leave rules out of the inventory, the page's look and the audit, for deliberate work inside a shared stylesheet.
- Web: a page area with its own background (`.blog-page`) is what its components (`BlogCard.css`) and selectors named after it (`.nav-pills-blog`) are contrast-checked against, not the site's main background.
- Web: a token defined at `:root` or top level wins over the same name set under a class, whichever file is read first.
- Web fixes from a real site: a colour reached through a defined `var()` or `$variable` is a token use, not a literal (literal counts were inflated); `font:` shorthands with `clamp()` or units like `cqw` no longer read the weight as the size; custom properties written by scripts as CSS text, by prefix (`--ds-${role}`) or as `['--h' as string]` keys aren't reported as missing; text on see-through fills isn't contrast-checked; a parent's `:focus-within` style and `:focus:not(:focus-visible)` don't count as focus removed.
- Publish: `ds_publish.py` turns the agreed system into `tokens.json` (W3C) and `agent-rules.md`, built only from design-system.json and DESIGN-SYSTEM.md; `--agents` writes the rules into CLAUDE.md or AGENTS.md between markers, replacing only that block. The page to share stays the design system page from Discover.
- Tailwind 3 and 4: the theme from `tailwind.config.*` (read as text, never run) or `@theme`, Tailwind's default theme from the project's `node_modules` or a bundled copy, and every utility class in `class`, `className`, `:class`, `cn()`/`clsx()`, `cva()`, `tw``` and `@apply`, counted as values and as uses of the theme. Contrast and focus checks read each element's class list. The audit names the class to use for an arbitrary value and flags default-palette colours outside the system.
- Web: `oklch()` colours, and bare HSL channels (`--primary: 222 47% 11%`) as colour tokens.
- Audit findings are listed in file and line order.
- Web components: styles in Lit's `css```, a shadow root's `<style>`, constructable stylesheets and Stencil's `styleUrl` are read, with `:host` as the element's own tag and other selectors scoped inside it. Each custom element is a component: attributes and properties, variants, slots, parts, theming hooks (CSS custom properties read with a fallback, no longer reported as missing), tokens, and where it's used. A Custom elements section in the inventory.
- Audit: CSS inside JavaScript (`css```, styled-components, `<style>` and `style=""` in templates) is checked as CSS, so a colour written there is no longer missed.
- Web: a `var()` fallback that is itself a `var()` resolves.
- Decisions: `"decisions"` in design-system.json records a count the team has settled on (`"type": {"keep": 12, "why": …, "date": …}`). That section shows their number and reason instead of the benchmark, and "On target" or how many to go.
- Web: a States section and health-check findings for focus removed with nothing in its place (WCAG 2.4.7), focus rings under 3:1 (1.4.11), the number of focus styles, hover without focus, hover colours and disabled styles.
- Web support: `ds_web.py extract` and `audit` for CSS, SCSS, Less, React, HTML, Vue and Svelte. Custom properties as tokens with var() usage, rem converted to px, rgba/hsl split into colour and alpha, a Breakpoints section, and audit hints that name the `var()` to use.
- Docs page: each foundation opens with its benchmark (6–10 type sizes, 3–5 radii, 3–5 breakpoints…), the count today, and how many to cut. Web pages wear the site's own colours, fonts, headings and navigation; with nothing to go on the page is plain instead of borrowing a look.
- Web: contrast check of every text colour against what it sits on (WCAG 2.2 AA, alpha blended, each page's own background), shown on the Colour page and in the health check.
- Web: breakpoints written as a max-width just below a min-width count as one.
- Web: custom properties set from JavaScript (`setProperty('--x')`) aren't reported as missing; `!important` sizes count; print styles are left out.
- Shared code (colour maths, drift, the docs page) moved to `ds_core.py`; the Swift scanner's output is unchanged.
- Create: a whole design system from a seed (one hex is enough), before any code exists. OKLCH ramps that keep the brand colour exactly, light and dark themes with every text and control pair checked against WCAG AA, a type scale, spacing, radii, elevation, opacity, motion and platform defaults. Writes tokens.json (W3C), tokens.css, Tokens.swift, design-system.json, DESIGN-SYSTEM.md and a docs page with live components and a sample screen in light and dark.
- Create: supporting brand colours (`accents`): a ramp each, exact in both modes, an automatic label colour, and a per-mode rule for text use.
- Create: inverse surface, text and primary for toasts, tooltips and snackbars, contrast-checked in light and dark.
- Create: warm ramps shift hue (yellow as they lighten, red as they darken) so pale tints read cream, not pink. `hueShift: false` turns it off.
- Expected-output cases (`tests/cases/create-cases.json`) so colour and type changes can't slip in unnoticed.
- Docs page opens on the sidebar and overview (no header).
- Shows each token's `///` description from the code.
- `design-system.json` can name a `primary` colour and `restricted` tokens (allowed paths, label, reason). Restricted colours get their own group, one block per shared rule; the audit flags them anywhere else.
- `functional` types in `design-system.json` (named black/white strengths for glass, shadows, borders) get their own section, out of the palette.
- Inline colours in exception folders are left off the page.
- Components: reusable views, button styles and modifiers, with inputs, variants, tokens, what they're built from and where they're used; grouped into families from design-system.json.
- Design and Components are two views with a switch in the menu; the Components menu lists every component under its family. Components show as same-shape tiles; clicking one opens its own page with every example (`Name--what-it-shows.png`), properties, variants, tokens and where it's used.
- Opt-in project pages: `pages` in design-system.json adds pages of pictures (groups, notes, rules) to the Design view, for brand art like illustration.
- Semantic tokens that point at values or other tokens (Spacing.space16, Palette.textSecondary) are resolved, so the page still counts them.
- Naming section in best-practices.md (primitive vs semantic tokens, role names, on- pairs, scale patterns, word order, casing); Propose suggests names.
- Shadows wrapped in a helper (a named elevation) are found and labelled with the helper's name.
- Opacities in exception folders are left off the page and out of drift checks.
- `hidden` accepts `view:Name` to leave out one view inside a file.
- references/best-practices.md: benchmarks for type, spacing, shape, colour, opacity, icons, touch targets, elevation and motion. Health check flags spacing off a 4pt grid and more than ten text sizes.
- Icons section: every SF Symbol in the code, drawn from the real set on macOS, with uses, places and the agreed icon sizes.
- Typography shows each style's real text and the view it's in; icons and emoji get their own groups; one block per typeface.
- `hidden` in design-system.json leaves switched-off features off the page and out of the audit.
- Dynamic Type check knows `.custom(_:size:)` and text styles scale and `.system(size:)` does not, and leaves icons out.
- Audit lists both options when a value is equally close to two steps.

## 2026-12-11

### design-system 0.1.0 (beta)

- Extract: inventories colours, type, spacing, radii, shadows, opacity and motion in SwiftUI code, with existing tokens and how much they're used.
- Flags unused tokens, lookalike colours, inline values that match a token, probable drift and fixed font sizes.
- Generates a docs page styled from the product's own tokens and fonts, with an optional `brand.json`.
- Audit: checks changed lines against `design-system.json`, suggests the nearest token, skips listed exceptions, exits 1 on findings.

# Changelog

## Unreleased

### design-system

- Docs page opens on the sidebar and overview (no header).
- Shows each token's `///` description from the code.
- `design-system.json` can name a `primary` colour and `restricted` tokens (allowed paths, label, reason). Restricted colours get their own group, one block per shared rule; the audit flags them anywhere else.
- `functional` types in `design-system.json` (named black/white strengths for glass, shadows, borders) get their own section, out of the palette.
- Inline colours in exception folders are left off the page.
- Components: reusable views, button styles and modifiers, with inputs, variants, tokens, what they're built from and where they're used; grouped into families from design-system.json.
- Design and Components are two views with a switch in the menu; the Components menu lists every component under its family. Components show as same-shape tiles; clicking one opens its own page with every example (`Name--what-it-shows.png`), properties, variants, tokens and where it's used.
- Illustration page: image assets grouped into sets (numbered versions together), each with its size, file weight and where it's used; `illustration` in design-system.json adds labels, dates, notes and rules for adding one.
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

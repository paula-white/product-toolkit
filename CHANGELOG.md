# Changelog

## 2026-12-11

### design-system 0.1.0 (beta)

- Extract: inventories colours, type, spacing, radii, shadows, opacity and motion in SwiftUI code, with existing tokens and how much they're used.
- Flags unused tokens, lookalike colours, inline values that match a token, probable drift and fixed font sizes.
- Generates a docs page styled from the product's own tokens and fonts, with an optional `brand.json`. Opens on the sidebar and overview.
- Audit: checks changed lines against `design-system.json`, suggests the nearest token, skips listed exceptions, exits 1 on findings.

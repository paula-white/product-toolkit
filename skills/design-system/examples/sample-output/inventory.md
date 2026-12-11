# Design system inventory

`SampleApp` · 4 Swift files scanned (tests excluded).

## Tokens the code already defines

| Token | Kind | Value | Uses | Files |
|---|---|---|---|---|
| `Palette.ink` | color | #1C1B22 | 3 | 2 |
| `Palette.paper` | color | #FAF6EE | 1 | 1 |
| `Palette.paperWarm` | color | #FBF5EC | 1 | 1 |
| `Palette.coral` | color | #FF6B5B | 1 | 1 |
| `Palette.teal` | color | #1FB5A8 | 1 | 1 |
| `Palette.plum` | color | #6B3FA0 | 0 | 0 |
| `Palette.glow` | color | #FFD23F | 1 | 1 |
| `AppFont.display(size:)` | font-family | Fraunces-Black | 2 | 2 |
| `AppFont.body(size:)` | font-family |  | 0 | 0 |

**Defined but unused:** `Palette.plum`, `AppFont.body(size:)`

## Colour literals outside token definitions

Hex values written inline rather than through a token.

1 uses, 1 distinct values.

| Value | Uses | Files |
|---|---|---|
| #FF6C5C | 1 | 1 |

**Used once:** #FF6C5C at `Screens/SettingsView.swift:20`

**Literals that are (nearly) an existing token:**

- `Screens/SettingsView.swift:20` #FF6C5C ≈ `Palette.coral` (#FF6B5B, ΔE 0.5)

**Near-duplicate colours** (ΔE < 8, hard to tell apart):

- #FF6B5B / #FF6C5C (ΔE 0.5)
- #FAF6EE / #FBF5EC (ΔE 0.9)

## System colours

3 uses, 3 distinct values.

| Value | Uses | Files |
|---|---|---|
| system:.black @0.12 | 1 | 1 |
| system:.black @0.5 | 1 | 1 |
| system:.white | 1 | 1 |

**Used once:** system:.black @0.5 at `Screens/HomeView.swift:42`, system:.white at `Screens/HomeView.swift:46`, system:.black @0.12 at `Screens/HomeView.swift:47`

## Type sizes (all families)

9 uses, 5 distinct values.

| Value | Uses | Files |
|---|---|---|
| 17 | 4 | 2 |
| 13 | 2 | 2 |
| 15 | 1 | 1 |
| 34 | 1 | 1 |
| 40 | 1 | 1 |

**Used once:** 40 at `Screens/HomeView.swift:9`, 34 at `Screens/SettingsView.swift:9`, 15 at `Screens/SettingsView.swift:15`

## Type: family × size × weight

9 uses, 7 distinct values.

| Value | Uses | Files |
|---|---|---|
| system 17 | 2 | 2 |
| system 17 semibold | 2 | 1 |
| AppFont.display 34 | 1 | 1 |
| AppFont.display 40 | 1 | 1 |
| system 13 | 1 | 1 |
| system 13 semibold | 1 | 1 |
| system 15 | 1 | 1 |

**Used once:** AppFont.display 40 at `Screens/HomeView.swift:9`, system 13 at `Screens/HomeView.swift:41`, AppFont.display 34 at `Screens/SettingsView.swift:9`, system 15 at `Screens/SettingsView.swift:15`, system 13 semibold at `Screens/SettingsView.swift:32`

**Dynamic Type:** 7 fixed-size system fonts vs 0 text styles. Fixed sizes don't grow with the reader's text-size setting.

## Spacing (padding + stack spacing)

12 uses, 5 distinct values.

| Value | Uses | Files |
|---|---|---|
| 16 | 5 | 2 |
| 24 | 3 | 2 |
| 12 | 2 | 1 |
| 15 | 1 | 1 |
| 4 | 1 | 1 |

**Probable drift** (a rare value next to a common one): 15 ×1 → 16 ×5

**Used once:** 4 at `Screens/HomeView.swift:37`, 15 at `Screens/SettingsView.swift:17`

## Corner radii

3 uses, 3 distinct values.

| Value | Uses | Files |
|---|---|---|
| 15 | 1 | 1 |
| 16 | 1 | 1 |
| 8 | 1 | 1 |

**Used once:** 8 at `Screens/HomeView.swift:34`, 16 at `Screens/HomeView.swift:46`, 15 at `Screens/SettingsView.swift:35`

## Shadows

1 uses, 1 distinct values.

| Value | Uses | Files |
|---|---|---|
| r12 x0 y6 · .black.opacity(0.12) | 1 | 1 |

**Used once:** r12 x0 y6 · .black.opacity(0.12) at `Screens/HomeView.swift:47`

## Opacity values

4 uses, 4 distinct values.

| Value | Uses | Files |
|---|---|---|
| 0.12 | 1 | 1 |
| 0.5 | 1 | 1 |
| 0.68 | 1 | 1 |
| 0.7 | 1 | 1 |

**Used once:** 0.7 at `Screens/HomeView.swift:13`, 0.5 at `Screens/HomeView.swift:42`, 0.12 at `Screens/HomeView.swift:47`, 0.68 at `Screens/SettingsView.swift:16`

## Motion

2 uses, 2 distinct values.

| Value | Uses | Files |
|---|---|---|
| easeOut 0.3s | 1 | 1 |
| spring(response: 0.4, dampingFraction: 0.8) | 1 | 1 |

**Used once:** easeOut 0.3s at `Screens/HomeView.swift:17`, spring(response: 0.4, dampingFraction: 0.8) at `Screens/SettingsView.swift:24`

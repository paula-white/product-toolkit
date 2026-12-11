# Design system

Derived from the code on YYYY-MM-DD. The code is the source of truth; this file explains it. `design-system.json` is what the audit checks against.

## Colour

| Token | Value | Use it for |
|---|---|---|
| `Palette.ink` | #1C1B22 | Text and icons on light surfaces |
| `Palette.paper` | #FAF6EE | Main background |
| `Palette.accent` | #FF6B5B | One primary action per screen |

## Type

| Size | Role |
|---|---|
| 34 | Screen titles |
| 22 | Section titles |
| 17 | Body |
| 13 | Captions and metadata |

## Spacing

4 · 8 · 12 · 16 · 24 · 32. Use 16 inside cards and 24 between sections.

## Shape

8 for small elements, 16 for cards, 24 for sheets.

## Motion

| Preset | Value | Use it for |
|---|---|---|
| Quick | easeOut 0.2s | Taps, toggles |
| Settle | spring(response: 0.4, dampingFraction: 0.8) | Things moving into place |

## Exceptions

Places that deliberately sit outside the system, and why.

- `*/Motion/*`: effects tuned by feel.
- `*/Illustrations/*`: art, not interface.

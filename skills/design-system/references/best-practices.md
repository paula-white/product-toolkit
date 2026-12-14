# Design system benchmarks

Reference points for the Propose phase: what established systems settle on, so a proposal can say "this is normal" or "this is unusual, on purpose?". They are defaults, not rules. A brand moment can break any of them; the point is that it does so knowingly.

Sources: Apple Human Interface Guidelines (iOS), Material Design 3, WCAG 2.2.

## Type

- **Sizes: about 6–10 in total**, across every typeface. Apple's iOS text styles have 11 roles but only 10 distinct sizes; Material 3 has 15 roles (display, headline, title, body, label, each large/medium/small). Most products use fewer than the full set. More than about 12 almost always means drift.
- **Apple's text styles (default size):** largeTitle 34, title 28, title2 22, title3 20, headline 17 semibold, body 17, callout 16, subheadline 15, footnote 13, caption 12, caption2 11. System-font UI text should use these, not fixed sizes, so it follows the reader's text-size setting (Dynamic Type).
- **Custom fonts scale too** when set with `.custom(_:size:)` (scales with body) or `.custom(_:size:relativeTo:)`. `.custom(_:fixedSize:)` and `.system(size:)` do not.
- **Typefaces: one or two brand faces plus the system font.** Give each a job (display, voice, interface) and keep it to that job.
- **Per typeface, two to five sizes.** A display face needs a hero, a screen title, a card title and a button; a text face a lead and a body.
- **Weights: three or fewer** per typeface.
- **Steps should be visibly different.** Sizes 1–2pt apart read as a mistake, not a hierarchy. A modular scale (each step about 1.2–1.25× the last) is a common way to space them.
- **Body text: 16–18pt on phones.** iOS body is 17pt; Material body large is 16sp.
- **Buttons: one label style** (face, size, weight) for every button, so a tap target reads as one at a glance. Links inside a sentence can stay in the sentence's style.

## Spacing

- **A 4pt grid with an 8pt rhythm** is the common base: Material uses a 4dp grid for small adjustments and 8dp for layout; most iOS systems do the same in points.
- **A typical scale:** 4, 8, 12, 16, 24, 32, 48, 64. Some add 2 for hairline gaps and 20 for iOS-style screen margins.
- **Target: 90% or more of spacing values on the 4pt grid.** Values like 5, 7, 11 and 15 are usually drift. Exceptions that are measurements, not spacing (aligning a placeholder with a text field's inset, the knob inside a switch) can stay; note them.
- **Screen margins:** 16 or 20pt on iPhone; Material uses 16dp on compact screens.

## Shape

- **Corner radii: three to five values**, for example small (8), medium (12–16), large (20–28), plus capsule.
- **Nested corners should be concentric:** inner radius = outer radius − the padding between them, or the corners look pinched.

## Colour

- **A primary, a small neutral range, and semantic colours** (error, success) only where needed. Effect colours (gradients, blobs) live apart from the palette.
- **Contrast (WCAG 2.2 AA):** 4.5:1 for body text; 3:1 for large text (about 18pt regular, or 14pt bold) and for the edges of controls and meaningful icons.
- **Lookalikes:** two colours less than about 3 ΔE apart can't be told apart; merge them.

## Opacity

- **Four to six steps**, each with a job: faint fill, border, muted (placeholder, disabled), secondary text, softened primary. Scattered values between those steps are drift.
- **Check the result, not the number:** a 0.15 border can still fail 3:1 for a control that needs to look tappable.

## Icons

- **Two to four sizes.** SF Symbols are drawn to sit beside text of the same point size, so a symbol next to 17pt text is usually set at 17–18.
- **One weight per job** (light for navigation, say) rather than a weight per screen.

## Breakpoints (web)

- **About three to five widths.** Tailwind ships five (640, 768, 1024, 1280, 1536); Bootstrap six including its base. A max-width of 767 next to a min-width of 768 is one breakpoint written twice, not two.
- **Ranges, not devices:** pick widths where the layout breaks, not phone models.

## Touch targets

- **At least 44 × 44pt** (Apple) or **48 × 48dp** (Material), even when the visible icon is smaller.

## Elevation

- **Two to four shadow levels** at most; many systems use one. Dark interfaces often show depth with lighter surfaces instead of shadows.

## Motion

- **Durations of about 100–500ms** for interface changes: short for small things (a toggle), longer for big ones (a sheet).
- **A handful of named curves or springs**, reused, rather than a new one per animation.
- **Respect Reduce Motion:** swap movement for a fade, or stop it.

## Naming

Sources: W3C Design Tokens Community Group format, Material Design 3 tokens, Apple's semantic UI colours, Salesforce Lightning design tokens.

- **Two layers.** *Primitives* name the raw value (`yellow500`, `brandYellow`, `space16`). *Semantic tokens* name the job (`accent`, `textSecondary`, `surfaceRaised`) and point at a primitive. Screens use semantic tokens only, so a value can change in one place without touching screens.
- **Name by role, not by value or look.** `textSecondary`, not `white70`; `borderSubtle`, not `grey15`. A name that states the value is wrong the day the value changes. Apple does this with `label`, `secondaryLabel`, `systemBackground`.
- **Pairs for content on a surface.** Material names the colour for content that sits on a colour with `on`: `primary` / `onPrimary`, `surface` / `onSurface`. It makes contrast pairs explicit.
- **One scale pattern per category, applied everywhere.** Numbers (`space4`, `space8`, the value or a step index), t-shirt sizes (`sm`, `md`, `lg`) or roles (`body`, `caption`). Don't mix patterns within a category, and say which one each category uses.
- **A fixed word order:** category → role → variant → state. `colorTextSecondary`, `buttonPrimaryPressed`, `radiusLarge`. Whatever the order, keep it.
- **States as suffixes:** `Pressed`, `Disabled`, `Selected`, `Focused`.
- **Platform casing.** camelCase in Swift (`textSecondary`), kebab-case in CSS custom properties (`--text-secondary`), dot paths in token files (`color.text.secondary`). The same name, written the platform's way.
- **Short and plain.** No abbreviations a newcomer can't read (`txtSec`), no brand jokes in token names: the copy can be funny, the tokens shouldn't be.
- **Exceptions say so.** Effect-only or one-off values get a name that warns (`highlightEffect`, `effectGlow`), so nobody mistakes them for palette.

## Building from scratch (Create)

What `ds_create.py` does, and why, so a proposal can explain itself.

- **Ramps in OKLCH, not HSL.** OKLCH lightness matches what people see, so step 500 of a yellow and step 500 of a blue look equally light, and contrast is predictable across hues. HSL ramps put yellow and blue at wildly different perceived lightness.
- **Eleven steps (50–950), the seed is one of them.** Tailwind, Radix and Material all land on 10–13 steps: enough for backgrounds, borders, text and fills in both modes. The brand colour is kept exactly, not "corrected".
- **Chroma fades away from the seed**, faster on the dark side, where saturated darks turn muddy or neon-ish. Colours outside sRGB keep their lightness and hue and give up chroma.
- **Neutrals carry a trace of the brand hue** (chroma under about 0.01). Pure greys next to a warm or cool brand read as cold or dirty.
- **Jobs, then steps.** Each job (textSecondary, borderStrong) starts at a sensible step and walks darker (light mode) or lighter (dark mode) until it passes its contrast need against every surface it sits on. Brand colours often fail as text: neon yellow, light coral and navy-on-black do; the job moves, the brand doesn't.
- **On-colours are black or white, whichever wins.** A label on a filled button needs 4.5:1. If neither reaches it, the button uses the nearest step that does.
- **Fills stand apart from the background** (about 1.4:1 or more), so a button reads as a shape and not only a label. Not a WCAG rule; a legibility one.
- **Dark mode is its own theme,** not an inversion: surfaces get lighter as they rise, text is off-white, saturated fills often move a step lighter.
- **Type from a ratio:** body size × ratio per step (1.2 calm, 1.25 balanced, 1.333 bold or editorial). Display sizes round to even numbers; line heights to the 4pt grid.
- **Defaults per platform:** body 17 / margin 20 / target 44 on iOS; body 16 / margin 24 / target 44 on the web; body 16 / margin 16 / target 48 on Android.

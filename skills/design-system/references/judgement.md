# Reading an inventory

The scanner counts. These notes are for deciding what the counts mean.

## Drift or deliberate?

**Probably drift**
- A value used once or twice sitting next to one used often (15 next to 14 ×18). The report lists these as "probable drift".
- Two colours a person can't tell apart (ΔE under ~3). One of them is an accident.
- A literal that equals an existing token. Someone forgot the token existed.
- The same component styled by hand in several files (a capsule button rebuilt three times).
- Shadows and opacities that differ by a few per cent for the same job.

**Probably deliberate: ask before calling it drift**
- Computed or scaled values (`size * 0.42`, `30 * sizeFactor`). Something is responding to content or a setting.
- Expressive surfaces: posters, hero type, generated art, seasonal or occasion visuals. The point is that they don't follow the system.
- Animation physics (springs, particle lifetimes). Tuned by feel; a motion token set covers UI transitions, not effects.
- Optical adjustments: negative padding, 1–3pt nudges next to icons or descenders.
- `.font(.system(size:))` on an `Image(systemName:)` sizes an icon, not text. Treat icon sizes as their own small scale.
- Colours inside gradients, illustrations or palettes for user content.

## Building scales

- Start from frequency. The most-used values are the system already; name them.
- Keep the steps a person can see. Type steps under ~2pt at body size are hard to tell apart; spacing steps under 4pt only matter for tight optical work.
- Fewer is better, but don't merge values doing different jobs because they're numerically close.
- Name by role (`text.body`, `space.section`, `surface.card`) on top of raw values (`grey.200`, `space.16`). Code uses roles; roles point to raw values.
- Opacity is a token too. Overlays and scrims tend to sprawl (0.18, 0.22, 0.25).
- Motion: 2–4 duration presets and 1–2 springs cover most UI. Effects can stay bespoke.

## Accessibility checks worth raising

- Fixed font sizes don't respond to Dynamic Type (iOS) or browser zoom settings. Not always wrong (posters, wordmarks), but body and UI text should scale. Report the count; don't assume it's a bug.
- Text colour on background pairs below 4.5:1 contrast (3:1 for large text).
- Tap targets under 44pt.

## Adoption

A token used in 1 of 15 files isn't the system yet. Report adoption (uses and files) next to every existing token, and call out tokens that are defined but never used: delete them or start using them.

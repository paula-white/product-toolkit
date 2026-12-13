#!/usr/bin/env python3
"""Build a design system from a few seed values, before any code exists.

  ds_create.py <seed.json> --out <dir>

The seed needs as little as one colour. Everything else has a default taken
from references/best-practices.md, and every default can be overridden.
Writes tokens.json (W3C design tokens), tokens.css, Tokens.swift,
design-system.json, DESIGN-SYSTEM.md, decisions.md and index.html: a docs
page that wears the system, with live components and a sample screen in
light and dark.

Standard library only.
"""
import argparse
import html as H
import json
import math
import os
import re
import shutil
import sys
from datetime import date

E = H.escape

# ---------------------------------------------------------------- colour maths (OKLCH, WCAG)


def hex_rgb(h):
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise ValueError(f"not a hex colour: #{h}")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_hex(rgb):
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02X}" for c in rgb)


def _lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gam(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _cbrt(x):
    return math.copysign(abs(x) ** (1 / 3), x)


def hex_oklch(h):
    r, g, b = (_lin(c) for c in hex_rgb(h))
    l = _cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = _cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = _cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return L, math.hypot(A, B), math.degrees(math.atan2(B, A)) % 360


def _oklch_lin(L, C, Hd):
    A, B = C * math.cos(math.radians(Hd)), C * math.sin(math.radians(Hd))
    l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3
    m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3
    s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def oklch_hex(L, C, Hd):
    """Nearest in-gamut sRGB colour: keeps lightness and hue, gives up chroma."""
    L = max(0.0, min(1.0, L))
    inside = lambda c: all(-1e-4 <= v <= 1 + 1e-4 for v in _oklch_lin(L, c, Hd))
    if not inside(C):
        lo, hi = 0.0, C
        for _ in range(24):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if inside(mid) else (lo, mid)
        C = lo
    return rgb_hex(tuple(_gam(max(0.0, v)) for v in _oklch_lin(L, C, Hd)))


def luminance(h):
    r, g, b = (_lin(c) for c in hex_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def mix(a, b, t):
    """a over b at opacity t, as one opaque colour."""
    return rgb_hex(tuple(x * t + y * (1 - t) for x, y in zip(hex_rgb(a), hex_rgb(b))))


# ---------------------------------------------------------------- ramps

STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]
CHROMA_L = [0.975, 0.94, 0.88, 0.80, 0.71, 0.62, 0.53, 0.45, 0.37, 0.29, 0.22]
NEUTRAL_STEPS = [0, 50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950, 1000]
NEUTRAL_L = [1.0, 0.985, 0.962, 0.92, 0.865, 0.71, 0.56, 0.45, 0.37, 0.285, 0.215, 0.17, 0.13]
STATUS = {"error": "#D92D20", "success": "#12875A", "warning": "#C26A00"}


def warmth(H):
    """1 for oranges and browns, fading to 0 at red and at yellow: the hues whose pale tints read pink."""
    if H < 20 or H > 100:
        return 0.0
    if H < 35:
        return (H - 20) / 15
    if H > 75:
        return (100 - H) / 25
    return 1.0


def shifted_hue(H0, L, L0, on=True):
    """Warm hues lean towards yellow as they lighten and towards red as they darken,
    the way paint and real palettes do. Held fixed, a pale brown reads as blush."""
    w = warmth(H0) if on else 0
    if not w:
        return H0
    if L > L0:
        return H0 + w * ((L - L0) / (1 - L0)) * max(0.0, 90 - H0) * 0.5
    return H0 - w * ((L0 - L) / L0) * 6


def ramp(seed, hue_shift=True):
    """Eleven steps, light to dark. The seed itself is one of them, exactly, at
    the step nearest its lightness. Cool hues stay fixed; warm ones shift (see shifted_hue)."""
    L0, C0, H0 = hex_oklch(seed)
    at = min(range(len(STEPS)), key=lambda i: abs(CHROMA_L[i] - L0))
    out = []
    for i, L in enumerate(CHROMA_L):
        if i == at:
            out.append((STEPS[i], seed.upper()))
            continue
        # Chroma fades away from the seed, faster on the dark side, where strong colour turns muddy.
        w = max(0.18, 1 - (0.6 if L > L0 else 1.2) * ((L - L0) / 0.6) ** 2)
        out.append((STEPS[i], oklch_hex(L, min(C0 * w, 0.3 * L), shifted_hue(H0, L, L0, hue_shift))))
    return out, STEPS[at]


def neutral_ramp(seed=None, tint_from=None):
    if seed:
        _, C, Hd = hex_oklch(seed)
        C = min(C, 0.03)
    else:
        _, c, Hd = hex_oklch(tint_from) if tint_from else (0, 0, 0)
        C = 0.008 if c > 0.02 else 0
    out = []
    for s, L in zip(NEUTRAL_STEPS, NEUTRAL_L):
        # Keep the tint faint at the ends, where it shows most.
        out.append((s, oklch_hex(L, C * (0.35 if L > 0.95 or L < 0.18 else 1), Hd)))
    return out


# ---------------------------------------------------------------- defaults

PLATFORM = {
    "ios": {"base": 17, "margin": 20, "target": 44, "label": "iPhone (SwiftUI)"},
    "web": {"base": 16, "margin": 24, "target": 44, "label": "Web"},
    "android": {"base": 16, "margin": 16, "target": 48, "label": "Android"},
}
FEEL = {  # type ratio, shape
    "calm": (1.2, "soft"), "balanced": (1.25, "soft"), "bold": (1.333, "round"),
    "editorial": (1.333, "sharp"), "playful": (1.25, "round"), "precise": (1.2, "sharp"),
}
RADII = {
    "sharp": {"small": 2, "medium": 4, "large": 8, "xlarge": 12},
    "soft": {"small": 6, "medium": 10, "large": 16, "xlarge": 24},
    "round": {"small": 8, "medium": 14, "large": 22, "xlarge": 32},
}
SPACE = [2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 80]
# role: (step on the scale, font, line height, tracking em, Apple text style it scales with)
ROLES = [
    ("hero", 5, "display", 1.05, -0.02, "largeTitle"),
    ("display", 4, "display", 1.1, -0.015, "largeTitle"),
    ("headline", 3, "display", 1.15, -0.01, "title"),
    ("title", 2, "body", 1.25, 0, "title2"),
    ("subtitle", 1, "body", 1.3, 0, "title3"),
    ("body", 0, "body", 1.5, 0, "body"),
    ("label", 0, "body", 1.25, 0, "body"),
    ("caption", -1, "body", 1.4, 0.01, "footnote"),
]
APPLE = {"largeTitle": 34, "title": 28, "title2": 22, "title3": 20, "body": 17, "footnote": 13}
SYSTEM_STACK = "-apple-system, BlinkMacSystemFont, 'SF Pro Text', system-ui, 'Segoe UI', Roboto, sans-serif"
ROLE_USE = {
    "hero": "One per screen at most: onboarding, empty states, big moments.",
    "display": "Screen titles.",
    "headline": "Section titles and card titles that lead.",
    "title": "Card and sheet titles, list headers.",
    "subtitle": "Lead paragraphs and supporting titles.",
    "body": "Running text. The default.",
    "label": "Buttons, tabs, form labels: anything you tap or that names a control.",
    "caption": "Metadata, helper text, timestamps. Never for anything the reader must read to act.",
}


def font_spec(v, default_weight):
    if not v:
        return {"family": "system", "weight": default_weight}
    if isinstance(v, str):
        return {"family": v, "weight": default_weight}
    return {"family": v.get("family", "system"), "weight": v.get("weight", default_weight),
            "weights": v.get("weights"), "file": v.get("file")}


def css_stack(fam):
    if fam == "system":
        return SYSTEM_STACK
    serif = "serif" in fam.lower() and "sans" not in fam.lower()
    return f"'{fam}', " + ("'Iowan Old Style', Georgia, serif" if serif else SYSTEM_STACK)


def nearest_weight(w, available):
    return min(available, key=lambda a: abs(a - w)) if available else w


def round_to(v, n):
    return int(n * round(v / n))


# ---------------------------------------------------------------- build


def build(seed):
    notes, warnings = [], []
    name = seed.get("name", "Product")
    platform = seed.get("platform", "ios").lower()
    if platform not in PLATFORM:
        raise SystemExit(f"platform must be one of {', '.join(PLATFORM)}")
    P = PLATFORM[platform]
    feel = seed.get("feel", "balanced")
    ratio_d, shape_d = FEEL.get(feel, FEEL["balanced"])
    colors = seed.get("colors") or {}
    if isinstance(colors, list):
        colors = dict(zip(["primary", "secondary", "tertiary"], colors))
    if "primary" not in colors:
        raise SystemExit("The seed needs at least colors.primary (a hex value).")
    for k, v in colors.items():
        hex_rgb(v)
    hue_shift = seed.get("hueShift", True) is not False
    accents_in = {}
    for k, v in (seed.get("accents") or {}).items():
        a = {"hex": v} if isinstance(v, str) else dict(v)
        hex_rgb(a["hex"])
        if not re.fullmatch(r"[a-z][A-Za-z0-9]*", k) or k in colors or k in STATUS or k == "neutral":
            raise SystemExit(f"accent name '{k}' must be a fresh camelCase word, e.g. butter or darkRoast")
        accents_in[k] = a

    # Palette: a ramp per brand colour, a neutral, and status colours.
    palette, seed_step = {}, {}
    for k in [c for c in colors if c != "neutral"]:
        palette[k], seed_step[k] = ramp(colors[k], hue_shift)
    for k, a in accents_in.items():
        palette[k], seed_step[k] = ramp(a["hex"], hue_shift)
    palette["neutral"] = neutral_ramp(colors.get("neutral"), colors["primary"])
    if colors.get("neutral"):
        notes.append(f"Neutral greys take the hue of {colors['neutral'].upper()}.")
    else:
        notes.append("Neutral greys carry a trace of the primary's hue, so they sit with the brand instead of against it.")
    status = {**STATUS, **{k: v for k, v in (seed.get("status") or {}).items() if k in STATUS}}
    for k, v in status.items():
        palette[k], seed_step[k] = ramp(v, hue_shift)
    N = dict(palette["neutral"])

    # Type.
    ratio = float(seed.get("ratio", ratio_d))
    base = int(seed.get("base", P["base"]))
    fonts = seed.get("fonts") or {}
    body_f = font_spec(fonts.get("body"), 400)
    disp_f = font_spec(fonts.get("display"), 700) if fonts.get("display") else dict(body_f, weight=700)
    files = {}
    for f in (disp_f, body_f):
        if f.get("file"):
            files[f["family"]] = f["file"]
    type_roles, prev = [], None
    for role, step, which, lh, track, style in ROLES:
        f = disp_f if which == "display" else body_f
        size = base * ratio ** step
        size = round_to(size, 2) if size >= 20 else round(size)
        system_ios = platform == "ios" and f["family"] == "system"
        if system_ios and role != "hero":
            size = APPLE[style]
        weight = f["weight"] if which == "display" else {"title": 600, "label": 600}.get(role, 400)
        weight = nearest_weight(weight, f.get("weights"))
        line = max(size + 2, round_to(size * lh, 4)) if size >= 14 else round(size * lh)
        type_roles.append({"role": role, "size": size, "line": line, "weight": weight, "tracking": track,
                           "family": f["family"], "font": which, "style": style, "use": ROLE_USE[role], "system_ios": system_ios})
    sizes = sorted({r["size"] for r in type_roles})
    for a, b in zip(sizes, sizes[1:]):
        if b - a < 2:
            warnings.append(f"Type sizes {a} and {b} are under 2pt apart: nobody will see the step. Try a larger ratio.")
    if platform == "ios" and body_f["family"] == "system":
        notes.append("Text in the system font follows Apple's text-style sizes, so it grows with the reader's Dynamic Type setting.")
    notes.append(f"Type scale: {base}pt body, ×{ratio} a step ({len(sizes)} sizes). Benchmarks: 6–10 sizes, body 16–18pt.")

    checks = []

    def pick(key, start, against, need, direction):
        """Walk a ramp from `start` (darker if direction > 0) until it passes `need` against every colour in `against`."""
        steps = [s for s, _ in palette[key]]
        hexes = dict(palette[key])
        i = steps.index(start)
        while 0 <= i < len(steps):
            if all(contrast(hexes[steps[i]], b) >= need for b in against):
                return f"{key}.{steps[i]}", hexes[steps[i]]
            i += direction
        last = steps[-1] if direction > 0 else steps[0]
        return f"{key}.{last}", hexes[last]

    def on_colour(fill, mode):
        ink, paper = N[950], N[0]
        return max([("neutral.0", paper), ("neutral.950", ink)], key=lambda x: contrast(x[1], fill))

    def on_tonal(key, fill):
        """Text on a supporting colour: a deep or pale step of its own ramp if one reads, else ink or paper."""
        steps = [s for s, _ in palette[key]]
        hexes = dict(palette[key])
        light_fill = contrast(fill, N[950]) >= contrast(fill, N[0])
        for s in (steps[7:] if light_fill else steps[3::-1]):
            if contrast(hexes[s], fill) >= 4.5:
                return f"{key}.{s}", hexes[s]
        return on_colour(fill, None)

    def fill_for(key, mode, against):
        """A filled control in this colour: the brand colour itself when its label can pass 4.5:1, else the nearest step that can."""
        steps = [s for s, _ in palette[key]]
        hexes = dict(palette[key])
        i0 = steps.index(seed_step[key])
        order = sorted(range(len(steps)), key=lambda i: (abs(i - i0), (i < i0) == (mode == "light")))
        # First choice also stands apart from the background (1.4:1), so a button reads as a shape, not just a label.
        for apart in (1.4, 0):
            for i in order:
                ref, on = on_colour(hexes[steps[i]], mode)
                if contrast(on, hexes[steps[i]]) >= 4.5 and min(contrast(hexes[steps[i]], b) for b in against) >= apart:
                    return (f"{key}.{steps[i]}", hexes[steps[i]]), (ref, on), i
        i = len(steps) - 1
        return (f"{key}.{steps[i]}", hexes[steps[i]]), on_colour(hexes[steps[i]], mode), i

    themes = {}
    over = seed.get("semantic") or {}
    for mode in ("light", "dark"):
        dark = mode == "dark"
        d = 1 if not dark else -1  # direction that adds contrast against the background
        T = {}
        T["background"] = ("neutral.950", N[950]) if dark else ("neutral.50", N[50])
        T["surface"] = ("neutral.900", N[900]) if dark else ("neutral.0", N[0])
        T["surfaceRaised"] = ("neutral.800", N[800]) if dark else ("neutral.0", N[0])
        T["surfaceSunken"] = ("neutral.1000", N[1000]) if dark else ("neutral.100", N[100])
        for k, v in (over.get(mode) or {}).items():
            if k in T:
                T[k] = ("custom", v.upper())
        bgs = [T["background"][1], T["surface"][1]]
        T["textPrimary"] = pick("neutral", 50 if dark else 900, bgs, 7, d)
        T["textSecondary"] = pick("neutral", 300 if dark else 600, bgs, 4.5, d)
        T["textDisabled"] = ("neutral.600" if dark else "neutral.400", N[600] if dark else N[400])
        T["border"] = ("neutral.700" if dark else "neutral.200", N[700] if dark else N[200])
        T["borderStrong"] = pick("neutral", 500 if dark else 400, bgs, 3, d)
        for key in [k for k in palette if k != "neutral" and k not in accents_in]:
            fill, on, i = fill_for(key, mode, bgs)
            steps = [s for s, _ in palette[key]]
            hexes = dict(palette[key])
            T[key] = fill
            T["on" + key.capitalize()] = on
            j = min(len(steps) - 1, max(0, i + (1 if not dark else -1)))
            if abs(j - i) == 0:
                j = i - 1 if not dark else i + 1
            T[key + "Pressed"] = (f"{key}.{steps[j]}", hexes[steps[j]])
            T[key + "Text"] = pick(key, seed_step[key], bgs, 4.5, d)
            if key not in STATUS:
                T[key + "Container"] = (f"{key}.900", hexes[900]) if dark else (f"{key}.100", hexes[100])
                T["on" + key.capitalize() + "Container"] = pick(key, 100 if dark else 900, [T[key + "Container"][1]], 4.5, d)
        T["focusRing"] = pick("primary", seed_step["primary"], bgs, 3, d)
        # Inverse: toasts, tooltips, snackbars. A dark slab in light mode, a pale one in dark mode.
        T["inverseSurface"] = ("neutral.100", N[100]) if dark else ("neutral.900", N[900])
        T["onInverseSurface"] = pick("neutral", 900 if dark else 50, [T["inverseSurface"][1]], 7, -d)
        T["inversePrimary"] = pick("primary", seed_step["primary"], [T["inverseSurface"][1]], 4.5, -d)
        # Supporting colours: the exact brand hex in both modes, with a label colour picked to read on it.
        for key, a in accents_in.items():
            T[key] = (f"{key}.{seed_step[key]}", a["hex"].upper())
            T["on" + key[0].upper() + key[1:]] = on_tonal(key, a["hex"].upper())
        for k, v in (over.get(mode) or {}).items():
            if k in T and k not in ("background", "surface", "surfaceRaised", "surfaceSunken"):
                T[k] = ("custom", v.upper())
        themes[mode] = T

        # Every pair that has to be readable, checked.
        req = [("textPrimary", "background", 4.5), ("textPrimary", "surface", 4.5), ("textSecondary", "background", 4.5),
               ("textSecondary", "surface", 4.5), ("borderStrong", "background", 3), ("focusRing", "background", 3),
               ("onInverseSurface", "inverseSurface", 4.5), ("inversePrimary", "inverseSurface", 4.5)]
        for key in accents_in:
            req.append(("on" + key[0].upper() + key[1:], key, 4.5))
        for key in [k for k in palette if k != "neutral" and k not in accents_in]:
            req += [("on" + key.capitalize(), key, 4.5), (key + "Text", "background", 4.5), (key + "Text", "surface", 4.5)]
            if key not in STATUS:
                req.append(("on" + key.capitalize() + "Container", key + "Container", 4.5))
        for fg, bg, need in req:
            r = contrast(T[fg][1], T[bg][1])
            checks.append({"mode": mode, "fg": fg, "bg": bg, "ratio": round(r, 2), "need": need, "pass": r >= need})

    # Plain-English notes on where the brand colour couldn't be used as is.
    for key in [k for k in colors if k != "neutral"]:
        sh = colors[key].upper()
        for mode in ("light", "dark"):
            T = themes[mode]
            if T[key][1] != sh:
                why = ("no label colour reaches 4.5:1 on it" if max(contrast(sh, N[0]), contrast(sh, N[950])) < 4.5
                       else "it barely stands apart from the background")
                notes.append(f"{mode.capitalize()}: {key} buttons use {T[key][0]} ({T[key][1]}), not {sh}: {why}.")
            if T[key + "Text"][1] != sh:
                notes.append(f"{mode.capitalize()}: {key} as text uses {T[key + 'Text'][0]} ({T[key + 'Text'][1]}); {sh} is {contrast(sh, T['background'][1]):.1f}:1 on the background, under 4.5:1.")
    accents = []
    for key, a in accents_in.items():
        sh = a["hex"].upper()
        rules = {}
        for mode in ("light", "dark"):
            bg = themes[mode]["background"][1]
            r = min(contrast(sh, bg), contrast(sh, themes[mode]["surface"][1]))
            rules[mode] = ("text", r) if r >= 4.5 else ("large", r) if r >= 3 else ("fill", r)
        say = {"text": "fine as text", "large": "large text and icons only", "fill": "fills only, never as text"}
        on_k = "on" + key[0].upper() + key[1:]
        accents.append({"name": key, "hex": sh, "use": a.get("use", ""), "on": themes["light"][on_k],
                        "rules": {m: {"as": v[0], "ratio": round(v[1], 2)} for m, v in rules.items()}})
        notes.append(f"{key} ({sh}): a supporting colour. Label on it: {themes['light'][on_k][0]}. "
                     f"Light: {say[rules['light'][0]]} ({rules['light'][1]:.1f}:1); dark: {say[rules['dark'][0]]} ({rules['dark'][1]:.1f}:1).")
    if not hue_shift:
        notes.append("Hue shift is off: every ramp keeps its seed's hue from light to dark.")
    elif any(warmth(hex_oklch(h)[2]) for h in list(colors.values()) + [a["hex"] for a in accents_in.values()]):
        notes.append("Warm ramps lean yellow as they lighten and red as they darken, so pale tints read cream, not pink. Turn off with \"hueShift\": false.")
    for c in checks:
        if not c["pass"]:
            warnings.append(f"{c['mode'].capitalize()}: {c['fg']} on {c['bg']} is {c['ratio']}:1, under {c['need']}:1. "
                            "Nothing on the ramp passes; pick another colour or override it in the seed.")

    shape = seed.get("shape", shape_d)
    radii = dict(RADII.get(shape, RADII["soft"]))
    radii["full"] = 999
    button_radius = "full" if shape == "round" else "medium"
    notes.append(f"Shape: {shape}. Buttons use radius {button_radius}; cards {radii['large']}. Nested corners: inner = outer − padding.")

    spacing = {f"space{v}": v for v in SPACE}
    layout = {"screenMargin": P["margin"], "touchTarget": P["target"], "gapTight": 8, "gapDefault": 16,
              "gapSection": 32, "cardPadding": 20 if shape != "sharp" else 16}
    opacity = {"hover": 0.08, "pressed": 0.12, "disabled": 0.38, "scrim": 0.5, "secondaryIcon": 0.7}
    motion = {
        "durations": {"fast": 120, "base": 200, "slow": 320, "page": 450},
        "easing": {"standard": [0.2, 0, 0, 1], "enter": [0.05, 0.7, 0.1, 1], "exit": [0.3, 0, 0.8, 0.15]},
        "spring": {"response": 0.4, "damping": 0.8},
    }
    icons = {"small": 16, "medium": 20, "large": 24}
    ink = N[950]
    elevation = {
        "light": [
            ("low", f"0 1px 2px {rgba(ink, .06)}, 0 1px 3px {rgba(ink, .10)}", "Cards resting on the background."),
            ("medium", f"0 4px 12px {rgba(ink, .10)}, 0 2px 4px {rgba(ink, .06)}", "Menus, popovers, anything floating."),
            ("high", f"0 16px 40px {rgba(ink, .16)}, 0 4px 12px {rgba(ink, .08)}", "Sheets and dialogs."),
        ],
        "dark": [
            ("low", f"0 1px 2px {rgba('#000000', .4)}", "Dark mode shows depth with lighter surfaces; shadows only help."),
            ("medium", f"0 4px 16px {rgba('#000000', .5)}", ""),
            ("high", f"0 20px 48px {rgba('#000000', .6)}", ""),
        ],
    }
    return {
        "name": name, "platform": platform, "platform_label": P["label"], "feel": feel, "seed": seed,
        "date": date.today().isoformat(), "colors_in": colors, "palette": palette, "seed_step": seed_step,
        "themes": themes, "checks": checks, "type": type_roles, "ratio": ratio, "base": base,
        "fonts": {"display": disp_f, "body": body_f}, "files": files, "shape": shape, "radii": radii,
        "button_radius": button_radius, "spacing": spacing, "layout": layout, "opacity": opacity, "motion": motion,
        "icons": icons, "elevation": elevation, "notes": notes, "warnings": warnings, "accents": accents,
    }


def rgba(h, a):
    r, g, b = (round(c * 255) for c in hex_rgb(h))
    return f"rgba({r},{g},{b},{a})"


# ---------------------------------------------------------------- writers

kebab = lambda s: re.sub(r"(?<!^)(?=[A-Z])", "-", s).lower()


def write_css(S):
    out = [f"/* {S['name']} design tokens. Generated by design-system create on {S['date']}.",
           "   Edit the seed and re-run rather than editing this file. */", ":root {"]
    for key, steps in S["palette"].items():
        out += [f"  --palette-{key}-{s}: {h};" for s, h in steps]
    out.append(f"  --font-display: {css_stack(S['fonts']['display']['family'])};")
    out.append(f"  --font-body: {css_stack(S['fonts']['body']['family'])};")
    for r in S["type"]:
        n = r["role"]
        out.append(f"  --text-{n}: {r['weight']} {r['size']}px/{r['line']}px var(--font-{r['font']});")
        out.append(f"  --text-{n}-tracking: {r['tracking']}em;")
    out += [f"  --space-{v}: {v}px;" for v in SPACE]
    out += [f"  --{kebab(k)}: {v}px;" for k, v in S["layout"].items()]
    out += [f"  --radius-{k}: {v}px;" for k, v in S["radii"].items()]
    out.append(f"  --radius-button: var(--radius-{S['button_radius']});")
    out += [f"  --opacity-{kebab(k)}: {v};" for k, v in S["opacity"].items()]
    out += [f"  --duration-{k}: {v}ms;" for k, v in S["motion"]["durations"].items()]
    out += [f"  --ease-{k}: cubic-bezier({', '.join(str(x) for x in v)});" for k, v in S["motion"]["easing"].items()]
    out += [f"  --icon-{k}: {v}px;" for k, v in S["icons"].items()]
    out.append("}")

    def theme(mode):
        T = S["themes"][mode]
        lines = [f"  --color-{kebab(k)}: var(--palette-{v[0].replace('.', '-')});" if v[0] != "custom" else f"  --color-{kebab(k)}: {v[1]};"
                 for k, v in T.items()]
        lines += [f"  --shadow-{n}: {v};" for n, v, _ in S["elevation"][mode]]
        lines.append(f"  --color-scrim: {rgba(S['themes'][mode]['textPrimary'][1] if mode == 'light' else '#000000', S['opacity']['scrim'])};")
        lines.append(f"  color-scheme: {mode};")
        return lines
    out += [":root, [data-theme=\"light\"] {"] + theme("light") + ["}"]
    out += ["[data-theme=\"dark\"] {"] + theme("dark") + ["}"]
    out += ["@media (prefers-color-scheme: dark) {", "  :root:not([data-theme=\"light\"]) {"]
    out += ["  " + l for l in theme("dark")] + ["  }", "}"]
    out.append("")
    for r in S["type"]:
        out.append(f".text-{r['role']} {{ font: var(--text-{r['role']}); letter-spacing: var(--text-{r['role']}-tracking); }}")
    out.append("@media (prefers-reduced-motion: reduce) { :root { --duration-fast: 0ms; --duration-base: 0ms; --duration-slow: 0ms; --duration-page: 0ms; } }")
    return "\n".join(out) + "\n"


SWIFT_WEIGHT = {100: "ultraLight", 200: "thin", 300: "light", 400: "regular", 500: "medium", 600: "semibold", 700: "bold", 800: "heavy", 900: "black"}


def write_swift(S):
    hx = lambda h: "0x" + h.lstrip("#").upper()
    L = [f"// {S['name']} design tokens. Generated by design-system create on {S['date']}.",
         "// Edit the seed and re-run rather than editing this file. Screens use AppColor, AppFont and Metrics; Palette is raw values.",
         "import SwiftUI", "",
         "extension Color {",
         "    init(hex: UInt32) {",
         "        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255, blue: Double(hex & 0xFF) / 255)",
         "    }",
         "    /// A colour that changes with light and dark mode.",
         "    init(light: UInt32, dark: UInt32) {",
         "        self.init(uiColor: UIColor { $0.userInterfaceStyle == .dark ? UIColor(Color(hex: dark)) : UIColor(Color(hex: light)) })",
         "    }",
         "}", "",
         "/// Raw values. Screens shouldn't use these directly: use AppColor.",
         "enum Palette {"]
    for key, steps in S["palette"].items():
        L += [f"    static let {key}{s} = Color(hex: {hx(h)})" for s, h in steps]
    L += ["}", "", "/// Colours by job. Each one has a light and a dark value.", "enum AppColor {"]
    for k in S["themes"]["light"]:
        l, d = S["themes"]["light"][k][1], S["themes"]["dark"][k][1]
        L.append(f"    static let {k} = Color(light: {hx(l)}, dark: {hx(d)})")
    L += ["}", "", "enum AppFont {"]
    for r in S["type"]:
        w = SWIFT_WEIGHT.get(r["weight"], "regular")
        L.append(f"    /// {r['use']}")
        if r["system_ios"]:
            L.append(f"    static let {r['role']} = Font.system(.{r['style']}, weight: .{w})")
        elif r["family"] == "system":
            L.append(f"    static let {r['role']} = Font.system(size: {r['size']}, weight: .{w}) // fixed: larger than any text style")
        else:
            L.append(f"    static let {r['role']} = Font.custom(\"{r['family']}\", size: {r['size']}, relativeTo: .{r['style']}).weight(.{w})")
    L += ["}", "", "enum Metrics {"]
    L += [f"    static let space{v}: CGFloat = {v}" for v in SPACE]
    L += [f"    static let {k}: CGFloat = {v}" for k, v in S["layout"].items()]
    L += [f"    static let radius{k.capitalize()}: CGFloat = {v}" for k, v in S["radii"].items() if k != "full"]
    L += [f"    static let icon{k.capitalize()}: CGFloat = {v}" for k, v in S["icons"].items()]
    L += ["}", "", "enum Opacity {"]
    L += [f"    static let {k}: Double = {v}" for k, v in S["opacity"].items()]
    L += ["}", "", "enum Motion {"]
    m = S["motion"]
    for k, v in m["durations"].items():
        L.append(f"    static let {k} = Animation.timingCurve({', '.join(str(x) for x in m['easing']['standard'])}, duration: {v / 1000})")
    L.append(f"    static let spring = Animation.spring(response: {m['spring']['response']}, dampingFraction: {m['spring']['damping']})")
    L += ["}", ""]
    return "\n".join(L)


def write_dtcg(S):
    tok = {"$description": f"{S['name']} design tokens, generated by design-system create on {S['date']}.",
           "color": {"palette": {k: {str(s): {"$type": "color", "$value": h} for s, h in v} for k, v in S["palette"].items()}}}
    for mode in ("light", "dark"):
        tok["color"][mode] = {k: {"$type": "color", "$value": ("{color.palette." + v[0] + "}") if v[0] != "custom" else v[1]}
                              for k, v in S["themes"][mode].items()}
    tok["typography"] = {r["role"]: {"$type": "typography", "$description": r["use"], "$value": {
        "fontFamily": r["family"], "fontSize": f"{r['size']}px", "fontWeight": r["weight"],
        "lineHeight": f"{r['line']}px", "letterSpacing": f"{r['tracking']}em"}} for r in S["type"]}
    dim = lambda v: {"$type": "dimension", "$value": f"{v}px"}
    tok["space"] = {str(v): dim(v) for v in SPACE}
    tok["layout"] = {k: dim(v) for k, v in S["layout"].items()}
    tok["radius"] = {k: dim(v) for k, v in S["radii"].items()}
    tok["opacity"] = {k: {"$type": "number", "$value": v} for k, v in S["opacity"].items()}
    tok["duration"] = {k: {"$type": "duration", "$value": f"{v}ms"} for k, v in S["motion"]["durations"].items()}
    tok["easing"] = {k: {"$type": "cubicBezier", "$value": v} for k, v in S["motion"]["easing"].items()}
    return json.dumps(tok, indent=2) + "\n"


def write_system_json(S):
    name = (lambda k, s: f"Palette.{k}{s}") if S["platform"] == "ios" else (lambda k, s: f"--palette-{k}-{s}")
    colors = {name(k, s): h for k, v in S["palette"].items() for s, h in v}
    return json.dumps({
        "_source": f"Generated by design-system create on {S['date']} from a seed. Once code exists, the audit checks it against this.",
        "primary": name("primary", S["seed_step"]["primary"]),
        "colors": colors,
        "semantic": {m: {k: v[1] for k, v in T.items()} for m, T in S["themes"].items()},
        "type": {"sizes": sorted({r["size"] for r in S["type"]}), "roles": {r["role"]: r["size"] for r in S["type"]}},
        "spacing": SPACE, "radii": sorted(v for k, v in S["radii"].items() if k != "full"),
        "opacity": sorted(S["opacity"].values()), "icons": S["icons"], "exceptions": [], "hidden": [],
        "accents": {a["name"]: {"hex": a["hex"], "on": a["on"][1], "use": a["use"],
                                "asText": {m: r["as"] for m, r in a["rules"].items()}} for a in S["accents"]},
    }, indent=2) + "\n"


def write_md(S):
    lt, dk = S["themes"]["light"], S["themes"]["dark"]
    L = [f"# {S['name']} design system", "",
         f"Created on {S['date']} from a seed, for {S['platform_label']}. The tokens are the source of truth; this file explains them. "
         "To change the system, edit `seed.json` and re-run, so every file stays in step.", "",
         "## Colour", "", "| Token | Light | Dark |", "|---|---|---|"]
    L += [f"| `{k}` | {lt[k][1]} ({lt[k][0]}) | {dk[k][1]} ({dk[k][0]}) |" for k in lt]
    if S["accents"]:
        L += ["", "### Supporting colours", "", "The exact brand colour in both modes, with a label colour picked to read on it.", "",
              "| Colour | Label on it | Light | Dark | Use |", "|---|---|---|---|---|"]
        say = {"text": "text OK", "large": "large text and icons only", "fill": "fills only, never text"}
        L += [f"| `{a['name']}` {a['hex']} | {a['on'][0]} ({a['on'][1]}) | {say[a['rules']['light']['as']]} | {say[a['rules']['dark']['as']]} | {a['use']} |"
              for a in S["accents"]]
    L += ["", "Every text and control pair is checked against WCAG 2.2 AA (4.5:1 text, 3:1 large text and controls):", ""]
    L += [f"- {c['mode']}: `{c['fg']}` on `{c['bg']}` {c['ratio']}:1 {'✓' if c['pass'] else '✗ under ' + str(c['need'])}" for c in S["checks"]]
    L += ["", "## Type", "", "| Role | Size / line | Weight | Font | Use it for |", "|---|---|---|---|---|"]
    L += [f"| `{r['role']}` | {r['size']} / {r['line']} | {r['weight']} | {r['family']} | {r['use']} |" for r in S["type"]]
    L += ["", "## Spacing", "", " · ".join(str(v) for v in SPACE) + ". On a 4pt grid; 2 is for hairline gaps only.", "",
          "| Token | Value |", "|---|---|"]
    L += [f"| `{k}` | {v} |" for k, v in S["layout"].items()]
    L += ["", "## Shape", "", " · ".join(f"{k} {v}" for k, v in S["radii"].items()) + f". Buttons: {S['button_radius']}. "
          "A corner inside another is the outer radius minus the padding between them.", "",
          "## Elevation", ""]
    L += [f"- `{n}`: {u}" for n, _, u in S["elevation"]["light"]]
    L += ["", "## Opacity", ""] + [f"- `{k}` {v}" for k, v in S["opacity"].items()]
    m = S["motion"]
    L += ["", "## Motion", ""] + [f"- `{k}` {v}ms" for k, v in m["durations"].items()]
    L += [f"- `spring` response {m['spring']['response']}, damping {m['spring']['damping']}",
          "- Reduce Motion: swap movement for a fade, or stop it.", "",
          "## Decisions", ""] + [f"- {n}" for n in S["notes"]]
    if S["warnings"]:
        L += ["", "## Open questions", ""] + [f"- {w}" for w in S["warnings"]]
    L += ["", "## Exceptions", "", "None yet. Add the places that deliberately sit outside the system, and why.", ""]
    return "\n".join(L)


# ---------------------------------------------------------------- docs page


def write_page(S, out):
    T = S["themes"]
    fam_links = []
    faces = ""
    for which in ("display", "body"):
        f = S["fonts"][which]
        fam = f["family"]
        if fam == "system" or fam in [x[0] for x in fam_links]:
            continue
        if fam in S["files"]:
            fn = os.path.basename(S["files"][fam])
            faces += f"@font-face{{font-family:'{fam}';src:url('fonts/{fn}');font-display:block}}"
            continue
        weights = sorted({r["weight"] for r in S["type"] if r["family"] == fam})
        fam_links.append((fam, weights))
    links = "".join(
        f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={fam.replace(" ", "+")}:wght@{";".join(str(w) for w in ws)}&display=swap">'
        for fam, ws in fam_links)
    pill = lambda t, c="": f'<span class="pill {c}">{E(t)}</span>'
    sec = []

    # 01 Overview
    c = S["colors_in"]
    inputs = "".join(f'<div class="seedc"><i style="background:{v}"></i><b>{E(k)}</b><code>{E(v.upper())}</code></div>' for k, v in c.items())
    fonts = " · ".join(f"{E(k)}: {E(v['family'])}" for k, v in S["fonts"].items())
    passes = sum(ch["pass"] for ch in S["checks"])
    tiles = [(len(c), "colours in"), (sum(len(v) for v in S["palette"].values()), "colours out"),
             (len({r['size'] for r in S['type']}), "type sizes"), (len(SPACE), "spacing steps"),
             (f"{passes}/{len(S['checks'])}", "contrast checks pass")]
    tiles_h = "".join(f'<div class="tile"><b>{E(str(n))}</b><span>{E(l)}</span></div>' for n, l in tiles)
    notes = "".join(f"<li>{E(n)}</li>" for n in S["notes"])
    warns = "".join(f"<li>{E(w)}</li>" for w in S["warnings"])
    sec.append(("overview", "Overview", ("A few values in.", "A whole system out."),
                f'<div class="seeds">{inputs}<p class="dim">{fonts} · {E(S["platform_label"])} · feel: {E(S["feel"])}</p></div>'
                f'<div class="tiles">{tiles_h}</div><h3>Decisions</h3><ul class="notes">{notes}</ul>'
                + (f'<h3>Open questions</h3><ul class="notes warn">{warns}</ul>' if warns else "")))

    # 02 Colour
    ramps = ""
    for key, steps in S["palette"].items():
        cells = "".join(
            f'<div class="rc{" seed" if (key in S["seed_step"] and s == S["seed_step"][key] and h == S["colors_in"].get(key, next((a["hex"] for a in S["accents"] if a["name"] == key), STATUS.get(key, ""))).upper()) else ""}" style="background:{h};color:{max(["#FFFFFF", "#000000"], key=lambda x: contrast(x, h))}">'
            f'<b>{s}</b><code>{h}</code></div>' for s, h in steps)
        ramps += f'<div class="ramp"><h4>{E(key)}</h4><div class="rcs">{cells}</div></div>'
    acc = ""
    if S["accents"]:
        say = {"text": "Text OK", "large": "Large text only", "fill": "Fills only"}
        tiles_a = "".join(
            f'<div class="acc" style="background:var(--color-{kebab(a["name"])});color:var(--color-on-{kebab(a["name"])})">'
            f'<b>{E(a["name"])}</b><code>{a["hex"]} · label {E(a["on"][0])}</code>'
            f'<span>Light: {say[a["rules"]["light"]["as"]]} · Dark: {say[a["rules"]["dark"]["as"]]}</span>'
            + (f'<span>{E(a["use"])}</span>' if a["use"] else "") + '</div>' for a in S["accents"])
        acc = (f'<h3>Supporting colours</h3><p class="note">Kept exact in both modes, each with a label colour that reads on it. '
               f'They decorate: tiles, badges, illustration. Text in them only where it says so.</p><div class="accs">{tiles_a}</div>')
    rows = ""
    for k in T["light"]:
        cells = ""
        for mode in ("light", "dark"):
            ref, hv = T[mode][k]
            ch = next((x for x in S["checks"] if x["mode"] == mode and x["fg"] == k), None)
            badge = f'<span class="cr {"ok" if ch["pass"] else "no"}">{ch["ratio"]}:1</span>' if ch else ""
            cells += f'<td data-theme="{mode}"><div class="sem"><i style="background:{hv}"></i><span><code>{E(ref)}</code><br><code>{hv}</code></span>{badge}</div></td>'
        rows += f"<tr><th><b>{E(k)}</b></th>{cells}</tr>"
    sec.append(("colour", "Colour", ("Ramps from your colours.", "Jobs that pass contrast."),
                f'<p class="note">Each brand colour becomes an eleven-step ramp. Your exact colour is one of the steps (outlined). Warm colours lean yellow as they lighten, so pale tints read cream, not pink. '
                f'Screens use the jobs below, never the ramp: so a colour can change in one place.</p>{ramps}{acc}'
                f'<h3>Jobs <em>light and dark</em></h3><p class="note">The ratio is the colour against what it sits on. '
                f'Text needs 4.5:1; borders, focus rings and large text 3:1.</p>'
                f'<table class="semt"><thead><tr><th></th><th>Light</th><th>Dark</th></tr></thead><tbody>{rows}</tbody></table>'))

    # 03 Type
    sample = S["seed"].get("specimen", "The quick brown fox jumps over the lazy dog")
    specs = "".join(
        f'<div class="spec"><div class="sz"><b>{r["size"]}</b><span>/{r["line"]} · {r["weight"]}</span><br>{pill(r["role"], "ask")}</div>'
        f'<div class="txt text-{r["role"]}">{E(sample)}</div><div class="use">{E(r["use"])}<br><code>{E(r["family"])}</code></div></div>'
        for r in S["type"])
    sec.append(("type", "Typography", (f"Two jobs, {len({r['size'] for r in S['type']})} sizes.", f"Each step ×{S['ratio']}."),
                f'<p class="note">Display type is for titles; body type for everything you read and tap. Line heights sit on the 4pt grid.</p>{specs}'))

    # 04 Spacing
    bars = "".join(f'<div class="bar"><b>{v}</b><i style="width:{v * 4}px"></i><code>space{v}</code></div>' for v in SPACE)
    lay = "".join(f'<div class="bar"><b>{v}</b><i style="width:{v * 4}px"></i><code>{E(k)}</code></div>' for k, v in S["layout"].items())
    sec.append(("spacing", "Spacing", ("A 4pt grid.", "An 8pt rhythm."), f'<div class="bars">{bars}</div><h3>By job</h3><div class="bars">{lay}</div>'))

    # 05 Shape
    rads = "".join(f'<div class="rad"><div style="border-radius:{min(v, 60)}px"></div><b>{v if k != "full" else "∞"}</b><span>{E(k)}</span></div>' for k, v in S["radii"].items())
    sec.append(("shape", "Shape", (f"Feel: {S['shape']}.", "Inner corner = outer − padding."), f'<div class="rads">{rads}</div>'))

    # 06 Elevation
    els = ""
    for mode in ("light", "dark"):
        cards = "".join(f'<div class="el"><div style="box-shadow:var(--shadow-{n})"></div><b>{E(n)}</b><span>{E(u)}</span></div>' for n, _, u in S["elevation"][mode])
        els += f'<div class="plate" data-theme="{mode}">{cards}</div>'
    sec.append(("elevation", "Elevation", ("Three levels.", "Dark mode lifts with light."), els))

    # 07 Opacity
    ops = "".join(f'<div class="op"><div class="check"><i style="opacity:{v}"></i></div><b>{v}</b><span>{E(k)}</span></div>' for k, v in S["opacity"].items())
    sec.append(("opacity", "Opacity", ("Five steps.", "Each with a job."), f'<div class="ops">{ops}</div>'))

    # 08 Motion
    m = S["motion"]
    mo = "".join(f'<div class="mo" style="--dur:{v}ms"><code>{E(k)}</code><span>{v}ms</span><div class="track"><i></i></div></div>' for k, v in m["durations"].items())
    sec.append(("motion", "Motion", ("Quick for small things.", "Slower for big ones."),
                f'<p class="note">Hover a row to play it. Easing: standard cubic-bezier({", ".join(map(str, m["easing"]["standard"]))}). '
                f'Spring on iOS: response {m["spring"]["response"]}, damping {m["spring"]["damping"]}. Reduce Motion turns movement into a fade.</p>{mo}'))

    # 09 Components: live, built from the tokens, in both themes.
    accent_names = [a["name"] for a in S["accents"]]
    keys = [k for k in S["palette"] if k not in ("neutral",) and k not in STATUS and k not in accent_names]

    def board(mode):
        btns = "".join(f'<button class="btn" style="--f:var(--color-{kebab(k)});--o:var(--color-on-{kebab(k)});--p:var(--color-{kebab(k)}-pressed)">{E(k.capitalize())}</button>' for k in keys)
        return f'''<div class="board" data-theme="{mode}"><p class="bl">{mode.capitalize()}</p>
<div class="row">{btns}<button class="btn ghost">Outline</button><button class="btn text">Text</button><button class="btn" disabled>Disabled</button></div>
<div class="row"><label class="field"><span>Email</span><input placeholder="you@example.com"><small>We'll only use it to sign you in.</small></label>
<label class="field err"><span>Password</span><input type="password" value="hunter"><small>At least 8 characters.</small></label></div>
<div class="row"><span class="chip on">Selected</span><span class="chip">Option</span><span class="chip">Another</span>
<label class="switch"><input type="checkbox" checked><i></i></label><label class="switch"><input type="checkbox"><i></i></label></div>
<div class="card"><p class="text-caption muted">Card · surfaceRaised · shadow low</p><p class="text-title">A card title</p><p class="text-body muted">Body text in textSecondary, sitting on a raised surface.</p>
<div class="row"><span class="badge s">Success</span><span class="badge w">Warning</span><span class="badge e">Error</span></div></div>
<div class="list"><div class="li"><span>Notifications</span><span class="muted">On ›</span></div><div class="li"><span>Appearance</span><span class="muted">System ›</span></div><div class="li"><span>Delete account</span><span style="color:var(--color-error-text)">›</span></div></div>
{"".join(f'<div class="row">' + "".join(f'<span class="badge" style="background:var(--color-{kebab(n)});color:var(--color-on-{kebab(n)})">{E(n)}</span>' for n in accent_names) + '</div>' for _ in [0] if accent_names)}
<div class="toast">Saved. <a>Undo</a></div></div>'''
    sec.append(("components", "Components", ("Starter components.", "Built only from tokens."),
                '<p class="note">Live HTML, not pictures. Every colour, size and corner here is a token, so changing the seed changes them all. Tab through to see the focus ring.</p>'
                f'<div class="boards">{board("light")}{board("dark")}</div>'))

    # 10 Sample screen
    def phone(mode):
        return f'''<div class="phone" data-theme="{mode}"><div class="scr"><div class="sb"><span>9:41</span><span>●●●</span></div>
<p class="text-caption muted up">Friday</p><h1 class="text-display">{E(S['name'])}</h1>
<div class="hero"><p class="text-headline">Good morning.</p><p class="text-body muted">This is a sample screen built from the system, to judge it as a whole before any code exists.</p>
<button class="btn" style="--f:var(--color-primary);--o:var(--color-on-primary);--p:var(--color-primary-pressed)">Get started</button></div>
<p class="text-label">Recent</p><div class="list"><div class="li"><span>First thing</span><span class="muted">2m</span></div><div class="li"><span>Second thing</span><span class="muted">1h</span></div></div>
<p class="text-body"><a class="lnk">A link in primaryText</a></p></div>
<nav class="tabs"><span class="on">● Home</span><span>○ Search</span><span>○ You</span></nav></div>'''
    sec.append(("screen", "Sample screen", ("Judge it whole.", "Before any code."), f'<div class="phones">{phone("light")}{phone("dark")}</div>'))

    nav = "".join(f'<a href="#{k}" data-k="{k}"><em>{i:02d}</em>{E(t)}</a>' for i, (k, t, *_) in enumerate(sec, 1))
    body = "".join(f'<section id="{k}"><header><em class="num">{i:02d}</em><h2>{E(t)}</h2><p class="kicker">{E(a)}<br><span>{E(b)}</span></p></header>{c}</section>'
                   for i, (k, t, (a, b), c) in enumerate(sec, 1))
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(S['name'])} · Design system</title>{links}<link rel="stylesheet" href="tokens.css"><style>{faces}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}
body{{margin:0;background:var(--color-background);color:var(--color-text-primary);font:var(--text-body);-webkit-font-smoothing:antialiased}}
[data-theme]{{background:var(--color-background);color:var(--color-text-primary)}}
code{{font:12px/1.4 ui-monospace,'SF Mono',Menlo,monospace;color:var(--color-text-secondary)}}.dim,.muted{{color:var(--color-text-secondary)}}
.wrap{{display:grid;grid-template-columns:240px 1fr}}
.side{{position:sticky;top:0;height:100vh;padding:36px 24px;border-right:1px solid var(--color-border);display:flex;flex-direction:column;gap:2px;overflow-y:auto}}
.side .wm{{font:var(--text-headline);letter-spacing:var(--text-headline-tracking);margin:0 0 4px}}.side .sub{{color:var(--color-primary-text);margin-bottom:28px}}
.side a{{display:flex;gap:12px;align-items:baseline;padding:9px 14px;border-radius:var(--radius-button);color:inherit;text-decoration:none;font:var(--text-label)}}
.side a em{{font-style:normal;color:var(--color-text-secondary);font-size:12px}}.side a.on{{background:var(--color-primary);color:var(--color-on-primary)}}.side a.on em{{color:inherit}}
.mode{{margin-top:auto;display:flex;gap:4px;padding:4px;border:1px solid var(--color-border);border-radius:var(--radius-button)}}
.mode button{{flex:1;border:0;background:none;color:inherit;font:var(--text-caption);padding:8px;border-radius:var(--radius-button);cursor:pointer}}.mode button.on{{background:var(--color-surface-raised);box-shadow:var(--shadow-low)}}
main{{padding:0 64px 120px;min-width:0}}section{{padding:80px 0;border-bottom:1px solid var(--color-border)}}
header{{display:grid;grid-template-columns:auto 1fr;column-gap:22px;align-items:end;margin-bottom:44px}}
.num{{font:var(--text-subtitle);font-style:normal;color:var(--color-primary-text)}}
h2{{margin:0;font:var(--text-hero);font-size:clamp(48px,7vw,96px);line-height:.95;letter-spacing:var(--text-hero-tracking)}}
.kicker{{grid-column:1/-1;margin:18px 0 0;font:var(--text-subtitle)}}.kicker span{{color:var(--color-primary-text)}}
h3{{margin:52px 0 14px;font:var(--text-title)}}h3 em{{font-style:normal;color:var(--color-text-secondary);font-weight:400}}h4{{margin:0 0 8px;font:var(--text-label);text-transform:capitalize}}
.note{{max-width:640px;color:var(--color-text-secondary);margin:0 0 22px}}
.pill{{display:inline-block;font:600 11px/1 var(--font-body);letter-spacing:.06em;text-transform:uppercase;padding:5px 9px;border-radius:999px;border:1px solid var(--color-border-strong)}}
.seeds{{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:24px}}.seeds p{{flex-basis:100%;margin:4px 0 0}}
.seedc{{display:flex;gap:10px;align-items:center;padding:8px 14px 8px 8px;border-radius:var(--radius-button);background:var(--color-surface);border:1px solid var(--color-border)}}
.seedc i{{width:32px;height:32px;border-radius:var(--radius-small)}}.seedc b{{text-transform:capitalize}}
.tiles{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px}}.tile{{background:var(--color-surface);border:1px solid var(--color-border);border-radius:var(--radius-large);padding:22px}}
.tile b{{display:block;font:var(--text-display);color:var(--color-primary-text)}}.tile span{{color:var(--color-text-secondary)}}
.notes{{margin:0;padding-left:20px;max-width:760px}}.notes li{{margin:6px 0}}.notes.warn li::marker{{color:var(--color-warning-text)}}
.ramp{{margin:0 0 22px}}.rcs{{display:grid;grid-template-columns:repeat(13,1fr);gap:4px}}.rc{{height:84px;border-radius:var(--radius-small);padding:8px;display:flex;flex-direction:column;justify-content:flex-end;font-size:11px}}
.rc code{{color:inherit;opacity:.8;font-size:10px}}.rc.seed{{outline:2px solid var(--color-text-primary);outline-offset:2px}}
.semt{{border-collapse:separate;border-spacing:0 6px;width:100%}}.semt th{{text-align:left;font:var(--text-label);padding-right:16px;vertical-align:middle;white-space:nowrap}}.semt thead th{{color:var(--color-text-secondary)}}
.semt td{{padding:10px 14px;border-radius:var(--radius-medium)}}.sem{{display:flex;gap:12px;align-items:center}}.sem i{{width:40px;height:40px;border-radius:var(--radius-small);box-shadow:inset 0 0 0 1px var(--color-border);flex:none}}.sem>span:not(.cr){{flex:1;line-height:1.3}}
.cr{{font:600 12px/1 var(--font-body);padding:5px 8px;border-radius:999px;white-space:nowrap}}.cr.ok{{background:var(--color-success-container,var(--color-surface-sunken));color:var(--color-success-text)}}.cr.no{{background:var(--color-error);color:var(--color-on-error)}}
.spec{{display:grid;grid-template-columns:120px 1fr 240px;gap:24px;align-items:center;padding:16px 0;border-bottom:1px solid var(--color-border)}}
.sz b{{font:var(--text-title);color:var(--color-primary-text)}}.sz span{{font-size:12px;color:var(--color-text-secondary)}}.sz .pill{{margin-top:6px}}
.txt{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.use{{font-size:13px;color:var(--color-text-secondary)}}
.bars{{display:flex;flex-direction:column;gap:8px}}.bar{{display:grid;grid-template-columns:40px auto 1fr;gap:14px;align-items:center}}.bar b{{text-align:right;font:var(--text-label)}}.bar i{{height:16px;background:var(--color-primary);border-radius:999px;min-width:4px}}
.rads{{display:flex;flex-wrap:wrap;gap:28px}}.rad{{display:flex;flex-direction:column;align-items:center;gap:4px}}.rad div{{width:110px;height:110px;background:var(--color-surface);border:1.5px solid var(--color-text-primary)}}.rad span{{font-size:12px;color:var(--color-text-secondary)}}
.plate{{display:grid;grid-template-columns:repeat(3,1fr);gap:28px;padding:36px;border-radius:var(--radius-xlarge);margin-bottom:14px}}.el div{{height:110px;background:var(--color-surface-raised);border-radius:var(--radius-large);margin-bottom:14px}}.el b{{display:block}}.el span{{font-size:12px;color:var(--color-text-secondary)}}
.ops{{display:grid;grid-template-columns:repeat(5,1fr);gap:14px}}.op div{{height:76px;border-radius:var(--radius-medium);overflow:hidden;border:1px solid var(--color-border)}}.op i{{display:block;height:100%;background:var(--color-text-primary)}}.op span{{display:block;font-size:12px;color:var(--color-text-secondary)}}
.check{{background:repeating-conic-gradient(var(--color-surface-sunken) 0 25%,var(--color-surface) 0 50%) 0 0/14px 14px}}
.mo{{display:grid;grid-template-columns:120px 70px 1fr;gap:16px;align-items:center;padding:12px 0;border-bottom:1px solid var(--color-border)}}.track{{position:relative;height:20px}}.track i{{position:absolute;left:0;width:20px;height:20px;border-radius:50%;background:var(--color-primary);transition:left var(--dur) var(--ease-standard)}}.mo:hover .track i{{left:calc(100% - 20px)}}
/* components */
.boards,.phones{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.board{{border-radius:var(--radius-xlarge);padding:28px;display:flex;flex-direction:column;gap:20px;border:1px solid var(--color-border)}}.bl{{margin:0;font:var(--text-caption);color:var(--color-text-secondary)}}
.row{{display:flex;flex-wrap:wrap;gap:10px;align-items:center}}
.btn{{--f:var(--color-primary);--o:var(--color-on-primary);--p:var(--color-primary-pressed);min-height:var(--touch-target);padding:0 20px;border:0;border-radius:var(--radius-button);background:var(--f);color:var(--o);font:var(--text-label);cursor:pointer;transition:background var(--duration-fast) var(--ease-standard),transform var(--duration-fast) var(--ease-standard)}}
.btn:hover{{background:color-mix(in srgb,var(--o) calc(var(--opacity-hover)*100%),var(--f))}}.btn:active{{background:var(--p);transform:scale(.98)}}
.btn:focus-visible,.field input:focus-visible,.chip:focus-visible{{outline:2px solid var(--color-focus-ring);outline-offset:2px}}
.btn.ghost{{background:transparent;color:var(--color-text-primary);box-shadow:inset 0 0 0 1px var(--color-border-strong)}}.btn.ghost:hover{{background:color-mix(in srgb,var(--color-text-primary) calc(var(--opacity-hover)*100%),transparent)}}
.btn.text{{background:none;color:var(--color-primary-text);padding:0 8px}}.btn:disabled{{opacity:var(--opacity-disabled);cursor:not-allowed;transform:none;background:var(--f)}}
.field{{display:flex;flex-direction:column;gap:6px;flex:1;min-width:200px}}.field span{{font:var(--text-label)}}.field small{{font:var(--text-caption);color:var(--color-text-secondary)}}
.field input{{min-height:var(--touch-target);padding:0 14px;border-radius:var(--radius-medium);border:1px solid var(--color-border-strong);background:var(--color-surface);color:var(--color-text-primary);font:var(--text-body)}}.field input::placeholder{{color:var(--color-text-secondary)}}
.field.err input{{border-color:var(--color-error-text);border-width:2px}}.field.err small{{color:var(--color-error-text)}}
.chip{{display:inline-flex;align-items:center;min-height:36px;padding:0 14px;border-radius:999px;border:1px solid var(--color-border-strong);font:var(--text-label);font-size:14px}}.chip.on{{background:var(--color-primary-container);color:var(--color-on-primary-container);border-color:transparent}}
.switch input{{display:none}}.switch i{{display:block;width:51px;height:31px;border-radius:999px;background:var(--color-border-strong);position:relative;transition:background var(--duration-base) var(--ease-standard);cursor:pointer}}
.switch i:after{{content:"";position:absolute;top:2px;left:2px;width:27px;height:27px;border-radius:50%;background:#fff;box-shadow:var(--shadow-low);transition:left var(--duration-base) var(--ease-standard)}}.switch input:checked+i{{background:var(--color-primary)}}.switch input:checked+i:after{{left:22px}}
.card{{background:var(--color-surface-raised);border-radius:var(--radius-large);padding:var(--card-padding);box-shadow:var(--shadow-low);display:flex;flex-direction:column;gap:6px}}.card p{{margin:0}}
.badge{{font:600 12px/1 var(--font-body);padding:6px 10px;border-radius:999px}}.badge.s{{background:var(--color-success);color:var(--color-on-success)}}.badge.w{{background:var(--color-warning);color:var(--color-on-warning)}}.badge.e{{background:var(--color-error);color:var(--color-on-error)}}
.list{{background:var(--color-surface);border-radius:var(--radius-large);overflow:hidden;border:1px solid var(--color-border)}}.li{{display:flex;justify-content:space-between;align-items:center;min-height:var(--touch-target);padding:0 16px;border-bottom:1px solid var(--color-border)}}.li:last-child{{border:0}}
.accs{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}}.acc{{border-radius:var(--radius-large);padding:20px;min-height:140px;display:flex;flex-direction:column;justify-content:flex-end;gap:4px}}.acc b{{font:var(--text-title);text-transform:capitalize}}.acc code{{color:inherit;opacity:.85}}.acc span{{font:var(--text-caption)}}
.toast{{align-self:flex-start;background:var(--color-inverse-surface);color:var(--color-on-inverse-surface);padding:12px 18px;border-radius:var(--radius-medium);box-shadow:var(--shadow-medium)}}.toast a{{color:var(--color-inverse-primary);font-weight:600;margin-left:12px;text-decoration:underline}}
.phones{{justify-items:center}}.phone{{width:390px;height:844px;border-radius:54px;border:10px solid #111;position:relative;overflow:hidden;display:flex;flex-direction:column}}
.scr{{flex:1;padding:0 var(--screen-margin);display:flex;flex-direction:column;gap:14px;overflow:hidden}}.scr p,.scr h1{{margin:0}}.up{{text-transform:uppercase;letter-spacing:.08em}}
.sb{{display:flex;justify-content:space-between;padding:16px 12px 18px;font:600 15px/1 var(--font-body)}}
.hero{{background:var(--color-primary-container);color:var(--color-on-primary-container);border-radius:var(--radius-xlarge);padding:var(--card-padding);display:flex;flex-direction:column;gap:10px}}.hero .muted{{color:inherit;opacity:.85}}.hero .btn{{align-self:flex-start;margin-top:6px}}
.lnk{{color:var(--color-primary-text);text-decoration:underline}}
.tabs{{display:flex;justify-content:space-around;padding:12px 0 30px;border-top:1px solid var(--color-border);background:var(--color-surface);font:var(--text-caption)}}.tabs .on{{color:var(--color-primary-text);font-weight:600}}
footer{{padding-top:64px;color:var(--color-text-secondary)}}
@media(max-width:1000px){{.wrap{{grid-template-columns:1fr}}.side{{position:static;height:auto;flex-direction:row;flex-wrap:wrap}}main{{padding:0 20px 80px}}.boards,.phones,.tiles,.plate,.ops{{grid-template-columns:1fr 1fr}}.spec{{grid-template-columns:1fr}}.rcs{{grid-template-columns:repeat(4,1fr)}}.phone{{transform:scale(.8);transform-origin:top center}}}}
</style></head><body>
<div class="wrap"><nav class="side"><p class="wm">{E(S['name'])}</p><p class="sub">Design system</p>{nav}
<div class="mode" role="group" aria-label="Appearance"><button data-m="light">Light</button><button data-m="dark">Dark</button></div></nav>
<main>{body}<footer>Created from a seed on {date.today().strftime('%-d %B %Y')}. Edit seed.json and re-run; don't edit by hand.</footer></main></div>
<script>
const root=document.documentElement,btns=[...document.querySelectorAll('.mode button')];
const setM=m=>{{root.dataset.theme=m;document.querySelector('.side').dataset.theme=m;btns.forEach(b=>b.classList.toggle('on',b.dataset.m===m));try{{localStorage.dsMode=m}}catch(e){{}}}};
setM((()=>{{try{{return localStorage.dsMode}}catch(e){{}}}})()||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'));
btns.forEach(b=>b.onclick=()=>setM(b.dataset.m));
const links=[...document.querySelectorAll('.side a[data-k]')];
const io=new IntersectionObserver(es=>es.forEach(x=>{{if(x.isIntersecting)links.forEach(a=>a.classList.toggle('on',a.dataset.k===x.target.id))}}),{{rootMargin:'-40% 0px -55% 0px'}});
document.querySelectorAll('section').forEach(s=>io.observe(s));
</script></body></html>"""
    with open(os.path.join(out, "index.html"), "w") as fh:
        fh.write(page)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seed", help="seed.json: at least {\"colors\": {\"primary\": \"#hex\"}}")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.seed) as fh:
        seed = json.load(fh)
    S = build(seed)
    os.makedirs(args.out, exist_ok=True)
    seed_dir = os.path.dirname(os.path.abspath(args.seed))
    for fam, path in S["files"].items():
        src = path if os.path.isabs(path) else os.path.join(seed_dir, path)
        os.makedirs(os.path.join(args.out, "fonts"), exist_ok=True)
        shutil.copy2(src, os.path.join(args.out, "fonts", os.path.basename(src)))
    writes = {"tokens.css": write_css(S), "Tokens.swift": write_swift(S), "tokens.json": write_dtcg(S),
              "design-system.json": write_system_json(S), "DESIGN-SYSTEM.md": write_md(S)}
    if os.path.abspath(args.seed) != os.path.abspath(os.path.join(args.out, "seed.json")):
        writes["seed.json"] = json.dumps(seed, indent=2) + "\n"
    for fn, text in writes.items():
        with open(os.path.join(args.out, fn), "w") as fh:
            fh.write(text)
    write_page(S, args.out)
    fails = [c for c in S["checks"] if not c["pass"]]
    print(f"Wrote {len(writes) + 1} files to {args.out}")
    print(f"Contrast: {len(S['checks']) - len(fails)}/{len(S['checks'])} pairs pass WCAG AA")
    for n in S["notes"]:
        print(f"  · {n}")
    for w in S["warnings"]:
        print(f"  ! {w}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

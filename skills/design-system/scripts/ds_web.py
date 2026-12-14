#!/usr/bin/env python3
"""Design system scanner for web codebases: CSS, SCSS, Less, React, HTML and web components.

  ds_web.py extract <repo> --out <dir>
      Read-only. Inventories colours, type, spacing, radii, shadows, opacity,
      motion and breakpoints, plus the CSS custom properties (and SCSS
      variables) the code already defines and how often var() uses them.
      Writes inventory.json, inventory.md and index.html to <dir>.

  ds_web.py audit <repo> --tokens <design-system.json> [--base REF]
      Checks lines added since REF (default HEAD, working tree included)
      for values outside the approved system. Exit code 1 if anything is
      flagged.

Reads stylesheets, <style> blocks and style="" attributes in HTML, Vue,
Svelte and Astro files, and in React files style={{...}} objects and
styled-components / css`` template literals. Web components count too: Lit's
css``, <style> in a shadow root's template and constructable stylesheets, with
:host read as the element's own tag; each custom element is listed as a
component (attributes, properties, variants, slots, parts, the CSS custom
properties it exposes). rem is converted to px at the root size (16 unless the
code sets html { font-size }), so 0.875rem and 14px count as one size.
Tailwind is read too (ds_tailwind.py): the theme from tailwind.config.* or
@theme, and every utility class, as the same records.

Standard library only. Never writes inside <repo>.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ds_core import (WEIGHTS, delta_e, fmt, histogram_md, line_of, nearest,  # noqa: E402
                     render_html, to_hex)
import ds_create  # noqa: E402,F401  contrast()
import ds_tailwind as tw  # noqa: E402

STYLE_EXT = (".css", ".scss", ".less", ".pcss")
MARKUP_EXT = (".html", ".htm", ".vue", ".svelte", ".astro")
SCRIPT_EXT = (".jsx", ".tsx", ".js", ".ts", ".mjs")
SKIP_DIRS = {"node_modules", "dist", "build", "out", ".next", ".nuxt", ".output", ".svelte-kit", ".vercel",
             "coverage", "vendor", ".git", "storybook-static", "__tests__", "__mocks__"}
SKIP_FILES = ["*.min.css", "*.min.js", "*.test.*", "*.spec.*", "*.stories.*", "*.d.ts", "*.config.*"]

NUMS = r"-?(?:\d+\.?\d*|\.\d+)"
LEN = re.compile(r"(" + NUMS + r")(px|rem|em|%|vh|vw|vmin|vmax|ch|ex)?(?![\w-])")
WEIGHT_NAMES = {v: k for k, v in WEIGHTS.items()}
WEIGHT_WORDS = {"normal": "regular", "bold": "bold", "lighter": "light", "bolder": "bold"}
CSS_NAMED = {"white": "#FFFFFF", "black": "#000000"}
COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|(?:rgba?|hsla?|oklch)\([^()]*\)|\b(?:white|black)\b")
MOTION_EASE = re.compile(r"\b(ease(?:-in-out|-in|-out)?|linear|step-start|step-end|steps\([^)]*\)|cubic-bezier\([^)]*\))")


# ---------------------------------------------------------------- reading files

def web_files(root, exclude):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and not x.startswith("."))
        for f in sorted(files):
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root)
            if not f.endswith(STYLE_EXT + MARKUP_EXT + SCRIPT_EXT):
                continue
            if any(fnmatch.fnmatch(f, g) for g in SKIP_FILES) or any(fnmatch.fnmatch(rel, g) for g in exclude):
                continue
            out.append(p)
    return out


def strip_css_comments(text):
    """/* */ comments out (and // lines in SCSS/Less), newlines kept so line numbers hold."""
    keep = lambda m: re.sub(r"[^\n]", " ", m.group(0))
    text = re.sub(r"/\*.*?\*/", keep, text, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'])//[^\n]*", lambda m: m.group(1) + " " * (len(m.group(0)) - len(m.group(1))), text)


def style_chunks(path, text):
    """(css text, line offset, kind) for every piece of CSS in a file. kind is "sheet" or "block" (one rule's declarations)."""
    if path.endswith(STYLE_EXT):
        return [(text, 0, "sheet", path.endswith((".scss", ".less")))]
    chunks = []
    script = path.endswith(SCRIPT_EXT)
    js_hole = lambda t: re.sub(r"\$\{[^}]*\}", "var(--js)", t) if script else t
    if path.endswith(MARKUP_EXT) or script:
        # In a script these are a shadow root's template (innerHTML = `<style>…`, Lit's html``) or JSX.
        for m in re.finditer(r"<style\b[^>]*>(.*?)</style>", text, flags=re.S | re.I):
            scss = bool(re.search(r'lang=["\'](?:scss|less)', m.group(0)[:80]))
            body = re.sub(r"^\s*\{\s*`|`\s*\}\s*$", lambda x: re.sub(r"[^\n]", " ", x.group(0)), m.group(1)) if script else m.group(1)
            chunks.append((js_hole(body), line_of(text, m.start(1)) - 1, "sheet", scss))
        for m in re.finditer(r"\sstyle=\"([^\"]*)\"", text):
            chunks.append((js_hole(m.group(1)), line_of(text, m.start(1)) - 1, "block", False))
    if script or path.endswith((".vue", ".svelte", ".astro")):
        # styled.div`...`, styled(Button)`...`, css`...` (Lit too), createGlobalStyle`...`,
        # sheet.replaceSync(`...`) for constructable stylesheets; keyframes are skipped.
        for m in re.finditer(r"(?:\b(?:styled(?:\.\w+|\([^)]*\))(?:\.attrs\([^)]*\))?|css|createGlobalStyle|injectGlobal)\s*|\.replaceSync\(\s*)`([^`]*)`", text):
            body = re.sub(r"\$\{[^}]*\}", "var(--js)", m.group(1))
            chunks.append((body if "{" in body else "& {" + body + "}", line_of(text, m.start(1)) - 1, "sheet", True))
        for m in re.finditer(r"\bstyle=\{\{", text):
            start = m.end() - 1
            depth, i = 0, start
            while i < len(text):
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                if depth == 0:
                    break
                i += 1
            body = text[start + 1:i]
            decls = []
            for km in re.finditer(r"(\w+)\s*:\s*('[^']*'|\"[^\"]*\"|`[^`]*`|" + NUMS + r")\s*(?=,|$)", body):
                prop = re.sub(r"([A-Z])", lambda x: "-" + x.group(1).lower(), km.group(1))
                val = km.group(2).strip("'\"`")
                if re.fullmatch(NUMS, val) and prop not in ("opacity", "font-weight", "line-height", "z-index", "flex", "order"):
                    val += "px"  # React reads bare numbers as px
                decls.append(f"{prop}: {val}")
            chunks.append(("; ".join(decls), line_of(text, m.start()) - 1, "block", False))
    return chunks


def walk_css(css, kind):
    """Yields (stack of preludes, [(prop, value, pos)]) for every block of declarations."""
    if kind == "block":
        decls, pos = [], 0
        for part in css.split(";"):
            if ":" in part:
                p, v = part.split(":", 1)
                decls.append((p.strip().lower(), v.strip(), pos + len(part) - len(part.lstrip())))
            pos += len(part) + 1
        yield ["[style]"], decls
        return
    stack, blocks = [], [[]]
    start, depth, quote, i = 0, 0, None, 0

    def flush(end):
        seg = css[start:end]
        stripped = seg.strip()
        if ":" in stripped and not stripped.startswith("@"):
            p, v = stripped.split(":", 1)
            if re.fullmatch(r"\$?[\w-]+", p.strip()):
                blocks[-1].append((p.strip().lower() if not p.strip().startswith("--") else p.strip(), v.strip().rstrip(";").strip(),
                                   start + len(seg) - len(seg.lstrip())))
    while i < len(css):
        c = css[i]
        if quote:
            if c == quote and css[i - 1] != "\\":
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and c == ";":
            flush(i)
            start = i + 1
        elif depth == 0 and c == "{":
            prelude = css[start:i].strip()
            # A nested declaration block in SCSS (font: { family: x }) is rare: treat as a rule.
            stack.append(prelude)
            blocks.append([])
            start = i + 1
        elif depth == 0 and c == "}":
            flush(i)
            decls = blocks.pop() if len(blocks) > 1 else []
            if stack:
                yield list(stack), decls
                stack.pop()
            start = i + 1
        i += 1
    flush(len(css))
    if blocks and blocks[0]:
        yield [], blocks[0]  # top-level SCSS variables


# ---------------------------------------------------------------- values

def parse_color(s):
    """(hex, alpha) for a CSS colour literal, or None."""
    s = s.strip()
    low = s.lower()
    if low in CSS_NAMED:
        return CSS_NAMED[low], None
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) not in (6, 8):
            return None
        a = int(h[6:8], 16) / 255 if len(h) == 8 else None
        return "#" + h[:6].upper(), (round(a, 2) if a is not None and a < 1 else None)
    m = re.match(r"(rgba?|hsla?|oklch)\((.*)\)$", low)
    if not m:
        return None
    parts = [p for p in re.split(r"[\s,/]+", m.group(2).strip()) if p]
    if len(parts) < 3 or any("var(" in p for p in parts):
        return None
    if m.group(1) == "oklch":  # Tailwind 4's palette and modern CSS
        try:
            L = float(parts[0][:-1]) / 100 if parts[0].endswith("%") else float(parts[0])
            C = float(parts[1][:-1]) / 100 * 0.4 if parts[1].endswith("%") else float(parts[1])
            a = (float(parts[3][:-1]) / 100 if parts[3].endswith("%") else float(parts[3])) if len(parts) > 3 else 1
            return ds_create.oklch_hex(L, C, float(re.sub(r"deg$", "", parts[2]))), (round(a, 2) if a < 1 else None)
        except ValueError:
            return None
    try:
        num = lambda p, scale: float(p[:-1]) / 100 * scale if p.endswith("%") else float(re.sub(r"deg$", "", p))
        a = num(parts[3], 1) if len(parts) > 3 else 1
        if m.group(1).startswith("rgb"):
            r, g, b = (num(p, 255) / 255 for p in parts[:3])
        else:
            hh, ss, ll = num(parts[0], 360) % 360 / 360, num(parts[1], 1) if parts[1].endswith("%") else float(parts[1]) / 100, \
                num(parts[2], 1) if parts[2].endswith("%") else float(parts[2]) / 100
            q = ll * (1 + ss) if ll < 0.5 else ll + ss - ll * ss
            p_ = 2 * ll - q
            def hue(t):
                t %= 1
                return p_ + (q - p_) * 6 * t if t < 1 / 6 else q if t < 1 / 2 else p_ + (q - p_) * (2 / 3 - t) * 6 if t < 2 / 3 else p_
            r, g, b = hue(hh + 1 / 3), hue(hh), hue(hh - 1 / 3)
    except ValueError:
        return None
    return to_hex(*(max(0.0, min(1.0, x)) for x in (r, g, b))), (round(a, 2) if a < 1 else None)


class Ctx:
    def __init__(self, root_px=16.0):
        self.root_px = root_px
        self.tokens = {}       # "--name" or "$name" -> raw value (first definition)
        self.token_meta = {}   # name -> (file, line, selector)
        self.modes = defaultdict(list)
        self.token_rooted = {}  # name -> defined at :root / top level (not under a class)

    def resolve(self, value, depth=0):
        """var(--x) and $x swapped for their values (recursively), so a spacing token still counts as its number."""
        if depth > 4:
            return value
        def sub(m):
            name, fb = m.group(1), m.group(2)
            if name in self.tokens:
                return self.resolve(self.tokens[name], depth + 1)
            return self.resolve(fb.strip(), depth + 1) if fb else m.group(0)
        v = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\))?[^()]*))?\)", sub, value)
        return re.sub(r"\$([\w-]+)", lambda m: self.resolve(self.tokens["$" + m.group(1)], depth + 1) if "$" + m.group(1) in self.tokens else m.group(0), v)

    def px(self, num, unit):
        v = float(num)
        if unit in (None, "", "px"):
            return v
        if unit == "rem":
            return round(v * self.root_px, 2)
        return None


def first_family(v):
    fam = v.split(",")[0].strip().strip("'\"")
    if fam in ("inherit", "initial", "unset", "var(--js)") or fam.startswith("var("):
        return None
    if fam in ("system-ui", "-apple-system", "BlinkMacSystemFont", "sans-serif", "serif", "monospace", "ui-sans-serif"):
        return "system"
    return fam


def weight_name(v):
    v = (v or "").strip().lower()
    if v in WEIGHT_WORDS:
        return WEIGHT_WORDS[v]
    if re.fullmatch(r"\d{3}", v):
        return WEIGHT_NAMES.get(int(v), "regular")
    return None


def host_sel(sel, tag):
    """Inside a shadow root: :host(.big) and :host are the element itself (x-button.big, x-button), and any
    other selector only reaches inside it (button -> x-button button)."""
    if not tag or not sel or sel.startswith("@"):
        return sel
    out = []
    for part in re.split(r",(?![^()]*\))", sel):
        part = part.strip()
        if ":host" in part:
            part = re.sub(r":host-context\(([^()]*)\)", lambda m: m.group(1) + " " + tag, part)
            part = re.sub(r":host\(((?:[^()]|\([^()]*\))*)\)", lambda m: tag + m.group(1), part)
            part = re.sub(r":host(?![\w-])", tag, part)
        elif not part.startswith((tag, "&")) and part not in ("from", "to") and not re.fullmatch(r"[\d.]+%", part):
            part = tag + " " + part
        out.append(part)
    return ", ".join(out)


def mask_tokens(value, ctx):
    """var(--ink) and $ink blanked out when the code defines them, so what's left are the literals.
    var(--hook, #fff) with --hook undefined keeps its fallback: that #fff is typed in."""
    def sub(m):
        if m.group(1) in ctx.tokens:
            return " "
        return mask_tokens(m.group(2), ctx) if m.group(2) else m.group(0)
    v = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|\((?:[^()]|\([^()]*\))*\))*))?\)", sub, value)
    return re.sub(r"\$([\w-]+)", lambda m: " " if "$" + m.group(1) in ctx.tokens else m.group(0), v)


def scan_block(rel, lines_of, stack, decls, ctx, inv, default_family, host=None):
    """One rule's declarations -> inventory records. host: the custom element a shadow root's styles belong to."""
    stack = [host_sel(p, host) for p in stack]
    if any(p.startswith(("@keyframes", "@-webkit-keyframes", "@font-face")) or re.match(r"@media\s+print\b", p) for p in stack):
        return  # animation frames, font files and print styles aren't the on-screen system
    sel = next((p for p in reversed(stack) if p and not p.startswith("@")), "")
    view = sel.split(",")[0].strip()[:60]

    def add(cat, pos, value, **extra):
        ln = lines_of(pos)
        inv[cat].append(dict({"file": rel, "line": ln, "value": value, "code": extra.pop("code", "")[:160], "view": view}, **extra))

    pair_check(rel, lines_of, sel, decls, ctx, inv)
    state_check(rel, lines_of, sel, decls, ctx, inv)
    font = {}
    for prop, raw, pos in decls:
        if prop.startswith("--") or prop.startswith("$"):
            continue
        val = re.sub(r"\s*!important\s*$", "", ctx.resolve(raw))
        code = f"{prop}: {raw}"
        # Colours: every literal in the value (gradients, borders, shadows included). A colour reached
        # through a defined custom property or SCSS variable is a use of that token, not a literal.
        lit = re.sub(r"\s*!important\s*$", "", ctx.resolve(mask_tokens(raw, ctx)))
        for cm in COLOR_RE.finditer(lit):
            if prop in ("font-family", "content", "src") or "mask" in prop or "url(" in lit[:cm.start()]:
                continue
            c = parse_color(cm.group(0))
            if not c:
                continue
            if cm.group(0).lower() in CSS_NAMED:
                add("colors", pos, "system:." + cm.group(0).lower(), kind="system", opacity=None, code=code)
            else:
                add("colors", pos, c[0], kind="literal", opacity=c[1], code=code)
        if prop in ("font-size", "font-weight", "font-family", "font"):
            font.setdefault(prop, (val, pos, code))
        elif re.fullmatch(r"(padding|margin)(-(top|right|bottom|left|inline|block)(-(start|end))?)?|(row-|column-)?gap", prop):
            src = "gap" if "gap" in prop else prop.split("-")[0]
            for lm in LEN.finditer(val):
                v = ctx.px(lm.group(1), lm.group(2))
                if v is not None and v > 0 and not re.match(r"[\w-]", val[lm.end():lm.end() + 1] or " "):
                    add("spacing", pos, float(v), source=src, edges=prop.partition("-")[2] or "all", code=code)
        elif prop.startswith("border") and "radius" in prop:
            for lm in LEN.finditer(val.split("/")[0]):
                v = ctx.px(lm.group(1), lm.group(2))
                if v is not None and 0 < v < 999:
                    add("radii", pos, float(v), code=code)
        elif prop == "box-shadow" and val not in ("none", "inherit", "initial", "unset") and "var(" not in val:
            for part in re.split(r",(?![^()]*\))", val):
                part = part.strip()
                col = COLOR_RE.search(part)
                add("shadows", pos, re.sub(r"\s+", " ", part), css=part, color=col.group(0) if col else None, code=code)
        elif prop == "opacity":
            try:
                v = float(val)
                if 0 < v < 1:
                    add("opacity", pos, v, code=code)
            except ValueError:
                pass
        elif prop in ("transition", "animation", "transition-duration", "animation-duration"):
            eases = {p: decls_get(decls, p) for p in ("transition-timing-function", "animation-timing-function")}
            for part in re.split(r",(?![^()]*\))", val):
                dm = re.search(r"(?<![\w.-])(" + NUMS + r")(ms|s)\b", part)
                if not dm:
                    continue
                dur = float(dm.group(1)) / (1000 if dm.group(2) == "ms" else 1)
                if dur <= 0:
                    continue
                em = MOTION_EASE.search(part) or MOTION_EASE.search(eases.get(prop.split("-")[0] + "-timing-function") or "")
                add("motion", pos, f"{em.group(1) if em else 'ease'} {fmt(dur)}s", code=code)

    if "font" in font and "font-size" not in font:
        v, pos, code = font["font"]
        parsed = font_shorthand(v)
        if parsed:
            size, weight, family = parsed
            font["font-size"] = (size, pos, code)
            font.setdefault("font-weight", (weight or "", pos, code))
            font.setdefault("font-family", (family, pos, code))
    if "font-size" in font and font["font-size"][0].strip() in ("inherit", "initial", "unset", "revert"):
        del font["font-size"]
    if "font-size" in font:
        v, pos, code = font["font-size"]
        fam = first_family(font["font-family"][0]) if "font-family" in font else None
        weight = weight_name(font["font-weight"][0]) if "font-weight" in font else None
        lm = re.fullmatch(r"(" + NUMS + r")(px|rem)?", v.strip())
        fam = fam or default_family
        if lm and float(lm.group(1)) <= 0:
            return  # font-size: 0 hides text; not a size
        if lm and ctx.px(lm.group(1), lm.group(2)) is not None:
            size = ctx.px(lm.group(1), lm.group(2))
            add("fonts", pos, size, family=fam, size=float(size), weight=weight, scales=lm.group(2) == "rem", code=code)
        else:
            add("fonts", pos, "computed", family=fam, size=None, weight=weight, expr=v[:80],
                scales=bool(re.search(r"rem|em|%|clamp|vw", v)), code=code)
    elif "font-family" in font:
        v, pos, code = font["font-family"]
        if first_family(v):
            inv["font_families"].append({"file": rel, "line": lines_of(pos), "value": first_family(v), "code": code[:160]})


def font_shorthand(v):
    """font: [style] [weight] size[/line-height] family -> (size, weight, family), or None.
    Split at top-level spaces, so clamp(22px, 2vw, 34px) and 12.4cqw stay one size."""
    toks, depth, cur = [], 0, ""
    for ch in v.strip():
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch.isspace() and depth == 0:
            if cur:
                toks.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        toks.append(cur)
    for i, t in enumerate(toks):
        base = re.split(r"/(?![^()]*\))", t)[0]
        if re.fullmatch(NUMS + r"[a-z%]+", base) or base.startswith(("clamp(", "min(", "max(", "calc(")) or \
                base in ("xx-small", "x-small", "small", "medium", "large", "x-large", "xx-large", "smaller", "larger"):
            if i + 1 >= len(toks) and not base.startswith(("clamp(", "min(", "max(", "calc(")):
                continue  # nothing after it: not a size followed by a family
            weight = next((w for w in toks[:i] if re.fullmatch(r"\d{3}|bold|bolder|lighter|normal", w)), None)
            rest = toks[i + 1:]
            if rest and rest[0] == "/":
                rest = rest[2:]  # size / line-height, written with spaces
            elif rest and rest[0].startswith("/"):
                rest = rest[1:]  # size /line-height
            return base, weight, " ".join(rest)
    return None


def area_bg(rel, sel, ctx):
    """The background of the area a file or selector is named after (BlogHero.css, .nav-pills-blog -> .blog-page's)."""
    name = os.path.basename(rel).lower()
    for word, hx in getattr(ctx, "area_bg", {}).items():
        if name.startswith(word) or re.search(r"(?:^|[-_/])" + word + r"(?:$|[-_.])", rel.lower()) or \
                re.search(r"(?:^|[\s.-])" + word + r"(?:$|[\s.:-])", sel.lower()):
            return hx
    return None


def blend(fg, a, bg):
    """fg at alpha a over bg, as the opaque colour the eye sees."""
    f, b = (tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in (fg, bg))
    return "#%02X%02X%02X" % tuple(round(x * a + y * (1 - a)) for x, y in zip(f, b))


def pair_check(rel, lines_of, sel, decls, ctx, inv):
    """Text colour against what it sits on, WCAG 2.2 AA. "same rule" when the rule sets both;
    "page" when it sets only the text colour and is assumed to sit on the page background."""
    if not sel or re.search(r"disabled|::?placeholder|::?selection|\[aria-disabled", sel) or not getattr(ctx, "page_bg", None):
        return
    get = lambda *ps: next(((v, pos) for p, v, pos in decls if p in ps), (None, None))
    fv, fpos = get("color")
    if not fv:
        return
    fv = re.sub(r"\s*!important$", "", ctx.resolve(fv))
    fm = COLOR_RE.fullmatch(fv.strip())
    fc = parse_color(fm.group(0)) if fm else None
    if not fc:
        return
    bv, _ = get("background-color", "background")
    bc, tier = None, "page"
    if bv:
        bv = re.sub(r"\s*!important$", "", ctx.resolve(bv))
        if re.search(r"gradient|url\(|var\(", bv):
            return  # an image or gradient behind: can't tell
        bm = COLOR_RE.search(bv)
        bc = parse_color(bm.group(0)) if bm else None
        if bv.strip() in ("transparent", "none", "inherit"):
            bc = None
        elif not bc:
            return
        if bc and bc[1] is not None and bc[1] < 0.9:
            return  # a see-through fill (a glass pill on a hero): what shows through decides, and that isn't in the rule
        tier = "same rule" if bc else "page"
    page = getattr(ctx, "file_bg", {}).get(rel) or area_bg(rel, sel, ctx) or ctx.page_bg
    under = bc[0] if bc and bc[1] is None else blend(bc[0], bc[1], page) if bc else page
    seen = blend(fc[0], fc[1], under) if fc[1] is not None else fc[0]
    size_v, _ = get("font-size")
    weight = weight_name((get("font-weight")[0] or "")) or ""
    lm = re.fullmatch(r"(" + NUMS + r")(px|rem)?", re.sub(r"\s*!important$", "", ctx.resolve(size_v or "")).strip())
    px = ctx.px(lm.group(1), lm.group(2)) if lm else None
    large = bool(px and (px >= 24 or (px >= 18.66 and weight in ("bold", "heavy", "black"))))
    need = 3 if large else 4.5
    r = ds_create.contrast(seen, under)
    inv["contrast"].append({"file": rel, "line": lines_of(fpos), "value": round(r, 2), "need": need, "pass": r >= need,
                            "fg": fc[0] + (f" @{fmt(fc[1])}" if fc[1] is not None else ""), "bg": under, "tier": tier,
                            "view": sel.split(",")[0].strip()[:60], "code": f"color: {fv}" + (f"; background: {bv}" if bv else "")})


STATE_RE = re.compile(r":(focus-visible|focus-within|focus|hover|active|disabled)\b|\[(disabled|aria-disabled[^\]]*)\]|\.(is-)?disabled\b")
NO_OUTLINE = re.compile(r"^(?:none|0(?:px)?|transparent)(?:\s*!important)?$")


def state_check(rel, lines_of, sel, decls, ctx, inv):
    """Hover, focus, active and disabled styles, per element (the selector without its state)."""
    if not sel:
        return
    props = {p: re.sub(r"\s*!important$", "", ctx.resolve(v)) for p, v, _ in decls}
    pos = decls[0][2] if decls else 0
    for part in re.split(r",(?![^()]*\))", sel):
        part = part.strip()
        m = STATE_RE.search(part)
        base = re.sub(r"\s+", " ", STATE_RE.sub("", part)).strip() or "*"
        state = (m.group(1) or ("disabled" if m.group(2) or "disabled" in m.group(0) else None)) if m else None
        if ":not(:focus-visible)" in part.replace(" ", ""):
            continue  # :focus:not(:focus-visible) hides the ring for mouse clicks only; keyboard focus keeps it
        if state == "focus-within":
            # A parent that shows focus for what's inside it (.form:focus-within { border-bottom-width: 2px })
            shows = {k: v for k, v in props.items() if re.match(r"outline|border|box-shadow|background|text-decoration", k) and not NO_OUTLINE.match(v)}
            if shows:
                inv["states"].append({"file": rel, "line": lines_of(pos), "value": "focus-within", "base": base, "view": part[:60],
                                      "ring": "; ".join(f"{k}: {v}" for k, v in sorted(shows.items())), "code": "; ".join(f"{k}: {v}" for k, v in props.items())[:160]})
            continue
        kill = NO_OUTLINE.match(props.get("outline", "x")) or NO_OUTLINE.match(props.get("outline-width", "x")) or props.get("outline-style") == "none"
        ring = {k: v for k, v in props.items() if k in ("outline", "outline-color", "outline-offset", "outline-width", "box-shadow", "border-color", "text-decoration")
                and not NO_OUTLINE.match(v)}
        if state in ("focus", "focus-visible") or (state is None and kill):
            inv["states"].append({"file": rel, "line": lines_of(pos), "value": state or "base", "base": base, "removes": bool(kill),
                                  "ring": "; ".join(f"{k}: {v}" for k, v in sorted(ring.items())), "view": part[:60],
                                  "code": "; ".join(f"{k}: {v}" for k, v in props.items())[:160]})
        elif state in ("hover", "active", "disabled"):
            cols = [parse_color(c.group(0)) for k, v in props.items() if "color" in k or k == "background" for c in COLOR_RE.finditer(v)]
            inv["states"].append({"file": rel, "line": lines_of(pos), "value": state, "base": base, "view": part[:60],
                                  "colors": [c[0] + (f" @{fmt(c[1])}" if c[1] is not None else "") for c in cols if c],
                                  "opacity": props.get("opacity"), "code": "; ".join(f"{k}: {v}" for k, v in props.items())[:160]})


def state_summary(states, page_bg, file_bg=None):
    """Focus rings removed with nothing in their place (WCAG 2.4.7), rings that don't stand out (1.4.11),
    how many focus and disabled styles there are, and hover colours."""
    by = defaultdict(list)
    for r in states:
        by[r["base"]].append(r)
    has_ring = lambda rs: any(r["value"] in ("focus", "focus-visible") and r["ring"] for r in rs)
    global_kill = [r for r in states if r.get("removes") and r["value"] in ("base", "focus") and r["base"] in ("*", "a", "button", "input", "html", "body")]
    removed = []
    for base, rs in by.items():
        kills = [r for r in rs if r.get("removes")]
        held = any(r["value"] == "focus-within" and (base + " ").startswith(r["base"] + " ") for r in states)  # its parent shows focus
        if kills and not held and not has_ring(rs) and not (base.endswith(("input", "textarea", "select")) and any("border-color" in (r.get("ring") or "") for r in rs)):
            removed.append(kills[0])
    rings = Counter(r["ring"] for r in states if r["value"] in ("focus", "focus-visible") and r["ring"])
    weak = []
    for r in states:
        if r["value"] in ("focus", "focus-visible") and r["ring"]:
            m = COLOR_RE.search(r["ring"])
            c = parse_color(m.group(0)) if m else None
            if c:
                bg = (file_bg or {}).get(r["file"], page_bg)
                seen = blend(c[0], c[1], bg) if c[1] is not None else c[0]
                ratio = ds_create.contrast(seen, bg)
                if ratio < 3:
                    weak.append(dict(r, ratio=round(ratio, 2)))
    hover_only = sorted(b for b, rs in by.items() if any(r["value"] == "hover" for r in rs) and not any(r["value"] in ("focus", "focus-visible") for r in rs))
    disabled = Counter(r.get("opacity") or ", ".join(r.get("colors", [])) or "other" for r in states if r["value"] == "disabled")
    hover_cols = Counter(c for r in states if r["value"] == "hover" for c in r.get("colors", []))
    return {"removed": removed, "global_kill": global_kill, "rings": rings, "weak": weak, "hover_only": hover_only,
            "disabled": disabled, "hover_colors": hover_cols, "focus_rules": sum(1 for r in states if r["value"] in ("focus", "focus-visible"))}


def simple_selectors(view):
    """.cs.brand-deputy > .x:hover -> [.cs, .brand-deputy, .x, …]: the pieces a selector exception can name."""
    return re.findall(r"[.#]?[A-Za-z_][\w-]*|\[[^\]]*\]", view or "")


def selector_out(view, patterns):
    """True when a rule's selector falls under a "selector:" exception (.brand-*, .scene-*)."""
    return bool(view) and any(fnmatch.fnmatch(view, p) or any(fnmatch.fnmatch(x, p) for x in simple_selectors(view)) for p in patterns)


def decls_get(decls, prop):
    return next((v for p, v, _ in decls if p == prop), None)


def breakpoints(rel, lines_of, css, inv, ctx):
    for m in re.finditer(r"@media[^{]*", css):
        for bm in re.finditer(r"(min|max)-width\s*:\s*(" + NUMS + r")(px|em|rem)|width\s*[<>]=?\s*(" + NUMS + r")(px|em|rem)", m.group(0)):
            num, unit = (bm.group(2), bm.group(3)) if bm.group(2) else (bm.group(4), bm.group(5))
            v = float(num) * (16 if unit in ("em", "rem") else 1)
            edge = bm.group(1) or ("max" if "<" in bm.group(0) else "min")
            inv["breakpoints"].append({"file": rel, "line": lines_of(m.start()), "value": v, "edge": edge, "code": m.group(0).strip()[:160]})


# ---------------------------------------------------------------- web components

DEFINE_RE = re.compile(r"customElements\.define\(\s*['\"`]([\w-]+)['\"`]\s*,\s*(class\b|\w+)")
DECORATED_RE = re.compile(r"@(?:customElement\(\s*['\"`]([\w-]+)['\"`]\s*\)|Component\(\s*\{[^}]*?\btag\s*:\s*['\"`]([\w-]+)['\"`][^}]*\}\s*\))"
                          r"\s*(?:export\s+)?(?:default\s+)?class\s+(\w+)")
PROP_DECORATOR = re.compile(r"@(property|Prop|state|State)\(\s*(\{[^)]*\})?\s*\)\s*((?:(?:public|private|protected|readonly|declare|accessor)\s+)*)"
                            r"(\w+)\s*[!?]?\s*(?::\s*([^=;\n]+?))?\s*(?:=\s*([^;\n]+?))?\s*;?\s*$", re.M)


def brace_end(text, i):
    """Index just past the brace block opening at or after text[i]."""
    i = text.index("{", i)
    depth = 0
    while i < len(text):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
        if depth == 0:
            break
    return i


def element_spans(rel, text):
    """[(tag, class name, start, end)] for every custom element a script defines: customElements.define,
    Lit's @customElement and Stencil's @Component({ tag })."""
    if not rel.endswith(SCRIPT_EXT):
        return []
    out = []
    for m in DECORATED_RE.finditer(text):
        cm = re.search(r"class\s+\w+", text[m.start():m.end()])
        start = m.start() + cm.start()
        out.append((m.group(1) or m.group(2), m.group(3), m.start(), brace_end(text, start)))
    for m in DEFINE_RE.finditer(text):
        tag, cls = m.group(1), m.group(2)
        if cls == "class":  # customElements.define('x-y', class extends HTMLElement { … })
            out.append((tag, "".join(w.capitalize() for w in tag.split("-")), m.start(), brace_end(text, m.start(2))))
            continue
        cm = re.search(r"\bclass\s+" + re.escape(cls) + r"\b[^{]*\{", text)
        if cm and not any(o[1] == cls for o in out):
            out.append((tag, cls, cm.start(), brace_end(text, cm.end() - 1)))
    return sorted(out, key=lambda o: o[2])


def host_of(spans, pos, rel=None, by_sheet=None):
    """The tag whose class holds pos; a file's only element; or a stylesheet named in its styleUrl."""
    inside = [t for t, _, a, b in spans if a <= pos < b]
    if inside:
        return inside[0]
    if len(spans) == 1:
        return spans[0][0]
    return (by_sheet or {}).get(rel)


def jsdoc(text, start):
    """The /** */ block just above start (decorators in between are fine): description and @tags."""
    m = re.search(r"/\*\*((?:(?!\*/).)*)\*/\s*(?:@\w+\((?:[^()]|\([^()]*\))*\)\s*)*(?:export\s+)?(?:default\s+)?$", text[:start], re.S)
    if not m:
        return "", []
    lines = [re.sub(r"^\s*\*\s?", "", ln).strip() for ln in m.group(1).split("\n")]
    desc = " ".join(ln for ln in lines if ln and not ln.startswith("@"))
    tags = [re.match(r"@(\w+)\s*(.*)", ln).groups() for ln in lines if re.match(r"@\w+", ln)]
    return desc, tags


def scan_elements(sources, ctx, system, hidden_views=()):
    """Custom elements as components: what they take (attributes and properties), their variants
    (attribute values the styles or types name), slots, parts, the CSS custom properties they expose
    for theming (a var() with a fallback that nothing defines), the tokens they use and where they're used."""
    cfg = (system or {}).get("components", {})
    screens = set(cfg.get("screens", []))
    family_of = {m: fam for fam, v in cfg.items() if isinstance(v, dict) for m in v.get("members", [])}
    found = []
    for rel, text in sources.items():
        for tag, cls, start, end in element_spans(rel, text):
            if cls in hidden_views:
                continue
            body = text[start:end]
            desc, tags = jsdoc(text, start)
            params, seen = [], set()

            def param(name, typ, default="", note=""):
                if name not in seen:
                    seen.add(name)
                    params.append({"name": name, "type": typ + (f" · {note}" if note else ""), "default": default[:40], "binding": False})
            for pm in PROP_DECORATOR.finditer(body):
                kind, opts, mods, name, ts, default = pm.groups()
                if kind.lower() == "state" or "private" in (mods or "") or name.startswith("_"):
                    continue  # internal state, not part of the element's API
                tm = re.search(r"\btype\s*:\s*(\w+)", opts or "")
                typ = tm.group(1) if tm else (ts or "").strip() or ("Boolean" if default in ("true", "false") else
                                                                     "Number" if default and re.fullmatch(NUMS, default) else "String")
                am = re.search(r"\battribute\s*:\s*['\"]([\w-]+)['\"]", opts or "")
                param(am.group(1) if am else name, typ, (default or "").strip(), "reflected" if re.search(r"\breflect\s*:\s*true", opts or "") else "")
            sp = re.search(r"static\s+(?:get\s+)?properties\s*(?:\(\)\s*\{\s*return\s*|=\s*)\{", body)
            if sp:
                inner = body[sp.end() - 1:brace_end(body, sp.end() - 1)]
                for pm in re.finditer(r"(\w+)\s*:\s*\{([^{}]*)\}", inner):
                    if re.search(r"\bstate\s*:\s*true", pm.group(2)) or pm.group(1).startswith("_"):
                        continue
                    tm = re.search(r"\btype\s*:\s*(\w+)", pm.group(2))
                    dm = re.search(r"this\." + pm.group(1) + r"\s*=\s*([^;\n]+)", body)
                    param(pm.group(1), tm.group(1) if tm else "String", dm.group(1).strip() if dm else "",
                          "reflected" if re.search(r"\breflect\s*:\s*true", pm.group(2)) else "")
            om = re.search(r"observedAttributes\s*(?:\(\)\s*\{\s*return\s*|=\s*)\[([^\]]*)\]", body)
            for a in re.findall(r"['\"`]([\w-]+)['\"`]", om.group(1) if om else ""):
                param(a, "attribute")
            # Variants: attribute values its styles pick out (:host([variant="ghost"])) or its type spells out.
            variants = defaultdict(list)
            for vm in re.finditer(r":host\(\s*\[([\w-]+)=['\"]?([\w-]+)['\"]?\]", body):
                variants[vm.group(1)].append(vm.group(2))
            for pm in PROP_DECORATOR.finditer(body):
                lits = re.findall(r"['\"]([\w-]+)['\"]", pm.group(5) or "")
                if pm.group(5) and "|" in pm.group(5) and lits:
                    variants[pm.group(4)] += lits
            slots = [{"name": n or "default", "doc": ""} for n in dict.fromkeys(
                re.findall(r"<slot\b(?:[^>]*?\bname=['\"]([\w-]+)['\"])?", body))]
            parts = [{"name": n, "doc": ""} for n in dict.fromkeys(p for grp in re.findall(r"\bpart=['\"]([\w\s-]+)['\"]", body) for p in grp.split())]
            hooks = {}
            for vm in re.finditer(r"var\(\s*(--[\w-]+)\s*,\s*((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)", body):
                if vm.group(1) not in ctx.tokens:
                    hooks.setdefault(vm.group(1), {"name": vm.group(1), "default": vm.group(2).strip()[:40], "doc": ""})
            for t, rest in tags:
                nm = re.match(r"(--[\w-]+|[\w-]+|-)?\s*(?:-\s*)?(.*)", rest)
                name, note = (nm.group(1) or "-"), nm.group(2).strip()
                if t in ("cssprop", "cssproperty") and name.startswith("--"):
                    hooks.setdefault(name, {"name": name, "default": "", "doc": ""})["doc"] = note
                elif t == "slot":
                    slot = next((x for x in slots if x["name"] == ("default" if name == "-" else name)), None)
                    if not slot:
                        slots.append(slot := {"name": "default" if name == "-" else name, "doc": ""})
                    slot["doc"] = note
                elif t in ("csspart", "part"):
                    part = next((x for x in parts if x["name"] == name), None)
                    if not part:
                        parts.append(part := {"name": name, "doc": ""})
                    part["doc"] = note
            tokens = sorted({"root." + n for n in re.findall(r"var\(\s*(--[\w-]+)", body) if n in ctx.tokens})
            found.append({"name": cls, "tag": tag, "file": rel, "line": line_of(text, start), "kind": "custom element",
                          "private": False, "doc": desc, "params": params,
                          "variants": [{"enum": k, "cases": list(dict.fromkeys(v))} for k, v in variants.items()],
                          "tokens": tokens, "slots": slots, "parts": parts, "css_props": sorted(hooks.values(), key=lambda h: h["name"]),
                          "screen": cls in screens, "family": family_of.get(cls), "span": (rel, start, end)})
    # Where each is used: <tag in any template, page or JSX, outside its own definition.
    tags = {c["tag"]: c for c in found}
    for c in found:
        uses, where = 0, set()
        pat = re.compile(r"<" + re.escape(c["tag"]) + r"(?![\w-])([^>]*)")
        for rel, text in sources.items():
            for um in pat.finditer(text):
                if c["span"][0] == rel and c["span"][1] <= um.start() < c["span"][2]:
                    continue
                encl = [x for x in found if x["span"][0] == rel and x["span"][1] <= um.start() < x["span"][2]]
                uses += 1
                where.add(encl[0]["name"] if encl else os.path.basename(rel))
                for v in c["variants"]:  # values written where it's used: <x-button variant="primary">
                    am = re.search(r"\b" + re.escape(v["enum"]) + r"=['\"]([\w-]+)['\"]", um.group(1))
                    if am and am.group(1) not in v["cases"]:
                        v["cases"].append(am.group(1))
        c["uses"], c["used_in"] = uses, sorted(where)
        own = next(t for r, t in sources.items() if r == c["file"])[c["span"][1]:c["span"][2]]
        c["built_from"] = sorted(tags[t]["name"] for t in tags if t != c["tag"] and re.search(r"<" + re.escape(t) + r"(?![\w-])", own))
    for c in found:
        c.pop("span")
    return found


# ---------------------------------------------------------------- React components

JSX_EXT = (".jsx", ".tsx", ".js")
COMPONENT_RE = re.compile(
    r"^[ \t]*(export\s+(?:default\s+)?)?(?:"
    r"function\s+([A-Z]\w*)\s*(?:<[^>(]*>)?\s*\("
    r"|(?:const|let)\s+([A-Z]\w*)\s*(:[^=\n]+)?=\s*(?:(?:React\.)?(?:memo|forwardRef)\s*(?:<[^>]*>)?\(\s*)*"
    r"(?:function\s*\w*\s*)?(?:async\s*)?(?:<[^>(]*>)?\()", re.M)
PAGE_PATH = re.compile(r"(?:^|/)(?:pages|routes|views|screens)/(?!(?:.*/)?(?:components|ui|parts|partials|widgets)/)|(?:^|/)app/(?:.*/)?(?:page|layout)\.[jt]sx?$")
PAGE_SUFFIX = ("Page", "Screen", "Route", "Layout")


def close_of(text, i, o="(", c=")"):
    """Index of the bracket closing the one opened just before i."""
    depth = 1
    while i < len(text) and depth:
        depth += (text[i] == o) - (text[i] == c)
        i += 1
    return i - 1


def top_split(s, sep=","):
    """Split at sep outside brackets, quotes and generics."""
    out, depth, cur, q = [], 0, "", None
    for i, ch in enumerate(s):
        if q:
            q = None if ch == q else q
        elif ch in "'\"`":
            q = ch
        elif ch in "([{<":
            depth += 1
        elif ch in ")]}" or (ch == ">" and s[i - 1:i] != "="):  # => in a function type isn't a bracket
            depth -= 1
        if ch in sep and depth == 0 and not q:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [x.strip() for x in out + [cur] if x.strip()]


def type_members(text, name):
    """{prop: (type, optional)} from `interface Name {…}` or `type Name = {…}` in the same file."""
    m = re.search(r"(?:interface\s+" + re.escape(name) + r"\b[^{]*|type\s+" + re.escape(name) + r"\s*=\s*[^{;]*?)\{", text)
    if not m:
        return {}
    return block_members(text[m.end():close_of(text, m.end(), "{", "}")])


def block_members(block):
    out = {}
    for part in top_split(block, ";\n"):
        mm = re.match(r"(?:readonly\s+)?(['\"]?)([\w-]+)\1(\?)?\s*:\s*(.+)$", re.sub(r"/\*.*?\*/|//[^\n]*", "", part, flags=re.S).strip(), re.S)
        if mm:
            out[mm.group(2)] = (" ".join(mm.group(4).split()).rstrip(",;"), bool(mm.group(3)))
    return out


def literal_union(t, text):
    """'primary' | 'ghost' -> [primary, ghost]; follows one type alias in the same file."""
    if re.fullmatch(r"[A-Z]\w*", t or ""):
        am = re.search(r"type\s+" + t + r"\s*=\s*([^;\n]+(?:\n\s*\|[^;\n]+)*)", text)
        t = am.group(1) if am else t
    parts = [x.strip() for x in (t or "").strip().lstrip("|").split("|")]
    lits = [re.fullmatch(r"['\"]([\w-]+)['\"]", x) for x in parts]
    return [x.group(1) for x in lits] if len(parts) > 1 and all(lits) else []


def scan_react(sources, ctx, system, hidden_views=()):
    """React (and Preact, Solid) function components as components: their props (destructured, typed or both),
    variants (string-literal union props, and values written where they're used), the JSDoc above them,
    tokens they use, which other components they're built from and where they're used. Pages are screens."""
    cfg = (system or {}).get("components", {})
    screens = set(cfg.get("screens", []))
    family_of = {m: fam for fam, v in cfg.items() if isinstance(v, dict) for m in v.get("members", [])}
    found = []
    for rel, text in sources.items():
        if not rel.endswith(JSX_EXT) or "<" not in text:
            continue
        for m in COMPONENT_RE.finditer(text):
            name = m.group(2) or m.group(3)
            if name in hidden_views:
                continue
            pclose = close_of(text, m.end())
            params = text[m.end():pclose]
            after = re.match(r"\s*(?::\s*[^={]+?)?\s*(=>)?\s*", text[pclose + 1:])
            b = pclose + 1 + after.end()
            if b >= len(text) or text[b] not in "{(<":
                continue
            end = (brace_end(text, b) if text[b] == "{" else close_of(text, b + 1) + 1 if text[b] == "(" else
                   (text.find(";\n", b) + 1 or len(text)))
            body = text[b:end]
            if not re.search(r"<(?:[A-Za-z][\w.]*|>)[\s\S]*?(?:/>|</)", body):
                continue  # not a component: a helper or hook that happens to be capitalised
            # Props: destructured names and defaults, and the type they're declared with.
            first = (top_split(params) or [""])[0]
            destr, typed = {}, {}
            inner, ptype = None, None
            if first.startswith("{"):
                ce = close_of(first, 1, "{", "}")
                inner = first[1:ce]
                tm = re.match(r"\s*:\s*([\s\S]+)$", first[ce + 1:])
                ptype = tm.group(1) if tm else None
            elif first:
                tm = re.match(r"\w+\s*:\s*([\s\S]+)$", first)
                ptype = tm.group(1) if tm else None
            if inner is not None:
                for d in top_split(inner):
                    if d.startswith("..."):
                        continue
                    dd = re.match(r"([\w$]+)\s*(?::\s*[\w$]+)?\s*(?:=\s*([\s\S]+))?$", d)
                    if dd:
                        destr[dd.group(1)] = (dd.group(2) or "").strip()
            fc = re.search(r"<\s*([A-Z]\w*)\s*>", m.group(4) or "")
            ptype = (ptype or (fc.group(1) if fc else "")).strip()
            if ptype.startswith("{"):
                typed = block_members(ptype[1:close_of(ptype, 1, "{", "}")])
            else:
                for tn in re.findall(r"[A-Z]\w*", ptype.split("<")[0]):
                    typed.update(type_members(text, tn))
            names = list(dict.fromkeys(list(typed) + list(destr)))
            plist, variants = [], []
            for n in names:
                t, opt = typed.get(n, ("", True))
                default = destr.get(n, "")
                plist.append({"name": n, "type": t, "default": default[:40] or ("" if (t and not opt) else "–")})
                cases = literal_union(t, text)
                if cases:
                    variants.append({"enum": n, "cases": cases})
            desc, _ = jsdoc(text, m.start() + len(m.group(0)) - len(m.group(0).lstrip()))
            tokens = sorted({"root." + n for n in re.findall(r"var\(\s*(--[\w-]+)", body) if n in ctx.tokens})
            # A page is a route's main component, not every helper defined in its file.
            main = "default" in (m.group(1) or "") or name.lower() == os.path.splitext(os.path.basename(rel))[0].lower().replace("-", "")
            page = name in screens or (name not in family_of and (name.endswith(PAGE_SUFFIX) or name == "App" or
                                                                  (bool(PAGE_PATH.search(rel)) and main)))
            found.append({"name": name, "file": rel, "line": line_of(text, m.start()), "kind": "component",
                          "private": not m.group(1), "doc": desc, "params": plist, "variants": variants, "tokens": tokens,
                          "screen": page, "family": family_of.get(name), "span": (rel, m.start(), end)})
    # One name defined twice (a page's local Card and a shared Card): keep the exported one.
    by = {}
    for c in found:
        if c["name"] not in by or (by[c["name"]]["private"] and not c["private"]):
            by[c["name"]] = c
    found = list(by.values())
    for c in found:
        uses, where = 0, set()
        pat = re.compile(r"<" + re.escape(c["name"]) + r"(?![\w.])([^>]*)")
        for rel, text in sources.items():
            if not rel.endswith(JSX_EXT + (".mdx", ".astro")):
                continue
            for um in pat.finditer(text):
                if c["span"][0] == rel and c["span"][1] <= um.start() < c["span"][2]:
                    continue
                encl = [x for x in found if x["span"][0] == rel and x["span"][1] <= um.start() < x["span"][2]]
                uses += 1
                where.add(encl[0]["name"] if encl else os.path.basename(rel))
                for v in c["variants"]:  # <Button variant="ghost">
                    am = re.search(r"\b" + re.escape(v["enum"]) + r"=['\"{]+([\w-]+)", um.group(1))
                    if am and am.group(1) not in v["cases"]:
                        v["cases"].append(am.group(1))
        c["uses"], c["used_in"] = uses, sorted(where)
        own = sources[c["span"][0]][c["span"][1]:c["span"][2]]
        c["built_from"] = sorted(x["name"] for x in found if x is not c and re.search(r"<" + re.escape(x["name"]) + r"(?![\w.])", own))
    for c in found:
        c.pop("span")
    return found


def scan_components(sources, ctx, system, hidden_views=()):
    """Every component the web code defines: custom elements, then React components."""
    els = scan_elements(sources, ctx, system, hidden_views)
    taken = {c["name"] for c in els}
    return els + [c for c in scan_react(sources, ctx, system, hidden_views) if c["name"] not in taken]


# ---------------------------------------------------------------- extract

def read_all(root, exclude):
    out = {}
    for p in web_files(root, exclude):
        with open(p, encoding="utf-8", errors="replace") as fh:
            out[os.path.relpath(p, root)] = fh.read()
    return out


def collect(sources):
    """Pass 1: tokens, the root font size and the site's default family."""
    ctx, default_family = Ctx(), None
    for rel, text in sources.items():
        for css, off, kind, _ in style_chunks(rel, text):
            css = strip_css_comments(css)
            for stack, decls in walk_css(css, kind):
                sel = stack[-1] if stack else ""
                in_root = sel in ("", ":root", "html", "html, body", ":root, html") or "@media" not in " ".join(stack)
                # :root, html and top-level definitions are the token; one under a class (.brand-acme,
                # [data-theme=dark]) overrides it there. Whichever file is read first doesn't decide.
                rooted = not [p for p in stack if not p.startswith("@")] or bool(
                    re.fullmatch(r"(?::root|html|:host)(?:\s*,\s*(?::root|html|body|:host))*", sel))
                for prop, val, pos in decls:
                    if prop.startswith("--") or prop.startswith("$"):
                        meta = (rel, off + line_of(css, pos), sel or "top level")
                        v = val.replace("!default", "").strip()
                        if prop not in ctx.tokens:
                            ctx.tokens[prop], ctx.token_meta[prop] = v, meta
                            ctx.token_rooted[prop] = rooted
                        elif rooted and not ctx.token_rooted.get(prop):
                            old = ctx.token_meta[prop]
                            ctx.modes[prop].append({"where": old[2], "value": ctx.tokens[prop]})
                            ctx.tokens[prop], ctx.token_meta[prop], ctx.token_rooted[prop] = v, meta, True
                        else:
                            ctx.modes[prop].append({"where": " ".join(stack) or "top level", "value": val})
                if re.fullmatch(r"html|:root", sel):
                    fs = decls_get(decls, "font-size")
                    if fs:
                        m = re.fullmatch(r"(" + NUMS + r")(%|px)", fs.strip())
                        if m:
                            ctx.root_px = float(m.group(1)) * (0.16 if m.group(2) == "%" else 1)
                if re.fullmatch(r"(html|body|:root|html,\s*body|\*)", sel) and not default_family:
                    ff = decls_get(decls, "font-family")
                    if ff:
                        default_family = first_family(ctx.resolve(ff)) if True else None
    return ctx, default_family or "system"


def site_style(sources, ctx, default_family, hints=None, skip=()):
    """How the site itself looks, so the docs page can wear it: page colours, fonts, heading treatment,
    the accent its links and buttons use, and its navigation. Keys are left out when the code doesn't say."""
    from ds_core import hex_to_lab
    import math
    seen = defaultdict(list)  # role -> [(prop, value)]
    roles = [("base", r"(?:^|,)\s*(?:html|body|:root|#root|#app|\.app|main)\s*(?:,|$)"),
             ("heading", r"(?:^|[\s,>])(?:h1|h2|h3|\.(?:title|heading|headline|display)[\w-]*)\b"),
             ("action", r"(?:^|[\s,>])(?:a|button|\.btn[\w-]*|\.button[\w-]*|\.cta[\w-]*|\.link[\w-]*)(?![\w-])"),
             ("nav_active", r"(?:nav|navbar|navigation|menu|sidebar|tab)[\w-]*[^,]*(?:\.active|\.is-active|\.current|\[aria-current|\.selected)"),
             ("nav_link", r"(?:nav|navbar|navigation|menu|sidebar)[\w-]*\s+a\b|\.nav-(?:link|item|pill)[\w-]*"),
             ("nav", r"(?:^|[\s,])(?:nav|header|\.(?:nav|navbar|navigation|site-header|header|sidebar)[\w-]*)\s*$")]
    for rel, text in sources.items():
        for css, off, kind, _ in style_chunks(rel, text):
            for stack, decls in walk_css(strip_css_comments(css), kind):
                if any(p.startswith("@") and not p.startswith("@media screen") for p in stack[:-1]) or not stack:
                    continue
                sel = stack[-1]
                if re.search(r":(?:hover|focus|disabled|before|after)", sel) or (skip and selector_out(sel, skip)):
                    continue  # states, and rules deliberately outside the system (a case study's client brand)
                for role, pat in roles:
                    if re.search(pat, sel):
                        seen[role] += [(p, re.sub(r"\s*!important$", "", ctx.resolve(v))) for p, v, _ in decls]
                        break

    def first(role, *props):
        return next((v for p, v in seen[role] if p in props), None)

    def colour(v):
        if not v:
            return None
        m = COLOR_RE.search(v)
        c = parse_color(m.group(0)) if m else None
        return c[0] if c and c[1] is None else None  # translucent fills depend on what's behind them

    out = {}
    hints = hints or {}
    bg = colour(first("base", "background-color", "background")) or hints.get("bg")
    fg = colour(first("base", "color")) or hints.get("fg")
    bg = bg or "#FFFFFF"  # no background set: the browser's own white is what people see
    out["bg"] = bg
    out["fg"] = fg if fg and delta_e(fg, bg) > 30 else ("#FFFFFF" if hex_to_lab(bg)[0] < 55 else "#111111")
    fam = first("base", "font-family")
    out["body_font"] = first_family(fam) if fam and first_family(fam) else hints.get("body_font") or default_family
    hf = first("heading", "font-family")
    out["heading_font"] = first_family(hf) if hf and first_family(hf) else out["body_font"]
    hw = (first("heading", "font-weight") or "").strip()
    w = weight_name(hw)
    # A variable font's own weight (880) is kept as written: rounding it to a named weight changes the face.
    out["heading_weight"] = int(hw) if re.fullmatch(r"[1-9]\d{2}", hw) else (WEIGHTS.get(w, 600) if w else 600)
    fv = first("heading", "font-variation-settings")
    if fv and fv.strip() != "normal" and re.fullmatch(r"(?:\s*['\"]\w{4}['\"]\s+" + NUMS + r"\s*,?)+", fv):
        out["heading_variation"] = fv.strip()
    out["heading_transform"] = first("heading", "text-transform") if first("heading", "text-transform") in ("uppercase", "lowercase", "capitalize") else "none"
    ls = first("heading", "letter-spacing")
    out["heading_tracking"] = ls if ls and re.fullmatch(NUMS + r"(em|px|rem)?", ls) else "normal"
    ital = first("heading", "font-style")
    out["italic"] = ital == "italic"
    if bg:
        # Accent: the colour its links and buttons wear most, readable on the page.
        from ds_core import hex_to_lab as lab
        chroma = lambda h: math.hypot(*lab(h)[1:])
        cand = Counter(c for p, v in seen["action"] if p in ("color", "background", "background-color", "border-color") for c in [colour(v)] if c)
        def ok(h):
            from ds_create import contrast as cr
            return cr(h, bg) >= 3 and h not in (bg,)
        pool = [h for h, _ in cand.most_common() if ok(h) and chroma(h) > 12]
        pool = pool or [h for h in hints.get("actions", []) if ok(h) and chroma(h) > 12]
        if not pool:
            lit = Counter()
            for rel, text in sources.items():
                for m in COLOR_RE.finditer(text):
                    c = parse_color(m.group(0))
                    if c and c[1] is None and chroma(c[0]) > 12:
                        lit[c[0]] += 1
            # A site built on tokens: the colour token it uses most (var(--p) ×36) before raw codes,
            # which a case study or an illustration can outnumber.
            refs = Counter(m.group(1) for t in sources.values() for m in re.finditer(r"var\(\s*(--[\w-]+)", t))
            for name, _ in refs.most_common():
                h = colour(ctx.resolve(ctx.tokens.get(name, "")))
                if h and ok(h) and chroma(h) > 12:
                    pool = [h]
                    break
        if not pool:
            pool = [h for h, n in lit.most_common() if ok(h) and n >= 3]
        out["accent"] = pool[0] if pool else out["fg"]
        nb = colour(first("nav", "background-color", "background"))
        out["nav_bg"] = nb or bg
        out["nav_fg"] = colour(first("nav_link", "color")) or colour(first("nav", "color")) or out["fg"]
        ab, af = first("nav_active", "background-color", "background"), first("nav_active", "color")
        out["nav_on_bg"] = colour(ab) if ab and "transparent" not in ab else (None if ab else out["accent"])
        out["nav_on_fg"] = colour(af) or (bg if out["nav_on_bg"] else out["nav_fg"])
        op = first("nav_active", "opacity")
        out["nav_on_opacity"] = op if op and re.fullmatch(NUMS, op) else "1"
        rad = first("action", "border-radius")
        lm = LEN.search(rad or "")
        out["radius"] = f"{ctx.px(lm.group(1), lm.group(2)) or 999:g}px" if lm and lm.group(2) in (None, "", "px", "rem") else "999px"
    return out


def token_kind(name, value, ctx):
    v = ctx.resolve(value).strip()
    if re.fullmatch(r"(\d+(?:\.\d+)?)(?:deg)?\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)%", v):
        v = f"hsl({v})"  # bare HSL channels, for hsl(var(--primary)): the shadcn/ui and Tailwind pattern
    if parse_color(v) or v.lower() in CSS_NAMED:
        return "color", parse_color(v)[0] if parse_color(v) else v
    if re.fullmatch(r"(" + NUMS + r")(px|rem|ms|s)?", v):
        m = re.fullmatch(r"(" + NUMS + r")(px|rem|ms|s)?", v)
        px = ctx.px(m.group(1), m.group(2)) if m.group(2) in (None, "", "px", "rem") else None
        return "number", fmt(px) if px is not None else v
    if "font" in name or re.search(r"['\"]|sans-serif|serif|monospace|system-ui", v):
        if not re.search(r"\d(px|rem)", v) or "family" in name:
            return "font", v[:80]
    if "shadow" in name or (COLOR_RE.search(v) and re.search(r"\d(px|rem)", v)):
        return "shadow", v[:80]
    return None, v[:80]


def cmd_extract(args):
    root = os.path.abspath(args.repo)
    sp = args.system or os.path.join(root, "design-system.json")
    system = None
    if os.path.exists(sp):
        with open(sp) as fh:
            system = json.load(fh)
        args.exclude = list(args.exclude) + [h for h in system.get("hidden", []) if not h.startswith("view:")]
    sources = read_all(root, args.exclude)
    ctx, default_family = collect(sources)
    twv = tw.detect(root, sources)
    theme = tw.Theme(twv, root, ctx, parse_color) if twv else None
    hints = {}
    if theme:
        sans = theme.ns["fontFamily"].get("sans", "").split(",")[0].strip().strip("'\"")
        if default_family == "system" and sans and not sans.startswith(("ui-", "system-ui")):
            default_family = sans  # preflight sets the page in the theme's sans
        hints = dict(tw.page_hints(sources, theme), actions=tw.action_colours(sources, theme))
    site = site_style(sources, ctx, default_family, hints,
                      [h[9:] for h in (system or {}).get("exceptions", []) + (system or {}).get("hidden", []) if h.startswith("selector:")])
    ctx.page_bg = site["bg"]
    # A stylesheet that gives its page its own background (body.blog-page-active, .blog-page) is
    # read against that background, not the site's.
    ctx.file_bg = {}
    ctx.area_bg = {}  # "blog" -> its page background
    for rel, text in sources.items():
        for css, off, kind, _ in style_chunks(rel, text):
            for stack, decls in walk_css(strip_css_comments(css), kind):
                sel = stack[-1] if stack else ""
                if any(re.match(r"@media\s+print\b", x) for x in stack):
                    continue
                if rel in ctx.file_bg or not re.search(r"(?:^|,)\s*(?:body|html)[.\[#][\w-]+|(?:^|,)\s*\.[\w-]*(?:page|layout|screen)(?:-[\w-]+)?\s*(?:,|$)", sel):
                    continue
                v = decls_get(decls, "background-color") or decls_get(decls, "background")
                c = parse_color(COLOR_RE.search(ctx.resolve(v)).group(0)) if v and COLOR_RE.search(ctx.resolve(v)) else None
                if c and c[1] is None and not re.search(r"gradient|url\(", v):
                    ctx.file_bg[rel] = c[0]
                    # An area with its own background (.blog-page, body.docs-page-active): its components and
                    # selectors named after it (BlogCard.css, .nav-pills-blog) sit on it too.
                    am = re.search(r"(?:^|[\s,.])(?:body|html)?\.?([a-z]+)-(?:page|layout|screen)", sel)
                    if am and am.group(1) not in ctx.area_bg and am.group(1) not in ("main", "app", "site", "full", "default", "base"):
                        ctx.area_bg[am.group(1)] = c[0]
    # Custom elements: which tag each shadow root's styles belong to, so :host reads as that tag.
    spans = {rel: [(t, c, line_of(text, a), line_of(text, b)) for t, c, a, b in element_spans(rel, text)] for rel, text in sources.items()}
    by_sheet = {}  # Stencil: @Component({ tag, styleUrl }) styles live in their own file
    for rel, text in sources.items():
        for m in DECORATED_RE.finditer(text):
            if m.group(2):
                for u in re.findall(r"['\"`]([^'\"`]+\.(?:css|scss|less|pcss))['\"`]", m.group(0)):
                    by_sheet[os.path.normpath(os.path.join(os.path.dirname(rel), u))] = m.group(2)
    inv = defaultdict(list)
    for rel, text in sources.items():
        for css, off, kind, _ in style_chunks(rel, text):
            css = strip_css_comments(css)
            lines_of = lambda pos, css=css, off=off: off + line_of(css, pos)
            host = host_of(spans[rel], off + 1, rel, by_sheet)
            for stack, decls in walk_css(css, kind):
                scan_block(rel, lines_of, stack, decls, ctx, inv, default_family, host)
            if kind == "sheet":
                breakpoints(rel, lines_of, css, inv, ctx)
    twscan = tw.scan(sources, theme, ctx, inv, default_family, {"contrast": ds_create.contrast, "blend": blend}) if theme else None

    # Selector exceptions: rules that are deliberately outside the system inside a shared stylesheet
    # (case studies wearing a client's brand, recreated product screens). Left out, and counted.
    sel_out = [h[9:] for h in (system or {}).get("exceptions", []) + (system or {}).get("hidden", []) if h.startswith("selector:")]
    left_out = Counter()
    if sel_out:
        for k in ("colors", "fonts", "spacing", "radii", "shadows", "opacity", "motion", "contrast", "states"):
            keep = []
            for r in inv[k]:
                hit = next((p for p in sel_out if selector_out(r.get("view"), [p])), None)
                if hit:
                    left_out[hit] += 1
                else:
                    keep.append(r)
            inv[k] = keep

    # One breakpoint written as max-width 767 and min-width 768 (or 769) is one breakpoint.
    # A max-width ends where the min-width just above it begins, so it belongs to that one.
    bcnt = Counter(r["value"] for r in inv["breakpoints"])
    mins = {r["value"] for r in inv["breakpoints"] if r["edge"] == "min"}
    for r in inv["breakpoints"]:
        above = [w for w in mins if r["edge"] == "max" and 0 < w - r["value"] <= 2]
        near = above or [w for w in bcnt if w != r["value"] and abs(w - r["value"]) <= 2 and bcnt[w] > bcnt[r["value"]]]
        if near:
            r["written"], r["value"] = r["value"], max(near, key=lambda w: bcnt[w])

    # Tokens and how often they're used.
    usage, used_in = Counter(), defaultdict(set)
    refs = Counter()
    for rel, text in sources.items():
        for m in re.finditer(r"var\(\s*(--[\w-]+)", text):
            refs[m.group(1)] += 1
            if m.group(1) in ctx.tokens:
                usage["root." + m.group(1)] += 1
                used_in["root." + m.group(1)].add(rel)
        if rel.endswith((".scss", ".vue", ".svelte")):
            for m in re.finditer(r"\$([\w-]+)(?!\s*:)", text):
                if "$" + m.group(1) in ctx.tokens:
                    usage["scss.$" + m.group(1)] += 1
                    used_in["scss.$" + m.group(1)].add(rel)
    if twscan:
        usage.update(twscan.usage)
        for k, v in twscan.used_in.items():
            used_in[k] |= v
        # The project's own theme keys (tailwind.config) and the default-palette colours it uses are its tokens.
        kinds = {"colors": "color", "spacing": "number", "fontSize": "number", "borderRadius": "number", "screens": "number",
                 "fontFamily": "font", "boxShadow": "shadow"}
        for (ns, key), t in theme.tokens.items():
            if not t["token"].startswith("tw.") or ns not in kinds:
                continue
            c = theme.color(t["raw"]) if ns == "colors" else None
            px = theme.length(t["raw"]) if kinds[ns] == "number" else None
            resolved = c[0] if c else fmt(px) if px is not None else str(t["raw"])[:80]
            if ns == "colors" and not c:
                continue
            inv["token_defs"].append({"file": t["file"], "line": t["line"], "value": t["token"], "code": f"{key}: {t['raw']}"[:160],
                                      "kind": kinds[ns], "doc": "", "resolved": resolved, "selector": t["selector"], "modes": []})
        for key, hx in sorted(twscan.palette_used.items()):
            inv["token_defs"].append({"file": "tailwindcss", "line": 0, "value": "tw.color-" + key, "code": f"{key}: {hx}",
                                      "kind": "color", "doc": "Tailwind default palette", "resolved": hx,
                                      "selector": "default theme", "modes": []})
    for name, raw in ctx.tokens.items():
        kind, resolved = token_kind(name, raw, ctx)
        if not kind:
            continue
        rel, ln, sel = ctx.token_meta[name]
        inv["token_defs"].append({"file": rel, "line": ln, "value": ("scss." if name.startswith("$") else "root.") + name,
                                  "code": f"{name}: {raw}"[:160], "kind": kind, "doc": "", "resolved": resolved,
                                  "selector": sel, "modes": ctx.modes.get(name, [])})
    hidden_views = {h[5:] for h in (system or {}).get("hidden", []) if h.startswith("view:")}
    elements = scan_components(sources, ctx, system, hidden_views)
    hooks = {h["name"] for c in elements for h in c.get("css_props", [])}  # a component's theming API, not missing
    runtime = {m.group(1) for t in sources.values() for m in re.finditer(r"setProperty\(\s*['\"`](--[\w-]+)", t)}
    runtime |= {m.group(1) for t in sources.values() for m in re.finditer(r"['\"](--[\w-]+)['\"]\s*:", t)}  # style={{'--x': 1}}
    # CSS a script writes as text (`--ds-primary: ${c}` in a generator, a theme switcher) defines them at runtime.
    runtime |= {m.group(1) for r, t in sources.items() if r.endswith(SCRIPT_EXT) for m in re.finditer(r"(--[\w-]+)\s*:", t)}
    runtime |= {m.group(1) for r, t in sources.items() if r.endswith(SCRIPT_EXT) for m in re.finditer(r"['\"`](--[\w-]+)['\"`](?:\s+as\s+\w+)?\s*\]", t)}  # v['--x'] = …, {['--h' as string]: 40}
    # Names built at runtime from a prefix (v[`--ds-${role}`], k.replace('--', '--site-')): anything under it is set by code.
    prefixes = {m.group(1) for r, t in sources.items() if r.endswith(SCRIPT_EXT)
                for m in re.finditer(r"['\"`](--[\w-]*-)(?:\$\{|['\"`])", t) if len(m.group(1)) > 3}
    undefined = sorted(n for n in refs if n not in ctx.tokens and n not in runtime and n not in hooks and n != "--js"
                       and not n.endswith("-") and not any(n.startswith(p) for p in prefixes))

    os.makedirs(args.out, exist_ok=True)
    data = {k: v for k, v in inv.items()}
    data["components"] = elements
    data["token_usage"] = {k: {"uses": usage[k], "files": len(used_in[k])} for k in sorted(usage)}
    data["files_scanned"] = len(sources)
    data["root_px"] = ctx.root_px
    data["undefined_vars"] = undefined
    data["site_style"] = site
    data["left_out"] = dict(left_out)
    if theme:
        data["tailwind"] = {"version": theme.version, "config": theme.config, "palette": theme.palette}
    st = state_summary(inv["states"], site["bg"], ctx.file_bg)
    data["state_summary"] = {"removed": st["removed"], "global_kill": st["global_kill"], "weak": st["weak"],
                             "rings": st["rings"].most_common(), "hover_only": st["hover_only"],
                             "disabled": st["disabled"].most_common(), "hover_colors": st["hover_colors"].most_common(),
                             "focus_rules": st["focus_rules"]}
    with open(os.path.join(args.out, "inventory.json"), "w") as fh:
        json.dump(data, fh, indent=1)

    kinds = Counter(os.path.splitext(r)[1] for r in sources)
    md = ["# Design system inventory", "",
          f"`{os.path.basename(root)}` · {len(sources)} files scanned ({', '.join(f'{n} {k}' for k, n in kinds.most_common())}). "
          f"rem counted at {fmt(ctx.root_px)}px.", ""]
    if theme:
        md += [f"Tailwind {theme.version}: theme from {('`' + theme.config + '`') if theme.config else '@theme' if theme.version == 4 else 'the defaults'}; "
               f"colours from the {theme.palette}. Utility classes count as uses: `p-4` is 16px of padding, `bg-brand` a use of the brand colour, "
               "`md:` a breakpoint. Arbitrary values (`p-[13px]`, `bg-[#3d5afe]`) are the literals.", ""]
    md += ["## Tokens the code already defines", ""]
    defs = inv["token_defs"]
    if defs:
        md += ["| Token | Kind | Value | Uses | Files | Also set in |", "|---|---|---|---|---|---|"]
        for d in defs:
            md.append(f"| `{d['value'].split('.', 1)[1]}` | {d['kind']} | {d['resolved']} | {usage.get(d['value'], 0)} | "
                      f"{len(used_in.get(d['value'], ()))} | {' '.join(', '.join(x['where'] for x in d['modes']).split())[:60]} |")
        unused = [d["value"].split(".", 1)[1] for d in defs if usage.get(d["value"], 0) == 0]
        if unused:
            md += ["", "**Defined but unused:** " + ", ".join(f"`{u}`" for u in unused)]
    else:
        md.append("None found.")
    if undefined:
        md += ["", "**Used but never defined** (they fall back or break): " + ", ".join(f"`{u}`" for u in undefined)]
    md.append("")

    if left_out:
        md += ["**Left out as deliberate** (selector exceptions in design-system.json): " +
               ", ".join(f"`{p}` ({n} values)" for p, n in left_out.most_common()), ""]
    react = [c for c in elements if not c.get("tag")]
    elements = [c for c in elements if c.get("tag")]
    if react:
        comps, pages = [c for c in react if not c["screen"]], [c for c in react if c["screen"]]
        md += ["## Components", "",
               f"{len(comps)} components and {len(pages)} pages. Variants are props typed as a set of strings, "
               "plus values written where the component is used.", "",
               "| Component | Props | Variants | Tokens | Built from | Uses |", "|---|---|---|---|---|---|"]
        for c in sorted(comps, key=lambda c: (-c["uses"], c["name"])):
            md.append(f"| {c['name']} `{c['file']}:{c['line']}`{' (not exported)' if c['private'] else ''} | "
                      f"{', '.join(p['name'] for p in c['params']) or '–'} | "
                      f"{'; '.join(v['enum'] + ': ' + ', '.join(v['cases']) for v in c['variants']) or '–'} | "
                      f"{', '.join('`' + t.split('.', 1)[1] + '`' for t in c['tokens']) or '–'} | {', '.join(c['built_from']) or '–'} | {c['uses']} |")
        if pages:
            md += ["", "**Pages:** " + ", ".join(f"{c['name']} (`{c['file']}`)" for c in pages)]
        md.append("")
    if elements:
        md += ["## Custom elements", "",
               f"{len(elements)} web components. Theming hooks are CSS custom properties a component reads with a fallback "
               "and nothing defines: they're its styling API, set from outside.", "",
               "| Element | Class | Attributes and properties | Variants | Slots | Parts | Theming hooks | Tokens | Uses |",
               "|---|---|---|---|---|---|---|---|---|"]
        for c in elements:
            md.append(f"| `<{c['tag']}>` `{c['file']}:{c['line']}` | {c['name']} | {', '.join(p['name'] for p in c['params']) or '–'} | "
                      f"{'; '.join(v['enum'] + ': ' + ', '.join(v['cases']) for v in c['variants']) or '–'} | "
                      f"{', '.join(x['name'] for x in c['slots']) or '–'} | {', '.join(x['name'] for x in c['parts']) or '–'} | "
                      f"{', '.join('`' + h['name'] + '`' for h in c['css_props']) or '–'} | "
                      f"{', '.join('`' + t.split('.', 1)[1] + '`' for t in c['tokens']) or '–'} | {c['uses']} |")
        unused_c = [c["tag"] for c in elements if not c["uses"]]
        if unused_c:
            md += ["", "**Defined but never used:** " + ", ".join(f"`<{t}>`" for t in unused_c)]
        md.append("")

    lit = [r for r in inv["colors"] if r["kind"] == "literal"]
    token_hex = {d["resolved"]: d["value"] for d in defs if d["kind"] == "color" and str(d["resolved"]).startswith("#")}
    md += histogram_md(lit, "Colour literals outside token definitions",
                       key=lambda r: r["value"] + (f" @{fmt(r['opacity'])}" if r.get("opacity") is not None else ""),
                       note="Colours written into the CSS rather than through a custom property. An @ value is the alpha.")
    base = Counter(r["value"] for r in lit)
    if base:
        md += [f"**{len(base)} distinct colours** once alpha is set aside: " +
               ", ".join(f"{h} ×{c}" for h, c in base.most_common(20)), ""]
    if lit and token_hex:
        dup = sorted({f"{r['value']} ≈ `{token_hex[min(token_hex, key=lambda h: delta_e(h, r['value']))].split('.', 1)[1]}`"
                      for r in lit if delta_e(min(token_hex, key=lambda h: delta_e(h, r['value'])), r["value"]) < 6})
        if dup:
            md += ["**Literals that are (nearly) an existing token:** " + "; ".join(dup), ""]
    distinct = sorted(set(list(token_hex) + list(base)))
    pairs = [(a, b, delta_e(a, b)) for i, a in enumerate(distinct) for b in distinct[i + 1:] if delta_e(a, b) < 8]
    if pairs:
        md += ["**Near-duplicate colours** (ΔE < 8, hard to tell apart):", ""] + \
              [f"- {a} / {b} (ΔE {d:.1f})" for a, b, d in sorted(pairs, key=lambda p: p[2])[:30]] + [""]
    md += histogram_md([r for r in inv["colors"] if r["kind"] == "system"], "Named colours")

    fonts = inv["fonts"]
    lit_f = [r for r in fonts if isinstance(r["size"], float)]
    md += histogram_md(lit_f, "Type sizes in px (rem converted)", key=lambda r: r["size"], tol=1)
    md += histogram_md(lit_f, "Type: family × size × weight",
                       key=lambda r: f"{r['family']} {fmt(r['size'])}" + (f" {r['weight']}" if r["weight"] else ""))
    fixed = [r for r in fonts if r.get("scales") is False]
    md += [f"**Text size setting:** {len(fonts) - len(fixed)} font sizes use rem, em or fluid units and follow the reader's "
           f"browser text-size setting; {len(fixed)} are in px and don't.", ""]
    compf = [r for r in fonts if r["value"] == "computed"]
    if compf:
        md += ["**Relative or fluid sizes** (em, %, clamp(), calc(): not on a fixed scale): " +
               ", ".join(f"`{r['file']}:{r['line']}` ({r.get('expr', '')})" for r in compf[:30]) + (" …" if len(compf) > 30 else ""), ""]
    md += histogram_md(inv["font_families"] + [dict(r, value=r["family"]) for r in fonts], "Font families")
    md += histogram_md(inv["spacing"], "Spacing in px (padding, margin, gap)", tol=2)
    md += histogram_md(inv["radii"], "Corner radii in px", tol=2)
    md += histogram_md(inv["shadows"], "Shadows")
    md += histogram_md(inv["opacity"], "Opacity values", tol=0.03)
    md += histogram_md(inv["motion"], "Motion")
    md += histogram_md(inv["breakpoints"], "Breakpoints in px (@media widths)", tol=16,
                       note="Widths 1–2px apart (max-width: 767px beside min-width: 768px) are counted as one.")
    cfail = [c for c in inv["contrast"] if not c["pass"]]
    md += ["## Contrast (WCAG 2.2 AA)", "",
           f"{len(inv['contrast'])} text colours checked against what they sit on: {len(inv['contrast']) - len(cfail)} pass, {len(cfail)} fail. "
           "\"same rule\" pairs set both colours together; \"page\" pairs set only the text colour and are checked against the page background, "
           "so confirm where they actually sit. Text over gradients and images isn't checked.", ""]
    if cfail:
        md += ["| Where | Text | On | Ratio | Needs | Pair |", "|---|---|---|---|---|---|"]
        md += [f"| `{c['file']}:{c['line']}` {c['view']} | {c['fg']} | {c['bg']} | {c['value']}:1 | {c['need']}:1 | {c['tier']} |"
               for c in sorted(cfail, key=lambda c: (c["tier"] != "same rule", c["value"]))]
        md.append("")
    ss = data["state_summary"]
    md += ["## Interaction states", "",
           f"{ss['focus_rules']} focus styles, {sum(c for _, c in ss['hover_colors'])} hover colours, {sum(c for _, c in ss['disabled'])} disabled styles.", ""]
    if ss["global_kill"]:
        md += ["**Focus outline removed for everything:** " + ", ".join(f"`{r['file']}:{r['line']}` ({r['view']})" for r in ss["global_kill"])
               + ". Keyboard users lose track of where they are unless every control brings its own focus style (WCAG 2.4.7).", ""]
    if ss["removed"]:
        md += [f"**Focus removed with nothing in its place** ({len(ss['removed'])}, WCAG 2.4.7):", ""] + \
              [f"- `{r['file']}:{r['line']}` {r['view']}" for r in ss["removed"]] + [""]
    if ss["weak"]:
        md += ["**Focus rings that don't stand out** (under 3:1 against the page, WCAG 1.4.11): " +
               ", ".join(f"`{r['file']}:{r['line']}` {r['ratio']}:1" for r in ss["weak"]), ""]
    if ss["rings"]:
        md += [f"**{len(ss['rings'])} different focus styles** (one is usual):", ""] + [f"- {k} ×{c}" for k, c in ss["rings"]] + [""]
    if ss["hover_only"]:
        md += [f"**Hover with no focus style** ({len(ss['hover_only'])}): they rely on the browser's default ring, so keyboard users get a different cue from mouse users: "
               + ", ".join(f"`{b}`" for b in ss["hover_only"][:30]) + (" …" if len(ss["hover_only"]) > 30 else ""), ""]
    if ss["disabled"]:
        md += ["**Disabled styles:** " + ", ".join(f"{k} ×{c}" for k, c in ss["disabled"]), ""]
    with open(os.path.join(args.out, "inventory.md"), "w") as fh:
        fh.write("\n".join(md))

    brand = None
    if args.brand:
        with open(args.brand) as fh:
            brand = json.load(fh)
    render_html(data, root, args.out, usage, used_in, brand, system, platform="web", site=site if site.get("bg") else None)
    print(json.dumps({"out": args.out, "files": len(sources), "counts": {k: len(v) for k, v in inv.items()}}))


# ---------------------------------------------------------------- audit

def cmd_audit(args):
    root = os.path.abspath(args.repo)
    with open(args.tokens) as fh:
        ds = json.load(fh)
    colors = {h.upper(): n for n, h in ds.get("colors", {}).items()}
    sizes = [float(x) for x in ds.get("type", {}).get("sizes", [])]
    spacing = [float(x) for x in ds.get("spacing", [])]
    radii = [float(x) for x in ds.get("radii", [])]
    bps = [float(x) for x in ds.get("breakpoints", [])]
    exceptions = ds.get("exceptions", [])
    globs = ["*" + x for x in STYLE_EXT + MARKUP_EXT + SCRIPT_EXT]
    diff = subprocess.run(["git", "-C", root, "diff", "-U0", args.base, "--"] + globs, capture_output=True, text=True, check=True).stdout
    untracked = subprocess.run(["git", "-C", root, "ls-files", "--others", "--exclude-standard", "--"] + globs,
                               capture_output=True, text=True).stdout.split()
    added, cur, ln = [], None, 0
    for row in diff.split("\n"):
        if row.startswith("+++ "):
            cur = row[6:] if row.startswith("+++ b/") else None
        elif row.startswith("@@"):
            ln = int(re.search(r"\+(\d+)", row).group(1))
        elif row.startswith("+") and cur:
            added.append((cur, ln, row[1:]))
            ln += 1
    for f in untracked:
        with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
            added += [(f, i + 1, t) for i, t in enumerate(fh.read().split("\n"))]

    sources = read_all(root, [])
    ctx, _ = collect(sources)
    twv = tw.detect(root, sources)
    theme = tw.Theme(twv, root, ctx, parse_color) if twv else None
    tw_added = defaultdict(set)  # file -> added lines, checked for Tailwind classes after the loop
    sel_out = [h[9:] for h in ds.get("exceptions", []) + ds.get("hidden", []) if h.startswith("selector:")]
    out_lines = defaultdict(set)  # file -> lines inside rules that a selector exception covers
    if sel_out:
        for rel, text in sources.items():
            for css, off, kind, _ in style_chunks(rel, text):
                css = strip_css_comments(css)
                for stack, decls in walk_css(css, kind):
                    sel = next((p for p in reversed(stack) if p and not p.startswith("@")), "")
                    if selector_out(sel, sel_out):
                        out_lines[rel] |= {off + line_of(css, pos) for _, _, pos in decls}
    css_lines = {}  # script file -> lines that are CSS (css``, styled``, <style> and style="" in templates)
    for rel, text in sources.items():
        if rel.endswith(SCRIPT_EXT):
            css_lines[rel] = {off + 1 + i for css, off, kind, _ in style_chunks(rel, text) if kind == "sheet" for i in range(css.count("\n") + 1)}
            css_lines[rel] |= {line_of(text, m.start()) for m in re.finditer(r"\sstyle=\"", text)}
    name = lambda n: f"var({n})" if n.startswith("--") else n
    findings = []
    for f, ln, t in added:
        skip = [h for h in ds.get("hidden", []) if not h.startswith("view:")]
        if any(fnmatch.fnmatch(f, g) for g in skip + exceptions) or any(fnmatch.fnmatch(os.path.basename(f), g) for g in SKIP_FILES):
            continue
        if any(part in SKIP_DIRS for part in f.split("/")):
            continue
        if ln in out_lines.get(f, ()):
            continue  # a rule a selector exception covers (.brand-* case studies)
        if theme and f in sources:
            tw_added[f].add(ln)
        code = strip_css_comments(t)
        dm = re.match(r"\s*(--[\w-]+|\$[\w-]+)\s*:", code)
        if dm:
            continue  # a token definition, not a use
        js = f.endswith(SCRIPT_EXT) and ln not in css_lines.get(f, ())
        for cm in COLOR_RE.finditer(code):
            if theme and code[cm.start() - 1:cm.start()] in ("[", ":") and re.search(r"[\w-]-\[(?:color:)?$", code[:cm.start()]):
                continue  # bg-[#3d5afe]: the Tailwind check below names the class to use
            if cm.group(0).lower() in CSS_NAMED or (js and not re.search(r"['\"`]\s*$", code[:cm.start()]) and not cm.group(0).startswith(("rgb", "hsl"))):
                continue
            c = parse_color(cm.group(0))
            if not c:
                continue
            tok = colors.get(c[0])
            near = min(colors, key=lambda h: delta_e(h, c[0]), default=None)
            hint = f"use `{name(tok)}`" if tok else (f"nearest token `{name(colors[near])}` ({near}, ΔE {delta_e(near, c[0]):.1f})" if near else "no colour tokens defined")
            findings.append((f, ln, "colour", f"literal {cm.group(0)}: {hint}", t.strip()))
        for pm in re.finditer(r"(font-size|fontSize|padding[\w-]*|margin[\w-]*|gap|row-gap|column-gap|border[\w-]*radius|borderRadius|@media[^{]*)\s*:?\s*([^;{}]*)", code):
            prop, val = pm.group(1).lower(), ctx.resolve(pm.group(2))
            if prop.startswith("@media"):
                for bm in re.finditer(r"(?:min|max)-width\s*:\s*(" + NUMS + r")(px|em|rem)", prop + val):
                    v = float(bm.group(1)) * (16 if bm.group(2) != "px" else 1)
                    if bps and not any(abs(v - b) <= 2 for b in bps):  # 767 beside 768 is the same breakpoint
                        findings.append((f, ln, "breakpoint", f"{fmt(v)}px not in the breakpoints; nearest {nearest(v, bps)}", t.strip()))
                continue
            for lm in LEN.finditer(val):
                if js and not lm.group(2) and prop not in ("fontsize", "borderradius") and not prop.startswith(("padding", "margin")):
                    continue
                v = ctx.px(lm.group(1), lm.group(2) if lm.group(2) or not js else "px")
                if v is None or v <= 0:
                    continue
                if prop in ("font-size", "fontsize"):
                    scale, cat = sizes, "type"
                elif "radius" in prop:
                    scale, cat = radii, "radius"
                    if v >= 999:
                        continue
                else:
                    scale, cat = spacing, "spacing"
                if scale and v not in scale:
                    findings.append((f, ln, cat, f"{fmt(v)}px not in scale; nearest {nearest(v, scale)}", t.strip()))

    for f, lines in tw_added.items():
        src_lines = sources[f].split("\n")
        for ln, cat, msg in tw.audit(f, sources[f], lines, theme, ds, delta_e, nearest, fmt):
            findings.append((f, ln, cat, msg, src_lines[ln - 1].strip() if ln <= len(src_lines) else ""))
    findings.sort(key=lambda x: (x[0], x[1]))
    print(f"# Design system audit\n\nLines added since `{args.base}` (plus untracked files): {len(added)}. Findings: {len(findings)}.\n")
    for f, ln, cat, msg, src in findings:
        print(f"- `{f}:{ln}` **{cat}**: {msg}\n  `{src[:140]}`")
    sys.exit(1 if findings else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("repo")
    e.add_argument("--out", required=True)
    e.add_argument("--exclude", action="append", default=[], help="glob of repo-relative paths to skip")
    e.add_argument("--system", help="agreed design-system.json (default: <repo>/design-system.json if present)")
    e.add_argument("--brand", help="optional JSON: name, wordmark (list of lines), mark, specimen")
    a = sub.add_parser("audit")
    a.add_argument("repo")
    a.add_argument("--tokens", required=True)
    a.add_argument("--base", default="HEAD")
    args = ap.parse_args()
    {"extract": cmd_extract, "audit": cmd_audit}[args.cmd](args)


if __name__ == "__main__":
    main()

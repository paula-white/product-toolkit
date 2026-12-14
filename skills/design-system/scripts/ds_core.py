#!/usr/bin/env python3
"""Shared by the design-system scanners (ds_swift.py, ds_web.py): colour maths,
value histograms and drift, and the docs page. Nothing here reads a
particular language; each scanner turns its code into the same inventory
records and hands them to render_html.

Standard library only.
"""
import fnmatch
import html as H
import glob
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict

SKIP_DIRS = {"build", ".build", "DerivedData", "Pods", "Carthage", ".git", "node_modules"}


NUM = r"-?\d+(?:\.\d+)?"


SYSTEM_COLORS = ("white|black|gray|grey|red|orange|yellow|green|mint|teal|cyan|blue|indigo|"
                 "purple|pink|brown|clear|primary|secondary|accentColor")


def balanced(text, start):
    """Return the text inside the parens opening at text[start] == '('."""
    depth = 0
    for j in range(start, min(len(text), start + 2000)):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:j]
    return None


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def to_hex(r, g, b):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(v * 255))) for v in (r, g, b))


def hex_to_lab(h):
    h = h.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92 for v in rgb]
    x = (lin[0] * 0.4124 + lin[1] * 0.3576 + lin[2] * 0.1805) / 0.95047
    y = lin[0] * 0.2126 + lin[1] * 0.7152 + lin[2] * 0.0722
    z = (lin[0] * 0.0193 + lin[1] * 0.1192 + lin[2] * 0.9505) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e(h1, h2):
    return math.dist(hex_to_lab(h1), hex_to_lab(h2))


def fmt(v):
    return ("%g" % v) if isinstance(v, (int, float)) else str(v)


def probable_drift(cnt, tol):
    """Rare values sitting next to a much more common one: likely meant to be the same."""
    nums = [v for v in cnt if isinstance(v, float)]
    out = []
    for v in sorted(nums):
        if cnt[v] > 2:
            continue
        near = [w for w in nums if w != v and w != 0 and v != 0 and abs(w - v) <= tol and cnt[w] >= max(3, 3 * cnt[v])]
        if near:
            w = max(near, key=lambda x: (cnt[x], -abs(x - v)))
            out.append((v, w))
    return out


def histogram_md(recs, title, key=lambda r: r["value"], tol=None, note=""):
    out = [f"## {title}", ""]
    if note:
        out += [note, ""]
    if not recs:
        return out + ["None found.", ""]
    cnt = Counter(key(r) for r in recs)
    files = defaultdict(set)
    for r in recs:
        files[key(r)].add(r["file"])
    out += [f"{len(recs)} uses, {len(cnt)} distinct values.", "", "| Value | Uses | Files |", "|---|---|---|"]
    order = sorted(cnt, key=lambda k: (-cnt[k], str(k)))
    for k in order:
        out.append(f"| {fmt(k)} | {cnt[k]} | {len(files[k])} |")
    if tol is not None:
        dr = probable_drift(cnt, tol)
        if dr:
            out += ["", "**Probable drift** (a rare value next to a common one): " +
                    "; ".join(f"{fmt(v)} ×{cnt[v]} → {fmt(w)} ×{cnt[w]}" for v, w in dr)]
    ones = [r for r in recs if cnt[key(r)] == 1]
    if ones:
        out += ["", "**Used once:** " + ", ".join(f"{fmt(key(r))} at `{r['file']}:{r['line']}`" for r in ones[:40])
                + (" …" if len(ones) > 40 else "")]
    return out + [""]


def page_html(page, root, out, e):
    """A page the project defines itself in design-system.json "pages": a title, a note,
    optional rules, and groups of pictures (paths or globs from the project root).
    The skill only lays them out; what goes on them is the project's call."""
    folder = re.sub(r"[^a-z0-9]+", "-", page["title"].lower()).strip("-")
    os.makedirs(os.path.join(out, folder), exist_ok=True)
    groups, total = "", 0
    for g in page.get("groups", []):
        paths = [q for pat in g.get("images", []) for q in sorted(glob.glob(os.path.join(root, pat)))]
        tiles = ""
        for src in paths:
            name = os.path.basename(src)
            shutil.copyfile(src, os.path.join(out, folder, name))
            w, h = png_size(src) if src.lower().endswith(".png") else (0, 0)
            tiles += (f'<figure><div class="ilpic"><img src="{e(folder)}/{e(name)}" alt="" loading="lazy"></div>'
                      f'<figcaption><b>{e(os.path.splitext(name)[0])}</b> {f"{w}×{h} · " if w else ""}{os.path.getsize(src) / 1024:.0f} KB</figcaption></figure>')
        total += len(paths)
        groups += (f'<div class="ilset"><div class="ilh"><h3>{e(g.get("label", ""))} <em>{len(paths)}</em></h3>'
                   f'<p class="cm">{e(g.get("when", ""))}</p></div>' + (f'<p class="note">{e(g["note"])}</p>' if g.get("note") else "")
                   + f'<div class="ils">{tiles}</div></div>')
    rules = page.get("rules", [])
    rules_html = (f'<div class="ilrules"><h3>{e(page.get("rules_title", "Rules"))}</h3><ol>{"".join(f"<li>{e(r)}</li>" for r in rules)}</ol></div>') if rules else ""
    kicker = (page.get("kicker_count") or f"{total} images.", page.get("kicker", ""))
    return folder, page["title"], kicker, (f'<p class="note">{e(page["note"])}</p>' if page.get("note") else "") + rules_html + groups


def nearest(v, scale):
    """Closest value(s) in the scale, both when there's a tie: '13 or 17'."""
    if not scale:
        return "none"
    d = min(abs(x - v) for x in scale)
    return " or ".join(fmt(x) for x in sorted(set(scale)) if abs(x - v) == d)


EASE = {"easeOut": "cubic-bezier(0,0,.58,1)", "easeIn": "cubic-bezier(.42,0,1,1)",
        "easeInOut": "cubic-bezier(.42,0,.58,1)", "linear": "linear"}


TEXT_STYLES = {"largeTitle": 34, "title": 28, "title2": 22, "title3": 20, "headline": 17, "body": 17, "callout": 16,
               "subheadline": 15, "footnote": 13, "caption": 12, "caption2": 11}


SYMBOL_GLYPHS = {"xmark": "✕", "chevron.right": "›", "chevron.left": "‹", "chevron.down": "⌄", "chevron.up": "⌃",
                 "arrow.right": "→", "arrow.left": "←", "heart": "♡", "heart.fill": "♥", "ellipsis": "…",
                 "plus": "+", "minus": "−", "checkmark": "✓", "star": "☆", "star.fill": "★", "gearshape": "⚙︎",
                 "magnifyingglass": "⌕", "person": "◯"}


WEIGHTS = {"ultraLight": 100, "thin": 200, "light": 300, "regular": 400, "medium": 500,
           "semibold": 600, "bold": 700, "heavy": 800, "black": 900}


NAMED = {"white": "#FFFFFF", "black": "#000000", "gray": "#8E8E93", "grey": "#8E8E93", "clear": "transparent"}


def derive_theme(token_hex, usage):
    """Dress the docs in the product's own palette: darkest, most-used light, loudest colours."""
    toks = [(k, v) for k, v in token_hex.items() if v.startswith("#")]
    if not toks:
        return {"dark": "#1D1D1B", "light": "#FAF9F5", "accent": "#C9F03C", "accent2": "#C9F03C", "glow": "#FAF9F5"}
    lab = {k: hex_to_lab(v) for k, v in toks}
    hx = dict(toks)
    darks = [k for k in lab if lab[k][0] < 30] or [min(lab, key=lambda k: lab[k][0])]
    dark = max(darks, key=lambda k: usage.get(k, 0))
    lights = [k for k in lab if lab[k][0] > 90] or [max(lab, key=lambda k: lab[k][0])]
    light = max(lights, key=lambda k: usage.get(k, 0))
    chroma = {k: math.hypot(lab[k][1], lab[k][2]) for k in lab}
    loud = sorted([k for k in lab if chroma[k] > 35], key=lambda k: -(usage.get(k, 0) + 1) * chroma[k])
    accent = loud[0] if loud else light
    accent2 = loud[1] if len(loud) > 1 else accent
    glow = next((k for k in lights if k != light), light)
    return {"dark": hx[dark], "light": hx[light], "accent": hx[accent], "accent2": hx[accent2], "glow": hx[glow]}


def misused(token, files, rule):
    """Files using a restricted token outside the places it's allowed."""
    allowed = rule.get("only", [])
    return sorted(f for f in files if not any(fnmatch.fnmatch(f, g) for g in allowed))


def png_size(path):
    """Width and height from a PNG's header."""
    with open(path, "rb") as fh:
        head = fh.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def render_symbols(names, weight_of, out):
    """Draws each SF Symbol to out/icons/<name>.png with the Swift helper. macOS only; returns the names drawn."""
    helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "render_symbols.swift")
    if sys.platform != "darwin" or not os.path.exists(helper):
        return set()
    env = dict(os.environ)
    if os.path.isdir("/Applications/Xcode.app/Contents/Developer"):
        env.setdefault("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")
    tmp = tempfile.mkdtemp()
    try:
        # Compiled once per version of the helper, then reused.
        binary = os.path.join(tempfile.gettempdir(), f"ds_render_symbols_{int(os.path.getmtime(helper))}")
        if not os.path.exists(binary) and subprocess.run(["xcrun", "swiftc", "-O", helper, "-o", binary], env=env, capture_output=True).returncode:
            return set()
        os.makedirs(os.path.join(out, "icons"), exist_ok=True)
        subprocess.run([binary, tmp] + [f"{n}:{weight_of.get(n, 'regular')}" for n in names], capture_output=True)
        drawn = set()
        for n in names:
            src = os.path.join(tmp, f"{n}-{weight_of.get(n, 'regular')}.png")
            if os.path.exists(src):
                shutil.move(src, os.path.join(out, "icons", f"{n}.png"))
                drawn.add(n)
        return drawn
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


PLAIN = {"bg": "#FFFFFF", "fg": "#151515", "accent": "#151515", "body_font": "system", "heading_font": "system",
         "heading_weight": 600, "heading_transform": "none", "heading_tracking": "-0.01em", "italic": False,
         "nav_bg": "#F6F6F5", "nav_fg": "#151515", "nav_on_bg": "#151515", "nav_on_fg": "#FFFFFF", "nav_on_opacity": "1", "radius": "8px"}

# Benchmarks shown at the top of each section (references/best-practices.md): (low, high, unit, tolerance for near-misses).
BENCH = {"type": (6, 10, "sizes", 1), "spacing": (8, 10, "steps", 2), "shape": (3, 5, "radii", 2), "elevation": (2, 4, "shadows", None),
         "opacity": (4, 6, "steps", 0.03), "breakpoints": (3, 5, "widths", 16)}


def bench_html(key, cnt, extra="", decision=None):
    """One line under a section's title: what good looks like, what this product has, and how many to cut.
    A decision from design-system.json ("decisions": {"type": {"keep": 12, "why": "...", "date": "..."}})
    replaces the general benchmark with the product's own number, until someone changes or removes it."""
    lo, hi, unit, tol = BENCH[key]
    have = len(cnt)
    once = sum(1 for c in cnt.values() if c == 1)
    near = len(probable_drift(cnt, tol)) if tol else 0
    keep = None
    if isinstance(decision, dict):
        keep = decision.get("keep", next((v for v in decision.values() if isinstance(v, int) and not isinstance(v, bool)), None))
    if keep is not None:
        why = " · ".join(H.escape(str(x)) for x in (decision.get("date"), decision.get("why")) if x)
        if have <= keep:
            verdict = "<b>On target.</b>"
        else:
            hints = [f"{once} used only once" if once else "", f"{near} next to a more common value" if near else ""]
            hints = " and ".join(h for h in hints if h)
            verdict = f"<b>{have - keep} to go.</b>" + (f" Start with these: {hints}." if hints else "")
        return (f'<p class="bench"><span class="pill drift">Your decision</span><span>{keep} {unit}</span>'
                f'<span class="dim">Code has {have}.</span><span>{verdict}{extra}</span>'
                + (f'<span class="dim">{why}</span>' if why else "") + '</p>')
    if have <= hi:
        verdict = "<b>In range.</b>" + (f" {once} used only once." if once else "")
    else:
        why = [f"{once} are used only once" if once else "", f"{near} sit right next to a more common value" if near else ""]
        why = " and ".join(w for w in why if w)
        verdict = f"<b>Cut about {have - hi}.</b>" + (f" Start with these: {why}." if why else "")
    return (f'<p class="bench"><span class="pill ask">Recommended</span><span>{lo}–{hi} {unit}</span>'
            f'<span class="dim">You have {have}.</span><span>{verdict}{extra}</span></p>')


def product_name(root, platform):
    """What the product calls itself: the site's <title> (before · | – -), or the app's display name. None if not found."""
    if platform == "web":
        for rel in ("index.html", "public/index.html", "src/index.html", "app/index.html"):
            p = os.path.join(root, rel)
            if os.path.exists(p):
                with open(p, encoding="utf-8", errors="replace") as fh:
                    m = re.search(r"<title>\s*([^<]+?)\s*</title>", fh.read(), re.I)
                if m:
                    return re.split(r"\s+[·|–—-]\s+", H.unescape(m.group(1)))[0].strip() or None
        return None
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.endswith((".xcassets",))]
        for f in files:
            if f == "Info.plist" or f.endswith(".pbxproj"):
                with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                    m = re.search(r"(?:CFBundleDisplayName</key>\s*<string>|INFOPLIST_KEY_CFBundleDisplayName = \"?)([^<\";]+)", fh.read())
                if m and "$(" not in m.group(1):
                    return m.group(1).strip()
    return None


def find_logo(root, platform, brand):
    """The product's logo image: the brand file's, else a logo/site-logo image near the top of public/ or assets/.
    Favicons and app icons aren't logos. Folders of logos (other companies') are skipped."""
    if brand.get("logo"):
        p = os.path.join(root, brand["logo"]) if not os.path.isabs(brand["logo"]) else brand["logo"]
        return p if os.path.exists(p) else None
    if platform == "ios":
        return None  # an app's icon isn't its logo; its wordmark comes from the brand file
    cands = []
    for base in ("public", "static", "assets", "src/assets", "app/assets", "images", "public/images", "src/images"):
        b = os.path.join(root, base)
        if not os.path.isdir(b):
            continue
        for f in os.listdir(b):
            stem, ext = os.path.splitext(f.lower())
            if ext not in (".svg", ".png", ".webp", ".jpg", ".jpeg") or not os.path.isfile(os.path.join(b, f)):
                continue
            if re.fullmatch(r"(?:site[-_]?)?logo(?:[-_](?:full|main|primary|wordmark|horizontal|dark|light|color|colour))?|wordmark|brand[-_]?logo", stem):
                cands.append((0 if "full" in stem or "wordmark" in stem or "horizontal" in stem else 1, ext != ".svg", base.count("/"), os.path.join(b, f)))
    return sorted(cands)[0][3] if cands else None


def component_findings(comps, fams, e, platform):
    """A health check for components, like the design one: what's unused, what looks like one component twice,
    what's hard to use or to find. Each is a question as much as a fault."""
    out = []
    unused = sorted(c["name"] for c in comps if c["uses"] == 0)
    if unused:
        out.append(("Unused", f"{len(unused)} defined and never used: " + ", ".join(f"<code>{e(n)}</code>" for n in unused[:12])
                    + (f" and {len(unused) - 12} more" if len(unused) > 12 else "") + (". Delete it, or use it." if len(unused) == 1 else ". Delete them, or use them."), "warn"))
    ins = {c["name"]: frozenset(p["name"] for p in c["params"]) for c in comps if len(c["params"]) >= 2}
    names = sorted(ins)
    alike = [(a, b) for i, a in enumerate(names) for b in names[i + 1:] if ins[a] == ins[b]]
    if alike:
        out.append(("Lookalikes", f"{len(alike)} pair{'s' if len(alike) != 1 else ''} take exactly the same inputs: "
                    + "; ".join(f"<code>{e(a)}</code> and <code>{e(b)}</code>" for a, b in alike[:6])
                    + ". One component with a variant is easier to keep in step, unless they're apart on purpose.", "ask"))
    flags = [(c["name"], [p["name"] for p in c["params"] if re.match(r"(?:Bool|boolean)\b", p.get("type") or "")]) for c in comps]
    flags = [(n, b) for n, b in flags if len(b) >= 3]
    if flags:
        out.append(("Switches", "; ".join(f"<code>{e(n)}</code> has {len(b)} on/off inputs ({e(', '.join(b[:4]))})" for n, b in flags[:6])
                    + ". Several switches make combinations nobody designed: one variant input says which look you get.", "ask"))
    big = [(c["name"], len(c["params"])) for c in comps if len(c["params"]) > 8]
    if big:
        out.append(("Inputs", ", ".join(f"<code>{e(n)}</code> takes {k}" for n, k in big[:6])
                    + ". Past about eight inputs a component is hard to use: split it, or group the inputs.", "ask"))
    undoc = sorted(c["name"] for c in comps if not c.get("doc"))
    if undoc:
        how = "a /// comment above it" if platform == "ios" else "a /** */ comment above it"
        out.append(("Undocumented", f"{len(undoc)} with no description: " + ", ".join(f"<code>{e(n)}</code>" for n in undoc[:10])
                    + (f" and {len(undoc) - 10} more" if len(undoc) > 10 else "") + f". One line saying what it's for ({how}) shows here and helps people pick the right one.", "ask"))
    listed = {m for _, v in fams for m in v.get("members", []) if _ != "Other"}
    loose = sorted(c["name"] for c in comps if c["name"] not in listed)
    if loose and listed:
        out.append(("Families", f"{len(loose)} aren't in a family yet: " + ", ".join(f"<code>{e(n)}</code>" for n in loose[:10])
                    + (f" and {len(loose) - 10} more" if len(loose) > 10 else "") + ". Name a family for each in design-system.json so people can find them.", "ask"))
    return out


def usage_snippet(c, platform):
    """How to use a component, written from its own code: the required inputs by name, the first variant.
    HitCard(affirmation: affirmation) · .modifier(LineReveal(progress: progress)) · <Badge label={label} tone="neutral" />"""
    params = c.get("params", [])
    need = [p for p in params if not p.get("default") or p.get("default") == "required"][:3]
    if c.get("tag"):
        v = (c.get("variants") or [None])[0]
        attr = f' {v["enum"]}="{v["cases"][0]}"' if v and v.get("cases") else ""
        return f'<{c["tag"]}{attr}></{c["tag"]}>'
    if platform == "web":
        kids = any(p["name"] == "children" for p in params)
        props = [f'{p["name"]}={{{p["name"]}}}' for p in need if p["name"] != "children"]
        v = next((v for v in c.get("variants", []) if v.get("cases")), None)
        if v and not any(x.startswith(v["enum"] + "=") for x in props):
            props.append(f'{v["enum"]}="{v["cases"][0]}"')
        inner = " ".join(props)
        return f'<{c["name"]}{" " + inner if inner else ""}>…</{c["name"]}>' if kids else f'<{c["name"]}{" " + inner if inner else ""} />'
    args = ", ".join(f'{p["name"]}: {"$" if p.get("binding") else ""}{p["name"]}' for p in need if p["name"] not in ("content", "label"))
    call = f'{c["name"]}({args})'
    if c.get("kind") == "modifier":
        return f".modifier({call})"
    if c.get("kind") == "style":
        return f".buttonStyle({call})"
    trailing = " { … }" if any(p["name"] in ("content", "label") for p in params) else ""
    return call + trailing


def gallery_hint(platform, e, n):
    """The Components view before any pictures: what they're for and how to get them."""
    how = ("a screen opened only with a launch argument, and a UI test that photographs each component in the simulator"
           if platform == "ios" else
           "a page that only exists while you develop, and a script that photographs each component in the browser")
    return ('<div class="empty"><h3>Add pictures of your components</h3>'
            f'<p>With a picture of each, these {n} components show as cards: a page a designer can work from.</p><ol>'
            '<li>Ask Claude:<span class="ask"><span>Add a component gallery for the design system</span>'
            '<button type="button" class="copy" aria-label="Copy the prompt" title="Copy">'
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/></svg></button></span></li>'
            f'<li>Claude adds a gallery for testing only: {e(how)}. It asks before changing your code, works on a branch, '
            'and keeps the gallery out of what you ship.</li>'
            '<li>Run the gallery, then run Discover again. The pictures go in this page\'s <code>components/</code> folder, '
            'and each component shows its own.</li></ol></div>')


def render_html(data, root, out, usage, used_in, brand=None, system=None, platform="ios", site=None):
    """platform: "ios" (SwiftUI wording: Dynamic Type, SF fonts) or "web" (CSS wording, web fonts).
    site: the product's own look (ds_web.site_style), so the page wears it, nav included. With
    nothing to go on (no colour tokens, no site colours) the page is plain."""
    import html as H
    import shutil
    from datetime import date
    e = H.escape
    brand = brand or {}
    project = brand.get("name") or product_name(root, platform) or os.path.basename(root.rstrip("/"))
    logo_src = None if brand.get("wordmark") else find_logo(root, platform, brand)
    logo_html = ""
    if logo_src:
        os.makedirs(out, exist_ok=True)
        shutil.copyfile(logo_src, os.path.join(out, "logo" + os.path.splitext(logo_src)[1].lower()))
        logo_html = f'<img class="logo" src="logo{os.path.splitext(logo_src)[1].lower()}" alt="{H.escape(project)}">'
    defs = data.get("token_defs", [])
    color_tokens = [d for d in defs if d["kind"] == "color"]
    token_hex = {d["value"]: d["resolved"] for d in color_tokens if str(d["resolved"]).startswith("#")}
    for d in color_tokens:
        if d["value"] not in token_hex:
            nm = re.search(r"\.(white|black)\b", str(d["resolved"]))
            if nm:
                token_hex[d["value"]] = NAMED[nm.group(1)]
    restricted = (system or {}).get("restricted", {})
    primary = (system or {}).get("primary")
    theme_src, theme_use = {k: v for k, v in token_hex.items() if k not in restricted}, usage
    if platform == "web" and len(theme_src) < 4:
        # Few colour tokens yet: dress the page in the colours the site actually paints with.
        lit_use = Counter(r["value"] for r in data.get("colors", []) if r["kind"] == "literal" and r.get("opacity") is None)
        lit_use = Counter({h: c for h, c in lit_use.items() if c >= 3})
        theme_src = dict(theme_src, **{"lit:" + h: h for h in lit_use})
        theme_use = Counter(usage) + Counter({"lit:" + h: c for h, c in lit_use.items()})
    T = derive_theme(theme_src, theme_use)
    if primary in token_hex:
        T["accent"] = token_hex[primary]

    # Fonts: copy the product's font files so the docs speak in its own type.
    font_files = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f.lower().endswith((".ttf", ".otf") + ((".woff", ".woff2") if platform == "web" else ())):
                os.makedirs(os.path.join(out, "fonts"), exist_ok=True)
                shutil.copy2(os.path.join(d, f), os.path.join(out, "fonts", f))
                font_files[os.path.splitext(f)[0].lower()] = f
    names = {n["value"]: n["resolved"] for n in data.get("font_names", [])}
    fam_defs = [d for d in defs if d["kind"] == "font-family"]
    face_of_func = {d["value"].replace("(size:)", ""): d["resolved"] for d in fam_defs}

    def face_file(name):
        if not name:
            return None
        n = name.lower()
        if n in font_files:
            return n
        for stem in font_files:
            if n.split("-")[0].startswith(stem.split("-")[0]) or stem.split("-")[0].startswith(n.split("-")[0]):
                return stem
        return None

    def resolve_face(family):
        if family == "system":
            return ("System · SF Pro" if platform == "ios" else "System UI", None)
        if platform == "web":
            return (family, face_file(family))
        if family.startswith("custom:"):
            name = names.get(family[7:], family[7:])
            return (name, face_file(name))
        name = face_of_func.get(family, family)
        return (f"{family.split('.')[-1]} · {name}" if name else family, face_file(name))

    pick = lambda words: next((face_file(d["resolved"]) for d in fam_defs if any(w in d["value"].lower() for w in words)), None)
    display = pick(["display", "headline", "title"]) or (face_file(fam_defs[0]["resolved"]) if fam_defs else None)
    editorial = pick(["editorial", "serif", "body"]) or (face_file(fam_defs[1]["resolved"]) if len(fam_defs) > 1 else None)
    f_display = f"'f-{display}', Impact, 'Arial Narrow', sans-serif" if display else "Impact, 'Arial Narrow', sans-serif"
    f_edit = f"'f-{editorial}', 'Iowan Old Style', Georgia, serif" if editorial else "'Iowan Old Style', Georgia, serif"
    web_links = ""
    if platform == "web":
        # Families the code names but doesn't ship as files: load them from Google Fonts so specimens show the real face.
        fams = Counter(r["family"] for r in data.get("fonts", []) if r.get("family") not in (None, "system", "computed", "inherit"))
        remote = [f for f in fams if not face_file(f)]
        web_links = "".join(f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={e(f.replace(" ", "+"))}:wght@400;500;600;700&display=swap">' for f in remote[:4])
        top = [f for f, _ in fams.most_common(2)]
        if top:
            face_css = lambda f: f"'f-{face_file(f)}'" if face_file(f) else f"'{f}'"
            f_display = f"{face_css(top[0])}, system-ui, sans-serif"
            f_edit = f"{face_css(top[-1])}, system-ui, sans-serif"
    css_faces = "".join(f"@font-face{{font-family:'f-{stem}';src:url('fonts/{e(fn)}');font-display:block}}" for stem, fn in font_files.items())

    if site is None and ((platform == "web" and len(token_hex) < 4 and not data.get("colors")) or (platform == "ios" and not token_hex)):
        site = PLAIN
    site_css = ""
    if site:
        T = {"dark": site["bg"], "light": site["fg"], "accent": site["accent"], "accent2": site["accent"], "glow": site["fg"]}
        stack_of = lambda f: ("-apple-system, 'SF Pro Text', system-ui, sans-serif" if f in (None, "system")
                              else (f"'f-{face_file(f)}', " if face_file(f) else f"'{f}', ") + "system-ui, sans-serif")
        f_display, f_edit = stack_of(site["heading_font"]), stack_of(site["body_font"])
        for f in {site["heading_font"], site["body_font"]} - {None, "system"}:
            if not face_file(f) and f"family={f.replace(' ', '+')}:" not in web_links:
                web_links += f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={e(f.replace(" ", "+"))}:wght@300;400;500;600;700&display=swap">'
        # The heading's own weight and width (Archivo at 880, 125% wide) aren't in the regular request: ask for them too.
        hf, hw, hv = site["heading_font"], site.get("heading_weight", 600), site.get("heading_variation", "")
        if hf not in (None, "system") and not face_file(hf) and (hv or hw not in (300, 400, 500, 600, 700)):
            wd = re.search(r"['\"]wdth['\"]\s+([\d.]+)", hv)
            spec = f"wdth,wght@{wd.group(1)},{hw}" if wd else f"wght@{hw}"
            web_links += f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={e(hf.replace(" ", "+"))}:{spec}&display=swap">'
        on_bg = site.get("nav_on_bg")
        site_css = (f":root{{--body:{f_edit};--hw:{site['heading_weight']};--ht:{site['heading_transform']};--hls:{site['heading_tracking']}}}"
                    "body{font-family:var(--body)}"
                    "h2,h3,nav a,nav .wm,.swatch b,.mini.fn b,.tile b,.sz b,.isz b,.bar b{font-weight:var(--hw);text-transform:var(--ht);letter-spacing:var(--hls)}"
                    + (f"h2,h3,nav .wm{{font-variation-settings:{site['heading_variation']}}}" if site.get("heading_variation") else "") +
                    f"nav{{background:{site['nav_bg']};color:{site['nav_fg']}}}nav a,nav .wm{{color:{site['nav_fg']}}}"
                    f"nav a.on{{background:{on_bg or 'none'};color:{site['nav_on_fg']};opacity:{site['nav_on_opacity']};outline:none}}nav a.on em{{color:inherit}}"
                    f"nav a:hover{{color:{site['nav_fg']};opacity:.75}}.pill.drift{{outline:none}}"
                    f"nav a,.seg,.seg a,.pill{{border-radius:{site['radius']}}}"
                    + ("" if site.get("italic") else
                       ".kicker,.num,h3 em,nav .sub,nav a em,.tile span,.col b,.swatch .doc,.mini.fn span,.isz span,"
                       ".effect .rule>p:first-of-type,nav .soon{font-style:normal}"))
    site_css += (".cpairs{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}.cpair{display:flex;gap:14px;align-items:center;font-size:13px}"
                 ".cdemo{width:64px;height:64px;border-radius:14px;display:grid;place-items:center;font:600 22px/1 var(--d);box-shadow:inset 0 0 0 1px var(--line);flex:none}")
    site_css += (".rings{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:22px 16px}.ring{display:flex;flex-direction:column;gap:6px;font-size:12px}"
                 ".rdemo{all:unset;box-sizing:border-box;display:grid;place-items:center;height:64px;border-radius:12px;border:1px solid transparent;background:var(--card);font:600 20px/1 var(--d);margin:6px}"
                 ".notes{padding-left:20px}.notes li{margin:6px 0}")
    site_css += (".bench{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:baseline;margin:-28px 0 40px;padding:14px 18px;"
                 "border:1px solid var(--line);border-radius:16px;max-width:900px}.bench>span{margin:0}")
    pill = lambda text, tone="": f'<span class="pill {tone}">{e(text)}</span>'
    file_of = lambda r: f"{r['file'].split('/')[-1]}:{r['line']}"

    # ---- findings
    findings = []
    for d in color_tokens + fam_defs:
        if usage.get(d["value"].replace("(size:)", ""), 0) == 0:
            findings.append(("Unused", f"<code>{e(d['value'])}</code> is defined and never used.", "warn"))
    rev = defaultdict(list)
    for k, v in token_hex.items():
        rev[v].append(k)
    hexes = sorted(rev)
    near_dupes = set()
    for i, a in enumerate(hexes):
        for b in hexes[i + 1:]:
            if delta_e(a, b) < 3:
                near_dupes.update(rev[a] + rev[b])
                findings.append(("Lookalikes", f"<code>{e(rev[a][0])}</code> and <code>{e(rev[b][0])}</code> are {a} and {b}. ΔE {delta_e(a, b):.1f}: nobody can tell them apart.", "warn"))
    for tok, rule in restricted.items():
        bad = misused(tok, used_in.get(tok, ()), rule)
        if bad:
            findings.append(("Off limits", f"<code>{e(tok)}</code> is {e(rule.get('label', 'restricted'))} but appears in {e(', '.join(b.split('/')[-1] for b in bad))}.", "warn"))
    fonts = data.get("fonts", [])
    fam_scales = {d["value"].replace("(size:)", ""): d.get("scales") for d in fam_defs}
    sc = lambda r: r.get("scales") if r.get("scales") is not None else fam_scales.get(r["family"])
    text_fonts = [r for r in fonts if not r.get("icon")]
    fixed = [r for r in text_fonts if sc(r) is False]
    scaling = [r for r in text_fonts if sc(r)]
    if platform == "web":
        if fixed:
            findings.append(("Text size", f"{len(fixed)} font sizes are in px, so they ignore the reader's browser text-size setting ({len(scaling)} use rem or em and follow it). Zoom still works; the setting doesn't.", "ask"))
    elif fixed and scaling:
        findings.append(("Dynamic Type", f"{len(scaling)} text styles grow with the reader's text size but {len(fixed)} are fixed, so on larger settings some text grows and the text beside it doesn't.", "ask"))
    elif fixed:
        findings.append(("Dynamic Type", f"All {len(fixed)} text styles are fixed, so text ignores the reader's text-size setting.", "ask"))

    cons = data.get("contrast", [])
    cfail = [c for c in cons if not c["pass"]]
    sure = [c for c in cfail if c["tier"] == "same rule"]
    if cfail:
        worst = sorted(sure or cfail, key=lambda c: c["value"])[:3]
        findings.append(("Contrast", f"{len(cfail)} of {len(cons)} text colours fail WCAG AA against what they sit on"
                         + (f" ({len(sure)} where the rule sets both colours)" if sure and len(sure) < len(cfail) else "")
                         + ". Worst: " + "; ".join(f"{e(c['fg'])} on {e(c['bg'])} {c['value']}:1 <span class=dim>{e(file_of(c))}</span>" for c in worst) + ".", "warn"))

    ss = data.get("state_summary")
    if ss:
        for r in ss["global_kill"]:
            findings.append(("Focus", f"The focus outline is removed for every <code>{e(r['base'])}</code>. Keyboard users lose their place unless each control brings its own. <span class=dim>{e(file_of(r))}</span>", "warn"))
        if ss["removed"]:
            findings.append(("Focus", f"{len(ss['removed'])} removed with nothing in its place (WCAG 2.4.7): " + ", ".join(f"<code>{e(r['view'])}</code> <span class=dim>{e(file_of(r))}</span>" for r in ss["removed"][:6]) + ".", "warn"))
        if ss["weak"]:
            findings.append(("Focus", f"{len(ss['weak'])} focus rings are under 3:1 against the page (WCAG 1.4.11): " + ", ".join(f"{r['ratio']}:1 <span class=dim>{e(file_of(r))}</span>" for r in ss["weak"][:6]) + ".", "warn"))
        if len(ss["rings"]) > 2:
            findings.append(("Focus", f"{len(ss['rings'])} different focus styles; one, used everywhere, is easier to learn and to keep visible.", "ask"))

    def drift_for(recs, tol, label):
        # One row per kind, not one per value: the list stays readable on a big codebase.
        cnt = Counter(r["value"] for r in recs if isinstance(r["value"], float))
        pairs = list(probable_drift(cnt, tol))
        if not pairs:
            return
        items = []
        for v, w in pairs[:8]:
            where = sorted({file_of(r) for r in recs if r["value"] == v})
            items.append(f"{fmt(v)} ×{cnt[v]} → {fmt(w)} ×{cnt[w]} <span class=dim>{e(', '.join(where[:2]))}{' +' + str(len(where) - 2) if len(where) > 2 else ''}</span>")
        more = f"; and {len(pairs) - 8} more" if len(pairs) > 8 else ""
        findings.append((f"Drift · {label}", f"{len(pairs)} value{'s' if len(pairs) != 1 else ''} sit just off a common one: "
                         + "; ".join(items) + more + ".", "drift"))
    drift_for([dict(r, value=r["size"]) for r in fonts if isinstance(r["size"], float)], 1, "type")
    drift_for([r for r in data.get("spacing", []) if isinstance(r["value"], float)], 2, "spacing")
    drift_for(data.get("radii", []), 2, "radius")
    drift_for([r for r in data.get("opacity", []) if not any(fnmatch.fnmatch(r["file"], g) for g in (system or {}).get("exceptions", []))], 0.03, "opacity")

    # Benchmarks (references/best-practices.md): a 4pt grid, and a type scale of about ten sizes or fewer.
    spv = [r["value"] for r in data.get("spacing", []) if isinstance(r["value"], float) and r["value"] > 0]
    if spv:
        on4 = sum(1 for v in spv if v % 4 == 0) / len(spv)
        if on4 < 0.9:
            off = Counter(v for v in spv if v % 4)
            findings.append(("Grid", f"{on4:.0%} of spacing sits on a 4pt grid; most systems aim for 90% or more. Off the grid: "
                             + ", ".join(f"{fmt(v)} ×{c}" for v, c in sorted(off.items())) + ".", "ask"))
    text_sizes = {r["size"] for r in fonts if isinstance(r["size"], float) and not r.get("icon") and not r.get("emoji")}
    if len(text_sizes) > 10:
        findings.append(("Type scale", f"{len(text_sizes)} text sizes; most systems use about 6–10.", "ask"))

    sec = []  # (id, title, kicker, html)

    # ---- overview
    all_cnt = Counter(r["size"] for r in fonts if isinstance(r["size"], float))
    sp = Counter(r["value"] for r in data.get("spacing", []) if isinstance(r["value"], float))
    rd = Counter(r["value"] for r in data.get("radii", []))
    mo = Counter(r["value"] for r in data.get("motion", []))
    # Opacities inside exception folders (effects, glow, generated art) are deliberate: keep them off the page.
    in_exception = lambda r: any(fnmatch.fnmatch(r["file"], g) for g in (system or {}).get("exceptions", []))
    op = Counter(r["value"] for r in data.get("opacity", []) if not in_exception(r))
    nums = [(data.get("files_scanned", 0), "files read"), (len(color_tokens), "colour tokens"), (len(all_cnt), "type sizes"),
            (len(sp), "spacing values"), (len(rd), "corner radii"), (len(mo), "motion timings")]
    tiles = "".join(f'<div class="tile"><b>{n}</b><span>{e(l)}</span></div>' for n, l in nums)
    rows = "".join(f'<li><span class="pill {t}">{e(k)}</span><p>{v}</p></li>' for k, v, t in findings)
    sec.append(("overview", "Overview", ("Read from the code.", "Not designed in a tool."),
                f'<div class="tiles">{tiles}</div><h3>Health check <em>{len(findings)}</em></h3><ul class="findings">{rows or "<li><p>Nothing to report.</p></li>"}</ul>'))

    # ---- colour
    functional_types = set((system or {}).get("functional", []))
    is_functional = lambda d: d["value"].split(".")[0] in functional_types
    palette = sorted([d for d in color_tokens if d["value"] not in restricted and not is_functional(d)], key=lambda d: d["value"] != primary)
    unused_c = [d for d in palette if usage.get(d["value"], 0) == 0]

    def swatch_card(d, extra=""):
        hv = token_hex.get(d["value"], "#000000")
        u, fc = usage.get(d["value"], 0), len(used_in.get(d["value"], ()))
        tags = (pill("unused", "warn") if u == 0 else "") + (pill("lookalike", "warn") if d["value"] in near_dupes else "") + extra
        doc = re.sub(r"\s*#[0-9A-Fa-f]{6}\.?", "", d.get("doc") or "").strip()
        return (f'<div class="swatch"><div class="chip" style="background:{hv}"></div><div class="meta"><b>{e(d["value"].split(".", 1)[1])}</b>'
                f'<code>{e(hv)}</code><span>{u} uses · {fc} files</span>{f"<p class=doc>{e(doc)}</p>" if doc else ""}<div>{tags}</div></div></div>')
    cards = [swatch_card(d, pill("primary", "drift") if d["value"] == primary else "") for d in palette]
    effect_cards = []
    groups = {}  # tokens that share a rule are one palette
    for d in color_tokens:
        rule = restricted.get(d["value"])
        if rule:
            groups.setdefault((rule.get("label", "Restricted"), rule.get("why", ""), tuple(rule.get("only", []))), []).append(d)
    for (label, why, only), toks in groups.items():
        rule = restricted[toks[0]["value"]]
        swatches = "".join(swatch_card(d, pill("off limits", "warn") if misused(d["value"], used_in.get(d["value"], ()), rule) else "") for d in toks)
        effect_cards.append(f'<div class="effect"><div class="effect-sw" style="--n:{len(toks)}">{swatches}</div><div class="rule">'
                            f'<span class="pill drift">{e(label)}</span><p>{e(why)}</p>'
                            f'<p class="dim">Allowed in <code>{e(", ".join(only) or "nowhere")}</code>. The audit flags any other use.</p></div></div>')
    n_effect = sum(len(t) for t in groups.values())
    effects_html = (f'<h3>Effect only <em>{n_effect}</em></h3><p class="note">Part of the brand, not the palette. '
                    f'Never for text, tags, buttons or backgrounds.</p><div class="effects">{"".join(effect_cards)}</div>') if effect_cards else ""
    excepted = (system or {}).get("exceptions", [])
    # Inline colours in exception folders (art, effects) are deliberate: not shown.
    lit = [r for r in data.get("colors", []) if r["kind"] == "literal" and not any(fnmatch.fnmatch(r["file"], g) for g in excepted)]
    if platform == "web":
        # Hundreds of uses on a site: one tile per colour and alpha, most used first.
        # One tile per colour, its strengths drawn as steps inside it: white at 26 opacities is one colour, not 26.
        grp = Counter(r["value"] for r in lit)
        alphas, gfiles = defaultdict(Counter), defaultdict(set)
        for r in lit:
            alphas[r["value"]][r.get("opacity") if r.get("opacity") is not None else 1] += 1
            gfiles[r["value"]].add(r["file"])
        def lit_tile(h, c):
            steps = sorted(alphas[h], reverse=True)
            bars = "".join(f'<i style="background:{h};opacity:{a}"></i>' for a in steps[:12])
            label = (f"{len(steps)} strengths" if len(steps) > 1 else ("" if steps[0] == 1 else f"@ {fmt(steps[0])}"))
            return (f'<div class="mini"><div class="chip check steps">{bars}</div><code>{e(h)}</code>'
                    f'<span>{e(label) + " · " if label else ""}×{c} · {len(gfiles[h])} files</span></div>')
        lit_cards = "".join(lit_tile(h, c) for h, c in grp.most_common())
    else:
        lit_cards = "".join(f'<div class="mini"><div class="chip check"><i style="background:{r["value"]};opacity:{r.get("opacity") or 1}"></i></div><code>{e(r["value"])}</code><span>{e(file_of(r))}</span></div>' for r in lit)
    sysc = Counter((r["value"].split(".", 1)[1], r.get("opacity")) for r in data.get("colors", [])
                   if r["kind"] == "system" and not any(fnmatch.fnmatch(r["file"], g) for g in excepted))

    def functional_card(d):
        m = re.search(r"\.(" + SYSTEM_COLORS + r")\b(?:\.opacity\(\s*(" + NUM + r")\s*\))?", str(d["resolved"]))
        name, a = (m.group(1), float(m.group(2)) if m.group(2) else 1) if m else ("black", 1)
        doc = (d.get("doc") or "").strip()
        u = usage.get(d["value"], 0)
        return (f'<div class="mini fn"><div class="chip check"><i style="background:{NAMED.get(name, "#888")};opacity:{a}"></i></div>'
                f'<b>{e(d["value"].split(".", 1)[1])}</b><code>.{e(name)}{" @ " + fmt(a) if a != 1 else ""} · ×{u}</code>{f"<span>{e(doc)}</span>" if doc else ""}</div>')
    func_cards = "".join(functional_card(d) for d in color_tokens if is_functional(d))
    sys_cards = "".join(f'<div class="mini"><div class="chip check"><i style="background:{NAMED.get(n, "#888")};opacity:{a if a is not None else 1}"></i></div><code>.{e(n)}{" @ " + fmt(a) if a is not None else ""}</code><span>×{c}</span></div>'
                        for (n, a), c in sorted(sysc.items(), key=lambda x: (x[0][0], x[0][1] or 1)))
    if cons:
        rows_c = "".join(
            f'<div class="cpair"><div class="cdemo" style="background:{c["bg"]};color:{c["fg"].split(" @")[0]};opacity:1">'
            f'<span style="opacity:{c["fg"].split(" @")[1] if " @" in c["fg"] else 1}">Aa</span></div>'
            f'<div><b>{c["value"]}:1</b> <span class="dim">needs {fmt(c["need"])}:1 · {e(c["tier"])}</span><br><code>{e(c["fg"])} on {e(c["bg"])}</code><br>'
            f'<span class="dim">{e(c["view"])} · {e(file_of(c))}</span></div></div>'
            for c in sorted(cfail, key=lambda c: (c["tier"] != "same rule", c["value"]))[:60])
        contrast_html = (f'<h3>Contrast <em>{len(cfail)} of {len(cons)} fail</em></h3><p class="note">Text colour against what it sits on, WCAG 2.2 AA: '
                         f'4.5:1, or 3:1 for large text. "Same rule" sets both colours together; "page" sets only the text and is checked against the page '
                         f'background, so confirm where it really sits. Text over images and gradients isn\'t checked.</p>'
                         + (f'<div class="cpairs">{rows_c}</div>' if rows_c else '<p>Every pair passes.</p>'))
    else:
        contrast_html = ""
    sec.append(("colour", "Colour", (f"{len(palette)} colour{'s' if len(palette) != 1 else ''}" + (f", plus {n_effect} for effects." if effect_cards else "."), f"{len(unused_c)} never used." if unused_c else "All of them in use."),
                f'<div class="swatches">{"".join(cards)}</div>{effects_html}'
                + (f'<h3>Written inline <em>{len(lit)}</em></h3><p class="note">Hex values typed into the code instead of using a token. In illustration, gradients and effects that\'s often on purpose: list those folders under exceptions.</p><div class="minis">{lit_cards}</div>' if lit else "") +
                (f'<h3>Functional <em>{func_cards.count("mini fn")}</em></h3><p class="note">Black and white at set strengths for glass, shadows, borders and scrims. Not part of the palette.</p><div class="minis fns">{func_cards}</div>' if func_cards else "") +
                (f'<h3>{"Plain black and white" if func_cards else "System colours"} <em>{sum(sysc.values())}</em></h3><p class="note">{"Text and icons, and anything not yet named above." if func_cards else "Functional, not part of the palette: black and white for contrast, scrims, shadows and overlays."}</p><div class="minis">{sys_cards}</div>' if sysc else "")))

    # ---- type
    specimen = brand.get("specimen") or "The quick brown fox jumps over the lazy dog"
    drift_sizes = {v for v, _ in probable_drift(all_cnt, 1)}
    def place(r):
        """A view name a person can read: PopBubble -> Pop bubble."""
        v = r.get("view") or re.sub(r"\.\w+$", "", r["file"].split("/")[-1])
        words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", v)
        return " ".join(words).capitalize() if words else v

    def humanise(v):
        """{milestone.count} -> Milestone count: what the text holds, when it's not written in the code."""
        v = v.strip("{}").split(".")
        v = " ".join(x for x in v[-2:] if x not in ("self", "rawValue"))
        words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", v)
        return "‹" + " ".join(words).lower() + "›" if words else "‹text›"

    def where_cell(recs):
        ws = sorted({place(r) for r in recs})
        return f'<div class="wh">{e(", ".join(ws[:4]))}{" +" + str(len(ws) - 4) if len(ws) > 4 else ""}</div>'

    by_face, icons, emoji = defaultdict(list), [], []
    for r in fonts:
        st = r["value"].split(".")[-1] if r["family"] == "text-style" else None
        if r.get("icon"):
            icons.append(r)
        elif r.get("emoji"):
            emoji.append(r)
        elif isinstance(r["size"], float):
            by_face[r["family"]].append(r)
        elif st in TEXT_STYLES:
            by_face["system"].append(dict(r, size=float(TEXT_STYLES[st]), style=st))
    # One block per typeface, however the code reaches it (a token or the font's name).
    faces = {}
    for fam, recs in sorted(by_face.items(), key=lambda x: -len(x[1])):
        label, stem = resolve_face(fam)
        k = stem or "system"
        if k in faces:
            faces[k][2].extend(recs)
        else:
            faces[k] = [label, stem, list(recs)]
    blocks = []
    for label, stem, recs in sorted(faces.values(), key=lambda x: -len(x[2])):
        ff = f"'f-{stem}', serif" if stem else (f"'{label}', system-ui, sans-serif" if platform == "web" and label != "System UI" else "-apple-system, 'SF Pro Text', system-ui, sans-serif")
        key = lambda r: (r["size"], r.get("weight"), r.get("style"))
        cnt = Counter(key(r) for r in recs)
        rows = []
        for k, c in sorted(cnt.items(), key=lambda x: (-x[0][0], str(x[0][1]), str(x[0][2]))):
            size, weight, style = k
            these = [r for r in recs if key(r) == k]
            real = list(dict.fromkeys(r["sample"] for r in these if r.get("sample") and not r["sample"].startswith("{")))
            var = list(dict.fromkeys(humanise(r["sample"]) for r in these if r.get("sample", "").startswith("{")))
            shown = (real + var)[:3] or [specimen]
            mono = any(r.get("mono") for r in these)
            fam_css = "ui-monospace, 'SF Mono', Menlo, monospace" if mono else ff
            lines = "".join(f'<div class="txt" style="font-family:{fam_css};font-size:{size}px;font-weight:{WEIGHTS.get(weight or "regular", 400)}">{e(t)}</div>' for t in shown)
            tag = pill(style, "ask") if style else ""
            rows.append(f'<div class="spec"><div class="sz"><b>{fmt(size)}</b><span>{e(weight or "regular")} · ×{c}</span>{tag}{pill("drift?", "drift") if size in drift_sizes and not style else ""}</div>'
                        f'<div class="eg">{lines}</div>{where_cell(these)}</div>')
        styled = any(r.get("style") for r in recs)
        blocks.append(f'<h3>{e(label)} <em>{len(recs)}</em></h3>'
                      + ('<p class="note">Rows tagged with a text style grow with the reader\'s text size; the size shown is the default. ‹Angle brackets› mark text that comes from data.</p>' if styled else "")
                      + "".join(rows))

    def icon_rows(recs, as_emoji=False):
        key = lambda r: (r["size"], r.get("weight"))
        cnt = Counter(key(r) for r in recs if isinstance(r["size"], float))
        rows = []
        for k, c in sorted(cnt.items(), key=lambda x: (-x[0][0], str(x[0][1]))):
            size, weight = k
            these = [r for r in recs if key(r) == k]
            names = list(dict.fromkeys(r.get("sample") or "?" for r in these))
            if as_emoji:
                show = "".join(f'<span class="ic" style="font-size:{size}px">{e(n) if not n.startswith("{") else "🙂"}</span>' for n in names[:4])
            else:
                show = "".join(f'<span class="ic" style="font-size:{size}px;font-weight:{WEIGHTS.get(weight or "regular", 400)}">{e(SYMBOL_GLYPHS.get(n, "◻︎"))}<code>{e(n) if not n.startswith("{") else "varies"}</code></span>' for n in names[:5])
            rows.append(f'<div class="spec"><div class="sz"><b>{fmt(size)}</b><span>{e(weight or "regular")} · ×{c}</span></div><div class="eg ics">{show}</div>{where_cell(these)}</div>')
        return "".join(rows)
    if icons:
        blocks.append(f'<h3>Icons · SF Symbols <em>{len(icons)}</em></h3><p class="note">Sized with <code>.font</code>, but not text. The glyphs are stand-ins for the SF Symbol named under each.</p>' + icon_rows(icons))
    if emoji:
        blocks.append(f'<h3>Emoji <em>{len(emoji)}</em></h3><p class="note">Content, not type: sized to read as pictures.</p>' + icon_rows(emoji, True))
    mx = max(all_cnt.values() or [1])
    bars = "".join(f'<div class="col"><i style="height:{c / mx * 100}%"></i><b>{fmt(v)}</b></div>' for v, c in sorted(all_cnt.items()))
    sec.append(("type", "Typography", (f"{len(all_cnt)} sizes.", "A scale needs 6–10."),
                f'<div class="cols">{bars}</div>' + "".join(blocks)))

    # ---- icons
    syms = data.get("symbols", [])
    if syms:
        uses = Counter(r["value"] for r in syms)
        weight_of = {}
        for r in fonts:
            if r.get("icon") and r.get("sample") and not r["sample"].startswith("{"):
                weight_of.setdefault(r["sample"], r.get("weight") or "regular")
        drawn = render_symbols(sorted(uses), weight_of, out)
        cards = []
        for nm, c in sorted(uses.items(), key=lambda x: (-x[1], x[0])):
            where = sorted({place(r) for r in syms if r["value"] == nm})
            pic = (f'<img src="icons/{e(nm)}.png" alt="" width="{png_size(os.path.join(out, "icons", nm + ".png"))[0] * .5:.0f}">' if nm in drawn
                   else f'<span>{e(SYMBOL_GLYPHS.get(nm, "◻︎"))}</span>')
            cards.append(f'<div class="sym"><div class="glyph">{pic}</div><code>{e(nm)}</code><span>×{c} · {e(", ".join(where[:2]))}{" +" + str(len(where) - 2) if len(where) > 2 else ""}</span></div>')
        scale = (system or {}).get("icons", {})
        scale_html = "".join(f'<div class="isz"><b>{e(str(v.get("size")))}</b><span>{e(k)} · {e(v.get("weight", ""))}</span><p>{e(v.get("use", ""))}</p></div>'
                             for k, v in scale.items() if isinstance(v, dict))
        sec.append(("icons", "Icons", (f"{len(uses)} SF Symbols.", "Drawn from the real set." if drawn else "Names from the code."),
                    (f'<h3>Sizes <em>{len(scale)}</em></h3><div class="iszs">{scale_html}</div>' if scale_html else "")
                    + f'<h3>Library <em>{len(uses)}</em></h3><div class="syms">{"".join(cards)}</div>'))

    # ---- spacing
    tot, acc, core = sum(sp.values()), 0, 0
    for v, c in sp.most_common():
        acc += c
        core += 1
        if acc >= tot * 0.8:
            break
    sp_drift = {v for v, _ in probable_drift(sp, 2)}
    rows = "".join(f'<div class="bar"><b>{fmt(v)}</b><div><i style="width:{max(v, 0) * 3}px"></i></div><span>×{c}</span>{pill("drift?", "drift") if v in sp_drift else ""}</div>' for v, c in sorted(sp.items()))
    sec.append(("spacing", "Spacing", (f"{len(sp)} values.", f"{core} of them do 80% of the work."),
                f'<p class="note">{"Padding, margin and gap in px (rem at 16px)" if platform == "web" else "Padding and stack spacing"}, drawn at 3×.</p><div class="bars">{rows}</div>'))

    # ---- shape
    rows = "".join(f'<div class="rad"><div style="border-radius:{v * 2}px"></div><b>{fmt(v)}</b><span>×{c}</span></div>' for v, c in sorted(rd.items()))
    sec.append(("shape", "Shape", (f"{len(rd)} corner radii,", f"from {fmt(min(rd))} to {fmt(max(rd))}." if rd else "none."),
                f'<p class="note">Drawn at 2×. Capsules and circles aren\'t counted.</p><div class="rads">{rows}</div>'))

    # ---- elevation
    def css_color(expr):
        m = re.match(r"(?:Color)?\.?([\w.]+?)(?:\.opacity\(\s*(" + NUM + r")\s*\))?$", (expr or "").strip())
        if not m:
            return "rgba(0,0,0,.3)"
        a = float(m.group(2)) if m.group(2) else 1
        hv = token_hex.get(m.group(1)) or NAMED.get(m.group(1).split(".")[-1], "#000000")
        return f"color-mix(in srgb, {hv} {round(a * 100)}%, transparent)"
    sh = data.get("shadows", [])
    cards = []
    for r in sh:
        g = dict(re.findall(r"([rxy])(" + NUM + r")", r["value"]))
        css = r.get("css") or f"{g.get('x', 0)}px {g.get('y', 0)}px {float(g.get('r', 0)) * 2}px {css_color(r.get('color'))}"
        label = '<b class="eln">' + e(r["name"]) + "</b>" if r.get("name") else ""
        cards.append(f'<div class="el"><div style="box-shadow:{css}"></div>{label}<code>{e(r["value"])}</code><span>{e(r.get("color") or "")}</span><span class="dim">{e(file_of(r))}</span></div>')
    distinct = len({(r["value"], r.get("color")) for r in sh})
    sec.append(("elevation", "Elevation", (f"{len(sh)} shadows.", "No two the same." if distinct == len(sh) and sh else f"{distinct} distinct."),
                f'<div class="plate">{"".join(cards)}</div>'))

    # ---- opacity
    op_drift = {v for v, _ in probable_drift(op, 0.03)}
    once = sum(1 for c in op.values() if c == 1)
    rows = "".join(f'<div class="op"><div><i style="opacity:{v}"></i></div><b>{fmt(v)}</b><span>×{c}</span>{pill("drift?", "drift") if v in op_drift else ""}</div>' for v, c in sorted(op.items()))
    sec.append(("opacity", "Opacity", (f"{len(op)} opacities.", f"{once} used only once."), f'<div class="ops">{rows}</div>'))

    # ---- motion
    rows = []
    for v, c in sorted(mo.items(), key=lambda x: -x[1]):
        m = re.match(r"(\w+) (" + NUM + r")s", v)
        wm = re.match(r"((?:ease|linear|step)[\w-]*|cubic-bezier\([^)]*\)) (" + NUM + r")s$", v) if platform == "web" else None
        if wm:
            dur, ease = float(wm.group(2)), wm.group(1)
        elif m:
            dur, ease = float(m.group(2)), EASE.get(m.group(1), "ease")
        else:
            resp = re.search(r"(?:response|duration):\s*(" + NUM + ")", v)
            damp = re.search(r"dampingFraction:\s*(" + NUM + ")", v)
            dur = (float(resp.group(1)) if resp else 0.35) * 1.4
            ease = "cubic-bezier(.34,1.56,.64,1)" if damp and float(damp.group(1)) < 0.7 else "cubic-bezier(.22,1,.36,1)"
        rows.append(f'<div class="mo" style="--d:{dur}s;--e:{ease}"><code>{e(v)}</code><span>×{c}</span><div class="track"><i></i></div></div>')
    sec.append(("motion", "Motion", (f"{len(mo)} timings.", "Hover to play."),
                f'<button class="cta" onclick="document.body.classList.toggle(\'playall\')">Play all <i>→</i></button><div class="mos">{"".join(rows)}</div>'))

    # ---- interaction states (web)
    if ss and (ss["focus_rules"] or ss["hover_colors"] or ss["disabled"]):
        rings = "".join(f'<div class="ring"><button class="rdemo" tabindex="-1" style="{e(k)}">Aa</button><code>{e(k)}</code><span>×{c}</span></div>' for k, c in ss["rings"])
        hov = "".join(f'<div class="mini"><div class="chip check"><i style="background:{e(k.split(" @")[0])};opacity:{k.split(" @")[1] if " @" in k else 1}"></i></div><code>{e(k)}</code><span>×{c}</span></div>' for k, c in ss["hover_colors"][:40])
        dis = ", ".join(f"<code>{e(str(k))}</code> ×{c}" for k, c in ss["disabled"])
        fails = "".join(f"<li><code>{e(r['view'])}</code> <span class=dim>{e(file_of(r))}</span></li>" for r in ss["removed"])
        weak = "".join(f"<li><code>{e(r['ring'])}</code> {r['ratio']}:1 <span class=dim>{e(file_of(r))}</span></li>" for r in ss["weak"])
        bench = (f'<p class="bench"><span class="pill ask">Recommended</span><span>One focus style, at least 3:1 against what it sits on, wherever the outline is removed (WCAG 2.4.7, 1.4.11)</span>'
                 f'<span class="dim">You have {len(ss["rings"])}.</span><span><b>{len(ss["removed"]) + len(ss["global_kill"])} removed with nothing in place, {len(ss["weak"])} too faint.</b></span></p>')
        sec.append(("states", "States", (f"{len(ss['rings'])} focus styles.", f"{len(ss['hover_only'])} have hover but no focus style." if ss["hover_only"] else "Every hover has a focus style."),
                    bench
                    + (f'<h3>Focus removed <em>{len(ss["removed"])}</em></h3><p class="note">The outline is switched off and nothing replaces it: a keyboard user can\'t see where they are.</p><ul class="notes">{fails}</ul>' if fails else "")
                    + (f'<h3>Too faint <em>{len(ss["weak"])}</em></h3><ul class="notes">{weak}</ul>' if weak else "")
                    + (f'<h3>Focus styles <em>{len(ss["rings"])}</em></h3><p class="note">Each one drawn on a sample. Pick one and use it everywhere.</p><div class="rings">{rings}</div>' if rings else "")
                    + (f'<h3>Hover only <em>{len(ss["hover_only"])}</em></h3><p class="note">These change on hover but have no focus style of their own, so they fall back on the browser\'s default ring: keyboard users get a different cue from mouse users.</p><p class="dim">' + e(", ".join(ss["hover_only"][:60])) + (" …" if len(ss["hover_only"]) > 60 else "") + "</p>" if ss["hover_only"] else "")
                    + (f'<h3>Hover colours <em>{len(ss["hover_colors"])}</em></h3><div class="minis">{hov}</div>' if hov else "")
                    + (f'<h3>Disabled</h3><p>{dis}. One look for disabled, used everywhere, reads as one state.</p>' if dis else "")))

    # ---- breakpoints (web)
    bp = Counter(r["value"] for r in data.get("breakpoints", []))
    if bp:
        mxb = max(bp)
        rows = "".join(f'<div class="bar"><b>{fmt(v)}</b><div><i style="width:{v / mxb * 100:.0f}%"></i></div><span>×{c}</span></div>' for v, c in sorted(bp.items()))
        sec.append(("breakpoints", "Breakpoints", (f"{len(bp)} widths.", "Most sites need three or four."),
                    f'<p class="note">Widths in px from <code>@media</code> queries, min- and max-width together.</p><div class="bars">{rows}</div>'))

    # ---- the project's own pages (design-system.json "pages"), after the foundations
    for page in (system or {}).get("pages", []):
        sec.append(page_html(page, root, out, e))

    # ---- components
    comp_nav, comp_pages = [], ""
    comps = [c for c in data.get("components", []) if not c["screen"]]
    if comps:
        cfg = (system or {}).get("components", {})
        fams = [(k, v) for k, v in cfg.items() if isinstance(v, dict)]
        listed = {m for _, v in fams for m in v.get("members", [])}
        # Unlisted components go under Other, except those in folders the system sets outside it (*/Motion/*):
        # they're shown where they belong (an Illustration page), or not at all. Listed in a family, they still show.
        outside = [g for g in (system or {}).get("exceptions", []) + (system or {}).get("hidden", []) if ":" not in g]
        other = [c["name"] for c in comps if c["name"] not in listed and not any(fnmatch.fnmatch(c["file"], g) for g in outside)]
        if other:
            fams.append(("Other" if fams else "Components", {"members": other}))
        by = {c["name"]: c for c in comps}
        has_panel = {m for _, v in fams for m in v.get("members", [])}  # the ones with a panel to open

        fam_of = {}
        for fam, v in fams:
            for m in v.get("members", []):
                fam_of.setdefault(m, fam)
        shots_dir = os.path.join(out, "components")

        def shots(name):
            """The main picture, then extra examples (Name--what-it-shows.png) in the order they were taken."""
            main = os.path.join(shots_dir, name + ".png")
            extra = sorted(glob.glob(os.path.join(shots_dir, glob.escape(name) + "--*.png")), key=os.path.getmtime)
            return ([main] if os.path.exists(main) else []) + extra

        def caption(path, name):
            stem = os.path.basename(path)[:-4]
            return stem.split("--", 1)[1].replace("-", " ").capitalize() if "--" in stem else "Default"

        def pic(path, cls):
            src = "components/" + os.path.basename(path)
            return f'<img class="{cls}" src="{e(src)}" alt="" loading="lazy" width="{png_size(path)[0] / 3:.0f}">'

        def tile(c):
            ps = shots(c["name"])
            # No picture: how to use it, from its own code, rather than an empty frame.
            inner = pic(ps[0], "") if ps else f'<pre class="ctcode"><code>{e(usage_snippet(c, platform))}</code></pre>'
            more = f'<span>{len(ps)} examples</span>' if len(ps) > 1 else (f'<span>{e(c["kind"])}</span>' if not ps else "")
            flag = '<span class="pill drift">unused</span>' if c["uses"] == 0 else ""
            return (f'<a class="ct" href="#c-{e(c["name"])}" data-c="{e(c["name"])}"><div class="ctpic">{inner}</div>'
                    f'<div class="ctn"><b>{e(c["name"])}</b>{flag}{more}</div></a>')

        def link(n):
            return f'<a href="#c-{e(n)}" data-c="{e(n)}">{e(n)}</a>' if n in by and n in has_panel else e(n)

        def detail(c):
            ps = shots(c["name"])
            hero = f'<div class="cdhero">{pic(ps[0], "")}</div>' if ps else ""
            ex = "".join(f'<figure><div class="cdpic">{pic(p_, "")}</div><figcaption>{e(caption(p_, c["name"]))}</figcaption></figure>' for p_ in ps[1:])
            var = "".join(f'<p class="cv"><b>{e(v["enum"])}</b> {"".join(f"<i>{e(x)}</i>" for x in v["cases"])}</p>' for v in c["variants"])
            rows = "".join(f'<tr><td><code>{e(x["name"])}</code></td><td>{e(x["type"])}</td><td>{e(x["default"]) or ("–" if c.get("tag") else "required")}</td></tr>' for x in c["params"])
            tk = "".join(f"<i>{e(t.split('.', 1)[1])}</i>" for t in c["tokens"])
            # Web components: slots, parts and CSS custom properties are part of what it takes.
            api = lambda xs, dflt=False: '<table class="cdt">' + "".join(
                f'<tr><td><code>{e(x["name"])}</code></td>' + (f'<td>{e(x["default"]) or "–"}</td>' if dflt else "") + f'<td>{e(x["doc"])}</td></tr>' for x in xs) + '</table>'
            used = ", ".join(link(n) for n in c["used_in"]) or "nothing yet"
            blocks = [("Examples", f'<div class="cdex">{ex}</div>')] if ex else []
            blocks.append(("Usage", f'<pre class="ctcode"><code>{e(usage_snippet(c, platform))}</code></pre>'))
            if rows:
                blocks.append(("Properties", f'<table class="cdt"><tr><th>Name</th><th>Type</th><th>Default</th></tr>{rows}</table>'))
            if var:
                blocks.append(("Variants", var))
            for key, label, dflt in (("slots", "Slots", False), ("parts", "Parts", False), ("css_props", "Theming hooks", True)):
                if c.get(key):
                    blocks.append((label, api(c[key], dflt)))
            if tk:
                blocks.append(("Tokens", f'<p class="ctk">{tk}</p>'))
            blocks.append(("Anatomy", (f'<p>Built from {", ".join(link(n) for n in c["built_from"])}.</p>' if c["built_from"] else "")
                           + f'<p>Used in {used} · ×{c["uses"]}</p><p class="cm">' + (f'<code>&lt;{e(c["tag"])}&gt;</code> ' if c.get("tag") else "")
                           + f'<code>{e(c["file"])}:{c["line"]}</code></p>'))
            body_ = "".join(f'<div class="cdb"><h4>{e(h)}</h4><div>{b_}</div></div>' for h, b_ in blocks)
            pills = f'<span class="pill ask">{e(c["kind"])}</span>' + (' <span class="pill drift">unused</span>' if c["uses"] == 0 else "")
            return (f'<article class="cd" data-c="{e(c["name"])}" hidden><p class="cdk">{e(fam_of.get(c["name"], "Components"))}</p>'
                    f'<h3>{e(c["name"])}</h3><div class="cdpills">{pills}</div>'
                    + (f'<p class="cdoc">{e(c["doc"])}</p>' if c["doc"] else "") + hero + body_ + '</article>')

        html_c, shown, comp_nav, details = "", 0, [], []
        pictured, table_c = 0, ""

        def row(c):
            ins = [p["name"] for p in c.get("params", [])]
            takes = (", ".join(ins[:4]) + (f" +{len(ins) - 4}" if len(ins) > 4 else "")) if ins else "—"
            used = '<span class="pill drift">unused</span>' if c["uses"] == 0 else f'×{c["uses"]}'
            # The first sentence only: the full description is on the component's page.
            doc = re.sub(rf"^{re.escape(c['name'])}(?: component)?\s*[:\-–—]?\s*", "", c["doc"] or "", flags=re.I)
            doc = re.split(r"(?<=[.!?])\s|\s[-–—]\s|:\s", doc, maxsplit=1)[0].strip()
            doc = doc if len(doc) <= 120 else doc[:117].rsplit(" ", 1)[0] + "…"
            return (f'<tr><td><a href="#c-{e(c["name"])}" data-c="{e(c["name"])}">{e(c["name"])}</a></td>'
                    f'<td>{e(doc) if doc else "<span class=dim>No description</span>"}</td>'
                    f'<td><code>{e(takes)}</code></td><td>{used}</td></tr>')
        for fam, v in fams:
            members = [by[m] for m in v.get("members", []) if m in by]
            if not members:
                continue
            shown += len(members)
            pictured += sum(1 for c in members if shots(c["name"]))
            fid = "f-" + re.sub(r"[^a-z0-9]+", "-", fam.lower()).strip("-")
            comp_nav.append((fid, fam, [c["name"] for c in members]))
            details += [detail(c) for c in members]
            note = f'<p class="note">{e(v["note"])}</p>' if v.get("note") else ""
            if v.get("collapsed"):
                rows = "".join(f'<li><a href="#c-{e(c["name"])}" data-c="{e(c["name"])}"><b>{e(c["name"])}</b><span>{e(c["doc"][:110])}</span><code>×{c["uses"]}</code></a></li>' for c in members)
                inner = f'<ul class="clist">{rows}</ul>'
            else:
                inner = f'<div class="cts">{"".join(tile(c) for c in members)}</div>'
            html_c += f'<div class="fam" id="{fid}"><h3>{e(fam)} <em>{len(members)}</em></h3>{note}{inner}</div>'
            table_c += (f'<div class="fam" id="{fid}"><h3>{e(fam)} <em>{len(members)}</em></h3>{note}<table class="ctab">'
                        '<tr><th>Component</th><th>What it\'s for</th><th>Takes</th><th>Used</th></tr>'
                        + "".join(row(c) for c in members) + '</table></div>')
        screens = sorted({c["name"] for c in data.get("components", []) if c["screen"]})
        if screens:
            html_c += f'<h3>Screens <em>{len(screens)}</em></h3><p class="note">Built from the components above: {e(", ".join(screens))}.</p>'
        shown_c = [by[m] for _, v in fams for m in v.get("members", []) if m in by]
        cf = component_findings(list({c["name"]: c for c in shown_c}.values()), fams, e, platform)
        once = sum(1 for c in shown_c if c["uses"] == 1)
        bench_c = (f'<p class="bench" style="margin:0 0 40px"><span class="pill ask">Good practice</span><span>Each component used, documented in a line, '
                   f'a handful of inputs, variants as one choice rather than many switches, and in a family people can browse.</span>'
                   f'<span class="dim">{once} of {shown} are used once: fine for one-off screens, worth folding in if they never grow.</span></p>')
        audit_c = bench_c + (f'<h3>Health check <em>{len(cf)}</em></h3><ul class="findings">'
                             + "".join(f'<li><span class="pill {t}">{e(k)}</span><p>{v}</p></li>' for k, v, t in cf) + '</ul>' if cf else "")
        if not pictured:
            # Until they're photographed, a grid of blank cards helps nobody: a table to read against the audit,
            # each row opening the component's page, and how to add pictures so the table becomes cards.
            html_c = audit_c + table_c + gallery_hint(platform, e, shown)
        else:
            note = (f'<p class="note">{pictured} of {shown} have a picture. Ask Claude to add the rest to your component gallery; '
                    'helpers and styles never need one.</p>') if pictured < shown else ""
            html_c = note + audit_c + html_c
        # Each component's own page: opens in place of the grid, like a library's component page.
        comp_pages = "" if not details else ('<div class="sheet" id="sheet" hidden><div class="panel">'
                      '<a class="back" href="#components" data-close>← All components</a>' + "".join(details) + '</div></div>')
        sec.append(("components", "Components", (f"{shown} components.", "Tap one for its examples and what it takes.") if pictured
                    else (f"{shown} components found.", "Tap one for what it takes and where it's used."), html_c))
    else:
        what = ("SwiftUI views, button styles and modifiers" if platform == "ios"
                else "React components and web components (custom elements); Vue and Svelte aren't read yet")
        sec.append(("components", "Components", ("No components yet.", "Nothing reusable was found."),
                    f'<div class="empty"><p>The skill looks for {e(what)}. When it finds them, each one shows here with what it takes, '
                    'its variants and where it\'s used.</p></div>'))

    sec = [(k, t, kick, h + contrast_html) if k == "colour" else (k, t, kick, h) for k, t, kick, h in sec]

    # ---- what good looks like, at the top of each foundation
    text_cnt = Counter(r["size"] for r in fonts if isinstance(r["size"], float) and not r.get("icon") and not r.get("emoji"))
    sh_cnt = Counter((r["value"], r.get("color")) for r in data.get("shadows", []))
    grid = sum(c for v, c in sp.items() if v % 4 == 0) / max(1, sum(sp.values()))
    dec = (system or {}).get("decisions", {})
    benches = {"type": bench_html("type", text_cnt, decision=dec.get("type")),
               "spacing": bench_html("spacing", sp, f" {grid:.0%} on the 4pt grid; aim for 90%." if sp else "", dec.get("spacing")),
               "shape": bench_html("shape", rd, decision=dec.get("shape")),
               "elevation": bench_html("elevation", sh_cnt, decision=dec.get("elevation")) if sh_cnt else "",
               "opacity": bench_html("opacity", op, decision=dec.get("opacity")) if op else ""}
    if data.get("breakpoints"):
        benches["breakpoints"] = bench_html("breakpoints", Counter(r["value"] for r in data["breakpoints"]), decision=dec.get("breakpoints"))
    sec = [(k, t, kick, (benches.get(k, "") + h) if isinstance(h, str) else h) for k, t, kick, h in sec]

    # ---- page
    word = brand.get("wordmark") or ([w for w in project.split()][:2] if site else [w.upper() for w in project.split()][:2]) or [project]
    mark = brand.get("mark", "")
    lockup = "".join(f'<span>{e(w)}{f"<sup>{e(mark)}</sup>" if i == len(word) - 1 and mark else ""}</span>' for i, w in enumerate(word))
    # Two views, like a component library: Design (the foundations) and Components
    # (everything built from them). A switch at the top of the menu changes view; the
    # menu below it lists only that view's pages.
    has_c = True  # Components always has a view, even if only to say how to fill it
    dsec = [x for x in sec if x[0] != "components"]
    num = {k: i for i, (k, *_) in enumerate(dsec, 1)}
    # The same small list as Components: quicker to scan than big buttons. Section numbers stay on the page.
    nav_d = "".join(f'<a class="fl" href="#{k}" data-k="{k}">{e(t)}</a>' for k, t, *_ in dsec)
    nav_c = '<a class="fl" href="#components" data-k="components">Overview</a>' + "".join(
        f'<div class="ng"><a href="#{k}" data-k="{k}">{e(t)}</a></div>'
        + "".join(f'<a class="fl" href="#c-{e(n)}" data-c="{e(n)}">{e(n)}</a>' for n in names)
        for k, t, names in comp_nav)
    # Design and Components stacked, each with its own menu that opens and closes.
    group = lambda v, label, href, items: (f'<div class="grp" data-view="{v}"><a class="gh" href="{href}" data-view="{v}" aria-expanded="false">'
                                           f'{label}<i aria-hidden="true"></i></a><div class="nv" data-view="{v}">{items}</div></div>')
    nav = group("design", "Design", "#overview", nav_d) + group("components", "Components", "#components", nav_c)
    head = lambda k, t, a_, b_, n: (f'<header>{f"""<em class="num">{n:02d}</em>""" if n else ""}<h2>{e(t)}</h2>'
                                   f'<p class="kicker">{e(a_)}<br><span>{e(b_)}</span></p></header>')
    body = '<div class="view" data-view="design">' + "".join(
        f'<section id="{k}">{head(k, t, a_, b_, num[k])}{c}</section>' for k, t, (a_, b_), c in dsec) + '</div>'
    if has_c:
        body += '<div class="view" data-view="components" hidden>' + "".join(
            f'<section id="{k}">{head(k, t, a_, b_, 0)}{c}</section>' for k, t, (a_, b_), c in sec if k == "components") + comp_pages + '</div>'
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(project)} · Design system audit</title>{web_links}<style>{css_faces}
:root{{--dark:{T['dark']};--light:{T['light']};--acc:{T['accent']};--acc2:{T['accent2']};--glow:{T['glow']};
--d:{f_display};--ed:{f_edit};--line:color-mix(in srgb,var(--light) 14%,transparent);--soft:color-mix(in srgb,var(--light) 62%,transparent);
--card:color-mix(in srgb,var(--light) 5%,var(--dark))}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth;scroll-padding-top:24px}}
body{{margin:0;background:var(--dark);color:var(--light);font:15px/1.55 -apple-system,'SF Pro Text',system-ui,sans-serif;-webkit-font-smoothing:antialiased}}
code{{font:12px/1.4 ui-monospace,'SF Mono',Menlo,monospace;color:var(--soft)}}.dim{{color:var(--soft)}}
/* layout */
.wrap{{display:grid;grid-template-columns:250px 1fr}}
nav{{position:sticky;top:0;height:100vh;padding:40px 28px;border-right:1px solid var(--line);display:flex;flex-direction:column;gap:4px}}
nav .logo{{display:block;max-width:100%;max-height:72px;width:auto;height:auto;object-fit:contain;object-position:left;margin-bottom:36px}}
nav .wm{{font:400 30px/1.02 var(--d);letter-spacing:0;margin-bottom:36px;white-space:nowrap}}nav .wm sup{{font-size:.4em;vertical-align:1.1em;margin-left:2px}}nav .wm span{{display:block}}
nav .sub{{font:italic 20px/1 var(--ed);color:var(--acc);margin-bottom:36px}}
nav a{{display:flex;align-items:baseline;gap:12px;color:var(--light);text-decoration:none;font:400 19px/1 var(--d);text-transform:uppercase;letter-spacing:.01em;padding:10px 16px;border-radius:999px;transition:none}}
nav a em{{font:italic 15px var(--ed);color:var(--soft)}}nav a:hover{{color:var(--acc)}}
nav a.on{{background:var(--acc);color:var(--dark);outline:1px dashed color-mix(in srgb,var(--dark) 85%,transparent);outline-offset:-4px}}nav a.on em{{color:var(--dark)}}
nav .soon{{margin-top:auto;font:italic 17px var(--ed);color:var(--soft)}}
nav{{overflow-y:auto}}.nv{{display:flex;flex-direction:column;gap:4px}}.view[hidden]{{display:none}}
.grp{{display:flex;flex-direction:column;gap:4px;margin-bottom:10px}}
nav a.gh{{justify-content:space-between;align-items:center;font-size:22px;padding:10px 16px;border-radius:0;border-bottom:1px solid var(--line);margin-bottom:6px}}
nav a.gh i{{flex:none;width:9px;height:9px;border-right:2px solid currentColor;border-bottom:2px solid currentColor;transform:rotate(-45deg);transition:transform .2s;margin-right:4px}}
nav a.gh[aria-expanded="true"] i{{transform:rotate(45deg)}}nav a.gh:not(.cur){{opacity:.55}}nav a.gh:hover{{opacity:1}}nav a.gh.on{{background:none;outline:none}}
.grp:not(.open) .nv{{display:none}}
.chip.steps{{display:flex}}.chip.steps i{{position:static;flex:1;height:100%}}
.ctcode{{margin:0;padding:18px;white-space:pre-wrap;word-break:break-word;text-align:left;width:100%}}.ctcode code{{font-size:13px;color:var(--light)}}
.empty{{padding:28px 32px;border:1px dashed var(--line);border-radius:20px;margin-bottom:40px}}.empty h3{{margin-top:0}}
.empty ol{{padding-left:20px}}.empty li{{margin:10px 0}}.empty .ask{{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:6px 0;padding:10px 14px;border-radius:12px;background:var(--card);color:var(--light);font-size:14px}}
nav .ng{{margin:18px 0 2px}}nav .ng a{{font:600 11px/1 system-ui;letter-spacing:.14em;color:var(--soft);padding:6px 16px}}nav .ng a.on{{background:none;color:var(--acc);outline:none}}
nav a.fl{{font:400 15px/1.1 -apple-system,system-ui,sans-serif;text-transform:none;letter-spacing:0;padding:6px 16px 6px 28px;color:var(--soft)}}nav a.fl:hover{{color:var(--acc)}}
main{{padding:0 72px 72px;min-width:0}}section:first-child{{padding-top:72px}}
section{{padding:96px 0;border-bottom:1px solid var(--line)}}
header{{display:grid;grid-template-columns:auto 1fr;column-gap:28px;align-items:end;margin-bottom:56px}}
.num{{font:italic 400 40px/1 var(--ed);color:var(--acc);grid-row:1}}
h2{{margin:0;font:400 clamp(40px,4.4vw,64px)/.95 var(--d);text-transform:uppercase;letter-spacing:-.02em}}
.kicker{{grid-column:1/-1;margin:26px 0 0;font:italic 400 32px/1.15 var(--ed)}}.kicker span{{color:var(--acc)}}
h3{{display:flex;align-items:baseline;gap:12px;margin:64px 0 18px;font:400 24px/1 var(--d);text-transform:uppercase;letter-spacing:.02em}}
h3 em{{font:italic 20px var(--ed);color:var(--acc)}}.note{{max-width:620px;color:var(--soft);margin:-6px 0 22px}}
.pill{{display:inline-block;font:600 10.5px/1 -apple-system,system-ui;letter-spacing:.08em;text-transform:uppercase;padding:6px 11px;border-radius:999px;white-space:nowrap}}
.pill.drift{{background:var(--acc);color:var(--dark);outline:1px dashed color-mix(in srgb,var(--dark) 85%,transparent);outline-offset:-3px}}
.pill.warn{{background:var(--light);color:var(--dark)}}.pill.ask{{border:1px dashed var(--acc);color:var(--acc)}}
/* overview */
.tiles{{display:grid;grid-template-columns:repeat(6,1fr);gap:12px}}.tile{{background:var(--card);border-radius:22px;padding:26px 22px 22px}}
.tile b{{display:block;font:400 64px/.9 var(--d);color:var(--acc)}}.tile span{{display:block;margin-top:10px;font:italic 18px/1.1 var(--ed);color:var(--soft)}}
.findings{{list-style:none;margin:0;padding:0}}.findings li{{display:grid;grid-template-columns:170px 1fr;gap:20px;align-items:baseline;padding:16px 0;border-bottom:1px solid var(--line)}}.findings p{{margin:0}}
/* colour */
.swatches{{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:16px}}
.swatch{{background:var(--card);border-radius:24px;overflow:hidden}}.swatch .chip{{height:200px;box-shadow:inset 0 0 0 1px var(--line);border-radius:24px 24px 0 0}}
.swatch .meta{{padding:16px 18px 18px;display:flex;flex-direction:column;gap:3px}}.swatch .doc{{margin:8px 0 0;font:italic 17px/1.25 var(--ed);color:var(--light)}}
.effects{{display:flex;flex-direction:column;gap:16px}}.effect{{display:grid;grid-template-columns:auto 1fr;gap:28px;align-items:center;border:1px dashed var(--line);border-radius:28px;padding:16px}}
.effect-sw{{display:grid;grid-template-columns:repeat(var(--n),200px);gap:12px}}.effect-sw .chip{{height:150px}}
.effect .rule p{{margin:12px 0 0;max-width:560px}}.effect .rule>p:first-of-type{{font:italic 24px/1.25 var(--ed)}}.swatch b{{font:400 26px/1 var(--d);text-transform:uppercase}}.swatch span{{color:var(--soft);font-size:13px}}.swatch .pill{{margin:8px 6px 0 0}}
.minis{{display:grid;grid-template-columns:repeat(auto-fill,minmax(118px,1fr));gap:14px}}.mini{{display:flex;flex-direction:column;gap:2px;font-size:12px}}.mini span{{color:var(--soft)}}
.mini .chip{{height:72px;border-radius:16px;overflow:hidden;margin-bottom:8px}}
.minis.fns{{grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:22px 16px}}.mini.fn b{{font:400 18px/1.1 var(--d);text-transform:uppercase;margin-bottom:2px}}.mini.fn span{{font:italic 15px/1.25 var(--ed);color:var(--soft);margin-top:4px}}.mini .chip i{{display:block;height:100%}}
.check{{background:repeating-conic-gradient(color-mix(in srgb,var(--light) 10%,var(--dark)) 0 25%,var(--dark) 0 50%) 0 0/14px 14px}}
/* type */
.cols{{display:flex;align-items:flex-end;gap:6px;height:180px;padding-bottom:26px;margin-bottom:10px}}.col{{flex:1;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;position:relative}}
.col i{{width:100%;background:var(--acc);border-radius:8px 8px 3px 3px;min-height:4px}}.col b{{position:absolute;bottom:-24px;font:italic 400 16px var(--ed);color:var(--soft)}}
.spec{{display:grid;grid-template-columns:150px 1fr 170px;gap:24px;align-items:baseline;padding:14px 0;border-bottom:1px solid var(--line)}}
.sz b{{font:400 28px/1 var(--d);color:var(--acc);margin-right:8px}}.sz span{{font-size:12px;color:var(--soft)}}.sz .pill{{margin-top:6px}}
.txt{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.2}}.eg{{display:flex;flex-direction:column;gap:8px;min-width:0}}
.syms{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:14px}}.sym{{background:var(--card);border-radius:20px;padding:22px 16px 16px;display:flex;flex-direction:column;gap:4px}}
.sym .glyph{{height:56px;display:flex;align-items:center;margin-bottom:12px}}.sym img{{height:auto}}.sym .glyph span{{font-size:36px}}.sym span{{font-size:12px;color:var(--soft)}}
.iszs{{display:flex;flex-wrap:wrap;gap:12px}}.isz{{background:var(--card);border-radius:20px;padding:20px 22px;min-width:180px}}.isz b{{font:400 44px/1 var(--d);color:var(--acc)}}.isz span{{display:block;margin-top:8px;font:italic 18px var(--ed)}}.isz p{{margin:6px 0 0;font-size:12px;color:var(--soft)}}
.ics{{flex-direction:row;flex-wrap:wrap;gap:26px;align-items:flex-end}}.ic{{display:inline-flex;flex-direction:column;align-items:center;gap:8px;line-height:1}}.ic code{{font-size:10.5px}}.wh{{font-size:11px;color:var(--soft);text-align:right}}
/* spacing */
.bars{{display:flex;flex-direction:column;gap:7px}}.bar{{display:grid;grid-template-columns:44px 310px 46px auto;gap:14px;align-items:center}}
.bar b{{font:400 20px/1 var(--d);text-align:right}}.bar i{{display:block;height:18px;min-width:3px;background:var(--acc);border-radius:999px}}.bar span{{color:var(--soft);font-size:12px}}.bar .pill{{justify-self:start}}
/* shape */
.rads{{display:flex;flex-wrap:wrap;gap:30px}}.rad{{display:flex;flex-direction:column;align-items:center;gap:6px}}.rad div{{width:120px;height:120px;border:1.5px solid var(--light);background:var(--card)}}
.rad b{{font:400 24px/1 var(--d)}}.rad span{{font-size:12px;color:var(--soft)}}
/* elevation */
.plate{{background:var(--light);color:var(--dark);border-radius:32px;padding:44px;display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:36px 28px}}
.plate code,.plate .dim{{color:color-mix(in srgb,var(--dark) 60%,transparent)}}.el{{display:flex;flex-direction:column;gap:3px;font-size:12px}}.el .eln{{font:400 22px/1 var(--d);text-transform:uppercase;margin-bottom:4px}}.el div{{height:120px;background:#fff;border-radius:22px;margin-bottom:16px}}
/* opacity */
.ops{{display:grid;grid-template-columns:repeat(auto-fill,minmax(92px,1fr));gap:16px}}.op{{display:flex;flex-direction:column;align-items:flex-start;gap:3px}}
.op div{{width:100%;height:76px;border-radius:18px;border:1px solid var(--line);overflow:hidden}}.op i{{display:block;height:100%;background:var(--acc)}}.op b{{font:400 20px/1 var(--d);margin-top:6px}}.op span{{font-size:12px;color:var(--soft)}}
/* motion */
.cta{{display:inline-flex;align-items:center;gap:18px;background:var(--acc);color:var(--dark);border:0;border-radius:999px;padding:8px 8px 8px 26px;font:400 22px/1 var(--d);text-transform:uppercase;cursor:pointer;
outline:1px dashed color-mix(in srgb,var(--dark) 85%,transparent);outline-offset:-4px;margin-bottom:24px}}.cta i{{display:grid;place-items:center;width:42px;height:42px;border-radius:50%;background:var(--dark);color:var(--acc);font-style:normal;font-family:system-ui}}
.cta:active{{opacity:.72;transform:scale(.97)}}
.mo{{display:grid;grid-template-columns:330px 46px 1fr;gap:18px;align-items:center;padding:12px 0;border-bottom:1px solid var(--line)}}.mo code{{color:var(--light)}}.mo span{{color:var(--soft);font-size:12px}}
.track{{position:relative;height:22px}}.track:before{{content:"";position:absolute;left:0;right:0;top:10px;border-top:1px dashed var(--line)}}
.track i{{position:absolute;left:0;top:1px;width:20px;height:20px;border-radius:50%;background:var(--acc);transition:left var(--d) var(--e)}}.mo:hover .track i,.playall .track i{{left:calc(100% - 20px)}}
/* project pages (design-system.json "pages") */
.ilrules{{background:var(--card);border-radius:24px;padding:26px 30px;margin:8px 0 12px}}.ilrules h3{{margin:0 0 12px}}.ilrules ol{{margin:0;padding-left:20px;display:grid;gap:8px}}.ilrules li{{font:italic 18px/1.35 var(--ed)}}
.ilset{{margin-top:56px}}.ilh{{display:flex;align-items:baseline;justify-content:space-between;gap:16px;flex-wrap:wrap}}.ilh h3{{margin:0 0 8px}}
.ils{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:20px;margin-top:14px}}.ils figure{{margin:0}}
.ilpic{{aspect-ratio:1;border-radius:24px;border:1px solid var(--line);display:grid;place-items:center;padding:22px;background:radial-gradient(circle at 50% 40%,color-mix(in srgb,var(--light) 7%,var(--dark)),var(--dark) 70%)}}
.ilpic{{position:relative}}.ilpic img{{position:absolute;inset:22px;width:calc(100% - 44px);height:calc(100% - 44px);object-fit:contain}}.ils figcaption{{margin-top:8px;font-size:12px;color:var(--soft)}}.ils figcaption b{{color:var(--light);font-weight:600;margin-right:4px}}
/* components: one shape for every tile, details in a sheet */
.fam{{scroll-margin-top:24px}}.cts{{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:28px 20px}}
.ct{{color:inherit;text-decoration:none;display:flex;flex-direction:column;gap:12px}}
.ctpic{{aspect-ratio:4/3;border-radius:24px;background:var(--dark);border:1px solid var(--line);display:grid;place-items:center;padding:14px;overflow:hidden;transition:border-color .2s}}
.ctpic{{position:relative}}.ctpic img{{position:absolute;inset:14px;margin:auto;max-width:calc(100% - 28px);max-height:calc(100% - 28px);height:auto;object-fit:contain}}.ctnone{{font:400 20px var(--d);color:var(--soft)}}
.ct:hover .ctpic{{border-color:var(--acc)}}.ct:hover b{{color:var(--acc)}}
.ctn{{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px}}.ctn b{{font:400 19px/1 var(--d)}}.ctn>span:not(.pill){{font:italic 15px var(--ed);color:var(--soft)}}
.copy{{flex:none;display:grid;place-items:center;width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--soft);cursor:pointer}}.copy:hover{{color:var(--acc)}}.copy.done{{color:var(--acc)}}
.ctab{{width:100%;border-collapse:collapse;margin:8px 0 48px;font-size:14px}}.ctab th{{text-align:left;font-weight:500;color:var(--soft);font-size:12px;letter-spacing:.06em;text-transform:uppercase;padding:0 16px 10px 0;border-bottom:1px solid var(--line)}}
.ctab td{{padding:12px 16px 12px 0;border-bottom:1px solid var(--line);vertical-align:top}}.ctab td:first-child{{width:26%}}.ctab td:nth-child(3){{width:24%}}.ctab td:last-child{{width:70px;padding-right:0;white-space:nowrap}}
.ctab a{{font:400 17px/1.2 var(--d);color:inherit;text-decoration:none}}.ctab a:hover{{color:var(--acc)}}.ctab code{{font-size:12px;color:var(--soft);overflow-wrap:anywhere}}
.clist{{list-style:none;margin:0;padding:0}}.clist a{{display:grid;grid-template-columns:240px 1fr 50px;gap:18px;padding:10px 0;border-bottom:1px solid var(--line);align-items:baseline;color:inherit;text-decoration:none}}
.clist b{{font:400 17px/1 var(--d)}}.clist span{{font:italic 16px/1.3 var(--ed);color:var(--soft)}}.clist a:hover b{{color:var(--acc)}}
.sheet[hidden]{{display:none}}.panel{{padding:64px 0 40px;max-width:1040px}}
.back{{display:inline-block;margin-bottom:40px;color:var(--soft);text-decoration:none;font:italic 18px var(--ed)}}.back:hover{{color:var(--acc)}}
nav a.fl.on{{background:none;outline:none;color:var(--acc)}}.nv a.fl[data-k]{{padding-left:16px}}
.cd h3{{margin:6px 0 14px;font:400 clamp(32px,4vw,52px)/1 var(--d);text-transform:none;letter-spacing:-.01em}}.cdk{{margin:0;font:italic 18px var(--ed);color:var(--acc)}}
.cdpills{{display:flex;gap:8px;margin-bottom:16px}}.cd .cdoc{{font:italic 22px/1.3 var(--ed);max-width:640px;margin:0 0 28px}}
.cdhero{{border-radius:28px;border:1px solid var(--line);display:grid;place-items:center;padding:28px;min-height:260px}}.cdhero img,.cdpic img{{max-width:100%;height:auto;display:block}}
.cdb{{display:grid;grid-template-columns:160px 1fr;gap:24px;padding:28px 0;border-bottom:1px solid var(--line)}}.cdb h4{{margin:0;font:400 18px/1.2 var(--d);text-transform:uppercase;letter-spacing:.02em}}.cdb p{{margin:0 0 6px}}
.cdb a{{color:var(--acc)}}.cdex{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:20px}}.cdex figure{{margin:0}}
.cdpic{{aspect-ratio:4/3;border-radius:20px;border:1px solid var(--line);display:grid;place-items:center;padding:12px}}.cdpic{{position:relative}}.cdpic img{{position:absolute;inset:12px;margin:auto;max-width:calc(100% - 24px);max-height:calc(100% - 24px);height:auto;object-fit:contain}}
.cdex figcaption{{margin-top:8px;font:italic 16px var(--ed);color:var(--soft)}}
.cdt{{border-collapse:collapse;width:100%;font-size:13px}}.cdt th{{text-align:left;font-weight:600;color:var(--soft);font-size:11px;text-transform:uppercase;letter-spacing:.1em;padding:0 12px 8px 0}}.cdt td{{padding:9px 12px 9px 0;border-top:1px solid var(--line);vertical-align:top}}.cdt code{{color:var(--acc)}}
.cv{{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12px}}.cv b{{font-weight:600;margin-right:4px}}.cv i,.ctk i{{font-style:normal;border:1px solid var(--line);border-radius:999px;padding:3px 9px;font-size:11.5px}}
.cv i{{border-color:var(--acc);color:var(--acc)}}.ctk{{display:flex;flex-wrap:wrap;gap:5px}}.ctk i{{color:var(--soft)}}.cm{{font-size:12px;color:var(--soft)}}

@media(prefers-reduced-motion:reduce){{.track i{{transition:none}}}}
@media(max-width:1000px){{.effect{{grid-template-columns:1fr}}.effect-sw{{grid-template-columns:repeat(2,1fr)}}.wrap{{grid-template-columns:1fr}}nav{{position:static;height:auto;flex-direction:row;flex-wrap:wrap;padding:20px}}nav .wm,nav .sub,nav .soon{{display:none}}
main{{padding:0 20px 40px}}.tiles{{grid-template-columns:repeat(2,1fr)}}.spec{{grid-template-columns:1fr}}.wh{{text-align:left}}.bar{{grid-template-columns:36px 1fr 40px}}.bar .pill{{grid-column:2}}.mo{{grid-template-columns:1fr 40px}}.track{{grid-column:1/-1}}.nv{{flex-direction:row;flex-wrap:wrap}}.seg{{flex-basis:100%;margin-bottom:8px}}nav .ng{{margin:0}}nav a.fl{{display:none}}
.panel{{padding:40px 0}}.cdb{{grid-template-columns:1fr;gap:12px}}.clist a{{grid-template-columns:1fr 50px}}.clist span{{display:none}}}}
{site_css}</style></head><body>
<div class="wrap"><nav>{logo_html or f'<div class="wm">{lockup}</div>'}{nav}</nav>
<main>{body}</main></div>
<script>
document.querySelectorAll('.wm').forEach(w=>{{let s=parseFloat(getComputedStyle(w).fontSize);while(w.scrollWidth>w.clientWidth&&s>12){{s-=1;w.style.fontSize=s+'px'}}}});
document.querySelectorAll('.copy').forEach(b=>b.addEventListener('click',()=>{{const t=b.previousElementSibling.textContent;
  (navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).catch(()=>{{const r=document.createRange();r.selectNodeContents(b.previousElementSibling);const s=getSelection();s.removeAllRanges();s.addRange(r);document.execCommand('copy');s.removeAllRanges()}});
  b.classList.add('done');b.title='Copied';setTimeout(()=>{{b.classList.remove('done');b.title='Copy'}},1500)}}));
const links=[...document.querySelectorAll('nav .nv a[data-k]')];
const viewOf=h=>/^#(c-|f-|components)/.test(h)?'components':'design';
const grp=v=>document.querySelector(`.grp[data-view="${{v}}"]`);
const openGrp=(v,on)=>{{const g=grp(v);if(!g)return;g.classList.toggle('open',on);g.querySelector('.gh').setAttribute('aria-expanded',on)}};
const setView=v=>{{document.querySelectorAll('.view').forEach(x=>x.hidden=x.dataset.view!==v);
  document.querySelectorAll('nav a.gh').forEach(a=>a.classList.toggle('cur',a.dataset.view===v));openGrp(v,true)}};
document.querySelectorAll('nav a.gh').forEach(a=>a.addEventListener('click',ev=>{{const v=a.dataset.view;
  if(!document.querySelector(`.view[data-view="${{v}}"]`).hidden){{ev.preventDefault();ev.stopImmediatePropagation();openGrp(v,!grp(v).classList.contains('open'))}}}}));
setView(viewOf(location.hash));if(location.hash&&!location.hash.startsWith('#c-'))document.querySelector(location.hash)?.scrollIntoView();
document.addEventListener('click',ev=>{{const a=ev.target.closest('a[href^="#"]');if(!a||a.dataset.c)return;const h=a.getAttribute('href');const v=viewOf(h);
  if(document.querySelector(`.view[data-view="${{v}}"]`).hidden){{ev.preventDefault();setView(v);history.pushState(null,'',h);
    const t=a.dataset.view?null:document.querySelector(h);t?t.scrollIntoView():scrollTo(0,0)}}}});
window.addEventListener('popstate',()=>setView(viewOf(location.hash)));
const io=new IntersectionObserver(es=>es.forEach(x=>{{if(x.isIntersecting)links.forEach(a=>a.classList.toggle('on',a.dataset.k===x.target.id))}}),{{rootMargin:'-40% 0px -55% 0px'}});
document.querySelectorAll('section,.fam').forEach(s=>io.observe(s));
const sheet=document.getElementById('sheet');
if(sheet){{
  const show=n=>{{const a=sheet.querySelector(`.cd[data-c="${{CSS.escape(n)}}"]`);if(!a)return false;
    sheet.querySelectorAll('.cd').forEach(x=>x.hidden=x!==a);sheet.hidden=false;document.getElementById('components').hidden=true;
    document.querySelectorAll('nav a.fl[data-c]').forEach(l=>l.classList.toggle('on',l.dataset.c===n));scrollTo(0,0);return true}};
  const hide=()=>{{if(sheet.hidden)return;sheet.hidden=true;document.getElementById('components').hidden=false;document.querySelectorAll('nav a.fl[data-c].on').forEach(l=>l.classList.remove('on'))}};
  const fromHash=()=>{{if(location.hash.startsWith('#c-'))setView('components');const m=location.hash.match(/^#c-(.+)$/);m&&show(decodeURIComponent(m[1]))?0:hide()}};
  document.addEventListener('click',ev=>{{const a=ev.target.closest('a[data-c]');if(a){{ev.preventDefault();setView('components');if(show(a.dataset.c))history.pushState(null,'','#c-'+a.dataset.c);return}}
    const h=ev.target.closest('a[href^="#"]');if(h&&!sheet.hidden){{hide()}}}});
  document.addEventListener('keydown',ev=>{{if(ev.key==='Escape'&&!sheet.hidden){{hide();history.pushState(null,'','#components');scrollTo(0,0)}}}});
  window.addEventListener('popstate',fromHash);fromHash();
}}
</script></body></html>"""
    with open(os.path.join(out, "index.html"), "w") as fh:
        fh.write(page)

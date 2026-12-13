#!/usr/bin/env python3
"""Design system scanner for SwiftUI codebases.

  ds_swift.py extract <repo> --out <dir>
      Read-only. Inventories colours, type, spacing, radii, shadows, opacity
      and motion, plus any tokens the code already defines and how often
      they are used. Writes inventory.json and inventory.md to <dir>.

  ds_swift.py audit <repo> --tokens <design-system.json> [--base REF]
      Checks lines added since REF (default HEAD, working tree included)
      for values outside the approved system. Exit code 1 if anything is
      flagged.

Standard library only. Never writes inside <repo>.
"""
import argparse
import fnmatch
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict

SKIP_DIRS = {"build", ".build", "DerivedData", "Pods", "Carthage", ".git", "node_modules"}
SKIP_DIR_PATTERNS = ["*Tests", "*UITests", "*Tests*"]

NUM = r"-?\d+(?:\.\d+)?"
SYSTEM_COLORS = ("white|black|gray|grey|red|orange|yellow|green|mint|teal|cyan|blue|indigo|"
                 "purple|pink|brown|clear|primary|secondary|accentColor")
COLOR_CONTEXT = r"(?:foregroundStyle|foregroundColor|background|fill|stroke|strokeBorder|tint|shadow\(color:|border)"


# ---------------------------------------------------------------- helpers

def safe_arith(expr):
    """Evaluate a numeric literal expression like '45.0 / 255.0'. None if not literal."""
    expr = expr.strip()
    if not expr or not re.fullmatch(r"[\d\s.+\-*/()]+", expr):
        return None
    try:
        return float(eval(expr, {"__builtins__": {}}, {}))  # literal arithmetic only
    except Exception:
        return None


def strip_comments(src):
    """Blank out // and /* */ comments, keeping line numbers and string contents."""
    out, i, n = [], 0, len(src)
    in_str = in_block = False
    while i < n:
        c = src[i]
        if in_block:
            if src.startswith("*/", i):
                in_block = False
                i += 2
                continue
            out.append("\n" if c == "\n" else " ")
        elif in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 1
            elif c == '"' or c == "\n":
                in_str = False
        elif src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        elif src.startswith("/*", i):
            in_block = True
            i += 2
            continue
        else:
            if c == '"':
                in_str = True
            out.append(c)
        i += 1
    return "".join(out)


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


def swift_files(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.endswith((".xcodeproj", ".xcassets"))
                   and not any(fnmatch.fnmatch(x, p) for p in SKIP_DIR_PATTERNS)]
        for f in files:
            if f.endswith(".swift"):
                yield os.path.join(d, f)


# ---------------------------------------------------------------- parsing

def parse_color_expr(expr):
    """Return (kind, value) for a colour expression, or None."""
    expr = expr.strip()
    m = re.match(r"(?:UI)?Color\(\s*red:(.+?),\s*green:(.+?),\s*blue:(.+?)(?:,\s*opacity:(.+?))?\)\s*$", expr, re.S)
    if m:
        vals = [safe_arith(v) for v in m.groups()[:3]]
        if None in vals:
            return ("computed", "Color(red:green:blue:) with variables")
        return ("literal", to_hex(*vals))
    m = re.match(r'Color\(\s*hex:\s*"#?([0-9A-Fa-f]{6})"', expr)
    if m:
        return ("literal", "#" + m.group(1).upper())
    m = re.match(r"Color\(\s*white:\s*(" + NUM + r")", expr)
    if m:
        w = float(m.group(1))
        return ("literal", to_hex(w, w, w))
    return None


def scan_file(path, rel, text, inv):
    def add(cat, line, value, snippet, **extra):
        rec = {"file": rel, "line": line, "value": value, "code": snippet.strip()[:160]}
        rec.update(extra)
        inv[cat].append(rec)

    lines = text.split("\n")
    snip = lambda ln: lines[ln - 1] if 0 < ln <= len(lines) else ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read().split("\n")

    def doc_above(ln):
        """The /// comment directly above a line: the code's own description of a token."""
        out, i = [], ln - 2
        while i >= 0 and raw[i].strip().startswith("///"):
            out.insert(0, raw[i].strip()[3:].strip())
            i -= 1
        return " ".join(out)

    # Token definitions (static lets / static funcs inside a named type).
    type_decls = [(m.start(), m.group(2)) for m in
                  re.finditer(r"\b(enum|struct|extension|class)\s+([A-Z]\w*)", text)]
    owner = lambda pos: next((n for p, n in reversed(type_decls) if p < pos), None)
    for m in re.finditer(r"static\s+(?:let|var)\s+(\w+)\s*(?::\s*[\w.]+)?\s*=\s*([^\n]+)", text):
        name, rhs = m.group(1), m.group(2).strip()
        kind = None
        col = parse_color_expr(rhs)
        if col or re.match(r"(?:Color|UIColor)\b|\.(?:" + SYSTEM_COLORS + r")\b", rhs):
            kind = "color"
        elif re.match(r"(?:Font\b|\.system\(|\.custom\()", rhs):
            kind = "font"
        elif safe_arith(rhs) is not None:
            kind = "number"
        if kind:
            ln = line_of(text, m.start())
            add("token_defs", ln, f"{owner(m.start())}.{name}", snip(ln), kind=kind, doc=doc_above(ln),
                resolved=col[1] if col and col[0] == "literal" else (fmt(safe_arith(rhs)) if kind == "number" else rhs[:80]))
    strings = dict(re.findall(r'static\s+let\s+(\w+)\s*(?::\s*String)?\s*=\s*"([^"]+)"', text))
    for m in re.finditer(r"static\s+func\s+(\w+)\s*\(\s*size\s*:", text):
        ln = line_of(text, m.start())
        body = text[m.end():m.end() + 400].split("static ")[0]
        cm = re.search(r'\.custom\(\s*("?)([\w.\-]+)"?', body)
        face = (cm.group(2) if cm.group(1) else strings.get(cm.group(2).split(".")[-1], cm.group(2))) if cm else ""
        scales = bool(cm) and "fixedSize" not in body or bool(re.search(r"\.system\(\s*\.", body))
        add("token_defs", ln, f"{owner(m.start())}.{m.group(1)}(size:)", snip(ln), kind="font-family", resolved=face, scales=scales)
    for name, val in strings.items():
        if re.search(r"font|postscript", name, re.I):
            inv["font_names"].append({"file": rel, "line": 0, "value": f"{owner(text.find(name))}.{name}", "code": "", "resolved": val})

    # Fonts.
    def is_icon(ln):
        """A .font on an SF Symbol sizes an icon, not text."""
        for back in range(0, 5):
            row = raw[ln - 1 - back] if ln - 1 - back >= 0 else ""
            if "Image(systemName" in row:
                return True
            if re.search(r"\b(Text|Label|TextField|TextEditor|Button)\(", row):
                return False
        return False

    def font_scales(inner_s):
        """True if the font follows the reader's text size; None if it depends on a helper."""
        if inner_s.startswith((".system(.", "Font.system(.")) or re.fullmatch(r"\.?[a-z][a-zA-Z0-9]*", inner_s):
            return True
        if inner_s.startswith((".system(", "Font.system(")):
            return False
        if inner_s.startswith(".custom("):
            return "fixedSize" not in inner_s
        return None

    def content_of(ln):
        """What the font is set on: the text, the SF Symbol, or {variable} when it isn't a literal."""
        for back in range(0, 5):
            row = raw[ln - 1 - back] if ln - 1 - back >= 0 else ""
            im = re.search(r'Image\(systemName:\s*(?:[^"?]*\?\s*)?"([\w.]+)"', row)
            if im:
                return im.group(1)
            vi = re.search(r"Image\(systemName:\s*([\w.]+)", row)
            if vi:
                return "{" + vi.group(1) + "}"
            tm = re.search(r'\b(?:Text|Button|Label)\(\s*(?:[^"()]*\?\s*)?"((?:[^"\\]|\\.)*)"', row)
            if tm:
                return re.sub(r"\\\(([^)]*)\)", lambda x: "1.0" if "version" in x.group(1).lower() else "12", tm.group(1))
            vm = re.search(r"\b(?:Text|TextField|TextEditor)\(\s*([\w.$]+)", row)
            if vm:
                return "{" + vm.group(1).lstrip("$") + "}"
            if back and row.strip() and not row.strip().startswith("."):
                cm = re.match(r"\s*([a-z]\w*)\s*[({]?", row)
                return "{" + cm.group(1) + "}" if cm else ""
        return ""

    spans = []
    for vm in re.finditer(r"\bstruct\s+(\w+)[^{]*\{", text):
        depth, i = 1, vm.end()
        while depth and i < len(text):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        spans.append((vm.start(), i, vm.group(1)))

    def view_of(pos):
        inside = [sp for sp in spans if sp[0] <= pos < sp[1]]
        return max(inside)[2] if inside else ""

    def is_emoji(sample):
        if re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", sample):
            return True
        return bool(re.fullmatch(r"\{[\w.]*(?:emoji|symbol|pop\.text)\}", sample, re.I))

    for m in re.finditer(r"\.font\(", text):
        inner = balanced(text, m.end() - 1)
        if inner is None:
            continue
        ln = line_of(text, m.start())
        inner_s = " ".join(inner.split())
        sample = content_of(ln)
        icon = is_icon(ln)
        flags = {"icon": icon, "scales": font_scales(inner_s), "sample": sample[:80],
                 "view": view_of(m.start()), "emoji": not icon and is_emoji(sample)}
        twm = re.fullmatch(r"(?:Font)?\.(\w+)\.weight\(\s*\.(\w+)\s*\)", inner_s)
        if twm:
            flags["scales"] = True
            add("fonts", ln, f"textstyle:.{twm.group(1)}", snip(ln), family="text-style", size=None, weight=twm.group(2), **flags)
            continue
        sm = re.search(r"size:\s*([^,)]+)", inner_s)
        size = safe_arith(sm.group(1)) if sm else None
        wm = re.search(r"weight:\s*\.(\w+)", inner_s)
        weight = wm.group(1) if wm else None
        if re.match(r"(?:Font)?\.system\(\s*\.(\w+)", inner_s):
            st = re.match(r"(?:Font)?\.system\(\s*\.(\w+)", inner_s).group(1)
            flags["mono"] = "monospaced" in inner_s
            add("fonts", ln, f"textstyle:.{st}", snip(ln), family="text-style", size=None, weight=weight, **flags)
            continue
        if inner_s.startswith(".system(") or inner_s.startswith("Font.system("):
            fam = "system"
        elif "?" in inner_s and ":" in inner_s and not inner_s.startswith((".system(", ".custom(")):
            add("fonts", ln, "conditional", snip(ln), family="conditional", size=None, weight=None, expr=inner_s[:80], **flags)
            continue
        elif inner_s.startswith(".custom("):
            nm = re.match(r'\.custom\(\s*"?([\w.\-]+)"?', inner_s)
            fam = "custom:" + (nm.group(1) if nm else "?")
        elif re.match(r"\.?([a-z][a-zA-Z]*)$", inner_s.lstrip(".")) and "(" not in inner_s:
            add("fonts", ln, f"textstyle:.{inner_s.lstrip('.')}", snip(ln), family="text-style", size=None, weight=None, **flags)
            continue
        else:
            fm = re.match(r"([\w.]+?)\s*\(", inner_s)
            fam = fm.group(1) if fm else inner_s[:40]
        if sm and size is None:
            add("fonts", ln, "computed", snip(ln), family=fam, size=None, weight=weight, expr=sm.group(1).strip(), **flags)
        else:
            add("fonts", ln, size, snip(ln), family=fam, size=size, weight=weight, **flags)

    # SF Symbols, wherever a symbol name is written: Image(systemName:), Label(systemImage:), or passed along.
    for m in re.finditer(r"\b(?:systemName|systemImage)\s*:\s*([^)\n]*)", text):
        ln = line_of(text, m.start())
        for nm in re.findall(r'"([a-z0-9][\w.]*)"', m.group(1)):
            add("symbols", ln, nm, snip(ln), view=view_of(m.start()))

    # Colours: literal constructors anywhere (skip token definition lines).
    def_lines = {r["line"] for r in inv["token_defs"] if r["file"] == rel}
    for m in re.finditer(r"\b(?:UI)?Color\(\s*(?:red|hex|white)\s*:", text):
        inner = balanced(text, text.index("(", m.start()))
        if inner is None:
            continue
        ln = line_of(text, m.start())
        if ln in def_lines:
            continue
        expr = text[m.start():text.index("(", m.start())] + "(" + inner + ")"
        res = parse_color_expr(expr)
        if not res:
            continue
        tail = text[m.start() + len(expr):m.start() + len(expr) + 40]
        om = re.match(r"\s*\.opacity\(\s*(" + NUM + r")\s*\)", tail)
        add("colors", ln, res[1], snip(ln), kind=res[0], opacity=float(om.group(1)) if om else None)
    for m in re.finditer(r"\b" + COLOR_CONTEXT + r"\(?\s*(?:Color)?\.(" + SYSTEM_COLORS + r")\b(\.opacity\(\s*(" + NUM + r")\s*\))?", text):
        ln = line_of(text, m.start())
        add("colors", ln, "system:." + m.group(1), snip(ln), kind="system",
            opacity=float(m.group(3)) if m.group(3) else None)

    # Spacing.
    for m in re.finditer(r"\.padding\(\s*(?:(\.[\w]+|\[[^\]]*\])\s*,\s*)?(" + NUM + r")\s*\)", text):
        ln = line_of(text, m.start())
        add("spacing", ln, float(m.group(2)), snip(ln), source="padding", edges=m.group(1) or "all")
    for m in re.finditer(r"\.padding\(\s*(\.[\w]+)?\s*\)", text):
        ln = line_of(text, m.start())
        add("spacing", ln, "default", snip(ln), source="padding", edges=m.group(1) or "all")
    for m in re.finditer(r"\b(?:[VHZ]Stack|Lazy[VH]Stack|Lazy[VH]Grid|Grid)\s*\([^)]*?spacing:\s*(" + NUM + r")", text):
        ln = line_of(text, m.start())
        add("spacing", ln, float(m.group(1)), snip(ln), source="stack", edges="")

    # Radii.
    for m in re.finditer(r"cornerRadius:?\s*\(?\s*(" + NUM + r")", text):
        ln = line_of(text, m.start())
        add("radii", ln, float(m.group(1)), snip(ln))

    # Shadows.
    # .shadow( as a modifier, or shadow( inside a helper that wraps it (a named elevation).
    for m in re.finditer(r"(?:\.|(?<![\w.]))shadow\((?=\s*color\s*:)", text):
        inner = balanced(text, m.end() - 1)
        if inner is None:
            continue
        ln = line_of(text, m.start())
        get = lambda k: (lambda mm: safe_arith(mm.group(1)) if mm else None)(re.search(k + r":\s*([^,)]+)", inner))
        cm = re.search(r"color:\s*([^,]+)", inner)
        val = " ".join(f"{k}{fmt(v)}" for k, v in (("r", get("radius")), ("x", get("x")), ("y", get("y"))) if v is not None)
        fn = re.findall(r"\bfunc\s+(\w+)", text[max(0, m.start() - 300):m.start()])
        add("shadows", ln, val, snip(ln), color=" ".join(cm.group(1).split()) if cm else None, name=fn[-1] if fn else None)

    # Opacity.
    for m in re.finditer(r"\.opacity\(\s*(" + NUM + r")\s*\)", text):
        ln = line_of(text, m.start())
        add("opacity", ln, float(m.group(1)), snip(ln))

    # Motion.
    for m in re.finditer(r"\.(easeInOut|easeIn|easeOut|linear)\(\s*duration:\s*(" + NUM + r")", text):
        ln = line_of(text, m.start())
        add("motion", ln, f"{m.group(1)} {fmt(float(m.group(2)))}s", snip(ln))
    for m in re.finditer(r"\.(spring|interactiveSpring|bouncy|snappy|smooth)\(([^)]*)\)", text):
        ln = line_of(text, m.start())
        args = " ".join(m.group(2).split())
        add("motion", ln, f"{m.group(1)}({args})", snip(ln))


def token_usage(root_files, defs):
    owners = sorted({d["value"].split(".")[0] for d in defs})
    usage = Counter()
    files_by = defaultdict(set)
    for rel, text in root_files:
        for o in owners:
            for m in re.finditer(r"\b" + re.escape(o) + r"\.(\w+)", text):
                usage[f"{o}.{m.group(1)}"] += 1
                files_by[f"{o}.{m.group(1)}"].add(rel)
    return usage, files_by


# ---------------------------------------------------------------- extract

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


def token_aliases(texts):
    """Owner.name -> single-line value, for tokens that are a number, a font, or another token (with an opacity)."""
    out, refs, defined = {}, {}, set()
    texts = list(texts)
    for text in texts:
        decls = [(m.start(), m.group(1)) for m in re.finditer(r"\b(?:enum|struct|extension|class)\s+([A-Z]\w*)", text)]
        for m in re.finditer(r"static\s+let\s+(\w+)\s*(?::\s*[\w.]+)?\s*=\s*([^\n]+)", text):
            owner = next((n for pos, n in reversed(decls) if pos < m.start()), None)
            rhs = m.group(2).split("//")[0].strip().rstrip("}").strip()  # one-line enums end with }
            if not owner:
                continue
            defined.add(f"{owner}.{m.group(1)}")
            if safe_arith(rhs) is not None:
                out[f"{owner}.{m.group(1)}"] = fmt(safe_arith(rhs))
            elif re.match(r"Font\.(?:custom|system)\(", rhs):
                out[f"{owner}.{m.group(1)}"] = rhs[4:]
            elif re.match(r"Animation\.\w+\(", rhs):
                out[f"{owner}.{m.group(1)}"] = rhs[9:]
            elif re.fullmatch(r"Font\.(?:" + "|".join(TEXT_STYLES) + r")", rhs):
                out[f"{owner}.{m.group(1)}"] = rhs[4:]
            elif re.fullmatch(r"[a-z]\w*", rhs):  # another token on the same type: buttonLabel = titleCard
                refs[f"{owner}.{m.group(1)}"] = f"{owner}.{rhs}"
            elif re.fullmatch(r"[A-Z]\w*\.\w+(?:\.opacity\(\s*" + NUM + r"\s*\))?", rhs):
                refs[f"{owner}.{m.group(1)}"] = rhs
    # Only follow a reference to a token this project defines (not Color.black and friends).
    out.update({k: v for k, v in refs.items() if re.match(r"[A-Z]\w*\.\w+", v).group(0) in defined})
    return out


def resolve_aliases(text, aliases):
    if not aliases:
        return text
    pat = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(aliases, key=len, reverse=True)) + r")\b(?!\s*=)")
    def sub(m):
        v = aliases[m.group(1)]
        # A font value written as .custom(...) needs the leading dot where .font( expects it.
        return v
    for _ in range(3):  # tokens that point at tokens
        text = pat.sub(sub, text)
    return text


SCREEN_SUFFIXES = ("View", "Screen", "Sheet", "Page")


def struct_end(text, brace):
    depth, i = 1, brace + 1
    while depth and i < len(text):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return i


def scan_components(files, token_owners, hidden_views, system):
    """Reusable views, button styles and view modifiers, with what they take, what they're built from
    and where they're used. files: [(rel, stripped_text, raw_text)]."""
    cfg = (system or {}).get("components", {})
    screens = set(cfg.get("screens", []))
    family_of = {m: fam for fam, v in cfg.items() if isinstance(v, dict) for m in v.get("members", [])}
    found = []
    for rel, text, raw in files:
        raw_lines = raw.split("\n")
        for m in re.finditer(r"\b(?:(private|fileprivate)\s+)?struct\s+(\w+)\s*(?:<[^>{]*>)?\s*:\s*([^{]*)\{", text):
            name, conf = m.group(2), m.group(3)
            kind = ("style" if re.search(r"\bButtonStyle\b", conf) else "modifier" if re.search(r"\bViewModifier\b", conf)
                    else "shape" if re.search(r"\bShape\b", conf) else "view" if re.search(r"\bView\b", conf) else None)
            if not kind or name in hidden_views:
                continue
            end = struct_end(text, m.end() - 1)
            body = text[m.end():end - 1]
            ln = line_of(text, m.start())
            doc = []
            k = ln - 2
            while k >= 0 and raw_lines[k].strip().startswith("///"):
                doc.insert(0, raw_lines[k].strip()[3:].strip())
                k -= 1
            # Inputs: top-level stored properties without a state wrapper.
            params = []
            for pm in re.finditer(r"^ {4}((?:@Binding|@ViewBuilder)\s+)?(?:var|let)\s+(\w+)\s*:\s*([^=\n{]+?)\s*(?:=\s*([^\n]+))?$", body, re.M):
                if pm.group(2) == "body":
                    continue
                params.append({"name": pm.group(2), "type": pm.group(3).strip(), "default": (pm.group(4) or "").strip()[:40],
                               "binding": bool(pm.group(1) and "Binding" in pm.group(1))})
            variants = []
            for em in re.finditer(r"\benum\s+(\w+)[^{]*\{", body):
                inner = body[em.end():struct_end(body, em.end() - 1) - 1]
                cases = re.findall(r"\bcase\s+([\w, ]+)", inner)
                names = [c.strip() for grp in cases for c in grp.split(",") if c.strip() and "(" not in c]
                if names:
                    variants.append({"enum": em.group(1), "cases": names})
            tokens = sorted(set(re.findall(r"\b((?:" + "|".join(map(re.escape, token_owners)) + r")\.\w+)", body))) if token_owners else []
            screen = name in screens or (name.endswith(SCREEN_SUFFIXES) and name not in family_of)
            found.append({"name": name, "file": rel, "line": ln, "kind": kind, "private": bool(m.group(1)),
                          "doc": " ".join(doc), "params": params, "variants": variants, "tokens": tokens,
                          "screen": screen, "family": family_of.get(name), "span": (rel, m.start(), end)})
    # Where each is used: Name( for views and shapes, Name() inside .buttonStyle/.modifier for the rest.
    names = {c["name"] for c in found}
    for c in found:
        uses, where = 0, set()
        pat = re.compile(r"(?<![\w.])" + re.escape(c["name"]) + r"\s*[({]")
        for rel, text, _ in files:
            # A file with its own type of the same name (a private Encodable twin) isn't using this one.
            if rel != c["file"] and re.search(r"\b(?:struct|class|enum)\s+" + re.escape(c["name"]) + r"\b", text):
                continue
            for um in pat.finditer(text):
                if (rel, um.start()) and c["span"][0] == rel and c["span"][1] <= um.start() < c["span"][2]:
                    continue
                encl = [x for x in found if x["span"][0] == rel and x["span"][1] <= um.start() < x["span"][2]]
                if any(x["span"][1] == um.start() for x in encl):
                    continue
                uses += 1
                where.add(min(encl, key=lambda x: x["span"][2] - x["span"][1])["name"] if encl else os.path.basename(rel).replace(".swift", ""))
        c["uses"], c["used_in"] = uses, sorted(where)
        own = [x for x in found if x["span"][0] == c["span"][0] and c["span"][1] < x["span"][1] < c["span"][2]]
        c["built_from"] = sorted({n for n in names if n != c["name"] and re.search(r"(?<![\w.])" + re.escape(n) + r"\s*[({]",
                                  next(t for r, t, _ in files if r == c["file"])[c["span"][1]:c["span"][2]])} - {x["name"] for x in own})
    for c in found:
        c.pop("span")
    return found


def scan_images(root, texts):
    """Image assets (*.xcassets/*.imageset): illustrations, 3D renders, seasonal art.
    Numbered versions of one picture (Heart1, Heart2, Heart3) form a set."""
    sets = {}
    for dirpath, dirs, _ in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("DerivedData", "build", "Pods")]
        if not dirpath.endswith(".xcassets"):
            continue
        for d in sorted(os.listdir(dirpath)):
            if not d.endswith(".imageset"):
                continue
            name = d[:-9]
            files = [f for f in sorted(os.listdir(os.path.join(dirpath, d))) if f.lower().endswith((".png", ".jpg", ".jpeg"))]
            if not files:
                continue
            path = os.path.join(dirpath, d, files[-1])
            base = re.sub(r"\d+$", "", name) or name
            sets.setdefault(base, []).append({"name": name, "file": os.path.relpath(path, root), "bytes": os.path.getsize(path)})
    # A lone numbered name (Year2027) is its own picture, not a set of one.
    for base in [b for b, v in sets.items() if len(v) == 1 and v[0]["name"] != b]:
        only = sets.pop(base)
        sets[only[0]["name"]] = only
    out = []
    for base, imgs in sets.items():
        pat = re.compile(r'(?:Image|UIImage)\(\s*(?:named:\s*)?"' + re.escape(base) + r'(?:\\\(|\d*")')
        used = sorted({os.path.basename(r)[:-6] for r, t in texts if pat.search(t)})
        out.append({"set": base, "images": imgs, "used_in": used})
    return out


def cmd_extract(args):
    root = os.path.abspath(args.repo)
    inv = defaultdict(list)
    texts = []
    sp = args.system or os.path.join(root, "design-system.json")
    if os.path.exists(sp):
        with open(sp) as fh:
            # Code that ships but never shows (a feature switched off) stays out of the system.
            hidden = json.load(fh).get("hidden", [])
        # "view:Name" hides one view (a testing badge inside a real screen); anything else is a path glob.
        hidden_views = {h[5:] for h in hidden if h.startswith("view:")}
        args.exclude = list(args.exclude) + [h for h in hidden if not h.startswith("view:")]
    else:
        hidden_views = set()
    paths = [p for p in sorted(swift_files(root)) if not any(fnmatch.fnmatch(os.path.relpath(p, root), g) for g in args.exclude)]
    sources = {}
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as fh:
            sources[p] = strip_comments(fh.read())
    aliases = token_aliases(sources.values())
    for p in paths:
        rel = os.path.relpath(p, root)
        text = sources[p]
        texts.append((rel, text))
        before = {k: len(v) for k, v in inv.items()}
        # Scan with semantic tokens swapped for their values, so Metrics.space16 still counts as 16
        # and Palette.textSecondary as ink at 0.7. Usage counts below use the original text.
        scan_file(p, rel, resolve_aliases(text, aliases), inv)
        if hidden_views:
            drop = []
            for vm in re.finditer(r"\b(?:struct|enum|class|extension)\s+(\w+)[^{]*\{", text):
                if vm.group(1) in hidden_views:
                    depth, i = 1, vm.end()
                    while depth and i < len(text):
                        depth += {"{": 1, "}": -1}.get(text[i], 0)
                        i += 1
                    drop.append((line_of(text, vm.start()), line_of(text, i)))
            for k in list(inv):
                start = before.get(k, 0)
                inv[k][start:] = [r for r in inv[k][start:] if not any(a <= r["line"] <= b for a, b in drop)]

    usage, used_in = token_usage(texts, inv["token_defs"])
    system_cfg = None
    if os.path.exists(sp):
        with open(sp) as fh:
            system_cfg = json.load(fh)
    raws = {}
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as fh:
            raws[os.path.relpath(p, root)] = fh.read()
    owners = sorted({d["value"].split(".")[0] for d in inv["token_defs"] if d["kind"] in ("color", "font", "number")})
    inv["components"] = scan_components([(r, t, raws[r]) for r, t in texts], owners, hidden_views, system_cfg)
    inv["images"] = scan_images(root, [(r, raws[r]) for r, _ in texts])
    os.makedirs(args.out, exist_ok=True)
    data = {k: v for k, v in inv.items()}
    data["token_usage"] = {k: {"uses": usage[k], "files": len(used_in[k])} for k in sorted(usage)}
    data["files_scanned"] = len(texts)
    with open(os.path.join(args.out, "inventory.json"), "w") as fh:
        json.dump(data, fh, indent=1)

    md = [f"# Design system inventory", "", f"`{os.path.basename(root)}` · {len(texts)} Swift files scanned (tests excluded).", ""]

    # Existing tokens.
    md += ["## Tokens the code already defines", ""]
    design_defs = [d for d in inv["token_defs"] if d["kind"] != "number"]
    consts = [d for d in inv["token_defs"] if d["kind"] == "number"]
    if design_defs:
        md += ["| Token | Kind | Value | Uses | Files |", "|---|---|---|---|---|"]
        for d in design_defs:
            k = d["value"].replace("(size:)", "")
            md.append(f"| `{d['value']}` | {d['kind']} | {d['resolved']} | {usage.get(k, 0)} | {len(used_in.get(k, ()))} |")
        unused = [d["value"] for d in design_defs if usage.get(d["value"].replace("(size:)", ""), 0) == 0]
        if unused:
            md += ["", "**Defined but unused:** " + ", ".join(f"`{u}`" for u in unused)]
    else:
        md.append("None found.")
    if consts:
        md += ["", f"Also {len(consts)} named numeric constants scattered across types (timings, sizes, thresholds), "
               "e.g. " + ", ".join(f"`{d['value']}` = {d['resolved']}" for d in consts[:6]) + ". Listed in inventory.json."]
    md.append("")

    # Colours.
    lit = [r for r in inv["colors"] if r["kind"] == "literal"]
    token_hex = {d["resolved"]: d["value"] for d in inv["token_defs"] if d["kind"] == "color" and str(d["resolved"]).startswith("#")}
    md += histogram_md(lit, "Colour literals outside token definitions",
                       note="Hex values written inline rather than through a token.")
    if lit:
        dup = []
        for r in lit:
            near = min(token_hex, key=lambda h: delta_e(h, r["value"]), default=None)
            if near and delta_e(near, r["value"]) < 6:
                dup.append(f"`{r['file']}:{r['line']}` {r['value']} ≈ `{token_hex[near]}` ({near}, ΔE {delta_e(near, r['value']):.1f})")
        if dup:
            md += ["**Literals that are (nearly) an existing token:**", ""] + [f"- {d}" for d in dup] + [""]
    distinct = sorted(set(list(token_hex) + [r["value"] for r in lit]))
    pairs = [(a, b, delta_e(a, b)) for i, a in enumerate(distinct) for b in distinct[i + 1:] if delta_e(a, b) < 8]
    if pairs:
        md += ["**Near-duplicate colours** (ΔE < 8, hard to tell apart):", ""] + \
              [f"- {a} / {b} (ΔE {d:.1f})" for a, b, d in sorted(pairs, key=lambda p: p[2])] + [""]
    comp = [r for r in inv["colors"] if r["kind"] == "computed"]
    if comp:
        md += ["**Computed colours** (built from variables, probably intentional): " +
               ", ".join(f"`{r['file']}:{r['line']}`" for r in comp), ""]
    md += histogram_md([r for r in inv["colors"] if r["kind"] == "system"], "System colours",
                       key=lambda r: r["value"] + (f" @{fmt(r['opacity'])}" if r["opacity"] is not None else ""))

    # Type.
    fonts = inv["fonts"]
    lit_f = [r for r in fonts if isinstance(r["size"], float)]
    md += histogram_md(lit_f, "Type sizes (all families)", key=lambda r: r["size"], tol=1)
    md += histogram_md(lit_f, "Type: family × size × weight",
                       key=lambda r: f"{r['family']} {fmt(r['size'])}" + (f" {r['weight']}" if r['weight'] else ""))
    fam_scales = {d["value"].replace("(size:)", ""): d.get("scales") for d in inv["token_defs"] if d["kind"] == "font-family"}
    text_fonts = [r for r in fonts if not r.get("icon")]
    sc = lambda r: r.get("scales") if r.get("scales") is not None else fam_scales.get(r["family"])
    fixed_t = [r for r in text_fonts if sc(r) is False]
    scaling_t = [r for r in text_fonts if sc(r)]
    md += [f"**Dynamic Type:** {len(scaling_t)} text styles follow the reader's text size; {len(fixed_t)} are fixed "
           f"({', '.join(sorted({r['family'] for r in fixed_t})) or 'none'}). Icons excluded.", ""]
    compf = [r for r in fonts if r["value"] == "computed"]
    if compf:
        md += ["**Computed sizes** (scaled or variable, usually intentional): " +
               ", ".join(f"`{r['file']}:{r['line']}` ({r.get('expr', '')})" for r in compf[:30]), ""]

    # Spacing, radii, shadows, opacity, motion.
    md += histogram_md([r for r in inv["spacing"] if isinstance(r["value"], float)], "Spacing (padding + stack spacing)", tol=2)
    md += histogram_md(inv["radii"], "Corner radii", tol=2)
    md += histogram_md(inv["shadows"], "Shadows", key=lambda r: f"{r['value']} · {r['color']}")
    md += histogram_md(inv["opacity"], "Opacity values", tol=0.03)
    md += histogram_md(inv["motion"], "Motion")

    with open(os.path.join(args.out, "inventory.md"), "w") as fh:
        fh.write("\n".join(md))
    brand = None
    if args.brand:
        with open(args.brand) as fh:
            brand = json.load(fh)
    system_path = args.system or os.path.join(root, "design-system.json")
    system = None
    if os.path.exists(system_path):
        with open(system_path) as fh:
            system = json.load(fh)
    render_html(data, root, args.out, usage, used_in, brand, system)
    counts = {k: len(v) for k, v in inv.items()}
    print(json.dumps({"out": args.out, "files": len(texts), "counts": counts}))


# ---------------------------------------------------------------- audit

def nearest(v, scale):
    """Closest value(s) in the scale, both when there's a tie: '13 or 17'."""
    if not scale:
        return "none"
    d = min(abs(x - v) for x in scale)
    return " or ".join(fmt(x) for x in sorted(set(scale)) if abs(x - v) == d)


def cmd_audit(args):
    root = os.path.abspath(args.repo)
    with open(args.tokens) as fh:
        ds = json.load(fh)
    colors = {h.upper(): n for n, h in ds.get("colors", {}).items()}
    sizes = [float(x) for x in ds.get("type", {}).get("sizes", [])]
    spacing = [float(x) for x in ds.get("spacing", [])]
    radii = [float(x) for x in ds.get("radii", [])]
    exceptions = ds.get("exceptions", [])
    restricted = ds.get("restricted", {})

    diff = subprocess.run(["git", "-C", root, "diff", "-U0", args.base, "--", "*.swift"],
                          capture_output=True, text=True, check=True).stdout
    untracked = subprocess.run(["git", "-C", root, "ls-files", "--others", "--exclude-standard", "--", "*.swift"],
                               capture_output=True, text=True).stdout.split()
    added = []  # (file, line, text)
    cur, ln = None, 0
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

    findings = []
    for f, ln, t in added:
        if any(fnmatch.fnmatch(f, p) for p in ("*Tests/*", "*UITests/*", *ds.get("hidden", []))):
            continue
        code = strip_comments(t)
        if re.search(r"static\s+(let|var)\s+\w+", code):
            continue  # a token definition, not a use
        # Restricted tokens are checked everywhere, exceptions included.
        for tok, rule in restricted.items():
            if re.search(r"\b" + re.escape(tok) + r"\b", code) and misused(tok, [f], rule):
                findings.append((f, ln, "restricted", f"`{tok}` is {rule.get('label', 'restricted')}: {rule.get('why', '')} Allowed in {', '.join(rule.get('only', [])) or 'nowhere'}.", t.strip()))
        if any(fnmatch.fnmatch(f, g) for g in exceptions):
            continue
        for m in re.finditer(r"\b(?:UI)?Color\(\s*(?:red|hex|white)\s*:", code):
            inner = balanced(code, code.index("(", m.start()))
            res = parse_color_expr(code[m.start():code.index("(", m.start())] + "(" + (inner or "") + ")") if inner else None
            if res and res[0] == "literal":
                tok = colors.get(res[1])
                near = min(colors, key=lambda h: delta_e(h, res[1]), default=None)
                hint = f"use `{tok}`" if tok else (f"nearest token `{colors[near]}` ({near}, ΔE {delta_e(near, res[1]):.1f})" if near else "no colour tokens defined")
                findings.append((f, ln, "colour", f"literal {res[1]}: {hint}", t.strip()))
        for m in re.finditer(r"size:\s*(" + NUM + r")\s*[,)]", code):
            v = float(m.group(1))
            if sizes and v not in sizes and (".font(" in code or "Font." in code):
                findings.append((f, ln, "type", f"size {fmt(v)} not in scale; nearest {nearest(v, sizes)}", t.strip()))
        for m in re.finditer(r"\.padding\(\s*(?:[^,()]+,\s*)?(" + NUM + r")\s*\)|spacing:\s*(" + NUM + r")", code):
            v = float(m.group(1) or m.group(2))
            if spacing and v not in spacing and v != 0:
                findings.append((f, ln, "spacing", f"{fmt(v)} not in scale; nearest {nearest(v, spacing)}", t.strip()))
        for m in re.finditer(r"cornerRadius:?\s*\(?\s*(" + NUM + r")", code):
            v = float(m.group(1))
            if radii and v not in radii:
                findings.append((f, ln, "radius", f"{fmt(v)} not in scale; nearest {nearest(v, radii)}", t.strip()))

    print(f"# Design system audit\n\nLines added since `{args.base}` (plus untracked files): {len(added)}. Findings: {len(findings)}.\n")
    for f, ln, cat, msg, src in findings:
        print(f"- `{f}:{ln}` **{cat}**: {msg}\n  `{src[:140]}`")
    sys.exit(1 if findings else 0)


# ---------------------------------------------------------------- html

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


def render_html(data, root, out, usage, used_in, brand=None, system=None):
    import html as H
    import shutil
    from datetime import date
    e = H.escape
    brand = brand or {}
    project = brand.get("name") or os.path.basename(root.rstrip("/"))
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
    T = derive_theme({k: v for k, v in token_hex.items() if k not in restricted}, usage)
    if primary in token_hex:
        T["accent"] = token_hex[primary]

    # Fonts: copy the product's font files so the docs speak in its own type.
    font_files = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f.lower().endswith((".ttf", ".otf")):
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
            return ("System · SF Pro", None)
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
    css_faces = "".join(f"@font-face{{font-family:'f-{stem}';src:url('fonts/{e(fn)}');font-display:block}}" for stem, fn in font_files.items())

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
    if fixed and scaling:
        findings.append(("Dynamic Type", f"{len(scaling)} text styles grow with the reader's text size but {len(fixed)} are fixed, so on larger settings some text grows and the text beside it doesn't.", "ask"))
    elif fixed:
        findings.append(("Dynamic Type", f"All {len(fixed)} text styles are fixed, so text ignores the reader's text-size setting.", "ask"))

    def drift_for(recs, tol, label):
        cnt = Counter(r["value"] for r in recs if isinstance(r["value"], float))
        for v, w in probable_drift(cnt, tol):
            where = ", ".join(file_of(r) for r in recs if r["value"] == v)
            findings.append((f"Drift · {label}", f"{fmt(v)} ×{cnt[v]} sits next to {fmt(w)} ×{cnt[w]}. <span class=dim>{e(where)}</span>", "drift"))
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
    sec.append(("colour", "Colour", (f"{len(palette)} colours" + (f", plus {n_effect} for effects." if effect_cards else "."), f"{len(unused_c)} never used." if unused_c else "All of them in use."),
                f'<div class="swatches">{"".join(cards)}</div>{effects_html}'
                + (f'<h3>Written inline <em>{len(lit)}</em></h3><p class="note">Hex values typed into the code instead of using a token. In illustration, gradients and effects that\'s often on purpose: list those folders under exceptions.</p><div class="minis">{lit_cards}</div>' if lit else "") +
                (f'<h3>Functional <em>{func_cards.count("mini fn")}</em></h3><p class="note">Black and white at set strengths for glass, shadows, borders and scrims. Not part of the palette.</p><div class="minis fns">{func_cards}</div>' if func_cards else "") +
                (f'<h3>{"Plain black and white" if func_cards else "System colours"} <em>{sum(sysc.values())}</em></h3><p class="note">{"Text and icons, and anything not yet named above." if func_cards else "Functional, not part of the palette: black and white for contrast, scrims, shadows and overlays."}</p><div class="minis">{sys_cards}</div>' if sysc else "")))

    # ---- type
    specimen = brand.get("specimen") or "The quick brown fox jumps over the lazy dog"
    drift_sizes = {v for v, _ in probable_drift(all_cnt, 1)}
    def place(r):
        """A view name a person can read: PopBubble -> Pop bubble."""
        v = r.get("view") or r["file"].split("/")[-1].replace(".swift", "")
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
        ff = f"'f-{stem}', serif" if stem else "-apple-system, 'SF Pro Text', system-ui, sans-serif"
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
    sec.append(("type", "Typography", (f"{len(all_cnt)} sizes.", "A scale needs about eight."),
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
                f'<p class="note">Padding and stack spacing, drawn at 3×.</p><div class="bars">{rows}</div>'))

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
        css = f"{g.get('x', 0)}px {g.get('y', 0)}px {float(g.get('r', 0)) * 2}px {css_color(r.get('color'))}"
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
        if m:
            dur, ease = float(m.group(2)), EASE.get(m.group(1), "ease")
        else:
            resp = re.search(r"(?:response|duration):\s*(" + NUM + ")", v)
            damp = re.search(r"dampingFraction:\s*(" + NUM + ")", v)
            dur = (float(resp.group(1)) if resp else 0.35) * 1.4
            ease = "cubic-bezier(.34,1.56,.64,1)" if damp and float(damp.group(1)) < 0.7 else "cubic-bezier(.22,1,.36,1)"
        rows.append(f'<div class="mo" style="--d:{dur}s;--e:{ease}"><code>{e(v)}</code><span>×{c}</span><div class="track"><i></i></div></div>')
    sec.append(("motion", "Motion", (f"{len(mo)} timings.", "Hover to play."),
                f'<button class="cta" onclick="document.body.classList.toggle(\'playall\')">Play all <i>→</i></button><div class="mos">{"".join(rows)}</div>'))

    # ---- illustration: image assets, grouped into sets, with the rules for adding more
    imgs = data.get("images", [])
    if imgs:
        icfg = (system or {}).get("illustration", {})
        conf = icfg.get("sets", {})
        order = [k for k in conf if any(g["set"] == k for g in imgs)] + sorted(g["set"] for g in imgs if g["set"] not in conf)
        by_set = {g["set"]: g for g in imgs}
        idir = os.path.join(out, "illustration")
        os.makedirs(idir, exist_ok=True)
        cards = ""
        for k in order:
            g, c = by_set[k], conf.get(k, {})
            tiles = ""
            for im in g["images"]:
                src = os.path.join(root, im["file"])
                dst = os.path.join(idir, os.path.basename(im["file"]))
                shutil.copyfile(src, dst)
                w, h = png_size(dst) if dst.lower().endswith(".png") else (0, 0)
                tiles += (f'<figure><div class="ilpic"><img src="illustration/{e(os.path.basename(dst))}" alt="{e(im["name"])}" loading="lazy"></div>'
                          f'<figcaption><b>{e(im["name"])}</b> {f"{w}×{h} · " if w else ""}{im["bytes"] / 1024:.0f} KB</figcaption></figure>')
            meta = " · ".join(x for x in [c.get("when", ""), ("in " + ", ".join(g["used_in"])) if g["used_in"] else "not used yet"] if x)
            cards += (f'<div class="ilset"><div class="ilh"><h3>{e(c.get("label", k))} <em>{len(g["images"])}</em></h3>'
                      f'<p class="cm">{e(meta)}</p></div>' + (f'<p class="note">{e(c["note"])}</p>' if c.get("note") else "")
                      + f'<div class="ils">{tiles}</div></div>')
        rules = icfg.get("rules", [])
        rules_html = (f'<div class="ilrules"><h3>Adding one</h3><ol>{"".join(f"<li>{e(r)}</li>" for r in rules)}</ol></div>') if rules else ""
        total = sum(len(g["images"]) for g in imgs)
        sec.append(("illustration", "Illustration", (f"{total} images in {len(imgs)} sets.", icfg.get("kicker", "Pictures, not icons.")),
                    (f'<p class="note">{e(icfg["note"])}</p>' if icfg.get("note") else "") + rules_html + cards))

    # ---- components
    comp_nav, comp_pages = [], ""
    comps = [c for c in data.get("components", []) if not c["screen"]]
    if comps:
        cfg = (system or {}).get("components", {})
        fams = [(k, v) for k, v in cfg.items() if isinstance(v, dict)]
        listed = {m for _, v in fams for m in v.get("members", [])}
        other = [c["name"] for c in comps if c["name"] not in listed]
        if other:
            fams.append(("Other" if fams else "Components", {"members": other}))
        by = {c["name"]: c for c in comps}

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
            inner = pic(ps[0], "") if ps else f'<span class="ctnone">{e(c["name"])}</span>'
            more = f'<span>{len(ps)} examples</span>' if len(ps) > 1 else (f'<span>{e(c["kind"])}</span>' if not ps else "")
            flag = '<span class="pill drift">unused</span>' if c["uses"] == 0 else ""
            return (f'<a class="ct" href="#c-{e(c["name"])}" data-c="{e(c["name"])}"><div class="ctpic">{inner}</div>'
                    f'<div class="ctn"><b>{e(c["name"])}</b>{flag}{more}</div></a>')

        def link(n):
            return f'<a href="#c-{e(n)}" data-c="{e(n)}">{e(n)}</a>' if n in by else e(n)

        def detail(c):
            ps = shots(c["name"])
            hero = f'<div class="cdhero">{pic(ps[0], "")}</div>' if ps else ""
            ex = "".join(f'<figure><div class="cdpic">{pic(p_, "")}</div><figcaption>{e(caption(p_, c["name"]))}</figcaption></figure>' for p_ in ps[1:])
            var = "".join(f'<p class="cv"><b>{e(v["enum"])}</b> {"".join(f"<i>{e(x)}</i>" for x in v["cases"])}</p>' for v in c["variants"])
            rows = "".join(f'<tr><td><code>{e(x["name"])}</code></td><td>{e(x["type"])}</td><td>{e(x["default"]) or "required"}</td></tr>' for x in c["params"])
            tk = "".join(f"<i>{e(t.split('.', 1)[1])}</i>" for t in c["tokens"])
            used = ", ".join(link(n) for n in c["used_in"]) or "nothing yet"
            blocks = [("Examples", f'<div class="cdex">{ex}</div>')] if ex else []
            if rows:
                blocks.append(("Properties", f'<table class="cdt"><tr><th>Name</th><th>Type</th><th>Default</th></tr>{rows}</table>'))
            if var:
                blocks.append(("Variants", var))
            if tk:
                blocks.append(("Tokens", f'<p class="ctk">{tk}</p>'))
            blocks.append(("Anatomy", (f'<p>Built from {", ".join(link(n) for n in c["built_from"])}.</p>' if c["built_from"] else "")
                           + f'<p>Used in {used} · ×{c["uses"]}</p><p class="cm"><code>{e(c["file"])}:{c["line"]}</code></p>'))
            body_ = "".join(f'<div class="cdb"><h4>{e(h)}</h4><div>{b_}</div></div>' for h, b_ in blocks)
            pills = f'<span class="pill ask">{e(c["kind"])}</span>' + (' <span class="pill drift">unused</span>' if c["uses"] == 0 else "")
            return (f'<article class="cd" data-c="{e(c["name"])}" hidden><p class="cdk">{e(fam_of.get(c["name"], "Components"))}</p>'
                    f'<h3>{e(c["name"])}</h3><div class="cdpills">{pills}</div>'
                    + (f'<p class="cdoc">{e(c["doc"])}</p>' if c["doc"] else "") + hero + body_ + '</article>')

        html_c, shown, comp_nav, details = "", 0, [], []
        for fam, v in fams:
            members = [by[m] for m in v.get("members", []) if m in by]
            if not members:
                continue
            shown += len(members)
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
        screens = sorted({c["name"] for c in data.get("components", []) if c["screen"]})
        html_c += f'<h3>Screens <em>{len(screens)}</em></h3><p class="note">Built from the components above: {e(", ".join(screens))}.</p>'
        # Each component's own page: opens in place of the grid, like a library's component page.
        comp_pages = ('<div class="sheet" id="sheet" hidden><div class="panel">'
                      '<a class="back" href="#components" data-close>← All components</a>' + "".join(details) + '</div></div>')
        sec.append(("components", "Components", (f"{shown} components.", "Tap one for its examples and what it takes."), html_c))

    # ---- page
    word = brand.get("wordmark") or [w.upper() for w in project.split()][:2] or [project.upper()]
    mark = brand.get("mark", "")
    lockup = "".join(f'<span>{e(w)}{f"<sup>{e(mark)}</sup>" if i == len(word) - 1 and mark else ""}</span>' for i, w in enumerate(word))
    # Two views, like a component library: Design (the foundations) and Components
    # (everything built from them). A switch at the top of the menu changes view; the
    # menu below it lists only that view's pages.
    has_c = any(k == "components" for k, *_ in sec)
    dsec = [x for x in sec if x[0] != "components"]
    num = {k: i for i, (k, *_) in enumerate(dsec, 1)}
    nav_d = "".join(f'<a href="#{k}" data-k="{k}"><em>{num[k]:02d}</em>{e(t)}</a>' for k, t, *_ in dsec)
    nav_c = '<a href="#components" data-k="components">Overview</a>' + "".join(
        f'<div class="ng"><a href="#{k}" data-k="{k}">{e(t)}</a></div>'
        + "".join(f'<a class="fl" href="#c-{e(n)}" data-c="{e(n)}">{e(n)}</a>' for n in names)
        for k, t, names in comp_nav)
    switch = ('<div class="seg"><a href="#overview" data-view="design">Design</a>'
              '<a href="#components" data-view="components">Components</a></div>') if has_c else ""
    nav = switch + f'<div class="nv" data-view="design">{nav_d}</div>' + (f'<div class="nv" data-view="components" hidden>{nav_c}</div>' if has_c else "")
    head = lambda k, t, a_, b_, n: (f'<header>{f"""<em class="num">{n:02d}</em>""" if n else ""}<h2>{e(t)}</h2>'
                                   f'<p class="kicker">{e(a_)}<br><span>{e(b_)}</span></p></header>')
    body = '<div class="view" data-view="design">' + "".join(
        f'<section id="{k}">{head(k, t, a_, b_, num[k])}{c}</section>' for k, t, (a_, b_), c in dsec) + '</div>'
    if has_c:
        body += '<div class="view" data-view="components" hidden>' + "".join(
            f'<section id="{k}">{head(k, t, a_, b_, 0)}{c}</section>' for k, t, (a_, b_), c in sec if k == "components") + comp_pages + '</div>'
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(project)} · Design system</title><style>{css_faces}
:root{{--dark:{T['dark']};--light:{T['light']};--acc:{T['accent']};--acc2:{T['accent2']};--glow:{T['glow']};
--d:{f_display};--ed:{f_edit};--line:color-mix(in srgb,var(--light) 14%,transparent);--soft:color-mix(in srgb,var(--light) 62%,transparent);
--card:color-mix(in srgb,var(--light) 5%,var(--dark))}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth;scroll-padding-top:24px}}
body{{margin:0;background:var(--dark);color:var(--light);font:15px/1.55 -apple-system,'SF Pro Text',system-ui,sans-serif;-webkit-font-smoothing:antialiased}}
code{{font:12px/1.4 ui-monospace,'SF Mono',Menlo,monospace;color:var(--soft)}}.dim{{color:var(--soft)}}
/* layout */
.wrap{{display:grid;grid-template-columns:250px 1fr}}
nav{{position:sticky;top:0;height:100vh;padding:40px 28px;border-right:1px solid var(--line);display:flex;flex-direction:column;gap:4px}}
nav .wm{{font:400 30px/1.02 var(--d);letter-spacing:0;margin-bottom:10px}}nav .wm sup{{font-size:.4em;vertical-align:1.1em;margin-left:2px}}nav .wm span{{display:block}}
nav .sub{{font:italic 20px/1 var(--ed);color:var(--acc);margin-bottom:36px}}
nav a{{display:flex;align-items:baseline;gap:12px;color:var(--light);text-decoration:none;font:400 19px/1 var(--d);text-transform:uppercase;letter-spacing:.01em;padding:10px 16px;border-radius:999px;transition:none}}
nav a em{{font:italic 15px var(--ed);color:var(--soft)}}nav a:hover{{color:var(--acc)}}
nav a.on{{background:var(--acc);color:var(--dark);outline:1px dashed color-mix(in srgb,var(--dark) 85%,transparent);outline-offset:-4px}}nav a.on em{{color:var(--dark)}}
nav .soon{{margin-top:auto;font:italic 17px var(--ed);color:var(--soft)}}
nav{{overflow-y:auto}}.nv{{display:flex;flex-direction:column;gap:4px}}.nv[hidden],.view[hidden]{{display:none}}
.seg{{display:flex;gap:4px;padding:4px;border:1px solid var(--line);border-radius:999px;margin-bottom:24px}}
.seg a{{flex:1;justify-content:center;font-size:16px;padding:9px 10px}}.seg a.on{{outline:none}}
nav .ng{{margin:18px 0 2px}}nav .ng a{{font:600 11px/1 system-ui;letter-spacing:.14em;color:var(--soft);padding:6px 16px}}nav .ng a.on{{background:none;color:var(--acc);outline:none}}
nav a.fl{{font:400 15px/1.1 -apple-system,system-ui,sans-serif;text-transform:none;letter-spacing:0;padding:6px 16px 6px 28px;color:var(--soft)}}nav a.fl:hover{{color:var(--acc)}}
main{{padding:0 72px 140px;min-width:0}}section:first-child{{padding-top:72px}}
section{{padding:96px 0;border-bottom:1px solid var(--line)}}
header{{display:grid;grid-template-columns:auto 1fr;column-gap:28px;align-items:end;margin-bottom:56px}}
.num{{font:italic 400 40px/1 var(--ed);color:var(--acc);grid-row:1}}
h2{{margin:0;font:400 clamp(72px,9vw,140px)/.8 var(--d);text-transform:uppercase;letter-spacing:-.02em}}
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
/* illustration */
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
.clist{{list-style:none;margin:0;padding:0}}.clist a{{display:grid;grid-template-columns:240px 1fr 50px;gap:18px;padding:10px 0;border-bottom:1px solid var(--line);align-items:baseline;color:inherit;text-decoration:none}}
.clist b{{font:400 17px/1 var(--d)}}.clist span{{font:italic 16px/1.3 var(--ed);color:var(--soft)}}.clist a:hover b{{color:var(--acc)}}
.sheet[hidden]{{display:none}}.panel{{padding:64px 0 40px;max-width:1040px}}
.back{{display:inline-block;margin-bottom:40px;color:var(--soft);text-decoration:none;font:italic 18px var(--ed)}}.back:hover{{color:var(--acc)}}
nav a.fl.on{{background:none;outline:none;color:var(--acc)}}
.cd h3{{margin:6px 0 14px;font:400 clamp(44px,6vw,76px)/.9 var(--d);text-transform:none;letter-spacing:-.01em}}.cdk{{margin:0;font:italic 18px var(--ed);color:var(--acc)}}
.cdpills{{display:flex;gap:8px;margin-bottom:16px}}.cd .cdoc{{font:italic 22px/1.3 var(--ed);max-width:640px;margin:0 0 28px}}
.cdhero{{border-radius:28px;border:1px solid var(--line);display:grid;place-items:center;padding:28px;min-height:260px}}.cdhero img,.cdpic img{{max-width:100%;height:auto;display:block}}
.cdb{{display:grid;grid-template-columns:160px 1fr;gap:24px;padding:28px 0;border-bottom:1px solid var(--line)}}.cdb h4{{margin:0;font:400 18px/1.2 var(--d);text-transform:uppercase;letter-spacing:.02em}}.cdb p{{margin:0 0 6px}}
.cdb a{{color:var(--acc)}}.cdex{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:20px}}.cdex figure{{margin:0}}
.cdpic{{aspect-ratio:4/3;border-radius:20px;border:1px solid var(--line);display:grid;place-items:center;padding:12px}}.cdpic{{position:relative}}.cdpic img{{position:absolute;inset:12px;margin:auto;max-width:calc(100% - 24px);max-height:calc(100% - 24px);height:auto;object-fit:contain}}
.cdex figcaption{{margin-top:8px;font:italic 16px var(--ed);color:var(--soft)}}
.cdt{{border-collapse:collapse;width:100%;font-size:13px}}.cdt th{{text-align:left;font-weight:600;color:var(--soft);font-size:11px;text-transform:uppercase;letter-spacing:.1em;padding:0 12px 8px 0}}.cdt td{{padding:9px 12px 9px 0;border-top:1px solid var(--line);vertical-align:top}}.cdt code{{color:var(--acc)}}
.cv{{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12px}}.cv b{{font-weight:600;margin-right:4px}}.cv i,.ctk i{{font-style:normal;border:1px solid var(--line);border-radius:999px;padding:3px 9px;font-size:11.5px}}
.cv i{{border-color:var(--acc);color:var(--acc)}}.ctk{{display:flex;flex-wrap:wrap;gap:5px}}.ctk i{{color:var(--soft)}}.cm{{font-size:12px;color:var(--soft)}}
footer{{padding:80px 0 0;display:flex;justify-content:space-between;align-items:end;gap:20px}}footer .wm{{font:400 64px/1 var(--d);letter-spacing:0}}footer .wm sup{{font-size:.35em;vertical-align:1.2em;margin-left:3px}}footer .wm span{{display:block}}footer p{{font:italic 20px var(--ed);color:var(--soft);max-width:340px;text-align:right;margin:0}}
@media(prefers-reduced-motion:reduce){{.track i{{transition:none}}}}
@media(max-width:1000px){{.effect{{grid-template-columns:1fr}}.effect-sw{{grid-template-columns:repeat(2,1fr)}}.wrap{{grid-template-columns:1fr}}nav{{position:static;height:auto;flex-direction:row;flex-wrap:wrap;padding:20px}}nav .wm,nav .sub,nav .soon{{display:none}}
main{{padding:0 20px 80px}}.tiles{{grid-template-columns:repeat(2,1fr)}}.spec{{grid-template-columns:1fr}}.wh{{text-align:left}}.bar{{grid-template-columns:36px 1fr 40px}}.bar .pill{{grid-column:2}}.mo{{grid-template-columns:1fr 40px}}.track{{grid-column:1/-1}}.nv{{flex-direction:row;flex-wrap:wrap}}.seg{{flex-basis:100%;margin-bottom:8px}}nav .ng{{margin:0}}nav a.fl{{display:none}}
.panel{{padding:40px 0}}.cdb{{grid-template-columns:1fr;gap:12px}}.clist a{{grid-template-columns:1fr 50px}}.clist span{{display:none}}}}
</style></head><body>
<div class="wrap"><nav><div class="wm">{lockup}</div><div class="sub">Design system</div>{nav}{'' if has_c else '<div class="soon">Components, coming next.</div>'}</nav>
<main>{body}<footer><div class="wm">{lockup}</div><p>Generated from the code on {date.today().strftime('%-d %B %Y')}. Nothing here is maintained by hand.</p></footer></main></div>
<script>
const links=[...document.querySelectorAll('nav .nv a[data-k]')];
const viewOf=h=>/^#(c-|f-|components)/.test(h)?'components':'design';
const setView=v=>{{document.querySelectorAll('.view,.nv').forEach(x=>x.hidden=x.dataset.view!==v);
  document.querySelectorAll('.seg a').forEach(a=>a.classList.toggle('on',a.dataset.view===v))}};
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
    document.querySelectorAll('nav a.fl').forEach(l=>l.classList.toggle('on',l.dataset.c===n));scrollTo(0,0);return true}};
  const hide=()=>{{if(sheet.hidden)return;sheet.hidden=true;document.getElementById('components').hidden=false;document.querySelectorAll('nav a.fl.on').forEach(l=>l.classList.remove('on'))}};
  const fromHash=()=>{{if(location.hash.startsWith('#c-'))setView('components');const m=location.hash.match(/^#c-(.+)$/);m&&show(decodeURIComponent(m[1]))?0:hide()}};
  document.addEventListener('click',ev=>{{const a=ev.target.closest('a[data-c]');if(a){{ev.preventDefault();setView('components');if(show(a.dataset.c))history.pushState(null,'','#c-'+a.dataset.c);return}}
    const h=ev.target.closest('a[href^="#"]');if(h&&!sheet.hidden){{hide()}}}});
  document.addEventListener('keydown',ev=>{{if(ev.key==='Escape'&&!sheet.hidden){{hide();history.pushState(null,'','#components');scrollTo(0,0)}}}});
  window.addEventListener('popstate',fromHash);fromHash();
}}
</script></body></html>"""
    with open(os.path.join(out, "index.html"), "w") as fh:
        fh.write(page)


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

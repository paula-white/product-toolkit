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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ds_core import *  # noqa: E402,F401,F403  shared maths, histograms and the docs page

SKIP_DIR_PATTERNS = ["*Tests", "*UITests", "*Tests*"]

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

"""Tailwind CSS for ds_web.py.

Reads the theme (tailwind.config.* for v3, @theme blocks for v4, Tailwind's own default theme for the
rest: the project's node_modules/tailwindcss when installed, else tailwind_defaults.json) and every
utility class in the code: class="" and className, :class, cn() / clsx() / twMerge() / cva() / tv(),
tw`` and @apply. Each utility becomes the same record the CSS scanner makes (a colour, a type size, a
spacing value…), and each element's class list is read together, so text and background colours make
a contrast pair and focus:outline-none without a focus ring is caught.

Standard library only. Never runs the project's code: the config is read as text.
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_NAMES = ("tailwind.config.js", "tailwind.config.cjs", "tailwind.config.mjs", "tailwind.config.ts")
SKIP_DIRS = {"node_modules", ".git", "dist", "build", "out", ".next", "coverage", "vendor"}
NUMS = r"-?(?:\d+\.?\d*|\.\d+)"
sys.path.insert(0, HERE)
from ds_core import WEIGHTS  # noqa: E402
WEIGHT_OF = {str(v): k for k, v in WEIGHTS.items()}
STATES = ("hover", "focus", "focus-visible", "active", "disabled")
COLOR_UTIL = re.compile(r"(bg|text|border(?:-[xytrblse])?|ring-offset|ring|outline|fill|stroke|from|via|to|divide|"
                        r"placeholder|decoration|accent|caret|shadow)-(.+)$")
SPACE_UTIL = re.compile(r"(p|px|py|pt|pr|pb|pl|ps|pe|m|mx|my|mt|mr|mb|ml|ms|me|gap-x|gap-y|gap|space-x|space-y)-(.+)$")
RADIUS_UTIL = re.compile(r"rounded(?:-(t|r|b|l|tl|tr|br|bl|s|e|ss|se|es|ee))?(?:-(.+))?$")
EDGES = {"x": "horizontal", "y": "vertical", "t": "top", "r": "right", "b": "bottom", "l": "left", "s": "leading", "e": "trailing"}


# ---------------------------------------------------------------- finding Tailwind

def config_files(root):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and not x.startswith("."))
        out += [os.path.join(d, f) for f in sorted(files) if f in CONFIG_NAMES]
    return out


def installed(root):
    """(major version, package dir) of the project's own tailwindcss, if installed."""
    for base in [root] + [os.path.dirname(c) for c in config_files(root)]:
        pk = os.path.join(base, "node_modules", "tailwindcss", "package.json")
        if os.path.exists(pk):
            try:
                with open(pk) as fh:
                    return int(json.load(fh)["version"].split(".")[0]), os.path.dirname(pk)
            except (ValueError, KeyError, json.JSONDecodeError):
                pass
    return None, None


def detect(root, sources):
    """3, 4 or None: whether the project uses Tailwind, and which major version."""
    v4 = any(re.search(r"@import\s+['\"]tailwindcss['\"]|@theme\b", t) for r, t in sources.items() if r.endswith((".css", ".pcss", ".scss")))
    v3 = any(re.search(r"@tailwind\s+(?:base|components|utilities)\b", t) for t in sources.values()) or bool(config_files(root))
    major, _ = installed(root)
    try:
        with open(os.path.join(root, "package.json")) as fh:
            pkg = json.load(fh)
        dep = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}.get("tailwindcss")
        if dep and major is None:
            m = re.search(r"\d+", dep)
            major = int(m.group(0)) if m else None
        v3 = v3 or bool(dep)
    except (OSError, ValueError):
        pass
    if v4 or (major and major >= 4 and (v3 or v4)):
        return 4
    return 3 if v3 else None


# ---------------------------------------------------------------- reading a config without running it

class Obj(dict):
    """A parsed JS object that remembers where each key was written."""
    def __init__(self):
        super().__init__()
        self.pos = {}


class JSReader:
    """Just enough of JavaScript to read a Tailwind config's theme: objects, arrays, strings and numbers.
    Anything else (require(), spreads, functions) reads as None and is skipped."""
    WS = re.compile(r"(?:\s+|//[^\n]*|/\*.*?\*/)+", re.S)
    STR = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`")

    def __init__(self, text, i=0):
        self.t, self.i = text, i

    def ws(self):
        m = self.WS.match(self.t, self.i)
        if m:
            self.i = m.end()

    def value(self):
        self.ws()
        c = self.t[self.i:self.i + 1]
        if c == "{":
            return self.obj()
        if c == "[":
            return self.arr()
        if c and c in "'\"`":
            m = self.STR.match(self.t, self.i)
            if m:
                self.i = m.end()
                s = m.group(0)[1:-1]
                self.ws()
                if self.t[self.i:self.i + 1] in ("", ",", "}", "]"):
                    return None if c == "`" and "${" in s else s
        m = re.compile(NUMS + r"(?=\s*[,}\]])").match(self.t, self.i)
        if m:
            self.i = m.end()
            return m.group(0)
        return self.skip()

    def skip(self):
        depth = 0
        while self.i < len(self.t):
            c = self.t[self.i]
            if c in "'\"`":
                m = self.STR.match(self.t, self.i)
                self.i = m.end() if m else self.i + 1
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    return None
                depth -= 1
            elif c == "," and depth == 0:
                return None
            self.i += 1
        return None

    def comma(self):
        self.ws()
        if self.t[self.i:self.i + 1] == ",":
            self.i += 1

    def arr(self):
        self.i += 1
        out = []
        while self.i < len(self.t):
            self.ws()
            if self.t[self.i] == "]":
                self.i += 1
                return out
            out.append(self.value())
            self.comma()
        return out

    def obj(self):
        self.i += 1
        out = Obj()
        while self.i < len(self.t):
            self.ws()
            c = self.t[self.i]
            if c == "}":
                self.i += 1
                return out
            if self.t.startswith("...", self.i):
                self.skip()
                self.comma()
                continue
            km = re.compile(r"'([^']*)'|\"([^\"]*)\"|([\w$-]+)").match(self.t, self.i)
            if not km:
                self.skip()
                self.comma()
                continue
            key, at = next(g for g in km.groups() if g is not None), self.i
            self.i = km.end()
            self.ws()
            if self.t[self.i:self.i + 1] == ":":
                self.i += 1
                out[key], out.pos[key] = self.value(), at
            else:
                self.skip()  # shorthand or method
            self.comma()
        return out


def read_config(path):
    """theme from a tailwind.config file as (theme, text), or ({}, text)."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    m = re.search(r"\btheme\s*:\s*\{", text)
    if not m:
        return Obj(), text
    return JSReader(text, m.end() - 1).value() or Obj(), text


# ---------------------------------------------------------------- the theme

NAMESPACES_V4 = [("color", "colors"), ("text", "fontSize"), ("radius", "borderRadius"), ("shadow", "boxShadow"),
                 ("breakpoint", "screens"), ("font-weight", "fontWeight"), ("font", "fontFamily"), ("spacing", "spacing"),
                 ("ease", "transitionTimingFunction")]
KEYS = ("colors", "spacing", "fontSize", "fontWeight", "fontFamily", "borderRadius", "boxShadow", "screens", "opacity",
        "transitionDuration", "transitionTimingFunction")


def flat(d, prefix=""):
    """{"brand": {"DEFAULT": x, "50": y}} -> brand, brand-50."""
    for k, v in d.items():
        name = prefix if k == "DEFAULT" and prefix else (f"{prefix}-{k}" if prefix else k)
        if isinstance(v, dict):
            yield from flat(v, name)
        elif isinstance(v, list) and v and isinstance(v[0], str):
            yield name, v[0] if k != "fontFamily" else ", ".join(x for x in v if isinstance(x, str))
        elif isinstance(v, str):
            yield name, v


class Theme:
    """Every key a class can name, by namespace, with its raw value; which keys the project wrote
    itself (tokens) and where."""

    def __init__(self, version, root, ctx, parse_color):
        self.version, self.ctx, self.parse_color = version, ctx, parse_color
        with open(os.path.join(HERE, "tailwind_defaults.json")) as fh:
            dflt = json.load(fh)
        base = json.loads(json.dumps(dflt["v3"]))
        if version == 4:
            base["borderRadius"] = dict(dflt["v4"]["borderRadius"])
        self.ns = {k: dict(flat(base.get(k, {}))) for k in KEYS}
        self.spacing_unit = None if version == 3 else ctx.px(*re.fullmatch(r"(" + NUMS + r")(px|rem)", dflt["v4"]["spacing"]).groups())
        self.palette = "Tailwind 3 default palette (bundled)"
        self.tokens = {}   # (ns, key) -> {"token": usage key, "file", "line", "code", "raw"}
        self.config = None
        major, pkg = installed(root)
        if version == 4:
            self.palette = "Tailwind 3 default palette standing in for 4's (install the project to read its own)"
            css = os.path.join(pkg, "theme.css") if pkg else None
            if css and os.path.exists(css):
                with open(css, encoding="utf-8") as fh:
                    self.read_theme_vars(re.findall(r"--([\w.-]+)\s*:\s*([^;]+);", fh.read()), own=False)
                self.palette = f"Tailwind {major} default theme (node_modules)"
            self.read_theme_vars([(n[2:], v) for n, v in ctx.tokens.items() if n.startswith("--") and
                                  ctx.token_meta[n][2].startswith("@theme")], own=True)
        else:
            colors = os.path.join(pkg, "lib", "public", "colors.js") if pkg else None
            if colors and os.path.exists(colors):
                with open(colors, encoding="utf-8") as fh:
                    text = fh.read()
                m = re.search(r"(?:exports\.default|module\.exports|export default)\s*=?\s*\{", text)
                parsed = JSReader(text, m.end() - 1).value() if m else None
                if parsed:
                    self.ns["colors"] = dict(flat(parsed))
                    self.palette = f"Tailwind {major} default palette (node_modules)"
            for path in config_files(root)[:1]:
                self.config = os.path.relpath(path, root)
                self.read_config(path)

    def read_theme_vars(self, pairs, own):
        """v4: --color-brand-500 is bg-brand-500, --spacing is the step every p-*, m-* and gap-* is a multiple of."""
        for name, val in pairs:
            val = val.strip()
            if "--" in name[1:] and re.search(r"--(?:line-height|letter-spacing|font-weight)$", name):
                continue  # --text-sm--line-height and friends
            for prefix, ns in NAMESPACES_V4:
                if name == prefix and ns == "spacing":
                    m = re.fullmatch(r"(" + NUMS + r")(px|rem)", self.ctx.resolve(val))
                    if m:
                        self.spacing_unit = self.ctx.px(*m.groups())
                    break
                if name.startswith(prefix + "-"):
                    key = name[len(prefix) + 1:]
                    if key == "*":
                        if val == "initial":
                            self.ns[ns] = {}  # --color-*: initial clears the default palette
                        break
                    if prefix == "font" and key.startswith("weight-"):
                        continue
                    self.ns[ns][key] = val
                    if own:
                        self.tokens[(ns, key)] = {"token": "root.--" + name, "raw": val}
                    break

    def read_config(self, path):
        theme, text = read_config(path)
        rel = self.config
        ext = theme.get("extend") if isinstance(theme.get("extend"), dict) else Obj()
        for k in KEYS:
            for src, replace in ((theme, True), (ext, False)):
                v = src.get(k)
                if not isinstance(v, dict):
                    continue
                vals = dict(flat(v))
                if replace:
                    self.ns[k] = {}
                self.ns[k].update(vals)
                at = src.pos.get(k, 0)
                for key, raw in vals.items():
                    leaf = key.split("-")[-1] if k == "colors" else key
                    km = re.search(r"['\"]?" + re.escape(leaf) + r"['\"]?\s*:", text[at:])
                    ln = text.count("\n", 0, at + (km.start() if km else 0)) + 1
                    self.tokens[(k, key)] = {"token": "tw." + {"colors": "color", "spacing": "spacing", "fontSize": "text",
                                                               "borderRadius": "radius", "boxShadow": "shadow", "screens": "breakpoint",
                                                               "fontFamily": "font", "fontWeight": "font-weight"}.get(k, k) + "-" + key,
                                             "raw": raw, "file": rel, "line": ln,
                                             "selector": "theme.extend." + k if not replace else "theme." + k}

    # ---- values
    def color(self, raw):
        """(hex, alpha) for a theme colour or an arbitrary [#hex], or None."""
        v = self.ctx.resolve(raw.replace("<alpha-value>", "1").replace("_", " "))
        # hsl(var(--primary)) with --primary: 222 47% 11%: the shadcn/ui pattern
        return self.parse_color(v.strip())

    def length(self, raw):
        m = re.fullmatch(r"(" + NUMS + r")(px|rem)?", self.ctx.resolve(raw).strip())
        return self.ctx.px(*m.groups()) if m else None

    def spacing(self, key):
        if key in self.ns["spacing"]:
            return self.length(self.ns["spacing"][key])
        if key == "px":
            return 1.0
        if self.spacing_unit and re.fullmatch(r"\d+(?:\.5|\.25|\.75)?", key):
            return round(float(key) * self.spacing_unit, 2)
        if key.startswith("[") and key.endswith("]"):
            return self.length(key[1:-1])
        return None

    def screen_px(self, key):
        v = self.ns["screens"].get(key)
        if isinstance(v, str):
            return self.length(v)
        return None

    def css_var_of(self, raw):
        """hsl(var(--primary)) -> --primary: a config colour that's a CSS variable counts as a use of it."""
        m = re.search(r"var\(\s*(--[\w-]+)", raw or "")
        return m.group(1) if m else None


# ---------------------------------------------------------------- class lists in the code

STR_RE = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"|`([^`]*)`")


def _balanced(text, i, open_, close):
    depth = 0
    for j in range(i, min(len(text), i + 20000)):
        if text[j] == open_:
            depth += 1
        elif text[j] == close:
            depth -= 1
            if depth == 0:
                return j + 1
    return len(text)


def _tokens(s, base):
    return [(base + m.start(), m.group(0)) for m in re.finditer(r"[^\s'\"`{}()]+", s) if "${" not in m.group(0)]


def _strings(text, a, b):
    """Class tokens in every string literal between a and b, inside ${} too."""
    out = []
    for m in STR_RE.finditer(text, a, b):
        g = next(i for i in (1, 2, 3) if m.group(i) is not None)
        body, start = m.group(g), m.start(g)
        if g == 3 and "${" in body:
            for hm in re.finditer(r"\$\{", body):
                end = _balanced(body, hm.end() - 1, "{", "}")
                out += _strings(text, start + hm.end(), start + end - 1)
            body = re.sub(r"\$\{(?:[^{}]|\{[^{}]*\})*\}", lambda x: " " * len(x.group(0)), body)
        out += _tokens(body, start)
    return out


def _tag(text, pos):
    lt = text.rfind("<", 0, pos)
    if lt < 0 or ">" in text[lt:pos].replace("=>", ""):
        return None
    m = re.match(r"<([A-Za-z][\w.-]*)", text[lt:])
    return m.group(1) if m else None


def class_lists(rel, text):
    """Every element's classes: [{"pos", "tag", "tokens": [(pos, class)], "kind"}]."""
    out, spans = [], []
    is_style = rel.endswith((".css", ".scss", ".less", ".pcss"))
    if not is_style:
        for m in re.finditer(r"(?<![\w-])(:class|v-bind:class|\[ngClass\]|\[class\]|class:list|className|class|tw)\s*=\s*", text):
            j, attr = m.end(), m.group(1)
            c = text[j:j + 1]
            if c in "\"'":
                end = text.find(c, j + 1)
                if end < 0:
                    continue
                expr = attr.startswith((":", "v-bind", "[")) or attr == "class:list"
                toks = _strings(text, j + 1, end) if expr else _tokens(text[j + 1:end], j + 1)
                spans.append((j, end))
            elif c == "{":
                end = _balanced(text, j, "{", "}")
                toks = _strings(text, j, end)
                spans.append((j, end))
            else:
                continue
            out.append({"pos": m.start(), "tag": _tag(text, m.start()), "tokens": toks})
        for m in re.finditer(r"\b(cn|clsx|cx|classnames|classNames|twMerge|twJoin|cva|tv)\(", text):
            if any(a <= m.start() < b for a, b in spans):
                continue
            end = _balanced(text, m.end() - 1, "(", ")")
            spans.append((m.start(), end))
            if m.group(1) in ("cva", "tv"):  # each variant's classes are their own element
                for sm in STR_RE.finditer(text, m.end(), end):
                    g = next(i for i in (1, 2, 3) if sm.group(i) is not None)
                    toks = _tokens(sm.group(g), sm.start(g))
                    if toks:
                        out.append({"pos": sm.start(), "tag": None, "tokens": toks})
            else:
                out.append({"pos": m.start(), "tag": _tag(text, m.start()), "tokens": _strings(text, m.end(), end)})
        for m in re.finditer(r"\btw(?:\.\w+)?`([^`]*)`", text):
            out.append({"pos": m.start(), "tag": None, "tokens": _tokens(m.group(1), m.start(1))})
    for m in re.finditer(r"@apply\s+([^;{}]+)", text):
        sel = text[:m.start()].rsplit("}", 1)[-1].rsplit("{", 1)[0].strip().split("\n")[-1].strip()
        out.append({"pos": m.start(), "tag": None, "apply": sel[:60], "tokens": _tokens(m.group(1), m.start(1))})
    return out


def split_class(tok):
    """md:hover:!bg-blue-500/50 -> (["md", "hover"], "bg-blue-500/50", important, negative)."""
    parts, depth, cur = [], 0, ""
    for ch in tok:
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        if ch == ":" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    util = cur
    important = util.startswith("!") or util.endswith("!")
    util = util.strip("!")
    neg = util.startswith("-")
    return parts, util.lstrip("-"), important, neg


def color_key(val):
    """blue-500/50 -> ("blue-500", 0.5); [#3d5afe] -> ("[#3d5afe]", None)."""
    m = re.fullmatch(r"(.+?)/(\d+|\[[\d.]+\])", val)
    if m and not val.startswith("["):
        a = m.group(2).strip("[]")
        return m.group(1), (float(a) / 100 if "." not in a and float(a) > 1 else float(a))
    if val.startswith("[") and "]/" in val:
        k, a = val.rsplit("/", 1)
        a = a.strip("[]")
        return k, (float(a) / 100 if float(a) > 1 else float(a))
    return val, None


# ---------------------------------------------------------------- utilities -> records

class Scan:
    def __init__(self, theme, default_family):
        self.th, self.default_family = theme, default_family
        self.usage, self.used_in = Counter(), defaultdict(set)
        self.palette_used = {}  # key -> hex for default-palette colours (not the project's own)

    def use(self, ns, key, rel):
        t = self.th.tokens.get((ns, key))
        if t:
            self.usage[t["token"]] += 1
            self.used_in[t["token"]].add(rel)
            cv = self.th.css_var_of(t["raw"])
            if cv and cv in self.th.ctx.tokens:
                self.usage["root." + cv] += 1
                self.used_in["root." + cv].add(rel)
            return True
        return False

    def colour(self, prefix, val, rel):
        """(hex, alpha, label) for a colour utility's value, or None (it's a width, a size, or unknown)."""
        key, alpha = color_key(val)
        if key.startswith(("[", "(")):
            inner = key[1:-1]
            inner = re.sub(r"^color:", "", inner)
            if key.startswith("(") or inner.startswith("--"):
                inner = f"var({inner})"
            c = self.th.color(inner)
            if not c:
                return None
            if re.match(r"var\(\s*(--[\w-]+)", inner):
                name = re.match(r"var\(\s*(--[\w-]+)", inner).group(1)
                self.usage["root." + name] += 1
                self.used_in["root." + name].add(rel)
                return c[0], alpha if alpha is not None else c[1], "token"
            return c[0], alpha if alpha is not None else c[1], "arbitrary"
        raw = self.th.ns["colors"].get(key)
        if raw is None or key in ("transparent", "current", "inherit"):
            return None
        c = self.th.color(raw)
        if not c:
            return None
        if not self.use("colors", key, rel):
            self.palette_used[key] = c[0]
            self.usage["tw.color-" + key] += 1
            self.used_in["tw.color-" + key].add(rel)
        return c[0], alpha if alpha is not None else c[1], key

    def element(self, rel, text, el, inv, line_of):
        base, by_state, bps = [], defaultdict(list), set()
        for pos, tok in el["tokens"]:
            variants, util, important, neg = split_class(tok)
            if any(v in ("dark", "print") or v.startswith(("group-", "peer-", "aria-", "data-", "supports-", "@")) for v in variants):
                continue  # other themes and other elements' states aren't this element's base look
            screens = [v for v in variants if self.th.screen_px(v) is not None or re.fullmatch(r"(?:min|max)-\[.+\]|max-\w+", v)]
            states = [v for v in variants if v in STATES]
            other = [v for v in variants if v not in screens and v not in states]
            if other:
                continue
            for s in screens:
                m = re.fullmatch(r"(min|max)-\[(.+)\]", s)
                if m:
                    v = self.th.length(m.group(2))
                    if v:
                        bps.add((v, m.group(1), pos, tok))
                elif s.startswith("max-") and self.th.screen_px(s[4:]):
                    bps.add((self.th.screen_px(s[4:]), "max", pos, tok))
                elif self.th.screen_px(s):
                    bps.add((self.th.screen_px(s), "min", pos, tok))
            rec = (pos, util, neg, tok)
            (by_state[states[-1]] if states else base).append(rec)
        tag = el.get("tag")
        view = (f"<{tag}>" if tag else "@apply " + el["apply"] if el.get("apply") else "class list")
        ln0 = line_of(el["pos"])

        def add(cat, pos, value, tok, **extra):
            inv[cat].append(dict({"file": rel, "line": line_of(pos), "value": value, "code": tok[:160], "view": view, "tailwind": True}, **extra))

        font = {}
        motion = {}
        for pos, util, neg, tok in base + [r for rs in by_state.values() for r in rs]:
            cm = COLOR_UTIL.match(util)
            if cm:
                prefix, val = cm.groups()
                if prefix == "text" and (val in self.th.ns["fontSize"] or (val.startswith("[") and self.th.length(val[1:-1].replace("length:", "")))):
                    pass  # a size, below
                else:
                    c = self.colour(prefix, val, rel)
                    if c:
                        add("colors", pos, c[0], tok, kind="literal" if c[2] == "arbitrary" else "token", opacity=c[1],
                            token=None if c[2] in ("arbitrary", "token") else c[2])
                        continue
            if neg:
                continue
            sm = SPACE_UTIL.match(util)
            if sm:
                v = self.th.spacing(sm.group(2))
                if sm.group(2) in self.th.ns["spacing"]:
                    self.use("spacing", sm.group(2), rel)
                if v and v > 0:
                    p = sm.group(1)
                    add("spacing", pos, float(v), tok, source="gap" if p.startswith(("gap", "space")) else "padding" if p[0] == "p" else "margin",
                        edges=EDGES.get(p[-1], "all") if len(p) == 2 and not p.startswith("ga") else "all")
                continue
            rm = RADIUS_UTIL.match(util)
            if rm:
                key = rm.group(2) or "DEFAULT"
                raw = self.th.ns["borderRadius"].get(key) or (key[1:-1] if key.startswith("[") else None)
                v = self.th.length(raw) if raw else None
                self.use("borderRadius", key, rel)
                if v and 0 < v < 999:
                    add("radii", pos, float(v), tok)
                continue
            if util.startswith("text-"):
                key = util[5:]
                raw = self.th.ns["fontSize"].get(key) or (key[1:-1].replace("length:", "") if key.startswith("[") else None)
                v = self.th.length(raw) if raw else None
                self.use("fontSize", key, rel)
                if v:
                    font.setdefault("size", (pos, v, tok, bool(re.search(r"rem", raw))))
                    font.setdefault("sizes", []).append((pos, v, tok, bool(re.search(r"rem", raw))))  # text-base md:text-lg: two sizes
                continue
            if util.startswith("font-"):
                key = util[5:]
                w = self.th.ns["fontWeight"].get(key) or (key[1:-1] if re.fullmatch(r"\[\d{3}\]", key) else None)
                if w:
                    font.setdefault("weight", WEIGHT_OF.get(str(w), "regular"))
                    self.use("fontWeight", key, rel)
                elif key in self.th.ns["fontFamily"]:
                    fam = self.th.ns["fontFamily"][key].split(",")[0].strip().strip("'\"")
                    font.setdefault("family", "system" if fam in ("ui-sans-serif", "system-ui", "ui-serif", "ui-monospace") else fam)
                    self.use("fontFamily", key, rel)
                continue
            if util == "shadow" or util.startswith("shadow-"):
                key = util[7:] or "DEFAULT"
                if key in self.th.ns["boxShadow"] and key != "none":
                    self.use("boxShadow", key, rel)
                    add("shadows", pos, util, tok, css=self.th.ns["boxShadow"][key], color=None)
                elif key.startswith("["):
                    add("shadows", pos, util, tok, css=key[1:-1].replace("_", " "), color=None)
                continue
            if util.startswith("opacity-"):
                key = util[8:]
                raw = self.th.ns["opacity"].get(key) or (key[1:-1] if key.startswith("[") else None)
                try:
                    v = float(raw) if raw else None
                except ValueError:
                    v = None
                if v is not None and 0 < v < 1:
                    add("opacity", pos, v, tok)
                continue
            if util.startswith("duration-"):
                key = util[9:]
                raw = self.th.ns["transitionDuration"].get(key) or (key + "ms" if key.isdigit() else key[1:-1] if key.startswith("[") else "")
                m = re.fullmatch(r"(" + NUMS + r")(ms|s)", raw or "")
                if m:
                    motion["dur"] = (pos, float(m.group(1)) / (1000 if m.group(2) == "ms" else 1), tok)
            elif util.startswith("ease-"):
                motion["ease"] = {"in": "ease-in", "out": "ease-out", "in-out": "ease-in-out", "linear": "linear"}.get(util[5:], util)
            elif util == "transition" or util.startswith("transition-"):
                motion.setdefault("on", (pos, tok))
        for pos, v, tok, scales in font.get("sizes", []):
            add("fonts", pos, float(v), tok, family=font.get("family") or self.default_family, size=float(v), weight=font.get("weight"), scales=scales)
        if "family" in font and not font.get("sizes"):
            inv["font_families"].append({"file": rel, "line": ln0, "value": font["family"], "code": "font-family", "tailwind": True})
        if "on" in motion or "dur" in motion:
            pos, dur, tok = motion.get("dur") or (motion["on"][0], 0.15, motion["on"][1])  # transition alone is 150ms
            add("motion", pos, f"{motion.get('ease', 'ease-in-out')} {dur:g}s", tok)
        seen_bp = set()
        for v, edge, pos, tok in sorted(bps):
            if (v, edge) not in seen_bp:  # one per element: md:p-4 md:text-lg is one breakpoint, used once
                seen_bp.add((v, edge))
                add("breakpoints", pos, float(v), tok, edge=edge)
        return base, by_state, view, font

    def pairs_and_states(self, rel, base, by_state, view, font, ln, inv, ctx, contrast, blend):
        """Text on background in one class list (WCAG 2.2 AA), and its focus, hover and disabled styles."""
        def colours(recs, prefixes):
            for pos, util, neg, tok in recs:
                cm = COLOR_UTIL.match(util)
                if cm and cm.group(1) in prefixes:
                    key, alpha = color_key(cm.group(2))
                    raw = self.th.ns["colors"].get(key) if not key.startswith(("[", "(")) else key[1:-1]
                    c = self.th.color(raw) if raw else None
                    if c and not (cm.group(1) == "text" and key in self.th.ns["fontSize"]):
                        yield c[0], alpha if alpha is not None else c[1], tok
        fg = next(colours(base, ("text",)), None)
        bg = next(colours(base, ("bg",)), None)
        page = getattr(ctx, "page_bg", None) or "#FFFFFF"
        if fg and not re.search(r"disabled", view):
            under = page if not bg else (bg[0] if bg[1] is None else blend(bg[0], bg[1], page))
            seen = fg[0] if fg[1] is None else blend(fg[0], fg[1], under)
            px = font.get("size", (0, 0))[1] if font.get("size") else None
            large = bool(px and (px >= 24 or (px >= 18.66 and font.get("weight") in ("bold", "heavy", "black"))))
            need = 3 if large else 4.5
            r = contrast(seen, under)
            inv["contrast"].append({"file": rel, "line": ln, "value": round(r, 2), "need": need, "pass": r >= need,
                                    "fg": fg[0] + (f" @{fg[1]:g}" if fg[1] is not None else ""), "bg": under,
                                    "tier": "same rule" if bg else "page", "view": view, "code": fg[2] + (" " + bg[2] if bg else ""),
                                    "tailwind": True})
        base_utils = {u for _, u, _, _ in base}
        key = f"{view} {rel}:{ln}"
        kill_base = base_utils & {"outline-none", "outline-hidden", "outline-0"}
        for state, recs in by_state.items():
            utils = {u for _, u, _, _ in recs}
            if state in ("focus", "focus-visible"):
                kill = bool(utils & {"outline-none", "outline-hidden", "outline-0"})
                ring = sorted(u for u in utils if re.match(r"(ring|outline|border|shadow)(-|$)", u) and u not in ("outline-none", "outline-hidden", "outline-0", "ring-0", "shadow-none"))
                hexes = [c[0] + (f" @{c[1]:g}" if c[1] is not None else "") for c in colours(recs, ("ring", "outline", "border"))]
                inv["states"].append({"file": rel, "line": ln, "value": state, "base": key, "removes": kill,
                                      "ring": " ".join(ring) + (f" ({', '.join(hexes)})" if hexes and ring else ""),
                                      "view": view, "code": " ".join(t for *_, t in recs)[:160], "tailwind": True})
            elif state in ("hover", "active", "disabled"):
                op = next((u[8:] for u in utils if u.startswith("opacity-")), None)
                op = self.th.ns["opacity"].get(op) if op else None
                inv["states"].append({"file": rel, "line": ln, "value": state, "base": key, "view": view,
                                      "colors": [c[0] + (f" @{c[1]:g}" if c[1] is not None else "") for c in colours(recs, ("bg", "text", "border"))],
                                      "opacity": op, "code": " ".join(t for *_, t in recs)[:160], "tailwind": True})
        if kill_base and not any(s in by_state for s in ("focus", "focus-visible")):
            inv["states"].append({"file": rel, "line": ln, "value": "base", "base": key, "removes": True, "ring": "",
                                  "view": view, "code": " ".join(t for *_, t in base)[:160], "tailwind": True})


def scan(sources, theme, ctx, inv, default_family, helpers):
    """Every class list in the code -> inventory records. Returns the Scan (usage of theme keys)."""
    sc = Scan(theme, default_family)
    for rel, text in sources.items():
        for el in class_lists(rel, text):
            lo = lambda pos, text=text: text.count("\n", 0, pos) + 1
            base, by_state, view, font = sc.element(rel, text, el, inv, lo)
            sc.pairs_and_states(rel, base, by_state, view, font, lo(el["pos"]), inv, ctx, helpers["contrast"], helpers["blend"])
    return sc


def page_hints(sources, theme):
    """The page's own background, text colour and font when <body> or <html> carries them as classes."""
    out = {}
    for rel, text in sources.items():
        for el in class_lists(rel, text):
            if el.get("tag") not in ("body", "html"):
                continue
            for _, tok in el["tokens"]:
                variants, util, _, _ = split_class(tok)
                if variants:
                    continue
                cm = COLOR_UTIL.match(util)
                if cm and cm.group(1) in ("bg", "text"):
                    key, alpha = color_key(cm.group(2))
                    raw = theme.ns["colors"].get(key)
                    c = theme.color(raw) if raw else None
                    if c and c[1] is None and alpha is None:
                        out.setdefault("bg" if cm.group(1) == "bg" else "fg", c[0])
                elif util.startswith("font-") and util[5:] in theme.ns["fontFamily"]:
                    fam = theme.ns["fontFamily"][util[5:]].split(",")[0].strip().strip("'\"")
                    out.setdefault("body_font", fam if not fam.startswith(("ui-", "system-ui")) else "system")
    return out


def action_colours(sources, theme):
    """Colours that buttons and links wear, most used first: the accent when the CSS doesn't say."""
    cnt = Counter()
    for rel, text in sources.items():
        for el in class_lists(rel, text):
            if el.get("tag") not in ("a", "button", "Button", "Link"):
                continue
            for _, tok in el["tokens"]:
                variants, util, _, _ = split_class(tok)
                cm = COLOR_UTIL.match(util)
                if not variants and cm and cm.group(1) in ("bg", "text"):
                    key, alpha = color_key(cm.group(2))
                    raw = theme.ns["colors"].get(key)
                    c = theme.color(raw) if raw else None
                    if c and c[1] is None and alpha is None:
                        cnt[c[0]] += 1
    return [h for h, _ in cnt.most_common()]


def audit_lines(rel, text, theme):
    """{line: [(class, util, variants)]} for every class in the file."""
    out = defaultdict(list)
    for el in class_lists(rel, text):
        for pos, tok in el["tokens"]:
            variants, util, _, neg = split_class(tok)
            out[text.count("\n", 0, pos) + 1].append((tok, util, variants, neg))
    return out


def audit(rel, text, lines, theme, ds, delta_e, nearest, fmt):
    """Findings on the given lines: arbitrary values (with the class to use instead), default-palette
    colours once the system names its own, and sizes, spacing, radii and breakpoints off the scales."""
    colors = {h.upper(): n for n, h in ds.get("colors", {}).items()}
    scales = {"type": [float(x) for x in ds.get("type", {}).get("sizes", [])], "spacing": [float(x) for x in ds.get("spacing", [])],
              "radius": [float(x) for x in ds.get("radii", [])]}
    bps = [float(x) for x in ds.get("breakpoints", [])]
    names = set(colors.values())

    def cls(prefix, name):
        if name.startswith("--color-"):
            return f"{prefix}-{name[8:]}"
        if name.startswith("--"):
            return f"{prefix}-({name})" if theme.version == 4 else f"{prefix}-[var({name})]"
        return f"{prefix}-{name}"

    def key_for(ns, px):
        for k, raw in theme.ns[ns].items():
            if isinstance(raw, str) and theme.length(raw) == px and k != "DEFAULT":
                return k
        if ns == "spacing" and theme.spacing_unit and (px / theme.spacing_unit) % 0.5 == 0:
            return fmt(px / theme.spacing_unit)
        return None

    out, by_line = [], audit_lines(rel, text, theme)
    for ln in sorted(lines):
        for tok, util, variants, neg in by_line.get(ln, []):
            for v in variants:
                m = re.fullmatch(r"(min|max)-\[(.+)\]", v)
                px = theme.length(m.group(2)) if m else theme.screen_px(v) or (theme.screen_px(v[4:]) if v.startswith("max-") else None)
                if px and bps and not any(abs(px - b) <= 2 for b in bps):
                    out.append((ln, "breakpoint", f"`{tok}`: {fmt(px)}px not in the breakpoints; nearest {nearest(px, bps)}"))
            cm = COLOR_UTIL.match(util)
            size_like = cm and cm.group(1) == "text" and (cm.group(2) in theme.ns["fontSize"] or
                                                         (cm.group(2).startswith("[") and theme.length(cm.group(2)[1:-1].replace("length:", ""))))
            if cm and not size_like:
                key, _ = color_key(cm.group(2))
                arbitrary = key.startswith(("[", "("))
                raw = re.sub(r"^color:", "", key[1:-1]) if arbitrary else theme.ns["colors"].get(key)
                c = theme.color(raw) if raw and not re.match(r"\(?--|var\(", raw) else None
                if c:
                    own = (not arbitrary) and ((("colors", key) in theme.tokens) or key in names or f"--color-{key}" in names)
                    if colors and not own:
                        tokn = colors.get(c[0])
                        near = min(colors, key=lambda h: delta_e(h, c[0]))
                        hint = f"use `{cls(cm.group(1), tokn)}`" if tokn else f"nearest `{cls(cm.group(1), colors[near])}` ({near}, ΔE {delta_e(near, c[0]):.1f})"
                        what = f"arbitrary `{tok}`" if arbitrary else f"`{tok}` is Tailwind's palette ({c[0]}), not the system"
                        out.append((ln, "colour", f"{what}: {hint}"))
                    elif arbitrary and not colors:
                        out.append((ln, "colour", f"arbitrary `{tok}`: no colour tokens defined"))
                    continue
            if neg:
                continue
            found = None
            sm = SPACE_UTIL.match(util)
            rm = RADIUS_UTIL.match(util)
            if sm:
                found = ("spacing", "spacing", sm.group(2), theme.spacing(sm.group(2)), sm.group(1))
            elif rm and (rm.group(2) or "DEFAULT") != "full":
                key = rm.group(2) or "DEFAULT"
                raw = theme.ns["borderRadius"].get(key) or (key[1:-1] if key.startswith("[") else None)
                found = ("radius", "borderRadius", key, theme.length(raw) if raw else None, "rounded" + (f"-{rm.group(1)}" if rm.group(1) else ""))
            elif util.startswith("text-"):
                key = util[5:]
                raw = theme.ns["fontSize"].get(key) or (key[1:-1].replace("length:", "") if key.startswith("[") else None)
                found = ("type", "fontSize", key, theme.length(raw) if raw else None, "text")
            if not found or not found[3]:
                continue
            cat, ns, key, px, prefix = found
            scale = scales[cat]
            if key.startswith("["):
                better = key_for(ns, px)
                if better and (not scale or px in scale):
                    out.append((ln, cat, f"arbitrary `{tok}`: use `{prefix}-{better}`" if better != "DEFAULT" else f"arbitrary `{tok}`: use `{prefix}`"))
                    continue
            if scale and px not in scale:
                out.append((ln, cat, f"`{tok}` is {fmt(px)}px, not in scale; nearest {nearest(px, scale)}"))
    return out

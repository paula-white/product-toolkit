#!/usr/bin/env python3
"""The approved design system for tools and AI agents: W3C tokens and agent rules.

  ds_publish.py <repo> --out <dir> [--system design-system.json] [--name "Product"] [--agents CLAUDE.md]

Builds only from what was approved: design-system.json (the values) and DESIGN-SYSTEM.md beside it (the
words). The page to share is the design system page Discover makes; this adds what code and agents read:

  tokens.json     W3C design tokens of the approved values
  agent-rules.md  the rules AI coding agents should follow

--agents FILE also writes the rules into FILE (CLAUDE.md, AGENTS.md…) between marker comments,
replacing only that block on later runs and leaving the rest of the file alone.

The same inputs always make the same files. Standard library only.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ds_core import fmt  # noqa: E402

START = "<!-- design-system:start · written by the design-system skill; edits inside this block are replaced -->"
END = "<!-- design-system:end -->"


# ---------------------------------------------------------------- the approved words

def md_sections(path):
    """DESIGN-SYSTEM.md as (intro, {heading: markdown}) in the order written."""
    if not path or not os.path.exists(path):
        return "", {}
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    parts = re.split(r"(?m)^##\s+(.+)$", text)
    intro = re.sub(r"(?m)^#\s+.*$", "", parts[0]).strip()
    return intro, {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def tables(md):
    """[(rows, start, end)] for each markdown table: rows are lists of cells, header first."""
    out = []
    for m in re.finditer(r"(?m)(?:^\|.*\|[ \t]*\n?)+", md):
        rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in m.group(0).strip().split("\n")]
        rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
        out.append((rows, m.start(), m.end()))
    return out


def find_section(secs, *names):
    for k in secs:
        if k.lower().split(" (")[0].strip() in names:
            return k
    return None


def lookup(md, key, col=-1):
    """The cell in column col of the table row whose first cell is key (`Palette.ink`, 17)."""
    for rows, _, _ in tables(md or ""):
        for r in rows[1:]:
            if r and r[0].strip("` ") == str(key):
                return r[col] if len(r) > 1 else ""
    return ""


def short(name):
    """--color-brand, root.--brand, Palette.ink -> brand, brand, ink."""
    n = re.sub(r"^(?:root|scss|tw)\.", "", name).lstrip("-$")
    return re.sub(r"^color-", "", n)


def usage(name, kind, platform, tailwind):
    """How code names a value: var(--brand), bg-brand, Palette.ink."""
    if platform == "ios":
        return name
    if kind == "color":
        if tailwind and (not name.startswith("--") or name.startswith("--color-")):
            return f"bg-{short(name)} · text-{short(name)}"
        return f"var({name})" if name.startswith("--") else name
    return name


def dtcg(system, md):
    colour_md = md.get(find_section(md, "colour", "color", "colours", "colors") or "", "")
    type_md = md.get(find_section(md, "type", "typography") or "", "")
    out = {}
    for name, hx in system.get("colors", {}).items():
        node = out.setdefault("color", {})
        parts = [p for p in re.split(r"[.]", short(name)) if p]
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        tok = {"$type": "color", "$value": hx.upper()}
        desc = lookup(colour_md, name)
        if desc:
            tok["$description"] = desc
        node[parts[-1]] = tok
    for key, label, vals in (("font-size", "type", system.get("type", {}).get("sizes", [])),
                             ("spacing", "spacing", system.get("spacing", [])), ("radius", "radii", system.get("radii", []))):
        for v in vals:
            tok = {"$type": "dimension", "$value": f"{fmt(float(v))}px"}
            if key == "font-size" and lookup(type_md, fmt(float(v))):
                tok["$description"] = lookup(type_md, fmt(float(v)))
            out.setdefault(key, {})[fmt(float(v))] = tok
    return out


def agent_rules(system, md, platform, tailwind, name):
    colour_md = md.get(find_section(md, "colour", "color", "colours", "colors") or "", "")
    type_md = md.get(find_section(md, "type", "typography") or "", "")
    audit = "ds_swift.py" if platform == "ios" else "ds_web.py"
    L = [f"## Design system{': ' + name if name else ''}", "",
         "`design-system.json` is the source of truth for colours, type, spacing and corners" +
         ("; `DESIGN-SYSTEM.md` says when to use each. " if md else ". ") +
         "Build with these values only. Never type a new hex, size, spacing or radius into the code: if nothing fits, stop and ask, because a new value is a change to the system.", ""]
    restricted = system.get("restricted", {})
    cols = [(n, h) for n, h in system.get("colors", {}).items() if n not in restricted]
    if cols:
        L.append("**Colours** (use the name, not the hex):")
        prim = system.get("primary")
        for n, h in sorted(cols, key=lambda c: c[0] != prim):
            use = lookup(colour_md, n)
            L.append(f"- `{usage(n, 'color', platform, tailwind)}` {h.upper()}" + (" · primary" if n == prim else "") + (f": {use}" if use else ""))
        L.append("")
    # Colours restricted for the same reason share one line: the agent reads the note once.
    same = {}
    for n, r in restricted.items():
        same.setdefault((r.get("label", "restricted"), r.get("why", ""), tuple(r.get("only", []))), []).append(n)
    for (label, why, only), names in same.items():
        L.append(f"- {', '.join(f'`{n}`' for n in names)} {'is' if len(names) == 1 else 'are'} **{label}**: {why} Only in: {', '.join(only)}.")
    if restricted:
        L.append("")
    sizes = system.get("type", {}).get("sizes", [])
    if sizes:
        L.append("**Type sizes:** " + ", ".join(fmt(float(s)) + (f" ({lookup(type_md, fmt(float(s)))})" if lookup(type_md, fmt(float(s))) else "") for s in sizes) + ".")
    if system.get("spacing"):
        L.append("**Spacing:** " + ", ".join(fmt(float(s)) for s in system["spacing"]) + ".")
    if system.get("radii"):
        L.append("**Corner radii:** " + ", ".join(fmt(float(s)) for s in system["radii"]) + ".")
    if system.get("breakpoints"):
        L.append("**Breakpoints:** " + ", ".join(fmt(float(s)) for s in system["breakpoints"]) + ".")
    fams = [(k, v) for k, v in system.get("components", {}).items() if isinstance(v, dict) and v.get("members")]
    if fams:
        L += ["", "**Reuse these components before making new ones:** " + "; ".join(f"{k}: {', '.join(v['members'])}" for k, v in fams) + "."]
    if system.get("exceptions"):
        L += ["", "Deliberately outside the system (leave as they are): " + ", ".join(f"`{x}`" for x in system["exceptions"]) + "."]
    L += ["", f"Before finishing, check new code: `python3 <design-system skill>/scripts/{audit} audit . --tokens design-system.json`."]
    return "\n".join(L).strip() + "\n"


def write_agents(path, rules):
    """Put the rules between the markers in path, replacing only that block."""
    block = f"{START}\n{rules}{END}\n"
    old = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            old = fh.read()
    if START.split(" ·")[0] in old and END in old:
        a = old.index(START.split(" ·")[0])
        b = old.index(END) + len(END)
        new = old[:a] + block.rstrip("\n") + old[b:]
    else:
        new = (old.rstrip("\n") + "\n\n" if old.strip() else "") + block
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)


# ---------------------------------------------------------------- the page

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo")
    ap.add_argument("--out", required=True)
    ap.add_argument("--system", help="design-system.json (default: <repo>/design-system.json)")
    ap.add_argument("--name", help="product name in the rules (default: the system's name, else the repo folder)")
    ap.add_argument("--agents", help="also write the agent rules into this file (CLAUDE.md, AGENTS.md…), replacing only their block")
    args = ap.parse_args()
    root = os.path.abspath(args.repo)
    sp = os.path.abspath(args.system or os.path.join(root, "design-system.json"))
    if not os.path.exists(sp):
        sys.exit(f"No approved system at {os.path.relpath(sp, root)}. Publish writes only what was agreed: "
                 "run extract, agree the system (Propose), write design-system.json, then publish.")
    out = os.path.abspath(args.out)
    with open(sp) as fh:
        system = json.load(fh)
    if not any(system.get(k) for k in ("colors", "type", "spacing", "radii", "components")):
        sys.exit("design-system.json has no approved values yet (colors, type, spacing, radii or components).")
    _, md = md_sections(os.path.join(os.path.dirname(sp), "DESIGN-SYSTEM.md"))
    import ds_swift
    platform = "ios" if any(True for _ in ds_swift.swift_files(root)) else "web"
    tailwind = False
    if platform == "web":
        import ds_web
        import ds_tailwind as tw
        tailwind = bool(tw.detect(root, ds_web.read_all(root, [])))
    name = args.name or system.get("name") or os.path.basename(root)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "tokens.json"), "w", encoding="utf-8") as fh:
        json.dump(dtcg(system, md), fh, indent=2)
    rules = agent_rules(system, md, platform, tailwind, name)
    with open(os.path.join(out, "agent-rules.md"), "w", encoding="utf-8") as fh:
        fh.write(rules)
    if args.agents:
        write_agents(os.path.abspath(args.agents), rules)
    print(json.dumps({"out": out, "files": ["tokens.json", "agent-rules.md"], "agents": args.agents, "platform": platform}))


if __name__ == "__main__":
    main()

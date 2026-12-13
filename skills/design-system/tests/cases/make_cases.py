"""Writes create-cases.json: seeds and what ds_create.build makes of them.

Any copy of the generator (a browser port, a demo) must reproduce these
exactly; tests/test_ds_create.py checks the skill against them. After a
deliberate change to the colour or type rules, re-run this and commit the
new file, then update every copy until it matches again.

    python3 skills/design-system/tests/cases/make_cases.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import ds_create as dc  # noqa: E402

FONTS = {"display": {"family": "Display", "weight": 700}, "body": {"family": "Body", "weight": 400}}
SEEDS = [
    {"name": "Coral", "feel": "balanced", "colors": {"primary": "#FF6B5B"}},
    {"name": "Neon", "feel": "bold", "colors": {"primary": "#E8FF1A"}},
    {"name": "Navy", "feel": "precise", "colors": {"primary": "#0B1F44", "neutral": "#2B2A2E"}},
    {"name": "Chocolate", "feel": "playful", "colors": {"primary": "#5C3A21"},
     "accents": {"butter": "#F3D27A", "tangerine": "#F28C28", "darkRoast": "#3A1E10"}},
    {"name": "Rust, no shift", "feel": "editorial", "colors": {"primary": "#C0612B"}, "hueShift": False},
    {"name": "Grey", "feel": "calm", "colors": {"primary": "#C8C8C8"}},
]


def output(S):
    return {
        "palette": {k: [[s, h] for s, h in v] for k, v in S["palette"].items()},
        "themes": {m: {k: list(v) for k, v in T.items()} for m, T in S["themes"].items()},
        "type": [[r["role"], r["size"], r["line"], r["weight"]] for r in S["type"]],
    }


def cases():
    out = []
    for seed in SEEDS:
        seed = dict(seed, platform="web", fonts=FONTS)
        out.append({"seed": seed, "expect": output(dc.build(seed))})
    return out


if __name__ == "__main__":
    with open(os.path.join(HERE, "create-cases.json"), "w") as fh:
        json.dump({"$about": "Shared cases for every copy of ds_create. Regenerate with make_cases.py.", "cases": cases()}, fh, indent=1)
        fh.write("\n")
    print(f"Wrote {len(SEEDS)} cases")

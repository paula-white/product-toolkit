"""Tests for ds_web.py, run against the fictional SampleWeb fixture.

    python3 -m unittest discover -s skills/design-system/tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "ds_web.py")
FIXTURE = os.path.join(HERE, "fixtures", "SampleWeb")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import ds_web as dw  # noqa: E402


class Values(unittest.TestCase):
    def test_colours_parse_to_hex_and_alpha(self):
        self.assertEqual(dw.parse_color("#3d5afe"), ("#3D5AFE", None))
        self.assertEqual(dw.parse_color("#fff"), ("#FFFFFF", None))
        self.assertEqual(dw.parse_color("rgba(61, 90, 254, 0.9)"), ("#3D5AFE", 0.9))
        self.assertEqual(dw.parse_color("rgb(255 255 255 / 50%)"), ("#FFFFFF", 0.5))
        self.assertEqual(dw.parse_color("rgba(3, 0, 0, .06)"), ("#030000", 0.06))
        self.assertEqual(dw.parse_color("hsl(210, 50%, 40%)"), ("#336699", None))
        self.assertIsNone(dw.parse_color("rgb(var(--r), 0, 0)"))

    def test_rem_counts_at_the_root_size(self):
        ctx = dw.Ctx()
        self.assertEqual(ctx.px("0.875", "rem"), 14)
        self.assertEqual(ctx.px("14", "px"), 14)
        self.assertIsNone(ctx.px("1.2", "em"))
        self.assertEqual(dw.Ctx(10).px("1.6", "rem"), 16)

    def test_comments_go_but_lines_stay(self):
        css = "a {\n/* color: #F00;\n */ color: #0F0; }\n.u { background: url(http://x.y/z.png); }"
        out = dw.strip_css_comments(css)
        self.assertNotIn("#F00", out)
        self.assertEqual(out.count("\n"), css.count("\n"))
        self.assertIn("http://x.y/z.png", out)


class Extract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        cls.res = subprocess.run([sys.executable, SCRIPT, "extract", FIXTURE, "--out", cls.out], capture_output=True, text=True)
        with open(os.path.join(cls.out, "inventory.json")) as fh:
            cls.inv = json.load(fh)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out)

    def test_runs_and_skips_dependencies_and_builds(self):
        self.assertEqual(self.res.returncode, 0, self.res.stderr)
        files = {r["file"] for k in ("colors", "fonts", "spacing") for r in self.inv[k]}
        self.assertFalse([f for f in files if f.startswith(("node_modules", "dist"))])
        hexes = {r["value"] for r in self.inv["colors"]}
        self.assertNotIn("#FF0000", hexes)
        self.assertNotIn("#00FF00", hexes)

    def test_custom_properties_are_tokens_with_usage(self):
        defs = {d["value"]: d for d in self.inv["token_defs"]}
        self.assertEqual(defs["root.--brand"]["kind"], "color")
        self.assertEqual(defs["root.--brand"]["resolved"], "#3D5AFE")
        self.assertEqual(defs["root.--space-4"]["resolved"], "16")
        self.assertEqual(defs["root.--font-body"]["kind"], "font")
        self.assertEqual(defs["root.--shadow-card"]["kind"], "shadow")
        self.assertEqual(defs["root.--ink"]["modes"][0]["value"], "#FFFFFF")
        use = self.inv["token_usage"]
        self.assertEqual(use["root.--brand"]["uses"], 2)  # .btn background and its focus ring
        self.assertNotIn("root.--space-4", use)  # defined, never used
        self.assertEqual(self.inv["undefined_vars"], ["--missing-token"])

    def test_colours_literal_with_alpha_and_no_false_hits(self):
        lit = Counter((r["value"], r.get("opacity")) for r in self.inv["colors"] if r["kind"] == "literal")
        self.assertIn(("#3D5AFE", 0.9), lit)          # rgba
        self.assertIn(("#3D5AFE", None), lit)         # '#3d5afe' in a React style object
        hero = [r for r in self.inv["colors"] if r["file"] == "index.html" and "hsl" in r["code"]]
        self.assertEqual(len(hero), 1)                # hsl() converted
        self.assertLess(dw.delta_e(hero[0]["value"], "#3D5AFE"), 3)
        self.assertIn(("#1A1A2E", None), lit)         # style="" attribute in HTML
        self.assertNotIn(("#000000", None), lit)      # -webkit-mask gradients aren't colour
        self.assertIn(("#FFFFFF", None), lit)         # #fff
        tokens_only = [r for r in self.inv["colors"] if r["file"].endswith("tokens.css") and r["line"] < 10]
        self.assertFalse(tokens_only, "token definitions aren't uses")

    def test_type_sizes_in_px_with_units_remembered(self):
        fonts = [r for r in self.inv["fonts"] if isinstance(r["size"], float)]
        by = {(r["file"].split("/")[-1], r["size"]): r for r in fonts}
        self.assertTrue(by[("Button.css", 16.0)]["scales"])      # 1rem
        self.assertFalse(by[("Button.css", 15.0)]["scales"])     # 15px
        self.assertEqual(by[("Button.css", 16.0)]["weight"], "semibold")
        hero = by[("index.html", 40.0)]                          # font: 700 2.5rem/1.1 'Inter'
        self.assertEqual((hero["weight"], hero["family"]), ("bold", "Inter"))
        self.assertEqual(by[("Card.jsx", 13.0)]["family"], "Inter")  # inherits the body family
        self.assertIn(("Button.css", 12.0), by)                  # !important doesn't hide a size
        self.assertFalse([r for r in self.inv["fonts"] if "pt" in str(r.get("expr")) or r.get("expr") == "inherit"])  # print, inherit

    def test_spacing_radii_motion_breakpoints(self):
        sp = Counter(r["value"] for r in self.inv["spacing"])
        for v in (12.0, 16.0, 15.0, 20.0, 24.0, 32.0, 8.0):
            self.assertIn(v, sp)
        self.assertEqual(sorted({r["value"] for r in self.inv["radii"]}), [6.0, 8.0])
        self.assertEqual(sorted(Counter(r["value"] for r in self.inv["motion"])), ["ease 0.2s", "ease-out 0.2s"])
        self.assertEqual(sorted(r["value"] for r in self.inv["breakpoints"]), [768.0, 768.0, 768.0, 1024.0])  # max 767 ends where min 768 begins
        self.assertEqual([r.get("written") for r in self.inv["breakpoints"] if r.get("written")], [767.0])
        self.assertEqual([r["value"] for r in self.inv["opacity"]], [0.6, 0.38])  # keyframes left out

    def test_page_wears_the_sites_own_look(self):
        st = self.inv["site_style"]
        self.assertEqual(st["bg"], "#FFFFFF")          # no background set: the browser's white
        self.assertEqual(st["fg"], "#1A1A2E")          # body { color: var(--ink) }
        self.assertEqual(st["body_font"], "Inter")     # body { font-family: var(--font-body) }
        self.assertEqual(st["accent"], "#3D5AFE")      # .btn { background: var(--brand) }
        self.assertEqual(st["radius"], "8px")          # .btn border-radius
        with open(os.path.join(self.out, "index.html")) as fh:
            page = fh.read()
        self.assertIn("--dark:#FFFFFF;--light:#1A1A2E;--acc:#3D5AFE", page)
        self.assertIn('class="bench"', page)

    def test_contrast_against_what_text_sits_on(self):
        by = {c["view"]: c for c in self.inv["contrast"]}
        self.assertFalse(by[".muted"]["pass"])                   # 35% ink on the white page
        self.assertEqual(by[".muted"]["tier"], "page")
        self.assertTrue(by[".badge"]["pass"])                    # white on brand blue, same rule
        self.assertEqual(by[".badge"]["tier"], "same rule")
        self.assertEqual(by[".chip"]["need"], 3)                 # 24px is large text: 3:1
        self.assertTrue(by[".chip"]["pass"])
        with open(os.path.join(self.out, "index.html")) as fh:
            self.assertIn("Contrast <em>", fh.read())

    def test_focus_and_hover_states(self):
        ss = self.inv["state_summary"]
        self.assertEqual([r["base"] for r in ss["removed"]], [".icon-btn"])          # outline off, nothing back
        self.assertEqual([r["base"] for r in ss["weak"]], [".tab"])                  # 8% ink ring on white
        self.assertIn(".icon-btn", ss["hover_only"])
        self.assertNotIn(".btn", ss["hover_only"])                                   # has :focus-visible
        self.assertIn(["0.38", 1], ss["disabled"])
        with open(os.path.join(self.out, "index.html")) as fh:
            page = fh.read()
        self.assertIn('id="states"', page)
        self.assertIn("removed with nothing in its place", page)

    def test_runtime_custom_properties_are_not_missing(self):
        self.assertNotIn("--glow-x", self.inv["undefined_vars"])  # set with style.setProperty in Card.jsx

    def test_page_uses_web_wording(self):
        with open(os.path.join(self.out, "index.html")) as fh:
            page = fh.read()
        self.assertIn('id="breakpoints"', page)
        self.assertIn("browser text-size setting", page)
        self.assertNotIn("Dynamic Type", page)
        self.assertNotIn("SF Pro", page.split("<body")[1])


class Decisions(unittest.TestCase):
    def page(self, system):
        out, sysf = tempfile.mkdtemp(), tempfile.mkstemp(suffix=".json")[1]
        self.addCleanup(shutil.rmtree, out)
        self.addCleanup(os.remove, sysf)
        with open(sysf, "w") as fh:
            json.dump(system, fh)
        subprocess.run([sys.executable, SCRIPT, "extract", FIXTURE, "--out", out, "--system", sysf], check=True, capture_output=True)
        with open(os.path.join(out, "index.html")) as fh:
            return fh.read()

    def test_a_decision_replaces_the_benchmark(self):
        page = self.page({"decisions": {"type": {"keep": 3, "why": "Kept on purpose", "date": "2026-12-14"}}})
        self.assertIn("Your decision", page)
        self.assertIn("3 sizes", page)
        self.assertIn("Kept on purpose", page)
        self.assertRegex(page, r"\d+ to go\.")
        self.assertIn("Recommended", page)  # other sections keep the benchmark

    def test_on_target_when_code_meets_it(self):
        page = self.page({"decisions": {"type": {"keep": 40}}})
        self.assertIn("On target.", page)


class Audit(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        shutil.copytree(FIXTURE, self.repo, dirs_exist_ok=True)
        git = lambda *a: subprocess.run(["git", "-C", self.repo, *a], capture_output=True, check=True)
        git("init", "-q")
        git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
        fd, self.tokens = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(self.tokens, "w") as fh:
            json.dump({"colors": {"--brand": "#3D5AFE", "--ink": "#1A1A2E"}, "type": {"sizes": [13, 16, 20, 40]},
                       "spacing": [4, 8, 12, 16, 24, 32], "radii": [8], "breakpoints": [768, 1024]}, fh)

    def tearDown(self):
        shutil.rmtree(self.repo)
        os.remove(self.tokens)

    def audit(self):
        return subprocess.run([sys.executable, SCRIPT, "audit", self.repo, "--tokens", self.tokens], capture_output=True, text=True)

    def test_clean_when_nothing_changed(self):
        self.assertEqual(self.audit().returncode, 0)

    def test_flags_new_values_outside_the_system(self):
        with open(os.path.join(self.repo, "src", "components", "New.css"), "w") as fh:
            fh.write(".n {\n  color: #3D5AFF;\n  font-size: 0.9375rem;\n  padding: 13px 16px;\n  border-radius: 10px;\n"
                     "  background: var(--brand);\n  margin: var(--space-4);\n}\n@media (max-width: 600px) { .n { gap: 8px; } }\n")
        res = self.audit()
        self.assertEqual(res.returncode, 1)
        out = res.stdout
        self.assertIn("**colour**: literal #3D5AFF: nearest token `var(--brand)`", out)
        self.assertIn("**type**: 15px not in scale", out)
        self.assertIn("**spacing**: 13px not in scale", out)
        self.assertNotIn("16px not in scale", out)
        self.assertIn("**radius**: 10px", out)
        self.assertIn("**breakpoint**: 600px", out)
        self.assertNotIn("New.css:6", out)  # var(--brand) is the system
        self.assertNotIn("New.css:7", out)  # var(--space-4) resolves to 16

    def test_exact_token_colour_suggests_the_variable(self):
        with open(os.path.join(self.repo, "src", "components", "Card.jsx"), "a") as fh:
            fh.write("export const tint = { color: '#1a1a2e', padding: 14 }\n")
        out = self.audit().stdout
        self.assertIn("literal #1a1a2e: use `var(--ink)`", out)


if __name__ == "__main__":
    unittest.main()

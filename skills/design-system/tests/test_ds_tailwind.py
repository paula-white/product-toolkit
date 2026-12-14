"""Tests for Tailwind in ds_web.py (ds_tailwind.py), run against the fictional SampleTailwind (v3) and
SampleTailwind4 fixtures.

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
V3 = os.path.join(HERE, "fixtures", "SampleTailwind")
V4 = os.path.join(HERE, "fixtures", "SampleTailwind4")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import ds_tailwind as tw  # noqa: E402
import ds_web as dw  # noqa: E402


def extract(repo):
    out = tempfile.mkdtemp()
    res = subprocess.run([sys.executable, SCRIPT, "extract", repo, "--out", out], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    with open(os.path.join(out, "inventory.json")) as fh:
        inv = json.load(fh)
    with open(os.path.join(out, "inventory.md")) as fh:
        md = fh.read()
    shutil.rmtree(out)
    return inv, md


class Reading(unittest.TestCase):
    def test_classes_split_into_variants_and_utility(self):
        self.assertEqual(tw.split_class("md:hover:!bg-blue-500/50"), (["md", "hover"], "bg-blue-500/50", True, False))
        self.assertEqual(tw.split_class("-mt-2"), ([], "mt-2", False, True))
        self.assertEqual(tw.split_class("min-[600px]:p-[calc(1rem+2px)]"), (["min-[600px]"], "p-[calc(1rem+2px)]", False, False))
        self.assertEqual(tw.color_key("blue-500/50"), ("blue-500", 0.5))
        self.assertEqual(tw.color_key("[#3d5afe]"), ("[#3d5afe]", None))

    def test_config_is_read_as_text_not_run(self):
        theme, _ = tw.read_config(os.path.join(V3, "tailwind.config.js"))
        ext = theme["extend"]
        self.assertEqual(ext["colors"]["brand"], {"DEFAULT": "#3D5AFE", "600": "#3049D8"})
        self.assertEqual(ext["colors"]["primary"], "hsl(var(--primary))")    # comment after it is skipped
        self.assertEqual(ext["spacing"], {"18": "4.5rem"})
        self.assertEqual(ext["fontFamily"]["sans"], ["Inter", None])        # ...defaultTheme spread can't be read

    def test_class_lists_from_markup_jsx_and_helpers(self):
        src = ('<div className={cn("p-4 bg-white", on && "shadow-md")}>\n'
               '<p className={`text-lg ${x ? "text-gray-500" : "text-ink"}`}/>\n'
               "const b = cva('px-2', { variants: { t: { a: 'bg-red-50', b: 'bg-blue-50' } } })\n"
               '<i :class="{ \'opacity-50\': off }" class="m-2"></i>')
        lists = [sorted(t for _, t in el["tokens"]) for el in tw.class_lists("x.vue", src)]
        self.assertIn(["bg-white", "p-4", "shadow-md"], lists)                 # one cn() call is one element
        self.assertIn(["text-gray-500", "text-ink", "text-lg"], lists)          # inside ${} too
        self.assertIn(["bg-red-50"], lists)                                    # each cva variant is its own
        self.assertIn(["opacity-50"], lists)                                   # Vue :class object keys
        self.assertIn(["m-2"], lists)

    def test_detects_tailwind_only_where_it_is(self):
        self.assertEqual(tw.detect(V3, dw.read_all(V3, [])), 3)
        self.assertEqual(tw.detect(V4, dw.read_all(V4, [])), 4)
        web = os.path.join(HERE, "fixtures", "SampleWeb")
        self.assertIsNone(tw.detect(web, dw.read_all(web, [])))

    def test_oklch_colours(self):
        self.assertEqual(dw.parse_color("oklch(100% 0 0)"), ("#FFFFFF", None))
        hx, a = dw.parse_color("oklch(0.56 0.24 268 / 50%)")
        self.assertEqual(a, 0.5)
        self.assertLess(dw.delta_e(hx, "#3D5AFE"), 6)


class ExtractV3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inv, cls.md = extract(V3)

    def test_config_keys_and_palette_colours_are_tokens_with_usage(self):
        defs = {d["value"]: d for d in self.inv["token_defs"]}
        self.assertEqual(defs["tw.color-brand"]["resolved"], "#3D5AFE")
        self.assertEqual(defs["tw.color-brand"]["file"], "tailwind.config.js")
        self.assertEqual(defs["tw.spacing-18"]["resolved"], "72")
        self.assertEqual(defs["tw.radius-card"]["resolved"], "12")
        self.assertLess(dw.delta_e(defs["tw.color-primary"]["resolved"], "#3D5AFE"), 2)   # hsl(var(--primary)) resolved
        self.assertEqual(defs["tw.color-gray-400"]["resolved"], "#9CA3AF")                # default palette, only what's used
        self.assertNotIn("tw.color-pink-500", defs)
        use = self.inv["token_usage"]
        self.assertEqual(use["tw.color-brand"]["uses"], 5)   # text-, bg-, hover:bg-/90, focus-visible:outline-, @apply
        self.assertEqual(use["root.--primary"]["uses"], 1)   # text-primary is a use of the CSS variable behind it
        self.assertEqual(defs["root.--primary"]["kind"], "color")  # bare HSL channels
        self.assertIn("Tailwind 3: theme from `tailwind.config.js`", self.md)

    def test_utilities_become_values(self):
        sp = Counter(r["value"] for r in self.inv["spacing"])
        self.assertEqual(sp[72.0], 1)    # md:p-18 from the config
        self.assertEqual(sp[13.0], 1)    # p-[13px]
        self.assertEqual(sp[16.0], 4)    # gap-4, px-4 ×2, … 16px however it's written
        self.assertEqual(sorted(r["value"] for r in self.inv["radii"]), [8.0, 12.0, 12.0])  # rounded-full left out
        fonts = {r["code"]: r for r in self.inv["fonts"]}
        self.assertEqual((fonts["text-4xl"]["size"], fonts["text-4xl"]["weight"], fonts["text-4xl"]["family"]), (36.0, "bold", "Inter"))
        self.assertTrue(fonts["text-sm"]["scales"])
        self.assertEqual([r["value"] for r in self.inv["motion"]], ["ease-out 0.2s"])
        self.assertEqual([r["value"] for r in self.inv["shadows"]], ["shadow-md"])
        self.assertEqual([(r["value"], r["edge"]) for r in self.inv["breakpoints"]], [(768.0, "min"), (768.0, "min")])
        lit = [(r["value"], r["code"]) for r in self.inv["colors"] if r["kind"] == "literal"]
        self.assertEqual(lit, [("#FDECEC", "bg-[#FDECEC]")])   # only arbitrary values are literals

    def test_contrast_and_focus_per_element(self):
        by = {(c["view"], c["fg"]): c for c in self.inv["contrast"]}
        grey = by[("<p>", "#9CA3AF")]
        self.assertEqual((grey["pass"], grey["tier"]), (False, "page"))          # text-gray-400 on the white page
        btn = by[("<button>", "#FFFFFF")]
        self.assertEqual((btn["bg"], btn["tier"], btn["pass"]), ("#3D5AFE", "same rule", True))
        ss = self.inv["state_summary"]
        self.assertEqual([r["base"] for r in ss["removed"]], ["<button> index.html:9"])  # focus:outline-none, no ring
        self.assertIn(["outline outline-2 outline-brand (#3D5AFE)", 1], ss["rings"])
        self.assertIn(["0.5", 1], ss["disabled"])

    def test_page_wears_the_sites_classes(self):
        st = self.inv["site_style"]
        self.assertEqual((st["bg"], st["fg"], st["body_font"], st["accent"]), ("#FFFFFF", "#1A1A2E", "Inter", "#3D5AFE"))


class ExtractV4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inv, cls.md = extract(V4)

    def test_theme_variables_are_tokens_used_by_classes(self):
        use = self.inv["token_usage"]
        for t in ("root.--color-brand", "root.--radius-card", "root.--text-hero"):
            self.assertEqual(use[t]["uses"], 1, t)
        self.assertEqual(self.inv["tailwind"]["palette"], "Tailwind 4 default theme (node_modules)")
        blue = next(d for d in self.inv["token_defs"] if d["value"] == "tw.color-blue-500")
        self.assertLess(dw.delta_e(blue["resolved"], "#3080FF"), 3)              # oklch from node_modules/theme.css

    def test_spacing_unit_and_own_breakpoints(self):
        self.assertEqual([r["value"] for r in self.inv["spacing"]], [18.0])      # p-4.5 at --spacing 0.25rem
        self.assertEqual(sorted((r["value"], r["edge"]) for r in self.inv["breakpoints"]), [(768.0, "max"), (768.0, "min")])
        self.assertEqual(sorted(r["size"] for r in self.inv["fonts"]), [48.0, 56.0])  # text-hero and tablet:text-5xl
        p = next(c for c in self.inv["contrast"] if c["view"] == "<p>")
        self.assertFalse(p["pass"])                                              # text-blue-500/80, alpha blended


class Audit(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        shutil.copytree(V3, self.repo, dirs_exist_ok=True)
        git = lambda *a: subprocess.run(["git", "-C", self.repo, *a], capture_output=True, check=True)
        git("init", "-q")
        git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
        fd, self.tokens = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(self.tokens, "w") as fh:
            json.dump({"colors": {"brand": "#3D5AFE", "ink": "#1A1A2E", "white": "#FFFFFF"}, "type": {"sizes": [14, 18, 36]},
                       "spacing": [4, 8, 16, 24, 32], "radii": [8, 12], "breakpoints": [768]}, fh)

    def tearDown(self):
        shutil.rmtree(self.repo)
        os.remove(self.tokens)

    def audit(self):
        return subprocess.run([sys.executable, SCRIPT, "audit", self.repo, "--tokens", self.tokens], capture_output=True, text=True)

    def test_clean_when_nothing_changed(self):
        self.assertEqual(self.audit().returncode, 0)

    def test_flags_classes_outside_the_system(self):
        with open(os.path.join(self.repo, "src", "New.jsx"), "w") as fh:
            fh.write("export const New = () => (\n"
                     "  <div className=\"bg-[#3d5afe] p-[16px] text-[15px] rounded-xl lg:px-6\">\n"
                     "    <span className=\"text-blue-600 m-3 text-ink bg-brand rounded-lg\">ok</span>\n"
                     "  </div>\n)\n")
        res = self.audit()
        self.assertEqual(res.returncode, 1)
        out = res.stdout
        self.assertIn("arbitrary `bg-[#3d5afe]`: use `bg-brand`", out)
        self.assertIn("arbitrary `p-[16px]`: use `p-4`", out)
        self.assertIn("`text-[15px]` is 15px, not in scale; nearest 14", out)
        self.assertNotIn("**radius**", out)                                      # rounded-xl and rounded-lg are 12 and 8: in the radii
        self.assertIn("`lg:px-6`: 1024px not in the breakpoints", out)
        self.assertIn("`text-blue-600` is Tailwind's palette (#2563EB), not the system: nearest `text-brand`", out)
        self.assertIn("`m-3` is 12px, not in scale", out)
        msgs = "\n".join(l for l in out.split("\n") if l.startswith("- "))      # findings, not the echoed source
        self.assertNotIn("`text-ink`", msgs)                                      # the system's own colours
        self.assertNotIn("`bg-brand` is", msgs)
        self.assertNotIn("literal #3d5afe", msgs)                                # one finding, not two
        self.assertEqual(len(msgs.split("\n")), 6)


if __name__ == "__main__":
    unittest.main()

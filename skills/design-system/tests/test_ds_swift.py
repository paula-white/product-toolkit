"""Tests for ds_swift.py, run against the fictional SampleApp fixture.

    python3 -m unittest discover -s skills/design-system/tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "ds_swift.py")
FIXTURE = os.path.join(HERE, "fixtures", "SampleApp")
BRAND = os.path.join(HERE, "fixtures", "brand.json")


def run(*args, cwd=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, cwd=cwd)


class ExtractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        res = run("extract", FIXTURE, "--out", cls.out, "--brand", BRAND)
        assert res.returncode == 0, res.stderr
        with open(os.path.join(cls.out, "inventory.json")) as fh:
            cls.inv = json.load(fh)
        with open(os.path.join(cls.out, "inventory.md")) as fh:
            cls.md = fh.read()
        with open(os.path.join(cls.out, "index.html")) as fh:
            cls.html = fh.read()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out)

    def test_finds_colour_tokens_with_resolved_hex(self):
        tokens = {d["value"]: d["resolved"] for d in self.inv["token_defs"] if d["kind"] == "color"}
        self.assertEqual(tokens["Palette.ink"], "#1C1B22")
        self.assertEqual(tokens["Palette.coral"], "#FF6B5B")
        self.assertEqual(len(tokens), 8)

    def test_keeps_the_codes_own_token_descriptions(self):
        docs = {d["value"]: d.get("doc") for d in self.inv["token_defs"]}
        self.assertEqual(docs["Palette.glow"], "Glow behind the reading streak animation. Effect only: never for text or buttons.")
        self.assertEqual(docs["Palette.ink"], "")
        self.assertIn("Glow behind the reading streak animation", self.html)

    def test_restricted_colour_sits_outside_the_palette(self):
        self.assertIn("Effect only", self.html)
        self.assertIn("Gives the streak animation its warmth", self.html)
        self.assertIn("6 colours, plus 1 for effects.", self.html)
        self.assertNotIn("Off limits", self.html)  # only used in Motion/

    def test_primary_colour_leads_the_palette(self):
        swatches = self.html.split('<div class="swatches">', 1)[1]
        self.assertTrue(swatches.split("</b>", 1)[0].endswith("coral"))
        self.assertIn('class="pill drift">primary', swatches)

    def test_inline_colours_in_exception_folders_are_hidden(self):
        out = tempfile.mkdtemp()
        repo = os.path.join(out, "App")
        shutil.copytree(FIXTURE, repo)
        with open(os.path.join(repo, "design-system.json"), "w") as fh:
            json.dump({"exceptions": ["Screens/*"], "hidden": ["Labs/*", "view:StreakGlow"]}, fh)
        run("extract", repo, "--out", os.path.join(out, "o"))
        with open(os.path.join(out, "o", "index.html")) as fh:
            html = fh.read()
        shutil.rmtree(out)
        self.assertIn("Written inline", self.html)
        self.assertNotIn("Written inline", html)
        self.assertNotIn("StreakGlow", html.split('id="icons"')[0].split('id="type"')[1] if 'id="type"' in html else "")

    def test_functional_colours_are_named_and_kept_out_of_the_palette(self):
        self.assertIn("<h3>Functional <em>1</em>", self.html)
        self.assertIn("The one card shadow.", self.html)
        self.assertIn("6 colours, plus 1 for effects.", self.html)

    def test_semantic_tokens_resolve_to_their_values(self):
        out = tempfile.mkdtemp()
        repo = os.path.join(out, "App")
        shutil.copytree(FIXTURE, repo)
        with open(os.path.join(repo, "Design", "Tokens.swift"), "w") as fh:
            fh.write("import SwiftUI\nenum Gap { static let roomy: CGFloat = 28 }\n"
                     "enum Ink { static let quiet = Palette.ink.opacity(0.42) }\n"
                     "struct T: View { var body: some View { Text(\"x\").padding(Gap.roomy).foregroundStyle(Ink.quiet) } }\n")
        run("extract", repo, "--out", os.path.join(out, "o"))
        with open(os.path.join(out, "o", "inventory.json")) as fh:
            inv = json.load(fh)
        shutil.rmtree(out)
        self.assertIn(28, [r["value"] for r in inv["spacing"] if r["file"].endswith("Tokens.swift")])
        self.assertIn(0.42, [r["value"] for r in inv["opacity"]])

    def test_components_are_found_with_their_uses(self):
        comps = {c["name"]: c for c in self.inv["components"]}
        self.assertIn("BookCard", comps)
        self.assertFalse(comps["BookCard"]["screen"])
        self.assertTrue(comps["HomeView"]["screen"])
        self.assertGreaterEqual(comps["BookCard"]["uses"], 1)

    def test_components_in_exception_folders_stay_out_of_other(self):
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        system = os.path.join(out, "system.json")
        with open(os.path.join(FIXTURE, "design-system.json")) as fh:
            data = json.load(fh)
        data["exceptions"] = ["*/Motion/*", "Motion/*"]
        with open(system, "w") as fh:
            json.dump(data, fh)
        page = os.path.join(out, "page")
        os.makedirs(os.path.join(page, "components"))
        import base64  # a 1×1 picture: components show once photographed
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")
        for n in ("BookCard", "StreakGlow"):
            with open(os.path.join(page, "components", n + ".png"), "wb") as fh:
                fh.write(png)
        res = run("extract", FIXTURE, "--out", page, "--system", system)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(os.path.join(page, "index.html")) as fh:
            html = fh.read()
        self.assertIn('data-c="BookCard"', html)
        self.assertNotIn('data-c="StreakGlow"', html)   # Motion/ is outside the system: not under Other
        self.assertNotIn('href="#c-StreakGlow"', html)   # nor linked to from a panel that isn't there

    def test_usage_written_from_the_code(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("core", os.path.join(os.path.dirname(__file__), "..", "scripts", "ds_core.py"))
        core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
        view = {"name": "HitCard", "kind": "view", "params": [{"name": "affirmation", "type": "Affirmation", "default": ""},
                                                               {"name": "compact", "type": "Bool", "default": "false"}]}
        self.assertEqual(core.usage_snippet(view, "ios"), "HitCard(affirmation: affirmation)")
        mod = {"name": "LineReveal", "kind": "modifier", "params": [{"name": "progress", "type": "Double", "default": ""}]}
        self.assertEqual(core.usage_snippet(mod, "ios"), ".modifier(LineReveal(progress: progress))")
        self.assertEqual(core.usage_snippet({"name": "PressStyle", "kind": "style", "params": []}, "ios"), ".buttonStyle(PressStyle())")
        badge = {"name": "Badge", "kind": "component", "params": [{"name": "label", "type": "string", "default": ""},
                 {"name": "tone", "type": "Tone", "default": "'neutral'"}], "variants": [{"enum": "tone", "cases": ["neutral", "success"]}]}
        self.assertEqual(core.usage_snippet(badge, "web"), '<Badge label={label} tone="neutral" />')

    def test_component_health_check(self):
        import importlib.util, html
        spec = importlib.util.spec_from_file_location("core", os.path.join(os.path.dirname(__file__), "..", "scripts", "ds_core.py"))
        core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
        P = lambda *ns, t="String": [{"name": n, "type": t, "default": ""} for n in ns]
        comps = [{"name": "GlassBar", "uses": 2, "doc": "Controls on glass.", "params": P("controls", "size")},
                 {"name": "MaterialBar", "uses": 1, "doc": "", "params": P("controls", "size")},
                 {"name": "Kinetic", "uses": 0, "doc": "Moving wordmark.", "params": []},
                 {"name": "Toggly", "uses": 3, "doc": "x", "params": P("a", "b", "c", t="Bool")}]
        fams = [("Bars", {"members": ["GlassBar", "MaterialBar", "Toggly"]})]
        found = {k: v for k, v, _ in core.component_findings(comps, fams, html.escape, "ios")}
        self.assertIn("<code>Kinetic</code>", found["Unused"])
        self.assertIn("<code>GlassBar</code> and <code>MaterialBar</code>", found["Lookalikes"])
        self.assertIn("<code>Toggly</code> has 3 on/off inputs", found["Switches"])
        self.assertIn("<code>MaterialBar</code>", found["Undocumented"])
        self.assertIn("<code>Kinetic</code>", found["Families"])          # in no family

    def test_token_pointing_at_a_sibling_resolves(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("ds", os.path.join(os.path.dirname(__file__), "..", "scripts", "ds_swift.py"))
        ds = importlib.util.module_from_spec(spec); spec.loader.exec_module(ds)
        src = ("enum Type {\n    static let card = Font.custom(\"X\", size: 22, relativeTo: .title3)\n"
               "    static let button = card\n    static let small = Font.caption\n}\n")
        aliases = ds.token_aliases([src])
        out = ds.resolve_aliases("Text(\"a\").font(Type.button).font(Type.small)", aliases)
        self.assertIn('.custom("X", size: 22', out)
        self.assertIn(".font(.caption)", out)

    def test_opacities_in_exception_folders_are_left_off(self):
        out = tempfile.mkdtemp()
        repo = os.path.join(out, "App")
        shutil.copytree(FIXTURE, repo)
        with open(os.path.join(repo, "design-system.json"), "w") as fh:
            json.dump({"exceptions": ["Screens/SettingsView.swift"]}, fh)
        run("extract", repo, "--out", os.path.join(out, "o"))
        with open(os.path.join(out, "o", "index.html")) as fh:
            ops = fh.read().split('id="opacity"')[1].split("</section>")[0]
        shutil.rmtree(out)
        self.assertNotIn("<b>0.68</b>", ops)  # only used in the excepted file
        self.assertIn("<b>0.7</b>", ops)

    def test_symbols_are_listed_in_an_icon_library(self):
        self.assertIn("chevron.right", {r["value"] for r in self.inv["symbols"]})
        self.assertIn('id="icons"', self.html)

    def test_hidden_paths_are_left_out(self):
        files = {r["file"] for k in ("fonts", "colors") for r in self.inv[k]}
        self.assertFalse(any(f.startswith("Labs/") for f in files))
        self.assertNotIn("123456", self.html)

    def test_dynamic_type_and_icons(self):
        fonts = self.inv["fonts"]
        icons = [r for r in fonts if r["icon"]]
        self.assertEqual([r["size"] for r in icons], [13])  # the chevron in SettingsView
        fam = {d["value"]: d["scales"] for d in self.inv["token_defs"] if d["kind"] == "font-family"}
        self.assertTrue(fam["AppFont.display(size:)"])      # .custom(_:size:) follows Dynamic Type
        self.assertTrue(all(r["scales"] is False for r in fonts if r["family"] == "system"))
        self.assertIn("2 text styles grow with the reader's text size but 6 are fixed", self.html)

    def test_resolves_font_family_through_a_constant(self):
        fam = {d["value"]: d["resolved"] for d in self.inv["token_defs"] if d["kind"] == "font-family"}
        self.assertEqual(fam["AppFont.display(size:)"], "Fraunces-Black")

    def test_counts_token_usage_and_flags_unused(self):
        self.assertEqual(self.inv["token_usage"]["Palette.ink"]["uses"], 3)
        self.assertNotIn("Palette.plum", self.inv["token_usage"])
        self.assertIn("**Defined but unused:** `Palette.plum`", self.md)

    def test_flags_lookalike_colours(self):
        self.assertIn("#FAF6EE / #FBF5EC", self.md)

    def test_matches_inline_literal_to_nearest_token(self):
        self.assertIn("#FF6C5C ≈ `Palette.coral`", self.md)

    def test_flags_spacing_drift(self):
        self.assertIn("15 ×1 → 16 ×5", self.md)

    def test_reads_fonts_shadows_and_motion(self):
        sizes = sorted(r["size"] for r in self.inv["fonts"] if r["size"] is not None)
        self.assertEqual(sizes, [13, 13, 15, 17, 17, 17, 17, 34, 40])
        self.assertEqual(self.inv["shadows"][0]["value"], "r12 x0 y6")
        self.assertEqual(self.inv["shadows"][0]["color"], "Functional.shadow")
        self.assertEqual({m["value"] for m in self.inv["motion"]},
                         {"easeOut 0.3s", "spring(response: 0.4, dampingFraction: 0.8)"})

    def test_ignores_comments(self):
        self.assertFalse(any("Drift:" in r["code"] for r in self.inv["fonts"]))

    def test_report_has_no_absolute_paths(self):
        self.assertNotIn(os.path.expanduser("~"), self.md)
        self.assertNotIn(os.path.expanduser("~"), self.html)

    def test_html_wears_the_brand(self):
        self.assertIn("SAMPLE", self.html)
        self.assertIn("--acc:#FF6B5B", self.html)  # loudest, most-used colour becomes the accent
        self.assertIn("--dark:#1C1B22", self.html)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        shutil.copytree(FIXTURE, os.path.join(self.repo, "App"))
        git = lambda *a: subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True)
        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "base")
        self.tokens = os.path.join(self.repo, "design-system.json")
        with open(self.tokens, "w") as fh:
            json.dump({"colors": {"Palette.coral": "#FF6B5B", "Palette.ink": "#1C1B22"},
                       "type": {"sizes": [13, 17, 34, 40]}, "spacing": [4, 8, 12, 16, 24],
                       "radii": [8, 16], "exceptions": ["App/Motion/*"],
                       "restricted": {"Palette.glow": {"label": "Effect only", "why": "Streak warmth.", "only": ["*/Motion/*"]}}}, fh)

    def tearDown(self):
        shutil.rmtree(self.repo)

    def add_view(self, path, body):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(body)

    def test_clean_change_passes(self):
        self.add_view("App/Screens/New.swift",
                      'Text("Hi").font(.system(size: 17)).padding(16).background(Palette.coral, in: RoundedRectangle(cornerRadius: 8))\n')
        res = run("audit", self.repo, "--tokens", self.tokens)
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_off_system_values_are_flagged(self):
        self.add_view("App/Screens/New.swift",
                      'VStack(spacing: 13) { Text("Hi").font(.system(size: 15)) }\n'
                      '.foregroundStyle(Color(hex: "FF6C5C"))\n'
                      '.clipShape(RoundedRectangle(cornerRadius: 19))\n')
        res = run("audit", self.repo, "--tokens", self.tokens)
        self.assertEqual(res.returncode, 1)
        self.assertIn("size 15 not in scale; nearest 13 or 17", res.stdout)
        self.assertIn("13 not in scale; nearest 12", res.stdout)
        self.assertIn("nearest token `Palette.coral`", res.stdout)
        self.assertIn("19 not in scale; nearest 16", res.stdout)

    def test_restricted_token_outside_its_folder_is_flagged(self):
        self.add_view("App/Screens/Badge.swift", 'Text("7 days").foregroundStyle(Palette.glow)\n')
        res = run("audit", self.repo, "--tokens", self.tokens)
        self.assertEqual(res.returncode, 1)
        self.assertIn("`Palette.glow` is Effect only", res.stdout)

    def test_restricted_token_inside_its_folder_passes(self):
        self.add_view("App/Motion/MoreGlow.swift", 'Circle().fill(Palette.glow)\n')
        res = run("audit", self.repo, "--tokens", self.tokens)
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_exceptions_are_skipped(self):
        self.add_view("App/Motion/Confetti.swift", 'Circle().fill(Color(hex: "00FF00")).padding(7)\n')
        res = run("audit", self.repo, "--tokens", self.tokens)
        self.assertEqual(res.returncode, 0, res.stdout)


class PageTests(unittest.TestCase):
    """Projects can add their own pages of pictures; the skill only lays them out."""

    def test_page_lists_its_groups_and_copies_the_pictures(self):
        import html
        import importlib.util
        spec = importlib.util.spec_from_file_location("ds_swift", SCRIPT)
        ds = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ds)
        root, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        png = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000002000000030806000000")
        os.makedirs(os.path.join(root, "art"))
        for name in ("Leaf1", "Leaf2", "Badge"):
            with open(os.path.join(root, "art", name + ".png"), "wb") as fh:
                fh.write(png)
        page = {"title": "Brand art", "rules": ["Flat colour only."],
                "groups": [{"label": "Autumn", "when": "September", "images": ["art/Leaf*.png"]},
                           {"label": "Badge", "images": ["art/Badge.png"]}]}
        key, title, kicker, body = ds.page_html(page, root, out, html.escape)
        self.assertEqual((key, title, kicker[0]), ("brand-art", "Brand art", "3 images."))
        self.assertIn("Autumn <em>2</em>", body)
        self.assertIn("Flat colour only.", body)
        self.assertIn("2×3", body)
        self.assertTrue(os.path.exists(os.path.join(out, "brand-art", "Leaf2.png")))
        shutil.rmtree(root)
        shutil.rmtree(out)


if __name__ == "__main__":
    unittest.main()


class LookTests(unittest.TestCase):
    """The docs page wears the product's tokens; with none to go on it's plain, not borrowed."""

    def run_extract(self, swift):
        src, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, src)
        self.addCleanup(shutil.rmtree, out)
        os.makedirs(os.path.join(src, "App"))
        with open(os.path.join(src, "App", "Home.swift"), "w") as fh:
            fh.write(swift)
        subprocess.run([sys.executable, SCRIPT, "extract", src, "--out", out], check=True, capture_output=True)
        with open(os.path.join(out, "index.html")) as fh:
            return fh.read()

    def test_no_colour_tokens_gives_the_plain_page(self):
        page = self.run_extract('import SwiftUI\nstruct Home: View {\n  var body: some View {\n'
                                '    Text("Hi").font(.system(size: 17)).padding(16).cornerRadius(12)\n  }\n}\n')
        self.assertIn("--dark:#FFFFFF;--light:#151515", page)
        self.assertNotIn("Impact", page.split("</style>")[0].split("--d:")[1][:80])

    def test_sections_open_with_the_benchmark(self):
        page = self.run_extract('import SwiftUI\nstruct Home: View {\n  var body: some View {\n'
                                + "".join(f'    Text("a").font(.system(size: {s}))\n' for s in range(10, 40, 2)) + '  }\n}\n')
        self.assertIn("6–10 sizes", page)
        self.assertIn("You have 15.", page)
        self.assertIn("Cut about 5.", page)

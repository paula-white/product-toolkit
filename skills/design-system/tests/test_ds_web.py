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
        self.assertIn(("[data-theme=\"dark\"]", "#FFFFFF"), [(m["where"], m["value"]) for m in defs["root.--ink"]["modes"]])
        self.assertEqual(defs["root.--brand"]["resolved"], "#3D5AFE")  # :root wins over .brand-acme, read earlier
        use = self.inv["token_usage"]
        self.assertEqual(use["root.--brand"]["uses"], 6)  # .btn background, its focus ring, two in <x-button>, .search:focus-within, Badge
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

    def test_colours_through_tokens_are_not_literals(self):
        lit = [r for r in self.inv["colors"] if r["kind"] == "literal"]
        self.assertFalse([r for r in lit if r["code"] in ("background: var(--brand)", "color: var(--brand)")])  # token uses
        fg = [r for r in lit if r["code"] == "color: var(--x-button-fg, #fff)"]
        self.assertEqual([r["value"] for r in fg], ["#FFFFFF"])     # an undefined hook's fallback is typed in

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

    def test_font_shorthand_with_fluid_and_odd_units(self):
        self.assertEqual(dw.font_shorthand("800 clamp(44px, 6.4vw, 104px)/.9 'Archivo', sans-serif"),
                         ("clamp(44px, 6.4vw, 104px)", "800", "'Archivo', sans-serif"))
        self.assertEqual(dw.font_shorthand("900 12.4cqw/0.9 'Inter'"), ("12.4cqw", "900", "'Inter'"))
        self.assertEqual(dw.font_shorthand("italic 600 1rem / 1.4 Georgia, serif"), ("1rem", "600", "Georgia, serif"))
        self.assertEqual(dw.font_shorthand("500 15px 'Archivo'"), ("15px", "500", "'Archivo'"))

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
        self.assertEqual(by[".blog-card-title"]["bg"], "#101828")  # BlogCard.css sits on .blog-page's dark background
        self.assertTrue(by[".blog-card-title"]["pass"])
        self.assertNotIn(".pill", by)                            # white on an 18% white glass fill: depends on what's behind
        with open(os.path.join(self.out, "index.html")) as fh:
            self.assertIn("Contrast <em>", fh.read())

    def test_focus_and_hover_states(self):
        ss = self.inv["state_summary"]
        self.assertEqual([r["base"] for r in ss["removed"]], [".icon-btn"])          # outline off, nothing back
        # .search input loses its outline, but .search:focus-within draws a line under the field: not removed
        # .tab-pill:focus:not(:focus-visible) hides the ring for mouse clicks only: not removed either
        self.assertEqual([r["base"] for r in ss["weak"]], [".tab"])                  # 8% ink ring on white
        self.assertIn(".icon-btn", ss["hover_only"])
        self.assertNotIn(".btn", ss["hover_only"])                                   # has :focus-visible
        self.assertIn(["0.38", 1], ss["disabled"])
        with open(os.path.join(self.out, "index.html")) as fh:
            page = fh.read()
        self.assertIn('id="states"', page)
        self.assertIn("removed with nothing in its place", page)

    def test_shadow_root_styles_read_host_as_the_tag(self):
        views = {r["view"] for r in self.inv["colors"] if r["file"].endswith(("x-button.js", "app-card.ts"))}
        self.assertIn('x-button[variant="danger"] button', views)   # <style> in the shadow root's innerHTML
        self.assertIn('app-card[tone="quiet"]', views)                # Lit's static styles = css``
        self.assertIn("x-button button", views)                       # plain selectors stay inside the element
        self.assertIn(24.0, [r["value"] for r in self.inv["spacing"] if r["file"].endswith("app-card.ts")])  # var(--hook, 24px)
        pair = next(c for c in self.inv["contrast"] if c["view"] == "x-button button")
        self.assertEqual((pair["fg"], pair["bg"], pair["tier"]), ("#FFFFFF", "#3D5AFE", "same rule"))  # fallbacks resolve
        self.assertIn("x-button button", self.inv["state_summary"]["hover_only"])  # :host(:hover) with no focus style

    def test_react_components(self):
        by = {c["name"]: c for c in self.inv["components"] if not c.get("tag")}
        self.assertEqual(set(by), {"Card", "Badge", "Stat", "Home"})    # makeLabel returns no JSX: not a component
        badge = by["Badge"]
        self.assertEqual(badge["doc"], "A small label for status.")
        self.assertEqual([(p["name"], p["default"]) for p in badge["params"]],
                         [("label", ""), ("tone", "'neutral'"), ("size", "'md'"), ("onClick", "–"), ("icon", "–")])
        self.assertEqual(badge["params"][3]["type"], "(e: MouseEvent) => void")  # => inside a type isn't a bracket
        self.assertEqual(badge["variants"], [{"enum": "tone", "cases": ["neutral", "success", "warning"]},  # type, then markup
                                             {"enum": "size", "cases": ["sm", "md"]}])
        self.assertEqual(badge["tokens"], ["root.--brand"])
        self.assertEqual((badge["uses"], badge["used_in"]), (2, ["Home", "Stat"]))
        self.assertEqual(by["Stat"]["built_from"], ["Badge", "Card"])
        self.assertTrue(by["Stat"]["private"])
        self.assertTrue(by["Home"]["screen"])                       # a route's main component is a page
        self.assertFalse(by["Stat"]["screen"])                      # a helper in a page file isn't

    def test_custom_elements_are_components(self):
        by = {c["tag"]: c for c in self.inv["components"] if c.get("tag")}
        self.assertEqual(set(by), {"x-button", "app-card"})
        btn, card = by["x-button"], by["app-card"]
        self.assertEqual(btn["name"], "XButton")
        self.assertEqual(btn["doc"], "A button that takes its colours from the theme.")
        self.assertEqual([p["name"] for p in btn["params"]], ["variant", "disabled", "size"])  # observedAttributes
        self.assertEqual(btn["variants"], [{"enum": "variant", "cases": ["ghost", "danger", "primary"]}])  # styles, then markup
        self.assertEqual({x["name"]: x["doc"] for x in btn["slots"]}, {"icon": "An optional leading icon.", "default": "The label."})
        self.assertEqual([x["name"] for x in btn["parts"]], ["control"])
        self.assertEqual({h["name"]: h["default"] for h in btn["css_props"]}, {"--x-button-bg": "var(--brand)", "--x-button-fg": "#fff"})
        self.assertEqual(btn["tokens"], ["root.--brand", "root.--radius-md"])
        self.assertEqual((btn["uses"], btn["used_in"]), (2, ["AppCard", "index.html"]))
        params = {p["name"]: p for p in card["params"]}
        self.assertEqual(list(params), ["heading", "elevated", "tone"])  # @state() is internal
        self.assertEqual(params["elevated"]["type"], "Boolean · reflected")
        self.assertEqual(card["variants"], [{"enum": "tone", "cases": ["quiet", "default"]}])  # TS union type
        self.assertEqual(card["built_from"], ["XButton"])
        self.assertEqual([h["name"] for h in card["css_props"]], ["--app-card-padding"])

    def test_theming_hooks_are_not_missing_and_show_on_the_page(self):
        self.assertEqual(self.inv["undefined_vars"], ["--missing-token"])
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        os.makedirs(os.path.join(out, "components"))
        import base64  # photographed, so the components show
        with open(os.path.join(out, "components", "XButton.png"), "wb") as fh:
            fh.write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="))
        subprocess.run([sys.executable, SCRIPT, "extract", FIXTURE, "--out", out], check=True, capture_output=True)
        with open(os.path.join(out, "index.html")) as fh:
            page = fh.read()
        self.assertIn('data-c="XButton"', page)
        self.assertIn("Theming hooks", page)
        self.assertIn("&lt;x-button&gt;", page)
        self.assertNotIn("Screens <em>0</em>", page)
        with open(os.path.join(self.out, "inventory.md")) as fh:
            self.assertIn("## Custom elements", fh.read())

    def test_runtime_custom_properties_are_not_missing(self):
        self.assertNotIn("--glow-x", self.inv["undefined_vars"])  # set with style.setProperty in Card.jsx

    def test_names_built_or_written_at_runtime_are_not_missing(self):
        import ds_web
        src = {"theme.ts": "export const css = (c) => `:root { --ds-primary: ${c}; }`\n"
                           "for (const k in t) v[`--tone-${k}`] = t[k]\nr.setProperty(k.replace('--', '--site-'), v)\nconst s = { ['--h' as string]: 40 }",
               "a.css": ".x { color: var(--ds-primary); background: var(--palette-); border-color: var(--gone); }\n"
                        ".y { color: var(--tone-ink); background: var(--site-bg); height: var(--h); }"}
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        for name, text in src.items():
            with open(os.path.join(out, name), "w") as fh:
                fh.write(text)
        res = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, res)
        subprocess.run([sys.executable, SCRIPT, "extract", out, "--out", res], check=True, capture_output=True)
        with open(os.path.join(res, "inventory.json")) as fh:
            self.assertEqual(json.load(fh)["undefined_vars"], ["--gone"])

    def test_page_uses_web_wording(self):
        with open(os.path.join(self.out, "index.html")) as fh:
            page = fh.read()
        self.assertIn('id="breakpoints"', page)
        self.assertIn("browser text-size setting", page)
        self.assertNotIn("Dynamic Type", page)
        self.assertNotIn("SF Pro", page.split("<body")[1])


class PageMenu(unittest.TestCase):
    def test_design_and_components_stacked_with_their_own_menus(self):
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        subprocess.run([sys.executable, SCRIPT, "extract", FIXTURE, "--out", out], check=True, capture_output=True)
        with open(os.path.join(out, "index.html")) as fh:
            page = fh.read()
        self.assertIn('<div class="grp" data-view="design"><a class="gh" href="#overview"', page)
        self.assertIn('<div class="grp" data-view="components"><a class="gh" href="#components"', page)
        self.assertNotIn('class="seg"', page)
        self.assertIn("Add a component gallery for the design system", page)   # components, no pictures: how to add them
        self.assertIn("photographs each component in the browser", page)
        self.assertNotIn('class="ct"', page)          # no blank cards until the gallery step is done
        self.assertIn('<table class="ctab">', page)    # but a table of them, to read against the audit
        self.assertIn('<a href="#c-Badge" data-c="Badge">Badge</a>', page)   # each row opens its page
        self.assertIn('class="cd" data-c="Badge"', page)

    def test_no_components_says_what_it_looks_for(self):
        repo, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo)
        self.addCleanup(shutil.rmtree, out)
        with open(os.path.join(repo, "site.css"), "w") as fh:
            fh.write(":root { --ink: #111111; } body { color: var(--ink); padding: 16px; }\n")
        subprocess.run([sys.executable, SCRIPT, "extract", repo, "--out", out], check=True, capture_output=True)
        with open(os.path.join(out, "index.html")) as fh:
            page = fh.read()
        self.assertIn("No components yet.", page)
        self.assertIn("React components and web components", page)


class OneLogo(unittest.TestCase):
    def build(self, files, brand=None):
        repo, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo)
        self.addCleanup(shutil.rmtree, out)
        for rel, body in files.items():
            os.makedirs(os.path.dirname(os.path.join(repo, rel)) or repo, exist_ok=True)
            with open(os.path.join(repo, rel), "w") as fh:
                fh.write(body)
        cmd = [sys.executable, SCRIPT, "extract", repo, "--out", out]
        if brand:
            with open(os.path.join(repo, "brand.json"), "w") as fh:
                json.dump(brand, fh)
            cmd += ["--brand", os.path.join(repo, "brand.json")]
        subprocess.run(cmd, check=True, capture_output=True)
        with open(os.path.join(out, "index.html")) as fh:
            return fh.read()

    def test_logo_image_replaces_the_name(self):
        page = self.build({"site.css": "body { color: #111111; }", "index.html": "<title>Acme · Home</title>",
                           "public/site-logo.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>", "public/favicon.svg": "<svg/>"})
        self.assertEqual(page.count('class="logo"'), 1)            # one logo, in the menu
        self.assertIn('src="logo.svg"', page)
        self.assertNotIn('<div class="wm">', page)
        self.assertNotIn('class="sub"', page)
        self.assertIn('alt="Acme"', page)

    def test_favicon_is_not_a_logo_and_a_wordmark_wins(self):
        page = self.build({"site.css": "body { color: #111111; }", "index.html": "<title>Acme</title>", "public/favicon.svg": "<svg/>"})
        self.assertNotIn('class="logo"', page)
        self.assertIn('<div class="wm"><span>Acme</span></div>', page)
        page = self.build({"site.css": "body { color: #111111; }", "public/logo.svg": "<svg/>"}, {"wordmark": ["acme", "co"]})
        self.assertNotIn('class="logo"', page)                      # the brand's wordmark is the logo
        self.assertIn("<span>acme</span><span>co</span>", page)


class SiteLook(unittest.TestCase):
    def test_display_class_variable_weight_and_token_accent(self):
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo)
        with open(os.path.join(repo, "site.css"), "w") as fh:
            fh.write(":root { --p: #2B35F0; --ink: #0B0B0C; --display: 'Archivo', sans-serif; --dwt: 880; }\n"
                     "body { color: var(--ink); background: #FFFFFF; }\n"
                     ".display { font-family: var(--display); font-weight: var(--dwt); font-variation-settings: 'wdth' 125;"
                     " text-transform: uppercase; letter-spacing: -0.05em; }\n"
                     ".tag { background: var(--p); } .chip { color: var(--p); } .rule { border-color: var(--p); }\n"
                     ".brand-acme .hero { background: #4429BA; } .brand-acme .q { color: #4429BA; }\n"
                     ".brand-acme .k { color: #4429BA; } .brand-acme .z { border-color: #4429BA; }\n")
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        subprocess.run([sys.executable, SCRIPT, "extract", repo, "--out", out], check=True, capture_output=True)
        with open(os.path.join(out, "inventory.json")) as fh:
            st = json.load(fh)["site_style"]
        self.assertEqual((st["heading_font"], st["heading_weight"], st["heading_variation"]), ("Archivo", 880, "'wdth' 125"))
        self.assertEqual((st["heading_transform"], st["heading_tracking"]), ("uppercase", "-0.05em"))
        self.assertEqual(st["accent"], "#2B35F0")   # its most-used colour token, not the raw purple that appears more often
        with open(os.path.join(out, "index.html")) as fh:
            self.assertIn("family=Archivo:wdth,wght@125,880", fh.read())


class SelectorExceptions(unittest.TestCase):
    def extract(self, system=None):
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out)
        cmd = [sys.executable, SCRIPT, "extract", FIXTURE, "--out", out]
        if system is not None:
            fd, sysf = tempfile.mkstemp(suffix=".json")
            os.close(fd)
            self.addCleanup(os.remove, sysf)
            with open(sysf, "w") as fh:
                json.dump(system, fh)
            cmd += ["--system", sysf]
        subprocess.run(cmd, check=True, capture_output=True)
        with open(os.path.join(out, "inventory.json")) as fh:
            return json.load(fh)

    def test_a_selector_exception_leaves_them_out(self):
        inv = self.extract({"exceptions": ["selector:.brand-*"]})
        lit = {r["value"] for r in inv["colors"] if r["kind"] == "literal"}
        self.assertNotIn("#E4002B", lit)
        self.assertNotIn(13.0, [r["value"] for r in inv["spacing"] if r["file"].endswith("Button.css") and "hero" in r["view"]])
        self.assertEqual(inv["left_out"][".brand-*"], 5)   # 3 colours, 1 spacing, 1 contrast pair
        self.assertIn("#E4002B", {r["value"] for r in self.extract()["colors"] if r["kind"] == "literal"})  # counted without it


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

    def test_selector_exceptions_are_skipped(self):
        with open(self.tokens) as fh:
            t = json.load(fh)
        t["exceptions"] = ["selector:.brand-*"]
        with open(self.tokens, "w") as fh:
            json.dump(t, fh)
        with open(os.path.join(self.repo, "src", "components", "Button.css"), "a") as fh:
            fh.write(".brand-acme .cta { background: #FF5500; }\n.cta { background: #FF5500; }\n")
        out = self.audit().stdout
        self.assertEqual(out.count("#FF5500"), 2)  # one finding (message + echoed line): .cta, not .brand-acme .cta
        self.assertNotIn(".brand-acme .cta", out)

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

    def test_css_inside_a_component_is_checked_as_css(self):
        with open(os.path.join(self.repo, "src", "components", "x-chip.js"), "w") as fh:
            fh.write("const sheet = new CSSStyleSheet()\nsheet.replaceSync(`\n  :host { color: #3D5AFF; padding: 13px; }\n`)\n"
                     "class XChip extends HTMLElement {}\ncustomElements.define('x-chip', XChip)\nconst c = '#123'\n")
        out = self.audit().stdout
        self.assertIn("x-chip.js:3` **colour**: literal #3D5AFF: nearest token `var(--brand)`", out)
        self.assertIn("x-chip.js:3` **spacing**: 13px", out)
        self.assertIn("x-chip.js:7` **colour**: literal #123", out)  # quoted in JS: still a colour

    def test_exact_token_colour_suggests_the_variable(self):
        with open(os.path.join(self.repo, "src", "components", "Card.jsx"), "a") as fh:
            fh.write("export const tint = { color: '#1a1a2e', padding: 14 }\n")
        out = self.audit().stdout
        self.assertIn("literal #1a1a2e: use `var(--ink)`", out)


if __name__ == "__main__":
    unittest.main()

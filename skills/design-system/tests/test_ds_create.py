"""Tests for ds_create.py: a design system from a seed, no code needed.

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
SCRIPTS = os.path.join(HERE, "..", "scripts")
SCRIPT = os.path.join(SCRIPTS, "ds_create.py")
SEED = os.path.join(HERE, "..", "templates", "seed.json")
sys.path.insert(0, SCRIPTS)
import ds_create as dc  # noqa: E402

# Seeds chosen to be hard: a neon that fails as text on white, a navy that
# vanishes on black, a pale grey, and two brand colours at once.
HARD = [
    {"colors": {"primary": "#E8FF1A"}},
    {"colors": {"primary": "#0B1F44"}, "platform": "android"},
    {"colors": {"primary": "#C8C8C8"}, "platform": "web"},
    {"colors": {"primary": "#FF6B5B", "secondary": "#00B3A4", "neutral": "#2B2A2E"}, "feel": "bold"},
    {"colors": ["#7B2FFF", "#FFB800"], "feel": "editorial"},
]


class ColourMaths(unittest.TestCase):
    def test_oklch_round_trip(self):
        for h in ["#FF6B5B", "#0B1F44", "#E8FF1A", "#808080", "#FFFFFF", "#000000"]:
            self.assertEqual(dc.oklch_hex(*dc.hex_oklch(h)), h)

    def test_contrast_matches_wcag(self):
        self.assertAlmostEqual(dc.contrast("#000000", "#FFFFFF"), 21, places=1)
        self.assertAlmostEqual(dc.contrast("#767676", "#FFFFFF"), 4.54, places=2)

    def test_ramp_keeps_the_seed_exactly(self):
        for h in ["#FF6B5B", "#E8FF1A", "#0B1F44"]:
            steps, at = dc.ramp(h)
            self.assertEqual(dict(steps)[at], h)
            self.assertEqual([s for s, _ in steps], dc.STEPS)

    def test_ramp_runs_light_to_dark(self):
        steps, _ = dc.ramp("#00B3A4")
        lum = [dc.luminance(h) for _, h in steps]
        self.assertEqual(lum, sorted(lum, reverse=True))


class Build(unittest.TestCase):
    def test_every_pair_passes_for_hard_seeds(self):
        for seed in HARD:
            S = dc.build(seed)
            failing = [c for c in S["checks"] if not c["pass"]]
            self.assertFalse(failing, f"{seed}: {failing}")

    def test_neon_on_light_moves_text_but_keeps_the_brand_in_the_ramp(self):
        S = dc.build({"colors": {"primary": "#E8FF1A"}})
        self.assertNotEqual(S["themes"]["light"]["primaryText"][1], "#E8FF1A")
        self.assertIn("#E8FF1A", [h for _, h in S["palette"]["primary"]])
        self.assertTrue(any("primary as text" in n for n in S["notes"]))

    def test_type_scale_follows_benchmarks(self):
        for seed in HARD:
            S = dc.build(seed)
            sizes = sorted({r["size"] for r in S["type"]})
            self.assertTrue(6 <= len(sizes) <= 10, sizes)
            self.assertTrue(all(b - a >= 2 for a, b in zip(sizes, sizes[1:])), sizes)
            body = next(r for r in S["type"] if r["role"] == "body")
            self.assertTrue(16 <= body["size"] <= 18)
            self.assertTrue(all(r["line"] % 4 == 0 for r in S["type"] if r["size"] >= 14))

    def test_ios_system_font_uses_text_styles(self):
        S = dc.build({"colors": {"primary": "#FF6B5B"}, "platform": "ios"})
        body = next(r for r in S["type"] if r["role"] == "body")
        self.assertTrue(body["system_ios"])
        self.assertEqual(body["size"], 17)
        self.assertIn("Font.system(.body, weight: .regular)", dc.write_swift(S))

    def test_spacing_on_grid_and_targets_by_platform(self):
        self.assertTrue(all(v % 4 == 0 for v in dc.SPACE if v > 2))
        self.assertEqual(dc.build({"colors": {"primary": "#123456"}, "platform": "android"})["layout"]["touchTarget"], 48)
        self.assertEqual(dc.build({"colors": {"primary": "#123456"}, "platform": "ios"})["layout"]["touchTarget"], 44)

    def test_semantic_override_is_respected_and_text_adapts(self):
        S = dc.build({"colors": {"primary": "#E8FF1A"}, "semantic": {"dark": {"background": "#2B2A2E"}}})
        self.assertEqual(S["themes"]["dark"]["background"][1], "#2B2A2E")
        self.assertFalse([c for c in S["checks"] if not c["pass"]])

    def test_needs_a_primary(self):
        with self.assertRaises(SystemExit):
            dc.build({"colors": {"neutral": "#111111"}})


class NewColourRoles(unittest.TestCase):
    SEED = {"colors": {"primary": "#5C3A21"}, "accents": {"butter": "#F3D27A", "tangerine": {"hex": "#F28C28", "use": "Badges"}}}

    def test_warm_light_tints_lean_yellow_not_pink(self):
        h0 = dc.hex_oklch("#5C3A21")[2]
        shifted, _ = dc.ramp("#5C3A21")
        fixed, _ = dc.ramp("#5C3A21", hue_shift=False)
        self.assertGreater(dc.hex_oklch(dict(shifted)[100])[2], dc.hex_oklch(dict(fixed)[100])[2] + 5)
        self.assertGreater(dc.hex_oklch(dict(shifted)[100])[2], h0)
        self.assertEqual(dict(shifted)[dc.ramp("#5C3A21")[1]], "#5C3A21")

    def test_cool_hues_do_not_shift(self):
        for h in ("#0B1F44", "#00B3A4", "#7B2FFF"):
            self.assertEqual(dc.ramp(h)[0], dc.ramp(h, hue_shift=False)[0])

    def test_hue_shift_can_be_turned_off(self):
        S = dc.build({"colors": {"primary": "#5C3A21"}, "hueShift": False})
        self.assertEqual(S["palette"]["primary"], dc.ramp("#5C3A21", hue_shift=False)[0])

    def test_inverse_surface_reads_in_both_modes(self):
        for seed in HARD + [self.SEED]:
            S = dc.build(seed)
            for mode in ("light", "dark"):
                T = S["themes"][mode]
                self.assertGreaterEqual(dc.contrast(T["onInverseSurface"][1], T["inverseSurface"][1]), 4.5)
                self.assertGreaterEqual(dc.contrast(T["inversePrimary"][1], T["inverseSurface"][1]), 4.5)
                # Inverse means the opposite end from the page.
                self.assertGreater(dc.contrast(T["inverseSurface"][1], T["background"][1]), 7)

    def test_supporting_colours_stay_exact_with_a_readable_label(self):
        S = dc.build(self.SEED)
        self.assertFalse([c for c in S["checks"] if not c["pass"]])
        for mode in ("light", "dark"):
            T = S["themes"][mode]
            self.assertEqual(T["butter"][1], "#F3D27A")
            self.assertGreaterEqual(dc.contrast(T["onButter"][1], "#F3D27A"), 4.5)
            self.assertNotIn("butterText", T)  # supporting colours don't get button or text jobs
        rules = {a["name"]: a["rules"] for a in S["accents"]}
        self.assertEqual(rules["butter"]["light"]["as"], "fill")
        self.assertEqual(rules["butter"]["dark"]["as"], "text")
        self.assertIn("butter", S["palette"])

    def test_accent_names_are_checked(self):
        with self.assertRaises(SystemExit):
            dc.build({"colors": {"primary": "#123456"}, "accents": {"primary": "#FFD23F"}})


class SharedCases(unittest.TestCase):
    """Every copy of the generator must reproduce tests/cases/create-cases.json."""

    def test_skill_matches_shared_cases(self):
        sys.path.insert(0, os.path.join(HERE, "cases"))
        import make_cases
        with open(os.path.join(HERE, "cases", "create-cases.json")) as fh:
            cases = json.load(fh)["cases"]
        for c in cases:
            self.assertEqual(make_cases.output(dc.build(c["seed"])), c["expect"], c["seed"]["name"])


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        cls.res = subprocess.run([sys.executable, SCRIPT, SEED, "--out", cls.out], capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out)

    def test_writes_every_file(self):
        self.assertEqual(self.res.returncode, 0, self.res.stderr)
        for fn in ["index.html", "tokens.css", "Tokens.swift", "tokens.json", "design-system.json", "DESIGN-SYSTEM.md", "seed.json"]:
            self.assertTrue(os.path.getsize(os.path.join(self.out, fn)) > 0, fn)

    def test_design_system_json_works_with_audit_format(self):
        with open(os.path.join(self.out, "design-system.json")) as fh:
            ds = json.load(fh)
        self.assertIn(ds["primary"], ds["colors"])
        for k in ("type", "spacing", "radii", "exceptions"):
            self.assertIn(k, ds)
        self.assertIsInstance(ds["type"]["sizes"], list)

    def test_tokens_json_is_dtcg(self):
        with open(os.path.join(self.out, "tokens.json")) as fh:
            tok = json.load(fh)
        self.assertEqual(tok["color"]["light"]["background"]["$type"], "color")
        self.assertTrue(tok["color"]["light"]["background"]["$value"].startswith("{color.palette."))

    def test_css_has_both_themes_and_page_uses_tokens(self):
        with open(os.path.join(self.out, "tokens.css")) as fh:
            css = fh.read()
        self.assertIn('[data-theme="dark"]', css)
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertIn("prefers-reduced-motion", css)
        with open(os.path.join(self.out, "index.html")) as fh:
            page = fh.read()
        for section in ("overview", "colour", "type", "components", "screen"):
            self.assertIn(f'id="{section}"', page)
        self.assertIn('href="tokens.css"', page)
        self.assertNotRegex(page.split("<style>")[1].split("</style>")[0], r"#[0-9A-Fa-f]{6}\b")

    def test_swift_typechecks_when_xcode_is_present(self):
        dev = "/Applications/Xcode.app/Contents/Developer"
        if not os.path.isdir(dev):
            self.skipTest("Xcode not installed")
        env = dict(os.environ, DEVELOPER_DIR=dev)
        sdk = subprocess.run(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"], capture_output=True, text=True, env=env).stdout.strip()
        if not sdk:
            self.skipTest("no iOS simulator SDK")
        res = subprocess.run(["xcrun", "swiftc", "-typecheck", "-sdk", sdk, "-target", "arm64-apple-ios17.0-simulator",
                              os.path.join(self.out, "Tokens.swift")], capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()

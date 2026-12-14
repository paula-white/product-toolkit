"""Tests for ds_publish.py: the approved system as a reference page, tokens and agent rules.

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
SCRIPT = os.path.join(HERE, "..", "scripts", "ds_publish.py")
WEB = os.path.join(HERE, "fixtures", "SampleWeb")
APP = os.path.join(HERE, "fixtures", "SampleApp")
TW = os.path.join(HERE, "fixtures", "SampleTailwind")

SYSTEM = {"name": "Sample", "primary": "--brand",
          "colors": {"--brand": "#3D5AFE", "--ink": "#1A1A2E", "--paper": "#FFFFFF"},
          "type": {"sizes": [13, 16, 20, 40]}, "spacing": [4, 8, 12, 16, 24, 32], "radii": [8],
          "components": {"Actions": {"members": ["XButton"], "note": "One primary action per screen."}},
          "decisions": {"type": {"keep": 4, "why": "Small marketing site", "date": "2026-12-14"}}}
WORDS = """# Design system

Calm, readable and blue where it matters.

## Colour

| Token | Value | Use it for |
|---|---|---|
| `--brand` | #3D5AFE | Buttons and links |

Never put brand on brand.

## Type

| Size | Role |
|---|---|
| 16 | Body |

## Motion

Keep it under 200ms.
"""


class Publish(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.sysdir = os.path.join(self.tmp, "system")
        os.makedirs(self.sysdir)

    def publish(self, repo, system, words=None, out="out", *extra):
        sp = os.path.join(self.sysdir, "design-system.json")
        with open(sp, "w") as fh:
            json.dump(system, fh)
        if words:
            with open(os.path.join(self.sysdir, "DESIGN-SYSTEM.md"), "w") as fh:
                fh.write(words)
        out = os.path.join(self.tmp, out)
        res = subprocess.run([sys.executable, SCRIPT, repo, "--system", sp, "--out", out, *extra], capture_output=True, text=True)
        return res, out

    def read(self, out, name):
        with open(os.path.join(out, name)) as fh:
            return fh.read()

    def test_needs_an_approved_system(self):
        res = subprocess.run([sys.executable, SCRIPT, APP, "--out", os.path.join(self.tmp, "o")], capture_output=True, text=True)
        self.assertNotEqual(res.returncode, 0)          # SampleApp's design-system.json has rules but no values
        self.assertIn("no approved values", res.stderr)
        res = subprocess.run([sys.executable, SCRIPT, self.tmp, "--out", os.path.join(self.tmp, "o")], capture_output=True, text=True)
        self.assertIn("No approved system", res.stderr)

    def test_tokens_and_agent_rules(self):
        res, out = self.publish(WEB, SYSTEM, WORDS)
        tok = json.loads(self.read(out, "tokens.json"))
        self.assertEqual(tok["color"]["brand"], {"$type": "color", "$value": "#3D5AFE", "$description": "Buttons and links"})
        self.assertEqual(tok["spacing"]["16"], {"$type": "dimension", "$value": "16px"})
        self.assertEqual(tok["font-size"]["16"]["$description"], "Body")
        rules = self.read(out, "agent-rules.md")
        self.assertIn("`var(--brand)` #3D5AFE · primary: Buttons and links", rules)
        self.assertIn("**Spacing:** 4, 8, 12, 16, 24, 32.", rules)
        self.assertIn("Actions: XButton", rules)
        self.assertIn("ds_web.py audit", rules)

    def test_agent_rules_replace_only_their_own_block(self):
        agents = os.path.join(self.tmp, "CLAUDE.md")
        with open(agents, "w") as fh:
            fh.write("# Project\n\nUse pnpm.\n")
        self.publish(WEB, SYSTEM, WORDS, "out", "--agents", agents)
        first = self.read(self.tmp, "CLAUDE.md")
        self.assertTrue(first.startswith("# Project\n\nUse pnpm.\n"))
        self.assertEqual(first.count("design-system:start"), 1)
        changed = dict(SYSTEM, spacing=[4, 8, 16])
        self.publish(WEB, changed, WORDS, "out", "--agents", agents)
        second = self.read(self.tmp, "CLAUDE.md")
        self.assertEqual(second.count("design-system:start"), 1)
        self.assertIn("**Spacing:** 4, 8, 16.", second)
        self.assertNotIn("4, 8, 12, 16, 24, 32", second)
        self.assertIn("Use pnpm.", second)

    def test_same_system_same_files(self):
        _, a = self.publish(WEB, SYSTEM, WORDS, "a")
        _, b = self.publish(WEB, SYSTEM, WORDS, "b")
        for f in ("tokens.json", "agent-rules.md"):
            self.assertEqual(self.read(a, f), self.read(b, f), f)

    def test_swiftui_names(self):
        system = {"primary": "Palette.coral", "colors": {"Palette.ink": "#1C1B22", "Palette.paper": "#FAF6EE", "Palette.coral": "#FF6B5B"},
                  "type": {"sizes": [13, 17]}, "components": {"Cards": {"members": ["BookCard"]}}}
        res, out = self.publish(APP, system)
        self.assertEqual(res.returncode, 0, res.stderr)
        rules = self.read(out, "agent-rules.md")
        self.assertIn("`Palette.coral` #FF6B5B · primary", rules)
        self.assertIn("Cards: BookCard", rules)
        self.assertIn("ds_swift.py audit", rules)
        self.assertEqual(sorted(os.listdir(out)), ["agent-rules.md", "tokens.json"])   # no page: the design system page is Discover's

    def test_rules_fit_what_the_project_has(self):
        why = {"label": "Glow only", "why": "Soft light behind the art.", "only": ["*/Motion/*"]}
        system = {"colors": {"Palette.ink": "#1C1B22", "Glow.a": "#FFEE88", "Glow.b": "#FFDD66"},
                  "restricted": {"Glow.a": why, "Glow.b": why}, "type": {"sizes": [13, 17]}}
        res, out = self.publish(APP, system)              # no DESIGN-SYSTEM.md written
        self.assertEqual(res.returncode, 0, res.stderr)
        rules = self.read(out, "agent-rules.md")
        self.assertNotIn("DESIGN-SYSTEM.md", rules)       # don't send the agent to a file that isn't there
        self.assertEqual(rules.count("Soft light behind the art."), 1)
        self.assertIn("`Glow.a`, `Glow.b` are **Glow only**", rules)

    def test_tailwind_names_the_classes(self):
        res, out = self.publish(TW, {"colors": {"brand": "#3D5AFE"}, "spacing": [4, 8]})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("`bg-brand · text-brand` #3D5AFE", self.read(out, "agent-rules.md"))


if __name__ == "__main__":
    unittest.main()

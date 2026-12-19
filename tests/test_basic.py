import tempfile
import unittest
from pathlib import Path

from agentparity.analyze import analyze, anchors_of
from agentparity.sources import claude_project_slug, collect


def w(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.proj = root / "proj"
        self.claude = root / "claude"
        self.codex = root / "codex"
        (self.proj / ".git").mkdir(parents=True)
        w(self.proj / "AGENTS.md", "# Rules\n\n- Run `make lint` before every commit.\n")
        w(self.proj / "CLAUDE.md", "@AGENTS.md\n\n- Bump `APP_VERSION` in `client/init.lua` on every release.\n")
        mem = self.claude / "projects" / claude_project_slug(self.proj) / "memory"
        w(mem / "MEMORY.md", "- [x](x.md)\n")
        w(mem / "release.md", "---\nname: release\ndescription: tag releases with scripts/tag.ps1\n"
          "metadata:\n  type: feedback\n---\n\nAlways run `tag.ps1 -Push` after `make lint`.\n\n"
          "**Why:** forgot once in `old_thing.py`.\n")
        w(mem / "lint.md", "---\nname: lint\ndescription: lint first\nmetadata:\n  type: feedback\n---\n\n"
          "Run `make lint` and `lint_all` before every commit.\n")
        w(self.proj / ".claude/skills/s1/SKILL.md", "---\nname: s1\n---\nhello\n")
        w(self.codex / "skills/s1/SKILL.md", "---\nname: s1\n---\nhello changed\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_visibility_and_verdicts(self):
        inv = collect(self.proj, self.claude, self.codex)
        agents = [d for d in inv.docs if d.path.endswith("AGENTS.md")][0]
        self.assertEqual(agents.visible, {"claude", "codex"})      # imported by CLAUDE.md
        findings, _ = analyze(inv)
        by = {(Path(f.unit.doc.path).name, f.unit.line): f for f in findings}
        rel = [f for (n, _), f in by.items() if n == "release.md"][0]
        self.assertEqual(rel.verdict, "missing")
        self.assertNotIn("old_thing.py", rel.unit.anchors)          # Why: part ignored
        cl = [f for (n, _), f in by.items() if n == "CLAUDE.md"][0]
        self.assertEqual(cl.unit.line, 3)                            # line numbers kept
        self.assertEqual(cl.verdict, "missing")
        skills = {s["name"]: s for s in inv.skills}
        self.assertEqual(len([s for s in inv.skills if s["name"] == "s1"]), 2)  # two different copies

    def test_moves_grouped_by_shared_target(self):
        from agentparity.cli import suggest_moves
        inv = collect(self.proj, self.claude, self.codex)
        findings, _ = analyze(inv)
        moves = dict(suggest_moves(inv, [f for f in findings if f.verdict != "covered"]))
        self.assertIn("AGENTS.md", moves)
        self.assertTrue(all(len(v) >= 1 for v in moves.values()))

    def test_load_check_sentinels(self):
        from agentparity.loadcheck import passed, sentinels
        w(self.proj / "AGENTS.md", "# Rules\n\n- Run the full lint suite with make lint before every single commit to main.\n")
        inv = collect(self.proj, self.claude, self.codex)
        s = [x for x in sentinels(inv) if x[1].endswith("AGENTS.md")]
        self.assertEqual({x[0] for x in s}, {"claude", "codex"})
        head, tail = s[0][2], s[0][3]
        self.assertTrue(head.startswith("Run the full lint"))
        self.assertTrue(passed("Run the full lint suite with make lint before every single commit to main.", tail))
        self.assertFalse(passed("NOT FOUND", tail))

    def test_anchors(self):
        a = anchors_of("Bump APP_VERSION in otcv8/init.lua, never use tree 3608 or --bez-studio. See [[x]] 2026-11-11.")
        for x in ("APP_VERSION", "init.lua", "3608", "--bez-studio"):
            self.assertIn(x, a)
        self.assertNotIn("2026", " ".join(a))


if __name__ == "__main__":
    unittest.main()

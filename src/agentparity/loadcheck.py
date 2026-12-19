"""Control check: does each agent actually have its instruction files in context?

A file can exist and still not be loaded (wrong folder, import depth, a harness that skips
project instructions in some directories). For every instruction file an agent should load,
we take one distinctive line, show the agent only its first words, and ask it to complete the
line from memory, with no tools. If the answer contains the rest of the line, the file was loaded.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

KINDS = {"agents-md", "claude-md", "claude-rule", "claude-memory-index"}
PROMPT = ("Answer from the instructions already in your context. Do not read files, run commands or use "
          "tools. Complete this line exactly as it appears in your instructions, or answer NOT FOUND:\n\n{head}")


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def sentinels(inv, per_file: int = 1):
    """[(side, doc_path, head, tail)] — one distinctive line per instruction file per agent."""
    out = []
    for d in inv.docs:
        if d.kind not in KINDS:
            continue
        parent = Path(d.path).parent
        try:
            parent.relative_to(inv.project)
            if parent != inv.project and parent.name != ".claude":
                continue   # nested files load only when the agent works in that folder
        except ValueError:
            pass
        picked = 0
        for line in d.text.splitlines():
            s = line.strip().lstrip("-*+> ").strip()
            if len(s) < 50 or s.startswith(("#", "@", "|", "```")):
                continue
            words = s.split()
            if len(words) < 10:
                continue
            head, tail = " ".join(words[:5]), " ".join(words[5:12])
            for side in sorted(d.visible):
                out.append((side, d.path, head, tail))
            picked += 1
            if picked >= per_file:
                break
    return out


def commands(project: Path, side: str, prompt: str) -> list[str]:
    if side == "claude":
        return [shutil.which("claude") or "claude", "-p", prompt, "--disallowedTools",
                "Read", "Glob", "Grep", "Bash", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "Task",
                "--max-turns", "2", "--no-session-persistence", "--strict-mcp-config"]
    return [shutil.which("codex") or "codex", "exec", prompt, "-C", str(project), "-s", "read-only",
            "--ephemeral", "--skip-git-repo-check"]


def passed(answer: str, tail: str) -> bool:
    want = _norm(tail).split()
    got = _norm(answer)
    hits = sum(1 for w in want if w in got)
    return bool(want) and hits >= max(2, int(len(want) * 0.6))


def run(inv, project: Path, execute: bool, rel) -> tuple[str, bool]:
    rows, ok_all = [], True
    L = ["# agentparity load check\n",
         "Each line below is taken from an instruction file the agent should load. The agent sees only "
         "the first words and must complete the line with no tools. Codex cannot be stopped from reading "
         "files in its read-only sandbox, so a Codex pass is weaker evidence.\n"]
    for side, path, head, tail in sentinels(inv):
        prompt = PROMPT.format(head=head)
        cmd = commands(project, side, prompt)
        if not execute:
            rows.append(f"| {side} | `{rel(path)}` | `{head} …` | not run |")
            continue
        try:
            p = subprocess.run(cmd, cwd=project, capture_output=True, text=True, encoding="utf-8",
                               stdin=subprocess.DEVNULL, timeout=300)
            ans = p.stdout
            ok = passed(ans, tail)
        except (OSError, subprocess.TimeoutExpired) as e:
            ans, ok = str(e), False
        ok_all &= ok
        rows.append(f"| {side} | `{rel(path)}` | `{head} …` | {'**loaded**' if ok else '**NOT loaded?**'} |")
    L.append("| Agent | File | Line starts with | Result |\n|---|---|---|---|")
    L += rows
    if not execute:
        L.append("\nNothing was run. Add `--run` to ask each agent (one short call per line; uses your "
                 "Claude Code / Codex quota).")
    return "\n".join(L) + "\n", ok_all

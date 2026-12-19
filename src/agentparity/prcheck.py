"""Limit findings to what a pull request changed (for CI)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path


def changed_lines(repo: Path, base: str) -> dict[str, set]:
    """{absolute path: set of changed line numbers in HEAD} for `git diff base...HEAD`."""
    out = subprocess.run(["git", "-C", str(repo), "diff", "--unified=0", "--no-color",
                          "--no-ext-diff", f"{base}...HEAD"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise SystemExit(f"git diff failed: {out.stderr.strip()}")
    files: dict[str, set] = {}
    cur = None
    for line in out.stdout.splitlines():
        if line.startswith("+++ "):
            p = line[4:].strip()
            cur = None if p == "/dev/null" else str((repo / p[2:]).resolve())
            if cur:
                files.setdefault(cur, set())
        elif line.startswith("@@") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if m:
                start, n = int(m.group(1)), int(m.group(2) or 1)
                files[cur].update(range(start, start + max(n, 1)))
    return files


def chunk_lines(unit) -> range:
    n = unit.text.count(" ") // 12 + 1          # rough: chunks are joined lines
    return range(unit.line, unit.line + n + 1)


def filter_findings(findings, changed: dict[str, set]):
    keep = []
    for f in findings:
        p = str(Path(f.unit.doc.path).resolve())
        if p not in changed:
            continue
        if f.unit.line == 0 or any(l in changed[p] for l in chunk_lines(f.unit)):
            keep.append(f)
    return keep


def filter_skills(skills, changed: dict[str, set]):
    """Skills touched by the PR whose copies are not identical across agents."""
    out = []
    by: dict[str, list] = {}
    for s in skills:
        by.setdefault(s["name"], []).append(s)
    for name, recs in by.items():
        touched = any(any(c.startswith(str(Path(r["path"]).resolve())) for c in changed) for r in recs)
        if not touched:
            continue
        sides = set().union(*(r["sides"] for r in recs))
        if len({r["hash"] for r in recs}) > 1 or sides != {"claude", "codex"}:
            out.append({"name": name, "copies": len(recs), "sides": sorted(sides)})
    return out

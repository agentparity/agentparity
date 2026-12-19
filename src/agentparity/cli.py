"""agentparity: which project rules does only one of your coding agents know?"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from . import __version__
from .analyze import analyze
from .sources import collect, default_claude_home, default_codex_home

ORDER = {"missing": 0, "partial": 1, "unclear": 2, "covered": 3}
NAME = {"claude": "Claude Code", "codex": "Codex"}


def rel(p: str, inv) -> str:
    for root in (inv.project, inv.claude_home, inv.codex_home):
        try:
            return Path(p).relative_to(root).as_posix()
        except ValueError:
            pass
    return p


def md_report(inv, findings, vis, show_covered: bool, limit: int) -> str:
    L = []
    L.append(f"# agentparity report: `{inv.project.name}`\n")
    L.append(f"agentparity {__version__}. Project `{inv.project}`, Claude home `{inv.claude_home}`, "
             f"Codex home `{inv.codex_home}`.\n")

    # ---- inventory
    L.append("## What each agent can load\n")
    L.append("| Source | Claude Code | Codex |\n|---|---|---|")
    kinds = Counter()
    for d in inv.docs:
        for s in d.visible:
            kinds[(d.kind, s)] += 1
    for k in ["agents-md", "claude-md", "claude-rule", "linked", "claude-memory-index",
              "claude-memory", "codex-memory", "skill"]:
        a, b = kinds[(k, "claude")], kinds[(k, "codex")]
        if a or b:
            L.append(f"| {k} files | {a} | {b} |")
    mem = [d for d in inv.docs if d.kind == "claude-memory"]
    types = Counter(d.meta.get("type", "?") for d in mem)
    cmem = [d for d in inv.docs if d.kind == "codex-memory"]
    L.append("")
    L.append(f"- Claude auto memory: **{len(mem)}** topic files"
             + (f" ({', '.join(f'{v} {k}' for k, v in types.most_common())})" if mem else "")
             + (f" in `{inv.memory_dir}`" if inv.memory_dir else ""))
    L.append(f"- Codex memories: **{len(cmem)}** entries")
    for n in inv.notes:
        L.append(f"- {n}")
    L.append("")

    # ---- skills
    if inv.skills:
        L.append("## Skills\n")
        by = defaultdict(list)
        for s in inv.skills:
            by[s["name"]].append(s)
        L.append("| Skill | Claude Code | Codex | Copies identical? |\n|---|---|---|---|")
        for name in sorted(by):
            recs = by[name]
            c = [r for r in recs if "claude" in r["sides"]]
            x = [r for r in recs if "codex" in r["sides"]]
            hashes = {r["hash"] for r in recs}
            same = "yes" if (c and x and len(hashes) == 1) else ("**NO**" if c and x else "one side only")
            phys = sum(1 + len(r["aliases"]) for r in recs)
            note = f" ({phys} paths, {len(recs)} physical copies)" if phys != len(recs) else ""
            L.append(f"| {name} | {'yes' if c else '—'} | {'yes' if x else '—'} | {same}{note} |")
        L.append("")

    # ---- findings
    L.append("## Rules only one agent can see\n")
    L.append("Each rule below lives in a file only one agent loads. We looked for it in everything "
             "the other agent loads. **missing** = none of its anchors (file names, identifiers, "
             "flags, IDs) appear there; **partial** = some do; **unclear** = no anchors, judged by "
             "wording only; **covered** = most anchors appear.\n")
    tally = Counter((f.unit.side, f.verdict) for f in findings)
    L.append("| Known only to | missing | partial | unclear | covered |\n|---|---|---|---|---|")
    for s in ("claude", "codex"):
        L.append(f"| {NAME[s]} | {tally[(s,'missing')]} | {tally[(s,'partial')]} | "
                 f"{tally[(s,'unclear')]} | {tally[(s,'covered')]} |")
    L.append("")

    def sort_key(f):
        conf = {"high": 0, "medium": 1, "low": 2}[f.confidence]
        return (ORDER[f.verdict], conf, -len(f.unit.anchors))

    def emit(fs, other):
        for f in fs[:limit]:
            u = f.unit
            src = rel(u.doc.path, inv) + (f":{u.line}" if u.line else "")
            L.append(f"- **{f.verdict}** [{f.confidence}] `{src}`: {u.title}")
            if u.doc.kind.endswith("memory"):
                L.append(f"  - rule: {u.text.splitlines()[0][:220]}")
            if f.missing:
                L.append(f"  - not found in {NAME[other]} files: " + ", ".join(f"`{a}`" for a in f.missing[:8]))
            if f.found:
                parts = []
                for a, ps in list(f.found.items())[:5]:
                    parts.append(f"`{a}` → {rel(ps[0], inv)}" + (f" +{len(ps)-1}" if len(ps) > 1 else ""))
                L.append("  - found: " + "; ".join(parts))
            if f.best and f.verdict != "missing":
                s, d, line, t = f.best[0]
                L.append(f"  - closest {NAME[other]} text ({s:.2f}): {rel(d.path, inv)}:{line} “{t[:140]}”")
            if f.stale:
                L.append("  - possibly stale: " + ", ".join(f"`{a}`" for a in f.stale) + " not found in the project")
        if len(fs) > limit:
            L.append(f"- … {len(fs) - limit} more (use `--limit` or `--json`)")
        L.append("")

    for side in ("claude", "codex"):
        fs = sorted((f for f in findings if f.unit.side == side
                     and (show_covered or f.verdict != "covered")), key=sort_key)
        other = "codex" if side == "claude" else "claude"
        groups = [("decisions and guidance in memory (type: feedback)",
                   [f for f in fs if f.unit.mtype == "feedback"]),
                  ("rules in instruction files only this agent loads",
                   [f for f in fs if not f.unit.doc.kind.endswith("memory")]),
                  ("other memory (project facts, references)",
                   [f for f in fs if f.unit.doc.kind.endswith("memory") and f.unit.mtype != "feedback"])]
        for gtitle, gfs in groups:
            if gfs:
                L.append(f"### Known to {NAME[side]}, probably not to {NAME[other]}: {gtitle}\n")
                emit(gfs, other)

    moves = suggest_moves(inv, [f for f in findings if f.verdict != "covered"])
    if moves:
        L.append("## Where to move them, grouped by target file\n")
        L.append("Target = a file both agents already load that holds the closest text or the found anchors; "
                 "otherwise `AGENTS.md`. Move one group per edit.\n")
        for target, fs in moves:
            L.append(f"### `{target}` ({len(fs)})\n")
            for f in fs[:limit]:
                u = f.unit
                src = rel(u.doc.path, inv) + (f":{u.line}" if u.line else "")
                L.append(f"- {f.verdict}: `{src}`: {u.title[:120]}")
            if len(fs) > limit:
                L.append(f"- … {len(fs) - limit} more")
            L.append("")

    L.append("## How to read this\n")
    L.append("- Anchors are matched verbatim, so they work across languages. A rule phrased with no "
             "file name, identifier or ID is judged on wording alone and marked **unclear** or [low].")
    L.append("- An anchor that appears in most of the other agent's files (e.g. the project name) is ignored.")
    L.append("- An anchor found on the other side does not prove the same rule is stated there. Check the "
             "`found` paths. Use `--judge-out judge.jsonl` to hand uncertain rules and candidate "
             "paragraphs to an LLM.")
    L.append("- Folders matching *backup*, *archive*, *snapshot* are skipped by default; add your own with `--exclude`.")
    L.append("- Fix: move the rule into a file both agents load (`AGENTS.md`, imported from `CLAUDE.md` "
             "with `@AGENTS.md`), or into a skill copied byte-identically to both skill folders.")
    return "\n".join(L) + "\n"


def suggest_moves(inv, findings):
    """Group findings by a shared target file (visible to both agents) to move them into."""
    noisy = re.compile(r"(^|[\\/])(research|output|outputs|review|reviews|archive|logs?|tmp)([\\/]|$)", re.I)

    def good(d):
        if len(d.visible) != 2:
            return False
        try:
            r = Path(d.path).relative_to(inv.project)
        except ValueError:
            return d.kind == "skill"
        return d.kind in ("agents-md", "skill") or (d.kind == "linked" and not noisy.search(str(r)))
    shared = {d.path for d in inv.docs if good(d)}
    default = "AGENTS.md"
    groups = defaultdict(list)
    for f in findings:
        votes = Counter()
        for ps in f.found.values():
            for p in ps:
                if p in shared:
                    votes[p] += 1
        for s, d, _line, _t in f.best:
            if d.path in shared and s >= 0.2:
                votes[d.path] += s
        target = rel(votes.most_common(1)[0][0], inv) if votes else default
        groups[target].append(f)
    return sorted(groups.items(), key=lambda kv: (kv[0] != default, -len(kv[1]), kv[0]))


def judge_records(inv, findings):
    prompt = ("You compare coding-agent rules. RULE is known to one agent. CANDIDATES are the closest "
              "passages the other agent loads. Answer JSON {\"verdict\": \"stated|contradicted|absent\", "
              "\"evidence\": \"<quote or empty>\"}. 'stated' only if a candidate gives the same instruction.")
    for f in findings:
        if f.verdict == "covered" and f.confidence != "low":
            continue
        yield {
            "instruction": prompt,
            "rule_source": rel(f.unit.doc.path, inv),
            "known_to": f.unit.side,
            "rule": f.unit.text[:2000],
            "heuristic": {"verdict": f.verdict, "confidence": f.confidence,
                          "anchors_missing": f.missing, "anchors_found": list(f.found)},
            "candidates": [{"source": f"{rel(d.path, inv)}:{line}", "score": round(s, 3), "text": t[:1200]}
                           for s, d, line, t in f.best],
        }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agentparity", description=__doc__)
    ap.add_argument("project", nargs="?", default=".", help="project folder (default: current)")
    ap.add_argument("--claude-home", type=Path, default=None, help="default: $CLAUDE_CONFIG_DIR or ~/.claude")
    ap.add_argument("--codex-home", type=Path, default=None, help="default: $CODEX_HOME or ~/.codex")
    ap.add_argument("--max-depth", type=int, default=4, help="how deep to look for nested AGENTS.md")
    ap.add_argument("--exclude", action="append", default=[], help="glob of subfolders to skip (repeatable)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    ap.add_argument("-o", "--output", type=Path, help="write the report to this file")
    ap.add_argument("--show-covered", action="store_true", help="also list rules that look covered")
    ap.add_argument("--limit", type=int, default=40, help="max rules listed per side (Markdown)")
    ap.add_argument("--judge-out", type=Path, help="write uncertain rules + candidates as JSONL for an LLM")
    ap.add_argument("--fail-on", choices=["missing", "partial", "never"], default="never",
                    help="exit 1 if any rule has this verdict (for CI)")
    ap.add_argument("--repo-only", action="store_true",
                    help="ignore ~/.claude and ~/.codex (CI: only files in the repo)")
    ap.add_argument("--changed-since", metavar="REF",
                    help="only report rules and skills changed in REF...HEAD (pull request check)")
    ap.add_argument("--no-stale", action="store_true", help="skip the 'file no longer exists' check")
    ap.add_argument("--check-loaded", action="store_true",
                    help="control check: list one line per instruction file each agent should load")
    ap.add_argument("--run", action="store_true",
                    help="with --check-loaded: ask Claude Code and Codex to complete each line (uses quota)")
    ap.add_argument("--version", action="version", version=f"agentparity {__version__}")
    a = ap.parse_args(argv)

    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    if a.repo_only:
        nowhere = Path(a.project).resolve() / ".agentparity-no-home"
        a.claude_home = a.codex_home = nowhere
    inv = collect(Path(a.project), a.claude_home or default_claude_home(),
                  a.codex_home or default_codex_home(), a.max_depth, a.exclude)
    if a.repo_only:
        inv.notes = [n for n in inv.notes if ".agentparity-no-home" not in n]
        inv.notes.append("Repo-only mode: personal memory and home skill folders are not read")
    if a.check_loaded:
        from .loadcheck import run as load_run
        report, ok = load_run(inv, inv.project, a.run, lambda p: rel(p, inv))
        if a.output:
            a.output.write_text(report, encoding="utf-8")
            print(f"wrote {a.output}")
        else:
            print(report)
        return 0 if ok else 1
    findings, vis = analyze(inv, check_stale=not a.no_stale)
    if a.changed_since:
        from .prcheck import changed_lines, filter_findings, filter_skills
        changed = changed_lines(inv.git_root, a.changed_since)
        findings = filter_findings(findings, changed)
        drift = filter_skills(inv.skills, changed)
        inv.notes.append(f"Pull request mode: {len(changed)} changed files since {a.changed_since}")
        for s in drift:
            inv.notes.append(f"Skill `{s['name']}` changed here and its copies differ or exist for one agent only "
                             f"({', '.join(s['sides'])}, {s['copies']} copies)")
        if drift and a.fail_on != "never":
            findings_fail_skill = True
        else:
            findings_fail_skill = False
    else:
        findings_fail_skill = False

    if a.json:
        target_of = {id(f): t for t, fs in suggest_moves(inv, findings) for f in fs}
        out = json.dumps({
            "version": __version__, "project": str(inv.project),
            "notes": inv.notes,
            "docs": [{"path": d.path, "kind": d.kind, "visible": sorted(d.visible), "tier": d.tier}
                     for d in inv.docs],
            "skills": [{**s, "sides": sorted(s["sides"])} for s in inv.skills],
            "findings": [{"source": f.unit.doc.path, "line": f.unit.line, "known_to": f.unit.side,
                          "type": f.unit.mtype, "title": f.unit.title, "verdict": f.verdict,
                          "confidence": f.confidence, "anchors_missing": f.missing,
                          "anchors_found": f.found, "possibly_stale": f.stale,
                          "suggested_target": target_of.get(id(f))} for f in findings],
        }, ensure_ascii=False, indent=2)
    else:
        out = md_report(inv, findings, vis, a.show_covered, a.limit)

    if a.output:
        a.output.write_text(out, encoding="utf-8")
        print(f"wrote {a.output}")
    else:
        print(out)

    if a.judge_out:
        with a.judge_out.open("w", encoding="utf-8") as fh:
            n = 0
            for r in judge_records(inv, findings):
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                n += 1
        print(f"wrote {n} records to {a.judge_out}", file=sys.stderr)

    if a.fail_on != "never":
        if findings_fail_skill:
            return 1
        bad = {"missing"} if a.fail_on == "missing" else {"missing", "partial"}
        if any(f.verdict in bad and f.confidence != "low" for f in findings):
            return 1
    return 0

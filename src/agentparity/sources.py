"""Collect what each coding agent can see for one project.

Every document gets a visibility set ({"claude"}, {"codex"} or both) and a
tier ("always" = loaded at session start, "on-demand" = loaded when the agent
touches a subdirectory / opens a linked file / uses a skill).

Discovery rules follow the vendors' docs as read on 2026-12-19:
- Claude Code: https://code.claude.com/docs/en/memory , /en/skills
- Codex: AGENTS.md, skills and memories pages on developers.openai.com/codex
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
             ".next", ".cache", "target", ".idea", ".vs"}
DEFAULT_EXCLUDES = ["*backup*", "*Backup*", "*archive*", "*snapshot*"]
MAX_FILE_BYTES = 512 * 1024
TEXT_EXT = {".md", ".txt", ".mdc", ".toml", ".yaml", ".yml", ".json", ".rules"}


@dataclass
class Doc:
    path: str             # display path (or pseudo path for sqlite rows)
    kind: str             # agents-md, claude-md, claude-rule, claude-memory, codex-memory, skill, linked
    visible: set          # {"claude"}, {"codex"} or both
    tier: str             # always | on-demand
    text: str
    meta: dict = field(default_factory=dict)


def read_text(p: Path) -> str | None:
    try:
        if p.stat().st_size > MAX_FILE_BYTES:
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def git_root(start: Path) -> Path:
    cur = start.resolve()
    for d in [cur, *cur.parents]:
        if (d / ".git").exists():
            return d
    return cur


def claude_project_slug(project: Path) -> str:
    # Claude Code names project folders by replacing every non-alphanumeric char with "-".
    return re.sub(r"[^A-Za-z0-9]", "-", str(project.resolve()))


def default_claude_home() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(env) if env else Path.home() / ".claude"


def default_codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else Path.home() / ".codex"


# ---------------------------------------------------------------- frontmatter

FM_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.S)


def split_frontmatter(text: str) -> tuple[dict, str]:
    m = FM_RE.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        mm = re.match(r"\s*([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if mm and mm.group(2).strip():
            meta[mm.group(1)] = mm.group(2).strip().strip('"\'')
    return meta, text[m.end():]


# ---------------------------------------------------------------- CLAUDE.md imports

IMPORT_RE = re.compile(r"(?<![\w`])@((?:~|\.{1,2})?[\w./\\-]+\.\w+)")


def strip_code(text: str) -> str:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return re.sub(r"`[^`\n]*`", "", text)


def resolve_imports(path: Path, depth: int = 0, seen: set | None = None) -> list[Path]:
    """Files imported with @path from a CLAUDE.md, recursively (max 4 hops per docs)."""
    seen = seen if seen is not None else set()
    out = []
    text = read_text(path)
    if text is None or depth >= 4:
        return out
    for m in IMPORT_RE.finditer(strip_code(text)):
        ref = m.group(1)
        target = Path(os.path.expanduser(ref)) if ref.startswith("~") else (path.parent / ref)
        try:
            target = target.resolve()
        except OSError:
            continue
        if target.is_file() and target not in seen:
            seen.add(target)
            out.append(target)
            out.extend(resolve_imports(target, depth + 1, seen))
    return out


def text_without_imports(text: str) -> str:
    # blank out import lines (keep line numbers stable)
    return "\n".join("" if re.fullmatch(r"\s*@\S+\s*", l) else l for l in text.splitlines())


# ---------------------------------------------------------------- skills

def skill_dirs(root: Path) -> dict[str, Path]:
    out = {}
    if root.is_dir():
        for d in sorted(root.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                out[d.name] = d
            elif d.is_dir() and d.name in ("synced",):
                out.update(skill_dirs(d))
    return out


def tree_hash(d: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    n = 0
    for p in sorted(d.rglob("*")):
        if p.is_file() and not any(part in SKIP_DIRS for part in p.parts):
            h.update(p.relative_to(d).as_posix().encode())
            h.update(b"\0")
            h.update(hashlib.sha256(p.read_bytes()).digest())
            n += 1
    return h.hexdigest()[:16], n


def skill_text_files(d: Path) -> list[Path]:
    out = []
    for p in sorted(d.rglob("*")):
        if p.is_file() and p.suffix.lower() in TEXT_EXT and p.suffix.lower() != ".json":
            out.append(p)
    return out[:200]


# ---------------------------------------------------------------- linked docs

LINK_RE = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)|`([^`\s]+\.md)(?:#[^`]*)?`")


def linked_paths(doc_path: Path, text: str, roots: list[Path]) -> list[Path]:
    out = []
    for m in LINK_RE.finditer(text):
        ref = (m.group(1) or m.group(2)).replace("\\", "/")
        if "://" in ref or "<" in ref or "*" in ref:
            continue
        cands = [doc_path.parent / ref] + [r / ref for r in roots]
        if re.match(r"^[A-Za-z]:/", ref):
            cands = [Path(ref)]
        for c in cands:
            try:
                if c.is_file():
                    out.append(c.resolve())
                    break
            except OSError:
                pass
    return out


# ---------------------------------------------------------------- collection

@dataclass
class Inventory:
    project: Path
    git_root: Path
    claude_home: Path
    codex_home: Path
    docs: list = field(default_factory=list)
    skills: list = field(default_factory=list)      # dicts: name, side, path, hash, files
    notes: list = field(default_factory=list)       # human-readable facts about discovery
    memory_dir: Path | None = None


def walk_named(root: Path, names: set, max_depth: int, excludes: list[str]) -> list[Path]:
    out = []
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        depth = len(rel.parts)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".claude-worktree")
                       and not any(Path(rel, d).match(x) for x in excludes)]
        if depth >= max_depth:
            dirnames[:] = []
        for f in filenames:
            if f in names:
                out.append(Path(dirpath) / f)
    return out


def collect(project: Path, claude_home: Path, codex_home: Path, max_depth: int = 4,
            excludes: list[str] | None = None) -> Inventory:
    excludes = list(excludes or []) + DEFAULT_EXCLUDES
    project = project.resolve()

    def excluded(p: Path) -> bool:
        try:
            r = p.resolve().relative_to(project)
        except ValueError:
            return False
        return any(Path(*r.parts[:i]).match(x) for i in range(1, len(r.parts)) for x in excludes)
    groot = git_root(project)
    inv = Inventory(project, groot, claude_home, codex_home)
    seen_real: dict[Path, Doc] = {}

    def add(path: Path, kind: str, visible: set, tier: str, text: str | None = None, meta=None):
        real = path.resolve()
        if real in seen_real:                     # same physical file (junction/symlink/import)
            d = seen_real[real]
            d.visible |= visible
            if tier == "always":
                d.tier = "always"
            return d
        if text is None:
            text = read_text(path)
        if text is None:
            return None
        d = Doc(str(path), kind, set(visible), tier, text, meta or {})
        seen_real[real] = d
        inv.docs.append(d)
        return d

    # --- directory chain from git root down to project (both agents walk it)
    chain = [groot]
    if project != groot:
        rel = project.relative_to(groot)
        cur = groot
        for part in rel.parts:
            cur = cur / part
            chain.append(cur)

    # --- Claude: CLAUDE.md / CLAUDE.local.md / .claude/CLAUDE.md in chain + user level
    claude_files = []
    for d in chain:
        for name in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md"):
            p = d / name
            if p.is_file():
                claude_files.append(p)
    user_claude = claude_home / "CLAUDE.md"
    if user_claude.is_file():
        claude_files.insert(0, user_claude)
    has_project_claude_md = any(p != user_claude for p in claude_files)

    claude_imported: set[Path] = set()
    for p in claude_files:
        t = read_text(p) or ""
        add(p, "claude-md", {"claude"}, "always", text_without_imports(t))
        for imp in resolve_imports(p):
            claude_imported.add(imp)
    for imp in claude_imported:
        inv.notes.append(f"CLAUDE.md imports {imp}")

    rules_dirs = [claude_home / "rules"] + [d / ".claude" / "rules" for d in chain]
    for rd in rules_dirs:
        if rd.is_dir():
            for p in sorted(rd.rglob("*.md")):
                t = read_text(p) or ""
                meta, body = split_frontmatter(t)
                add(p, "claude-rule", {"claude"}, "on-demand" if "paths" in meta else "always", body, meta)

    # --- AGENTS.md in chain (Codex always; Claude if imported, or as fallback when no CLAUDE.md)
    for d in chain:
        for name in ("AGENTS.override.md", "AGENTS.md"):
            p = d / name
            if p.is_file():
                vis = {"codex"}
                if p.resolve() in claude_imported or not has_project_claude_md:
                    vis.add("claude")
                add(p, "agents-md", vis, "always")
                break
    # nested AGENTS.md below the project root: Codex reads them only when its cwd is inside;
    # Claude (v2.1.277+) reads one on demand if that directory has no CLAUDE.md of its own.
    for p in walk_named(project, {"AGENTS.md"}, max_depth, excludes):
        if p.parent.resolve() == project:
            continue
        vis = {"codex"}
        if not (p.parent / "CLAUDE.md").is_file():
            vis.add("claude")
        add(p, "agents-md", vis, "on-demand")
    for p in walk_named(project, {"CLAUDE.md"}, max_depth, excludes):
        if p.parent.resolve() != project and p.resolve() not in seen_real:
            add(p, "claude-md", {"claude"}, "on-demand", text_without_imports(read_text(p) or ""))

    # files imported into CLAUDE.md that are not AGENTS.md (e.g. @docs/x.md)
    for imp in claude_imported:
        add(imp, "linked", {"claude"}, "always")

    # --- Codex global instructions
    for name in ("AGENTS.override.md", "AGENTS.md"):
        p = codex_home / name
        if p.is_file() and (read_text(p) or "").strip():
            add(p, "agents-md", {"codex"}, "always")
            break
    else:
        if (codex_home / "AGENTS.md").is_file():
            inv.notes.append(f"Codex global {codex_home / 'AGENTS.md'} is empty")

    # --- Claude auto memory
    mem = claude_home / "projects" / claude_project_slug(project) / "memory"
    if not mem.is_dir() and project != groot:
        mem = claude_home / "projects" / claude_project_slug(groot) / "memory"
    if mem.is_dir():
        inv.memory_dir = mem
        for p in sorted(mem.glob("*.md")):
            t = read_text(p)
            if t is None:
                continue
            meta, body = split_frontmatter(t)
            if p.name == "MEMORY.md":
                add(p, "claude-memory-index", {"claude"}, "always", body)
            else:
                add(p, "claude-memory", {"claude"}, "on-demand", body, meta)
    else:
        inv.notes.append(f"No Claude auto-memory folder at {mem}")

    # --- Codex memories (sqlite stage1 + generated markdown folders)
    db = codex_home / "memories_1.sqlite"
    if db.is_file():
        try:
            con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
            rows = con.execute("select thread_id, raw_memory, rollout_summary from stage1_outputs").fetchall()
            con.close()
            inv.notes.append(f"Codex memories db {db}: {len(rows)} stage1 rows")
            for tid, raw, summ in rows:
                d = Doc(f"{db.name}#{tid}", "codex-memory", {"codex"}, "on-demand",
                        f"{raw or ''}\n\n{summ or ''}")
                inv.docs.append(d)
        except sqlite3.Error as e:
            inv.notes.append(f"Could not read {db}: {e}")
    for sub in ("memories", "memories_v2"):
        md = codex_home / sub
        if md.is_dir():
            files = sorted(md.rglob("*.md"))
            inv.notes.append(f"Codex memory folder {md}: {len(files)} markdown files")
            for p in files:
                add(p, "codex-memory", {"codex"}, "on-demand")

    # --- skills
    claude_skill_roots = [("claude", project / ".claude" / "skills"), ("claude", claude_home / "skills")]
    codex_skill_roots = [("codex", codex_home / "skills")]
    if codex_home.name != ".agentparity-no-home":          # --repo-only: no personal folders
        codex_skill_roots.append(("codex", Path.home() / ".agents" / "skills"))
    for d in chain:
        codex_skill_roots.append(("codex", d / ".agents" / "skills"))
    seen_skill_dirs: dict[Path, dict] = {}
    for side, root in claude_skill_roots + codex_skill_roots:
        for name, sd in skill_dirs(root).items():
            real = sd.resolve()
            if real in seen_skill_dirs:            # junction / symlink: same physical copy
                seen_skill_dirs[real]["aliases"].append(str(sd))
                seen_skill_dirs[real]["sides"].add(side)
                continue
            h, n = tree_hash(sd)
            rec = {"name": name, "sides": {side}, "path": str(sd), "hash": h, "files": n, "aliases": []}
            seen_skill_dirs[real] = rec
            inv.skills.append(rec)
    # skill content visibility: a skill copy is visible to the sides that load that folder,
    # plus the other side when an identical copy (same tree hash) exists there.
    by_name: dict[str, list] = {}
    for rec in inv.skills:
        by_name.setdefault(rec["name"], []).append(rec)
    for name, recs in by_name.items():
        for rec in recs:
            vis = set(rec["sides"])
            for other in recs:
                if other is not rec and other["hash"] == rec["hash"]:
                    vis |= other["sides"]
            for p in skill_text_files(Path(rec["path"])):
                add(p, "skill", vis, "on-demand", meta={"skill": name})

    # --- docs linked from instruction files and skills (2 hops), inherit visibility
    roots = [project, groot]
    frontier = [d for d in inv.docs if d.kind in ("agents-md", "claude-md", "claude-rule", "skill", "linked")]
    for _hop in range(2):
        nxt = []
        for d in frontier:
            p = Path(d.path)
            if not p.is_file():
                continue
            for lp in linked_paths(p, d.text, roots):
                if excluded(lp):
                    continue
                before = len(inv.docs)
                nd = add(lp, "linked", set(d.visible), "on-demand")
                if nd is not None and len(inv.docs) > before:
                    nxt.append(nd)
        frontier = nxt
    return inv

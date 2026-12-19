"""Find project knowledge that only one agent can see.

Method (two signals, no network, no model):

1. Anchors. A rule usually names something concrete: a file, a function, a
   constant, a CLI flag, an ID. Those tokens are language-independent, so a
   Polish rule and an English rule about `init.lua` still share `init.lua`.
   We extract anchors from each one-sided rule and look for them, verbatim,
   in everything the other agent can load.
2. Lexical similarity. TF-IDF cosine (word prefixes, so inflected Polish and
   English plurals still meet) between the rule and every paragraph the other
   agent can load. Used for rules without anchors and to show the closest
   paragraph as evidence.

Limits: a rule rephrased without any shared anchor in another language is
invisible to both signals (reported as "unclear", not as "covered"). Anchor
presence does not prove the other side states the same rule: it can mention
`init.lua` for an unrelated reason. Use --judge-out to hand the uncertain
cases, with candidate paragraphs, to an LLM of your choice.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .sources import Doc, Inventory

# ---------------------------------------------------------------- units

@dataclass
class Unit:
    side: str                 # side that sees it ("claude" or "codex")
    doc: Doc
    title: str
    text: str
    line: int = 0
    mtype: str = ""           # memory type, if any
    anchors: list = field(default_factory=list)


DECISION_HINT = re.compile(
    r"\b(always|never|must|do not|don't|only|decision|decided|rule|instead|"
    r"zawsze|nigdy|musisz|nie używaj|nie uruchamiaj|tylko|decyzj\w*|zasad\w*|zakaz\w*|"
    r"wymagan\w*|obowiązk\w*|przed|po każdym|przy każdym)\b", re.I)


def chunks(text: str) -> list[tuple[int, str]]:
    """Split markdown into bullets / paragraphs, keep the start line."""
    out, buf, start = [], [], 0
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        new_block = (not s) or re.match(r"^(#{1,6}\s|[-*+]\s|\d+[.)]\s|\|)", s)
        if new_block and buf:
            out.append((start, " ".join(buf)))
            buf = []
        if s and not re.match(r"^\|?\s*:?-{3,}", s):
            if not buf:
                start = i
            buf.append(s)
            if s.startswith("#"):
                out.append((start, " ".join(buf)))
                buf = []
    if buf:
        out.append((start, " ".join(buf)))
    return [(l, t) for l, t in out if len(t) >= 20]


def memory_rule_text(body: str) -> str:
    """Memory file body without the history part (**Why:** ...)."""
    return re.sub(r"\*\*Why:?\*\*.*?(?=\*\*How to apply|\Z)", "", body, flags=re.S | re.I)


def one_sided_units(inv: Inventory) -> list[Unit]:
    units = []
    for d in inv.docs:
        if len(d.visible) != 1:
            continue
        side = next(iter(d.visible))
        if d.kind in ("claude-memory", "codex-memory"):
            rule = memory_rule_text(d.text).strip()
            desc = d.meta.get("description", "")
            title = d.meta.get("name") or Path(d.path).stem
            text = (desc + "\n" + rule).strip()
            if len(text) >= 20:
                units.append(Unit(side, d, title, text, 0, d.meta.get("type", "")))
        elif d.kind in ("claude-md", "claude-rule", "agents-md"):
            for line, t in chunks(d.text):
                if t.startswith("#"):
                    continue
                units.append(Unit(side, d, t[:70], t, line))
    return units


# ---------------------------------------------------------------- anchors

ANCHOR_STOP = {
    "CLAUDE.md", "AGENTS.md", "SKILL.md", "README.md", "MEMORY.md", "CLAUDE.local.md",
    "python", "pwsh", "utf8", "UTF-8", "TODO", "NOTE", "JSON", "HTTP", "HTTPS", "API",
    "PNG", "MCP", "CLI", "PR", "CI", "README", "-X", "-I", "-File", "-NoProfile",
    "--help", "Why", "How", "ID", "IDs", "OK", "URL",
}
EXT = r"(?:py|ps1|psm1|lua|md|json|xml|toml|ya?ml|js|mjs|cjs|ts|tsx|sh|bat|cmd|exe|otbm|spr|dat|sql|cs|go|rs|java|kt|rb|php|ini|cfg|txt|csv|html|css)"
RX_PATH = re.compile(rf"(?<![\w@])(?:[\w.-]+[/\\])*[\w-]+(?:\.[\w-]+)*\.{EXT}\b")
RX_CAPS = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|\b[A-Z]{2,}[0-9]+[A-Z0-9]*\b")
RX_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
RX_CAMEL = re.compile(r"\b[a-z]+(?:[A-Z][a-z0-9]+)+\b|\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+\b")
RX_FLAG = re.compile(r"(?<![\w-])--[a-z][\w-]{2,}|(?<![\w-])-[A-Z][a-zA-Z]{3,}\b")
RX_NUM = re.compile(r"(?<![\w.:/-])\d{4,6}(?![\w.:/-])")
RX_HEX = re.compile(r"^[0-9a-f]{7,40}$")
RX_DATE = re.compile(r"\b(?:19|20)\d\d-\d\d(?:-\d\d)?\b")
RX_TOKEN = re.compile(r"-{0,2}[\w][\w.\-]*")
RX_WIKILINK =re.compile(r"\[\[[^\]]+\]\]")


def anchors_of(text: str) -> list[str]:
    t = RX_WIKILINK.sub(" ", text)
    t = RX_DATE.sub(" ", t)
    t = re.sub(r"https?://\S+", " ", t)
    found: list[str] = []

    def push(a: str):
        a = a.strip(".,;:()[]'\"")
        if len(a) < 3 or a in ANCHOR_STOP or RX_HEX.match(a):
            return
        if a not in found:
            found.append(a)

    for m in RX_PATH.finditer(t):
        p = m.group(0).replace("\\", "/")
        push(p.rsplit("/", 1)[-1])        # basename is what other docs usually mention
    for rx in (RX_CAPS, RX_SNAKE, RX_CAMEL, RX_FLAG):
        for m in rx.finditer(t):
            push(m.group(0))
    for m in RX_NUM.finditer(t):
        n = m.group(0)
        if not (1900 <= int(n) <= 2100):  # years
            push(n)
    # drop anchors that are a substring of a longer anchor from the same rule
    return [a for a in found if not any(a != b and a in b for b in found)]


# ---------------------------------------------------------------- similarity

STOP = set("""
the and for that with this from have are was were will your you not but all any can into when then
than them they their there what which who how why also only just more most such each other use used using
should would could must does done make made file files user users agent agents work task tasks
oraz jest się nie dla przy jako albo lub ale tylko też już jak gdy żeby aby przez przed nad pod bez
tego tej ten jego jej ich które który która jeśli czy być było będzie mają może można trzeba
""".split())


def terms(text: str) -> list[str]:
    words = re.findall(r"[^\W\d_]{3,}", text.lower())
    return [w[:6] for w in words if w not in STOP]


class Index:
    def __init__(self, docs: list[Doc]):
        self.items: list[tuple[Doc, int, str, Counter]] = []
        df: Counter = Counter()
        for d in docs:
            for line, t in chunks(d.text):
                tf = Counter(terms(t))
                if tf:
                    self.items.append((d, line, t, tf))
                    df.update(tf.keys())
        n = max(1, len(self.items))
        self.idf = {w: math.log((n + 1) / (c + 1)) + 1 for w, c in df.items()}
        self.vecs = [self._vec(tf) for *_x, tf in self.items]
        self.post: dict = {}
        for i, v in enumerate(self.vecs):
            for w, x in v.items():
                self.post.setdefault(w, []).append((i, x))
        # token -> docs, for verbatim anchor lookup (case-sensitive, split on whitespace,
        # slashes, quotes and brackets; trailing punctuation removed)
        self.ndocs = len(docs)
        self.tokens: dict = {}
        for d in docs:
            for tok in set(RX_TOKEN.findall(d.text)):
                tok = tok.rstrip(".-:")
                self.tokens.setdefault(tok, set()).add(d.path)

    def _vec(self, tf: Counter) -> dict:
        v = {w: (1 + math.log(c)) * self.idf.get(w, math.log(len(self.items) + 1) + 1) for w, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {w: x / norm for w, x in v.items()}

    def top(self, text: str, k: int = 3):
        q = self._vec(Counter(terms(text)))
        acc: dict = {}
        for w, qx in q.items():
            for i, x in self.post.get(w, ()):
                acc[i] = acc.get(i, 0.0) + qx * x
        scored = sorted(((s, i) for i, s in acc.items()), reverse=True)
        return [(s, self.items[i][0], self.items[i][1], self.items[i][2]) for s, i in scored[:k]]

    def find_anchor(self, a: str) -> list[str]:
        return sorted(self.tokens.get(a, ()))


# ---------------------------------------------------------------- verdicts

@dataclass
class Finding:
    unit: Unit
    verdict: str              # missing | partial | covered | unclear
    confidence: str           # high | medium | low
    found: dict               # anchor -> list of paths on the other side
    missing: list
    best: list                # top similar paragraphs on the other side
    stale: list = field(default_factory=list)   # path anchors that do not exist in the project


_CHILD_CACHE: dict = {}


def _children(project: Path) -> list:
    if project not in _CHILD_CACHE:
        try:
            _CHILD_CACHE[project] = [c for c in project.iterdir() if c.is_dir()]
        except OSError:
            _CHILD_CACHE[project] = []
    return _CHILD_CACHE[project]


def judge(unit: Unit, idx: Index, project: Path, check_stale: bool = True) -> Finding:
    unit.anchors = anchors_of(unit.text)
    found, missing = {}, []
    common = []
    for a in unit.anchors:
        hits = idx.find_anchor(a)
        if len(hits) > max(5, 0.25 * idx.ndocs):   # appears almost everywhere: says nothing
            common.append(a)
            continue
        (found.__setitem__(a, hits) if hits else missing.append(a))
    best = idx.top(unit.text, 3)
    sim = best[0][0] if best else 0.0
    stale = []
    if check_stale:
        for m in RX_PATH.finditer(unit.text):
            p = m.group(0).replace("\\", "/")
            if "/" in p and not p.startswith(("~", "/", ".")) and not re.match(r"^[A-Za-z]:", p):
                if p not in stale and not (project / p).exists() and not any(
                        (c / p).exists() for c in _children(project)):
                    stale.append(p)

    unit.anchors = [a for a in unit.anchors if a not in common]
    # flags (--x, -Name) are weak evidence: judge on the other anchors when there are any
    strong = [a for a in unit.anchors if not a.startswith("-")]
    basis = strong or unit.anchors
    n = len(basis)
    if n:
        ratio = sum(1 for a in basis if a in found) / n
        if ratio == 0:
            v, c = "missing", ("high" if n >= 2 else "medium")
        elif ratio < 0.5:
            v, c = "partial", "medium"
        else:
            v, c = "covered", ("high" if sim >= 0.25 else "medium")
    else:
        if sim >= 0.45:
            v, c = "covered", "low"
        elif sim < 0.2:
            v, c = "missing", "low"
        else:
            v, c = "unclear", "low"
    return Finding(unit, v, c, found, missing, best, stale)


def analyze(inv: Inventory, check_stale: bool = True):
    units = one_sided_units(inv)
    vis = {s: [d for d in inv.docs if s in d.visible] for s in ("claude", "codex")}
    idx = {s: Index(v) for s, v in vis.items()}
    findings = []
    for u in units:
        other = "codex" if u.side == "claude" else "claude"
        findings.append(judge(u, idx[other], inv.project, check_stale))
    return findings, vis

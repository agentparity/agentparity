# agentparity

**Which of your project rules does only one of your coding agents know?**

You use Claude Code and Codex on the same repo. Both read `AGENTS.md`. But Claude also
keeps an auto memory (`~/.claude/projects/<project>/memory/`), you add rules to `CLAUDE.md`,
and skills get copied by hand. Over weeks, decisions you made in one agent stop reaching the other.

`agentparity` reads, locally and read-only, what each agent loads for a project and lists the
rules only one side can see.

```
pipx run agentparity .          # or: python -m agentparity .
```

No dependencies, no network, no LLM calls. Python 3.10+.

## What it reads

| | Claude Code | Codex |
|---|---|---|
| Instructions | `CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md` (root to cwd), `@imports`, `.claude/rules/*.md`, `~/.claude/CLAUDE.md`; `AGENTS.md` when imported or as fallback | `AGENTS.md` / `AGENTS.override.md` (git root to cwd), nested `AGENTS.md`, `$CODEX_HOME/AGENTS.md` |
| Memory | auto memory `projects/<slug>/memory/*.md` | `$CODEX_HOME/memories_1.sqlite`, `memories/`, `memories_v2/` |
| Skills | `.claude/skills`, `~/.claude/skills` | `$CODEX_HOME/skills`, `~/.agents/skills`, `.agents/skills` |
| Linked docs | `.md` files linked from any of the above (2 hops) | same |

Skills are compared by a hash of the whole folder. Junctions and symlinks count as one copy.

## How it decides

1. **Anchors.** Most rules name something concrete: a file (`init.lua`), a constant
   (`APP_VERSION`), a script, a flag, an ID. Anchors are matched verbatim, so a Polish rule and
   an English rule about `init.lua` still meet. If none of a rule's anchors appear anywhere the
   other agent can load, the rule is **missing** there.
2. **Wording.** TF-IDF over word prefixes finds the closest paragraph on the other side. Rules
   with no anchors get **unclear** or a low-confidence verdict, with that paragraph as evidence.
3. **Optional LLM check.** `--judge-out judge.jsonl` writes every uncertain rule with its three
   closest candidate paragraphs and a short instruction. Feed it to the model you already use.

### Limits

- An anchor on the other side does not prove that the same rule is stated there.
- A rule rephrased in another language with no shared anchor cannot be matched without the LLM step.
- Contradictions (the two sides say opposite things) are only found by the LLM step.
- Claude Code reads nested `AGENTS.md` only from v2.1.277 and only in folders without a `CLAUDE.md`
  (docs, 2026-12-19). Codex reads nested files only when its working directory is inside them.

## Options

```
agentparity [project] [--claude-home DIR] [--codex-home DIR] [--exclude GLOB]...
           [--json] [-o FILE] [--show-covered] [--judge-out FILE] [--fail-on missing|partial]
```

`--fail-on missing` exits with code 1, so you can run it in CI or a pre-commit hook.
`--repo-only` skips `~/.claude` and `~/.codex` (CI has only the repo), and
`--changed-since <ref>` limits the report to rules and skills changed since that ref (pull requests).
Folders matching `*backup*`, `*archive*` or `*snapshot*` are skipped.

## Is the file actually loaded?

A file can exist and still never reach the agent: wrong folder, import depth, or a harness that skips
project instructions in some directories. While measuring, we found Claude Code silently not loading
`CLAUDE.md` in a temp-dir copy, with no error. `--check-loaded` takes one line from each instruction file
an agent should load, shows the agent only its first words, and asks it to complete the line with no tools:

```
agentparity . --check-loaded          # list the lines, run nothing
agentparity . --check-loaded --run    # ask Claude Code and Codex (one short call per line; uses your quota)
```

It exits 1 if an agent can't complete a line. Codex can't be stopped from reading files in its read-only
sandbox, so a Codex pass is weaker evidence than a Claude pass.

Measured effect of putting rules where both agents load them:
[docs/measurement-pilot-2026-12.md](docs/measurement-pilot-2026-12.md).

## Fixing what it finds

The report ends with **Where to move them**: findings grouped by a file both agents already load
(the one holding the closest text or the found anchors, otherwise `AGENTS.md`), so you can move one group
per edit. `--json` has the same as `suggested_target`.

Move the rule into a file both agents load: `AGENTS.md`, with `@AGENTS.md` at the top of
`CLAUDE.md`. Or copy the skill byte-identically to both skill folders.

## License

MIT

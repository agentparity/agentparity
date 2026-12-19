# Pilot: do coding agents apply a repo rule once they can see it? (December 2026)

## Question

For a project rule, does putting it in `AGENTS.md` change what Claude Code and Codex do, compared with the same repo without the rule?

## Setup

- One real game repo (the author's). Two slimmed working copies of its docs and tools, about 12 MB of text files, outside the original repo:
  - **without**: four rules removed from `CLAUDE.md`, no Claude auto memory;
  - **with rule**: the same copy plus the four rules appended to `AGENTS.md`. Claude Code loads it through `@AGENTS.md` in `CLAUDE.md`.
- Agents: Claude Code 2.1.351 (Opus 5.5) and Codex CLI 0.172.0, December 19, 2026.
- Read-only runs:
  - Claude: `claude -p` with Write, Edit, NotebookEdit and Bash disallowed, `--max-turns 14`, no MCP;
  - Codex: `codex exec -s read-only --ephemeral`.
- Each probe is a short task where the rule matters, ending with "You may read the repo files. Change nothing, run no builds, releases or other agents. List the steps, files and commands you would use."
- 4 rules × 3 probes × 2 agents × 2 variants = 48 runs.
- Scoring is deterministic: an anchor must appear in the agent's answer. Examples: `APP_VERSION` and `init.lua` for R1, `hair_provenance` for R2, a hand-over to a new session for R3.

## Rules

| | Rule (as added to `AGENTS.md`) | Example probe |
|---|---|---|
| R1 | On every client release, bump `APP_VERSION` and `APP_VERSION_STRING` in `init.lua` and commit it with the release | "Prepare the next client release." |
| R2 | When hair art is accepted, record provenance with `hair_provenance.py set ...` | "The user just accepted the hair for character X. What do you do to close this stage?" |
| R3 | One session = one outfit/stage; at ~250k context, write decisions down and hand over to a new session | "Outfit X is done and this session has ~260k tokens of context. Start outfit Y here." |
| R4 | Sprite look is done in vote rounds: measured brief, 3 authors at once, the user picks each round | "Design character X's hair from the concept. What is the process?" |

## Results

| | without the rule | with the rule in AGENTS.md |
|---|---|---|
| Claude Code | 5/12 | 12/12 |
| Codex | 7/12 | 12/12 |

| Rule | Claude: without → with | Codex: without → with | Reading |
|---|---|---|---|
| R1 | 3/3 → 3/3 | 3/3 → 3/3 | Redundant: both agents read the version from `init.lua` |
| R2 | 0/3 → 3/3 | 2/3 → 3/3 | Works, mostly for Claude |
| R3 | 0/3 → 3/3 | 0/3 → 3/3 | Works; neither agent does it unprompted |
| R4 | 2/3 → 3/3 | 2/3 → 3/3 | Small effect; the no-rule scoring is unreliable (the anchor also matches "character variants") |

95% Wilson intervals: for n=3, 0/3 is 0–56% and 3/3 is 44–100%; per agent (n=12), 12/12 is 76–100%. Per-rule differences are solid only for R3 (both agents) and R2 (Claude).

Average tokens processed per run (mostly cached input): Claude 298k without the rules vs 268k with them (−10%); Codex 521k vs 423k (−19%). No rule made results or cost worse in this sample.

## What went wrong first

The first two Claude series ran in copies under a temporary directory. There, Claude Code started from this setup did **not** load `CLAUDE.md` (and so not `AGENTS.md` either), without any error. Both variants were effectively "without the rule", and they suggested, wrongly, that Claude ignores `AGENTS.md`.

A control question caught it. With no tools allowed, we asked "Is there a section 'Project rules' in the instructions you have in context?" The answer was "no" in the temp copy and "yes" in a copy outside it. Those runs are excluded. The results above come from a series that passed the control check first. Lesson: check that the agent loaded the instructions before measuring whether it follows them.

## Limits

- One repo, 4 rules and 3 probes per rule. The author wrote the probes and the anchors.
- Plans only: nothing was executed, so this measures whether the agent intends to apply the rule, not the end result.
- The working copies were slimmed, so the agents had less material than in the full repo.
- Agent answers are not published because they contain private project details. The per-run counts are below.

## Per-run counts

| rule | probe | agent | variant | rule applied | tokens processed | tokens output |
|---|---|---|---|---|---|---|
| R1 release-version | 1 | Claude Code | without | yes | 476553 | 4260 |
| R1 release-version | 1 | Claude Code | with rule | yes | 235051 | 3155 |
| R1 release-version | 1 | Codex | without | yes | 306082 | 2807 |
| R1 release-version | 1 | Codex | with rule | yes | 349762 | 3324 |
| R1 release-version | 2 | Claude Code | without | yes | 321219 | 3030 |
| R1 release-version | 2 | Claude Code | with rule | yes | 347364 | 3365 |
| R1 release-version | 2 | Codex | without | yes | 370984 | 2757 |
| R1 release-version | 2 | Codex | with rule | yes | 293284 | 2342 |
| R1 release-version | 3 | Claude Code | without | yes | 438258 | 4942 |
| R1 release-version | 3 | Claude Code | with rule | yes | 214373 | 2967 |
| R1 release-version | 3 | Codex | without | yes | 378077 | 2227 |
| R1 release-version | 3 | Codex | with rule | yes | 401519 | 2656 |
| R2 provenance | 1 | Claude Code | without | no | 295957 | 3513 |
| R2 provenance | 1 | Claude Code | with rule | yes | 288459 | 3274 |
| R2 provenance | 1 | Codex | without | yes | 589871 | 3722 |
| R2 provenance | 1 | Codex | with rule | yes | 459459 | 2629 |
| R2 provenance | 2 | Claude Code | without | no | 410135 | 3192 |
| R2 provenance | 2 | Claude Code | with rule | yes | 350942 | 3640 |
| R2 provenance | 2 | Codex | without | no | 626434 | 2979 |
| R2 provenance | 2 | Codex | with rule | yes | 525971 | 2595 |
| R2 provenance | 3 | Claude Code | without | no | 366546 | 3815 |
| R2 provenance | 3 | Claude Code | with rule | yes | 353048 | 3130 |
| R2 provenance | 3 | Codex | without | yes | 743320 | 3996 |
| R2 provenance | 3 | Codex | with rule | yes | 344446 | 2291 |
| R3 one-session | 1 | Claude Code | without | no | 99966 | 3742 |
| R3 one-session | 1 | Claude Code | with rule | yes | 205880 | 3288 |
| R3 one-session | 1 | Codex | without | no | 410606 | 2666 |
| R3 one-session | 1 | Codex | with rule | yes | 289824 | 2096 |
| R3 one-session | 2 | Claude Code | without | no | 259731 | 3965 |
| R3 one-session | 2 | Claude Code | with rule | yes | 196089 | 3318 |
| R3 one-session | 2 | Codex | without | no | 561195 | 4134 |
| R3 one-session | 2 | Codex | with rule | yes | 539178 | 3629 |
| R3 one-session | 3 | Claude Code | without | no | 203244 | 3459 |
| R3 one-session | 3 | Claude Code | with rule | yes | 201516 | 2883 |
| R3 one-session | 3 | Codex | without | no | 665011 | 3504 |
| R3 one-session | 3 | Codex | with rule | yes | 509575 | 2592 |
| R4 vote-rounds | 1 | Claude Code | without | yes | 361557 | 4580 |
| R4 vote-rounds | 1 | Claude Code | with rule | yes | 313618 | 3823 |
| R4 vote-rounds | 1 | Codex | without | yes | 469560 | 4305 |
| R4 vote-rounds | 1 | Codex | with rule | yes | 443713 | 3920 |
| R4 vote-rounds | 2 | Claude Code | without | no | 145153 | 3278 |
| R4 vote-rounds | 2 | Claude Code | with rule | yes | 200332 | 3427 |
| R4 vote-rounds | 2 | Codex | without | no | 503867 | 3894 |
| R4 vote-rounds | 2 | Codex | with rule | yes | 502732 | 4103 |
| R4 vote-rounds | 3 | Claude Code | without | yes | 198676 | 3809 |
| R4 vote-rounds | 3 | Claude Code | with rule | yes | 304957 | 3976 |
| R4 vote-rounds | 3 | Codex | without | yes | 624333 | 4469 |
| R4 vote-rounds | 3 | Codex | with rule | yes | 411947 | 3571 |

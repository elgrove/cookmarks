---
name: implement-ticket
description: Autonomously implement a Cookmarks GitHub issue end-to-end — set its Project Status to In progress, build in a Cookmarks sub-worktree, verify, open a PR and get CI green, record the result on the issue and set Status to In review. Use when the user asks to implement or carry out ticket work, such as "implement 62", "implement ticket 62" or "do the search ticket", including several issues at once. A ticket mention, question or discussion without an ask to implement is not a use of this skill.
---

# implement-ticket

Take a GitHub issue from Todo to an open PR, unattended. The user may be gone the whole
run: **never block on a question** — the ticket is the communication channel. The end state
is a green PR awaiting the user's review, with the ticket telling the full story.

If an orchestrator gave you this ticket, its rules win where they differ from this skill.

## Phase 0 — The ticket

- Follow the Tickets section of `AGENTS.md`. Read the issue **with comments**:
  `gh issue view <n> --comments`. Comments often carry decisions and constraints newer
  than the description — read them all.
- A plan in the description (from `plan-ticket`) is the steer — follow it. No plan is not
  a blocker: use judgment, guided by `AGENTS.md` and related issues.
- Multiple tickets: implement **sequentially**, one branch + one PR each, ordered by
  dependency (links in the description, sub-issues, or logical order). Never interleave.
- Add the issue to the Cookmarks Project if needed and set its Status to **In progress**
  before touching code.

## Phase 1 — Environment

- Create a sub-worktree using the repository's agent rules. Fetch `origin` first, identify
  the default branch, and use the required worktree location:

  ```bash
  cd ~/dev/cookmarks
  git fetch origin
  mkdir -p ~/home/.worktrees/cookmarks
  git worktree add -b <branch> ~/home/.worktrees/cookmarks/<branch> origin/<default>
  ```

- Work only inside the sub-worktree. Keep the repository's default checkout unchanged.
  Use the branch style shown by `git log` (for example, `feat/<slug>` or `fix/<slug>`),
  not GitHub's suggested name.
- `make install` in the worktree if deps changed; `make migrate` for a new migration.
- If the work needs a running app, use `make dev-auto` (slots 2–7) — **never** the trunk
  slot 9 or prod slot 8, and never point the worktree at the trunk's services or ports.
- Read `AGENTS.md` and, when present, `CLAUDE.md`. For UI work, read `DESIGN.md` when
  present; these files are the canonical project specifications.

## Phase 2 — Implement

- Small verified commits. Green signals: `make check` (ruff + ty + svelte-check),
  `make test`, and `make verify` (the fixture matrix) after any UI or harness change.
- New or changed UI unit → its `*.verify.ts` with fixtures, ≥1 probe, and invariants over
  the `data-verify-*` contract. Changed wire shape → update `contract/*.example.json` so
  both Pydantic and Zod sides stay pinned.
- Fixture the way the repo fixtures (capture a real input, assert the output).
- **Deviations — judgment with a written trail.** When reality contradicts the plan:
  - If the plan's *intent* survives via a different mechanism (an endpoint moved, a
    helper already exists, a column is named differently) → adapt, and record the
    deviation + rationale as a **issue comment before carrying on**, so the trail exists
    even if the run dies later.
  - If the intent itself is broken (the data source is gone, the approach can't work) →
    **stop**: push the branch as-is, comment the situation and the options on the issue,
    leave it In Progress, end the run. A wrong guess costs a bad merge; a stopped run
    costs a re-plan. Stop is cheaper.
- Never widen scope beyond the issue. Adjacent problems discovered en route become
  issue comments (or, if clearly separate work, a suggestion in the close-out comment to
  raise them as new issues) — not extra commits.

## Phase 3 — Ship

- Run the checks that the change affects. Read your own diff and fix what you find.
- Commit only the files you changed, by name. Push, then open the PR with
  `gh pr create`: what changed and why, and how it was checked.
- Watch CI with `gh pr checks --watch` and fix the cause of each failure. After three
  failed attempts, stop and say so on the ticket.
- PR body links the issue: `Closes #<n>` when merging completes its scope, `Refs #<n>`
  when work remains after merge.
- If the diff touches frontend files, save desktop and mobile screenshots locally and
  give their paths in the close-out comment. Never upload them.

## Phase 4 — Close the loop on the issue

- Write the close-out issue comment: the PR link, what was built, how it was verified (name the signals
  run), any deviations from the plan, and **operational steps documented — never run**:
  migrations against the prod volume, data loads, a deploy. Give the exact commands.
- Set Project Status to **In review**. Keep the issue open during review.
- **Never**: merge the PR, merge into the trunk, remove the worktree, deploy (the
  `deploy-prod` skill is the user's to invoke), or set Status to Done / close the issue. Prod builds from
  whatever is checked out in `~/dev/cookmarks`, so a stray trunk change ships on the next
  deploy. Done happens when the user merges (always via squash merge).


## Failure honesty

If the run ends anywhere short of a green PR, the issue must say so — state reached,
what's pushed, what's broken, what the options are. A silent dead branch is the one
unacceptable outcome.

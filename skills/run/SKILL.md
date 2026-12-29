---
name: run
description: Set up, build, test or run a repository that uses the shared workflow, through the commands it names in .claude/workflow/config.json. Use when the user runs /rz:run, or asks to run, start, launch, build or test such a repository, and whenever a workflow step says to.
argument-hint: "[setup | build | test | run | <name>] [arguments]"
---

# Run a repository's commands

Arguments: `$ARGUMENTS` (none: `run`). Use `rz-workflow` with the Bash tool, from the worktree you're working in. It's
the same on Windows and Linux.

| Command | What it does |
|---|---|
| `rz-workflow setup`, `build`, `test`, `run` | The repository's own command of that name |
| `rz-workflow do <name>` | Any other command it names. Without a name, lists them all |
| `rz-workflow stop [name]` | Closes an app that stayed open (`run` unless you name another) |

- **Arguments** after the command go to it unchanged: `rz-workflow test --runs 3`.
- **From outside the repository,** put `--repo <repo>` right after the command: `rz-workflow run --repo ABC`. That uses
  its main checkout.
- **Afterwards:** if `rz-workflow do` names a skill for the command, read `.claude/skills/<skill>/SKILL.md` in the
  repository and follow it to drive the app.
- **One at a time:** some commands take turns between worktrees. If yours is refused as busy, wait. Never close a session
  that another worktree started, even when the app's own tool suggests it. Close your own when you're done.
- **"No command for this platform"** is a gap in the repository's `config.json`. Tell the user; don't make up a command.

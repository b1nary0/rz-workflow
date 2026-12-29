---
name: setup
description: Set up this machine and person for a repository that uses the shared workflow, or check what's missing. Use when the user runs /rze:setup, asks how to get up and running, or when a workflow command reports missing setup.
argument-hint: "[repo: team key or folder]"
allowed-tools: Bash(rze-workflow doctor:*)
---

# Set up

Repository: `$ARGUMENTS` (none: the one you're in). Run `rze-workflow` with the Bash tool.

1. **Check:** `rze-workflow doctor` (with `--repo <repo>` from outside it). It changes nothing. `TODO` lines are what's
   missing; `note` lines are for information.
2. **Linear:** check that a Linear tool works, by reading the team in `config.json`. If there are no Linear tools, or they
   need a sign-in, tell the user to connect Linear with `/mcp`. If the team can't be read, they need access to the
   workspace: say so.
3. **Settle each TODO with the user.** Ask, then set it with the command the line gives:
   - `root`: propose the folder above the repository.
   - Linear API key: the user makes it and saves it in the file themselves. Never ask for it in the chat, and never print
     it.
   - `approve-archive`: explain that `yes` lets Claude archive closed issues for the whole team without asking each time.
   - `claude --coordinate` (a `note`, since it's optional): offer it. It adds a function to their shell profile, so show which file (`doctor` or the refusal names
     it) and ask before `rze-workflow shell install`.
4. **The repository's own steps:** read `.claude/workflow/SETUP.md` from "This repository" on, and go through it with the
   user. Skip what's already done. Ask before installing anything.
5. **Their own rules for lanes,** if they want any (short replies, say): one bullet per rule in
   `~/.config/rze-workflow/rules.md`. Every lane they start carries them. Offer it; it's optional.
6. **Check again,** and report in a few lines what's ready and what's still missing.

## A repository that doesn't use the workflow yet

`rze-workflow init`, run inside it, adds starter files to `.claude/workflow/` and never overwrites one. Then fill them in
with the user: `config.json` first, then `linear.md`, `verify.md`, `audit.md`, `repo.md`, `lane.md` and `SETUP.md`. Add the "Workflow"
lines from `SETUP.md`'s last section to its `CLAUDE.md`. Commit nothing until the user says so.

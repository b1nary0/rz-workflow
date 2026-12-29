---
name: coordinate
description: Open the two coordinator tabs, "Lane Coordinator" and "Task Coordinator", as Claude sessions in the folder above the repositories, pointed at one repository by its team key or folder. Use when the user runs /rze:coordinate, or asks to set up or restart the coordinators.
argument-hint: "<repo: team key or folder>"
allowed-tools: Bash(rze-workflow coordinate list)
---

# Coordinate

Repository: `$ARGUMENTS`

- **Lane Coordinator** runs the lanes: it plans, starts and cleans them up, does small issues, and answers "what's next".
- **Task Coordinator** is the only session that creates Linear issues, and it re-checks priorities as work moves on.

Run `rze-workflow` with the Bash tool:

1. **The repository.** With no argument, run `rze-workflow coordinate list` and ask which one, as a prompt with options.
2. **Check `ListAgents`** for either name. The command skips coordinators running on this machine, but can't see another
   machine's. If one is listed there, tell the user before opening a second: a message to that name would be ambiguous.
3. **Open them:** `rze-workflow coordinate <repo>`, or add `lane` or `task` for just one. Allow 2 minutes. For each it
   prints `started`, `already running`, or `failed` with the command to run by hand. In a terminal it can't open tabs in,
   it prints the commands: give them to the user.
4. **Report** in a few lines which opened, and for which repository. To move a running coordinator to another repository,
   the user runs `/rze:project-context <repo>` in its tab.

From the user's own shell, `claude --coordinate <repo>` opens the Task Coordinator and becomes the Lane Coordinator in
that terminal. If they don't have that command, `rze-workflow shell install` adds it (ask first: it edits their profile).

Windows Terminal gives the last opened tab the focus; Konsole keeps it where it was.

## The roles

The briefs are `lane-coordinator.md` and `task-coordinator.md`, beside this file, and go in the system prompt. A running
session keeps the brief it started with. Keep them short and free of repository details: a rule every session follows
belongs in the repository's files.

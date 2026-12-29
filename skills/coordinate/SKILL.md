---
name: coordinate
description: Make this session the "Lane Coordinator" and open the "Task Coordinator" in a new tab, both in the folder above the repositories and pointed at one repository by its team key or folder. Use when the user runs /rz:coordinate, or asks to set up or restart the coordinators.
argument-hint: "<repo: team key or folder>"
allowed-tools: Bash(rz-workflow coordinate list)
---

# Coordinate

Repository: `$ARGUMENTS`

- **Lane Coordinator**, this session: runs the lanes. It plans, starts and cleans them up, does small issues, and answers
  "what's next".
- **Task Coordinator**, in a new tab: the only session that creates Linear issues. It re-checks priorities as work moves
  on.

When the user types the command, a hook of the plugin names this session and adds a line on how that went.

1. **Did this session become the Lane Coordinator?** Look for that line:
   - "This session is now named Lane Coordinator": yes. The brief below the line is your role from here on.
   - "did not become" or "keeps its own name": no. Tell the user the reason. If the session started in the wrong folder or
     the repository is unknown, stop here. Otherwise go on with what they asked for, but don't take the role.
   - No such line: the user asked in words, and only a typed command can name a session. Ask them to type
     `/rz:coordinate <repo>`, and stop here.
2. **The repository.** With no argument, run `rz-workflow coordinate list` and ask which one, as a prompt with options.
3. **Check `ListAgents`** for "Task Coordinator". The next command skips one running on this machine, but can't see
   another machine's. If one is listed there, tell the user before opening a second: a message to that name would be
   ambiguous.
4. **Open the Task Coordinator:** `rz-workflow coordinate <repo>`, unless the user asked for `lane` alone. Allow 2
   minutes. It prints `started`, `already running`, or `failed` with the command to run by hand. In a terminal it can't
   open tabs in, it prints the command: give it to the user.
5. **Set this session's project context,** if it became the Lane Coordinator: run the `project-context` skill with the
   repository.
6. **Report** in a few lines: this session's role, whether the Task Coordinator opened, and the repository's state. To
   move a running coordinator to another repository, the user runs `/rz:project-context <repo>` in its tab.

From the user's own shell, in any terminal, `claude "/rz:coordinate <repo>"` in the folder above the repositories starts a
session that does this. `rz-workflow coordinate <repo> lane` opens a Lane Coordinator in a tab of its own instead.

Windows Terminal gives the last opened tab the focus; Konsole keeps it where it was.

## The roles

The briefs are `lane-coordinator.md` and `task-coordinator.md`, beside this file. The Task Coordinator has its brief in
the system prompt, and keeps the one it started with. The Lane Coordinator gets its brief from the hook, again after each
compaction, `/clear` or resume. A hook's text is cut at 10,000 characters. Keep the briefs short and free of repository
details: a rule every session follows belongs in the repository's files.

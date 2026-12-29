---
name: project-context
description: Point this session at one of the repositories in this folder, by its Linear team key or folder name, so it follows that repository's rules and skills. Use when the user runs /rze:project-context, or starts work on one repository from a session in the folder above the repositories.
argument-hint: "<repo: team key or folder>"
allowed-tools: Bash(rze-workflow coordinate list)
---

# Project context

Repository: `$ARGUMENTS`

1. Run `rze-workflow coordinate list` with the Bash tool: it lists each repository as `<team> (<name>): <folder>`. Match
   the argument to the team or name, ignoring case. With no argument or no match, show the list and ask.
2. Read `<folder>/CLAUDE.md` and `<folder>/.claude/workflow/config.json`, and `repo.md` beside it if there is one. Follow
   them for the rest of the session.
3. Note the names and descriptions in `<folder>/.claude/skills/*/SKILL.md`. When one applies, read that file and follow
   it, with paths relative to `<folder>`. It comes before a shared skill of the same name.
4. Run `git -C <folder> status -sb`.

Reply in two or three lines: the repository, its branch and state, and anything uncommitted. Then wait for the task.
Running this again with another repository replaces the context.

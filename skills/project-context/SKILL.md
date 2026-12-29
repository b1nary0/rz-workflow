---
name: project-context
description: Point this session at one of the repositories in this folder, by its Linear team key or folder name, so it follows that repository's rules and skills. Use when the user runs /rz:project-context, starts work on one repository from a session in the folder above the repositories, or asks to switch to another repository or to none.
argument-hint: "<repo: team key or folder> | none"
allowed-tools: Bash(rz-workflow coordinate list), Bash(rz-workflow context *)
---

# Project context

Repository: `$ARGUMENTS`

1. Run `rz-workflow context set <repo>` with the Bash tool. It prints the repository as `<team> (<name>): <folder>`, and
   keeps it for the status line. With no argument, or if it finds no match, show what `rz-workflow coordinate list`
   prints and ask.
2. Read `<folder>/CLAUDE.md` and `<folder>/.claude/workflow/config.json`, and `repo.md` beside it if there is one. Follow
   them for the rest of the session.
3. If `<folder>/.claude/skills` exists (not every repository has one: check first, so a miss isn't shown as an error),
   note the names and descriptions in its `*/SKILL.md`. When one applies, read that file and follow
   it, with paths relative to `<folder>`. It comes before a shared skill of the same name.
4. Run `git -C <folder> status -sb`.

Reply in two or three lines: the repository, its branch and state, and anything uncommitted. Then wait for the task.

**With `none`** (or `clear`): run `rz-workflow context clear` instead, and say so in one line. From then on, ask which
repository a request is about when it isn't clear.

## While a repository is set

- **Paths:** use absolute paths into its main checkout or a lane's worktree. A `cd` outside the session's folders doesn't
  last until the next command.
- **Its settings don't apply.** Claude Code reads `.claude/settings*.json` (permissions, hooks) only from the folder the
  session started in. If the repository has one that matters to the task, tell the user; don't copy it.

## Switching to another repository

Run this skill again: the new repository replaces the old one, and none of the old one's rules carry over.

- Lanes started for the old repository keep running, and so do the watches on them: they use absolute paths. Keep looking
  after them.
- Before acting for one of those lanes (starting a waiting one, cleaning one up), switch back to its repository.

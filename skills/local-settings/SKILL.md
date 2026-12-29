---
name: local-settings
description: Show or set the values that belong to this machine or this person rather than to a repository - a test repository's path, which terminal to use, whether closed issues may be archived without asking. Use when the user asks to see or change one, or when a command reports that a setting isn't set.
argument-hint: "[show | set <key> <value>]"
---

# Local settings

Arguments: `$ARGUMENTS` (none: `show`). Run `rze-workflow` with the Bash tool. There are two sets, and neither is
committed:

- **This machine, for one repository:** `rze-workflow local show`, `local get <key>`, `local set <key> <value>`. Its keys
  are the repository's own, from `localSettings` in its `.claude/workflow/config.json`. They're stored beside the main
  checkout, in `<folder>.local.json`, so every worktree finds the same ones. Outside the repository, add `--repo <team>`.
- **This person, for every repository:** `rze-workflow me show`, `me set <key> <value>`.

Values are checked before they're stored. If one is refused, show why and ask.

**When a value is missing,** the command exits with code 2 and says how to set it. Stop and ask the user for it. Never
guess a path or fall back to one, and never set `approve-archive` to `yes` unless the user says so.

# Setting up {{REPO}}

For a person, or for Claude (`/rz:setup` follows this file).

## The shared workflow

1. Install [Claude Code](https://code.claude.com/docs), Git and Python 3.10 or later.
2. In a terminal: `claude plugin install rz --marketplace b1nary0/rz-workflow`
3. In this repository, start `claude` and run `/rz:setup`. It checks what's missing and asks for your own settings.

## This repository

TODO: what to install by hand, for each platform. Then `rz-workflow setup`, once `commands` in `config.json` names it.

## Checking it works

`rz-workflow test`. TODO: what it prints when all is well.

## In CLAUDE.md

Keep these lines in this repository's `CLAUDE.md`:

> **Workflow:** this repository uses the shared `rz` plugin. If its skills (`/rz:setup`, `/rz:linear`) aren't
> available, tell the user, and offer the steps in `.claude/workflow/SETUP.md`.

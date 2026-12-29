# Setting up {{REPO}}

For a person, or for Claude (`/rze:setup` follows this file).

## The shared workflow

1. Install [Claude Code](https://code.claude.com/docs), Git and Python 3.10 or later.
2. In a terminal: `claude plugin install rze --marketplace b1nary0/rze-workflow`
3. In this repository, start `claude` and run `/rze:setup`. It checks what's missing and asks for your own settings.

## This repository

TODO: the steps to go from a fresh clone to a passing build and test run, for each platform.

## Checking it works

TODO: one command, and what it prints when all is well.

## In CLAUDE.md

Keep these lines in this repository's `CLAUDE.md`:

> **Workflow:** this repository uses the shared `rze` plugin. If its skills (`/rze:setup`, `/rze:linear`) aren't
> available, tell the user, and offer the steps in `.claude/workflow/SETUP.md`.

# rze-workflow

The workflow RZE and RZGit share, as a Claude Code plugin named `rze`. Each repository keeps only its own rules and
settings.

## Install

You need Claude Code, Git and Python 3.9 or later.

```
claude plugin install rze --marketplace b1nary0/rze-workflow
```

Then start `claude` in a repository that uses it and run `/rze:setup`. It checks what's missing, asks for your settings,
and goes through that repository's own steps.

To update: `claude plugin marketplace update rze-workflow`, then `claude plugin update rze@rze-workflow`.

## What's in it

| Skill | For |
|---|---|
| `/rze:setup` | Getting a machine ready, or a new repository started |
| `/rze:coordinate` | Opening the Lane Coordinator and Task Coordinator |
| `/rze:project-context` | Pointing a session at one repository |
| `/rze:local-settings` | Values that belong to a machine or a person |
| `/rze:linear`, `/rze:work-graph` | Tracking and planning work in Linear |
| `/rze:verify`, `/rze:audit` | Checking a change |

`lanes` isn't here yet. Until it is, each repository keeps its own copy.

The skills call `rze-workflow`, which is on Claude's Bash path while the plugin is enabled. `rze-workflow --help` lists
its commands.

## Where things live

| Belongs to | Where | What |
|---|---|---|
| Everyone | this repository | skills, scripts, starter files |
| One repository | its `.claude/workflow/` | `config.json`, `repo.md`, `linear.md`, `verify.md`, `audit.md`, `SETUP.md` |
| One machine and repository | `<folder>.local.json`, beside the main checkout | the repository's `localSettings`, such as a test repository |
| One person | `~/.config/rze-workflow/settings.json` | the root folder, terminal, Linear key file, archive approval |

`config.json`:

| Key | Meaning |
|---|---|
| `workflowVersion` | The oldest version of this plugin the repository works with |
| `linear.workspace`, `linear.team` | The Linear workspace's URL key, and the team's key |
| `linear.archiveSweep` | Whether closed issues are archived (each person still approves it for themselves) |
| `localSettings` | Values each machine sets: `{"test-repo": {"type": "repository", "about": "..."}}`. Types: `text`, `folder`, `repository` (a Git repository other than this one) |

**No file in a repository names a path on someone's machine.** If a value differs between machines, make it a
`localSettings` key.

## Terminals

Tabs open in Windows Terminal, or in Konsole with its "Enable the security sensitive parts of the DBus API" setting on.
Anywhere else, the commands are printed for you to run. To add one, write a class in `scripts/rzeworkflow/terminals.py`.

`claude --coordinate <repo>` works in bash, zsh and PowerShell 7, after `rze-workflow shell install`.

## Working on the plugin

```
python -m unittest discover -s tests -t .
claude plugin validate . --strict
claude --plugin-dir .
```

Set `RZE_WORKFLOW_DEV` to this checkout to make the coordinators use it rather than the installed plugin. Raise `version`
in `.claude-plugin/plugin.json` with each change people should get: an update is only offered when it moves.

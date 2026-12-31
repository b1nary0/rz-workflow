# rz-workflow

A shared workflow for repositories worked on with Claude Code, as a plugin named `rz`. Each repository keeps only its own
rules and settings.

## Install

You need Claude Code, Git and Python 3.10 or later.

```
claude plugin install rz --marketplace b1nary0/rz-workflow
```

Then start `claude` in a repository that uses it and run `/rz:setup`. It checks what's missing, asks for your settings,
and goes through that repository's own steps.

To update: `claude plugin marketplace update rz-workflow`, then `claude plugin update rz@rz-workflow`. If you use RZ's
status line, run `/rz:setup` afterwards: it refreshes the copy your settings use.

## What's in it

| Skill | For |
|---|---|
| `/rz:setup` | Getting a machine ready, or a new repository started |
| `/rz:coordinate` | Becoming the Lane Coordinator, and opening the Task Coordinator |
| `/rz:project-context` | Pointing a session at one repository |
| `/rz:local-settings` | Values that belong to a machine or a person |
| `/rz:linear`, `/rz:work-graph` | Tracking and planning work in Linear |
| `/rz:work-issue` | The steps every issue goes through |
| `/rz:lanes` | Working several issues at once, each in its own worktree, tab and session |
| `/rz:run` | Setting up, building, testing and running a repository by the commands it names |
| `/rz:verify`, `/rz:audit` | Checking a change |
| `/rz:commit` | Committing, landing and pushing, each only on the user's word |

The skills call `rz-workflow`, which is on Claude's Bash path while the plugin is enabled. `rz-workflow --help` lists
its commands. It starts from Bash (`bin/rz-workflow`), and from PowerShell or cmd (`bin/rz-workflow.cmd`).

## Where things live

| Belongs to | Where | What |
|---|---|---|
| Everyone | this repository | skills, scripts, starter files |
| One repository | its `.claude/workflow/` | `config.json`, `repo.md`, `linear.md`, `lane.md`, `verify.md`, `commit.md`, `audit.md`, `SETUP.md` |
| One machine and repository | `<folder>.local.json`, beside the main checkout | the repository's `localSettings`, such as a test repository |
| One person | `~/.config/rz-workflow/settings.json` | the root folder, terminal, Linear key file, archive approval |
| One person | `~/.config/rz-workflow/rules.md` | rules every lane they start carries, one bullet each (optional) |
| One session | `~/.claude/project-context/<session id>` | the repository `/rz:project-context` chose, as JSON, for a status line to show |

`config.json`:

| Key | Meaning |
|---|---|
| `workflowVersion` | The oldest version of this plugin the repository works with |
| `linear.workspace`, `linear.team` | The Linear workspace's URL key, and the team's key |
| `linear.archiveSweep` | Whether closed issues are archived (each person still approves it for themselves) |
| `lanes.default` | Whether issues are worked in lanes unless the user says otherwise |
| `lanes.testRuns` | A regular expression that matches the command line of a test run, for the progress bar on a lane's tab |
| `commands` | How to set up, build, test and run the repository (below) |
| `localSettings` | Values each machine sets: `{"test-repo": {"type": "repository", "about": "..."}}`. Types: `text`, `folder`, `repository` (a Git repository other than this one) |

**No file in a repository names a path on someone's machine.** If a value differs between machines, make it a
`localSettings` key.

## Named commands

A repository names its own commands, so that everyone runs them the same way, on Windows and on Linux:

```json
"commands": {
  "setup": ["tools/dev.py", "setup"],
  "build": {"none": "Python: nothing to compile."},
  "test": ["tools/run_tests.py"],
  "run": {
    "command": ["tools/app.py", "open"],
    "exclusive": true,
    "running": ["tools/app.py", "running"],
    "stop": ["tools/app.py", "close"],
    "skill": "drive-the-app"
  }
}
```

`rz-workflow setup`, `build`, `test` and `run` start them from the top of the worktree you're in, and pass on any
arguments. `rz-workflow do <name>` starts any other name, and `rz-workflow do` lists them.

- **One list serves both platforms.** It's a list of arguments, never a shell line, and a `.py` file runs with the Python
  that runs `rz-workflow`. Put what differs inside that script. Only if that's impossible, make `command` an object with
  a list for `windows` and one for `linux`.
- **`none`** says why there's nothing to do, and succeeds.
- **`exclusive`** makes worktrees take turns on one machine. A second one is refused, and told which worktree has it. To
  make it wait instead, or to share one turn between commands, see below.
- **`running`** is for a command that returns while its app stays open. It exits 0 and prints one line that names the
  session, always the same for that session (its process ID, say), or prints nothing to stderr and exits 1 when the app
  is closed. If the line names the session's worktree by its whole path, that worktree can still close an app whose command
  was stopped while it opened. If it can tell that no command opened the app, the line ends with `opened by hand`.
- **`stop`** closes the app and puts back what it left. `rz-workflow stop` runs it for the owner's own session only, also
  when that has closed already. `RZ_WORKFLOW_APP` says which: `open` or `closed`. When it's `closed`, somebody else's app may
  be open by now, so leave that alone, only put things back, and succeed.
- **`skill`** names the repository's own skill for driving the app once it's open.
- **`limits`** ends a test run that hangs or uses too much memory (below).

**Error messages:** only say "close it" about an app that the reader opened. Otherwise say who has it, and to wait.

**Who owns an open app:** the worktree that opened it. If several sessions use one worktree, give each its own ID right after
the command: `rz-workflow run --owner ABC-12`, then `rz-workflow stop --owner ABC-12`, from any worktree.

`rz-workflow doctor` checks that each command can start, and notes one that covers a single platform.

### Waiting in line

```json
"run": {"command": ["tools/app.py", "open"], "exclusive": {"turn": "app", "wait": true}, "running": ["tools/app.py", "running"]},
"measure": {"command": ["tools/measure.py"], "exclusive": {"turn": "app", "wait": true}, "running": ["tools/app.py", "running"]}
```

- **`wait`** makes a command wait until its turn comes, in the order they asked, and then start by itself. It says its place
  in the line and who has the app. Whoever stops waiting, crashes or loses its Claude session leaves the line.
- **`turn`** is shared by the commands that name it: only one of them runs at a time. Without it, a command has a turn of its
  own. Commands that share one need the same `running`, or one couldn't see the app that another opened.
- **An app opened by hand** holds the line up too, if `running` reports it. Nobody's app is closed for the one waiting. If it
  depends on what's about to start, `running` finds that argument list in `RZ_WORKFLOW_STARTS`, as JSON.
- **What the command starts** sees its turn's name in `RZ_WORKFLOW_TURN`. A tool that opens the app can refuse without it, so
  that nothing gets past the line.

### Limits for a test run

```json
"test": {"command": ["tools/run_tests.py"], "limits": {"stallMinutes": 5, "memoryGB": 6}}
```

- **`stallMinutes`** stops the run when no test has finished for that long. There's no limit on the total time, so a slow
  or busy machine never stops a healthy run. The runner has to report its progress through `test_progress.py` (below):
  one that doesn't looks as if it hangs.
- **`memoryGB`** is what the run and everything it starts may use together. Linux uses a systemd scope (systemd 253 or
  later), Windows a job object. Where there's no cap, the run says so and goes on.

Both are optional. The whole process tree ends, and the last line names the test. The exit code is the same on both
platforms: 124 stalled, 137 out of memory, 3 crashed. A runner that's started directly has no limits.

### A test runner's progress

`test`, and any command with `limits`, can import `test_progress.py` (`scripts/runner/`), which says how to use it.
`rz-workflow` puts it on `PYTHONPATH`, so the repository keeps no copy. A runner that goes on in another Python, such as a
virtualenv's, has to pass `PYTHONPATH` on. Started without `rz-workflow`, a runner doesn't find it.

## Landing

`rz-workflow lane land --base <branch>` puts a worktree's commits on the branch the main checkout is on. It rebases, runs
the checks, sets the version and fast-forwards. One landing at a time in each repository, and it never pushes.
`--dry-run` only says what it would do. If anything is wrong it stops first, and the base hasn't moved.

```json
"landing": {"checks": ["generate", "build", "test"]},
"version": {
  "file": "src/app/__init__.py",
  "pattern": "^__version__ = \"(?P<major>\\d+)\\.(?P<minor>\\d+)\\.(?P<patch>\\d+)\"$"
}
```

- **`landing.checks`** names the commands to run after the rebase, in order. Without it: `build` and `test`.
- **`version`** says where the version is: a file, and a regular expression that matches it once. Leave it out if the
  repository has none. The rule for when it changes is in the `commit` skill, and a repository's exceptions go in its
  `commit.md`.
  - `rz-workflow version read` prints it.
  - **`copy`:** git hooks and build machines run without the plugin. If yours need the version, keep a copy of
    `scripts/rzworkflow/version.py` in the repository, and name it here. `doctor` reports one that differs.
  - **`hooks`:** the folder of the repository's own git hooks, if one runs the copy's `check`. A landing says so if
    they're off.
- **A `version` in `commands`** replaces the whole step. It's called with `--base <branch>`, and may amend the last
  commit.

## The lane prompt

`templates/lane-prompt.md` holds what every lane is told. A repository adds its own steps in `lane.md`, under fixed
headings: *About*, *Setting up the worktree*, *Read first*, *Review and plan*, *Build*, *Report*, *Commit*, *Before landing*, *After landing*, *Rules*. `rz-workflow lane start <ISSUE> --dir . --dry-run` prints the result.

## Terminals

Tabs open in Windows Terminal, or in Konsole with its "Enable the security sensitive parts of the DBus API" setting on.
Anywhere else, the commands are printed for you to run. Both show each lane's state in its tab's colour, and the progress
of its test runs: Konsole as a bar, Windows Terminal as a ring. To add a terminal, write a class in
`linux_terminal.py` or `windows_terminal.py`, in `scripts/rzworkflow/platforms/`.

To start the coordinators, run `claude "/rz:coordinate <repo>"` in the folder above your repositories. It's the same in
every shell, and needs no setup. That session becomes the Lane Coordinator, and the Task Coordinator opens in a new tab.
A session can't rename itself, so the plugin's hooks (`hooks/`) name it and keep its brief through a compaction or
`/clear`. They only see a command the user types.

## Status line

`/rz:setup` asks whether you want RZ's status line or your own. RZ's shows the repository set with
`/rz:project-context`, model, effort, branch, context used, and the plan's 5-hour limit with its reset time.

| Command | What it does |
|---|---|
| `rz-workflow statusline install` | Sets `statusLine` in your Claude settings. Refuses if you have your own, unless you add `--replace` |
| `rz-workflow statusline remove` | Puts your old one back, or none if you had none |

The settings run a copy in `~/.config/rz-workflow`, since the plugin's folder changes with each version. It needs only
Python and Git. On Windows it runs in Git Bash, or in PowerShell without it.

## Working on the plugin

Everything here serves a Windows setup and a Linux setup. Choose the solution that protects best against differences
between them, and write separate code for one only when there's no other way. That code goes in
`scripts/rzworkflow/platforms/`, the only place that asks which system it's on: each part there is written once for each,
with the same names. A test checks both on either system.

```
python -m unittest discover -s tests -t .
claude plugin validate . --strict
claude --plugin-dir .
```

Set `RZ_WORKFLOW_DEV` to this checkout to make the tabs that open use it rather than the installed plugin. Raise `version`
in `.claude-plugin/plugin.json` with each change people should get: an update is only offered when it moves.

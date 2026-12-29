---
name: commit
description: How a change is committed, landed and pushed - what "commit", "land" and "push" each mean, amending before landing, the one command that lands, when the version changes, and this repository's own commit form and exceptions in .claude/workflow/commit.md. Use when writing the commit message for a report, and whenever the user says "commit", "land" or "push". Never commit, land or push without that word.
---

# Commit and land

This skill comes from the shared `rz` plugin. It holds what's true everywhere. **The commit's form, and what this repository does differently, are in** `<main>/.claude/workflow/commit.md` (`<main>` is the main checkout: the folder that holds the shared `.git`, also when you're in a worktree). Read it from the main checkout, so you always follow the current one.

**Three words, each only from the user:**

- **"commit"** makes the commit on your own branch, and stops.
- **"land"** puts it on the base: the branch the main checkout was on when the work started.
- **"push"** sends the base to the remote.

None of them implies the next. What happens to the issue in Linear at each one is in the `linear` skill, "The issue at each step".

## At the Report step

Give the commit's subject and description, with its version bump ("The version"). If `commit.md` names calls that are the user's to make, ask for them now, each with your recommendation.

## Commit

1. Stage only the files the commit is about. Never stage, stash or restore the user's own uncommitted files.
2. Write the message in the form `commit.md` gives, ending with the Co-Authored-By line you're given.
3. Check `git log -1`.

Changes asked for before landing go into the same commit (`git commit --amend`).

**In a session that works straight on the base** there's nothing to land. Run `rz-workflow version sync --amend`, if the repository has a version, then go on to the issue's Land step in Linear.

## Land

1. Do what `commit.md` says under "Before landing", if it has that section.
2. From your worktree: `rz-workflow lane land --base <base>`. It can take as long as a build and a full test run, so run it in the background. `--dry-run` shows what it would do, and changes nothing.
3. Finish the issue (the `linear` skill), and do what `commit.md` says under "After landing".

The command checks that everything is in place, rebases onto the base, runs the repository's checks, sets the version, and fast-forwards the base. It moves the base last, in one step, and never pushes. If it stops, nothing has landed, and it says why:

- **A conflict:** the branch is as it was. Run `git rebase <base>` yourself, resolve it, and land again. If resolving it changed what the commit does, tell the user first.
- **A failed check:** fix it, amend the commit, and land again.
- **The base moved during the checks,** or **another landing is running:** land again, after the other one.
- **The user's uncommitted files overlap yours,** or **the main checkout is on another branch:** ask the user.

Never land by hand to get past a stop. Never force anything, never merge non-fast-forward, and never commit in the main checkout from a worktree.

## The version

This is the base rule, for a repository with a `version` in its `config.json`. `commit.md` holds only what the repository does differently, under "The version", and that comes first.

- **It's MAJOR.MINOR.PATCH, and it changes once per push.** It names what's published. Commits waiting for the same push share one bump, the largest: fix, fix gives one PATCH; fix, feature gives one MINOR, with PATCH back at 0.
- **Each commit carries its own bump** as a line in the message's last paragraph, above the Co-Authored-By line: `Bump: minor` or `Bump: patch`. Git reads it only there.
- **The issue's type decides it:** a Feature is `minor`, any other type `patch`. Say it at the Report step, so the user can change it.
- **No bump, so no line,** for a commit that changes only tests, tools, CI, docs or workflow files. Say that in the report.
- **`lane land` sets the version**, from the last pushed one and the commits not pushed yet. Never edit it by hand, except when the user names a version (a milestone, 1.0). It's never lowered.
- **A bundle** needs nothing special: each commit carries its own line.
- **Two branches that were pushed with the same version:** bump once more, so one number never names two builds.

## Push

Only when the user asks. From the main checkout: `git fetch`, check that the base is a fast-forward of its upstream, then `git push origin <base>`.

## Writing a repository's commit.md

`<main>/.claude/workflow/commit.md`, per repository. Start with a line saying it's read by the `commit` skill. Keep the rules above out of it: write only what's specific to the repository, or different in it. These headings have a meaning here; leave one out if there's nothing to say, and add others for longer rules:

- `## The message`: the subject's form, and what the description ends with
- `## The user's calls`: what to ask at the Report step
- `## Before landing`: anything to do first. Not the build, the tests or the version: `lane land` does those, as `landing` and `version` in `config.json` say
- `## The version`: only what differs from the base rule above
- `## After landing`

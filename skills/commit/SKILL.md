---
name: commit
description: How a change is committed, landed and pushed - what "commit", "land" and "push" each mean, amending before landing, rebasing and fast-forwarding, and this repository's own commit form and version rules in .claude/workflow/commit.md. Use when writing the commit message for a report, and whenever the user says "commit", "land" or "push". Never commit, land or push without that word.
---

# Commit and land

This skill comes from the shared `rz` plugin. It holds what's true everywhere. **The commit's form, the version and any extra steps are per repository**, in `<main>/.claude/workflow/commit.md` (`<main>` is the main checkout: the folder that holds the shared `.git`, also when you're in a worktree). Read it from the main checkout, so you always follow the current one.

**Three words, each only from the user:**

- **"commit"** makes the commit on your own branch, and stops.
- **"land"** puts it on the base: the branch the main checkout was on when the work started.
- **"push"** sends the base to the remote.

None of them implies the next. What happens to the issue in Linear at each one is in the `linear` skill, "The issue at each step".

## At the Report step

Give the commit's subject and description. If `commit.md` names calls that are the user's to make, ask for them now, each with your recommendation.

## Commit

1. Stage only the files the commit is about. Never stage, stash or restore the user's own uncommitted files.
2. Write the message in the form `commit.md` gives, ending with the Co-Authored-By line you're given.
3. Check `git log -1`.

Changes asked for before landing go into the same commit (`git commit --amend`).

**In a session that works straight on the base** there's nothing to land: do what `commit.md` says about the version for this case, then go on to the issue's Land step in Linear.

## Land

1. Check that the main checkout is still on the base: `git -C <main> branch --show-current`. If it isn't, stop and ask the user.
2. `git rebase <base>`, resolving conflicts if it moved.
3. Do what `commit.md` says under "Before the fast-forward". Without that section, rerun the checks as `verify.md` says for the rerun before landing.
4. `git -C <main> merge --ff-only <your branch>`.
   - It fails because the base moved: start again from step 2.
   - It fails because the user's uncommitted files overlap your commit: stop and tell the user.
5. Finish the issue (the `linear` skill), and do what `commit.md` says under "After landing".

Never force anything, never merge non-fast-forward, never commit in the main checkout from a worktree, and never push as part of landing.

## Push

Only when the user asks. From the main checkout: `git fetch`, check that the base is a fast-forward of its upstream, then `git push origin <base>`.

## Writing a repository's commit.md

`<main>/.claude/workflow/commit.md`, per repository. Start with a line saying it's read by the `commit` skill. Keep the rules above out of it: write only what's specific to the repository. These headings have a meaning here; leave one out if there's nothing to say, and add others for longer rules, such as the version's:

- `## The message`: the subject's form, and what the description ends with
- `## The user's calls`: what to ask at the Report step
- `## Before the fast-forward`: what to rebuild and rerun, and any version to set
- `## After landing`

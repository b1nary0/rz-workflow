<!--
What this repository adds to the lane prompt, the first message of each lane (the lanes skill). The shared prompt already
covers the worktree, the workflow's steps, landing and the general rules. Check the result:
rz-workflow lane start <ISSUE> --dir . --dry-run

Keep the headings: others are refused. Leave one out if there's nothing to add. "Commit", "Before the fast-forward" and
"After landing" are bullets inside a step. {{MAIN}}, {{WORKTREE}}, {{LANE}}, {{BASE}} and {{TEAM}} are filled in.
-->

## About

TODO: one sentence on what this repository is.

## Setting up the worktree

`rz-workflow setup`, then `rz-workflow test` for every test run. TODO: anything else a new worktree needs.

## Commit

- TODO: the commit's title style, ending with the Co-Authored-By line you're given.

## Before the fast-forward

- TODO: what to rebuild and rerun after the rebase, and any version to set.

## Rules

- TODO: rules every lane must carry.

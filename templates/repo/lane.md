<!--
What this repository adds to the lane prompt, the first message of each lane (the lanes skill). The shared prompt already
covers the worktree and the general rules. The steps every session follows are in the `work-issue` skill, and how to
commit and land is in `commit.md`: write here only what's special to a lane. Check the result:
rz-workflow lane start <ISSUE> --dir . --dry-run

Other headings are refused, apart from "Read first", "Review and plan", "Build", "Report", "Commit", "Before the
fast-forward" and "After landing", which are bullets inside a step. {{MAIN}}, {{WORKTREE}}, {{LANE}}, {{BASE}} and {{TEAM}} are filled in.
-->

## About

TODO: one sentence on what this repository is.

## Setting up the worktree

`rz-workflow setup`, then `rz-workflow test` for every test run. TODO: anything else a new worktree needs.

## Rules

- TODO: rules every lane must carry.

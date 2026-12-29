---
name: work-issue
description: The steps every issue goes through, in order - review, plan, build, verify, report, commit, land - and where to stop and wait for the user. Use at the start of work on any issue, in a lane, a coordinator session or any other, and whenever it isn't clear which step comes next.
---

# Work an issue

This skill comes from the shared `rz` plugin. One order for every repository and every session: lanes, a coordinator's small issues, and any other. The issue's state and notes in Linear change along the way: the `linear` skill, "The issue at each step", says how.

1. **Review:** findings and a plan first. Go through the open questions with the user, each with a recommendation. Push back where there's a decision-relevant case. Record the answers in the issue.
2. **Plan:** in implementation order. **Wait for "start".**
3. **Build.**
4. **Verify:** the `verify` skill, with `.claude/workflow/verify.md`.
5. **Report:** what was done, what changed from the decisions, and the results. Give the commit message, and ask for the calls that are the user's (the `commit` skill). If the change isn't small (`repo.md`), offer the `audit` skill in one line; don't run it unasked. **Then wait.**
6. **Commit,** only on the user's "commit": the `commit` skill. **Then wait.**
7. **Land,** only on the user's "land": the `commit` skill.

What a repository adds to a step is in that step's own file: `verify.md`, `commit.md`, `audit.md`, or `lane.md` for lanes only.

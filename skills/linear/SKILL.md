---
name: linear
description: How this repository's work is tracked in Linear (the workspace and team are in .claude/workflow/config.json): writing issues, their state and notes at each step of the work, epics, views and the API key, and archiving closed issues. Use whenever reading, creating, updating, closing or organising Linear issues, projects or views, and before working on an issue.
---

# Linear

This skill comes from the shared `rz` plugin. Two per-repository files go with it:

- `.claude/workflow/config.json`: under `linear`, the workspace, the team key, and whether the archive sweep is on (`archiveSweep`).
- `.claude/workflow/linear.md`: the team's projects, how its issues are written, and what its priorities mean. **Read it first**, before any Linear work.

Work only the team in `config.json`, unless the user explicitly asks about another. Use the Linear MCP tools first. Use the API key only for what they can't do (archiving, views).

## Creating issues: through the Task Coordinator

Unless you are the "Task Coordinator" session, don't create an issue yourself, even when the user asks you to. Send the request to Task Coordinator (`SendMessage` to "Task Coordinator") with the team, project, title, labels, relations (parent, blocks, blocked by) and details, and tell the user in one line that you handed it over. If `ListAgents` doesn't list that session, tell the user; don't create the issue as a fallback.

## Writing an issue

The title's form, the projects, the labels and the body's sections are in `linear.md`. Everywhere:

- **Check for a duplicate first**, across all states, closed and archived issues too.
- **If its project or shape is unclear, ask the user before creating it**, not after.
- **A new issue starts in Backlog**, unless it's next.
- **The body is for people to read:** short sentences, and the same word for the same thing throughout. Detail for agents (plans, file lists, logs) goes last, in a collapsible section named **Notes**: `+++ Notes` … `+++`. Never "Agent notes".
- **A placeholder** ("we'll discuss it later") says so, and lists what is to be discussed instead of what makes it done.
- **Images** the user shares are never attached to issues. Record what you derive from them as text.

**Priorities:** make a pass whenever issues are created, and whenever one starts, lands or is canceled. Set a priority on each new issue and re-check its neighbours, by the tiers in `linear.md`. A parent takes its highest child's priority. Done and Canceled issues keep what they had.

## The issue at each step

The steps themselves are in the `work-issue` skill. In Linear:

| Step | State | In the issue |
|---|---|---|
| Review | unchanged | the user's answers, under `**Decisions** (date)` |
| Build | **In Progress**, its parent too | |
| Report | **In Review** | `**Result (date, uncommitted):**` before the Notes: what was done, what changed from the Decisions, and the results |
| Commit | stays **In Review** | "uncommitted" becomes `committed <hash> on <branch>, not landed`. Update the hash after each amend |
| Land | **Done** | the hash now on the base, instead of the branch's. Then archive (below) |

**Parents** (some repositories call them epics): when the last child is done, ask the user before closing the parent. Closing it archives it with all its children.

## Archive closed issues (every time, when `config.json` turns the sweep on)

The rule:

1. An issue that is **Done or Canceled** (any completed or canceled state) is archived:
   - if it has **no parent**, or
   - if its **parent is closed** too.
2. A closed issue whose parent is still open stays unarchived until the parent closes.
3. Archiving a parent **takes all its children with it**, whatever their state.

When to run it:
- **Right after you set an issue Done or Canceled.** Finish its edits first (the Result note, the commit hash).
- **At the start of any Linear work.** That catches issues the user closed in Linear itself.

How: `rz-workflow archive`, with the Bash tool, from anywhere in the repository (or `--repo <TEAM>`).
- It applies the rule to that team's issues only, archives children before their parents, and prints what it archived.
- `--dry-run` lists what it would archive without changing anything.
- Each user decides whether it may run without asking. If they've approved it, run it, and say in one line what was archived. If they haven't, it refuses and says so: show them the `--dry-run` list and ask.
- Archived issues stay searchable and can be restored, and links to them keep working. The MCP has no archive tool, which is why this uses the API.

## Editing issues

- Use `patch` rather than resending the description.
- Linear turns an issue ID (`<TEAM>-N`) in a description into a link. A `patch` whose `old_string` contains an issue ID won't match. Anchor on text next to it instead.
- `replace_range`'s `to` is exclusive.

**Limits**
- Linear's free plan caps how many issues a workspace can have. If creating an issue fails with "exceeded the free issue limit", tell the user. Run the archive sweep, then suggest archiving or deleting more. Don't work around it silently.

## The API key and views

- The key is in `~/.config/linear-api-key`, unless `rz-workflow me show` names another file. Read it only inside the command (`-H "Authorization: $(tr -d '[:space:]' < ~/.config/linear-api-key)"`). Never print it, log it or copy it anywhere.
- Endpoint: `https://api.linear.app/graphql`.
- **Show the user every write before you run it**, apart from an archive sweep they've approved (above).
- **Views:**
  1. `customViewCreate` with `filterData`.
  2. Then `viewPreferencesCreate` (`viewType: customView`) twice: `type: organization` and `type: user`. The user's own preferences win.
  3. Set `showCompletedIssues: "all"` when the view shows closed issues.
  4. For collapsible parents, use `issueSubGrouping: "rootIssue"` with `issueNesting: "none"`.
  5. Check `viewPreferencesValues` afterwards.
- A view's link is `https://linear.app/<workspace>/view/<slugId>`.

---
name: linear
description: How this repository's work is tracked in Linear (the workspace and team are in .claude/workflow/config.json): writing issues, the per-issue workflow and its states, epics, views and the API key, and archiving closed issues. Use whenever reading, creating, updating, closing or organising Linear issues, projects or views, and before working on an issue.
---

# Linear

This skill comes from the shared `rze` plugin. Two per-repository files go with it:

- `.claude/workflow/config.json`: under `linear`, the workspace, the team key, and whether the archive sweep is on (`archiveSweep`).
- `.claude/workflow/linear.md`: the team's projects, how its issues are written, and its per-issue workflow. **Read it first**, before any Linear work.

Work only the team in `config.json`, unless the user explicitly asks about another. Use the Linear MCP tools first. Use the API key only for what they can't do (archiving, views).

## Creating issues: through the Task Coordinator

Unless you are the "Task Coordinator" session, don't create an issue yourself, even when the user asks you to. Send the request to Task Coordinator (`SendMessage` to "Task Coordinator") with the team, project, title, labels, relations (parent, blocks, blocked by) and details, and tell the user in one line that you handed it over. If `ListAgents` doesn't list that session, tell the user; don't create the issue as a fallback.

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

How: `rze-workflow archive`, with the Bash tool, from anywhere in the repository (or `--repo <TEAM>`).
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

- The key is in `~/.config/linear-api-key`, unless `rze-workflow me show` names another file. Read it only inside the command (`-H "Authorization: $(tr -d '[:space:]' < ~/.config/linear-api-key)"`). Never print it, log it or copy it anywhere.
- Endpoint: `https://api.linear.app/graphql`.
- **Show the user every write before you run it**, apart from an archive sweep they've approved (above).
- **Views:**
  1. `customViewCreate` with `filterData`.
  2. Then `viewPreferencesCreate` (`viewType: customView`) twice: `type: organization` and `type: user`. The user's own preferences win.
  3. Set `showCompletedIssues: "all"` when the view shows closed issues.
  4. For collapsible parents, use `issueSubGrouping: "rootIssue"` with `issueNesting: "none"`.
  5. Check `viewPreferencesValues` afterwards.
- A view's link is `https://linear.app/<workspace>/view/<slugId>`.

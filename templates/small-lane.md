## Small-items lane
This lane runs several small issues one after another, in this order: {{ORDER}}.
- Your worktree is {{WORKTREE}}. Wherever this prompt says branch `small`, or a commit title or merge of `small`, use the current issue's own ID instead.
- Small issues: the same workflow, with the lighter verification for small issues.
- The first issue's branch is already checked out. For each later one, `git switch -c <issue ID> {{BASE}}`. Do the whole workflow and land it, then `git switch --detach {{BASE}}` and `git branch -d <issue ID>`. Start the next issue only after the previous one has landed and the user agrees to move on.

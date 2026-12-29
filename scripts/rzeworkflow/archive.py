"""Archive one team's closed Linear issues, by the archiving rule of the linear skill.

An issue is archived when it is Done or Canceled (any completed or canceled state) and either has no parent, or its
parent is closed too. A parent takes all its children with it, whatever their state or team. A closed child of an open
parent stays until its parent closes. The API key is never printed.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from . import Problem, settings

API = "https://api.linear.app/graphql"
ISSUES = """query($after: String, $team: String!) {
  issues(first: 100, after: $after, filter: { team: { key: { eq: $team } } }) { nodes {
  id identifier title archivedAt state { name type } team { key }
  parent { identifier state { type } }
  children { nodes { id identifier archivedAt state { type } } } }
  pageInfo { hasNextPage endCursor } } }"""
ARCHIVE = "mutation($id: String!) { issueArchive(id: $id) { success } }"


def gql(query: str, variables: dict) -> dict:
    try:
        key = settings.linear_key_file().read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise Problem(f"no Linear API key at {settings.linear_key_file()}. The user makes one in Linear (Settings, "
                      "Security & access) and saves it there themselves; never ask them to paste it into the chat")
    request = urllib.request.Request(API, data=json.dumps({"query": query, "variables": variables}).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": key})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:     # Linear explains a 400 in the body
        try:
            data = json.load(error)
        except ValueError:
            raise Problem(f"Linear answered {error.code}")
    except urllib.error.URLError as error:
        raise Problem(f"can't reach Linear: {error.reason}")
    if "errors" in data:
        raise Problem(f"Linear: {json.dumps(data['errors'])[:500]}")
    return data["data"]


def closed(state: dict) -> bool:
    return state["type"] in ("completed", "canceled")


def choose(rows: list[dict]) -> list[dict]:
    """The issues to archive, children before their parents."""
    by_id = {r["identifier"]: r for r in rows}
    chosen: dict[str, dict] = {}
    for row in rows:
        parent = row["parent"]
        if row["archivedAt"] or not closed(row["state"]):
            continue
        if parent is not None and not closed(parent["state"]):
            continue    # waits for its parent
        for child in row["children"]["nodes"]:      # a parent takes all its children
            if not child["archivedAt"]:
                chosen[child["identifier"]] = by_id.get(child["identifier"], child)
        chosen.setdefault(row["identifier"], row)
    parents = {r["identifier"] for r in chosen.values() if r.get("children", {}).get("nodes")}
    return sorted(chosen.values(), key=lambda r: r["identifier"] in parents)


def team_issues(team: str) -> list[dict]:
    rows, after = [], None
    while True:
        page = gql(ISSUES, {"after": after, "team": team})["issues"]
        rows += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return rows
        after = page["pageInfo"]["endCursor"]


def main(repo, dry_run: bool) -> int:
    if not repo.config["linear"].get("archiveSweep"):
        raise Problem(f"{repo.name} doesn't use the archive sweep (linear.archiveSweep in its config.json)")
    if not dry_run and settings.load().get("approve-archive") != "yes":
        raise Problem("this user hasn't approved archiving without asking. Show them `rze-workflow archive --dry-run` "
                      "and ask. If they agree to it from now on: rze-workflow me set approve-archive yes")
    issues, failed = choose(team_issues(repo.team)), False
    for issue in issues:
        state = issue["state"]["type"]
        if dry_run:
            print(f"would archive {issue['identifier']} ({state})")
            continue
        ok = gql(ARCHIVE, {"id": issue["id"]})["issueArchive"]["success"]
        failed |= not ok
        print(f"{'archived' if ok else 'FAILED'} {issue['identifier']} ({state})")
    print(f"{len(issues)} issue(s){' to archive' if dry_run else ''}.")
    return 1 if failed else 0

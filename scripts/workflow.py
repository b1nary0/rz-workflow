#!/usr/bin/env python3
"""rze-workflow: the shared workflow's commands. See each command's --help."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rzeworkflow import PLUGIN_ROOT, Problem, archive, coordinate, doctor, plugin_version, repos, settings, shell  # noqa: E402


def init(start: Path) -> int:
    main = repos.main_checkout(start)
    if main is None:
        raise Problem("run init inside the repository to set up")
    template = PLUGIN_ROOT / "templates" / "repo"
    for source in sorted(p for p in template.rglob("*") if p.is_file()):
        target = main / ".claude" / "workflow" / source.relative_to(template)
        if target.exists():
            print(f"kept     {target.relative_to(main).as_posix()}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8").replace("{{REPO}}", main.name).replace("{{VERSION}}", plugin_version())
        settings.write_text(target, text)
        print(f"created  {target.relative_to(main).as_posix()}")
    return 0


def show(title: Path, keys, values) -> int:
    print(f"{title}{'' if title.exists() else ' (not created yet)'}")
    for key, about in keys:
        print(f"  {key}: {values.get(key) or '(not set)'}  - {about}")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="rze-workflow", description="The shared RZE workflow's commands.")
    top.add_argument("--version", action="version", version=plugin_version())
    commands = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, text, repo=False):
        p = commands.add_parser(name, help=text, description=text)
        if repo:
            p.add_argument("--repo", help="a folder name or Linear team (default: the repository you're in)")
        return p

    add("doctor", "show what's set up and what isn't", repo=True)
    p = add("coordinate", "open the coordinators for a repository")
    p.add_argument("name", metavar="repo", help="a folder name or Linear team, or 'list'")
    p.add_argument("roles", nargs="*", metavar="role", help="lane, task (default: both), or 'here' for this terminal")
    p.add_argument("--dry-run", action="store_true", help="print the commands instead of running them")
    p = add("archive", "archive the team's closed Linear issues", repo=True)
    p.add_argument("--dry-run", action="store_true", help="only list them")
    p = add("me", "your own settings, for every repository")
    p.add_argument("action", nargs="*", metavar="show | set <key> <value>")
    p = add("local", "this machine's settings for one repository", repo=True)
    p.add_argument("action", nargs="*", metavar="show | get <key> | set <key> <value>")
    p = add("shell", "the claude --coordinate command")
    p.add_argument("action", choices=("install", "remove"))
    add("init", "add starter workflow files to the repository you're in; never overwrites")
    return top


def run(arguments) -> int:
    args, start = parser().parse_args(arguments), Path.cwd()
    if args.command == "doctor":
        return doctor.main(args.repo, start)
    if args.command == "coordinate":
        return coordinate.main(args.name, args.roles, start, args.dry_run)
    if args.command == "archive":
        return archive.main(repos.find(args.repo, start), args.dry_run)
    if args.command == "init":
        return init(start)
    if args.command == "shell":
        path = shell.install() if args.action == "install" else shell.remove()
        print(f"{'installed in' if args.action == 'install' else 'removed from'} {path}. Open a new terminal to use the change.")
        return 0
    action = args.action or ["show"]
    if args.command == "me":
        if action == ["show"]:
            return show(settings.me_file(), settings.ME.items(), settings.load())
        if action[0] == "set" and len(action) == 3:
            print(f"{action[1]} = {settings.set_me(*action[1:])}")
            return 0
    if args.command == "local":
        repo = repos.find(args.repo, start)
        if action == ["show"]:
            stored = settings.read_json(settings.local_file(repo))
            keys = settings.local_keys(repo)
            return show(settings.local_file(repo), [(k, v.get("about", "")) for k, v in keys.items()],
                        {k: stored.get(settings.stored_name(repo, k)) for k in keys})
        if action[0] == "get" and len(action) == 2:
            print(settings.get_local(repo, action[1]))
            return 0
        if action[0] == "set" and len(action) == 3:
            print(f"{action[1]} = {settings.set_local(repo, *action[1:])}")
            return 0
    raise Problem(f"usage: rze-workflow {args.command} --help")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", line_buffering=True)
    try:
        sys.exit(run(sys.argv[1:]))
    except Problem as problem:
        print(problem, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        sys.exit(130)

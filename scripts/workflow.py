#!/usr/bin/env python3
"""rz-workflow: the shared workflow's commands. See each command's --help."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rzworkflow import PLUGIN_ROOT, Problem, archive, commands, context, coordinate, coordinator_hook, doctor, landing, lane_watch, lanes, plugin_version, repos, settings, statusline, version  # noqa: E402


def init(start: Path) -> int:
    main = repos.main_checkout(start)
    if main is None:
        raise Problem("run init inside the repository to set up")
    template = PLUGIN_ROOT / "templates" / "repo"
    for source in sorted(p for p in template.iterdir() if p.is_file()):     # not __pycache__
        target = main / ".claude" / "workflow" / source.relative_to(template)
        if target.exists():
            print(f"kept     {target.relative_to(main).as_posix()}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8").replace("{{REPO}}", main.name).replace("{{VERSION}}", plugin_version())
        settings.write_text(target, text)
        print(f"created  {target.relative_to(main).as_posix()}")
    return 0


def lane(args, start: Path) -> int:
    if args.action == "done":
        return lanes.done()
    if args.action == "land":
        return landing.main(start, args.base, args.dry_run)
    if args.dir is None:
        raise Problem("say where the lanes folder is: --dir <scratchpad>/lanes")
    folder = args.dir.resolve()
    if args.action in ("run", "clean") and len(args.names) != 1:
        raise Problem(f"lane {args.action} takes one lane")
    if args.action == "run":
        return lanes.run(folder, args.names[0], args.title[0] if args.title else args.names[0])
    if args.action == "closed":
        return lane_watch.closed(folder)
    repo = repos.find(args.repo, start)
    if args.action == "watch":
        return lane_watch.watch(repo, folder)
    if args.action == "clean":
        return lanes.clean(repo, folder, args.names[0])
    return lanes.start(repo, folder, args.names, args.small, args.title, args.others, args.depends, args.notes,
                       args.dry_run)


def show(title: Path, keys, values) -> int:
    print(f"{title}{'' if title.exists() else ' (not created yet)'}")
    for key, about in keys:
        print(f"  {key}: {values.get(key) or '(not set)'}  - {about}")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="rz-workflow", description="The shared RZ workflow's commands.")
    top.add_argument("--version", action="version", version=plugin_version())
    subparsers = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, text, repo=False, owner=False):
        p = subparsers.add_parser(name, help=text, description=text)
        if repo:
            p.add_argument("--repo", help="a folder name or Linear team (default: the repository you're in)")
        if owner:
            p.add_argument("--owner", metavar="ID", help="who opens the app, for a command that takes turns: `stop` with the "
                                                         "same ID closes it (default: the worktree you're in)")
        return p

    add("doctor", "show what's set up and what isn't", repo=True)
    for name in commands.STANDARD:
        add(name, f"the repository's own {name} command; what follows goes to it", repo=True, owner=True)
    add("do", "another command the repository names; without a name, list them", repo=True, owner=True).add_argument("name", nargs="?")
    add("version", "the repository's version: read, sync (version --help)", repo=True)
    p = add("stop", "close the app that your command left open, or clean up after it", repo=True, owner=True)
    p.add_argument("name", nargs="?", default="run", help="the command that opened it (default: run)")
    p = add("coordinate", "open a coordinator for a repository in a new tab")
    p.add_argument("name", metavar="repo", help="a folder name or Linear team, or 'list'")
    p.add_argument("roles", nargs="*", metavar="role", help="lane, task (default: task)")
    p.add_argument("--dry-run", action="store_true", help="print the commands instead of running them")
    add("coordinator-hook", "what the plugin's hooks run; not for you to call")
    p = add("context", "the repository this Claude session works on, for a status line")
    p.add_argument("action", choices=("set", "show", "clear"))
    p.add_argument("name", nargs="?", metavar="repo", help="set: a folder name or Linear team")
    p = add("archive", "archive the team's closed Linear issues", repo=True)
    p.add_argument("--dry-run", action="store_true", help="only list them")
    p = add("me", "your own settings, for every repository")
    p.add_argument("action", nargs="*", metavar="show | set <key> <value>")
    p = add("local", "this machine's settings for one repository", repo=True)
    p.add_argument("action", nargs="*", metavar="show | get <key> | set <key> <value>")
    p = add("statusline", "RZ's status line for Claude Code, instead of your own")
    p.add_argument("action", choices=("install", "remove"))
    p.add_argument("--replace", action="store_true", help="install: replace a status line you already have")
    p = add("lane", "start, watch and clean up lanes (the lanes skill)", repo=True)
    p.add_argument("action", choices=("start", "run", "land", "done", "watch", "closed", "clean"))
    p.add_argument("names", nargs="*", metavar="issue", help="the issue; with start --small, several, in order")
    p.add_argument("--dir", type=Path, help="the lanes folder: <scratchpad>/lanes")
    p.add_argument("--small", action="store_true", help="start: the small-items lane")
    p.add_argument("--title", action="append", default=[], help="start: the issue's title, one per issue")
    p.add_argument("--others", default="", help="start: the other lanes, one line each: ID, title, what it touches")
    p.add_argument("--depends", default="", help="start: which issue must land first, and what may be built before it")
    p.add_argument("--notes", default="", help="start: anything else this lane should know")
    p.add_argument("--base", help="land: the branch to land on, which the main checkout has to be on")
    p.add_argument("--dry-run", action="store_true", help="start: only print the prompt; land: only say what it would do")
    add("init", "add starter workflow files to the repository you're in; never overwrites")
    return top


def split(arguments) -> tuple:
    """(what's ours, what goes to the repository's command untouched, its own options included)."""
    if not arguments or arguments[0] not in (*commands.STANDARD, "do", "version"):
        return arguments, []
    ours = 1
    while arguments[ours:ours + 1] == ["--repo"] or arguments[ours:ours + 1] == ["--owner"] and arguments[0] != "version":
        ours += 2
    if arguments[0] == "do" or arguments[ours:ours + 1] in (["-h"], ["--help"]):
        ours += 1
    return arguments[:ours], arguments[ours:]


def run(arguments) -> int:
    ours, extra = split(arguments)
    args, start = parser().parse_args(ours), Path.cwd()
    if args.command in commands.STANDARD:
        return commands.main(args.command, args.repo, extra, start, args.owner)
    if args.command == "do":
        return commands.main(args.name, args.repo, extra, start, args.owner) if args.name else commands.show(args.repo, start)
    if args.command == "version":
        return version.main(extra, commands.here(args.repo, start)[1], "rz-workflow version")
    if args.command == "stop":
        return commands.stop(args.name, args.repo, start, args.owner)
    if args.command == "doctor":
        return doctor.main(args.repo, start)
    if args.command == "coordinate":
        return coordinate.main(args.name, args.roles, start, args.dry_run)
    if args.command == "coordinator-hook":
        return coordinator_hook.main()
    if args.command == "context":
        return context.main(args.action, args.name, start)
    if args.command == "archive":
        return archive.main(repos.find(args.repo, start), args.dry_run)
    if args.command == "lane":
        return lane(args, start)
    if args.command == "init":
        return init(start)
    if args.command == "statusline":
        path = statusline.install(args.replace) if args.action == "install" else statusline.remove()
        print(f"{'installed in' if args.action == 'install' else 'removed from'} {path}")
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
    raise Problem(f"usage: rz-workflow {args.command} --help")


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

"""Workspace command line.

    uv run python -m app.workspace.cli add-customer <id> <name> <path>
    uv run python -m app.workspace.cli sync <id> [--force]
    uv run python -m app.workspace.cli files <id>
"""
import argparse
import asyncio

from app.core.db import create_all
from app.workspace import files, sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.workspace.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add-customer", help="create or update a customer and index its folder")
    a.add_argument("id")
    a.add_argument("name")
    a.add_argument("path")
    s = sub.add_parser("sync", help="sync a customer's workspace from its portal, or rescan its folder")
    s.add_argument("id")
    s.add_argument("--force", action="store_true")
    f = sub.add_parser("files", help="count the indexed files of a customer")
    f.add_argument("id")
    args = parser.parse_args(argv)

    create_all()
    if args.cmd == "add-customer":
        try:
            c = files.add_customer(args.id, args.name, args.path)
        except ValueError as e:
            parser.error(str(e))
        diff = files.scan(c)
        print(f"customer {c.id!r} ({c.name}) at {c.workspace_path}: {len(files.known_files(c.id))} files indexed, "
              f"{len(diff.added)} new")
    elif args.cmd == "sync":
        r = asyncio.run(sync.sync_customer(args.id, force=args.force))
        print(f"{r.source}: {r.total} files, {len(r.added)} added, {len(r.changed)} changed, "
              f"{len(r.removed)} removed, {len(r.failed)} failed, {r.requests} portal request(s)")
        for label, items in (("+", r.added), ("~", r.changed), ("-", r.removed)):
            for p in items[:40]:
                print(f"  {label} {p}")
    elif args.cmd == "files":
        print(len(files.known_files(files.get_customer(args.id).id)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

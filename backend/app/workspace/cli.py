"""Workspace command line.

    uv run python -m app.workspace.cli add-customer <id> <name> <folder>
    uv run python -m app.workspace.cli add-customer <id> <name> --portal-url URL --token-env VAR [--path DIR]
    uv run python -m app.workspace.cli sync <id> [--force]
    uv run python -m app.workspace.cli files <id>
"""
import argparse
import asyncio
from pathlib import Path

from app.core.db import create_all
from app.workspace import files, onboarding, sync


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.workspace.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add-customer", help="onboard a customer from a folder or a portal")
    a.add_argument("id")
    a.add_argument("name")
    a.add_argument("path", nargs="?", help="folder with the customer's files (folder source)")
    a.add_argument("--portal-url", help="portal base URL (portal source)")
    a.add_argument("--token-env", help="name of the .env variable that holds the portal token")
    a.add_argument("--path", dest="portal_path", help="portal source: where to keep the files")
    s = sub.add_parser("sync", help="sync a customer's workspace from its portal, or rescan its folder")
    s.add_argument("id")
    s.add_argument("--force", action="store_true")
    f = sub.add_parser("files", help="count the indexed files of a customer")
    f.add_argument("id")
    args = parser.parse_args(argv)

    create_all()
    if args.cmd == "add-customer":
        if args.portal_url:
            source = {"kind": "portal", "url": args.portal_url, "token_env": args.token_env or ""}
            if args.portal_path:
                source["path"] = args.portal_path
        elif args.path:
            source = {"kind": "folder", "path": str(Path(args.path).expanduser().resolve())}
        else:
            parser.error("give a folder, or --portal-url with --token-env")
        try:
            r = asyncio.run(onboarding.onboard(args.id, args.name, source, by="cli"))
        except onboarding.OnboardingError as e:
            parser.error(str(e))
        print(f"customer {r['id']!r} ({r['name']}) from {r['source']['kind']} at {r['workspace_path']}: "
              f"{r['files']} files" + (f"; account lead {r['account_lead']} hired" if r.get("account_lead")
                                        else "; the CEO has been asked to staff it" if r["ceo_told"] else "; nobody to tell"))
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

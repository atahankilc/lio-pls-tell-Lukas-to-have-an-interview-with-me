"""Mail command line.

    uv run python -m app.mail.cli setup     find our inbox (create one only if none exists), print its address
    uv run python -m app.mail.cli setup --address <address or part>   choose among several inboxes
    uv run python -m app.mail.cli setup <agent_id>   an inbox for one agent
    uv run python -m app.mail.cli poll      fetch new inbound mail once
    uv run python -m app.mail.cli status
    uv run python -m app.mail.cli drafts    re-render pending drafts
    uv run python -m app.mail.cli places    correct supplier place names (and country) from the workspace
    uv run python -m app.mail.cli export-interviews [--customer <id>]   write docs/interviews/ from the mail log,
        scrubbed for the public repo (rerun before each commit)
    uv run python -m app.mail.cli drafts --brief-reviewers   also send review tasks not sent yet
    uv run python -m app.mail.cli send --to <address> --to-name <name> --kind supplier|customer --key <party key>
        --subject <subject> --body-file <path> [--signature-file <path>] [--customer <id>] [--as <agent id>]
        A person on our team sends one mail by hand. Same guard rails as the agents' tool;
        delivered only when MAIL_DRY_RUN=0.
"""
import asyncio
import sys

from app.core.db import create_all
from app.mail import service
from app.mail.config import cfg
from app.mail.provider import MailProviderError


async def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "status"
    create_all()
    try:
        if cmd == "setup":
            rest = argv[1:]
            address = rest.pop(rest.index("--address") + 1) if "--address" in rest[:-1] else None
            agent_id = next((a for a in rest if not a.startswith("--")), None)
            inbox = await service.setup_inbox(agent_id, address)
            print(f"Inbox ready: {inbox.address}")
            print("Register this address as a mail sender in the customer portal (Settings) before sending.")
        elif cmd == "send":
            from pathlib import Path

            o = dict(zip(argv[1::2], argv[2::2], strict=False))
            sig = Path(o["--signature-file"]).read_text() if "--signature-file" in o else None
            t, m = await service.send_email(
                agent_id=o.get("--as", "human"), customer_id=o.get("--customer"), to=o["--to"],
                subject=o["--subject"], body=Path(o["--body-file"]).read_text(), to_name=o["--to-name"],
                party_kind=o["--kind"], party_key=o["--key"], signature_text=sig, approved=True)
            print(f"{'DRY RUN, not delivered' if m.dry_run else 'SENT'}: thread #{t.id}, subject {t.subject!r}")
            print("--- text as stored ---")
            print(m.text)
        elif cmd == "export-interviews":
            from app.mail import export

            cust = argv[argv.index("--customer") + 1] if "--customer" in argv[:-1] else None
            for p in export.export(customer_id=cust):
                print(f"wrote {p.relative_to(export.REPO_ROOT)}")
            print("updated the index in docs/interviews/README.md")
        elif cmd == "places":
            from app.mail import places

            print(f"corrected {places.repair()} supplier place(s)")
        elif cmd == "drafts":
            print(f"re-rendered {service.rerender_pending_drafts()} pending draft(s)")
            if "--brief-reviewers" in argv:
                print(f"sent {service.notify_pending_reviews()} review task(s)")
        elif cmd == "poll":
            print(f"{await service.poll_once()} new message(s)")
        elif cmd == "status":
            inbox = service.inbox_for(None)
            print(f"provider key: {'yes' if service.get_provider() else 'no'}")
            print(f"inbox: {inbox.address if inbox else 'none (run setup)'}")
            print(f"dry run: {'ON (nothing is delivered)' if cfg.dry_run else 'OFF (mail is really sent)'}")
        else:
            print(__doc__)
            return 2
    except (MailProviderError, service.MailRefused) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

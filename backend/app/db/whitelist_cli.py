"""CLI to manage the allowed_users whitelist.

Usage:
    python -m backend.app.db.whitelist_cli add <telegram_user_id> [--label "Name"]
    python -m backend.app.db.whitelist_cli remove <telegram_user_id>
    python -m backend.app.db.whitelist_cli list
"""

import argparse

from sqlalchemy import select

from backend.app.db.session import get_session_factory
from backend.app.models import AllowedUser


def add_user(session, telegram_user_id: str, label: str | None) -> None:
    existing = session.scalar(
        select(AllowedUser).where(AllowedUser.telegram_user_id == telegram_user_id)
    )
    if existing:
        if not existing.active:
            existing.active = True
            session.commit()
            print(f"Reactivated: {telegram_user_id} ({label or existing.label})")
        else:
            print(f"Already allowed: {telegram_user_id} ({existing.label})")
        return

    user = AllowedUser(telegram_user_id=telegram_user_id, label=label, active=True)
    session.add(user)
    session.commit()
    print(f"Added: {telegram_user_id} ({label or 'no label'})")


def remove_user(session, telegram_user_id: str) -> None:
    existing = session.scalar(
        select(AllowedUser).where(AllowedUser.telegram_user_id == telegram_user_id)
    )
    if not existing:
        print(f"Not found: {telegram_user_id}")
        return
    existing.active = False
    session.commit()
    print(f"Deactivated: {telegram_user_id} ({existing.label})")


def list_users(session) -> None:
    users = session.scalars(
        select(AllowedUser).order_by(AllowedUser.active.desc(), AllowedUser.label)
    ).all()
    if not users:
        print("No users in whitelist.")
        return
    print(f"{'ID':<20} {'Label':<25} {'Active'}")
    print("-" * 55)
    for u in users:
        status = "✓" if u.active else "✗"
        print(f"{u.telegram_user_id:<20} {(u.label or '-'):<25} {status}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage wedding bot whitelist")
    sub = parser.add_subparsers(dest="command", required=True)

    add_p = sub.add_parser("add", help="Add a user to the whitelist")
    add_p.add_argument("telegram_user_id")
    add_p.add_argument("--label", default=None, help="Name or label for reference")

    rm_p = sub.add_parser("remove", help="Deactivate a user from the whitelist")
    rm_p.add_argument("telegram_user_id")

    sub.add_parser("list", help="List all users in the whitelist")

    args = parser.parse_args()
    factory = get_session_factory()

    with factory() as session:
        if args.command == "add":
            add_user(session, args.telegram_user_id, args.label)
        elif args.command == "remove":
            remove_user(session, args.telegram_user_id)
        elif args.command == "list":
            list_users(session)


if __name__ == "__main__":
    main()

"""Create and manage dashboard users. There is no default account and no HTTP endpoint for this.

    python -m scripts.manage_users create --username alice --role admin
    python -m scripts.manage_users create --username bob --role operator --password-env BOB_PASSWORD
    python -m scripts.manage_users create --username alice --role admin --if-no-admin   # safe to repeat in automation
    python -m scripts.manage_users set-password --username alice
    python -m scripts.manage_users deactivate --username bob        (activate to undo)
    python -m scripts.manage_users list

The password is read without echo, or from the environment variable named by --password-env. It is never
accepted as an argument (the process list would show it) and never printed. Passwords need 12 or more characters.
In Docker: docker compose run --rm backend python -m scripts.manage_users create --username alice --role admin
"""

import argparse
import getpass
import os
import sys

from app.db.database import SessionLocal
from app.security import users
from app.security.passwords import WeakPassword


def _read_password(args: argparse.Namespace, confirm: bool = True) -> str:
    if args.password_env:
        password = os.environ.get(args.password_env)
        if not password:
            raise users.UserError(f"The environment variable {args.password_env} is not set or is empty.")
        return password
    if not sys.stdin.isatty():
        raise users.UserError("No terminal to ask for a password on. Use --password-env NAME with the name of an environment variable.")
    password = getpass.getpass("Password: ")
    if confirm and getpass.getpass("Repeat the password: ") != password:
        raise users.UserError("The two passwords differ.")
    return password


def run(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        if args.command == "list":
            for user in users.list_users(db):
                state = "active" if user.is_active else "INACTIVE"
                print(f"{user.username:30s} {user.role:9s} {state:9s} last login: {user.last_login_at or 'never'}")
            return 0
        if args.command == "create":
            if args.if_no_admin and users.any_admin_exists(db):
                print("An active administrator already exists: nothing created.")
                return 0
            user = users.create_user(db, args.username, _read_password(args), args.role)
            db.commit()
            print(f"Created {user.role} '{user.username}'.")
        elif args.command == "set-password":
            user = users.set_password(db, args.username, _read_password(args))
            db.commit()
            print(f"Password changed for '{user.username}'. Every login of that user has ended.")
        elif args.command in ("deactivate", "activate"):
            user = users.set_active(db, args.username, args.command == "activate")
            db.commit()
            print(f"'{user.username}' is now {'active' if user.is_active else 'inactive'}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--username", required=True)
    create.add_argument("--role", required=True, choices=["admin", "operator"])
    create.add_argument("--password-env", metavar="NAME")
    create.add_argument("--if-no-admin", action="store_true", help="do nothing if an active administrator already exists")
    for name in ("set-password", "deactivate", "activate"):
        p = sub.add_parser(name)
        p.add_argument("--username", required=True)
        if name == "set-password":
            p.add_argument("--password-env", metavar="NAME")
    sub.add_parser("list")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (users.UserError, WeakPassword) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

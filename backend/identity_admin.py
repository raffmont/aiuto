"""Provision and offboard local accounts from the deployment host."""
import argparse
from uuid import UUID

from psycopg import errors

from .auth import ROLES
from .db import db
from .sso import PROVIDERS, provider


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("create", "link", "unlink", "disable", "enable"):
        command = actions.add_parser(action)
        command.add_argument("username")
        if action == "create":
            command.add_argument("role", choices=ROLES)
        if action in {"link", "unlink"}:
            command.add_argument("provider", choices=PROVIDERS)
        if action == "link":
            command.add_argument("subject")
    args = parser.parse_args()
    if hasattr(args, "provider"):
        config = provider(args.provider)
        if not config:
            parser.error("Configure the provider first")
    if args.action == "link":
        if config.name == "microsoft":
            try:
                args.subject = str(UUID(args.subject))
            except ValueError:
                parser.error("Microsoft subject must be the Entra user object ID")
        elif not 1 <= len(args.subject) <= 255 or any(c.isspace() for c in args.subject):
            parser.error("Provide the Google OpenID Connect subject")
    try:
        with db() as conn:
            if args.action == "create":
                if not 1 <= len(args.username.strip()) <= 500:
                    parser.error("Provide a username")
                conn.execute("INSERT INTO accounts(username,role) VALUES (%s,%s)", (args.username.strip(), args.role))
                print("Account created.")
                return
            actor = conn.execute("SELECT id FROM accounts WHERE username=%s FOR UPDATE", (args.username,)).fetchone()
            if not actor:
                parser.error("Create the local account and assign its role first")
            uid = actor["id"]
            if args.action == "link":
                conn.execute("""INSERT INTO sso_identities(provider,tenant,subject,actor)
                                VALUES (%s,%s,%s,%s) ON CONFLICT (provider,tenant,subject) DO NOTHING""",
                             (config.name, config.tenant, args.subject, uid))
                match = conn.execute("""SELECT actor FROM sso_identities WHERE provider=%s AND tenant=%s AND subject=%s""",
                                     (config.name, config.tenant, args.subject)).fetchone()
                if match["actor"] != uid:
                    parser.error("This identity is assigned to another account")
            elif args.action == "unlink":
                conn.execute("DELETE FROM sso_identities WHERE provider=%s AND tenant=%s AND actor=%s",
                             (config.name, config.tenant, uid))
            else:
                conn.execute("UPDATE accounts SET disabled=%s WHERE id=%s", (args.action == "disable", uid))
            if args.action in {"unlink", "disable"}:
                conn.execute("DELETE FROM login_sessions WHERE actor=%s", (uid,))
    except errors.UniqueViolation:
        parser.error("The username already exists or this account already has an identity for the provider")
    print("Account updated.")


if __name__ == "__main__":
    main()

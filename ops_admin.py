"""Provision ClaimDesk claims-staff (ops) accounts.

There are no default credentials and customer sign-up can never create an ops
account. An operator runs this CLI and supplies the password interactively (or
via the OPS_PASSWORD environment variable for scripted setup). Passwords are
stored only as bcrypt hashes, matching the customer accounts.

Usage
  python ops_admin.py create --email adjuster@example.com [--name "Ravi Kumar"]
  python ops_admin.py list
"""
import argparse
import getpass
import os
import re
import sys
from datetime import datetime, timezone

import bcrypt

import db

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 72  # bcrypt only uses the first 72 bytes


def read_password():
    """Return (password) from OPS_PASSWORD, or prompt twice with no echo."""
    env_password = os.environ.get("OPS_PASSWORD")
    if env_password is not None:
        return env_password
    password = getpass.getpass("Password: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        sys.exit("Passwords did not match.")
    return password


def validate(email, password):
    if not EMAIL_RE.match(email):
        sys.exit("Enter a valid email address.")
    if len(password) < MIN_PASSWORD_LEN:
        sys.exit(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
    if len(password) > MAX_PASSWORD_LEN:
        sys.exit(f"Password must be at most {MAX_PASSWORD_LEN} characters.")


def create_account(email, name, password):
    email = email.strip().lower()
    validate(email, password)
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    conn = db.connect()
    try:
        db.init_db(conn)
        row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row is not None:
            # Re-running is an intentional password/role reset for that person.
            conn.execute(
                "UPDATE users SET name = ?, password_hash = ?, role = 'ops' WHERE id = ?",
                (name, password_hash, row["id"]),
            )
            action = "Updated"
        else:
            conn.execute(
                "INSERT INTO users (name, email, password_hash, created_at, role) "
                "VALUES (?, ?, ?, ?, 'ops')",
                (name, email, password_hash, datetime.now(timezone.utc).isoformat()),
            )
            action = "Created"
        conn.commit()
    finally:
        conn.close()
    print(f"{action} ops account: {email}")


def list_accounts():
    conn = db.connect()
    try:
        db.init_db(conn)
        rows = conn.execute(
            "SELECT email, name, created_at FROM users WHERE role = 'ops' ORDER BY email"
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        print("No ops accounts yet. Create one with: python ops_admin.py create --email ...")
        return
    for row in rows:
        print(f"{row['email']:<40} {row['name']:<20} created {row['created_at']}")


def main():
    parser = argparse.ArgumentParser(description="Manage ClaimDesk ops accounts.")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="Create or reset an ops account.")
    create.add_argument("--email", required=True, help="Staff email (lower-cased).")
    create.add_argument("--name", default=None, help="Display name.")

    sub.add_parser("list", help="List ops accounts.")

    args = parser.parse_args()
    if args.command == "list":
        list_accounts()
        return

    name = args.name or args.email.split("@")[0].replace(".", " ").title()
    create_account(args.email, name, read_password())


if __name__ == "__main__":
    main()

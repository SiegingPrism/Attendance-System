"""Production bootstrap command to provision the initial Super Admin without demo data.

Usage:
    SUPERADMIN_INITIAL_PASSWORD="<strong-password>" python -m app.bootstrap
"""
from __future__ import annotations

import argparse
import sys

from .config import settings
from .db import ensure_default_institution, transaction
from .seed import ensure_superadmin


def bootstrap_superadmin(email: str | None = None, password: str | None = None) -> bool:
    pw = password or settings.superadmin_initial_password
    if not pw or len(pw) < 12:
        raise ValueError("SUPERADMIN_INITIAL_PASSWORD must be set and at least 12 characters long.")
    with transaction() as conn:
        ensure_default_institution(conn)
        return ensure_superadmin(conn, email=email, password=pw, must_change_password=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Provision the initial AttendPulse Super Admin account.")
    parser.add_argument("--email", default=None, help="Super Admin email (defaults to SUPERADMIN_EMAIL).")
    args = parser.parse_args(argv)
    try:
        created = bootstrap_superadmin(email=args.email)
    except ValueError as exc:
        print(f"[AttendPulse] Bootstrap error: {exc}", file=sys.stderr)
        return 1
    if created:
        print(f"[AttendPulse] Provisioned initial SUPER_ADMIN ({args.email or settings.superadmin_email}).")
    else:
        print("[AttendPulse] SUPER_ADMIN already exists; no changes made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

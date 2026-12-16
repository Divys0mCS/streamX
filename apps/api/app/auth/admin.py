"""Local operator role change. Revoke all sessions on privilege changes."""

import argparse
import os

from email_validator import validate_email
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from ..db.session import engine_for, transaction
from .models import LoginSession, User
from .routes import now


def set_role(email: str, role: str) -> None:
    canonical = validate_email(email, check_deliverability=False).normalized.lower()
    if role not in ("user", "admin"):
        raise ValueError("Unsupported role")
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    try:
        with transaction(sessionmaker(engine)) as session:
            user = session.scalar(
                select(User).where(User.email == canonical).with_for_update()
            )
            if user is None:
                raise ValueError("No matching local account")
            if user.role != role:
                user.role = role
                session.execute(
                    update(LoginSession)
                    .where(
                        LoginSession.user_id == user.id,
                        LoginSession.revoked_at.is_(None),
                    )
                    .values(revoked_at=now())
                )
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("role", choices=("user", "admin"))
    args = parser.parse_args()
    set_role(args.email, args.role)
    print("Role updated. Sign in again after a privilege change.")


if __name__ == "__main__":
    main()

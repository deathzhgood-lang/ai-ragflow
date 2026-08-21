from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.auth import AuthenticationService
from backend.core.config import get_settings
from backend.database.sqlite import Database


@dataclass(frozen=True)
class AccountSeed:
    email: str
    name: str
    role: str
    password: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed Enterprise Knowledge Copilot demo accounts.")
    parser.add_argument("--admin-password", required=True)
    parser.add_argument("--editor-password", required=True)
    parser.add_argument("--viewer-password", required=True)
    parser.add_argument("--reset-existing", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = get_settings()
    db = Database(settings.sqlite_path)
    auth = AuthenticationService(db, settings)
    accounts = (
        AccountSeed("admin@devmind.local", "企业知识管理员", "admin", args.admin_password),
        AccountSeed("editor@devmind.local", "研发知识维护员", "editor", args.editor_password),
        AccountSeed("viewer@devmind.local", "研发知识访客", "viewer", args.viewer_password),
    )

    created: list[dict] = []
    for account in accounts:
        existing = db.get_user_by_email(account.email)
        if existing and not args.reset_existing:
            created.append(existing)
            continue
        created.append(
            auth.seed_account(
                "local-demo",
                account.email,
                account.name,
                account.role,
                account.password,
                must_change_password=False,
            )
        )

    admin_id = next(item["id"] for item in created if item["role"] == "admin")
    for space in db.list_knowledge_spaces("local-demo"):
        db.set_space_permission(
            space["id"], "local-demo", "role", "editor", "editor", admin_id
        )
        db.set_space_permission(
            space["id"], "local-demo", "role", "viewer", "viewer", admin_id
        )

    print(f"Seeded {len(created)} accounts in {settings.sqlite_path}")
    for account in accounts:
        print(f"- {account.role}: {account.email}")


if __name__ == "__main__":
    main()

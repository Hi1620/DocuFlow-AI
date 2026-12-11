from __future__ import annotations

from getpass import getpass

from backend.security import create_user, is_platform_admin_account, list_users
from modules.database import initialize_database


def main() -> int:
    initialize_database()
    if any(is_platform_admin_account(user) for user in list_users()):
        print("An administrator already exists. Use an existing admin account to create another.")
        return 1

    full_name = input("Administrator full name: ").strip()
    email = input("Administrator email: ").strip()
    password = getpass("Password (12+ characters, upper/lowercase and number): ")
    confirmation = getpass("Confirm password: ")
    if not full_name:
        print("A full name is required.")
        return 1
    if password != confirmation:
        print("The passwords did not match.")
        return 1

    try:
        user = create_user(
            full_name=full_name,
            email=email,
            password=password,
            role="admin",
            organization_id=None,
        )
    except ValueError as exc:
        print(str(exc))
        return 1
    print(f"Administrator account created for {user['email']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

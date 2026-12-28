"""Server-console recovery only. No HTTP reset route or password arguments."""
import asyncio
import getpass
import sys
import warnings

from fastapi import HTTPException
from sqlalchemy import delete

from api.routes_local import new_hash
from config import settings
from models.local_auth import LocalAccount, LocalSession
from storage.postgres import AsyncSessionLocal, engine


async def recover():
    if not settings.local_auth:
        sys.exit("This command is only for built-in accounts.")
    supplied = input("Owner email: ").strip().lower()
    async with AsyncSessionLocal() as db:
        account = await db.get(LocalAccount, "owner")
        if not account:
            sys.exit("Complete first-time setup first.")
        if supplied != account.email:
            sys.exit("Email did not match. Nothing changed.")
    print("Typing stays hidden. Resetting the password signs the owner out on all devices.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("New password (15 to 256 characters): ")
        if password != getpass.getpass("Confirm new password: "):
            sys.exit("Passwords did not match. Nothing changed.")
    try:
        replacement = await new_hash(password)
    except HTTPException as error:
        sys.exit(f"{error.detail} Nothing changed.")
    async with AsyncSessionLocal.begin() as db:
        account = await db.get(LocalAccount, "owner", with_for_update=True)
        if not account or account.email != supplied:
            sys.exit("The owner account changed. Try again.")
        account.password_hash = replacement
        await db.execute(delete(LocalSession).where(LocalSession.account_id == "owner"))
    await engine.dispose()
    print("Owner password reset. All owner sessions ended.")


if __name__ == "__main__":
    if not sys.stdin.isatty():
        sys.exit("Use an interactive server console.")
    try:
        asyncio.run(recover())
    except getpass.GetPassWarning:
        sys.exit("This terminal cannot hide the password. Open an interactive terminal.")
    except (EOFError, KeyboardInterrupt):
        sys.exit("Recovery interrupted.")

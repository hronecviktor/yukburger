"""An optional password in front of the whole server."""

import asyncio
import hashlib
import secrets
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

COOKIE = "yukburger"
YEAR = 365 * 24 * 60 * 60


def ask_for(app: FastAPI, password: str, page: Path) -> None:
    """Answer nothing but the login page until the password has been given."""
    # What the cookie holds comes from the password, so it lasts through a restart, but not a change of the password.
    # It takes long to work out, which makes it useless for guessing the password.
    ticket = hashlib.scrypt(password.encode(), salt=b"yukburger", n=2**14, r=8, p=1).hex()

    @app.middleware("http")
    async def only_with_ticket(request: Request, call_next):
        given = request.cookies.get(COOKIE, "")
        login = request.method == "POST" and request.url.path == "/login"
        if login or secrets.compare_digest(given.encode(), ticket.encode()):
            return await call_next(request)
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Enter the password first."}, 401)
        return FileResponse(page, 401, headers={"Cache-Control": "no-store"})

    @app.post("/login")
    async def login(request: Request) -> RedirectResponse:
        given = parse_qs((await request.body()).decode(errors="replace")).get("password", [""])[0]
        if not secrets.compare_digest(given.encode(), password.encode()):
            await asyncio.sleep(1)  # slows down guessing
            return RedirectResponse("/#wrong", 303)
        answer = RedirectResponse("/", 303)
        answer.set_cookie(COOKIE, ticket, max_age=YEAR, httponly=True, samesite="lax")
        return answer

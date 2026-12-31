"""An optional password in front of the whole server."""

import hashlib
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

COOKIE = "yukburger"
YEAR = 365 * 24 * 60 * 60
TRIES = 10  # wrong passwords in a minute, by everyone together


def ask_for(app: FastAPI, password: str, page: Path) -> None:
    """Answer nothing but the login page until the password has been given."""
    wrong: list[float] = []  # when the last wrong passwords came in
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
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > 10_000:
                return RedirectResponse("/#wrong", 303)
        given = parse_qs(body.decode(errors="replace")).get("password", [""])[0]
        # Even the right password has to wait then, or guessing many at once would still find it.
        now = time.monotonic()
        wrong[:] = [at for at in wrong if at > now - 60]
        if len(wrong) >= TRIES:
            return RedirectResponse("/#wait", 303)
        if not secrets.compare_digest(given.encode(), password.encode()):
            wrong.append(now)
            return RedirectResponse("/#wrong", 303)
        answer = RedirectResponse("/", 303)
        secure = (request.headers.get("origin") or "").startswith("https://")
        answer.set_cookie(COOKIE, ticket, max_age=YEAR, httponly=True, samesite="lax", secure=secure)
        return answer

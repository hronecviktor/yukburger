"""The web page's side of the server. It is for one person on their own computer, so there are no accounts."""

from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from yukburger import login
from yukburger.openrouter import OpenRouterError
from yukburger.project import Background, Level, Line, Project, Sentiment, Speaker, Text
from yukburger.reel import ReelError
from yukburger.script import VOICES, only_directed
from yukburger.studio import Studio, outdated, unintroduced

STATIC = Path(__file__).parent / "static"
MB = 1024 * 1024


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    def apply(self, target: BaseModel) -> None:
        for field in self.model_fields_set:
            setattr(target, field, getattr(self, field))


class ProjectEdit(Edit):
    name: str = ""
    narrator: bool = False


class TextEdit(Edit):
    text: str = ""
    language: str = Field("", pattern="^[a-z]{2,3}$")
    sentiment: Sentiment = "neutral"
    include: bool = True

    def apply(self, target: Text) -> None:
        super().apply(target)
        if "language" in self.model_fields_set and target.line:
            # The words stay the same, so the line only has to be recorded again.
            target.line.switch(self.language)


class ReviewEdit(TextEdit):
    place: str | None = None
    author: str | None = None
    stars: int | None = None
    age: str | None = None


class LineEdit(Edit):
    voice: str = ""
    speech: str = ""
    take: str = ""
    subtitle: str | None = None


class LookEdit(Edit):
    combined: bool = False
    original: bool = False
    names: bool = True
    reply_at_once: bool = False
    as_read: bool = False
    dark: bool = False
    captions: bool = False
    subtitles: bool = False
    background: Background = "mustard"


async def upload(request: Request, largest: int) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > largest * MB:
            raise ValueError(f"The file is larger than {largest} MB.")
    return bytes(data)


def show_line(line: Line) -> dict[str, Any]:
    takes = [take.model_dump() | {"words": [word.model_dump() for word in take.spoken]} for take in line.takes]
    chosen = line.chosen.file if line.chosen else None
    return line.model_dump() | {"takes": takes, "take": chosen, "recorded": line.recorded}


def show(id: str, project: Project) -> dict[str, Any]:
    """The project as the page needs it, with what each step still has to do."""
    body = project.model_dump()
    for review, shown in zip(project.reviews, body["reviews"], strict=True):
        shown["unintroduced"] = unintroduced(review)
        if review.intro:
            shown["intro"] = show_line(review.intro)
        parts: list[tuple[Text | None, dict | None]] = [(review, shown), (review.reply, shown["reply"])]
        for text, part in parts:
            if text is not None:
                part["outdated"] = outdated(text)
                part["reworded"] = bool(text.line) and not only_directed(text.text, text.line.speech)
                if text.line:
                    part["line"] = show_line(text.line)
    return body | {"id": id}


def create_app(studio: Studio, password: str | None = None, address: str | None = None) -> FastAPI:
    """The address is where a proxy in front of this server answers, such as https://yukburger.example.com."""
    app = FastAPI(title="yukburger")
    public = urlsplit(address or "")
    if address:
        if public.scheme not in ("http", "https") or not public.hostname or public.path not in ("", "/"):
            raise ValueError(f"{address} is not an address like https://yukburger.example.com.")
        if not password:
            raise ValueError("Set a password too, because others can reach this address.")
    if password:
        login.ask_for(app, password, STATIC / "login.html")
    # Without these two checks, any website open in the same browser could reach this server and spend money with it.
    hosts = ["localhost", "127.0.0.1", *([public.hostname] if public.hostname else [])]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        origin, host = request.headers.get("origin"), request.headers.get("host")
        scheme = public.scheme if host == public.netloc else "http"
        if origin and origin != f"{scheme}://{host}":
            return JSONResponse({"detail": "Requests from other websites are not allowed."}, 403)
        return await call_next(request)

    @app.exception_handler(LookupError)
    async def missing(request: Request, error: LookupError):
        return JSONResponse({"detail": str(error)}, 404)

    @app.exception_handler(ValueError)
    async def refused(request: Request, error: ValueError):
        return JSONResponse({"detail": str(error)}, 400)

    @app.exception_handler(OpenRouterError)
    @app.exception_handler(ReelError)
    async def failed(request: Request, error: Exception):
        return JSONResponse({"detail": str(error)}, 502)

    @app.get("/api/voices")
    def voices() -> dict[str, str]:
        return VOICES

    @app.get("/api/projects")
    def projects() -> list[dict]:
        shown = [
            {
                "id": id,
                "name": project.name,
                "screenshots": len(project.screenshots),
                "reviews": len(project.reviews),
                "spent": project.spent.model_dump(),
                "cover": project.screenshots[0].file if project.screenshots else None,
                "posts": [
                    {"id": review.id, "title": review.text.strip() or review.author, "posted": review.posted}
                    for review in project.reviews
                    if review.include
                ],
            }
            for id, project in studio.projects()
        ]
        # Projects that are done go last.
        return sorted(shown, key=lambda item: bool(item["posts"]) and all(post["posted"] for post in item["posts"]))

    @app.post("/api/projects")
    def create(name: Annotated[str, Body(embed=True)] = "") -> dict:
        id = studio.create(name)
        return show(id, studio.load(id))

    @app.get("/api/projects/{id}")
    def project(id: str) -> dict:
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}")
    def edit_project(id: str, edit: ProjectEdit) -> dict:
        with studio.edit(id) as project:
            edit.apply(project)
        return show(id, studio.load(id))

    @app.delete("/api/projects/{id}")
    def delete_project(id: str) -> None:
        studio.delete(id)

    @app.get("/api/projects/{id}/duplicates")
    def duplicates(id: str) -> dict[str, list[dict]]:
        return studio.duplicates(id)

    @app.patch("/api/projects/{id}/posted")
    def mark_posted(id: str, reviews: Annotated[list[str], Body()], posted: Annotated[bool, Body()]) -> dict:
        with studio.edit(id) as project:
            for review_id in reviews:
                project.review(review_id).posted = posted
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/screenshots")
    async def add_screenshot(id: str, request: Request) -> dict:
        await run_in_threadpool(studio.add_screenshot, id, await upload(request, 10))
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/music")
    async def add_music(id: str, name: str, request: Request) -> dict:
        await run_in_threadpool(studio.add_music, id, name, await upload(request, 50))
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}/music")
    def edit_music(id: str, level: Annotated[Level, Body(embed=True)]) -> dict:
        with studio.edit(id) as project:
            if project.music is None:
                raise LookupError("This project has no music.")
            project.music.level = level
        return show(id, studio.load(id))

    @app.delete("/api/projects/{id}/music")
    def delete_music(id: str) -> dict:
        studio.delete_music(id)
        return show(id, studio.load(id))

    @app.get("/api/projects/{id}/screenshots/{file}")
    def screenshot(id: str, file: str) -> FileResponse:
        if file not in [screenshot.file for screenshot in studio.load(id).screenshots]:
            raise LookupError(f"There is no screenshot {file}.")
        return FileResponse(studio.folder(id) / file)

    @app.delete("/api/projects/{id}/screenshots/{file}")
    def delete_screenshot(id: str, file: str) -> dict:
        studio.delete_screenshot(id, file)
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/read")
    def read(id: str) -> dict:
        studio.read(id)
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}/reviews/{review_id}")
    def edit_review(id: str, review_id: str, edit: ReviewEdit) -> dict:
        with studio.edit(id) as project:
            edit.apply(project.review(review_id))
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}/reviews/{review_id}/reply")
    def edit_reply(id: str, review_id: str, edit: TextEdit) -> dict:
        with studio.edit(id) as project:
            reply = project.review(review_id).reply
            if reply is None:
                raise LookupError("This review has no reply.")
            edit.apply(reply)
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/reviews/{review_id}/move")
    def move(id: str, review_id: str, to: Annotated[int, Body(embed=True)]) -> dict:
        with studio.edit(id) as project:
            review = project.review(review_id)
            project.reviews.remove(review)
            project.reviews.insert(max(0, to), review)
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/script")
    def write(id: str) -> dict:
        studio.write(id)
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/voices")
    def recast(id: str) -> dict:
        studio.recast(id)
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}/lines/{review_id}/{speaker}")
    def edit_line(id: str, review_id: str, speaker: Speaker, edit: LineEdit) -> dict:
        if "voice" in edit.model_fields_set and edit.voice not in VOICES:
            raise ValueError(f"There is no voice {edit.voice}.")
        with studio.edit(id) as project:
            line = studio.line(project, review_id, speaker)
            if "take" in edit.model_fields_set and edit.take not in [take.file for take in line.takes]:
                raise ValueError("This line has no such recording.")
            edit.apply(line)
            if "take" in edit.model_fields_set:
                # Picking a recording is also picking its voice.
                line.voice = line.chosen.voice
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/lines/{review_id}/{speaker}/rewrite")
    def rewrite(id: str, review_id: str, speaker: Speaker) -> dict:
        studio.rewrite(id, review_id, speaker)
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/lines/{review_id}/{speaker}/record")
    def record(id: str, review_id: str, speaker: Speaker) -> dict:
        studio.record(id, review_id, speaker)
        return show(id, studio.load(id))

    @app.get("/api/projects/{id}/takes/{file}")
    def take(id: str, file: str) -> FileResponse:
        return FileResponse(studio.take_file(id, file), media_type="audio/mpeg")

    @app.delete("/api/projects/{id}/takes/{file}")
    def delete_take(id: str, file: str) -> dict:
        studio.delete_take(id, file)
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}/look")
    def edit_look(id: str, edit: LookEdit) -> dict:
        with studio.edit(id) as project:
            edit.apply(project.look)
        return show(id, studio.load(id))

    @app.patch("/api/projects/{id}/reels/{reel_id}/look")
    def edit_own_look(id: str, reel_id: str, edit: LookEdit) -> dict:
        """Give a reel its own look, which begins as that of the project."""
        with studio.edit(id) as project:
            studio.reel_reviews(project, reel_id)
            own = project.look_of(reel_id).model_copy()
            edit.apply(own)
            project.looks[reel_id] = own
        return show(id, studio.load(id))

    @app.delete("/api/projects/{id}/reels/{reel_id}/look")
    def drop_own_look(id: str, reel_id: str) -> dict:
        with studio.edit(id) as project:
            project.looks.pop(reel_id, None)
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/subtitles")
    def subtitles(id: str) -> dict:
        studio.subtitle(id)
        return show(id, studio.load(id))

    @app.get("/api/projects/{id}/reels/{reel_id}")
    def reel(id: str, reel_id: str) -> dict:
        return studio.reel(id, reel_id)

    @app.get("/api/projects/{id}/reels/{reel_id}/sound")
    def sound(id: str, reel_id: str) -> FileResponse:
        # Not cached, because the address stays the same when the sound changes.
        return FileResponse(studio.sound(id, reel_id), media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.post("/api/projects/{id}/reels/{reel_id}/caption")
    def write_caption(id: str, reel_id: str) -> dict:
        studio.caption(id, reel_id)
        return studio.reel(id, reel_id)

    @app.patch("/api/projects/{id}/reels/{reel_id}")
    def edit_caption(id: str, reel_id: str, caption: Annotated[str, Body(embed=True)]) -> dict:
        with studio.edit(id) as project:
            studio.reel_reviews(project, reel_id)
            project.captions[reel_id] = caption
        return show(id, studio.load(id))

    @app.post("/api/projects/{id}/reels/{reel_id}/export")
    def export(id: str, reel_id: str, request: Request) -> dict:
        # The browser that draws the video comes straight here, and gets in with the cookie of whoever asked for it.
        here, port = request.scope["server"]
        cookies = {name: value for name, value in request.cookies.items() if name == login.COOKIE}
        studio.export(id, reel_id, f"http://{here}:{port}", cookies)
        return studio.reel(id, reel_id)

    @app.get("/api/projects/{id}/reels/{reel_id}/download")
    def download(id: str, reel_id: str) -> StreamingResponse:
        name, packed = studio.pack(id, reel_id)
        headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
        chunks = iter(lambda: packed.read(1024 * 1024), b"")
        return StreamingResponse(chunks, media_type="application/zip", headers=headers)

    @app.get("/api/progress")
    def progress() -> float:
        return studio.progress

    @app.get("/api/projects/{id}/exports/{file}")
    def exported(id: str, file: str) -> FileResponse:
        return FileResponse(studio.exported(id, file), filename=file, headers={"Cache-Control": "no-store"})

    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app

"""The steps from screenshots to recordings. The command line and the web page both work through this."""

import re
import shutil
import unicodedata
import uuid
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryFile
from threading import Lock
from typing import IO, Any, Literal

from yukburger import duplicates, reel
from yukburger.openrouter import OpenRouter
from yukburger.project import Line, Music, Project, Reply, Review, Screenshot, Speaker, Take, Text
from yukburger.reading import image_type, read_reviews, trim
from yukburger.script import (
    NARRATOR_VOICE,
    cast,
    direct,
    introduce,
    translate,
    words,
    write_caption,
)

READER = "anthropic/claude-sonnet-5.6"
VOICE_MODEL = "elevenlabs/eleven-v4"


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "project"


def outdated(text: Text) -> bool:
    """Whether there is something to say, but no line written for the text as it is now."""
    if not words(text.text):
        return False
    return text.line is None or (text.line.text, text.line.language) != (text.text, text.language)


def unintroduced(review: Review) -> bool:
    """Whether the narrator has nothing to say yet, or only in a language that turned out to be wrong."""
    return review.intro is None or review.intro.language != review.language


class Studio:
    def __init__(self, root: Path, api: OpenRouter, reader: str = READER, voice_model: str = VOICE_MODEL):
        self.root = root
        self.api = api
        self.reader = reader
        self.voice_model = voice_model
        self.lock = Lock()
        self.rendering = Lock()
        self.progress = 0.0

    def folder(self, id: str) -> Path:
        # Names come from the web page too, so one like "../x" must not lead out of the projects folder.
        folder = self.root / id
        if id != slug(id) or not (folder / "project.json").is_file():
            raise LookupError(f"There is no project {id}.")
        return folder

    def load(self, id: str) -> Project:
        return Project.load(self.folder(id))

    @contextmanager
    def edit(self, id: str) -> Iterator[Project]:
        """Change a project and save it. Never call a model in here: it would keep every other edit waiting."""
        folder = self.folder(id)
        with self.lock:
            project = Project.load(folder)
            yield project
            project.save(folder)

    @contextmanager
    def paying(self, id: str, kind: Literal["reading", "writing", "recording"]) -> Iterator[OpenRouter]:
        """Use OpenRouter, and add what it costs to the project, also when something goes wrong in between."""
        self.folder(id)
        api = self.api.meter()
        try:
            yield api
        finally:
            if api.cost:
                with self.edit(id) as project:
                    setattr(project.spent, kind, getattr(project.spent, kind) + api.cost)

    def projects(self) -> list[tuple[str, Project]]:
        """Every project with its id, the last changed first."""
        files = sorted(self.root.glob("*/project.json"), key=lambda file: file.stat().st_mtime, reverse=True)
        return [(file.parent.name, Project.load(file.parent)) for file in files]

    def create(self, name: str) -> str:
        name = name.strip() or "Untitled"
        with self.lock:
            id, number = slug(name), 2
            while (self.root / id).exists():
                id, number = f"{slug(name)}-{number}", number + 1
            (self.root / id).mkdir(parents=True)
            Project(name=name).save(self.root / id)
        return id

    def delete(self, id: str) -> None:
        """Delete a project with everything in it."""
        folder = self.folder(id)
        if not self.rendering.acquire(blocking=False):
            raise ValueError("A video is being made. Wait until it is done.")
        try:
            with self.lock:
                # Without this file it is no longer a project, even if deleting the rest should fail halfway.
                (folder / "project.json").unlink()
                shutil.rmtree(folder)
        finally:
            self.rendering.release()

    def duplicates(self, id: str) -> dict[str, list[dict[str, Any]]]:
        """For each review of a project that is somewhere else too: where, and whether it has been posted there."""
        known = [
            (other, project.name, number, review)
            for other, project in self.projects()
            for number, review in enumerate(project.reviews, 1)
        ]
        found = {}
        for review in self.load(id).reviews:
            places = [
                {"project": other, "name": name, "number": number, "posted": copy.posted}
                for other, name, number, copy in known
                if (other, copy.id) != (id, review.id) and duplicates.same(review, copy)
            ]
            if places:
                found[review.id] = sorted(places, key=lambda place: not place["posted"])
        return found

    def add_screenshot(self, id: str, data: bytes) -> None:
        data = trim(data)
        file = f"screenshot-{uuid.uuid4().hex[:8]}.{image_type(data)}"
        with self.edit(id) as project:
            (self.folder(id) / file).write_bytes(data)
            project.screenshots.append(Screenshot(file=file))

    def delete_screenshot(self, id: str, file: str) -> None:
        """Delete a screenshot with the reviews read from it and their recordings."""
        with self.edit(id) as project:
            if file not in [screenshot.file for screenshot in project.screenshots]:
                raise LookupError(f"There is no screenshot {file}.")
            gone = [review for review in project.reviews if review.screenshot == file]
            project.screenshots = [screenshot for screenshot in project.screenshots if screenshot.file != file]
            project.reviews = [review for review in project.reviews if review.screenshot != file]
            for name in [file, *(take.file for review in gone for line in review.lines() for take in line.takes)]:
                (self.folder(id) / name).unlink(missing_ok=True)
            for review in gone:
                self._delete_export(self.folder(id), review.id)
                project.captions.pop(review.id, None)
                project.looks.pop(review.id, None)

    def read(self, id: str) -> None:
        """Read the reviews in every screenshot that hasn't been read yet."""
        folder = self.folder(id)
        files = [screenshot.file for screenshot in self.load(id).screenshots if not screenshot.read]
        errors = []
        with self.paying(id, "reading") as api, ThreadPoolExecutor(4) as pool:
            jobs = {pool.submit(read_reviews, api, self.reader, folder / file): file for file in files}
            for job in as_completed(jobs):
                # Each result is saved at once, so an error in one screenshot doesn't lose the others.
                if error := job.exception():
                    errors.append(error)
                    continue
                with self.edit(id) as project:
                    self._add_reviews(project, jobs[job], job.result())
        if errors:
            raise errors[0]

    def _add_reviews(self, project: Project, file: str, found: list) -> None:
        screenshot = next((shot for shot in project.screenshots if shot.file == file), None)
        if screenshot is None or screenshot.read:
            return
        screenshot.read = True
        for review in found:
            reply = Reply(**review.reply.model_dump()) if review.reply else None
            fields = review.model_dump(exclude={"reply"})
            project.reviews.append(Review(**fields, id=uuid.uuid4().hex[:8], screenshot=file, reply=reply))
        # Reviews of later screenshots can be ready first. A new one goes in the order of the screenshots, and
        # those already there stay where they are.
        order = [shot.file for shot in project.screenshots]
        new = project.reviews[len(project.reviews) - len(found) :]
        old = project.reviews[: len(project.reviews) - len(found)]
        after = [i for i, review in enumerate(old, 1) if order.index(review.screenshot) < order.index(file)]
        place = max(after, default=0)
        project.reviews = old[:place] + new + old[place:]

    def write(self, id: str) -> None:
        """Write the lines that are missing or no longer match their review."""
        project = self.load(id)
        texts = [entry for entry in project.texts() if outdated(entry[2])]
        silent = [review for review, speaker, _ in project.texts() if speaker == "reviewer" and unintroduced(review)]
        if texts:
            with self.paying(id, "writing") as api, ThreadPoolExecutor() as pool:
                voices = pool.submit(cast, api, self.reader, texts)
                speeches = direct(api, self.reader, texts)
            self._apply(id, texts, speeches, voices.result())
        if project.narrator and silent:
            with self.paying(id, "writing") as api:
                intros = introduce(api, self.reader, silent)
            with self.edit(id) as project:
                for sent, intro in zip(silent, intros, strict=True):
                    review = project.review(sent.id)
                    if review.intro:
                        review.intro.switch(sent.language)
                        review.intro.text = review.intro.speech = intro
                    else:
                        review.intro = Line(text=intro, language=sent.language, voice=NARRATOR_VOICE, speech=intro)

    def recast(self, id: str) -> None:
        """Pick new voices for every line that is heard and not posted yet, except the narrator's."""
        texts = [entry for entry in self.load(id).texts() if entry[2].line and not entry[0].posted]
        if not texts:
            return
        with self.paying(id, "writing") as api:
            voices = cast(api, self.reader, texts)
        with self.edit(id) as project:
            for (review, speaker, _), voice in zip(texts, voices, strict=True):
                self.line(project, review.id, speaker).voice = voice

    def rewrite(self, id: str, review_id: str, speaker: Speaker) -> None:
        """Direct one line again, differently."""
        review = self.load(id).review(review_id)
        if speaker == "narrator":
            with self.paying(id, "writing") as api:
                intro = introduce(api, self.reader, [review])[0]
            with self.edit(id) as project:
                line = self.line(project, review_id, speaker)
                line.switch(review.language)
                line.text, line.speech, line.subtitle = intro, intro, None
            return
        texts: list[tuple[Review, Speaker, Text]] = [(review, "reviewer", review)]
        if speaker == "owner":
            if review.reply is None:
                raise LookupError("This review has no reply.")
            # The review goes along, because the owner is answering it.
            texts.append((review, "owner", review.reply))
        voice = self.line(self.load(id), review_id, speaker).voice
        with self.paying(id, "writing") as api:
            speeches = direct(api, self.reader, texts)
        self._apply(id, texts[-1:], speeches[-1:], [voice])

    def _apply(
        self, id: str, texts: list[tuple[Review, Speaker, Text]], speeches: list[str], voices: list[str]
    ) -> None:
        """Put the speeches in their lines. The voices are for new lines, and the others keep theirs."""
        with self.edit(id) as project:
            for (sent, speaker, text), speech, voice in zip(texts, speeches, voices, strict=True):
                review = project.review(sent.id)
                target = review if speaker == "reviewer" else review.reply
                # The text may have been edited while the model was busy. The line keeps the wording it was written
                # for, so it then shows up as outdated.
                if target.line:
                    if target.line.text != text.text:
                        target.line.subtitle = None
                    target.line.switch(text.language)
                    target.line.text, target.line.speech = text.text, speech
                else:
                    target.line = Line(text=text.text, language=text.language, voice=voice, speech=speech)

    @staticmethod
    def line(project: Project, review_id: str, speaker: Speaker) -> Line:
        review = project.review(review_id)
        line = {
            "narrator": review.intro,
            "reviewer": review.line,
            "owner": review.reply.line if review.reply else None,
        }[speaker]
        if line is None:
            raise LookupError("This line hasn't been written yet.")
        return line

    def record(self, id: str, review_id: str, speaker: Speaker) -> Path:
        """Record one more take of a line."""
        line = self.line(self.load(id), review_id, speaker)
        with self.paying(id, "recording") as api:
            audio, timings = api.speak(self.voice_model, line.voice, line.language, line.speech)
        file = f"{review_id}-{speaker}-{line.voice}-{uuid.uuid4().hex[:8]}.mp3"
        with self.edit(id) as project:
            now = self.line(project, review_id, speaker)
            (self.folder(id) / file).write_bytes(audio)
            now.takes.append(
                Take(file=file, voice=line.voice, speech=line.speech, language=line.language, words=timings)
            )
            now.take = file
        return self.folder(id) / file

    def delete_take(self, id: str, file: str) -> None:
        with self.edit(id) as project:
            line = self._line_of_take(project, file)
            line.takes = [take for take in line.takes if take.file != file]
            (self.folder(id) / file).unlink(missing_ok=True)

    def take_file(self, id: str, file: str) -> Path:
        self._line_of_take(self.load(id), file)
        return self.folder(id) / file

    @staticmethod
    def _line_of_take(project: Project, file: str) -> Line:
        for review in project.reviews:
            for line in review.lines():
                if any(take.file == file for take in line.takes):
                    return line
        raise LookupError(f"There is no recording {file}.")

    def subtitle(self, id: str) -> None:
        """Translate the lines that aren't in English and have no subtitles yet."""
        lines = [entry for entry in self.load(id).lines() if entry[2].language != "en" and not entry[2].subtitle]
        if not lines:
            return
        with self.paying(id, "writing") as api:
            english = translate(api, self.reader, [line for *_, line in lines])
        with self.edit(id) as project:
            for (review, speaker, _), text in zip(lines, english, strict=True):
                self.line(project, review.id, speaker).subtitle = text

    def add_music(self, id: str, name: str, data: bytes) -> None:
        """Play this file under every reel of the project, instead of any other."""
        file = self.folder(id) / f"music-{uuid.uuid4().hex[:8]}"
        file.write_bytes(data)
        try:
            seconds, _ = reel.measure(file)
            if seconds < 1:
                raise ValueError("This music is shorter than a second.")
            with self.edit(id) as project:
                old, project.music = project.music, Music(file=file.name, name=name)
                if old:
                    project.music.level = old.level
        except BaseException as error:
            file.unlink(missing_ok=True)
            if isinstance(error, reel.ReelError):
                raise ValueError("There is no sound in this file that can be read.") from error
            raise
        if old:
            (self.folder(id) / old.file).unlink(missing_ok=True)

    def delete_music(self, id: str) -> None:
        with self.edit(id) as project:
            old, project.music = project.music, None
        if old:
            (self.folder(id) / old.file).unlink(missing_ok=True)

    # A reel is known by the id of its review, or as "all" when it combines them.

    @staticmethod
    def reels(project: Project) -> dict[str, list[Review]]:
        used = [review for review in project.reviews if review.include]
        if project.look.combined:
            return {"all": used} if used else {}
        return {review.id: [review] for review in used}

    def reel_reviews(self, project: Project, reel_id: str) -> list[Review]:
        try:
            return self.reels(project)[reel_id]
        except KeyError:
            raise LookupError(f"There is no reel {reel_id}.") from None

    def reel(self, id: str, reel_id: str) -> dict[str, Any]:
        """The timeline of a reel, with the text to post and the files that were made of it."""
        project = self.load(id)
        folder = self.folder(id)
        reviews = self.reel_reviews(project, reel_id)
        timeline = reel.timeline(project, project.look_of(reel_id), folder, reviews)
        mark = folder / "export" / f"{reel_id}.txt"
        made = mark.read_text(encoding="utf-8").splitlines() if mark.is_file() else []
        return timeline | {
            "caption": project.captions.get(reel_id, ""),
            "alt": [reel.alt_text(review, project.look_of(reel_id).names) for review in reviews],
            "files": made[1:],
            "current": made[:1] == [reel.fingerprint(timeline)],
        }

    def sound(self, id: str, reel_id: str) -> Path:
        """The sound of a reel, mixed again only when it has changed."""
        project = self.load(id)
        folder = self.folder(id)
        timeline = reel.timeline(project, project.look_of(reel_id), folder, self.reel_reviews(project, reel_id))
        lines = [(line["file"], line["start"]) for scene in timeline["scenes"] for line in scene["lines"]]
        heard = {"lines": lines, "seconds": timeline["seconds"], "music": timeline.get("music")}
        name = f"{reel_id}-{reel.fingerprint(heard)}.wav"
        mixes = folder / "mix"
        mixes.mkdir(exist_ok=True)
        if not (mixes / name).exists():
            for old in mixes.glob(f"{reel_id}-*"):
                old.unlink(missing_ok=True)
            draft = mixes / f"{uuid.uuid4().hex}.wav"
            reel.mix(timeline, folder, draft)
            draft.replace(mixes / name)
        return mixes / name

    def caption(self, id: str, reel_id: str) -> None:
        project = self.load(id)
        names = project.look_of(reel_id).names
        reviews = self.reel_reviews(project, reel_id)
        with self.paying(id, "writing") as api:
            text = write_caption(api, self.reader, reviews, names)
        with self.edit(id) as project:
            project.captions[reel_id] = text

    def export(self, id: str, reel_id: str, site: str, cookies: dict[str, str]) -> None:
        """Make the video and pictures of a reel. The site is where this server answers, for the browser that draws."""
        if not self.rendering.acquire(blocking=False):
            raise ValueError("Another video is being made. Wait until it is done.")
        try:
            self.progress = 0.0
            project = self.load(id)
            reviews = self.reel_reviews(project, reel_id)
            folder = self.folder(id)
            timeline = reel.timeline(project, project.look_of(reel_id), folder, reviews)
            # The id keeps the names apart, also when two reviews begin with the same words.
            name = id if reel_id == "all" else f"{id}-{slug(reviews[0].text)[:30].strip('-')}-{reel_id}"
            video, cover = f"{name}-reel.mp4", f"{name}-cover.jpg"
            pictures = [f"{name}-post{f'-{n}' if len(reviews) > 1 else ''}.jpg" for n in range(1, len(reviews) + 1)]
            # Made in a folder of its own first, so that a failure leaves the earlier files as they were.
            exports, draft = folder / "export", folder / "export" / "draft"
            shutil.rmtree(draft, ignore_errors=True)
            draft.mkdir(parents=True)
            url = f"{site}/reel.html?project={id}&reel={reel_id}"
            reel.render(
                url,
                cookies,
                timeline,
                self.sound(id, reel_id),
                draft / video,
                draft / cover,
                [draft / picture for picture in pictures],
                self._report,
            )
            self._delete_export(folder, reel_id)
            for file in [video, cover, *pictures]:
                (draft / file).replace(exports / file)
            shutil.rmtree(draft)
            (exports / f"{reel_id}.txt").write_text(
                "\n".join([reel.fingerprint(timeline), video, cover, *pictures]), encoding="utf-8"
            )
        finally:
            self.rendering.release()

    @staticmethod
    def _delete_export(folder: Path, reel_id: str) -> None:
        # Each reel has a small list of its files, below a mark of what they were made from.
        mark = folder / "export" / f"{reel_id}.txt"
        if mark.is_file():
            for file in mark.read_text(encoding="utf-8").splitlines()[1:]:
                (folder / "export" / file).unlink(missing_ok=True)
            mark.unlink()

    def pack(self, id: str, reel_id: str) -> tuple[str, IO[bytes]]:
        """The files of a reel and the texts to post with it, as one ZIP file with its name."""
        reel = self.reel(id, reel_id)
        if not reel["files"]:
            raise ValueError("Make the video and post first.")
        texts = {"caption.txt": reel["caption"], "alt-text.txt": "\n\n".join(reel["alt"])}
        packed = TemporaryFile()  # noqa: SIM115, because it is sent after this
        with zipfile.ZipFile(packed, "w") as bundle:  # not compressed, which videos and JPEGs are already
            for file in reel["files"]:
                bundle.write(self.exported(id, file), file)
            for file, text in texts.items():
                if text:
                    bundle.writestr(file, text)
        packed.seek(0)
        return reel["files"][0].removesuffix("-reel.mp4") + ".zip", packed

    def _report(self, progress: float) -> None:
        self.progress = progress

    def exported(self, id: str, file: str) -> Path:
        path = self.folder(id) / "export" / file
        if Path(file).name != file or path.suffix not in {".mp4", ".jpg"} or not path.is_file():
            raise LookupError(f"There is no file {file}.")
        return path

"""The steps from screenshots to recordings. The command line and the web page both work through this."""

import re
import unicodedata
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from yukburger.openrouter import OpenRouter
from yukburger.project import Line, Project, Reply, Review, Screenshot, Speaker, Take, Text
from yukburger.reading import image_type, read_reviews, trim
from yukburger.script import (
    NARRATOR_VOICE,
    OWNER_VOICE,
    REVIEWER_VOICES,
    direct,
    introduce,
    words,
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


class Studio:
    def __init__(self, root: Path, api: OpenRouter, reader: str = READER, voice_model: str = VOICE_MODEL):
        self.root = root
        self.api = api
        self.reader = reader
        self.voice_model = voice_model
        self.lock = Lock()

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

    def read(self, id: str) -> None:
        """Read the reviews in every screenshot that hasn't been read yet."""
        folder = self.folder(id)
        files = [screenshot.file for screenshot in self.load(id).screenshots if not screenshot.read]
        errors = []
        with ThreadPoolExecutor(4) as pool:
            jobs = {pool.submit(read_reviews, self.api, self.reader, folder / file): file for file in files}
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
        silent = [review for review, speaker, _ in project.texts() if speaker == "reviewer" and not review.intro]
        if texts:
            self._apply(id, texts, direct(self.api, self.reader, texts))
        if project.narrator and silent:
            intros = introduce(self.api, self.reader, silent)
            with self.edit(id) as project:
                for review, intro in zip(silent, intros, strict=True):
                    project.review(review.id).intro = Line(
                        text=intro, language=review.language, voice=NARRATOR_VOICE, speech=intro
                    )

    def rewrite(self, id: str, review_id: str, speaker: Speaker) -> None:
        """Direct one line again, differently."""
        review = self.load(id).review(review_id)
        if speaker == "narrator":
            intro = introduce(self.api, self.reader, [review])[0]
            with self.edit(id) as project:
                self.line(project, review_id, speaker).speech = intro
            return
        texts: list[tuple[Review, Speaker, Text]] = [(review, "reviewer", review)]
        if speaker == "owner":
            if review.reply is None:
                raise LookupError("This review has no reply.")
            # The review goes along, because the owner is answering it.
            texts.append((review, "owner", review.reply))
        self._apply(id, texts[-1:], direct(self.api, self.reader, texts)[-1:])

    def _apply(self, id: str, texts: list[tuple[Review, Speaker, Text]], speeches: list[str]) -> None:
        with self.edit(id) as project:
            voices = {review.id: REVIEWER_VOICES[n % len(REVIEWER_VOICES)] for n, review in enumerate(project.reviews)}
            for (sent, speaker, text), speech in zip(texts, speeches, strict=True):
                review = project.review(sent.id)
                target = review if speaker == "reviewer" else review.reply
                # The text may have been edited while the model was busy. The line keeps the wording it was written
                # for, so it then shows up as outdated.
                if target.line:
                    target.line.text, target.line.language, target.line.speech = text.text, text.language, speech
                else:
                    voice = voices[review.id] if speaker == "reviewer" else OWNER_VOICE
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
        audio, timings = self.api.speak(self.voice_model, line.voice, line.language, line.speech)
        file = f"{review_id}-{speaker}-{line.voice}-{uuid.uuid4().hex[:8]}.mp3"
        with self.edit(id) as project:
            now = self.line(project, review_id, speaker)
            (self.folder(id) / file).write_bytes(audio)
            now.takes.append(Take(file=file, voice=line.voice, speech=line.speech, words=timings))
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

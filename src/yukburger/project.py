"""What a project knows: its screenshots, the reviews read from them, and the line spoken for each text."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Sentiment = Literal["positive", "mixed", "neutral", "negative"]
Speaker = Literal["narrator", "reviewer", "owner"]
Level = Literal["quiet", "normal", "loud"]
Background = Literal["mustard", "ketchup", "pickle", "onion", "bun"]


class Word(BaseModel):
    text: str
    start: float
    end: float


class Take(BaseModel):
    """One recording of a line, with what was sent to get it."""

    file: str
    voice: str
    speech: str
    language: str | None = None  # None for takes from before this was kept, which are in the language of their line
    words: list[Word]

    @property
    def spoken(self) -> list[Word]:
        """The words that are heard. The timings also list the audio tags, split at their spaces."""
        spoken, in_tag = [], False
        for word in self.words:
            heard = ""
            for letter in word.text:
                if letter == "[":
                    in_tag = True
                elif letter == "]" and in_tag:
                    in_tag = False
                elif not in_tag:
                    heard += letter
            if heard:
                spoken.append(word.model_copy(update={"text": heard}))
        return spoken


class Line(BaseModel):
    """What is said for a text. `text` is the wording it was written for, to notice when that has changed since."""

    text: str
    language: str
    voice: str
    speech: str
    takes: list[Take] = Field(default_factory=list)
    take: str | None = None
    subtitle: str | None = None  # the line in English

    @property
    def chosen(self) -> Take | None:
        """The take that is used: the one picked, or else the last."""
        picked = [take for take in self.takes if take.file == self.take]
        return (picked or self.takes or [None])[-1]

    @property
    def recorded(self) -> bool:
        """Whether a take exists for the line as it is now, not only for an earlier wording, voice or language."""
        now = (self.speech, self.voice, self.language)
        return any((take.speech, take.voice, take.language or self.language) == now for take in self.takes)

    def switch(self, language: str) -> None:
        """Say the same words in another language."""
        if language == self.language:
            return
        for take in self.takes:
            take.language = take.language or self.language
        self.language = language
        self.subtitle = None  # it was translated from the wrong language


class Text(BaseModel):
    """A text as it stands in the screenshot. These fields are what the reading model fills in."""

    model_config = ConfigDict(extra="forbid")

    text: str
    language: str
    sentiment: Sentiment
    cut_off: bool


class ReadReview(Text):
    place: str | None
    author: str | None
    stars: int | None
    age: str | None
    translated_from: str | None
    reply: Text | None


class Reply(Text):
    include: bool = True
    line: Line | None = None


class Review(ReadReview):
    id: str
    screenshot: str
    include: bool = True
    posted: bool = False  # already on Instagram, so there is nothing left to do for it
    reply: Reply | None
    intro: Line | None = None
    line: Line | None = None

    def lines(self) -> list[Line]:
        """Every line there is for this review, heard or not."""
        return [line for line in (self.intro, self.line, self.reply and self.reply.line) if line]


class Screenshot(BaseModel):
    file: str
    read: bool = False


class Look(BaseModel):
    """How a reel and its post look."""

    combined: bool = False  # one reel for all reviews, instead of one for each
    original: bool = False  # the screenshot itself, instead of a card drawn from the review
    names: bool = True
    reply_at_once: bool = False  # the owner's reply is there from the start, not only when it is read
    as_read: bool = False  # each word appears when it is spoken, so that the text doesn't give away the joke
    dark: bool = False
    captions: bool = False
    subtitles: bool = False
    background: Background = "mustard"


class Music(BaseModel):
    """What plays under the voices."""

    file: str
    name: str  # of the file as it was uploaded
    level: Level = "normal"


class Spent(BaseModel):
    """What OpenRouter charged for a project, in dollars."""

    reading: float = 0.0  # the screenshots
    writing: float = 0.0  # tags, voices, intros, subtitles and captions
    recording: float = 0.0


class Project(BaseModel):
    name: str
    narrator: bool = False
    look: Look = Field(default_factory=Look)
    looks: dict[str, Look] = Field(default_factory=dict)  # of the reels that have their own, by their id
    music: Music | None = None
    captions: dict[str, str] = Field(default_factory=dict)  # the text to post with each reel, by its id
    spent: Spent = Field(default_factory=Spent)
    screenshots: list[Screenshot] = Field(default_factory=list)
    reviews: list[Review] = Field(default_factory=list)

    @classmethod
    def load(cls, folder: Path) -> Project:
        return cls.model_validate_json((folder / "project.json").read_text(encoding="utf-8"))

    def save(self, folder: Path) -> None:
        # Written next to it and then moved, so that a crash halfway can't damage the project.
        draft = folder / "project.json.tmp"
        draft.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
        os.replace(draft, folder / "project.json")

    def review(self, id: str) -> Review:
        for review in self.reviews:
            if review.id == id:
                return review
        raise LookupError(f"There is no review {id}.")

    def look_of(self, reel_id: str) -> Look:
        return self.looks.get(reel_id, self.look)

    def texts(self) -> Iterator[tuple[Review, Speaker, Text]]:
        """Every text that is read aloud, in order, without the narrator's."""
        for review in self.reviews:
            if review.include:
                yield review, "reviewer", review
                if review.reply and review.reply.include:
                    yield review, "owner", review.reply

    def lines(self) -> Iterator[tuple[Review, Speaker, Line]]:
        """Every line that is heard, in order."""
        for review, speaker, text in self.texts():
            if speaker == "reviewer" and self.narrator and review.intro:
                yield review, "narrator", review.intro
            if text.line:
                yield review, speaker, text.line

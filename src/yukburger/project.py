"""What a project knows: the reviews read from its screenshots, and the lines to be spoken."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Sentiment = Literal["positive", "mixed", "neutral", "negative"]


class Reply(BaseModel):
    """The owner's answer to a review."""

    model_config = ConfigDict(extra="forbid")

    text: str
    language: str
    sentiment: Sentiment
    cut_off: bool


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    place: str | None
    author: str | None
    stars: int | None
    age: str | None
    text: str
    language: str
    sentiment: Sentiment
    cut_off: bool
    translated_from: str | None
    reply: Reply | None


class Word(BaseModel):
    text: str
    start: float
    end: float


class Take(BaseModel):
    """One recording of a line, with what was sent to get it."""

    file: str
    voice: str
    speech: str
    words: list[Word]


class Line(BaseModel):
    review: int
    speaker: Literal["reviewer", "owner"]
    voice: str
    language: str
    text: str
    speech: str
    takes: list[Take] = Field(default_factory=list)

    @property
    def recorded(self) -> bool:
        """Whether a take exists for the line as it is now, and not only for an earlier wording or voice."""
        return any(take.speech == self.speech and take.voice == self.voice for take in self.takes)


class Project(BaseModel):
    reviews: list[Review]
    lines: list[Line]

    @classmethod
    def load(cls, folder: Path) -> Project:
        return cls.model_validate_json((folder / "project.json").read_text(encoding="utf-8"))

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "project.json").write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")

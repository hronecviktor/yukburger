import base64
import json

import httpx
import pytest

from yukburger import cli
from yukburger.openrouter import OpenRouter, OpenRouterError
from yukburger.project import Project
from yukburger.script import only_directed

REVIEW = {
    "place": "Test Kitchen",
    "author": "Test Eater",
    "stars": 1,
    "age": "2 months ago",
    "text": "Soup was cold. The waiter was colder 🥶",
    "language": "en",
    "sentiment": "negative",
    "cut_off": False,
    "translated_from": None,
    "reply": {"text": "It was gazpacho.", "language": "en", "sentiment": "negative", "cut_off": False},
}
TAGGED = ["[sighs] Soup was COLD... The waiter was colder", "[deadpan] It was gazpacho."]


class FakeOpenRouter:
    """Answers with the reviews first, then with each of the directed scripts in turn."""

    def __init__(self, *directed, reviews=None):
        self.answers = [
            {"reviews": [REVIEW] if reviews is None else reviews},
            *({"lines": lines} for lines in directed),
        ]
        self.speech = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith("/chat/completions"):
            answer = json.dumps(self.answers.pop(0))
            return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})
        self.speech.append(body)
        timings = [{"text": "Soup", "start": 0.1, "end": 0.4}]
        return httpx.Response(200, json={"audio": base64.b64encode(b"mp3").decode(), "words": timings})

    @property
    def api(self) -> OpenRouter:
        return OpenRouter("key", transport=httpx.MockTransport(self))


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "shot.png"
    path.write_bytes(b"png")
    return path


@pytest.mark.parametrize(
    ("text", "speech", "same"),
    [
        ("Best soup ever 🍜!!", "[excited] BEST soup... ever!", True),
        ("Kuřátko bylo studené", "[sighs] KUŘÁTKO bylo [short pause] studené.", True),
        ("I waited [sic] 2 hours", "[annoyed] I waited (sic) 2 HOURS", True),
        ("Teh soup was cold", "[sad] The soup was cold", False),
        ("Soup was cold", "[sad] Soup was very cold", False),
        ("Soup was cold", "[sad] Soup was", False),
    ],
)
def test_only_tags_stress_and_punctuation_may_change(text, speech, same):
    assert only_directed(text, speech) is same


def test_reviewer_and_owner_get_their_own_lines_and_voices(tmp_path, image):
    cli.write_script(FakeOpenRouter(TAGGED).api, tmp_path / "p", [image], "reader")

    lines = Project.load(tmp_path / "p").lines
    assert [line.speaker for line in lines] == ["reviewer", "owner"]
    assert lines[0].voice != lines[1].voice
    assert [line.speech for line in lines] == TAGGED


def test_line_stays_plain_when_the_model_keeps_rewriting_it(tmp_path, image, capsys):
    rewritten = ["[sighs] The soup was freezing!", TAGGED[1]]
    cli.write_script(FakeOpenRouter(rewritten, rewritten).api, tmp_path / "p", [image], "reader")

    lines = Project.load(tmp_path / "p").lines
    assert lines[0].speech == REVIEW["text"]
    assert lines[1].speech == TAGGED[1]
    assert "No tags" in capsys.readouterr().out


def test_review_with_only_stars_has_no_line(tmp_path, image):
    fake = FakeOpenRouter(reviews=[REVIEW | {"text": "", "reply": None}])
    cli.write_script(fake.api, tmp_path / "p", [image], "reader")

    project = Project.load(tmp_path / "p")
    assert len(project.reviews) == 1
    assert project.lines == []


def test_translated_review_is_read_as_shown(tmp_path, image, capsys):
    fake = FakeOpenRouter(TAGGED, reviews=[REVIEW | {"translated_from": "et"}])
    cli.write_script(fake.api, tmp_path / "p", [image], "reader")
    assert "Translated by Google from et" in capsys.readouterr().out
    assert Project.load(tmp_path / "p").lines[0].language == "en"


def test_script_never_overwrites_a_project(tmp_path, image):
    cli.write_script(FakeOpenRouter(TAGGED).api, tmp_path / "p", [image], "reader")
    with pytest.raises(ValueError, match="already has a script"):
        cli.write_script(FakeOpenRouter(TAGGED).api, tmp_path / "p", [image], "reader")


def test_speak_records_only_what_is_new_or_changed(tmp_path, image):
    folder = tmp_path / "p"
    fake = FakeOpenRouter(TAGGED)
    cli.write_script(fake.api, folder, [image], "reader")

    cli.speak(fake.api, folder, None, None, "voice-model")
    cli.speak(fake.api, folder, None, None, "voice-model")
    assert [body["input"] for body in fake.speech] == TAGGED
    assert fake.speech[0]["provider"] == {"options": {"elevenlabs": {"language_code": "en"}}}

    project = Project.load(folder)
    project.lines[1].speech = "[furious] It was gazpacho."
    project.save(folder)
    cli.speak(fake.api, folder, None, None, "voice-model")
    assert fake.speech[2]["input"] == "[furious] It was gazpacho."
    assert len(fake.speech) == 3


def test_another_take_keeps_the_first(tmp_path, image):
    folder = tmp_path / "p"
    fake = FakeOpenRouter(TAGGED)
    cli.write_script(fake.api, folder, [image], "reader")
    cli.speak(fake.api, folder, 1, None, "voice-model")
    cli.speak(fake.api, folder, 1, "bill", "voice-model")

    takes = Project.load(folder).lines[0].takes
    assert [take.voice for take in takes] == ["liam", "bill"]
    assert all((folder / take.file).read_bytes() == b"mp3" for take in takes)
    assert takes[0].words[0].end == 0.4


@pytest.mark.parametrize("status", [200, 402])
def test_openrouter_errors_are_shown(status):
    error = httpx.Response(status, json={"error": {"message": "Insufficient credits"}})
    api = OpenRouter("key", transport=httpx.MockTransport(lambda request: error))
    with pytest.raises(OpenRouterError, match="Insufficient credits"):
        api.speak("voice-model", "liam", "en", "Hi")

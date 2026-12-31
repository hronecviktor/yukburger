import base64
import json
import subprocess
from io import BytesIO

import httpx
import imageio_ffmpeg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from yukburger.openrouter import OpenRouter
from yukburger.server import create_app
from yukburger.studio import VOICE_MODEL, Studio


def picture(size=(4, 4), color="white", kind="png") -> bytes:
    data = BytesIO()
    Image.new("RGB", size, color).save(data, kind)
    return data.getvalue()


def tone(seconds: float, volume: float = 0.1) -> bytes:
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", f"sine=d={seconds}"]
    return subprocess.check_output([*command, "-af", f"volume={volume}", "-f", "mp3", "-"])


MP3 = tone(1)
PNG = picture()  # tests write the name of a fake review after it, which image readers ignore
REPLY = {"text": "It was gazpacho.", "language": "en", "sentiment": "negative", "cut_off": False}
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
    "reply": REPLY,
}


class FakeOpenRouter:
    """Reads the review that the screenshot's bytes name, and directs every line with the tag in `tag`."""

    def __init__(self):
        self.reviews = {"soup": [REVIEW]}
        self.tag = "[sighs] "
        self.voices = ["liam", "daniel"]  # handed out in turns
        self.rewrite = None  # a function that changes the words, as a disobedient model would
        self.asked = []
        self.spoken = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": VOICE_MODEL, "pricing": {"prompt": "0.00008"}}]})
        body = json.loads(request.content)
        if request.url.path.endswith("/audio/speech"):
            self.spoken.append(body)
            timings = [{"text": "Soup", "start": 0.1, "end": 0.4}]
            return httpx.Response(200, json={"audio": base64.b64encode(MP3).decode(), "words": timings})
        content = body["messages"][1]["content"]
        if body["response_format"]["json_schema"]["name"] == "Caption":
            answer = {"caption": "Cold soup. #soup"}
            return httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps(answer)}}], "usage": {"cost": 0.01}}
            )
        if body["response_format"]["json_schema"]["name"] == "Casting":
            answer = {"voices": [self.voices[number % 2] for number in range(len(json.loads(content)))]}
            return httpx.Response(
                200, json={"choices": [{"message": {"content": json.dumps(answer)}}], "usage": {"cost": 0.01}}
            )
        if isinstance(content, list):
            image = base64.b64decode(content[1]["image_url"]["url"].partition(",")[2]).removeprefix(PNG).decode()
            if image not in self.reviews:
                return httpx.Response(200, json={"error": {"message": f"Can't read {image}"}})
            answer = {"reviews": self.reviews[image]}
        else:
            lines = json.loads(content)
            self.asked.append(lines)
            texts = [line.get("text", "One star.") for line in lines]
            answer = {"lines": [self.tag + (self.rewrite(text) if self.rewrite else text) for text in texts]}
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(answer)}}], "usage": {"cost": 0.01}}
        )


@pytest.fixture
def fake():
    return FakeOpenRouter()


@pytest.fixture
def studio(tmp_path, fake):
    return Studio(tmp_path / "projects", OpenRouter("key", transport=httpx.MockTransport(fake)))


@pytest.fixture
def web(studio):
    return TestClient(create_app(studio), base_url="http://localhost")


@pytest.fixture
def soup(web):
    """A project with one review and its reply, read but without a script."""
    id = web.post("/api/projects", json={"name": "Soup"}).json()["id"]
    web.post(f"/api/projects/{id}/screenshots", content=PNG + b"soup")
    web.post(f"/api/projects/{id}/read")
    return id
